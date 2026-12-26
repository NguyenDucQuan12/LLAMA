"""
api/server.py – API giống OpenAI để Open WebUI (hoặc chương trình khác) gọi hệ thống hỏi đáp.

Chạy:   chatbot api --host 0.0.0.0 --port 8090

Open WebUI coi dịch vụ này như một "model" tên "chatbot":
    Admin Panel > Settings > Connections > OpenAI API
        URL : http://<IP máy chạy chatbot>:8090/v1
        Key : giá trị RAG_API_KEY trong .env (để trống nếu không đặt)

Endpoint:
    GET  /v1/models             -> liệt kê model "chatbot"
    POST /v1/chat/completions   -> câu hỏi CUỐI của người dùng + các tin nhắn trước
                                   đó làm LỊCH SỬ (bộ nhớ hội thoại), tìm + rerank,
                                   (tra SQL nếu bật), gọi Qwen4, trả câu trả lời kèm
                                   danh sách nguồn. Hỗ trợ "stream": true.

Open WebUI tự gửi thêm các yêu cầu phụ (đặt tiêu đề cuộc trò chuyện, gợi ý thẻ,
câu hỏi gợi ý...) tới cùng model; các yêu cầu này bắt đầu bằng "### Task:".
Chúng được chuyển thẳng cho Qwen4, KHÔNG đi qua tìm tài liệu / ghi trace.
    GET  /health                -> kiểm tra sống

Ngoài ra cùng cổng còn có REST API để TÍCH HỢP vào chương trình khác
(/api/v1/..., có lưu hội thoại) – xem api/rest.py và http://<máy>:8090/docs
"""

from __future__ import annotations

import json
import logging
import time
import uuid

from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import BaseModel

from chatbot.api.deps import check_key, engine
from chatbot.api.rest import router as rest_router
from chatbot.chat.store import ChatStoreError, ConversationForbidden
from chatbot.config import settings
from chatbot.index.store import CollectionMissingError
from chatbot.query.answer import format_sources_md
from chatbot.query.memory import text_of

log = logging.getLogger(__name__)

MODEL_ID = "chatbot"      # tên model hiện trong Open WebUI


class Utf8JSONResponse(JSONResponse):
    """
    JSON kèm "charset=utf-8" trong Content-Type.
    Mặc định FastAPI chỉ ghi "application/json"; một số client (Invoke-RestMethod của
    Windows PowerShell 5.1) khi đó đọc nhầm bảng mã và hiện "Tráº¡m" thay vì "Trạm".
    """

    media_type = "application/json; charset=utf-8"


app = FastAPI(title="chatbot – hỏi đáp tài liệu nội bộ",
              description="API kiểu OpenAI (/v1, cho Open WebUI) và REST API tích hợp (/api/v1, có lưu hội thoại).",
              default_response_class=Utf8JSONResponse)
app.include_router(rest_router)      # gắn thêm nhóm /api/v1 (rest.py) vào cùng ứng dụng, cùng cổng


@app.exception_handler(ChatStoreError)
def _chat_error(_req: Request, e: ChatStoreError):
    """Lỗi nghiệp vụ hội thoại -> mã HTTP: 404 không có, 403 người khác, 410 đã vô hiệu hoá."""
    if isinstance(e, ConversationForbidden) and settings.api_auth_mode == "app_session":
        # Người dùng app desktop: không cho biết mã đó có tồn tại (của người khác) hay không
        return Utf8JSONResponse(status_code=404, content={"detail": "Không có cuộc trò chuyện này."})
    return Utf8JSONResponse(status_code=e.status, content={"detail": str(e)})


@app.exception_handler(CollectionMissingError)
def _collection_missing(_req: Request, e: CollectionMissingError):
    """Qdrant chưa có dữ liệu của model embedding đang cấu hình -> 503 kèm cách sửa (một dòng log, không traceback)."""
    log.error("%s", e)
    return Utf8JSONResponse(status_code=503, content={"detail": str(e)})


@app.exception_handler(ValueError)
def _value_error(_req: Request, e: ValueError):
    """Tham số sai do nghiệp vụ ném ValueError (ví dụ thiếu user_id) -> HTTP 400."""
    return Utf8JSONResponse(status_code=400, content={"detail": str(e)})


class ChatRequest(BaseModel):
    """Nội dung POST /v1/chat/completions theo chuẩn OpenAI (chỉ dùng các trường cần thiết)."""

    model: str = MODEL_ID
    messages: list[dict]
    stream: bool = False


