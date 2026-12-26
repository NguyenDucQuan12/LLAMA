"""
Kiểm thử xác thực REST API bằng token của app desktop (api/auth.py) và việc
mỗi người chỉ thấy cuộc trò chuyện của mình.

Không cần SQL Server / Qdrant / Strata:
    - tra token trong CSDL app được thay bằng một dict giả (monkeypatch lookup_session)
    - kho hội thoại là FakeStore trong bộ nhớ, QAEngine là FakeEngine trả lời cố định

Chạy:  .venv\\Scripts\\python -m pytest -q tests\\test_api_auth.py
"""

from __future__ import annotations

import uuid
from datetime import datetime

import pytest
from fastapi.testclient import TestClient

import chatbot.api.auth as auth
import chatbot.api.rest as rest
from chatbot.api.auth import AppUser, token_hash
from chatbot.chat.service import ConversationService
from chatbot.chat.store import ConversationNotFound, normalize_id
from chatbot.config import settings
from chatbot.query.answer import Answer

TOKEN_A = "token-cua-an-" + "x" * 30
TOKEN_B = "token-cua-binh-" + "y" * 30
USERS = {
    token_hash(TOKEN_A): AppUser("U0001", "an@example.com", "An", "User"),
    token_hash(TOKEN_B): AppUser("U0002", "binh@example.com", "Bình", "Admin"),
}


# --------------------------------------------------------------------------- #
# Đồ giả
# --------------------------------------------------------------------------- #
class FakeStore:
    """Kho hội thoại trong bộ nhớ, cùng giao diện với ChatStore (phần service dùng)."""

    def __init__(self):
        self.convs: dict[str, dict] = {}
        self.msgs: dict[str, list[dict]] = {}

    def create(self, user_id, title=None, channel="api"):
        cid = str(uuid.uuid4())
        now = datetime.now()
        self.convs[cid] = {"id": cid, "user_id": user_id, "channel": channel, "title": title, "summary": "",
                           "summarized_turns": 0, "turn_count": 0, "created_at": now, "last_activity_at": now,
                           "is_active": True, "disabled_at": None, "disabled_reason": None, "expires_at": None}
        self.msgs[cid] = []
        return dict(self.convs[cid])

    def get(self, conv_id):
        cid = normalize_id(conv_id)
        if cid not in self.convs:
            raise ConversationNotFound("Không có")
        return dict(self.convs[cid])

    def list(self, user_id, include_disabled=False, limit=50):
        return [dict(c) for c in self.convs.values()
                if c["user_id"] == user_id and (include_disabled or c["is_active"])][:limit]

    def messages(self, conv_id, from_turn=1, limit_turns=None):
        return [m for m in self.msgs[conv_id] if m["turn"] >= from_turn]

    def add_turn(self, cid, question, answer, meta):
        c = self.convs[cid]
        c["turn_count"] += 1
        t = c["turn_count"]
        now = datetime.now()
        self.msgs[cid] += [{"turn": t, "role": "user", "content": question, "created_at": now, "meta": None},
                           {"turn": t, "role": "assistant", "content": answer, "created_at": now, "meta": meta}]
        return t

    def set_title(self, cid, title):
        self.convs[cid]["title"] = title
        return dict(self.convs[cid])

    def disable(self, cid, reason):
        self.convs[cid].update(is_active=False, disabled_reason=reason)
        return dict(self.convs[cid])

    def sweep_expired(self):
        return 0

    def list_all(self, include_disabled=True, limit=200, owner=None):
        return [dict(c) for c in self.convs.values()
                if (owner is None or c["user_id"] == owner) and (include_disabled or c["is_active"])][:limit]


class FakeEngine:
    llm = None

    def run(self, question, departments=None, history=None, session="", summary=""):
        yield "status", "Đang tìm..."
        yield "text", "Trả lời: " + question
        yield "done", Answer(question=question, text="Trả lời: " + question)


