"""
ingest/normalize.py – Làm sạch văn bản và nhận diện ngôn ngữ.

Vì sao phải chuẩn hoá Unicode?
    Chữ "ộ" có thể được lưu thành 1 ký tự (dạng NFC) HOẶC 2 ký tự "o" + dấu
    (dạng NFD). Mắt người thấy giống nhau, nhưng máy coi là khác nhau, nên tìm
    "quy trình" có thể không khớp "quy trình". Ta đưa hết về NFC.

Nhận diện ngôn ngữ ở đây dùng quy tắc đơn giản (không cần thư viện):
    - có chữ Kana (ひらがな/カタカナ) hoặc nhiều Kanji  -> "ja"
    - có chữ cái tiếng Việt có dấu (ă, ơ, đ, ạ...)     -> "vi"
    - còn lại                                          -> "en"
Đủ dùng cho tài liệu của bạn (chủ yếu tiếng Việt, ít tiếng Nhật/Anh).
"""

from __future__ import annotations

import re
import unicodedata

# Các ký tự chỉ tiếng Việt mới có (bỏ qua những ký tự trùng tiếng Pháp như é, è, à).
_VI_CHARS = set("ăâđêôơưạảấầẩẫậắằẳẵặẹẻẽếềểễệỉịọỏốồổỗộớờởỡợụủứừửữựỳỵỷỹ")
_KANA = re.compile(r"[぀-ヿ]")            # Hiragana + Katakana
_KANJI = re.compile(r"[一-鿿]")           # Hán tự

# Nhiều khoảng trắng / dòng trống liên tiếp -> rút gọn
_MULTI_SPACE = re.compile(r"[ \t 　]+")
_MULTI_NEWLINE = re.compile(r"\n{3,}")


def nfc(text: str) -> str:
    """Chuẩn hoá về NFC – dùng cho văn bản lưu trữ và hiển thị."""
    return unicodedata.normalize("NFC", text)


def clean_text(text: str) -> str:
    """NFC + gộp khoảng trắng thừa + bỏ dòng trống liên tiếp."""
    text = nfc(text).replace("\r\n", "\n").replace("\r", "\n")
    text = _MULTI_SPACE.sub(" ", text)
    text = "\n".join(line.strip() for line in text.split("\n"))
    return _MULTI_NEWLINE.sub("\n\n", text).strip()


def detect_lang(text: str) -> str:
    """Đoán ngôn ngữ chính của một đoạn: "ja", "vi" hoặc "en"."""
    sample = text[:3000].lower()
    if _KANA.search(sample):
        return "ja"
    kanji = len(_KANJI.findall(sample))
    vi = sum(1 for ch in sample if ch in _VI_CHARS)
    # Kanji nhiều hơn chữ Việt có dấu -> coi là tiếng Nhật (văn bản toàn Hán tự)
    if kanji > 10 and kanji > vi:
        return "ja"
    if vi >= 2:
        return "vi"
    return "en"