def _split_messages(messages: list[dict]) -> tuple[str, list[dict]]:
    """
    Tách (câu hỏi cuối của người dùng, lịch sử trước đó).
    Lịch sử được memory.trim_history làm gọn (bỏ phần Nguồn, cắt độ dài...).
    """
    for i in range(len(messages) - 1, -1, -1):
        if messages[i].get("role") == "user":
            return text_of(messages[i].get("content")), messages[:i]
    return "", []


def _sources_footer(ans) -> str:
    """Danh sách nguồn nối vào cuối câu trả lời (Open WebUI hiển thị Markdown)."""
    src = format_sources_md(ans.sources, ans.cited or None, link_fn=lambda p: p.as_uri())
    warn = "".join(f"\n\n> ⚠️ {w}" for w in ans.warnings)
    return (f"\n\n---\n**Nguồn:**\n\n{src}" if src else "") + warn


@app.get("/health")
def health():
    """Kiểm tra dịch vụ còn sống (không cần khoá)."""
    return {"ok": True, "collection": settings.collection_name}


@app.get("/v1/models", dependencies=[Depends(check_key)])
def models():
    """Danh sách model theo chuẩn OpenAI – Open WebUI gọi để biết có model "chatbot". 401 nếu sai khoá."""
    return {"object": "list", "data": [{"id": MODEL_ID, "object": "model", "owned_by": "chatbot"}]}


@app.post("/v1/chat/completions", dependencies=[Depends(check_key)])
def chat(req: ChatRequest):
    """
    Hỏi đáp kiểu OpenAI: câu user cuối = câu hỏi, các tin trước = lịch sử. Không lưu vào CSDL hội thoại
    (Open WebUI tự lưu phía nó). stream=true -> SSE chuẩn OpenAI. Lỗi: 401 sai khoá RAG_API_KEY.
    """
    question, history = _split_messages(req.messages)
    cid = f"chatcmpl-{uuid.uuid4().hex[:12]}"      # mã yêu cầu theo kiểu OpenAI (chỉ để client phân biệt)
    created = int(time.time())

    if question.lstrip().startswith("### Task:"):
        # Yêu cầu phụ của Open WebUI (đặt tiêu đề...) -> trả lời thẳng bằng Qwen4
        text = engine().llm.complete(req.messages, temperature=0.3, max_tokens=512)
        if not req.stream:
            return {"id": cid, "object": "chat.completion", "created": created, "model": MODEL_ID,
                    "choices": [{"index": 0, "finish_reason": "stop", "message": {"role": "assistant", "content": text}}]}

        def once():
            """Gửi cả câu trả lời trong một mẩu rồi mẩu kết thúc (finish_reason=stop) và [DONE]."""
            for part in ({"content": text}, {}):
                data = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": MODEL_ID,
                        "choices": [{"index": 0, "delta": part, "finish_reason": None if part else "stop"}]}
                yield f"data: {json.dumps(data, ensure_ascii=False)}\n\n"
            yield "data: [DONE]\n\n"
        return StreamingResponse(once(), media_type="text/event-stream")

    if not req.stream:
        ans = engine().ask(question, history=history, session="api")
        return {
            "id": cid, "object": "chat.completion", "created": created, "model": MODEL_ID,
            "choices": [{"index": 0, "finish_reason": "stop",
                         "message": {"role": "assistant", "content": ans.text + _sources_footer(ans)}}],
        }

    def sse():
        """Gửi từng mẩu chữ theo chuẩn Server-Sent Events của OpenAI."""
        def chunk(text: str, finish: str | None = None) -> str:
            data = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": MODEL_ID,
                    "choices": [{"index": 0, "delta": {"content": text} if text else {}, "finish_reason": finish}]}
            return f"data: {json.dumps(data, ensure_ascii=False)}\n\n"

        # run() trả về TOÀN BỘ chữ đã có mỗi lần -> chỉ gửi phần mới.
        # Hiếm khi model viết vài chữ rồi mới gọi công cụ: chữ bắt đầu lại từ đầu.
        # Phần đã gửi không thu hồi được -> xuống dòng rồi gửi tiếp câu trả lời mới.
        current, ans = "", None
        for kind, value in engine().run(question, history=history, session="api"):
            if kind == "text" and value:
                if value.startswith(current):
                    if len(value) > len(current):
                        yield chunk(value[len(current):])
                else:
                    yield chunk("\n\n" + value)
                current = value
            elif kind == "done":
                ans = value
        if ans is not None:
            yield chunk(_sources_footer(ans))
        yield chunk("", "stop")
        yield "data: [DONE]\n\n"

    return StreamingResponse(sse(), media_type="text/event-stream")
