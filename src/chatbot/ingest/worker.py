"""
ingest/worker.py – Đọc PDF/DOCX bằng Docling trong một TIẾN TRÌNH CON riêng.

Vì sao phải tách tiến trình?
    Docling đọc PDF scan bằng các thư viện viết bằng C/C++: torch (model bố cục, bảng),
    EasyOCR, docling-parse, pypdfium2. Khi một thư viện như vậy gặp lỗi nặng (truy cập sai
    bộ nhớ, tràn ngăn xếp, hết RAM, xung đột DLL...) nó làm SẬP cả tiến trình Python ngay lập
    tức: không có traceback, try/except không bắt được, cửa sổ lệnh chỉ quay về dấu nhắc.
    Nếu đọc PDF ngay trong tiến trình "chatbot ingest" thì cả lượt nạp chết theo, các tệp sau
    không được nạp, và không biết vì sao (đúng hiện tượng gặp ngày 18/12/2026 trên máy nạp).

    Đọc tệp ở tiến trình con thì:
      - con sập -> tiến trình chính vẫn sống, đọc được MÃ THOÁT của con (ví dụ 0xC0000005 =
        truy cập sai bộ nhớ), ghi lỗi cho đúng tệp đó vào sổ ghi + log, rồi làm tiếp tệp sau
        bằng một tiến trình con mới;
      - con cũng bật faulthandler ghi vào logs\\<ngày>\\ingest.log -> biết sập ở hàm nào.
    Tiến trình con được DÙNG LẠI cho mọi tệp (model Docling chỉ nạp một lần), chỉ tạo lại
    sau khi sập. Tắt cơ chế này: INGEST_SUBPROCESS=false trong .env (đọc ngay trong tiến trình chính).

Cách hai tiến trình nói chuyện: một đường ống (multiprocessing Pipe).
    chính -> con : (SourceFile, mã băm)      hoặc None = "nghỉ đi"
    con -> chính : ("ok", [Chunk, ...])      hoặc ("error", "TênLỗi: thông báo")
    Đường ống đứt giữa chừng (EOFError...) = con đã chết.
"""

from __future__ import annotations

import logging
import multiprocessing as mp
import os

from chatbot.ingest.scan import SourceFile
from chatbot.schema import Chunk

log = logging.getLogger(__name__)

# Mã thoát hay gặp trên Windows khi tiến trình chết vì lỗi nặng (giá trị NTSTATUS)
_EXIT_CODES = {
    0xC0000005: "truy cập sai bộ nhớ (access violation): lỗi trong thư viện C/C++ "
                "(torch, OCR, đọc PDF), xung đột phiên bản thư viện, hoặc thiếu RAM",
    0xC00000FD: "tràn ngăn xếp (stack overflow)",
    0xC0000409: "thư viện C tự dừng khẩn cấp (fail-fast), ví dụ xung đột OpenMP/DLL",
    0xC0000374: "hỏng vùng nhớ heap",
    0xC0000017: "hết bộ nhớ (RAM)",
    0xC000001D: "CPU không hỗ trợ lệnh mà thư viện dùng (illegal instruction)",
    0xC0000135: "thiếu tệp DLL",
    0xC000013A: "bị dừng bằng Ctrl+C / đóng cửa sổ",
    3: "abort(): thư viện C tự dừng (thông báo, nếu có, in ngay phía trên trên màn hình)",
}


def describe_exit(code: int | None) -> str:
    """Mã thoát -> chữ dễ hiểu, ví dụ 3221225477 -> 'mã thoát 0xC0000005: truy cập sai bộ nhớ ...'."""
    if code is None:
        return "không rõ mã thoát"
    u = code & 0xFFFFFFFF          # Windows trả số không dấu; đổi về dạng 0xC0000005 cho dễ tra
    meaning = _EXIT_CODES.get(u)
    return f"mã thoát 0x{u:08X} ({code})" + (f": {meaning}" if meaning else "")


class WorkerError(Exception):
    """Lỗi do tiến trình con báo về (thông báo đã có sẵn tên lỗi gốc, in nguyên văn)."""


class WorkerCrashed(WorkerError):
    """Tiến trình con chết đột ngột khi đang đọc tệp."""


