r"""
logfiles.py – Ghi nhật ký (log) ra tệp, MỖI NGÀY MỘT THƯ MỤC.

    logs\
      2026-12-18\
        ingest.log           chatbot ingest (mọi lần chạy trong ngày ghi nối tiếp vào cùng tệp)
        api.log              chatbot api
        ui.log, chat.log ... mỗi lệnh chatbot một tệp, tên = tên lệnh
        rerank-server.log    llama-server (scripts\model_servers\start.py)
      2026-12-19\
        ...
      rerank-server.pid      số tiến trình của server (để stop.py tắt) – nằm ngoài thư mục ngày

Vì sao chia theo ngày?
    Tra lỗi thường bắt đầu từ "sáng nay lúc 8 giờ..." -> mở thẳng thư mục ngày đó, không phải
    lục một tệp api.log dài nhiều tuần. Lệnh chạy qua nửa đêm (chatbot api, chatbot ui) tự
    chuyển sang thư mục của ngày mới. Thư mục cũ hơn LOG_KEEP_DAYS ngày tự xoá (xem cleanup()).

Dấu vết khi SẬP (faulthandler)
    Thư viện viết bằng C/C++ (torch, EasyOCR, đọc PDF...) khi lỗi nặng có thể làm sập cả tiến
    trình Python ngay lập tức: không có traceback, không chạy except/finally, cửa sổ lệnh chỉ
    quay về dấu nhắc. Bật faulthandler thì ngay trước khi chết Python vẫn kịp ghi vào cuối tệp
    log dạng:
        Windows fatal exception: access violation
        Current thread ... (most recent call first):
          File "...\torch\nn\modules\conv.py", line 456 in _conv_forward
          ...
    -> biết sập ở thư viện nào, hàm nào, lúc đang xử lý tệp nào (dòng log ngay phía trên).
    Ghi chú: faulthandler đôi khi in "Windows fatal exception" cho lỗi mà thư viện TỰ xử lý được
    (chương trình vẫn chạy tiếp bình thường) – khi đó bỏ qua, chỉ quan tâm nếu tiến trình chết thật.

Dòng "Kết thúc ..." cuối mỗi lần chạy
    main() trong cli.py ghi một dòng khi lệnh kết thúc (kèm mã thoát). Lần chạy nào KHÔNG có dòng
    này nghĩa là tiến trình đã chết đột ngột (sập, bị tắt cửa sổ, máy ngủ/tắt).
"""

from __future__ import annotations

import faulthandler
import logging
import os
import re
import shutil
import sys
from datetime import date, timedelta
from pathlib import Path

from chatbot.config import PROJECT_ROOT

# Thư mục gốc chứa các thư mục ngày. Cố định (không đặt trong .env) vì các script
# scripts\model_servers\*.py cũng ghi vào đây. Biến môi trường CHATBOT_LOGS_DIR chỉ dùng
# cho test (để test không ghi vào logs\ thật; tiến trình con cũng nhận được biến này).
LOGS_DIR = Path(os.environ.get("CHATBOT_LOGS_DIR") or PROJECT_ROOT / "logs")

# Định dạng một dòng trong tệp: ngày đã nằm ở tên thư mục nên chỉ cần giờ
FILE_FORMAT = "%(asctime)s %(levelname)-7s %(name)s: %(message)s"
FILE_DATEFMT = "%H:%M:%S"

_DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")

# Logger CHỈ ghi vào tệp (không in ra màn hình): dòng bắt đầu/kết thúc lệnh, traceback chi tiết
# mà màn hình chỉ cần bản tóm tắt. propagate=False để không đi lên root (root in ra màn hình).
file_log = logging.getLogger("chatbot.run")
file_log.propagate = False
file_log.setLevel(logging.INFO)

# Handler đang giữ faulthandler (chỉ một tệp nhận dấu vết khi sập tại một thời điểm)
_crash_holder: "DailyFileHandler | None" = None


def day_dir(day: date | None = None) -> Path:
    """Thư mục log của một ngày (mặc định hôm nay): logs\\2026-12-18 – tự tạo nếu chưa có."""
    p = LOGS_DIR / (day or date.today()).isoformat()
    p.mkdir(parents=True, exist_ok=True)
    return p


def log_path(name: str, day: date | None = None) -> Path:
    """Đường dẫn tệp log `name` trong thư mục ngày, ví dụ log_path("ingest") -> logs\\2026-12-18\\ingest.log"""
    return day_dir(day) / f"{name}.log"


