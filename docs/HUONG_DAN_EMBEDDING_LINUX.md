# Hướng dẫn vector hoá tài liệu bằng máy Linux (embedding + Qdrant)

Tài liệu này hướng dẫn dùng một **máy Linux** làm hai việc cho chatbot: **embedding** (biến chữ trong tài liệu thành vector) và **lưu vector trong Qdrant**. Các máy Windows chạy chatbot gọi sang máy Linux qua mạng, nên nhiều máy dùng chung được một kho tài liệu.

Nội dung: cài đặt từng bước, kiểm tra cấu hình hợp lệ, cách các máy phối hợp, cách chép tài liệu, vector hoá lần đầu, cập nhật khi có tài liệu mới/sửa/xoá, nạp tự động, xem từng đoạn, vận hành và xử lý lỗi.

Tài liệu chung của chatbot: [HUONG_DAN.md](HUONG_DAN.md). Bộ tệp chạy trên Linux: thư mục `deploy\linux_embedding\` của dự án.

---

## Quy ước tên máy và địa chỉ

Tài liệu gọi máy theo **việc máy đó đang làm**, không gọi theo số IP. **Các địa chỉ dưới đây chỉ là ví dụ**: khi làm theo, thay bằng IP thật của máy bạn (Windows gõ `ipconfig`, Linux gõ `hostname -I`).

| Tên trong tài liệu | Máy này đang làm gì | Địa chỉ ví dụ |
| --- | --- | --- |
| **Máy chạy embedding** | Container `chatbot-embed`, cổng 8001: nhận chữ, trả về vector | `172.16.34.102` |
| **Máy chạy Qdrant** | Container `chatbot-qdrant`, cổng 6333: lưu vector + nội dung các đoạn, tìm đoạn gần nghĩa | `172.16.34.102` |
| **Máy chạy Qwen4** | Strata, cổng 8068: viết câu trả lời | `172.16.34.102` |
| **Máy nạp** | `chatbot ingest`: đọc tệp trong `Documents`, OCR, chia đoạn, gửi đi nhúng | `172.16.34.250` |
| **Máy hỏi đáp** | `chatbot ui` / `chatbot api`: nhận câu hỏi của người dùng | `172.16.34.250` |
| **Máy chạy rerank** | Server rerank, cổng 8002: chấm lại các đoạn tìm được | `172.16.34.250` |

- Ba dòng đầu cùng một địa chỉ vì trong ví dụ này **một máy Linux làm cả ba việc**; tài liệu gọi tắt máy đó là **máy Linux**. Ba dòng sau là một máy Windows làm cả ba việc.
- Tách mỗi việc ra một máy riêng vẫn được: chỉ đổi địa chỉ trong `.env` của chatbot (`EMBED_URL`, `QDRANT_URL`, `RERANK_URL`, `LLM_BASE_URL`).
- Chỗ ghi `<IP máy ...>` phải tự điền, bỏ cả dấu `<` `>`.
- "**Máy đang dùng**" là máy thật đã cài và đo số liệu cho tài liệu này. Máy khác thì số đo (thời gian, VRAM, đĩa) sẽ khác.

**Thư mục và tài khoản cũng là ví dụ:**

| Trong tài liệu | Là gì | Đặt chỗ khác thì |
| --- | --- | --- |
| `~/chatbot-embed` | Thư mục trên máy Linux chứa `docker-compose.yml`, `.env`, `models/`, `qdrant_storage/` | Thay trong mọi lệnh `cd`. Ví dụ máy đang dùng đặt ở `~/Desktop/Project/chatbot` |
| `D:\8. Project\AI_chatbot` | Thư mục dự án chatbot trên máy Windows | Thay bằng thư mục trên máy đó |
| `quan` | Tài khoản đăng nhập máy Linux | Thay bằng tài khoản của bạn |

Không nhớ đã đặt thư mục embedding ở đâu thì hỏi Docker (gõ trên máy Linux):

```bash
# docker inspect = xem thông tin container; -f '{{...}}' = chỉ in đúng một mục: thư mục đã gõ docker compose up
docker inspect -f '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' chatbot-embed
```

**Các từ hay gặp:**

| Từ | Nghĩa |
| --- | --- |
| **Embedding** (nhúng, vector hoá) | Biến một đoạn chữ thành một dãy số (vector). Hai đoạn gần nghĩa thì hai vector gần nhau, nhờ vậy tìm được theo nghĩa chứ không chỉ theo từ |
| **Đoạn** (chunk) | Mẩu nhỏ cắt ra từ tài liệu, vài trăm từ. Chatbot tìm và đọc theo đoạn, không đọc cả tệp |
| **Nạp** (ingest) | Cả quá trình: đọc tệp → OCR → chia đoạn → embedding → ghi vào Qdrant |
| **Collection** | "Ngăn" trong Qdrant chứa vector của một model embedding. Đổi model thì sang ngăn khác |
| **Sổ ghi** | Tệp `data\registry.sqlite` trên máy nạp: tệp nào đã nạp, mã băm bao nhiêu. Nhờ nó mà lần sau chỉ nạp tệp mới |
| **Container** | Chương trình chạy trong Docker. Xoá container không mất dữ liệu, vì dữ liệu nằm ở thư mục bên ngoài |

---

## Mục lục

1. [Tổng quan: các máy phối hợp thế nào](#1-tổng-quan-các-máy-phối-hợp-thế-nào)
2. [Chuẩn bị](#2-chuẩn-bị)
3. [Cài đặt trên máy Linux (bước 1–7)](#3-cài-đặt-trên-máy-linux-bước-17)
4. [Kiểm tra cấu hình Linux có hợp lệ không](#4-kiểm-tra-cấu-hình-linux-có-hợp-lệ-không)
5. [Cấu hình máy Windows nạp tài liệu (bước 8–9)](#5-cấu-hình-máy-windows-nạp-tài-liệu-bước-89)
6. [Chép tài liệu vào thư mục Documents](#6-chép-tài-liệu-vào-thư-mục-documents)
7. [Vector hoá lần đầu](#7-vector-hoá-lần-đầu)
8. [Khi có tài liệu mới, sửa, xoá, đổi tên](#8-khi-có-tài-liệu-mới-sửa-xoá-đổi-tên)
9. [Đổi cách chia đoạn, đổi model, nạp lại toàn bộ](#9-đổi-cách-chia-đoạn-đổi-model-nạp-lại-toàn-bộ)
10. [Nạp tự động hằng đêm](#10-nạp-tự-động-hằng-đêm)
11. [Cấu hình máy hỏi đáp (bước 10)](#11-cấu-hình-máy-hỏi-đáp-bước-10)
12. [Xem từng đoạn (chunk)](#12-xem-từng-đoạn-chunk)
13. [Vận hành máy Linux](#13-vận-hành-máy-linux)
14. [Xử lý lỗi](#14-xử-lý-lỗi)
15. [Tham khảo cấu hình](#15-tham-khảo-cấu-hình)
16. [Nạp tạm toàn bộ trên máy Linux](#16-nạp-tạm-toàn-bộ-trên-máy-linux) – cả OCR lẫn embedding, khi tạm tắt Qwen4

---

## 1. Tổng quan: các máy phối hợp thế nào

### 1.1. Vì sao làm như vậy

- **Máy Linux còn nhiều CPU và RAM trống** (máy đang dùng: 24 luồng, 125 GB RAM), lại luôn bật, nên hợp để làm dịch vụ dùng chung.
- **Qdrant server** (thay cho thư mục `data/qdrant` trong chatbot) chịu được dữ liệu lớn vì có chỉ mục, và cho nhiều chương trình dùng cùng lúc: vừa nạp tài liệu vừa phục vụ hỏi đáp.
- **Embedding chạy được bằng CPU hoặc GPU**, đổi qua lại không phải nạp lại tài liệu. Chọn theo việc GPU của máy chạy embedding có còn chỗ không:

| GPU của máy chạy embedding | Embedding nên chạy bằng | Vì sao |
| --- | --- | --- |
| Qwen4 đang chạy trên card duy nhất | **CPU** (mặc định) | Strata chiếm ~21–23/24 GB. Embedding bản GPU cần thêm ~5,5 GB: không đủ chỗ, dễ làm hỏng cả Qwen4 |
| Qwen4 **tạm tắt** | **GPU** | Card rảnh. Nhanh hơn CPU khoảng 100 lần (số đo ở mục 3, bước 6). Phải chuyển về CPU **trước khi** bật lại Qwen4 |
| Có thêm card NVIDIA khác còn trống | **GPU**, chọn đúng card trống | Hai model ở hai card, không đụng nhau |

Cách bật bản GPU: mục 3, "(Tuỳ chọn) Chạy embedding bằng GPU".

Tình trạng của máy đang dùng ngày 23/12/2026: Qwen4 đang tạm tắt, embedding chạy bản GPU để nạp toàn bộ tài liệu ([mục 16](#16-nạp-tạm-toàn-bộ-trên-máy-linux)).

### 1.2. Vai trò từng máy

| Máy | Chạy gì | Lưu gì |
| --- | --- | --- |
| **Máy chạy embedding** (Linux) | Container `chatbot-embed`, cổng 8001, CPU hoặc GPU | Tệp model GGUF (`~/chatbot-embed/models/`). **Không** lưu tài liệu hay vector |
| **Máy chạy Qdrant** (cùng máy Linux) | Container `chatbot-qdrant`, cổng 6333 | **Toàn bộ vector và nội dung các đoạn** (`~/chatbot-embed/qdrant_storage/`) |
| **Máy chạy Qwen4** (cùng máy Linux) | Strata trên GPU, cổng 8068 | Model Qwen4 |
| **Máy nạp** (Windows) | `chatbot ingest`: đọc tệp, OCR, chia đoạn, gửi đi nhúng, ghi vào Qdrant | Thư mục `Documents\` (tài liệu gốc) · sổ ghi `data\registry.sqlite` (tệp nào đã nạp) · `data\chunks\*.json` (bản sao các đoạn, để xem lại) · `data\converted\` (bản chữ đã OCR, để xem lại) |
| **Máy hỏi đáp** (Windows; nên chính là máy nạp) | `chatbot ui` / `chatbot api` | Bản sao `Documents\` (để bấm mở tệp gốc trong phần nguồn) · CSDL hội thoại (SQL Server) |
| **Máy chạy rerank** (máy có GPU; có thể là máy hỏi đáp) | Server rerank, cổng 8002, chỉ dùng lúc hỏi. Chạy bằng `scripts\model_servers\start.py` với khối EMBED `"CHAY": False`, RERANK `"CHAY": True` (mục 5) | – |

**Khuyên dùng:** một máy Windows **luôn bật** vừa là máy nạp vừa là máy hỏi đáp. Lý do: `Documents\` chỉ phải giữ một chỗ, không phải đồng bộ. Laptop chỉ để thử: gập nắp là máy ngủ, lượt nạp dài bị đứt giữa chừng.

### 1.3. Luồng dữ liệu

```
 MÁY NẠP (Windows)                                         MÁY CHẠY EMBEDDING + QDRANT (Linux)
 ─────────────────────────────────────                     ───────────────────────────────────────────
 Documents\ ──► chatbot ingest
                 ① tính SHA-256, so với sổ ghi
                 ② đọc tệp + OCR + chia đoạn (tại máy nạp)
                 ③ văn bản 16 đoạn/lô ──── HTTP :8001 ────▶  chatbot-embed  (Qwen3-Embedding-4B)
                    ◀──────────────── vector 2560 chiều ───┘
                 ④ vector + nội dung ───── HTTP :6333 ────▶  chatbot-qdrant (lưu, lập chỉ mục)
                 ⑤ ghi sổ ghi + data\chunks\*.json

 MÁY HỎI ĐÁP (Windows)                                     GỌI SANG
 ─────────────────────────────────────                     ───────────────────────────────────────────
 câu hỏi ──► chatbot ui / api
                 ⑥ vector câu hỏi ──────── HTTP :8001 ────▶  máy chạy embedding (cùng model lúc nạp)
                 ⑦ tìm 40 đoạn gần nhất ── HTTP :6333 ────▶  máy chạy Qdrant
                 ⑧ rerank ─────────────── HTTP :8002 ────▶  máy chạy rerank
                 ⑨ trả lời ────────────── HTTP :8068 ────▶  máy chạy Qwen4 (Strata)
