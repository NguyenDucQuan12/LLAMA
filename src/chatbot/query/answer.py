"""
query/answer.py – Bộ não trả lời: bộ nhớ hội thoại + tìm tài liệu + công cụ (SQL, tìm thêm)
+ gọi Qwen4 + kiểm tra trích dẫn + ghi trace.

Luồng của MỘT câu hỏi (QAEngine.run):

    1. BỘ NHỚ: lấy tối đa MEMORY_MAX_TURNS lượt hội thoại gần nhất. Nếu có lịch
       sử -> nhờ Qwen4 viết lại câu hỏi thành câu đầy đủ ("anh ấy" -> "Nguyễn
       Đức Quân"). Xem query/memory.py.
    2. TÌM TÀI LIỆU bằng câu đã viết lại: hybrid search + rerank -> NGUỒN [1..k].
    3. GỌI QWEN4 với: quy tắc + mô tả công cụ (+ cấu trúc CSDL) + lịch sử + NGUỒN
       + câu hỏi. Model có thể:
           - trả lời luôn (đa số câu hỏi tài liệu), hoặc
           - gọi công cụ run_sql(database, sql) để tra số liệu trong SQL Server,
             hoặc search_documents(query, top_n) để tìm thêm tài liệu.
       Kết quả công cụ được đánh số [k+1], [k+2]... rồi gửi lại cho model.
       Lặp tối đa AGENT_MAX_STEPS lần, sau đó model buộc phải trả lời.
       run_sql bị giới hạn SQL_MAX_QUERIES câu cho mỗi câu hỏi: model đòi chạy
       thêm -> bị từ chối, và cuối câu trả lời có thông báo "cần nhiều hơn N
       lượt truy vấn" để người dùng biết câu trả lời có thể chưa đủ.
    4. KIỂM TRA trích dẫn: số [n] nào không tồn tại -> cảnh báo.
    5. GHI TRACE (data/traces.sqlite) để dev xem lại từng bước.

Chữ trả lời được STREAM (hiện dần). Trong lúc chạy công cụ, giao diện nhận
thông báo trạng thái ("Đang truy vấn CSDL ...").

Câu SQL chỉ hiện cho người dùng khi DEV_MODE=true; bình thường chỉ ghi "Dữ liệu
từ CSDL X (N dòng)" – câu SQL vẫn được lưu trong trace để dev kiểm tra.
"""

from __future__ import annotations

import logging
import re
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from chatbot import power
from chatbot.clients.llm import LLMClient, ToolCall
from chatbot.config import PROJECT_ROOT, settings
from chatbot.query.memory import SQL_NOTE_PREFIX, rewrite_question, strip_footer, text_of, trim_history
from chatbot.query.retrieve import Hit, Retriever, trace_rows

log = logging.getLogger(__name__)

_PROMPTS = PROJECT_ROOT / "prompts"
SYSTEM_PROMPT = (_PROMPTS / "system_vi.txt").read_text(encoding="utf-8")
TOOLS_PROMPT = (_PROMPTS / "tools_vi.txt").read_text(encoding="utf-8")
SQL_PROMPT = (_PROMPTS / "sql_vi.txt").read_text(encoding="utf-8")
NOT_FOUND = "Không tìm thấy thông tin này trong tài liệu."
_CITE_RE = re.compile(r"\[(\d+)\]")   # bắt số trong trích dẫn dạng [3]
# Khối ```sql ... ``` trong câu trả lời (model đôi khi vẫn chép câu SQL) -> bỏ khi không ở chế độ dev
_SQL_BLOCK_RE = re.compile(r"\n?```\s*(sql|tsql|t-sql)\b.*?```\n?", re.IGNORECASE | re.DOTALL)
# Thông báo nối vào cuối câu trả lời khi câu hỏi cần nhiều truy vấn hơn mức cho phép.
# Bắt đầu bằng "\n\n> ℹ️" để memory.strip_footer cắt bỏ khi đưa vào lịch sử.
LIMIT_NOTICE = ("\n\n> ℹ️ Câu hỏi này cần tra cứu CSDL nhiều hơn {n} lượt cho phép, nên câu trả lời trên có thể "
                "**chưa đầy đủ**. Bạn có thể chia nhỏ câu hỏi (ví dụ hỏi riêng từng trạm, từng máy, từng tháng) "
                "hoặc hỏi cụ thể hơn.")
STEPS_NOTICE = ("\n\n> ℹ️ Câu hỏi này cần nhiều bước tra cứu hơn mức cho phép ({n} bước), nên câu trả lời trên "
                "có thể **chưa đầy đủ**. Hãy thử hỏi cụ thể hơn hoặc chia thành nhiều câu.")


