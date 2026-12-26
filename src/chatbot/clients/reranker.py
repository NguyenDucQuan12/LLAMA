"""
clients/reranker.py – Gọi Qwen3-Reranker (chạy bằng llama-server --reranking) để
chấm lại mức liên quan giữa câu hỏi và từng đoạn tài liệu.

Vì sao cần rerank?
    Tìm kiếm vector + BM25 nhanh nhưng "thô": lấy 40 đoạn thì đoạn đúng thường có
    mặt nhưng chưa chắc đứng đầu. Reranker đọc CẢ câu hỏi lẫn đoạn văn cùng lúc
    nên chấm chính xác hơn nhiều, nhưng chậm -> chỉ chạy trên 40 đoạn đã lọc.

API (llama.cpp, vLLM, Infinity... đều theo dạng này):
    POST {RERANK_URL}/rerank
    {"model": "...", "query": "câu hỏi", "documents": ["đoạn 1", "đoạn 2", ...]}
    -> {"results": [{"index": 1, "relevance_score": 0.93}, {"index": 0, ...}]}
"""

from __future__ import annotations

import logging
import time

import httpx

from chatbot.config import settings

log = logging.getLogger(__name__)

TIMEOUT = 60          # giây
# Một lần gọi lỗi mà mất lâu hơn TIMEOUT + SLEEP_GAP giây -> gần như chắc chắn
# máy vừa NGỦ (Modern Standby đóng băng cả server lẫn chương trình, xem power.py).
SLEEP_GAP = 30


class RerankerClient:
    """Máy khách reranker: rerank(query, documents) -> điểm 0..1 cho từng đoạn."""

    def __init__(self) -> None:
        self.url = settings.rerank_url.rstrip("/") + "/rerank"
        self.model = settings.rerank_model
        # 40 đoạn trên GPU mất 1–3 giây, trên CPU vài chục giây. Quá 60 giây coi như
        # server có sự cố -> Retriever dùng thứ tự tìm kiếm thô và ghi cảnh báo.
        self.http = httpx.Client(
            timeout=TIMEOUT,
            headers={"Authorization": f"Bearer {settings.embed_api_key}"},   # dùng chung khoá với server embedding
        )
        self.last_note = ""   # ghi chú của lần gọi gần nhất (ví dụ "máy vừa ngủ, đã thử lại")

    def rerank(self, query: str, documents: list[str]) -> list[float]:
        """
        Trả về danh sách điểm, CÙNG THỨ TỰ với `documents` đưa vào.
        (Server trả kết quả đã sắp xếp theo điểm; ta đặt lại về thứ tự gốc
        để phía gọi dễ ghép với đoạn tương ứng.)

        Nếu lần gọi lỗi (timeout / mất kết nối) mà thời gian đã trôi qua dài hơn
        hẳn TIMEOUT, nghĩa là máy vừa ngủ dậy: server lúc này đã chạy lại bình
        thường nên THỬ LẠI NGAY một lần, thay vì trả kết quả không rerank.
        Đo bằng time.time() (đồng hồ thật) vì nó tính cả thời gian máy ngủ.
        """
        self.last_note = ""
        if not documents:
            return []
        body = {"model": self.model, "query": query, "documents": documents}
        t0 = time.time()
        try:
            resp = self.http.post(self.url, json=body)
        except httpx.TransportError:   # gồm TimeoutException, ConnectError, ReadError...
            gap = time.time() - t0
            if gap < TIMEOUT + SLEEP_GAP:
                raise                  # lỗi thật (server tắt, quá tải...) -> để Retriever xử lý
            self.last_note = (f"Lần chấm rerank trước bị gián đoạn {gap / 60:.0f} phút – nhiều khả năng máy "
                              f"vừa ngủ (gập nắp / Modern Standby); đã tự thử lại.")
            log.warning(self.last_note)
            resp = self.http.post(self.url, json=body)
        resp.raise_for_status()
        # Server trả theo thứ tự điểm giảm dần, mỗi mục có "index" = vị trí đoạn trong `documents`
        scores = [0.0] * len(documents)
        for item in resp.json()["results"]:
            scores[item["index"]] = float(item["relevance_score"])
        return scores

    def health(self) -> dict:
        """Thử chấm một cặp ví dụ: câu liên quan phải được điểm cao hơn câu không liên quan."""
        s = self.rerank("Thủ đô của Việt Nam là gì?", ["Hà Nội là thủ đô của Việt Nam.", "Con mèo đang ngủ."])
        return {"ok": s[0] > s[1], "scores": s, "url": self.url}
