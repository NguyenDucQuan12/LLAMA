r"""
tests/test_basics.py – Kiểm tra các phần KHÔNG cần server (chạy nhanh, chạy được mọi lúc).

Chạy:   .\.venv\Scripts\pytest -q
"""

from __future__ import annotations

import unicodedata

from openpyxl import Workbook

from chatbot.index.bm25 import doc_sparse, query_sparse, tokenize
from chatbot.ingest.excel import _fmt, _sheet_chunks
from chatbot.ingest.normalize import clean_text, detect_lang
from chatbot.query.answer import Answer, check_citations
from chatbot.query.retrieve import Hit
from chatbot.schema import Chunk


# ----------------------------------------------------------------------------- normalize
def test_nfc_makes_decomposed_vietnamese_equal():
    decomposed = unicodedata.normalize("NFD", "quy trình")
    assert decomposed != "quy trình"            # khác nhau về byte
    assert clean_text(decomposed) == "quy trình"  # sau chuẩn hoá thì bằng nhau


def test_detect_lang():
    assert detect_lang("Quy trình phát triển phần mềm và kiểm chứng") == "vi"
    assert detect_lang("残業時間の集計表です") == "ja"
    assert detect_lang("Potential Failure Mode and Effects Analysis") == "en"


# ----------------------------------------------------------------------------- bm25
def test_tokenize_vietnamese_pairs_and_codes():
    toks = tokenize("Biểu mẫu BM-IT-26 ngừng sử dụng")
    assert "biểu_mẫu" in toks          # cặp âm tiết -> bắt được từ ghép
    assert "bm-it-26" in toks          # mã giữ nguyên
    assert "26" in toks                # và từng phần của mã
    assert "sử_dụng" in toks


def test_tokenize_japanese_bigrams():
    assert tokenize("点検記録") == ["点検", "検記", "記録"]


def test_tokenize_decimal_numbers():
    toks = tokenize("áp suất 0.4-0.6MPa")
    assert {"0.4", "0.6", "mpa"} <= set(toks)       # số thập phân giữ nguyên, tách khỏi đơn vị


def test_sparse_vectors_shape():
    idx, vals = doc_sparse("quy trình quy trình phê duyệt")
    assert len(idx) == len(vals) and all(v > 0 for v in vals)
    qi, qv = query_sparse("quy trình")
    assert set(qi) <= set(idx) and all(v == 1.0 for v in qv)


# ----------------------------------------------------------------------------- excel
def test_fmt_values():
    assert _fmt(2.5) == "2.5"
    assert _fmt(3.0) == "3"
    assert _fmt(None) == ""
    assert _fmt("#REF!") == ""


def test_excel_table_rows_keep_header_names():
    grid = [
        ["OT PLAN THÁNG 12-2026", "", "", "", ""],
        ["No", "ID", "Name", "1", "Total"],
        ["6", "10739", "Nguyễn Đức Quân", "2.5", "22.5"],
        ["7", "10740", "Trần Văn B", "", "5"],
    ]
    chunks = _sheet_chunks("Dec", grid, rows_per_chunk=20)
    assert len(chunks) == 1
    text, rows = chunks[0]
    assert "OT PLAN THÁNG 12-2026" in text                  # phần mở đầu được giữ
    assert "Name: Nguyễn Đức Quân" in text                   # giá trị kèm tên cột
    assert "Total: 22.5" in text
    assert "1: " not in text.split("Dòng 4:")[1]             # ô trống bị bỏ
    assert rows == "3-4"


def test_excel_two_row_header_like_ot_plan():
    """Giống tệp OT Plan thật: dòng thứ trong tuần (lặp tên) + dòng số ngày."""
    grid = [
        ["", "", "Đăng ký OT - IT", "", "", "", ""],
        ["TT", "Code", "Name", "Tue", "Wed", "Tue", "Total"],
        ["", "", "", "1", "2", "8", ""],
        ["6", "10739", "Nguyễn Đức Quân", "2.5", "", "2.5", "22.5"],
    ]
    text, _ = _sheet_chunks("Kế hoạch OT", grid, rows_per_chunk=20)[0]
    assert "Tue 1: 2.5" in text and "Tue 8: 2.5" in text   # biết đúng ngày nào
    assert "Total: 22.5" in text
    assert "Dòng 3:" not in text                            # dòng số ngày không bị coi là dữ liệu


def test_excel_chunks_split_by_row_count():
    grid = [["Mã", "Tên", "Ghi chú"]] + [[str(i), f"Mục {i}", "x"] for i in range(45)]
    chunks = _sheet_chunks("S", grid, rows_per_chunk=20)
    assert len(chunks) == 3
    assert all("(Tiêu đề bảng ở dòng 1" in t for t, _ in chunks)  # tiêu đề lặp lại mỗi đoạn


def test_openpyxl_roundtrip(tmp_path):
    """Đọc tệp Excel thật (tạo tạm) qua openpyxl để chắc _read_grid chạy được."""
    from openpyxl import load_workbook

    from chatbot.ingest.excel import _read_grid

    wb = Workbook()
    ws = wb.active
    ws.append(["Tiêu đề gộp", None, None])
    ws.merge_cells("A1:C1")
    ws.append(["A", "B", "C"])
    ws.append([1, 2.5, "x"])
    p = tmp_path / "t.xlsx"
    wb.save(p)
    grid = _read_grid(load_workbook(p, data_only=True).active)
    assert grid[0] == ["Tiêu đề gộp"] * 3   # ô gộp được chép sang các ô bên cạnh
    assert grid[2] == ["1", "2.5", "x"]


# ----------------------------------------------------------------------------- citations
def _hit(name: str) -> Hit:
    c = Chunk(doc_id="d", chunk_index=0, text="t", file_name=name, file_path=name,
              file_type="pdf", department="", folder="")
    return Hit(chunk=c, fusion_score=0.1, rerank_score=0.9)


def test_citation_out_of_range_is_flagged():
    ans = Answer("q", "Áp suất 0.4–0.6 MPa [1][3].", [_hit("a.pdf"), _hit("b.pdf")])
    check_citations(ans)
    assert ans.cited == [1, 3]
    assert any("[3]" in w for w in ans.warnings)


def test_answer_without_citation_is_flagged():
    ans = Answer("q", "Áp suất 0.4 MPa.", [_hit("a.pdf")])
    check_citations(ans)
    assert ans.warnings


def test_chunk_point_id_is_stable():
    a = Chunk(doc_id="abc", chunk_index=3, text="x", file_name="f", file_path="f",
              file_type="pdf", department="", folder="")
    b = Chunk(doc_id="abc", chunk_index=3, text="khác", file_name="f", file_path="f",
              file_type="pdf", department="", folder="")
    assert a.point_id == b.point_id   # cùng tệp + cùng số thứ tự -> cùng mã (ghi đè, không trùng)
    assert a.location == ""
