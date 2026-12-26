"""
=============================================================================
 stop.py – TẮT 2 server embedding/rerank
=============================================================================
 CÁCH CHẠY
   Mở PowerShell tại thư mục dự án, gõ:
       .venv\\Scripts\\python scripts\\model_servers\\stop.py

 SCRIPT LÀM GÌ
   Với từng server (embed, rerank):
     1. Đọc số tiến trình (PID) trong logs\\<tên>-server.pid
        (do start.py ghi lại).
     2. Kiểm tra tiến trình đó còn chạy VÀ đúng là llama-server
        -> chỉ tắt đúng nó, không động tới chương trình khác.
     3. Tắt bằng lệnh có sẵn của Windows:  taskkill /PID <số> /F
        rồi chờ tới khi tiến trình biến mất hẳn (nhả cổng).
     4. Xoá tệp .pid.
=============================================================================
"""

import subprocess
import time

import common as m   # cấu hình + đường dẫn + hàm dùng chung (common.py cùng thư mục)


def main() -> None:
    for srv in m.ALL_SERVERS:   # tắt cả hai, không phụ thuộc "CHAY" (kể cả server đã chạy trước khi tắt CHAY)
        name = srv["name"]
        pf = m.pid_file(name)
        if not pf.exists():
            print(f"{name}: không có tệp {pf.name} -> không có gì để tắt.")
            continue

        pid = m.running_server_pid(name)
        if pid is None:
            print(f"{name}: tiến trình ghi trong {pf.name} không còn chạy.")
        else:
            # /F = buộc tắt ngay (llama-server không có dữ liệu nào cần lưu)
            r = subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                               capture_output=True, text=True, encoding="oem", errors="replace")
            if r.returncode != 0:
                m.fail(f"{name}: không tắt được PID {pid}: {r.stderr.strip() or r.stdout.strip()}")
            # taskkill trả về NGAY, tiến trình có thể cần thêm chút thời gian mới biến mất
            # (và nhả cổng). Chờ tối đa 10 giây để chạy start ngay sau đó không bị trùng cổng.
            for _ in range(20):
                if m.process_name(pid) is None:
                    break
                time.sleep(0.5)
            print(f"{name}: đã tắt (PID {pid}).")
        pf.unlink()


if __name__ == "__main__":
    main()
