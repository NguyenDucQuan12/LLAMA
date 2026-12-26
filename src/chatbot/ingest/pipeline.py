"""
ingest/pipeline.py – Luồng NẠP tài liệu: Documents/ -> đoạn văn -> vector -> Qdrant.

Gọi bằng lệnh:   chatbot ingest            (chỉ nạp tệp mới / đã đổi)
                 chatbot ingest --rebuild  (xoá hết, nạp lại từ đầu)

Với mỗi tệp:
    1. Tính SHA-256. Trùng với sổ ghi -> bỏ qua (tệp không đổi).
    2. Chuyển đổi + chia đoạn: PDF/DOCX qua Docling, Excel qua openpyxl.
    3. Gắn dòng "Tài liệu: <tên tệp> (thư mục ...)" vào đầu mỗi đoạn: tên tệp
       và thư mục thường chứa thông tin quan trọng (mã biểu mẫu, tên dự án)
       mà nội dung đoạn không nhắc lại.
    4. Nhúng các đoạn (embedding server).
    5. Xoá đoạn cũ của tệp trong Qdrant, ghi đoạn mới.
    6. Ghi kết quả (ok / lỗi) vào sổ. Một tệp lỗi KHÔNG làm dừng cả lượt nạp.
    7. Lưu danh sách đoạn ra data/chunks/<đường dẫn tệp>.json để dev xem lại
       cách chia đoạn ("chatbot chunks <tên tệp>") mà không cần mở Qdrant.
Cuối cùng: tệp có trong sổ nhưng đã bị xoá khỏi ổ đĩa -> xoá đoạn trong Qdrant.
"""

from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime

from chatbot.clients.embedder import EmbedderClient
from chatbot.config import settings
from chatbot.index.store import VectorStore
from chatbot.ingest.scan import Registry, SourceFile, file_hash, is_code_file, iter_source_files
from chatbot.schema import Chunk

log = logging.getLogger(__name__)


@dataclass
class IngestReport:
    """Kết quả một lượt nạp: tệp đã nạp / bỏ qua / đã xoá / lỗi, tổng số đoạn, thời gian (giây)."""
    added: list[str] = field(default_factory=list)
    skipped: int = 0
    removed: list[str] = field(default_factory=list)
    failed: list[tuple[str, str]] = field(default_factory=list)
    chunks: int = 0
    seconds: float = 0.0


def convert_file(src: SourceFile, fhash: str, worker=None) -> list[Chunk]:
    """
    Chọn bộ chuyển đổi theo đuôi tệp.
    worker: DocumentWorker (ingest/worker.py) -> PDF/DOCX được đọc trong tiến trình con, thư viện
            C có sập thì chỉ con chết. None -> đọc ngay trong tiến trình này (chatbot chunks --preview).
    """
    from chatbot.ingest import quiet_library_warnings
    quiet_library_warnings()  # bỏ các cảnh báo vô hại của openpyxl/torch/huggingface
    ext = src.path.suffix.lower()
    if ext in (".xlsx", ".xlsm"):
        from chatbot.ingest.excel import convert_excel
        chunks = convert_excel(src, fhash)
    elif is_code_file(src.path):
        # Mã nguồn / văn bản thuần: chỉ đọc chữ, không dùng thư viện C nặng -> đọc ngay tại đây
        from chatbot.ingest.code import convert_code
        chunks = convert_code(src, fhash)
    elif worker is not None:
        chunks = worker.convert(src, fhash)
    else:
        from chatbot.ingest.convert import convert_document
        chunks = convert_document(src, fhash)
    # Bước 3: gắn tên tệp + thư mục vào đầu đoạn
    for c in chunks:
        c.text = f"Tài liệu: {c.file_name} (thư mục: {c.folder})\n{c.text}"
    return chunks


def chunks_json_path(rel_path: str):
    """Nơi lưu danh sách đoạn của một tệp: data/chunks/<đường dẫn tương đối>.json"""
    return settings.chunks_path / (rel_path + ".json")


