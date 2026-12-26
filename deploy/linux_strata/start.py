"""
start.py – BƯỚC 3: chạy Strata (systemd) + watchdog, tự chạy khi bật máy.

    sudo python3 start.py

Bật strata.service và strata-watchdog.timer, chờ Strata sẵn sàng (lần đầu vài
phút để nạp mô hình, tối đa 30 phút) rồi in kết quả kiểm tra như health.py.
Lỗi thì tự in cấu hình đang dùng và log của lần khởi động đó.
"""
from common import do_start, need_conf, need_root

need_root()
need_conf()
do_start()
