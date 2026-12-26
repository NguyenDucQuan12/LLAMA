"""
chat/store.py – Đọc / ghi hội thoại trong SQL Server (CSDL CHAT_DB_NAME, schema chat).

Bảng (tạo bằng scripts/sql/02_chat_db.sql):
    chat.Conversations : Id, UserId, Channel, Title, Summary, SummarizedTurns, TurnCount,
                         CreatedAt, LastActivityAt, IsActive, DisabledAt, DisabledReason
    chat.Messages      : Id, ConversationId, TurnNo, Role (user|assistant), Content, Meta (JSON), CreatedAt

Một "lượt" (turn) = 1 câu hỏi + 1 câu trả lời, cùng TurnNo.

Quyền: kết nối dưới user chatbot_app – chỉ SELECT/INSERT/UPDATE, bị DENY DELETE.
Vì vậy trong file này KHÔNG có (và không thể có) lệnh xoá: hết hạn thì chỉ
đặt IsActive = 0 (vô hiệu hoá), dữ liệu vẫn còn nguyên để tra cứu / kiểm tra.

Mọi câu lệnh dùng tham số (?) – không ghép chuỗi giá trị người dùng vào SQL.
"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timedelta

from chatbot.config import settings

log = logging.getLogger(__name__)

# Danh sách cột chọn cho mọi truy vấn Conversations; THỨ TỰ phải khớp chỉ số r[0]..r[11] trong ChatStore._conv
_CONV_COLS = ("Id, UserId, Channel, Title, Summary, SummarizedTurns, TurnCount, CreatedAt, LastActivityAt, "
              "IsActive, DisabledAt, DisabledReason")


class ChatStoreError(Exception):
    """Lỗi nghiệp vụ của kho hội thoại (API đổi thành mã HTTP tương ứng)."""

    status = 400


class ConversationNotFound(ChatStoreError):
    """Không có cuộc trò chuyện (hoặc mã sai định dạng) -> HTTP 404."""

    status = 404


class ConversationForbidden(ChatStoreError):
    """Cuộc trò chuyện của người khác -> HTTP 403 (chế độ app_session đổi thành 404 để không lộ sự tồn tại)."""

    status = 403


class ConversationDisabled(ChatStoreError):
    """Cuộc trò chuyện đã bị vô hiệu hoá -> HTTP 410."""

    status = 410        # "Gone": đã vô hiệu hoá (hết hạn hoặc bị tắt), không hỏi tiếp được


def normalize_id(conv_id: str) -> str:
    """Chuẩn hoá mã cuộc trò chuyện (GUID) – mã sai định dạng coi như không tồn tại."""
    try:
        return str(uuid.UUID(str(conv_id)))
    except (ValueError, TypeError, AttributeError):
        raise ConversationNotFound(f"Không có cuộc trò chuyện '{conv_id}'.") from None


def expires_at(conv: dict) -> datetime | None:
    """Thời điểm cuộc trò chuyện hết hạn theo CHAT_RETENTION_DAYS / CHAT_RETENTION_FROM (None = không hết hạn)."""
    days = settings.chat_retention_days
    if days <= 0:
        return None
    base = conv["created_at"] if settings.chat_retention_from == "created" else conv["last_activity_at"]
    return base + timedelta(days=days) if base else None


def retention_reason() -> str:
    """Lý do ghi vào DisabledReason khi vô hiệu hoá vì hết hạn lưu trữ."""
    basis = "tạo" if settings.chat_retention_from == "created" else "lần nhắn cuối"
    return f"Hết hạn lưu trữ ({settings.chat_retention_days} ngày kể từ {basis})"


class ChatStore:
    """
    Lớp truy cập chat.Conversations / chat.Messages. Mỗi thao tác mở một kết nối ngắn (không giữ kết nối
    lâu), chạy trong giao dịch riêng, lỗi thì rollback. Mã cuộc trò chuyện là GUID chữ thường.
    """

    def __init__(self) -> None:
        self.database = settings.chat_db_name

    # ------------------------------------------------------------------ #
    def _conn(self):
        """Mở kết nối tới CSDL chat (user chatbot_app, tắt autocommit để tự commit/rollback)."""
        from chatbot.sql.db import open_connection
        return open_connection(settings.chat_server, self.database, settings.chat_db_user,
                               settings.chat_db_password, autocommit=False, app="chatbot-chat")

    def _exec(self, sql: str, params: tuple = (), fetch: str = "") -> object:
        """Chạy một câu lệnh trong giao dịch riêng: fetch = "" | "one" | "all"."""
        conn = self._conn()
        try:
            cur = conn.cursor()
            cur.execute(sql, params)
            out = cur.fetchone() if fetch == "one" else cur.fetchall() if fetch == "all" else cur.rowcount
            conn.commit()
            return out
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    @staticmethod
    def _conv(r) -> dict:
        """Dòng SQL (theo thứ tự _CONV_COLS) -> dict cuộc trò chuyện, thêm expires_at tính từ cấu hình lưu trữ."""
        d = {"id": str(r[0]).lower(), "user_id": r[1], "channel": r[2], "title": r[3], "summary": r[4] or "",
             "summarized_turns": int(r[5]), "turn_count": int(r[6]), "created_at": r[7],
             "last_activity_at": r[8], "is_active": bool(r[9]), "disabled_at": r[10], "disabled_reason": r[11]}
        d["expires_at"] = expires_at(d)
        return d

    # ------------------------------------------------------------------ #
    def health(self) -> dict:
        """Kiểm tra kết nối + xác nhận login KHÔNG có quyền DELETE (HAS_PERMS_BY_NAME) - dùng cho "chatbot check"."""
        r = self._exec("SELECT USER_NAME(), HAS_PERMS_BY_NAME('chat.Messages', 'OBJECT', 'DELETE'), "
                       "(SELECT COUNT(*) FROM chat.Conversations WHERE IsActive = 1)", fetch="one")
        return {"db": f"{settings.chat_server}/{self.database}", "user": r[0],
                "xoá được": "CÓ (!)" if r[1] else "không", "đang hoạt động": int(r[2])}

    def create(self, user_id: str, title: str | None = None, channel: str = "api") -> dict:
        """Tạo cuộc trò chuyện mới cho user_id (cắt theo độ dài cột: user 128, kênh 30, tiêu đề 200). Trả dict."""
        cid = str(uuid.uuid4())
        self._exec("INSERT INTO chat.Conversations (Id, UserId, Channel, Title) VALUES (?, ?, ?, ?)",
                   (cid, user_id[:128], (channel or "api")[:30], (title or None) and title[:200]))
        return self.get(cid)

    def get(self, conv_id: str) -> dict:
        """Đọc một cuộc trò chuyện theo mã. Ném ConversationNotFound (404) nếu không có."""
        cid = normalize_id(conv_id)
        r = self._exec(f"SELECT {_CONV_COLS} FROM chat.Conversations WHERE Id = ?", (cid,), fetch="one")
        if not r:
            raise ConversationNotFound(f"Không có cuộc trò chuyện '{conv_id}'.")
        return self._conv(r)

    def list(self, user_id: str, include_disabled: bool = False, limit: int = 50) -> list[dict]:
        """Cuộc trò chuyện của một người, mới hoạt động nhất trước; limit bị kẹp trong 1..500."""
        sql = f"SELECT TOP (?) {_CONV_COLS} FROM chat.Conversations WHERE UserId = ?"
        if not include_disabled:
            sql += " AND IsActive = 1"
        sql += " ORDER BY LastActivityAt DESC"
        return [self._conv(r) for r in self._exec(sql, (max(1, min(500, limit)), user_id), fetch="all")]

    def list_all(self, include_disabled: bool = True, limit: int = 200, owner: str | None = None) -> list[dict]:
        """Mọi cuộc trò chuyện (của mọi người) – chỉ dùng cho chế độ admin xem toàn bộ."""
        sql = f"SELECT TOP (?) {_CONV_COLS} FROM chat.Conversations WHERE 1 = 1"
        params: list = [max(1, min(1000, limit))]
        if owner:
            sql += " AND UserId = ?"
            params.append(owner)
        if not include_disabled:
            sql += " AND IsActive = 1"
        sql += " ORDER BY LastActivityAt DESC"
        return [self._conv(r) for r in self._exec(sql, tuple(params), fetch="all")]

    def messages(self, conv_id: str, from_turn: int = 1, limit_turns: int | None = None) -> list[dict]:
        """Tin nhắn từ lượt from_turn trở đi (theo thứ tự). limit_turns: chỉ lấy N lượt CUỐI."""
        cid = normalize_id(conv_id)
        # Lấy N lượt cuối: TurnNo lớn hơn (lượt cuối - N). Sắp xếp: trong một lượt, câu hỏi (user) đứng trước trả lời.
        params: tuple = (cid, from_turn)
        sql = ("SELECT TurnNo, Role, Content, Meta, CreatedAt FROM chat.Messages "
               "WHERE ConversationId = ? AND TurnNo >= ?")
        if limit_turns:
            sql += " AND TurnNo > (SELECT MAX(TurnNo) FROM chat.Messages WHERE ConversationId = ?) - ?"
            params += (cid, limit_turns)
        sql += " ORDER BY TurnNo, CASE Role WHEN N'user' THEN 0 ELSE 1 END, Id"
        out = []
        # Meta là JSON text (nguồn, câu SQL, cảnh báo...) chỉ có ở tin trợ lý
        for turn, role, content, meta, ts in self._exec(sql, params, fetch="all"):
            out.append({"turn": int(turn), "role": role, "content": content,
                        "meta": json.loads(meta) if meta else {}, "created_at": ts})
        return out

    def add_turn(self, conv_id: str, question: str, answer: str, meta: dict) -> int:
        """
        Ghi 1 lượt (câu hỏi + câu trả lời) trong MỘT giao dịch. UPDLOCK khoá dòng
        cuộc trò chuyện để hai câu hỏi gửi cùng lúc không bị trùng số lượt.
        Trả về số lượt vừa ghi.
        """
        cid = normalize_id(conv_id)
        conn = self._conn()
        try:
            cur = conn.cursor()
            # UPDLOCK giữ khoá dòng đến lúc commit -> yêu cầu thứ hai phải chờ rồi mới đọc TurnCount mới
            cur.execute("SELECT TurnCount, Title FROM chat.Conversations WITH (UPDLOCK, ROWLOCK) WHERE Id = ?", (cid,))
            r = cur.fetchone()
            if not r:
                raise ConversationNotFound(f"Không có cuộc trò chuyện '{conv_id}'.")
            turn = int(r[0]) + 1
            meta_json = json.dumps(meta, ensure_ascii=False, default=str)
            cur.execute("INSERT INTO chat.Messages (ConversationId, TurnNo, Role, Content) VALUES (?, ?, N'user', ?)",
                        (cid, turn, question))
            cur.execute("INSERT INTO chat.Messages (ConversationId, TurnNo, Role, Content, Meta) "
                        "VALUES (?, ?, N'assistant', ?, ?)", (cid, turn, answer, meta_json))
            title = r[1] or " ".join(question.split())[:80]     # chưa có tiêu đề -> lấy câu hỏi đầu
            cur.execute("UPDATE chat.Conversations SET TurnCount = ?, LastActivityAt = SYSDATETIME(), Title = ? "
                        "WHERE Id = ?", (turn, title, cid))
            conn.commit()
            return turn
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def set_summary(self, conv_id: str, summary: str, summarized_turns: int) -> None:
        """Lưu bản tóm tắt mới; summarized_turns = số lượt đầu đã được gộp vào tóm tắt."""
        self._exec("UPDATE chat.Conversations SET Summary = ?, SummarizedTurns = ? WHERE Id = ?",
                   (summary, summarized_turns, normalize_id(conv_id)))

    def set_title(self, conv_id: str, title: str) -> dict:
        """Đổi tiêu đề (cắt 200 ký tự), trả cuộc trò chuyện sau khi đổi."""
        self._exec("UPDATE chat.Conversations SET Title = ? WHERE Id = ?", (title[:200], normalize_id(conv_id)))
        return self.get(conv_id)

    def disable(self, conv_id: str, reason: str) -> dict:
        """Vô hiệu hoá (KHÔNG xoá): không hỏi tiếp được, không hiện trong danh sách mặc định."""
        self._exec("UPDATE chat.Conversations SET IsActive = 0, DisabledAt = SYSDATETIME(), DisabledReason = ? "
                   "WHERE Id = ? AND IsActive = 1", (reason[:200], normalize_id(conv_id)))      # AND IsActive = 1: gọi lại không ghi đè lý do cũ
        return self.get(conv_id)

    def sweep_expired(self) -> int:
        """Vô hiệu hoá mọi cuộc trò chuyện đã quá CHAT_RETENTION_DAYS. Trả về số cuộc bị vô hiệu hoá."""
        days = settings.chat_retention_days
        if days <= 0:
            return 0
        # Tên cột lấy từ danh sách cố định (không phải dữ liệu người dùng) nên ghép vào được
        col = "CreatedAt" if settings.chat_retention_from == "created" else "LastActivityAt"
        # DATEADD(day, -?, ...) = mốc thời gian cách đây `days` ngày; cuộc nào cũ hơn mốc thì hết hạn
        n = self._exec(f"UPDATE chat.Conversations SET IsActive = 0, DisabledAt = SYSDATETIME(), DisabledReason = ? "
                       f"WHERE IsActive = 1 AND {col} < DATEADD(day, -?, SYSDATETIME())",
                       (retention_reason(), days))
        if n:
            log.info("Đã vô hiệu hoá %d cuộc trò chuyện hết hạn (%d ngày)", n, days)
        return int(n or 0)
