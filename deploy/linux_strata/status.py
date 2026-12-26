"""
status.py – Trạng thái 3 dịch vụ và 30 dòng log gần nhất của Strata.

    sudo python3 status.py

Theo dõi log trực tiếp:   journalctl -u strata.service -f
Log của watchdog:         journalctl -t strata-watchdog --since today
  journalctl = xem nhật ký của hệ thống; -u <dịch vụ> = chỉ dịch vụ đó; -t <nhãn> = chỉ chương trình
  ghi nhãn đó; -f = hiện tiếp dòng mới (Ctrl+C để thoát); --since today = từ đầu ngày hôm nay.
"""
import subprocess

from common import STRATA, SVC_USER, need_root

need_root()
# systemctl status = trạng thái dịch vụ; --no-pager = in thẳng ra, không mở màn hình cuộn chờ bấm q
out = subprocess.run(["systemctl", "--no-pager", "status", "strata.service",
                      "strata-watchdog.timer", "strata-exporter.service"],
                     capture_output=True, text=True).stdout
print("\n".join(out.splitlines()[:40]))
print()
subprocess.run(["journalctl", "-u", "strata.service", "-n", "30", "--no-pager"])   # -n 30 = 30 dòng cuối
print()
print("Mở Monitor:   sudo python3 monitor.py")
print(f"Trạng thái:   sudo -u {SVC_USER} -H {STRATA} launch --status")
