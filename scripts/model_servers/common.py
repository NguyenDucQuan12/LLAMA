"""
=============================================================================
 common.py – Phần dùng chung của 3 script setup.py / start.py / stop.py
=============================================================================
 KHÔNG cần sửa tệp này (cấu hình nằm ở config.py cùng thư mục).

 Tệp này làm 3 việc:
   1. Đọc cấu hình của máy đã chọn (MAY_NAY), kiểm tra giá trị có hợp lệ không
      (config.py kiểu cũ có CHON_MAY vẫn đọc được).
   2. Tính sẵn các đường dẫn (thư mục tools, models, logs, tệp model...).
   3. Các hàm nhỏ: in tiêu đề, đọc khoá API trong .env, kiểm tra / tắt tiến trình.
=============================================================================
"""

import csv
import io
import subprocess
import sys
from datetime import date
from pathlib import Path

import config as cfg   # config.py nằm cùng thư mục scripts\model_servers\

# Cho phép in tiếng Việt kể cả khi đầu ra bị chuyển hướng vào tệp
# (mặc định Windows dùng bảng mã cũ, gặp chữ "ệ" sẽ báo lỗi).
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


def fail(msg: str) -> None:
    """In thông báo lỗi rõ ràng rồi DỪNG script (mã thoát 1)."""
    print(f"\n[LỖI] {msg}", file=sys.stderr)
    sys.exit(1)


def step(msg: str) -> None:
    """In tiêu đề một bước cho dễ theo dõi."""
    print(f"\n=== {msg}", flush=True)


# -----------------------------------------------------------------------------
# 1. Đọc + kiểm tra cấu hình
# -----------------------------------------------------------------------------
if sys.platform != "win32":
    fail("Các script này dành cho Windows (tải llama-server.exe bản Windows).")

# Giá trị mặc định của một khối server (khoá nào thiếu trong config.py thì lấy ở đây)
_SERVER_DEFAULTS = {"CHAY": True, "SIZE": "0.6B", "DEVICE": "gpu", "GPU_LAYERS": 99,
                    "CPU_THREADS": 0, "CONTEXT": 4096}


def _from_old_config() -> tuple[str, dict]:
    """config.py KIỂU CŨ (CHON_MAY + khoá phẳng EMBED_PORT, LISTEN_HOST, CHAY_SERVER...)
    -> đổi sang dạng mới để script vẫn chạy. In nhắc nhở chép config.py mới."""
    name = cfg.CHON_MAY
    if name not in cfg.CAU_HINH_MAY:
        fail(f'CHON_MAY = "{name}" không có trong CAU_HINH_MAY (scripts\\model_servers\\config.py).')
    old = cfg.CAU_HINH_MAY[name]
    run = {"ca_hai": ("embed", "rerank"), "rerank": ("rerank",),
           "embed": ("embed",)}.get(old.get("CHAY_SERVER", "ca_hai"), ("embed", "rerank"))
    print('[CHÚ Ý] config.py đang ở KIỂU CŨ (CHON_MAY, CHAY_SERVER...). Vẫn chạy được, nhưng nên '
          "chép config.py mới (MAY_NAY, khối EMBED/RERANK riêng) và điền lại.")

    def block(kind: str, port_key: str, dev_key: str) -> dict:
        return {"CHAY": kind in run, "SIZE": old.get("SIZE", "0.6B"), "PORT": old.get(port_key),
                "DEVICE": old.get(dev_key, "gpu"), "GPU_LAYERS": old.get("GPU_LAYERS", 99),
                "CPU_THREADS": old.get("CPU_THREADS", 0), "CONTEXT": old.get("CONTEXT", 4096)}

    return name, {
        "CHO_MAY_KHAC_GOI": old.get("LISTEN_HOST", "127.0.0.1") != "127.0.0.1",
        "BACKEND": old.get("BACKEND", "cuda"),
        "EMBED": block("embed", "EMBED_PORT", "EMBED_DEVICE"),
        "RERANK": block("rerank", "RERANK_PORT", "RERANK_DEVICE"),
    }


