"""
choose_model.py – BƯỚC 2: chọn và tải mô hình (TƯƠNG TÁC, làm một lần).

    sudo python3 choose_model.py

Nên chạy trong terminal rộng (>= 120 cột), trên máy hoặc qua SSH.
Script dừng strata.service (nếu đang chạy), liệt kê mô hình đã có, rồi mở
màn hình "strata launch" dưới user aisvc. Trong màn hình đó chọn:

  Model        Qwen4-35B-A3B -> gói Strata Balanced (22,64 GB, cho card 24 GiB)
  Nguồn        Hugging Face (chậm thì ModelScope)
  Folder       /opt/ai/models
  Context      64K                 Memory format (KV)   8-bit
  Pictures     No                  Parallel             fit to your card
  Tuning       quick hoặc skip (dò kỹ để riêng: tune.py)
  Access       This computer only, port = STRATA_PORT script in ra (bản mẫu: 8068)
  Key          bỏ qua (script đã truyền key trong strata.env)
  Preset       Strata tự đặt tên, ví dụ "Balanced 64K" – giữ tên đó

Tải ~22,6 GB, mỗi tệp được kiểm SHA-256. Khi màn hình Monitor hiện ra (mô hình
đã chạy), nhấn q và chọn DỪNG (stop): từ đó systemd quản lý Strata.
Cuối cùng script kiểm tra STRATA_PRESET trong strata.conf có khớp tên preset không.
"""
from __future__ import annotations

import re

from common import (AI_ROOT, CONF_FILE, STRATA, as_svc, die, is_active, log, need_conf,
                    need_root, ok, run, sl, strata_installed, warn)


def main() -> None:
    need_root()
    if not strata_installed():
        die("Chưa cài Strata. Chạy install.py trước.")
    conf = need_conf()
    # Phải dừng Strata đang chạy: màn hình "strata launch" sẽ tự chạy mô hình, hai bản cùng lúc
    # thì thiếu VRAM và tranh nhau một cổng. Dừng watchdog trước để nó không bật Strata lại.
    if is_active():
        log("Dừng strata.service trước")
        run(["systemctl", "stop", "strata-watchdog.timer"], check=False)
        run(["systemctl", "stop", "strata.service"])

    port = sl.port_of(conf)
    log(f"Cổng Strata theo strata.conf: {port}  -> chọn ĐÚNG cổng này trong màn hình launch")
    log("Các mô hình Strata đã có trên máy:")
    as_svc([str(STRATA), "models", "list"], check=False)

    log("Mở màn hình chọn mô hình. Chọn như hướng dẫn ở đầu tệp choose_model.py.")
    #   launch                             : mở màn hình chọn và chạy mô hình
    #   --data-dir /opt/ai/models          : nơi lưu mô hình tải về
    #   --api-key-env STRATA_API_KEY       : lấy key từ BIẾN MÔI TRƯỜNG tên này, để key không hiện
    #                                        trên dòng lệnh (người khác gõ "ps" không thấy)
    as_svc([str(STRATA), "launch", "--data-dir", str(AI_ROOT / "models"),
            "--api-key-env", "STRATA_API_KEY"], with_key=True, check=False)

    # Kiểm tra tên preset: mỗi dòng "<tên>  <gói>  <context> ...", tên có thể chứa
    # dấu cách, các cột cách nhau >= 2 dấu cách -> tên = phần trước 2 dấu cách đầu tiên.
    out = as_svc([str(STRATA), "launch", "--list-presets"], check=False, capture=True).stdout or ""
    log("Preset đã lưu:")
    print(out)
    names = {re.split(r" {2,}", line.strip())[0] for line in out.splitlines() if line.strip()}
    preset = need_conf().get("STRATA_PRESET", "")
    if preset in names:
        ok(f'STRATA_PRESET="{preset}" khớp preset đã lưu.')
    else:
        warn(f'STRATA_PRESET="{preset}" KHÔNG có trong danh sách trên: strata.service sẽ không chạy.')
        warn(f"Sửa dòng STRATA_PRESET trong {CONF_FILE} thành tên ở cột đầu (giữ nguyên dấu cách,"
             " chữ hoa), ví dụ:")
        # sed -i 's/A/B/' tệp = tìm A thay bằng B, ghi thẳng vào tệp. "^STRATA_PRESET=.*" = cả dòng
        # bắt đầu bằng STRATA_PRESET=
        warn(f'  sudo sed -i \'s/^STRATA_PRESET=.*/STRATA_PRESET="Balanced 64K"/\' {CONF_FILE}')
    print("\nTiếp theo:  sudo python3 start.py")


if __name__ == "__main__":
    main()
