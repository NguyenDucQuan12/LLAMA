"""
monitor.py – Mở màn hình Monitor của Strata cho phiên đang chạy.

    sudo python3 monitor.py

Xem trực tiếp token/giây, VRAM, số expert trong VRAM, CPU, nhiệt độ.
Thoát bằng q: chỉ đóng màn hình, Strata vẫn chạy dưới systemd.
Cách đọc từng ô: docs/STRATA_MONITOR.md.
Key được nạp vào môi trường của tiến trình Strata, không nằm trên dòng lệnh.
"""
from common import STRATA, as_svc, die, is_active, need_conf, need_root, sl

need_root()
conf = need_conf()
if not is_active():
    die("strata.service chưa chạy. Chạy start.py trước.")
as_svc([str(STRATA), "monitor", "--url", sl.base_url(conf), "--credential-env", "STRATA_API_KEY"],
       with_key=True, check=False)