def hide_sql(text: str) -> str:
    """Bỏ các khối mã SQL khỏi câu trả lời (người dùng thường không cần thấy câu lệnh)."""
    return _SQL_BLOCK_RE.sub("\n", text).strip()


_WEEKDAYS = ["thứ Hai", "thứ Ba", "thứ Tư", "thứ Năm", "thứ Sáu", "thứ Bảy", "Chủ nhật"]


def today_text(now: datetime | None = None) -> str:
    """
    Ngày giờ hiện tại + các mốc hay dùng, viết sẵn cho model. Model rất hay tính
    sai "tuần này", "tháng trước" bằng hàm ngày tháng của SQL; đưa sẵn ngày cụ
    thể thì model chỉ việc chép vào điều kiện WHERE.
    """
    now = now or datetime.now()
    d = now.date()
    monday = d - timedelta(days=d.weekday())   # weekday(): thứ Hai = 0 -> lùi về thứ Hai của tuần này
    month_start = d.replace(day=1)
    prev_month_end = month_start - timedelta(days=1)   # ngày cuối tháng trước (lùi 1 ngày từ mùng 1)
    return (f"{_WEEKDAYS[d.weekday()]}, ngày {d:%d/%m/%Y} ({d.isoformat()}), bây giờ là {now:%H:%M}.\n"
            f"Mốc thời gian: hôm qua = {(d - timedelta(days=1)).isoformat()}; tuần này = từ thứ Hai "
            f"{monday.isoformat()} đến hôm nay; tuần trước = {(monday - timedelta(days=7)).isoformat()} đến "
            f"{(monday - timedelta(days=1)).isoformat()}; tháng này = từ {month_start.isoformat()}; tháng trước = "
            f"{prev_month_end.replace(day=1).isoformat()} đến {prev_month_end.isoformat()}; năm nay = từ {d.year}-01-01.")


# --------------------------------------------------------------------------- #
# Nguồn và câu trả lời
# --------------------------------------------------------------------------- #
@dataclass
class Source:
    """
    Một nguồn được đánh số [n]: hoặc một đoạn tài liệu (`hit`), hoặc một kết quả
    truy vấn SQL (`sql`). Đúng MỘT trong hai có giá trị. Số [n] = vị trí trong
    `Answer.sources` cộng 1.
    """

    hit: Hit | None = None
    sql: object | None = None        # chatbot.sql.db.QueryResult (import muộn để không bắt buộc pyodbc)

    @property
    def kind(self) -> str:
        """"doc" (đoạn tài liệu) hoặc "sql" (kết quả truy vấn CSDL)."""
        return "doc" if self.hit is not None else "sql"


@dataclass
class Answer:
    """
    Kết quả đầy đủ của một câu hỏi: chữ trả lời, danh sách nguồn [n] và toàn bộ
    thông tin gỡ lỗi (cảnh báo, lần tìm, lần gọi công cụ, thời gian) để ghi trace.
    """

    question: str
    text: str = ""
    sources: list[Source] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    standalone: str = ""                                   # câu hỏi sau khi viết lại theo ngữ cảnh
    history_turns: int = 0                                 # số lượt lịch sử đã dùng
    retrievals: list[dict] = field(default_factory=list)   # mỗi lần tìm tài liệu: truy vấn + ứng viên
    tools: list[dict] = field(default_factory=list)        # mỗi lần gọi công cụ
    timings: dict = field(default_factory=dict)            # giây cho từng bước
    trace_id: int | None = None
    sql_queries: int = 0                                   # số lần model gọi run_sql (kể cả lỗi)
    sql_limit_hit: bool = False                            # model muốn chạy quá SQL_MAX_QUERIES câu
    steps_limit_hit: bool = False                          # model vẫn muốn gọi công cụ khi hết AGENT_MAX_STEPS
    used_summary: bool = False                             # có dùng bản tóm tắt hội thoại cũ không
    conversation_id: str = ""                              # khi hội thoại được lưu trong SQL Server
    turn: int = 0                                          # lượt thứ mấy trong cuộc trò chuyện đó

    @property
    def sql_results(self) -> list:
        """Các kết quả SQL thành công (theo thứ tự nguồn)."""
        return [s.sql for s in self.sources if s.sql is not None]

    @property
    def hits(self) -> list[Hit]:
        """Chỉ các đoạn tài liệu (bỏ kết quả SQL), theo thứ tự số [n]."""
        return [s.hit for s in self.sources if s.hit is not None]

    @property
    def cited(self) -> list[int]:
        """Các số nguồn được trích trong câu trả lời, theo thứ tự tăng dần."""
        # set để mỗi số chỉ tính một lần dù được trích nhiều chỗ
        return sorted({int(n) for n in _CITE_RE.findall(self.text)})

    @property
    def cited_hits(self) -> list[Hit]:
        """Các đoạn tài liệu thật sự được trích dẫn."""
        # [n] bắt đầu từ 1, danh sách bắt đầu từ 0 -> c - 1; bỏ số ngoài phạm vi và nguồn SQL
        return [self.sources[c - 1].hit for c in self.cited
                if 1 <= c <= len(self.sources) and self.sources[c - 1].hit is not None]