```

Giải thích từng bước:

1. **①** Máy nạp tính mã băm SHA-256 của từng tệp trong `Documents\`. Mã băm trùng với lần nạp thành công trước (lưu trong sổ ghi) → tệp không đổi, bỏ qua. Nhờ vậy mỗi lần chạy chỉ xử lý tệp mới hoặc đã sửa.
2. **②** Phần nặng nhất – đọc PDF/Word/Excel, OCR bản scan, chia đoạn – chạy trên **máy nạp**, tức là máy gõ lệnh `chatbot ingest`, không phải máy chạy embedding. Lý do:
   - **Máy chạy embedding chỉ là dịch vụ "nhận chữ, trả vector".** Hai container trên máy Linux chỉ có llama-server (model embedding) và Qdrant. Chúng nhận văn bản qua HTTP, không có Docling/EasyOCR và không thấy thư mục `Documents\`.
   - **CPU hay GPU của máy nạp?** Mặc định là CPU, vì `requirements.txt` trên Windows cài torch bản CPU. Máy nạp có card NVIDIA thì nên chuyển sang GPU, OCR nhanh hơn nhiều: [HUONG_DAN.md, mục 7.2, "Đọc PDF/OCR bằng GPU"](HUONG_DAN.md#72-chia-đoạn).
   - **Vì sao thường ngày không đưa OCR sang máy Linux?** GPU máy đó dành cho Qwen4. OCR bằng CPU của nó thì chỉ dời tải nặng sang đúng máy đang phục vụ người dùng. Ngoại lệ: khi **tạm tắt Qwen4**, GPU rảnh thì chuyển tạm cả lượt nạp sang đó được – [mục 16](#16-nạp-tạm-toàn-bộ-trên-máy-linux).
   - Chỉ tệp **mới/sửa** mới phải đọc lại (bước ①), nên sau lần nạp đầu, phần này thường rất nhanh. Lần đầu có nhiều PDF scan thì đây là chỗ tốn thời gian nhất: dùng GPU như trên, hoặc chia nạp nhiều đợt bằng `--match`.
3. **③** Văn bản các đoạn gửi sang máy chạy embedding theo lô 16 đoạn. Máy này chỉ biến văn bản thành vector rồi trả lại, không giữ gì.
4. **④** Máy nạp ghi vector + nội dung đoạn vào máy chạy Qdrant. Thứ tự là "nhúng xong rồi mới xoá đoạn cũ của tệp và ghi đoạn mới", nên nếu nhúng lỗi giữa chừng thì dữ liệu cũ của tệp vẫn còn.
5. **⑤** Ghi kết quả vào sổ ghi (ok hoặc lỗi). Tệp lỗi không làm dừng cả lượt, lần chạy sau tự thử lại.
6. **⑥–⑨** Lúc hỏi: câu hỏi cũng phải được nhúng bằng **cùng model** để so được với vector tài liệu; sau đó tìm trong Qdrant, rerank, đưa cho Qwen4 viết câu trả lời.

### 1.4. Cổng, khoá và chiều kết nối

| Cổng | Dịch vụ (máy) | Ai gọi vào | Khoá |
| --- | --- | --- | --- |
| 8001 | Embedding (máy chạy embedding) | Máy nạp, máy hỏi đáp | `EMBED_API_KEY` – header `Authorization: Bearer <khoá>` |
| 6333 | Qdrant API + dashboard (máy chạy Qdrant) | Máy nạp, máy hỏi đáp, trình duyệt | `QDRANT_API_KEY` – header `api-key: <khoá>` |
| 8002 | Rerank (máy chạy rerank) | Máy hỏi đáp | **Cũng là** `EMBED_API_KEY` (chatbot dùng chung một khoá cho embedding và rerank) |
| 8068 | Strata (máy chạy Qwen4) | Máy hỏi đáp | `API_KEY` |

Mọi kết nối đều **từ máy nạp / máy hỏi đáp đi tới**; máy Linux không chủ động gọi ra máy nào. Vì vậy chỉ cần mở tường lửa trên máy được gọi.

### 1.5. Bốn thứ bắt buộc phải khớp giữa các máy

| # | Phải khớp | Ở đâu | Sai thì sao |
| --- | --- | --- | --- |
| 1 | Khoá embedding | `EMBED_API_KEY` trong `~/chatbot-embed/.env` (Linux) = `EMBED_API_KEY` trong `.env` chatbot (mọi máy Windows) = khoá server rerank | Lỗi `401` khi nạp / khi hỏi |
| 2 | Khoá Qdrant | `QDRANT_API_KEY` hai bên giống nhau | Lỗi `401 Unauthorized` / "Must provide an API key" |
| 3 | **Model embedding** | `EMBED_MODEL_FILE` (Linux) ↔ `EMBED_MODEL` (`.env` chatbot, Windows) ↔ model của server tạo vector câu hỏi | Tên collection sai (không thấy dữ liệu) hoặc vector không so được (tìm ra kết quả vô nghĩa) |
| 4 | Thư mục tài liệu | Máy hỏi đáp có cùng nội dung `Documents\` với máy nạp | Bấm mở tệp nguồn không được |

Tên collection sinh tự động từ `EMBED_MODEL`: `Qwen3-Embedding-4B` → `docs__qwen3-embedding-4b`. Số chiều vector cho biết model thật sự đang chạy: **4B = 2560**, **0.6B = 1024**.

### 1.6. Khi một máy tắt

| Máy tắt | Ảnh hưởng | Khi bật lại |
| --- | --- | --- |
| Máy chạy embedding | Không nạp được (tệp đang xử lý ghi lỗi); không hỏi được (không tạo được vector câu hỏi) | Docker tự chạy lại container; chạy lại `chatbot ingest` để nạp các tệp lỗi |
| Máy chạy Qdrant | Không nạp được; không hỏi được (không tìm được đoạn nào). Dữ liệu trên đĩa vẫn còn | Như trên |
| Máy chạy Qwen4 | Vẫn nạp được; hỏi thì không có câu trả lời | Xem [HUONG_DAN_STRATA_LINUX.md](HUONG_DAN_STRATA_LINUX.md) |
| Máy nạp | Không cập nhật được tài liệu mới. Máy hỏi đáp là máy khác thì vẫn hỏi được bình thường; cùng một máy thì cũng không hỏi được | Chạy lại `chatbot api`, rồi `chatbot ingest` |
| Máy chạy rerank | Hỏi vẫn được nhưng có cảnh báo, chất lượng kém hơn (không rerank) | Chạy lại server rerank |

---

## 2. Chuẩn bị

### 2.1. Máy Linux

Cột "Giá trị" là của máy đang dùng (đo ngày 17/12/2026), để bạn so với máy của mình. Cột "Yêu cầu" là mức tối thiểu:

| Hạng mục | Giá trị | Yêu cầu |
| --- | --- | --- |
| Máy | Dell Precision 7960 Tower, Ubuntu, tài khoản `quan` | – |
| CPU | 24 luồng (`nproc`) | ≥ 8 luồng |
| RAM | 125 GB, còn ~104 GB dùng được | Còn trống ≥ 8 GB (model 4B Q8 ~4,3 GB + bộ đệm) |
| Đĩa | Còn 108 GB (đã dùng 88%) | ≥ 10 GB |
| GPU | RTX 4500 Ada 24 GB, Strata dùng ~21 GB khi bật | Không bắt buộc. Muốn chạy embedding bằng GPU: card NVIDIA còn trống ≥ 6 GB |
| Docker | 29.8.1, Compose v5.5.1 | Docker + Compose v2 trở lên |

### 2.2. Máy nạp (Windows)

- Đã cài chatbot theo [HUONG_DAN.md, mục 2](HUONG_DAN.md#2-cài-đặt-từ-đầu) (môi trường ảo, `.env`, `chatbot check` chạy được).
- Có thư mục `Documents\` chứa tài liệu.
- Lần nạp đầu tiên trên máy mới cần Internet để Docling/EasyOCR tải model đọc bố cục và OCR (vài trăm MB).

### 2.3. Tệp cần có trong dự án

```
deploy\linux_embedding\
├─ docker-compose.yml       khai báo 2 container: chatbot-embed (8001, CPU), chatbot-qdrant (6333)
├─ docker-compose.gpu.yml   (tuỳ chọn) bản GPU cho chatbot-embed – chỉ khi card NVIDIA còn trống
├─ .env.example             mẫu cấu hình: khoá, tên tệp model, số luồng CPU, (tuỳ chọn) GPU
└─ bench_embed.py           đo tốc độ embedding, ước tính thời gian nạp
```

Các tệp này để dòng kiểu Linux (LF). **Đừng đổi sang CRLF**, nếu không khoá trong `.env` có thể dính ký tự thừa và báo `401`.

---

## 3. Cài đặt trên máy Linux (bước 1–7)

Các lệnh bắt đầu bằng `$` gõ trong Terminal của máy Linux (gõ trực tiếp, hoặc từ PowerShell qua `ssh <tài khoản>@<IP máy Linux>`, ví dụ `ssh quan@172.16.34.102`). Lệnh `PS>` gõ trong PowerShell trên Windows. Khi gõ, bỏ `$ ` / `PS> ` ở đầu.

### Bước 1 – Kiểm tra máy

```bash
$ nproc                                       # số luồng CPU
$ lscpu | grep -E "Model name|Core\(s\) per socket|Thread\(s\) per core"   # số nhân thật
$ free -h                                     # cột "available" >= 8 GB
$ df -h ~                                     # "Avail" >= 10 GB
$ nvidia-smi                                  # GHI LẠI số MiB đang dùng để so ở bước 5
# Đã cài Docker và Docker Compose chưa: phải in ra hai số phiên bản
$ docker --version && docker compose version
$ ss -ltn | grep -E ':(8001|6333)\b'          # KHÔNG in gì = hai cổng còn trống
# Tài khoản có trong nhóm docker không: có thì mới gõ được lệnh docker mà không cần sudo.
# || = chỉ in câu phía sau khi không tìm thấy
$ groups | grep -w docker || echo "CHƯA có quyền docker"
```

- `CHƯA có quyền docker` → chạy `sudo usermod -aG docker $USER`, đăng xuất rồi đăng nhập lại (hoặc khởi động lại máy). `-aG docker` = thêm vào nhóm `docker`, giữ các nhóm đang có; `$USER` = tài khoản đang đăng nhập. Phải đăng nhập lại vì danh sách nhóm chỉ được đọc lúc đăng nhập.
- Cổng 8001/6333 đã bị chiếm → đổi cổng bên trái trong `ports:` của `docker-compose.yml` (ví dụ `"8011:8080"`) và dùng cổng mới ở mọi chỗ trong tài liệu này.
- Bảo đảm Docker tự chạy khi khởi động máy: `sudo systemctl enable docker`.

### Bước 2 – Chép bộ tệp sang Linux

Trên Windows, tại thư mục dự án:

```powershell
# Vào thư mục dự án, vì lệnh scp dưới ghi đường dẫn tính từ đây (deploy\...)
PS> cd "D:\8. Project\AI_chatbot"
# dạng chung: scp -r <thư mục cần chép> <tài khoản>@<IP máy Linux>:<thư mục đích>
PS> scp -r deploy\linux_embedding quan@172.16.34.102:~/chatbot-embed
```

Lệnh này tạo thư mục `chatbot-embed` trong thư mục nhà của tài khoản Linux, bên trong là toàn bộ tệp của `linux_embedding`. Phải chép vì Docker trên máy Linux đọc `docker-compose.yml` và `.env` ngay tại máy đó.

Muốn đặt ở chỗ khác thì đổi phần sau dấu `:`, ví dụ `quan@172.16.34.102:/home/quan/Desktop/Project/chatbot`, và thay `~/chatbot-embed` bằng thư mục đó trong mọi lệnh sau này.

- **Thư mục đích phải chưa có.** Nếu đã có, `scp` tạo thêm một tầng con `chatbot-embed/linux_embedding` và các lệnh sau sẽ không tìm thấy tệp.

- `scp` có sẵn trên Windows 10/11. Lần đầu sẽ hỏi `Are you sure you want to continue connecting` → gõ `yes`, rồi nhập mật khẩu tài khoản Linux.
- Báo `Connection refused` → máy Linux chưa bật SSH: `sudo apt install -y openssh-server`. Hoặc chép các tệp trong `deploy\linux_embedding\` bằng USB / thư mục chia sẻ vào `~/chatbot-embed/`.
- Chép bằng USB thì tệp `.env.example` bắt đầu bằng dấu chấm, là tệp ẩn: bật hiện tệp ẩn (Ctrl+H trong trình quản lý tệp).

Trên Linux:

```bash
# Vào thư mục chứa docker-compose.yml: lệnh docker compose tìm tệp này và .env ở thư mục đang đứng
$ cd ~/chatbot-embed
# Tạo trước 3 thư mục chứa model, dữ liệu Qdrant, bản sao lưu Qdrant. Không tạo thì Docker tự tạo
# bằng quyền root, sau đó bạn không chép được model vào. -p = đã có thì không báo lỗi
$ mkdir -p models qdrant_storage qdrant_snapshots
$ ls -la                         # thấy: docker-compose.yml  .env.example  bench_embed.py  models/ ...
```

### Bước 3 – Đặt tệp model vào `models/`

**Cách 1 – tải thẳng trên Linux** (~4,3 GB; `-c` cho phép tải tiếp nếu đứt mạng):

```bash
# Để đường dẫn models/ trong lệnh dưới đúng chỗ
$ cd ~/chatbot-embed
# -c = tải tiếp phần còn dở; -O <tệp> = lưu đúng tên này (phải trùng EMBED_MODEL_FILE trong .env);
# dấu \ ở cuối dòng = lệnh còn tiếp ở dòng sau, chép cả hai dòng
$ wget -c -O models/Qwen3-Embedding-4B-Q8_0.gguf \
    https://huggingface.co/Qwen/Qwen3-Embedding-4B-GGUF/resolve/main/Qwen3-Embedding-4B-Q8_0.gguf
$ ls -lh models/                 # khoảng 4,0–4,3 GB
```

**Cách 2 – chép từ một máy Windows đã có sẵn tệp này** (máy đã chạy `setup.py` với khối EMBED `"CHAY": True`, `"SIZE": "4B"`). Dùng khi máy Linux không ra được Internet, hoặc khi máy Windows đó cũng chạy embedding và bạn muốn chắc chắn hai bên dùng đúng một tệp model (vector mới so được với nhau):

```powershell
# scp <tệp trên máy này> <tài khoản>@<IP máy Linux>:<thư mục đích>. Không có -r vì chỉ chép một tệp
PS> scp "D:\8. Project\AI_chatbot\models\Qwen3-Embedding-4B-Q8_0.gguf" quan@172.16.34.102:~/chatbot-embed/models/
```

**Chọn 4B hay 0.6B:**

| | Qwen3-Embedding-4B | Qwen3-Embedding-0.6B |
| --- | --- | --- |
| Tệp | `Qwen3-Embedding-4B-Q8_0.gguf` (~4,3 GB) | `Qwen3-Embedding-0.6B-Q8_0.gguf` (~0,6 GB) |
| Số chiều | 2560 | 1024 |
| Chất lượng tìm kiếm | Tốt hơn | Kém hơn |
| Tốc độ trên CPU | Chậm hơn ~6 lần | Nhanh |

Bắt đầu với 4B; nếu `bench_embed.py` (bước 6) cho thời gian nạp quá dài thì đổi 0.6B. Đường dẫn tải bản 0.6B: thay `4B` bằng `0.6B` ở cả hai chỗ trong lệnh `wget`.

### Bước 4 – Điền cấu hình `.env`

```bash
# Vào thư mục chứa docker-compose.yml: lệnh docker compose tìm tệp này và .env ở thư mục đang đứng
$ cd ~/chatbot-embed
# Tạo .env từ tệp mẫu: Docker Compose chỉ tự đọc tệp tên .env
$ cp .env.example .env
$ openssl rand -hex 24           # in một khoá ngẫu nhiên – dùng cho QDRANT_API_KEY
# Mở trình soạn thảo để điền khoá và số luồng (bảng dưới)
$ nano .env
```

Trong `nano`: sửa bằng bàn phím; **Ctrl+O**, Enter để lưu; **Ctrl+X** để thoát.

| Biến | Giá trị | Giải thích |
| --- | --- | --- |
| `EMBED_API_KEY` | Chép **đúng** `EMBED_API_KEY` trong `.env` của chatbot trên Windows | Máy Windows gửi khoá này khi gọi embedding và rerank |
| `EMBED_MODEL_FILE` | `Qwen3-Embedding-4B-Q8_0.gguf` | Tên tệp trong `models/`, phân biệt hoa thường |
| `EMBED_THREADS` | Số nhân thật trừ 2 (máy 12 nhân × 2 luồng → `10`) | Số luồng llama.cpp dùng. Vượt số nhân thật thường không nhanh hơn |
| `EMBED_CPUS` | Bằng `EMBED_THREADS` | Docker giới hạn container không dùng quá ngần này nhân, chừa phần còn lại cho Strata và hệ thống. Phải ≤ `nproc` |
| `EMBED_CONTEXT` | `4096` | Độ dài tối đa một đoạn (token), giống server trên Windows |
| `QDRANT_API_KEY` | Khoá vừa tạo bằng `openssl` | Sẽ điền giống vào `.env` của chatbot |

Không viết chú thích ở cuối dòng giá trị, không để dấu cách quanh dấu `=`.

Bảo vệ tệp chứa khoá: `chmod 600 .env` (chỉ chủ tệp được đọc và ghi, tài khoản khác trên máy không xem được).

### Bước 5 – Chạy hai container

```bash
# Vào thư mục chứa docker-compose.yml: lệnh docker compose tìm tệp này và .env ở thư mục đang đứng
$ cd ~/chatbot-embed
$ docker compose config --quiet && echo "CẤU HÌNH HỢP LỆ"     # kiểm tra trước khi chạy (mục 4.1)
$ docker compose up -d                                        # lần đầu tải 2 image (vài trăm MB)
# Xem trạng thái: cả hai container phải "Up"
$ docker compose ps
$ docker compose logs -f embed       # chờ dòng "server is listening on http://0.0.0.0:8080" rồi Ctrl+C
$ nvidia-smi                         # bản CPU: số MiB phải KHÔNG đổi so với bước 1
```

- `up -d`: tạo và chạy nền. Ctrl+C khi xem log **không** tắt container.
- `restart: unless-stopped` trong `docker-compose.yml`: container tự chạy lại khi lỗi và khi khởi động lại máy (trừ khi bạn đã chủ động `docker compose stop`).

### Bước 6 – Đo tốc độ

```bash
# Script đọc khoá trong .env ở thư mục này
$ cd ~/chatbot-embed
$ nano bench_embed.py                # sửa SO_DOAN = số đoạn dự kiến (hiện có ~1.800; "chatbot status" trên Windows cho biết)
# Gửi 3 lô đoạn văn mẫu tới server embedding, đo giây/đoạn rồi ước tính thời gian nạp. Không ghi gì vào Qdrant
$ python3 bench_embed.py
```

Kết quả đo trên máy đang dùng, **chạy bằng CPU** (24 luồng, 125 GB RAM):

```
Lô 1/3:   80.1 giây cho 16 đoạn (~512 token/đoạn, vector 2560 chiều)
Lô 2/3:   79.5 giây cho 16 đoạn (~512 token/đoạn, vector 2560 chiều)
Lô 3/3:   79.2 giây cho 16 đoạn (~512 token/đoạn, vector 2560 chiều)

Trung bình: 4.96 giây/đoạn
Ước tính nhúng 1833 đoạn: 151 phút (~2.5 giờ)
```

Cùng máy đó, **chạy bằng GPU** (RTX 4500 Ada 24 GB):

```
Lô 1/3:    0.8 giây cho 16 đoạn (~512 token/đoạn, vector 2560 chiều)
Lô 2/3:    0.8 giây cho 16 đoạn (~512 token/đoạn, vector 2560 chiều)
Lô 3/3:    0.8 giây cho 16 đoạn (~512 token/đoạn, vector 2560 chiều)

