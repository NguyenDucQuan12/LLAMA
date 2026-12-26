"""
install.py – BƯỚC 1: cài Strata, API key, script chạy và dịch vụ systemd.

    sudo python3 install.py

Chạy lại bao nhiêu lần cũng được: phần đã có được giữ nguyên (Strata đã cài,
API key, strata.conf, mô hình KHÔNG bị ghi đè). Chỉ cập nhật script trong
/opt/ai/bin và các unit systemd. Đây cũng là cách chuyển một máy đang chạy bộ
script .sh cũ sang bộ Python này (xong thì chạy restart.py).

Các việc, theo thứ tự:
  1. In thông tin GPU, cảnh báo nếu VRAM đã bị chiếm.
  2. Tạo user dịch vụ aisvc và thư mục /opt/ai.
  3. Chưa có Strata: tải script cài CHÍNH THỨC của Strata, in sha256, HỎI rồi
     mới chạy (dưới user aisvc, không cần root).
  4. Chép strata.conf (lần đầu), sinh API key (lần đầu), ghi sampling mặc định.
  5. Chép script trong bin/ sang /opt/ai/bin, cài unit systemd.
  6. (CAI_EXPORTER = True) tạo venv, cài thư viện exporter, bật strata-exporter.
  7. Bộ giám sát Grafana đã cài thì cập nhật key / cổng cho nó.
Cấu hình: config.py (BƯỚC 1, 2, 4).
"""
from __future__ import annotations

from common import (AI_ROOT, BIN_DIR, CONF_FILE, ENV_FILE, HERE, RUN_DEFAULTS, STRATA,
                    SVC_USER, as_svc, cfg, chown_svc, confirm, die, download, ensure_exporter_venv,
                    ensure_user_and_dirs, gpu_report, install_file, install_unit, log,
                    need_root, new_key, ok, read_key, run, sha256, strata_installed,
                    strata_version, systemctl, update_monitoring, write_key_file)

STRATA_INSTALLER_URL = "https://github.com/Niko1221/Strata/releases/latest/download/install.sh"

# Script cũ của bộ .sh trong /opt/ai/bin – xoá sau khi đã có bản Python thay thế
OLD_SH = ("start-strata.sh", "stop-strata.sh", "strata-health.sh")


def install_strata() -> None:
    """Cài Strata Terminal cho user dịch vụ (Strata tự kiểm checksum và chữ ký)."""
    if strata_installed():
        ok(f"Strata đã có: {strata_version()}")
        return
    inst = AI_ROOT / "install-strata.sh"
    log("Tải script cài chính thức của Strata (bản phát hành mới nhất)")
    download(STRATA_INSTALLER_URL, inst)
    chown_svc(inst)
    log(f"Đã tải {inst}, sha256: {sha256(inst)}")
    log(f"Nên đọc trước khi chạy (mở terminal khác):  sudo less {inst}")
    if not confirm(f"Chạy script cài Strata dưới user {SVC_USER}?"):
        die("Đã dừng theo lựa chọn của bạn.")
    as_svc(["sh", str(inst)])      # sh <tệp> = chạy script cài, dưới user dịch vụ (không phải root)
    if not strata_installed():
        die(f"Không thấy {STRATA} sau khi cài. Xem log ở trên.")
    ok(f"Strata: {strata_version()}")


def install_config() -> None:
    """strata.conf + API key + sampling mặc định: chỉ tạo khi CHƯA có."""
    if CONF_FILE.exists():
        ok(f"Giữ nguyên cấu hình đang dùng {CONF_FILE}")
    else:
        install_file(HERE / "config" / "strata.conf", CONF_FILE, 0o640)
        ok(f"Đã chép cấu hình mẫu sang {CONF_FILE}")

    if read_key():
        ok(f"Giữ nguyên API key trong {ENV_FILE}")
    else:
        write_key_file(new_key())
        ok(f"Đã sinh API key mới trong {ENV_FILE} (quyền 600). Xem: sudo python3 key_show.py")

    if not RUN_DEFAULTS.exists():
        RUN_DEFAULTS.parent.mkdir(parents=True, exist_ok=True)
        # /opt/ai/.config và /opt/ai/.config/strata vừa tạo bằng root -> trả về cho aisvc
        # (chown -R user:nhóm <thư mục> = đổi chủ của thư mục và mọi thứ bên trong; để root làm chủ
        # thì Strata chạy dưới aisvc không ghi được cấu hình của nó)
        run(["chown", "-R", f"{SVC_USER}:{SVC_USER}", str(AI_ROOT / ".config")])
        install_file(HERE / "config" / "run-defaults.json", RUN_DEFAULTS, 0o644)
        ok(f"Đã ghi {RUN_DEFAULTS} (temperature 0.7: tránh lỗi tool call bị bỏ qua ở 1.0)")


def install_bin() -> None:
    """Chép bin/*.py (+ requirements của exporter) sang /opt/ai/bin."""
    for src in sorted((HERE / "bin").iterdir()):
        if src.suffix in (".py", ".txt"):
            install_file(src, BIN_DIR / src.name, 0o755 if src.suffix == ".py" else 0o644)
    for name in OLD_SH:
        old = BIN_DIR / name
        if old.exists():
            old.unlink()
            log(f"Đã xoá script cũ {old} (thay bằng bản Python)")
    ok(f"Script chạy dịch vụ đã ở {BIN_DIR}")


def main() -> None:
    need_root()
    gpu_report()
    ensure_user_and_dirs()
    install_strata()
    install_config()
    install_bin()

    for unit in ("strata.service", "strata-watchdog.service", "strata-watchdog.timer"):
        install_unit(unit)
    if cfg.CAI_EXPORTER:
        ensure_exporter_venv()
        install_unit("strata-exporter.service")
    # Vừa chép tệp dịch vụ mới: systemd phải đọc lại (daemon-reload) mới biết, nếu không vẫn chạy bản cũ
    run(["systemctl", "daemon-reload"])
    if cfg.CAI_EXPORTER:
        # enable = tự chạy khi bật máy; restart = chạy ngay với script vừa cập nhật
        systemctl("enable", "strata-exporter.service")
        systemctl("restart", "strata-exporter.service")

    update_monitoring()

    ok("Cài xong. Bước tiếp:")
    print("  1) sudo python3 choose_model.py   # LẦN ĐẦU: chọn Qwen4-35B-A3B -> Balanced (bỏ qua nếu đã có mô hình)")
    print("  2) sudo python3 lan_on.py         # cho máy chạy chatbot gọi qua mạng")
    print("  3) sudo python3 start.py          # hoặc restart.py nếu Strata đang chạy")
    print("  4) sudo python3 chatbot_env.py    # in 3 dòng cần chép vào .env của chatbot")


if __name__ == "__main__":
    main()
