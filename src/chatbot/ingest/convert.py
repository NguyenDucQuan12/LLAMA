"""
ingest/convert.py – Đọc PDF và Word (DOCX) bằng Docling rồi chia thành các đoạn.

Docling làm gì?
    Đọc tệp và hiểu CẤU TRÚC: đâu là tiêu đề cấp 1/2/3, đâu là đoạn văn, bảng,
    danh sách, nằm ở trang mấy. Với PDF scan (chỉ là ảnh), Docling chạy OCR để
    lấy chữ ra.

Chia đoạn (chunking) bằng HybridChunker của Docling:
    1. Cắt theo cấu trúc trước: mỗi mục (heading) riêng, bảng riêng...
    2. Mục nào quá dài (> CHUNK_MAX_TOKENS token) thì cắt nhỏ tiếp.
    3. Các mẩu quá ngắn liền nhau, cùng tiêu đề thì gộp lại (merge_peers).
    4. contextualize(): gắn đường dẫn tiêu đề vào đầu đoạn, ví dụ
       "Quy trình phát triển phần mềm > Bước 3: Kiểm chứng\n<nội dung>"
       -> đoạn ngắn vẫn có ngữ cảnh khi tìm kiếm.
    Token được đếm bằng tokenizer của Qwen3-Embedding (đúng model sẽ nhúng).

Bản Markdown của mỗi tệp được lưu ra data/converted/ để bạn mở xem Docling
đọc có đúng không (bảng có vỡ cột không, OCR có sai chữ không).
"""

from __future__ import annotations

import logging
from functools import lru_cache
from pathlib import Path

from chatbot.config import settings
from chatbot.ingest.normalize import clean_text, detect_lang
from chatbot.ingest.scan import SourceFile
from chatbot.schema import Chunk

log = logging.getLogger(__name__)


def _keep_torch_off_gpu() -> None:
    """
    PDF_DEVICE=cpu: cấm torch đụng tới GPU trong tiến trình này.

    Vì sao cần (lỗi thật 18/12/2026 trên máy nạp, cài torch BẢN GPU 2.15.0+cu132):
        Model bố cục RT-DETRv2 của transformers 5.x, dù chạy CPU, mỗi lần forward vẫn hỏi
        torch.cuda.is_current_stream_capturing() ("có đang ghi CUDA graph không?"). Với torch
        bản GPU, câu hỏi này đi vào c10_cuda.dll khi CUDA chưa khởi tạo trong luồng xử lý của
        Docling -> truy cập sai bộ nhớ (0xC0000005), cả tiến trình chết, không traceback.
        Máy phát triển (laptop) dùng torch bản CPU nên hàm đó chỉ ném lỗi Python (transformers tự bắt) -> không sao.

    Cách chữa (cả hai đều vô hại với torch bản CPU):
      1. CUDA_VISIBLE_DEVICES="" : torch coi như máy không có GPU (đọc khi torch khởi tạo CUDA
         lần đầu – lúc này chưa khởi tạo vì chưa có gì chạy GPU). EasyOCR cũng không lấy GPU.
      2. Thay torch.cuda.is_current_stream_capturing bằng hàm trả False: không có GPU thì
         đương nhiên không "đang ghi CUDA graph" -> không bao giờ gọi vào c10_cuda.dll nữa.
    """
    import os

    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    import torch

    if not torch.cuda.is_available():
        torch.cuda.is_current_stream_capturing = lambda: False