def save_chunks_json(rel_path: str, chunks: list[Chunk], settings_used: dict | None = None) -> None:
    """Ghi danh sách đoạn + các tham số chia đoạn đang dùng (để so sánh khi chỉnh)."""
    p = chunks_json_path(rel_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    meta = {
        "file": rel_path,
        "saved_at": datetime.now().isoformat(timespec="seconds"),
        "settings": settings_used if settings_used is not None else {
            "chunk_tokenizer": settings.chunk_tokenizer, "chunk_max_tokens": settings.chunk_max_tokens,
            "excel_rows_per_chunk": settings.excel_rows_per_chunk, "excel_max_chars": settings.excel_max_chars,
            "pdf_ocr": settings.pdf_ocr, "pdf_ocr_engine": settings.pdf_ocr_engine, "ocr_langs": settings.ocr_langs,
        },
        "chunks": [c.to_payload() for c in chunks],
    }
    p.write_text(json.dumps(meta, ensure_ascii=False, indent=1), encoding="utf-8")


def run_ingest(rebuild: bool = False, match: str | None = None, force: bool = False) -> IngestReport:
    """
    Nạp tài liệu vào Qdrant.
    rebuild: xoá collection và sổ ghi rồi nạp lại tất cả.
    match  : chỉ nạp các tệp có đường dẫn chứa chuỗi này (để thử nhanh một thư mục).
    force  : nạp lại cả tệp KHÔNG đổi (dùng sau khi chỉnh cách chia đoạn, kết hợp --match
             để chỉ nạp lại vài tệp thay vì --rebuild toàn bộ).
    """
    t0 = time.time()
    report = IngestReport()
    store = VectorStore()
    embedder = EmbedderClient()
    registry = Registry(settings.registry_path)
    col = store.collection

    if rebuild:
        log.warning("Xoá collection %s và sổ ghi để nạp lại từ đầu", col)
        store.drop()
        for doc_id in registry.known(col):
            registry.remove(doc_id, col)

    # Sổ ghi (data\registry.sqlite) chỉ nhớ "tệp X đã nạp vào collection tên Y", KHÔNG nhớ
    # Qdrant nào. Nếu collection chưa có trong Qdrant đang dùng (vừa đổi QDRANT_URL sang máy
    # khác, hoặc xoá dữ liệu Qdrant) mà sổ vẫn ghi tệp đã nạp thì mọi tệp sẽ bị "bỏ qua" và
    # Qdrant mới rỗng. -> Xoá phần sổ của collection này để nạp lại tất cả vào Qdrant mới.
    if not rebuild and not store.exists():
        stale = registry.known(col)
        if stale:
            log.warning("Qdrant %s chưa có collection %s nhưng sổ ghi có %d tệp (đã nạp vào Qdrant "
                        "khác/cũ) -> nạp lại tất cả vào Qdrant này", store.where(), col, len(stale))
            for doc_id in stale:
                registry.remove(doc_id, col)

    # Hỏi server số chiều vector -> tạo collection đúng cỡ
    store.ensure_collection(embedder.dim)

    # Lưu ý thứ tự: embed trước, rồi mới xoá đoạn cũ + ghi đoạn mới. Nếu embedding lỗi
    # giữa chừng thì dữ liệu cũ của tệp trong Qdrant vẫn còn nguyên.

    files = iter_source_files(settings.docs_path)
    if match:
        files = [f for f in files if match.lower() in f.rel_path.lower()]
    log.info("Tìm thấy %d tệp trong %s", len(files), settings.docs_path)

    # PDF/DOCX đọc trong tiến trình con (xem ingest/worker.py): thư viện C làm sập thì chỉ con
    # chết, tệp đó bị ghi lỗi kèm mã thoát, các tệp sau vẫn được nạp
    from chatbot.ingest.worker import DocumentWorker, WorkerError
    worker = DocumentWorker("ingest") if settings.ingest_subprocess else None
    try:
        for i, src in enumerate(files, 1):
            fhash = file_hash(src.path)
            # Hash trùng bản đã nạp thành công trong sổ -> tệp không đổi, bỏ qua
            if not force and registry.get_hash(src.doc_id, col) == fhash:
                report.skipped += 1
                continue
            log.info("[%d/%d] %s", i, len(files), src.rel_path)
            try:
                chunks = convert_file(src, fhash, worker)
                vectors = embedder.embed_documents([c.text for c in chunks]) if chunks else []
                store.delete_doc(src.doc_id)        # xoá đoạn của phiên bản cũ (nếu có)
                if chunks:
                    store.upsert(chunks, vectors)
                registry.record(src, col, fhash, len(chunks))
                save_chunks_json(src.rel_path, chunks)
                report.added.append(src.rel_path)
                report.chunks += len(chunks)
            except Exception as e:  # noqa: BLE001 – ghi lỗi rồi làm tiếp tệp sau
                # Lỗi từ tiến trình con đã có sẵn tên lỗi gốc trong thông báo -> in nguyên văn
                msg = str(e) if isinstance(e, WorkerError) else f"{e.__class__.__name__}: {e}"
                log.error("LỖI %s: %s", src.rel_path, msg)
                if not isinstance(e, WorkerError):
                    # Traceback đầy đủ chỉ ghi vào logs\<ngày>\ingest.log (màn hình chỉ cần dòng trên)
                    from chatbot import logfiles
                    logfiles.file_log.error("Chi tiết lỗi %s", src.rel_path, exc_info=True)
                registry.record(src, col, fhash, 0, status="error", error=msg[:500])
                report.failed.append((src.rel_path, msg))
    finally:
        if worker is not None:
            worker.close()

    # Tệp đã bị xoá khỏi ổ đĩa (chỉ xét khi nạp toàn bộ, không lọc --match)
    if not match:
        current = {f.doc_id for f in files}
        for doc_id, path in registry.known(col).items():
            if doc_id not in current:
                store.delete_doc(doc_id)
                registry.remove(doc_id, col)
                chunks_json_path(path).unlink(missing_ok=True)
                report.removed.append(path)

    report.seconds = time.time() - t0
    return report
