"""
api/rest.py – REST API để TÍCH HỢP chatbot vào chương trình khác (web, app C#, Python...).

Chạy cùng lệnh:   chatbot api --host 0.0.0.0 --port 8090
Tài liệu tự sinh (thử trực tiếp trên trình duyệt):  http://<máy>:8090/docs

Xác thực (API_AUTH_MODE trong .env, xem api/auth.py):

  api_key (mặc định) – cho chương trình phía server đã tin cậy:
      nếu .env có RAG_API_KEY -> mọi lệnh gọi (trừ /api/v1/health) phải có
      header "Authorization: Bearer <RAG_API_KEY>". Chương trình tự biết ai đang
      dùng và truyền user_id (BẮT BUỘC); API chỉ cho người đó xem / hỏi tiếp
      cuộc trò chuyện của chính họ (sai -> 403).

  app_session – cho app desktop, mỗi người dùng tự gọi:
      header "Authorization: Bearer <token đăng nhập của app desktop>".
      API tra token trong CSDL của app -> biết UserId. user_id client gửi lên
      bị BỎ QUA; cuộc trò chuyện của người khác trả 404 (không lộ là có tồn tại).
      Token sai / hết hạn / đã đăng xuất -> 401. CSDL app không trả lời -> 503.

Endpoint:
    GET    /api/v1/health                              trạng thái dịch vụ
    GET    /api/v1/me                                  ai đang gọi (kiểm tra token)
    GET    /api/v1/admin/conversations                 [admin, CHAT_ADMIN_VIEW=true] mọi cuộc trò chuyện
    GET    /api/v1/admin/conversations/{id}            [admin, CHAT_ADMIN_VIEW=true] xem (chỉ đọc)
    POST   /api/v1/ask                                 hỏi một câu, KHÔNG lưu (tự gửi history nếu cần)
    POST   /api/v1/conversations                       tạo cuộc trò chuyện mới cho user_id
    GET    /api/v1/conversations?user_id=...           danh sách cuộc trò chuyện của người dùng
    GET    /api/v1/conversations/{id}?user_id=...      thông tin + toàn bộ tin nhắn
    POST   /api/v1/conversations/{id}/messages         hỏi tiếp trong cuộc trò chuyện (có lưu, có nhớ)
    PATCH  /api/v1/conversations/{id}                  đổi tiêu đề
    POST   /api/v1/conversations/{id}/disable          vô hiệu hoá (không xoá)
    POST   /api/v1/maintenance/sweep                   vô hiệu hoá ngay các cuộc trò chuyện hết hạn

Stream ("stream": true): trả về Server-Sent Events, mỗi sự kiện có dạng
    event: <loại>\ndata: <JSON>\n\n
    status : {"text": "Đang tìm trong tài liệu..."}      (trạng thái, không phải câu trả lời)
    delta  : {"text": "mẩu chữ mới"}                      (nối vào câu trả lời đang hiện)
    reset  : {"text": "toàn bộ chữ"}                      (hiếm: model viết lại từ đầu -> thay toàn bộ)
    done   : {... giống kết quả không stream ...}
    error  : {"status": 500, "detail": "..."}

Câu SQL KHÔNG bao giờ có trong kết quả, trừ khi DEV_MODE=true (khi đó nguồn
loại "database" có thêm trường "sql", và có thêm "debug").
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from datetime import datetime

import anyio
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from chatbot.api.auth import Caller, current_caller
from chatbot.api.deps import engine
from chatbot.config import settings
from chatbot.index.store import CollectionMissingError
from chatbot.query.answer import Answer, sources_to_dicts

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1", tags=["Tích hợp (REST)"])
Who = Depends(current_caller)     # mọi endpoint (trừ /health) phải biết ai đang gọi


# --------------------------------------------------------------------------- #
# Dữ liệu vào
# --------------------------------------------------------------------------- #
class AskRequest(BaseModel):
    """Nội dung gọi POST /ask: câu hỏi + (tuỳ chọn) lịch sử do chương trình gọi tự quản lý."""

    question: str = Field(min_length=1, description="câu hỏi")
    history: list[dict] = Field(default_factory=list,
                                description='các lượt trước: [{"role": "user"|"assistant", "content": "..."}]')
    departments: list[str] | None = Field(default=None, description="chỉ tìm trong các thư mục cấp 1 này")
    stream: bool = False


class ConversationCreate(BaseModel):
    """Nội dung tạo cuộc trò chuyện mới."""

    user_id: str | None = Field(default=None, max_length=128,
                                description="api_key: bắt buộc (mã người dùng); app_session: bỏ qua, lấy từ token")
    title: str | None = Field(default=None, max_length=200)
    channel: str = Field(default="api", max_length=30, description="nguồn tạo: api, web, app...")


class MessageRequest(BaseModel):
    """Nội dung hỏi tiếp trong một cuộc trò chuyện đã lưu."""

    question: str = Field(min_length=1)
    user_id: str | None = Field(default=None, description="api_key: bắt buộc; app_session: bỏ qua")
    departments: list[str] | None = None
    stream: bool = False


class RenameRequest(BaseModel):
    """Nội dung đổi tiêu đề cuộc trò chuyện."""

    title: str = Field(min_length=1, max_length=200)
    user_id: str | None = None


class DisableRequest(BaseModel):
    """Nội dung vô hiệu hoá cuộc trò chuyện (lý do được lưu lại)."""

    user_id: str | None = None
    reason: str = Field(default="Người dùng tắt", max_length=200)


# --------------------------------------------------------------------------- #
# Dữ liệu ra
# --------------------------------------------------------------------------- #
def _iso(v):
    """datetime -> chuỗi ISO 8601 (đến giây) để JSON hoá; giá trị khác giữ nguyên."""
    return v.isoformat(timespec="seconds") if isinstance(v, datetime) else v


def conversation_json(conv: dict) -> dict:
    """Thông tin một cuộc trò chuyện (dict từ ChatStore) -> dict JSON được (đổi mọi datetime sang chuỗi)."""
    return {k: _iso(v) for k, v in conv.items()}


def answer_json(ans: Answer) -> dict:
    """Kết quả một câu hỏi. Ẩn SQL/chi tiết kỹ thuật trừ khi DEV_MODE=true."""
    out = {
        "answer": ans.text,
        "sources": sources_to_dicts(ans),
        "cited": ans.cited,
        "warnings": ans.warnings,
        "sql_queries": ans.sql_queries,
        "sql_limit_reached": ans.sql_limit_hit,
        "conversation_id": ans.conversation_id or None,
        "turn": ans.turn or None,
    }
    if settings.dev_mode:
        out["debug"] = {"trace_id": ans.trace_id, "standalone_question": ans.standalone,
                        "history_turns": ans.history_turns, "used_summary": ans.used_summary,
                        "timings": {k: round(v, 2) for k, v in ans.timings.items()}}
    return out


def message_json(m: dict) -> dict:
    """
    Một tin nhắn đã lưu -> JSON trả cho client. Tin trợ lý kèm nguồn + cảnh báo lấy từ cột Meta;
    câu SQL và "debug" chỉ hiện khi DEV_MODE=true.
    """
    meta = m.get("meta") or {}
    d = {"turn": m["turn"], "role": m["role"], "content": m["content"], "created_at": _iso(m["created_at"])}
    if m["role"] == "assistant":
        srcs = meta.get("sources") or []
        if not settings.dev_mode:      # lọc bỏ trường "sql" khỏi nguồn (không lộ câu SQL cho người dùng thường)
            srcs = [{k: v for k, v in s.items() if k != "sql"} for s in srcs]
        d["sources"] = srcs
        d["warnings"] = meta.get("warnings") or []
        if settings.dev_mode:
            d["debug"] = {"trace_id": meta.get("trace_id"), "sql": meta.get("sql"),
                          "standalone_question": meta.get("standalone")}
    return d


def _sse(event: str, data: dict) -> str:
    """Đóng gói một sự kiện Server-Sent Events: "event: ...\ndata: <JSON>\n\n" (ensure_ascii=False để giữ tiếng Việt)."""
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


class EventStream(StreamingResponse):
    """
    StreamingResponse cho SSE, LUÔN đóng generator khi kết thúc – kể cả khi client ngắt giữa chừng
    (bấm Dừng, đóng app, mất mạng).

    Starlette chỉ thôi đọc chứ không đóng generator. Generator bị bỏ lửng vẫn giữ khoá của cuộc trò
    chuyện (ConversationService.ask_stream) và kết nối tới LLM, nên câu hỏi kế tiếp trong cùng cuộc
    trò chuyện sẽ chờ mãi.
    """

    def __init__(self, events: Iterator[str]):
        super().__init__(events, media_type="text/event-stream")
        self._events = events

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            # Tới đây không còn luồng nào đang chạy generator. shield: yêu cầu đã bị huỷ vẫn phải dọn xong.
            with anyio.CancelScope(shield=True):
                await anyio.to_thread.run_sync(self._events.close)


def _stream(events: Iterator[tuple[str, object]]) -> Iterator[str]:
    """Đổi sự kiện của QAEngine (status / text toàn bộ / done) thành SSE delta."""
    current = ""      # toàn bộ chữ đã gửi cho client, dùng để tính phần mới (delta)
    try:
        for kind, value in events:
            if kind == "status" and value:
                yield _sse("status", {"text": value})
            elif kind == "text" and value:
                # QAEngine gửi TOÀN BỘ chữ hiện có mỗi lần -> chỉ gửi phần đuôi mới. Nếu chữ không còn
                # bắt đầu bằng phần đã gửi (model viết lại) thì gửi "reset" để client thay toàn bộ.
                if value.startswith(current):
                    if len(value) > len(current):
                        yield _sse("delta", {"text": value[len(current):]})
                else:
                    yield _sse("reset", {"text": value})
                current = value
            elif kind == "done":
                yield _sse("done", answer_json(value))
    except Exception as e:  # noqa: BLE001 – đã gửi header 200 rồi, báo lỗi bằng sự kiện
        if isinstance(e, CollectionMissingError):
            log.error("Lỗi khi stream câu trả lời: %s", e)   # lỗi cấu hình: một dòng là đủ
        else:
            log.exception("Lỗi khi stream câu trả lời")
        yield _sse("error", {"status": getattr(e, "status", 500), "detail": f"{e.__class__.__name__}: {e}"})
    finally:
        close = getattr(events, "close", None)     # client ngắt giữa chừng: nhả khoá hội thoại + kết nối LLM ngay
        if close is not None:
            close()


def _svc():
    """Dịch vụ hội thoại; 503 nếu chưa bật lưu hội thoại."""
    if not settings.chat_store_enabled:
        raise HTTPException(503, "Chưa bật lưu hội thoại (CHAT_STORE_ENABLED=false).")
    from chatbot.chat.service import service
    return service(engine())


# --------------------------------------------------------------------------- #
# Endpoint
# --------------------------------------------------------------------------- #
@router.get("/health", summary="Trạng thái dịch vụ (không cần khoá)")
def health():
    """Kiểm tra dịch vụ còn sống + vài cấu hình đang bật. Không cần khoá. Luôn trả 200."""
    return {"ok": True, "collection": settings.collection_name, "chat_store": settings.chat_store_enabled,
            "sql": settings.sql_enabled, "dev_mode": settings.dev_mode,
            "memory_turns": settings.memory_max_turns, "retention_days": settings.chat_retention_days}


@router.get("/me", summary="Ai đang gọi API (kiểm tra token)")
def me(caller: Caller = Who):
    """
    Cho biết chế độ xác thực và (với app_session) người đang gọi: user_id, email, quyền, mã chủ hội thoại.
    Dùng để kiểm tra token còn hiệu lực. Lỗi: 401 token sai/hết hạn, 503 không tra được CSDL app.
    """
    u = caller.user
    if u is None:
        return {"mode": "api_key", "user": None}
    return {"mode": "app_session", "admin_view": u.can_view_all,
            "user": {"user_id": u.user_id, "email": u.email, "name": u.name,
                     "privilege": u.privilege, "owner": u.owner}}


# --------------------------------------------------------------------------- #
# Chế độ admin xem toàn bộ (CHỈ ĐỂ KIỂM THỬ – bật bằng CHAT_ADMIN_VIEW=true)
# --------------------------------------------------------------------------- #
def _admin(caller: Caller) -> Caller:
    """Không đủ điều kiện -> 404 như thể endpoint không tồn tại (không lộ tính năng)."""
    if caller.user is None or not caller.user.can_view_all:
        raise HTTPException(404, "Not Found")
    return caller


@router.get("/admin/conversations", summary="[Admin, chỉ để kiểm thử] Mọi cuộc trò chuyện")
def admin_list_conversations(include_disabled: bool = True, owner: str | None = None,
                             limit: int = Query(default=200, ge=1, le=1000), caller: Caller = Who):
    """
    Chỉ để kiểm thử: liệt kê cuộc trò chuyện của MỌI người (lọc theo owner nếu có). Cần CHAT_ADMIN_VIEW=true
    và quyền nằm trong CHAT_ADMIN_PRIVILEGES; không đủ điều kiện -> 404. Mỗi lần xem đều ghi log cảnh báo.
    """
    u = _admin(caller).user
    items = _svc().list_all(include_disabled, limit, owner)
    log.warning("ADMIN %s (%s) xem danh sách mọi cuộc trò chuyện (owner=%s, %d cuộc)",
                u.user_id, u.email, owner or "*", len(items))
    return {"items": [conversation_json(c) for c in items], "count": len(items)}


@router.get("/admin/conversations/{conversation_id}", summary="[Admin, chỉ để kiểm thử] Xem một cuộc trò chuyện")
def admin_get_conversation(conversation_id: str, last_turns: int | None = Query(default=None, ge=1),
                           caller: Caller = Who):
    """Chỉ để kiểm thử: xem (chỉ đọc) một cuộc trò chuyện của bất kỳ ai. Không đủ quyền admin -> 404."""
    u = _admin(caller).user
    conv, msgs = _svc().history(conversation_id, None, last_turns)      # None = không kiểm tra chủ
    log.warning("ADMIN %s (%s) xem cuộc trò chuyện %s của %s", u.user_id, u.email, conv["id"], conv["user_id"])
    return {"conversation": conversation_json(conv), "messages": [message_json(m) for m in msgs]}


@router.post("/ask", summary="Hỏi một câu (không lưu hội thoại)")
def ask(req: AskRequest, _caller: Caller = Who):
    """
    Hỏi một câu độc lập, KHÔNG lưu gì vào CSDL; muốn có ngữ cảnh thì tự gửi "history".
    stream=true -> trả SSE (status/delta/reset/done/error), ngược lại trả JSON đầy đủ.
    """
    events = engine().run(req.question, req.departments, history=req.history, session="api-v1")
    if req.stream:
        return EventStream(_stream(events))
    ans = None
    for kind, value in events:          # không stream: duyệt hết, lấy kết quả ở sự kiện "done"
        if kind == "done":
            ans = value
    return answer_json(ans)


@router.post("/conversations", status_code=201, summary="Tạo cuộc trò chuyện mới")
def create_conversation(req: ConversationCreate, caller: Caller = Who):
    """Tạo cuộc trò chuyện mới (trả 201). Lỗi: 400 thiếu user_id (api_key), 503 chưa bật lưu hội thoại."""
    return conversation_json(_svc().create(caller.owner(req.user_id), req.title, req.channel))


@router.get("/conversations", summary="Danh sách cuộc trò chuyện của một người dùng")
def list_conversations(user_id: str | None = None, include_disabled: bool = False,
                       limit: int = Query(default=50, ge=1, le=500), caller: Caller = Who):
    """Danh sách cuộc trò chuyện của người gọi, mới hoạt động nhất trước. Mặc định bỏ qua cuộc đã vô hiệu hoá."""
    items = _svc().list(caller.owner(user_id), include_disabled, limit)
    return {"items": [conversation_json(c) for c in items], "count": len(items)}


@router.get("/conversations/{conversation_id}", summary="Thông tin + tin nhắn")
def get_conversation(conversation_id: str, user_id: str | None = None,
                     last_turns: int | None = Query(default=None, ge=1, description="chỉ lấy N lượt cuối"),
                     caller: Caller = Who):
    """
    Thông tin cuộc trò chuyện + toàn bộ tin nhắn (hoặc N lượt cuối). Lỗi: 404 không có
    (app_session: cũng là 404 nếu của người khác), 403 của người khác (api_key).
    """
    conv, msgs = _svc().history(conversation_id, caller.owner(user_id), last_turns)
    return {"conversation": conversation_json(conv), "messages": [message_json(m) for m in msgs]}


@router.post("/conversations/{conversation_id}/messages",
             summary="Hỏi tiếp trong cuộc trò chuyện (có lưu và nhớ ngữ cảnh)")
def post_message(conversation_id: str, req: MessageRequest, caller: Caller = Who):
    """
    Hỏi tiếp: câu hỏi + câu trả lời được lưu, model nhớ tóm tắt + các lượt gần nhất.
    Lỗi: 404 không có, 403 của người khác, 410 đã vô hiệu hoá/hết hạn. stream=true -> SSE.
    """
    svc = _svc()
    owner = caller.owner(req.user_id)
    # Kiểm tra trước khi tạo StreamingResponse: đã gửi header 200 của luồng SSE thì không đổi
    # được mã lỗi nữa, nên 404/403/410 phải được ném ở đây để client nhận đúng mã HTTP.
    svc.open(conversation_id, owner, for_write=True)
    events = svc.ask_stream(conversation_id, req.question, owner, req.departments)
    if req.stream:
        return EventStream(_stream(events))
    ans = None
    for kind, value in events:
        if kind == "done":
            ans = value
    return answer_json(ans)


@router.patch("/conversations/{conversation_id}", summary="Đổi tiêu đề")
def rename_conversation(conversation_id: str, req: RenameRequest, caller: Caller = Who):
    """Đổi tiêu đề (tối đa 200 ký tự). Lỗi: 404 / 403 như các endpoint khác."""
    return conversation_json(_svc().rename(conversation_id, req.title, caller.owner(req.user_id)))


@router.post("/conversations/{conversation_id}/disable", summary="Vô hiệu hoá cuộc trò chuyện (không xoá dữ liệu)")
def disable_conversation(conversation_id: str, req: DisableRequest, caller: Caller = Who):
    """Đặt IsActive=0 kèm lý do; dữ liệu vẫn còn, chỉ không hỏi tiếp được nữa (hỏi tiếp -> 410)."""
    return conversation_json(_svc().disable(conversation_id, caller.owner(req.user_id), req.reason))


@router.post("/maintenance/sweep", summary="Vô hiệu hoá ngay các cuộc trò chuyện quá CHAT_RETENTION_DAYS")
def sweep(_caller: Caller = Who):
    """Quét ngay (không chờ chu kỳ mỗi giờ) và vô hiệu hoá các cuộc trò chuyện hết hạn. Trả số cuộc bị vô hiệu hoá."""
    return {"disabled": _svc().sweep_if_due(force=True), "retention_days": settings.chat_retention_days,
            "from": settings.chat_retention_from}