def _limit_gpu_memory(torch, total_gb: float) -> None:
    """
    PDF_GPU_MAX_GB > 0: cho tiến trình đọc PDF dùng TỐI ĐA bấy nhiêu GB VRAM (chừa phần còn lại
    cho server rerank/embedding llama-server trên cùng card).

    Vì sao cần: PyTorch xin VRAM rồi GIỮ LẠI để dùng lần sau (bộ nhớ đệm – "reserved"), không trả
    cho driver. Trang PDF mỗi trang một cỡ ảnh -> các khối đã giữ không vừa trang sau -> xin thêm
    -> phần giữ lại cứ phình tới khi đầy card. Driver NVIDIA trên Windows còn cho tràn sang RAM
    máy ("Shared GPU memory") thay vì báo lỗi -> card báo đầy 12/12 GB và mọi thứ dùng GPU chậm hẳn.
    Đặt trần thì khi chạm trần, PyTorch tự TRẢ các khối đang giữ mà không dùng rồi thử lại; chỉ
    khi một trang thật sự cần nhiều hơn trần mới báo lỗi hết bộ nhớ (tệp đó ghi LỖI, tệp sau vẫn chạy).
    """
    cap = settings.pdf_gpu_max_gb
    if cap <= 0:
        return
    if cap >= total_gb:
        log.warning("PDF_GPU_MAX_GB=%s >= VRAM của card (%.1f GB) -> không giới hạn", cap, total_gb)
        return
    torch.cuda.set_per_process_memory_fraction(cap / total_gb, 0)
    log.info("Giới hạn VRAM cho đọc PDF/OCR: %.1f/%.1f GB (PDF_GPU_MAX_GB)", cap, total_gb)


def release_gpu_memory(rel_path: str) -> None:
    """
    Gọi SAU MỖI TỆP (trong tiến trình đọc tài liệu): ghi mức dùng VRAM/RAM của tệp vừa đọc vào
    log rồi trả phần VRAM PyTorch đang giữ mà không dùng cho driver (empty_cache).

    Dòng log ví dụ:
        VRAM sau "a.pdf": đỉnh dùng 5.2 GB, đỉnh giữ 7.9 GB -> trả lại, còn giữ 1.4 GB · RAM tiến trình 3.1 GB
      - "đỉnh dùng" : lúc cao nhất các model thật sự cần (chủ yếu bộ dò chữ của EasyOCR trên ảnh cả trang);
      - "đỉnh giữ"  : lúc cao nhất PyTorch xin của card (gồm phần đệm) – con số Task Manager thấy;
      - "còn giữ"   : sau khi trả, gần bằng dung lượng các model đang nạp sẵn để dùng cho tệp sau.
    Chế độ CPU (CUDA chưa từng khởi tạo) thì không làm gì.
    """
    import gc
    import sys

    torch = sys.modules.get("torch")       # không tự import torch: lệnh không đọc PDF thì không cần
    if torch is None or not torch.cuda.is_available() or not torch.cuda.is_initialized():
        return
    gc.collect()                           # dọn đối tượng Python còn trỏ tới tensor trên GPU
    peak_alloc = torch.cuda.max_memory_allocated() / 2**30
    peak_reserved = torch.cuda.max_memory_reserved() / 2**30
    torch.cuda.empty_cache()
    torch.cuda.reset_peak_memory_stats()
    ram = ""
    try:
        import psutil
        ram = f" · RAM tiến trình {psutil.Process().memory_info().rss / 2**30:.1f} GB"
    except Exception:  # noqa: BLE001 – psutil không bắt buộc
        pass
    log.info('VRAM sau "%s": đỉnh dùng %.1f GB, đỉnh giữ %.1f GB -> trả lại, còn giữ %.1f GB%s',
             rel_path, peak_alloc, peak_reserved, torch.cuda.memory_reserved() / 2**30, ram)


