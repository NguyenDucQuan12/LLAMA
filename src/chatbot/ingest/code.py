"""
ingest/code.py – Đọc tệp MÃ NGUỒN và văn bản thuần (.py, .cs, .sql, .js, .md, .json...) rồi chia đoạn.

Bật bằng CODE_ENABLED=true trong .env; loại tệp nào được đọc: CODE_EXTENSIONS. Đặt mã nguồn
trong Documents như tài liệu khác, ví dụ Documents\\Source Code\\<tên dự án>\\... (thư mục cấp 1
"Source Code" thành "phòng ban" -> lọc được bằng --dept "Source Code").

Vì sao không chia mã nguồn như văn bản thường?
    clean_text() của văn bản thường gộp khoảng trắng và bỏ thụt lề -> Python mất cấu trúc,
    model đọc sai khối lệnh. Cắt cứng mỗi N ký tự thì một hàm bị chẻ đôi giữa chừng.
    Ở đây:
      1. GIỮ NGUYÊN thụt lề (chỉ đổi tab -> 4 dấu cách, bỏ khoảng trắng cuối dòng).
      2. Chia đoạn tối đa CODE_MAX_CHARS ký tự, ưu tiên cắt NGAY TRƯỚC một định nghĩa
         (def/class/function/public .../CREATE PROCEDURE..., tiêu đề # với Markdown) – kéo
         theo cả decorator/attribute/chú thích đứng ngay trên nó; không có thì cắt ở dòng trống;
         đường cùng mới cắt ngang.
      3. Mỗi đoạn có dòng đầu ghi ngữ cảnh, ví dụ
             Mã nguồn Python – dòng 120-168 – trong: class DocumentWorker
             Định nghĩa: def convert, def close
         -> đoạn nằm giữa một lớp vẫn biết mình thuộc lớp nào khi tìm kiếm; trích dẫn ghi
         "dòng 120-168" để người hỏi mở đúng chỗ.

Che BÍ MẬT trước khi nạp (luôn bật):
    Mã nguồn hay chứa mật khẩu, khoá API, chuỗi kết nối. Mọi đoạn nạp vào đều có thể bị chatbot
    TRÍCH NGUYÊN VĂN cho bất kỳ ai hỏi -> phải che trước khi nạp:
      - password = "abc" / "ApiKey": "abc" / token: 'abc'          -> giá trị thành "***"
      - chuỗi kết nối ...;Password=abc;... / Pwd=abc                -> Password=***
      - tệp cấu hình (.ini/.yaml/.json/.config...): password: abc   -> password: ***
      - khối khoá riêng -----BEGIN ... PRIVATE KEY-----              -> [ĐÃ CHE KHOÁ RIÊNG]
    Đây là lưới an toàn, KHÔNG thay được việc tự kiểm tra: không đưa tệp .env, chứng chỉ, tệp
    chứa mật khẩu thật vào Documents (CODE_EXCLUDE_FILES đã loại sẵn .env*, *secret*, id_rsa*).
"""

from __future__ import annotations

import logging
import re

from chatbot.config import settings
from chatbot.ingest.normalize import detect_lang, nfc
from chatbot.ingest.scan import SourceFile
from chatbot.schema import Chunk

log = logging.getLogger(__name__)

# Tên ngôn ngữ ghi vào đầu đoạn (giúp tìm kiếm "hàm Python ...", "store procedure SQL ...")
LANG_NAMES = {
    ".py": "Python", ".cs": "C#", ".vb": "VB.NET", ".sql": "SQL", ".js": "JavaScript",
    ".jsx": "JavaScript (React)", ".ts": "TypeScript", ".tsx": "TypeScript (React)", ".vue": "Vue",
    ".java": "Java", ".kt": "Kotlin", ".go": "Go", ".rs": "Rust", ".c": "C", ".h": "C/C++ header",
    ".cpp": "C++", ".hpp": "C++ header", ".php": "PHP", ".rb": "Ruby", ".ps1": "PowerShell",
    ".bat": "Batch", ".cmd": "Batch", ".sh": "Shell", ".xaml": "XAML", ".xml": "XML",
    ".config": "cấu hình XML", ".json": "JSON", ".yaml": "YAML", ".yml": "YAML", ".toml": "TOML",
    ".ini": "INI", ".md": "Markdown", ".txt": "văn bản", ".html": "HTML", ".css": "CSS",
}
# Tệp cấu hình: che cả giá trị KHÔNG có ngoặc kép (password: abc). Không áp cho mã nguồn vì
# sẽ che nhầm "password = settings.sql_password" hay tham số "token: str".
CONFIG_EXTS = {".json", ".yaml", ".yml", ".toml", ".ini", ".config", ".xml", ".txt", ".properties"}

