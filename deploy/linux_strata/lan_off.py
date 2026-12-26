"""
lan_off.py – Quay về chỉ máy chạy Qwen4 tự gọi được Strata (127.0.0.1), xoá quy tắc UFW.

    sudo python3 lan_off.py

CHÚ Ý: sau lệnh này chatbot trên máy khác KHÔNG gọi được Qwen4 nữa
(trừ khi dùng SSH tunnel – xem hướng dẫn). Khởi động lại Strata.
Đổi cổng khi đang bật LAN: lan_off.py -> sửa STRATA_PORT -> lan_on.py.
"""
from common import do_restart, need_conf, need_root, ok, run, set_conf, sl
from lan_tools import ufw_active

need_root()
conf = need_conf()
port = sl.port_of(conf)
cidr = conf.get("STRATA_LAN_CIDR", "")

set_conf("STRATA_ACCESS", "local")
# "ufw delete allow ..." = xoá đúng quy tắc mà lan_on.py đã thêm (phải ghi y hệt lúc thêm).
# check=False: quy tắc không còn thì cũng không sao, làm tiếp.
if ufw_active() and cidr:
    run(["ufw", "delete", "allow", "from", cidr, "to", "any", "port", str(port), "proto", "tcp"],
        check=False, capture=True)
    ok(f"UFW: đã xoá quy tắc cho {cidr} -> cổng {port}")
do_restart()
ok(f"Strata chỉ còn nghe 127.0.0.1:{port}")
