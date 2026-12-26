"""
prepare_ubuntu.py – BƯỚC 0: chuẩn bị máy Ubuntu (MỘT lần cho máy mới, tuỳ chọn).

    sudo python3 prepare_ubuntu.py

Cấu hình: BƯỚC 3 trong config.py (cài Docker? bật UFW? ECC? giới hạn công suất?).
Mỗi việc lớn đều HỎI [c/K] trước khi làm. Script KHÔNG cài lại driver NVIDIA.

Sáu việc:
  1. Cài gói cơ bản: build-essential cmake git curl wget htop nvtop python3-venv jq...
  2. Kiểm tra driver, bật persistence mode (giữ driver nạp sẵn).
  3. (CAI_DOCKER) Docker + NVIDIA Container Toolkit – chỉ cần cho bộ giám sát Grafana.
  4. Tạo user aisvc và thư mục /opt/ai.
  5. Bỏ giới hạn bộ nhớ khoá (memlock) cho aisvc: Strata ghim toàn bộ expert trong RAM.
  6. (BAT_UFW) Tường lửa.
install.py tự tạo user và thư mục, nên bước này không bắt buộc; nhưng nên chạy
để có memlock và persistence mode. Máy đã chuẩn bị bằng bộ .sh cũ thì không cần chạy lại.
"""
from __future__ import annotations

import os
import platform
import subprocess
import tempfile
import urllib.request
from pathlib import Path

from common import (SVC_USER, apt_update, cfg, confirm, download, ensure_user_and_dirs,
                    gpu_report, have, log, need_root, ok, run, sha256, warn, AI_ROOT)

BASIC_PACKAGES = ["build-essential", "cmake", "git", "curl", "wget", "htop", "nvtop",
                  "python3-venv", "python3-pip", "jq", "ca-certificates", "gnupg"]
MEMLOCK_FILE = Path("/etc/security/limits.d/90-qwen4-memlock.conf")


def step_packages() -> None:
    log("1/6 Gói cơ bản")
    if confirm(f"Cài {' '.join(BASIC_PACKAGES[:9])}...?"):
        apt_update()      # tải danh sách gói mới nhất, nếu không apt có thể tìm bản không còn tồn tại
        run(["apt-get", "install", "-y", *BASIC_PACKAGES])      # -y = tự trả lời "có" khi apt hỏi


def step_driver() -> None:
    log("2/6 Driver NVIDIA")
    gpu_report()
    log("Bật persistence mode (giữ driver nạp sẵn, giảm độ trễ khởi động)")
    # nvidia-smi -pm 1 = bật persistence mode. Không bật thì driver gỡ khỏi GPU khi không ai dùng,
    # lần gọi sau phải chờ nạp lại vài giây.
    if run(["nvidia-smi", "-pm", "1"], check=False, capture=True).returncode != 0:
        warn("Không bật được persistence mode")
    if cfg.BAT_ECC:
        if confirm("Bật ECC (giảm ~6% VRAM khả dụng, cần khởi động lại)?"):
            # nvidia-smi -e 1 = bật ECC (tự sửa lỗi bit trong VRAM), có hiệu lực sau khi khởi động lại
            if run(["nvidia-smi", "-e", "1"], check=False).returncode != 0:
                warn("Card không hỗ trợ bật ECC qua nvidia-smi")
    else:
        log("Bỏ qua ECC (BAT_ECC = False). ECC trên card 24 GB lấy đi khoảng 1,5 GB VRAM.")
    if cfg.GIOI_HAN_CONG_SUAT_W:
        # nvidia-smi -pl <W> = giới hạn công suất card (mát và êm hơn, chậm hơn một chút)
        if run(["nvidia-smi", "-pl", str(cfg.GIOI_HAN_CONG_SUAT_W)], check=False).returncode != 0:
            warn(f"Không đặt được giới hạn công suất {cfg.GIOI_HAN_CONG_SUAT_W} W")
    # persistence mode mất sau khi khởi động lại: dùng dịch vụ nvidia-persistenced nếu có
    # (systemctl enable --now = cho tự chạy khi bật máy VÀ chạy ngay bây giờ)
    run(["systemctl", "enable", "--now", "nvidia-persistenced"], check=False, capture=True)


