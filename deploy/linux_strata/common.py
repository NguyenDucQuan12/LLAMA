"""
=============================================================================
 common.py – Phần dùng chung của mọi script (thay cho common/linux/lib.sh)
=============================================================================
 KHÔNG cần sửa tệp này (cấu hình nằm ở config.py cùng thư mục).

 Gồm 4 nhóm:
   1. In thông báo, hỏi [c/K], chạy lệnh, kiểm tra quyền root.
   2. Chạy lệnh DƯỚI USER DỊCH VỤ (aisvc) – có hoặc không kèm API key.
   3. Cài đặt: tạo user/thư mục, ghi key, chép unit systemd, venv exporter.
   4. Thao tác dịch vụ: start / stop / restart / kiểm tra sức khoẻ.
      (start.py, stop.py, restart.py, key_new.py, lan_on.py... đều gọi về đây)
=============================================================================
"""
from __future__ import annotations

import grp
import hashlib
import json
import os
import pwd
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent          # thư mục bộ script (deploy/linux_strata)
sys.path.insert(0, str(HERE / "bin"))           # để import strata_lib trong bin/

import config as cfg       # noqa: E402  config.py cùng thư mục
import strata_lib as sl    # noqa: E402  bin/strata_lib.py

# In tiếng Việt an toàn kể cả khi đầu ra bị chuyển hướng vào tệp
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

# -----------------------------------------------------------------------------
# Đường dẫn (tính từ config.py)
# -----------------------------------------------------------------------------
AI_ROOT = Path(cfg.AI_ROOT)
SVC_USER = cfg.SVC_USER
os.environ["AI_ROOT"] = str(AI_ROOT)            # strata_lib đọc biến này

CONF_FILE = AI_ROOT / "config" / "strata.conf"  # cấu hình Strata ĐANG DÙNG
ENV_FILE = AI_ROOT / "config" / "strata.env"    # API key (quyền 600)
STRATA = AI_ROOT / ".local" / "bin" / "strata"  # chương trình Strata Terminal
BIN_DIR = AI_ROOT / "bin"                       # script chạy dưới systemd
VENV_PY = AI_ROOT / "venv" / "bin" / "python"   # Python của exporter / bench
RUN_DEFAULTS = AI_ROOT / ".config" / "strata" / "run-defaults.json"
MONITORING = AI_ROOT / "monitoring"             # bộ giám sát Grafana (nếu đã cài)

UNITS = ("strata.service", "strata-watchdog.service", "strata-watchdog.timer",
         "strata-exporter.service")

# Đảm bảo lấy đúng cấu hình của AI_ROOT trong config.py (không phải /opt/ai mặc định)
sl.AI_ROOT, sl.CONF_FILE, sl.ENV_FILE, sl.STRATA_BIN = AI_ROOT, CONF_FILE, ENV_FILE, STRATA


# =============================================================================
# 1. In thông báo, hỏi, chạy lệnh
# =============================================================================
if sys.stdout.isatty():
    _B, _G, _Y, _R, _0 = "\033[1m", "\033[32m", "\033[33m", "\033[31m", "\033[0m"
else:
    _B = _G = _Y = _R = _0 = ""


def log(msg: str) -> None:
    """Thông báo tiến độ."""
    print(f"{_B}[qwen4]{_0} {msg}", flush=True)


def ok(msg: str) -> None:
    """Một việc đã xong."""
    print(f"{_G}[ OK ]{_0} {msg}", flush=True)


def warn(msg: str) -> None:
    """Cảnh báo – script vẫn chạy tiếp."""
    print(f"{_Y}[CẢNH BÁO]{_0} {msg}", file=sys.stderr, flush=True)


def die(msg: str) -> None:
    """Lỗi – DỪNG script (mã thoát 1)."""
    print(f"{_R}[LỖI]{_0} {msg}", file=sys.stderr, flush=True)
    sys.exit(1)


def need_root() -> None:
    """Mọi script quản trị phải chạy bằng sudo (cài unit, đổi user, đọc key...)."""
    if sys.platform != "linux":
        die("Bộ script này chạy trên máy Linux (máy chủ Strata), không chạy trên Windows.")
    if os.geteuid() != 0:
        die(f"Chạy bằng sudo:  sudo python3 {Path(sys.argv[0]).name}")