if hasattr(cfg, "MAY_NAY"):
    MAY = cfg.MAY_NAY
    if MAY not in cfg.CAU_HINH_MAY:
        fail(f'MAY_NAY = "{MAY}" không có trong CAU_HINH_MAY. '
             f"Chọn một trong: {', '.join(cfg.CAU_HINH_MAY)} (sửa scripts\\model_servers\\config.py).")
    C = dict(cfg.CAU_HINH_MAY[MAY])          # bản sao thông số của máy đã chọn
else:
    MAY, C = _from_old_config()

# --- Thông số chung của máy ---
if not isinstance(C.get("CHO_MAY_KHAC_GOI"), bool):
    fail(f'Máy "{MAY}": "CHO_MAY_KHAC_GOI" phải là True hoặc False.')
if C.get("BACKEND") not in ("cuda", "vulkan", "cpu"):
    fail(f'Máy "{MAY}": "BACKEND" = {C.get("BACKEND")!r} không hợp lệ. Chọn "cuda", "vulkan" hoặc "cpu".')

# Câu hỏi 2 "ai được gọi server?" -> địa chỉ server nghe
#   127.0.0.1 : chỉ chương trình trên CHÍNH máy này gọi được (máy khác bị từ chối kết nối)
#   0.0.0.0   : mọi card mạng của máy -> máy khác trong mạng gọi được (cần mở tường lửa)
LISTEN_HOST = "0.0.0.0" if C["CHO_MAY_KHAC_GOI"] else "127.0.0.1"

# Giá trị cho phép của từng khoá trong khối EMBED / RERANK (None = số nguyên >= 0)
_HOP_LE = {
    "CHAY": (True, False),
    "SIZE": ("0.6B", "4B", "8B"),
    "PORT": None,
    "DEVICE": ("gpu", "cpu"),
    "GPU_LAYERS": None,
    "CPU_THREADS": None,
    "CONTEXT": None,
}


def _check_block(kind: str) -> dict:
    """Kiểm tra khối "EMBED" / "RERANK" của máy đã chọn, trả về bản đã điền mặc định."""
    raw = C.get(kind)
    if not isinstance(raw, dict):
        fail(f'Máy "{MAY}" thiếu khối "{kind}" trong CAU_HINH_MAY.')
    blk = {**_SERVER_DEFAULTS, **raw}
    if "PORT" not in raw and blk.get("PORT") is None:
        fail(f'Máy "{MAY}", khối "{kind}": thiếu "PORT".')
    for key, allowed in _HOP_LE.items():
        val = blk[key]
        if allowed is not None:
            if val not in allowed or (key == "CHAY" and not isinstance(val, bool)):
                fail(f'Máy "{MAY}", khối "{kind}": "{key}" = {val!r} không hợp lệ. '
                     f'Chọn một trong: {", ".join(map(str, allowed))}.')
        elif not isinstance(val, int) or isinstance(val, bool) or val < 0:
            fail(f'Máy "{MAY}", khối "{kind}": "{key}" = {val!r} phải là số nguyên >= 0.')
    if blk["CHAY"] and blk["DEVICE"] == "gpu" and C["BACKEND"] == "cpu":
        fail(f'Máy "{MAY}": "BACKEND" = "cpu" (bản llama.cpp không có GPU) nhưng khối "{kind}" có '
             f'"DEVICE" = "gpu". Đặt "DEVICE": "cpu", hoặc đổi BACKEND rồi chạy lại setup.py.')
    return blk


EMBED = _check_block("EMBED")
RERANK = _check_block("RERANK")
if EMBED["PORT"] == RERANK["PORT"]:
    fail('Hai khối "EMBED" và "RERANK" phải dùng hai "PORT" khác nhau.')