@lru_cache(maxsize=1)
def _converter():
    """
    Tạo bộ chuyển đổi Docling MỘT lần (nạp model bố cục/OCR khá lâu) rồi dùng lại.
    lru_cache giúp lần gọi sau trả ngay đối tượng đã tạo.
    """
    if settings.pdf_device == "cpu":
        _keep_torch_off_gpu()     # phải chạy TRƯỚC khi nạp model (xem giải thích trong hàm)

    # Import trong hàm: Docling nặng, chỉ nạp khi thật sự cần (lệnh "ask" không cần)
    from docling.datamodel.accelerator_options import AcceleratorDevice, AcceleratorOptions
    from docling.datamodel.base_models import InputFormat
    from docling.datamodel.pipeline_options import PdfPipelineOptions
    from docling.document_converter import DocumentConverter, PdfFormatOption

    pdf_opts = PdfPipelineOptions()
    # Thiết bị chạy model bố cục/bảng + EasyOCR (PDF_DEVICE trong .env):
    #   cpu  (mặc định): torch cài từ requirements.txt là bản CPU, và GPU (nếu có)
    #                    thường đang dành cho model embedding/rerank.
    #   cuda / auto    : dùng GPU NVIDIA – CHỈ khi đã cài torch bản GPU (HUONG_DAN.md mục 7.2).
    # Docling tự chuyển EasyOCR sang GPU khi thiết bị là cuda. (Đây là cách đặt thiết bị
    # mới của Docling; cách cũ EasyOcrOptions(use_gpu=...) làm Docling in "Deprecated field".)
    device = {"cpu": AcceleratorDevice.CPU, "cuda": AcceleratorDevice.CUDA,
              "auto": AcceleratorDevice.AUTO}[settings.pdf_device]
    if settings.pdf_device != "cpu":
        import torch
        if not torch.cuda.is_available():
            log.warning("PDF_DEVICE=%s nhưng torch không dùng được GPU (%s) -> đọc PDF bằng CPU. "
                        "Cài torch bản GPU: docs/HUONG_DAN.md, mục 7.2.", settings.pdf_device,
                        "torch bản CPU" if not torch.backends.cuda.is_built() else "không thấy card/driver NVIDIA")
            device = AcceleratorDevice.CPU
            _keep_torch_off_gpu()   # torch bản GPU mà GPU hỏng/thiếu driver -> tránh lỗi sập ở trên
        else:
            total_gb = torch.cuda.get_device_properties(0).total_memory / 2**30
            log.info("Đọc PDF/OCR bằng GPU: %s (%.1f GB VRAM)", torch.cuda.get_device_name(0), total_gb)
            _limit_gpu_memory(torch, total_gb)
    pdf_opts.accelerator_options = AcceleratorOptions(device=device)
    pdf_opts.do_ocr = settings.pdf_ocr          # OCR cho trang/ảnh không có lớp chữ
    pdf_opts.do_table_structure = True          # nhận dạng hàng/cột của bảng
    pdf_opts.generate_page_images = False       # chưa cần ảnh trang (Strata chưa bật đọc ảnh)

    # Chọn bộ OCR (PDF_OCR_ENGINE trong .env). Đã thử trên AVPE-0008 (16/12/2026):
    #   easyocr : giữ đúng dấu tiếng Việt ("Nhằm đảm bảo..."), đôi khi nhầm số
    #             (0 -> o), ~25 giây/trang trên CPU.            -> MẶC ĐỊNH
    #   rapidocr: giữ thứ tự chữ trong bảng tốt hơn nhưng làm rơi nhiều chữ có
    #             dấu chồng ("đảm bảo" -> "đm bo"), ~60 giây/trang.
    #   auto    : để Docling tự chọn (thường là rapidocr).
    engine = settings.pdf_ocr_engine.lower()
    langs = [x.strip() for x in settings.ocr_langs.split(",") if x.strip()]
    if engine == "easyocr":
        from docling.datamodel.pipeline_options import EasyOcrOptions
        pdf_opts.ocr_options = EasyOcrOptions(lang=langs)  # thiết bị lấy từ accelerator_options (CPU)
    elif engine == "rapidocr":
        from docling.datamodel.pipeline_options import RapidOcrOptions
        pdf_opts.ocr_options = RapidOcrOptions()

    return DocumentConverter(
        allowed_formats=[InputFormat.PDF, InputFormat.DOCX],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=pdf_opts)},
    )