MIN_CUT_RATIO = 0.4    # chỉ cắt ở ranh giới nếu đoạn đã dài >= 40% CODE_MAX_CHARS (tránh đoạn vụn)
MAX_AVG_LINE = 400     # dòng trung bình dài hơn -> tệp đã nén (minified) / dữ liệu -> bỏ qua
MAX_DEFS_IN_HEADER = 6

# Dòng mở đầu một định nghĩa (không phân biệt ngôn ngữ, đủ tốt cho Python/C#/JS/TS/Java/Go/SQL...)
_DEF_RE = re.compile(
    r"""^\s*(?:
        (?:async\s+)?def\s+\w
      | class\s+\w
      | (?:export\s+)?(?:default\s+)?(?:async\s+)?function\b
      | (?:public|private|protected|internal|static|abstract|sealed|override|virtual|partial|export|final)\b
      | (?:interface|struct|enum|namespace|record|module|impl|trait|type)\s+\w
      | (?:fn|func|sub|function|procedure)\s+\w
      | (?:create|alter)\s+(?:or\s+(?:alter|replace)\s+)?(?:procedure|proc|function|view|table|trigger|index)\b
      | \#region\b
      | (?:const|let|var)\s+\w+\s*=\s*(?:async\s*)?(?:\(|function\b)
    )""",
    re.IGNORECASE | re.VERBOSE,
)
_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+\S")
# Dòng "dính" vào định nghĩa ngay dưới nó: decorator Python, attribute C# [..], chú thích
_ATTACHED_PREFIXES = ("@", "[", "//", "///", "#", "--", "/*", "*", "'''", '"""')

# --- Che bí mật ---
_SECRET_KEY = (r"[\w.\-]*(?:password|passwd|pwd|secret|api[_-]?key|apikey|access[_-]?key|"
               r"private[_-]?key|token)(?![a-z])[\w.\-]*")
# khoá [: kiểu dữ liệu] = "giá trị" – kể cả Python có chú thích kiểu: password: str = "abc"
_QUOTED_SECRET_RE = re.compile(
    rf"""(["']?{_SECRET_KEY}["']?(?:\s*:\s*[\w.\[\]|, ]+?)?\s*[:=]\s*)("[^"\n]+"|'[^'\n]+')""", re.IGNORECASE)
# chuỗi kết nối: "=" liền sau chữ (Password=abc;). KHÔNG che "password = settings.x" (có dấu cách)
_CONN_SECRET_RE = re.compile(r"((?<![A-Za-z])(?:password|pwd)=)([^;\"'\s,)]+)", re.IGNORECASE)
_PLAIN_SECRET_RE = re.compile(rf"^(\s*{_SECRET_KEY}\s*[:=]\s*)([^\s\"'#{{\[][^\n#]*)$", re.IGNORECASE | re.MULTILINE)
_PEM_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL)


def redact_secrets(text: str, config_like: bool = False) -> str:
    """Che mật khẩu / khoá / token trong mã nguồn (xem đầu tệp). config_like=True: tệp cấu hình."""
    text = _PEM_RE.sub("[ĐÃ CHE KHOÁ RIÊNG]", text)
    text = _QUOTED_SECRET_RE.sub(lambda m: f"{m.group(1)}{m.group(2)[0]}***{m.group(2)[0]}", text)
    if config_like:
        text = _PLAIN_SECRET_RE.sub(lambda m: f"{m.group(1)}***", text)
    # Sau cùng: chuỗi kết nối (không đụng giá trị đã thành *** ở trên)
    return _CONN_SECRET_RE.sub(lambda m: m.group(0) if m.group(2).startswith("***") else f"{m.group(1)}***", text)