# -----------------------------------------------------------------------------
# 2. Đường dẫn
# -----------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parents[2]         # thư mục dự án (scripts\model_servers\ -> lên 2 cấp)
TOOLS = ROOT / "tools"
LLAMA_DIR = TOOLS / "llama.cpp"                    # llama-server.exe + các tệp .dll
LLAMA_SRC = TOOLS / "llama.cpp-src"                # mã nguồn llama.cpp: chỉ cần khi chuyển reranker sang GGUF
SERVER_EXE = LLAMA_DIR / "llama-server.exe"
VERSION_FILE = LLAMA_DIR / "VERSION.txt"           # ghi tên bản llama.cpp đã tải (vd b7400)
MODELS = ROOT / "models"
LOGS = ROOT / "logs"


def _server(name: str, label: str, blk: dict, model_name: str, env_prefix: str,
            extra: list[str]) -> dict:
    """Gom mọi thông tin của một server vào một dict cho setup/start/stop dùng."""
    return {
        "name": name,                    # tên ngắn: đặt tên tệp log/pid
        "label": label,                  # tên hiển thị
        "run": blk["CHAY"],
        "size": blk["SIZE"],
        "port": blk["PORT"],
        "device": blk["DEVICE"],
        "gpu_layers": blk["GPU_LAYERS"],
        "cpu_threads": blk["CPU_THREADS"],
        "context": blk["CONTEXT"],
        "model_name": f"{model_name}-{blk['SIZE']}",              # tên ghi trong .env của chatbot
        "model": MODELS / f"{model_name}-{blk['SIZE']}-Q8_0.gguf",  # tệp GGUF
        "env": env_prefix,               # EMBED / RERANK -> EMBED_URL, EMBED_MODEL...
        "extra": extra,                  # cờ riêng của llama-server
    }


# Hai server. Cờ riêng của llama-server:
#   --embedding --pooling last : bật /v1/embeddings, lấy vector của token cuối
#                                (đúng cách Qwen3-Embedding được huấn luyện)
#   --reranking                : bật /v1/rerank (mẫu prompt yes/no nằm sẵn trong GGUF)
# ALL_SERVERS : cả hai – stop.py luôn tắt hết, kể cả server đã chạy trước khi đổi "CHAY".
# SERVERS     : chỉ các server có "CHAY": True – setup.py/start.py dùng.
ALL_SERVERS = [
    _server("embed", "embedding", EMBED, "Qwen3-Embedding", "EMBED", ["--embedding", "--pooling", "last"]),
    _server("rerank", "rerank", RERANK, "Qwen3-Reranker", "RERANK", ["--reranking"]),
]
SERVERS = [srv for srv in ALL_SERVERS if srv["run"]]


def pid_file(name: str) -> Path:
    """logs\\<tên>-server.pid – nằm ngay trong logs\\ (KHÔNG theo ngày) để stop.py luôn tìm thấy."""
    return LOGS / f"{name}-server.pid"


def log_file(name: str) -> Path:
    """
    Nhật ký llama-server: logs\\<ngày khởi động>\\<tên>-server.log, ví dụ
    logs\\2026-12-18\\rerank-server.log (cùng thư mục ngày với log của chatbot).
    Server chạy nhiều ngày thì vẫn ghi vào tệp của ngày khởi động.
    """
    day_dir = LOGS / date.today().isoformat()
    day_dir.mkdir(parents=True, exist_ok=True)
    return day_dir / f"{name}-server.log"


def lan_ip() -> str:
    """IP của máy này trong mạng LAN (dạng 172.16.34.250) – để in URL cho máy khác.
    Mở socket UDP "giả" tới một địa chỉ ngoài: không gửi gói tin nào, chỉ để hệ điều
    hành chọn card mạng đi ra ngoài, rồi đọc địa chỉ của card đó."""
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return s.getsockname()[0]
    except OSError:
        return "<IP-máy-này>"


