"""
index/bm25.py – Biến văn bản thành "vector thưa" kiểu BM25 cho tìm kiếm theo TỪ KHOÁ.

Vì sao cần thêm BM25 khi đã có embedding?
    Embedding giỏi hiểu NGHĨA nhưng hay bỏ sót mã số, tên riêng chính xác như
    "BM-IT-26", "AVPE-0008", "0.4-0.6 MPa", "Nguyễn Đức Quân". BM25 khớp đúng
    từng từ nên bù được chỗ yếu đó. Kết hợp hai nhánh (hybrid) cho kết quả tốt nhất.

Vector thưa là gì?
    Một danh sách cặp (mã từ, trọng số). Mã từ = băm CRC32 của từ (không cần
    lưu từ điển). Qdrant tự tính phần IDF (từ hiếm thì quan trọng hơn) nhờ
    modifier=IDF khi tạo collection; ở đây ta chỉ tính phần tần suất (TF).

Tách từ (tokenize) – cách đơn giản, không cần cài thêm thư viện:
    - Tiếng Việt/Anh: tách theo âm tiết/từ, rồi thêm CẶP âm tiết liền nhau
      ("quy trình" -> "quy", "trình", "quy_trình") để bắt được từ ghép.
      (Kế hoạch có gợi ý underthesea/pyvi; cách ghép cặp này cho hiệu quả gần
      tương đương với BM25 mà không phụ thuộc thư viện ngoài.)
    - Tiếng Nhật/Hán tự: không có dấu cách, nên cắt thành từng cặp ký tự liền
      nhau ("点検記録" -> "点検", "検記", "記録"), cách phổ biến cho tìm kiếm CJK.
"""

from __future__ import annotations

import re
import unicodedata
import zlib
from collections import Counter

# Một "mẩu" là: chuỗi chữ/số Latin-Việt (kể cả dấu chấm/gạch giữa, như "0.4", "BM-IT-26")
# hoặc chuỗi ký tự CJK (Kana, Kanji).
_TOKEN_RE = re.compile(
    r"[぀-ヿ一-鿿]+"                 # chuỗi CJK
    r"|[^\W_぀-ヿ一-鿿]+(?:[.\-/][^\W_぀-ヿ一-鿿]+)*"  # từ/mã số
)
_CJK_RE = re.compile(r"^[぀-ヿ一-鿿]+$")
# Phần con của một mẩu ghép: số (có thể thập phân) hoặc chuỗi chữ
_SUBPART_RE = re.compile(r"\d+(?:\.\d+)?|[^\W\d_]+")
# CamelCase: có chữ thường đứng ngay trước chữ hoa ("tW" trong "DocumentWorker")
_CAMEL_HINT_RE = re.compile(r"[a-z][A-Z]")
_CAMEL_PART_RE = re.compile(r"[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+")

# Tham số BM25 chuẩn: k1 điều chỉnh độ "bão hoà" khi một từ lặp nhiều lần,
# b điều chỉnh mức phạt đoạn dài. AVG_LEN là độ dài đoạn trung bình ước tính.
K1, B, AVG_LEN = 1.2, 0.75, 300.0


def tokenize(text: str) -> list[str]:
    """Tách văn bản thành danh sách "từ" dùng cho BM25 (đã viết thường, chuẩn hoá NFKC)."""
    # NFKC: đổi chữ/số toàn độ rộng (ＡＢＣ１２３) về dạng thường (ABC123).
    # Viết thường TỪNG mẩu (không viết thường cả văn bản trước) để còn nhận ra chữ hoa giữa từ.
    text = unicodedata.normalize("NFKC", text)
    tokens: list[str] = []
    words: list[str] = []  # các từ Latin/Việt liên tiếp, để ghép cặp
    for raw in _TOKEN_RE.findall(text):
        piece = raw.lower()
        # Tên kiểu CamelCase trong mã nguồn ("DocumentWorker", "getUserById") -> thêm từng phần
        # ("document", "worker"...) để hỏi "worker" vẫn khớp. (snake_case đã tách sẵn vì "_" không
        # thuộc mẩu.) Văn bản thường hầu như không có chữ hoa giữa từ nên không bị ảnh hưởng.
        if _CAMEL_HINT_RE.search(raw):
            tokens.extend(p.lower() for p in _CAMEL_PART_RE.findall(raw))
        if _CJK_RE.match(piece):
            _flush_pairs(words, tokens)
            if len(piece) == 1:
                tokens.append(piece)
            else:
                tokens.extend(piece[i : i + 2] for i in range(len(piece) - 1))
        else:
            tokens.append(piece)
            words.append(piece)
            # Mẩu ghép (mã "bm-it-26", số + đơn vị "0.4-0.6mpa") -> thêm từng phần:
            # chuỗi số (giữ số thập phân "0.4") và chuỗi chữ ("bm", "mpa").
            parts = _SUBPART_RE.findall(piece)
            if len(parts) > 1:
                tokens.extend(parts)
    _flush_pairs(words, tokens)
    return tokens


def _flush_pairs(words: list[str], out: list[str]) -> None:
    """Thêm các cặp từ liền nhau ("quy_trình") vào `out` rồi xoá danh sách tạm."""
    out.extend(f"{a}_{b}" for a, b in zip(words, words[1:]))
    words.clear()


def _hash(token: str) -> int:
    """Băm từ thành số nguyên không âm 31 bit (Qdrant cần chỉ số >= 0)."""
    return zlib.crc32(token.encode("utf-8")) & 0x7FFFFFFF


def doc_sparse(text: str) -> tuple[list[int], list[float]]:
    """
    Vector thưa cho ĐOẠN TÀI LIỆU: trọng số = phần TF của công thức BM25.
    Trả về (indices, values) để đưa vào qdrant SparseVector.
    """
    tokens = tokenize(text)
    counts = Counter(_hash(t) for t in tokens)  # đếm số lần mỗi từ (theo mã băm) xuất hiện
    dl = max(len(tokens), 1)  # độ dài đoạn tính bằng số từ
    # TF kiểu BM25: c*(k1+1)/(c + k1*(1-b+b*dl/avg)) -> tăng chậm khi từ lặp nhiều,
    # đoạn dài hơn trung bình bị giảm trọng số
    norm = K1 * (1 - B + B * dl / AVG_LEN)
    idx = list(counts.keys())
    vals = [c * (K1 + 1) / (c + norm) for c in counts.values()]
    return idx, vals


def query_sparse(text: str) -> tuple[list[int], list[float]]:
    """Vector thưa cho CÂU HỎI: mỗi từ xuất hiện có trọng số 1 (IDF do Qdrant nhân thêm)."""
    idx = sorted({_hash(t) for t in tokenize(text)})
    return idx, [1.0] * len(idx)