def build_sources(hits: list[Hit], start: int = 1) -> str:
    """
    Định dạng NGUỒN đưa cho model, ví dụ:
        [1] QT-IT-01_....docx – Quy trình > Bước 3 (sửa 2026-11-26)
        <nội dung đoạn>
    `start`: số bắt đầu (đoạn tìm thêm bằng công cụ được đánh số tiếp theo).
    """
    parts = []
    for i, h in enumerate(hits, start):   # đánh số bắt đầu từ `start`
        c = h.chunk
        head = " – ".join(x for x in (c.file_name, c.location, c.section_path) if x)
        parts.append(f"[{i}] {head} (thư mục: {c.folder}; sửa {c.file_mtime})\n{c.text}")
    return "\n\n".join(parts)


def sql_note(sqls: list[dict]) -> str:
    """
    Chú thích gắn vào câu trả lời cũ đã lấy số liệu bằng SQL (chỉ model đọc, người
    dùng không thấy): "(Số liệu ... lấy bằng run_sql – CSDL X: SELECT ...)".
    """
    if not sqls:
        return ""
    # Gộp khoảng trắng/xuống dòng của mỗi câu SQL về một dòng cho gọn
    body = "; ".join(f"CSDL {x.get('database')}: {' '.join(str(x.get('sql', '')).split())}" for x in sqls)
    return f"{SQL_NOTE_PREFIX} – {body})"


# Dặn thêm model khi có lịch sử + có công cụ SQL: chống việc "bắt chước" lượt trước
# (trả lời có số mà không tra lại CSDL -> bịa số). Xem thêm query/memory.py.
HISTORY_REMINDER = ("(Nhắc: số liệu trong các lượt trước KHÔNG phải NGUỒN của lượt này. Câu hỏi cần số liệu "
                    "trong CSDL thì phải gọi run_sql (có thể dùng lại điều kiện của câu SQL lượt trước); "
                    "mọi con số trong câu trả lời phải có số nguồn [n].)")


def build_messages(question: str, hits: list[Hit], history: list[dict] | None = None,
                   standalone: str | None = None, system: str | None = None,
                   reminder: str = "", summary: str = "") -> list[dict]:
    """
    Dựng danh sách tin nhắn gửi Qwen4:
        system   : quy tắc (+ công cụ, CSDL) (+ TÓM TẮT các lượt cũ nếu có)
        lịch sử  : các lượt hỏi–đáp gần nhất (đã cắt gọn)
        user     : NGUỒN + câu hỏi (+ câu hỏi đã viết lại nếu khác câu gốc)
    Tóm tắt được ghép vào system (không tạo thêm tin "system" thứ hai) vì mẫu
    chat của Qwen chỉ chấp nhận MỘT tin system ở đầu.
    """
    # Cấu trúc tin nhắn: [system] + [lịch sử...] + [user: NGUỒN + CÂU HỎI]
    src = build_sources(hits) if hits else "(chưa có đoạn tài liệu nào phù hợp)"
    q = f"CÂU HỎI: {question}"
    if standalone and standalone.strip() != question.strip():
        q += f"\n(Hiểu đầy đủ theo ngữ cảnh hội thoại: {standalone})"
    if reminder:
        q += f"\n\n{reminder}"
    system = system or SYSTEM_PROMPT
    if summary:
        system += ("\n\n## Tóm tắt phần đầu cuộc trò chuyện (các lượt cũ hơn lịch sử bên dưới)\n"
                   "Chỉ dùng để hiểu ngữ cảnh (đang nói về ai, cái gì); KHÔNG phải NGUỒN để trích dẫn.\n"
                   + summary.strip())
    msgs = [{"role": "system", "content": system}]
    msgs += history or []
    msgs.append({"role": "user", "content": f"NGUỒN:\n{src}\n\n{q}"})
    return msgs


