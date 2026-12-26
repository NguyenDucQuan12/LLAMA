"""
strata_lib.py – Hàm dùng chung cho các script chạy dưới systemd (thư mục bin/).

Tệp này được install.py chép sang /opt/ai/bin cùng với:
    start_strata.py     (strata.service gọi khi khởi động)
    stop_strata.py      (strata.service gọi khi dừng)
    strata_watchdog.py  (strata-watchdog.timer gọi mỗi phút)
    run_exporter.py     (strata-exporter.service)
Các script quản trị (install.py, health.py ...) cũng dùng chung tệp này để đọc
strata.conf, nên chỉ có MỘT cách đọc cấu hình.

Chỉ dùng thư viện có sẵn của Python 3 (chạy bằng /usr/bin/python3 của Ubuntu).
"""
from __future__ import annotations

import os
import shlex
import urllib.error
import urllib.request
from pathlib import Path

# Thư mục cài. systemd truyền AI_ROOT qua "Environment=AI_ROOT=..." trong unit.
AI_ROOT = Path(os.environ.get("AI_ROOT") or "/opt/ai")
CONF_FILE = AI_ROOT / "config" / "strata.conf"   # cấu hình Strata đang dùng
ENV_FILE = AI_ROOT / "config" / "strata.env"     # API key, quyền 600
STRATA_BIN = AI_ROOT / ".local" / "bin" / "strata"
DEFAULT_PORT = 8080                              # cổng mặc định của Strata


def read_kv_file(path: Path) -> dict[str, str]:
    """Đọc tệp dạng shell KEY="VALUE" (strata.conf, strata.env) thành dict.

    Tệp gốc được viết cho bash ("source"), nên giá trị có thể:
      - nằm trong dấu nháy:            STRATA_PRESET="Balanced 64K"
      - kèm chú thích phía sau:        STRATA_KV="int8"   # int8 | q4_0 ...
      - rỗng:                          STRATA_FAMILY=""
    shlex tách giống cách bash hiểu (bỏ nháy, bỏ phần sau dấu #).
    Tệp không tồn tại -> dict rỗng.
    """
    result: dict[str, str] = {}
    if not path.is_file():
        return result
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        if not key.isidentifier():
            continue
        try:
            parts = shlex.split(value, comments=True)
        except ValueError:                 # nháy không đóng: lấy nguyên văn
            parts = [value.strip()]
        result[key] = " ".join(parts)
    return result


def read_conf(path: Path = CONF_FILE) -> dict[str, str]:
    """Cấu hình Strata đang dùng (/opt/ai/config/strata.conf)."""
    return read_kv_file(path)


def read_key(path: Path = ENV_FILE) -> str:
    """API key: ưu tiên biến môi trường (systemd nạp từ strata.env), sau đó đọc tệp."""
    return os.environ.get("STRATA_API_KEY") or read_kv_file(path).get("STRATA_API_KEY", "")


def port_of(conf: dict[str, str]) -> int:
    """Cổng Strata theo STRATA_PORT trong strata.conf (trống -> 8080)."""
    value = conf.get("STRATA_PORT", "").strip()
    return int(value) if value.isdigit() else DEFAULT_PORT


def base_url(conf: dict[str, str]) -> str:
    """Địa chỉ gọi Strata từ CHÍNH máy chủ (luôn qua 127.0.0.1)."""
    return f"http://127.0.0.1:{port_of(conf)}"


def http_get(url: str, key: str = "", timeout: float = 5) -> tuple[int, str, bytes]:
    """GET một URL, trả về (mã HTTP, content-type, nội dung).

    Key đi trong header của chính tiến trình Python, KHÔNG nằm trên dòng lệnh
    (lệnh "ps" của user khác trên máy không thấy được – khác với curl -H ...).
    Không kết nối được -> mã 0.
    """
    req = urllib.request.Request(url)
    if key:
        req.add_header("Authorization", f"Bearer {key}")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.status, resp.headers.get("Content-Type", ""), resp.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", "") if e.headers else "", e.read()
    except (urllib.error.URLError, OSError):
        return 0, "", b""


def health_ok(conf: dict[str, str], timeout: float = 5) -> bool:
    """GET /health (không cần key) trả 200 -> Strata đang phục vụ."""
    status, _, _ = http_get(base_url(conf) + "/health", timeout=timeout)
    return status == 200
