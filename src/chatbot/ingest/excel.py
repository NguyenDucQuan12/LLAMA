"""
ingest/excel.py – Đọc Excel (.xlsx, .xlsm) bằng openpyxl và chia thành đoạn.

Excel khác Word/PDF: nội dung là BẢNG. Nếu cắt bảng như văn bản thường, đoạn
sau sẽ mất dòng tiêu đề và model không biết "2.5" là cột nào. Vì vậy:

    1. Mỗi sheet xử lý riêng (bỏ sheet ẩn).
    2. Tìm DÒNG TIÊU ĐỀ của bảng: dòng có nhiều ô chữ nhất ở phần đầu sheet.
       Các dòng phía trên tiêu đề (tên bảng, tháng, phòng ban...) là "phần mở
       đầu", được lặp lại ở đầu MỖI đoạn để giữ ngữ cảnh.
    3. Mỗi dòng dữ liệu được viết thành dạng "Tên cột: giá trị" và BỎ ô trống:
           Dòng 6: No: 6 | ID: 10739 | Name: Nguyễn Đức Quân | 1: 2.5 | ... | Total: 22.5
       -> model đọc đúng cột, và BM25 tìm được theo tên người / mã số.
    4. Gom EXCEL_ROWS_PER_CHUNK dòng (mặc định 20) thành một đoạn, không vượt
       quá khoảng EXCEL_MAX_CHARS ký tự (.env).
    5. Sheet không có dạng bảng (biểu mẫu trình bày tự do) -> ghi từng dòng các
       ô có nội dung, nối bằng " | ".

Giá trị ô công thức: đọc với data_only=True để lấy KẾT QUẢ đã tính lần cuối
Excel lưu tệp (không phải công thức "=SUM(...)").

Ô gộp (merge): giá trị chỉ nằm ở ô trên-trái; ta chép giá trị đó sang các ô
khác trong vùng gộp ở phần tiêu đề, để mỗi cột đều có tên.

Chữ trong HÌNH VẼ (textbox, callout, khung ghi chú, nhãn trong sơ đồ):
    openpyxl bỏ qua toàn bộ hình vẽ (cảnh báo "Shapes and drawings will be lost").
    Các tài liệu tiêu chuẩn thường ghi tên hoá chất, ghi chú "Chú ý: ...", chữ ký
    duyệt... trong textbox, nên _shape_texts() tự đọc thẳng các tệp XML hình vẽ
    (xl/drawings/drawingN.xml) bên trong tệp .xlsx. Chữ trong hình của mỗi sheet
    thành các đoạn riêng "Chữ trong hình vẽ", kèm số dòng mà hình nằm cạnh.
"""

from __future__ import annotations

import datetime as dt
import logging
import posixpath
import re
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

from chatbot.config import settings
from chatbot.ingest.normalize import clean_text, detect_lang
from chatbot.ingest.scan import SourceFile
from chatbot.schema import Chunk

log = logging.getLogger(__name__)

MAX_ROWS = 5000        # sheet dài hơn -> chỉ đọc 5000 dòng đầu (tránh sheet rác hàng triệu dòng)
MAX_COLS = 150         # tương tự cho số cột
# Độ dài tối đa một đoạn: EXCEL_MAX_CHARS trong .env (mặc định 2500 ký tự)
MAX_PREFIX = 800       # phần lặp lại ở đầu mỗi đoạn (tên sheet, dòng mở đầu, tiêu đề cột) tối đa bấy nhiêu ký tự
HEADER_SCAN_ROWS = 30  # tìm dòng tiêu đề trong 30 dòng có dữ liệu đầu tiên


def _cut(s: str, n: int) -> str:
    """Cắt chuỗi còn tối đa n ký tự, thêm "…" nếu bị cắt."""
    return s if len(s) <= n else s[: n - 1] + "…"


