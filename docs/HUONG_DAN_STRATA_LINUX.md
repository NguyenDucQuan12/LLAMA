# Hướng dẫn chạy Qwen4 (Strata) trên Linux cho chatbot

Tài liệu này hướng dẫn cài, chạy và vận hành **Qwen4-35B-A3B bằng Strata** trên một máy Ubuntu, trong tài liệu gọi là **máy chạy Qwen4**. Đây là model viết câu trả lời cho chatbot: chatbot (chạy trên máy Windows) gọi API kiểu OpenAI của Strata qua địa chỉ `LLM_BASE_URL=http://<IP máy chạy Qwen4>:8068/v1`.

Nội dung chuyển từ bộ cài Qwen4 (`D:\8. Project\Qwen4\phuong-an-A-strata`, tệp `HUONG-DAN-LINUX.md`). Mọi script `.sh` đã được **viết lại bằng Python**, có chú thích tiếng Việt, và **không dùng tham số dòng lệnh**: muốn đổi cách chạy thì sửa biến trong `config.py`. Bộ script nằm ở `deploy\linux_strata\` trong dự án chatbot.

- Các lệnh bắt đầu bằng `$` gõ trong Terminal của máy chạy Qwen4 (gõ trực tiếp hoặc qua `ssh`). Lệnh `PS>` gõ trong PowerShell trên Windows. Khi gõ, bỏ `$ ` / `PS> ` ở đầu.
- Cách đọc màn hình Monitor của Strata: [STRATA_MONITOR.md](STRATA_MONITOR.md).

### Quy ước tên máy và địa chỉ

Tài liệu gọi máy theo việc máy đó đang làm. **Các địa chỉ dưới đây chỉ là ví dụ**: khi làm theo, thay bằng IP thật của máy bạn (Linux: `hostname -I`, Windows: `ipconfig`).

| Tên trong tài liệu | Máy này đang làm gì | Địa chỉ ví dụ |
| --- | --- | --- |
| **Máy chạy Qwen4** | Strata, cổng 8068. Còn gọi là "máy Linux" hay "máy chủ" trong tài liệu này | `172.16.34.102` |
| **Máy hỏi đáp** | `chatbot api` / `chatbot ui` (Windows), gọi sang máy chạy Qwen4 | `172.16.34.250` |
| **Máy phát triển** | Laptop viết code, giữ bản gốc của bộ script | – |
| **Máy chạy embedding**, **máy chạy Qdrant** | Hai dịch vụ khác của chatbot (cổng 8001, 6333). Trong ví dụ này chúng nằm **chung máy** với Qwen4 | `172.16.34.102` |

- `quan` là tên tài khoản Linux ví dụ, `172.16.34.0/24` là dải mạng ví dụ.
- Chỗ ghi `<IP máy ...>` phải tự điền, bỏ cả dấu `<` `>`.
- "**Máy đang dùng**" trong tài liệu là máy thật đã cài và đo số liệu: Dell Precision 7960 Tower, GPU NVIDIA RTX 4500 Ada 24 GB, 125 GB RAM. Máy khác thì số đo sẽ khác.

---

## Mục lục

1. [Tổng quan](#1-tổng-quan)
2. [Yêu cầu](#2-yêu-cầu)
3. [Chép bộ script sang Linux và quy tắc chạy lệnh](#3-chép-bộ-script-sang-linux-và-quy-tắc-chạy-lệnh)
4. [Đối chiếu script .sh cũ và .py mới](#4-đối-chiếu-script-sh-cũ-và-py-mới)
5. [Máy đã cài bằng bộ .sh cũ: chuyển sang bộ Python](#5-máy-đã-cài-bằng-bộ-sh-cũ-chuyển-sang-bộ-python)
6. [Cài mới từ đầu (bước 0–4)](#6-cài-mới-từ-đầu-bước-04)
7. [Nối chatbot với Strata](#7-nối-chatbot-với-strata)
8. [Gọi mô hình qua API (thử bằng tay)](#8-gọi-mô-hình-qua-api-thử-bằng-tay)
9. [Vận hành hằng ngày](#9-vận-hành-hằng-ngày)
10. [API key: lấy, đổi, nạp](#10-api-key-lấy-đổi-nạp)
11. [Thay đổi cấu hình Strata](#11-thay-đổi-cấu-hình-strata)
12. [Benchmark và dò cấu hình tối ưu](#12-benchmark-và-dò-cấu-hình-tối-ưu)
13. [Giám sát](#13-giám-sát)
14. [VRAM và màn hình](#14-vram-và-màn-hình)
15. [Truy cập từ máy khác (LAN, SSH tunnel)](#15-truy-cập-từ-máy-khác-lan-ssh-tunnel)
16. [Cập nhật Strata, gỡ cài đặt](#16-cập-nhật-strata-gỡ-cài-đặt)
17. [Xử lý lỗi](#17-xử-lý-lỗi)
18. [Bản đồ tệp](#18-bản-đồ-tệp)
19. [Tóm tắt lệnh](#19-tóm-tắt-lệnh)

---

## 1. Tổng quan

### 1.1. Chatbot và Strata nói chuyện thế nào

```
 MÁY HỎI ĐÁP (Windows)                             MÁY CHẠY QWEN4 (Ubuntu)
 ┌──────────────────────────────┐                 ┌──────────────────────────────────────┐
 │ chatbot api / chatbot ask    │   HTTP (LAN)    │ strata.service (user aisvc)           │
 │  .env:                       │ ──────────────► │  Strata  ── Qwen4-35B-A3B Balanced    │
 │   LLM_BASE_URL=…<IP>:8068/v1 │  Bearer API_KEY │  cổng 8068, API kiểu OpenAI /v1       │
 │   LLM_MODEL=qwen4-35b-a3b-…  │ ◄────────────── │  GPU 24 GB + RAM (expert)             │
 │   API_KEY=<key Strata>       │   câu trả lời   │                                       │
 └──────────────────────────────┘                 │ strata-watchdog.timer (mỗi phút)      │
                                                  │ strata-exporter.service (:9501)       │
                                                  │ (+ embedding, Qdrant – Docker,        │
                                                  │    xem HUONG_DAN_EMBEDDING_LINUX.md)  │
                                                  └──────────────────────────────────────┘
```

- Chatbot chỉ cần **3 giá trị**: địa chỉ, tên mô hình, API key. Script `chatbot_env.py` in sẵn cả ba ([mục 7](#7-nối-chatbot-với-strata)).
- Strata mặc định chỉ nghe `127.0.0.1`, tức là chỉ chương trình trên chính máy đó gọi được. Chatbot nằm ở máy khác nên **phải bật LAN** bằng `lan_on.py`; quên bước này thì chatbot báo không kết nối được dù Strata vẫn chạy tốt.
- Strata trả lời **một request mỗi lúc**. Nhiều người hỏi chatbot cùng lúc thì các câu hỏi xếp hàng.

### 1.2. Cái gì nằm ở đâu

Có hai nơi khác nhau, cần phân biệt rõ:

| Nơi | Đường dẫn | Chủ sở hữu | Nội dung |
| --- | --- | --- | --- |
| **Bộ script** | `/home/quan/chatbot-strata` (chép từ `deploy\linux_strata`) | `quan` | Script Python, `config.py`, cấu hình mẫu. Chỉ dùng khi cài và chạy lệnh quản trị. Chép lại hay xoá **không ảnh hưởng** dịch vụ đang chạy. |
| **Nơi chạy thật** | `/opt/ai` | `aisvc` (user dịch vụ) | Strata, mô hình, cấu hình đang dùng, API key, log, venv Python. |

Bên trong `/opt/ai`:

| Đường dẫn | Nội dung |
| --- | --- |
| `/opt/ai/.local/bin/strata` | Chương trình Strata Terminal |
| `/opt/ai/.local/share/strata/` | Engine, thành phần GPU Strata tải về |
| `/opt/ai/models/` | Mô hình (gói Balanced khoảng 22,64 GB) |
| `/opt/ai/config/strata.conf` | Cấu hình Strata **đang dùng** (sửa tệp này, không sửa bản mẫu trong bộ script) |
| `/opt/ai/config/strata.env` | API key (`STRATA_API_KEY`), quyền 600 |
| `/opt/ai/.config/strata/run-defaults.json` | Sampling mặc định (temperature 0,7, top_p 0,8, top_k 20) |
| `/opt/ai/bin/` | Script chạy dưới systemd (`start_strata.py`, `strata_watchdog.py`...), exporter, công cụ benchmark |
| `/opt/ai/venv/` | Python venv cho exporter và benchmark |
| `/opt/ai/logs/bench/` | Kết quả benchmark (JSON, CSV) |

Dịch vụ systemd:

| Unit | Việc |
| --- | --- |
| `strata.service` | Chạy Strata, API ở `http://127.0.0.1:8068` (và `http://<IP máy chạy Qwen4>:8068` khi bật LAN) |
| `strata-watchdog.timer` | Mỗi phút gọi `/health`; lỗi 3 lần liên tiếp thì khởi động lại Strata |
| `strata-exporter.service` | Xuất số liệu cho Prometheus ở `127.0.0.1:9501` |

