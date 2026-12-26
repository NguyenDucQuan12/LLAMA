"""
=============================================================================
 config.py – CẤU HÌNH server embedding/rerank chạy trên MÁY NÀY
=============================================================================
 Đây là tệp DUY NHẤT cần sửa. Ba script đều đọc cấu hình từ đây:

     scripts\\model_servers\\setup.py   tải llama-server.exe + model (MỘT lần mỗi máy)
     scripts\\model_servers\\start.py   chạy server (mỗi lần bật máy)
     scripts\\model_servers\\stop.py    tắt các server đang chạy

 Chạy script bằng Python trong môi trường ảo của dự án, đứng ở thư mục dự án, ví dụ:
     .venv\\Scripts\\python scripts\\model_servers\\start.py
 (gõ ".venv\\Scripts\\python" thay cho "python" để chắc chắn dùng đúng bản Python đã cài đủ
 thư viện của dự án, không phải Python chung của máy). Sửa tệp này xong thì chạy stop.py rồi
 start.py: server đang chạy không tự đọc lại cấu hình.

 ĐỌC TRƯỚC – BA CÂU HỎI ĐỘC LẬP CHO MỖI SERVER (embedding, rerank)
 -----------------------------------------------------------------
 Chatbot cần 2 server: EMBEDDING (biến chữ thành vector để tìm) và RERANK (chấm
 lại mức liên quan). Mỗi server trả lời RIÊNG 3 câu hỏi, không phụ thuộc nhau:

   1. Server chạy ở MÁY NÀO?   -> quyết định ĐỊA CHỈ chatbot gọi (EMBED_URL /
                                  RERANK_URL trong .env của MÁY CHẠY CHATBOT):
        cùng máy với chatbot : http://127.0.0.1:<cổng>/v1
        máy khác             : http://<IP máy chạy server>:<cổng>/v1

   2. AI được gọi server?       -> CHO_MAY_KHAC_GOI dưới đây (máy chạy server):
        chỉ chatbot trên CHÍNH máy này gọi    : False (nghe 127.0.0.1 – an toàn nhất)
        chatbot ở MÁY KHÁC cũng cần gọi tới   : True  (nghe 0.0.0.0 + mở tường lửa)

   3. Model CỠ NÀO?             -> "SIZE" dưới đây, chọn theo GPU của máy chạy server

 Ví dụ:
   - Một máy mạnh chạy CẢ chatbot lẫn 2 server: máy đó bật cả EMBED và RERANK,
     SIZE "4B", CHO_MAY_KHAC_GOI False; .env ghi 127.0.0.1 cho cả hai.
   - Embedding chạy ở máy khác (ví dụ một máy Linux), rerank chạy cùng máy chatbot:
     máy chatbot chỉ bật RERANK (CHAY True), EMBED CHAY False;
     .env: EMBED_URL=http://<IP máy chạy embedding>:8001/v1 (ví dụ http://172.16.34.102:8001/v1),
           RERANK_URL=http://127.0.0.1:8002/v1.
     Chỉ đổi ĐỊA CHỈ của đúng server chạy ở máy khác.

 Các IP trong tệp này (172.16.34.102, 172.16.34.250) CHỈ LÀ VÍ DỤ: thay bằng IP thật. Xem IP:
 gõ "ipconfig" trên Windows, "hostname -I" trên Linux. Tên gọi từng máy ("máy chạy embedding",
 "máy hỏi đáp"...): docs\\HUONG_DAN.md, "Quy ước tên máy và địa chỉ".

 Ba thứ phải KHỚP giữa máy chạy server và .env của máy chạy chatbot:
   cổng (PORT ↔ số cổng trong URL), cỡ model (SIZE ↔ tên model), khoá (API_KEY ↔ EMBED_API_KEY).

 Làm theo thứ tự BƯỚC 1 -> BƯỚC 4. Thường chỉ cần BƯỚC 1 (chọn máy).
=============================================================================
"""