def print_config() -> None:
    """In cấu hình đang dùng + các dòng .env tương ứng cho máy chạy chatbot."""
    print(f'Cấu hình: máy "{MAY}" (MAY_NAY trong scripts\\model_servers\\config.py)')
    who = ("máy khác trong mạng cũng gọi được (0.0.0.0)" if C["CHO_MAY_KHAC_GOI"]
           else "chỉ chương trình trên chính máy này gọi được (127.0.0.1)")
    print(f"   CHO_MAY_KHAC_GOI = {C['CHO_MAY_KHAC_GOI']}  -> {who}")
    print(f"   BACKEND          = {C['BACKEND']}")
    for srv in ALL_SERVERS:
        if not srv["run"]:
            print(f"   {srv['label']:<10}: KHÔNG chạy trên máy này")
            continue
        dev = (f"gpu, GPU_LAYERS {srv['gpu_layers']}" if srv["device"] == "gpu"
               else f"cpu, CPU_THREADS {srv['cpu_threads'] or 'tự chọn'}")
        print(f"   {srv['label']:<10}: {srv['model_name']}  cổng {srv['port']}  ({dev}, "
              f"CONTEXT {srv['context']})")

    running = [srv for srv in ALL_SERVERS if srv["run"]]
    if not running:
        return
    print("\n   Dòng tương ứng trong .env của MÁY CHẠY CHATBOT:")
    print("     - chatbot chạy trên CHÍNH máy này:")
    for srv in running:
        print(f"         {srv['env']}_URL=http://127.0.0.1:{srv['port']}/v1   "
              f"{srv['env']}_MODEL={srv['model_name']}")
    if C["CHO_MAY_KHAC_GOI"]:
        ip = lan_ip()
        print("     - chatbot chạy trên MÁY KHÁC:")
        for srv in running:
            print(f"         {srv['env']}_URL=http://{ip}:{srv['port']}/v1   "
                  f"{srv['env']}_MODEL={srv['model_name']}")
    else:
        print("     - chatbot ở máy khác KHÔNG gọi được (CHO_MAY_KHAC_GOI = False).")


# -----------------------------------------------------------------------------
# 3. Hàm nhỏ
# -----------------------------------------------------------------------------
def read_api_key() -> str:
    """Khoá API: lấy API_KEY trong cấu hình, để trống thì đọc EMBED_API_KEY trong .env."""
    if cfg.API_KEY.strip():
        return cfg.API_KEY.strip()
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            line = line.strip()
            if line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key.strip() == "EMBED_API_KEY":
                # bỏ chú thích cuối dòng và dấu ngoặc nếu có: EMBED_API_KEY="abc"  # ...
                value = value.split(" #", 1)[0].strip().strip('"').strip("'")
                if value:
                    return value
    fail("Thiếu khoá API: đặt EMBED_API_KEY trong .env, hoặc điền API_KEY "
         "trong scripts\\model_servers\\config.py (BƯỚC 3).")
    return ""  # không tới được (fail đã thoát), chỉ để trình soạn thảo khỏi báo


def process_name(pid: int) -> str | None:
    """Tên chương trình đang chạy với số tiến trình (PID) này, hoặc None nếu không còn.

    Dùng lệnh có sẵn của Windows: tasklist /FI "PID eq 1234" /FO CSV /NH
    Kết quả dạng:  "llama-server.exe","1234","Console","1","50.000 K"
    """
    out = subprocess.run(
        ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
        capture_output=True, text=True, encoding="oem", errors="replace",
    ).stdout
    for row in csv.reader(io.StringIO(out)):
        if len(row) >= 2 and row[1] == str(pid):
            return row[0]
    return None


def running_server_pid(name: str) -> int | None:
    """PID của server `name` nếu nó ĐANG chạy (đọc logs\\<name>-server.pid).

    Kiểm tra thêm tên tiến trình là llama-server: Windows có thể cấp lại số PID cũ
    cho một chương trình khác sau khi server đã tắt.
    """
    pf = pid_file(name)
    if not pf.exists():
        return None
    try:
        pid = int(pf.read_text(encoding="utf-8-sig", errors="ignore").strip())
    except ValueError:
        return None
    pname = process_name(pid)
    if pname and pname.lower().startswith("llama-server"):
        return pid
    return None
