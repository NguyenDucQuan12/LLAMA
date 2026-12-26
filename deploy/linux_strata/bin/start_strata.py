#!/usr/bin/env python3
"""
start_strata.py – ExecStart của strata.service (thay cho start-strata.sh).

Việc làm:
  1. Đọc /opt/ai/config/strata.conf và API key.
  2. Kiểm tra cổng (>= 1024, chưa bị chương trình khác giữ).
  3. Dựng lệnh "strata launch ..." từ các biến STRATA_* rồi chạy.
     "strata launch --no-tui" chạy engine nền rồi trả về ngay khi đã phục vụ.
  4. Chờ GET /health trả OK (tối đa 15 phút) rồi in "strata launch --status".

Chạy dưới user dịch vụ (aisvc). Chạy tay để xem lỗi trực tiếp:
    sudo -u aisvc -H env AI_ROOT=/opt/ai python3 /opt/ai/bin/start_strata.py
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import strata_lib as sl  # noqa: E402  (nằm cùng thư mục /opt/ai/bin)

HEALTH_TRIES = 300      # số lần thử /health ...
HEALTH_EVERY_S = 3      # ... cách nhau 3 giây  => tối đa 15 phút


def say(msg: str) -> None:
    """In ra journal (journalctl -u strata.service) – flush ngay để thấy theo thời gian thực."""
    print(f"[start-strata] {msg}", flush=True)


def err(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)


def build_args(conf: dict[str, str]) -> list[str]:
    """Dựng danh sách tham số cho "strata launch" từ strata.conf.

    Thứ tự ưu tiên chọn mô hình (giống bản .sh):
      STRATA_MODEL_PATH (tệp GGUF)  >  STRATA_FAMILY + STRATA_MODEL  >  STRATA_PRESET
    Trả về list (không qua shell nên tên preset có dấu cách vẫn an toàn).
    Thiếu mô hình -> ValueError.
    """
    get = lambda k, d="": (conf.get(k) or d).strip()   # noqa: E731
    args = ["launch"]
    if get("STRATA_MODEL_PATH"):
        args += ["--model-path", get("STRATA_MODEL_PATH")]
        if get("STRATA_FAMILY"):
            args += ["--family", get("STRATA_FAMILY")]
    elif get("STRATA_FAMILY") and get("STRATA_MODEL"):
        args += ["--family", get("STRATA_FAMILY"), "--model", get("STRATA_MODEL")]
    elif get("STRATA_PRESET"):
        args += ["--preset", get("STRATA_PRESET")]
    else:
        raise ValueError("strata.conf chưa chọn mô hình: đặt STRATA_PRESET hoặc "
                         "STRATA_FAMILY+STRATA_MODEL hoặc STRATA_MODEL_PATH")
    if get("STRATA_DATA_DIR"):
        args += ["--data-dir", get("STRATA_DATA_DIR")]
    args += ["--context", get("STRATA_CONTEXT", "64k"),
             "--kv", get("STRATA_KV", "int8"),
             "--parallel", get("STRATA_PARALLEL", "1"),
             "--mtp", get("STRATA_MTP", "auto"),
             "--drafting", get("STRATA_DRAFTING", "auto"),
             "--vision", get("STRATA_VISION", "off"),
             "--tune", get("STRATA_TUNE", "skip")]
    if get("STRATA_EFFORT"):
        args += ["--effort", get("STRATA_EFFORT")]
    args += ["--access", get("STRATA_ACCESS", "local")]
    if get("STRATA_LISTEN"):
        args += ["--listen", get("STRATA_LISTEN")]
    # Key truyền bằng TÊN biến môi trường, không truyền giá trị trên dòng lệnh
    args += ["--port", str(sl.port_of(conf)), "--api-key-env", "STRATA_API_KEY"]
    for item in get("STRATA_EXTRA_SET").split():          # "a=1 b=2" -> --set a=1 --set b=2
        args += ["--set", item]
    if get("STRATA_RESTART_IF_DIFFERENT", "0") == "1":
        args.append("--restart")
    args += ["--yes", "--no-tui"]
    return args


def strata_bin() -> str:
    """Đường dẫn chương trình strata: theo PATH (unit đặt sẵn) hoặc /opt/ai/.local/bin/strata."""
    return os.environ.get("STRATA_BIN") or shutil.which("strata") or str(sl.STRATA_BIN)


def check_port(port: int, binary: str) -> None:
    """Cổng < 1024 chỉ root mở được -> dừng. Cổng đã có người giữ -> chỉ cảnh báo."""
    try:
        low = int(Path("/proc/sys/net/ipv4/ip_unprivileged_port_start").read_text().strip())
    except (OSError, ValueError):
        low = 1024
    if port < low:
        err(f"STRATA_PORT={port}: cổng dưới {low} chỉ root mở được, Strata chạy dưới user "
            f"dịch vụ. Dùng cổng >= 1024 (vd. 8068).")
        sys.exit(1)
    if shutil.which("ss"):
        out = subprocess.run(["ss", "-ltnH", f"sport = :{port}"], capture_output=True, text=True).stdout
        busy = bool(out.strip())
        # Nếu chính Strata đang giữ cổng thì "launch --status" thành công -> không cảnh báo
        if busy and subprocess.run([binary, "launch", "--status"], capture_output=True).returncode != 0:
            err(f"CẢNH BÁO: cổng {port} đã có chương trình khác nghe "
                f"(xem: sudo ss -ltnp | grep :{port}). Đổi STRATA_PORT nếu Strata không lên.")


def main() -> int:
    conf = sl.read_conf()
    key = sl.read_key()
    if not key:
        err(f"Thiếu STRATA_API_KEY ({sl.ENV_FILE})")
        return 1
    os.environ["STRATA_API_KEY"] = key           # Strata đọc key từ biến này (--api-key-env)

    binary = strata_bin()
    if not os.access(binary, os.X_OK):
        err(f"Không thấy strata ({binary}). Chạy install.py trước.")
        return 1

    port = sl.port_of(conf)
    check_port(port, binary)
    try:
        args = build_args(conf)
    except ValueError as e:
        err(str(e))
        return 1

    access = conf.get("STRATA_ACCESS") or "local"
    if access in ("lan", "address"):
        err(f"LƯU Ý: STRATA_ACCESS={access}: máy khác trong mạng gọi được API "
            "(HTTP không mã hoá, cần API key).")
    elif access != "local":
        err(f"CẢNH BÁO: STRATA_ACCESS={access} đưa API ra ngoài mạng nội bộ. "
            "Chỉ nên dùng local hoặc lan.")

    say(binary + " " + " ".join(args))
    rc = subprocess.run([binary, *args]).returncode
    if rc != 0:
        err(f"[start-strata] strata launch thoát với mã {rc}")
        return rc

    # "launch --no-tui" trả về khi đã phục vụ; chờ thêm /health cho chắc
    for _ in range(HEALTH_TRIES):
        if sl.health_ok(conf, timeout=3):
            say("/health OK")
            subprocess.run([binary, "launch", "--status"])
            return 0
        time.sleep(HEALTH_EVERY_S)
    err("[start-strata] Hết thời gian chờ /health")
    return 1


if __name__ == "__main__":
    sys.exit(main())