# =============================================================================
# BƯỚC 1 – MÁY ĐANG CHẠY SCRIPT LÀ MÁY NÀO
# =============================================================================
# Giá trị là một tên trong CAU_HINH_MAY ở BƯỚC 2. Mỗi tên là MỘT MÁY THẬT, nên chép
# cả dự án sang máy khác thì chỉ cần đổi dòng này.
#   "laptop"  : máy phát triển (laptop, RTX 2050 4 GB)
#   "may_250" : máy hỏi đáp, kiêm máy nạp và máy chạy rerank (máy để bàn, RTX 3060 12 GB)
# Tên khối chỉ là NHÃN để chọn, KHÔNG phải địa chỉ: "may_250" là tên đặt từ trước, đổi IP
# máy đó cũng không cần sửa. Muốn đổi tên thì sửa cả ở đây lẫn trong CAU_HINH_MAY.
# Máy mới: chép một khối trong CAU_HINH_MAY, đặt tên mới, sửa rồi ghi tên đó ở đây.
MAY_NAY = "laptop"


# =============================================================================
# BƯỚC 2 – THÔNG SỐ TỪNG MÁY
# =============================================================================
# Mỗi máy gồm 2 thông số chung + 2 khối "EMBED", "RERANK" (mỗi server một khối):
#
# Chung cho máy:
#  "CHO_MAY_KHAC_GOI"  Câu hỏi 2 ở trên. False -> nghe 127.0.0.1 ; True -> nghe 0.0.0.0
#                      (start.py in lệnh mở tường lửa cho các cổng đang chạy).
#  "BACKEND"           Bản llama.cpp cần tải (chỉ dùng ở setup.py):
#                      "cuda" : card NVIDIA (nhanh nhất) · "vulkan" : AMD/Intel · "cpu" : không GPU.
#
# Trong mỗi khối "EMBED" / "RERANK":
#  "CHAY"        True = chạy server này trên máy này. False = không chạy (server đó ở máy
#                khác – sửa URL trong .env của chatbot – hoặc RERANK_ENABLED=false).
#                setup.py chỉ tải model của server có CHAY True; stop.py luôn tắt cả hai.
#  "SIZE"        Cỡ model Qwen3-Embedding / Qwen3-Reranker (câu hỏi 3):
#                "0.6B" : ~0,6 GB/model, hợp GPU 4 GB.
#                "4B"   : chính xác hơn, ~4,3 GB/model, cần GPU >= 12 GB (hoặc CPU, chậm).
#                "8B"   : chính xác nhất, ~8 GB/model, cần GPU >= 20 GB.
#                Embedding và rerank chọn cỡ RIÊNG được.
#                ĐỔI CỠ EMBEDDING = đổi model -> phải "chatbot ingest" lại (vector các cỡ
#                không so sánh được). Đổi cỡ rerank thì KHÔNG cần nạp lại.
#  "PORT"        Cổng server. Phải khớp số cổng trong EMBED_URL / RERANK_URL của .env.
#                Mặc định embedding 8001, rerank 8002.
#  "DEVICE"      "gpu" : dùng card đồ hoạ (cần BACKEND "cuda" hoặc "vulkan").
#                "cpu" : KHÔNG đụng tới GPU (0 MB VRAM) – khi GPU đã đầy. Chậm hơn nhiều.
#                Đo trên laptop (embedding 0.6B, 32 đoạn ~580 token, 17/12/2026):
#                    gpu, GPU_LAYERS 99 : 2,6 giây   VRAM ~1,4 GB
#                    gpu, GPU_LAYERS 0  : 5,2 giây   VRAM ~0,35 GB  (tiết kiệm VRAM)
#                    cpu                : 91  giây   VRAM 0
#                Đổi gpu <-> cpu KHÔNG cần nạp lại tài liệu (cùng model, vector như nhau).
#  "GPU_LAYERS"  Chỉ khi DEVICE "gpu": số lớp model đặt trong VRAM. 99 = tất cả (nhanh nhất);
#                0 = model ở RAM, GPU chỉ giúp tính (ít VRAM nhất, vẫn nhanh ~17 lần CPU).
#  "CPU_THREADS" Chỉ khi DEVICE "cpu": số luồng CPU. 0 = llama-server tự chọn.
#  "CONTEXT"     Số token tối đa của MỘT lần xử lý, phải lớn hơn đoạn văn dài nhất
#                (chatbot chia đoạn tối đa ~1000 token). 4096 mặc định; 8192 nếu GPU dư;
#                2048 nếu GPU báo thiếu bộ nhớ.
CAU_HINH_MAY = {
    # MÁY PHÁT TRIỂN (laptop): chạy chatbot để thử. Embedding nằm ở máy chạy embedding (máy Linux,
    # docs\HUONG_DAN_EMBEDDING_LINUX.md) nên máy này chỉ chạy rerank cho chính nó.
    #   .env của máy này: EMBED_URL=http://<IP máy chạy embedding>:8001/v1   (ví dụ 172.16.34.102)
    #                     RERANK_URL=http://127.0.0.1:8002/v1               (rerank cùng máy)
    "laptop": {
        "CHO_MAY_KHAC_GOI": False,
        "BACKEND": "cuda",
        "EMBED": {"CHAY": False, "SIZE": "0.6B", "PORT": 8001, "DEVICE": "gpu",
                  "GPU_LAYERS": 99, "CPU_THREADS": 0, "CONTEXT": 4096},
        "RERANK": {"CHAY": True, "SIZE": "0.6B", "PORT": 8002, "DEVICE": "gpu",
                   "GPU_LAYERS": 99, "CPU_THREADS": 0, "CONTEXT": 4096},
    },
    # MÁY HỎI ĐÁP: chạy "chatbot api" + rerank 4B. Embedding 4B nằm ở máy chạy embedding (Linux).
    # CHO_MAY_KHAC_GOI True để máy phát triển cũng gọi được rerank 4B của máy này
    # (.env của máy phát triển: RERANK_URL=http://<IP máy này>:8002/v1, ví dụ 172.16.34.250).
    # Nếu chỉ chatbot trên chính máy này dùng rerank thì đặt False cho an toàn hơn.
    # Muốn máy này tự chạy cả embedding: đặt EMBED "CHAY": True, chạy setup.py (tải model) rồi
    # start.py, và sửa EMBED_URL trong .env thành http://127.0.0.1:8001/v1.
    "may_250": {
        "CHO_MAY_KHAC_GOI": True,
        "BACKEND": "cuda",
        "EMBED": {"CHAY": False, "SIZE": "4B", "PORT": 8001, "DEVICE": "gpu",
                  "GPU_LAYERS": 99, "CPU_THREADS": 0, "CONTEXT": 4096},
        "RERANK": {"CHAY": True, "SIZE": "4B", "PORT": 8002, "DEVICE": "gpu",
                   "GPU_LAYERS": 99, "CPU_THREADS": 0, "CONTEXT": 4096},
    },
}


