"""
=============================================================================
 start.py – CHẠY 2 server: embedding và rerank (llama-server)
=============================================================================
 Cần chạy setup.py trước (một lần) để có llama-server.exe và model.

 CÁCH CHẠY (mỗi lần bật máy)
   1. Kiểm tra scripts\\model_servers\\config.py đã chọn đúng máy (MAY_NAY) và bật
      đúng server cần chạy trên máy này ("CHAY" trong khối EMBED / RERANK).
   2. Mở PowerShell tại thư mục dự án, gõ:
          .venv\\Scripts\\python scripts\\model_servers\\start.py
   3. Thấy "Cổng ... sẵn sàng" cho mọi server đang bật là xong. Có thể ĐÓNG cửa sổ PowerShell:
      2 server chạy nền, không phụ thuộc cửa sổ đó.
      Lần chạy ĐẦU TIÊN sau khi bật máy mất ~1,5 phút (Windows khởi tạo CUDA),
      các lần sau chỉ vài giây.
   Chạy lại khi server đang chạy: không sao, script thấy đang chạy thì bỏ qua.

 SCRIPT LÀM 5 VIỆC
   1. Kiểm tra đã có llama-server.exe và tệp model (đúng SIZE) của các server đang bật.
   2. Lấy khoá API (API_KEY trong cấu hình, hoặc EMBED_API_KEY trong .env).
   3. Với từng server có "CHAY": True:
        - đang chạy rồi (theo logs\\<tên>-server.pid) -> bỏ qua;
        - chưa chạy -> khởi động llama-server ở chế độ chạy nền (không có cửa sổ),
          ghi số tiến trình vào logs\\<tên>-server.pid để stop.py tắt.
   4. Chờ đến khi mỗi server trả lời http://.../health (nạp model xong).
   5. Nếu CHO_MAY_KHAC_GOI = True (nghe 0.0.0.0): in lệnh mở tường lửa cho máy khác gọi vào.
   (Đầu và cuối, script in sẵn các dòng EMBED_URL / RERANK_URL... cho .env của chatbot.)

 Nhật ký của server: logs\\<ngày khởi động>\\embed-server.log, ...\\rerank-server.log
 (ví dụ logs\\2026-12-18\\rerank-server.log; khởi động lại trong ngày thì ghi nối tiếp)
 Tắt server: .venv\\Scripts\\python scripts\\model_servers\\stop.py
=============================================================================
"""

import subprocess
import time
import urllib.error
import urllib.request

import common as m   # cấu hình + đường dẫn + hàm dùng chung (common.py cùng thư mục)

# Cờ của Windows khi tạo tiến trình:
#   DETACHED_PROCESS         : không gắn với cửa sổ dòng lệnh nào -> không hiện cửa sổ,
#                              đóng PowerShell cũng không làm tắt server.
#   CREATE_NEW_PROCESS_GROUP : bấm Ctrl+C trong PowerShell cũng không truyền sang server.
CREATE_FLAGS = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP


def device_args(srv: dict) -> list[str]:
    """
    Tham số chọn thiết bị cho llama-server.
      "gpu": -ngl GPU_LAYERS   (số lớp model đặt trong VRAM; 0 = model ở RAM nhưng GPU
                                vẫn giúp tính -> ít VRAM, vẫn nhanh)
      "cpu": -ngl 0 --device none  (--device none: KHÔNG dùng GPU nào. Chỉ "-ngl 0" thì bản
                                    CUDA vẫn đẩy phép tính lên GPU và chiếm ~0,35 GB VRAM)
             + -t / -tb CPU_THREADS nếu khác 0 (luồng khi xử lý; 0 = llama-server tự chọn)
    """
    if srv["device"] == "gpu":
        return ["-ngl", str(srv["gpu_layers"])]
    args = ["-ngl", "0", "--device", "none"]
    if srv["cpu_threads"] > 0:
        args += ["-t", str(srv["cpu_threads"]), "-tb", str(srv["cpu_threads"])]
    return args


def server_args(srv: dict, api_key: str) -> list[str]:
    """
    Dòng lệnh đầy đủ của một llama-server:
      --host / --port  : địa chỉ nghe (127.0.0.1 hoặc 0.0.0.0 theo CHO_MAY_KHAC_GOI) + cổng
      --api-key        : bắt buộc gửi khoá trong header "Authorization: Bearer <khoá>"
      -m               : tệp model GGUF
      thiết bị         : xem device_args() (GPU hay CPU)
      -c / -b / -ub    : độ dài ngữ cảnh và kích thước lô (CONTEXT). -ub phải >= độ dài
                         một đầu vào vì embedding/rerank xử lý trọn một đoạn trong một lô.
      + cờ riêng       : --embedding --pooling last  hoặc  --reranking
    Trả về DANH SÁCH nên đường dẫn có dấu cách ("D:\\8. Project\\...") vẫn đúng,
    không phải tự thêm ngoặc kép.
    """
    ctx = str(srv["context"])
    return ([str(m.SERVER_EXE),
             "--host", m.LISTEN_HOST, "--port", str(srv["port"]), "--api-key", api_key,
             "-m", str(srv["model"])] + device_args(srv) +
            ["-c", ctx, "-b", ctx, "-ub", ctx] + srv["extra"])


