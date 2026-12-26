# Đọc màn hình Monitor của Strata

> Chuyển từ bộ cài Qwen4 (`phuong-an-A-strata/DOC-MAN-HINH-MONITOR.md`). Các lệnh chạy trong thư mục bộ script trên **máy chạy Qwen4** (`cd ~/chatbot-strata`), xem [HUONG_DAN_STRATA_LINUX.md](HUONG_DAN_STRATA_LINUX.md).
>
> **Máy chạy Qwen4** là máy Linux đang chạy Strata, trong tài liệu này còn gọi là "máy chủ" hay "máy này". Địa chỉ `172.16.34.102` **chỉ là ví dụ**: thay bằng IP thật của máy đó (gõ `hostname -I` trên máy để xem).

Tài liệu giải thích từng ô trên màn hình Monitor của Strata, con số nào là bình thường trên máy này, và cách dùng Monitor để tìm nguyên nhân khi mô hình chậm hay lỗi. Các số liệu mẫu lấy từ máy chủ thật (RTX 4500 Ada 24 GB, Qwen4-35B-A3B gói Balanced, context 64K), đo ngày 15/12/2026.

---

## 1. Mở Monitor

| Cách | Địa chỉ / lệnh | Ghi chú |
| --- | --- | --- |
| Trình duyệt, trên máy chủ | `http://127.0.0.1:8068/#monitor` | Dán API key trong mục `About` |
| Trình duyệt, máy khác trong LAN | `http://<IP máy chạy Qwen4>:8068/#monitor` (ví dụ `http://172.16.34.102:8068/#monitor`) | Chỉ khi đã bật `lan_on.py`: mặc định Strata không nhận kết nối từ máy khác |
| Terminal trên máy chủ | `sudo python3 monitor.py` | Thoát bằng `q`, Strata vẫn chạy |

Trang web có 3 thẻ: **Chat** (hỏi thử mô hình), **Monitor** (tài liệu này), **About** (Dán API Key).

Monitor chỉ để **xem**. Có một ngoại lệ: nút **Unload** ở góc trên bên phải gỡ mô hình khỏi bộ nhớ, và mọi người dùng đều ngừng được phục vụ. Đừng bấm khi người khác đang dùng. Muốn nạp lại: `sudo python3 restart.py`.

---

## 2. Hình dung nhanh: Strata làm việc thế nào

Ba ý dưới đây giúp hiểu gần hết các con số.

**Ý 1: Hai giai đoạn của một câu trả lời.**

```
 Người dùng gửi câu hỏi
        │
        ▼
 ┌──────────────┐  "Reading"     Đọc toàn bộ prompt (câu hỏi + lịch sử + tài liệu đính kèm).
 │   PREFILL    │  nhanh:        Đo bằng "Prefill t/s". Quyết định phải CHỜ bao lâu
 │  (đọc vào)   │  ~2.000–3.000  trước khi chữ đầu tiên hiện ra (TTFT).
 └──────┬───────┘  token/giây
        ▼
 ┌──────────────┐  "Generating"  Sinh câu trả lời, từng token một.
 │   DECODE     │  chậm hơn:     Đo bằng "Decode t/s". Quyết định chữ chạy ra NHANH
 │  (viết ra)   │  ~82 token/s   cỡ nào.
 └──────────────┘
```

So sánh dễ nhớ: prefill giống **đọc lướt** một tập tài liệu, decode giống **viết tay** câu trả lời. Đọc nhanh hơn viết rất nhiều.

1 token ≈ 3–4 ký tự tiếng Anh, hoặc khoảng 1 âm tiết tiếng Việt. 82 token/giây nhanh hơn nhiều so với tốc độ đọc của con người.

**Ý 2: Expert cache, hay "kệ bếp và nhà kho".**

Qwen4-35B-A3B là mô hình MoE: có 35 tỷ tham số, chia thành rất nhiều "expert" (chuyên gia nhỏ), nhưng mỗi token chỉ dùng khoảng 3 tỷ. Toàn bộ expert không vừa 24 GB VRAM, nên Strata chia như sau:

- **VRAM (kệ bếp, ngay tầm tay):** phần dùng cho mọi token, cộng với các expert hay dùng nhất. Đây là "expert cache", hiện chứa khoảng 8.196 expert.
- **RAM (nhà kho):** toàn bộ expert. Lấy từ đây chậm hơn vì phải chuyển qua PCIe.

