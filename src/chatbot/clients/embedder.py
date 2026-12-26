"""
clients/embedder.py – Gọi Qwen3-Embedding (chạy bằng llama-server --embedding) để
biến văn bản thành vector số.

Hai câu có nghĩa gần nhau -> hai vector gần nhau (cosine cao), kể cả khi khác
ngôn ngữ (câu hỏi tiếng Việt vẫn tìm được đoạn tiếng Anh/Nhật).

Quy tắc của Qwen3-Embedding (theo trang model):
    - CÂU HỎI: thêm chỉ dẫn ở đầu, viết bằng tiếng Anh:
          "Instruct: <mô tả nhiệm vụ>\nQuery: <câu hỏi>"
      -> tăng độ chính xác 1–5%.
    - ĐOẠN TÀI LIỆU: nhúng nguyên văn, KHÔNG thêm chỉ dẫn.
"""

from __future__ import annotations

from openai import OpenAI

from chatbot.config import settings

# Chỉ dẫn cho câu hỏi. Viết sát với loại tài liệu của bạn: quy trình, biểu mẫu,
# hướng dẫn thao tác, kế hoạch OT, hồ sơ ECR...
QUERY_INSTRUCTION = (
    "Given a question about internal company procedures, forms, work instructions, "
    "quality documents or plans, retrieve the document passages that answer it"
)

# Gửi tối đa bấy nhiêu đoạn trong một lần gọi. Lớn quá có thể vượt bộ nhớ GPU
# của máy 4 GB; nhỏ quá thì chậm vì gọi nhiều lần.
BATCH_SIZE = 16


class EmbedderClient:
    """Máy khách nhúng văn bản: embed_documents (đoạn tài liệu), embed_query (câu hỏi), dim, health."""

    def __init__(self) -> None:
        self.client = OpenAI(
            base_url=settings.embed_url,
            api_key=settings.embed_api_key,
            timeout=300,
            max_retries=2,
        )
        # Nhúng CÂU HỎI là việc nhỏ (vài chục token): nếu server không trả lời trong
        # 30 giây thì có sự cố, báo lỗi ngay thay vì bắt người dùng chờ 300 giây × 3 lần.
        # max_retries=1: nếu máy vừa ngủ dậy (Modern Standby, xem power.py) lần gọi
        # đang dở sẽ hỏng, lần thử lại chạy ngay khi server đã hoạt động lại.
        self.query_client = self.client.with_options(timeout=30, max_retries=1)
        self.model = settings.embed_model
        self._dim: int | None = None

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        """Nhúng các đoạn tài liệu (không chỉ dẫn), chia thành từng lô BATCH_SIZE."""
        vectors: list[list[float]] = []
        for start in range(0, len(texts), BATCH_SIZE):
            batch = texts[start : start + BATCH_SIZE]
            resp = self.client.embeddings.create(model=self.model, input=batch)
            # Server có thể trả không đúng thứ tự -> sắp lại theo index cho chắc
            vectors.extend(d.embedding for d in sorted(resp.data, key=lambda d: d.index))
        return vectors

    def embed_query(self, question: str) -> list[float]:
        """Nhúng câu hỏi, có thêm chỉ dẫn ở đầu như Qwen khuyến nghị."""
        text = f"Instruct: {QUERY_INSTRUCTION}\nQuery: {question}"
        resp = self.query_client.embeddings.create(model=self.model, input=[text])
        return resp.data[0].embedding

    @property
    def dim(self) -> int:
        """
        Số chiều vector (0.6B -> 1024, 4B -> 2560, 8B -> 4096).
        Không ghi cứng trong cấu hình mà hỏi thẳng server bằng một câu thử,
        nên đổi model không bao giờ bị sai số chiều.
        """
        if self._dim is None:
            self._dim = len(self.embed_documents(["dimension probe"])[0])
        return self._dim

    def health(self) -> dict:
        """Trạng thái cho lệnh kiểm tra; gọi `dim` nên đồng thời thử luôn server nhúng."""
        return {"ok": True, "model": self.model, "dim": self.dim, "url": settings.embed_url}
