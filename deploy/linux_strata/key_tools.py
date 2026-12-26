"""
key_tools.py – Phần dùng chung của key_new.py và key_set.py (không chạy trực tiếp).

Áp dụng một API key mới:
  1. Ghi vào /opt/ai/config/strata.env (quyền 600) – NƠI DUY NHẤT quyết định key:
     mỗi lần khởi động, strata.service nạp tệp này và truyền cho Strata.
  2. Cập nhật key cho bộ giám sát Grafana (nếu đã cài) và exporter.
  3. Strata đang chạy -> khởi động lại để dùng key mới (ngắt câu trả lời đang chạy).
  4. In key mới. SAU ĐÓ PHẢI sửa API_KEY trong .env của MỌI máy chạy chatbot rồi
     chạy lại "chatbot api", nếu không chatbot báo lỗi 401.
"""
from __future__ import annotations

from common import (ENV_FILE, die, do_restart, is_active, log, ok, systemctl,
                    update_monitoring, write_key_file)


def apply_key(key: str) -> None:
    if not ENV_FILE.parent.is_dir():
        die(f"Chưa có {ENV_FILE.parent}. Chạy install.py trước.")
    write_key_file(key)
    ok(f"Đã ghi key mới vào {ENV_FILE}")
    update_monitoring(key)
    # try-restart = chỉ khởi động lại nếu dịch vụ ĐANG chạy (máy không cài exporter thì bỏ qua)
    systemctl("try-restart", "strata-exporter.service", check=False)
    if is_active():
        log("Khởi động lại Strata để dùng key mới (ngắt các câu trả lời đang chạy)…")
        do_restart()
    else:
        log("Strata đang dừng: key mới có hiệu lực ở lần start.py tới.")
    print()
    print(f"Key mới:  {key}")
    print("Cập nhật key này cho mọi ứng dụng đang gọi API:")
    print("  - chatbot: dòng API_KEY=... trong tệp .env (máy Windows), rồi chạy lại 'chatbot api'")
    print("  - trang web Strata: dán lại key khi được hỏi")