def have(cmd: str) -> bool:
    """Có chương trình cmd trong PATH không."""
    return shutil.which(cmd) is not None


def confirm(question: str) -> bool:
    """Hỏi [c/K]: gõ c = có; chỉ Enter (K in hoa là mặc định) = KHÔNG.
    TU_DONG_DONG_Y = True trong config.py thì luôn trả lời có."""
    if cfg.TU_DONG_DONG_Y:
        return True
    try:
        ans = input(f"{question} [c/K] ").strip().lower()
    except EOFError:
        return False
    return ans in ("c", "co", "có", "y", "yes")


def run(cmd: list[str], check: bool = True, capture: bool = False,
        **kwargs) -> subprocess.CompletedProcess:
    """Chạy một lệnh (bằng root). check=True: lệnh lỗi thì dừng script, in rõ lệnh nào.
    capture=True: lấy đầu ra (stdout/stderr) dạng chữ thay vì in ra màn hình."""
    try:
        proc = subprocess.run(cmd, text=True, capture_output=capture, **kwargs)
    except FileNotFoundError:
        if check:
            die(f"Không tìm thấy chương trình: {cmd[0]}")
        return subprocess.CompletedProcess(cmd, 127, "", "")
    if check and proc.returncode != 0:
        detail = f"\n{proc.stderr.strip()}" if capture and proc.stderr else ""
        die(f"Lệnh lỗi (mã {proc.returncode}): {' '.join(cmd)}{detail}")
    return proc


def systemctl(*args: str, check: bool = True) -> subprocess.CompletedProcess:
    """Gọi systemctl. Ví dụ: systemctl("enable", "strata.service")."""
    return run(["systemctl", *args], check=check, capture=not check)


def is_active(unit: str = "strata.service") -> bool:
    """Dịch vụ có đang chạy không. "systemctl is-active --quiet" không in gì, chỉ trả mã 0 = đang chạy."""
    return subprocess.run(["systemctl", "is-active", "--quiet", unit]).returncode == 0