class DailyFileHandler(logging.FileHandler):
    """
    Handler ghi log vào logs\\<ngày>\\<name>.log, sang ngày mới thì tự chuyển tệp.

    name       : tên tệp (không có .log), thường là tên lệnh: "ingest", "api"...
    crash_dump : True = bật faulthandler ghi dấu vết khi sập vào chính tệp này.

    Dùng được trong cấu hình log của uvicorn (dictConfig) bằng
        {"class": "chatbot.logfiles.DailyFileHandler", "name": "api"}
    """

    def __init__(self, name: str, crash_dump: bool = True, encoding: str = "utf-8"):
        self.log_name = name
        self.crash_dump = crash_dump
        self._day = date.today()
        # mode "a": nối tiếp, mọi lần chạy trong ngày chung một tệp (mở để đọc vẫn được khi đang ghi)
        super().__init__(log_path(name, self._day), mode="a", encoding=encoding)
        self.setFormatter(logging.Formatter(FILE_FORMAT, FILE_DATEFMT))
        self._arm_crash_dump()

    def _arm_crash_dump(self) -> None:
        """Trỏ faulthandler vào tệp đang mở (tệp phải mở suốt, faulthandler ghi thẳng vào nó)."""
        global _crash_holder
        if self.crash_dump and self.stream is not None:
            faulthandler.enable(file=self.stream, all_threads=True)
            _crash_holder = self

    def emit(self, record: logging.LogRecord) -> None:
        # logging đã khoá handler trước khi gọi emit() -> đổi tệp ở đây an toàn khi nhiều luồng
        today = date.today()
        if today != self._day and self.stream is not None:
            # Qua nửa đêm: mở tệp của ngày mới TRƯỚC, chuyển faulthandler sang, rồi mới đóng tệp cũ
            # (faulthandler không bao giờ trỏ vào tệp đã đóng)
            old = self.stream
            self._day = today
            self.baseFilename = os.path.abspath(log_path(self.log_name, today))
            self.stream = self._open()
            self._arm_crash_dump()
            old.close()
        super().emit(record)

    def close(self) -> None:
        global _crash_holder
        if _crash_holder is self:
            faulthandler.disable()
            _crash_holder = None
        super().close()


def setup(name: str) -> Path:
    """
    Bật ghi log ra logs\\<hôm nay>\\<name>.log cho tiến trình hiện tại:
      - mọi log của chương trình (root logger) ghi thêm vào tệp, màn hình vẫn in như cũ;
      - file_log (chỉ ghi tệp) dùng cùng tệp;
      - faulthandler ghi dấu vết khi sập vào cuối tệp.
    Trả về đường dẫn tệp log.
    """
    handler = DailyFileHandler(name)
    logging.getLogger().addHandler(handler)
    file_log.addHandler(handler)
    return Path(handler.baseFilename)


def current_path(name: str) -> Path:
    """Tệp log hôm nay của `name` (để in cho người dùng biết mở tệp nào)."""
    return log_path(name)


def start_banner(command: str) -> None:
    """Dòng mở đầu mỗi lần chạy (chỉ ghi tệp) – dễ thấy ranh giới giữa các lần chạy trong ngày."""
    file_log.info("========== chatbot %s | PID %d | Python %s ==========",
                  command, os.getpid(), sys.version.split()[0])


def cleanup(keep_days: int) -> None:
    """
    Xoá thư mục ngày cũ hơn keep_days ngày (LOG_KEEP_DAYS trong .env; 0 = giữ mãi).
    Chỉ xoá thư mục có tên đúng dạng YYYY-MM-DD; tệp/thư mục khác trong logs\\ giữ nguyên.
    Thư mục đang bị khoá (server cũ còn ghi vào) thì bỏ qua, lần sau xoá tiếp.
    """
    if keep_days <= 0 or not LOGS_DIR.is_dir():
        return
    cutoff = date.today() - timedelta(days=keep_days)
    for p in LOGS_DIR.iterdir():
        if not (p.is_dir() and _DAY_RE.fullmatch(p.name)):
            continue
        try:
            if date.fromisoformat(p.name) < cutoff:
                shutil.rmtree(p, ignore_errors=True)
        except ValueError:     # tên giống ngày nhưng không hợp lệ (2026-13-45) -> bỏ qua
            continue
