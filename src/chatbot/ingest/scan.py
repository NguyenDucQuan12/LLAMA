"""
ingest/scan.py – Duyệt thư mục Documents và ghi sổ (registry) các tệp đã nạp.

Sổ ghi là một tệp SQLite (data/registry.sqlite) có bảng `documents`:
    doc_id | file_path | file_hash | chunks | status | error | updated_at

Nhờ sổ này, mỗi lần chạy "chatbot ingest" chỉ xử lý phần THAY ĐỔI:
    - tệp mới                 -> nạp
    - tệp đổi nội dung (hash) -> xoá đoạn cũ, nạp lại
    - tệp bị xoá khỏi ổ đĩa   -> xoá đoạn trong Qdrant
    - tệp không đổi           -> bỏ qua (nhanh)
"""

from __future__ import annotations

import fnmatch
import hashlib
import os
import sqlite3
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from chatbot.config import settings

# Tài liệu văn phòng hệ thống luôn đọc. Mã nguồn (.py, .cs, .sql...) chỉ đọc khi
# CODE_ENABLED=true, danh sách đuôi lấy từ CODE_EXTENSIONS (xem is_code_file()).
SUPPORTED_EXTS = {".pdf", ".docx", ".xlsx", ".xlsm"}


def is_code_file(path: Path) -> bool:
    """Tệp có phải mã nguồn / văn bản thuần cần nạp bằng ingest/code.py không (theo CODE_EXTENSIONS)."""
    return path.suffix.lower() in settings.code_extension_set


def _code_excluded(rel: Path) -> bool:
    """
    Tệp mã nguồn nằm trong thư mục bị loại (node_modules, bin, .git...) hoặc khớp mẫu tên bị loại
    (*.min.js, *.designer.cs, *secret*...) -> bỏ qua. Xem CODE_EXCLUDE_DIRS / CODE_EXCLUDE_FILES.
    """
    dirs = settings.code_exclude_dir_set
    if any(part.lower() in dirs for part in rel.parts[:-1]):
        return True
    name = rel.name.lower()
    return any(fnmatch.fnmatch(name, pat) for pat in settings.code_exclude_file_patterns)


@dataclass
class SourceFile:
    """Một tệp tài liệu tìm thấy trên ổ đĩa."""

    path: Path          # đường dẫn tuyệt đối
    rel_path: str       # đường dẫn tương đối so với thư mục Documents, dùng dấu "/"
    doc_id: str         # mã ổn định sinh từ rel_path

    @property
    def department(self) -> str:
        """Thư mục cấp 1 trong Documents, ví dụ "AIX Department"."""
        parts = self.rel_path.split("/")
        return parts[0] if len(parts) > 1 else ""

    @property
    def folder(self) -> str:
        """Thư mục chứa tệp (tương đối so với Documents), "" nếu tệp nằm ngay gốc."""
        return "/".join(self.rel_path.split("/")[:-1])

    @property
    def mtime(self) -> str:
        """Ngày sửa tệp gần nhất, dạng YYYY-MM-DD."""
        return datetime.fromtimestamp(self.path.stat().st_mtime).strftime("%Y-%m-%d")


def make_doc_id(rel_path: str) -> str:
    """Mã tệp = 16 ký tự đầu của SHA-1 đường dẫn. Cùng đường dẫn -> cùng mã."""
    # Băm ĐƯỜNG DẪN (viết thường), không băm nội dung: sửa nội dung vẫn giữ doc_id,
    # nhờ đó biết "cùng tệp, đã đổi" để xoá đoạn cũ; đổi tên/di chuyển tệp = tệp mới.
    return hashlib.sha1(rel_path.lower().encode("utf-8")).hexdigest()[:16]


def file_hash(path: Path) -> str:
    """SHA-256 của nội dung tệp, đọc từng khúc 1 MB để không tốn RAM với tệp lớn."""
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


# Thư mục KHÔNG BAO GIỜ chứa tài liệu cần đọc mà lại có hàng chục nghìn tệp: không đi vào luôn
# (nhanh hơn nhiều so với đi vào rồi lọc từng tệp). Các thư mục khác trong CODE_EXCLUDE_DIRS
# (bin, build, out...) vẫn được duyệt vì có thể là tên thư mục tài liệu; chỉ tệp mã trong đó bị loại.
_NEVER_WALK = {".git", ".svn", "node_modules", ".venv", "venv", "__pycache__", ".vs", ".idea",
               ".pytest_cache", ".mypy_cache"}


