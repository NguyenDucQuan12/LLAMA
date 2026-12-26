"""
dev/chunks.py – Xem một tài liệu đã được CHIA ĐOẠN (chunk) như thế nào.

Dùng qua dòng lệnh:
    chatbot chunks "AVPE-0008"                    đoạn đã lưu của tệp khớp tên
    chatbot chunks "AVPE-0008" --full             in toàn văn từng đoạn
    chatbot chunks "AVPE-0008" --preview          chia LẠI ngay bằng cấu hình hiện tại (không ghi vào Qdrant)
    chatbot chunks "AVPE-0008" --preview --max-tokens 300     thử cỡ đoạn khác mà không sửa .env
    chatbot chunks "OT Plan" --preview --rows 10              thử số dòng Excel mỗi đoạn khác
    chatbot chunks "AIX"                          nhiều tệp khớp -> bảng thống kê từng tệp
    chatbot chunks --export                       xuất đoạn của mọi tệp từ Qdrant ra data/chunks/
hoặc tab "Dev › Chia đoạn" trên giao diện (DEV_MODE=true).

Mỗi đoạn được đo:
    tokens : số token theo tokenizer của model embedding (CHUNK_TOKENIZER) –
             đúng con số model "nhìn thấy". Vượt CHUNK_MAX_TOKENS nhiều -> đoạn
             quá dài, ý bị pha loãng; quá ngắn (< 40 token) -> thiếu ngữ cảnh.
    nhiễu  : tỉ lệ "từ" trông như rác OCR (toàn ký hiệu, chữ cái lẻ...). Cao
             (> 30%) -> OCR đọc kém, nên thử bộ OCR khác hoặc scan lại tệp.
Báo cáo đầy đủ (Markdown) lưu ở data/debug/chunks_<tên tệp>.md để mở bằng
trình soạn thảo và đọc kỹ.
"""

from __future__ import annotations

import json
import re
import statistics
from dataclasses import dataclass, field
from functools import lru_cache

from chatbot.config import settings
from chatbot.ingest.scan import SourceFile, file_hash, iter_source_files
from chatbot.schema import Chunk

TINY_TOKENS = 40          # đoạn ít hơn bấy nhiêu token bị coi là "rất ngắn"
NOISE_WARN = 0.30         # tỉ lệ nhiễu trên mức này -> nghi OCR kém
_WORD_RE = re.compile(r"\S+")
_ALNUM_RE = re.compile(r"[0-9A-Za-zÀ-ỹ]")
_BLANK_RE = re.compile(r"^[_.\-…☐□☑☒■●○◯:|]+$")
_LAYOUT_TOKENS = {"|", "-", "–", "—", "•", "*", ":", ">", "#", "##", "###", "/", "=", "+", "…", "...", "(", ")"}


@lru_cache(maxsize=1)
def _tokenizer():
    """Tokenizer của model embedding (đã tải sẵn khi nạp tài liệu)."""
    from transformers import AutoTokenizer
    return AutoTokenizer.from_pretrained(settings.chunk_tokenizer)


def count_tokens(text: str) -> int:
    """Số token của `text` theo tokenizer của model embedding (không tính token đặc biệt)."""
    return len(_tokenizer().encode(text, add_special_tokens=False))


def noise_ratio(text: str) -> float:
    """
    Ước lượng tỉ lệ rác OCR: một "từ" bị coi là rác nếu ít hơn một nửa ký tự là
    chữ/số, hoặc là MỘT chữ cái đứng lẻ (OCR hay tách "đảm bảo" thành "đ m b o").
    Đây là ước lượng thô, dùng để khoanh vùng đoạn cần đọc lại bằng mắt.
    """
    # Bỏ các ký hiệu trình bày đứng riêng ("|" giữa các cột Excel, gạch đầu dòng, ":"...)
    # và ô trống của biểu mẫu ("______", "......", "☐") – không phải lỗi OCR
    words = [w for w in _WORD_RE.findall(text) if w not in _LAYOUT_TOKENS and not _BLANK_RE.match(w)]
    if not words:
        return 0.0
    bad = 0
    for w in words:
        alnum = len(_ALNUM_RE.findall(w))
        if alnum < len(w) / 2 or (len(w) == 1 and w.isalpha() and w.lower() not in "aoyà"):
            bad += 1
    return bad / len(words)


@dataclass
class ChunkInfo:
    """Một đoạn kèm số đo: số token, số ký tự, tỉ lệ nhiễu OCR và danh sách cờ cảnh báo."""

    chunk: Chunk
    tokens: int
    chars: int
    noise: float
    flags: list[str] = field(default_factory=list)