@pytest.fixture()
def client(monkeypatch):
    svc = ConversationService(engine=FakeEngine(), store=FakeStore())
    monkeypatch.setattr(settings, "api_auth_mode", "app_session")
    monkeypatch.setattr(settings, "chat_store_enabled", True)
    monkeypatch.setattr(settings, "chat_summary_enabled", False)
    monkeypatch.setattr(settings, "rag_api_key", "")
    monkeypatch.setattr(settings, "app_auth_cache_seconds", 60)
    monkeypatch.setattr(settings, "chat_admin_view", False)
    monkeypatch.setattr(settings, "chat_admin_privileges", "Admin")
    calls = []

    def fake_lookup(hashed):
        calls.append(hashed)
        return USERS.get(hashed)

    monkeypatch.setattr(auth, "lookup_session", fake_lookup)
    monkeypatch.setattr(rest, "_svc", lambda: svc)
    monkeypatch.setattr(rest, "engine", lambda: FakeEngine())
    auth.clear_cache()
    from chatbot.api.server import app
    c = TestClient(app)
    c.lookups = calls
    yield c
    auth.clear_cache()


def _h(token):
    return {"Authorization": f"Bearer {token}"}


# --------------------------------------------------------------------------- #
# Xác thực
# --------------------------------------------------------------------------- #
def test_token_hash_matches_desktop_app():
    """App desktop lưu hashlib.sha256(token.encode()).digest() -> 32 byte."""
    import hashlib
    assert token_hash("abc") == hashlib.sha256(b"abc").digest() and len(token_hash("abc")) == 32


def test_missing_or_bad_token_is_401(client):
    assert client.get("/api/v1/conversations").status_code == 401
    assert client.get("/api/v1/conversations", headers=_h("sai")).status_code == 401
    assert client.post("/api/v1/ask", json={"question": "hi"}).status_code == 401
    assert client.get("/api/v1/health").status_code == 200          # health không cần đăng nhập


def test_me_returns_owner(client):
    r = client.get("/api/v1/me", headers=_h(TOKEN_A))
    assert r.status_code == 200
    assert r.json()["user"]["owner"] == "app:U0001" and r.json()["mode"] == "app_session"


def test_db_unreachable_is_503(client, monkeypatch):
    def boom(_h):
        raise auth.AuthUnavailable("mất mạng")
    monkeypatch.setattr(auth, "lookup_session", boom)
    assert client.get("/api/v1/me", headers=_h(TOKEN_A)).status_code == 503


def test_lookup_is_cached(client):
    for _ in range(3):
        assert client.get("/api/v1/me", headers=_h(TOKEN_A)).status_code == 200
    assert len(client.lookups) == 1                                   # chỉ hỏi CSDL app 1 lần


# --------------------------------------------------------------------------- #
# Mỗi người chỉ thấy cuộc trò chuyện của mình
# --------------------------------------------------------------------------- #
def test_owner_comes_from_token_not_from_client(client):
    # An cố khai user_id của Bình -> bị bỏ qua, cuộc trò chuyện vẫn là của An
    r = client.post("/api/v1/conversations", headers=_h(TOKEN_A), json={"user_id": "app:U0002", "title": "x"})
    assert r.status_code == 201 and r.json()["user_id"] == "app:U0001"
    # Bình liệt kê (kể cả cố truyền user_id của An) -> không thấy gì
    r = client.get("/api/v1/conversations", params={"user_id": "app:U0001"}, headers=_h(TOKEN_B))
    assert r.json()["count"] == 0
    assert client.get("/api/v1/conversations", headers=_h(TOKEN_A)).json()["count"] == 1


