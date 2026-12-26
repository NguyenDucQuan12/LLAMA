"""
health.py – BƯỚC 4: kiểm tra nhanh Strata.

    sudo python3 health.py

Dòng in ra                  Ý nghĩa
  GET /health    OK         Strata đang phục vụ
  GET /v1/models OK <tên>   API key đúng, mô hình đã nạp. <tên> = LLM_MODEL của chatbot
  GET /metrics   OK (...)   có số liệu cho giám sát (không ảnh hưởng chat)
  strata.service active     systemd đang quản lý
  VRAM ...                  bộ nhớ GPU, nhiệt độ, công suất
  (cuối) launch --status    trạng thái chi tiết do Strata in
Mã thoát 0 = tốt, 1 = có lỗi.
"""
import sys

from common import health_report, need_conf, need_root

need_root()
need_conf()
sys.exit(health_report())