@dataclass
class FileReport:
    """Báo cáo chia đoạn của một tệp; `origin` cho biết đoạn lấy từ đâu, `settings_used` là tham số chia đoạn lúc đó."""

    rel_path: str
    origin: str                         # "json" | "qdrant" | "preview"
    infos: list[ChunkInfo]
    settings_used: dict = field(default_factory=dict)

    @property
    def stats(self) -> dict:
        """Thống kê gộp: số đoạn, token min/TB/max và số đoạn theo từng loại cờ cảnh báo."""
        toks = [i.tokens for i in self.infos] or [0]
        return {
            "đoạn": len(self.infos),
            "token_min": min(toks), "token_tb": round(statistics.mean(toks)), "token_max": max(toks),
            "quá_dài": sum("quá dài" in i.flags for i in self.infos),
            "rất_ngắn": sum("rất ngắn" in i.flags for i in self.infos),
            "nghi_rác_OCR": sum("nghi rác OCR" in i.flags for i in self.infos),
            "trùng": sum("trùng nội dung" in i.flags for i in self.infos),
        }


def analyze(chunks: list[Chunk]) -> list[ChunkInfo]:
    """Đo từng đoạn và gắn cờ cảnh báo."""
    limit = settings.chunk_max_tokens
    seen: dict[str, int] = {}   # nội dung thân đoạn đã gặp -> chunk_index đầu tiên (để phát hiện đoạn trùng)
    out = []
    for c in chunks:
        body = c.text.split("\n", 1)[-1] if c.text.startswith("Tài liệu:") else c.text
        info = ChunkInfo(c, count_tokens(c.text), len(c.text), noise_ratio(body))
        # PDF/DOCX: Docling giữ phần thân đoạn <= CHUNK_MAX_TOKENS; dòng "Tài liệu: <tên tệp>"
        # gắn thêm sau đó nên số token tổng có thể vượt một chút -> chỉ xét phần thân.
        if c.file_type in ("pdf", "docx") and count_tokens(body) > limit + 16:
            info.flags.append("quá dài")
        # Excel không chia theo token mà theo số dòng/ký tự -> chỉ cảnh báo khi vượt xa
        if c.file_type in ("xlsx", "xlsm") and info.tokens > 1024:
            info.flags.append("quá dài")
        if info.tokens < TINY_TOKENS:
            info.flags.append("rất ngắn")
        if info.noise > NOISE_WARN:
            info.flags.append("nghi rác OCR")
        key = body.strip()
        if key in seen:
            info.flags.append("trùng nội dung")
        seen.setdefault(key, c.chunk_index)
        out.append(info)
    return out


# --------------------------------------------------------------------------- #
# Lấy danh sách đoạn
# --------------------------------------------------------------------------- #
def find_files(pattern: str) -> list[SourceFile]:
    """Các tệp trong Documents có đường dẫn chứa `pattern` (không phân biệt hoa thường)."""
    pat = (pattern or "").lower().replace("\\", "/")
    return [f for f in iter_source_files(settings.docs_path) if pat in f.rel_path.lower()]


def stored_chunks(src: SourceFile, store=None) -> tuple[list[Chunk], str, dict]:
    """
    Đoạn ĐÃ NẠP của một tệp: đọc data/chunks/<tệp>.json (lưu khi nạp); nếu tệp
    được nạp trước khi có tính năng này thì đọc từ Qdrant.
    Trả về (danh sách đoạn, nguồn "json"/"qdrant"/"", tham số chia đoạn đã dùng).
    """
    from chatbot.ingest.pipeline import chunks_json_path

    p = chunks_json_path(src.rel_path)
    if p.exists():
        data = json.loads(p.read_text(encoding="utf-8"))
        return [Chunk.from_payload(d) for d in data["chunks"]], "json", data.get("settings", {})
    if store is None:
        from chatbot.index.store import VectorStore
        store = VectorStore()
    chunks = store.doc_chunks(src.doc_id)
    return chunks, ("qdrant" if chunks else ""), {}


def preview_chunks(src: SourceFile, **overrides) -> tuple[list[Chunk], dict]:
    """
    Chia LẠI một tệp bằng cấu hình hiện tại (+ giá trị thử nghiệm `overrides`,
    ví dụ chunk_max_tokens=300). KHÔNG ghi vào Qdrant, KHÔNG đổi .env.
    """
    from chatbot.ingest import convert as conv_mod
    from chatbot.ingest.pipeline import convert_file

    changed = {k: v for k, v in overrides.items() if v is not None}
    saved = {k: getattr(settings, k) for k in changed}
    try:
        for k, v in changed.items():
            setattr(settings, k, v)
        # Bộ chia đoạn / bộ chuyển đổi được tạo một lần và giữ lại -> xoá để tạo lại theo giá trị mới
        conv_mod._chunker.cache_clear()
        conv_mod._converter.cache_clear()
        chunks = convert_file(src, file_hash(src.path))
        used = {k: getattr(settings, k) for k in ("chunk_max_tokens", "excel_rows_per_chunk", "excel_max_chars",
                                                  "pdf_ocr", "pdf_ocr_engine", "ocr_langs")}
    finally:
        # Trả lại giá trị cũ: chia thử không được làm đổi cấu hình của chương trình đang chạy (giao diện)
        for k, v in saved.items():
            setattr(settings, k, v)
        conv_mod._chunker.cache_clear()
        conv_mod._converter.cache_clear()
    return chunks, used


