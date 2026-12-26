"""
chatbot_env.py – In các dòng cần chép vào tệp .env của máy chạy CHATBOT.

    sudo python3 chatbot_env.py

Chatbot gọi Qwen4 qua API kiểu OpenAI của Strata, cần đúng 3 giá trị:
    LLM_BASE_URL = http://<IP máy chạy Qwen4>:<STRATA_PORT>/v1
    LLM_MODEL    = tên mô hình mà GET /v1/models trả về
    API_KEY      = key trong /opt/ai/config/strata.env

Script đọc 3 giá trị đó ngay trên máy chạy Qwen4, kiểm tra Strata có đang nghe mạng
LAN không (nếu không, máy chạy chatbot không gọi được), rồi in sẵn các dòng .env.
IP được tự lấy từ card mạng của máy, không phải gõ tay.
Màn hình sẽ HIỆN KEY: đừng chụp màn hình / dán vào nơi công khai.
"""
import json
import subprocess

from common import read_key, need_conf, need_root, sl, warn
from lan_tools import default_iface

need_root()
conf = need_conf()
port = sl.port_of(conf)
key = read_key()

status, _, body = sl.http_get(sl.base_url(conf) + "/v1/models", key, timeout=10)
if status == 200:
    model = json.loads(body)["data"][0]["id"]
else:
    model = "<chưa lấy được: Strata chưa chạy? chạy health.py>"
    warn(f"GET /v1/models trả mã {status}.")

iface = default_iface()
ip = str(iface.ip) if iface else "<IP-máy-chủ>"

access = conf.get("STRATA_ACCESS") or "local"
# ss -ltnH "sport = :<cổng>" = liệt kê địa chỉ đang chờ kết nối ở đúng cổng này (giải thích từng
# cờ: lan_status.py)
out = subprocess.run(["ss", "-ltnH", f"sport = :{port}"], capture_output=True, text=True).stdout
# Mỗi dòng: State Recv-Q Send-Q Địa-chỉ-nghe Peer -> chỉ lấy cột 4 (cột Peer luôn là 0.0.0.0:*)
listening = [line.split()[3] for line in out.splitlines() if len(line.split()) >= 4]
lan_ok = any(a.startswith(("0.0.0.0:", "*:", "[::]:", f"{ip}:")) for a in listening)
if access == "local" or not lan_ok:
    warn(f"Strata đang chỉ nghe 127.0.0.1 (STRATA_ACCESS={access}): máy Windows chưa gọi được.")
    warn("Chạy:  sudo python3 lan_on.py")

print()
print("# ---- Chép 3 dòng dưới vào .env của chatbot (thay các dòng cùng tên) ----")
print(f"LLM_BASE_URL=http://{ip}:{port}/v1")
print(f"LLM_MODEL={model}")
print(f"API_KEY={key}")
print("# -------------------------------------------------------------------------")
print("Rồi trên máy Windows:  chatbot check   (dòng 'Qwen4 (Strata)' phải là [ OK ])")
