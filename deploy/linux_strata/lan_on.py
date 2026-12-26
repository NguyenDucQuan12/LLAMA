"""
lan_on.py – Cho các máy khác trong mạng LAN (máy hỏi đáp, máy phát triển) gọi API Strata.

    sudo python3 lan_on.py

Dải mạng được phép: LAN_CIDR trong config.py. "" = tự lấy mạng của card mạng chính,
ví dụ 172.16.34.0/24 (mọi máy có IP 172.16.34.x); "<IP máy hỏi đáp>/32", ví dụ
"172.16.34.250/32" = chỉ đúng máy đó. Các IP này chỉ là ví dụ.

Ba việc:
  1. Đặt STRATA_ACCESS="lan" và STRATA_LAN_CIDR trong /opt/ai/config/strata.conf.
  2. UFW đang bật: thêm quy tắc chỉ cho dải mạng đó vào cổng Strata (tcp). Lần trước đã
     mở cho dải khác thì xoá quy tắc cũ, nếu không dải cũ vẫn gọi được.
  3. Khởi động lại Strata (ngắt các câu trả lời đang chạy).

LƯU Ý: API là HTTP thường – key và nội dung hội thoại đi qua mạng KHÔNG mã hoá.
Chỉ dùng trong mạng nội bộ tin cậy.
"""
import ipaddress

from common import cfg, die, do_restart, log, need_conf, need_root, ok, run, set_conf, sl, warn
from lan_tools import default_iface, ufw_active

need_root()
conf = need_conf()
port = sl.port_of(conf)

iface = default_iface()
cidr = cfg.LAN_CIDR.strip() or (str(iface.network) if iface else "")
if not cidr:
    die("Không tự xác định được mạng LAN. Đặt LAN_CIDR trong config.py, vd. \"172.16.34.0/24\".")
try:
    cidr = str(ipaddress.ip_network(cidr, strict=False))
except ValueError:
    die(f"LAN_CIDR không hợp lệ: {cidr}")

old_cidr = conf.get("STRATA_LAN_CIDR", "")      # dải đã mở lần trước (đọc trước khi ghi giá trị mới)
log(f"Cho mạng {cidr} gọi Strata ở cổng {port}")
set_conf("STRATA_ACCESS", "lan")
set_conf("STRATA_LAN_CIDR", cidr)
if ufw_active():
    # Đổi LAN_CIDR (ví dụ thu hẹp từ cả mạng xuống một máy) thì phải xoá quy tắc của dải cũ.
    # UFW cho qua nếu có BẤT KỲ quy tắc nào khớp, nên để lại quy tắc cũ là vẫn mở cho cả mạng.
    if old_cidr and old_cidr != cidr:
        gone = run(["ufw", "delete", "allow", "from", old_cidr, "to", "any", "port", str(port),
                    "proto", "tcp"], check=False, capture=True)
        if gone.returncode == 0:
            ok(f"UFW: không còn quy tắc của dải cũ {old_cidr} -> cổng {port}")
        else:
            warn(f"UFW: CHƯA xoá được quy tắc của dải cũ {old_cidr}, dải đó vẫn gọi được cổng {port}. "
                 "Xem \"sudo ufw status numbered\" rồi xoá bằng \"sudo ufw delete <số thứ tự>\".")
    # ufw allow from <dải mạng> to any port <cổng> proto tcp = chỉ máy có IP trong dải đó được kết
    # nối TCP vào cổng này. "comment" = ghi chú hiện trong "ufw status", để biết quy tắc từ đâu ra.
    run(["ufw", "allow", "from", cidr, "to", "any", "port", str(port), "proto", "tcp",
         "comment", "Strata API (lan_on.py)"], capture=True)
    ok(f"UFW: cho phép {cidr} -> cổng {port}/tcp")
else:
    warn(f"UFW không bật: mọi máy kết nối được tới máy này đều gọi được cổng {port} "
         "(vẫn cần API key).")

do_restart()

ip = str(iface.ip) if iface else "<IP-máy-chủ>"
print()
ok(f"Từ máy khác trong LAN gọi:  http://{ip}:{port}/v1   (header Authorization: Bearer <key>)")
print("  Dòng cần ghi vào .env của chatbot:  sudo python3 chatbot_env.py")
