"""
index/store.py – Lưu và tìm các đoạn tài liệu trong Qdrant.

Mỗi đoạn là một "point" trong Qdrant gồm:
    - vector "dense": từ Qwen3-Embedding (hiểu nghĩa)
    - vector "bm25" : vector thưa từ bm25.py (khớp từ khoá)
    - payload       : metadata của Chunk (tên tệp, trang, mục, nội dung...)

Tìm kiếm kết hợp (hybrid) trong MỘT truy vấn:
    nhánh dense lấy top K, nhánh bm25 lấy top K, rồi gộp bằng RRF
    (Reciprocal Rank Fusion: đoạn đứng cao ở CẢ HAI nhánh được ưu tiên).

Hai chế độ chạy Qdrant (chọn trong .env):
    QDRANT_URL trống -> chế độ local: dữ liệu lưu trong thư mục data/qdrant,
                        không cần Docker. Giới hạn: CHỈ MỘT tiến trình được mở
                        thư mục này tại một thời điểm (đang chạy giao diện thì
                        tắt giao diện trước khi chạy "chatbot ingest").
    QDRANT_URL có    -> nối tới Qdrant server trên máy chạy Qdrant (Docker), dạng
                        http://<IP máy chạy Qdrant>:6333, ví dụ http://172.16.34.102:6333.
                        Nhiều tiến trình, nhiều máy dùng chung được.
"""

from __future__ import annotations

import atexit
import logging

from qdrant_client import QdrantClient, models

from chatbot.config import settings
from chatbot.index.bm25 import doc_sparse, query_sparse
from chatbot.schema import Chunk

log = logging.getLogger(__name__)

DENSE = "dense"   # tên vector dày trong collection
SPARSE = "bm25"   # tên vector thưa


class CollectionMissingError(RuntimeError):
    """
    Qdrant không có collection của model embedding đang cấu hình.

    Hay gặp khi máy hỏi đáp và máy nạp KHÔNG khớp nhau: khác QDRANT_URL, khác tên
    model embedding (EMBED_MODEL quyết định tên collection), hoặc
    chưa từng chạy "chatbot ingest" vào Qdrant này. `status` = 503 để API báo
    "dịch vụ chưa sẵn sàng" thay vì lỗi 500 chung chung.
    """

    status = 503