### 1.3. Hai loại cấu hình

| Tệp | Quyết định | Sửa thế nào |
| --- | --- | --- |
| `config.py` (trong bộ script) | Script làm việc **thế nào**: cài vào đâu, user nào, dừng có tắt tự chạy không, benchmark bao nhiêu người, mở LAN cho dải mạng nào... | Sửa trên Windows (`deploy\linux_strata\config.py`) rồi chép sang, hoặc `nano ~/chatbot-strata/config.py` |
| `/opt/ai/config/strata.conf` | Strata chạy **thế nào**: preset mô hình, context, cổng, KV, LAN... | `sudo nano /opt/ai/config/strata.conf` rồi `sudo python3 restart.py` |

### 1.4. Vì sao có user riêng `aisvc`?

`aisvc` là **user hệ thống** (UID dưới 1000, không mật khẩu, shell `/usr/sbin/nologin`): không ai đăng nhập được, nó chỉ tồn tại để chạy dịch vụ.

| Nếu chạy Strata bằng… | Vấn đề |
| --- | --- |
| `root` | Strata mở cổng mạng và chạy mã tải từ Internet. Một lỗ hổng trong Strata sẽ chiếm được **toàn quyền** máy. |
| `quan` | Strata đọc, sửa được toàn bộ dữ liệu cá nhân (`~/.ssh`, mã nguồn...). Đổi mật khẩu, xoá tài khoản, dọn home có thể làm hỏng dịch vụ. |
| `aisvc` | Chỉ có quyền trên `/opt/ai` và GPU (nhóm `video`, `render`). Hỏng hay bị tấn công thì thiệt hại giới hạn ở đó. |

Hệ quả cần nhớ:

- `aisvc` **không đọc được** gì trong `/home/quan` (quyền `750`). Mọi tệp `aisvc` cần đều được `install.py` chép sang `/opt/ai`. Tệp GGUF tự tải cũng phải đặt trong `/opt/ai/models`.
- Bạn (`quan`) cũng không xem thẳng được `/opt/ai` (quyền `750`): dùng `sudo`, ví dụ `sudo ls -lh /opt/ai/models`.
- Script Python tự chuyển sang user `aisvc` ở những bước cần thiết (Python đổi user ngay trong tiến trình con, không gọi thêm `sudo`). Chạy lệnh Strata bằng tay thì luôn qua `sudo -u aisvc -H …`.

```bash
$ sudo du -sh /opt/ai/models        # dung lượng mô hình đã tải (đích ~22,6 GB)
$ df -h /opt                        # dung lượng ổ còn trống
```

---

## 2. Yêu cầu

| Hạng mục | Yêu cầu | Kiểm tra bằng |
| --- | --- | --- |
| Hệ điều hành | Ubuntu 22.04 hoặc 24.04 | `lsb_release -a` |
| Python | 3.10 trở lên (có sẵn trong Ubuntu 22.04/24.04) | `python3 --version` |
| Driver NVIDIA | ≥ 580 (máy đang dùng: 595.112.07) | `nvidia-smi` |
| RAM | Khuyến nghị ≥ 64 GB (expert không vừa VRAM nằm trong RAM) | `free -h` |
| Ổ trống ở `/opt` | ≥ 40 GB | `df -h /opt` |
| Mạng | Ra được GitHub, Hugging Face (tải Strata, mô hình), PyPI (exporter) | `curl -sI https://github.com \| head -1` |
| Quyền | Tài khoản có `sudo` | `sudo -v` |

Bộ script chỉ dùng thư viện có sẵn của Python, **không cần `pip install`** gì thêm. Riêng exporter cài `prometheus_client`, `psutil` vào venv riêng `/opt/ai/venv` (tự động, tắt được bằng `CAI_EXPORTER = False`).

---

## 3. Chép bộ script sang Linux và quy tắc chạy lệnh

### 3.1. Chép sang (từ máy Windows có dự án chatbot)

```powershell
# Vào thư mục dự án, vì lệnh scp dưới ghi đường dẫn tính từ đây (deploy\...)
PS> cd "D:\8. Project\AI_chatbot"
# dạng chung: scp -r <thư mục cần chép> <tài khoản>@<IP máy chạy Qwen4>:<thư mục đích>
PS> scp -r deploy\linux_strata quan@172.16.34.102:/home/quan/chatbot-strata
```

`quan`, `172.16.34.102` và thư mục dự án là ví dụ, thay bằng của bạn. Phải chép vì các script này quản trị Strata ngay trên máy chạy Qwen4 (cài dịch vụ, đọc `/opt/ai`), không điều khiển từ xa được.

- Lần đầu sẽ hỏi `Are you sure you want to continue connecting` → gõ `yes`, rồi nhập mật khẩu tài khoản Linux.
- Nếu `/home/quan/chatbot-strata` **đã có**, `scp` sẽ tạo thêm tầng `chatbot-strata/linux_strata`. Khi cập nhật bản mới, xoá bản cũ trước rồi chép lại:

  ```powershell
  # ssh <máy> "<lệnh>" = chạy một lệnh trên máy Linux rồi thoát. rm -rf = xoá cả thư mục, không hỏi lại
  PS> ssh quan@172.16.34.102 "rm -rf ~/chatbot-strata"
  # Chép bản mới sang; -r = cả thư mục con
  PS> scp -r deploy\linux_strata quan@172.16.34.102:/home/quan/chatbot-strata
  ```

  Xoá thư mục bộ script **không** ảnh hưởng Strata đang chạy (mọi thứ đang chạy nằm ở `/opt/ai`). Nhưng nếu đã sửa `config.py` ngay trên Linux thì sửa lại bản trên Windows trước, kẻo mất.
- Các tệp đều dùng xuống dòng kiểu Linux (LF). Nếu sửa trên Windows bằng VS Code, giữ `LF` ở góc phải dưới. Tệp `.gitattributes` ở thư mục gốc dự án buộc Git giữ LF cho `deploy\linux_strata` và `deploy\linux_embedding`; không có nó, Git trên Windows đổi sang kiểu Windows (CRLF) khi lấy mã về và Linux có thể đọc sai tệp cấu hình.

### 3.2. Quy tắc chạy lệnh

1. **Đứng trong thư mục bộ script**, rồi gõ `sudo python3 <tên>.py`:

   ```bash
   # Vào thư mục bộ script: các script tìm config.py và các tệp đi kèm ở đây
   $ cd ~/chatbot-strata
   # sudo = quyền quản trị (cần để đọc key và cấu hình trong /opt/ai). health.py chỉ kiểm tra, không thay đổi gì
   $ sudo python3 health.py
   ```

2. **Luôn dùng `sudo`.** Thiếu `sudo`, script dừng và nhắc lại lệnh đúng.
3. **Không có tham số dòng lệnh.** Mỗi việc là một tệp riêng (`key_show.py`, `key_new.py`, `lan_on.py`...). Lựa chọn khác (dừng có tắt tự chạy không, benchmark bao nhiêu người...) đặt trong `config.py`, đánh số BƯỚC 1–7, có giải thích từng giá trị.
4. **Các script chạy lại được.** Bước nào lỗi giữa chừng: sửa nguyên nhân rồi chạy lại đúng lệnh đó. Phần đã xong được bỏ qua (Strata đã cài, key đã có, cấu hình đã chép **không** bị ghi đè).
5. **Câu hỏi `[c/K]`:** gõ `c` rồi Enter để đồng ý. Chỉ Enter (chữ `K` in hoa là mặc định) nghĩa là **không**. Muốn tự trả lời "có" cho mọi câu: đặt `TU_DONG_DONG_Y = True` trong `config.py`.

---

## 4. Đối chiếu script .sh cũ và .py mới