def _worker_main(conn, log_name: str) -> None:
    """
    Hàm chạy TRONG tiến trình con: nhận tệp, đọc bằng Docling, gửi đoạn về; lặp tới khi nhận None.
    (Phải là hàm cấp module để Windows tạo tiến trình con kiểu "spawn" tìm thấy.)
    """
    # Tiến trình con trên Windows là một Python mới hoàn toàn: phải tự cấu hình lại
    # bảng mã màn hình, log ra màn hình, log ra tệp + faulthandler (cùng tệp với tiến trình chính)
    from chatbot import logfiles
    from chatbot.cli import _setup_console
    from chatbot.ingest import quiet_library_warnings
    from chatbot.ingest.convert import convert_document, release_gpu_memory

    _setup_console()
    logfiles.setup(log_name)
    quiet_library_warnings()
    logfiles.file_log.info("Tiến trình đọc tài liệu khởi động (PID %d)", os.getpid())

    while True:
        try:
            job = conn.recv()
        except (EOFError, OSError):      # tiến trình chính đã thoát -> con thoát theo
            break
        if job is None:
            break
        src, fhash = job
        try:
            chunks = convert_document(src, fhash)
        except Exception as e:  # noqa: BLE001 – báo về tiến trình chính, tiếp tục nhận tệp sau
            # Traceback đầy đủ chỉ ghi vào tệp log; màn hình chỉ cần dòng tóm tắt của pipeline
            logfiles.file_log.error("Lỗi khi đọc %s", src.rel_path, exc_info=True)
            conn.send(("error", f"{e.__class__.__name__}: {e}"))
        else:
            conn.send(("ok", chunks))
        finally:
            # Trả VRAM PyTorch đang giữ cho driver + ghi mức dùng VRAM/RAM của tệp vào log
            # (lỗi ở bước này không được làm hỏng việc đọc tệp)
            try:
                release_gpu_memory(src.rel_path)
            except Exception:  # noqa: BLE001
                logfiles.file_log.warning("Không trả được VRAM sau %s", src.rel_path, exc_info=True)


class DocumentWorker:
    """
    Phía tiến trình CHÍNH: giữ một tiến trình con để đọc PDF/DOCX.

        worker = DocumentWorker()
        try:
            chunks = worker.convert(src, fhash)   # lỗi -> WorkerError / WorkerCrashed
        finally:
            worker.close()
    """

    def __init__(self, log_name: str = "ingest", target=None):
        self.log_name = log_name           # con ghi log vào cùng tệp logs\<ngày>\<log_name>.log
        self._target = target or _worker_main   # test truyền hàm khác để giả lập con bị sập
        self._proc = None
        self._conn = None

    def _start(self) -> None:
        # "spawn": tạo Python mới sạch (cách duy nhất có trên Windows; trên Linux cũng an toàn
        # hơn "fork" khi tiến trình chính đã có luồng/kết nối mạng)
        ctx = mp.get_context("spawn")
        parent_conn, child_conn = ctx.Pipe()
        self._proc = ctx.Process(target=self._target, args=(child_conn, self.log_name),
                                 name="chatbot-doc-reader", daemon=True)
        self._proc.start()
        child_conn.close()                 # đầu ống của con: tiến trình chính không dùng
        self._conn = parent_conn

    def _reap(self) -> int | None:
        """Dọn tiến trình con đã chết (hoặc treo) và trả về mã thoát của nó."""
        proc, self._proc = self._proc, None
        if self._conn is not None:
            self._conn.close()
            self._conn = None
        if proc is None:
            return None
        proc.join(timeout=10)
        if proc.is_alive():                # đường ống đứt mà con vẫn sống (hiếm) -> tắt hẳn
            proc.kill()
            proc.join(timeout=5)
        return proc.exitcode

    def convert(self, src: SourceFile, fhash: str) -> list[Chunk]:
        """Gửi một tệp cho tiến trình con đọc, chờ nhận danh sách đoạn."""
        if self._proc is None or not self._proc.is_alive():
            if self._proc is not None:
                self._reap()
            self._start()
        try:
            self._conn.send((src, fhash))
            status, payload = self._conn.recv()
        except (EOFError, OSError) as e:   # đường ống đứt = tiến trình con đã chết
            code = self._reap()
            from chatbot import logfiles
            raise WorkerCrashed(
                f"Tiến trình đọc tệp bị SẬP ({describe_exit(code)}). Vị trí sập (nếu ghi được) ở "
                f"cuối {logfiles.current_path(self.log_name)}, tìm dòng 'Windows fatal exception'"
            ) from e
        if status == "error":
            raise WorkerError(payload)
        return payload

    def close(self) -> None:
        """Bảo tiến trình con nghỉ; quá 30 giây chưa thoát thì tắt hẳn."""
        if self._proc is None:
            return
        try:
            if self._proc.is_alive():
                self._conn.send(None)
                self._proc.join(timeout=30)
        except (OSError, EOFError):
            pass
        self._reap()