class VectorStore:
    """Bao quanh Qdrant: tạo collection, ghi/xoá đoạn, tìm kiếm hybrid, liệt kê phòng ban."""

    def __init__(self) -> None:
        if settings.qdrant_url:
            self.client = QdrantClient(url=settings.qdrant_url, api_key=settings.qdrant_api_key or None)
            self.local = False
        else:
            settings.qdrant_local_path.mkdir(parents=True, exist_ok=True)
            self.client = QdrantClient(path=str(settings.qdrant_local_path))
            self.local = True
        self.collection = settings.collection_name
        # Đóng kết nối (và nhả khoá thư mục data/qdrant) khi chương trình kết thúc.
        # Nếu không, Python báo lỗi vặt lúc thoát và lần mở sau có thể bị khoá.
        atexit.register(self.client.close)

    # ------------------------------------------------------------------ #
    # Tạo / kiểm tra collection
    # ------------------------------------------------------------------ #
    def exists(self) -> bool:
        """Collection của model embedding hiện tại đã được tạo chưa."""
        return self.client.collection_exists(self.collection)

    def where(self) -> str:
        """Qdrant đang dùng, để ghi vào thông báo lỗi: URL server hoặc thư mục local."""
        return settings.qdrant_url if not self.local else f"thư mục {settings.qdrant_local_path}"

    def list_collections(self) -> list[str]:
        """Tên mọi collection đang có trong Qdrant này (để chỉ ra collection nào ĐÃ được nạp)."""
        return sorted(c.name for c in self.client.get_collections().collections)

    def missing_error(self) -> CollectionMissingError:
        """Lỗi kèm hướng dẫn khi collection của model hiện tại chưa có."""
        try:
            others = ", ".join(self.list_collections()) or "(trống – chưa nạp collection nào)"
        except Exception:  # noqa: BLE001 – chỉ để ghi thêm vào thông báo
            others = "(không đọc được)"
        return CollectionMissingError(
            f"Qdrant {self.where()} chưa có collection '{self.collection}' "
            f"(tên lấy từ model embedding '{settings.embed_model}'). Collection đang có: {others}. "
            "Cách sửa: (1) nếu thấy collection của model khác thì sửa EMBED_MODEL "
            "trong .env cho GIỐNG máy nạp; (2) nếu trống thì chạy 'chatbot ingest' trên máy nạp; "
            "(3) kiểm tra QDRANT_URL giống máy nạp. Chạy 'chatbot check' để xem."
        )

    def ensure_collection(self, dim: int) -> None:
        """Tạo collection nếu chưa có. `dim` = số chiều vector của model embedding."""
        if self.exists():
            info = self.client.get_collection(self.collection)
            have = info.config.params.vectors[DENSE].size
            if have != dim:
                raise RuntimeError(
                    f"Collection '{self.collection}' có vector {have} chiều nhưng model hiện tại "
                    f"cho {dim} chiều. Hãy đổi QDRANT_COLLECTION_PREFIX hoặc chạy 'chatbot ingest --rebuild'."
                )
            return
        log.info("Tạo collection %s (%d chiều)", self.collection, dim)
        self.client.create_collection(
            self.collection,
            vectors_config={DENSE: models.VectorParams(size=dim, distance=models.Distance.COSINE)},
            # modifier=IDF: Qdrant tự nhân trọng số IDF (từ hiếm -> quan trọng hơn)
            sparse_vectors_config={SPARSE: models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        if not self.local:
            # Chỉ mục payload giúp lọc/xoá theo trường nhanh hơn (chế độ local không cần)
            for field in ("doc_id", "department", "file_type"):
                self.client.create_payload_index(self.collection, field, models.PayloadSchemaType.KEYWORD)

    def drop(self) -> None:
        """Xoá cả collection (dùng khi nạp lại từ đầu)."""
        if self.exists():
            self.client.delete_collection(self.collection)

    # ------------------------------------------------------------------ #
    # Ghi / xoá
    # ------------------------------------------------------------------ #
    def upsert(self, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        """Ghi các đoạn (ghi đè nếu point_id đã tồn tại)."""
        points = []
        for ch, vec in zip(chunks, vectors, strict=True):
            idx, vals = doc_sparse(ch.text)
            points.append(
                models.PointStruct(
                    id=ch.point_id,
                    vector={DENSE: vec, SPARSE: models.SparseVector(indices=idx, values=vals)},
                    payload=ch.to_payload(),
                )
            )
        # Ghi từng lô 64 điểm để không gửi một yêu cầu quá lớn
        for i in range(0, len(points), 64):
            self.client.upsert(self.collection, points=points[i : i + 64], wait=True)

    def delete_doc(self, doc_id: str) -> None:
        """Xoá mọi đoạn của một tệp (khi tệp bị sửa hoặc bị xoá)."""
        if not self.exists():
            return
        self.client.delete(
            self.collection,
            points_selector=models.FilterSelector(
                filter=models.Filter(must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))])
            ),
            wait=True,
        )

    def count(self) -> int:
        """Tổng số đoạn đang lưu (0 nếu collection chưa tồn tại)."""
        return self.client.count(self.collection).count if self.exists() else 0

    # ------------------------------------------------------------------ #
    # Tìm kiếm
    # ------------------------------------------------------------------ #
    def hybrid_search(self, query_vec: list[float], query_text: str, k: int,
                      departments: list[str] | None = None) -> list[tuple[Chunk, float]]:
        """
        Tìm kết hợp vector + BM25, gộp bằng RRF.
        `departments`: nếu có, chỉ tìm trong các phòng ban này (lọc NGAY trong
        Qdrant – đoạn không được phép xem không bao giờ tới tay model).
        Trả về [(Chunk, điểm RRF)], điểm cao = liên quan hơn.
        """
        flt = None
        if departments:
            flt = models.Filter(must=[models.FieldCondition(key="department", match=models.MatchAny(any=departments))])
        idx, vals = query_sparse(query_text)
        # Hai Prefetch chạy song song: mỗi nhánh lấy top k (cùng bộ lọc phòng ban),
        # rồi Qdrant gộp bằng RRF và trả top k cuối cùng
        try:
            res = self.client.query_points(
                self.collection,
                prefetch=[
                    models.Prefetch(query=query_vec, using=DENSE, limit=k, filter=flt),
                    models.Prefetch(query=models.SparseVector(indices=idx, values=vals), using=SPARSE, limit=k, filter=flt),
                ],
                query=models.FusionQuery(fusion=models.Fusion.RRF),
                limit=k,
                with_payload=True,
            )
        except Exception:
            # Chỉ kiểm tra lại khi đã lỗi (không tốn thêm một lượt gọi cho mỗi câu hỏi).
            # Collection không có -> báo lỗi dễ hiểu thay cho "404 Not Found" của Qdrant.
            if not self.exists():
                raise self.missing_error() from None
            raise
        return [(Chunk.from_payload(p.payload), p.score) for p in res.points]

    def get_chunk(self, doc_id: str, chunk_index: int) -> Chunk | None:
        """Lấy đúng một đoạn theo (tệp, số thứ tự) – dùng để lấy thêm đoạn liền kề."""
        pts, _ = self.client.scroll(
            self.collection,
            scroll_filter=models.Filter(must=[
                models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id)),
                models.FieldCondition(key="chunk_index", match=models.MatchValue(value=chunk_index)),
            ]),
            limit=1,
            with_payload=True,
        )
        return Chunk.from_payload(pts[0].payload) if pts else None

    def doc_chunks(self, doc_id: str) -> list[Chunk]:
        """Mọi đoạn của một tệp, theo thứ tự chunk_index (dùng để xem cách chia đoạn)."""
        if not self.exists():
            return []
        out, offset = [], None
        flt = models.Filter(must=[models.FieldCondition(key="doc_id", match=models.MatchValue(value=doc_id))])
        while True:
            pts, offset = self.client.scroll(self.collection, scroll_filter=flt, limit=256, offset=offset,
                                             with_payload=True, with_vectors=False)
            out += [Chunk.from_payload(p.payload) for p in pts]
            if offset is None:
                break
        return sorted(out, key=lambda c: c.chunk_index)

    def list_departments(self) -> list[str]:
        """Các phòng ban đang có trong dữ liệu (để giao diện cho chọn lọc)."""
        if not self.exists():
            return []
        if self.local:
            # Chế độ local không có facet -> duyệt payload (dữ liệu nhỏ nên chấp nhận được)
            seen, offset = set(), None
            while True:
                pts, offset = self.client.scroll(self.collection, limit=512, offset=offset,
                                                 with_payload=["department"], with_vectors=False)
                seen.update(p.payload.get("department", "") for p in pts)
                if offset is None:
                    break
            return sorted(d for d in seen if d)
        res = self.client.facet(self.collection, key="department", limit=100)
        return sorted(h.value for h in res.hits)