def test_other_users_conversation_is_404(client):
    cid = client.post("/api/v1/conversations", headers=_h(TOKEN_A), json={}).json()["id"]
    for method, url, body in [
        ("get", f"/api/v1/conversations/{cid}", None),
        ("post", f"/api/v1/conversations/{cid}/messages", {"question": "q"}),
        ("patch", f"/api/v1/conversations/{cid}", {"title": "chiếm"}),
        ("post", f"/api/v1/conversations/{cid}/disable", {}),
    ]:
        r = client.request(method.upper(), url, headers=_h(TOKEN_B), json=body)
        assert r.status_code == 404, (method, url, r.status_code)
    # Chủ thật vẫn dùng bình thường
    r = client.post(f"/api/v1/conversations/{cid}/messages", headers=_h(TOKEN_A), json={"question": "q"})
    assert r.status_code == 200 and r.json()["answer"] == "Trả lời: q" and r.json()["turn"] == 1
    r = client.get(f"/api/v1/conversations/{cid}", headers=_h(TOKEN_A))
    assert r.status_code == 200 and len(r.json()["messages"]) == 2


def test_stream_message(client):
    cid = client.post("/api/v1/conversations", headers=_h(TOKEN_A), json={}).json()["id"]
    r = client.post(f"/api/v1/conversations/{cid}/messages", headers=_h(TOKEN_A),
                    json={"question": "q", "stream": True})
    assert r.status_code == 200 and "event: delta" in r.text and "event: done" in r.text


@pytest.mark.parametrize("spec_version", ["2.3", "2.4"])      # 2 cách Starlette nhận biết client đã ngắt
def test_client_disconnect_releases_the_conversation(client, monkeypatch, spec_version):
    """
    Bấm Dừng / mất mạng giữa câu trả lời: khoá hội thoại phải được nhả NGAY (không đợi bộ dọn rác của
    Python), nếu không câu hỏi kế tiếp trong cùng cuộc trò chuyện sẽ chờ mãi. Lượt dở không được lưu.
    Gọi thẳng ứng dụng ASGI vì TestClient không giả lập được việc ngắt kết nối giữa chừng.
    """
    import gc
    import json

    import anyio

    class SlowEngine(FakeEngine):
        def run(self, question, departments=None, **_kwargs):
            for i in range(500):
                yield "text", "x" * (i + 1)
            yield "done", Answer(question=question, text="xong")

    svc = rest._svc()
    monkeypatch.setattr(svc, "engine", SlowEngine())
    cid = svc.create("app:U0001")["id"]
    body = json.dumps({"question": "q", "stream": True}).encode()
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": spec_version}, "http_version": "1.1",
             "method": "POST", "scheme": "http", "path": f"/api/v1/conversations/{cid}/messages", "raw_path": b"",
             "query_string": b"", "root_path": "", "client": ("127.0.0.1", 1), "server": ("127.0.0.1", 8090),
             "headers": [(b"authorization", f"Bearer {TOKEN_A}".encode()), (b"content-type", b"application/json"),
                         (b"content-length", str(len(body)).encode())]}

    async def run():
        gone, chunks, requests = anyio.Event(), [], [{"type": "http.request", "body": body, "more_body": False}]

        async def send(message):
            if message["type"] == "http.response.body" and message.get("body"):
                chunks.append(message)
                if len(chunks) >= 3:
                    gone.set()
                    if spec_version == "2.4":
                        raise OSError("client đã đóng kết nối")

        async def receive():
            if requests:
                return requests.pop()
            await gone.wait()
            return {"type": "http.disconnect"}

        with anyio.fail_after(10):
            try:
                await client.app(scope, receive, send)
            except Exception as e:  # noqa: BLE001 – 2.4: Starlette báo ClientDisconnect lên server, giữ lại như uvicorn
                errors.append(e)
        assert len(chunks) >= 3                                # đã thật sự đang stream dở
        locked.append(svc._lock(cid).locked())

    errors, locked = [], []
    gc.collect()
    gc.disable()
    try:
        anyio.run(run)
    finally:
        gc.enable()
    assert locked == [False]
    assert svc.store.get(cid)["turn_count"] == 0