def start_server(srv: dict, api_key: str) -> subprocess.Popen | None:
    """Khởi động một llama-server. Trả về tiến trình vừa tạo, hoặc None nếu đã chạy sẵn."""
    name, port = srv["name"], srv["port"]
    old_pid = m.running_server_pid(name)
    if old_pid:
        print(f"{name}: đang chạy (PID {old_pid}) -> bỏ qua.")
        return None

    args = server_args(srv, api_key)

    log = m.log_file(name)
    # llama-server ghi nhật ký ra stderr -> vào logs\<ngày>\<tên>-server.log. Ghi NỐI TIẾP ("ab"):
    # khởi động lại trong ngày không làm mất nhật ký lần trước (lần trước sập vì sao vẫn còn đọc được).
    # Dòng phân cách đánh dấu mỗi lần khởi động.
    with open(log, "ab") as err, open(f"{log}.out", "ab") as out:
        err.write(f"\n===== start.py khởi động {name} lúc {time.strftime('%Y-%m-%d %H:%M:%S')} =====\n"
                  .encode("utf-8"))
        err.flush()
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=out, stderr=err,
                                cwd=str(m.LLAMA_DIR), creationflags=CREATE_FLAGS)
    proc.log_path = log      # nhớ tệp log của lần chạy này (wait_ready đọc lại khi server lỗi)
    m.pid_file(name).write_text(str(proc.pid))
    print(f"{name}: khởi động (PID {proc.pid}, {srv['device'].upper()}) tại http://{m.LISTEN_HOST}:{port} ...")
    return proc


def wait_ready(srv: dict, proc: subprocess.Popen | None, api_key: str) -> bool:
    """Hỏi http://<máy>:<cổng>/health mỗi giây cho tới khi trả 200 (nạp model xong)."""
    # Server nghe 127.0.0.1 hay 0.0.0.0 thì chính máy này cũng hỏi được qua 127.0.0.1
    url = f"http://127.0.0.1:{srv['port']}/health"
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {api_key}"})
    deadline = time.monotonic() + m.cfg.CHO_SAN_SANG_GIAY
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            # Server đã TẮT ngay khi khởi động (thiếu bộ nhớ GPU, sai tệp model...)
            print(f"[LỖI] {srv['name']}: server đã dừng (mã {proc.returncode}). "
                  f"Vài dòng cuối của {proc.log_path}:")
            tail = proc.log_path.read_text(encoding="utf-8", errors="replace")
            for line in tail.splitlines()[-10:]:
                print("   " + line)
            m.pid_file(srv["name"]).unlink(missing_ok=True)
            return False
        try:
            with urllib.request.urlopen(req, timeout=2) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, ConnectionError, TimeoutError):
            pass   # server chưa mở cổng / đang nạp model (trả 503) -> chờ tiếp
        time.sleep(1)
    return False


def main() -> None:
    m.print_config()

    # 1. Kiểm tra tệp
    if not m.SERVER_EXE.exists():
        m.fail(f"Chưa có {m.SERVER_EXE}.\n"
               "       Hãy chạy trước:  .venv\\Scripts\\python scripts\\model_servers\\setup.py")
    for srv in m.SERVERS:
        if not srv["model"].exists():
            m.fail(f"Thiếu model {srv['model']}.\n"
                   f"       Khối {srv['env']} chọn SIZE {srv['size']}: chạy scripts\\model_servers\\setup.py để tải.")

    if not m.SERVERS:
        m.fail(f'Máy "{m.MAY}" không bật server nào ("CHAY": False ở cả khối EMBED lẫn RERANK). '
               "Máy này không cần chạy start.py, hoặc bật CHAY trong config.py.")

    # 2. Khoá API
    api_key = m.read_api_key()

    # 3. Khởi động
    m.step("Khởi động server")
    for srv in m.ALL_SERVERS:
        if srv not in m.SERVERS:
            print(f'Bỏ qua server {srv["label"]} ("CHAY": False trong khối {srv["env"]}).')
    m.LOGS.mkdir(parents=True, exist_ok=True)
    procs = {srv["name"]: start_server(srv, api_key) for srv in m.SERVERS}

    # 4. Chờ sẵn sàng
    m.step(f"Chờ nạp model (tối đa {m.cfg.CHO_SAN_SANG_GIAY} giây mỗi server)")
    all_ok = True
    for srv in m.SERVERS:
        if wait_ready(srv, procs[srv["name"]], api_key):
            print(f"Cổng {srv['port']} ({srv['name']}) sẵn sàng.")
        else:
            all_ok = False
            print(f"Cổng {srv['port']} ({srv['name']}) CHƯA sẵn sàng. "
                  f"Xem {m.log_file(srv['name'])}")

    # 5. Tường lửa (chỉ khi phục vụ máy khác) – chỉ các cổng của server đang chạy.
    # Windows mặc định chặn kết nối từ máy khác vào, nên server chạy rồi mà máy khác vẫn không
    # gọi được cho tới khi có quy tắc này. Ý nghĩa từng phần của lệnh in ra:
    #   New-NetFirewallRule          : thêm một quy tắc tường lửa (cần quyền Administrator)
    #   -DisplayName                 : tên quy tắc, để tìm và xoá sau này
    #   -Direction Inbound           : áp dụng cho kết nối từ ngoài VÀO máy này
    #   -Protocol TCP -LocalPort ... : chỉ mở đúng các cổng server đang dùng
    #   -Action Allow                : cho phép
    #   -Profile Domain,Private      : chỉ khi mạng là mạng công ty / mạng riêng, KHÔNG mở ở Wi-Fi công cộng
    # Chạy một lần: quy tắc được Windows giữ lại cả sau khi khởi động lại máy.
    if m.C["CHO_MAY_KHAC_GOI"] and m.SERVERS:
        ports = ",".join(str(srv["port"]) for srv in m.SERVERS)
        print("\nMáy khác muốn gọi vào cần mở tường lửa. Mở PowerShell bằng quyền "
              "Administrator, chạy MỘT lần:\n"
              f'  New-NetFirewallRule -DisplayName "chatbot embed/rerank" -Direction Inbound '
              f"-Protocol TCP -LocalPort {ports} -Action Allow -Profile Domain,Private")

    if not all_ok:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