Trung bình: 0.05 giây/đoạn
Ước tính nhúng 1833 đoạn: 2 phút (~0.0 giờ)
```

Đọc kết quả:

- Cùng 1.833 đoạn: CPU mất khoảng **2,5 giờ**, GPU khoảng **2 phút**. Vì vậy nên dùng GPU khi card còn trống, nhất là lần nạp đầu.
- `vector 2560 chiều` → đúng model 4B (0.6B là 1024).
- **Tìm số luồng tốt nhất:** đổi `EMBED_THREADS` và `EMBED_CPUS` (ví dụ 8, 10, 12) → `docker compose up -d` (chỉ tạo lại container embedding, Qdrant không bị ảnh hưởng) → chạy lại `bench_embed.py`. Chọn số cho kết quả nhanh nhất mà Strata vẫn trả lời bình thường.
- Đây chỉ là thời gian **embedding**. Tổng thời gian `chatbot ingest` còn cộng thêm phần đọc tệp + OCR trên máy nạp (PDF scan ~25 giây/trang trên CPU), thường lâu hơn embedding nhiều (mục 7.1).

### Bước 7 – Tường lửa

```bash
# ufw = tường lửa của Ubuntu. Xem đang bật hay tắt, và đang cho phép những gì
$ sudo ufw status
```

- `Status: inactive` → không cần làm gì.
- `Status: active` → tường lửa đang chặn, phải mở hai cổng cho mạng nội bộ (`172.16.0.0/16` = mọi máy có IP `172.16.x.x`, là ví dụ; thay bằng dải mạng của bạn):
  ```bash
  # allow from <dải mạng> = chỉ cho máy trong dải này; to any port 8001 proto tcp = vào đúng cổng 8001 (embedding)
  $ sudo ufw allow from 172.16.0.0/16 to any port 8001 proto tcp
  # Tương tự cho cổng 6333 (Qdrant). Không mở cho mọi nơi, vì Qdrant chứa nội dung tài liệu
  $ sudo ufw allow from 172.16.0.0/16 to any port 6333 proto tcp
  ```

Kiểm tra từ Windows (thay `172.16.34.102` bằng IP máy Linux của bạn):

```powershell
PS> Test-NetConnection 172.16.34.102 -Port 8001      # TcpTestSucceeded : True
PS> Test-NetConnection 172.16.34.102 -Port 6333      # TcpTestSucceeded : True
```

Trình duyệt trên Windows: `http://<IP máy chạy embedding>:8001/health` hiện `{"status":"ok"}`; `http://<IP máy chạy Qdrant>:6333/dashboard` mở được trang Qdrant.

### (Tuỳ chọn) Chạy embedding bằng GPU

Mặc định embedding chạy **CPU** vì card duy nhất của máy Linux thường dành cho Qwen4 (Strata). Dùng bản GPU trong hai trường hợp: máy có card NVIDIA khác **còn trống**, hoặc **Qwen4 đang tạm tắt**.

> **Không bật khi Strata đang chạy trên card đó.** Model 4B chiếm khoảng 5,5 GB VRAM (đo ngày 23/12/2026). Card thiếu bộ nhớ thì container không lên được, hoặc tệ hơn là chiếm phần VRAM Strata cần. Bật bản GPU nhờ tạm tắt Qwen4 thì phải chuyển về CPU **trước khi** bật lại Qwen4 (mục 16.7).

**Cách hoạt động.** Thư mục có thêm tệp `docker-compose.gpu.yml`. Tệp này **ghi đè** dịch vụ `embed` của `docker-compose.yml`: đổi image sang bản CUDA, cấp một card NVIDIA cho container, đưa model lên GPU. Tên dịch vụ (`embed`), container (`chatbot-embed`), cổng 8001, khoá đều giữ nguyên, nên phía Windows **không phải sửa gì** và mọi lệnh khác trong tài liệu dùng y như cũ. Bật/tắt bằng một dòng `COMPOSE_FILE` trong `.env`: Docker Compose tự đọc dòng này để biết dùng những tệp nào.

**G1. Chọn card còn trống:**

```bash
# Hỏi driver đúng 4 cột: số thứ tự, tên card, VRAM đang dùng, VRAM tổng; --format=csv = in dạng bảng gọn
$ nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv
index, name, memory.used [MiB], memory.total [MiB]
0, NVIDIA RTX 4500 Ada Generation, 21166 MiB, 24570 MiB      <- Strata, KHÔNG dùng
1, NVIDIA RTX A4000, 0 MiB, 16376 MiB                         <- còn trống, dùng card này
$ nvidia-smi -L                     # mã UUID từng card (dùng thay số thứ tự nếu muốn cố định)
```

(Ví dụ trên là máy có hai card.) Ghi lại **số `index`** của card trống (ở ví dụ là `1`) và driver (`nvidia-smi`, góc trên: `Driver Version`). Máy chỉ có một card và Qwen4 đã tắt thì dùng card đó: `EMBED_GPU_ID=0`.

**G2. Kiểm tra Docker dùng được GPU** (cần NVIDIA Container Toolkit):

```bash
# Chạy thử một container Ubuntu: --gpus all = cho nó thấy mọi card; nvidia-smi -L = liệt kê card;
# --rm = xong thì tự xoá container, không để lại gì
$ docker run --rm --gpus all ubuntu nvidia-smi -L
```

- In ra danh sách card → đã có, sang G3.
- Báo `could not select device driver "" with capabilities: [[gpu]]` → chưa có. Cài (cần quyền sudo):

  ```bash
  # 1. Tải khoá công khai của NVIDIA; gpg --dearmor đổi sang dạng apt đọc được. apt dùng khoá này để
  #    kiểm tra gói tải về đúng là của NVIDIA
  $ curl -fsSL https://nvidia.github.io/libnvidia-container/gpgkey | sudo gpg --dearmor -o /usr/share/keyrings/nvidia-container-toolkit-keyring.gpg
  # 2. Thêm kho phần mềm của NVIDIA vào apt (toolkit không có trong kho của Ubuntu). sed chèn thêm đường dẫn
  #    tới khoá ở bước 1; sudo tee ghi kết quả vào tệp thuộc quyền root
  $ curl -s -L https://nvidia.github.io/libnvidia-container/stable/deb/nvidia-container-toolkit.list \
      | sed 's#deb https://#deb [signed-by=/usr/share/keyrings/nvidia-container-toolkit-keyring.gpg] https://#g' \
      | sudo tee /etc/apt/sources.list.d/nvidia-container-toolkit.list
  # 3. Đọc lại danh sách gói (để thấy kho vừa thêm) rồi cài toolkit
  $ sudo apt-get update && sudo apt-get install -y nvidia-container-toolkit
  # 4. Khai báo NVIDIA trong cấu hình của Docker (/etc/docker/daemon.json)
  $ sudo nvidia-ctk runtime configure --runtime=docker
  # 5. Khởi động lại Docker để nhận cấu hình đó
  $ sudo systemctl restart docker
  ```

  `systemctl restart docker` **khởi động lại mọi container** trên máy. Nếu Strata chạy trong Docker thì Qwen4 sẽ gián đoạn vài phút, nên làm ngoài giờ. (Strata đang dùng GPU qua Docker thì nhiều khả năng toolkit đã có sẵn.)

**G3. Sửa `~/chatbot-embed/.env`** (mục 6 của `.env.example`; tệp `.env` tạo từ bản cũ thì chép thêm khối này vào cuối):

```ini
COMPOSE_FILE=docker-compose.yml:docker-compose.gpu.yml
EMBED_GPU_ID=1
EMBED_GPU_LAYERS=99
EMBED_GPU_IMAGE=ghcr.io/ggml-org/llama.cpp:server-cuda
```

| Biến | Ý nghĩa |
| --- | --- |
| `COMPOSE_FILE` | Có dòng này (không có `#` ở đầu) = dùng bản GPU. Hai tệp cách nhau dấu `:`. Xoá dòng / thêm `#` = quay lại CPU |
| `EMBED_GPU_ID` | Card dùng cho embedding: `index` ở G1 (`0`, `1`...) hoặc UUID `GPU-...`. Container chỉ thấy đúng card này |
| `EMBED_GPU_LAYERS` | Số lớp model đặt trên GPU. `99` = tất cả (nhanh nhất). Card thiếu bộ nhớ thì giảm (ví dụ `20`): phần còn lại chạy CPU |
| `EMBED_GPU_IMAGE` | `...:server-cuda` (CUDA 12, chạy với driver ≥ 525 – an toàn nhất) hoặc `...:server-cuda13` (driver ≥ 580) |

`EMBED_THREADS`, `EMBED_CPUS` vẫn có hiệu lực nhưng ít quan trọng (CPU gần như rảnh khi chạy GPU). Model, khoá, `EMBED_CONTEXT` dùng chung với bản CPU.

**G4. Kiểm tra cấu hình rồi chạy:**

```bash
# Vào thư mục chứa docker-compose.yml: lệnh docker compose tìm tệp này và .env ở thư mục đang đứng
$ cd ~/chatbot-embed
# Đọc thử .env + tệp compose, chưa chạy gì. --quiet = không in nội dung (nội dung có khoá);
# && = chỉ in chữ phía sau khi lệnh trước không lỗi
$ docker compose config --quiet && echo "CẤU HÌNH HỢP LỆ"
$ docker compose config | grep -E "image:|device_ids|-ngl" -A1     # phải thấy server-cuda, đúng card, -ngl 99
$ docker compose up -d               # tải image CUDA (~2–3 GB) lần đầu; tự thay container embed CPU -> GPU
# Đọc log, chỉ giữ các dòng cho biết model đã lên GPU chưa. grep -E = tìm một trong các từ, -i = không phân biệt hoa thường
$ docker compose logs embed | grep -Ei "CUDA0|offloaded|listening|error"
$ nvidia-smi                         # card EMBED_GPU_ID tăng thêm vài GB; card của Strata KHÔNG đổi
```

Đúng khi log có dòng dạng `offloaded 37/37 layers to GPU` (số lớp tuỳ model) và `server is listening`. Qdrant không bị khởi động lại.

**G5. So tốc độ** bằng `python3 bench_embed.py` (bước 6). Nạp hàng loạt dùng bản nào nhanh hơn thì giữ bản đó.

**Quay lại CPU:** thêm `#` ở đầu dòng `COMPOSE_FILE` → `docker compose up -d` (container embed được tạo lại bằng bản CPU) → `nvidia-smi` thấy card được trả lại.

**Dừng bản đang chạy và chuyển CPU ↔ GPU** (chi tiết):

Trước khi chuyển:

- **Không để `chatbot ingest` chạy** trong lúc chuyển (xem trên máy nạp; tạm tắt task nạp hằng đêm nếu trùng giờ). Đang nạp mà embedding tắt thì các tệp đang xử lý bị ghi lỗi; lần nạp sau tự làm lại, không mất dữ liệu.
- Máy hỏi đáp cũng gọi server embedding này để tạo vector câu hỏi, nên câu hỏi trong lúc chuyển (vài chục giây đến vài phút, lần đầu lâu hơn vì tải image CUDA) sẽ báo lỗi embedding. Nên làm lúc ít người dùng.

**Cách 1 – chỉ dừng embedding, Qdrant vẫn chạy (khuyên dùng):**

```bash
# Vào thư mục chứa docker-compose.yml: lệnh docker compose tìm tệp này và .env ở thư mục đang đứng
$ cd ~/chatbot-embed
$ docker compose ps                        # xem đang chạy gì: chatbot-embed, chatbot-qdrant
$ docker inspect -f '{{.Config.Image}}' chatbot-embed     # bản đang chạy: ...:server = CPU, ...:server-cuda = GPU

$ docker compose stop embed                # 1. dừng container embedding
$ docker compose rm -f embed               # 2. xoá container đã dừng (KHÔNG xoá model, KHÔNG đụng Qdrant)

$ nano .env                                # 3. bỏ dấu # ở dòng COMPOSE_FILE (sang GPU)
                                           #    hoặc thêm # (về CPU); lưu: Ctrl+O, Enter, Ctrl+X
$ grep -n "^COMPOSE_FILE" .env             #    sang GPU: phải in ra dòng đó; về CPU: không in gì
# Kiểm tra lại .env sau khi sửa, trước khi chạy: sai thì dừng ở đây, chưa ảnh hưởng gì
$ docker compose config --quiet && echo "CẤU HÌNH HỢP LỆ"

$ docker compose up -d embed               # 4. tạo + chạy container embed theo bản mới
$ docker compose ps                        # chatbot-embed "Up"; chatbot-qdrant vẫn "Up" từ trước
$ docker inspect -f '{{.Config.Image}}' chatbot-embed     # sang GPU phải là ...:server-cuda
$ docker compose logs -f embed             # 5. chờ "offloaded N/N layers to GPU" và
                                           #    "server is listening", rồi Ctrl+C
$ nvidia-smi                               # 6. GPU: card EMBED_GPU_ID tăng vài GB, card Strata không đổi
                                           #    CPU: card EMBED_GPU_ID trở về như trước
$ curl -s http://127.0.0.1:8001/health     # {"status":"ok"}
```

| Lệnh | Làm gì | Có xoá dữ liệu không |
| --- | --- | --- |
| `docker compose stop embed` | Dừng container (vẫn còn, chạy lại được bằng `start`) | Không |
| `docker compose rm -f embed` | Xoá container **đã dừng**. Model nằm ở `models/` trên máy Linux, không nằm trong container | Không |
| `docker compose up -d embed` | Đọc lại `.env` + các tệp compose, tạo container mới đúng cấu hình rồi chạy nền | Không |

Bước 1–2 không bắt buộc: chỉ cần sửa `.env` rồi `docker compose up -d`, Compose cũng tự thay container. Dừng và xoá trước thì chắc chắn container cũ đã tắt (trả lại cổng 8001 và CPU/GPU) trước khi container mới chạy, dễ theo dõi từng bước hơn.

> **Không dùng `docker compose start` hay `restart` để chuyển bản.** Hai lệnh này chạy lại **container cũ với cấu hình cũ**: sửa `.env` xong mà dùng chúng thì vẫn là bản cũ. Muốn áp dụng thay đổi trong `.env` hay tệp compose thì luôn dùng `docker compose up -d`.

**Cách 2 – dừng hẳn cả embedding lẫn Qdrant** (ví dụ cần bảo trì máy, sao lưu `qdrant_storage/`):

```bash
# Vào thư mục chứa docker-compose.yml: lệnh docker compose tìm tệp này và .env ở thư mục đang đứng
$ cd ~/chatbot-embed
$ docker compose down                      # dừng + xoá 2 container và mạng nội bộ của chúng
$ nano .env                                # sửa dòng COMPOSE_FILE như Cách 1
# Kiểm tra lại .env sau khi sửa, trước khi chạy
$ docker compose config --quiet && echo "CẤU HÌNH HỢP LỆ"
$ docker compose up -d                     # tạo lại cả 2 container
# Cả hai container phải "Up"
$ docker compose ps
```

- `down` **không xoá dữ liệu**: vector và nội dung đoạn nằm ở thư mục `qdrant_storage/` trên máy Linux, model ở `models/`. Container chỉ là "vỏ chạy", tạo lại lúc nào cũng được.
- Trong lúc Qdrant dừng, cả nạp lẫn hỏi đáp đều không chạy được.
- Sau `down`, máy khởi động lại cũng **không** tự chạy container cho tới khi bạn `docker compose up -d`.

**Kiểm tra từ Windows sau khi chuyển:** `chatbot check` → dòng Embedding và Qdrant `[ OK ]`; thử một câu hỏi. Vector không đổi khi đổi CPU ↔ GPU (cùng model), không cần nạp lại.

Lưu ý:

- **Đổi CPU ↔ GPU không cần nạp lại tài liệu**: cùng tệp model, vector như nhau.
- Một server embedding chỉ cần **một** card. Máy có nhiều card trống thì vẫn chọn một card cho embedding, các card còn lại để dành việc khác.
- Lỗi thường gặp khi chạy bản GPU: mục 14 (các dòng có chữ "GPU").

---

## 4. Kiểm tra cấu hình Linux có hợp lệ không

Chạy lần lượt các mục dưới đây trong `~/chatbot-embed`. Mọi mục **đạt** thì cấu hình Linux hợp lệ.

### 4.1. Tệp cấu hình

```bash
# Đọc thử .env + tệp compose, chưa chạy gì. --quiet = không in nội dung (nội dung có khoá);
# && = chỉ in chữ phía sau khi lệnh trước không lỗi
$ docker compose config --quiet && echo "CẤU HÌNH HỢP LỆ"
```

| Kết quả | Nghĩa | Sửa |
| --- | --- | --- |
| `CẤU HÌNH HỢP LỆ` | Cú pháp đúng, đủ biến bắt buộc | – |
| `required variable EMBED_API_KEY is missing a value: Hay dien EMBED_API_KEY trong .env` | Biến đó trống / chưa có `.env` | Điền vào `.env` (bước 4) |
| `yaml: line ...` | `docker-compose.yml` bị sửa sai cú pháp | Chép lại tệp gốc từ dự án |

Không dùng `docker compose config` không có `--quiet` khi có người đứng cạnh: lệnh đó in ra cả khoá.

Kiểm tra thêm bằng mắt:

```bash
$ ls -lh models/$(grep ^EMBED_MODEL_FILE= .env | cut -d= -f2)   # phải thấy tệp ~4 GB, không báo "No such file"
$ grep -c $'\r' .env                                            # phải in 0 (không có ký tự CRLF)
```

`grep -c $'\r'` in số khác 0 → tệp có dòng kiểu Windows. Sửa: `sed -i 's/\r$//' .env docker-compose.yml` (xoá ký tự `\r` ở cuối mỗi dòng, ghi thẳng vào hai tệp). Windows kết thúc dòng bằng hai ký tự `\r\n`, Linux chỉ dùng `\n`: ký tự `\r` thừa dính vào cuối giá trị mà các lệnh `grep ... | cut` ở mục 4.1 và 4.4 lấy ra, nên khoá hoặc tên tệp nhìn đúng mà vẫn có thể bị báo `401` hay `No such file`.

