"""
api/auth.py – Biết "ai đang gọi API" bằng token đăng nhập của app desktop.

Ý tưởng
-------
App desktop (Template-Windows-App-Python) khi đăng nhập tạo một token ngẫu nhiên
(secrets.token_urlsafe(32)) và chỉ lưu MÃ BĂM SHA-256 của token vào bảng
dbo.AuthSessions (cột TokenHash). Token gốc chỉ nằm trong bộ nhớ của app.

Khi app gọi chatbot, nó gửi header:
    Authorization: Bearer <token>

API này băm token đó bằng SHA-256 rồi tra trong CSDL của app với ĐÚNG các điều
kiện app desktop đang dùng (database_service.get_user_by_session):
    - TokenHash khớp
    - phiên chưa bị thu hồi (RevokedAt IS NULL) và chưa hết hạn (ExpiresAt > giờ UTC)
    - tài khoản còn kích hoạt (IsActivate = 1)
    - AuthVersion của phiên = AuthVersion của tài khoản
      (đổi mật khẩu / khoá tài khoản -> AuthVersion tăng -> mọi token cũ mất hiệu lực)

Khớp -> biết UserId. Chủ cuộc trò chuyện được lưu là "app:<UserId>", nên mỗi
người chỉ thấy hội thoại của chính mình, và client KHÔNG thể tự khai user_id.

Hai cách tra (APP_AUTH_METHOD)
------------------------------
    procedure : (MẶC ĐỊNH) EXEC dbo.usp_Chatbot_ResolveSession @TokenHash. Login
                chỉ cần quyền EXECUTE procedure này -> không đọc được bảng Users
                (mật khẩu băm, email...). Điều kiện tra nằm trong CSDL của app,
                app đổi cách lưu phiên thì chỉ sửa procedure, không sửa chatbot.
                Tạo bằng 2 script của app desktop: docs/database/40_*.sql, 41_*.sql.
    query     : SELECT trực tiếp AuthSessions JOIN Users. Login cần quyền SELECT
                2 bảng đó. Chỉ dùng tạm khi chưa tạo được procedure.

Bộ nhớ đệm
----------
Mỗi lần gọi API mà phải hỏi SQL Server thì chậm và tốn kết nối, nên kết quả tra
được nhớ APP_AUTH_CACHE_SECONDS giây (mặc định 60). Hệ quả: người dùng đăng
xuất / bị khoá thì token cũ còn dùng được tối đa chừng ấy giây.
Token sai được nhớ ngắn hơn (10 giây) để không ai dội yêu cầu làm nghẽn SQL Server.

Không ghi token, mã băm, chuỗi kết nối hay nội dung lỗi ODBC vào log.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from dataclasses import dataclass

from fastapi import Header, HTTPException

from chatbot.config import settings

log = logging.getLogger(__name__)

NEGATIVE_CACHE_SECONDS = 10      # nhớ "token sai" trong bấy nhiêu giây
CACHE_MAX_ENTRIES = 5000         # quá số mục này thì dọn các mục đã hết hạn
# Mã THROW của dbo.usp_Chatbot_ResolveSession (docs/database/41_proc_chatbot_resolve_session.sql của app desktop)
SESSION_INVALID_CODES = {52000, 52001}
# Mã lỗi SQL Server do cài đặt thiếu -> nói rõ phải làm gì thay vì chỉ "Không tra được phiên đăng nhập"
SQL_PROC_NOT_FOUND = 2812
SQL_PERMISSION_DENIED = 229
_PROC_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\.[A-Za-z_][A-Za-z0-9_]*$")

# Câu tra token – giữ GIỐNG HỆT điều kiện của app desktop (get_user_by_session)
SESSION_QUERY = """
SELECT TOP (1) u.UserId, u.Email, u.UserName, u.Privilege, s.ExpiresAt
FROM dbo.AuthSessions AS s
JOIN dbo.Users AS u ON u.UserId = s.UserId
WHERE s.TokenHash = ?
  AND s.RevokedAt IS NULL
  AND s.ExpiresAt > SYSUTCDATETIME()
  AND u.IsActivate = 1
  AND s.AuthVersion = u.AuthVersion
