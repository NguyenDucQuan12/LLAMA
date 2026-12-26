#!/usr/bin/env python3
"""
strata_watchdog.py – strata-watchdog.timer gọi mỗi phút (chạy bằng root).

Strata KHÔNG tự khởi động lại khi engine chết. Script này:
  - strata.service đang dừng (dừng có chủ đích)  -> không làm gì;
  - GET /health OK                                -> xoá bộ đếm lỗi;
  - GET /health lỗi                               -> tăng bộ đếm, ghi log;
    lỗi 3 lần LIÊN TIẾP (~3 phút)                 -> systemctl restart strata.service.

Xem log:  journalctl -t strata-watchdog --since today
"""
from __future__ import annotations

import subprocess
import sys
import syslog
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import strata_lib as sl  # noqa: E402

MAX_FAILS = 3
STATE_FILE = Path("/run/qwen4/strata-fail")   # /run bị xoá khi khởi động lại máy


def log(msg: str) -> None:
    """Ghi vào journal với nhãn strata-watchdog (giống "logger -t strata-watchdog")."""
    syslog.openlog("strata-watchdog")
    syslog.syslog(msg)


def main() -> int:
    active = subprocess.run(["systemctl", "is-active", "--quiet", "strata.service"]).returncode == 0
    if not active:
        return 0                                   # đang dừng có chủ đích

    if sl.health_ok(sl.read_conf(), timeout=10):
        STATE_FILE.unlink(missing_ok=True)
        return 0

    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    try:
        fails = int(STATE_FILE.read_text().strip()) + 1
    except (OSError, ValueError):
        fails = 1
    STATE_FILE.write_text(str(fails))
    log(f"/health lỗi lần {fails}")

    if fails >= MAX_FAILS:
        log("Khởi động lại strata.service")
        STATE_FILE.unlink(missing_ok=True)
        subprocess.run(["systemctl", "restart", "strata.service"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