def step_docker() -> None:
    log("3/6 Docker + NVIDIA Container Toolkit (chỉ cần cho bộ giám sát)")
    if not cfg.CAI_DOCKER:
        log("Bỏ qua (CAI_DOCKER = False)." + (" Docker đã có trên máy." if have("docker") else ""))
        return
    if have("docker"):
        ok("Docker đã có: " + run(["docker", "--version"], capture=True).stdout.strip())
    elif confirm("Cài Docker từ kho chính thức của Docker (get.docker.com)?"):
        script = Path(tempfile.mkdtemp()) / "get-docker.sh"
        download("https://get.docker.com", script)
        log(f"Đã tải {script} (sha256 {sha256(script)[:16]}…). Có thể đọc trước khi chạy.")
        if confirm("Chạy script cài Docker?"):
            run(["sh", str(script)])
            # Thêm tài khoản của bạn vào nhóm docker (usermod -aG: thêm nhóm, giữ các nhóm cũ)
            # để sau này gõ "docker ..." không cần sudo.
            sudo_user = os.environ.get("SUDO_USER")
            if sudo_user:
                run(["usermod", "-aG", "docker", sudo_user])
                log(f"Đã thêm {sudo_user} vào nhóm docker (đăng nhập lại để có hiệu lực)")

    installed = run(["dpkg", "-s", "nvidia-container-toolkit"], check=False, capture=True)
    if have("docker") and installed.returncode != 0 and \
            confirm("Cài NVIDIA Container Toolkit (để container thấy GPU, cần cho DCGM Exporter)?"):
        # Toolkit không có trong kho Ubuntu, phải thêm kho của NVIDIA theo 3 bước:
        #   1. tải khoá công khai của NVIDIA (gpg --dearmor đổi khoá từ dạng chữ sang dạng apt đọc);
        #   2. ghi địa chỉ kho vào sources.list.d, kèm signed-by = chỉ tin gói ký bằng đúng khoá đó;
        #   3. apt-get update rồi cài.
        keyring = "/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg"
        with urllib.request.urlopen("https://nvidia.github.io/libnvidia-container/gpgkey",
                                    timeout=60) as resp:
            gpg_key = resp.read()
        # Khoá là dữ liệu nhị phân -> gọi subprocess trực tiếp với bytes (run() dùng chế độ chữ)
        if subprocess.run(["gpg", "--dearmor", "--yes", "-o", keyring], input=gpg_key).returncode:
            warn("gpg --dearmor lỗi: không tạo được khoá kho NVIDIA")
            return
        with urllib.request.urlopen("https://nvidia.github.io/libnvidia-container/stable/deb/"
                                    "nvidia-container-toolkit.list", timeout=60) as resp:
            sources = resp.read().decode("utf-8")
        sources = sources.replace("deb https://", f"deb [signed-by={keyring}] https://")
        Path("/etc/apt/sources.list.d/nvidia-container-toolkit.list").write_text(sources)
        apt_update()
        run(["apt-get", "install", "-y", "nvidia-container-toolkit"])
        # Khai báo NVIDIA trong cấu hình Docker, rồi khởi động lại Docker để nhận.
        # CHÚ Ý: khởi động lại Docker làm mọi container trên máy (Qdrant, embedding...) ngắt vài giây.
        run(["nvidia-ctk", "runtime", "configure", "--runtime=docker"])
        run(["systemctl", "restart", "docker"])
        # Thử: chạy một container tạm (--rm = xong tự xoá), cho thấy mọi card (--gpus all),
        # bên trong gõ nvidia-smi -L (liệt kê card). In ra tên card = đạt.
        if run(["docker", "run", "--rm", "--gpus", "all", "ubuntu", "nvidia-smi", "-L"],
               check=False).returncode != 0:
            warn("Container chưa thấy GPU")


def step_user() -> None:
    log(f"4/6 User dịch vụ và thư mục {AI_ROOT}")
    ensure_user_and_dirs()
    ok(f"{AI_ROOT}: {' '.join(sorted(p.name for p in AI_ROOT.iterdir()))}")


def step_memlock() -> None:
    log(f"5/6 Giới hạn bộ nhớ khoá (memlock) cho {SVC_USER}: Strata ghim toàn bộ expert trong RAM")
    # "Khoá bộ nhớ" = giữ dữ liệu luôn nằm trong RAM, hệ điều hành không được đẩy ra đĩa. Ubuntu mặc
    # định chỉ cho khoá rất ít; Strata cần khoá hơn 20 GB nên phải bỏ giới hạn (unlimited).
    MEMLOCK_FILE.write_text(f"{SVC_USER} soft memlock unlimited\n"
                            f"{SVC_USER} hard memlock unlimited\n")
    ok(f"Đã ghi {MEMLOCK_FILE} (unit systemd cũng tự đặt LimitMEMLOCK=infinity)")


def step_ufw() -> None:
    log("6/6 Tường lửa")
    if not cfg.BAT_UFW:
        log("Bỏ qua UFW (BAT_UFW = False).")
        return
    lan = cfg.UFW_LAN_CIDR
    if confirm(f"Bật UFW: chặn mọi cổng vào, chỉ mở SSH và 443 cho {lan}? "
               "(dịch vụ khác như Qdrant 6333 / embedding 8001 sẽ bị chặn)"):
        run(["ufw", "default", "deny", "incoming"])       # mặc định CHẶN mọi kết nối từ ngoài vào
        run(["ufw", "default", "allow", "outgoing"])      # máy này vẫn ra ngoài được (tải gói, mô hình)
        run(["ufw", "allow", "OpenSSH"])                  # giữ cổng SSH, phải làm TRƯỚC khi bật kẻo mất đăng nhập từ xa
        run(["ufw", "allow", "from", lan, "to", "any", "port", "443", "proto", "tcp"])   # HTTPS, chỉ trong mạng nội bộ
        run(["ufw", "--force", "enable"])                 # bật tường lửa (--force = không hỏi lại)
        run(["ufw", "status", "verbose"])                 # in lại các quy tắc để bạn kiểm tra


def summary() -> None:
    mem_kb = next(int(line.split()[1]) for line in open("/proc/meminfo")
                  if line.startswith("MemTotal"))
    ram_gb = mem_kb // 1024 // 1024
    log(f"RAM hệ thống: {ram_gb} GB (kế hoạch: tối thiểu 64 GB, khuyến nghị 128 GB)")
    if ram_gb < 60:
        warn("RAM dưới 64 GB: toàn bộ expert (~20+ GB) cần chỗ trong RAM / page cache.")
    if "avx512f" in Path("/proc/cpuinfo").read_text():
        ok("CPU có AVX-512")
    else:
        log("CPU không có AVX-512 (AVX2 vẫn chạy được)")
    ok("Xong phần chuẩn bị. Tiếp theo: sudo python3 install.py")


def main() -> None:
    need_root()
    os_release = Path("/etc/os-release").read_text() if Path("/etc/os-release").exists() else ""
    if "ID=ubuntu" not in os_release:
        warn(f"Script viết cho Ubuntu; máy này là {platform.platform()}")
    step_packages()
    step_driver()
    step_docker()
    step_user()
    step_memlock()
    step_ufw()
    summary()


if __name__ == "__main__":
    main()
