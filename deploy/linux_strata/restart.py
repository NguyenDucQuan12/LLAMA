"""
restart.py – Khởi động lại Strata (stop.py rồi start.py).

    sudo python3 restart.py

Dùng sau khi sửa /opt/ai/config/strata.conf hoặc strata.env, hoặc sau install.py.
Ngắt các câu trả lời đang chạy: chatbot sẽ báo lỗi cho câu hỏi đang dở.
"""
from common import do_restart, need_conf, need_root

need_root()
need_conf()
do_restart()
