"""
query/retrieve.py – Tìm các đoạn tài liệu liên quan nhất tới câu hỏi.

Luồng cho mỗi câu hỏi:
    1. Chuẩn hoá câu hỏi (NFC).
    2. Nhúng câu hỏi bằng Qwen3-Embedding (có chỉ dẫn).
    3. Qdrant tìm kết hợp: vector (nghĩa) + BM25 (từ khoá), gộp bằng RRF
       -> RETRIEVE_TOP_K đoạn ứng viên (mặc định 40).
    4. Qwen3-Reranker chấm lại 40 đoạn đó, giữ RERANK_TOP_N đoạn tốt nhất
       có điểm >= RERANK_MIN_SCORE.
    5. Nếu reranker không chạy (server tắt, mất mạng) -> KHÔNG dừng chương
       trình mà dùng luôn thứ tự RRF và ghi cảnh báo.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

from chatbot.clients.embedder import EmbedderClient
from chatbot.clients.reranker import RerankerClient
from chatbot.config import settings
from chatbot.index.store import VectorStore
from chatbot.ingest.normalize import clean_text
from chatbot.schema import Chunk

log = logging.getLogger(__name__)


@dataclass
class Hit:
    """Một đoạn tìm được kèm điểm số."""

    chunk: Chunk
    fusion_score: float               # điểm RRF sau khi gộp vector + BM25
    rerank_score: float | None = None # điểm reranker (0..1), None nếu không rerank
    rrf_rank: int = 0                 # thứ hạng trong danh sách ứng viên TRƯỚC rerank (1 = cao nhất)
    status: str = ""                  # "chọn" | "loại: dưới ngưỡng" | "loại: ngoài top N"


def trace_rows(hits: list[Hit], preview_chars: int = 160) -> list[dict]:
    """Danh sách ứng viên dạng bảng (dict) để in / lưu trace / hiển thị ở tab Dev."""
    rows = []
    for h in hits:
        c = h.chunk
        # Đoạn có thể mở đầu bằng dòng "Tài liệu: ..." (ngữ cảnh gắn thêm khi lập chỉ mục) -> bỏ dòng đó
        body = c.text.split("\n", 1)[-1] if c.text.startswith("Tài liệu:") else c.text
        rows.append({
            "rrf_rank": h.rrf_rank,
            "rrf": round(h.fusion_score, 4),
            "rerank": None if h.rerank_score is None else round(h.rerank_score, 3),
            "status": h.status,
            "file": c.file_path,
            "location": c.location,
            "section": c.section_path,
            "chunk": c.chunk_index,
            "preview": body.replace("\n", " ")[:preview_chars],
        })
    return rows


class Retriever:
    """
    Bộ tìm tài liệu: nhúng câu hỏi -> tìm kết hợp trong Qdrant -> rerank.
    Điểm RRF (gộp thứ hạng vector + BM25) do VectorStore.hybrid_search tính sẵn.
    """

    def __init__(self, store: VectorStore | None = None) -> None:
        self.embedder = EmbedderClient()
        self.reranker = RerankerClient()
        self.store = store or VectorStore()
        self.last_warning = ""   # cảnh báo gần nhất (để giao diện hiển thị)
        self.last_trace: list[Hit] = []   # mọi ứng viên của lần rerank gần nhất (đã gắn trạng thái)

    def candidates(self, question: str, departments: list[str] | None = None) -> list[Hit]:
        """Bước 1–3: chuẩn hoá, nhúng câu hỏi, tìm kết hợp -> RETRIEVE_TOP_K ứng viên (chưa rerank)."""
        q = clean_text(question)
        qvec = self.embedder.embed_query(q)
        cands = self.store.hybrid_search(qvec, q, settings.retrieve_top_k, departments)
        return [Hit(chunk=c, fusion_score=s, rrf_rank=i) for i, (c, s) in enumerate(cands, 1)]

    def retrieve(self, question: str, departments: list[str] | None = None,
                 top_n: int | None = None) -> list[Hit]:
        """Toàn bộ luồng: tìm ứng viên rồi rerank, trả về top_n đoạn tốt nhất."""
        self.last_warning = ""
        hits = self.candidates(question, departments)
        return self.rerank(question, hits, top_n)

    def rerank(self, question: str, hits: list[Hit], top_n: int | None = None) -> list[Hit]:
        """Bước 4–5: chấm lại bằng reranker, lọc theo ngưỡng, giữ top_n."""
        top_n = top_n or settings.rerank_top_n   # top_n=None/0 -> dùng RERANK_TOP_N
        q = clean_text(question)
        self.last_trace = list(hits)
        if not hits:
            return []

        if settings.rerank_enabled:
            try:
                scores = self.reranker.rerank(q, [h.chunk.text for h in hits])
                if self.reranker.last_note:   # ví dụ "máy vừa ngủ, đã thử lại" -> cho dev biết
                    self.last_warning = self.reranker.last_note
                # scores cùng thứ tự với hits (xem RerankerClient.rerank)
                for h, s in zip(hits, scores):
                    h.rerank_score = s
                ranked = sorted(hits, key=lambda h: h.rerank_score, reverse=True)
                # Duyệt từ điểm cao xuống: dưới ngưỡng -> loại; đủ top_n rồi -> loại phần còn lại.
                # Có thể trả ÍT hơn top_n (thậm chí rỗng) nếu ít đoạn vượt RERANK_MIN_SCORE.
                kept = []
                for h in ranked:
                    if h.rerank_score < settings.rerank_min_score:
                        h.status = f"loại: dưới ngưỡng {settings.rerank_min_score}"
                    elif len(kept) >= top_n:
                        h.status = f"loại: ngoài top {top_n}"
                    else:
                        h.status = "chọn"
                        kept.append(h)
                self.last_trace = ranked
                return kept
            except Exception as e:  # noqa: BLE001 – lỗi gì cũng không được làm sập hỏi đáp
                self.last_warning = f"Reranker lỗi ({e.__class__.__name__}: {e}); dùng thứ tự tìm kiếm thô."
                log.warning(self.last_warning)

        # Không rerank (tắt hoặc lỗi): giữ thứ tự RRF, không lọc theo ngưỡng (không có điểm rerank)
        for i, h in enumerate(hits):
            h.status = "chọn" if i < top_n else f"loại: ngoài top {top_n}"
        return hits[:top_n]
