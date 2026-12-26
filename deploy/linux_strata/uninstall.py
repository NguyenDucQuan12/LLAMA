"""
uninstall.py – Gỡ các dịch vụ systemd của Strata.

    sudo python3 uninstall.py

Chỉ dừng và xoá 4 unit (strata, watchdog service/timer, exporter). GIỮ LẠI mô
hình, cấu hình, API key và chương trình Strata trong /opt/ai – cài lại bằng
install.py là chạy tiếp được ngay.
Muốn xoá hết (KHÔNG lấy lại được, phải tải lại ~22,6 GB mô hình) – xem mục
"Cập nhật Strata, gỡ cài đặt" trong hướng dẫn.
"""
from pathlib import Path

from common import AI_ROOT, UNITS, need_root, ok, run, systemctl

need_root()
# systemctl disable --now <dịch vụ> = tắt tự chạy khi bật máy (disable) VÀ dừng ngay (--now).
# Xoá tệp unit xong phải "daemon-reload" để systemd đọc lại danh sách, quên dịch vụ đã xoá.
for unit in reversed(UNITS):          # timer/watchdog trước, rồi strata, exporter
    systemctl("disable", "--now", unit, check=False)
    Path("/etc/systemd/system", unit).unlink(missing_ok=True)
run(["systemctl", "daemon-reload"])
ok(f"Đã gỡ unit. Giữ lại: {AI_ROOT}/models, {AI_ROOT}/config, {AI_ROOT}/.local/share/strata")