def download(url: str, dest: Path, timeout: float = 120) -> None:
    """Tải một URL về tệp (thay cho curl -fsSL)."""
    req = urllib.request.Request(url, headers={"User-Agent": "linux-strata-setup"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as f:
            shutil.copyfileobj(resp, f)
    except OSError as e:
        die(f"Không tải được {url}: {e}. Kiểm tra mạng / proxy / DNS.")


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# =============================================================================
# 2. Chạy lệnh dưới user dịch vụ
# =============================================================================
def _svc_ids() -> tuple[int, int, list[int]]:
    """(uid, gid, các nhóm phụ) của SVC_USER – nhóm phụ gồm video/render để thấy GPU."""
    try:
        pw = pwd.getpwnam(SVC_USER)
    except KeyError:
        die(f"Chưa có user {SVC_USER}. Chạy install.py trước.")
    return pw.pw_uid, pw.pw_gid, os.getgrouplist(SVC_USER, pw.pw_gid)


def read_key() -> str:
    """API key trong strata.env (root đọc được dù tệp quyền 600)."""
    return sl.read_kv_file(ENV_FILE).get("STRATA_API_KEY", "")


def as_svc(cmd: list[str], with_key: bool = False, cwd: Path | None = None,
           check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    """Chạy lệnh dưới user dịch vụ (giống "sudo -u aisvc -H ..."), HOME = AI_ROOT.

    - cwd mặc định là AI_ROOT: thư mục hiện tại thường nằm trong /home/<bạn>
      (quyền 750) mà user dịch vụ không vào được.
    - with_key=True: đặt STRATA_API_KEY trong MÔI TRƯỜNG của tiến trình con.
      Key không nằm trên dòng lệnh nên lệnh "ps" không lộ key.
    Python tự đổi user (tham số user=/group=), không cần gọi sudo lần nữa.
    """
    uid, gid, groups = _svc_ids()
    env = {
        "HOME": str(AI_ROOT), "USER": SVC_USER, "LOGNAME": SVC_USER, "AI_ROOT": str(AI_ROOT),
        "PATH": f"{AI_ROOT}/.local/bin:/usr/local/bin:/usr/bin:/bin",
        "LANG": os.environ.get("LANG", "C.UTF-8"),
        "TERM": os.environ.get("TERM", "xterm-256color"),
    }
    if with_key:
        key = read_key()
        if not key:
            die(f"Không đọc được STRATA_API_KEY trong {ENV_FILE}. Chạy install.py trước.")
        env["STRATA_API_KEY"] = key
    try:
        proc = subprocess.run(cmd, user=uid, group=gid, extra_groups=groups, env=env,
                              cwd=str(cwd or AI_ROOT), text=True, capture_output=capture)
    except FileNotFoundError:
        if check:
            die(f"Không tìm thấy chương trình: {cmd[0]}")
        return subprocess.CompletedProcess(cmd, 127, "", "")
    if check and proc.returncode != 0:
        die(f"Lệnh (user {SVC_USER}) lỗi, mã {proc.returncode}: {' '.join(cmd)}")
    return proc


def strata_installed() -> bool:
    return os.access(STRATA, os.X_OK)


def strata_version() -> str:
    out = as_svc([str(STRATA), "--version"], check=False, capture=True)
    return (out.stdout or "").strip() or "?"


# =============================================================================
# 3. Cài đặt
# =============================================================================
def chown_svc(path: Path) -> None:
    uid, gid, _ = _svc_ids()
    os.chown(path, uid, gid)


def install_file(src: Path, dst: Path, mode: int, owner_svc: bool = True) -> None:
    """Chép tệp và đặt quyền (giống lệnh install -m MODE -o aisvc -g aisvc)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(src, dst)
    os.chmod(dst, mode)
    if owner_svc:
        chown_svc(dst)


def ensure_user_and_dirs() -> None:
    """Tạo user dịch vụ và cây thư mục AI_ROOT (chạy lại nhiều lần không sao)."""
    try:
        pwd.getpwnam(SVC_USER)
    except KeyError:
        log(f"Tạo user dịch vụ {SVC_USER} (home {AI_ROOT})")
        #   -r : user hệ thống (không hiện ở màn hình đăng nhập) · -m -d /opt/ai : tạo thư mục nhà ở đó
        #   -s /usr/sbin/nologin : không đăng nhập được -> lộ dịch vụ cũng không có cửa vào máy
        run(["useradd", "-r", "-m", "-d", str(AI_ROOT), "-s", "/usr/sbin/nologin", SVC_USER])
    # Cho user dịch vụ dùng GPU: Ubuntu chỉ cho nhóm video/render mở thiết bị GPU
    # (usermod -aG <nhóm> <user> = thêm vào nhóm, giữ nguyên các nhóm đang có)
    for group in ("video", "render"):
        try:
            grp.getgrnam(group)
        except KeyError:
            continue
        run(["usermod", "-aG", group, SVC_USER], check=False)
    for sub in ("models", "logs/bench", "config", "backup", "bin", "monitoring"):
        (AI_ROOT / sub).mkdir(parents=True, exist_ok=True)
    # chown -R = giao cả thư mục cho user dịch vụ, vì các thư mục trên vừa được root tạo
    run(["chown", "-R", f"{SVC_USER}:{SVC_USER}", str(AI_ROOT)])
    os.chmod(AI_ROOT, 0o750)              # người khác trên máy không xem được
    os.chmod(AI_ROOT / "config", 0o700)   # chỉ aisvc (và root) vào được thư mục key


def write_key_file(key: str) -> None:
    """Ghi STRATA_API_KEY vào strata.env (giữ các dòng khác), quyền 600, chủ aisvc.
    Ghi ra tệp tạm rồi đổi tên: không bao giờ có lúc tệp key bị dở dang."""
    lines = []
    if ENV_FILE.exists():
        lines = [ln for ln in ENV_FILE.read_text(encoding="utf-8").splitlines()
                 if not ln.startswith("STRATA_API_KEY=")]
    lines.append(f"STRATA_API_KEY={key}")
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=ENV_FILE.parent, prefix="strata.env.")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.chmod(tmp, 0o600)
    chown_svc(Path(tmp))
    os.replace(tmp, ENV_FILE)


def new_key() -> str:
    """Key ngẫu nhiên 48 ký tự hex (24 byte)."""
    return secrets.token_hex(24)


def gpu_report() -> None:
    """In GPU, driver, VRAM đang dùng; cảnh báo nếu VRAM đã bị chiếm (desktop...)."""
    if not have("nvidia-smi"):
        die("Không tìm thấy nvidia-smi. Cài driver NVIDIA (>= 580) trước.")
    # --query-gpu=...  : chỉ hỏi đúng các cột cần (bản driver, tên card, VRAM tổng / đang dùng)
    # --format=csv,... : in một dòng cách nhau dấu phẩy, bỏ tiêu đề (noheader) và đơn vị (nounits)
    #                    để script đọc được
    out = run(["nvidia-smi", "--query-gpu=driver_version,name,memory.total,memory.used",
               "--format=csv,noheader,nounits"], capture=True).stdout.splitlines()[0]
    drv, name, total, used = [x.strip() for x in out.split(",")]
    log(f"GPU: {name}, driver {drv}, VRAM {used}/{total} MiB đang dùng")
    if drv.split(".")[0].isdigit() and int(drv.split(".")[0]) < 580:
        warn(f"Driver {drv} < 580: Strata sẽ dùng gói CUDA 12.")
    if used.isdigit() and int(used) > 600:
        warn(f"Đã có {used} MiB VRAM bị chiếm trước khi chạy mô hình (Xorg/GNOME/remote desktop,"
             " hoặc chương trình khác).")
        warn("Strata vẫn chạy nhưng expert cache nhỏ hơn (chậm hơn đôi chút). Xem mục"
             " 'VRAM và màn hình' trong hướng dẫn.")


def apt_update() -> None:
    """apt-get update; một kho bên thứ ba hỏng (404...) thì chỉ cảnh báo, không dừng."""
    proc = run(["apt-get", "update"], check=False, capture=True)
    text = (proc.stdout or "") + (proc.stderr or "")
    for line in text.splitlines():
        if line.startswith(("E:", "Err:")):
            print(line, file=sys.stderr)
    if proc.returncode == 0:
        return
    warn("apt-get update lỗi (thường do một kho bên thứ ba hỏng, không phải kho Ubuntu).")
    sources = [Path("/etc/apt/sources.list"), *Path("/etc/apt/sources.list.d").glob("*")]
    for url in sorted(set(re.findall(r"^E: The repository '([^ ']+)", text, re.M))):
        found = next((s for s in sources if s.is_file() and url in s.read_text(errors="ignore")), None)
        warn(f"Kho hỏng: {url}" + (f"  (khai báo ở {found})" if found else ""))
        if found:
            warn(f"  Tắt kho này: sudo mv {found} {found}.disabled   rồi chạy lại script.")
    warn("Vẫn tiếp tục cài với danh sách gói hiện có.")


def install_unit(name: str) -> None:
    """Chép unit systemd/<name> vào /etc/systemd/system, thay __AI_ROOT__ / __SVC_USER__."""
    text = (HERE / "systemd" / name).read_text(encoding="utf-8")
    text = text.replace("__AI_ROOT__", str(AI_ROOT)).replace("__SVC_USER__", SVC_USER)
    dst = Path("/etc/systemd/system") / name
    dst.write_text(text, encoding="utf-8")
    os.chmod(dst, 0o644)
    log(f"Đã cài {dst}")


def ensure_exporter_venv() -> None:
    """Tạo /opt/ai/venv và cài thư viện cho exporter (prometheus_client, psutil)."""
    if subprocess.run([sys.executable, "-c", "import venv, ensurepip"],
                      capture_output=True).returncode != 0:
        log("Cài python3-venv")
        run(["apt-get", "install", "-y", "python3-venv"])
    if not VENV_PY.exists():
        log(f"Tạo venv {AI_ROOT / 'venv'}")
        # python3 -m venv <thư mục> = tạo bản Python riêng: Ubuntu không cho pip cài vào Python chung
        as_svc(["python3", "-m", "venv", str(AI_ROOT / "venv")])
    # --quiet = in ít; --upgrade pip = cập nhật chính pip; -r <tệp> = cài mọi thư viện ghi trong tệp
    as_svc([str(VENV_PY), "-m", "pip", "install", "--quiet", "--upgrade", "pip"])
    as_svc([str(VENV_PY), "-m", "pip", "install", "--quiet", "-r",
            str(BIN_DIR / "exporter-requirements.txt")])
    ok(f"Exporter và công cụ bench đã ở {BIN_DIR}")


def update_monitoring(key: str | None = None) -> None:
    """Bộ giám sát Grafana (nếu đã cài) giữ một bản API key và cổng Strata trong
    tệp cấu hình riêng: cập nhật theo strata.env / strata.conf rồi khởi động lại container."""
    je = MONITORING / "json_exporter" / "config.yml"
    if not je.is_file():
        return
    key = key or read_key()
    text = je.read_text(encoding="utf-8")
    je.write_text(re.sub(r'Bearer [^"]*"', lambda _m: f'Bearer {key}"', text), encoding="utf-8")
    prom = MONITORING / "prometheus" / "prometheus.yml"
    if prom.is_file():
        port = sl.port_of(sl.read_conf())
        prom.write_text(re.sub(r"127\.0\.0\.1:\d+/metrics", f"127.0.0.1:{port}/metrics",
                               prom.read_text(encoding="utf-8")), encoding="utf-8")
    # Hai container này chỉ đọc cấu hình lúc khởi động -> khởi động lại để nhận key / cổng mới
    # (-f <tệp> = dùng tệp compose này thay cho tên mặc định docker-compose.yml)
    run(["docker", "compose", "-f", "docker-compose.linux.yml", "restart", "json-exporter",
         "prometheus"], check=False, capture=True, cwd=str(MONITORING))
    ok("Đã cập nhật key / cổng cho bộ giám sát (json_exporter, Prometheus)")


# =============================================================================
# 4. Thao tác dịch vụ
# =============================================================================
def health_report() -> int:
    """In kết quả kiểm tra Strata (thay cho strata-health.sh). Trả 0 nếu OK, 1 nếu lỗi.

      GET /health      Strata đang phục vụ (không cần key)
      GET /v1/models   key đúng + tên mô hình (chatbot dùng tên này làm LLM_MODEL)
      GET /metrics     có số liệu cho giám sát
      strata.service   systemd đang quản lý
      VRAM             nvidia-smi
      launch --status  trạng thái chi tiết do Strata in
    """
    conf = sl.read_conf(CONF_FILE)
    url = sl.base_url(conf)
    key = read_key()
    rc = 0
    print(f"{'Strata URL':<22}{url}   (STRATA_PORT trong {CONF_FILE})")

    print(f"{'GET /health':<22}", end="")
    if sl.health_ok(conf):
        print("OK")
    else:
        rc = 1
        print(f"LỖI: không có Strata ở cổng {sl.port_of(conf)}")
        state = subprocess.run(["systemctl", "is-active", "strata.service"],
                               capture_output=True, text=True).stdout.strip()
        if state != "active":
            print(f"  -> strata.service đang '{state}'. Chạy: sudo python3 start.py")
            print("     Lỗi khởi động xem bằng: sudo journalctl -u strata.service -n 80 --no-pager")
        else:
            print("  -> strata.service active nhưng /health lỗi: đang nạp mô hình (chờ) hoặc nghe"
                  " nhầm cổng.")
            print("     Kiểm tra: sudo ss -ltnp | grep strata ; "
                  "sudo journalctl -u strata.service -n 80 --no-pager")

    print(f"{'GET /v1/models':<22}", end="")
    if rc:
        print("bỏ qua (Strata chưa chạy)")
    elif not key:
        print(f"bỏ qua (không đọc được key trong {ENV_FILE})")
    else:
        status, _, body = sl.http_get(url + "/v1/models", key, timeout=10)
        if status == 200:
            ids = [m.get("id", "?") for m in json.loads(body or b"{}").get("data", [])]
            print("OK " + ", ".join(ids))
        else:
            rc = 1
            print(f"LỖI mã {status}" + (f" (401 = sai key trong {ENV_FILE})" if status == 401 else ""))
        status, ctype, _ = sl.http_get(url + "/metrics", key, timeout=10)
        print(f"{'GET /metrics':<22}" + (f"OK ({ctype})" if status == 200 else "không đọc được"))

    state = subprocess.run(["systemctl", "is-active", "strata.service"],
                           capture_output=True, text=True).stdout.strip()
    print(f"{'strata.service':<22}{state}")
    if have("nvidia-smi"):
        vram = subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total,"
                               "temperature.gpu,power.draw", "--format=csv,noheader"],
                              capture_output=True, text=True).stdout.strip()
        print(f"{'VRAM, nhiệt, công suất':<22}{vram}")
    # Chỉ hỏi Strata khi nó đang chạy: nếu không, Strata Terminal in thông báo
    # "telemetry credential was rejected" rất dễ hiểu nhầm là sai key.
    if rc == 0 and strata_installed():
        print()
        as_svc([str(STRATA), "launch", "--status"], with_key=True, check=False)
    return rc


def do_start() -> None:
    """Bật strata.service + watchdog, đặt tự chạy khi bật máy, rồi kiểm tra sức khoẻ."""
    # enable = tự chạy khi bật máy (chưa chạy ngay); lệnh "start" phía dưới mới chạy
    systemctl("enable", "strata.service", "strata-watchdog.timer", check=False)
    log("Khởi động strata.service (lần đầu có thể lâu: nạp mô hình vào RAM/VRAM, tối đa 30 phút)…")
    log("Theo dõi ở terminal khác:  journalctl -u strata.service -f")
    since = time.strftime("%Y-%m-%d %H:%M:%S")
    if subprocess.run(["systemctl", "start", "strata.service"]).returncode != 0:
        warn(f"strata.service không khởi động được. Cấu hình đang dùng ({CONF_FILE}):")
        conf = sl.read_conf(CONF_FILE)
        for k in ("STRATA_PRESET", "STRATA_PORT", "STRATA_MTP", "STRATA_CONTEXT", "STRATA_MODEL_PATH"):
            print(f'  {k}="{conf.get(k, "")}"', file=sys.stderr)
        warn("Log của lần khởi động này:")
        # --since <giờ> = chỉ lấy log từ lúc bắt đầu lần chạy này; -o cat = chỉ in nội dung, bỏ ngày giờ
        subprocess.run(["journalctl", "-u", "strata.service", "--since", since, "--no-pager",
                        "-o", "cat"], stdout=sys.stderr)
        die("Xem bảng xử lý lỗi trong docs/HUONG_DAN_STRATA_LINUX.md (mục 'Xử lý lỗi').")
    systemctl("start", "strata-watchdog.timer", check=False)
    systemctl("try-restart", "strata-exporter.service", check=False)   # đọc lại STRATA_PORT
    ok(f"Strata chạy ở {sl.base_url(sl.read_conf(CONF_FILE))}")
    health_report()


def do_stop(disable: bool = False) -> None:
    """Dừng watchdog rồi Strata (giải phóng VRAM). disable=True: tắt luôn tự chạy khi bật máy.
    Phải dừng watchdog TRƯỚC, nếu không nó thấy /health lỗi và bật Strata lại."""
    systemctl("stop", "strata-watchdog.timer", check=False)
    run(["systemctl", "stop", "strata.service"])
    if disable:
        systemctl("disable", "strata.service", "strata-watchdog.timer", check=False)
        ok("Đã tắt tự chạy khi bật máy (start.py sẽ bật lại).")
    ok("Đã dừng Strata, VRAM được giải phóng.")
    if have("nvidia-smi"):
        subprocess.run(["nvidia-smi", "--query-gpu=memory.used,memory.total",
                        "--format=csv,noheader"])


def do_restart() -> None:
    """Dừng rồi chạy lại (ngắt các câu trả lời đang chạy)."""
    do_stop()
    do_start()


def set_conf(key: str, value: str) -> None:
    """Sửa (hoặc thêm) dòng KEY="VALUE" trong strata.conf đang dùng, giữ nguyên các dòng khác."""
    lines = CONF_FILE.read_text(encoding="utf-8").splitlines()
    new_line = f'{key}="{value}"'
    for i, line in enumerate(lines):
        if line.startswith(f"{key}="):
            lines[i] = new_line
            break
    else:
        lines.append(new_line)
    CONF_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")


def need_conf() -> dict[str, str]:
    """Đọc strata.conf đang dùng; chưa có thì dừng (chưa cài)."""
    if not CONF_FILE.is_file():
        die(f"Chưa có {CONF_FILE}. Chạy install.py trước.")
    return sl.read_conf(CONF_FILE)