def check_citations(ans: Answer) -> None:
    """Thêm cảnh báo vào `ans.warnings` nếu trích dẫn có vấn đề."""
    n = len(ans.sources)
    # Số [n] ngoài 1..n là model bịa nguồn
    bad = [c for c in ans.cited if c < 1 or c > n]
    if bad:
        ans.warnings.append(f"Câu trả lời trích nguồn không tồn tại: {bad} (chỉ có 1–{n}). Cần kiểm tra lại.")
    # Không trích nguồn nào cũng đáng ngờ, trừ khi đó chính là câu "không tìm thấy"
    if not ans.cited and NOT_FOUND.lower() not in ans.text.lower():
        ans.warnings.append("Câu trả lời không ghi nguồn nào. Cần kiểm tra lại.")


def format_sources_md(sources: list[Source] | list[Hit], cited_only: list[int] | None = None,
                      link_fn=None, show_sql: bool | None = None) -> str:
    """
    Danh sách nguồn dạng Markdown để hiển thị dưới câu trả lời.
    link_fn(đường dẫn tuyệt đối) -> URL để bấm mở tệp gốc. Mặc định dùng
    file:/// (chỉ mở được khi xem trên chính máy chạy chatbot); giao diện web truyền hàm
    riêng để tệp được phục vụ qua Gradio.
    show_sql: in cả câu SQL của nguồn CSDL? Mặc định = DEV_MODE.
    """
    link_fn = link_fn or (lambda p: p.as_uri())
    show_sql = settings.dev_mode if show_sql is None else show_sql
    lines = []
    # `sources` có thể là list[Source] hoặc list[Hit] (bản cũ) -> bọc Hit thành Source;
    # số thứ tự i phải khớp [n] trong câu trả lời nên vẫn đếm cả nguồn bị bỏ qua
    for i, s in enumerate(sources, 1):
        if cited_only is not None and i not in cited_only:
            continue
        if isinstance(s, Hit):
            s = Source(hit=s)
        if s.hit is not None:
            h, c = s.hit, s.hit.chunk
            url = link_fn(settings.docs_path / c.file_path)
            where = f" – {c.location}" if c.location else ""
            sect = f" – *{c.section_path}*" if c.section_path else ""
            score = f" (điểm {h.rerank_score:.2f})" if h.rerank_score is not None else ""
            lines.append(f"**[{i}]** [{c.file_name}]({url}){where}{sect}{score}")
        else:
            r = s.sql
            line = (f"**[{i}]** Dữ liệu từ CSDL `{r.database}` ({len(r.rows)} dòng kết quả"
                    f"{', chỉ lấy phần đầu' if r.truncated else ''})")
            if show_sql:
                line += f" – SQL: `{' '.join(r.sql.split())}`"
            lines.append(line)
    return "\n\n".join(lines)


def sources_to_dicts(ans: "Answer", show_sql: bool | None = None, cited_only: bool = False) -> list[dict]:
    """
    Danh sách nguồn dạng JSON cho API tích hợp. Mỗi nguồn có số "n" (khớp với
    [n] trong câu trả lời), "type" = "document" | "database", "cited" = có được
    trích trong câu trả lời không. Câu SQL chỉ có khi show_sql (mặc định DEV_MODE).
    """
    show_sql = settings.dev_mode if show_sql is None else show_sql
    cited = set(ans.cited)
    out = []
    for i, s in enumerate(ans.sources, 1):
        if cited_only and i not in cited:
            continue
        if s.hit is not None:
            c = s.hit.chunk
            out.append({"n": i, "type": "document", "cited": i in cited, "file": c.file_path,
                        "file_name": c.file_name, "location": c.location, "section": c.section_path,
                        "modified": c.file_mtime,
                        "score": None if s.hit.rerank_score is None else round(s.hit.rerank_score, 3)})
        else:
            r = s.sql
            d = {"n": i, "type": "database", "cited": i in cited, "database": r.database,
                 "rows": len(r.rows), "truncated": r.truncated}
            if show_sql:
                d["sql"] = r.sql
            out.append(d)
    return out


def format_sql_source(n: int, res, used: int = 0, limit: int = 0) -> str:
    """Kết quả SQL -> nguồn [n] đưa cho model đọc (kèm số lượt truy vấn còn lại)."""
    budget = ""
    if limit:
        left = limit - used
        budget = (f"\n(Đã dùng {used}/{limit} lượt run_sql; " +
                  (f"còn {left} lượt.)" if left > 0 else "ĐÃ HẾT LƯỢT – hãy trả lời bằng dữ liệu đã có.)"))
    return (f"[{n}] Kết quả truy vấn CSDL {res.database} ({len(res.rows)} dòng"
            f"{', chỉ hiển thị phần đầu' if res.truncated else ''}):\n{res.as_text()}\n"
            f"(Khi dùng số liệu trong kết quả này, ghi nguồn [{n}] ngay sau ý đó.){budget}")