# --------------------------------------------------------------------------- #
# Chế độ cũ (api_key): user_id bắt buộc – không còn lỗ "bỏ trống user_id là xem được hết"
# --------------------------------------------------------------------------- #
def test_api_key_mode_requires_user_id(client, monkeypatch):
    monkeypatch.setattr(settings, "api_auth_mode", "api_key")
    monkeypatch.setattr(settings, "rag_api_key", "k")
    assert client.get("/api/v1/conversations", headers=_h("sai")).status_code == 401
    cid = client.post("/api/v1/conversations", headers=_h("k"), json={"user_id": "nv01"}).json()["id"]
    assert client.get(f"/api/v1/conversations/{cid}", headers=_h("k")).status_code == 400   # thiếu user_id
    assert client.get(f"/api/v1/conversations/{cid}", params={"user_id": "nv02"},
                      headers=_h("k")).status_code == 403
    assert client.get(f"/api/v1/conversations/{cid}", params={"user_id": "nv01"},
                      headers=_h("k")).status_code == 200


def test_auth_connection_disables_odbc_pooling(monkeypatch):
    """
    Lỗi thật 17/12/2026: tra token là kết nối ODBC đầu tiên của API, lúc đó pooling còn bật
    -> kết nối "EXECUTE AS" của kho hội thoại bị dùng lại -> SQL Server huỷ (596/18059).
    Kết nối tra token phải tắt pooling TRƯỚC khi gọi pyodbc.connect.
    """
    import pyodbc
    seen = []

    class _Conn:
        timeout = 0

    def fake_connect(*_a, **_k):
        seen.append(pyodbc.pooling)
        return _Conn()

    monkeypatch.setattr(pyodbc, "pooling", True)
    monkeypatch.setattr(pyodbc, "connect", fake_connect)
    monkeypatch.setattr(settings, "app_auth_server", "srv")
    monkeypatch.setattr(settings, "app_auth_db", "db")
    auth._connect()
    assert seen == [False]


def test_procedure_invalid_code_detected():
    """Thông báo ODBC khi procedure THROW 52000 -> nhận ra mã 52000 (token sai, không phải mất kết nối)."""
    e = Exception("42000", "[42000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]"
                           "Phiên đăng nhập không hợp lệ hoặc đã hết hạn. (52000) (SQLExecDirectW)")
    assert auth._sql_error_number(e) in auth.SESSION_INVALID_CODES
    assert auth._sql_error_number(Exception("08001", "[08001] không kết nối được")) is None


# --------------------------------------------------------------------------- #
# Tra token bằng procedure (APP_AUTH_METHOD=procedure)
# --------------------------------------------------------------------------- #
class _FailingCursor:
    """Con trỏ giả: ghi lại câu lệnh rồi ném lỗi ODBC (hoặc trả một dòng)."""

    def __init__(self, error=None, row=None):
        self.error, self.row, self.executed = error, row, []
        self.description = [("UserId",), ("Email",), ("UserName",), ("Privilege",), ("ExpiresAt",)]

    def execute(self, sql, *params):
        self.executed.append((sql, params))
        if self.error is not None:
            raise self.error

    def fetchone(self):
        return self.row


class _FakeConnection:
    def __init__(self, cursor):
        self._cursor, self.closed = cursor, False

    def cursor(self):
        return self._cursor

    def close(self):
        self.closed = True


def _odbc_error(number, text):
    import pyodbc
    return pyodbc.ProgrammingError("42000", f"[42000] [Microsoft][ODBC Driver 18 for SQL Server][SQL Server]{text} "
                                            f"({number}) (SQLExecDirectW)")


def test_procedure_is_the_default_method():
    from chatbot.config import Settings
    assert Settings.model_fields["app_auth_method"].default == "procedure"


def test_lookup_calls_the_procedure(monkeypatch):
    """APP_AUTH_METHOD=procedure: chỉ EXEC procedure, không SELECT bảng của app."""
    monkeypatch.setattr(settings, "app_auth_method", "procedure")
    cursor = _FailingCursor(row=("U0001 ", "an@example.com", "An", "User", datetime.now()))
    conn = _FakeConnection(cursor)
    monkeypatch.setattr(auth, "_connect", lambda: conn)
    assert auth.lookup_session(b"\x01" * 32) == AppUser("U0001", "an@example.com", "An", "User")
    sql, params = cursor.executed[0]
    assert "EXEC dbo.usp_Chatbot_ResolveSession @TokenHash = ?" in sql and "SELECT" not in sql
    assert params == (b"\x01" * 32,) and conn.closed