def _fmt(v) -> str:
    """Đổi giá trị ô thành chuỗi gọn: ngày -> YYYY-MM-DD, 3.0 -> 3, bỏ khoảng trắng thừa."""
    if v is None:
        return ""
    if isinstance(v, dt.datetime):
        return v.strftime("%Y-%m-%d") if v.time() == dt.time(0) else v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, (dt.date, dt.time)):
        return v.isoformat()
    if isinstance(v, float):
        if v.is_integer():
            return str(int(v))
        return f"{v:.4g}" if abs(v) < 1e6 else str(v)
    s = str(v).strip()
    # Lỗi công thức Excel (#REF!, #DIV/0!...) -> bỏ
    return "" if s.startswith("#") and s.endswith(("!", "?", "A")) else s.replace("\n", " ")


def _read_grid(ws) -> list[list[str]]:
    """Đọc sheet thành bảng chuỗi 2 chiều, chép giá trị ô gộp ở phần đầu sheet (khoảng 40 dòng đầu)."""
    max_r = min(ws.max_row or 0, MAX_ROWS)
    max_c = min(ws.max_column or 0, MAX_COLS)
    grid = [[_fmt(v) for v in row] for row in
            ws.iter_rows(min_row=1, max_row=max_r, max_col=max_c, values_only=True)]
    # Chép giá trị ô gộp (chỉ vùng nằm trong phần đầu sheet, nơi thường là tiêu đề).
    # openpyxl chỉ giữ giá trị ở ô trên-trái của vùng gộp, các ô còn lại rỗng ->
    # không chép thì cột nằm trong vùng gộp sẽ không có tên. Ô đã có giá trị thì giữ nguyên.
    # Chỉ xử lý vùng gộp bắt đầu trong HEADER_SCAN_ROWS + 10 dòng đầu: ở thân bảng,
    # ô gộp thường là ghi chú, chép ra các dòng dữ liệu sẽ gây nhiễu.
    for rng in ws.merged_cells.ranges:
        r1, c1, r2, c2 = rng.min_row, rng.min_col, rng.max_row, rng.max_col
        if r1 > HEADER_SCAN_ROWS + 10 or r1 > max_r or c1 > max_c:
            continue
        val = grid[r1 - 1][c1 - 1]
        for r in range(r1, min(r2, max_r) + 1):
            for c in range(c1, min(c2, max_c) + 1):
                if not grid[r - 1][c - 1]:
                    grid[r - 1][c - 1] = val
    return grid


def _is_texty(s: str) -> bool:
    """Ô "chữ" (có ít nhất một chữ cái), dùng để nhận ra dòng tiêu đề."""
    return any(ch.isalpha() for ch in s)


def _find_header(rows: list[tuple[int, list[str]]]) -> int | None:
    """
    Chọn dòng tiêu đề trong các dòng đầu: nhiều ô chữ nhất (>= 3 ô) và phần lớn
    ô có nội dung là chữ. Trả về vị trí trong danh sách `rows`, None nếu không thấy.
    """
    best, best_score = None, 0
    for i, (_, cells) in enumerate(rows[:HEADER_SCAN_ROWS]):
        filled = [c for c in cells if c]
        texty = sum(_is_texty(c) for c in filled)
        if texty >= 3 and texty >= 0.5 * len(filled) and texty > best_score:
            best, best_score = i, texty
    return best


