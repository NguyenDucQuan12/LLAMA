"""
=============================================================================
 config.py – CẤU HÌNH cho bộ script Python chạy Qwen4 (Strata) trên Linux
=============================================================================
 Đây là tệp DUY NHẤT của bộ script cần sửa. Mọi script trong thư mục này
 (install.py, start.py, stop.py, key_new.py, lan_on.py ...) đều đọc từ đây.

 Hướng dẫn đầy đủ: docs/HUONG_DAN_STRATA_LINUX.md (trong dự án chatbot).

 PHÂN BIỆT HAI LOẠI CẤU HÌNH:
   1. Tệp này (config.py): script làm việc THẾ NÀO – cài vào đâu, user nào,
      dừng có tắt tự chạy không, benchmark bao nhiêu người...
   2. /opt/ai/config/strata.conf: Strata chạy THẾ NÀO – preset mô hình, context,
      cổng, KV... Tệp đó nằm trên máy Linux, sửa bằng: sudo nano /opt/ai/config/strata.conf
      rồi: sudo python3 restart.py
      (bản mẫu ở config/strata.conf trong thư mục này chỉ được chép LẦN ĐẦU cài)

 Cách chạy mọi script: đứng trong thư mục chứa tệp này, gõ
     sudo python3 <tên script>.py
   sudo    = chạy bằng quyền quản trị (root): script phải cài dịch vụ, đọc API key, ghi /opt/ai.
   python3 = bản Python có sẵn của Ubuntu, không cần cài thêm thư viện.
 Không có tham số dòng lệnh: muốn đổi cách chạy thì sửa biến bên dưới.

 Các script này chạy trên MÁY CHẠY QWEN4 (Linux). Các IP trong tệp (172.16.34.x) CHỈ LÀ VÍ DỤ,
 thay bằng địa chỉ thật của mạng bạn (gõ "hostname -I" để xem IP của máy đang đứng).
=============================================================================
"""

# =============================================================================
# BƯỚC 1 – NƠI CÀI VÀ USER DỊCH VỤ (thường giữ nguyên)
# =============================================================================
# AI_ROOT  : thư mục chạy thật – Strata, mô hình (~22,6 GB), cấu hình, API key, log.
#            Máy đã cài Strata ở /opt/ai từ trước thì GIỮ NGUYÊN để dùng lại
#            mô hình, key và cấu hình đang có (không phải tải lại).
# SVC_USER : user hệ thống chạy Strata (không đăng nhập được, không mật khẩu).
#            Chạy bằng user riêng để lỗ hổng trong Strata không chạm được tới
#            root hay thư mục cá nhân của bạn (xem mục 1 của hướng dẫn).
AI_ROOT = "/opt/ai"
SVC_USER = "aisvc"


# =============================================================================
# BƯỚC 2 – CÂU HỎI [c/K]
# =============================================================================
# Một số bước hỏi lại trước khi làm (chạy script cài Strata tải từ Internet,
# cài Docker...). Gõ c rồi Enter = đồng ý; chỉ Enter = KHÔNG.
#   False : hỏi từng câu (khuyến nghị – bạn thấy trước việc sắp làm).
#   True  : tự trả lời "có" cho mọi câu (chạy không cần người ngồi trước máy).
TU_DONG_DONG_Y = False


