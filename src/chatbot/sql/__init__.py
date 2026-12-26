"""
sql/ – Cho chatbot tự tra dữ liệu trong SQL Server.

    guard.py : kiểm tra câu SQL do model viết – CHỈ cho phép đúng một câu SELECT.
    db.py    : kết nối (quyền chỉ-đọc), đọc cấu trúc bảng để mô tả cho model,
               chạy truy vấn có giới hạn số dòng và thời gian.
"""
