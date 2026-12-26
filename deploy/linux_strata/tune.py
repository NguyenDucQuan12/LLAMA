"""
tune.py – Dò cấu hình đặt expert tối ưu cho card (mất tới ~2 GIỜ).

    sudo python3 tune.py
    sudo python3 start.py        # chạy lại dịch vụ sau khi dò xong

Strata thử nhiều cách chia expert giữa VRAM và RAM để tìm cách nhanh nhất.
Dịch vụ bị DỪNG trong lúc dò (chatbot không trả lời được) -> làm ngoài giờ.
Kết quả được Strata lưu lại; giữ STRATA_TUNE="skip" trong strata.conf để các lần
khởi động sau dùng lại. Dò lại sau khi đổi context, parallel, KV, nâng cấp Strata
hoặc driver. Nên chạy bench.py trước và sau để so sánh.
"""
from __future__ import annotations

from common import (STRATA, as_svc, die, is_active, log, need_conf, need_root, ok, run, sl,
                    strata_installed)


def main() -> None:
    need_root()
    if not strata_installed():
        die("Chưa cài Strata. Chạy install.py trước.")
    conf = need_conf()
    preset = conf.get("STRATA_PRESET", "")
    if not preset:
        die("STRATA_PRESET trong strata.conf đang trống: chạy choose_model.py trước.")
    if is_active():
        log("Dừng strata.service trước")
        run(["systemctl", "stop", "strata-watchdog.timer"], check=False)
        run(["systemctl", "stop", "strata.service"])

    #   --preset <tên>      : dò cho đúng mô hình + context chatbot đang dùng
    #   --tune thorough     : dò kỹ (thử nhiều cách chia expert, chậm nhất nhưng kết quả tốt nhất)
    #   --access local      : trong lúc dò chỉ nghe 127.0.0.1, máy khác không gọi vào làm sai số đo
    #   --yes --no-tui      : không hỏi, không mở màn hình tương tác
    # Dò xong gọi "launch --stop" để tắt bản chạy tạm này, trả GPU cho strata.service.
    log(f'Dò cấu hình thorough cho preset "{preset}" (có thể tới 2 giờ)')
    as_svc([str(STRATA), "launch", "--preset", preset, "--tune", "thorough",
            "--access", "local", "--port", str(sl.port_of(conf)),
            "--api-key-env", "STRATA_API_KEY", "--yes", "--no-tui"], with_key=True)
    as_svc([str(STRATA), "launch", "--stop"], check=False)
    ok('Xong. Lần chạy sau dùng lại kết quả đo (STRATA_TUNE="skip"). Chạy lại: sudo python3 start.py')


if __name__ == "__main__":
    main()