def _decode(raw: bytes) -> str | None:
    """Bytes -> chữ. None nếu là tệp nhị phân. Thử UTF-8, UTF-16 (có BOM), rồi bảng mã tiếng Việt cũ."""
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16", errors="replace")
    if b"\x00" in raw[:8192]:
        return None
    for enc in ("utf-8-sig", "cp1258"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("latin-1")


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip(" "))


def _marks(lines: list[str], markdown: bool) -> list[int]:
    """
    Đánh dấu dòng mở đầu định nghĩa, tính MỘT lần cho cả tệp:
      mã nguồn : 1 = dòng định nghĩa (def/class/function/CREATE PROCEDURE...), 0 = dòng thường;
      Markdown : 1..6 = tiêu đề cấp mấy, 0 = dòng thường. Dòng "# ..." nằm TRONG khối ``` (chú
                 thích bash/Python trong ví dụ) không phải tiêu đề.
    """
    if not markdown:
        return [1 if _DEF_RE.match(ln) else 0 for ln in lines]
    marks, in_fence = [], False
    for ln in lines:
        if ln.lstrip().startswith(("```", "~~~")):
            in_fence = not in_fence
            marks.append(0)
            continue
        m = None if in_fence else _MD_HEADING_RE.match(ln)
        marks.append(len(m.group(1)) if m else 0)
    return marks


def _signature(line: str, markdown: bool) -> str:
    """Rút gọn dòng định nghĩa: "def convert(self, src)..." -> "def convert"; "## Cài đặt" giữ nguyên."""
    s = line.strip()
    if not markdown:
        s = re.split(r"[({:=]", s, maxsplit=1)[0].strip()
    return s[:80]


def _best_cut(lines: list[str], marks: list[int], start: int, end: int, sizes: list[int],
              max_chars: int, markdown: bool) -> int:
    """
    Chọn chỗ cắt trong (start, end] cho đoạn bắt đầu ở `start` (dòng `end` là dòng làm tràn).
    Ưu tiên: trước một định nghĩa (kèm decorator/chú thích phía trên) > sau dòng trống > cắt ngang.
    """
    min_len = MIN_CUT_RATIO * max_chars

    def length(j: int) -> int:             # số ký tự của lines[start:j]
        return sizes[j] - sizes[start]

    for j in range(end, start, -1):        # 1) trước định nghĩa
        if marks[j]:
            k = j
            while not markdown and k - 1 > start and lines[k - 1].strip().startswith(_ATTACHED_PREFIXES):
                k -= 1                    # kéo decorator / attribute / chú thích theo định nghĩa
            if length(k) >= min_len:
                return k
    for j in range(end, start, -1):        # 2) sau dòng trống (SQL: sau dòng GO)
        prev = lines[j - 1].strip()
        if (not prev or prev.upper() == "GO") and length(j) >= min_len:
            return j
    return end                             # 3) cắt ngang


def _split(lines: list[str], marks: list[int], max_chars: int, markdown: bool) -> list[tuple[int, int]]:
    """Chia danh sách dòng thành các khoảng [đầu, cuối) mỗi khoảng <= max_chars ký tự (trừ dòng quá dài)."""
    sizes = [0]
    for ln in lines:
        sizes.append(sizes[-1] + len(ln) + 1)
    spans, start, i = [], 0, 0
    while i < len(lines):
        if sizes[i + 1] - sizes[start] > max_chars and i > start:
            cut = _best_cut(lines, marks, start, i, sizes, max_chars, markdown)
            spans.append((start, cut))
            start = cut
            continue                       # xét lại dòng i với đoạn mới
        i += 1
    if start < len(lines):
        spans.append((start, len(lines)))
    return spans