@pytest.mark.parametrize("number, text, expected", [
    (2812, "Could not find stored procedure 'dbo.usp_Chatbot_ResolveSession'.", "41_proc_chatbot_resolve_session.sql"),
    (229, "The EXECUTE permission was denied on the object 'usp_Chatbot_ResolveSession'.", "03_app_auth_login.sql"),
    (1205, "Transaction was deadlocked.", "Không tra được phiên đăng nhập"),
])
def test_setup_errors_say_what_to_run(monkeypatch, number, text, expected):
    """Thiếu procedure / thiếu quyền -> thông báo chỉ rõ script cần chạy, không phải lỗi chung chung."""
    monkeypatch.setattr(settings, "app_auth_method", "procedure")
    conn = _FakeConnection(_FailingCursor(error=_odbc_error(number, text)))
    monkeypatch.setattr(auth, "_connect", lambda: conn)
    with pytest.raises(auth.AuthUnavailable) as caught:
        auth.lookup_session(b"\x01" * 32)
    assert expected in str(caught.value) and conn.closed


def test_procedure_reports_invalid_token_as_not_logged_in(monkeypatch):
    monkeypatch.setattr(settings, "app_auth_method", "procedure")
    monkeypatch.setattr(auth, "_connect", lambda: _FakeConnection(
        _FailingCursor(error=_odbc_error(52000, "Phiên đăng nhập không hợp lệ hoặc đã hết hạn."))))
    assert auth.lookup_session(b"\x01" * 32) is None


# --------------------------------------------------------------------------- #
# Admin xem toàn bộ (CHAT_ADMIN_VIEW) – Bình là Admin, An là User
# --------------------------------------------------------------------------- #
def test_admin_view_disabled_hides_endpoints(client):
    client.post("/api/v1/conversations", headers=_h(TOKEN_A), json={})
    assert client.get("/api/v1/me", headers=_h(TOKEN_B)).json()["admin_view"] is False
    assert client.get("/api/v1/admin/conversations", headers=_h(TOKEN_B)).status_code == 404


def test_admin_view_enabled(client, monkeypatch):
    monkeypatch.setattr(settings, "chat_admin_view", True)
    cid = client.post("/api/v1/conversations", headers=_h(TOKEN_A), json={"title": "của An"}).json()["id"]
    client.post(f"/api/v1/conversations/{cid}/messages", headers=_h(TOKEN_A), json={"question": "q"})
    assert client.get("/api/v1/me", headers=_h(TOKEN_B)).json()["admin_view"] is True
    assert client.get("/api/v1/me", headers=_h(TOKEN_A)).json()["admin_view"] is False

    r = client.get("/api/v1/admin/conversations", headers=_h(TOKEN_B))
    assert r.status_code == 200 and [c["user_id"] for c in r.json()["items"]] == ["app:U0001"]
    r = client.get(f"/api/v1/admin/conversations/{cid}", headers=_h(TOKEN_B))
    assert r.status_code == 200 and len(r.json()["messages"]) == 2
    # Chỉ đọc: admin vẫn KHÔNG hỏi tiếp / đổi tên được trong cuộc của người khác
    assert client.post(f"/api/v1/conversations/{cid}/messages", headers=_h(TOKEN_B),
                       json={"question": "chen"}).status_code == 404
    # Người không phải Admin -> như thể không có endpoint
    assert client.get("/api/v1/admin/conversations", headers=_h(TOKEN_A)).status_code == 404
    assert client.get(f"/api/v1/admin/conversations/{cid}", headers=_h(TOKEN_A)).status_code == 404


def test_admin_privilege_list_is_case_insensitive(client, monkeypatch):
    monkeypatch.setattr(settings, "chat_admin_view", True)
    monkeypatch.setattr(settings, "chat_admin_privileges", " admin , SuperAdmin ")
    assert client.get("/api/v1/me", headers=_h(TOKEN_B)).json()["admin_view"] is True