| Bộ cài Qwen4 cũ (`phuong-an-A-strata/linux/`) | Bộ Python (`~/chatbot-strata/`) | Ghi chú |
| --- | --- | --- |
| `common/linux/lib.sh` | `common.py` | Thư viện dùng chung |
| `common/linux/prepare-ubuntu.sh --with-docker ...` | `prepare_ubuntu.py` | Tham số chuyển thành `CAI_DOCKER`, `BAT_UFW`, `BAT_ECC`, `GIOI_HAN_CONG_SUAT_W` (config.py BƯỚC 3) |
| `install.sh [--no-exporter]` | `install.py` | `--no-exporter` → `CAI_EXPORTER = False` |
| `choose-model.sh` | `choose_model.py` | |
| `choose-model.sh --tune` | `tune.py` | |
| `start.sh` / `stop.sh [--disable]` / `restart.sh` | `start.py` / `stop.py` / `restart.py` | `--disable` → `TAT_TU_CHAY_KHI_DUNG = True` |
| `health.sh` (+ `strata-health.sh`) | `health.py` | |
| `status.sh` | `status.py` | |
| `monitor.sh` | `monitor.py` | |
| `key.sh show \| new \| set` | `key_show.py` / `key_new.py` / `key_set.py` | |
| `lan.sh on [CIDR] \| off \| status` | `lan_on.py` / `lan_off.py` / `lan_status.py` | CIDR → `LAN_CIDR` (config.py BƯỚC 6) |
| `bench.sh [--strata]` | `bench.py` | `--strata` → `BENCH_CHAY_THEM_STRATA = True` |
| `uninstall.sh` | `uninstall.py` | |
| `start-strata.sh` (ExecStart) | `bin/start_strata.py` | Chạy dưới systemd, nằm ở `/opt/ai/bin` |
| `stop-strata.sh` (ExecStop) | `bin/stop_strata.py` | |
| `strata-health.sh --watchdog` | `bin/strata_watchdog.py` | |
| `/bin/sh -c '. strata.conf; exec ... exporter'` | `bin/run_exporter.py` | |
| — | `chatbot_env.py` | **Mới:** in 3 dòng `.env` cho chatbot |
| `config/strata.conf`, `config/run-defaults.json` | `config/strata.conf`, `config/run-defaults.json` | Giữ nguyên cú pháp `KEY="VALUE"`: tệp đang dùng ở `/opt/ai` vẫn đọc được. Bản mẫu mới đặt sẵn cổng 8068 |
| `common/exporter/llm_placement_exporter.py`, `common/bench/bench_api.py` | `bin/llm_placement_exporter.py`, `bin/bench_api.py` | Chép nguyên văn (vốn đã là Python) |

Không chuyển:

- **Thư mục `windows/` (.ps1):** Strata của chatbot chạy trên Linux nên không cần.
- **Bộ giám sát Grafana** (`common/linux/install-monitoring.sh`, `common/monitoring/`): tuỳ chọn, cần Docker, gồm nhiều tệp dashboard. Nếu cần, vẫn cài từ bộ Qwen4 ([mục 13](#13-giám-sát)). `install.py` và `key_new.py` vẫn tự cập nhật key/cổng cho bộ giám sát nếu nó đã được cài.
- `llama-server-du-phong.sh` và `strata.service` ở gốc thư mục `phuong-an-A-strata` (bản nháp cũ, không được dùng).

---

## 5. Máy đã cài bằng bộ .sh cũ: chuyển sang bộ Python

Chỉ dành cho máy **trước đây đã cài Strata bằng bộ `.sh`**: Strata, mô hình, key, cấu hình đều đã có trong `/opt/ai`. Máy mới hoàn toàn thì bỏ qua, sang [mục 6](#6-cài-mới-từ-đầu-bước-04). Kiểm tra máy thuộc loại nào: `systemctl cat strata.service | grep Exec` in ra đường dẫn đuôi `.sh` là bộ cũ, đuôi `.py` là đã chuyển xong.

Chuyển sang bộ Python **không tải lại gì** và **không đổi key**:

```bash
# Vào thư mục bộ script: các script tìm config.py và các tệp đi kèm ở đây
$ cd ~/chatbot-strata
$ sudo python3 install.py      # giữ Strata, mô hình, key, strata.conf; thay script trong /opt/ai/bin và unit systemd
$ sudo python3 restart.py      # chạy lại Strata bằng script Python (ngắt câu trả lời đang chạy ~1–3 phút)
$ sudo python3 health.py       # kiểm tra
```

`install.py` in các dòng dạng:

```
[ OK ] Strata đã có: strata 0.2.xx
[ OK ] Giữ nguyên cấu hình đang dùng /opt/ai/config/strata.conf
[ OK ] Giữ nguyên API key trong /opt/ai/config/strata.env
[qwen4] Đã xoá script cũ /opt/ai/bin/start-strata.sh (thay bằng bản Python)
[qwen4] Đã cài /etc/systemd/system/strata.service
...
```

Kiểm tra unit đã trỏ sang Python:

```bash
# In khai báo của dịch vụ, chỉ lấy dòng có "Exec" = lệnh dùng để chạy và dừng Strata
$ systemctl cat strata.service | grep Exec
ExecStart=/usr/bin/python3 /opt/ai/bin/start_strata.py
ExecStop=/usr/bin/python3 /opt/ai/bin/stop_strata.py
```

Vì key và cổng không đổi, **`.env` của chatbot giữ nguyên**. Thư mục bộ cài cũ `~/Desktop/Project/Qwen4` có thể giữ lại để tham khảo (cài phương án B, bộ giám sát) hoặc xoá: dịch vụ không còn dùng tới nó.

---

## 6. Cài mới từ đầu (bước 0–4)

Dùng cho máy mới chưa có gì trong `/opt/ai`.

### Bước 0 – Chuẩn bị Ubuntu (một lần, nên làm)

Sửa `config.py` BƯỚC 3 nếu cần (mặc định: không cài Docker, không bật UFW), rồi:

```bash
# Cài gói cần thiết, kiểm tra driver, tạo user dịch vụ (chi tiết ngay dưới). Chạy lại nhiều lần không hại gì
$ sudo python3 prepare_ubuntu.py
```

Sáu việc: (1) cài gói cơ bản `build-essential cmake git curl wget htop nvtop python3-venv jq`; (2) kiểm tra driver, bật persistence mode (**không** cài lại driver); (3) Docker + NVIDIA Container Toolkit nếu `CAI_DOCKER = True` (chỉ cần cho Grafana); (4) tạo user `aisvc` và `/opt/ai`; (5) bỏ giới hạn memlock cho `aisvc` (Strata ghim toàn bộ expert trong RAM); (6) UFW nếu `BAT_UFW = True`.

> **Cẩn thận với UFW** nếu máy này còn chạy Qdrant (cổng 6333) và embedding (cổng 8001) cho chatbot. `BAT_UFW = True` chỉ mở SSH và 443, các cổng khác bị chặn hết, nên chatbot sẽ mất kết nối tới hai dịch vụ đó. Phải tự mở thêm (`172.16.34.0/24` là dải mạng ví dụ):
>
> ```bash
> $ sudo ufw allow from 172.16.34.0/24 to any port 6333 proto tcp
> $ sudo ufw allow from 172.16.34.0/24 to any port 8001 proto tcp
> ```

### Bước 1 – Cài Strata và dịch vụ

```bash
# Cài Strata vào /opt/ai và khai báo dịch vụ để Ubuntu tự quản lý. Chưa tải mô hình, chưa chạy
$ sudo python3 install.py
```

| # | Việc | Dòng log mong đợi |
| --- | --- | --- |
| 1 | Đọc thông tin GPU, cảnh báo nếu VRAM đã bị chiếm | `[qwen4] GPU: NVIDIA RTX 4500 Ada Generation, driver 595.112.07, VRAM .../24570 MiB đang dùng` |
| 2 | Tạo user `aisvc`, thư mục `/opt/ai` | `[qwen4] Tạo user dịch vụ aisvc (home /opt/ai)` |
| 3 | Tải script cài chính thức của Strata, in sha256, **hỏi** trước khi chạy | `Chạy script cài Strata dưới user aisvc? [c/K]` |
| 4 | Script Strata tải Strata Terminal, kiểm checksum và chữ ký | `Checksum ok.` `Signature ok.` `Installed.` |
| 5 | Chép `strata.conf`, sinh API key, ghi sampling mặc định | `[ OK ] Đã sinh API key mới trong /opt/ai/config/strata.env (quyền 600)` |
| 6 | Chép script vào `/opt/ai/bin`, cài unit systemd | `[qwen4] Đã cài /etc/systemd/system/strata.service` … |
| 7 | Tạo venv Python, cài thư viện exporter | `[ OK ] Exporter và công cụ bench đã ở /opt/ai/bin` |
| 8 | Bật `strata-exporter.service`, kết thúc | `[ OK ] Cài xong. Bước tiếp:` |

Muốn đọc script cài của Strata trước khi đồng ý ở bước 3: mở terminal khác, `sudo less /opt/ai/install-strata.sh`.

Cảnh báo `Đã có 2127 MiB VRAM bị chiếm trước khi chạy mô hình` chỉ là cảnh báo: Strata vẫn chạy, chỉ có ít VRAM hơn cho expert cache (xem [mục 14](#14-vram-và-màn-hình)).

Kiểm tra sau bước 1:

```bash
# sudo -u aisvc -H = chạy dưới user dịch vụ aisvc, dùng thư mục nhà của nó; --version = in phiên bản, chứng tỏ đã cài xong
$ sudo -u aisvc -H /opt/ai/.local/bin/strata --version
# Các tệp khai báo dịch vụ phải có mặt ở đây thì systemd mới biết
$ ls -l /etc/systemd/system/strata*.service /etc/systemd/system/strata-watchdog.timer
$ systemctl is-active strata-exporter.service       # active
$ sudo ls -l /opt/ai/config                          # strata.conf, strata.env
```

### Bước 2 – Chọn và tải mô hình (tương tác, một lần)

Nên chạy trong terminal rộng (≥ 120 cột).

```bash
# Mở màn hình chọn mô hình của Strata rồi tải về
$ sudo python3 choose_model.py
```

Script dừng `strata.service` nếu đang chạy, liệt kê mô hình đã có, in cổng lấy từ `strata.conf`, rồi mở màn hình `strata launch` dưới user `aisvc`. Chọn:

| Mục trên màn hình | Chọn |
| --- | --- |
| Model | **Qwen4-35B-A3B** → gói **Strata Balanced** (22,64 GB, cho card 24 GiB) |
| Nguồn | Hugging Face (`strata-engine/Qwen4-35B-A3B-Strata`); chậm thì ModelScope |
| Folder | `/opt/ai/models` |
| Context | **64K** |
| Memory format (KV) | **8-bit** |
| Pictures | **No** |
| Parallel | **fit to your card** (Qwen4 trên máy này chỉ trả lời 1 request mỗi lúc, chọn gì cũng như nhau) |
| Tuning | **quick** hoặc **skip** (dò kỹ làm riêng bằng `tune.py`) |
| Access | **This computer only**, port **đúng số script in ra** (máy đang dùng: **8068**, vì cổng 8080 đã bị phần mềm khác trên máy giữ – traefik của CVAT) |
| Key | Bỏ qua: script đã truyền key trong `strata.env` |
| Preset | Strata **tự đặt tên**, ví dụ **Balanced 64K**. Giữ tên đó |

Tải khoảng 22,6 GB, mỗi tệp được kiểm SHA-256. Khi màn hình Monitor hiện ra (mô hình đã chạy), nhấn **`q`** và chọn **dừng (stop)**: từ đây systemd quản lý Strata.

Sau khi thoát, script kiểm tra `STRATA_PRESET` trong `/opt/ai/config/strata.conf` có khớp tên preset không. Không khớp thì `strata.service` sẽ lỗi `There is no saved preset called ...`; sửa bằng tay (tên ở cột đầu, giữ nguyên dấu cách và chữ hoa):

```bash
# sudo -u aisvc -H = chạy dưới user dịch vụ aisvc, dùng thư mục nhà của nó: preset lưu ở đó, và chỉ user
# này vào được /opt/ai (tài khoản khác báo Permission denied). --list-presets = chỉ liệt kê, không chạy mô hình
$ sudo -u aisvc -H /opt/ai/.local/bin/strata launch --list-presets
# sed -i 's/A/B/' <tệp> = thay A bằng B ngay trong tệp. Ở đây: thay cả dòng STRATA_PRESET=... bằng tên đúng
# (đổi "Balanced 64K" thành tên bạn thấy ở lệnh trên)
$ sudo sed -i 's/^STRATA_PRESET=.*/STRATA_PRESET="Balanced 64K"/' /opt/ai/config/strata.conf
```

**Dùng tệp GGUF có sẵn thay cho gói Strata:** đặt `STRATA_MODEL_PATH` trong `strata.conf` tới **shard đầu tiên** của tệp GGUF, nằm trong `/opt/ai/models`.

### Bước 3 – Mở cho chatbot gọi qua mạng, rồi chạy

```bash
$ sudo python3 lan_on.py       # STRATA_ACCESS="lan" + quy tắc UFW (nếu UFW bật) + khởi động lại
$ sudo python3 start.py        # nếu lan_on.py đã khởi động thì lệnh này chỉ xác nhận lại
```

`start.py` bật `strata.service` và `strata-watchdog.timer` (tự chạy khi bật máy), chờ Strata sẵn sàng rồi in kết quả kiểm tra. Lần đầu có thể mất vài phút (nạp mô hình vào RAM/VRAM), tối đa 30 phút. Theo dõi trong terminal khác:

```bash
# Xem nhật ký của Strata; -u = chỉ dịch vụ này, -f = hiện tiếp dòng mới. Ctrl+C để thoát, không làm dừng Strata
$ journalctl -u strata.service -f
```

Kết quả mong đợi:

```
[ OK ] Strata chạy ở http://127.0.0.1:8068
Strata URL            http://127.0.0.1:8068   (STRATA_PORT trong /opt/ai/config/strata.conf)
GET /health           OK
GET /v1/models        OK qwen4-35b-a3b-balanced
GET /metrics          OK (application/json)
strata.service        active
...
```

### Bước 4 – Kiểm tra

```bash
# Gọi thử API bằng key thật và xem dịch vụ có chạy không; chỉ kiểm tra
$ sudo python3 health.py
```

| Dòng | Ý nghĩa | Khi lỗi |
| --- | --- | --- |
| `GET /health OK` | Strata đang phục vụ | Xem `status.py`, [mục 17](#17-xử-lý-lỗi) |
| `GET /v1/models OK <tên>` | API key đúng, mô hình đã nạp. **`<tên>` chính là `LLM_MODEL` của chatbot** | Key sai hoặc Strata chưa nạp xong |
| `GET /metrics OK (...)` | Có số liệu cho giám sát | Không ảnh hưởng chat |
| `strata.service active` | systemd đang quản lý | |
| `VRAM, nhiệt, công suất` | Bộ nhớ GPU đang dùng, nhiệt độ, công suất | |
| (cuối) `launch --status` | Trạng thái chi tiết từ Strata | |

---

## 7. Nối chatbot với Strata

### Bước 1 – Lấy 3 dòng cấu hình (trên Linux)

```bash
# Đọc cổng, key, tên mô hình đang chạy rồi in sẵn 3 dòng để chép. Có in key: đừng chạy khi người khác nhìn màn hình
$ sudo python3 chatbot_env.py
```

Kết quả (script tự điền IP của máy đang chạy nó; IP dưới đây là ví dụ):

```
# ---- Chép 3 dòng dưới vào .env của chatbot (thay các dòng cùng tên) ----
LLM_BASE_URL=http://172.16.34.102:8068/v1
LLM_MODEL=qwen4-35b-a3b-balanced
API_KEY=<key 48 ký tự>
# -------------------------------------------------------------------------
```

Nếu script cảnh báo `Strata đang chỉ nghe 127.0.0.1`, chạy `sudo python3 lan_on.py` trước. Màn hình **hiện key**: đừng chụp màn hình hay dán vào nơi công khai.

### Bước 2 – Sửa `.env` của chatbot (trên Windows)

Mở `.env` trong thư mục dự án chatbot trên **từng máy chạy chatbot** (ví dụ máy hỏi đáp: `D:\Quan\Project\Chatbot\.env`; máy phát triển: `D:\8. Project\AI_chatbot\.env`), thay 3 dòng cùng tên ở nhóm "1. MODEL TRẢ LỜI". Mỗi máy đọc `.env` của riêng nó, nên sửa ở một máy không có tác dụng cho máy kia.

| Biến trong `.env` | Lấy từ | Ghi chú |
| --- | --- | --- |
| `LLM_BASE_URL` | `http://<IP máy chạy Qwen4>:<STRATA_PORT>/v1` | Có `/v1` ở cuối |
| `LLM_MODEL` | dòng `GET /v1/models OK <tên>` của `health.py` | Đổi preset/context thì tên có thể đổi |
| `API_KEY` | `sudo python3 key_show.py` | Chatbot cũng nhận tên `LLM_API_KEY` |
| `LLM_REASONING_EFFORT` | để `off` | Chatbot gửi `reasoning_effort=off` trong mỗi request: trả lời ngay, không "suy nghĩ" trước (nhanh hơn nhiều) |
| `LLM_TEMPERATURE`, `LLM_TOP_P`, `LLM_TOP_K` | 0,7 / 0,8 / 20 | Giống sampling mặc định của Strata; không dùng temperature 1,0 (tool call có thể bị bỏ qua) |

### Bước 3 – Kiểm tra từ Windows

```powershell
# Gọi thử Qwen4 qua mạng bằng 3 dòng vừa điền (và các dịch vụ khác trong .env)
PS> chatbot check
```

Dòng `[ OK ] Qwen4 (Strata): {'ok': True, 'models': ['qwen4-35b-a3b-balanced']}` là đạt. Nếu lỗi:

| Lỗi | Kiểm tra |
| --- | --- |
| Không kết nối được / timeout | Trên máy chạy Qwen4: `sudo python3 lan_status.py` (phải thấy `0.0.0.0:8068`). Trên Windows: `Test-NetConnection 172.16.34.102 -Port 8068` (thay bằng IP máy chạy Qwen4), phải ra `TcpTestSucceeded : True` |
| 401 | `API_KEY` trong `.env` khác `key_show.py` |
| 404 model | `LLM_MODEL` khác tên trong `/v1/models` |

Đã chạy `chatbot api` thì **khởi động lại** nó sau khi sửa `.env`.

### Lưu ý khi chatbot dùng Strata

- **Một request mỗi lúc.** Mỗi câu hỏi chatbot gọi Qwen4 1–3 lần (viết lại câu hỏi, trả lời, tóm tắt nền). Nhiều người hỏi cùng lúc thì xếp hàng, câu sau chờ câu trước.
- **Đừng dừng Strata khi có người đang dùng**: `stop.py`, `restart.py`, `key_new.py`, `lan_on.py`/`lan_off.py` đều ngắt câu trả lời đang chạy.
- **Đổi key** (`key_new.py`/`key_set.py`) thì phải sửa `API_KEY` trong `.env` của **mọi máy** chạy chatbot.
- **Embedding chạy chung máy thì phải dùng CPU khi Strata bật.** Strata chiếm gần hết VRAM (~21–23/24 GB); embedding bản GPU cần thêm ~5,5 GB nên hai bên không cùng nằm trên một card được. Trước khi bật Strata, kiểm tra embedding đang chạy bản nào:

  ```bash
  $ docker inspect -f '{{.Config.Image}}' chatbot-embed     # ...:server = CPU (được) · ...:server-cuda = GPU (phải chuyển về CPU trước)
  ```

  Cách chuyển: [HUONG_DAN_EMBEDDING_LINUX.md, mục 16.7](HUONG_DAN_EMBEDDING_LINUX.md#167-đưa-embedding-ra-khỏi-gpu-của-máy-linux). Qdrant không dùng GPU nên không ảnh hưởng.
- Khi nạp tài liệu hàng loạt bằng embedding CPU, CPU của máy bận hơn, Qwen4 có thể chậm đi chút ít.

---

## 8. Gọi mô hình qua API (thử bằng tay)

Strata cung cấp:

- API kiểu **OpenAI**: `http://127.0.0.1:8068/v1` (`/v1/chat/completions`, `/v1/models`...). Chatbot dùng API này.
- API kiểu **Anthropic**: `http://127.0.0.1:8068` (không có `/v1`).
- Mọi request trừ `GET /health` cần header `Authorization: Bearer <STRATA_API_KEY>`.

Nạp key vào biến môi trường (trên máy Linux):

```bash
# Vào thư mục bộ script: các script tìm config.py và các tệp đi kèm ở đây
$ cd ~/chatbot-strata
# $( ... ) = lấy chữ mà lệnh bên trong in ra; export = đặt thành biến cho các lệnh sau trong cửa sổ này.
# Nhờ vậy key không hiện trên màn hình và không nằm trong lịch sử lệnh
$ export STRATA_API_KEY="$(sudo python3 key_show.py)"
```

Hỏi thử, tắt suy nghĩ (như chatbot):

```bash
# Gửi một câu hỏi tới API. -H = header (key, kiểu dữ liệu); -d = nội dung: tên mô hình, câu hỏi, tắt suy nghĩ;
# jq -r = từ kết quả JSON chỉ lấy phần chữ trả lời. Chép cả khối, vì dấu \ nghĩa là lệnh còn tiếp
$ curl -s http://127.0.0.1:8068/v1/chat/completions \
    -H "Authorization: Bearer $STRATA_API_KEY" -H 'Content-Type: application/json' \
    -d '{"model":"qwen4-35b-a3b-balanced",
         "messages":[{"role":"user","content":"Xin chào, bạn là ai?"}],
         "chat_template_kwargs":{"reasoning_effort":"off"}}' | jq -r '.choices[0].message.content'
```

Python (thư viện `openai`), từ máy bất kỳ trong LAN:

```python
import os
from openai import OpenAI

# 172.16.34.102 chỉ là ví dụ: thay bằng IP máy chạy Qwen4
client = OpenAI(base_url="http://172.16.34.102:8068/v1", api_key=os.environ["STRATA_API_KEY"])
resp = client.chat.completions.create(
    model="qwen4-35b-a3b-balanced",
    messages=[{"role": "user", "content": "Giải thích MoE trong 3 câu."}],
    temperature=0.7,
    extra_body={"chat_template_kwargs": {"reasoning_effort": "off"}},
)
print(resp.choices[0].message.content)
```

Trên Windows còn có sẵn `scripts\examples\call_api.py` của chatbot (gọi API của chatbot, không gọi thẳng Strata).

Trang web của Strata: `http://<IP máy chạy Qwen4>:8068` (khi bật LAN; ví dụ `http://172.16.34.102:8068`), dán key khi được hỏi. Có thẻ Chat, Monitor, About.

---

## 9. Vận hành hằng ngày

Đứng ở `~/chatbot-strata`:

| Việc | Lệnh |
| --- | --- |
| Trạng thái + 30 dòng log gần nhất | `sudo python3 status.py` |
| Kiểm tra sức khoẻ | `sudo python3 health.py` |
| Theo dõi log trực tiếp | `journalctl -u strata.service -f` |
| Log của watchdog | `journalctl -t strata-watchdog --since today` |
| Dừng (giải phóng VRAM), vẫn tự chạy khi bật máy | `sudo python3 stop.py` |
| Dừng và tắt tự chạy | đặt `TAT_TU_CHAY_KHI_DUNG = True` trong `config.py`, rồi `sudo python3 stop.py` |
| Chạy | `sudo python3 start.py` |
| Khởi động lại (sau khi sửa cấu hình) | `sudo python3 restart.py` |
| Mở Monitor | `sudo python3 monitor.py` (thoát bằng `q`, Strata vẫn chạy) |
| Log của engine | `sudo tail -f /opt/ai/.local/state/strata/launch/balanced-64k.engine.log` |
| Xem / đổi API key | `sudo python3 key_show.py` / `key_new.py` / `key_set.py` |
| Bật / tắt / xem LAN | `sudo python3 lan_on.py` / `lan_off.py` / `lan_status.py` |
| Xem GPU | `nvidia-smi` hoặc `nvtop` |

| Lệnh | Làm gì | Khi nào dùng |
| --- | --- | --- |
| `start.py` | Bật `strata.service` (nạp mô hình, vài phút) + watchdog, đặt tự chạy khi bật máy, kiểm tra sức khoẻ. Lỗi thì tự in cấu hình và log | Lần đầu, sau `stop.py` |
| `stop.py` | Dừng watchdog **trước** (để nó không bật lại), rồi dừng Strata, giải phóng VRAM | Cần GPU cho việc khác tạm thời |
| `restart.py` | `stop.py` rồi `start.py` | Sau khi sửa `strata.conf` hoặc `strata.env`, sau `install.py` |

- Strata **không tự khởi động lại** khi engine chết; watchdog làm việc này (sau 3 phút `/health` lỗi).
- Dùng thẳng `sudo systemctl start|stop|restart strata.service` cũng được, nhưng không quản lý watchdog và không in kiểm tra.

---

## 10. API key: lấy, đổi, nạp

Key nằm ở `/opt/ai/config/strata.env` (quyền 600, chỉ `aisvc` và root đọc được). Mỗi lần khởi động, systemd nạp tệp này và `start_strata.py` truyền cho Strata qua `--api-key-env STRATA_API_KEY` (truyền **tên biến**, không truyền giá trị trên dòng lệnh), nên **tệp này là nơi duy nhất quyết định key**.

| Việc | Lệnh |
| --- | --- |
| Xem key | `sudo python3 key_show.py` |
| Sinh key ngẫu nhiên mới (48 ký tự) | `sudo python3 key_new.py` |
| Tự gõ key (gõ ẩn, nhập 2 lần; 16–128 ký tự: chữ, số, `- _ .`) | `sudo python3 key_set.py` |

Đổi key: Strata tự khởi động lại (ngắt câu trả lời đang chạy); exporter và bộ giám sát (nếu có) được cập nhật theo. Script in key mới ở cuối. **Phải** sửa `API_KEY` trong `.env` của chatbot rồi chạy lại `chatbot api`.

| Ở đâu | Cách nạp key |
| --- | --- |
| Terminal trên máy chủ | `export STRATA_API_KEY="$(sudo python3 key_show.py)"` |
| Chatbot (Windows) | Dòng `API_KEY=...` trong `.env` |
| Trang web của Strata | Dán vào ô API key trang web hỏi. Đổi key thì dán lại |
| Ứng dụng kiểu OpenAI khác | `base_url = http://<IP máy chạy Qwen4>:8068/v1`, `api_key = <key>` |
| Ứng dụng kiểu Anthropic | `ANTHROPIC_BASE_URL=http://<IP máy chạy Qwen4>:8068` (không có `/v1`) |
| Monitor | `monitor.py` tự nạp |

Không chép key vào mã nguồn hay commit lên git (`.env` của chatbot đã nằm trong `.gitignore`).

---

## 11. Thay đổi cấu hình Strata

Sửa **bản đang dùng** `/opt/ai/config/strata.conf` (không phải `config/strata.conf` trong bộ script: bản đó chỉ được chép lần đầu):

```bash
# Mở để sửa; Ctrl+O, Enter để lưu, Ctrl+X để thoát. Cần sudo vì tệp thuộc user dịch vụ
$ sudo nano /opt/ai/config/strata.conf
# Strata chỉ đọc cấu hình lúc khởi động nên phải chạy lại. Câu đang trả lời dở sẽ bị ngắt
$ sudo python3 restart.py
```

| Biến | Mặc định | Giá trị khác | Ảnh hưởng |
| --- | --- | --- | --- |
| `STRATA_PRESET` | `Balanced 64K` | tên khác trong `--list-presets` | Mô hình chạy. Phải khớp tuyệt đối |
| `STRATA_MODEL_PATH` | trống | đường dẫn shard GGUF đầu tiên | Chạy tệp GGUF thay preset |
| `STRATA_CONTEXT` | `64k` | `32k`, `128k` | Dài hơn → ít VRAM cho expert cache → chậm hơn. Chatbot dùng ~6–8 nghìn token mỗi câu hỏi nên 64k là dư |
| `STRATA_KV` | `int8` | `q4_0`, `k8v4`, `fp16` | `q4_0` cho context dài hơn với cùng VRAM |
| `STRATA_PARALLEL` | `1` | | Qwen4 trên máy này trả lời **một request mỗi lúc** (Strata báo `--parallel 3 is not used`). Giữ `1` |
| `STRATA_MTP` | `auto` | `on`, `off` | Lớp đoán trước token. `on` ép nạp (~1 GB VRAM) |
| `STRATA_EFFORT` | trống (= `high`) | `off`, `low`, `xhigh` | Mức suy nghĩ mặc định. Chatbot luôn gửi `reasoning_effort=off` nên không ảnh hưởng chatbot |
| `STRATA_DRAFTING` | `auto` | `mtp`, `off` | **Không** dùng `dflash2` |
| `STRATA_VISION` | `off` | `on` | Đọc ảnh, tốn thêm 1–1,4 GB VRAM |
| `STRATA_PORT` | `8068` | | ≥ 1024 và còn trống. Đổi thì phải sửa `LLM_BASE_URL` của chatbot |
| `STRATA_ACCESS` | `local` | `lan` | Bật/tắt bằng `lan_on.py` / `lan_off.py` (không sửa tay) |
| `STRATA_TUNE` | `skip` | `quick`, `thorough` | Dò cấu hình mỗi lần khởi động (chậm); dùng `tune.py` thay thế |
| `STRATA_EXTRA_SET` | trống | `vram-reserve-mib=1536 ram-keep-gib=8` | Tinh chỉnh nâng cao (truyền qua `--set`) |
| `STRATA_RESTART_IF_DIFFERENT` | `0` | `1` | Cho phép chiếm cổng của phiên Strata khác |

Đổi preset hoặc context có thể **đổi tên mô hình** trong `/v1/models`: chạy lại `chatbot_env.py` và cập nhật `LLM_MODEL` của chatbot.

### Đổi cổng Strata

- **Phải ≥ 1024**: chỉ root mở được cổng dưới 1024, Strata chạy dưới `aisvc`.
- **Phải còn trống**: `sudo ss -ltnp | grep -E ':8068\b'` không in gì là trống.
- **Tránh cổng phần mềm khác đang giữ.** Trên máy đang dùng, các cổng đã có chủ là 8080 và 8090 (traefik của CVAT), 8001 (embedding), 6333 (Qdrant).

```bash
$ sudo python3 lan_off.py                                                   # nếu đang bật LAN
# Thay cả dòng STRATA_PORT=... trong cấu hình đang dùng (đổi 8068 thành cổng bạn chọn)
$ sudo sed -i 's/^STRATA_PORT=.*/STRATA_PORT="8068"/' /opt/ai/config/strata.conf
$ sudo python3 lan_on.py                                                    # mở tường lửa theo cổng mới + khởi động lại
```

Cổng chọn trong màn hình `strata launch` được lưu vào preset, nhưng khi chạy dưới systemd, `start_strata.py` luôn truyền `--port` theo `STRATA_PORT`, nên **`strata.conf` là nơi quyết định**. Exporter và bộ giám sát tự đọc cổng mới.

Đổi sampling mặc định: `sudo nano /opt/ai/.config/strata/run-defaults.json`, rồi `restart.py`. (Chatbot gửi sampling riêng trong mỗi request nên không phụ thuộc tệp này.)

---

## 12. Benchmark và dò cấu hình tối ưu

### Benchmark qua API

Thông số ở `config.py` BƯỚC 7 (mặc định 1/2/4/8 người, prompt 2K/8K, 256 token trả lời).

```bash
# Gửi các câu mẫu với số người dùng tăng dần, đo thời gian chờ chữ đầu tiên và số token/giây
$ sudo python3 bench.py
# Liệt kê tệp kết quả, mới nhất ở trên (-t); head = chỉ 10 dòng đầu
$ sudo ls -lt /opt/ai/logs/bench | head
```

Kết quả (TTFT, token/giây, tải đồng thời) lưu dạng JSON và CSV, tên có nhãn `strata-<context>-p<parallel>`. Mục tiêu: ≥ 60 token/giây cho một người. Kết quả đo ngày 15/12/2026 ở [STRATA_MONITOR.md](STRATA_MONITOR.md) mục "Mức chuẩn". Đo lúc **không có ai dùng chatbot**.

### Dò cấu hình (tune thorough)

Strata thử nhiều cách đặt expert để tìm cấu hình nhanh nhất. Mất tới **khoảng 2 giờ**, dịch vụ **bị dừng** trong lúc dò (chatbot không trả lời được), nên làm ngoài giờ:

```bash
# Dừng dịch vụ, dò cấu hình, lưu kết quả. Script không tự bật lại Strata
$ sudo python3 tune.py
# Bật lại để chatbot dùng được, chạy bằng cấu hình vừa dò
$ sudo python3 start.py
```

Giữ `STRATA_TUNE="skip"` để các lần sau dùng lại kết quả. Dò lại sau khi đổi context, parallel, KV, nâng cấp Strata hoặc driver.

Quy trình gợi ý: benchmark mặc định → `tune.py` → benchmark lại → thử `STRATA_CONTEXT="128k"` (và/hoặc `STRATA_KV="q4_0"`) → benchmark → giữ nếu còn đạt mục tiêu.

---

## 13. Giám sát

| Công cụ | Cách mở | Xem gì |
| --- | --- | --- |
| Strata Monitor (terminal) | `sudo python3 monitor.py` | Thời gian thực: token/giây, VRAM, expert trong VRAM, phần cứng |
| Strata Monitor (web) | `http://<IP máy chạy Qwen4>:8068/#monitor` | Như trên, dán key trong thẻ About |
| Exporter | `curl -s http://127.0.0.1:9501/metrics \| head` | Số liệu dạng Prometheus |
| Grafana (tuỳ chọn) | `http://127.0.0.1:3001`, dashboard "Qwen4 · Phương án A (Strata)" | Lịch sử, cảnh báo |

Cách đọc từng ô của Monitor, mức chuẩn của máy và các tình huống thường gặp: [STRATA_MONITOR.md](STRATA_MONITOR.md).

Bộ giám sát Grafana (Prometheus, Alertmanager, Grafana, json_exporter) **không** nằm trong bộ script này. Nếu cần, cài từ bộ Qwen4 (cần Docker):

```bash
# Thư mục bộ cài Qwen4 cũ, nơi có script cài giám sát
$ cd ~/Desktop/Project/Qwen4
# Tải và chạy các container Prometheus, Grafana
$ sudo common/linux/install-monitoring.sh
$ sudo cat /opt/ai/monitoring/secrets/grafana_admin_password    # mật khẩu user admin
$ cd ~/chatbot-strata && sudo python3 install.py                 # cập nhật key/cổng cho json_exporter
```

---

## 14. VRAM và màn hình

Trên máy có giao diện, Xorg, GNOME và remote desktop chiếm sẵn VRAM (lần cài gần nhất đo được **2127 MiB**). Strata vẫn chạy, chỉ có ít VRAM hơn cho expert cache. Khi Strata chạy, GPU của máy đang dùng đầy 23/24 GB (đo ngày 17/12/2026): **không đặt thêm gì lên GPU này trong lúc Strata bật**. Vì vậy embedding của chatbot phải chạy bằng CPU, chỉ dùng GPU khi Strata đã dừng.

```bash
# Liệt kê chương trình đang tính toán trên GPU: mã tiến trình, tên, VRAM đang giữ
$ nvidia-smi --query-compute-apps=pid,process_name,used_memory --format=csv
$ nvidia-smi    # bảng "Processes" cuối cùng liệt kê cả tiến trình đồ hoạ
```

Cách giảm, từ nhẹ tới mạnh:

1. Đóng trình duyệt, ứng dụng dùng GPU, phiên remote desktop không cần thiết.
2. Đăng xuất khỏi phiên đồ hoạ khi không dùng máy trực tiếp.
3. Khởi động máy không giao diện (dành trọn 24 GB cho mô hình), quản trị qua SSH:

   ```bash
   # set-default multi-user.target = từ nay bật máy chỉ vào màn hình chữ, không có giao diện; && sudo reboot = khởi động
   # lại ngay (mọi dịch vụ trên máy gián đoạn vài phút). Muốn có lại giao diện: sudo systemctl set-default graphical.target
   $ sudo systemctl set-default multi-user.target && sudo reboot
   # Quay lại giao diện:
   $ sudo systemctl set-default graphical.target && sudo reboot
   ```

Bộ script không tự làm bước 3.

---

## 15. Truy cập từ máy khác (LAN, SSH tunnel)

### Cách 1: mở cho mạng LAN (chatbot dùng cách này)

```bash
# Cho máy khác gọi Strata (ba việc ở dưới). Có khởi động lại Strata
$ sudo python3 lan_on.py
# Xem Strata đang nghe địa chỉ nào và tường lửa cho phép ai; không thay đổi gì
$ sudo python3 lan_status.py
```

`lan_on.py` làm ba việc: (1) đặt `STRATA_ACCESS="lan"` và `STRATA_LAN_CIDR` trong `strata.conf`; (2) nếu UFW đang bật, thêm quy tắc chỉ cho dải mạng đó vào cổng 8068/tcp; (3) khởi động lại Strata.

Đổi `LAN_CIDR` rồi chạy lại `lan_on.py` thì quy tắc của dải cũ được xoá. Bản script trước ngày 23/12/2026 **không** xoá: thu hẹp từ cả mạng xuống một máy mà quy tắc cũ vẫn còn thì cả mạng vẫn gọi được. Kiểm tra bằng `sudo ufw status numbered`; thấy dòng cũ của cổng 8068 thì xoá bằng `sudo ufw delete <số thứ tự>`.

Dải mạng: `LAN_CIDR` trong `config.py` BƯỚC 6. Để trống thì tự lấy mạng của card mạng chính (ví dụ `172.16.34.0/24`: mọi máy có IP `172.16.34.x`). Muốn chặt hơn, chỉ cho máy hỏi đáp gọi: `LAN_CIDR = "<IP máy hỏi đáp>/32"`, ví dụ `"172.16.34.250/32"`. Khi đó mọi máy khác, kể cả máy phát triển, đều không gọi được.

`lan_status.py` phải cho thấy Strata nghe `0.0.0.0:8068` (hoặc `*:8068`) và, nếu UFW bật, có dòng `8068/tcp ALLOW <dải mạng của bạn>`. Nếu Strata chỉ nghe địa chỉ LAN (ví dụ `172.16.34.102:8068`) mà không nghe `127.0.0.1` thì `health.py` và watchdog trên máy chủ sẽ báo lỗi.

Tắt (chatbot sẽ **không** gọi được nữa): `sudo python3 lan_off.py`.

**Lưu ý khi mở LAN**

- API là **HTTP thường**: key và nội dung hội thoại (kể cả nội dung tài liệu chatbot gửi kèm) đi qua mạng không mã hoá. Chấp nhận được trong mạng nội bộ tin cậy. Dùng rộng cho nhiều người thì cần reverse proxy TLS (HTTPS); bộ script chưa có phần này.
- Mọi ứng dụng dùng chung một key. Lộ key thì `key_new.py` và cập nhật `.env` của chatbot.
- Không dùng `STRATA_ACCESS="cloudflare"` hay `tailscale`: chúng đưa API ra ngoài mạng nội bộ.

### Cách 2: SSH tunnel (không mở cổng, có mã hoá)

Dùng khi chỉ một máy cần gọi tạm, không muốn bật LAN. Trên máy Windows:

```powershell
PS> ssh -N -L 8068:127.0.0.1:8068 quan@172.16.34.102     # thay bằng <tài khoản>@<IP máy chạy Qwen4>
```

Giữ cửa sổ mở; trên máy Windows gọi `http://127.0.0.1:8068/v1` (tức `LLM_BASE_URL=http://127.0.0.1:8068/v1`) với cùng API key. Đóng cửa sổ là mất kết nối, nên không hợp với `chatbot api` chạy lâu dài.

---

## 16. Cập nhật Strata, gỡ cài đặt

### Cập nhật Strata

`install.py` không tải lại Strata khi đã có. Lên bản mới: chạy lại script cài chính thức dưới `aisvc`:

```bash
# 1. Dừng Strata: không thay chương trình khi nó đang chạy
$ sudo python3 stop.py
# 2. Tải script cài chính thức. -f = lỗi thì dừng, không lưu trang báo lỗi; -L = theo địa chỉ chuyển tiếp; -o = lưu thành tệp này
$ sudo curl -fsSL https://github.com/Niko1221/Strata/releases/latest/download/install.sh -o /opt/ai/install-strata.sh
$ sudo less /opt/ai/install-strata.sh                        # đọc trước
# 3. Giao tệp cho user dịch vụ, vì bước sau chạy bằng user đó
$ sudo chown aisvc:aisvc /opt/ai/install-strata.sh
# 4. Chạy script cài dưới aisvc, không dùng root: Strata được đặt đúng vào /opt/ai, script tải về không có quyền quản trị máy
$ cd /opt/ai && sudo -u aisvc -H env HOME=/opt/ai sh /opt/ai/install-strata.sh
# 5. Số phiên bản phải mới hơn trước
$ sudo -u aisvc -H /opt/ai/.local/bin/strata --version
# 6. Chạy lại Strata
$ cd ~/chatbot-strata && sudo python3 start.py
```

Đọc ghi chú phát hành của Strata trước khi cập nhật. Sau khi cập nhật nên chạy `bench.py` (và `tune.py` nếu engine thay đổi). Dùng Strata bản Terminal như trên, **không** dùng Docker (ảnh Docker vẫn ghi tag 0.2.20, Qwen4 cần ≥ 0.2.26).

### Cập nhật bộ script

Chép bộ script mới sang ([mục 3.1](#31-chép-sang-từ-máy-windows-có-dự-án-chatbot)), rồi `sudo python3 install.py` và `sudo python3 restart.py`. Cấu hình, key, mô hình trong `/opt/ai` được giữ nguyên.

### Gỡ cài đặt

```bash
# Dừng và gỡ các dịch vụ khỏi Ubuntu. Sau lệnh này chatbot không gọi được Qwen4
$ sudo python3 uninstall.py
```

Chỉ gỡ các unit systemd. Giữ lại mô hình, cấu hình, key và Strata. Muốn xoá hết (**không lấy lại được**, phải tải lại ~22,6 GB):

```bash
# Xoá mô hình, dữ liệu, chương trình Strata, cấu hình và key. Không hỏi lại, không có thùng rác
$ sudo rm -rf /opt/ai/models /opt/ai/.local/share/strata /opt/ai/.local/bin/strata /opt/ai/config/strata.*
```

Nếu phương án B (llama.cpp) hay bộ giám sát cũng dùng `/opt/ai`, đừng xoá cả thư mục `/opt/ai` hay user `aisvc`.

---

## 17. Xử lý lỗi

### Khi cài

| Thông báo | Nguyên nhân | Cách xử lý |
| --- | --- | --- |
| `python3: can't open file '.../install.py'` | Đứng sai thư mục | `cd ~/chatbot-strata` rồi chạy lại |
| `[LỖI] Chạy bằng sudo: ...` | Thiếu `sudo` | Thêm `sudo` ở đầu lệnh |
| `ModuleNotFoundError: No module named 'config'` | Chép thiếu tệp, hoặc chạy bằng đường dẫn khác thư mục chứa script | Chép lại cả thư mục `linux_strata`; chạy đúng `sudo python3 <tên>.py` trong thư mục đó |
| `SyntaxError` ở `from __future__` / `extra_groups` lỗi | Python quá cũ (< 3.9) | Ubuntu 22.04 trở lên có sẵn Python 3.10+ |
| `apt-get update` lỗi kèm `E: The repository '...' does not have a Release file` | Một kho apt bên thứ ba hỏng (vd. `antigravity` báo 404) | Script chỉ cảnh báo, in tên tệp nguồn và lệnh tắt kho; cài vẫn tiếp tục |
| `Không tìm thấy nvidia-smi` | Chưa cài driver NVIDIA | Cài driver ≥ 580, khởi động lại |
| `Đã dừng theo lựa chọn của bạn.` | Trả lời không (chỉ Enter) ở câu hỏi `[c/K]` | Chạy lại, gõ `c` |
| `Không tải được https://github.com/...` | Không ra được GitHub | Kiểm tra mạng, proxy, DNS |
| `Không thấy /opt/ai/.local/bin/strata sau khi cài` | Script cài Strata lỗi | Đọc log ở trên; chạy lại `install.py` |
| pip lỗi khi tải gói | Không ra được PyPI | Kiểm tra mạng; hoặc `CAI_EXPORTER = False` |

### Khi chạy

| Hiện tượng | Nguyên nhân thường gặp | Cách xử lý |
| --- | --- | --- |
| `strata.service` báo `failed`; log có `strata.conf chưa chọn mô hình` | Preset chưa đặt | Làm bước 2, kiểm tra `STRATA_PRESET` |
| `There is no saved preset called 'X'. Did you mean 'Balanced 64K'?` | `STRATA_PRESET` không khớp tên preset Strata đã lưu | `sudo sed -i 's/^STRATA_PRESET=.*/STRATA_PRESET="Balanced 64K"/' /opt/ai/config/strata.conf`, rồi `start.py` |
| `Hết thời gian chờ /health` | Nạp mô hình lâu hoặc lỗi engine | `journalctl -u strata.service -n 200`; chạy tay để thấy lỗi trực tiếp: `sudo -u aisvc -H env AI_ROOT=/opt/ai python3 /opt/ai/bin/start_strata.py` |
| `/usr/bin/python3: can't open file '/opt/ai/bin/start_strata.py'` | Unit mới nhưng chưa chép script | Chạy lại `install.py` |
| Lỗi thiếu VRAM / out of memory | VRAM bị desktop chiếm, context quá lớn | Giảm `STRATA_CONTEXT`; `STRATA_VISION="off"`; `STRATA_EXTRA_SET="vram-reserve-mib=1536"`; [mục 14](#14-vram-và-màn-hình) |
| Lỗi memlock / không khoá được bộ nhớ | Thiếu giới hạn memlock | `prepare_ubuntu.py` (bước 5); unit đã đặt `LimitMEMLOCK=infinity` |
| `CẢNH BÁO: cổng 8068 đã có chương trình khác nghe` | Chương trình khác giữ cổng | `sudo ss -ltnp \| grep :8068`. Nếu là phiên Strata cũ: `sudo -u aisvc -H /opt/ai/.local/bin/strata launch --stop` |
| `cổng dưới 1024 chỉ root mở được` | Chọn cổng < 1024 | Dùng cổng ≥ 1024, vd. 8068 |
| `health.py` / Monitor báo `The telemetry credential was rejected` | Strata **chưa chạy** ở cổng trong `strata.conf`, và kết nối Strata đã lưu trỏ tới cổng khác (vd. 8080 của traefik). Không phải lỗi key | `start.py` rồi `health.py`. Trong Monitor nhấn `r`, sửa địa chỉ thành `http://127.0.0.1:8068` và dán key |
| `/v1/models` báo 401 | Sai API key | `key_show.py`; sửa `.env` của chatbot cho khớp |
| Tốc độ thấp, CPU cao | Nhiều expert nằm ngoài expert cache | Giảm context, tắt vision, `tune.py`, giảm VRAM bị desktop chiếm |
| Tool call bị bỏ qua | temperature 1,0 | Dùng 0,7 (mặc định) |
| Strata tự khởi động lại liên tục | Watchdog thấy `/health` lỗi | `journalctl -t strata-watchdog`; tìm lỗi gốc trong log `strata.service` |

### Phía chatbot

| Hiện tượng | Nguyên nhân | Cách xử lý |
| --- | --- | --- |
| `chatbot check`: `[LỖI] Qwen4 (Strata)` kết nối bị từ chối / timeout | Strata tắt, hoặc chỉ nghe 127.0.0.1, hoặc UFW chặn | Trên Linux: `health.py`, `lan_status.py`; chưa bật thì `lan_on.py` |
| `chatbot check`: 401 | `API_KEY` trong `.env` khác key Strata | `key_show.py`, sửa `.env`, chạy lại `chatbot api` |
| Câu trả lời rất chậm lúc đông người | Strata trả lời một request mỗi lúc, câu hỏi xếp hàng | Bình thường. Mở Monitor thấy trạng thái **Queued** là đang xếp hàng ([STRATA_MONITOR.md](STRATA_MONITOR.md)) |
| Chatbot lỗi giữa chừng một câu trả lời | Ai đó vừa chạy `restart.py` / `key_new.py` / `lan_*.py`, hoặc watchdog khởi động lại Strata | Hỏi lại sau 1–3 phút; xem `journalctl -u strata.service` |
| Câu trả lời có phần "suy nghĩ" dài, chậm | `LLM_REASONING_EFFORT` khác `off` | Đặt `LLM_REASONING_EFFORT=off` trong `.env` |

### Thu thập thông tin khi cần hỗ trợ

```bash
# Vào thư mục bộ script: các script tìm config.py và các tệp đi kèm ở đây
$ cd ~/chatbot-strata
# { a; b; } = chạy lần lượt rồi gộp đầu ra; > tệp = ghi vào tệp; 2>&1 = ghi cả thông báo lỗi.
# Gồm: trạng thái Strata, kiểm tra API, GPU, RAM (free -h), ổ đĩa (df -h)
$ { sudo python3 status.py; sudo python3 health.py; nvidia-smi; free -h; df -h /opt; } > ~/strata-chan-doan.txt 2>&1
```

Tệp này không chứa API key, nhưng vẫn nên đọc lại trước khi gửi.

---

## 18. Bản đồ tệp

`deploy\linux_strata\` (trên Linux: `~/chatbot-strata/`):

| Tệp | Chạy bởi | Việc |
| --- | --- | --- |
| `config.py` | (không chạy) | **Tệp duy nhất cần sửa** của bộ script. BƯỚC 1–7 |
| `common.py` | (thư viện) | In thông báo, hỏi `[c/K]`, chạy lệnh dưới `aisvc`, cài unit, start/stop/restart, kiểm tra sức khoẻ |
| `lan_tools.py`, `key_tools.py` | (thư viện) | Phần chung của `lan_*.py`, `key_new.py`/`key_set.py` |
| `prepare_ubuntu.py` | bạn, một lần | Bước 0: gói, driver, (Docker), user, memlock, (UFW) |
| `install.py` | bạn | Bước 1: Strata, key, script, unit, exporter. Chạy lại được |
| `choose_model.py` | bạn, một lần | Bước 2: chọn/tải mô hình (tương tác) |
| `tune.py` | bạn | Dò cấu hình (~2 giờ) |
| `start.py`, `stop.py`, `restart.py` | bạn | Chạy / dừng / khởi động lại |
| `health.py`, `status.py`, `monitor.py` | bạn | Kiểm tra, trạng thái + log, màn hình Monitor |
| `key_show.py`, `key_new.py`, `key_set.py` | bạn | API key |
| `lan_on.py`, `lan_off.py`, `lan_status.py` | bạn | Mở / tắt / xem truy cập từ LAN |
| `chatbot_env.py` | bạn | In 3 dòng `.env` cho chatbot |
| `bench.py` | bạn | Benchmark |
| `uninstall.py` | bạn | Gỡ unit systemd |
| `config/strata.conf` | `install.py` (lần đầu) | Bản mẫu cấu hình Strata → `/opt/ai/config/strata.conf` |
| `config/run-defaults.json` | `install.py` (lần đầu) | Sampling mặc định → `/opt/ai/.config/strata/` |
| `systemd/*.service`, `*.timer` | `install.py` | Unit systemd → `/etc/systemd/system/` (thay `__AI_ROOT__`, `__SVC_USER__`) |
| `bin/strata_lib.py` | (thư viện) | Đọc `strata.conf` / `strata.env`, gọi HTTP có key (dùng chung cho cả bộ) |
| `bin/start_strata.py` | `strata.service` (ExecStart) | Dựng lệnh `strata launch` từ `strata.conf`, chờ `/health` |
| `bin/stop_strata.py` | `strata.service` (ExecStop) | `strata launch --stop` |
| `bin/strata_watchdog.py` | `strata-watchdog.timer` (mỗi phút) | Khởi động lại khi `/health` lỗi 3 lần |
| `bin/run_exporter.py` | `strata-exporter.service` | Đọc cổng rồi chạy exporter bằng venv |
| `bin/llm_placement_exporter.py`, `bin/bench_api.py`, `bin/exporter-requirements.txt` | exporter / `bench.py` | Chép nguyên văn từ bộ Qwen4 |

Kiểm thử tự động phần đọc cấu hình và dựng lệnh (chạy được trên Windows): `pytest tests\test_linux_strata.py`. Phần gọi `systemctl`, `useradd` chỉ thử được trên máy Ubuntu thật.

---

## 19. Tóm tắt lệnh

```bash
# Mọi lệnh dưới đây gõ trong thư mục này
cd ~/chatbot-strata

# Máy đang chạy bộ .sh cũ -> chuyển sang Python
sudo python3 install.py && sudo python3 restart.py && sudo python3 health.py

# Cài mới
sudo python3 prepare_ubuntu.py       # tuỳ chọn, nên làm
sudo python3 install.py              # Strata, key, dịch vụ
sudo python3 choose_model.py         # chọn Qwen4 Balanced; kiểm tra STRATA_PRESET
sudo python3 lan_on.py               # cho chatbot gọi qua mạng
sudo python3 start.py                # chạy + watchdog, tự chạy khi bật máy
sudo python3 health.py               # kiểm tra
sudo python3 chatbot_env.py          # 3 dòng cho .env của chatbot

# Hằng ngày
sudo python3 status.py               # trạng thái + log
sudo python3 stop.py                 # dừng (TAT_TU_CHAY_KHI_DUNG trong config.py)
sudo python3 restart.py              # khởi động lại
sudo python3 key_show.py             # key_new.py / key_set.py để đổi
sudo python3 lan_status.py           # lan_on.py / lan_off.py
sudo python3 monitor.py              # Monitor

# Tối ưu
sudo python3 bench.py
# Dò cấu hình nhanh nhất: tới 2 giờ, Strata dừng trong lúc dò; xong phải chạy start.py
sudo python3 tune.py

# Gỡ
sudo python3 uninstall.py

# API key vào biến môi trường
export STRATA_API_KEY="$(sudo python3 key_show.py)"
```