def _context_path(lines: list[str], marks: list[int], first: int, markdown: bool) -> str:
    """Các định nghĩa BAO NGOÀI dòng `first` (lớp > hàm; Markdown: tiêu đề cấp trên)."""
    path: list[str] = []
    if markdown:
        level = marks[first] or 7          # đoạn bắt đầu giữa một mục -> mọi tiêu đề phía trên đều bao ngoài
        for j in range(first - 1, -1, -1):
            if marks[j] and marks[j] < level:
                path.insert(0, _signature(lines[j], True))
                level = marks[j]
                if level == 1:
                    break
    else:
        cur = _indent(lines[first])
        for j in range(first - 1, -1, -1):
            if cur == 0:
                break
            ln = lines[j]
            if marks[j] and _indent(ln) < cur:
                path.insert(0, _signature(ln, False))
                cur = _indent(ln)
    return " > ".join(path)


def convert_code(src: SourceFile, fhash: str) -> list[Chunk]:
    """Đọc một tệp mã nguồn / văn bản thuần -> danh sách Chunk (xem đầu tệp)."""
    ext = src.path.suffix.lower()
    raw = src.path.read_bytes()
    if len(raw) > settings.code_max_file_kb * 1024:
        log.warning("%s: %d KB > CODE_MAX_FILE_KB=%d -> bỏ qua", src.rel_path, len(raw) // 1024,
                    settings.code_max_file_kb)
        return []
    text = _decode(raw)
    if text is None:
        log.warning("%s: tệp nhị phân -> bỏ qua", src.rel_path)
        return []
    text = nfc(text).replace("\r\n", "\n").replace("\r", "\n")
    lines = [ln.expandtabs(4).rstrip() for ln in text.split("\n")]
    while lines and not lines[-1]:
        lines.pop()
    nonblank = [ln for ln in lines if ln]
    if not nonblank:
        return []
    if sum(map(len, nonblank)) / len(nonblank) > MAX_AVG_LINE:
        log.warning("%s: dòng quá dài (tệp nén/minified hoặc dữ liệu) -> bỏ qua", src.rel_path)
        return []
    max_chars = settings.code_max_chars
    # Dòng dài hơn cả một đoạn: cắt bớt (hiếm – thường là chuỗi dữ liệu dài)
    lines = [ln if len(ln) <= max_chars // 2 else ln[: max_chars // 2] + " …(cắt bớt)" for ln in lines]

    markdown = ext == ".md"
    config_like = ext in CONFIG_EXTS
    lang_name = LANG_NAMES.get(ext, ext.lstrip(".").upper())
    kind = "Văn bản" if ext in (".md", ".txt") else "Mã nguồn"

    chunks: list[Chunk] = []
    marks = _marks(lines, markdown)
    for start, end in _split(lines, marks, max_chars, markdown):
        while start < end and not lines[start]:      # bỏ dòng trống đầu/cuối đoạn
            start += 1
        while end > start and not lines[end - 1]:
            end -= 1
        if start >= end:
            continue
        body = redact_secrets("\n".join(lines[start:end]), config_like)
        path = _context_path(lines, marks, start, markdown)
        defs = [_signature(lines[i], markdown) for i in range(start, end) if marks[i]]
        head = f"{kind} {lang_name} – dòng {start + 1}-{end}" + (f" – trong: {path}" if path else "")
        if defs:
            more = f" (+{len(defs) - MAX_DEFS_IN_HEADER})" if len(defs) > MAX_DEFS_IN_HEADER else ""
            head += ("\nMục: " if markdown else "\nĐịnh nghĩa: ") + ", ".join(defs[:MAX_DEFS_IN_HEADER]) + more
        chunks.append(Chunk(
            doc_id=src.doc_id,
            chunk_index=len(chunks),
            text=f"{head}\n{body}",
            file_name=src.path.name,
            file_path=src.rel_path,
            file_type=ext.lstrip("."),
            department=src.department,
            folder=src.folder,
            lines=f"{start + 1}-{end}",
            section_path=path,
            lang=detect_lang(body),
            file_hash=fhash,
            file_mtime=src.mtime,
        ))
    log.info("%s: %d đoạn (%s)", src.rel_path, len(chunks), lang_name)
    return chunks