**VRAM hit rate** là tỷ lệ lần cần expert mà expert đó đã có sẵn trên kệ. Hit rate cao thì nhanh. Hit rate thấp thì GPU phải chờ hàng từ kho, nên chậm.

**Ý 3: Mỗi lúc chỉ trả lời một người.**

Trên máy này Strata phục vụ Qwen4 **từng request một**. Người thứ hai gửi cùng lúc sẽ ở trạng thái **Queued** (xếp hàng). Mỗi người khi đến lượt đều được tốc độ đầy đủ (~82 t/s), nhưng phải chờ những người trước xong.

---

## 3. Từng phần của màn hình

### 3.1. Model state (thanh trên cùng)

| Trạng thái | Ý nghĩa | Bình thường? |
| --- | --- | --- |
| **Idle** | Mô hình đã nạp, đang chờ request | Có |
| **Reading** | Đang đọc prompt (prefill) | Có. Prompt dài thì kéo dài vài giây |
| **Generating** | Đang sinh câu trả lời (decode) | Có |
| **Queued** | Có request đang xếp hàng chờ | Có, nếu nhiều người dùng cùng lúc. Kéo dài lâu là quá tải |
| **Unloaded** | Mô hình đã bị gỡ khỏi bộ nhớ (ai đó bấm Unload) | **Không**: chạy `restart.py` |
| **Error** | Engine gặp lỗi | **Không**: xem mục 5 |

Dòng chữ bên dưới mô tả việc đang làm (vd. "Waiting for a request"). Góc phải ghi request gần nhất, vd. `last: 299 tokens at 82.4 tok/s`.

### 3.2. Ô Model

```
qwen4-35b-a3b-balanced          ← tên dùng trong trường "model" khi gọi API
64K context · engine v0.1.79    ← độ dài context tối đa, phiên bản engine
Decode avg       82.4 t/s       ← tốc độ viết trung bình từ lúc khởi động
Prefill avg       231 t/s       ← tốc độ đọc trung bình (xem lưu ý bên dưới)
Per request   27 in · 150.0 out ← trung bình mỗi request: 27 token vào, 150 token ra
Prompt reused       0%          ← tỷ lệ prompt được dùng lại từ lần trước (mục 3.9)
Since   11:12 AM · 2 requests   ← đếm từ lúc Strata khởi động
```

**Lưu ý về Prefill avg:** con số này phụ thuộc rất mạnh vào độ dài prompt. Prompt ngắn (vài chục token) cho số thấp vì chi phí cố định chiếm phần lớn. Ví dụ thật trên máy này:

| Prompt | Prefill đo được |
| --- | --- |
| ~30 token (câu chào) | ~230 t/s |
| ~2.000 token | ~2.100 t/s |
| ~8.000 token | ~3.000 t/s |

Thấy Prefill avg khoảng 200 sau vài câu hỏi ngắn là **bình thường**, không phải máy chậm.

### 3.3. Ô Speed

- **Số lớn bên trái (Decode):** tốc độ viết, trung bình trong phiên chạy. Dòng nhỏ `min · max` cho biết dao động.
- **Số lớn bên phải (Prefill):** tốc độ đọc.
- Biểu đồ: tốc độ theo thời gian.

Mức của máy này: decode **80–90 t/s** khi hit rate cao. Mục tiêu dự án là ≥ 60 t/s.

### 3.4. Ô GPU load

Phần trăm thời gian GPU đang tính. **0% khi Idle** là đúng. Khi đang trả lời, số này tăng cao. Biểu đồ có các đỉnh ứng với từng request.

### 3.5. Ô VRAM

```
23.3 / 24 GB             ← gần đầy: ĐÚNG THIẾT KẾ, không phải lỗi
8,196 experts cached     ← số expert đang nằm sẵn trên "kệ bếp"
```

