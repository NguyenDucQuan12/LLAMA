#!/usr/bin/env python3
"""
stop_strata.py – ExecStop của strata.service (thay cho stop-strata.sh).

Gọi "strata launch --stop" để Strata tắt engine gọn gàng. Lỗi cũng bỏ qua:
sau bước này systemd vẫn dừng mọi tiến trình còn lại trong cgroup của unit.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import strata_lib as sl  # noqa: E402

binary = os.environ.get("STRATA_BIN") or shutil.which("strata") or str(sl.STRATA_BIN)
try:
    subprocess.run([binary, "launch", "--stop"])
except OSError as e:
    print(f"[stop-strata] Không chạy được {binary}: {e}", file=sys.stderr)
sys.exit(0)