### 4.2. Container chạy ổn định

```bash
# Trạng thái hiện tại của hai container
$ docker compose ps
# Số lần Docker đã phải chạy lại từng container: tăng dần = container cứ chạy rồi chết
$ docker inspect -f '{{.Name}} restart={{.RestartCount}} status={{.State.Status}}' chatbot-embed chatbot-qdrant
```

**Đạt:** cả hai `running`, `restart=0` (hoặc không tăng sau vài phút).

**Không đạt:** `restarting`, hoặc `RestartCount` tăng dần → container khởi động rồi chết liên tục; xem log mục 4.3.

### 4.3. Nhật ký khởi động

```bash
# logs embed = nhật ký của embedding; grep -E "a|b" = chỉ giữ dòng có một trong các từ này (nghĩa từng dòng: bảng dưới)
$ docker compose logs embed | grep -E "n_embd|file type|n_threads|listening|error|failed"
# Tương tự cho Qdrant; -i = không phân biệt chữ hoa, chữ thường
$ docker compose logs qdrant | grep -Ei "listening|error"
```

| Thấy | Nghĩa |
| --- | --- |
| `n_embd = 2560` (0.6B: 1024) | Model nạp đúng |
| `file type = Q8_0` | Đúng bản nén Q8_0 |
| `n_threads = 10` (số bạn đặt) | Số luồng đã nhận |
| `server is listening on http://0.0.0.0:8080` | Server embedding sẵn sàng |
| `failed to open` / `failed to load model` | Sai tên tệp hoặc tệp tải dở → kiểm tra `EMBED_MODEL_FILE`, tải lại (`wget -c`) |
| Qdrant: `Qdrant HTTP listening on 6333` | Qdrant sẵn sàng |

### 4.4. Dịch vụ trả lời đúng và có khoá bảo vệ

```bash
# Lấy hai khoá trong .env vào biến EK, QK để khỏi gõ khoá ra màn hình.
# grep ^TÊN= : tìm dòng bắt đầu bằng TÊN= · cut -d= -f2 : cắt theo dấu =, lấy phần thứ hai (giá trị)
$ EK=$(grep ^EMBED_API_KEY= .env | cut -d= -f2); QK=$(grep ^QDRANT_API_KEY= .env | cut -d= -f2)

# Server embedding còn sống không (địa chỉ này không cần khoá). -s = không in tiến trình tải
$ curl -s http://127.0.0.1:8001/health
# Đạt: {"status":"ok"}

# Cố ý gọi KHÔNG có khoá để chắc chắn server từ chối. -o /dev/null = bỏ nội dung trả về;
# -w "%{http_code}" = chỉ in mã kết quả; -H = kiểu dữ liệu gửi đi; -d = nội dung gửi
$ curl -s -o /dev/null -w "%{http_code}\n" -H "Content-Type: application/json" \
    -d '{"input":"thử"}' http://127.0.0.1:8001/v1/embeddings
# Đạt: 401  (không có khoá thì bị từ chối)

# Gọi CÓ khoá: tạo vector cho chữ "thử", rồi dùng python3 đếm số chiều của vector (biết đúng model chưa)
$ curl -s -H "Authorization: Bearer $EK" -H "Content-Type: application/json" \
    -d '{"input":"thử"}' http://127.0.0.1:8001/v1/embeddings | python3 -c "import sys,json;print(len(json.load(sys.stdin)['data'][0]['embedding']))"
# Đạt: 2560  (0.6B: 1024)

# Gọi Qdrant KHÔNG khoá: cũng phải bị từ chối
$ curl -s -o /dev/null -w "%{http_code}\n" http://127.0.0.1:6333/collections
# Đạt: 401  (Qdrant bắt buộc khoá)

# Gọi Qdrant CÓ khoá: liệt kê các collection (mỗi collection = một bộ vector)
$ curl -s -H "api-key: $QK" http://127.0.0.1:6333/collections
# Đạt: {"result":{"collections":[...]},"status":"ok",...}
```

### 4.5. Không ảnh hưởng Strata

```bash
$ nvidia-smi --query-gpu=memory.used --format=csv     # bằng số ghi ở bước 1
# CPU, RAM hai container đang dùng. --no-stream = in một lần rồi thoát, không cập nhật liên tục
$ docker stats --no-stream chatbot-embed chatbot-qdrant
```

- VRAM không đổi → không đụng GPU. (Bản GPU: chỉ card `EMBED_GPU_ID` tăng; card của Strata phải không đổi.)
- Khi đang nạp, `CPU %` của `chatbot-embed` tối đa khoảng `EMBED_CPUS × 100%` (10 nhân → ~1000%). Lúc nghỉ gần 0%.
- Thử hỏi Qwen4 trong lúc đang nạp: thấy chậm rõ rệt thì giảm `EMBED_THREADS`/`EMBED_CPUS` hoặc chỉ nạp vào ban đêm.

### 4.6. Bảng tóm tắt

| # | Kiểm tra | Đạt khi |
| --- | --- | --- |
| 1 | `docker compose config --quiet` | Không báo lỗi |
| 2 | Tệp model | Có trong `models/`, ~4 GB (4B) |
| 3 | `.env` | Không có CRLF; `EMBED_CPUS` ≤ `nproc` |
| 4 | `docker compose ps` | 2 container `running`, không restart liên tục |
| 5 | Log embed | `n_embd = 2560`, `server is listening` |
| 6 | `/health` | `{"status":"ok"}` |
| 7 | Gọi không khoá | 8001 và 6333 đều trả `401` |
| 8 | Gọi có khoá | Vector 2560 chiều; Qdrant trả danh sách collection |
| 9 | `nvidia-smi` | Bản CPU: VRAM không đổi. Bản GPU: chỉ card dùng cho embedding tăng ~5,5 GB |
| 10 | Từ Windows | `Test-NetConnection` cổng 8001, 6333 → `True` |

---

## 5. Cấu hình máy Windows nạp tài liệu (bước 8–9)

### Bước 8 – Sửa `.env` của chatbot

Trên máy nạp, mở `.env` của chatbot (`notepad "D:\8. Project\AI_chatbot\.env"`) và sửa các dòng sau (dòng nào chưa có thì thêm):

```ini
# Các IP dưới đây chỉ là ví dụ: thay bằng IP thật của từng máy.

# --- Embedding: IP của MÁY CHẠY EMBEDDING ---
EMBED_URL=http://172.16.34.102:8001/v1
EMBED_MODEL=Qwen3-Embedding-4B
EMBED_API_KEY=<giống EMBED_API_KEY trên Linux>

# --- Rerank: IP của MÁY CHẠY RERANK (chỉ dùng lúc hỏi), độc lập với embedding ---
#     rerank chạy ngay trên máy này thì ghi: http://127.0.0.1:8002/v1
RERANK_URL=http://172.16.34.250:8002/v1
RERANK_MODEL=Qwen3-Reranker-4B

# --- Qdrant: IP của MÁY CHẠY QDRANT ---
QDRANT_URL=http://172.16.34.102:6333
QDRANT_API_KEY=<giống QDRANT_API_KEY trên Linux>
```

| Biến | Ghi chú |
| --- | --- |
| `EMBED_URL` | Địa chỉ máy chạy embedding. Nó là máy khác với máy nạp nên phải ghi IP, không ghi `127.0.0.1` (`127.0.0.1` luôn nghĩa là "chính máy này"). Không còn `EMBED_TARGET`: mỗi server ghi thẳng địa chỉ của nó (HUONG_DAN.md mục 1.2, "Địa chỉ dịch vụ") |
| `EMBED_MODEL` | Đúng model của `EMBED_MODEL_FILE` trên Linux, viết như trên (`Qwen3-Embedding-4B` hoặc `Qwen3-Embedding-0.6B`). Quyết định tên collection |
| `RERANK_URL` / `RERANK_MODEL` | Máy đang chạy server rerank. Rerank chạy ngay trên máy nạp (ví dụ laptop) thì `http://127.0.0.1:8002/v1` + `Qwen3-Reranker-0.6B`. Rerank không liên quan tới vector đã lưu, model nào cũng được |
| `QDRANT_URL` | Có giá trị → dùng Qdrant server. Để trống → quay về thư mục `data\qdrant` |

Lưu tệp. Chatbot đang chạy (`ui`/`api`) phải tắt và mở lại mới nhận cấu hình mới.

#### Máy nạp có cần chạy server model (embedding/rerank) không?

**Không.** Khi embedding đã chạy trên Linux, máy nạp chỉ cần chạy `chatbot ingest`:

| Việc | Model cần | Chạy ở đâu | Máy nạp phải chạy `start.py`? |
| --- | --- | --- | --- |
| `chatbot ingest` (nạp tài liệu) | **Chỉ embedding** | Máy chạy embedding (cổng 8001) | **Không** |
| `chatbot ui` / `api` (hỏi đáp) | Embedding (vector câu hỏi) **+ rerank** | Máy chạy embedding (hoặc server khác cùng model, mục 11) và máy chạy rerank | Chỉ khi máy đó **cũng** là máy chạy rerank, và khi đó chỉ chạy rerank |

Vì sao: `chatbot ingest` đọc tệp → chia đoạn → gửi các đoạn sang Linux để nhúng → ghi vào Qdrant. Rerank không có trong quy trình nạp; nó chỉ chấm lại các đoạn tìm được **khi có câu hỏi**.

Theo vai trò của máy Windows:

- **Chỉ nạp, không hỏi:** không chạy server nào. Nếu trước đây đã chạy thì tắt đi để nhả VRAM: `.venv\Scripts\python scripts\model_servers\stop.py`. `chatbot check` báo `Rerank` lỗi là bình thường. Muốn hết báo lỗi: thêm `RERANK_ENABLED=false` vào `.env` của máy này (bật lại nếu sau này dùng máy này để hỏi).
- **Vừa nạp vừa hỏi, rerank chạy ngay trên máy này:** trong `scripts\model_servers\config.py`, khối của máy này (`MAY_NAY`), đặt `"EMBED": {"CHAY": False, ...}` và `"RERANK": {"CHAY": True, ...}` rồi:

  ```powershell
  .venv\Scripts\python scripts\model_servers\stop.py     # tắt cả hai (kể cả server embedding đang chạy thừa)
  .venv\Scripts\python scripts\model_servers\start.py    # chỉ chạy rerank: in "Bỏ qua server embedding ..."
  ```

  Trong `.env`: `RERANK_URL=http://127.0.0.1:8002/v1` và `RERANK_MODEL` đúng `SIZE` của khối RERANK (GPU 4 GB như laptop: `Qwen3-Reranker-0.6B`; GPU 12 GB: `Qwen3-Reranker-4B`). `start.py` in sẵn hai dòng này.
- **Vừa nạp vừa hỏi, rerank ở máy khác:** không chạy server nào trên máy này; `RERANK_URL=http://<IP máy chạy rerank>:8002/v1`. Trên máy chạy rerank phải đặt `CHO_MAY_KHAC_GOI: True` (mặc định server chỉ nhận yêu cầu từ chính máy nó) và mở tường lửa cổng 8002.

Lưu ý: model rerank **không** cần khớp với model embedding (rerank không đụng tới vector đã lưu), nên máy yếu dùng rerank 0.6B trong khi máy chạy embedding dùng model 4B vẫn được.

### Bước 9 – Kiểm tra cấu hình phía Windows

```powershell
# Vào thư mục dự án, để các đường dẫn tương đối phía sau (.venv, src, Documents...) đúng chỗ
PS> cd "D:\8. Project\AI_chatbot"
# Kích hoạt môi trường ảo (Python riêng của dự án), nhờ đó gõ được lệnh chatbot
PS> .\.venv\Scripts\Activate.ps1
# Gọi thử từng dịch vụ ghi trong .env (Qwen4, embedding, rerank, Qdrant, SQL Server) rồi in
# [ OK ] hoặc [LỖI] kèm cách sửa. Chỉ kiểm tra, không thay đổi dữ liệu
PS> chatbot check
```

Kết quả hợp lệ (IP hiện ra là IP bạn ghi trong `.env`):

```
Embedding : Qwen3-Embedding-4B @ http://172.16.34.102:8001/v1  (máy 172.16.34.102)
Rerank    : Qwen3-Reranker-4B @ http://172.16.34.250:8002/v1  (máy 172.16.34.250, bật=True)
Qdrant    : http://172.16.34.102:6333  collection=docs__qwen3-embedding-4b
...
[ OK ] Embedding: {'ok': True, 'model': 'Qwen3-Embedding-4B', 'dim': 2560, 'url': 'http://172.16.34.102:8001/v1'}
[ OK ] Rerank: {...}
[ OK ] Qdrant: {'collection': 'docs__qwen3-embedding-4b', 'points': 0}
```

(Lần đầu, trước khi nạp, dòng Qdrant là `[LỖI] Qdrant: CollectionMissingError: ... chưa có collection ...` – bình thường; `chatbot ingest` sẽ tạo collection.)

Đọc kết quả:

| Thấy | Kết luận |
| --- | --- |
| Embedding `'model': 'Qwen3-Embedding-4B', 'dim': 2560` | Hợp lệ: tên model và số chiều khớp nhau |
| `'model': 'Qwen3-Embedding-0.6B', 'dim': 2560` (hoặc `4B` + `1024`) | **Không hợp lệ**: `EMBED_MODEL` ghi khác model đang chạy trên Linux → sửa `EMBED_MODEL` |
| Qdrant `chưa có collection ...` hoặc `'points': 0` | Bình thường lần đầu (chưa nạp). Đã nạp rồi mà vẫn thấy: đọc `Collection đang có:` trong thông báo – máy này và máy nạp đang ghi tên model / `QDRANT_URL` khác nhau (mục 14) |
| Embedding `401` / Qdrant `Unauthorized` | Khoá hai bên khác nhau (mục 1.5) |
| `Connection error` / `timed out` | Máy Linux tắt, container dừng, sai IP trong `.env`, hoặc tường lửa (bước 7) |
| Rerank lỗi | Không ảnh hưởng việc nạp; chỉ cần khi hỏi |

Dòng cảnh báo `Api key is used with an insecure connection` của thư viện Qdrant là bình thường (mạng nội bộ dùng HTTP).

---

## 6. Chép tài liệu vào thư mục Documents

### 6.1. Quy tắc

- Đường dẫn mặc định: `D:\8. Project\AI_chatbot\Documents\` (đổi bằng `DOCS_DIR` trong `.env`).
- **Thư mục cấp 1 = phòng ban**, dùng để lọc khi hỏi ("Chỉ tìm trong"). Ví dụ:
  ```
  Documents\
  ├─ AIX Department\...
  ├─ ECR\...
  └─ QMS Document\...
  ```
  Thư mục con bên dưới tuỳ ý.
- Định dạng được nạp: **`.pdf`, `.docx`, `.xlsx`, `.xlsm`**. Tệp khác bị bỏ qua: `.doc`, `.xls`, `.ppt`... → mở bằng Office rồi "Save As" sang `.docx` / `.xlsx`.
- Tệp tạm của Office (`~$...`) tự bỏ qua. Tệp có mật khẩu sẽ báo lỗi khi nạp.
- **Tên tệp và tên thư mục được đưa vào nội dung đoạn** ("Tài liệu: <tên tệp> (thư mục ...)") và giúp tìm kiếm: đặt tên có nghĩa, có mã tài liệu (ví dụ `QT-IT-01_Quy_trinh_cap_quyen.docx`).
- Ưu tiên bản Word/PDF gốc thay cho bản scan: không phải OCR, nhanh và chính xác hơn.

### 6.2. Cách chép

**Cách 1 – chép tay:** dùng File Explorer kéo thả vào đúng thư mục phòng ban.

**Cách 2 – đồng bộ từ thư mục mạng bằng `robocopy`** (có sẵn trên Windows), chạy trong PowerShell:

```powershell
# Chỉ THÊM / CẬP NHẬT tệp (không xoá gì ở Documents):
PS> robocopy "\\<máy chủ>\<thư mục chia sẻ>\QMS" "D:\8. Project\AI_chatbot\Documents\QMS Document" /E /XO /XF "~$*" /R:1 /W:1

