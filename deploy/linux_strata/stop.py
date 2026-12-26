"""
stop.py – Dừng Strata, giải phóng VRAM. Ngắt các câu trả lời đang chạy.

    sudo python3 stop.py

Dừng watchdog trước (để nó không bật Strata lại), rồi dừng strata.service.
Mặc định bật máy lần sau Strata vẫn tự chạy. Muốn tắt luôn tự chạy (bảo trì
dài, nhường GPU cho việc khác): đặt TAT_TU_CHAY_KHI_DUNG = True trong config.py.
Chạy lại: sudo python3 start.py
"""
from common import cfg, do_stop, need_root

need_root()
do_stop(disable=cfg.TAT_TU_CHAY_KHI_DUNG)