# --------------------------------------------------------------------------- #
# Định nghĩa công cụ cho model (chuẩn "function calling" của OpenAI)
# --------------------------------------------------------------------------- #
SEARCH_TOOL = {
    "type": "function",
    "function": {
        "name": "search_documents",
        "description": ("Tìm thêm đoạn trong kho tài liệu nội bộ (quy trình, biểu mẫu, ISO/QMS, ECR, kế hoạch OT...). "
                        "Dùng khi NGUỒN hiện có chưa đủ. Kết quả là các đoạn mới, đánh số tiếp theo để trích dẫn."),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "câu hoặc từ khoá cần tìm (tên người, mã tài liệu, tháng...)"},
                "top_n": {"type": "integer", "description": "số đoạn muốn lấy, 1–20 (mặc định 8; 15–20 khi cần tổng hợp nhiều tệp)"},
            },
            "required": ["query"],
        },
    },
}


def sql_tool(databases: list[str]) -> dict:
    """Định nghĩa công cụ run_sql; `enum` ép model chỉ chọn CSDL nằm trong danh sách cho phép."""
    return {
        "type": "function",
        "function": {
            "name": "run_sql",
            "description": (f"Chạy MỘT câu SELECT (T-SQL, SQL Server; được JOIN nhiều bảng trong cùng CSDL) để "
                            f"đọc số liệu vận hành. Chỉ đọc, trả tối đa {settings.sql_max_rows} dòng, tối đa "
                            f"{settings.sql_max_queries} lần gọi cho mỗi câu hỏi. Cấu trúc CSDL xem trong hướng dẫn hệ thống."),
            "parameters": {
                "type": "object",
                "properties": {
                    "database": {"type": "string", "enum": databases, "description": "tên CSDL"},
                    "sql": {"type": "string", "description": "một câu SELECT T-SQL"},
                },
                "required": ["database", "sql"],
            },
        },
    }


