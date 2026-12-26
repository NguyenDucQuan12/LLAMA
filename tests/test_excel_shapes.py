"""
Kiểm tra đọc CHỮ TRONG HÌNH VẼ của Excel (ingest/excel.py: _shape_texts, _shape_chunks).

openpyxl không ghi được textbox, nên test tạo tệp .xlsx bằng openpyxl rồi chèn
thêm tệp hình vẽ (xl/drawings/drawing1.xml) và các tệp quan hệ vào trong zip,
giống cấu trúc Excel thật lưu ra.
"""

from __future__ import annotations

import zipfile
from pathlib import Path

from openpyxl import Workbook

from chatbot.ingest.excel import _shape_chunks, _shape_texts

_DRAWING = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<xdr:wsDr xmlns:xdr="http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
          xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">
  <xdr:twoCellAnchor>
    <xdr:from><xdr:col>4</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>10</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>
    <xdr:to><xdr:col>8</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>14</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>
    <xdr:sp><xdr:txBody>
      <a:p><a:r><a:t>Chú ý: áp suất </a:t></a:r><a:r><a:t>là giá trị tham khảo.</a:t></a:r></a:p>
      <a:p><a:r><a:t>Thay đổi phải ghi vào báo cáo.</a:t></a:r></a:p>
    </xdr:txBody></xdr:sp>
  </xdr:twoCellAnchor>
  <xdr:twoCellAnchor>
    <xdr:from><xdr:col>1</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>2</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from>
    <xdr:to><xdr:col>3</xdr:col><xdr:colOff>0</xdr:colOff><xdr:row>3</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:to>
    <xdr:grpSp>
      <xdr:sp><xdr:txBody><a:p><a:r><a:t>Aqua-Black 162</a:t></a:r></a:p></xdr:txBody></xdr:sp>
      <xdr:sp><xdr:txBody><a:p><a:r><a:t>Pure water</a:t></a:r></a:p></xdr:txBody></xdr:sp>
      <xdr:sp><xdr:txBody><a:p></a:p></xdr:txBody></xdr:sp>
    </xdr:grpSp>
  </xdr:twoCellAnchor>
</xdr:wsDr>
"""

_SHEET_RELS = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">
  <Relationship Id="rIdDr1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/drawing"
                Target="../drawings/drawing1.xml"/>
</Relationships>
"""


def _make_xlsx(path: Path) -> None:
    """Tạo tệp có 2 sheet; sheet "Hướng dẫn" có hình vẽ chứa chữ."""
    wb = Workbook()
    ws = wb.active
    ws.title = "Hướng dẫn"
    ws["A1"] = "Quy trình bọc PTFE"
    ws["B1"] = "Quy trình bọc PTFE"   # ô lặp (giống ô gộp đã chép) -> phải bị gộp ở tiền tố
    ws["A2"] = "AVPE-8627"
    wb.create_sheet("Khác")["A1"] = "không có hình"
    wb.save(path)
    # Thêm hình vẽ vào sheet1 (openpyxl lưu sheet đầu là xl/worksheets/sheet1.xml)
    with zipfile.ZipFile(path, "a") as z:
        z.writestr("xl/drawings/drawing1.xml", _DRAWING)
        z.writestr("xl/worksheets/_rels/sheet1.xml.rels", _SHEET_RELS)


def test_shape_texts_reads_textboxes_and_groups(tmp_path):
    p = tmp_path / "mau.xlsx"
    _make_xlsx(p)
    shapes = _shape_texts(p)
    # Chỉ sheet có hình mới xuất hiện; sắp theo dòng (dòng 3 trước dòng 11)
    assert list(shapes) == ["Hướng dẫn"]
    assert shapes["Hướng dẫn"] == [
        (3, "Aqua-Black 162"),
        (3, "Pure water"),
        (11, "Chú ý: áp suất là giá trị tham khảo. Thay đổi phải ghi vào báo cáo."),
    ]


def test_shape_chunks_has_context_prefix(tmp_path):
    grid = [["Quy trình bọc PTFE", "Quy trình bọc PTFE", ""], ["AVPE-8627", "", ""], ["x", "", ""]]
    out = _shape_chunks("Hướng dẫn", grid, [(11, "Chú ý: giá trị tham khảo")], rows_per_chunk=20)
    assert len(out) == 1
    text, rows = out[0]
    assert text.startswith("Sheet: Hướng dẫn\nQuy trình bọc PTFE\nAVPE-8627\n")
    assert "Gần dòng 11: Chú ý: giá trị tham khảo" in text
    assert rows == "11-11"


def test_shape_texts_without_drawings(tmp_path):
    p = tmp_path / "trong.xlsx"
    wb = Workbook()
    wb.active["A1"] = "chỉ có ô"
    wb.save(p)
    assert _shape_texts(p) == {}