"""


@dataclass(frozen=True)
class AppUser:
    """Người dùng app desktop đã xác thực."""

    user_id: str          # UserId trong bảng dbo.Users
    email: str
    name: str
    privilege: str

    @property
    def owner(self) -> str:
        """Mã chủ cuộc trò chuyện lưu trong CSDL chatbot, ví dụ "app:U0001"."""
        return f"{settings.app_auth_owner_prefix}{self.user_id}"

    @property
    def can_view_all(self) -> bool:
        """
        Được xem MỌI cuộc trò chuyện? Chỉ khi .env bật CHAT_ADMIN_VIEW=true (để kiểm thử)
        VÀ quyền (Privilege trong CSDL app, lấy từ token – client không tự khai được) nằm trong
        CHAT_ADMIN_PRIVILEGES.
        """
        allowed = {p.strip().casefold() for p in settings.chat_admin_privileges.split(",") if p.strip()}
        return bool(settings.chat_admin_view) and self.privilege.strip().casefold() in allowed


class AuthUnavailable(Exception):
    """Không hỏi được CSDL của app (mất mạng, sai mật khẩu login...) -> API trả 503."""


def _sql_error_number(e: Exception) -> int | None:
    """Lấy mã lỗi SQL Server (ví dụ 52000) từ thông báo ODBC dạng "... (52000) (SQLExecDirectW)"."""
    m = re.search(r"\((\d{3,6})\)", str(e.args[1] if len(e.args) > 1 else e))
    return int(m.group(1)) if m else None


def token_hash(token: str) -> bytes:
    """SHA-256 của token, đúng cách app desktop lưu vào AuthSessions.TokenHash (binary(32))."""
    return hashlib.sha256(token.encode("utf-8")).digest()


def _setup_hint(number: int | None) -> str:
    """Thông báo lỗi khi tra token; lỗi do cài đặt thiếu thì chỉ rõ script cần chạy."""
    if number == SQL_PROC_NOT_FOUND:
        return (f"CSDL {settings.app_auth_db} của app chưa có procedure {settings.app_auth_procedure}. Chạy "
                "40_table_app_schema_migrations.sql rồi 41_proc_chatbot_resolve_session.sql "
                "(docs/database của app desktop)")
    if number == SQL_PERMISSION_DENIED:
        need = (f"EXECUTE {settings.app_auth_procedure} (chạy scripts/sql/03_app_auth_login.sql)"
                if settings.app_auth_method == "procedure" else "SELECT bảng AuthSessions và Users")
        return f"Login của chatbot chưa có quyền {need} trên CSDL {settings.app_auth_db}"
    return "Không tra được phiên đăng nhập"


# --------------------------------------------------------------------------- #
# Tra token trong CSDL của app desktop
# --------------------------------------------------------------------------- #
def _connect():
    """
    Mở kết nối ngắn hạn tới CSDL của app desktop (SERVER/DB/login lấy từ APP_AUTH_* trong .env).
    Trả về pyodbc connection (autocommit). Ném AuthUnavailable nếu thiếu cấu hình hoặc không kết nối được.
    """
    import pyodbc  # import muộn: chế độ api_key không cần

    # QUAN TRỌNG: pyodbc.pooling chỉ có hiệu lực nếu đặt TRƯỚC kết nối ODBC ĐẦU TIÊN của
    # tiến trình, và áp dụng cho MỌI kết nối sau đó. Tra token thường là kết nối đầu tiên của
    # API, nên phải tắt pooling ở đây. Nếu không, các kết nối của kho hội thoại/CSDL nghiệp vụ
    # (đã "EXECUTE AS ... WITH NO REVERT") bị trả vào pool, khi lấy lại thì SQL Server huỷ
    # (lỗi 18059 trong error log, phía Python báo lỗi 596 "session is in the kill state").
    pyodbc.pooling = False

    if not settings.app_auth_server or not settings.app_auth_db:
        raise AuthUnavailable("Chưa đặt APP_AUTH_SERVER / APP_AUTH_DB trong .env")
    parts = [
        f"DRIVER={{{settings.sql_driver}}}",
        f"SERVER={settings.app_auth_server}",
        f"DATABASE={settings.app_auth_db}",
        "Encrypt=yes",
        "TrustServerCertificate=yes",       # SQL Server nội bộ thường dùng chứng chỉ tự ký
        "APP=chatbot-auth",                 # tên hiện trong SQL Server (Activity Monitor)
    ]
    # Có login SQL -> dùng UID/PWD (dấu } trong mật khẩu phải nhân đôi theo cú pháp ODBC); không có -> Windows auth
    if settings.app_auth_user:
        parts += [f"UID={settings.app_auth_user}", f"PWD={{{settings.app_auth_password.replace('}', '}}')}}}"]
    else:
        parts.append("Trusted_Connection=yes")
    try:
        conn = pyodbc.connect(";".join(parts), timeout=5, autocommit=True)
    except pyodbc.Error as e:
        # KHÔNG ghi str(e): có thể chứa tên server/login. Chỉ ghi mã SQLSTATE.
        log.warning("Không kết nối được CSDL xác thực (SQLSTATE %s)", e.args[0] if e.args else "?")
        raise AuthUnavailable("Không kết nối được CSDL của app desktop") from None
    conn.timeout = 10        # giây tối đa cho mỗi câu lệnh (khác timeout=5 ở trên là thời gian kết nối)
    return conn


def lookup_session(hashed: bytes) -> AppUser | None:
    """
    Tra một mã băm token (bytes 32) trong CSDL của app. Trả AppUser nếu hợp lệ,
    None nếu sai/hết hạn/bị thu hồi. Ném AuthUnavailable nếu không hỏi được CSDL.
    """
    import pyodbc

    conn = _connect()
    try:
        cur = conn.cursor()
        if settings.app_auth_method == "procedure":
            proc = settings.app_auth_procedure
            if not _PROC_NAME.match(proc):
                raise AuthUnavailable("APP_AUTH_PROCEDURE phải có dạng schema.ten_procedure")
            cur.execute(f"SET NOCOUNT ON; EXEC {proc} @TokenHash = ?;", hashed)
        else:
            cur.execute(SESSION_QUERY, hashed)
        row = cur.fetchone()      # SELECT TOP (1) / procedure: tối đa một dòng
        cols = [c[0].lower() for c in cur.description] if row is not None else []
    except pyodbc.Error as e:
        number = _sql_error_number(e)
        if number in SESSION_INVALID_CODES:
            return None                      # procedure báo "token không hợp lệ" -> 401, không phải 503
        log.warning("Tra token lỗi (SQLSTATE %s, mã %s)", e.args[0] if e.args else "?", number)
        raise AuthUnavailable(_setup_hint(number)) from None
    finally:
        conn.close()
    if row is None:
        return None
    rec = dict(zip(cols, row))
    return AppUser(user_id=str(rec["userid"]).strip(), email=str(rec.get("email") or ""),
                   name=str(rec.get("username") or ""), privilege=str(rec.get("privilege") or ""))


# --------------------------------------------------------------------------- #
# Bộ nhớ đệm: mã băm -> (hết hạn lúc, AppUser | None)
# --------------------------------------------------------------------------- #
_cache: dict[bytes, tuple[float, AppUser | None]] = {}
_cache_lock = threading.Lock()


def clear_cache() -> None:
    """Xoá toàn bộ bộ nhớ đệm token (dùng khi kiểm thử hoặc sau khi đổi cấu hình)."""
    with _cache_lock:
        _cache.clear()


def resolve_token(token: str) -> AppUser | None:
    """Token -> AppUser (có nhớ đệm). Ném AuthUnavailable nếu không hỏi được CSDL."""
    if not token or len(token) > 512:
        return None
    hashed = token_hash(token)
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(hashed)
        if hit and hit[0] > now:
            return hit[1]
    # Không tìm thấy trong đệm (hoặc đã hết hạn đệm) -> hỏi SQL Server
    user = lookup_session(hashed)            # ngoài khoá: không bắt các yêu cầu khác chờ SQL
    ttl = settings.app_auth_cache_seconds if user else NEGATIVE_CACHE_SECONDS
    with _cache_lock:
        # Chặn đệm phình vô hạn (kẻ xấu gửi hàng triệu token sai): dọn mục hết hạn, vẫn đầy thì xoá hết
        if len(_cache) >= CACHE_MAX_ENTRIES:
            for k in [k for k, (exp, _) in _cache.items() if exp <= now]:
                del _cache[k]
            if len(_cache) >= CACHE_MAX_ENTRIES:
                _cache.clear()
        if ttl > 0:          # APP_AUTH_CACHE_SECONDS=0 -> tắt đệm
            _cache[hashed] = (now + ttl, user)
    return user


# --------------------------------------------------------------------------- #
# Dependency cho FastAPI
# --------------------------------------------------------------------------- #
@dataclass(frozen=True)
class Caller:
    """
    Ai đang gọi REST API.
        user = None  -> chế độ api_key: chương trình gọi tự truyền user_id (đã tin cậy)
        user = AppUser -> chế độ app_session: chủ cuộc trò chuyện LUÔN là user.owner
    """

    user: AppUser | None = None

    def owner(self, given: str | None) -> str:
        """Chủ cuộc trò chuyện dùng cho yêu cầu này."""
        if self.user is not None:
            return self.user.owner                       # bỏ qua user_id client gửi
        if not (given or "").strip():
            raise HTTPException(400, "Thiếu user_id")
        return given.strip()


def _bearer(authorization: str) -> str:
    """Lấy token từ header "Authorization: Bearer <token>"; sai dạng thì trả chuỗi rỗng."""
    scheme, _, value = authorization.partition(" ")
    return value.strip() if scheme.lower() == "bearer" else ""


def current_caller(authorization: str = Header(default="")) -> Caller:
    """
    Dependency của các endpoint /api/v1 (trừ /health).
        api_key     : kiểm tra RAG_API_KEY (nếu có đặt) như trước.
        app_session : bắt buộc token app hợp lệ, sai -> 401, CSDL app không trả lời -> 503.
    """
    if settings.api_auth_mode != "app_session":
        if settings.rag_api_key and authorization != f"Bearer {settings.rag_api_key}":
            raise HTTPException(401, "Sai hoặc thiếu API key")
        return Caller()
    token = _bearer(authorization)
    if not token:
        raise HTTPException(401, "Chưa đăng nhập: thiếu token", headers={"WWW-Authenticate": "Bearer"})
    try:
        user = resolve_token(token)
    except AuthUnavailable as e:
        raise HTTPException(503, f"Tạm thời không xác thực được: {e}") from None
    if user is None:
        raise HTTPException(401, "Phiên đăng nhập không hợp lệ hoặc đã hết hạn. Hãy đăng nhập lại.",
                            headers={"WWW-Authenticate": "Bearer"})
    return Caller(user)


def check_connection() -> str:
    """Dùng cho "chatbot check": thử kết nối + chạy câu tra với một mã băm rỗng."""
    lookup_session(b"\x00" * 32)
    return (f"{settings.app_auth_server}/{settings.app_auth_db} "
            f"(login {settings.app_auth_user or 'Windows'}, cách tra={settings.app_auth_method})")