# =============================================================================
# BƯỚC 3 – KHOÁ API (mật khẩu để gọi server)
# =============================================================================
# ""  (để trống) : tự đọc dòng EMBED_API_KEY=... trong tệp .env của dự án trên máy này.
#                  Nên dùng cách này khi chatbot cũng chạy trên máy này: luôn khớp.
# "chuỗi khác"   : dùng đúng chuỗi này (khi máy chạy server không có .env).
#                  Phải GIỐNG EMBED_API_KEY trong .env của MỌI máy chạy chatbot gọi tới,
#                  nếu không chatbot báo lỗi 401.
API_KEY = ""


# =============================================================================
# BƯỚC 4 – (ít khi cần đổi) THỜI GIAN CHỜ SERVER NẠP MODEL
# =============================================================================
# start.py chờ tối đa bấy nhiêu giây để mỗi server báo sẵn sàng.
# Đo trên laptop (17/12/2026): lần ĐẦU sau khi bật máy ~90 giây (Windows khởi tạo
# CUDA, log chưa in gì – không phải lỗi); các lần sau ~2 giây. Model 4B/8B lâu hơn.
# Báo "chưa sẵn sàng" KHÔNG có nghĩa server hỏng: nó vẫn chạy nền và có thể xong sau đó.
CHO_SAN_SANG_GIAY = 180