def _sheet_chunks(sheet_name: str, grid: list[list[str]], rows_per_chunk: int) -> list[tuple[str, str]]:
    """
    Chia một sheet thành các đoạn. Trả về [(văn bản đoạn, "dòng a-b")].
    """
    # Giữ lại các dòng có dữ liệu, nhớ số dòng Excel thật (bắt đầu từ 1)
    # (dòng trống bị bỏ nhưng số dòng giữ nguyên để trích dẫn "dòng a-b" khớp với Excel)
    rows = [(r + 1, cells) for r, cells in enumerate(grid) if any(cells)]
    if not rows:
        return []

    # h = vị trí dòng tiêu đề trong `rows` (không phải số dòng Excel)
    h = _find_header(rows)
    if h is None:
        # --- Sheet dạng biểu mẫu tự do: ghi từng dòng ---
        lines = [(rno, f"Dòng {rno}: " + " | ".join(c for c in cells if c)) for rno, cells in rows]
        prefix = f"Sheet: {sheet_name}"
        return _pack(prefix, lines, rows_per_chunk * 2)

    # --- Sheet dạng bảng ---
    header_row, header = rows[h]
    names = list(header)
    data_start = h + 1

    # Tiêu đề HAI dòng: nếu tên cột bị TRÙNG (ví dụ OT Plan: "Tue", "Wed" lặp
    # lại mỗi tuần) và dòng ngay dưới có giá trị ở phần lớn các cột trùng đó
    # (số ngày 1, 2, 3...), thì gộp hai dòng: "Tue" + "1" -> "Tue 1".
    counts = {n: names.count(n) for n in names if n}
    dup_cols = [c for c, n in enumerate(names) if n and counts[n] > 1]
    if dup_cols and data_start < len(rows):
        sub = rows[data_start][1]
        if sum(1 for c in dup_cols if sub[c]) >= 0.5 * len(dup_cols):
            names = [f"{n} {s}".strip() for n, s in zip(names, sub)]
            data_start += 1

    # Cột không có tên -> đặt theo chữ cái Excel (A, B, C...)
    names = [n or get_column_letter(c + 1) for c, n in enumerate(names)]
    preamble = [" | ".join(c for c in cells if c) for _, cells in rows[:h]]
    prefix = f"Sheet: {sheet_name}"
    if preamble:
        # Biểu mẫu có thể có hàng chục dòng mở đầu -> chỉ lặp lại phần đầu
        prefix += "\n" + _cut("\n".join(preamble), MAX_PREFIX // 2)
    prefix += f"\n(Tiêu đề bảng ở dòng {header_row}: " + _cut(" | ".join(n for n in names if n), MAX_PREFIX // 2) + ")"

    # Mỗi dòng dữ liệu -> "Dòng N: Tên cột: giá trị | ..." (ô trống bị bỏ)
    lines = []
    for rno, cells in rows[data_start:]:
        pairs = [f"{names[c]}: {v}" for c, v in enumerate(cells) if v]
        lines.append((rno, f"Dòng {rno}: " + " | ".join(pairs)))
    return _pack(prefix, lines, rows_per_chunk)


def _pack(prefix: str, lines: list[tuple[int, str]], max_lines: int) -> list[tuple[str, str]]:
    """Gom các dòng thành đoạn: tối đa `max_lines` dòng và khoảng EXCEL_MAX_CHARS ký tự."""
    out, buf = [], []
    prefix = _cut(prefix, MAX_PREFIX)
    size = len(prefix)

    def flush():
        """Đóng gói các dòng đang chờ trong `buf` thành một đoạn (tiền tố + các dòng)."""
        if buf:
            out.append((prefix + "\n" + "\n".join(t for _, t in buf), f"{buf[0][0]}-{buf[-1][0]}"))

    for rno, text in lines:
        text = _cut(text, settings.excel_max_chars - len(prefix))  # một dòng quá dài thì cắt bớt
        # Đủ số dòng hoặc thêm dòng này sẽ vượt giới hạn ký tự -> chốt đoạn, mở đoạn mới
        # (đoạn mới luôn bắt đầu lại bằng tiền tố để giữ ngữ cảnh tiêu đề cột)
        if buf and (len(buf) >= max_lines or size + len(text) > settings.excel_max_chars):
            flush()
            buf, size = [], len(prefix)
        buf.append((rno, text))
        size += len(text) + 1
    flush()
    if not out:  # sheet chỉ có tiêu đề, không có dòng dữ liệu
        out.append((prefix, ""))
    return out


# --------------------------------------------------------------------------- #
# Chữ trong hình vẽ (textbox, callout...) – openpyxl không đọc được
# --------------------------------------------------------------------------- #
# Không gian tên XML của tệp Office Open XML
_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_XDR = "http://schemas.openxmlformats.org/drawingml/2006/spreadsheetDrawing"
_NS_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_MAX_DRAWING_BYTES = 20_000_000  # tệp hình vẽ lớn bất thường (> 20 MB) -> bỏ qua


def _rels(z: zipfile.ZipFile, part: str) -> dict[str, tuple[str, str]]:
    """
    Đọc tệp quan hệ (.rels) của một phần trong gói Excel.
    Trả về {Id: (Type, đường dẫn đích đầy đủ trong zip)}.
    Ví dụ phần "xl/worksheets/sheet1.xml" có quan hệ ở "xl/worksheets/_rels/sheet1.xml.rels".
    """
    folder, name = posixpath.split(part)
    rel_path = posixpath.join(folder, "_rels", name + ".rels")
    if rel_path not in z.namelist():
        return {}
    out = {}
    for r in ET.fromstring(z.read(rel_path)).iter(f"{{{_NS_PKG_REL}}}Relationship"):
        target = r.get("Target", "")
        # Đích tương đối ("../drawings/drawing1.xml") -> đường dẫn đầy đủ trong zip
        full = target.lstrip("/") if target.startswith("/") else posixpath.normpath(posixpath.join(folder, target))
        out[r.get("Id", "")] = (r.get("Type", ""), full)
    return out


def _anchor_texts(anchor: ET.Element) -> list[str]:
    """
    Lấy chữ của từng hình trong một "neo" (anchor = một hình hoặc một nhóm hình).
    Mỗi hình (xdr:sp, kể cả hình nằm trong nhóm) -> một chuỗi; các đoạn văn trong
    hình nối bằng dấu cách.
    """
    texts = []
    for sp in anchor.iter(f"{{{_NS_XDR}}}sp"):
        paras = []
        for p in sp.iter(f"{{{_NS_A}}}p"):
            line = "".join(t.text or "" for t in p.iter(f"{{{_NS_A}}}t")).strip()
            if line:
                paras.append(line)
        text = re.sub(r"\s+", " ", " ".join(paras)).strip()
        if text:
            texts.append(text)
    return texts


def _shape_texts(path: Path) -> dict[str, list[tuple[int, str]]]:
    """
    Đọc chữ trong hình vẽ của mọi sheet.
    Trả về {tên sheet: [(số dòng Excel nơi hình bắt đầu, chữ), ...]} sắp theo vị trí.

    Cách tìm (theo chuẩn .xlsx, tệp .xlsx thực chất là tệp zip):
        xl/workbook.xml           -> tên sheet + mã quan hệ (r:id)
        xl/_rels/workbook.xml.rels -> r:id -> xl/worksheets/sheetN.xml
        xl/worksheets/_rels/sheetN.xml.rels -> tệp hình vẽ xl/drawings/drawingK.xml
        drawingK.xml: mỗi hình nằm trong một anchor, có <xdr:from><xdr:row> (bắt đầu từ 0)
    """
    out: dict[str, list[tuple[int, str]]] = {}
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "xl/workbook.xml" not in names:
            return out
        wb_rels = _rels(z, "xl/workbook.xml")
        sheets = ET.fromstring(z.read("xl/workbook.xml")).iter(f"{{{_NS_MAIN}}}sheet")
        for sh in sheets:
            sheet_name = sh.get("name", "")
            sheet_part = wb_rels.get(sh.get(f"{{{_NS_REL}}}id", ""), ("", ""))[1]
            if sheet_part not in names:
                continue
            items: list[tuple[int, int, str]] = []
            for rtype, target in _rels(z, sheet_part).values():
                if not rtype.endswith("/drawing") or target not in names:
                    continue
                if z.getinfo(target).file_size > _MAX_DRAWING_BYTES:
                    log.warning("%s: bỏ qua hình vẽ quá lớn %s", path.name, target)
                    continue
                root = ET.fromstring(z.read(target))
                for anchor in root:  # twoCellAnchor / oneCellAnchor / absoluteAnchor
                    frm = anchor.find(f"{{{_NS_XDR}}}from")
                    row = col = 0
                    if frm is not None:
                        row = int(frm.findtext(f"{{{_NS_XDR}}}row", "0") or 0)
                        col = int(frm.findtext(f"{{{_NS_XDR}}}col", "0") or 0)
                    for text in _anchor_texts(anchor):
                        items.append((row + 1, col, text))
            if items:
                items.sort(key=lambda x: (x[0], x[1]))  # trên xuống dưới, trái sang phải
                out[sheet_name] = [(r, t) for r, _, t in items]
    return out


def _shape_chunks(sheet_name: str, grid: list[list[str]], shapes: list[tuple[int, str]],
                  rows_per_chunk: int) -> list[tuple[str, str]]:
    """
    Chia chữ trong hình của một sheet thành đoạn. Đầu mỗi đoạn lặp lại tên sheet
    và 2 dòng có nội dung đầu tiên của sheet (thường là tên tài liệu) để giữ ngữ cảnh.
    """
    head = []
    for cells in grid:
        # Bỏ ô trống và ô lặp liền nhau (do _read_grid chép giá trị ô gộp sang các ô bên cạnh)
        vals = [c for i, c in enumerate(cells) if c and (i == 0 or c != cells[i - 1])]
        if vals:
            head.append(" | ".join(vals))
        if len(head) == 2:
            break
    prefix = f"Sheet: {sheet_name}"
    if head:
        prefix += "\n" + _cut("\n".join(head), MAX_PREFIX // 2)
    prefix += "\n(Chữ trong hình vẽ, textbox, ghi chú trên sheet; kèm dòng Excel nơi hình nằm)"
    lines = [(row, f"Gần dòng {row}: {text}") for row, text in shapes]
    return _pack(prefix, lines, rows_per_chunk * 2)


def convert_excel(src: SourceFile, fhash: str) -> list[Chunk]:
    """Chuyển một tệp Excel thành danh sách Chunk (chữ trong ô + chữ trong hình vẽ)."""
    try:
        shapes = _shape_texts(src.path)
    except (zipfile.BadZipFile, ET.ParseError, KeyError, ValueError, OSError) as exc:
        # Không đọc được hình vẽ -> vẫn nạp phần chữ trong ô như bình thường
        log.warning("%s: không đọc được chữ trong hình vẽ (%s)", src.rel_path, type(exc).__name__)
        shapes = {}
    wb = load_workbook(src.path, data_only=True)  # data_only: lấy kết quả công thức
    chunks: list[Chunk] = []
    md_parts = []  # bản xem trước để lưu ra data/converted/
    n_shape_chunks = 0
    try:
        for ws in wb.worksheets:
            if ws.sheet_state != "visible":
                continue  # bỏ sheet ẩn (thường là bảng tra cứu, dữ liệu phụ)
            grid = _read_grid(ws)
            parts = _sheet_chunks(ws.title, grid, settings.excel_rows_per_chunk)
            if shapes.get(ws.title):
                extra = _shape_chunks(ws.title, grid, shapes[ws.title], settings.excel_rows_per_chunk)
                n_shape_chunks += len(extra)
                parts += extra
            for text, rows in parts:
                text = clean_text(text)
                md_parts.append(text)
                chunks.append(
                    Chunk(
                        doc_id=src.doc_id,
                        chunk_index=len(chunks),
                        text=text,
                        file_name=src.path.name,
                        file_path=src.rel_path,
                        file_type=src.path.suffix.lower().lstrip("."),
                        department=src.department,
                        folder=src.folder,
                        sheet=ws.title,
                        rows=rows,
                        section_path=ws.title,
                        lang=detect_lang(text),
                        file_hash=fhash,
                        file_mtime=src.mtime,
                    )
                )
    finally:
        wb.close()

    md_path = settings.converted_path / (src.rel_path + ".md")
    md_path.parent.mkdir(parents=True, exist_ok=True)
    md_path.write_text("\n\n---\n\n".join(md_parts), encoding="utf-8")
    log.info("%s: %d đoạn%s", src.rel_path, len(chunks),
             f" (gồm {n_shape_chunks} đoạn chữ trong hình vẽ)" if n_shape_chunks else "")
    return chunks
