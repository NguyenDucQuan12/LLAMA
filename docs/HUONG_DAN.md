# Hướng dẫn chi tiết – Chatbot hỏi đáp tài liệu nội bộ

Tài liệu này hướng dẫn **từ đầu đến cuối**: cài đặt trên máy mới, chạy hằng ngày, tích hợp vào chương trình khác và app desktop, triển khai sang máy chủ, tinh chỉnh chất lượng, xử lý lỗi, và đọc mã nguồn.

Mọi lệnh gõ trong **PowerShell**, mở tại thư mục dự án:

```powershell
# Vào thư mục dự án (thay bằng thư mục trên máy bạn). Đường dẫn có dấu cách nên phải đặt trong ""
cd "D:\8. Project\AI_chatbot"
.\.venv\Scripts\Activate.ps1        # kích hoạt môi trường ảo (khi đã cài ở mục 2)
```

---

## Quy ước tên máy và địa chỉ

Tài liệu gọi máy theo **việc máy đó đang làm**, không gọi theo số IP. Lý do: một máy có thể làm nhiều việc, và một việc có thể chuyển sang máy khác. Khi chuyển, cách làm vẫn y nguyên, chỉ địa chỉ thay đổi.

| Tên trong tài liệu | Máy này đang làm gì | Địa chỉ ví dụ |
| --- | --- | --- |
| **Máy chạy chatbot** | Cài chương trình chatbot. Khi cần phân biệt thì gọi rõ hai việc dưới đây; nên để một máy làm cả hai | `172.16.34.250` |
| – **Máy hỏi đáp** | Chạy `chatbot api` hoặc `chatbot ui`: nhận câu hỏi, tìm tài liệu, trả lời | `172.16.34.250` |
| – **Máy nạp** | Chạy `chatbot ingest`: đọc tệp trong `Documents`, OCR, chia đoạn | `172.16.34.250` |
| **Máy chạy rerank** | Server chấm lại các đoạn tìm được, cổng 8002 | `172.16.34.250` |
| **Máy chạy embedding** | Server biến chữ thành vector, cổng 8001 | `172.16.34.102` |
| **Máy chạy Qdrant** | Kho lưu vector và nội dung các đoạn, cổng 6333 | `172.16.34.102` |
| **Máy chạy Qwen4** | Model viết câu trả lời (chạy bằng Strata), cổng 8068 | `172.16.34.102` |
| **Máy phát triển** | Laptop dùng để viết code và thử nghiệm | `127.0.0.1` (gọi ngay trên máy đó) |
| **SQL Server của app desktop** | Chứa tài khoản và phiên đăng nhập của app desktop | `172.16.33.123` |

Nhiều dòng có cùng địa chỉ nghĩa là **một máy đang làm nhiều việc**. Trong ví dụ này, một máy Linux chạy embedding, Qdrant và Qwen4; một máy Windows vừa hỏi đáp, vừa nạp, vừa rerank.

> **Các địa chỉ `172.16.34.102`, `172.16.34.250`, `172.16.33.123` chỉ là ví dụ.** Khi làm theo, thay bằng IP thật của máy đang làm việc đó. Xem IP của một máy: Windows gõ `ipconfig` (dòng `IPv4 Address`), Linux gõ `hostname -I`.
>
> Thư mục dự án `D:\8. Project\AI_chatbot` và tài khoản Linux `quan` cũng là ví dụ: thay bằng thư mục, tài khoản trên máy của bạn.

Chỗ ghi `<IP máy ...>` là chỗ phải tự điền: bỏ cả hai dấu `<` `>`, ví dụ `http://<IP máy chạy Qwen4>:8068` thành `http://172.16.34.102:8068`.

---

## Mục lục