# ĐỒNG BỘ HOÀN TOÀN (tệp đã xoá ở nguồn cũng bị xoá ở Documents):
PS> robocopy "\\<máy chủ>\<thư mục chia sẻ>\QMS" "D:\8. Project\AI_chatbot\Documents\QMS Document" /MIR /XF "~$*" /R:1 /W:1
```

| Tham số | Nghĩa |
| --- | --- |
| `/E` | Chép cả thư mục con |
| `/XO` | Bỏ qua tệp ở nguồn **cũ hơn** tệp đích (chỉ chép tệp mới/đã sửa) |
| `/MIR` | Làm đích giống hệt nguồn, **kể cả xoá** tệp không còn ở nguồn. Gõ nhầm nguồn/đích là mất tệp – kiểm tra kỹ, chạy thử trước với `/L` (chỉ liệt kê, không chép) |
| `/XF "~$*"` | Không chép tệp tạm của Office |
| `/R:1 /W:1` | Tệp đang bị khoá: thử lại 1 lần sau 1 giây rồi bỏ qua |

Mã thoát của `robocopy` từ 0 đến 7 là thành công (1 = có chép tệp); từ 8 trở lên là có lỗi.

**Cách 3 – trỏ thẳng vào thư mục mạng**, không cần chép: `.env` đặt `DOCS_DIR=\\<máy chủ>\<thư mục chia sẻ>`. Tài khoản Windows chạy chatbot phải đọc được thư mục đó (kể cả tài khoản chạy Task Scheduler ở mục 10). Mỗi lần nạp phải đọc lại toàn bộ tệp qua mạng để tính mã băm, nên chậm hơn khi tài liệu nhiều.

Đổi vị trí `Documents` (hoặc `DOCS_DIR`) mà **giữ nguyên cấu trúc thư mục bên trong** thì không phải nạp lại: chatbot nhận diện tệp theo đường dẫn tương đối so với thư mục gốc.

### 6.3. Đồng bộ sang máy hỏi đáp

Chỉ cần khi máy hỏi đáp **khác** máy nạp (nếu cùng một máy thì bỏ qua). Máy hỏi đáp cần bản sao `Documents\` để bấm mở tệp gốc ở phần nguồn và để chạy `chatbot chunks`. Sau mỗi lần nạp, trên máy hỏi đáp chạy:

```powershell
# robocopy <nguồn> <đích> = chép, bỏ qua tệp không đổi. /MIR = làm đích giống hệt nguồn, tệp đã xoá ở nguồn
# cũng bị XOÁ ở đích (đừng đảo ngược hai thư mục); /XF "~$*" = bỏ tệp tạm của Office;
# /R:1 /W:1 = tệp đang bị khoá thì chỉ thử lại 1 lần, chờ 1 giây (mặc định thử 1 triệu lần)
PS> robocopy "\\<máy nạp>\<thư mục chia sẻ Documents>" "D:\8. Project\AI_chatbot\Documents" /MIR /XF "~$*" /R:1 /W:1
```

Máy hỏi đáp **không chạy `chatbot ingest`** (xem quy tắc ở mục 8.1).

---

## 7. Vector hoá lần đầu

### 7.1. Ước tính thời gian

```
Tổng thời gian ≈ (số đoạn × giây/đoạn từ bench_embed.py) + (số trang PDF scan × ~25 giây) + phần đọc DOCX/Excel (nhanh)
```

Ví dụ kho nhỏ (~1.800 đoạn, 31 PDF scan): nếu embedding 2 giây/đoạn → ~1 giờ embedding, cộng thời gian OCR các PDF scan. Nên chạy lần đầu vào cuối ngày.

**Phần nào chậm nhất?** Đo thật ngày 23/12/2026 trên 64 tệp (OCR và embedding đều bằng GPU): đọc tệp + OCR chiếm **95%** thời gian, embedding + ghi Qdrant chỉ **5%**. Muốn nạp nhanh hơn thì tăng tốc OCR trước (`PDF_DEVICE=cuda` trên máy nạp, [HUONG_DAN.md mục 7.2](HUONG_DAN.md#72-chia-đoạn)). Embedding chỉ thành chỗ chậm khi nó chạy bằng CPU.

### 7.2. Chạy

Trên máy nạp:

```powershell
# Vào thư mục dự án, để các đường dẫn tương đối phía sau (.venv, src, Documents...) đúng chỗ
PS> cd "D:\8. Project\AI_chatbot"
# Kích hoạt môi trường ảo (Python riêng của dự án), nhờ đó gõ được lệnh chatbot
PS> .\.venv\Scripts\Activate.ps1
PS> chatbot check                  # bước 9 phải đạt
# Đọc tài liệu trong Documents (OCR nếu là bản scan), chia đoạn, gửi sang máy chạy embedding tạo vector,
# rồi ghi vào Qdrant. Chạy lại lần sau chỉ xử lý tệp mới hoặc đã sửa
PS> chatbot ingest
```

- Lần đầu với Qdrant server: collection `docs__qwen3-embedding-4b` chưa có → chatbot tự tạo (đúng số chiều do server embedding báo) rồi nạp **toàn bộ** tài liệu.
- Mỗi tệp hiện một dòng `[số thứ tự/tổng] <đường dẫn>`.
- Máy nạp là laptop: cắm sạc, không gập nắp (laptop ngủ sẽ làm đứt lượt nạp; xem HUONG_DAN.md mục 12.2).
- Muốn thử trước một thư mục nhỏ: `chatbot ingest --match "AIX Department"`.
- `chatbot ui` / `api` vẫn chạy được trong lúc nạp (Qdrant server cho dùng chung). Tài liệu nào nạp xong là hỏi được ngay.

### 7.3. Theo dõi tiến độ

| Ở đâu | Lệnh / cách xem |
| --- | --- |
| Cửa sổ chạy `ingest` | Dòng `[i/N]` cho biết đang ở tệp thứ mấy |
| Máy chạy embedding | `docker stats chatbot-embed` – CPU cao = đang nhúng (bản GPU thì xem `nvidia-smi`). Ctrl+C để thoát. Phần lớn thời gian nó rảnh vì đang chờ máy nạp OCR: bình thường |
| Dashboard Qdrant | `http://<IP máy chạy Qdrant>:6333/dashboard` → Collections: số điểm (points) tăng dần |

### 7.4. Đọc kết quả

Cuối lượt nạp:

```
Xong trong 4210 giây: nạp 81 tệp (1812 đoạn), bỏ qua 0 tệp không đổi, xoá 0 tệp, lỗi 0 tệp.
```

| Phần | Nghĩa |
| --- | --- |
| `nạp N tệp (M đoạn)` | Tệp mới hoặc đã sửa được nạp lần này |
| `bỏ qua` | Tệp không đổi (mã băm trùng lần nạp thành công trước) |
| `xoá` | Tệp đã biến mất khỏi `Documents\` → đã xoá đoạn trong Qdrant |
| `lỗi` | Kèm danh sách `LỖI <tệp>: <lý do>`; lần chạy sau tự thử lại |

### 7.5. Kiểm tra kết quả

```powershell
PS> chatbot status                                   # số đoạn từng tệp; tệp lỗi đánh dấu [LỖI]
PS> chatbot chunks ""                                # thống kê chia đoạn mọi tệp, cảnh báo rác OCR
# Chỉ tìm đoạn tài liệu, không cần Qwen4. --all = in cả đoạn bị loại kèm điểm và lý do
PS> chatbot search "áp suất khí nén máy coating" --all
# Hỏi trọn vẹn: tìm đoạn rồi để Qwen4 viết câu trả lời kèm nguồn
PS> chatbot ask "Quy trình cấp quyền hệ thống gồm những bước nào?"
```

- Dòng đầu của `chatbot status`: `Collection docs__qwen3-embedding-4b: N đoạn, F tệp trong sổ ghi`. Tổng số đoạn của các tệp phải bằng `N`, và bằng số points trên dashboard.
- Chất lượng: chạy `chatbot eval` và so với kết quả cũ (HUONG_DAN.md mục 7.1).

---

## 8. Khi có tài liệu mới, sửa, xoá, đổi tên

### 8.1. Quy tắc vàng: chỉ nạp từ MỘT máy

Sổ ghi `data\registry.sqlite` (tệp nào đã nạp, mã băm bao nhiêu) và `data\chunks\*.json` nằm **trên máy nạp**, không nằm trong Qdrant. Qdrant chỉ biết "có những vector này", không biết tệp nào đã nạp xong. Nếu chạy `chatbot ingest` ở một máy khác **chưa có sổ ghi**:

- Máy đó không có sổ ghi → nhúng lại **toàn bộ** tài liệu (tốn thời gian, kết quả cuối vẫn đúng vì đoạn cũ bị ghi đè).
- Nếu `Documents\` của máy đó thiếu tệp → các tệp đó **không** bị xoá (máy đó không biết chúng từng được nạp), dữ liệu hai máy lệch nhau.

**Đổi máy nạp:** chép từ máy cũ sang máy mới, cùng vị trí trong dự án:

| Chép | Vì sao |
| --- | --- |
| `data\registry.sqlite` | Để máy mới biết tệp nào đã nạp, không làm lại từ đầu |
| `Documents\`, **đủ mọi tệp** | Tệp **có trong sổ ghi mà thiếu trong `Documents`** được hiểu là bạn đã xoá tài liệu đó, chatbot sẽ **xoá vector của nó trong Qdrant** |
| `data\chunks\` | Không bắt buộc: chỉ để `chatbot chunks` xem lại |

Trước khi chạy `chatbot ingest` trên máy mới, đối chiếu sổ ghi với `Documents` bằng cách ở mục 16.4. Từ đó không nạp trên máy cũ nữa.

### 8.2. Quy trình chuẩn mỗi khi tài liệu thay đổi

1. Chép / sửa / xoá tệp trong `Documents\` (mục 6).
2. Trên máy nạp: `chatbot ingest` – **không** thêm `--match` để chatbot phát hiện cả tệp bị xoá.
3. Đọc dòng `Xong trong ...`; nếu có lỗi thì xem mục 14.
4. Nếu máy hỏi đáp là máy khác: đồng bộ `Documents\` sang (mục 6.3).
5. Hỏi thử một câu liên quan tài liệu mới để kiểm tra.

Không cần tắt `chatbot ui` / `api`, không cần khởi động lại gì.

### 8.3. Từng tình huống

| Tình huống | Làm gì | Chatbot xử lý thế nào |
| --- | --- | --- |
| **Thêm tài liệu mới** | Chép vào đúng thư mục phòng ban → `chatbot ingest` | Chỉ tệp mới được đọc + nhúng; tệp cũ bỏ qua |
| **Sửa nội dung, ghi đè cùng tên** | Ghi đè tệp → `chatbot ingest` | Mã băm đổi → đọc + nhúng lại tệp đó, đoạn cũ được thay bằng đoạn mới |
| **Thay bản mới có tên khác** (ví dụ `_v2`) | Xoá bản cũ, chép bản mới → `chatbot ingest` | Bản mới được nạp, bản cũ bị xoá khỏi Qdrant. Giữ cả hai thì chatbot có thể trích cả bản cũ (ưu tiên bản có ngày sửa mới hơn khi mâu thuẫn) |
| **Xoá tài liệu** | Xoá tệp → `chatbot ingest` (không `--match`) | Đoạn của tệp bị xoá khỏi Qdrant; dòng kết quả ghi `xoá N tệp` |
| **Đổi tên tệp / chuyển thư mục** | Đổi → `chatbot ingest` | Tệp được nhận diện theo đường dẫn → coi như xoá tệp cũ + thêm tệp mới (nhúng lại tệp đó). Chuyển sang thư mục cấp 1 khác thì phòng ban đổi theo |
| **Chỉ cập nhật một thư mục** | `chatbot ingest --match "ECR"` | Chỉ xét tệp có đường dẫn chứa "ECR". **Không** xoá tệp đã mất – sau đó vẫn nên chạy `chatbot ingest` đầy đủ |
| **Tệp báo lỗi** | Sửa nguyên nhân (mục 14) → `chatbot ingest` | Tệp lỗi không được tính là "đã nạp" nên lần sau tự thử lại |
| **Tệp chỉ đổi ngày sửa, nội dung y nguyên** | Không cần làm gì | Mã băm trùng → bỏ qua |
| **Nạp lại một tệp dù không đổi** | `chatbot ingest --match "<tên tệp>" --force` | Đọc + nhúng lại đúng tệp đó |

### 8.4. Kiểm tra sau khi cập nhật

```powershell
PS> chatbot status                         # tệp mới có trong danh sách, đúng số đoạn
PS> chatbot chunks "<tên tệp mới>"         # xem tệp được chia đoạn thế nào, có rác OCR không
PS> chatbot search "<câu có trong tệp mới>" --all     # đoạn của tệp mới có được chọn không
```

---

## 9. Đổi cách chia đoạn, đổi model, nạp lại toàn bộ

| Việc | Cách làm | Lưu ý |
| --- | --- | --- |
| Đổi `CHUNK_MAX_TOKENS`, `EXCEL_ROWS_PER_CHUNK`, `EXCEL_MAX_CHARS`, `PDF_OCR...` | Sửa `.env` máy nạp → vài tệp: `chatbot ingest --match "<tệp>" --force`; mọi tệp: `chatbot ingest --force` | Thử trước bằng `chatbot chunks "<tệp>" --preview ...` (HUONG_DAN.md mục 7.2) |
| Đổi model embedding (4B ↔ 0.6B) | Linux: đặt tệp model mới, sửa `EMBED_MODEL_FILE`, `docker compose up -d`. Máy nạp **và mọi máy hỏi đáp**: sửa `EMBED_MODEL`. Rồi `chatbot ingest` | Collection mới (`docs__qwen3-embedding-0.6b`) được tạo và nạp toàn bộ; collection cũ vẫn giữ trên Qdrant, xoá ở dashboard khi không cần (mục 13.5) |
| Đổi `CHUNK_TOKENIZER` | Như dòng trên nhưng dùng `chatbot ingest --rebuild` | |
| Nạp lại sạch từ đầu | `chatbot ingest --rebuild` | **Xoá cả collection** trên Qdrant rồi nạp lại: trong lúc nạp, máy hỏi đáp gần như không tìm thấy gì. Chỉ làm ngoài giờ |

`--force` nạp lại từng tệp và ghi đè: máy hỏi đáp vẫn dùng được trong lúc chạy. `--rebuild` thì không. Vì vậy ưu tiên `--force`.

---

## 10. Nạp tự động hằng đêm

Trên máy nạp, **Task Scheduler** → **Create Task...**:

| Thẻ | Đặt |
| --- | --- |
| General | Tên `Chatbot ingest`; **Run whether user is logged on or not** |
| Triggers | **Daily**, ví dụ 01:00 (ngoài giờ làm việc, Strata ít dùng) |
| Actions – Program/script | `cmd.exe` |
| Actions – Add arguments | `/c set PYTHONIOENCODING=utf-8& .venv\Scripts\chatbot.exe ingest >> logs\task-ingest.log 2>&1` |
| Actions – Start in | `D:\8. Project\AI_chatbot` (không đặt trong ngoặc kép) |
| Conditions | Bỏ tích "Start the task only if the computer is on AC power" (nếu là laptop thì nên giữ) |
| Settings | Tích "Run task as soon as possible after a scheduled start is missed" |

- `set PYTHONIOENCODING=utf-8&`: để chữ tiếng Việt ghi được vào tệp nhật ký (không có thì lỗi mã hoá). Viết liền `utf-8&`, không có dấu cách trước `&`.
- Nhật ký chính do chatbot tự ghi: `logs\<ngày>\ingest.log`, ví dụ `logs\2026-12-18\ingest.log` (HUONG_DAN.md mục 6.9). Mở tệp của ngày cần xem, tìm dòng `Xong trong` (tóm tắt) và các dòng `LỖI`.
- `>> logs\task-ingest.log 2>&1`: chỉ để giữ thông báo in ra TRƯỚC khi chatbot kịp mở tệp nhật ký (ví dụ `.env` ghi sai). Bình thường không cần mở tệp này.
- Chép tài liệu từ thư mục mạng tự động: tạo thêm một task chạy trước 30 phút (00:30), Program `robocopy`, Arguments là phần sau chữ `robocopy` ở mục 6.2 (giữ nguyên các dấu ngoặc kép).
- Tài khoản chạy task phải đọc được thư mục mạng (nếu dùng) và thư mục dự án.

Thử ngay: chuột phải task → **Run**, rồi mở `logs\<hôm nay>\ingest.log`.

---

## 11. Cấu hình máy hỏi đáp (bước 10)

Máy chạy `chatbot ui` / `chatbot api` (nên chính là máy nạp – khi đó bước 8 đã đủ, bỏ qua mục này).

Nếu là máy khác, `.env` của máy đó dùng **cùng** các giá trị: `EMBED_MODEL`, `EMBED_API_KEY`, `QDRANT_URL`, `QDRANT_API_KEY`. Riêng `EMBED_URL` (nơi tạo vector **câu hỏi**) chọn một trong hai:

| Cách | `EMBED_URL` | Ưu / nhược |
| --- | --- | --- |
| **1. Dùng chung** server embedding trên máy Linux (cùng server lúc nạp) | `http://<IP máy chạy embedding>:8001/v1` | Không cần thêm gì. Server chạy CPU thì mỗi câu hỏi chờ thêm khoảng 1 giây; **trong lúc đang nạp hàng loạt** câu hỏi xếp hàng sau các lô nạp nên chậm hơn rõ rệt |
| **2. Dùng riêng** một server embedding GPU trên máy Windows có GPU | `http://<IP máy đó>:8001/v1`; nếu là chính máy hỏi đáp thì `http://127.0.0.1:8001/v1` | Nhanh, không bị ảnh hưởng khi đang nạp, nhưng tốn thêm ~5,5 GB VRAM trên máy đó. Phải chạy **đúng tệp** `Qwen3-Embedding-4B-Q8_0.gguf` như lúc nạp: khối EMBED `"CHAY": True`, `"SIZE": "4B"`; máy khác gọi tới thì thêm `CHO_MAY_KHAC_GOI: True` (HUONG_DAN.md mục 2, Bước 4) |

