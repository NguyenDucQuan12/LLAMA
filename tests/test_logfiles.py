"""
Test: nhật ký theo ngày (logfiles.py) và đọc tài liệu trong tiến trình con (ingest/worker.py).

Tình huống thật (18/12/2026, máy nạp): "chatbot ingest" tự thoát không báo lỗi khi tới tệp PDF
scan đầu tiên – thư viện C (torch/OCR/đọc PDF) làm sập cả tiến trình Python. Giờ phải:
  1. log ghi vào logs\\<ngày>\\<lệnh>.log, qua nửa đêm tự chuyển thư mục;
  2. khi tiến trình sập thật, faulthandler kịp ghi chồng lời gọi vào tệp log;
  3. tiến trình con đọc tệp bị sập -> tiến trình chính nhận WorkerCrashed kèm mã thoát,
     và tệp sau vẫn đọc được bằng tiến trình con mới.
Mọi log ghi vào thư mục tạm (CHATBOT_LOGS_DIR), không đụng logs\\ thật.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
import textwrap
from datetime import date
from pathlib import Path

import pytest

from chatbot import logfiles
from chatbot.ingest.scan import SourceFile
from chatbot.ingest.worker import DocumentWorker, WorkerCrashed, WorkerError, describe_exit


@pytest.fixture()
def logs_dir(tmp_path, monkeypatch):
    """Ghi log vào thư mục tạm – cả tiến trình này lẫn tiến trình con (qua biến môi trường)."""
    d = tmp_path / "logs"
    monkeypatch.setattr(logfiles, "LOGS_DIR", d)
    monkeypatch.setenv("CHATBOT_LOGS_DIR", str(d))
    return d


class _FakeDate(date):
    """date.today() trả ngày tự đặt -> giả lập qua nửa đêm."""
    current = date(2026, 12, 18)

    @classmethod
    def today(cls):
        return cls.current


def test_daily_handler_switches_folder_at_midnight(logs_dir, monkeypatch):
    monkeypatch.setattr(logfiles, "date", _FakeDate)
    _FakeDate.current = date(2026, 12, 18)
    h = logfiles.DailyFileHandler("api", crash_dump=False)   # không đụng faulthandler của pytest
    lg = logging.getLogger("test.daily")
    lg.addHandler(h)
    lg.propagate = False
    try:
        lg.warning("dòng ngày 18")
        _FakeDate.current = date(2026, 12, 19)
        lg.warning("dòng ngày 19")
    finally:
        lg.removeHandler(h)
        h.close()
    day18 = (logs_dir / "2026-12-18" / "api.log").read_text(encoding="utf-8")
    day19 = (logs_dir / "2026-12-19" / "api.log").read_text(encoding="utf-8")
    assert "dòng ngày 18" in day18 and "dòng ngày 19" not in day18
    assert "dòng ngày 19" in day19


def test_cleanup_removes_only_old_day_folders(logs_dir):
    old = logs_dir / "2000-01-01"
    recent = logs_dir / date.today().isoformat()
    other = logs_dir / "ghi-chu"
    for d in (old, recent, other):
        d.mkdir(parents=True)
    (logs_dir / "rerank-server.pid").write_text("123")
    logfiles.cleanup(30)
    assert not old.exists()
    assert recent.exists() and other.exists() and (logs_dir / "rerank-server.pid").exists()


def test_crash_dump_written_to_log_file(logs_dir):
    """Tiến trình sập thật (truy cập sai bộ nhớ) -> cuối tệp log có chồng lời gọi."""
    script = textwrap.dedent("""
        import faulthandler
        from chatbot import logfiles
        logfiles.setup("crashtest")
        logfiles.file_log.info("sắp sập")
        faulthandler._sigsegv()
    """)
    r = subprocess.run([sys.executable, "-c", script], env={**os.environ}, capture_output=True, timeout=120)
    assert r.returncode != 0
    text = logfiles.current_path("crashtest").read_text(encoding="utf-8", errors="replace")
    assert "sắp sập" in text
    assert "most recent call first" in text      # faulthandler đã ghi chồng lời gọi


def test_describe_exit():
    assert "0xC0000005" in describe_exit(3221225477)
    assert "truy cập sai bộ nhớ" in describe_exit(-1073741819)   # cùng mã, dạng số có dấu
    assert "0x00000007" in describe_exit(7)
    assert describe_exit(None) == "không rõ mã thoát"


def _crashing_worker(conn, log_name):
    """Giả lập tiến trình con bị thư viện C làm sập khi đang đọc tệp."""
    conn.recv()
    os._exit(0xC0000005 if sys.platform == "win32" else 139)


def _src(tmp_path: Path, name: str) -> SourceFile:
    p = tmp_path / name
    return SourceFile(path=p, rel_path=name, doc_id="x")


def test_worker_crash_is_reported(logs_dir, tmp_path):
    w = DocumentWorker("ingest", target=_crashing_worker)
    try:
        with pytest.raises(WorkerCrashed, match="SẬP"):
            w.convert(_src(tmp_path, "a.pdf"), "h")
        assert w._proc is None                    # đã dọn, lần sau tự tạo tiến trình mới
    finally:
        w.close()


def test_real_worker_error_then_reuse(logs_dir, tmp_path):
    """Lỗi Python thường (tệp không tồn tại) -> WorkerError, tiến trình con vẫn sống và dùng tiếp."""
    w = DocumentWorker("ingest")
    try:
        with pytest.raises(WorkerError):
            w.convert(_src(tmp_path, "khong-co.pdf"), "h")
        pid = w._proc.pid
        with pytest.raises(WorkerError):
            w.convert(_src(tmp_path, "khong-co-2.pdf"), "h")
        assert w._proc.pid == pid                 # cùng một tiến trình con
    finally:
        w.close()
    assert "Lỗi khi đọc khong-co.pdf" in logfiles.current_path("ingest").read_text(encoding="utf-8")