1. [Tổng quan](#1-tổng-quan)
2. [Cài đặt từ đầu](#2-cài-đặt-từ-đầu)
3. [Sử dụng hằng ngày](#3-sử-dụng-hằng-ngày)
4. [API cho chương trình khác](#4-api-cho-chương-trình-khác)
5. [App desktop](#5-app-desktop)
6. [Triển khai và vận hành](#6-triển-khai-và-vận-hành)
7. [Tinh chỉnh chất lượng](#7-tinh-chỉnh-chất-lượng)
8. [Bộ nhớ hội thoại](#8-bộ-nhớ-hội-thoại)
9. [Lưu hội thoại](#9-lưu-hội-thoại)
10. [Tra cứu SQL Server](#10-tra-cứu-sql-server)
11. [Bảo mật](#11-bảo-mật)
12. [Xử lý lỗi](#12-xử-lý-lỗi)
13. [Mã nguồn](#13-mã-nguồn)
14. [Lộ trình tiếp theo](#14-lộ-trình-tiếp-theo)

---

## 1. Tổng quan

### 1.1. Chatbot làm gì

- Trả lời câu hỏi dựa trên tài liệu trong thư mục `Documents/` (Word, PDF scan, Excel) **và** dữ liệu trong SQL Server: chatbot tự viết câu SELECT chỉ-đọc, được JOIN nhiều bảng, tối đa 5 câu cho mỗi câu hỏi.
- Mỗi ý trong câu trả lời có ghi nguồn `[1]`, `[2]`: tên tệp và trang/sheet, hoặc "Dữ liệu từ CSDL …". Câu SQL chỉ hiện ở chế độ dev.
- Nhớ các lượt hỏi trước để hiểu câu hỏi nối tiếp ("anh ấy", "máy đó").
- Lưu hội thoại trong SQL Server để hôm sau hỏi tiếp: giữ 10 lượt gần nhất nguyên văn, tóm tắt phần cũ hơn, sau 30 ngày thì vô hiệu hoá (không xoá).
- Có giao diện web, dòng lệnh, REST API, kết nối Open WebUI, và trang "Trò chuyện" trong app desktop.
- Mọi thứ chạy trong mạng nội bộ, không gửi dữ liệu ra ngoài.

### 1.2. Các thành phần và máy chạy

| Thành phần | Chạy ở đâu | Vai trò |
| --- | --- | --- |
| Qwen4-35B-A3B qua **Strata** | **Máy chạy Qwen4** (Ubuntu, cổng 8068; cài/vận hành: [HUONG_DAN_STRATA_LINUX.md](HUONG_DAN_STRATA_LINUX.md)) | Viết câu trả lời, viết lại câu hỏi, tự gọi công cụ |
| **Qwen3-Embedding** (llama-server, cổng 8001) | **Máy chạy embedding** – máy nào cũng được: chính máy chatbot, máy Windows khác, hoặc máy Linux (Docker, CPU hoặc GPU) | Biến văn bản thành vector để tìm theo nghĩa |
| **Qwen3-Reranker** (llama-server, cổng 8002) | **Máy chạy rerank** – máy nào cũng được, **độc lập** với embedding | Chấm lại mức liên quan, giữ đoạn tốt nhất |
| **Qdrant** | Trong chatbot (tệp ở `data/qdrant`), hoặc Qdrant server trên **máy chạy Qdrant** | Lưu vector và tìm kiếm |
| **SQL Server** `.\SQLEXPRESS` | Máy chạy chatbot | CSDL nghiệp vụ (đọc bằng login `chatbot_reader`) + CSDL `Chatbot` lưu hội thoại (login `chatbot_app`) |
| SQL Server của app desktop | Máy chủ SQL của công ty (ví dụ `172.16.33.123`), CSDL `LabelInspection` | Bảng `AuthSessions` để biết người dùng app là ai |
| **chatbot** (mã nguồn này) | Máy chạy chatbot | Nạp tài liệu, tìm kiếm, agent SQL, bộ nhớ, giao diện web, API |

#### Địa chỉ dịch vụ: "cùng máy" hay "máy khác"

Mọi thành phần chatbot gọi tới (Qwen4, embedding, rerank, Qdrant, SQL Server) đều là một **server có địa chỉ riêng**. Mỗi server được cấu hình **độc lập**, theo ba câu hỏi:

| # | Câu hỏi | Quyết định | Sửa ở đâu |
| --- | --- | --- | --- |
| 1 | Server chạy ở **máy nào**? | **Địa chỉ chatbot gọi**. Cùng máy với chatbot thì `http://127.0.0.1:<cổng>`; máy khác thì `http://<IP máy đó>:<cổng>` | `.env` của **máy chạy chatbot**: `EMBED_URL`, `RERANK_URL`, `LLM_BASE_URL`, `QDRANT_URL` |
| 2 | **Ai** được gọi server? | **Địa chỉ server nghe**. Chỉ chương trình trên chính máy đó thì `127.0.0.1` (máy khác bị từ chối, an toàn nhất); có máy khác gọi tới thì `0.0.0.0` (mọi card mạng) và mở tường lửa | Trên **máy chạy server**. Embedding/rerank: `CHO_MAY_KHAC_GOI` trong `scripts\model_servers\config.py` |
| 3 | Model **cỡ nào**? | Độ chính xác và VRAM. Chọn theo GPU của máy chạy server | Máy chạy server (`SIZE`) **và** tên model trong `.env` (`EMBED_MODEL`, `RERANK_MODEL`) phải ghi giống nhau |

Ba câu trả lời không ràng buộc nhau:

- **Máy mạnh hay yếu không quyết định địa chỉ.** Một máy mạnh tự chạy cả chatbot lẫn hai server thì vẫn gọi qua `127.0.0.1`, chỉ chọn `SIZE` lớn hơn.
- **Hai server tách rời được.** Embedding ở máy A, rerank ở máy B là bình thường. Chuyển một server sang máy khác thì **chỉ sửa địa chỉ của đúng server đó**.
- **Một server có thể phục vụ cả máy nó lẫn máy khác.** Ví dụ máy chạy rerank nghe `0.0.0.0`: chatbot trên chính máy đó gọi `127.0.0.1:8002`, chatbot ở máy khác gọi `<IP máy chạy rerank>:8002` (ví dụ `172.16.34.250:8002`).

Cách bố trí đang dùng (địa chỉ trong ngoặc chỉ là ví dụ):

```
 MÁY HỎI ĐÁP + MÁY NẠP + MÁY CHẠY RERANK          MÁY CHẠY QWEN4 + EMBEDDING + QDRANT
 (Windows, ví dụ 172.16.34.250)                   (Linux, ví dụ 172.16.34.102)
 ┌──────────────────────────────────┐            ┌─────────────────────────────────┐
 │ chatbot api / chatbot ingest     │            │                                 │
 │  LLM_BASE_URL ───────────────────┼── :8068 ──►│ Qwen4 (Strata)                  │
 │  EMBED_URL    ───────────────────┼── :8001 ──►│ embedding 4B (Docker)           │
 │  QDRANT_URL   ───────────────────┼── :6333 ──►│ Qdrant server (Docker)          │
 │  RERANK_URL ─► 127.0.0.1:8002    │            │ (các server đều nghe 0.0.0.0)   │
 │ rerank 4B (cùng máy, GPU)        │            └─────────────────────────────────┘
 └──────────────────────────────────┘
 MÁY PHÁT TRIỂN (laptop): chatbot thử nghiệm + rerank 0.6B tại chỗ (127.0.0.1:8002);
 Qwen4, embedding, Qdrant cũng gọi sang máy Linux như trên.
```

Vì sao chia như vậy:

- **Qwen4 cần GPU lớn nhất** (24 GB) nên nằm ở máy Linux và chiếm gần hết card của máy đó.
- **Rerank cần GPU nhỏ hơn** (bản 4B khoảng 5 GB) nên dùng luôn card của máy hỏi đáp, đỡ một lượt gọi qua mạng.
- **Qdrant cần RAM và phải luôn bật** vì cả nạp lẫn hỏi đáp đều dùng, nên đặt ở máy Linux.
- **Embedding chạy cùng máy Linux**: bằng CPU khi Qwen4 đang bật (GPU không còn chỗ), bằng GPU được khi Qwen4 tạm tắt ([HUONG_DAN_EMBEDDING_LINUX.md, mục 1.1](HUONG_DAN_EMBEDDING_LINUX.md#11-vì-sao-làm-như-vậy)).

### 1.3. Luồng xử lý

```
NẠP TÀI LIỆU (chatbot ingest – chạy khi có tài liệu mới)
  Documents/ ─► Docling (PDF, DOCX + OCR) / openpyxl (Excel) ─► chia đoạn ─► Embedding ─► Qdrant

HỎI ĐÁP (mỗi câu hỏi)
  Câu hỏi + [tóm tắt các lượt cũ + 10 lượt gần nhất, lấy từ CSDL Chatbot]
     ─► Qwen4 viết lại thành câu đầy đủ ("anh ấy" → "Nguyễn Đức Quân")
     ─► Embedding + BM25 ─► Qdrant (40 đoạn, gộp RRF) ─► Reranker (giữ ≤ 6) ─► NGUỒN [1..6]
     ─► Qwen4 đọc NGUỒN; nếu cần thì tự gọi công cụ:
           run_sql(CSDL, SELECT ... JOIN ...)  → kết quả thành nguồn [7]   (tối đa 5 câu)
           search_documents(từ khoá khác)      → đoạn mới thành nguồn [8...]
     ─► Trả lời + nguồn ─► lưu lượt hỏi–đáp vào CSDL Chatbot, ghi trace (data/traces.sqlite)
     ─► (chạy nền) lượt nào rơi khỏi cửa sổ 10 lượt thì gộp vào bản tóm tắt
```

### 1.4. Cấu trúc thư mục

```
AI_chatbot/
├─ README.md                giới thiệu ngắn + bắt đầu nhanh
├─ docs/HUONG_DAN.md        tài liệu này
├─ docs/HUONG_DAN_EMBEDDING_LINUX.md   vector hoá bằng máy Linux + Qdrant Docker (mục 6.7)
├─ .env                     cấu hình THẬT (khoá API, mật khẩu) – KHÔNG đưa lên git
├─ .env.example             mẫu cấu hình, giải thích từng dòng
├─ requirements.txt         thư viện cần cài (chú thích từng dòng); dòng cuối "-e ." cài lệnh chatbot
├─ pyproject.toml           khai báo dự án: mã ở src\, lệnh "chatbot"
├─ config/db_descriptions.yaml   mô tả nghĩa bảng/cột SQL cho model (viết tay)
├─ prompts/                 lời dặn cho Qwen4 (sửa được, không cần sửa code)
│  ├─ system_vi.txt         quy tắc trả lời
│  ├─ tools_vi.txt          cách dùng công cụ + ngày hôm nay
│  ├─ sql_vi.txt            cách viết SQL + chỗ chèn mô tả CSDL
│  ├─ rewrite_vi.txt        viết lại câu hỏi nối tiếp
│  └─ summary_vi.txt        tóm tắt các lượt hội thoại cũ
├─ eval/                    questions.yaml (bộ câu hỏi), conversations.yaml (hội thoại nhiều lượt)
├─ scripts/
│  ├─ model_servers/        server embedding + rerank (llama-server)
│  │  ├─ config.py          ← TỆP DUY NHẤT CẦN SỬA: MAY_NAY, server nào chạy, cỡ, cổng, ai được gọi
│  │  ├─ setup.py           tải llama-server.exe + model (một lần mỗi máy)
│  │  ├─ start.py           chạy nền server embedding và/hoặc rerank (mỗi lần bật máy)
│  │  ├─ stop.py            tắt các server đang chạy
│  │  └─ common.py          phần dùng chung (không cần sửa)
│  ├─ sql/                  chạy bằng SSMS theo số thứ tự
│  │  ├─ 01_readonly_user.sql    login chỉ-đọc chatbot_reader cho CSDL nghiệp vụ
│  │  ├─ 02_chat_db.sql          CSDL Chatbot lưu hội thoại + login chatbot_app
│  │  └─ 03_app_auth_login.sql   (app desktop) login chatbot_auth chỉ EXECUTE procedure tra token
│  ├─ demo/                 CSDL mẫu + dữ liệu giả để thử hỏi SQL (máy thử nghiệm)
│  │  ├─ create_demo_databases.sql  tạo 2 CSDL mẫu (bảng rỗng)
│  │  ├─ seed_demo_data.py  thêm dữ liệu demo
│  │  └─ remove_demo_data.sql  xoá dữ liệu demo
│  └─ examples/
│     └─ call_api.py        ví dụ đầy đủ gọi REST API bằng Python (mục 4.6)
├─ deploy/linux_embedding/  chép sang máy chạy embedding + Qdrant (Linux, Docker; CPU hoặc GPU) (mục 6.7)
│  ├─ docker-compose.yml    hai container chatbot-embed (cổng 8001), chatbot-qdrant (cổng 6333)
│  ├─ .env.example          khoá, tệp model, số luồng CPU
│  └─ bench_embed.py        đo tốc độ embedding, ước tính thời gian nạp
├─ deploy/linux_strata/    chép sang máy chạy Qwen4 (Ubuntu): Strata + systemd, script Python (mục 6.11)
│  ├─ config.py            ← tệp cần sửa của bộ script (cài ở đâu, LAN, benchmark...)
│  ├─ install.py, start.py, stop.py, health.py, lan_on.py, key_show.py, chatbot_env.py ...
│  ├─ bin/                 script chạy dưới systemd (chép sang /opt/ai/bin)
│  ├─ systemd/             unit strata.service, watchdog, exporter
│  └─ config/              bản mẫu strata.conf, run-defaults.json
├─ src/chatbot/             mã nguồn (giải thích ở mục 13)
├─ tests/                   kiểm thử tự động: .\.venv\Scripts\pytest -q
├─ Documents/               tài liệu gốc – KHÔNG đưa lên git
├─ data/                    sinh ra khi chạy: qdrant/, converted/, chunks/, debug/, eval/, *.sqlite
├─ logs/                    nhật ký, mỗi ngày một thư mục: logs/2026-12-18/ingest.log, api.log... (mục 6.9)
├─ models/                  model GGUF (tải bằng setup.py)
└─ tools/llama.cpp/         llama-server.exe (tải bằng setup.py)
```

---

## 2. Cài đặt từ đầu

Làm **đúng thứ tự** các bước dưới đây trên **máy chạy chatbot**. Riêng Bước 4 làm trên **máy chạy server embedding/rerank** (có thể là chính máy chatbot, hoặc một máy Windows khác – đăng nhập vào máy đó bằng Remote Desktop).

### Bước 1 – Chuẩn bị

- Windows 10/11, **Python 3.13** (kiểm tra: `py -0p` có dòng `-V:3.13`). Không dùng 3.14: torch/Docling chưa chắc có bản cho 3.14.
- **ODBC Driver 18 for SQL Server** và **SQL Server** (Express là đủ) + **SSMS** để chạy script SQL.
- Mở trình duyệt vào `http://<IP máy chạy Qwen4>:8068/health` (ví dụ `http://172.16.34.102:8068/health`) thấy `"status": "ok"` là Strata đang chạy. Chưa có Strata: cài theo [HUONG_DAN_STRATA_LINUX.md](HUONG_DAN_STRATA_LINUX.md), cuối cùng `sudo python3 chatbot_env.py` in sẵn `LLM_BASE_URL`, `LLM_MODEL`, `API_KEY` cho `.env`.
- Ổ đĩa trống ~10 GB (thư viện ~5 GB, model bản 0.6B ~1,2 GB, dữ liệu). Máy chạy server cỡ 4B (GPU từ ~8 GB VRAM) cần thêm ~13 GB lúc tải. Cỡ model chọn theo GPU của máy chạy server, không liên quan máy đó ở đâu.
- Chép thư mục dự án sang máy muốn chạy. Không cần chép `.venv`, `data`, `logs`, `models`, `tools` (tạo/tải lại được).

### Bước 2 – Môi trường ảo và thư viện

Môi trường ảo (`.venv`) là một bản Python riêng cho dự án; cài thư viện vào đây không ảnh hưởng Python chung của máy.

```powershell
py -3.13 -m venv .venv --prompt chatbot             # 1. tạo môi trường ảo
.\.venv\Scripts\python -m pip install --upgrade pip # 2. cập nhật pip
.\.venv\Scripts\pip install -r requirements.txt     # 3. cài thư viện (10–30 phút lần đầu)
```

- Bước 3 đọc `requirements.txt` (mỗi dòng có chú thích thư viện dùng làm gì). Dòng cuối `-e .` cài chính dự án và tạo lệnh `chatbot`. Nhờ `-e`, sửa code trong `src\` có hiệu lực ngay, không cần cài lại.
- Chỉ chạy lại bước 3 khi: máy mới, tạo lại `.venv`, hoặc `requirements.txt` thay đổi.

Kích hoạt môi trường ảo (mỗi lần mở PowerShell mới) để gõ được `chatbot`:

```powershell
# Chuyển cửa sổ này sang dùng Python riêng của dự án (.venv). Chỉ có tác dụng trong cửa sổ đang mở
.\.venv\Scripts\Activate.ps1
# Báo "running scripts is disabled": chạy MỘT lần lệnh sau rồi thử lại
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

Đã kích hoạt thì đầu dòng lệnh có chữ `(chatbot)`. Không kích hoạt thì gõ đầy đủ `.\.venv\Scripts\chatbot`.

### Bước 3 – Tệp cấu hình `.env`

```powershell
# Tạo .env từ tệp mẫu. Chương trình chỉ đọc .env; tệp mẫu giữ lại để tra cứu
copy .env.example .env
# Mở để điền giá trị của máy này
notepad .env
```

Mỗi dòng trong `.env.example` có giải thích. Các nhóm xếp theo thứ tự cài đặt; bước này chỉ cần điền:

| Biến | Điền gì |
| --- | --- |
| `API_KEY` | Khoá API của Strata |
| `EMBED_API_KEY` | Một chuỗi ngẫu nhiên tự đặt (khoá của hai server embedding/rerank). Mọi máy dùng cùng một chuỗi |
| `EMBED_URL`, `EMBED_MODEL` | Địa chỉ + tên model của server embedding: `127.0.0.1` nếu chạy cùng máy chatbot, IP nếu máy khác (Bước 4.4) |
| `RERANK_URL`, `RERANK_MODEL` | Tương tự cho server rerank, chọn **riêng** với embedding |

Các nhóm SQL (6, 7) và API (10) điền ở các bước sau. Sửa `.env` xong phải khởi động lại chatbot mới có hiệu lực.

### Bước 4 – Server embedding và rerank

Hai model của Qwen dùng để tìm tài liệu:

| Server | Việc | Dùng khi | Ai gọi |
| --- | --- | --- | --- |
| **Embedding** (cổng 8001) | Biến văn bản thành vector để tìm theo nghĩa | **Nạp** tài liệu (từng đoạn) **và** lúc **hỏi** (câu hỏi) | `chatbot ingest`, `chatbot ui` / `api` |
| **Rerank** (cổng 8002) | Chấm lại ~40 đoạn tìm được, giữ `RERANK_TOP_N` đoạn tốt nhất | **Chỉ lúc hỏi** | `chatbot ui` / `api`. `chatbot ingest` **không** dùng rerank |

Cả hai chạy bằng `llama-server` (llama.cpp), có API kiểu OpenAI. Đọc trước mục 1.2, phần "Địa chỉ dịch vụ": **mỗi server trả lời riêng ba câu hỏi** máy nào, ai được gọi, cỡ nào.

#### 4.1. Chọn cách bố trí

| Cách bố trí | Máy chạy server: `scripts\model_servers\config.py` | Máy chạy chatbot: `.env` |
| --- | --- | --- |
| **A. Một máy làm hết** (chatbot + 2 server, máy mạnh hay yếu đều vậy) | EMBED `CHAY: True`, RERANK `CHAY: True`; `CHO_MAY_KHAC_GOI: False`; `SIZE` theo GPU | `EMBED_URL=http://127.0.0.1:8001/v1`, `RERANK_URL=http://127.0.0.1:8002/v1` |
| **B. Hai server ở máy khác** (chatbot ở máy yếu, server ở máy mạnh) | Máy server: cả hai `CHAY: True`, `CHO_MAY_KHAC_GOI: True`, mở tường lửa. Máy chatbot: **không** chạy `start.py` | `EMBED_URL=http://<IP máy server>:8001/v1`, `RERANK_URL=http://<IP máy server>:8002/v1` |
| **C. Trộn** (**đang dùng**: embedding ở máy Linux, rerank cùng máy chatbot) | Máy chatbot: EMBED `CHAY: False`, RERANK `CHAY: True`, `CHO_MAY_KHAC_GOI: False` | `EMBED_URL=http://<IP máy chạy embedding>:8001/v1`, `RERANK_URL=http://127.0.0.1:8002/v1` |
| **D. Máy server cũng chạy chatbot, đồng thời phục vụ máy khác** | `CHO_MAY_KHAC_GOI: True` | Trên chính máy đó: `127.0.0.1`. Trên máy khác: IP máy đó |

Tên model trong `.env` luôn ghi đúng cỡ đang chạy: `EMBED_MODEL=Qwen3-Embedding-<SIZE>`, `RERANK_MODEL=Qwen3-Reranker-<SIZE>`. `start.py` in sẵn các dòng `.env` đúng cho cấu hình của máy (bước 4.3).

#### 4.2. Cấu hình máy chạy server: `scripts\model_servers\config.py`

Mỗi khối trong `CAU_HINH_MAY` là **một máy thật**. Chép dự án sang máy khác thì chỉ đổi `MAY_NAY`. Tệp có sẵn hai khối:

| Tên khối | Dành cho |
| --- | --- |
| `"laptop"` | Máy phát triển (GPU 4 GB): chỉ chạy rerank 0.6B cho chính nó |
| `"may_250"` | Máy hỏi đáp kiêm máy chạy rerank (GPU 12 GB): chạy rerank 4B |

Tên khối chỉ là **nhãn để chọn**, không phải địa chỉ: máy có IP khác vẫn dùng được khối `"may_250"`. Muốn đặt tên khác thì đổi ở cả tên khối lẫn `MAY_NAY`.

| Bước trong `config.py` | Biến | Giá trị |
| --- | --- | --- |
| BƯỚC 1 | `MAY_NAY` | Tên khối của máy đang chạy script: `"laptop"` hoặc `"may_250"`. Máy mới: chép một khối, đặt tên mới |
| BƯỚC 2 | `CHO_MAY_KHAC_GOI` | Câu hỏi 2: `False` = nghe `127.0.0.1` (chỉ chatbot cùng máy); `True` = nghe `0.0.0.0` (máy khác gọi được) |
| | `BACKEND` | Bản llama.cpp cần tải: `"cuda"` (NVIDIA), `"vulkan"` (AMD/Intel), `"cpu"` |
| | khối `"EMBED"`, khối `"RERANK"` | Mỗi server một khối riêng: `CHAY` (chạy trên máy này không), `SIZE` (`0.6B`/`4B`/`8B`), `PORT`, `DEVICE` (`gpu`/`cpu`), `GPU_LAYERS`, `CPU_THREADS`, `CONTEXT` |
| BƯỚC 3 | `API_KEY` | `""` = tự đọc `EMBED_API_KEY` trong `.env` (nên dùng). Máy không có `.env` thì điền đúng chuỗi đó |
| BƯỚC 4 | `CHO_SAN_SANG_GIAY` | Thời gian chờ server nạp model (mặc định 180 giây) |

Ví dụ khối của laptop (cách bố trí C):

```python
"laptop": {
    "CHO_MAY_KHAC_GOI": False,          # chỉ chatbot trên laptop gọi
    "BACKEND": "cuda",
    "EMBED":  {"CHAY": False, "SIZE": "0.6B", "PORT": 8001, "DEVICE": "gpu",   # embedding ở Linux
               "GPU_LAYERS": 99, "CPU_THREADS": 0, "CONTEXT": 4096},
    "RERANK": {"CHAY": True,  "SIZE": "0.6B", "PORT": 8002, "DEVICE": "gpu",   # rerank tại chỗ
               "GPU_LAYERS": 99, "CPU_THREADS": 0, "CONTEXT": 4096},
},
```

Ghi sai giá trị (ví dụ `"SIZE": "2B"`) thì script báo `[LỖI]` kèm các giá trị hợp lệ rồi dừng.

| Ba thứ phải KHỚP | Máy chạy server | `.env` máy chạy chatbot |
| --- | --- | --- |
| Cổng | `PORT` | số cổng trong `EMBED_URL` / `RERANK_URL` |
| Cỡ model | `SIZE` | `EMBED_MODEL` / `RERANK_MODEL` |
| Khoá | `API_KEY` (hoặc `EMBED_API_KEY` trong `.env` của máy server) | `EMBED_API_KEY` |

#### 4.3. Tải model và chạy server

Làm trên **mỗi máy có server `CHAY: True`**:

1. Một lần – tải llama.cpp + model của các server đang bật (0.6B ~2,5 GB; 4B ~13 GB vì phải tải bản gốc reranker để chuyển đổi):
   ```powershell
   # Tải và chuẩn bị model theo khối MAY_NAY trong scripts\model_servers\config.py
   .venv\Scripts\python scripts\model_servers\setup.py
   ```
   Script in cấu hình đang dùng rồi chạy 3 bước `=== 1/3`, `2/3`, `3/3`. Tệp nào có rồi hoặc server nào `CHAY: False` thì bỏ qua. Bước 3/3 tự tải mã nguồn llama.cpp và bản gốc reranker để chuyển sang GGUF, xong thì tự xoá hai thư mục tạm đó.
2. Mỗi lần bật máy – chạy server:
   ```powershell
   # Chạy các server có CHAY = True ở chế độ nền, chờ tới khi cổng trả lời được
   .venv\Scripts\python scripts\model_servers\start.py
   ```
   Đầu ra mở đầu bằng cấu hình và **các dòng `.env` tương ứng**, ví dụ trên laptop:
   ```
   Cấu hình: máy "laptop" (MAY_NAY trong scripts\model_servers\config.py)
      CHO_MAY_KHAC_GOI = False  -> chỉ chương trình trên chính máy này gọi được (127.0.0.1)
      BACKEND          = cuda
      embedding : KHÔNG chạy trên máy này
      rerank    : Qwen3-Reranker-0.6B  cổng 8002  (gpu, GPU_LAYERS 99, CONTEXT 4096)

      Dòng tương ứng trong .env của MÁY CHẠY CHATBOT:
        - chatbot chạy trên CHÍNH máy này:
            RERANK_URL=http://127.0.0.1:8002/v1   RERANK_MODEL=Qwen3-Reranker-0.6B
        - chatbot ở máy khác KHÔNG gọi được (CHO_MAY_KHAC_GOI = False).
   ```
   Máy có `CHO_MAY_KHAC_GOI: True` thì dòng cuối thay bằng các dòng `RERANK_URL=http://<IP của chính máy này>:8002/v1 ...` để chép vào `.env` của máy khác. Script tự điền IP, ví dụ `172.16.34.250`.
   Chờ đến khi thấy `Cổng 8002 (rerank) sẵn sàng.` cho mọi server đang bật, rồi có thể đóng cửa sổ (server chạy nền). Lần đầu sau khi bật máy mất ~1,5 phút (Windows khởi tạo CUDA), các lần sau vài giây. Chạy lại khi server đang chạy thì script báo `đang chạy -> bỏ qua`.
3. Khi cần tắt (luôn tắt cả hai, kể cả server đã chạy trước khi đổi `CHAY`):
   ```powershell
   # Tắt server để trả lại VRAM/RAM, hoặc để lần chạy sau đọc cấu hình mới
   .venv\Scripts\python scripts\model_servers\stop.py
   ```
4. Chỉ khi `CHO_MAY_KHAC_GOI: True`: mở tường lửa cho các cổng đang chạy (PowerShell **Run as administrator**, một lần; `start.py` in sẵn lệnh đúng cổng):
   ```powershell
   # Windows mặc định chặn máy khác kết nối vào. Lệnh này thêm một quy tắc tường lửa:
   #   -DisplayName               tên quy tắc, để sau này tìm và xoá
   #   -Direction Inbound         áp dụng cho kết nối từ ngoài VÀO máy này
   #   -Protocol TCP -LocalPort   chỉ mở đúng hai cổng của embedding (8001) và rerank (8002)
   #   -Action Allow              cho phép
   #   -Profile Domain,Private    chỉ khi đang ở mạng công ty / mạng riêng, không mở ở Wi-Fi công cộng
   New-NetFirewallRule -DisplayName "chatbot embed/rerank" -Direction Inbound -Protocol TCP -LocalPort 8001,8002 -Action Allow -Profile Domain,Private
   ```

Máy không chạy server nào (ví dụ máy chỉ nạp tài liệu, embedding ở Linux) thì **không cần** `setup.py`/`start.py`. `chatbot check` báo `Rerank` lỗi cũng không sao (rerank chỉ dùng lúc hỏi); muốn hết báo lỗi thì đặt `RERANK_ENABLED=false` trong `.env` của máy đó.

#### 4.4. Cấu hình máy chạy chatbot: `.env`

```ini
# Embedding: ghi địa chỉ máy đang chạy embedding (172.16.34.102 chỉ là ví dụ)
EMBED_URL=http://172.16.34.102:8001/v1
EMBED_MODEL=Qwen3-Embedding-4B
# Rerank: độc lập với embedding
RERANK_URL=http://127.0.0.1:8002/v1
RERANK_MODEL=Qwen3-Reranker-4B
EMBED_API_KEY=<chuỗi chung của các server>
```

Kiểm tra: `chatbot check`. Phần trong ngoặc ở hai dòng `Embedding : ... (máy 172.16.34.102)` và `Rerank : ... (cùng máy chatbot)` cho biết chatbot đang gọi sang máy nào; IP hiện ra phải đúng IP máy chạy embedding của bạn.

`.env` kiểu cũ (`EMBED_TARGET=local|remote` + nhóm `LOCAL_*` / `REMOTE_*`) vẫn chạy: biến kiểu mới nào để trống thì lấy từ nhóm cũ. `chatbot check` in thêm dòng `(kiểu cũ: ... trống -> lấy theo EMBED_TARGET=...)` để nhắc. Chuyển sang kiểu mới: chép giá trị của nhóm đang dùng sang 4 biến mới, rồi xoá `EMBED_TARGET`, `LOCAL_*`, `REMOTE_*`.

> **Đổi model embedding thì phải nạp lại tài liệu.** Vector của bản 0.6B (1024 chiều) và 4B (2560 chiều) không so sánh được. Mỗi model có collection riêng trong Qdrant (`docs__qwen3-embedding-0.6b`, `docs__qwen3-embedding-4b`), tên lấy từ `EMBED_MODEL`; đổi model thì chạy `chatbot ingest` một lần cho collection mới, collection cũ vẫn giữ nguyên. **Đổi máy chạy embedding mà cùng model thì không cần nạp lại** (chỉ sửa `EMBED_URL`). Đổi cỡ **rerank** không bao giờ cần nạp lại.

Số liệu tham khảo: hai server 0.6B với `CONTEXT = 4096` dùng ~2,8 GB / 4 GB VRAM của RTX 2050 (8192 thì 3,9 GB – quá sát). Reranker cho điểm 0–1 (đoạn liên quan ~0,99, không liên quan ~0,00002).

#### Chạy embedding/rerank bằng GPU hay CPU

Mỗi server chọn thiết bị riêng trong khối của nó (`config.py`, máy đang chọn):

```python
"EMBED":  {..., "DEVICE": "gpu", "GPU_LAYERS": 99, ...},   # 99 = cả model trên GPU, 0 = tiết kiệm VRAM
"RERANK": {..., "DEVICE": "cpu", "CPU_THREADS": 0, ...},   # 0 = tự chọn, hoặc số luồng (ví dụ 8)
```

| Muốn | `DEVICE` | `GPU_LAYERS` | VRAM (0.6B, mỗi server) | Tốc độ embedding đo trên laptop (32 đoạn ~580 token) |
| --- | --- | --- | --- | --- |
| Nhanh nhất | `"gpu"` | `99` | ~1,4 GB | 2,6 giây |
| GPU gần đầy, vẫn muốn nhanh | `"gpu"` | `0` | ~0,35 GB | 5,2 giây |
| Không đụng tới GPU | `"cpu"` | (bỏ qua) | 0 | 91 giây (~35 lần chậm hơn) |

- **Hai server chọn riêng được.** Ví dụ GPU chỉ đủ cho một model: embedding `"gpu"` (dùng nhiều nhất khi nạp tài liệu) + rerank `"cpu"` (mỗi câu hỏi chỉ rerank ~40 đoạn ngắn).
- **`"cpu"` là CPU thật:** script thêm `--device none` cho llama-server. Chỉ đặt `GPU_LAYERS = 0` thì bản CUDA vẫn dùng GPU để tính và vẫn chiếm ~0,35 GB VRAM. Đó là chế độ "tiết kiệm VRAM" ở dòng 2 của bảng, không phải CPU.
- **`CPU_THREADS`**: `0` để llama-server tự chọn (trên laptop nhanh hơn đặt 8). Đặt số cụ thể khi muốn chừa CPU cho việc khác. Cả hai server cùng `"cpu"` thì tổng số luồng nên ≤ số luồng của máy.
- Máy không có card NVIDIA/AMD: `"BACKEND": "cpu"` và `DEVICE` = `"cpu"` ở các khối đang chạy. Để `"gpu"` với `BACKEND` `"cpu"` thì script báo `[LỖI]` và dừng.
- **Đổi GPU ↔ CPU không cần nạp lại tài liệu**: cùng model, vector như nhau. Chỉ đổi `SIZE` của embedding mới phải nạp lại.

Áp dụng thay đổi: tắt rồi chạy lại server (dòng `khởi động (PID ..., CPU)` cho biết server chạy bằng gì):

```powershell
# Phải tắt trước: server chỉ đọc cấu hình lúc khởi động
.venv\Scripts\python scripts\model_servers\stop.py
# Chạy lại với cấu hình mới
.venv\Scripts\python scripts\model_servers\start.py
nvidia-smi        # kiểm tra: server chạy "cpu" không còn trong danh sách tiến trình GPU
```

Tốc độ CPU tuỳ máy: CPU máy để bàn/máy chủ nhiều nhân nhanh hơn nhiều so với CPU laptop. Đo trước khi nạp hàng loạt (ví dụ ~1800 đoạn ở 0,4 đoạn/s mất ~75 phút). Chạy embedding trên máy Linux có tài liệu riêng: mục 6.7.

> OCR của PDF scan (Docling/EasyOCR) là phần khác, không thuộc hai server này: mặc định chạy CPU vì `torch` cài từ `requirements.txt` là bản CPU. Muốn chạy GPU: mục 7.2, "Đọc PDF/OCR bằng GPU".

### Bước 5 – SQL Server: CSDL nghiệp vụ (tạo CSDL mẫu trên máy thử nghiệm)

Chatbot tra cứu các CSDL nghiệp vụ liệt kê trong `SQL_DATABASES`. Có hai trường hợp:

| Máy | Làm gì |
| --- | --- |
| Đã có CSDL thật (`LabelHistTest`, `WaveLoggerDB_Test`... do phần mềm khác tạo) | Bỏ qua bước này, sang Bước 6 |
| **Máy thử nghiệm chưa có CSDL nào** (ví dụ máy vừa cài SQL Server lần đầu) | Làm 5a → 5b dưới đây để có hai CSDL mẫu + dữ liệu demo |

Thiếu CSDL mà chạy thẳng Bước 6 thì script 01 dừng với lỗi `Msg 50004 ... Không có CSDL: LabelHistTest, WaveLoggerDB_Test` (chưa tạo gì, an toàn).

**Tìm tên phiên bản SQL Server của máy** (cần cho `SQL_SERVER` và lệnh khởi động lại ở Bước 6), PowerShell:

```powershell
# Liệt kê các dịch vụ Windows có tên bắt đầu bằng MSSQL, chỉ hiện cột tên và trạng thái
Get-Service MSSQL* | Select-Object Name, Status
```

| `Name` hiện ra | Phiên bản | `SQL_SERVER` trong `.env` | Lệnh khởi động lại |
| --- | --- | --- | --- |
| `MSSQL$SQLEXPRESS` | Bản có tên SQLEXPRESS | `.\SQLEXPRESS` | `Restart-Service 'MSSQL$SQLEXPRESS'` |
| `MSSQLSERVER` | Bản mặc định | `localhost` | `Restart-Service 'MSSQLSERVER'` |
| `MSSQL$<TÊN>` | Bản có tên khác | `.\<TÊN>` | `Restart-Service 'MSSQL$<TÊN>'` |

#### 5a. Tạo hai CSDL mẫu (bảng rỗng)

1. Mở `scripts\demo\create_demo_databases.sql` trong **SSMS** (tài khoản sysadmin), bấm **Execute (F5)**. Không cần sửa gì.
2. Tab **Messages** liệt kê những gì vừa tạo:
   ```
   + Đã tạo CSDL LabelHistTest
   + Đã tạo CSDL WaveLoggerDB_Test
     + Inspection.Records
     ...
     + dbo.vFeature (view)
   ```
   Tab **Results**: 15 bảng + 3 view; số dòng đều 0, trừ hai bảng cấu hình `Inspection.Settings`, `Queue_job.QueueSettings` (1 dòng).

| CSDL | Bảng / view | Nội dung |
| --- | --- | --- |
| `LabelHistTest` | `Inspection.Records`, `Inspection.Issues`, `Queue_job.Jobs` (+ 2 bảng cấu hình) | Kiểm tra nhãn sản phẩm bằng camera: mỗi lần kiểm tra, lỗi chi tiết theo vùng, hàng đợi xử lý ảnh |
| `WaveLoggerDB_Test` | `Machine`, `Position`, `Sensor`, `Logger`, `ChannelMap`, `ImportFile`, `ChannelFeature`, `ThresholdSetting`, `ThresholdAudit`, `WaveImportLogs`; view `vSensor`, `vChannelMap`, `vFeature` | Đo rung máy: máy, cảm biến, tệp đo, đặc trưng rung, ngưỡng cảnh báo và lịch sử đổi ngưỡng |

- Cấu trúc bảng giống hệt CSDL gốc nhưng chỉ gồm phần chatbot dùng (không có procedure, bảng tài khoản của phần mềm gốc).
- Chạy lại bao nhiêu lần cũng được: phần nào đã có thì giữ nguyên, không xoá, không sửa, không đụng dữ liệu. Chạy trên máy đã có CSDL thật thì script không làm gì.
- Tên CSDL cố định vì dữ liệu demo, `config/db_descriptions.yaml` và `SQL_DATABASES` đều dùng đúng tên này.

#### 5b. Thêm dữ liệu demo

Dữ liệu **giả** (tên người giả, mã máy bắt đầu bằng `DEMO-`) từ 02/11 đến 16/12/2026.

1. `.env`: đặt `SQL_SERVER` đúng phiên bản ở bảng trên (script đọc `SQL_SERVER` và `SQL_DRIVER` từ `.env`).
2. Chạy bằng tài khoản Windows có quyền ghi vào hai CSDL (tài khoản vừa dùng SSMS ở 5a):
   ```powershell
   .venv\Scripts\python scripts\demo\seed_demo_data.py      # chạy lại = xoá dữ liệu demo cũ rồi thêm mới
   ```
   Kết quả mong đợi:
   ```
   Đã xoá dữ liệu mẫu cũ (nếu có).
   LabelHistTest: 1262 bản ghi kiểm tra, 174 lỗi chi tiết, 384 job.
   WaveLoggerDB_Test: 6 máy, 18 cảm biến, 180 tệp đo, 1620 dòng đặc trưng rung, 186 dòng log.
   ```

| CSDL | Nội dung | "Câu chuyện" để thử hỏi |
| --- | --- | --- |
| `LabelHistTest` | ~1.260 lần kiểm tra nhãn ở 4 trạm `ST-01..04`, ~170 lỗi chi tiết, ~380 job | Từ 07/12 trạm **ST-03** tăng NG (vùng `LOT_NO` bị mờ – camera bẩn) |
| `WaveLoggerDB_Test` | 6 máy, 18 cảm biến, 180 tệp đo, 1.620 dòng đặc trưng rung, ngưỡng + lịch sử đổi ngưỡng | Máy **DEMO-GRIND-02** rung tăng dần từ 01/12, vượt ngưỡng cảnh báo 2,5 g ~09/12, báo động 4,0 g ~14/12 |

Câu hỏi thử (sau khi xong Bước 10): *"Tuần trước trạm nào có tỉ lệ NG cao nhất?"* → *"Lỗi ở trạm đó chủ yếu là gì?"*; *"Hiện có máy nào rung vượt ngưỡng cảnh báo không?"*; *"Ngưỡng cảnh báo được đổi lần gần nhất khi nào, vì sao?"*.

| Muốn | Làm |
| --- | --- |
| Làm mới dữ liệu demo | Chạy lại `seed_demo_data.py` |
| Xoá toàn bộ dữ liệu demo (giữ bảng) | Mở `scripts\demo\remove_demo_data.sql` trong SSMS, F5 |
| Xoá hẳn hai CSDL mẫu | SSMS → Object Explorer → chuột phải CSDL → **Delete** (tích "Close existing connections") |

### Bước 6 – SQL Server: login chỉ đọc cho CSDL nghiệp vụ

Chatbot tự viết câu SELECT, nên chỉ cho nó một login **không có quyền ghi**.

1. Mở `scripts\sql\01_readonly_user.sql` trong **SSMS** (đăng nhập bằng tài khoản sysadmin). Không cần SQLCMD Mode.
2. Sửa khối **ĐIỀN GIÁ TRỊ** ở đầu tệp:
   ```sql
   DECLARE @Login           sysname       = N'chatbot_reader';   -- = SQL_USER
   DECLARE @Password        nvarchar(128) = N'<mật khẩu>';       -- = SQL_PASSWORD
   DECLARE @EnableMixedMode bit           = 1;                   -- bật đăng nhập bằng mật khẩu SQL
   INSERT  @Databases (Name) VALUES (N'LabelHistTest'), (N'WaveLoggerDB_Test');   -- = SQL_DATABASES
   INSERT  @DenyTables (Name) VALUES (N'dbo.Users'), ...                          -- bảng cấm đọc
   ```
3. Bấm **Execute (F5)**. Bảng kết quả cuối: mỗi CSDL có "đọc được" = 1, "ghi được" = 0.
4. Script ghi Mixed Mode vào registry; **phải khởi động lại dịch vụ SQL Server** mới có hiệu lực (PowerShell **Run as administrator**; tên dịch vụ đúng của máy xem bảng ở Bước 5):
   ```powershell
   Restart-Service 'MSSQL$SQLEXPRESS'
   ```
   Tab Messages ghi `4. Mixed Mode đang bật sẵn.` thì không cần khởi động lại; ghi `4. Đã ghi Mixed Mode. PHẢI khởi động lại...` thì phải chạy lệnh trên.
5. `.env` nhóm 6:
   ```ini
   SQL_ENABLED=true
   SQL_SERVER=.\SQLEXPRESS          # đúng phiên bản của máy (bảng ở Bước 5)
   SQL_DATABASES=LabelHistTest,WaveLoggerDB_Test
   SQL_AUTH=sql                 # chưa khởi động lại SQL Server thì tạm đặt windows
   SQL_USER=chatbot_reader
   SQL_PASSWORD=<mật khẩu ở bước 2>
   ```

`SQL_AUTH=windows`: chatbot đăng nhập bằng tài khoản Windows đang chạy nó, rồi ngay lập tức `EXECUTE AS USER = 'chatbot_reader' WITH NO REVERT` → mọi câu lệnh sau đó chỉ có quyền đọc, không quay lại được quyền gốc. Dùng được khi chưa bật Mixed Mode; khi chatbot chạy ở máy khác với SQL Server thì phải dùng `sql`.

> CSDL bị tạo lại hoặc khôi phục từ bản sao lưu thì user và các lệnh DENY mất theo (lỗi `The server principal "chatbot_reader" is not able to access the database`). Chạy lại `01_readonly_user.sql` là xong.

### Bước 7 – SQL Server: CSDL lưu hội thoại

1. Mở `scripts\sql\02_chat_db.sql` trong SSMS, sửa khối **ĐIỀN GIÁ TRỊ**:
   ```sql
   DECLARE @ChatDb      sysname       = N'Chatbot';        -- = CHAT_DB_NAME
   DECLARE @AppLogin    sysname       = N'chatbot_app';    -- = CHAT_DB_USER
   DECLARE @AppPassword nvarchar(128) = N'<mật khẩu>';     -- = CHAT_DB_PASSWORD
   ```
2. **Execute (F5)**. Bảng kết quả cuối: SELECT/INSERT/UPDATE = 1, DELETE = 0. Chạy lại không mất dữ liệu.
3. `.env` nhóm 7:
   ```ini
   CHAT_STORE_ENABLED=true
   CHAT_DB_NAME=Chatbot
   CHAT_DB_USER=chatbot_app
   CHAT_DB_PASSWORD=<mật khẩu ở bước 1>
   ```

`SQL_AUTH` dùng chung cho cả CSDL hội thoại: `windows` → `EXECUTE AS USER = 'chatbot_app'`; `sql` → đăng nhập thẳng bằng `chatbot_app`.

### Bước 8 – Kiểm tra kết nối

```powershell
# Gọi thử từng dịch vụ ghi trong .env (Qwen4, embedding, rerank, Qdrant, SQL Server) rồi in
# [ OK ] hoặc [LỖI] kèm cách sửa. Chỉ kiểm tra, không thay đổi dữ liệu
chatbot check
```

Kết quả mong đợi:

```
[ OK ] Qwen4 (Strata): {'ok': True, 'models': ['qwen4-35b-a3b-balanced']}
[ OK ] Embedding: {'ok': True, 'model': 'Qwen3-Embedding-0.6B', 'dim': 1024, ...}
[ OK ] Rerank: {'ok': True, 'scores': [...], ...}
[ OK ] Qdrant: {'collection': 'docs__qwen3-embedding-0.6b', 'points': ...}
[ OK ] SQL Server: {... 'user': 'chatbot_reader', 'ghi được': 'không' ...}
[ OK ] Lưu hội thoại: {... 'user': 'chatbot_app', 'xoá được': 'không' ...}
[ OK ] Xác thực app desktop: ...        (chỉ khi API_AUTH_MODE=app_session – mục 5)
```

Dòng nào `[LỖI]` có gợi ý cách sửa ngay bên dưới; xem thêm mục 12.

### Bước 9 – Nạp tài liệu

Đặt tài liệu vào `Documents/` (thư mục con tuỳ ý). Thư mục **cấp 1** (`AIX Department`, `ECR`, `QMS Document`) được dùng làm "phòng ban" để lọc khi tìm.

```powershell
chatbot ingest                       # nạp tệp mới hoặc đã đổi (lần đầu: tất cả)
chatbot status                       # xem tệp nào đã nạp, bao nhiêu đoạn, tệp nào lỗi
```

| Loại tệp | Cách đọc | Ghi chú |
| --- | --- | --- |
| `.docx` | Docling: giữ tiêu đề, bảng, danh sách | Nhanh |
| `.pdf` | Docling + **OCR EasyOCR tiếng Việt** | PDF scan OCR ~25 giây/trang trên CPU (chạy GPU: mục 7.2) |
| `.xlsx`, `.xlsm` | openpyxl: mỗi dòng ghi thành `Tên cột: giá trị`, tiêu đề bảng lặp lại ở mỗi đoạn. **Chữ trong hình vẽ** (textbox, callout, khung ghi chú) được đọc riêng thành đoạn "Chữ trong hình vẽ" kèm số dòng nơi hình nằm | Đọc giá trị công thức như Excel đã lưu. Ảnh (WMF/EMF/PNG) bị bỏ qua |

- Lần chạy **đầu tiên** tải thêm model đọc bố cục của Docling và model EasyOCR (vài trăm MB). Tham khảo: 50 tệp DOCX + Excel mất ~100 giây; PDF scan 14 trang ~6 phút.
- Lần đầu cũng có dòng `WARNING easyocr: Downloading detection model...` – chỉ một lần, model lưu ở `C:\Users\<tài khoản>\.EasyOCR\model` (máy không có Internet: chép thư mục này từ máy đã tải). Các cảnh báo vô hại khác của thư viện (ảnh WMF, `pin_memory`, symlink của HuggingFace...) đã được tắt; giải thích ở mục 12.1.
- Bản chữ hệ thống đọc được từ mỗi tệp nằm ở `data/converted/<đường dẫn tệp>.md` – mở ra để xem OCR có sai chữ, bảng có vỡ không.
- Chế độ Qdrant trong chatbot chỉ cho **một** chương trình mở dữ liệu một lúc: tắt `chatbot ui` / `chatbot api` trước khi chạy `chatbot ingest`.

### Bước 10 – Chạy thử

```powershell
# Hỏi một câu ngay trong cửa sổ lệnh, không cần mở giao diện web. Câu này thử phần đọc SQL Server
chatbot ask "Tổng thời gian OT của nhân viên Nguyễn Đức Quân trong tháng 12"
chatbot ui                       # mở http://127.0.0.1:7860
```

Xong phần cài đặt. Muốn app desktop hoặc chương trình khác dùng chatbot: mục 4, 5.

---

## 3. Sử dụng hằng ngày

### 3.1. Khởi động và tắt

Thứ tự khởi động:

```powershell
# 1. Server embedding/rerank (trên máy có "CHAY": True – xem EMBED_URL/RERANK_URL trong .env; bỏ qua nếu chạy tự động – mục 6.4)
.venv\Scripts\python scripts\model_servers\start.py
# 2. Giao diện web HOẶC API (để cửa sổ mở; Ctrl+C để tắt)
chatbot ui --host 0.0.0.0                 # http://<IP máy chatbot>:7860
chatbot api --host 0.0.0.0 --port 8090    # app desktop, Open WebUI, chương trình khác
```

- `ui` và `api` không chạy cùng lúc được khi Qdrant ở chế độ trong chatbot (`QDRANT_URL` trống). Cần cả hai thì chuyển sang Qdrant server (mục 6.6).
- Chỉ dùng trên chính máy chạy chatbot: bỏ `--host 0.0.0.0` (mặc định `127.0.0.1`).
- Tắt server embedding/rerank: `.venv\Scripts\python scripts\model_servers\stop.py`.

### 3.2. Giao diện web (`chatbot ui`)

- Gõ câu hỏi, câu trả lời hiện dần. Danh sách nguồn ở bên phải, bấm tên tệp để mở tệp gốc.
- "Chỉ tìm trong": chọn phòng ban để giới hạn phạm vi.
- Có lưu hội thoại (`CHAT_STORE_ENABLED=true`): cột trái có ô **Mã người dùng** (trình duyệt tự nhớ), danh sách cuộc trò chuyện và nút **➕ Cuộc trò chuyện mới**. Mở lại trang hôm sau → cuộc gần nhất tự hiện lại.
- Câu hỏi về số liệu vận hành → chatbot tự tra SQL Server; người dùng chỉ thấy "Dữ liệu từ CSDL X (N dòng)".
- `DEV_MODE=true`: hiện câu SQL ở phần nguồn, thêm mục **Chi tiết (dev)** và các tab **Dev** (chia đoạn, tìm kiếm & rerank, trace, CSDL).

### 3.3. Các lệnh

| Lệnh | Việc |
| --- | --- |
| `chatbot check` | Kiểm tra kết nối mọi dịch vụ |
| `chatbot ingest` | Nạp tệp mới/đổi. `--match "OT Plan"`: chỉ tệp có đường dẫn chứa chuỗi; `--force`: nạp lại cả tệp không đổi; `--rebuild`: xoá hết nạp lại |
| `chatbot status` | Tệp đã nạp, số đoạn, tệp lỗi |
| `chatbot ask "..."` | Hỏi một câu. `--dept "QMS Document"`, `--show-chunks`, `--debug` (câu viết lại, bảng rerank, SQL, thời gian) |
| `chatbot search "..."` | Chỉ tìm kiếm, không gọi Qwen4. `--all`: toàn bộ 40 ứng viên + điểm + lý do chọn/loại |
| `chatbot chat` | Trò chuyện nhiều lượt (`/new` bắt đầu lại, `/exit` thoát). `--user quan.nd`: lưu vào SQL Server; `--continue`: tiếp cuộc gần nhất; `--conv <id>`; `--debug` |
| `chatbot conversations` | Quản lý hội thoại đã lưu (mục 9.4) |
| `chatbot chunks "<tệp>"` | [dev] Xem tài liệu được chia đoạn ra sao (mục 7.2) |
| `chatbot traces` | [dev] Các lượt hỏi gần đây; `--show <số>` xem chi tiết |
| `chatbot sql` | [dev] Xem mô tả CSDL model nhận được; `chatbot sql --db X "SELECT ..."` chạy thử qua lớp bảo vệ |
| `chatbot eval` / `chatbot eval-chat` | Chấm bộ câu hỏi / bộ hội thoại nhiều lượt (mục 7.1) |
| `chatbot ui` / `chatbot api` | Giao diện web (7860) / API (8090). `--host`, `--port` |

### 3.4. Cập nhật tài liệu

Thêm, sửa, xoá tệp trong `Documents/` rồi chạy `chatbot ingest`. Hệ thống so mã băm SHA-256 từng tệp: tệp không đổi bỏ qua, tệp sửa nạp lại, tệp bị xoá thì xoá khỏi Qdrant. Có thể đặt lịch chạy hằng đêm (mục 6.4).

---

## 4. API cho chương trình khác

### 4.1. Chạy API

```powershell
# --host 0.0.0.0 = nhận yêu cầu từ mọi máy trong mạng (bỏ đi thì chỉ chính máy này gọi được);
# --port 8090 = cổng của API. Giữ cửa sổ mở: đóng cửa sổ hoặc Ctrl+C là API dừng
chatbot api --host 0.0.0.0 --port 8090
```

- Tài liệu tương tác (thử gọi ngay trên trình duyệt): `http://<máy>:8090/docs`.
- Cùng cổng 8090 có hai loại API:
  - `/api/v1/...` – **REST API**: hội thoại có lưu, nhớ, tóm tắt, stream SSE. Dùng cho chương trình của bạn và app desktop.
  - `/v1/...` – API kiểu OpenAI cho **Open WebUI** và thư viện OpenAI (mục 4.6, 4.7). Không lưu vào CSDL `Chatbot`.
- Nhật ký: `logs\<ngày>\api.log` (mỗi ngày một thư mục, mục 6.9). Lỗi 500 xem tệp này trước.

### 4.2. Xác thực

`API_AUTH_MODE` trong `.env` quyết định REST API `/api/v1` biết ai đang gọi bằng cách nào:

| Chế độ | Ai dùng | Cách gọi | Chủ cuộc trò chuyện |
| --- | --- | --- | --- |
| `app_session` | App desktop (mục 5) | `Authorization: Bearer <token đăng nhập của app>` | `app:<UserId>` lấy từ token; `user_id` client gửi **bị bỏ qua**; cuộc của người khác trả 404 |
| `api_key` | Chương trình phía server tin cậy | `Authorization: Bearer <RAG_API_KEY>` (nếu khoá không trống) + truyền `user_id` (**bắt buộc**, thiếu → 400) | Đúng `user_id` truyền vào; cuộc của người khác trả 403 |

`/v1` (Open WebUI) luôn chỉ dùng `RAG_API_KEY`, kể cả ở chế độ `app_session`. **Đặt `RAG_API_KEY` trước khi mở cổng 8090 cho mạng**, nếu không ai trong mạng cũng gọi được `/v1`.

### 4.3. Danh sách endpoint

| Phương thức + đường dẫn | Việc | Thân (JSON) / tham số |
| --- | --- | --- |
| `GET /api/v1/health` | Trạng thái (không cần khoá) | |
| `GET /api/v1/me` | Ai đang gọi (kiểm tra token); có `admin_view` | |
| `POST /api/v1/ask` | Hỏi một câu, **không lưu** | `question`, `history` (tuỳ chọn), `departments`, `stream` |
| `POST /api/v1/conversations` | Tạo cuộc trò chuyện → trả `id` | `user_id`, `title` (tuỳ chọn), `channel` |
| `GET /api/v1/conversations` | Danh sách cuộc còn hoạt động, mới nhất trước | `user_id`, `include_disabled`, `limit` |
| `GET /api/v1/conversations/{id}` | Thông tin + tin nhắn | `user_id`, `last_turns` (chỉ N lượt cuối) |
| `POST /api/v1/conversations/{id}/messages` | **Hỏi tiếp** (lưu + nhớ + tóm tắt) | `question`, `user_id`, `departments`, `stream` |
| `PATCH /api/v1/conversations/{id}` | Đổi tiêu đề | `title`, `user_id` |
| `POST /api/v1/conversations/{id}/disable` | Vô hiệu hoá (không xoá) | `user_id`, `reason` |
| `POST /api/v1/maintenance/sweep` | Vô hiệu hoá ngay các cuộc quá hạn | |
| `GET /api/v1/admin/conversations` | **Chỉ kiểm thử** (mục 5.5): mọi cuộc trò chuyện | `include_disabled`, `owner`, `limit` |
| `GET /api/v1/admin/conversations/{id}` | **Chỉ kiểm thử**: xem (chỉ đọc) một cuộc của bất kỳ ai | |

Ở chế độ `app_session`, mọi `user_id` trong bảng trên đều bị bỏ qua.

Mã lỗi: `400` thiếu `user_id` (chế độ `api_key`) · `401` sai khoá / token · `403` cuộc của người khác (`app_session` trả 404) · `404` không có · `410` đã vô hiệu hoá / hết hạn · `422` thiếu dữ liệu · `503` chưa bật lưu hội thoại hoặc không tra được token.

### 4.4. Kết quả và stream

**Kết quả một câu hỏi** (`/ask`, `/messages`):

```json
{
  "answer": "Trạm **ST-03** có tỉ lệ NG cao nhất ... [1]",
  "sources": [
    {"n": 1, "type": "database", "cited": true, "database": "LabelHistTest", "rows": 4, "truncated": false},
    {"n": 2, "type": "document", "cited": false, "file": "AIX Department/.../QT-IT-01_....docx",
     "file_name": "QT-IT-01_....docx", "location": "", "section": "Mục đích", "modified": "2026-11-26", "score": 0.91}
  ],
  "cited": [1],
  "warnings": [],
  "sql_queries": 1,
  "sql_limit_reached": false,
  "conversation_id": "629b922c-ac54-4bbb-9113-5cb13c5db37c",
  "turn": 1
}
```

| Trường | Kiểu | Ý nghĩa |
| --- | --- | --- |
| `answer` | chuỗi | Câu trả lời, viết bằng **Markdown** (`**đậm**`, danh sách, bảng, khối code, công thức `$...$`). Chương trình gọi nên hiển thị Markdown. Các số `[1]`, `[2]` là trích dẫn nguồn |
| `sources` | danh sách | **Mọi** nguồn đã đưa cho model (kể cả nguồn không được trích), xem bảng dưới |
| `cited` | danh sách số | Các số `n` thực sự xuất hiện trong `answer`. Thường chỉ hiện các nguồn này cho người dùng |
| `warnings` | danh sách chuỗi | Cảnh báo cho người dùng: trích nguồn không tồn tại, không truy cập được CSDL, hết lượt SQL... Rỗng = bình thường |
| `sql_queries` | số | Số câu SQL model đã chạy (kể cả câu lỗi) |
| `sql_limit_reached` | true/false | `true` = câu hỏi cần quá `SQL_MAX_QUERIES` câu truy vấn; câu trả lời đã kèm thông báo "có thể chưa đầy đủ" |
| `conversation_id` | chuỗi / `null` | Mã cuộc trò chuyện (chỉ có ở `/messages`; `/ask` trả `null`) |
| `turn` | số / `null` | Lượt thứ mấy trong cuộc trò chuyện (`/ask` trả `null`) |
| `debug` | đối tượng | **Chỉ khi `DEV_MODE=true`**: `trace_id`, `standalone_question` (câu hỏi sau khi viết lại theo ngữ cảnh), `history_turns`, `used_summary`, `timings` (giây từng bước) |

Mỗi phần tử trong `sources`:

| Trường | Có ở | Ý nghĩa |
| --- | --- | --- |
| `n` | cả hai | Số thứ tự, khớp `[n]` trong `answer` |
| `type` | cả hai | `document` = đoạn tài liệu, `database` = kết quả truy vấn SQL |
| `cited` | cả hai | Nguồn này có được trích trong `answer` không |
| `file` | document | Đường dẫn tương đối trong thư mục `Documents` |
| `file_name` | document | Tên tệp |
| `location` | document | Vị trí trong tệp: `trang 3-4`, `sheet OT, dòng 6-25`; DOCX để trống |
| `section` | document | Đường dẫn tiêu đề mục, ví dụ `Quy trình > Bước 3` |
| `modified` | document | Ngày sửa tệp |
| `score` | document | Điểm rerank 0–1 (càng cao càng liên quan); `null` nếu không rerank |
| `database` | database | Tên CSDL đã truy vấn |
| `rows` | database | Số dòng kết quả |
| `truncated` | database | `true` = kết quả bị cắt ở `SQL_MAX_ROWS` dòng |
| `sql` | database | **Chỉ khi `DEV_MODE=true`**: câu SQL đã chạy |

**Stream** (`"stream": true`): trả về Server-Sent Events, `Content-Type: text/event-stream`. Mỗi sự kiện gồm 2 dòng `event: <loại>` và `data: <JSON>`, rồi một dòng trống:

```
event: status
data: {"text": "🔎 Đang tìm trong tài liệu..."}

event: delta
data: {"text": "Trạm **ST-03** "}

event: delta
data: {"text": "có tỉ lệ NG cao nhất [1]."}

event: done
data: {"answer": "Trạm **ST-03** có tỉ lệ NG cao nhất [1].", "sources": [...], "cited": [1], ...}
```

| Sự kiện | Dữ liệu | Chương trình gọi làm gì |
| --- | --- | --- |
| `status` | `{"text": "🔎 Đang tìm trong tài liệu..."}` | Hiện dòng trạng thái (không phải câu trả lời), xoá khi có chữ |
| `delta` | `{"text": "mẩu chữ mới"}` | **Nối** vào cuối câu trả lời đang hiện |
| `reset` | `{"text": "toàn bộ chữ"}` | (Hiếm) **thay** toàn bộ câu trả lời bằng chữ này |
| `done` | Giống kết quả không stream (bảng trên) | Vẽ lại câu trả lời cuối cùng từ `answer`, hiện nguồn, lưu `turn` |
| `error` | `{"status": 500, "detail": "..."}` | Báo lỗi (xảy ra giữa chừng, sau khi đã nhận mã HTTP 200) |

Lỗi 401/403/404/410 của `/messages` được trả **trước** khi luồng bắt đầu (mã HTTP thật, thân JSON), nên với stream vẫn phải kiểm tra mã HTTP trước khi đọc sự kiện.

**Lỗi** luôn có dạng JSON `{"detail": "thông báo tiếng Việt"}`. Riêng lỗi `422` (dữ liệu gửi lên sai kiểu, thiếu trường) có `detail` là danh sách, mỗi phần tử ghi trường nào sai (`loc`) và vì sao (`msg`).

### 4.5. Tham số chi tiết từng endpoint

Quy ước chung:

- Địa chỉ gốc: `http://<IP máy chatbot>:8090/api/v1`. Thân yêu cầu là JSON, mã hoá **UTF-8** (`Content-Type: application/json; charset=utf-8`).
- **Header xác thực** (mọi endpoint trừ `/health`): `Authorization: Bearer <khoá>`.
  - `api_key`: `<khoá>` = `RAG_API_KEY`. Nếu `.env` để trống `RAG_API_KEY` thì không cần header (chỉ nên dùng trong mạng nội bộ khi thử).
  - `app_session`: `<khoá>` = token đăng nhập của app desktop.
- **`user_id`** – "chủ" của cuộc trò chuyện:
  - `api_key`: **bắt buộc** ở mọi endpoint hội thoại (thiếu → 400). Chương trình của bạn tự xác thực người dùng rồi truyền mã của họ (ví dụ `quan.nd`, mã nhân viên). Tối đa 128 ký tự. API chỉ cho người đó đọc/ghi cuộc trò chuyện của chính họ (của người khác → 403).
  - `app_session`: **bỏ qua** giá trị gửi lên; API tự lấy `app:<UserId>` từ token.
  - Với `GET` thì `user_id` là tham số trên URL (`?user_id=quan.nd`); với `POST`/`PATCH` thì nằm trong thân JSON.
- **Thời gian chờ**: câu hỏi cần tra nhiều tài liệu/SQL có thể mất 30 giây đến 2 phút → đặt timeout của chương trình gọi ít nhất **300 giây** (hoặc dùng stream).

#### `GET /health` – dịch vụ có chạy không

Không cần header, không có tham số. Luôn trả 200:

```json
{"ok": true, "collection": "docs__qwen3-embedding-0.6b", "chat_store": true, "sql": true,
 "dev_mode": false, "memory_turns": 10, "retention_days": 30}
```

`collection`: bộ vector đang dùng · `chat_store`: có lưu hội thoại không · `sql`: có tra SQL Server không · `memory_turns`: số lượt gần nhất model nhớ nguyên văn · `retention_days`: số ngày giữ cuộc trò chuyện.

#### `GET /me` – kiểm tra khoá/token, ai đang gọi

Không có tham số. Dùng để kiểm tra token còn hiệu lực trước khi mở màn hình chat.

```json
{"mode": "api_key", "user": null}
```

```json
{"mode": "app_session", "admin_view": false,
 "user": {"user_id": "U0001", "email": "...", "name": "...", "privilege": "User", "owner": "app:U0001"}}
```

Lỗi: 401 khoá/token sai, hết hạn hoặc đã đăng xuất · 503 không tra được CSDL của app.

#### `POST /ask` – hỏi một câu, KHÔNG lưu

Dùng khi chương trình của bạn **tự lưu** lịch sử (hoặc chỉ cần hỏi một câu).

| Trường | Kiểu | Bắt buộc | Mặc định | Ý nghĩa |
| --- | --- | --- | --- | --- |
| `question` | chuỗi | ✔ | | Câu hỏi (ít nhất 1 ký tự) |
| `history` | danh sách | | `[]` | Các lượt trước, theo thứ tự cũ → mới: `[{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}]`. Chỉ `MEMORY_MAX_TURNS` (10) lượt **gần nhất** được dùng; câu trả lời cũ dài bị cắt còn `MEMORY_MAX_ANSWER_CHARS` (1500) ký tự. Gửi nguyên `answer` đã nhận |
| `departments` | danh sách chuỗi / `null` | | `null` | Chỉ tìm tài liệu trong các **thư mục cấp 1** của `Documents` có tên này (viết đúng tên, phân biệt hoa thường), ví dụ `["ECR", "AIX Department"]`. `null` = tìm tất cả. Không ảnh hưởng tra SQL |
| `stream` | true/false | | `false` | `true` = trả SSE (chữ hiện dần), `false` = chờ xong trả một JSON |

Trả về: kết quả câu hỏi (mục 4.4), `conversation_id` và `turn` là `null`.

#### `POST /conversations` – tạo cuộc trò chuyện mới

| Trường | Kiểu | Bắt buộc | Mặc định | Ý nghĩa |
| --- | --- | --- | --- | --- |
| `user_id` | chuỗi | ✔ (`api_key`) | | Chủ cuộc trò chuyện, tối đa 128 ký tự |
| `title` | chuỗi / `null` | | `null` | Tiêu đề, tối đa 200 ký tự. Để trống → tự đặt bằng câu hỏi đầu tiên (80 ký tự đầu) |
| `channel` | chuỗi | | `"api"` | Nguồn tạo (tối đa 30 ký tự), ví dụ `api`, `web`, `app`, `zalo` – để thống kê, lọc |

Trả về **201** và đối tượng cuộc trò chuyện:

```json
{"id": "629b922c-ac54-4bbb-9113-5cb13c5db37c", "user_id": "quan.nd", "channel": "api", "title": null,
 "summary": "", "summarized_turns": 0, "turn_count": 0,
 "created_at": "2026-12-17T15:39:31", "last_activity_at": "2026-12-17T15:39:31",
 "is_active": true, "disabled_at": null, "disabled_reason": null, "expires_at": "2027-01-16T15:39:31"}
```

| Trường | Ý nghĩa |
| --- | --- |
| `id` | Mã cuộc trò chuyện (GUID) – **lưu lại** để hỏi tiếp |
| `user_id`, `channel`, `title` | Như lúc tạo |
| `summary`, `summarized_turns` | Bản tóm tắt các lượt cũ (do chatbot tự viết khi cuộc trò chuyện dài) và số lượt đã được tóm tắt |
| `turn_count` | Số lượt hỏi–đáp đã có |
| `created_at`, `last_activity_at` | Lúc tạo, lúc nhắn gần nhất (giờ máy chatbot, ISO 8601) |
| `is_active` | `false` = đã vô hiệu hoá / hết hạn, không hỏi tiếp được |
| `disabled_at`, `disabled_reason` | Lúc và lý do vô hiệu hoá |
| `expires_at` | Ngày sẽ hết hạn (`CHAT_RETENTION_DAYS` tính từ lúc tạo hoặc lần nhắn cuối, theo `CHAT_RETENTION_FROM`) |

#### `GET /conversations` – danh sách cuộc trò chuyện của một người

| Tham số URL | Kiểu | Mặc định | Ý nghĩa |
| --- | --- | --- | --- |
| `user_id` | chuỗi | | Bắt buộc ở chế độ `api_key` |
| `include_disabled` | true/false | `false` | `true` = lấy cả cuộc đã vô hiệu hoá / hết hạn |
| `limit` | số 1–500 | `50` | Lấy tối đa bấy nhiêu cuộc |

Trả về `{"items": [<đối tượng cuộc trò chuyện>, ...], "count": N}`, **mới hoạt động nhất trước** (`items[0]` là cuộc gần nhất).

#### `GET /conversations/{id}` – thông tin + tin nhắn

| Tham số | Kiểu | Mặc định | Ý nghĩa |
| --- | --- | --- | --- |
| `{id}` (trên đường dẫn) | chuỗi | | Mã cuộc trò chuyện |
| `user_id` | chuỗi | | Bắt buộc ở chế độ `api_key` |
| `last_turns` | số ≥ 1 | (tất cả) | Chỉ lấy N lượt cuối (hiển thị nhanh cuộc dài) |

Trả về `{"conversation": {...}, "messages": [...]}`. Mỗi tin nhắn:

```json
{"turn": 1, "role": "assistant", "content": "Trạm **ST-03** ... [1]", "created_at": "2026-12-17T15:40:02",
 "sources": [{"n": 1, "type": "database", "cited": true, "database": "LabelHistTest", "rows": 4, "truncated": false}],
 "warnings": []}
```

`role` = `user` (câu hỏi) hoặc `assistant` (câu trả lời). Một lượt (`turn`) gồm một tin `user` và một tin `assistant`. Chỉ tin `assistant` có `sources`, `warnings` (và `debug` khi `DEV_MODE=true`). Vẫn đọc được cuộc đã vô hiệu hoá.

Lỗi: 404 không có (chế độ `app_session`: cả khi là cuộc của người khác) · 403 cuộc của người khác (`api_key`).

#### `POST /conversations/{id}/messages` – hỏi tiếp (lưu + nhớ ngữ cảnh)

| Trường | Kiểu | Bắt buộc | Mặc định | Ý nghĩa |
| --- | --- | --- | --- | --- |
| `question` | chuỗi | ✔ | | Câu hỏi. Được hỏi kiểu nối tiếp ("trạm đó", "anh ấy"): chatbot tự lấy ngữ cảnh từ các lượt trước đã lưu |
| `user_id` | chuỗi | ✔ (`api_key`) | | Chủ cuộc trò chuyện |
| `departments` | danh sách / `null` | | `null` | Như ở `/ask` |
| `stream` | true/false | | `false` | Như ở `/ask` |

**Không** gửi lịch sử: API tự lấy từ CSDL. Trả về kết quả câu hỏi (mục 4.4) có `conversation_id` và `turn`.

Lỗi: 404 không có · 403 của người khác · **410 đã vô hiệu hoá / hết hạn** → tạo cuộc mới rồi hỏi lại.

#### `PATCH /conversations/{id}` – đổi tiêu đề

Thân: `{"title": "tiêu đề mới (1–200 ký tự)", "user_id": "..."}`. Trả về đối tượng cuộc trò chuyện.

#### `POST /conversations/{id}/disable` – vô hiệu hoá (không xoá)

Thân: `{"user_id": "...", "reason": "lý do (tối đa 200 ký tự, mặc định 'Người dùng tắt')"}`. Trả về đối tượng cuộc trò chuyện với `is_active: false`. Dữ liệu vẫn còn trong CSDL, xem lại được; hỏi tiếp → 410. Dùng cho nút "Xoá cuộc trò chuyện" trong giao diện.

#### `POST /maintenance/sweep` – vô hiệu hoá ngay các cuộc quá hạn

Không có thân. Bình thường chatbot tự quét mỗi giờ; gọi endpoint này để quét ngay. Trả về `{"disabled": 3, "retention_days": 30, "from": "created"}`.

#### `GET /admin/conversations`, `GET /admin/conversations/{id}` – chỉ để kiểm thử

Chỉ hoạt động ở chế độ `app_session`, khi `CHAT_ADMIN_VIEW=true` và người gọi có quyền trong `CHAT_ADMIN_PRIVILEGES` (mục 5.5); không đủ điều kiện → 404. Tham số: `include_disabled` (mặc định `true`), `owner` (lọc theo chủ, ví dụ `app:U0001`), `limit` (1–1000, mặc định 200); bản xem một cuộc có `last_turns`. Mỗi lần xem đều ghi cảnh báo vào `logs\<ngày>\api.log`.

### 4.6. Ví dụ gọi API đầy đủ

**Quy trình chuẩn** cho một màn hình chat:

1. Mở màn hình: `GET /me` (kiểm tra khoá/token) → `GET /conversations` (hiện danh sách bên trái).
2. Người dùng chọn một cuộc cũ: `GET /conversations/{id}` (hiện tin nhắn). Bấm "Cuộc mới": `POST /conversations` → lưu `id`.
3. Mỗi câu hỏi: `POST /conversations/{id}/messages` (nên `stream: true` để chữ hiện dần).
4. Nhận **410** khi hỏi → cuộc đã hết hạn: tạo cuộc mới, hỏi lại câu đó.
5. Đổi tên: `PATCH /conversations/{id}`; xoá: `POST /conversations/{id}/disable`.

Các ví dụ dưới dùng chế độ `api_key`. Ở chế độ `app_session`: thay `<RAG_API_KEY>` bằng token đăng nhập của app và bỏ `user_id`.

#### Python – script mẫu chạy được ngay

`scripts\examples\call_api.py` chạy lần lượt cả 10 bước (health, me, ask, tạo cuộc, hỏi, hỏi tiếp có stream, xem tin nhắn, đổi tiêu đề, danh sách, vô hiệu hoá) và in kết quả. Lớp `ChatbotClient` trong script chép được nguyên vào chương trình của bạn.

1. Mở `scripts\examples\call_api.py`, sửa khối **CẤU HÌNH**:

   | Biến | Ý nghĩa |
   | --- | --- |
   | `API_URL` | `http://<IP máy chatbot>:8090/api/v1` |
   | `AUTH_MODE` | `api_key` hoặc `app_session`, giống `API_AUTH_MODE` của máy chatbot |
   | `AUTH_TOKEN` | `RAG_API_KEY` (`api_key`, để `""` nếu không đặt khoá) hoặc token đăng nhập app (`app_session`) |
   | `USER_ID` | Mã người dùng (chỉ dùng ở `api_key`) |
   | `QUESTION_1`, `QUESTION_2` | Câu hỏi thử; câu 2 hỏi nối tiếp câu 1 |
   | `DEPARTMENTS` | `None` hoặc danh sách thư mục cấp 1, ví dụ `["ECR"]` |
   | `DISABLE_AT_END` | `True` = vô hiệu hoá cuộc trò chuyện thử ở bước cuối |
   | `TIMEOUT_SECONDS` | Thời gian chờ tối đa mỗi yêu cầu |

2. Chạy:

   ```powershell
   .\.venv\Scripts\python scripts\examples\call_api.py
   ```

   Lỗi thường gặp được script giải thích ngay: 401 sai khoá/token, 400 thiếu `USER_ID`, 410 cuộc đã hết hạn, không kết nối được (chưa chạy `chatbot api`, sai IP/cổng, tường lửa).

Dùng lớp `ChatbotClient` trong chương trình của bạn:

```python
from call_api import ChatbotClient, ApiError    # hoặc chép lớp vào dự án

# 172.16.34.250 chỉ là ví dụ: thay bằng IP máy hỏi đáp (máy đang chạy "chatbot api")
c = ChatbotClient("http://172.16.34.250:8090/api/v1", token="<RAG_API_KEY>", user_id="quan.nd")
conv = c.create_conversation(title="Hỏi về tỉ lệ NG")
r = c.send(conv["id"], "Tuần trước trạm nào có tỉ lệ NG cao nhất?")
print(r["answer"])

# Stream: on_text nhận TOÀN BỘ chữ hiện có mỗi lần thay đổi -> vẽ lại ô trả lời
final = c.send_stream(conv["id"], "Lỗi ở trạm đó chủ yếu là gì?",
                      on_status=lambda t: print("…", t), on_text=lambda full: None)
print(final["answer"], final["cited"])

# Hôm sau: lấy cuộc gần nhất rồi hỏi tiếp; hết hạn (410) thì tạo cuộc mới
latest = c.list_conversations(limit=1)
try:
    r = c.send(latest[0]["id"], "Hôm nay thì sao?")
except ApiError as e:
    if e.status != 410:
        raise
    r = c.send(c.create_conversation()["id"], "Hôm nay thì sao?")
```

Hỏi không lưu (`/ask`), chương trình tự giữ lịch sử:

```python
history = []
for q in ["Nguyễn Đức Quân là ai?", "Tháng 12 anh ấy đăng ký OT bao nhiêu giờ?"]:
    r = c.ask(q, history=history)
    history += [{"role": "user", "content": q}, {"role": "assistant", "content": r["answer"]}]
    print(r["answer"])
```

#### PowerShell

Gửi tiếng Việt phải mã hoá thân yêu cầu sang UTF-8 (PowerShell 5.1 mặc định không làm). Chiều nhận: API ghi rõ `charset=utf-8` nên `Invoke-RestMethod` hiện đúng tiếng Việt (bản API cũ thiếu phần này sẽ hiện `Tráº¡m` thay vì `Trạm` – chép bản `src\chatbot\api\server.py` mới).

```powershell
# Ba biến dùng lại ở các lệnh dưới: địa chỉ API, khoá (RAG_API_KEY trong .env của máy chạy API), mã người dùng
$api = "http://127.0.0.1:8090/api/v1"
$h   = @{ Authorization = "Bearer <RAG_API_KEY>" }
$uid = "quan.nd"

# Gửi JSON (UTF-8) và đọc kết quả; lỗi -> in mã HTTP + thông báo của API
function Send-Json($method, $url, $obj) {
  # Đổi dữ liệu thành JSON rồi mã hoá UTF-8. -Depth 5 = giữ đủ các tầng dữ liệu lồng nhau
  $body = [Text.Encoding]::UTF8.GetBytes(($obj | ConvertTo-Json -Depth 5))
  try {
    # -TimeoutSec 300 = chờ tối đa 5 phút, vì câu hỏi khó có thể trả lời lâu
    Invoke-RestMethod -Method $method -Uri $url -Headers $h -ContentType "application/json; charset=utf-8" -Body $body -TimeoutSec 300
  } catch {
    Write-Host "LỖI $($_.Exception.Response.StatusCode.value__): $($_.ErrorDetails.Message)"
  }
}

Invoke-RestMethod "$api/health"                                    # 1. dịch vụ chạy chưa
Invoke-RestMethod "$api/me" -Headers $h                             # 2. khoá đúng chưa

$conv = Send-Json Post "$api/conversations" @{ user_id = $uid; title = "Thử PowerShell" }   # 3. tạo cuộc
# Gửi câu hỏi vào cuộc vừa tạo; $($conv.id) = mã cuộc mà API trả về ở bước 3
$r = Send-Json Post "$api/conversations/$($conv.id)/messages" @{ user_id = $uid; question = "Tuần trước trạm nào có tỉ lệ NG cao nhất?" }
$r.answer                                                           # 4. câu trả lời
# Chỉ lấy các nguồn thật sự được trích trong câu trả lời, hiện thành bảng
$r.sources | Where-Object cited | Format-Table n, type, file, location, database

# Hỏi tiếp trong CÙNG cuộc: "trạm đó" được hiểu nhờ câu hỏi trước
$r = Send-Json Post "$api/conversations/$($conv.id)/messages" @{ user_id = $uid; question = "Lỗi ở trạm đó chủ yếu là gì?" }
$r.answer                                                           # 5. hỏi tiếp

$h2 = Invoke-RestMethod "$api/conversations/$($conv.id)?user_id=$uid" -Headers $h     # 6. xem lại tin nhắn
# -Wrap = xuống dòng khi nội dung dài, không cắt bớt
$h2.messages | Format-Table turn, role, content -Wrap

# limit=5 = chỉ lấy 5 cuộc của người dùng này
(Invoke-RestMethod "$api/conversations?user_id=$uid&limit=5" -Headers $h).items |
  Format-Table id, title, turn_count, last_activity_at                # 7. danh sách

Send-Json Patch "$api/conversations/$($conv.id)" @{ user_id = $uid; title = "Tỉ lệ NG theo trạm" }   # 8. đổi tiêu đề
Send-Json Post "$api/conversations/$($conv.id)/disable" @{ user_id = $uid; reason = "Thử xong" }   # 9. vô hiệu hoá
```

Không cần lưu thì dùng `/ask`: `Send-Json Post "$api/ask" @{ question = "Quy trình QT-IT-01 nói về gì?"; departments = @("AIX Department") }`.

#### curl (Windows 10/11 có sẵn `curl.exe`)

Cửa sổ lệnh Windows làm hỏng tiếng Việt và dấu `"` trong JSON, nên ghi thân yêu cầu ra **tệp** (lưu bằng Notepad, mã hoá UTF-8) rồi gửi bằng `--data-binary "@tên_tệp"`. Chạy được cả trong `cmd` lẫn PowerShell, ở thư mục chứa các tệp này.

`tao_cuoc.json`:

```json
{"user_id": "quan.nd", "title": "Thử curl"}
```

`cau_hoi.json` (bỏ dòng `"stream": true` nếu muốn chờ trả lời xong một lần):

```json
{"user_id": "quan.nd", "question": "Tuần trước trạm nào có tỉ lệ NG cao nhất?", "stream": true}
```

```powershell
# Dịch vụ có đang chạy không (không cần khoá). Gõ curl.exe, vì "curl" trong PowerShell là một lệnh khác
curl.exe http://127.0.0.1:8090/api/v1/health
# Tạo cuộc trò chuyện. -X POST = gửi dữ liệu lên; -H = thêm header (khoá, kiểu dữ liệu);
# --data-binary "@tệp" = gửi nguyên văn nội dung tệp, không đổi mã chữ
curl.exe -X POST http://127.0.0.1:8090/api/v1/conversations -H "Authorization: Bearer <RAG_API_KEY>" -H "Content-Type: application/json; charset=utf-8" --data-binary "@tao_cuoc.json"
# -> chép "id" trong kết quả thay vào <id> ở lệnh dưới
# -N: in từng sự kiện ngay khi nhận (không gom đệm) khi stream
curl.exe -N -X POST http://127.0.0.1:8090/api/v1/conversations/<id>/messages -H "Authorization: Bearer <RAG_API_KEY>" -H "Content-Type: application/json; charset=utf-8" --data-binary "@cau_hoi.json"
```

Trên Linux (`curl` thường) có thể ghi thẳng JSON trong dấu nháy đơn: `-d '{"user_id": "quan.nd", "question": "..."}'`.

#### C# (.NET 6+)

```csharp
using System.Net.Http.Json;
using System.Text.Json;

var http = new HttpClient { BaseAddress = new Uri("http://127.0.0.1:8090/api/v1/"), Timeout = TimeSpan.FromMinutes(5) };
http.DefaultRequestHeaders.Add("Authorization", "Bearer <RAG_API_KEY>");
const string uid = "quan.nd";

// 1. Tạo cuộc trò chuyện
var conv = await (await http.PostAsJsonAsync("conversations", new { user_id = uid, title = "Thử C#" }))
                 .Content.ReadFromJsonAsync<JsonElement>();
string id = conv.GetProperty("id").GetString()!;

// 2. Hỏi (chờ xong)
var resp = await http.PostAsJsonAsync($"conversations/{id}/messages",
                 new { user_id = uid, question = "Tuần trước trạm nào có tỉ lệ NG cao nhất?" });
if ((int)resp.StatusCode == 410) { /* hết hạn -> tạo cuộc mới rồi hỏi lại */ }
resp.EnsureSuccessStatusCode();
var ans = await resp.Content.ReadFromJsonAsync<JsonElement>();
Console.WriteLine(ans.GetProperty("answer").GetString());
foreach (var s in ans.GetProperty("sources").EnumerateArray())
    if (s.GetProperty("cited").GetBoolean())
        Console.WriteLine($"[{s.GetProperty("n")}] " + (s.GetProperty("type").GetString() == "document"
            ? s.GetProperty("file").GetString() : "CSDL " + s.GetProperty("database").GetString()));

// 3. Hỏi tiếp, stream (Server-Sent Events)
var req = new HttpRequestMessage(HttpMethod.Post, $"conversations/{id}/messages")
{ Content = JsonContent.Create(new { user_id = uid, question = "Lỗi ở trạm đó chủ yếu là gì?", stream = true }) };
using var sresp = await http.SendAsync(req, HttpCompletionOption.ResponseHeadersRead);
sresp.EnsureSuccessStatusCode();                         // 404/403/410 trả trước khi stream
using var reader = new StreamReader(await sresp.Content.ReadAsStreamAsync());
string? ev = null, line;
while ((line = await reader.ReadLineAsync()) != null)
{
    if (line.StartsWith("event: ")) ev = line[7..];
    else if (line.StartsWith("data: "))
    {
        var data = JsonDocument.Parse(line[6..]).RootElement;
        if (ev == "delta") Console.Write(data.GetProperty("text").GetString());
        else if (ev == "done") Console.WriteLine($"\n(lượt {data.GetProperty("turn")})");
        else if (ev == "error") Console.WriteLine($"\nLỗi: {data.GetProperty("detail")}");
    }
}

// 4. Danh sách cuộc trò chuyện, đổi tiêu đề, vô hiệu hoá
var list = await http.GetFromJsonAsync<JsonElement>($"conversations?user_id={uid}&limit=10");
await http.PatchAsJsonAsync($"conversations/{id}", new { user_id = uid, title = "Tỉ lệ NG theo trạm" });
await http.PostAsJsonAsync($"conversations/{id}/disable", new { user_id = uid, reason = "Thử xong" });
```

#### API kiểu OpenAI (`/v1`) – cho thư viện/ứng dụng hỗ trợ OpenAI

Ngoài Open WebUI, mọi chương trình dùng được thư viện OpenAI đều gọi được chatbot qua `/v1` (model tên `chatbot`). Khác REST API: **không lưu** hội thoại, không có `sources` dạng JSON (nguồn nằm ở cuối câu trả lời), chương trình tự gửi lịch sử trong `messages`, luôn dùng `RAG_API_KEY` (kể cả chế độ `app_session`).

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8090/v1", api_key="<RAG_API_KEY>")   # khoá trống thì ghi "none"
r = client.chat.completions.create(
    model="chatbot",
    messages=[{"role": "user", "content": "Quy trình QT-IT-01 nói về việc gì?"}],
)
print(r.choices[0].message.content)

# Stream
for chunk in client.chat.completions.create(model="chatbot", stream=True,
                                            messages=[{"role": "user", "content": "Quy trình đó gồm những bước nào?"}]):
    print(chunk.choices[0].delta.content or "", end="", flush=True)
```

### 4.7. Open WebUI

Trong Open WebUI: **Admin Panel → Settings → Connections → OpenAI API**, thêm URL `http://<IP máy chatbot>:8090/v1`, Key = `RAG_API_KEY`. Chọn model **chatbot** khi trò chuyện.

- Open WebUI gửi kèm toàn bộ lịch sử, nên bộ nhớ hội thoại vẫn hoạt động (10 lượt gần nhất, không có tóm tắt). Phần "Nguồn" ở cuối câu trả lời cũ được tự bỏ trước khi đưa lại cho model.
- Yêu cầu phụ của Open WebUI (đặt tiêu đề, gợi ý thẻ – bắt đầu bằng `### Task:`) được chuyển thẳng cho Qwen4, không tìm tài liệu.
- Open WebUI tự lưu lịch sử của nó; `/v1` không lưu vào CSDL `Chatbot`.

---

## 5. App desktop

App desktop `D:\8. Project\Template-Windows-App-Python` (CSDL `LabelInspection` trên SQL Server của app, ví dụ `172.16.33.123`) có trang **Trò chuyện** gọi REST API của chatbot. Người dùng không đăng nhập lần hai, và **mỗi người chỉ thấy hội thoại của chính mình**.

### 5.1. Cách hoạt động

```
 App desktop (máy người dùng)                 Chatbot API (máy hỏi đáp)                SQL Server của app desktop
 ─────────────────────────────                ───────────────────────────              ──────────────────────────
 1. Đăng nhập → app tạo token ngẫu nhiên,
    lưu SHA-256(token) vào dbo.AuthSessions ─────────────────────────────────────────▶ AuthSessions.TokenHash
 2. Mở trang Trò chuyện, hỏi một câu
    Authorization: Bearer <token>  ──────────▶ 3. Băm SHA-256(token), tra:
                                                  phiên chưa thu hồi, chưa hết hạn,
                                                  tài khoản còn kích hoạt,
                                                  AuthVersion khớp  ─────────────────────▶ (EXEC procedure)         
                                               4. Biết UserId = U0001
                                                  → chủ cuộc trò chuyện = "app:U0001"
                          ◀────────────────── 5. Trả câu trả lời (stream)
```

- **Không ai giả danh được người khác bằng cách sửa `user_id`**: danh tính chỉ đến từ token.
- Hội thoại của người khác trả **404** (không phải 403) để không dò được mã nào tồn tại.
- Token sai, hết hạn, đã đăng xuất, tài khoản bị khoá hoặc đổi mật khẩu → **401**; app hiện "Hãy đăng xuất và đăng nhập lại".
- Chatbot nhớ kết quả tra token **60 giây** (`APP_AUTH_CACHE_SECONDS`), nên sau khi đăng xuất token cũ còn dùng được tối đa 60 giây.
- App luôn cấp token khi đăng nhập: tích "Ghi nhớ" → token 30 ngày, lưu (mã hoá) ra đĩa; không tích → token 1 ngày, chỉ giữ trong bộ nhớ, thoát app thì thu hồi.

### 5.2. Cấu hình chatbot

`.env` nhóm 10 + bắt buộc bật lưu hội thoại (nhóm 7):

```ini
CHAT_STORE_ENABLED=true
API_AUTH_MODE=app_session
APP_AUTH_SERVER=172.16.33.123           # ví dụ: IP SQL Server của app desktop
APP_AUTH_DB=LabelInspection
APP_AUTH_USER=chatbot_auth              # login riêng ở mục 5.4 (tạm thời có thể dùng login của app)
APP_AUTH_PASSWORD=<mật khẩu>
APP_AUTH_METHOD=procedure               # mặc định; cần tạo procedure trước (mục 5.4)
```

Kiểm tra: `chatbot check` → dòng "Xác thực app desktop" phải `[ OK ]` và ghi `cách tra=procedure`.

`APP_AUTH_METHOD=query` (SELECT thẳng bảng `AuthSessions` và `Users`) chỉ nên dùng tạm khi chưa nhờ được DBA tạo procedure.

### 5.3. Cấu hình app desktop

`.env` của app (`D:\8. Project\Template-Windows-App-Python\.env`):

```ini
CHATBOT_API_URL=http://127.0.0.1:8090    # chatbot chạy trên máy khác: http://<IP máy đó>:8090
```

Chuyển chatbot sang máy chủ khác thì chỉ cần sửa dòng này rồi mở lại app; hướng dẫn đầy đủ ở `Template-Windows-App-Python\docs\HUONG_DAN_CHATBOT.md`. Đóng gói exe cho máy khác thì đặt địa chỉ thật của máy chạy chatbot (không dùng `127.0.0.1`). App cần thư viện `markdown-it-py`, `mdit-py-plugins`, `mdurl` (đã có trong `requirements.txt` của app) để hiển thị câu trả lời có định dạng.

### 5.4. Tạo procedure tra token và login riêng `chatbot_auth`

Chatbot tra token bằng procedure `dbo.usp_Chatbot_ResolveSession` trong CSDL của app. Nhờ DBA chạy trên **SQL Server của app desktop** (không phải SQL Server của chatbot), theo thứ tự. Hai tệp đầu: mở bằng SSMS, chọn CSDL `LabelInspection`, sửa dòng `@DatabaseName` ở đầu tệp thành `N'LabelInspection'`, rồi F5.

1. `Template-Windows-App-Python\docs\database\40_table_app_schema_migrations.sql`: bảng ghi nhận script đã chạy.
2. `Template-Windows-App-Python\docs\database\41_proc_chatbot_resolve_session.sql`: tạo procedure `dbo.usp_Chatbot_ResolveSession` và role `role_chatbot_auth`.
3. (Khuyên dùng) Tạo login riêng cho chatbot. Login của app (`app_labelinspection`) đọc được toàn bộ bảng `Users` và ghi được `AuthSessions` – chatbot không cần nhiều quyền như vậy. Chạy `AI_chatbot\scripts\sql\03_app_auth_login.sql`: sửa 3 dòng ĐIỀN GIÁ TRỊ (`@AppDb`, `@Login`, `@Password` ≥ 12 ký tự). Bảng kiểm tra cuối: "chạy procedure" = 1, ba cột còn lại = 0.

Sau đó `.env` của chatbot: `APP_AUTH_USER=chatbot_auth`, `APP_AUTH_PASSWORD=<mật khẩu vừa đặt>`, `APP_AUTH_METHOD=procedure`, khởi động lại API rồi `chatbot check`. Bỏ qua bước 3 thì giữ nguyên login cũ, chỉ đổi `APP_AUTH_METHOD=procedure` (login đó phải có quyền EXECUTE). Đổi sang `procedure` **sau khi** bước 1–2 đã xong, nếu không mọi người sẽ gặp lỗi 503. Nên chạy thử cả 3 tệp trên một CSDL thử nghiệm trước.

### 5.5. Chế độ admin xem toàn bộ hội thoại (chỉ để kiểm thử)

Để người quản trị xem người khác đã hỏi gì, chatbot trả lời ra sao. **Mặc định tắt.**

```ini
CHAT_ADMIN_VIEW=true            # false = tắt hẳn (bắt buộc khi chạy thật)
CHAT_ADMIN_PRIVILEGES=Admin     # các quyền (cột Privilege của dbo.Users) được xem, cách nhau dấu phẩy
```

- Server quyết định: chỉ khi bật cờ **và** người gọi có quyền trong danh sách thì `GET /api/v1/me` trả `"admin_view": true`; ngược lại các endpoint admin trả 404.
- Trong app: thanh bên trang Trò chuyện hiện công tắc **"Xem tất cả (admin – kiểm thử)"** (chỉ với tài khoản Admin). Danh sách có tên chủ từng cuộc, kể cả cuộc đã lưu trữ.
- Hội thoại của người khác **chỉ xem**: không hỏi tiếp, không đổi tên, không lưu trữ (server cũng không có endpoint ghi cho admin).
- Mỗi lần xem ghi vào `logs\<ngày>\api.log` (mức WARNING): `ADMIN <UserId> (<email>) xem cuộc trò chuyện <id> của <chủ>`.
- Khi bật, lúc `chatbot api` khởi động có dòng cảnh báo "ADMIN XEM TOÀN BỘ: BẬT".

### 5.6. Xử lý lỗi phía app

| Hiện tượng trên app | Nguyên nhân / cách sửa |
| --- | --- |
| "Chưa cấu hình CHATBOT_API_URL" / "CHATBOT_API_URL không hợp lệ" | Thêm hoặc sửa `CHATBOT_API_URL` trong `.env` của app, mở lại app |
| "... có phản hồi nhưng không phải API Chatbot" | Sai cổng, hoặc máy đó đang chạy dịch vụ khác |
| "Máy chủ Chatbot chưa bật đăng nhập bằng tài khoản của app" | Đặt `API_AUTH_MODE=app_session` (mục 5.2), khởi động lại API |
| "Máy chủ Chatbot chưa bật lưu hội thoại" | Đặt `CHAT_STORE_ENABLED=true`, khởi động lại API |
| "Không kết nối được máy chủ Chatbot tại ..." | API chưa chạy, sai IP/cổng, hoặc tường lửa chặn (mục 6.5) |
| "Phiên đăng nhập này không có token" | Lúc đăng nhập không tạo được phiên (mất kết nối CSDL). Đăng xuất rồi đăng nhập lại |
| "Phiên đăng nhập đã hết hạn..." (401) | Đã đăng xuất ở nơi khác, đổi mật khẩu, hoặc phiên 1 ngày đã hết. Đăng nhập lại |
| "Chatbot tạm thời không phục vụ được" (503) | Chatbot không kết nối được SQL Server của app desktop (`APP_AUTH_SERVER`). Chạy `chatbot check` |
| "... chưa có procedure dbo.usp_Chatbot_ResolveSession" (503) | Chưa chạy bước 1–2 của mục 5.4 trên CSDL của app |
| "Login của chatbot chưa có quyền EXECUTE ..." (503) | Chạy bước 3 của mục 5.4, hoặc cấp quyền EXECUTE cho login đang dùng |
| "Chatbot gặp lỗi nội bộ" (500) | Xem `logs\<ngày>\api.log` trên máy chạy chatbot |

---

## 6. Triển khai và vận hành

### 6.1. Nên chạy chatbot ở đâu

| | Máy phát triển (laptop, RTX 2050 4 GB) | Máy Windows luôn bật (RTX 3060 12 GB) |
| --- | --- | --- |
| Luôn bật | ❌ gập nắp là ngủ, mọi người mất kết nối | ✅ |
| Cỡ embedding/rerank chạy được | 0.6B | 4B |
| Dùng khi | Giai đoạn 1: thử nghiệm, vài người | Giai đoạn 2: cả nhóm dùng |

### 6.2. Chuyển embedding hoặc rerank sang máy khác

Mỗi server chuyển riêng (mục 1.2, "Địa chỉ dịch vụ"):

1. **Máy mới:** Bước 4.2–4.3 (mục 2) với khối của server đó `"CHAY": True`, `CHO_MAY_KHAC_GOI: True`, mở tường lửa. Thiếu `CHO_MAY_KHAC_GOI: True` thì server chỉ nhận yêu cầu từ chính máy nó, chatbot ở máy khác bị từ chối kết nối.
2. **Máy cũ:** đặt `"CHAY": False` cho server đó, chạy `stop.py` rồi `start.py` (nếu còn server khác). Không tắt thì server cũ vẫn chiếm VRAM dù không ai gọi.
3. **`.env` của mọi máy chạy chatbot:** sửa `EMBED_URL` (hoặc `RERANK_URL`) sang IP máy mới; `EMBED_MODEL`/`RERANK_MODEL` ghi đúng `SIZE` máy mới. Mỗi máy đọc `.env` của riêng nó, sót máy nào thì máy đó vẫn gọi địa chỉ cũ.
4. **Đổi cỡ embedding** (ví dụ 0.6B → 4B) thì chạy `chatbot ingest`: vector hai cỡ có số chiều khác nhau, không so được với nhau, nên phải tạo lại vào collection mới. Cùng cỡ, hoặc chỉ chuyển rerank, thì không cần.

### 6.3. Chuyển cả chatbot API sang máy luôn bật

Khi nhiều người cùng dùng, chatbot nên chạy trên một máy Windows luôn bật (**máy hỏi đáp**, ví dụ `172.16.34.250`) thay vì laptop.

1. **Trên máy hỏi đáp mới**, làm lại mục 2 từ Bước 1 đến Bước 9 (môi trường ảo, `.env`, server model, script SQL, nạp tài liệu).
   - Server nào chạy ngay trên máy này thì `.env` trỏ `127.0.0.1`; server ở máy khác (ví dụ embedding ở máy Linux) thì trỏ IP máy đó.
   - Đừng chép nguyên `.env` từ laptop sang rồi dùng luôn: `127.0.0.1` luôn nghĩa là "chính máy này", nên cùng một dòng nhưng sang máy khác sẽ trỏ tới server khác.
2. **CSDL hội thoại** phải nằm trên một SQL Server luôn bật (SQL Express cài trên máy hỏi đáp, hoặc máy chủ SQL của công ty nếu DBA đồng ý): chạy `02_chat_db.sql` ở đó, đặt `CHAT_DB_SERVER` trong `.env`.
3. **CSDL nghiệp vụ** (`SQL_SERVER`, `SQL_DATABASES`): trỏ tới server thật khi sẵn sàng, chạy `01_readonly_user.sql` trên server đó, dùng `SQL_AUTH=sql`.
4. Mở tường lửa cổng 8090 (mục 6.5) để máy người dùng gọi vào được, đặt lịch tự chạy (mục 6.4) để máy khởi động lại thì chatbot tự lên.
5. App desktop: `CHATBOT_API_URL=http://<IP máy hỏi đáp>:8090` (ví dụ `http://172.16.34.250:8090`).

### 6.4. Tự chạy khi khởi động máy (Task Scheduler)

Làm trên máy hỏi đáp. Đường dẫn `D:\8. Project\AI_chatbot` trong bảng là ví dụ: thay bằng thư mục dự án trên máy đó.

Task Scheduler → **Create Task...** – tạo 2 task:

| Thẻ | Task "Chatbot model servers" | Task "Chatbot API" |
| --- | --- | --- |
| General | **Run whether user is logged on or not**; tích **Run with highest privileges** | Như bên trái |
| Triggers | **At startup**, Delay task for **30 seconds** | **At startup**, Delay task for **1 minute** (chờ mạng và model) |
| Actions – Program | `D:\8. Project\AI_chatbot\.venv\Scripts\python.exe` | `D:\8. Project\AI_chatbot\.venv\Scripts\chatbot.exe` |
| Actions – Arguments | `scripts\model_servers\start.py` | `api --host 0.0.0.0 --port 8090` |
| Actions – Start in | `D:\8. Project\AI_chatbot` | `D:\8. Project\AI_chatbot` |
| Settings | – | Bỏ tích "Stop the task if it runs longer than"; tích "If the task fails, restart every 1 minute" |

Nạp tài liệu hằng đêm: thêm task trigger **Daily** (ví dụ 2:00), Program `...\.venv\Scripts\chatbot.exe`, Arguments `ingest`. Lưu ý: với Qdrant chạy trong chatbot, `ingest` không chạy được khi `api` đang mở – dùng Qdrant server (mục 6.6) nếu muốn nạp tự động.

### 6.5. Tường lửa

Windows mặc định chặn mọi kết nối từ máy khác đi vào. Phải mở cổng trên **máy được gọi** (máy chạy API, máy chạy server model), không phải trên máy đi gọi. Chỉ dùng trên một máy thì bỏ qua mục này.

PowerShell **Run as administrator** trên máy tương ứng, chạy một lần (`172.16.0.0/16` là dải mạng ví dụ, thay bằng dải mạng nội bộ của bạn):

```powershell
# Máy chạy chatbot API: cho các máy 172.16.x.x gọi cổng 8090
New-NetFirewallRule -DisplayName "Chatbot API 8090" -Direction Inbound -Protocol TCP -LocalPort 8090 -RemoteAddress 172.16.0.0/16 -Action Allow
# Máy chạy giao diện web (nếu mở cho mạng)
New-NetFirewallRule -DisplayName "Chatbot UI 7860" -Direction Inbound -Protocol TCP -LocalPort 7860 -RemoteAddress 172.16.0.0/16 -Action Allow
# Máy chạy embedding/rerank có CHO_MAY_KHAC_GOI = True (chỉ mở cổng của server đang chạy)
New-NetFirewallRule -DisplayName "chatbot embed/rerank" -Direction Inbound -Protocol TCP -LocalPort 8001,8002 -Action Allow -Profile Domain,Private
```

### 6.6. Qdrant server (nhiều chương trình dùng chung)

Mặc định `QDRANT_URL` trống → Qdrant chạy trong chatbot, lưu tệp ở `data/qdrant`. Chế độ này có hai giới hạn:

- Chỉ một chương trình mở được một lúc (`ui`, `api`, `ingest` phải chạy lần lượt).
- Toàn bộ vector được nạp vào RAM và tìm bằng cách so từng vector, không có chỉ mục. Thư viện khuyên không dùng quá khoảng **20.000 đoạn**.

Dữ liệu lớn hoặc nhiều chương trình dùng chung thì chuyển sang **Qdrant server**:

- Trên máy Linux: dùng bộ docker compose ở mục 6.7 (chạy cả Qdrant lẫn embedding). Đây là cách đang dùng.
- Trên máy khác có Docker (chỉ cần Qdrant):
  ```powershell
  # -d                        chạy nền · --name qdrant: tên container, dùng khi xem log / dừng
  # --restart unless-stopped  tự chạy lại khi lỗi hoặc khi bật máy, trừ khi bạn chủ động dừng
  # -p 6333:6333              mở cổng 6333 của máy, nối vào cổng 6333 trong container
  # -e ...API_KEY=...         bắt buộc khoá; thiếu dòng này thì ai trong mạng cũng đọc, xoá được dữ liệu
  # -v qdrant_data:...        lưu vector ở vùng nhớ riêng của Docker, xoá container vẫn còn dữ liệu
  docker run -d --name qdrant --restart unless-stopped -p 6333:6333 `
    -e QDRANT__SERVICE__API_KEY=<khoá tự đặt> `
    -v qdrant_data:/qdrant/storage qdrant/qdrant
  ```

`.env` của chatbot: `QDRANT_URL=http://<IP máy chạy Qdrant>:6333`, `QDRANT_API_KEY=<khoá>`, rồi `chatbot ingest`. Dữ liệu trong `data/qdrant` không tự chuyển sang server; thư mục này vẫn giữ nguyên, để `QDRANT_URL` trống là quay về dùng nó.

### 6.7. Nạp hàng loạt: embedding và Qdrant trên máy Linux (Docker)

Một máy Linux chạy hai container: embedding (cổng 8001) và Qdrant (cổng 6333). **Máy nạp** đọc tệp, OCR, chia đoạn rồi gửi chữ sang máy chạy embedding để lấy vector, sau đó ghi vector vào máy chạy Qdrant. Bộ tệp: `deploy\linux_embedding\`.

Embedding chạy bằng **CPU** khi GPU của máy đó đang dành cho Qwen4, hoặc bằng **GPU** (nhanh hơn khoảng 100 lần) khi card còn trống. Đổi qua lại không phải nạp lại tài liệu.

**Hướng dẫn đầy đủ: [HUONG_DAN_EMBEDDING_LINUX.md](HUONG_DAN_EMBEDDING_LINUX.md)** – cài đặt từng bước, kiểm tra cấu hình hợp lệ, cách các máy phối hợp, chép tài liệu, vector hoá lần đầu, cập nhật khi có tài liệu mới/sửa/xoá, nạp tự động, vận hành, xử lý lỗi, và cách [nạp tạm toàn bộ trên máy Linux](HUONG_DAN_EMBEDDING_LINUX.md#16-nạp-tạm-toàn-bộ-trên-máy-linux) khi tạm tắt Qwen4.

### 6.8. Xem từng đoạn (chunk) khi Qdrant chạy trong Docker

`chatbot chunks "<tệp>"` (mục 7.2), tab **Dev › Chia đoạn** trên giao diện, hoặc dashboard `http://<IP máy chạy Qdrant>:6333/dashboard`. Chi tiết, kèm lệnh lọc trong tab Console: [HUONG_DAN_EMBEDDING_LINUX.md, mục 12](HUONG_DAN_EMBEDDING_LINUX.md#12-xem-từng-đoạn-chunk).

### 6.9. Nhật ký

Mỗi ngày một thư mục `logs\<năm-tháng-ngày>\`, ví dụ `logs\2026-12-18\`. Mỗi lệnh `chatbot` ghi vào tệp mang tên lệnh; chạy nhiều lần trong ngày thì ghi nối tiếp, mỗi lần mở đầu bằng dòng `========== chatbot <lệnh> | PID ... ==========` và kết thúc bằng `Kết thúc 'chatbot <lệnh>' sau N giây (mã thoát M)`. Màn hình in gì thì tệp có nấy, cộng thêm traceback chi tiết của lỗi.

**Lần chạy nào thiếu dòng `Kết thúc` là tiến trình đã chết đột ngột** (thư viện C làm sập, đóng cửa sổ, máy ngủ/tắt). Xem vài dòng cuối của lần chạy đó: nếu có `Windows fatal exception: ...` kèm chồng lời gọi (`File "...", line ...`) thì dòng `File` trên cùng cho biết sập ở thư viện nào (faulthandler, `src\chatbot\logfiles.py`).

| Tệp | Nội dung |
| --- | --- |
| `logs\<ngày>\ingest.log` | `chatbot ingest`: từng tệp, lỗi kèm traceback, tóm tắt cuối lượt (`Xong trong ...`) |
| `logs\<ngày>\api.log` | `chatbot api`: mọi yêu cầu, lỗi kèm traceback, các lần admin xem hội thoại. Chạy qua nửa đêm thì tự chuyển sang thư mục ngày mới |
| `logs\<ngày>\ui.log`, `chat.log`, `ask.log`, `check.log`... | Các lệnh khác (tên tệp = tên lệnh) |
| `logs\<ngày>\embed-server.log`, `rerank-server.log` | llama-server, nằm ở thư mục của ngày `start.py` khởi động nó; khởi động lại trong ngày thì ghi nối tiếp |
| `logs\embed-server.pid`, `logs\rerank-server.pid` | Số tiến trình của server để `stop.py` tắt (nằm ngoài thư mục ngày) |
| `data\traces.sqlite` | Chi tiết từng câu hỏi (câu viết lại, bảng rerank, SQL, thời gian) – xem bằng `chatbot traces` |

Thư mục ngày cũ hơn `LOG_KEEP_DAYS` ngày (`.env`, mặc định 30; `0` = giữ mãi) tự xoá mỗi khi chạy một lệnh `chatbot`. Các tệp kiểu cũ ngay trong `logs\` (`api.log`, `api.log.1`..., `embed-server.log`, `rerank-server.log`, `ingest.log`) không còn được ghi nữa, xoá tay được (giữ lại các tệp `.pid`).

### 6.10. Sao lưu

Cần sao lưu: `.env`, `config/`, `prompts/`, `eval/`, CSDL `Chatbot` (SSMS → Back Up). Không cần: `data/` (nạp lại được từ `Documents/`), `models/`, `tools/`, `.venv/` (tải/tạo lại được).

### 6.11. Qwen4 (Strata) trên máy Linux

Model trả lời Qwen4-35B-A3B chạy bằng Strata trên **máy chạy Qwen4** (Ubuntu), dưới systemd (user dịch vụ `aisvc`, thư mục `/opt/ai`). Bộ script quản trị viết bằng **Python** (không tham số dòng lệnh, cấu hình trong `config.py`): `deploy\linux_strata\`, chép sang máy Linux ở `~/chatbot-strata`.

**Hướng dẫn đầy đủ: [HUONG_DAN_STRATA_LINUX.md](HUONG_DAN_STRATA_LINUX.md)** – cài mới, chuyển từ bộ `.sh` cũ của dự án Qwen4, nối chatbot (`lan_on.py`, `chatbot_env.py`), API key, đổi cấu hình/cổng, benchmark, giám sát, xử lý lỗi. Đọc màn hình Monitor: [STRATA_MONITOR.md](STRATA_MONITOR.md).

Ba dòng `.env` của chatbot phải khớp với Strata:

| `.env` của máy chạy chatbot | Lấy ở máy chạy Qwen4 |
| --- | --- |
| `LLM_BASE_URL=http://<IP máy chạy Qwen4>:8068/v1` | IP máy (ví dụ `172.16.34.102`) + `STRATA_PORT` trong `/opt/ai/config/strata.conf` |
| `LLM_MODEL=qwen4-35b-a3b-balanced` | dòng `GET /v1/models OK ...` của `sudo python3 health.py` |
| `API_KEY=...` | `sudo python3 key_show.py` (đổi key bằng `key_new.py` thì phải sửa dòng này) |

Strata trả lời **một request mỗi lúc**: nhiều người hỏi cùng lúc thì xếp hàng. `restart.py`, `key_new.py`, `lan_on.py` ngắt câu trả lời đang chạy – làm lúc ít người dùng.

---

## 7. Tinh chỉnh chất lượng

### 7.1. Đánh giá

```powershell
chatbot eval                     # bộ câu hỏi eval/questions.yaml: tìm kiếm + trả lời, chấm tự động
chatbot eval --retrieval-only    # chỉ đo phần tìm kiếm (nhanh)
chatbot eval-chat                # bộ hội thoại nhiều lượt eval/conversations.yaml (bộ nhớ + SQL)
```

Mỗi câu in ra:

- **trước rerank**: đoạn của tệp đúng đứng thứ mấy trong 40 ứng viên (`-` = không tìm thấy → lỗi ở tìm kiếm/OCR/chia đoạn).
- **sau rerank**: thứ hạng trong các đoạn đưa cho Qwen4 (`-` = bị reranker loại → hạ `RERANK_MIN_SCORE`).
- **đủ ý**: câu trả lời có chứa các chuỗi `must_contain` không; **trích đúng tệp**: có trích nguồn thuộc tệp đúng không.

Kết quả chi tiết lưu ở `data/eval/<thời gian>.json`. Mỗi lần đổi model, cỡ đoạn, ngưỡng hay prompt: chạy lại và so sánh. Thêm câu mới bằng cách chép một khối trong tệp yaml và sửa. Năm câu hiện có còn quá ít để kết luận – nên bổ sung lên 100–150 câu.

Thông số nên chỉnh theo kết quả (trong `.env`): `CHUNK_MAX_TOKENS`, `EXCEL_ROWS_PER_CHUNK`, `RETRIEVE_TOP_K`, `RERANK_TOP_N`, `RERANK_MIN_SCORE`. Quy tắc trả lời: `prompts/system_vi.txt`.

### 7.2. Chia đoạn

Việc chia đoạn **không do AI làm**: chương trình chia tài liệu thành đoạn trước, model embedding chỉ biến từng đoạn thành vector, Qwen4 chỉ đọc các đoạn được tìm thấy. Chia đoạn tốt hay xấu quyết định model có "thấy" đúng thông tin không.

| Loại tệp | Cách chia | Tham số |
| --- | --- | --- |
| `.docx`, `.pdf` | Docling đọc cấu trúc → **HybridChunker**: cắt theo mục/tiêu đề; mục dài hơn `CHUNK_MAX_TOKENS` thì cắt nhỏ; mẩu ngắn liền nhau cùng tiêu đề thì gộp; gắn đường dẫn tiêu đề vào đầu đoạn | `CHUNK_MAX_TOKENS`, `CHUNK_TOKENIZER`, `PDF_OCR`, `PDF_OCR_ENGINE`, `OCR_LANGS` |
| `.xlsx`, `.xlsm` | Từng sheet → tìm dòng tiêu đề → mỗi dòng thành `Tên cột: giá trị` → gom `EXCEL_ROWS_PER_CHUNK` dòng/đoạn, tối đa `EXCEL_MAX_CHARS` ký tự; tên sheet + tiêu đề cột lặp lại ở đầu mỗi đoạn | `EXCEL_ROWS_PER_CHUNK`, `EXCEL_MAX_CHARS` |
| Mọi loại | Thêm dòng `Tài liệu: <tên tệp> (thư mục: ...)` vào đầu mỗi đoạn | – |

**Xem một tài liệu đã được chia ra sao:**

```powershell
chatbot chunks "AVPE-0008"                  # các đoạn ĐÃ NẠP của tệp có tên chứa "AVPE-0008"
chatbot chunks "AVPE-0008" --full           # in toàn văn từng đoạn
chatbot chunks "AIX"                        # nhiều tệp khớp -> bảng thống kê từng tệp
chatbot chunks ""                           # thống kê TẤT CẢ tệp
```

Mỗi đoạn in số token, số ký tự, tỉ lệ nhiễu và cảnh báo: `quá dài`, `rất ngắn` (< 40 token), `nghi rác OCR` (> 30% "từ" trông như rác), `trùng nội dung`. Báo cáo đầy đủ ở `data/debug/chunks_<tệp>.md`. Trên giao diện (`DEV_MODE=true`): tab **Dev › Chia đoạn**.

**Thử cách chia khác mà không ảnh hưởng dữ liệu đang dùng** (`--preview` không ghi Qdrant, không sửa `.env`):

```powershell
chatbot chunks "AVPE-0008" --preview --max-tokens 300    # thử đoạn nhỏ hơn
chatbot chunks "OT Plan tháng 12" --preview --rows 10    # thử 10 dòng Excel mỗi đoạn
chatbot chunks "ECR" --preview --ocr-engine rapidocr     # thử bộ OCR khác (chậm)
```

**Quy trình chỉnh:**

1. Tìm câu trả lời sai, chạy `chatbot search "câu hỏi" --all`. Đoạn chứa đáp án không có trong 40 ứng viên → lỗi chia đoạn/OCR, làm tiếp bước 2. Có nhưng bị reranker loại → mục 7.3.
2. `chatbot chunks "<tệp>"`: đáp án có nằm trọn một đoạn không, có bị cắt đôi, mất tiêu đề cột, sai chữ OCR không?
3. Thử bằng `--preview` theo bảng dưới.
4. Ghi giá trị mới vào `.env`, nạp lại: vài tệp `chatbot ingest --match "<tệp>" --force`; mọi tệp `chatbot ingest --rebuild`.
5. Chạy lại `chatbot eval`.

| Hiện tượng | Cách chỉnh |
| --- | --- |
| Đoạn quá dài, gộp nhiều mục; câu trả lời lẫn ý | Giảm `CHUNK_MAX_TOKENS` (384, 256) |
| Nhiều đoạn rất ngắn, chỉ có tiêu đề | Tăng `CHUNK_MAX_TOKENS` (768) |
| Excel: tìm đúng tệp nhưng đọc sai dòng / cộng sai | Giảm `EXCEL_ROWS_PER_CHUNK` (10) |
| Excel: bảng nhiều cột, đoạn bị cắt "…" | Tăng `EXCEL_MAX_CHARS` (giữ đoạn < `CONTEXT` của server embedding, 4096 token) |
| Excel: tên cột sai ("Cột 3") | Dòng tiêu đề không được nhận ra: xem `data/converted/<tệp>.md`, sửa tệp gốc cho tiêu đề nằm trên một dòng |
| `nghi rác OCR`, mất dấu tiếng Việt | Thử `--ocr-engine` khác; tốt nhất dùng bản Word/PDF gốc thay cho bản scan |
| PDF có lớp chữ nhưng ra chữ lỗi | Thử `PDF_OCR=false` |

Bộ OCR (`PDF_OCR_ENGINE`): `easyocr` (mặc định) giữ dấu tiếng Việt tốt, đôi khi nhầm `0`→`o`, ~25 giây/trang; `rapidocr` mất nhiều dấu, số liệu tốt hơn, ~60 giây/trang.

#### Đọc PDF/OCR bằng GPU (cài torch bản GPU)

**Vì sao mặc định chạy CPU.** Đọc PDF dùng ba model chạy bằng thư viện **torch**: model nhận bố cục trang, model nhận cấu trúc bảng (của Docling) và EasyOCR. `pip install -r requirements.txt` lấy torch từ kho PyPI, mà bản torch Windows trên PyPI **chỉ có CPU** (`torch.__version__` = `2.15.0+cpu`). Vì vậy dù máy có card NVIDIA, OCR vẫn chạy CPU: đo trên laptop, PDF scan 14 trang mất ~5,6 phút.

Muốn dùng GPU thì thay torch bằng bản GPU (do PyTorch phát hành ở kho riêng `download.pytorch.org`) rồi đặt `PDF_DEVICE=cuda`.

**Điều kiện:**

| Cần | Kiểm tra |
| --- | --- |
| Card **NVIDIA** (bản GPU của torch dùng CUDA; card AMD/Intel không dùng được) | `nvidia-smi` chạy được |
| Driver hỗ trợ **CUDA 13.2 trở lên** (bản torch dưới đây là `cu132`) | `nvidia-smi`, góc trên bên phải: `CUDA Version` (hoặc `CUDA UMD Version`) ≥ 13.2. Laptop hiện tại: driver 610.60, CUDA 13.3 – đạt. Thấp hơn thì cập nhật driver NVIDIA, **hoặc** cài torch nhánh CUDA thấp hơn hợp với driver: driver 560.x (CUDA 12.6 – trường hợp thật ở mục "VRAM khi đọc PDF bằng GPU" dưới đây) → thay `cu132` bằng `cu126` ở bước 2 |
| VRAM còn trống | Ba model đọc PDF cần thêm vài GB VRAM (chưa đo trên máy dự án). Laptop 4 GB đang để ~2,8 GB cho hai server embedding/rerank → **không đủ chạy cùng lúc**: khi nạp hãy cho hai server dùng `GPU_LAYERS = 0` hoặc `"cpu"` (mục 2, "Chạy embedding/rerank bằng GPU hay CPU"), hoặc nạp trên máy có GPU lớn hơn |
| Ổ đĩa | Bản GPU tải ~2,1 GB, chiếm ~5 GB sau khi cài |

**Các bước** (PowerShell, tại thư mục dự án):

1. **Tắt mọi chương trình chatbot đang chạy** trên máy (`chatbot ui`, `chatbot api`, `chatbot ingest`, task trong Task Scheduler). Windows khoá tệp thư viện đang dùng, không tắt thì gỡ torch sẽ lỗi "Access is denied".
2. Gỡ torch bản CPU rồi cài bản GPU:

   ```powershell
   # Gỡ bản CPU trước: để nguyên thì pip thấy "đã cài" và bỏ qua bản GPU. -y = không hỏi lại
   .\.venv\Scripts\pip uninstall -y torch torchvision
   # Cài bản GPU từ kho riêng của PyTorch (từng phần của lệnh: bảng dưới)
   .\.venv\Scripts\pip install torch==2.15.0 torchvision --index-url https://download.pytorch.org/whl/cu132
   ```

   | Phần lệnh | Ý nghĩa |
   | --- | --- |
   | `uninstall -y torch torchvision` | Gỡ bản CPU. Không gỡ thì pip thấy "đã có torch 2.15.0" và **bỏ qua**, không cài bản GPU |
   | `torch==2.15.0` | Đúng phiên bản đang dùng (Docling đã chạy ổn với bản này) |
   | `torchvision` | Thư viện ảnh đi kèm torch, phải cùng loại (cùng là bản GPU) |
   | `--index-url .../whl/cu132` | Lấy từ kho của PyTorch, nhánh **CUDA 13.2** (`cu132`). Bản `+cu132` có sẵn thư viện CUDA bên trong, **không cần cài CUDA Toolkit** – chỉ cần driver |

   pip có thể báo cài `torchvision 0.29.1` (bản CPU cũ là 0.29.2): bình thường, kho GPU chưa có 0.29.2.
3. Kiểm tra:

   ```powershell
   .\.venv\Scripts\python -c "import torch; print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0))"
   ```

   Đúng: `2.15.0+cu132 True NVIDIA GeForce RTX ...`. Thấy `+cpu` là vẫn bản CPU (làm lại bước 2); thấy `False` là driver cũ hoặc không có card NVIDIA.
4. Mở `.env`, nhóm đọc tài liệu, đặt:

   ```ini
   PDF_DEVICE=cuda
   ```

   `cpu` = luôn CPU (mặc định) · `cuda` = GPU NVIDIA · `auto` = có GPU thì dùng, không thì CPU.
5. Thử với một PDF scan rồi so thời gian với CPU (~25 giây/trang):

   ```powershell
   # --match = chỉ nạp tệp có đường dẫn chứa chuỗi này; --force = nạp lại dù tệp không đổi
   # (bình thường tệp đã nạp sẽ được bỏ qua, không đo được thời gian)
   chatbot ingest --match "ECR2609017 scan" --force
   ```

   Log có dòng `Đọc PDF/OCR bằng GPU: NVIDIA ...`; trong lúc chạy, `nvidia-smi` thấy `python.exe` dùng VRAM. `chatbot check` có thêm dòng `[ OK ] Đọc PDF/OCR bằng GPU (PDF_DEVICE=cuda): {'torch': ..., 'gpu': ..., 'VRAM trống': ...}` (`[LỖI]` = torch không dùng được GPU, ingest sẽ chạy CPU). Task Manager mặc định không vẽ tải CUDA: bấm chữ **3D** ở một ô biểu đồ GPU, đổi sang **Cuda** (hoặc **Compute_0**).

**Lưu ý:**

- Đặt `PDF_DEVICE=cuda` mà torch vẫn là bản CPU (hoặc driver không nhận card) thì chương trình **không lỗi**: in cảnh báo `PDF_DEVICE=cuda nhưng torch không dùng được GPU ... -> đọc PDF bằng CPU` và chạy CPU như cũ.
- Chỉ `easyocr` (và model bố cục/bảng) dùng GPU qua torch. `PDF_OCR_ENGINE=rapidocr` chạy bằng thư viện khác, vẫn là CPU.
- **VRAM:** Task Manager báo card đầy (ví dụ 12/12 GB) khi nạp bằng GPU → xem mục "VRAM khi đọc PDF bằng GPU" ngay dưới.
- Kết quả chữ đọc được như nhau (cùng model), **không cần nạp lại** các tệp đã nạp bằng CPU.
- Chỉ ảnh hưởng `chatbot ingest`. Hỏi đáp (`chatbot ui/api`) không dùng torch nặng, không nhanh hơn.
- **Sau khi chạy lại `pip install -r requirements.txt`** (máy mới, cập nhật thư viện): pip giữ nguyên torch GPU nếu Docling không đòi bản torch mới hơn. Nếu Docling cần torch mới, pip sẽ cài bản CPU từ PyPI → mất GPU. Luôn chạy lại lệnh kiểm tra ở bước 3; nếu thành `+cpu` thì làm lại bước 2 với phiên bản mới (tra lệnh đúng ở https://pytorch.org/get-started/locally/ – chọn Windows, Pip, CUDA).
- **Quay lại CPU:** đặt `PDF_DEVICE=cpu` là đủ (giữ torch GPU cũng không sao). Muốn gỡ hẳn bản GPU cho nhẹ máy:

  ```powershell
  # Gỡ bản GPU
  .\.venv\Scripts\pip uninstall -y torch torchvision
  # Cài lại đúng phiên bản đó từ kho bản CPU (đuôi /cpu)
  .\.venv\Scripts\pip install torch==2.15.0 torchvision --index-url https://download.pytorch.org/whl/cpu
  ```

#### VRAM khi đọc PDF bằng GPU

**Vì sao VRAM tăng cao.** Ba lý do cộng lại:

1. **EasyOCR là phần nặng nhất.** Docling cho EasyOCR dò chữ trên ảnh CẢ TRANG ở 216 dpi (A4 ≈ 1.800×2.500 điểm ảnh). Bộ dò chữ CRAFT (mạng VGG16) xử lý ảnh cỡ đó ở độ phân giải đầy đủ nên cần vài GB một lúc. Model bố cục/bảng chỉ chạy ảnh ~640 điểm ảnh, nhẹ hơn nhiều.
2. **PyTorch GIỮ VRAM đã xin** (bộ nhớ đệm) để dùng lần sau, không trả cho driver. Trang PDF mỗi trang một cỡ ảnh → các khối đã giữ không vừa trang sau → xin thêm → phần giữ phình dần.
3. **Driver NVIDIA trên Windows cho tràn sang RAM máy** ("Shared GPU memory" trong Task Manager) thay vì báo hết bộ nhớ → chương trình không lỗi, nhưng card báo đầy và mọi thứ dùng GPU (kể cả server rerank `llama-server` trên cùng card) chậm hẳn.

**Chương trình xử lý thế nào** (`src\chatbot\ingest\convert.py`: `release_gpu_memory`, `_limit_gpu_memory`):

- Sau **mỗi tệp**, tiến trình đọc tài liệu trả phần VRAM đang giữ mà không dùng cho driver, rồi ghi một dòng đo vào `logs\<ngày>\ingest.log` (màn hình cũng in):

  ```
  VRAM sau "<tệp>": đỉnh dùng X GB, đỉnh giữ Y GB -> trả lại, còn giữ Z GB · RAM tiến trình R GB
  ```

  | Chỉ số | Nghĩa |
  | --- | --- |
  | đỉnh dùng | Lúc cao nhất các model **thật sự cần** khi đọc tệp này |
  | đỉnh giữ | Lúc cao nhất PyTorch **đã xin** của card (gồm phần đệm) – con số Task Manager thấy |
  | còn giữ | Sau khi trả: ≈ dung lượng model nạp sẵn để đọc tệp sau |
  | RAM tiến trình | RAM của tiến trình đọc tài liệu (`python.exe` con) |

  "Đỉnh giữ" lớn hơn nhiều "đỉnh dùng" = VRAM bị **giữ thừa**, không phải model cần. Hết lượt nạp, tiến trình con thoát → trả toàn bộ VRAM.
- `PDF_GPU_MAX_GB` trong `.env` (mặc định `0` = không giới hạn): **trần VRAM** cho việc đọc PDF, giới hạn cả LÚC ĐANG đọc một tệp (bước trên chỉ trả giữa các tệp). Chạm trần thì PyTorch tự trả phần đệm rồi chạy tiếp; chỉ khi một trang thật sự cần nhiều hơn trần mới hết bộ nhớ – Docling bỏ trang đó, log có `Docling báo partial_success – có trang bị bỏ` → nâng trần rồi `chatbot ingest --match "<tệp>" --force`.
- **Chọn trần:** "đỉnh dùng" LỚN NHẤT trong log (của nhiều tệp, không phải một) **+ 1–2 GB**, và chừa đủ chỗ cho `llama-server` nếu card còn chạy rerank/embedding.
- **Xem tiến trình nào giữ VRAM:** Task Manager › tab **Details** › chuột phải tiêu đề cột › *Select columns* › tích **Dedicated GPU memory**. (`nvidia-smi` trên Windows thường ghi `N/A` cho từng tiến trình.) Biểu đồ GPU ở tab *Performance* mặc định không vẽ tải CUDA: bấm chữ **3D** ở một ô, đổi sang **Cuda**.

**Ví dụ thực tế – máy nạp có card RTX 3060 12 GB, ngày 18–23/12/2026:**

1. **Cài nhầm bản torch so với driver.** Máy cài `torch 2.15.0+cu132` (cần driver CUDA 13.x) trong khi driver là **560.94** (Task Manager ghi `32.0.15.6094`, hỗ trợ tới **CUDA 12.6**). Hậu quả:
   - Với `PDF_DEVICE=cpu`, `chatbot ingest` vẫn **tự thoát không báo gì** ở PDF đầu tiên. Log (faulthandler) dừng ở `torch\cuda\graphs.py ... is_current_stream_capturing` ← `transformers ... rt_detr_v2`; Event Viewer ghi DLL lỗi `torch\lib\c10_cuda.dll`, mã `0xc0000005`. Đã sửa trong code: CPU mode thì giấu GPU khỏi torch (`_keep_torch_off_gpu` trong `convert.py`) – xem thêm mục 12.
   - Với `PDF_DEVICE=cuda`, torch không dùng được GPU → chạy CPU, Task Manager thấy CPU 100%, GPU 0%.

   Cách sửa: cài torch nhánh hợp với driver: `pip install torch==2.15.0 torchvision --index-url https://download.pytorch.org/whl/cu126` (bước 2 ở trên, thay `cu132` bằng `cu126`). `chatbot check` phải ra `[ OK ] Đọc PDF/OCR bằng GPU ...`.
2. **Bật GPU (`PDF_DEVICE=cuda`) → Task Manager báo VRAM 12/12 GB** khi nạp nhiều tệp.
3. **Đo bằng một tệp** (`chatbot ingest --match "AVPE-0016" --force`), log thật:

   ```
   10:12:20 INFO    chatbot.ingest.convert: Đọc PDF/OCR bằng GPU: NVIDIA GeForce RTX 3060 (12.0 GB VRAM)
   10:12:51 INFO    chatbot.ingest.convert: QMS Document/ISO Document/AVPE/AVPE-0016 V2.02 DRAWING SPRING OF PTCA GW - SPRING STRETCHING PROCESS.pdf: 9 đoạn (OCR)
   10:12:51 INFO    chatbot.ingest.convert: VRAM sau "QMS Document/ISO Document/AVPE/AVPE-0016 V2.02 DRAWING SPRING OF PTCA GW - SPRING STRETCHING PROCESS.pdf": đỉnh dùng 3.0 GB, đỉnh giữ 7.7 GB -> trả lại, còn giữ 0.5 GB · RAM tiến trình 2.1 GB
   ```

4. **Đọc kết quả:** model chỉ cần **3,0 GB**, nhưng PyTorch giữ **7,7 GB** → **4,7 GB là đệm thừa**, chỉ trong MỘT tệp. Bản cũ (trước 18/12) không trả VRAM giữa các tệp, tiến trình đọc tài liệu chạy suốt lượt nạp → phần giữ leo tới đầy card. Kết luận: VRAM đầy là do **giữ VRAM**, không phải model cần chừng đó.
5. **Cấu hình chọn lúc đầu:** `PDF_GPU_MAX_GB=5` (3,0 GB đo được + ~2 GB dư cho trang ảnh lớn hơn, vì mới đo một tệp). Khi có số đo của nhiều tệp: "đỉnh dùng" lớn nhất vượt 4 GB thì nâng trần = số đó + ~1 GB.
6. **Đo lại trên 64 tệp (23/12/2026):** lượt nạp này chạy **không có trần**. "Đỉnh dùng" lớn nhất là **4,7 GB**, nhưng "đỉnh giữ" lên tới **22,1 GB** trên card 12 GB (phần vượt tràn sang RAM máy), và tiến trình chết giữa chừng ở tệp thứ 600 mà không ghi lỗi nào. Chưa chứng minh được tràn VRAM là nguyên nhân, nhưng đó là dấu hiệu bất thường rõ nhất trong log.

   → Đặt **`PDF_GPU_MAX_GB=6`** trong `.env` của máy nạp (4,7 GB + ~1 GB dư). Card 12 GB − 6 GB vẫn đủ chỗ cho server rerank 4B (~5 GB). Kiểm tra trần đã có tác dụng: "đỉnh giữ" trong các dòng `VRAM sau` không còn vượt 6 GB.

Hai cảnh báo cùng lúc trong log ví dụ (`MatchingPostProcessor: 1 of 84 pdf cells matched neither a row nor a column band ... dropped from the table`) **không liên quan GPU**: chạy CPU cũng ra y hệt – vài ô chữ trong bảng của bản vẽ không khớp hàng/cột nào nên bị bỏ (xem mục 12.1).

> Đổi `CHUNK_MAX_TOKENS` phải nạp lại mới có tác dụng. Đổi `CHUNK_TOKENIZER` hoặc model embedding thì phải `--rebuild`.

### 7.3. Tìm kiếm và rerank

Mỗi câu hỏi: tìm kết hợp (vector + BM25, gộp RRF) lấy `RETRIEVE_TOP_K` = 40 ứng viên → reranker chấm 0–1 → giữ tối đa `RERANK_TOP_N` = 6 đoạn có điểm ≥ `RERANK_MIN_SCORE` = 0,3 → đưa cho Qwen4.

```powershell
# Chỉ tìm đoạn tài liệu, không gọi Qwen4 viết câu trả lời.
# --all = in cả các đoạn bị loại, kèm điểm và lý do, để biết vì sao một đoạn không được dùng
chatbot search "Áp suất khí nén cho máy coating" --all
```

| Cột | Nghĩa |
| --- | --- |
| `RRF` | Thứ hạng **trước** rerank |
| `rerank` | Điểm reranker 0–1 |
| `trạng thái` | `chọn`; `loại: dưới ngưỡng 0.3`; `loại: ngoài top 6` |
| tệp / vị trí / `#` | Tệp, trang/sheet, số thứ tự đoạn (xem toàn văn bằng `chatbot chunks`) |

| Thấy gì | Chỉnh |
| --- | --- |
| Đoạn đúng **không có** trong 40 ứng viên | Mục 7.2; tăng `RETRIEVE_TOP_K` (60) |
| Đoạn đúng `loại: dưới ngưỡng` | Hạ `RERANK_MIN_SCORE` (0,2); thử reranker 4B trên máy có GPU ≥ 8 GB (`RERANK_URL` trỏ sang máy đó) |
| Đoạn đúng `loại: ngoài top N` | Tăng `RERANK_TOP_N` (8–10) |
| Đoạn `chọn` nhưng không liên quan, điểm sát ngưỡng | Tăng `RERANK_MIN_SCORE` |

Trên giao diện (`DEV_MODE=true`): tab **Dev › Tìm kiếm & rerank** và mục **Chi tiết (dev)** dưới mỗi câu trả lời. Mọi lượt hỏi đều lưu bảng này trong trace: `chatbot traces --show <số>`.

### 7.4. Nạp mã nguồn dự án

Cho chatbot đọc mã nguồn (Python, C#, SQL, JS/TS...) và tài liệu kỹ thuật dạng văn bản (README `.md`, `.txt`, cấu hình `.json/.yaml`) để hỏi về các dự án phần mềm: "hàm nào ghi log ra tệp?", "API đăng nhập kiểm tra token thế nào?", "bảng Messages có những cột gì?". Mã: `src\chatbot\ingest\code.py`.

**Bật:**

1. `.env` trên máy nạp: `CODE_ENABLED=true` (các khoá `CODE_*` khác để mặc định là được, xem `.env.example`).
2. Chép mã nguồn vào `Documents`, mỗi dự án một thư mục, ví dụ `Documents\Source Code\LabelInspection\...`. Thư mục cấp 1 (`Source Code`) thành "phòng ban": hỏi riêng về code bằng `--dept "Source Code"`. Dùng robocopy để bỏ thư mục build/thư viện ngay khi chép:

   ```powershell
   robocopy "D:\Projects\LabelInspection" "Documents\Source Code\LabelInspection" /MIR /XD .git .vs bin obj node_modules .venv __pycache__ packages /XF *.env .env *.pfx *.snk
   ```

   `/MIR` = đồng bộ (tệp xoá ở nguồn cũng bị xoá ở đích – chatbot tự xoá khỏi Qdrant lần nạp sau); `/XD` = bỏ thư mục; `/XF` = bỏ tệp.
3. **Kiểm tra bí mật trước khi nạp** (mục "Bí mật" dưới đây), rồi chạy `chatbot ingest`. Xem thử cách chia: `chatbot chunks "LabelInspection/Program.cs"`.

**Cách chia đoạn:** giữ nguyên thụt lề; mỗi đoạn tối đa `CODE_MAX_CHARS` ký tự (mặc định 2500 ≈ 700 token), ưu tiên cắt ngay trước một định nghĩa (`def`, `class`, `function`, `public ...`, `CREATE PROCEDURE`..., tiêu đề `#` của Markdown) kèm decorator/attribute/chú thích ngay trên nó. Dòng đầu mỗi đoạn ghi ngữ cảnh, ví dụ `Mã nguồn Python – dòng 115-164 – trong: class DocumentWorker` / `Định nghĩa: def convert, def close` → đoạn giữa một lớp vẫn biết thuộc lớp nào; trích dẫn ghi "dòng 115-164". Tìm theo từ khoá tách được tên `CamelCase` và `snake_case` (hỏi "worker" khớp `DocumentWorker`).

**Tự bỏ qua:** thư mục `CODE_EXCLUDE_DIRS` (`.git`, `bin`, `obj`, `node_modules`, `.venv`...), tệp khớp `CODE_EXCLUDE_FILES` (`*.min.js`, `*.Designer.cs`, `*.lock`, `*secret*`, `.env*`...), tệp lớn hơn `CODE_MAX_FILE_KB` (500 KB), tệp nhị phân, tệp nén một dòng (minified). Tệp bị bỏ qua vì lớn/nhị phân vẫn ghi vào sổ với 0 đoạn (`chatbot status`), có cảnh báo trong `logs\<ngày>\ingest.log`.

**Bí mật – đọc kỹ.** Mọi đoạn đã nạp đều có thể bị chatbot **trích nguyên văn cho bất kỳ ai hỏi** (mọi người dùng chung một kho tài liệu). Trước khi nạp, chương trình tự che:

| Dạng | Thành |
| --- | --- |
| `password = "abc"`, `"ApiKey": "abc"`, `token: 'abc'`, `client_secret: str = "abc"` | giá trị → `"***"` |
| Chuỗi kết nối `...;Password=abc;...`, `Pwd=abc` | `Password=***` |
| Tệp cấu hình (`.json/.yaml/.ini/.config/.xml/.txt`): `password: abc` | `password: ***` |
| Khối `-----BEGIN ... PRIVATE KEY-----` | `[ĐÃ CHE KHOÁ RIÊNG]` |

Đây chỉ là **lưới an toàn**, không bắt được mọi kiểu (ví dụ mật khẩu gán vào biến tên lạ, khoá viết liền trong URL). Vẫn phải: không chép `.env`, chứng chỉ, tệp chứa mật khẩu thật vào `Documents`; kiểm tra lại bằng `chatbot chunks "<tệp cấu hình>" --full`. Mã nguồn bí mật của phòng ban khác → cân nhắc chưa nạp (chatbot chưa phân quyền theo tài liệu).

**Tắt lại:** `CODE_ENABLED=false` rồi `chatbot ingest` → các đoạn mã đã nạp tự bị xoá khỏi Qdrant (coi như tệp đã bị xoá).

---

## 8. Bộ nhớ hội thoại

### 8.1. Cách hoạt động

Ví dụ: lượt 1 hỏi "Nguyễn Đức Quân là ai?", lượt 2 hỏi "Thời gian OT của anh ấy còn lại bao nhiêu?".

1. **Viết lại câu hỏi.** Tìm tài liệu chỉ nhìn câu hỏi; "OT của anh ấy" không có tên người nên sẽ tìm sai. Qwen4 đọc lịch sử và viết lại thành *"Thời gian OT của Nguyễn Đức Quân còn lại bao nhiêu?"* rồi mới tìm (prompt `prompts/rewrite_vi.txt`, tốn thêm ~0,5–1 giây).
2. **Gửi kèm lịch sử.** Khi trả lời, Qwen4 nhận các lượt gần nhất (đã bỏ phần nguồn và số [n] cũ). Số liệu vẫn phải lấy từ NGUỒN của lượt hiện tại.
3. **Chú thích câu SQL của lượt trước.** Câu trả lời cũ có số liệu từ CSDL được gắn "(Số liệu ... lấy bằng run_sql – CSDL X: SELECT ...)". Thiếu chú thích này model sẽ thấy lượt trước "có số mà không cần công cụ" và **bịa số** cho câu tiếp theo thay vì tra lại.

### 8.2. Nhớ bao nhiêu

- **Có lưu SQL Server** (giao diện web, `chatbot chat --user`, REST API, app desktop): model nhận **10 lượt gần nhất nguyên văn** + **một bản tóm tắt** các lượt cũ hơn (tự cập nhật nền, giữ tên người, mã tài liệu/máy/trạm, ngày tháng, con số kết luận – prompt `prompts/summary_vi.txt`). Hội thoại dài bao nhiêu thì prompt vẫn gọn.
- **Không lưu** (Open WebUI, `chatbot chat` không có `--user`): chỉ 10 lượt gần nhất, không tóm tắt.
- Mỗi câu trả lời cũ cắt còn `MEMORY_MAX_ANSWER_CHARS` ký tự. 10 lượt + tóm tắt ≈ 6–8 nghìn token, nhỏ so với 64K token của Qwen4.

| Cấu hình | Ý nghĩa |
| --- | --- |
| `MEMORY_MAX_TURNS=10` | Số lượt gần nhất gửi nguyên văn. `0` = không nhớ |
| `MEMORY_MAX_ANSWER_CHARS=1500` | Độ dài tối đa mỗi câu trả lời cũ gửi kèm |
| `MEMORY_REWRITE=true` | Bật bước viết lại câu hỏi |
| `CHAT_SUMMARY_ENABLED=true` | Tóm tắt các lượt cũ (chỉ khi lưu SQL Server) |

### 8.3. Kiểm tra bộ nhớ

1. `chatbot chat --debug` (hoặc **Chi tiết (dev)** trên giao diện): dòng **"Câu hỏi để tìm"** là câu đã viết lại. "anh ấy" còn nguyên hoặc bị thay sai tên → có vấn đề.
2. `chatbot eval-chat`: chấm *viết lại đúng ngữ cảnh* (`rewrite_must_contain`), *đủ ý*, *trích đúng tệp*, *dùng SQL đúng lúc*. Thấy chatbot "quên" ở kiểu câu nào thì thêm một hội thoại như vậy vào `eval/conversations.yaml`.
3. `chatbot traces` liệt kê các lượt gần đây kèm câu viết lại.

| Hiện tượng | Cách chỉnh |
| --- | --- |
| "anh ấy / máy đó" không được thay, hoặc thay sai | Thêm quy tắc/ví dụ vào `prompts/rewrite_vi.txt` |
| Quên chuyện ở lượt xa | Tăng `MEMORY_MAX_TURNS` |
| Đổi chủ đề mà vẫn kéo chủ đề cũ vào | Thêm ví dụ "chủ đề mới → giữ nguyên" vào `rewrite_vi.txt`; hướng dẫn người dùng tạo cuộc trò chuyện mới |
| Viết lại đúng nhưng trả lời sai | Không phải lỗi bộ nhớ: xem tìm kiếm (mục 7.3) hoặc SQL (mục 10) |

---

## 9. Lưu hội thoại

### 9.1. Dữ liệu được lưu

CSDL `Chatbot` (tạo bằng `02_chat_db.sql`), schema `chat`:

| Bảng | Nội dung |
| --- | --- |
| `chat.Conversations` | Mỗi dòng một cuộc trò chuyện: `Id` (GUID), `UserId`, `Channel` (ui/api/cli/desktop), `Title`, `Summary` (tóm tắt các lượt cũ), `SummarizedTurns`, `TurnCount`, `CreatedAt`, `LastActivityAt`, `IsActive`, `DisabledAt`, `DisabledReason` |
| `chat.Messages` | Mọi câu hỏi và câu trả lời theo lượt (`TurnNo`); cột `Meta` (JSON): nguồn, câu SQL đã chạy, cảnh báo, số trace |

Login `chatbot_app` chỉ có SELECT/INSERT/UPDATE trong schema `chat` và **bị DENY DELETE** → chương trình không thể xoá hội thoại, kể cả khi có lỗi.

### 9.2. Tóm tắt nền

Sau khi trả lời và lưu xong, một luồng nền kiểm tra: có lượt nào vừa rơi khỏi cửa sổ 10 lượt mà chưa được tóm tắt → gọi Qwen4 gộp *tóm tắt cũ + các lượt đó* thành tóm tắt mới (2–5 giây, người dùng không phải chờ). Tóm tắt lỗi thì lần sau làm lại; tin nhắn gốc vẫn nằm nguyên trong `chat.Messages`.

### 9.3. Hết hạn → vô hiệu hoá, không xoá

- `CHAT_RETENTION_DAYS=30` (`0` = không hết hạn). `CHAT_RETENTION_FROM=created` đếm từ lúc tạo; `last_activity` đếm từ lần nhắn cuối.
- Hết hạn: `IsActive = 0`, ghi `DisabledAt` và `DisabledReason`. Cuộc trò chuyện biến khỏi danh sách, hỏi tiếp bị từ chối (API trả 410). **Dữ liệu vẫn còn trong CSDL.**
- Việc quét chạy tự động tối đa mỗi giờ một lần (khi có người dùng) và kiểm tra ngay khi mở một cuộc trò chuyện.

### 9.4. Lệnh quản lý

```powershell
chatbot conversations --user quan.nd             # danh sách (thêm --all để thấy cả cuộc đã vô hiệu hoá)
chatbot conversations --show <id>                # tóm tắt + toàn bộ tin nhắn (--debug: kèm câu SQL)
chatbot conversations --disable <id> --reason "..."   # vô hiệu hoá tay
chatbot conversations --sweep                    # vô hiệu hoá ngay các cuộc quá hạn
chatbot chat --user quan.nd --continue           # hỏi tiếp cuộc gần nhất trong cửa sổ lệnh
```

Hội thoại của người dùng app desktop có `UserId` dạng `app:<UserId>` (ví dụ `chatbot conversations --user app:U0001`).

---

## 10. Tra cứu SQL Server

### 10.1. Cách hoạt động

1. Khi khởi động, chatbot đọc **cấu trúc** các CSDL trong `SQL_DATABASES` (bảng, view, cột, kiểu, số dòng, các giá trị của cột ít giá trị như `decision {OK|NG|REVIEW|ERROR}`, quan hệ khoá ngoại để JOIN) và ghép với **mô tả viết tay** trong `config/db_descriptions.yaml`. Xem đúng nội dung model nhận: `chatbot sql`.
2. Qwen4 được cấp công cụ `run_sql(database, sql)`; gặp câu hỏi số liệu thì tự viết một câu SELECT T-SQL.
3. Chatbot kiểm tra câu SQL, chạy bằng quyền chỉ-đọc, lấy tối đa `SQL_MAX_ROWS` dòng, gửi kết quả lại cho model như một nguồn có số [n]. SQL lỗi thì thông báo lỗi được gửi lại để model tự sửa.
4. Tối đa `SQL_MAX_QUERIES` = 5 câu SQL và `AGENT_MAX_STEPS` = 8 vòng công cụ cho mỗi câu hỏi.
5. Model được biết ngày hôm nay và các mốc "tuần này / tháng trước..." để lọc thời gian đúng.

### 10.2. Giới hạn số câu truy vấn

- Model biết trước giới hạn và sau mỗi lần chạy được báo "Đã dùng 2/5 lượt" → tự gộp thông tin vào ít câu hơn.
- Câu thứ 6 trở đi **không được chạy**: model phải trả lời bằng dữ liệu đã có và nói rõ phần nào chưa tra được; cuối câu trả lời có thông báo "câu trả lời trên có thể chưa đầy đủ".
- Câu SQL lỗi rồi model sửa lại vẫn tính một lượt (để không lặp vô hạn).

### 10.3. JOIN nhiều bảng

Lớp bảo vệ cho phép JOIN/CTE giữa các bảng **trong cùng một CSDL** (không JOIN chéo hai CSDL). Mô tả gửi cho model có mục **"Quan hệ để JOIN"** đọc tự động từ khoá ngoại:

```
Quan hệ để JOIN (cột = cột):
    Inspection.Issues.record_id = Inspection.Records.id
    dbo.Sensor.MachineId = dbo.Machine.MachineId
```

Bảng không khai báo khoá ngoại (hoặc view) thì thêm quan hệ bằng tay trong `config/db_descriptions.yaml`:

```yaml
WaveLoggerDB_Test:
  relations:
    - dbo.vFeature.MachineCode = dbo.Machine.MachineCode
```

### 10.4. Ẩn câu SQL với người dùng (`DEV_MODE=false`)

- Phần nguồn (giao diện, API, dòng lệnh) chỉ ghi `[n] Dữ liệu từ CSDL LabelHistTest (4 dòng kết quả)`.
- Prompt dặn model không chép câu SQL / tên bảng-cột vào câu trả lời; nếu model vẫn chép khối ```` ```sql ```` thì chương trình tự cắt bỏ.
- `DEV_MODE=true` (hoặc `--debug`): hiện câu SQL ở phần nguồn, mục Chi tiết (dev), trường `sql`/`debug` trong API.

### 10.5. Giúp model viết SQL đúng hơn

1. Xem model đã viết gì: `chatbot chat --debug`, mục **Chi tiết (dev)**, hoặc `chatbot traces --show <số>`.
2. Chạy thử câu SQL đúng: `chatbot sql --db LabelHistTest "SELECT TOP 5 ..."` (đi qua đúng lớp bảo vệ), hoặc tab **Dev › CSDL**.
3. Bổ sung `config/db_descriptions.yaml`: mô tả bảng/cột (đơn vị, nghĩa mã trạng thái), ghi chú nghiệp vụ trong `notes` (cách tính tỉ lệ, cách nối bảng, câu mẫu). Ẩn bảng kỹ thuật, bảng rỗng bằng `hide: true`.
4. Khởi động lại chatbot (mô tả CSDL chỉ đọc một lần khi chạy), chạy `chatbot eval-chat`.

**Thêm một CSDL mới (đã có sẵn dữ liệu):** xem hướng dẫn đầy đủ ở mục 10.7.

### 10.6. Các lớp bảo vệ

1. **Login chỉ-đọc** `chatbot_reader`: SQL Server tự từ chối mọi lệnh ghi; bảng nhạy cảm bị DENY nên không đọc được, cũng không hiện trong danh sách bảng.
2. **Kiểm tra trong code** (`sql/guard.py`, sqlglot): chỉ cho đúng **một** câu SELECT/WITH; chặn INSERT/UPDATE/DELETE/MERGE/DDL/EXEC/SELECT INTO, `OPENROWSET`, `xp_`/`sp_`, `WAITFOR`; chặn bảng trong `SQL_EXCLUDE_TABLES`, schema `sys`, và đọc chéo CSDL.
3. **Giới hạn**: tối đa `SQL_MAX_ROWS` dòng, `SQL_TIMEOUT` giây, chờ khoá tối đa 5 giây, luôn rollback và đóng kết nối.
4. Tối đa `SQL_MAX_QUERIES` câu SQL cho mỗi câu hỏi.
5. Mọi câu SQL đã chạy được ghi trong trace (và cột `Meta` của hội thoại) để dev kiểm tra lại.

### 10.7. Thêm CSDL khác (đã có sẵn) cho chatbot

Phần này dành cho trường hợp bạn **đã có** các CSDL nghiệp vụ khác (kho, bảo trì, sản xuất, nhân sự...) và muốn chatbot tra số liệu trong đó để trả lời. **Không cần sửa code**: chỉ cấp quyền đọc, khai báo trong `.env` và viết mô tả.

Trong các ví dụ dưới đây, CSDL mới tên là **`KhoVatTu`** (quản lý vật tư, phụ tùng). Thay bằng tên thật của bạn.

#### Tóm tắt 8 bước

| Bước | Việc | Ở đâu |
| --- | --- | --- |
| A | Kiểm tra điều kiện (cùng instance SQL Server...) | – |
| B | Khảo sát CSDL: có những bảng nào, bảng nào nhạy cảm | SSMS |
| C | Cấp quyền chỉ-đọc cho `chatbot_reader` (chạy lại script 01) | SSMS |
| D | Khai báo CSDL trong `.env` | `.env` |
| E | Kiểm tra chatbot đã đọc được cấu trúc | `chatbot check`, `chatbot sql` |
| F | Viết mô tả nghiệp vụ | `config/db_descriptions.yaml` |
| G | (Nếu lĩnh vực mới) bổ sung prompt | `prompts/sql_vi.txt` |
| H | Khởi động lại, hỏi thử, thêm câu hỏi đánh giá | `chatbot chat --debug`, `eval/conversations.yaml` |

#### Bước A – Kiểm tra điều kiện

1. **CSDL phải nằm trên CÙNG instance SQL Server** với `SQL_SERVER` trong `.env` (ví dụ cùng `.\SQLEXPRESS`, hoặc cùng `<IP máy SQL Server>\SQLEXPRESS`). Chatbot chỉ kết nối **một** SQL Server.
   - CSDL ở máy chủ khác: hiện **chưa hỗ trợ trực tiếp**. Cách làm: sao lưu/khôi phục (hoặc đồng bộ định kỳ, replication) CSDL đó về instance của chatbot. Không dùng linked server: lớp bảo vệ coi tên dạng `MayChu.CSDL.dbo.Bang` là đọc sang CSDL khác và chặn. Nếu thật sự cần đọc nhiều máy chủ, phải mở rộng code (mỗi CSDL một chuỗi kết nối).
   - Tên instance: xem bảng ở **Mục 2, Bước 5** (`Get-Service MSSQL*`).
2. **Không JOIN chéo hai CSDL.** Model được JOIN tự do trong một CSDL; câu hỏi cần dữ liệu ở hai CSDL thì model gọi `run_sql` hai lần rồi tự ghép. Vì vậy dữ liệu hay hỏi cùng nhau nên nằm cùng một CSDL (hoặc tạo view gom sẵn, xem Bước F).
3. **Toàn bộ cấu trúc của MỌI CSDL được đưa vào prompt** mỗi lần hỏi. Mỗi CSDL demo hiện tại chiếm khoảng 5.000–6.000 ký tự. Một CSDL vài trăm bảng có thể dài hàng chục nghìn ký tự, làm model chậm và dễ chọn nhầm bảng. Nên chỉ để lại các bảng/view thực sự cần hỏi (ẩn phần còn lại ở Bước D, F).
4. Những gì chatbot **tự bỏ qua**: cột kiểu `binary`, `varbinary`, `image`, `timestamp/rowversion`, `geography`, `geometry`, `xml`, `hierarchyid`; ô văn bản dài bị cắt còn 200 ký tự. Mỗi câu truy vấn trả tối đa `SQL_MAX_ROWS` (50) dòng: model phải dùng `COUNT/SUM/GROUP BY` để CSDL tự tính.

#### Bước B – Khảo sát CSDL trong SSMS

Mở **New Query** trong SSMS, đổi `KhoVatTu` thành tên CSDL của bạn, nhấn **F5**. Hai câu dưới chỉ ĐỌC danh mục, không thay đổi gì.

```sql
USE KhoVatTu;   -- <== tên CSDL cần thêm

-- 1) Danh sách bảng/view, số dòng, số cột (bảng lớn lên đầu)
SELECT s.name + N'.' + o.name AS [Bang_View], o.type_desc AS [Loai],
       SUM(CASE WHEN p.index_id IN (0, 1) THEN p.rows END) AS [So_dong],
       (SELECT COUNT(*) FROM sys.columns c WHERE c.object_id = o.object_id) AS [So_cot]
FROM sys.objects o
JOIN sys.schemas s ON s.schema_id = o.schema_id
LEFT JOIN sys.partitions p ON p.object_id = o.object_id
WHERE o.type IN ('U', 'V') AND o.is_ms_shipped = 0
GROUP BY s.name, o.name, o.type_desc, o.object_id
ORDER BY [So_dong] DESC;

-- 2) Cột có tên "nghi" nhạy cảm (mật khẩu, token, email, SĐT, lương...)
SELECT TABLE_SCHEMA + N'.' + TABLE_NAME AS [Bang], COLUMN_NAME AS [Cot], DATA_TYPE AS [Kieu]
FROM INFORMATION_SCHEMA.COLUMNS
WHERE COLUMN_NAME LIKE N'%pass%' OR COLUMN_NAME LIKE N'%pwd%' OR COLUMN_NAME LIKE N'%token%'
   OR COLUMN_NAME LIKE N'%otp%' OR COLUMN_NAME LIKE N'%secret%' OR COLUMN_NAME LIKE N'%mail%'
   OR COLUMN_NAME LIKE N'%phone%' OR COLUMN_NAME LIKE N'%salary%' OR COLUMN_NAME LIKE N'%luong%'
   OR COLUMN_NAME LIKE N'%cccd%' OR COLUMN_NAME LIKE N'%birth%' OR COLUMN_NAME LIKE N'%address%'
ORDER BY 1, 2;
```

Từ kết quả, chia các bảng thành 3 nhóm và ghi ra giấy:

| Nhóm | Ví dụ | Xử lý |
| --- | --- | --- |
| **Cần hỏi** | `dbo.VatTu`, `dbo.PhieuNhap`, `dbo.PhieuXuat`, `dbo.TonKho` | Giữ, viết mô tả ở Bước F |
| **Kỹ thuật / vô ích** cho hỏi đáp | bảng log, bảng cấu hình, bảng tạm, bảng rỗng, `__EFMigrationsHistory` | Ẩn bằng `hide: true` (Bước F) |
| **Nhạy cảm** | tài khoản, mật khẩu, token, lương, thông tin cá nhân | **CẤM đọc**: `@DenyTables` (Bước C) + `SQL_EXCLUDE_TABLES` (Bước D) |

Bảng vừa có cột cần hỏi vừa có cột nhạy cảm (ví dụ `dbo.NhanVien` có cả `HoTen`, `BoPhan` lẫn `Luong`, `SoCCCD`): nhờ người quản trị CSDL tạo một **view** chỉ chứa cột cần hỏi (ví dụ `dbo.vNhanVien` gồm `MaNV`, `HoTen`, `BoPhan`), rồi cấm bảng gốc. Chatbot đọc view như đọc bảng.

#### Bước C – Cấp quyền chỉ-đọc (chạy lại script 01)

1. Mở `scripts\sql\01_readonly_user.sql` trong SSMS (đăng nhập tài khoản sysadmin).
2. Ở khối **ĐIỀN GIÁ TRỊ**:
   - `@Password`: điền **đúng mật khẩu đang dùng** trong `SQL_PASSWORD` của `.env`. Script đặt lại mật khẩu cho login đã có, điền khác thì chatbot sẽ không đăng nhập được.
   - `@EnableMixedMode`: giữ như lần trước.
   - Thêm CSDL mới vào `@Databases`, **giữ nguyên các CSDL cũ** (script chạy lại an toàn, không xoá quyền gì):

     ```sql
     INSERT  @Databases (Name) VALUES
             (N'LabelHistTest'),
             (N'WaveLoggerDB_Test'),
             (N'KhoVatTu');                 -- <== CSDL mới
     ```

   - Thêm bảng nhạy cảm của CSDL mới vào `@DenyTables` (dạng `schema.bảng`; CSDL nào không có bảng đó thì tự bỏ qua):

     ```sql
             (N'dbo.Waveform'),
             (N'dbo.NhanVien'),            -- <== có lương, CCCD
             (N'dbo.TaiKhoan');            -- <== mật khẩu ứng dụng kho
     ```

3. Nhấn **F5**. Bảng kết quả cuối phải có dòng `KhoVatTu` với **đọc được = 1**, **ghi được = 0**, cột **bảng bị cấm** liệt kê đúng các bảng vừa thêm.
4. Lỗi `Msg 50004 Không có CSDL: KhoVatTu`: sai tên CSDL hoặc CSDL nằm ở instance khác (quay lại Bước A).

> Script 01 làm việc trên **cả instance**: login `chatbot_reader` dùng chung, mỗi CSDL có một user cùng tên thuộc `db_datareader`. Khi CSDL bị tạo lại hoặc khôi phục từ bản sao lưu, user và lệnh DENY mất theo → chạy lại script 01.

#### Bước D – Khai báo trong `.env`

Mở `.env` của chatbot, nhóm 6:

```ini
# Thêm tên CSDL mới, cách nhau dấu phẩy, viết ĐÚNG tên như trong SQL Server
SQL_DATABASES=LabelHistTest,WaveLoggerDB_Test,KhoVatTu

# Thêm các bảng nhạy cảm giống @DenyTables (lớp chặn thứ hai, trong code)
SQL_EXCLUDE_TABLES=dbo.Users,dbo.UserProfiles,dbo.UserOTP,dbo.UserExternalLogin,dbo.AuthSessions,dbo.Waveform,dbo.AppSchemaMigrations,dbo.NhanVien,dbo.TaiKhoan
```

Lưu ý:

- `SQL_EXCLUDE_TABLES` ghi dạng `schema.bảng`, **không** kèm tên CSDL, và áp dụng cho **mọi** CSDL. Nếu hai CSDL cùng có `dbo.Log` mà bạn cấm ở một CSDL thì CSDL kia cũng bị ẩn. Muốn ẩn ở riêng một CSDL thì dùng `hide: true` trong YAML (Bước F).
- `SQL_SERVER`, `SQL_USER`, `SQL_PASSWORD`, `SQL_AUTH` giữ nguyên.
- Sửa `.env` trên **máy hỏi đáp** (máy đang chạy `chatbot api`/`ui`). Mỗi máy chạy chatbot có `.env` riêng: sửa trên máy phát triển thì máy hỏi đáp không đổi gì.

#### Bước E – Kiểm tra chatbot đã đọc được CSDL

```powershell
# Thử đăng nhập từng CSDL trong SQL_DATABASES và kiểm tra tài khoản chỉ có quyền đọc
chatbot check
```

Dòng **SQL Server** phải `[ OK ]` và có `KhoVatTu: user=chatbot_reader, ghi được=không`.

```powershell
chatbot sql                                  # in đúng nội dung model nhận được
(chatbot sql | Out-String).Length            # độ dài prompt (ký tự)
chatbot sql --db KhoVatTu "SELECT TOP 5 * FROM dbo.VatTu"   # chạy thử qua lớp bảo vệ
```

Trong kết quả `chatbot sql` tìm phần `### CSDL \`KhoVatTu\``:

- Có danh sách bảng, cột, số dòng → đã đọc được.
- Ghi **"(không đọc được cấu trúc)"** → xem dòng `ERROR chatbot.sql.db` phía trên (thường là chưa chạy Bước C cho CSDL này).
- Thấy bảng nhạy cảm trong danh sách → chưa cấm đủ, quay lại Bước C/D.
- Prompt dài hơn khoảng **30.000 ký tự** → nên ẩn bớt bảng (Bước F) để model nhanh và chính xác hơn.

#### Bước F – Viết mô tả nghiệp vụ (`config/db_descriptions.yaml`)

Chatbot **tự biết** tên bảng, tên cột, kiểu, số dòng, các giá trị của cột ít giá trị (ví dụ `TrangThai {Mo|Dong|Huy}`) và quan hệ khoá ngoại. Phần nó **không tự biết** là **nghĩa** của dữ liệu. Mô tả viết tay càng rõ, câu SQL model viết càng đúng.

Thêm một khối mới vào cuối `config/db_descriptions.yaml` (thụt lề bằng **dấu cách**, không dùng Tab):

```yaml
KhoVatTu:
  # Mô tả ngắn cả CSDL: model dựa vào đây để CHỌN ĐÚNG CSDL. Liệt kê các loại câu hỏi CSDL này trả lời được.
  desc: >-
    Quản lý KHO VẬT TƯ, PHỤ TÙNG của xưởng: danh mục vật tư, phiếu nhập, phiếu xuất cho
    máy/bộ phận, tồn kho hiện tại và mức tồn tối thiểu.
  # Quy tắc nghiệp vụ, đơn vị, cách tính chỉ số, cách nối bảng, mẹo viết truy vấn.
  notes: >-
    Tồn kho hiện tại lấy ở dbo.TonKho (đã tính sẵn), không tự cộng trừ phiếu.
    Vật tư dưới mức tối thiểu: t.SoLuong < v.TonToiThieu (JOIN dbo.VatTu v ON v.MaVT = t.MaVT).
    Lượng xuất theo máy trong khoảng thời gian: SUM(SoLuong) từ dbo.PhieuXuatCT, lọc NgayXuat.
    Phiếu có TrangThai = 'Huy' thì KHÔNG tính. Đơn giá tính bằng VND.
  # Quan hệ để JOIN mà CSDL không khai báo khoá ngoại (thường gặp ở view)
  relations:
    - dbo.PhieuXuatCT.MaPX = dbo.PhieuXuat.MaPX
    - dbo.vXuatTheoMay.MaVT = dbo.VatTu.MaVT
  tables:
    dbo.VatTu:
      desc: danh mục vật tư, mỗi dòng một mã vật tư
      columns:
        MaVT: mã vật tư (ví dụ VT-0012)
        DonViTinh: cái, bộ, mét, lít...
        TonToiThieu: mức tồn tối thiểu, dưới mức này cần đặt hàng
    dbo.PhieuXuat:
      desc: phiếu xuất kho (đầu phiếu); chi tiết từng vật tư nằm ở dbo.PhieuXuatCT
      columns:
        NgayXuat: ngày xuất (giờ địa phương)
        MaMay: mã máy nhận vật tư, giống MachineCode trong WaveLoggerDB_Test
    dbo.TonKho:
      desc: tồn kho hiện tại theo vật tư và kho, cập nhật mỗi đêm
    dbo.NhatKyDongBo:
      hide: true          # bảng kỹ thuật, không cần cho hỏi đáp
    dbo.CauHinh:
      hide: true
```

Mẹo viết mô tả:

1. **`desc` của CSDL là quan trọng nhất** khi có nhiều CSDL: ghi rõ CSDL chứa loại số liệu gì, khác các CSDL kia ở đâu. Model hay chọn nhầm CSDL → bổ sung từ khoá vào `desc`.
2. **Mô tả cột có tên khó hiểu** (`Col1`, `Flag`, `Sts`, `Qty2`): nghĩa, đơn vị, ý nghĩa từng giá trị mã (`Sts: 0 = chờ, 1 = đang xử lý, 9 = huỷ`). Cột rõ nghĩa (`NgayXuat`, `SoLuong`) không cần mô tả.
3. **`notes`** ghi đúng cách tính các chỉ số người dùng hay hỏi (tỉ lệ, tồn, thời gian dừng máy...) và điều kiện lọc bắt buộc (bỏ phiếu huỷ, bỏ dữ liệu test...).
4. **Ẩn mạnh tay** (`hide: true`) bảng log, cấu hình, bảng tạm, bảng rỗng. Ít bảng thì model chọn đúng hơn.
5. Nếu dữ liệu cần ghép từ nhiều bảng phức tạp, nhờ người quản trị CSDL tạo sẵn một **view** đã JOIN (tên dễ hiểu, cột tiếng Việt không dấu hoặc tiếng Anh rõ nghĩa), chạy lại script 01 (để view được đọc), rồi mô tả view đó và ẩn các bảng gốc.
6. Cùng một khái niệm ở hai CSDL (ví dụ mã máy): ghi trong mô tả cột "giống MachineCode trong WaveLoggerDB_Test" để model biết dùng kết quả CSDL này lọc tiếp ở CSDL kia.
7. Không cần khai báo bảng nhạy cảm ở đây: chúng đã bị cấm ở Bước C/D và không hiện với model.

Kiểm tra lại YAML: chạy `chatbot sql`. Nếu sai cú pháp, chương trình dừng với lỗi `yaml...` kèm `line N, column M` (dòng sai); thường do thụt lề bằng Tab, thụt lề lệch nhau, hoặc thiếu dấu cách sau dấu `:`.

#### Bước G – (Nếu là lĩnh vực mới) bổ sung prompt

Đoạn đầu `prompts/sql_vi.txt` liệt kê các loại số liệu nằm trong CSDL để model biết khi nào nên gọi `run_sql` thay vì tìm trong tài liệu:

```
Dùng run_sql cho câu hỏi về SỐ LIỆU VẬN HÀNH lưu trong các CSDL bên dưới (kết quả kiểm tra, lỗi, job, máy, cảm biến, độ rung, ngưỡng...).
```

Thêm lĩnh vực mới vào trong ngoặc, ví dụ `..., độ rung, ngưỡng, tồn kho, phiếu nhập/xuất vật tư...`. Không sửa các phần khác của tệp, nhất là các chỗ `{schema}`, `{max_queries}`, `{max_rows}`.

#### Bước H – Khởi động lại và hỏi thử

1. **Khởi động lại** mọi tiến trình chatbot đang chạy (`chatbot ui`, `chatbot api`, task trong Task Scheduler nếu có – mục 6.4). Cấu trúc CSDL và mô tả YAML chỉ được đọc **một lần** khi chương trình chạy.
2. Hỏi thử ở chế độ dev để xem model viết SQL gì:

   ```powershell
   # Trò chuyện nhiều lượt trong cửa sổ lệnh; --debug = in thêm câu SQL, câu hỏi viết lại, bảng điểm rerank
   chatbot chat --debug
   ```

   Ví dụ: *"Vật tư nào đang dưới mức tồn tối thiểu?"*, *"Tháng này máy DEMO-GRIND-02 đã nhận những vật tư gì?"*.
   Xem lại sau: `chatbot traces` → `chatbot traces --show <số>`.
3. Model viết sai thì sửa theo thứ tự: chạy câu SQL đúng bằng `chatbot sql --db KhoVatTu "SELECT ..."` → bổ sung mô tả/ghi chú (Bước F) → khởi động lại → hỏi lại.
4. Thêm hội thoại kiểm tra vào `eval/conversations.yaml` để sau này sửa gì cũng chạy lại được:

   ```yaml
   - id: C5
     name: Tồn kho vật tư (SQL KhoVatTu)
     turns:
       - q: "Vật tư nào đang dưới mức tồn tối thiểu?"
         expect_sql: true
         must_contain: ["VT-0012"]      # một mã bạn biết chắc đang thiếu
   ```

   Chạy: `chatbot eval-chat`.

#### Gỡ một CSDL khỏi chatbot

1. Xoá tên khỏi `SQL_DATABASES` trong `.env` → khởi động lại chatbot (từ lúc này chatbot không còn đọc được CSDL đó).
2. (Tuỳ chọn) xoá khối mô tả trong `config/db_descriptions.yaml`.
3. (Tuỳ chọn, thu hồi quyền hẳn) trong SSMS: `USE KhoVatTu; DROP USER chatbot_reader;`. Không chạy `DROP LOGIN`: login còn dùng cho các CSDL khác.

#### Lỗi thường gặp khi thêm CSDL

| Hiện tượng | Nguyên nhân | Cách xử lý |
| --- | --- | --- |
| `chatbot sql` ghi "(không đọc được cấu trúc)", lỗi **15517** "principal chatbot_reader does not exist" | CSDL chưa có user `chatbot_reader` (chưa chạy Bước C, hoặc CSDL vừa bị tạo lại/khôi phục) | Chạy lại `01_readonly_user.sql` có CSDL đó trong `@Databases` |
| Lỗi **4060** "Cannot open database" / **916** "not able to access the database" | Sai tên CSDL trong `SQL_DATABASES` hoặc chưa cấp quyền | Kiểm tra tên (đúng chính tả), chạy lại script 01 |
| Lỗi **18456** "Login failed" sau khi chạy lại script 01 | `@Password` điền khác `SQL_PASSWORD` | Chạy lại script 01 với đúng mật khẩu trong `.env` |
| Mô tả YAML sửa rồi mà model không "thấy" | Chưa khởi động lại chatbot | Khởi động lại mọi tiến trình chatbot |
| Model trả lời từ tài liệu thay vì tra CSDL | `desc` của CSDL chưa nói rõ loại số liệu; prompt chưa nhắc lĩnh vực mới | Bổ sung `desc` (Bước F) và đoạn đầu `prompts/sql_vi.txt` (Bước G) |
| Model chọn nhầm CSDL hoặc nhầm bảng | Nhiều bảng tên giống nhau, thiếu mô tả | Ẩn bảng không cần, mô tả rõ bảng chính, thêm `notes` |
| Model báo "Không được đọc sang CSDL khác" | Model cố JOIN chéo hai CSDL | Bình thường: model sẽ tự tách thành hai lần `run_sql`. Hay gặp thì tạo view gom dữ liệu trong cùng một CSDL |
| Câu trả lời chậm hẳn sau khi thêm CSDL | Prompt quá dài (nhiều bảng/cột) | Xem độ dài bằng `(chatbot sql \| Out-String).Length`, ẩn bớt bảng |
| Truy vấn bị ngắt vì quá thời gian | Bảng rất lớn, không có chỉ mục trên cột lọc | Nhờ quản trị CSDL tạo chỉ mục hoặc view tổng hợp; có thể tăng `SQL_TIMEOUT` |

---

## 11. Bảo mật

- `.gitignore` loại khỏi git: `.env`, `Documents/` và mọi tệp Office/PDF, `data/` (vector, bản chữ đã OCR – chứa nội dung tài liệu), `logs/`, `models/`, `tools/`, `.venv/`. Trước khi đưa mã lên git server bên ngoài, kiểm tra `eval/*.yaml` (có tên nhân viên, đường dẫn nội bộ).
- Server embedding/rerank luôn yêu cầu khoá (`--api-key`). Máy có `CHO_MAY_KHAC_GOI: False` chỉ nghe `127.0.0.1`; chỉ máy đặt `True` mới nghe `0.0.0.0`, và tường lửa chỉ mở cho mạng Domain/Private.
- Lọc theo phòng ban làm **ngay trong Qdrant**: đoạn ngoài phạm vi không bao giờ tới tay model.
- SQL Server nghiệp vụ: login `chatbot_reader` chỉ SELECT, DENY bảng tài khoản/OTP/phiên đăng nhập, **và** lớp kiểm tra trong code (mục 10.6).
- Hội thoại: login `chatbot_app` chỉ SELECT/INSERT/UPDATE schema `chat`, bị DENY DELETE, không có quyền ở CSDL nghiệp vụ.
- REST API ở chế độ `app_session`: danh tính chỉ đến từ token của app; `user_id` client gửi bị bỏ qua. Ở chế độ `api_key`, chương trình gọi phải tự xác thực người dùng.
- **Đặt `RAG_API_KEY`** trước khi mở cổng 8090 cho mạng – `/v1` (Open WebUI) chỉ được bảo vệ bằng khoá này.
- **HTTP gửi token dạng chữ thường** trong mạng nội bộ: giới hạn bằng tường lửa (`-RemoteAddress`, mục 6.5). Khi dùng rộng, đặt chatbot sau reverse proxy HTTPS (IIS hoặc Caddy, chứng chỉ nội bộ) và đổi `CHATBOT_API_URL` sang `https://`.
- **Giới hạn của app desktop kiểu 2 lớp:** mỗi máy chạy app đều giữ mật khẩu login của app, login này ghi được `AuthSessions`. Ai lấy được mật khẩu đó có thể tự chèn một phiên cho tài khoản bất kỳ rồi giả danh người đó (với chatbot và với chính app). Khắc phục triệt để: thêm một tầng API ở giữa để app không kết nối thẳng SQL Server. Đổi mật khẩu yếu của login app.
- `CHAT_ADMIN_VIEW=false` khi chạy thật.
- `data/traces.sqlite` ghi câu hỏi và câu trả lời của người dùng (cho dev xem). Tắt bằng `TRACE_ENABLED=false`, xoá tệp để xoá lịch sử.

---

## 12. Xử lý lỗi

| Triệu chứng | Nguyên nhân thường gặp | Cách sửa |
| --- | --- | --- |
| `chatbot` không nhận lệnh | Chưa kích hoạt `.venv` | `.\.venv\Scripts\Activate.ps1` hoặc gõ `.\.venv\Scripts\chatbot` |
| `[LỖI] Qwen4 (Strata)` | Máy chạy Qwen4 tắt / Strata chưa chạy / sai `API_KEY` | Mở `http://<IP máy chạy Qwen4>:8068/health` trong trình duyệt; trên máy đó `sudo python3 health.py`, `lan_status.py`, `key_show.py` ([HUONG_DAN_STRATA_LINUX.md, mục 17](HUONG_DAN_STRATA_LINUX.md#17-xử-lý-lỗi)) |
| Hỏi bị lỗi `Collection 'docs__...' doesn't exist` / `CollectionMissingError` (API trả 503); `chatbot check` báo `Qdrant ... chưa có collection` | Chưa nạp vào Qdrant đang dùng, hoặc máy hỏi và máy nạp khác tên model embedding (`EMBED_MODEL` quyết định tên collection) hay khác `QDRANT_URL` | Đọc `Collection đang có:` trong thông báo: có collection model khác → sửa tên model trong `.env` cho giống máy nạp; trống → `chatbot ingest`. Embedding ở Linux: `HUONG_DAN_EMBEDDING_LINUX.md` mục 14 |
| `[LỖI] Embedding` hoặc `Rerank`: Connection error | Chưa chạy `scripts\model_servers\start.py` trên máy ghi trong `EMBED_URL`/`RERANK_URL` (`chatbot check` in tên máy) | Chạy script; xem `logs\<ngày>\embed-server.log` |
| Embedding/Rerank lỗi `401` | `EMBED_API_KEY` khác khoá của server (`API_KEY` trong `scripts\model_servers\config.py` của máy chạy server) | Dùng cùng một khoá |
| Máy chatbot không nối được server ở máy khác | Máy server đặt `CHO_MAY_KHAC_GOI: False` (chỉ nghe 127.0.0.1), hoặc tường lửa máy server | Đặt `True`, `stop.py` + `start.py`; mục 6.5 |
| Server model không lên, log báo thiếu bộ nhớ (out of memory) | GPU không đủ | `config.py`, trong khối EMBED/RERANK của máy: `"CONTEXT": 2048`, `"GPU_LAYERS": 0` (tiết kiệm VRAM) hoặc `"DEVICE": "cpu"` (không dùng GPU), rồi stop + start (mục 2, "Chạy embedding/rerank bằng GPU hay CPU") |
| Server báo `input is too large to process` | Một đoạn dài hơn `CONTEXT` | Tăng `CONTEXT` (8192) hoặc giảm `CHUNK_MAX_TOKENS` |
| Qdrant: `already accessed by another instance` | Chế độ Qdrant trong chatbot đang bị chương trình khác mở | Tắt `chatbot ui` / `api` rồi chạy lại; hoặc dùng Qdrant server (mục 6.6) |
| `Collection ... có vector X chiều nhưng model ... cho Y chiều` | Đổi model embedding nhưng `.env` ghi tên model cũ | Sửa `EMBED_MODEL` đúng model đang chạy, hoặc `chatbot ingest --rebuild` |
| "Không tìm thấy" dù tài liệu có | Tìm kiếm/OCR chưa tốt hoặc ngưỡng rerank cao | `chatbot search "..." --all`; mở `data/converted/...md`; mục 7 |
| Chữ tiếng Việt lỗi trong PowerShell | Bảng mã cửa sổ | `chcp 65001` hoặc dùng Windows Terminal |
| Gọi API bằng `Invoke-RestMethod` (PowerShell 5.1) nhận về `Tráº¡m` thay vì `Trạm` | API bản cũ không ghi `charset=utf-8` | Chép `src\chatbot\api\server.py` mới, khởi động lại `chatbot api` |
| Nhiều dòng cảnh báo `UserWarning` khi `chatbot ingest` | Cảnh báo vô hại của thư viện | Mục 12.1 |
| SSMS báo `Msg 50004 ... Không có CSDL: LabelHistTest, WaveLoggerDB_Test` khi chạy `01_readonly_user.sql` | Máy chưa có CSDL nghiệp vụ | Máy thử nghiệm: tạo CSDL mẫu (mục 2, Bước 5); máy thật: sửa `@Databases` cho đúng tên CSDL |
| `[LỖI] SQL Server` | SQL Server tắt / chưa chạy `01_readonly_user.sql` / `SQL_AUTH=sql` khi chưa khởi động lại SQL Server sau khi bật Mixed Mode | Mục 2, Bước 6 |
| `The server principal "chatbot_reader" is not able to access the database` hoặc `Cannot execute as the database principal` | CSDL nghiệp vụ bị tạo lại / khôi phục (mất user và DENY) | Chạy lại `01_readonly_user.sql`; dữ liệu demo: `scripts\demo\seed_demo_data.py` |
| `[LỖI] Lưu hội thoại` | Chưa chạy `02_chat_db.sql` / sai `CHAT_DB_*` | Mục 2, Bước 7 |
| `[LỖI] Xác thực app desktop` | Sai `APP_AUTH_*`; với `procedure` thì chưa chạy migration 010 hoặc `03_app_auth_login.sql` | Mục 5.4 |
| API trả 500 | Lỗi trong chatbot | Xem `logs\<ngày>\api.log` (có traceback) |
| Câu hỏi số liệu nhưng chatbot không tra CSDL | Model không nhận ra câu hỏi thuộc CSDL nào | Bổ sung `config/db_descriptions.yaml`; xem `chatbot traces` |
| Câu SQL sai lặp lại (tên cột sai, sai ý) | Mô tả bảng/cột chưa đủ rõ | Mục 10.5 |
| Hỏi tiếp "anh ấy..." nhưng trả lời về người khác | Viết lại câu hỏi sai | `chatbot chat --debug` xem "Câu hỏi để tìm"; sửa `prompts/rewrite_vi.txt` |
| Câu trả lời lẫn chữ tiếng Trung/Anh | Qwen bị trộn ngôn ngữ khi `LLM_PRESENCE_PENALTY` cao (1.5) | Giảm xuống 1.0 hoặc 0.5 rồi chạy lại `chatbot eval` |
| `chatbot ingest` tự thoát giữa chừng, không báo lỗi gì (thường ngay sau `Loading weights` của tệp PDF đầu tiên) | Thư viện C (torch, EasyOCR, đọc PDF) làm sập cả tiến trình: xung đột phiên bản thư viện, thiếu RAM, CPU/DLL không hợp | Bản mới đọc PDF/DOCX trong tiến trình con (`INGEST_SUBPROCESS=true`): tệp đó ghi `LỖI ... bị SẬP (mã thoát 0x...)` rồi nạp tiếp. Tìm nguyên nhân: cuối `logs\<ngày>\ingest.log` (dòng `Windows fatal exception`); Event Viewer › Windows Logs › Application, lỗi *Application Error* (ID 1000) cùng giờ ghi tên DLL gây lỗi. So phiên bản: `pip list` ở máy lỗi và máy chạy được. Đã gặp (18/12/2026): DLL lỗi là `c10_cuda.dll` do cài torch **bản GPU** nhưng `PDF_DEVICE=cpu` – đã sửa trong `ingest\convert.py` (`_keep_torch_off_gpu`) |
| `chatbot ingest` chạy được **nhiều tệp** rồi mới tự thoát, log dừng ở một tệp, không có `LỖI`, `SẬP` hay `Kết thúc` | Cả tiến trình chính bị tắt. Khi `PDF_DEVICE=cuda` mà không đặt trần VRAM thì nghi tràn VRAM (đã gặp 23/12/2026, chưa chứng minh được) | Chạy lại `chatbot ingest`: các tệp đã xong được bỏ qua, nạp tiếp từ chỗ dừng. Đặt `PDF_GPU_MAX_GB` (mục 7.2, "VRAM khi đọc PDF bằng GPU") |
| Một câu hỏi bỗng chờ ~20 phút rồi cảnh báo "Reranker lỗi (ReadTimeout)" | **Laptop ngủ giữa chừng** (gập nắp) – xem 12.2 | Đặt "gập nắp: Do nothing" khi cắm sạc; hoặc chạy embedding/rerank trên máy luôn bật (không phải laptop) |

### 12.1. Cảnh báo khi chạy `chatbot ingest`

Các thông báo dưới đây **không phải lỗi**: tệp vẫn được nạp (dòng `... : N đoạn` ngay sau là bình thường). Bản mới đã tắt các cảnh báo vô hại; nếu máy còn chạy bản cũ thì chép `src\chatbot\ingest\` mới sang.

| Thông báo | Ý nghĩa | Cần làm |
| --- | --- | --- |
| `openpyxl ... wmf image format is not supported so the image is being dropped` | Excel có ảnh dạng WMF/EMF, openpyxl bỏ ảnh | Không. Chatbot chỉ đọc chữ, không dùng ảnh |
| `openpyxl ... DrawingML support is incomplete ... Shapes and drawings will be lost` | openpyxl không đọc hình vẽ | Không. Bản mới tự đọc **chữ trong hình** (textbox, callout, ghi chú). Tệp đã nạp bằng bản cũ: nạp lại để thêm phần này (bên dưới) |
| `easyocr ... Deprecated field. Better to set the accelerator_options.device` | Cách khai báo CPU/GPU cũ của Docling | Bản mới đã đổi sang cách mới (vẫn chạy CPU) |
| `WARNING easyocr: Downloading detection/recognition model` | Lần đầu tải model OCR (~100 MB) | Chờ; chỉ một lần |
| `torch.quantize_per_tensor ... are deprecated` | EasyOCR dùng hàm cũ của torch | Không; vẫn chạy đúng |
| `huggingface_hub cache-system uses symlinks ... your machine does not support them` | Windows chưa bật Developer Mode nên không tạo được symlink | Không; cache model vẫn chạy, chỉ tốn thêm chút ổ đĩa |
| `'pin_memory' argument is set as true but no accelerator is found` (lặp nhiều lần) | OCR chạy CPU (torch bản CPU), tuỳ chọn này chỉ dành cho GPU | Không |
| `WARNING MatchingPostProcessor: N of M pdf cells matched neither a row nor a column band ... dropped from the table` | Docling dựng bảng trong PDF, vài ô không khớp lưới hàng/cột | Thường không. Nếu bảng quan trọng bị thiếu số: mở `data/converted/<tệp>.md` kiểm tra |
| `WARNING ... table_structure_model: Discarding the 2x5 structure predicted for table 0 on page 7 because the predicted structure hit the 1024-step decode limit; its text is kept as a single cell` (gặp 18/12/2026 ở AVPE-0003) | Model nhận dạng bảng (TableFormer) không dựng được hàng/cột của một bảng | Chữ của bảng vẫn được giữ, chỉ gộp thành một ô. Bảng quan trọng: mở `data/converted/<tệp>.md` kiểm tra |
| `Loading weights: 100%` | Nạp model bố cục của Docling | Không |

**Nạp lại Excel để lấy thêm chữ trong hình vẽ** (sau khi cập nhật bản mới; tệp không đổi nên phải dùng `--force`):

```powershell
chatbot ingest --match ".xlsx" --force     # chỉ các tệp Excel (.xlsx)
# Chỉ các tệp có ".xlsm" trong tên, và nạp lại dù nội dung tệp không đổi
chatbot ingest --match ".xlsm" --force
```

Dòng log cho biết có bao nhiêu đoạn chữ trong hình, ví dụ `AVPE-8627 ... .xlsx: 136 đoạn (gồm 13 đoạn chữ trong hình vẽ)`. Xem nội dung: `chatbot chunks "AVPE-8627"`, hoặc mở `data/converted/<tệp>.xlsx.md` (các đoạn có dòng "Chữ trong hình vẽ").

### 12.2. Laptop ngủ khi đang trả lời

Laptop dùng **Modern Standby**: khi gập nắp, Windows **đóng băng mọi chương trình** (cả llama-server lẫn chatbot) và tắt GPU. Khi máy thức dậy, đồng hồ đã nhảy nên yêu cầu đang chờ báo `ReadTimeout`. Đây không phải lỗi của llama-server hay của code.

Chatbot đã tự giảm ảnh hưởng:

| Cơ chế | Tác dụng |
| --- | --- |
| `KEEP_AWAKE=busy` (mặc định) | Trong lúc trả lời, chatbot gửi Windows "power request" → máy **không tự ngủ do hết thời gian chờ**. `always` = giữ suốt lúc `ui`/`api` chạy |
| Reranker phát hiện "vừa ngủ dậy" | Lần gọi lỗi mà lâu hơn hẳn timeout (> 90 giây) → thử lại ngay, cảnh báo ghi rõ "máy vừa ngủ" |
| Embedding câu hỏi: timeout 30 giây, thử lại 1 lần | Không phải chờ lâu vì một lần gọi hỏng |

Phần mềm **không chặn được việc ngủ khi gập nắp**. Nếu laptop phục vụ người khác, đặt gập nắp = không làm gì khi cắm sạc:

```powershell
# Control Panel › Power Options › "Choose what closing the lid does" › Plugged in: Do nothing
# hoặc bằng lệnh:
powercfg /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0
# Áp dụng ngay thiết lập vừa ghi (không chạy thì phải chờ lần đổi chế độ nguồn sau)
powercfg /setactive SCHEME_CURRENT
```

Lâu dài: chạy embedding/rerank (và API) trên máy luôn bật – mục 6.

Tự kiểm tra: Event Viewer › Windows Logs › System, lọc nguồn *Kernel-Power* (ID 506/507) quanh thời điểm chậm; hoặc trong `logs\<ngày>\*-server.log` thấy dòng `launch_slot_` rồi im lặng lâu.

---

## 13. Mã nguồn

Mỗi tệp trong `src/chatbot/` có chú thích đầu tệp giải thích vai trò; mỗi hàm có docstring tiếng Việt. Bảng dưới giúp biết mở tệp nào khi cần sửa.

| Tệp | Vai trò | Sửa khi |
| --- | --- | --- |
| `config.py` | Đọc `.env` (pydantic-settings); URL/model embedding, rerank (`EMBED_URL`... – kiểu cũ `EMBED_TARGET` vẫn đọc được); tên collection | Thêm biến cấu hình |
| `schema.py` | `Chunk`: một đoạn tài liệu + metadata (tệp, trang, sheet, phòng ban) | Thêm thông tin cho mỗi đoạn |
| `cli.py` | Các lệnh `chatbot ...` | Thêm lệnh |
| `logfiles.py` | Nhật ký `logs\<ngày>\<lệnh>.log`, faulthandler (dấu vết khi sập), xoá log cũ | |
| **ingest/** | **Nạp tài liệu** | |
| `ingest/scan.py` | Duyệt `Documents/`, mã băm SHA-256, sổ ghi SQLite (tệp nào đã nạp) | |
| `ingest/convert.py` | PDF/DOCX bằng Docling + OCR, chia đoạn HybridChunker | Đổi cách đọc PDF/DOCX |
| `ingest/excel.py` | Excel theo sheet/dòng, nhận dòng tiêu đề, giữ tên cột | Đổi cách đọc Excel |
| `ingest/code.py` | Mã nguồn / văn bản thuần: chia theo định nghĩa, giữ thụt lề, che mật khẩu | Đổi cách đọc mã nguồn (mục 7.4) |
| `ingest/worker.py` | Tiến trình con đọc PDF/DOCX: thư viện C sập thì chỉ tệp đó lỗi | |
| `ingest/normalize.py` | Chuẩn hoá Unicode, nhận diện ngôn ngữ | |
| `ingest/pipeline.py` | Ghép các bước, embedding, ghi Qdrant, chỉ nạp tệp mới/đổi | |
| **index/** | **Lưu và tìm** | |
| `index/bm25.py` | Tách từ tiếng Việt/Nhật/Anh → vector thưa (tìm theo từ khoá) | |
| `index/store.py` | Qdrant: collection, ghi, xoá, tìm kết hợp dense + sparse gộp RRF, lọc phòng ban | |
| **clients/** | **Gọi model qua HTTP** | |
| `clients/llm.py` | Qwen4 qua Strata (tắt suy nghĩ, stream cả lệnh gọi công cụ) | |
| `clients/embedder.py` | Qwen3-Embedding (câu hỏi có thêm chỉ dẫn) | |
| `clients/reranker.py` | Qwen3-Reranker (`/v1/rerank`, thử lại khi máy vừa ngủ) | |
| **query/** | **Hỏi đáp** | |
| `query/retrieve.py` | 40 ứng viên → rerank → giữ 6 (ghi lại mọi ứng viên cho dev) | |
| `query/memory.py` | Bộ nhớ: cắt gọn lịch sử, viết lại câu hỏi nối tiếp | |
| `query/answer.py` | Vòng lặp agent: NGUỒN + công cụ (SQL, tìm thêm), kiểm tra trích dẫn, ẩn SQL | Đổi cách trả lời / công cụ |
| **sql/** | **Tra cứu SQL Server** | |
| `sql/guard.py` | Chỉ cho đúng một câu SELECT (sqlglot), chặn bảng nhạy cảm | Nới/siết luật SQL |
| `sql/db.py` | Kết nối chỉ-đọc, đọc cấu trúc CSDL, chạy truy vấn có giới hạn | |
| **chat/** | **Lưu hội thoại** | |
| `chat/store.py` | Đọc/ghi `chat.Conversations`, `chat.Messages`; vô hiệu hoá khi hết hạn | |
| `chat/summary.py` | Chọn lượt cần tóm tắt, gọi Qwen4 tóm tắt | |
| `chat/service.py` | Hỏi đáp có lưu: lấy ngữ cảnh, lưu lượt, tóm tắt nền, quét hết hạn | |
| **api/** | **API** | |
| `api/server.py` | Ứng dụng FastAPI; API kiểu OpenAI `/v1` cho Open WebUI | |
| `api/rest.py` | REST API `/api/v1` (hội thoại có lưu, stream SSE, admin chỉ để kiểm thử) | Thêm endpoint |
| `api/auth.py` | Biết ai đang gọi: tra token app desktop trong `AuthSessions` hoặc `RAG_API_KEY` | |
| `api/deps.py` | Kiểm tra `RAG_API_KEY` | |
| **khác** | | |
| `ui.py` | Giao diện Gradio (danh sách hội thoại, các tab Dev) | Đổi giao diện web |
| `trace.py` | Ghi/đọc chi tiết từng câu hỏi (`data/traces.sqlite`) | |
| `power.py` | Giữ Windows không tự ngủ khi đang trả lời (`KEEP_AWAKE`) | |
| `dev/chunks.py` | Xem/đo cách chia đoạn (`chatbot chunks`) | |
| `evaluate.py`, `evaluate_chat.py` | Chấm bộ câu hỏi / bộ hội thoại | |

Kiểm thử tự động (không cần Strata, SQL Server hay GPU – mọi thứ bên ngoài đều được giả lập):

```powershell
# Chạy mọi bài kiểm thử trong tests\; -q = in gọn. Đạt khi dòng cuối là "N passed", không có "failed"
.\.venv\Scripts\pytest -q
```

---

## 14. Lộ trình tiếp theo

1. Mở rộng bộ câu hỏi đánh giá lên 100–150 câu (có câu tiếng Anh/Nhật và câu không có trong tài liệu), hiệu chỉnh `RERANK_MIN_SCORE`.
2. Bật `--vision` cho Strata để Qwen4 đọc lại các trang scan khó/sơ đồ.
3. Câu hỏi tính toán trên Excel nhiều tháng ("tổng OT cả năm"): nạp bảng OT vào SQL Server để agent SQL tính.
4. Chuyển embedding/rerank và API sang máy luôn bật, CSDL hội thoại sang SQL Server luôn bật (mục 6.3).
5. Qdrant server + nạp tài liệu theo lịch hằng đêm (mục 6.4, 6.6, 6.7).
6. Chuyển `APP_AUTH_METHOD=procedure` với login `chatbot_auth` (mục 5.4), đặt `RAG_API_KEY`, HTTPS khi dùng rộng (mục 11).