Strata cố ý dùng hết VRAM còn trống làm expert cache. Trên máy có giao diện desktop, desktop đã chiếm khoảng 2,1 GB. Nếu chạy máy không giao diện, số expert cache sẽ tăng (xem [HUONG_DAN_STRATA_LINUX.md, mục 14](HUONG_DAN_STRATA_LINUX.md#14-vram-và-màn-hình)).

### 3.6. Ô GPU temp và Power

| | Rảnh | Đang trả lời | Cần chú ý khi |
| --- | --- | --- | --- |
| Nhiệt độ | 35–40 °C | thường dưới 80 °C | Liên tục trên 85 °C: kiểm tra quạt, luồng gió |
| Công suất | ~7 W | trung bình ~154 W, trần 210 W | Thường xuyên chạm 210 W: card bị giới hạn công suất, tốc độ có thể giảm nhẹ |

### 3.7. Hàng dưới: PCIe, CPU, Disk read

| Ô | Mẫu | Ý nghĩa |
| --- | --- | --- |
| **PCIe** | `Gen4 x16`, `idle Gen1`, `to GPU 0.8 MB/s` | Đường nối giữa RAM và GPU. Lúc rảnh hạ xuống Gen1 để tiết kiệm điện (bình thường). "to GPU" cao khi phải chở nhiều expert từ RAM lên, tức hit rate đang thấp |
| **CPU** | `2%`, 12 nhân, 24 luồng | Thấp là tốt: GPU làm gần hết việc. CPU tăng mạnh khi trả lời thường đi kèm hit rate thấp |
| **Disk read** | `0.0 MB/s` | Không đọc mô hình từ SSD khi trả lời. Nếu số này cao kéo dài khi đang trả lời, RAM không đủ chứa mô hình: rất chậm |

### 3.8. Context fill

Vòng tròn cho biết bộ nhớ hội thoại đã dùng bao nhiêu so với giới hạn context, vd. `1%  330 / 64K`.

- **Cached:** token đã nằm trong bộ nhớ hội thoại.
- **Reading:** token của prompt đang được đọc.
- **Answer:** token đang được sinh ra.

Gần 100% nghĩa là hội thoại (hoặc tài liệu đưa vào) sắp vượt 64K token, khoảng 150–200 trang chữ. Khi đó nên mở hội thoại mới, hoặc cân nhắc tăng context lên 128K.

### 3.9. Recent requests

Mỗi dòng là một request. Ví dụ thật:

| TIME | STATUS | PROMPT | REUSED | OUTPUT | PREFILL T/S | DECODE T/S | VRAM HIT RATE | DURATION |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 11:13:39 | Done | 31 | 0 | 299 | 220 | 82.4 | 97.9% | 3.8 s |
| 11:12:32 | Max tokens | 23 | 0 | 1 | 247 | – | 99.4% | 0.1 s |

| Cột | Ý nghĩa |
| --- | --- |
| **STATUS** | `Done`: trả lời xong tự nhiên. `Max tokens`: dừng vì chạm giới hạn `max_tokens` bên gọi đặt. Dòng thứ hai ở trên chỉ sinh 1 token, gần như chắc chắn là một lần kiểm tra kết nối |
| **PROMPT** | Số token đầu vào |
| **REUSED** | Số token prompt được dùng lại từ request trước, không phải đọc lại. Cao trong hội thoại nhiều lượt (lịch sử chat lặp lại), nên lượt sau nhanh hơn |
| **OUTPUT** | Số token sinh ra (gồm cả phần "suy nghĩ" nếu bật) |
| **PREFILL T/S / DECODE T/S** | Tốc độ đọc / viết **của riêng request này** |
| **VRAM HIT RATE** | Tỷ lệ expert có sẵn trên GPU khi xử lý request này. **Đây là cột quan trọng nhất khi điều tra chậm** |
| **DURATION** | Tổng thời gian request, gồm cả đọc và viết |

Dòng cuối bảng tóm tắt từ lúc khởi động, vd. `2 requests · 54 prompt tokens read at 231 tok/s (0 reused) · 300 written at 82.4 tok/s`.

---

## 4. Tự ước lượng thời gian chờ

Có thể tính nhanh bằng hai con số của máy này: **prefill ~2.000–3.000 t/s**, **decode ~82 t/s**.

```
Thời gian ≈ (token prompt ÷ prefill) + (token trả lời ÷ decode) + thời gian xếp hàng
```

**Ví dụ A: câu hỏi ngắn, trả lời một đoạn.**
Prompt 50 token, trả lời 300 token, không ai khác đang dùng.
Đọc gần như tức thì, viết 300 ÷ 82 ≈ **3,7 giây**. Khớp với dòng 11:13:39 ở trên (3,8 s).

**Ví dụ B: tóm tắt tài liệu dài.**
Dán tài liệu khoảng 8.000 token (~25 trang), yêu cầu tóm tắt 400 token.
Đọc 8.000 ÷ 3.000 ≈ 2,7 giây (benchmark đo được TTFT 2,69 s), viết 400 ÷ 82 ≈ 4,9 giây. Tổng **khoảng 7–8 giây**.

**Ví dụ C: 4 người cùng gửi một lúc.**
Mỗi người gửi prompt 2.000 token, trả lời 256 token. Một người mất khoảng 1 + 3 = 4 giây. Strata làm lần lượt, nên người cuối chờ khoảng 3 × 4 = 12 giây mới bắt đầu thấy chữ. Benchmark đo được: TTFT trung vị 6,6 s, chậm nhất 7,5 s. Trong lúc chờ, Monitor hiện **Queued**.

**Ví dụ D: bật chế độ suy nghĩ.**
Mặc định Qwen4 "suy nghĩ" trước khi trả lời (mức `high`). Phần suy nghĩ cũng là token sinh ra ở tốc độ 82 t/s. Nếu mô hình nghĩ 1.000 token trước khi trả lời 300 token, tổng là 1.300 ÷ 82 ≈ **16 giây**. Cột OUTPUT sẽ hiện 1.300, không phải 300. Câu hỏi đơn giản thì nên gửi `reasoning_effort: "off"` để trả lời ngay.

---

## 5. Tình huống thường gặp: nhìn ô nào, làm gì

### Tình huống 1: "Câu trả lời chạy ra chậm"

1. Xem cột **DECODE T/S** của request đó.
   - Khoảng 80 trở lên: tốc độ bình thường. Câu trả lời dài hoặc mô hình nghĩ nhiều (OUTPUT lớn): xem ví dụ D.
   - Thấp, khoảng 30–50: sang bước 2.
2. Xem **VRAM HIT RATE** của request đó.
   - Thấp (vd. dưới 80%), kèm **CPU** và **PCIe to GPU** tăng: nhiều expert phải lấy từ RAM. Thường gặp khi nội dung khác hẳn trước đó (đang hỏi tiếng Việt chuyển sang code). Cache tự thích nghi sau vài request. Nếu kéo dài, xem mục 6.
3. Xem **Power**: luôn ở 210 W thì card đang bị giới hạn công suất.
4. Xem **GPU temp**: trên 85 °C thì card có thể tự giảm xung.

### Tình huống 2: "Gửi xong rất lâu mới thấy chữ đầu tiên"

1. **Model state** đang **Queued**? Người khác đang được phục vụ, phải chờ (ví dụ C). Nếu chuyện này xảy ra thường xuyên, máy đang phục vụ quá nhiều người cùng lúc.
2. Cột **PROMPT** rất lớn (hàng chục nghìn token)? Đọc mất vài giây đến vài chục giây (ví dụ B).
3. **REUSED** bằng 0 trong hội thoại nhiều lượt? Ứng dụng có thể đang sửa phần đầu hội thoại mỗi lượt (vd. chèn thời gian vào system prompt), nên Strata không dùng lại được. Giữ phần đầu prompt cố định để tận dụng.

### Tình huống 3: STATUS là `Max tokens` dù câu trả lời chưa xong

Bên gọi đặt `max_tokens` quá nhỏ. Khi bật suy nghĩ, phần nghĩ cũng tính vào giới hạn này, nên có thể hết token trước khi kịp trả lời. Tăng `max_tokens` hoặc gửi `reasoning_effort: "off"`.

### Tình huống 4: Model state là `Unloaded` hoặc `Error`

```bash
# Vào thư mục bộ script trên máy chạy Qwen4
cd ~/chatbot-strata
sudo python3 status.py                                     # trạng thái và log
sudo tail -n 100 /opt/ai/.local/state/strata/launch/balanced-64k.engine.log    # log của engine
sudo python3 restart.py                                    # nạp lại
```

### Tình huống 5: Trang Monitor không mở được

| Hiện tượng | Kiểm tra |
| --- | --- |
| Trang không tải (timeout) từ máy khác | `sudo python3 lan_status.py`: Strata phải nghe `0.0.0.0:8068` và UFW cho phép mạng của bạn |
| Trang hỏi API key mãi | Key sai hoặc đã đổi: `sudo python3 key_show.py` |
| Trang tải nhưng không có số liệu | `sudo python3 health.py` |

---

## 6. Mức chuẩn của máy này (dùng để so sánh)

Đo bằng `bench.py` ngày 15/12/2026. Mỗi request sinh 256 token, có bật suy nghĩ mặc định. Số token prompt là ước lượng.

| Prompt | Người dùng cùng lúc | Chờ chữ đầu (TTFT) trung vị | TTFT chậm nhất (p95) | Tốc độ viết / request | Tổng thông lượng |
| --- | --- | --- | --- | --- | --- |
| ~2.000 | 1 | **0,95 s** | 0,98 s | **81,8 t/s** | 37,8 t/s |
| ~2.000 | 2 | 3,20 s | 3,35 s | 84,7 t/s | 51,9 t/s |
| ~2.000 | 4 | 6,60 s | 7,50 s | 86,4 t/s | 49,9 t/s |
| ~2.000 | 8 | 9,42 s | **29,0 s** | 91,5 t/s | 50,7 t/s |
| ~8.000 | 1 | **2,69 s** | 2,70 s | 87,4 t/s | 24,6 t/s |
| ~8.000 | 2 | 6,51 s | 7,04 s | 86,0 t/s | 25,2 t/s |
| ~8.000 | 4 | 10,5 s | 21,1 s | 87,7 t/s | 27,9 t/s |
| ~8.000 | 8 | 11,4 s | **56,3 s** | 87,3 t/s | 25,7 t/s |

Cách đọc bảng:

- **Tốc độ viết / request giữ ở khoảng 82–91 t/s dù bao nhiêu người.** Đến lượt ai, người đó được tốc độ đầy đủ.
- **Tổng thông lượng gần như không tăng** khi thêm người (khoảng 50 t/s với prompt 2K, khoảng 25 t/s với prompt 8K). Đây là dấu hiệu rõ của việc làm từng request một. "Tổng" tính cả thời gian đọc prompt, nên thấp hơn tốc độ viết.
- **Thời gian chờ tăng theo số người xếp hàng.** 8 người cùng gửi tài liệu 8K thì người chậm nhất chờ gần 1 phút mới thấy chữ.
- **Kết luận cho vận hành:** máy phục vụ tốt 1–2 người dùng đồng thời, chấp nhận được với 4 người, và chậm rõ rệt khi 8 người cùng gửi prompt dài.

Lần đo sau (sau `tune.py`, đổi context, hoặc nâng cấp Strata), chạy lại `sudo python3 bench.py` và so với bảng này. Kết quả lưu ở `/opt/ai/logs/bench/`.

---

## 7. Bảng tra nhanh

| Thấy gì | Nghĩa là | Làm gì |
| --- | --- | --- |
| VRAM 23+/24 GB | Expert cache dùng hết VRAM trống | Không làm gì, đúng thiết kế |
| Decode 80–90 t/s | Bình thường | — |
| Decode dưới 50 t/s, hit rate thấp | Thiếu expert trên GPU | Chờ cache thích nghi; nếu kéo dài, so với mục 6 và xem [HUONG_DAN_STRATA_LINUX.md, mục 14](HUONG_DAN_STRATA_LINUX.md#14-vram-và-màn-hình) |
| Prefill avg khoảng 200 sau vài câu ngắn | Do prompt ngắn | Không làm gì |
| Queued kéo dài | Nhiều người dùng cùng lúc | Giảm tải, hoặc tắt suy nghĩ cho câu hỏi đơn giản |
| REUSED luôn 0 trong hội thoại dài | Ứng dụng thay đổi phần đầu prompt | Giữ system prompt cố định |
| Context fill gần 100% | Sắp vượt 64K token | Mở hội thoại mới |
| Disk read cao khi đang trả lời | RAM không đủ chứa mô hình | Kiểm tra `free -h`, đóng ứng dụng tốn RAM |
| GPU temp trên 85 °C | Nóng | Kiểm tra quạt, luồng gió |
| Power luôn 210 W | Chạm giới hạn công suất | Chấp nhận, hoặc xem lại `GIOI_HAN_CONG_SUAT_W` trong `config.py` BƯỚC 3 (bộ script `~/chatbot-strata`) |
| Unloaded / Error | Mô hình không phục vụ | Mục 5, tình huống 4 |
