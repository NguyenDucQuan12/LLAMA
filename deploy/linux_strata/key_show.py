"""
key_show.py – In API key Strata đang dùng (đọc /opt/ai/config/strata.env).

    sudo python3 key_show.py

Chỉ in đúng một dòng là key, nên dùng được để nạp vào biến môi trường:
    export STRATA_API_KEY="$(sudo python3 key_show.py)"
      $( ... ) = chạy lệnh bên trong rồi lấy chữ nó in ra; export = đặt thành biến môi trường để
      các lệnh gõ sau trong cùng cửa sổ dùng được. Đóng cửa sổ là mất, key không lưu ở đâu cả.
Key này phải GIỐNG dòng API_KEY=... trong .env của chatbot.
Không chép key vào mã nguồn hay commit lên git.
"""
from common import ENV_FILE, die, need_root, read_key

need_root()
key = read_key()
if not key:
    die(f"Chưa có key trong {ENV_FILE}. Chạy install.py trước.")
print(key)