# =============================================================================
# BƯỚC 3 – CHUẨN BỊ UBUNTU (prepare_ubuntu.py, làm MỘT lần cho máy mới)
# =============================================================================
# CAI_DOCKER      : True = cài Docker + NVIDIA Container Toolkit. Chỉ cần cho bộ
#                   giám sát Grafana (tuỳ chọn). Máy đã có Docker (ví dụ vì cũng chạy
#                   embedding + Qdrant của chatbot) thì để False.
# BAT_UFW         : True = bật tường lửa UFW: chặn mọi cổng vào, chỉ mở SSH và
#                   443 cho UFW_LAN_CIDR. Cổng Strata mở riêng bằng lan_on.py.
#                   CẨN THẬN: nếu máy đang chạy dịch vụ khác cho mạng (Qdrant 6333,
#                   embedding 8001 của chatbot...) thì UFW sẽ chặn chúng – phải tự
#                   mở thêm từng cổng, ví dụ:
#                     sudo ufw allow from 172.16.34.0/24 to any port 6333 proto tcp
#                   (cho mọi máy có IP 172.16.34.x kết nối vào cổng 6333).
#                   Không chắc thì để False.
# UFW_LAN_CIDR    : dải mạng được mở 443 khi BAT_UFW = True. Cách viết "172.16.34.0/24" =
#                   mọi địa chỉ bắt đầu bằng 172.16.34. (ví dụ, thay bằng mạng của bạn).
# BAT_ECC         : True = bật ECC trên card (mất ~1,5 GB VRAM). Không khuyến nghị.
# GIOI_HAN_CONG_SUAT_W : giới hạn công suất GPU (W), ví dụ 210. 0 = không đặt.
CAI_DOCKER = False
BAT_UFW = False
UFW_LAN_CIDR = "172.16.34.0/24"
BAT_ECC = False
GIOI_HAN_CONG_SUAT_W = 0


# =============================================================================
# BƯỚC 4 – CÀI ĐẶT (install.py)
# =============================================================================
# CAI_EXPORTER : True = cài thêm exporter (số liệu cho Prometheus ở 127.0.0.1:9501,
#                cần mạng ra PyPI để cài prometheus_client, psutil vào /opt/ai/venv).
#                False = bỏ qua (Strata vẫn chạy bình thường, chỉ không có số liệu
#                cho Grafana).
CAI_EXPORTER = True


# =============================================================================
# BƯỚC 5 – DỪNG (stop.py)
# =============================================================================
# TAT_TU_CHAY_KHI_DUNG :
#   False : stop.py chỉ dừng (giải phóng VRAM); bật máy lần sau Strata tự chạy lại.
#   True  : stop.py dừng VÀ tắt tự chạy khi bật máy (bảo trì dài, nhường GPU cho
#           việc khác). start.py luôn bật lại tự chạy.
TAT_TU_CHAY_KHI_DUNG = False


# =============================================================================
# BƯỚC 6 – MỞ CHO MẠNG LAN (lan_on.py) – CẦN cho chatbot chạy ở máy khác
# =============================================================================
# Chatbot chạy trên máy khác (máy hỏi đáp, máy phát triển) gọi Strata qua mạng, nên
# Strata phải nghe ở địa chỉ LAN chứ không chỉ 127.0.0.1 (127.0.0.1 = chỉ chính máy đó gọi được).
# LAN_CIDR : dải mạng được phép gọi cổng Strata (chỉ có tác dụng khi UFW đang bật).
#   ""                : tự lấy mạng của card mạng chính, ví dụ 172.16.34.0/24 = mọi máy
#                       có IP 172.16.34.x.
#   "172.16.34.250/32": chỉ đúng một máy ("/32" = một địa chỉ), ở đây điền IP máy hỏi đáp
#                       – chặt chẽ nhất, mọi máy khác không gọi được.
# Đổi xong chạy lại: sudo python3 lan_on.py (quy tắc của dải cũ được xoá).
LAN_CIDR = ""


# =============================================================================
# BƯỚC 7 – BENCHMARK (bench.py)
# =============================================================================
# BENCH_SO_NGUOI        : các mức người dùng đồng thời cần đo, cách nhau dấu phẩy.
# BENCH_PROMPT_TOKENS   : độ dài prompt (token, ước lượng) cần đo.
# BENCH_MAX_TOKENS      : số token mỗi câu trả lời.
# BENCH_CHAY_THEM_STRATA: True = đo thêm bằng benchmark chuẩn của Strata
#                         ("strata bench run"), nên chạy ngay sau khi vừa restart.
# Kết quả lưu ở /opt/ai/logs/bench (JSON + CSV).
BENCH_SO_NGUOI = "1,2,4,8"
BENCH_PROMPT_TOKENS = "2000,8000"
BENCH_MAX_TOKENS = 256
BENCH_CHAY_THEM_STRATA = False