@lru_cache(maxsize=1)
def _chunker():
    """Tạo HybridChunker với tokenizer của Qwen3-Embedding (tải vài MB lần đầu)."""
    from docling.chunking import HybridChunker
    from docling_core.transforms.chunker.tokenizer.huggingface import HuggingFaceTokenizer
    from transformers import AutoTokenizer

    tokenizer = HuggingFaceTokenizer(
        tokenizer=AutoTokenizer.from_pretrained(settings.chunk_tokenizer),
        max_tokens=settings.chunk_max_tokens,
    )
    return HybridChunker(tokenizer=tokenizer, merge_peers=True)


def _pdf_has_text_layer(path: Path) -> bool:
    """
    PDF có lớp chữ (tạo từ Word/Excel) hay chỉ là ảnh scan?
    Đếm ký tự lấy được trực tiếp; trung bình < 30 ký tự/trang -> coi là scan.
    Dùng để gắn cờ ocr=True cho các đoạn (độ tin cậy thấp hơn).
    """
    import pypdfium2 as pdfium  # đi kèm Docling

    pdf = pdfium.PdfDocument(str(path))
    try:
        n = len(pdf)
        chars = sum(len(pdf[i].get_textpage().get_text_range().strip()) for i in range(n))
        return n > 0 and chars / n >= 30
    finally:
        pdf.close()


def convert_document(src: SourceFile, fhash: str) -> list[Chunk]:
    """
    Chuyển một tệp PDF/DOCX thành danh sách Chunk.
    src: tệp nguồn (từ scan.py); fhash: SHA-256 nội dung, ghi vào metadata mỗi đoạn.
    Đồng thời lưu bản Markdown vào data/converted/ để kiểm tra bằng mắt.
    """
    file_type = src.path.suffix.lower().lstrip(".")
    is_scan = file_type == "pdf" and not _pdf_has_text_layer(src.path)

    result = _converter().convert(str(src.path))
    doc = result.document
    # "partial_success" = một số trang lỗi (ví dụ hết VRAM khi chạm PDF_GPU_MAX_GB) và bị BỎ khỏi kết
    # quả mà không báo lỗi -> phải cảnh báo, nếu không sẽ âm thầm thiếu nội dung các trang đó
    status = getattr(result.status, "value", str(result.status))
    if status != "success":
        errs = "; ".join(e.error_message for e in (result.errors or [])[:3])
        log.warning("%s: Docling báo %s – có trang bị bỏ. %s", src.rel_path, status, errs[:500])

    # Lưu bản Markdown để kiểm tra bằng mắt: data/converted/<thư mục>/<tên tệp>.md
    md_path = settings.converted_path / (src.rel_path + ".md")
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text(doc.export_to_markdown(), encoding="utf-8")

    chunker = _chunker()
    chunks: list[Chunk] = []
    # Mỗi `ch` là một đoạn do HybridChunker cắt (đã tôn trọng ranh giới tiêu đề/bảng)
    for ch in chunker.chunk(dl_doc=doc):
        # contextualize() = tiêu đề mục + nội dung đoạn
        # Bỏ dấu in đậm Markdown "**" mà Docling chèn vào: vô ích cho tìm kiếm, tốn token
        text = clean_text(chunker.contextualize(chunk=ch).replace("**", ""))
        if len(text) < 5:  # bỏ đoạn rỗng/rác
            continue
        # Mỗi phần tử trong đoạn có "prov" (provenance – nguồn gốc) chứa số trang.
        # DOCX không có khái niệm trang cố định nên danh sách trang sẽ rỗng.
        pages = sorted({p.page_no for item in ch.meta.doc_items for p in (item.prov or [])})
        chunks.append(
            Chunk(
                doc_id=src.doc_id,
                chunk_index=len(chunks),
                text=text,
                file_name=src.path.name,
                file_path=src.rel_path,
                file_type=file_type,
                department=src.department,
                folder=src.folder,
                pages=pages,
                section_path=" > ".join(ch.meta.headings or []),
                lang=detect_lang(text),
                file_hash=fhash,
                file_mtime=src.mtime,
                ocr=is_scan,
            )
        )
    log.info("%s: %d đoạn%s", src.rel_path, len(chunks), " (OCR)" if is_scan else "")
    return chunks