def _walk_files(root: Path):
    """Liệt kê mọi tệp dưới root, bỏ qua các thư mục trong _NEVER_WALK."""
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.lower() not in _NEVER_WALK]   # sửa tại chỗ = không đi vào
        for name in filenames:
            yield Path(dirpath) / name


def iter_source_files(docs_root: Path) -> list[SourceFile]:
    """Liệt kê mọi tệp được hỗ trợ trong thư mục tài liệu (kể cả thư mục con)."""
    files = []
    for p in sorted(_walk_files(docs_root)):
        if p.suffix.lower() not in SUPPORTED_EXTS:
            # Mã nguồn: chỉ khi CODE_ENABLED=true, và không nằm trong thư mục/tên tệp bị loại
            if not is_code_file(p) or _code_excluded(p.relative_to(docs_root)):
                continue
        if p.name.startswith("~$"):
            # Tệp khoá tạm của Word/Excel khi đang mở tệp gốc -> bỏ qua
            continue
        rel = p.relative_to(docs_root).as_posix()
        files.append(SourceFile(path=p, rel_path=rel, doc_id=make_doc_id(rel)))
    return files


class Registry:
    """Sổ ghi các tệp đã nạp, lưu trong SQLite."""

    def __init__(self, db_path: Path) -> None:
        # Tạo bảng ngay lần mở đầu tiên; khoá chính (doc_id, collection) để cùng một tệp
        # có thể có sổ riêng cho từng model embedding.
        self.db = sqlite3.connect(db_path)
        self.db.execute(
            """
            CREATE TABLE IF NOT EXISTS documents (
                doc_id      TEXT NOT NULL,
                collection  TEXT NOT NULL,   -- mỗi model embedding có sổ riêng
                file_path   TEXT NOT NULL,
                file_hash   TEXT,
                chunks      INTEGER DEFAULT 0,
                status      TEXT,            -- "ok" hoặc "error"
                error       TEXT,
                updated_at  TEXT,
                PRIMARY KEY (doc_id, collection)
            )
            """
        )
        self.db.commit()

    def get_hash(self, doc_id: str, collection: str) -> str | None:
        """Mã băm đã ghi của tệp (chỉ tính lần nạp thành công), None nếu chưa có."""
        row = self.db.execute(
            "SELECT file_hash FROM documents WHERE doc_id=? AND collection=? AND status='ok'",
            (doc_id, collection),
        ).fetchone()
        return row[0] if row else None

    def record(self, src: SourceFile, collection: str, fhash: str, chunks: int,
               status: str = "ok", error: str = "") -> None:
        """Ghi (hoặc cập nhật) kết quả nạp một tệp."""
        self.db.execute(
            """INSERT OR REPLACE INTO documents
               (doc_id, collection, file_path, file_hash, chunks, status, error, updated_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (src.doc_id, collection, src.rel_path, fhash, chunks, status, error,
             datetime.now().isoformat(timespec="seconds")),
        )
        self.db.commit()

    def known(self, collection: str) -> dict[str, str]:
        """Mọi tệp đã ghi trong sổ của collection này: {doc_id: file_path}."""
        rows = self.db.execute(
            "SELECT doc_id, file_path FROM documents WHERE collection=?", (collection,)
        ).fetchall()
        return dict(rows)

    def remove(self, doc_id: str, collection: str) -> None:
        """Xoá bản ghi của một tệp khỏi sổ (khi tệp đã bị xoá khỏi ổ đĩa hoặc --rebuild)."""
        self.db.execute("DELETE FROM documents WHERE doc_id=? AND collection=?", (doc_id, collection))
        self.db.commit()

    def summary(self, collection: str) -> list[tuple]:
        """Danh sách (file_path, chunks, status, error) để in báo cáo."""
        return self.db.execute(
            "SELECT file_path, chunks, status, error FROM documents WHERE collection=? ORDER BY file_path",
            (collection,),
        ).fetchall()
