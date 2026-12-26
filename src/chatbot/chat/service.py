"""
chat/service.py – Hỏi đáp có LƯU HỘI THOẠI trong SQL Server.

Dùng bởi giao diện web (chatbot ui), API tích hợp (/api/v1/...), và "chatbot chat --user".

Một lượt hỏi trong cuộc trò chuyện đã lưu:
    1. Kiểm tra cuộc trò chuyện: có tồn tại, đúng người dùng, còn hoạt động,
       chưa quá hạn CHAT_RETENTION_DAYS (quá hạn -> vô hiệu hoá ngay, báo lỗi 410).
    2. Lấy ngữ cảnh: bản TÓM TẮT các lượt cũ + MEMORY_MAX_TURNS (10) lượt gần
       nhất nguyên văn. Câu trả lời cũ nào lấy số từ SQL có kèm chú thích câu
       SQL (lưu trong cột Meta) – để model biết phải tra lại CSDL.
    3. Gọi QAEngine.run(...) như bình thường (stream chữ cho giao diện).
    4. Ghi câu hỏi + câu trả lời (+ nguồn, câu SQL, cảnh báo, trace_id) vào chat.Messages.
    5. Chạy NỀN: nếu có lượt vừa rơi ra khỏi cửa sổ 10 lượt -> cập nhật tóm tắt.

Hết hạn: mỗi giờ (và khi mở một cuộc trò chuyện) quét các cuộc trò chuyện quá
CHAT_RETENTION_DAYS ngày -> IsActive = 0 (KHÔNG xoá). Lệnh tay: chatbot conversations --sweep
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime

from chatbot.chat.store import (ChatStore, ConversationDisabled, ConversationForbidden, normalize_id,
                              retention_reason)
from chatbot.chat.summary import summarize, turns_to_summarize
from chatbot.config import settings
from chatbot.query.answer import Answer, QAEngine, sources_to_dicts, sql_note

log = logging.getLogger(__name__)

SWEEP_EVERY = 3600      # giây giữa hai lần quét hội thoại hết hạn


class ConversationService:
    """
    Nghiệp vụ hội thoại: kiểm tra quyền, dựng ngữ cảnh (tóm tắt + lượt gần nhất), gọi QAEngine, lưu kết quả,
    tóm tắt nền, quét hết hạn. Dùng chung một thể hiện cho cả tiến trình (xem hàm service()).
    """

    def __init__(self, engine: QAEngine | None = None, store: ChatStore | None = None) -> None:
        self.engine = engine or QAEngine()
        self.store = store or ChatStore()
        self._locks: dict[str, threading.Lock] = {}      # khoá theo mã cuộc trò chuyện
        self._locks_guard = threading.Lock()
        self._last_sweep = 0.0      # time.time() của lần quét hết hạn gần nhất
        # Một luồng nền duy nhất cho việc tóm tắt (không tranh GPU/Strata với câu hỏi đang trả lời)
        self._bg = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chat-summary")
        self._pending: list[Future] = []      # các việc tóm tắt đang chạy/chờ (để wait_background)

    # ----- tiện ích ------------------------------------------------------- #
    def _lock(self, cid: str) -> threading.Lock:
        """Mỗi cuộc trò chuyện một khoá: không cho 2 câu hỏi / tóm tắt chạy chồng nhau."""
        with self._locks_guard:
            return self._locks.setdefault(cid, threading.Lock())

    def sweep_if_due(self, force: bool = False) -> int:
        """Vô hiệu hoá hội thoại hết hạn, tối đa mỗi giờ một lần (force = chạy ngay)."""
        if not force and time.time() - self._last_sweep < SWEEP_EVERY:
            return 0
        self._last_sweep = time.time()
        try:
            return self.store.sweep_expired()
        except Exception as e:  # noqa: BLE001 – quét lỗi không làm hỏng việc hỏi đáp
            log.warning("Quét hội thoại hết hạn lỗi: %s", e)
            return 0

    def open(self, conv_id: str, user_id: str | None = None, for_write: bool = False) -> dict:
        """
        Lấy một cuộc trò chuyện + kiểm tra quyền.
        user_id: nếu truyền, phải đúng chủ cuộc trò chuyện (403).
        for_write: muốn hỏi tiếp -> phải còn hoạt động và chưa quá hạn (410).
        """
        conv = self.store.get(conv_id)
        # user_id=None nghĩa là bỏ qua kiểm tra chủ (chỉ dùng cho admin / CLI)
        if user_id is not None and conv["user_id"] != user_id:
            raise ConversationForbidden("Cuộc trò chuyện này thuộc người dùng khác.")
        if for_write:
            exp = conv["expires_at"]      # hết hạn mà chưa kịp quét -> vô hiệu hoá ngay tại đây
            if conv["is_active"] and exp is not None and exp <= datetime.now():
                conv = self.store.disable(conv["id"], retention_reason())
            if not conv["is_active"]:
                raise ConversationDisabled(
                    f"Cuộc trò chuyện đã bị vô hiệu hoá ({conv['disabled_reason'] or 'không rõ lý do'}). "
                    f"Hãy tạo cuộc trò chuyện mới.")
        return conv

    def context(self, conv: dict) -> tuple[str, list[dict]]:
        """(tóm tắt, lịch sử) đưa cho QAEngine: tóm tắt các lượt cũ + N lượt gần nhất."""
        n = settings.memory_max_turns
        if n <= 0 or conv["turn_count"] == 0:      # tắt trí nhớ, hoặc cuộc trò chuyện còn trống
            return conv["summary"], []
        # Chỉ lấy lượt CHƯA nằm trong tóm tắt (> summarized_turns) và tối đa n lượt cuối, tránh nói trùng
        msgs = self.store.messages(conv["id"], from_turn=conv["summarized_turns"] + 1, limit_turns=n)
        hist = []
        for m in msgs:
            item = {"role": m["role"], "content": m["content"]}
            note = sql_note((m.get("meta") or {}).get("sql") or []) if m["role"] == "assistant" else ""
            if note:      # "note": nhắc model số liệu cũ lấy từ SQL nào, cần tra lại nếu hỏi cập nhật
                item["note"] = note
            hist.append(item)
        return conv["summary"], hist

    @staticmethod
    def _meta(ans: Answer) -> dict:
        """Thông tin lưu kèm câu trả lời (cột Meta). Câu SQL luôn được LƯU (cho dev), chỉ ẩn khi HIỂN THỊ."""
        return {
            "trace_id": ans.trace_id,
            "standalone": ans.standalone if ans.standalone != ans.question else None,
            "sources": sources_to_dicts(ans, show_sql=True),
            "sql": [{"database": r.database, "sql": r.sql, "rows": len(r.rows)} for r in ans.sql_results],
            "sql_queries": ans.sql_queries,
            "sql_limit_hit": ans.sql_limit_hit,
            "warnings": ans.warnings,
            "used_summary": ans.used_summary,
        }

    # ----- quản lý cuộc trò chuyện ---------------------------------------- #
    def create(self, user_id: str, title: str | None = None, channel: str = "api") -> dict:
        """Tạo cuộc trò chuyện mới. Thiếu user_id -> ValueError (API trả 400)."""
        if not (user_id or "").strip():
            raise ValueError("Thiếu user_id")
        self.sweep_if_due()
        return self.store.create(user_id.strip(), title, channel)

    def list(self, user_id: str, include_disabled: bool = False, limit: int = 50) -> list[dict]:
        """Danh sách cuộc trò chuyện của user_id (tiện thể quét hết hạn nếu đến giờ)."""
        self.sweep_if_due()
        return self.store.list(user_id, include_disabled, limit)

    def list_all(self, include_disabled: bool = True, limit: int = 200, owner: str | None = None) -> list[dict]:
        """Chế độ admin: mọi cuộc trò chuyện (API phải kiểm tra quyền trước khi gọi)."""
        return self.store.list_all(include_disabled, limit, owner)

    def history(self, conv_id: str, user_id: str | None = None, last_turns: int | None = None) -> tuple[dict, list[dict]]:
        """(thông tin, tin nhắn) của một cuộc trò chuyện; last_turns: chỉ N lượt cuối. user_id=None: không kiểm tra chủ."""
        conv = self.open(conv_id, user_id)
        return conv, self.store.messages(conv["id"], limit_turns=last_turns)

    def rename(self, conv_id: str, title: str, user_id: str | None = None) -> dict:
        """Đổi tiêu đề sau khi kiểm tra quyền (404/403)."""
        conv = self.open(conv_id, user_id)
        return self.store.set_title(conv["id"], title)

    def disable(self, conv_id: str, user_id: str | None = None, reason: str = "Người dùng tắt") -> dict:
        """Vô hiệu hoá (không xoá) sau khi kiểm tra quyền (404/403)."""
        conv = self.open(conv_id, user_id)
        return self.store.disable(conv["id"], reason)

    # ----- hỏi đáp --------------------------------------------------------- #
    def ask_stream(self, conv_id: str, question: str, user_id: str | None = None,
                   departments: list[str] | None = None) -> Iterator[tuple[str, object]]:
        """Như QAEngine.run (status/text/done) nhưng có lưu vào SQL Server. "done" trả Answer đã có .turn."""
        conv = self.open(conv_id, user_id, for_write=True)
        cid = conv["id"]
        ans = None
        # Giữ khoá suốt lúc hỏi + ghi: hai câu hỏi cùng cuộc trò chuyện được xử lý lần lượt, không lẫn ngữ cảnh
        with self._lock(cid):
            conv = self.store.get(cid)               # đọc lại sau khi có khoá (tóm tắt có thể vừa cập nhật)
            summary, hist = self.context(conv)
            for kind, value in self.engine.run(question, departments, history=hist,
                                               session=f"conv-{cid[:8]}", summary=summary):
                if kind == "done":
                    ans = value
                else:
                    yield kind, value
            # Ghi vào CSDL TRƯỚC khi yield "done": client nhận done thì lượt đã được lưu và có số lượt (ans.turn)
            ans.conversation_id = cid
            ans.turn = self.store.add_turn(cid, question, ans.text, self._meta(ans))
        self.schedule_summary(cid)      # ngoài khoá: tóm tắt chạy nền, không làm người dùng chờ
        yield "done", ans

    def ask(self, conv_id: str, question: str, user_id: str | None = None,
            departments: list[str] | None = None) -> Answer:
        """Bản không stream của ask_stream: trả Answer cuối cùng (có .turn, .conversation_id)."""
        ans = None
        for kind, value in self.ask_stream(conv_id, question, user_id, departments):
            if kind == "done":
                ans = value
        return ans

    # ----- tóm tắt --------------------------------------------------------- #
    def schedule_summary(self, cid: str) -> None:
        """Xếp việc tóm tắt vào luồng nền (bỏ qua nếu CHAT_SUMMARY_ENABLED=false)."""
        if not settings.chat_summary_enabled:
            return
        self._pending = [f for f in self._pending if not f.done()]
        self._pending.append(self._bg.submit(self.summarize_now, cid))

    def summarize_now(self, conv_id: str) -> bool:
        """Gộp các lượt vừa rơi khỏi cửa sổ MEMORY_MAX_TURNS vào tóm tắt. True = có cập nhật."""
        cid = normalize_id(conv_id)
        try:
            with self._lock(cid):
                conv = self.store.get(cid)
                # rng = (từ lượt, đến lượt) cần gộp, hoặc None nếu chưa có lượt nào rơi khỏi cửa sổ
                rng = turns_to_summarize(conv["turn_count"], conv["summarized_turns"], settings.memory_max_turns)
                if rng is None:
                    return False
                # messages() lấy từ rng[0] đến hết; cắt ở rng[1] để các lượt gần nhất không bị gộp vào tóm tắt
                msgs = [m for m in self.store.messages(cid, from_turn=rng[0]) if m["turn"] <= rng[1]]
                t = time.time()
                new = summarize(self.engine.llm, conv["summary"], msgs)
                self.store.set_summary(cid, new, rng[1])
                log.info("Tóm tắt hội thoại %s: gộp lượt %d–%d (%.1fs)", cid[:8], rng[0], rng[1], time.time() - t)
                return True
        except Exception as e:  # noqa: BLE001 – lỗi thì lần sau thử lại (lượt vẫn còn trong DB)
            log.warning("Tóm tắt hội thoại %s lỗi: %s", cid[:8], e)
            return False

    def wait_background(self, timeout: float = 120) -> None:
        """Chờ các việc tóm tắt đang chạy nền xong (dùng trước khi thoát lệnh CLI / khi kiểm thử)."""
        for f in list(self._pending):
            try:
                f.result(timeout=timeout)
            except Exception:  # noqa: BLE001      # lỗi tóm tắt đã được ghi log ở summarize_now
                pass


_service: ConversationService | None = None
_service_guard = threading.Lock()


def service(engine: QAEngine | None = None) -> ConversationService:
    """ConversationService dùng chung (tạo lần đầu khi cần). Báo lỗi nếu CHAT_STORE_ENABLED=false."""
    global _service
    if not settings.chat_store_enabled:
        raise RuntimeError("Chưa bật lưu hội thoại (CHAT_STORE_ENABLED=false trong .env).")
    with _service_guard:
        if _service is None:
            _service = ConversationService(engine)
        return _service
