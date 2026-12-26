"""Gói nạp tài liệu: duyệt thư mục, đọc PDF/DOCX/Excel, chia đoạn, ghi vào Qdrant."""

from __future__ import annotations

import warnings

# Các cảnh báo VÔ HẠI mà thư viện in ra khi nạp tài liệu (chỉ làm rối màn hình/log).
# Mỗi dòng: (đoạn đầu thông báo – biểu thức chính quy, lý do bỏ qua)
_KNOWN_WARNINGS = [
    # openpyxl: không đọc ảnh WMF/EMF và hình vẽ trong Excel. Chatbot chỉ cần CHỮ:
    # chữ trong ô do openpyxl đọc, chữ trong hình/textbox do excel.py tự đọc từ XML.
    (r"wmf image format is not supported", "openpyxl bỏ ảnh WMF – chatbot không dùng ảnh"),
    (r"DrawingML support is incomplete", "openpyxl bỏ hình vẽ – excel.py tự đọc chữ trong hình"),
    # torch chạy bản CPU: DataLoader của EasyOCR xin pin_memory (chỉ có ý nghĩa với GPU)
    (r"'pin_memory' argument is set as true but no accelerator is found", "OCR chạy CPU, bình thường"),
    # EasyOCR dùng hàm lượng tử hoá cũ của torch – sẽ bị bỏ ở torch đời sau, hiện vẫn chạy đúng
    (r"torch\.quantize_per_tensor", "hàm cũ của torch trong EasyOCR, vẫn chạy đúng"),
    # Windows không cho tạo symlink nếu chưa bật Developer Mode: bộ nhớ đệm model
    # HuggingFace vẫn chạy, chỉ tốn thêm chút ổ đĩa (model bố cục của Docling ~ vài trăm MB)
    (r"`huggingface_hub` cache-system uses symlinks", "cache model vẫn chạy, chỉ tốn thêm ổ đĩa"),
]

_quieted = False


def quiet_library_warnings() -> None:
    """
    Tắt các cảnh báo vô hại ở danh sách trên (gọi một lần trước khi đọc tệp).
    Chỉ tắt đúng các thông báo đã biết; cảnh báo lạ khác vẫn hiện bình thường.
    """
    global _quieted
    if _quieted:
        return
    for pattern, _reason in _KNOWN_WARNINGS:
        warnings.filterwarnings("ignore", message=pattern, category=UserWarning)
    _quieted = True
