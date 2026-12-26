"""
api/deps.py – Phần dùng chung cho các API: kiểm tra khoá, QAEngine dùng chung.

Nằm giữa tầng HTTP (server.py, rest.py) và tầng hỏi đáp (query/answer.py):
    engine()    -> một QAEngine duy nhất cho cả tiến trình (nạp model/Qdrant một lần)
    check_key() -> kiểm tra RAG_API_KEY cho nhóm /v1 (Open WebUI)
"""

from __future__ import annotations

import threading

from fastapi import Header, HTTPException

from chatbot.config import settings
from chatbot.query.answer import QAEngine

_engine: QAEngine | None = None      # thể hiện dùng chung, tạo lười ở engine()
_guard = threading.Lock()


def engine() -> QAEngine:
    """Tạo QAEngine lần đầu được gọi (tránh nạp mọi thứ khi chỉ import module)."""
    global _engine
    with _guard:       # khoá: nhiều request đầu tiên đến cùng lúc vẫn chỉ tạo một QAEngine
        if _engine is None:
            _engine = QAEngine()
        return _engine


def check_key(authorization: str = Header(default="")) -> None:
    """
    Dependency cho nhóm /v1. Nếu .env có RAG_API_KEY thì bắt buộc header "Authorization: Bearer <khoá>".
    Không đặt RAG_API_KEY -> cho qua. Sai/thiếu khoá -> HTTP 401.
    """
    if settings.rag_api_key and authorization != f"Bearer {settings.rag_api_key}":
        raise HTTPException(status_code=401, detail="Sai hoặc thiếu API key")
