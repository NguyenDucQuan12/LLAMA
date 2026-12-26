"""
lan_tools.py – Phần dùng chung của lan_on.py / lan_off.py / lan_status.py
(không chạy trực tiếp).

Mạng LAN và tường lửa:
  - Strata mặc định chỉ nghe 127.0.0.1: chỉ chính máy chạy Qwen4 gọi được.
  - Chatbot chạy trên máy khác (máy hỏi đáp, máy phát triển) nên phải bật
    STRATA_ACCESS="lan" để Strata nghe mọi địa chỉ của máy.
  - Nếu UFW đang bật: thêm quy tắc chỉ cho dải mạng LAN_CIDR vào cổng Strata.
"""
from __future__ import annotations

import ipaddress
import subprocess

from common import have


def default_dev() -> str:
    """Card mạng có đường đi mặc định (vd. eno1), lấy từ "ip -4 route show default".

    Lệnh này in đường mạng máy dùng để đi ra ngoài, dạng "default via <cổng mạng> dev eno1 ...";
    tên đứng sau chữ "dev" là card mạng chính. Máy có nhiều card (Docker cũng tạo card ảo) nên
    phải hỏi như vậy mới biết card nào nối với mạng nội bộ.
    """
    out = subprocess.run(["ip", "-4", "route", "show", "default"],
                         capture_output=True, text=True).stdout.split()
    return out[out.index("dev") + 1] if "dev" in out else ""


def default_iface() -> ipaddress.IPv4Interface | None:
    """Địa chỉ/mạng của card mạng chính, dạng 172.16.34.102/24 (IP ví dụ; "/24" = cỡ của dải mạng)."""
    dev = default_dev()
    if not dev:
        return None
    # ip addr show dev <card> = xem địa chỉ của một card; -4 = chỉ IPv4; -o = in mỗi địa chỉ một dòng
    out = subprocess.run(["ip", "-4", "-o", "addr", "show", "dev", dev],
                         capture_output=True, text=True).stdout.split()
    # dòng dạng: "2: eno1    inet 172.16.34.102/24 brd ... scope global eno1"
    if "inet" not in out:
        return None
    return ipaddress.ip_interface(out[out.index("inet") + 1])


def ufw_active() -> bool:
    """Tường lửa UFW có đang bật không ("ufw status" in "Status: active").
    Tắt thì không cần thêm quy tắc: mọi cổng đang nghe đều gọi được từ mạng."""
    if not have("ufw"):
        return False
    out = subprocess.run(["ufw", "status"], capture_output=True, text=True).stdout
    return "Status: active" in out