Vì sao phải cùng model: chatbot so vector câu hỏi với vector tài liệu. Hai model khác nhau cho hai "hệ toạ độ" khác nhau, so với nhau ra kết quả vô nghĩa.

Rerank (`RERANK_URL`): máy hỏi đáp chạy rerank tại chỗ thì trong `scripts\model_servers\config.py` đặt EMBED `"CHAY": False`, RERANK `"CHAY": True` để `start.py` chỉ chạy server rerank, và `RERANK_URL=http://127.0.0.1:8002/v1` (mục 5, "Máy nạp có cần chạy server model không?"). Chọn cách 2 ở bảng trên và server embedding nằm ngay trên máy đó thì để cả hai khối `"CHAY": True`.

Kiểm tra: `chatbot check` trên máy hỏi đáp – `Embedding` cùng model và cùng số chiều với máy nạp; `Qdrant` cùng collection và số points khác 0. Sau đó mở lại `chatbot ui` / `api`.

---

## 12. Xem từng đoạn (chunk)

Mỗi điểm (point) trong Qdrant là **một đoạn**: một vector + "payload" gồm nội dung và thông tin nguồn.

| Trường payload | Nghĩa |
| --- | --- |
| `text` | Nội dung đoạn (đã gắn tên tệp, tiêu đề mục ở đầu) – đúng văn bản được nhúng và đưa cho Qwen4 |
| `file_name`, `file_path` | Tên tệp, đường dẫn tương đối trong `Documents/` |
| `chunk_index` | Số thứ tự đoạn trong tệp (0, 1, 2...) |
| `pages` / `sheet`, `rows` | Trang (PDF/DOCX) hoặc sheet và khoảng dòng (Excel); `location` là dạng dễ đọc |
| `section_path` | Đường dẫn tiêu đề mục, ví dụ `Quy trình > Bước 3` |
| `department`, `folder`, `file_type` | Phòng ban (thư mục cấp 1), thư mục, loại tệp |
| `doc_id`, `chunk_id` | Mã tệp, mã đoạn `<doc_id>#<chunk_index>` |
| `ocr`, `lang`, `file_mtime`, `file_hash` | Có qua OCR không, ngôn ngữ, ngày sửa tệp, mã băm tệp |

### 12.1. `chatbot chunks` (khuyên dùng)

Chạy trên máy Windows có `.env` trỏ tới Qdrant server và có `Documents\`. Đoạn xếp đúng thứ tự, kèm số token và cảnh báo (quá dài, rất ngắn, nghi rác OCR, trùng nội dung):

```powershell
PS> chatbot chunks "AVPE-0008"            # các đoạn của tệp có tên chứa "AVPE-0008"
PS> chatbot chunks "AVPE-0008" --full     # in toàn văn từng đoạn
PS> chatbot chunks ""                     # thống kê mọi tệp
PS> chatbot chunks --export               # chép đoạn của mọi tệp từ Qdrant ra data\chunks\*.json
```

Máy nạp đọc sẵn từ `data\chunks\<tệp>.json` (lưu lúc nạp); máy khác đọc thẳng từ Qdrant. Báo cáo Markdown đầy đủ lưu ở `data\debug\chunks_<tệp>.md`. Cách đọc kết quả và chỉnh chia đoạn: HUONG_DAN.md mục 7.2.

### 12.2. Giao diện chatbot

`DEV_MODE=true` → `chatbot ui` → tab **Dev › Chia đoạn**.

### 12.3. Dashboard Qdrant (xem thẳng dữ liệu trong Docker)

1. Mở `http://<IP máy chạy Qdrant>:6333/dashboard` (ví dụ `http://172.16.34.102:6333/dashboard`), nhập `QDRANT_API_KEY` khi được hỏi.
2. **Collections** → bấm `docs__qwen3-embedding-4b`.
3. Tab **Points**: mỗi thẻ là một đoạn với toàn bộ payload. Thứ tự thẻ theo mã điểm, không theo `chunk_index`.
4. Tab **Console**: gõ lệnh REST để lọc. Các đoạn của tệp có tên chứa "AVPE-0008":
   ```
   POST collections/docs__qwen3-embedding-4b/points/scroll
   {
     "filter": { "must": [ { "key": "file_name", "match": { "text": "AVPE-0008" } } ] },
     "limit": 100,
     "with_payload": ["chunk_index", "location", "section_path", "text"],
     "with_vector": false
   }
   ```
   Đếm số đoạn của tệp:
   ```
   POST collections/docs__qwen3-embedding-4b/points/count
   { "filter": { "must": [ { "key": "file_name", "match": { "text": "AVPE-0008" } } ] }, "exact": true }
   ```
   Số đoạn theo phòng ban:
   ```
   POST collections/docs__qwen3-embedding-4b/facet
   { "key": "department" }
   ```
   Các đoạn đến từ OCR (để soát lỗi chữ):
   ```
   POST collections/docs__qwen3-embedding-4b/points/scroll
   { "filter": { "must": [ { "key": "ocr", "match": { "value": true } } ] }, "limit": 20, "with_vector": false }
   ```
   `"match": {"text": ...}` tìm chuỗi con (phân biệt hoa thường); `"match": {"value": ...}` so khớp đúng giá trị.
5. Tab **Visualize**: vẽ các đoạn thành chấm theo độ gần nghĩa – đoạn cùng chủ đề nằm gần nhau, giúp thấy nhóm tài liệu hoặc đoạn "lạc loài".

### 12.4. Từ PowerShell, lưu ra tệp

```powershell
# Thay 172.16.34.102 bằng IP máy chạy Qdrant của bạn
$h = @{ "api-key" = "<QDRANT_API_KEY>" }
# Điều kiện lọc: các đoạn có tên tệp chứa "AVPE-0008". limit = tối đa 100 đoạn; with_payload = lấy cả nội dung chữ;
# with_vector = false: không lấy dãy số vector (rất dài, không đọc được)
$body = @{ filter = @{ must = @(@{ key = "file_name"; match = @{ text = "AVPE-0008" } }) }
           limit = 100; with_payload = $true; with_vector = $false } | ConvertTo-Json -Depth 6
# Gửi điều kiện sang Qdrant. "scroll" = đọc lần lượt các đoạn khớp, chỉ xem, không sửa.
# Dấu ` ở cuối dòng = lệnh còn tiếp ở dòng sau
$r = Invoke-RestMethod -Method Post -Headers $h -ContentType "application/json; charset=utf-8" `
       -Uri "http://172.16.34.102:6333/collections/docs__qwen3-embedding-4b/points/scroll" `
       -Body ([Text.Encoding]::UTF8.GetBytes($body))
# Xếp theo thứ tự đoạn trong tài liệu, in số đoạn + vị trí + nội dung, rồi lưu vào tệp văn bản
$r.result.points | Sort-Object { $_.payload.chunk_index } |
  ForEach-Object { "#$($_.payload.chunk_index) $($_.payload.location)`n$($_.payload.text)`n" } |
  Out-File -Encoding utf8 chunks_AVPE-0008.txt
