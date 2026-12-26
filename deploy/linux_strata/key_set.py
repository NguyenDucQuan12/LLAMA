"""
key_set.py – Tự gõ API key (gõ ẩn, nhập 2 lần) và áp dụng ngay.

    sudo python3 key_set.py

Key hợp lệ: 16–128 ký tự, chỉ gồm chữ, số và - _ .
Key không bao giờ nằm trên dòng lệnh hay trong lịch sử lệnh (gõ ẩn bằng getpass).
SAU ĐÓ phải sửa API_KEY trong .env của chatbot cho khớp (xem key_tools.py).
"""
import getpass
import re

from common import die, need_root
from key_tools import apply_key

need_root()
key = getpass.getpass("Nhập key mới (16–128 ký tự: chữ, số, - _ .): ")
again = getpass.getpass("Nhập lại: ")
if key != again:
    die("Hai lần nhập không khớp.")
if not re.fullmatch(r"[A-Za-z0-9._-]{16,128}", key):
    die("Key không hợp lệ (16–128 ký tự: chữ, số, - _ .).")
apply_key(key)