def build_report(src: SourceFile, preview: bool = False, store=None, **overrides) -> FileReport:
    """
    Lập báo cáo cho một tệp: preview=True chia thử (nhận `overrides`), ngược lại đọc đoạn đã nạp
    (`store` = VectorStore dùng lại khi gọi nhiều tệp liên tiếp).
    """
    if preview:
        chunks, used = preview_chunks(src, **overrides)
        origin = "preview"
    else:
        chunks, origin, used = stored_chunks(src, store)
    return FileReport(src.rel_path, origin, analyze(chunks), used)


# --------------------------------------------------------------------------- #
# Xuất báo cáo
# --------------------------------------------------------------------------- #
def report_text(rep: FileReport, full: bool = False, preview_chars: int = 300) -> str:
    """Báo cáo dạng chữ để in ra màn hình."""
    s = rep.stats
    origin = {"json": "đã nạp (data/chunks)", "qdrant": "đã nạp (đọc từ Qdrant)",
              "preview": "CHIA THỬ bằng cấu hình hiện tại – chưa ghi vào Qdrant", "": "CHƯA NẠP"}[rep.origin]
    lines = [f"Tệp   : {rep.rel_path}", f"Nguồn : {origin}"]
    if rep.settings_used:
        lines.append("Tham số: " + ", ".join(f"{k}={v}" for k, v in rep.settings_used.items()))
    if not rep.infos:
        lines.append("(không có đoạn nào)")
        return "\n".join(lines)
    lines.append(f"Thống kê: {s['đoạn']} đoạn | token min/TB/max = {s['token_min']}/{s['token_tb']}/{s['token_max']} "
                 f"(giới hạn CHUNK_MAX_TOKENS={settings.chunk_max_tokens}) | quá dài {s['quá_dài']} | rất ngắn "
                 f"{s['rất_ngắn']} | nghi rác OCR {s['nghi_rác_OCR']} | trùng {s['trùng']}")
    for i in rep.infos:
        c = i.chunk
        loc = " · ".join(x for x in (c.location, c.section_path) if x)
        flag = ("  ⚠ " + ", ".join(i.flags)) if i.flags else ""
        lines.append(f"\n── Đoạn #{c.chunk_index}  [{loc}]  {i.tokens} token, {i.chars} ký tự, nhiễu {i.noise:.0%}{flag}")
        body = c.text if full else (c.text[:preview_chars] + ("…" if len(c.text) > preview_chars else ""))
        lines.append("   " + body.replace("\n", "\n   "))
    return "\n".join(lines)


def report_markdown(rep: FileReport) -> str:
    """Báo cáo Markdown đầy đủ (toàn văn mọi đoạn) để lưu ra tệp."""
    s = rep.stats
    md = [f"# Chia đoạn: {rep.rel_path}", "",
          f"- Nguồn: **{rep.origin or 'chưa nạp'}**",
          f"- Tham số: {json.dumps(rep.settings_used, ensure_ascii=False)}",
          f"- {s['đoạn']} đoạn · token min/TB/max {s['token_min']}/{s['token_tb']}/{s['token_max']} · "
          f"quá dài {s['quá_dài']} · rất ngắn {s['rất_ngắn']} · nghi rác OCR {s['nghi_rác_OCR']} · trùng {s['trùng']}",
          "", "| # | vị trí | mục | token | ký tự | nhiễu | cảnh báo |", "|---|---|---|---|---|---|---|"]
    for i in rep.infos:
        c = i.chunk
        md.append(f"| {c.chunk_index} | {c.location} | {c.section_path.replace('|', '/')} | {i.tokens} | {i.chars} "
                  f"| {i.noise:.0%} | {', '.join(i.flags)} |")
    for i in rep.infos:
        c = i.chunk
        md += ["", f"## Đoạn #{c.chunk_index} — {c.location} {('— ' + c.section_path) if c.section_path else ''}",
               f"*{i.tokens} token · {i.chars} ký tự · nhiễu {i.noise:.0%}*"
               + (f" · **⚠ {', '.join(i.flags)}**" if i.flags else ""), "", "```text", c.text, "```"]
    return "\n".join(md)


def save_markdown(rep: FileReport) -> str:
    """Lưu báo cáo Markdown vào data/debug/ (tên tệp được làm sạch ký tự lạ); trả về đường dẫn."""
    out = settings.data_path / "debug" / ("chunks_" + re.sub(r"[^\w.\-]+", "_", rep.rel_path)
                                          + ("_preview" if rep.origin == "preview" else "") + ".md")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report_markdown(rep), encoding="utf-8")
    return str(out)


def export_all_from_qdrant() -> int:
    """Xuất đoạn của mọi tệp đã nạp (từ Qdrant) ra data/chunks/*.json. Trả về số tệp."""
    from chatbot.index.store import VectorStore
    from chatbot.ingest.pipeline import save_chunks_json

    store = VectorStore()
    n = 0
    for src in iter_source_files(settings.docs_path):
        chunks = store.doc_chunks(src.doc_id)
        if chunks:
            save_chunks_json(src.rel_path, chunks, {"ghi_chú": "xuất lại từ Qdrant – không rõ tham số lúc nạp"})
            n += 1
    return n