```

Muốn xem **đoạn nào được tìm thấy cho một câu hỏi**: `chatbot search "câu hỏi" --all` (HUONG_DAN.md mục 7.3).

---

## 13. Vận hành máy Linux

Mọi lệnh chạy trong `~/chatbot-embed`.

### 13.1. Lệnh thường dùng

| Việc | Lệnh |
| --- | --- |
| Trạng thái | `docker compose ps` |
| Nhật ký (theo dõi liên tục) | `docker compose logs -f embed` / `docker compose logs -f qdrant` (Ctrl+C để thoát) |
| CPU / RAM đang dùng | `docker stats --no-stream chatbot-embed chatbot-qdrant` |
| Dừng (giữ dữ liệu) | `docker compose stop` |
| Chạy lại sau khi dừng | `docker compose start` |
| Áp dụng thay đổi `.env` / `docker-compose.yml` | `docker compose up -d` (chỉ tạo lại container có thay đổi). **`start`/`restart` không áp dụng thay đổi** |
| Chuyển embedding CPU ↔ GPU | `docker compose stop embed` → `docker compose rm -f embed` → sửa `COMPOSE_FILE` trong `.env` → `docker compose up -d embed` (mục 3, "Dừng bản đang chạy và chuyển CPU ↔ GPU") |
| Bản embedding đang chạy | `docker inspect -f '{{.Config.Image}}' chatbot-embed` (`:server` = CPU, `:server-cuda` = GPU) |
| Khởi động lại embedding | `docker compose restart embed` |

### 13.2. Khởi động lại máy Linux

Không cần làm gì: Docker tự chạy lại hai container (`restart: unless-stopped` + `systemctl enable docker`). Kiểm tra bằng `docker compose ps`. Nếu trước đó bạn đã `docker compose stop` thì phải `docker compose start`.

### 13.3. Cập nhật phiên bản

```bash
$ docker compose pull          # tải image mới của llama.cpp và Qdrant
$ docker compose up -d         # chạy bằng image mới; dữ liệu Qdrant giữ nguyên
$ docker image prune -f        # xoá image cũ không dùng nữa (giải phóng đĩa)
```

Sau khi cập nhật: chạy lại mục 4.4 và `chatbot check`. Bản llama.cpp mới có thể cho vector lệch rất nhỏ so với bản cũ – không ảnh hưởng tìm kiếm, không cần nạp lại.

### 13.4. Sao lưu và khôi phục

Một bản sao lưu đầy đủ gồm **hai phần chụp cùng thời điểm** (không chạy `ingest` giữa hai lần chụp):

1. **Qdrant (Linux):** Dashboard → collection → tab **Snapshots** → **Take snapshot** → tải tệp về. Tệp cũng nằm trong `~/chatbot-embed/qdrant_snapshots/`. Hoặc `docker compose stop qdrant`, nén thư mục `qdrant_storage/`, rồi `docker compose start qdrant`.
2. **Máy nạp (Windows):** `data\registry.sqlite` và thư mục `data\chunks\`.

Khôi phục: Dashboard → **Snapshots** → **Upload snapshot** (hoặc chép lại `qdrant_storage/` khi Qdrant đang dừng); chép lại hai thứ trên máy nạp; chạy `chatbot ingest` để cập nhật các thay đổi sau thời điểm sao lưu.

Mất cả hai phần cũng không sao: `chatbot ingest --rebuild` dựng lại toàn bộ từ `Documents\`, chỉ tốn thời gian.

### 13.5. Dọn dẹp

| Việc | Cách |
| --- | --- |
| Xoá collection không dùng (ví dụ của model cũ) | Dashboard → Collections → menu ⋮ của collection → **Delete** |
| Xoá tệp model không dùng | `rm models/<tệp>.gguf` |
| Gỡ hẳn hai container (giữ thư mục dữ liệu) | `docker compose down` |
| Xoá toàn bộ, kể cả vector | `docker compose down` rồi `rm -rf ~/chatbot-embed` |

Đĩa máy Linux đã dùng 88%: theo dõi bằng `df -h ~` và `du -sh ~/chatbot-embed/*`.

### 13.6. Quay lại cách cũ (không dùng máy Linux)

`.env` của chatbot: để trống `QDRANT_URL`, đặt `EMBED_URL=http://127.0.0.1:8001/v1` + `EMBED_MODEL` đúng cỡ chạy tại chỗ, bật lại khối EMBED `"CHAY": True` trong `scripts\model_servers\config.py` → quay về server embedding trên máy chạy chatbot và thư mục `data\qdrant` (dữ liệu cũ vẫn còn, nhưng chưa có các tài liệu nạp sau khi chuyển; chạy `chatbot ingest` để bổ sung).

---

## 14. Xử lý lỗi

| Triệu chứng | Nguyên nhân | Cách sửa |
| --- | --- | --- |
| `docker compose up` báo `permission denied ... docker.sock` | Tài khoản chưa thuộc nhóm `docker` | `sudo usermod -aG docker $USER`, đăng xuất / đăng nhập lại |
| `required variable ... is missing a value` | Thiếu giá trị trong `~/chatbot-embed/.env` | Điền (bước 4); chạy lại `docker compose config --quiet` |
| `range of CPUs is from 0.01 to 24.00` | `EMBED_CPUS` lớn hơn số luồng máy | Giảm `EMBED_CPUS` (≤ `nproc`) |
| `Bind for 0.0.0.0:8001 failed: port is already allocated` | Cổng đã bị chương trình khác dùng | Đổi cổng bên trái trong `ports:` (mục 3, bước 1) |
| `chatbot-embed` restart liên tục; log `failed to load model` | Sai tên tệp model / tệp tải dở | Kiểm tra `EMBED_MODEL_FILE`, `ls -lh models/`, tải tiếp bằng `wget -c` |
| `chatbot check` Embedding / Qdrant: `Connection error`, `timed out` | Máy Linux tắt, container dừng, sai IP trong `.env`, tường lửa | `docker compose ps` trên Linux; `Test-NetConnection` (bước 7) |
| Embedding `401` | `EMBED_API_KEY` hai bên khác nhau, hoặc `.env` Linux có CRLF | So hai khoá; `grep -c $'\r' .env` phải ra 0 |
| Qdrant `401 Unauthorized` / `Must provide an API key` | `QDRANT_API_KEY` khác nhau hoặc để trống ở Windows | Điền giống nhau |
| Hỏi bị lỗi `Collection 'docs__...' doesn't exist` (404) / `CollectionMissingError` (503); `chatbot check` báo `Qdrant ... chưa có collection` | Máy hỏi đáp tìm một collection mà Qdrant không có. Tên collection = `docs__` + tên model embedding trong `.env`. Hay gặp: (1) máy nạp và máy hỏi ghi tên model khác nhau (ví dụ một máy `Qwen3-Embedding-0.6B`, máy kia `Qwen3-Embedding-4B`); (2) khác `QDRANT_URL` (sai IP, hoặc máy nạp để trống → đã nạp vào `data\qdrant` của chính nó); (3) chưa chạy `chatbot ingest` vào Qdrant này | Đọc dòng `Collection đang có:` trong thông báo lỗi. Có collection của model khác → sửa `EMBED_MODEL` máy hỏi **giống** máy nạp (và giống model thật trên Linux, xem `dim` trong `chatbot check`). Trống → chạy `chatbot ingest` trên máy nạp (mục 7) với `QDRANT_URL` trỏ tới máy chạy Qdrant. Sau khi sửa `.env` thì khởi động lại `chatbot api` |
| `Collection ... có vector X chiều nhưng model ... cho Y chiều` | `EMBED_MODEL` ghi khác model đang chạy trên Linux | Sửa `EMBED_MODEL` đúng model (mục 5, bước 9) |
| Nạp báo `input is too large to process` | Một đoạn dài hơn `EMBED_CONTEXT` | Linux: `EMBED_CONTEXT=8192` → `docker compose up -d`; hoặc giảm `CHUNK_MAX_TOKENS` / `EXCEL_MAX_CHARS` |
| Nạp báo `ReadTimeout` | Lô 16 đoạn mất hơn 300 giây (CPU quá chậm / quá ít luồng) | Tăng `EMBED_THREADS`/`EMBED_CPUS`; hoặc dùng model 0.6B |
| Nạp chậm hơn ước tính nhiều | Phần lớn thời gian là OCR trên máy nạp, không phải embedding | Xem log: tệp PDF scan chiếm lâu; dùng bản gốc thay bản scan |
| Qwen4 trả lời chậm khi đang nạp | Embedding chiếm nhiều CPU | Giảm `EMBED_THREADS`/`EMBED_CPUS`; nạp ban đêm (mục 10) |
| Hỏi đáp chậm khi đang nạp | Máy hỏi đáp dùng chung server embedding CPU | Dùng một server embedding GPU riêng cho câu hỏi (mục 11, cách 2) |
| Chạy `ingest` ở máy khác bị nhúng lại toàn bộ | Máy đó không có sổ ghi | Chỉ nạp từ một máy (mục 8.1) |
| Tệp đã xoá vẫn được trích dẫn | Chạy `ingest --match` (không xét tệp đã xoá) hoặc nạp từ máy khác | Chạy `chatbot ingest` đầy đủ trên máy nạp |
| Bấm tên tệp nguồn không mở được | Máy hỏi đáp thiếu tệp trong `Documents\` | Đồng bộ `Documents\` (mục 6.3) |
| `logs\task-ingest.log` báo `UnicodeEncodeError` | Thiếu `set PYTHONIOENCODING=utf-8&` trong task | Sửa Arguments của task (mục 10) |
| Đĩa Linux đầy | Image cũ, snapshot, model thừa | `docker image prune -f`; xoá snapshot cũ trong `qdrant_snapshots/`; mục 13.5 |
| GPU: `could not select device driver "nvidia" with capabilities: [[gpu]]` | Chưa cài NVIDIA Container Toolkit | Mục 3, "(Tuỳ chọn) Chạy embedding bằng GPU", bước G2 |
| GPU: `unknown device` / `device ... not found` | `EMBED_GPU_ID` không có trên máy | Xem `nvidia-smi --query-gpu=index,name --format=csv`, sửa `EMBED_GPU_ID` |
| GPU: log `CUDA error: out of memory` / `failed to allocate`, container restart liên tục | Card không đủ VRAM | Chọn card trống khác, hoặc giảm `EMBED_GPU_LAYERS` (ví dụ 20), hoặc quay lại CPU |
| GPU: log `CUDA driver version is insufficient` | Driver cũ hơn image CUDA | `EMBED_GPU_IMAGE=ghcr.io/ggml-org/llama.cpp:server-cuda` (CUDA 12), hoặc cập nhật driver |
| Đã bật GPU nhưng log không có `offloaded ... to GPU`, tốc độ như CPU | Dùng `docker compose start`/`restart` thay vì `up -d` (chạy lại container cũ); hoặc dòng `COMPOSE_FILE` còn `#`, viết sai, `.env` có CRLF | `docker compose up -d embed`; `docker compose config \| grep image` phải thấy `server-cuda`; `grep -c $'\r' .env` phải ra 0 |

---

## 15. Tham khảo cấu hình

### 15.1. `docker-compose.yml`

| Phần | Ý nghĩa |
| --- | --- |
| `image: ghcr.io/ggml-org/llama.cpp:server` | Bản llama-server **chỉ CPU** (tự chọn tập lệnh nhanh nhất của CPU). Bản GPU nằm ở `docker-compose.gpu.yml` (dòng cuối bảng) |
| `ports: "8001:8080"` | Cổng 8001 của máy Linux → cổng 8080 trong container |
| `volumes: ./models:/models:ro` | Thư mục model, chỉ đọc |
| `cpus: ${EMBED_CPUS}` | Giới hạn số nhân container được dùng |
| `--embedding --pooling last` | Chế độ embedding đúng cho Qwen3-Embedding (giống server trên Windows) |
| `-c / -b / -ub ${EMBED_CONTEXT}` | Ngữ cảnh và kích thước lô; `-ub` ≥ độ dài một đoạn |
| `-t / -tb ${EMBED_THREADS}` | Số luồng sinh / xử lý lô (embedding dùng `-tb`) |
| `-ngl 0` | Không đưa lớp nào lên GPU |
| `docker-compose.gpu.yml` (tuỳ chọn) | Ghi đè dịch vụ `embed`: `image: ${EMBED_GPU_IMAGE}` (bản CUDA), `deploy.resources.reservations.devices` cấp card `${EMBED_GPU_ID}` (driver `nvidia`), `-ngl ${EMBED_GPU_LAYERS}`. Bật bằng `COMPOSE_FILE` trong `.env` |
| `--api-key` | Bắt buộc khoá khi gọi `/v1/...` (riêng `/health` không cần) |
| `qdrant/qdrant:latest` | Qdrant server |
| `QDRANT__SERVICE__API_KEY` | Bắt buộc header `api-key` cho mọi yêu cầu |
| `./qdrant_storage`, `./qdrant_snapshots` | Dữ liệu và bản chụp nằm ngay trong `~/chatbot-embed/`, dễ sao lưu |
| `restart: unless-stopped` | Tự chạy lại khi lỗi / khởi động máy |

### 15.2. `~/chatbot-embed/.env` (Linux)

| Biến | Mặc định | Ghi chú |
| --- | --- | --- |
| `EMBED_API_KEY` | (bắt buộc) | = `EMBED_API_KEY` của chatbot |
| `EMBED_MODEL_FILE` | `Qwen3-Embedding-4B-Q8_0.gguf` | Tệp trong `models/` |
| `EMBED_THREADS` | `8` | Số nhân thật trừ 2 |
| `EMBED_CPUS` | `8` | = `EMBED_THREADS`, ≤ `nproc` |
| `EMBED_CONTEXT` | `4096` | Tăng 8192 nếu có đoạn quá dài |
| `QDRANT_API_KEY` | (bắt buộc) | = `QDRANT_API_KEY` của chatbot |
| `COMPOSE_FILE` | (không có = CPU) | `docker-compose.yml:docker-compose.gpu.yml` = bật bản GPU |
| `EMBED_GPU_ID` | `0` | Chỉ bản GPU: card dùng cho embedding (`index` hoặc UUID) |
| `EMBED_GPU_LAYERS` | `99` | Chỉ bản GPU: số lớp đặt trên GPU |
| `EMBED_GPU_IMAGE` | `ghcr.io/ggml-org/llama.cpp:server-cuda` | Chỉ bản GPU: `server-cuda` (driver ≥ 525) hoặc `server-cuda13` (driver ≥ 580) |

### 15.3. `.env` của chatbot (Windows) – các biến liên quan

| Biến | Giá trị khi dùng máy Linux |
| --- | --- |
| `EMBED_URL` | `http://<IP máy chạy embedding>:8001/v1` (máy hỏi đáp có thể dùng server riêng – mục 11) |
| `EMBED_MODEL` | `Qwen3-Embedding-4B` (khớp `EMBED_MODEL_FILE`) |
| `RERANK_URL`, `RERANK_MODEL` | `http://<IP máy chạy rerank>:8002/v1` (`127.0.0.1` nếu cùng máy chatbot) + tên model đang chạy |
| `EMBED_API_KEY` | Giống Linux và server rerank |
| `QDRANT_URL` | `http://<IP máy chạy Qdrant>:6333` |
| `QDRANT_API_KEY` | Giống Linux |
| `DOCS_DIR` | Thư mục tài liệu (mặc định `Documents`) |

---

## 16. Nạp tạm toàn bộ trên máy Linux

Dùng khi có nhiều PDF scan cần nạp và **Qwen4 đang tạm tắt** (GPU của máy Linux rảnh): chạy cả lượt nạp – OCR **và** embedding – trên máy Linux, xong thì chuyển việc nạp về máy Windows như cũ.

**Tên máy trong mục này** (địa chỉ chỉ là ví dụ, thay bằng IP thật):

| Tên | Máy này đang làm gì | Địa chỉ ví dụ |
| --- | --- | --- |
| **Máy nạp chính** | Máy Windows thường ngày chạy `chatbot ingest`; giữ `Documents\` và sổ ghi. Cũng là máy hỏi đáp | `172.16.34.250` |
| **Máy Linux** | Máy đang chạy embedding và Qdrant (và Qwen4 khi bật). Trong mục này nó **tạm làm thêm việc nạp** | `172.16.34.102` |

**Vì sao chuyển cả OCR, không chỉ embedding** (đo từ log máy nạp chính, 64 tệp, ngày 23/12/2026):

| Phần việc | Thời gian | Tỉ lệ |
| --- | --- | --- |
| Đọc tệp + OCR + chia đoạn (GPU của máy nạp chính, RTX 3060 12 GB) | 7.972 giây | 95% |
| Embedding (GPU của máy Linux) + ghi Qdrant | 377 giây | 5% |

Embedding vốn đã chạy trên máy Linux và chỉ chiếm 5%, nên phần đáng chuyển là OCR.

Hiện trạng máy Linux lúc viết mục này (23/12/2026): Qwen4 đã tắt và không tự chạy khi bật máy; `chatbot-embed` đang chạy bản GPU (~5,5 GB), GPU còn trống ~17 GB.

**Quy ước trong mục này:** các khối lệnh **không** có `$` / `PS>` ở đầu để chép dán thẳng cả khối. IP, tài khoản và thư mục trong lệnh là của hai máy đang dùng, chép dán được ngay; áp dụng cho máy khác thì thay lại:

| Thư mục | Máy | Là gì |
| --- | --- | --- |
| `D:\Quan\Project\Chatbot` | Máy nạp chính | Dự án chatbot (có đủ `Documents\` và sổ ghi) |
| `/home/quan/Desktop/Project/chatbot` | Máy Linux | Bộ Docker embedding + Qdrant đang chạy (các mục trước gọi là `~/chatbot-embed`) |
| `/home/quan/Desktop/Project/chatbot_ingest` | Máy Linux | **Thư mục mới**, chỉ dùng cho lượt nạp tạm này |

> **Hai điều không được làm:**
> 1. **Không chép dự án vào `/home/quan/Desktop/Project/chatbot`**: sẽ ghi đè `.env` của embedding/Qdrant.
> 2. **Không chạy `chatbot ingest` trên máy nạp chính** từ bước 16.1 cho tới khi chép xong sổ ghi về ở bước 16.6 (nhớ tắt cả task nạp hằng đêm ở mục 10 nếu có): hai sổ ghi sẽ lệch nhau.

**Theo dõi tiến độ** (đánh dấu khi xong):

- [ ] 16.1 Chép dữ liệu từ máy nạp chính sang máy Linux
- [ ] 16.2 Cài chatbot trên máy Linux
- [ ] 16.3 Sửa `.env`, `chatbot check` đạt
- [ ] 16.4 Đối chiếu sổ ghi: **THIẾU tệp = 0**
- [ ] 16.5 Chạy thử một tệp, rồi nạp toàn bộ
- [ ] 16.6 Chép kết quả về máy nạp chính, `chatbot ingest` báo nạp 0 tệp
- [ ] 16.7 Đưa embedding ra khỏi GPU của máy Linux
- [ ] 16.8 Bật lại Qwen4

### Hiểu trước khi chép: dữ liệu nằm ở đâu, chép đi chép về những gì

`chatbot ingest` chạy ở máy nào thì **máy đó** phải có tài liệu gốc để đọc và sổ ghi để biết tệp nào đã xong. Chuyển việc nạp từ máy nạp chính sang máy Linux vì vậy phải mang theo hai thứ đó, xong việc thì mang **kết quả** về.

| Dữ liệu | Là gì | Lúc đi: máy nạp chính → máy Linux (16.1) | Lúc về: máy Linux → máy nạp chính (16.6) |
| --- | --- | --- | --- |
| `Documents\` | Tài liệu gốc (PDF, Word, Excel) | **Chép.** Linux phải có tệp gốc mới OCR được | **Không chép.** Linux chỉ đọc, không sửa; bản gốc vẫn còn nguyên trên máy nạp chính |
| `data\registry.sqlite` | Sổ ghi: tệp nào đã nạp, mã băm bao nhiêu | **Chép.** Để không nạp lại các tệp đã xong | **Chép.** Để máy nạp chính biết máy Linux đã nạp xong những tệp nào |
| `data\chunks\` | Bản sao nội dung từng đoạn, để `chatbot chunks` xem lại | Nên chép (không bắt buộc) | Nên chép (không bắt buộc) |
| `data\converted\` | Bản chữ sau OCR của từng tệp, để mở xem OCR đúng không | Không cần | Nên chép (không bắt buộc) |
| **Vector** | Thứ chatbot dùng để tìm kiếm | **Không chép** | **Không chép** |

**Vì sao không phải chép vector:** vector không nằm trong thư mục `data\`. Cả hai máy đều ghi thẳng vào **cùng một Qdrant** trên máy Linux (`QDRANT_URL`), nên nạp ở máy nào thì vector cũng nằm sẵn ở đó.

### 16.1. Chép dữ liệu từ máy nạp chính sang máy Linux

PowerShell trên **máy nạp chính**:

```powershell
# Vào thư mục chatbot: các lệnh dưới ghi đường dẫn tính từ đây (data\..., Documents)
cd D:\Quan\Project\Chatbot

# Nơi nhận, đặt vào biến để khỏi gõ lại: <tài khoản>@<IP máy Linux>:<thư mục>
$dich = "quan@172.16.34.102:/home/quan/Desktop/Project/chatbot_ingest"

# (1) Tạo thư mục mới trên Linux
ssh quan@172.16.34.102 "mkdir -p /home/quan/Desktop/Project/chatbot_ingest/data"

# (2) Chương trình + cấu hình
scp -r -p src config prompts requirements.txt pyproject.toml .env "${dich}/"

# (3) Sổ ghi: tệp nào đã nạp xong
scp -p data\registry.sqlite "${dich}/data/"

# (4) Bản sao nội dung các đoạn (nên có, không bắt buộc)
scp -r -p data\chunks "${dich}/data/"

# (5) TOÀN BỘ tài liệu gốc
scp -r -p Documents "${dich}/"
```

**Vì sao phải chép từng thứ:**

| Lệnh | Vì sao | Không chép thì sao |
| --- | --- | --- |
| (2) `src`, `config`, `prompts`, `requirements.txt`, `pyproject.toml`, `.env` | Máy Linux chưa có chương trình chatbot. `.env` chứa địa chỉ và khoá của embedding, Qdrant | Không có lệnh `chatbot`; hoặc báo `401` vì thiếu khoá |
| (3) `registry.sqlite` | Mỗi lần nạp, chatbot so mã băm từng tệp với sổ này: trùng thì bỏ qua | Linux tưởng chưa nạp tệp nào → OCR lại **từ tệp 1** thay vì từ tệp 600 |
| (4) `data\chunks` | Để thư mục này đủ cho mọi tệp, không chỉ các tệp nạp trên Linux | Việc nạp vẫn chạy đúng |
| (5) `Documents` | Xem giải thích ngay dưới | Không có gì để đọc, **và mất vector đã có** |

**Vì sao phải chép `Documents`?**

- Bước OCR phải **mở tệp PDF gốc**, và nó chạy trên máy gõ lệnh `chatbot ingest`. Máy Linux trước giờ chỉ nhận *chữ đã đọc sẵn* do máy nạp chính gửi sang để tạo vector, chưa từng có tệp PDF nào.
- Nay OCR chuyển sang Linux thì tệp gốc cũng phải có mặt ở Linux.

**Vì sao phải chép đủ cả 1047 tệp, không chỉ các tệp chưa nạp?**

- Cuối mỗi lượt nạp, chatbot so sổ ghi với thư mục `Documents`. Tệp **có trong sổ mà không thấy trong thư mục** được hiểu là *bạn đã xoá tài liệu đó*, nên chatbot xoá luôn vector của nó trong Qdrant.
- Nếu chỉ chép 448 tệp chưa nạp thì 599 tệp đã nạp trên máy nạp chính sẽ bị coi là đã xoá, mất toàn bộ công OCR trước đó. Bước 16.4 dùng để chặn đúng lỗi này.

**Giải thích lệnh:**

- `scp` chép tệp giữa hai máy qua SSH; mỗi lệnh có thể hỏi mật khẩu tài khoản `quan`. `-r` = chép cả thư mục con.
- `-p` = giữ nguyên ngày sửa của tệp. Chatbot lưu ngày này cùng từng đoạn để ưu tiên bản mới hơn khi các tài liệu mâu thuẫn; thiếu `-p` thì mọi tệp mang ngày hôm chép.
- **Không** chép `.venv`: môi trường ảo của Windows không dùng được trên Linux, bước 16.2 tạo cái mới.

### 16.2. Cài chatbot trên máy Linux

Đăng nhập `ssh quan@172.16.34.102`, rồi:

```bash
# tmux giữ lệnh chạy tiếp khi mất kết nối SSH, dùng ở bước 16.5
sudo apt install -y tmux
# Vào thư mục vừa chép sang
cd ~/Desktop/Project/chatbot_ingest
# Tạo môi trường ảo: thư mục .venv chứa Python và thư viện riêng cho chatbot, không đụng Python của Ubuntu
python3.12 -m venv .venv
# Kích hoạt nó cho cửa sổ này (đầu dòng lệnh hiện (.venv)). Mở cửa sổ mới thì phải gõ lại
source .venv/bin/activate
# Cài mọi thư viện ghi trong tệp này, kể cả chính lệnh "chatbot"
pip install -r requirements.txt
```

Trên Linux, pip tự cài torch **bản GPU** (khác Windows). Kiểm tra – phải in `True`:

```bash
# python -c = chạy một dòng Python: in phiên bản torch và torch có dùng được GPU không
python -c "import torch; print(torch.__version__, torch.cuda.is_available())"
```

### 16.3. Sửa `.env` và kiểm tra

Thêm vào **cuối** tệp `.env` trong `chatbot_ingest` (biến bị trùng thì dòng cuối có hiệu lực, không cần xoá dòng cũ):

```bash
# Ghi thêm các dòng nằm giữa hai chữ EOF vào CUỐI tệp .env. Phải là >> (ghi thêm);
# gõ nhầm > là ghi đè, mất hết khoá và địa chỉ đang có trong .env
cat >> .env <<'EOF'

DOCS_DIR=Documents
DATA_DIR=data
PDF_DEVICE=cuda
PDF_GPU_MAX_GB=12
INGEST_SUBPROCESS=true
SQL_ENABLED=false
CHAT_STORE_ENABLED=false
EOF
# Chỉ tài khoản của bạn đọc được tệp này, vì trong đó có khoá
chmod 600 .env
# Gọi thử từng dịch vụ. Báo "chatbot: command not found" thì gõ lại: source .venv/bin/activate
chatbot check
```

| Biến | Vì sao đặt như vậy |
| --- | --- |
| `DOCS_DIR`, `DATA_DIR` | Dùng thư mục vừa chép, phòng khi `.env` chép từ máy nạp chính ghi đường dẫn Windows |
| `PDF_DEVICE=cuda` | OCR bằng GPU của máy Linux |
| `PDF_GPU_MAX_GB=12` | Trần VRAM cho OCR: 12 GB + embedding ~5,5 GB vẫn vừa card 24 GB. Trên máy nạp chính không đặt trần, có tệp PyTorch giữ tới 22 GB |
| `INGEST_SUBPROCESS=true` | Thư viện OCR sập thì chỉ tệp đó bị ghi lỗi, các tệp sau vẫn nạp |
| `SQL_ENABLED`, `CHAT_STORE_ENABLED` | Nạp tài liệu không cần SQL Server |

**Đạt** khi ba dòng này `[ OK ]`:

- `Embedding`: `'model': 'Qwen3-Embedding-4B', 'dim': 2560`
- `Đọc PDF/OCR bằng GPU`
- `Qdrant`: `'collection': 'docs__qwen3-embedding-4b'`, `points` khác 0

Dòng `Qwen4 (Strata)` báo lỗi là bình thường (đang tắt). Dòng `Rerank` lỗi cũng không ảnh hưởng việc nạp.

### 16.4. Đối chiếu sổ ghi với tài liệu (không bỏ qua)

> Nếu chép thiếu tài liệu, `chatbot ingest` hiểu là tệp đã bị xoá và **xoá luôn vector của tệp đó trong Qdrant**. Phải đối chiếu trước khi nạp.

Đoạn dưới tạo tệp `kiem_tra.py` rồi chạy; nó chỉ đọc, không sửa gì:

```bash
# Tạo tệp kiem_tra.py từ các dòng nằm giữa hai chữ EOF (chép nguyên khối, kể cả dòng EOF cuối)
cat > kiem_tra.py <<'EOF'
import sqlite3
from chatbot.config import settings
from chatbot.ingest.scan import iter_source_files
files = {f.doc_id for f in iter_source_files(settings.docs_path)}
db = sqlite3.connect(settings.registry_path)
rows = db.execute("SELECT doc_id, file_path, status FROM documents WHERE collection=?",
                  (settings.collection_name,)).fetchall()
thieu = [p for d, p, s in rows if d not in files]
print("Collection            :", settings.collection_name)
print("Tệp trong Documents   :", len(files))
print("Đã nạp OK trong sổ    :", sum(s == "ok" for d, p, s in rows))
print("Có trong sổ, THIẾU tệp:", len(thieu))
for p in thieu[:20]: print("   ", p)
EOF
# Chạy: so danh sách tệp trong sổ ghi với các tệp thật sự có trong Documents
python kiem_tra.py
```

| Dòng | Giá trị cần có | Khác thì sao |
| --- | --- | --- |
| Collection | `docs__qwen3-embedding-4b` | Sai tên model embedding trong `.env` – sửa trước khi nạp |
| Tệp trong Documents | 1047 (số tệp lúc viết; bằng số `Tìm thấy N tệp` trong log máy nạp chính) | Chép thiếu `Documents` |
| Đã nạp OK trong sổ | Khoảng 599 | `0` = chưa chép được `registry.sqlite`, sẽ phải nạp lại từ đầu |
| **Có trong sổ, THIẾU tệp** | **0** | **Dừng lại**, chép lại `Documents` rồi đối chiếu lại |

### 16.5. Chạy thử, rồi nạp toàn bộ

Thử tệp thứ 600 – tệp đang đọc lúc lượt nạp trên máy nạp chính bị chết:

```bash
# --match = chỉ nạp tệp có đường dẫn chứa chuỗi này. Thử một tệp trước để biết OCR và GPU chạy được
chatbot ingest --match "NCR-2204009"
```

Lần đầu cần Internet để tải model đọc bố cục và OCR. Kết quả cần có: `nạp 1 tệp ... lỗi 0 tệp`.

Nạp toàn bộ trong `tmux` để mất kết nối SSH vẫn chạy tiếp:

```bash
# Mở một cửa sổ tmux tên "ingest"; lệnh chạy trong đó không bị tắt khi bạn đóng SSH
tmux new -s ingest
```

Trong cửa sổ `tmux` vừa mở:

```bash
# Cửa sổ tmux là cửa sổ mới, nên phải vào thư mục và kích hoạt môi trường lại
cd ~/Desktop/Project/chatbot_ingest
# Để gõ được lệnh chatbot
source .venv/bin/activate
# Nạp toàn bộ: tệp đã có trong sổ ghi được bỏ qua, chỉ làm phần còn lại
chatbot ingest
```

| Việc | Cách làm |
| --- | --- |
| Thoát ra, để chạy tiếp | **Ctrl+B**, thả ra, bấm **D** |
| Xem lại | `tmux attach -t ingest` |
| Xem VRAM | `nvidia-smi` |
| Dừng giữa chừng | **Ctrl+C** trong cửa sổ `tmux`; chạy lại `chatbot ingest` thì tiếp tục từ chỗ dừng |

Xong khi thấy `Xong trong ... giây`. Có tệp `LỖI` thì chạy lại `chatbot ingest` (chỉ thử lại các tệp lỗi).

### 16.6. Chuyển kết quả về máy nạp chính

**Mục đích:** các tệp còn lại được nạp trên Linux, nên chỉ sổ ghi của Linux biết chúng đã xong. Sổ ghi của máy nạp chính vẫn là bản cũ, dừng ở khoảng tệp 600. Bước này mang sổ mới về để máy nạp chính tiếp tục làm máy nạp như trước.

**Điều kiện:** lượt nạp trên Linux đã in `Xong trong ... giây` và báo **lỗi 0 tệp** (còn tệp lỗi thì chạy lại `chatbot ingest` trên Linux trước). Chép khi đang nạp sẽ được một sổ ghi dở dang.

PowerShell trên **máy nạp chính**:

```powershell
# Vào thư mục chatbot của máy nạp chính: data\ trong các lệnh dưới là thư mục data ở đây
cd D:\Quan\Project\Chatbot

# Nơi lấy về: thư mục data của bản nạp tạm trên Linux
$nguon = "quan@172.16.34.102:/home/quan/Desktop/Project/chatbot_ingest/data"

# (1) Giữ lại sổ ghi cũ của máy nạp chính, phòng khi chép hỏng
Copy-Item data\registry.sqlite data\registry_truoc_khi_chuyen.sqlite

# (2) Lấy sổ ghi mới về, GHI ĐÈ sổ cũ  <- lệnh quan trọng nhất
scp -p "${nguon}/registry.sqlite" data\

# (3) Lấy bản sao nội dung các đoạn
scp -r -p "${nguon}/chunks" data\

# (4) Lấy bản chữ sau OCR
scp -r -p "${nguon}/converted" data\

# (5) Kiểm tra: phải báo nạp 0 tệp
chatbot ingest
```

**Vì sao cần từng lệnh:**

| Lệnh | Vì sao | Bỏ qua thì sao |
| --- | --- | --- |
| (1) Sao lưu sổ cũ | Lệnh (2) ghi đè `registry.sqlite`. Nếu đứt mạng giữa chừng, tệp có thể hỏng; có bản sao thì khôi phục được | Hỏng sổ thì không còn bản nào trên máy nạp chính để quay lại |
| (2) `registry.sqlite` | Báo cho máy nạp chính biết cả 1047 tệp đã nạp | **Máy nạp chính OCR lại toàn bộ các tệp Linux đã làm** (nhiều giờ, và có thể chết giữa chừng như trước) |
| (3) `chunks` | Để `chatbot chunks "<tệp>"` trên máy nạp chính xem được cách chia đoạn, kèm tham số lúc nạp | Hỏi đáp vẫn đúng. `chatbot chunks` phải đọc từ Qdrant, không có tham số lúc nạp |
| (4) `converted` | Để mở bản chữ `.md` xem OCR có sai không, khi câu trả lời có chỗ lạ | Hỏi đáp vẫn đúng. Muốn xem bản chữ thì phải OCR lại tệp đó |
| (5) `chatbot ingest` | Để **kiểm tra**, không phải để nạp: so từng tệp trong `Documents` với sổ mới | Không biết chép về có đúng không cho tới lần nạp sau |

Lệnh (3) và (4) chỉ **thêm hoặc ghi đè** tệp cùng tên; các tệp cũ khác trong `data\chunks`, `data\converted` của máy nạp chính vẫn còn.

**Vì sao ở bước này không chép `Documents` về?**

- `Documents` được chép **sang** Linux ở bước 16.1 chỉ để Linux có tệp mà đọc. Lượt nạp không sửa, không thêm, không xoá tệp nào trong đó.
- Bản gốc vẫn nằm nguyên ở `D:\Quan\Project\Chatbot\Documents`, chép về chỉ tốn thời gian.
- **Đừng xoá `Documents` trên máy nạp chính** dù đã nạp xong: máy này cần nó để mở tệp gốc khi bấm vào nguồn của câu trả lời, và nếu thiếu tệp thì lần nạp sau sẽ xoá vector của tệp đó (lý do ở bước 16.1).

**Vì sao không chép vector về?** Vector nằm trong Qdrant trên máy Linux, máy nạp chính vẫn đọc từ đó qua mạng. **Giữ nguyên `QDRANT_URL`.**

**Đọc kết quả lệnh (5):**

| Kết quả | Nghĩa | Làm gì |
| --- | --- | --- |
| `nạp 0 tệp`, `bỏ qua 1047 tệp`, `xoá 0 tệp` | **Đạt** | Sang bước 16.7 |
| Nạp đúng số tài liệu bạn mới thêm vào `Documents` máy nạp chính trong lúc chờ | Bình thường: tệp mới, chưa có trong sổ | Để chạy xong |
| Bắt đầu nạp lại từ khoảng tệp 600 | Lệnh (2) chưa chép được sổ mới | Bấm **Ctrl+C**, chạy lại lệnh (2) rồi (5) |

Muốn quay lại sổ ghi cũ: `Copy-Item data\registry_truoc_khi_chuyen.sqlite data\registry.sqlite`. Mọi thứ ổn thì xoá tệp `registry_truoc_khi_chuyen.sqlite` cũng được.

Từ đây máy nạp chính lại là máy nạp duy nhất (mục 8.1): **không chạy `chatbot ingest` trên Linux nữa**.

### 16.7. Đưa embedding ra khỏi GPU của máy Linux

Embedding vẫn cần khi hỏi đáp (tạo vector câu hỏi), nhưng phải nhường GPU cho Qwen4. Chọn **một** cách; cả hai dùng cùng model nên không phải nạp lại.

**Cách A – chạy bằng CPU trên máy Linux (khuyên dùng).** Không phải sửa gì trên Windows; mỗi câu hỏi chờ thêm khoảng 1 giây.

```bash
# Thư mục chứa docker-compose.yml của embedding (khác thư mục nạp tạm chatbot_ingest)
cd ~/Desktop/Project/chatbot
nano .env                      # thêm # vào đầu dòng COMPOSE_FILE=...
# Đọc lại .env, thay container GPU bằng container CPU. Chỉ đụng "embed", Qdrant vẫn chạy
docker compose up -d embed
```

**Cách B – chạy trên máy nạp chính** (cần GPU 12 GB). Không tốn CPU máy Linux, câu hỏi nhanh hơn, nhưng embedding 4B + rerank 4B chiếm khoảng 10–11/12 GB VRAM (ước tính), gần như không còn chỗ để OCR bằng GPU khi có tài liệu mới.

1. `scripts\model_servers\config.py` trên máy nạp chính: `MAY_NAY = "may_250"` (`may_250` chỉ là tên khối cấu hình có sẵn trong tệp cho máy này, không phải địa chỉ); khối `EMBED` của nó đặt `"CHAY": True`, `"SIZE": "4B"`.
2. Chạy lần lượt:

   ```powershell
   # Tải model embedding 4B về máy này (một lần)
   .venv\Scripts\python scripts\model_servers\setup.py
   # Chạy server embedding và rerank ở chế độ nền
   .venv\Scripts\python scripts\model_servers\start.py
   ```
3. `.env` máy nạp chính: đổi địa chỉ thành `http://127.0.0.1:8001/v1` ở `REMOTE_EMBED_URL` (kiểu cũ) hoặc `EMBED_URL` (kiểu mới). **Giữ nguyên** tên model `Qwen3-Embedding-4B`.
4. `chatbot check` thấy Embedding `[ OK ]`, `'dim': 2560` thì tắt bản trên máy Linux:

   ```bash
   # Dừng riêng embedding để trả GPU cho Qwen4. KHÔNG dùng "docker compose down": lệnh đó dừng cả Qdrant
   cd ~/Desktop/Project/chatbot && docker compose stop embed
   ```

### 16.8. Bật lại Qwen4

Trên máy Linux:

```bash
nvidia-smi                     # llama-server của embedding KHÔNG còn trong danh sách
# enable = tự chạy khi bật máy; --now = chạy luôn bây giờ. strata.service là Qwen4;
# strata-watchdog.timer kiểm tra mỗi phút và tự chạy lại khi Qwen4 treo
sudo systemctl enable --now strata.service strata-watchdog.timer
```

Đợi vài phút để nạp model. Trên máy nạp chính: `chatbot check` – mọi dòng `[ OK ]` – rồi khởi động lại `chatbot api`.

### 16.9. Dọn dẹp

Khi máy nạp chính đã hỏi đáp và nạp bình thường, xoá bản nạp tạm **trên máy Linux** để lấy lại đĩa (đĩa máy này đã dùng ~89%). Lệnh này xoá cả bản sao `Documents` trong đó; bản gốc trên máy nạp chính không bị ảnh hưởng:

```bash
# Xoá hẳn thư mục nạp tạm và mọi thứ bên trong, KHÔNG hỏi lại, không có thùng rác.
# Nhìn kỹ tên trước khi Enter: phải là chatbot_ingest, không phải chatbot (nơi chứa dữ liệu Qdrant)
rm -rf ~/Desktop/Project/chatbot_ingest
```

### 16.10. Lỗi hay gặp

| Triệu chứng | Nguyên nhân | Cách sửa |
| --- | --- | --- |
| `chatbot: command not found` | Chưa bật môi trường ảo trong cửa sổ này | `cd ~/Desktop/Project/chatbot_ingest && source .venv/bin/activate` |
| torch in `False` | torch không thấy GPU | Xem `nvidia-smi` có chạy không; gửi kết quả `python -c "import torch; print(torch.__version__, torch.version.cuda)"` để kiểm tra |
| Embedding / Qdrant `401` | Khoá trong `.env` vừa chép khác khoá trong `~/Desktop/Project/chatbot/.env` | Mục 1.5 |
| Log có `Docling báo partial_success – có trang bị bỏ` | Một trang cần nhiều VRAM hơn trần | Tăng `PDF_GPU_MAX_GB` (tối đa ~15 khi embedding còn trên GPU), rồi `chatbot ingest --match "<tệp>" --force` |
| `LỖI ... bị SẬP (mã thoát ...)` ở một tệp | Thư viện OCR sập khi đọc tệp đó | Các tệp khác vẫn nạp tiếp. Xem cuối `logs/<ngày>/ingest.log`; tệp vẫn lỗi khi chạy lại thì thử bản PDF/Word gốc |
| Bước 16.6 nạp lại nhiều tệp thay vì 0 | Chưa chép được `registry.sqlite`, hoặc `Documents` hai máy khác nhau | **Ctrl+C**, chép lại `registry.sqlite` rồi chạy lại |
