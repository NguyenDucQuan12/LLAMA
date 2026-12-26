#!/usr/bin/env python3
"""
run_exporter.py – ExecStart của strata-exporter.service.

Đọc cổng Strata trong strata.conf MỖI LẦN khởi động (đổi STRATA_PORT không cần
cài lại unit), rồi thay tiến trình hiện tại bằng exporter chạy trong venv:

    /opt/ai/venv/bin/python /opt/ai/bin/llm_placement_exporter.py
        --listen 127.0.0.1 --port 9501
        --strata-url http://127.0.0.1:<STRATA_PORT> --strata-key-env STRATA_API_KEY
        --process-regex strata

Exporter đọc key từ biến STRATA_API_KEY (unit nạp từ strata.env).
Số liệu xem ở: curl -s http://127.0.0.1:9501/metrics | head
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import strata_lib as sl  # noqa: E402

EXPORTER_PORT = 9501
python = str(sl.AI_ROOT / "venv" / "bin" / "python")
exporter = str(sl.AI_ROOT / "bin" / "llm_placement_exporter.py")
url = sl.base_url(sl.read_conf())

args = [python, exporter,
        "--listen", "127.0.0.1", "--port", str(EXPORTER_PORT),
        "--strata-url", url, "--strata-key-env", "STRATA_API_KEY",
        "--process-regex", "strata"]
print("[strata-exporter] " + " ".join(args), flush=True)
os.execv(python, args)      # không quay lại: systemd theo dõi thẳng tiến trình exporter
