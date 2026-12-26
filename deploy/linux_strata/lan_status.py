"""
lan_status.py – Xem Strata đang nghe ở đâu và tường lửa cho phép gì.

    sudo python3 lan_status.py

Đúng khi đã bật LAN:
  - "Đang nghe" có 0.0.0.0:8068 (hoặc *:8068) = nhận kết nối ở mọi địa chỉ của máy. Nếu chỉ thấy
    <IP máy này>:8068 (ví dụ 172.16.34.102:8068) mà không có 127.0.0.1 thì health.py và watchdog
    chạy trên chính máy này sẽ báo lỗi, vì chúng gọi Strata qua 127.0.0.1.
  - UFW (nếu bật) có dòng: 8068/tcp ALLOW <dải mạng của bạn>, ví dụ 172.16.34.0/24
"""
import subprocess

from common import need_conf, need_root, sl
from lan_tools import ufw_active

need_root()
conf = need_conf()
port = sl.port_of(conf)
print(f"STRATA_ACCESS: {conf.get('STRATA_ACCESS') or 'local'}   "
      f"STRATA_LAN_CIDR: {conf.get('STRATA_LAN_CIDR') or '-'}   cổng: {port}")

# ss = liệt kê kết nối mạng của máy:
#   -l chỉ các cổng đang CHỜ kết nối ("nghe") · -t chỉ TCP · -n in số cổng thay vì tên dịch vụ
#   -H bỏ dòng tiêu đề · "sport = :8068" chỉ lấy đúng cổng này
print("Đang nghe:")
out = subprocess.run(["ss", "-ltnH", f"sport = :{port}"], capture_output=True, text=True).stdout
for line in out.splitlines():
    print("  " + line.split()[3])          # cột 4 = địa chỉ:cổng đang nghe
if not out.strip():
    print("  (không có gì – Strata chưa chạy?)")

if ufw_active():
    print(f"UFW (cổng {port}):")
    rules = subprocess.run(["ufw", "status"], capture_output=True, text=True).stdout.splitlines()
    mine = [r for r in rules if r.startswith((f"{port}/", f"{port} "))]
    print("\n".join("  " + r for r in mine) if mine else "  (không có quy tắc)")
else:
    print("UFW: không bật")