# --------------------------------------------------------------------------- #
# Động cơ hỏi đáp
# --------------------------------------------------------------------------- #
class QAEngine:
    """
    Điểm vào chính.
        engine.ask(câu hỏi, history=[...])           -> Answer (chờ trả lời xong)
        for kind, value in engine.run(câu hỏi, ...)   -> stream cho giao diện
            kind = "status" (value: chuỗi trạng thái)
                 | "text"   (value: toàn bộ chữ trả lời tới lúc này)
                 | "done"   (value: Answer hoàn chỉnh)
    """

    def __init__(self, retriever: Retriever | None = None) -> None:
        self.retriever = retriever or Retriever()
        self.llm = LLMClient()
        self.sql_enabled = settings.sql_enabled and bool(settings.sql_database_list)
        self.traces = None
        if settings.trace_enabled:
            from chatbot.trace import TraceStore
            self.traces = TraceStore()
        self._sql_prompt: str | None = None

    # ----- prompt và công cụ ----------------------------------------------- #
    def tools(self) -> list[dict]:
        """Danh sách công cụ đưa cho model. AGENT_MAX_STEPS<=0 -> không công cụ (model chỉ đọc NGUỒN)."""
        if settings.agent_max_steps <= 0:
            return []
        tools = [SEARCH_TOOL]
        if self.sql_enabled:
            tools.append(sql_tool(settings.sql_database_list))
        return tools

    def sql_prompt(self) -> str:
        """Phần hướng dẫn SQL + cấu trúc CSDL (đọc CSDL một lần rồi giữ lại)."""
        if self._sql_prompt is None:
            from chatbot.sql.db import catalog
            self._sql_prompt = (SQL_PROMPT.replace("{max_rows}", str(settings.sql_max_rows))
                                .replace("{max_queries}", str(settings.sql_max_queries))
                                .replace("{schema}", catalog().prompt_text()))
        return self._sql_prompt

    def system_prompt(self) -> str:
        """System prompt: quy tắc gốc + (nếu có công cụ) hướng dẫn công cụ kèm ngày hôm nay + hướng dẫn SQL."""
        if not self.tools():
            return SYSTEM_PROMPT
        parts = [SYSTEM_PROMPT, TOOLS_PROMPT.replace("{today}", today_text())]
        if self.sql_enabled:
            parts.append(self.sql_prompt())
        return "\n\n".join(p.strip() for p in parts)

    # ----- API đơn giản ----------------------------------------------------- #
    def ask(self, question: str, departments: list[str] | None = None, history: list[dict] | None = None,
            session: str = "", hits: list[Hit] | None = None, summary: str = "") -> Answer:
        """Hỏi và chờ trả lời đầy đủ (dòng lệnh, đánh giá, API không stream)."""
        ans = None
        for kind, value in self.run(question, departments, history, session, hits, summary):
            if kind == "done":
                ans = value
        return ans

    # ----- Luồng chính ------------------------------------------------------ #
    def run(self, question: str, departments: list[str] | None = None, history: list[dict] | None = None,
            session: str = "", hits: list[Hit] | None = None, summary: str = "") -> Iterator[tuple[str, object]]:
        """
        Trả lời một câu hỏi (dạng stream). `history`: các lượt gần nhất; `summary`:
        bản tóm tắt các lượt cũ hơn (khi hội thoại được lưu trong SQL Server).
        Trong suốt thời gian chạy, Windows được yêu cầu không tự ngủ (KEEP_AWAKE).
        """
        with power.keep_awake():
            yield from self._run(question, departments, history, session, hits, summary)

    def _run(self, question: str, departments: list[str] | None, history: list[dict] | None,
             session: str, hits: list[Hit] | None, summary: str) -> Iterator[tuple[str, object]]:
        t_start = time.time()
        ans = Answer(question=question, standalone=question)
        summary = (summary or "").strip()
        ans.used_summary = bool(summary)

        # 1. Bộ nhớ hội thoại (chú thích câu SQL của các lượt trước rồi cắt gọn)
        hist = trim_history(self._annotate_history(history))
        ans.history_turns = len(hist) // 2
        if (hist or summary) and settings.memory_rewrite:
            yield "status", "⏳ Đang hiểu câu hỏi theo ngữ cảnh hội thoại..."
            t = time.time()
            ans.standalone = rewrite_question(self.llm, hist, question, summary)
            ans.timings["viết_lại"] = time.time() - t

        # 2. Tìm tài liệu
        if hits is None:
            yield "status", "🔎 Đang tìm trong tài liệu..."
            t = time.time()
            hits = self.retriever.retrieve(ans.standalone, departments)
            ans.timings["tìm_kiếm"] = time.time() - t
            ans.retrievals.append({"by": "tự động", "query": ans.standalone,
                                   "candidates": trace_rows(self.retriever.last_trace)})
            if self.retriever.last_warning:
                ans.warnings.append(self.retriever.last_warning)
        ans.sources = [Source(hit=h) for h in hits]

        tools = self.tools()
        if not hits and not self.sql_enabled:
            # Không có tài liệu nào và không có CSDL để tra -> khỏi gọi model
            ans.text = NOT_FOUND
            yield from self._finish(ans, session, t_start)
            return

        # 3. Gọi model, cho phép gọi công cụ
        reminder = HISTORY_REMINDER if ((hist or summary) and self.sql_enabled and tools) else ""
        msgs = build_messages(question, hits, hist, ans.standalone, self.system_prompt(), reminder, summary)
        t_llm = time.time()
        max_steps = settings.agent_max_steps
        # Vòng lặp agent. Chạy tối đa max_steps + 1 lượt gọi model:
        #   - lượt 0..max_steps-1: model được dùng công cụ; không gọi công cụ = đã trả lời xong -> dừng
        #   - lượt cuối (step == max_steps): không đưa công cụ -> model buộc trả lời bằng dữ liệu đã có
        for step in range(max_steps + 1):
            # Bước cuối: không đưa công cụ nữa -> model buộc phải trả lời.
            # Hết lượt SQL -> bỏ run_sql khỏi danh sách công cụ.
            step_tools = None
            if step < max_steps and tools:
                step_tools = [t for t in tools
                              if not (t["function"]["name"] == "run_sql" and ans.sql_limit_hit)] or None
            text, calls = "", []
            for kind, value in self.llm.stream_events(msgs, step_tools):
                if kind == "text":
                    text += value
                    ans.text = text
                    yield "text", text
                else:
                    calls = value
            if not calls:
                break
            if step == max_steps:
                # Không đưa công cụ mà model vẫn "gọi" (hiếm) -> coi như hết bước
                ans.steps_limit_hit = True
                break
            # Model muốn gọi công cụ: ghi lại yêu cầu, chạy, gửi kết quả cho model
            msgs.append({"role": "assistant", "content": text or None,
                         "tool_calls": [c.to_message() for c in calls]})
            # Tin assistant có tool_calls phải đứng TRƯỚC các tin role "tool" tương ứng (chuẩn OpenAI)
            ans.text = ""   # chữ "mở đầu" trước khi gọi công cụ không phải câu trả lời
            for c in calls:
                yield "status", self._status_text(c)
                result = self._exec_tool(c, ans, departments)
                msgs.append({"role": "tool", "tool_call_id": c.id, "content": result})
            if step == max_steps - 1:
                # Vòng công cụ cuối cùng vừa chạy xong; vòng sau model bị buộc trả lời.
                # Nếu model vẫn cần thêm (biết được qua câu trả lời) thì đã có cảnh báo bên dưới.
                ans.steps_limit_hit = True
        ans.timings["trả_lời"] = time.time() - t_llm

        if not ans.text.strip():
            ans.text = NOT_FOUND
        # Người dùng thường không cần thấy câu SQL; `or ans.text` phòng khi cả câu trả lời chỉ là khối SQL
        if not settings.dev_mode:
            ans.text = hide_sql(ans.text) or ans.text
        check_citations(ans)
        # Thông báo cho người dùng khi câu hỏi cần nhiều truy vấn / nhiều bước hơn mức cho phép
        if ans.sql_limit_hit:
            ans.text += LIMIT_NOTICE.format(n=settings.sql_max_queries)
            ans.warnings.append(f"Model cần chạy hơn {settings.sql_max_queries} câu SQL (SQL_MAX_QUERIES); "
                                f"các câu vượt mức đã bị từ chối.")
        elif ans.steps_limit_hit:
            ans.text += STEPS_NOTICE.format(n=max_steps)
            ans.warnings.append(f"Đã dùng hết {max_steps} vòng công cụ (AGENT_MAX_STEPS); model bị buộc trả lời.")
        yield from self._finish(ans, session, t_start)

    def _annotate_history(self, history: list[dict] | None) -> list[dict] | None:
        """
        Câu trả lời cũ nào đã dùng SQL -> gắn chú thích "(Số liệu lấy từ CSDL X bằng SQL: ...)".
        Tra theo nội dung câu trả lời trong trace, nên dùng được cho cả giao diện,
        API (Open WebUI) lẫn dòng lệnh mà không cần giao diện gửi thêm gì.
        """
        if not history or self.traces is None or not self.sql_enabled:
            return history
        out = []
        for m in history:
            # Tin đã có chú thích (ví dụ lấy từ kho hội thoại SQL Server) thì giữ nguyên
            if isinstance(m, dict) and m.get("role") == "assistant" and not m.get("note"):
                try:
                    sqls = self.traces.sql_for_answer(strip_footer(text_of(m.get("content"))))
                except Exception:  # noqa: BLE001
                    sqls = []
                if sqls:
                    m = {**m, "note": sql_note(sqls)}
            out.append(m)
        return out

    def _finish(self, ans: Answer, session: str, t_start: float) -> Iterator[tuple[str, object]]:
        """Bước cuối: ghi trace (lỗi ghi không ảnh hưởng), phát chữ trả lời lần cuối rồi gửi Answer hoàn chỉnh."""
        ans.timings["tổng"] = time.time() - t_start
        if self.traces is not None:
            try:
                ans.trace_id = self.traces.save(
                    session, ans.question, ans.standalone, ans.history_turns, ans.text,
                    {"retrievals": ans.retrievals, "tools": ans.tools, "warnings": ans.warnings,
                     "sql_queries": ans.sql_queries, "sql_limit_hit": ans.sql_limit_hit,
                     "used_summary": ans.used_summary,
                     "timings": {k: round(v, 2) for k, v in ans.timings.items()},
                     "sources": [self._source_brief(s) for s in ans.sources], "cited": ans.cited},
                )
            except Exception as e:  # noqa: BLE001 – ghi trace lỗi không ảnh hưởng câu trả lời
                log.warning("Không ghi được trace: %s", e)
        yield "text", ans.text
        yield "done", ans

    @staticmethod
    def _source_brief(s: Source) -> dict:
        """Tóm tắt một nguồn (không kèm nội dung đầy đủ) để lưu vào trace."""
        if s.hit is not None:
            c = s.hit.chunk
            return {"kind": "doc", "file": c.file_path, "location": c.location, "chunk": c.chunk_index,
                    "rerank": s.hit.rerank_score}
        return {"kind": "sql", "database": s.sql.database, "sql": s.sql.sql, "rows": len(s.sql.rows)}

    # ----- Công cụ ---------------------------------------------------------- #
    @staticmethod
    def _status_text(c: ToolCall) -> str:
        """Dòng trạng thái hiện cho người dùng trong lúc công cụ chạy."""
        a = c.args()
        if c.name == "run_sql":
            return f"🔎 Đang tra dữ liệu trong CSDL {a.get('database', '')}..."
        if c.name == "search_documents":
            return f"🔎 Đang tìm thêm tài liệu: “{a.get('query', '')}”..."
        return f"🔎 Đang chạy công cụ {c.name}..."

    def _exec_tool(self, c: ToolCall, ans: Answer, departments: list[str] | None) -> str:
        """Chạy một lệnh gọi công cụ, trả về chuỗi kết quả gửi lại cho model."""
        a = c.args()
        entry: dict = {"name": c.name, "args": a}
        ans.tools.append(entry)
        t = time.time()
        try:
            if c.name == "run_sql" and self.sql_enabled:
                limit = settings.sql_max_queries
                if limit and ans.sql_queries >= limit:
                    # Vượt giới hạn: KHÔNG chạy, báo model trả lời bằng dữ liệu đã có.
                    # Cuối câu trả lời sẽ có LIMIT_NOTICE cho người dùng.
                    ans.sql_limit_hit = True
                    entry["result"] = {"blocked": f"vượt giới hạn {limit} câu SQL"}
                    return (f"TỪ CHỐI: đã dùng hết {limit}/{limit} lượt run_sql cho câu hỏi này. KHÔNG gọi run_sql "
                            f"nữa. Hãy trả lời bằng dữ liệu đã có và nói rõ phần nào chưa tra được.")
                ans.sql_queries += 1
                from chatbot.sql.db import run_query
                res = run_query(str(a.get("database", "")), str(a.get("sql", "")))
                entry["result"] = res.to_dict()
                left = f" (Đã dùng {ans.sql_queries}/{limit} lượt run_sql.)" if limit else ""
                if res.unavailable:
                    # Lỗi kết nối/quyền: sửa câu SQL không giúp gì -> dặn model đừng thử lại CSDL này
                    ans.warnings.append(f"Không truy cập được CSDL {res.database}: {res.error[:200]}")
                    return (f"LỖI: CSDL {res.database} hiện KHÔNG truy cập được (lỗi kết nối hoặc phân quyền, không "
                            f"phải lỗi câu SQL). KHÔNG gọi run_sql vào CSDL này nữa; trả lời bằng thông tin đã có và "
                            f"nói rõ dữ liệu của CSDL {res.database} tạm thời không tra được.{left}")
                if not res.ok:
                    return (f"LỖI: {res.error}\nHãy sửa câu SQL rồi gọi lại run_sql "
                            f"(chỉ một câu SELECT, chỉ dùng bảng/cột đã được mô tả).{left}")
                ans.sources.append(Source(sql=res))
                return format_sql_source(len(ans.sources), res, ans.sql_queries, limit)

            if c.name == "search_documents":
                query = str(a.get("query", "")).strip()
                if not query:
                    return "LỖI: thiếu tham số query."
                try:
                    top_n = max(1, min(20, int(a.get("top_n") or 8)))
                except (TypeError, ValueError):
                    top_n = 8
                hits = self.retriever.retrieve(query, departments, top_n=top_n)
                ans.retrievals.append({"by": "model gọi search_documents", "query": query, "top_n": top_n,
                                       "candidates": trace_rows(self.retriever.last_trace)})
                # Loại các đoạn đã có trong NGUỒN để khỏi đánh số trùng nội dung
                have = {s.hit.chunk.chunk_id for s in ans.sources if s.hit is not None}
                new = [h for h in hits if h.chunk.chunk_id not in have]
                entry["result"] = {"found": len(hits), "new": len(new)}
                if not new:
                    return "Không có đoạn tài liệu MỚI nào (các đoạn phù hợp đã có trong NGUỒN hoặc không tìm thấy)."
                start = len(ans.sources) + 1   # đánh số nối tiếp sau các nguồn hiện có
                ans.sources += [Source(hit=h) for h in new]
                return build_sources(new, start)

            return f"LỖI: không có công cụ tên '{c.name}'."
        except Exception as e:  # noqa: BLE001 – lỗi công cụ được báo lại cho model, không làm sập
            log.exception("Công cụ %s lỗi", c.name)
            entry["error"] = f"{e.__class__.__name__}: {e}"
            return f"LỖI khi chạy công cụ: {e.__class__.__name__}: {e}"
        finally:
            entry["seconds"] = round(time.time() - t, 2)
