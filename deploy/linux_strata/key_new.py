"""
key_new.py – Sinh API key ngẫu nhiên mới (48 ký tự) và áp dụng ngay.

    sudo python3 key_new.py

Dùng khi key bị lộ. Strata tự khởi động lại (ngắt câu trả lời đang chạy).
SAU ĐÓ phải sửa API_KEY trong .env của chatbot cho khớp (xem key_tools.py).
"""
from common import need_root, new_key
from key_tools import apply_key

need_root()
apply_key(new_key())
