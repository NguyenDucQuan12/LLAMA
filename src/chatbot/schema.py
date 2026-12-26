"""
schema.py – Định nghĩa "đoạn tài liệu" (Chunk), đơn vị nhỏ nhất được lưu và tìm kiếm.

Mỗi tệp tài liệu được cắt thành nhiều đoạn. Mỗi đoạn mang:
    - text: nội dung (đã gắn tiêu đề mục ở đầu để có ngữ cảnh)
    - metadata: tệp nào, trang/sheet nào, mục nào, ngôn ngữ, phòng ban...
Metadata dùng để: trích dẫn nguồn, lọc khi tìm, xoá đúng đoạn khi tệp thay đổi.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field


@dataclass
class Chunk:
    # --- Định danh ---
    doc_id: str                 # mã của TỆP (băm từ đường dẫn tương đối) – dùng để xoá/cập nhật cả tệp
    chunk_index: int            # số thứ tự đoạn trong tệp: 0, 1, 2...

    # --- Nội dung ---
    text: str                   # văn bản đưa vào embedding và đưa cho Qwen4 đọc

    # --- Nguồn, để trích dẫn ---
    file_name: str              # "QT-IT-01_Quy_trinh....docx"
    file_path: str              # đường dẫn tương đối trong thư mục Documents
    file_type: str              # "pdf", "docx", "xlsx", "xlsm"; mã nguồn: đuôi tệp ("py", "cs", "sql"...)
    department: str             # thư mục cấp 1: "AIX Department", "ECR", "QMS Document"
    folder: str                 # thư mục chứa tệp (tương đối)
    pages: list[int] = field(default_factory=list)   # PDF/DOCX: các trang chứa đoạn này
    sheet: str = ""             # Excel: tên sheet
    rows: str = ""              # Excel: khoảng dòng, ví dụ "6-25"
    lines: str = ""             # Mã nguồn: khoảng dòng trong tệp, ví dụ "120-168"
    section_path: str = ""      # "Quy trình > Bước 3: Phê duyệt"; mã nguồn: "class A > def b"

    # --- Thông tin phụ ---
    lang: str = "vi"            # "vi", "ja", "en" – chọn cách tách từ cho BM25
    file_hash: str = ""         # SHA-256 của tệp – biết tệp có đổi không
    file_mtime: str = ""        # ngày sửa tệp "2026-12-14" – ưu tiên bản mới khi mâu thuẫn
    ocr: bool = False           # nội dung có đến từ OCR (độ tin cậy thấp hơn) không

    @property
    def chunk_id(self) -> str:
        """Mã đoạn dễ đọc: "<doc_id>#<số thứ tự>"."""
        return f"{self.doc_id}#{self.chunk_index}"

    @property
    def point_id(self) -> str:
        """
        Mã điểm trong Qdrant. Qdrant chỉ nhận số nguyên hoặc UUID, nên đổi
        chunk_id thành UUID. uuid5 luôn cho CÙNG kết quả với cùng đầu vào ->
        nạp lại một tệp sẽ ghi đè đúng điểm cũ thay vì tạo bản trùng.
        """
        return str(uuid.uuid5(uuid.NAMESPACE_URL, self.chunk_id))

    @property
    def location(self) -> str:
        """Vị trí trong tệp, dạng người đọc: "trang 3-4", "sheet OT, dòng 6-25" hoặc "dòng 120-168" (mã nguồn)."""
        if self.lines:
            return f"dòng {self.lines}"
        if self.sheet:
            return f"sheet {self.sheet}" + (f", dòng {self.rows}" if self.rows else "")
        if self.pages:
            if len(self.pages) == 1:
                return f"trang {self.pages[0]}"
            return f"trang {self.pages[0]}-{self.pages[-1]}"
        return ""

    def to_payload(self) -> dict:
        """Chuyển thành dict để lưu làm "payload" (metadata) trong Qdrant."""
        d = asdict(self)
        d["chunk_id"] = self.chunk_id
        d["location"] = self.location
        return d

    @classmethod
    def from_payload(cls, payload: dict) -> "Chunk":
        """Dựng lại Chunk từ payload đọc ra từ Qdrant (bỏ các trường suy ra)."""
        keys = cls.__dataclass_fields__.keys()
        return cls(**{k: v for k, v in payload.items() if k in keys})
