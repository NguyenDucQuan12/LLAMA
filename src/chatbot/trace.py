"""
trace.py – Ghi lại "nhật ký chi tiết" của từng câu hỏi (dành cho dev).

Mỗi lượt hỏi ghi một dòng vào data/traces.sqlite gồm:
    - câu hỏi gốc, câu hỏi đã viết lại (bộ nhớ hội thoại), số lượt lịch sử dùng
    - mỗi lần tìm tài liệu: câu truy vấn + TOÀN BỘ ứng viên (thứ hạng RRF, điểm
      rerank, được chọn hay bị loại vì sao)
    - các lần gọi công cụ: câu SQL, số dòng, lỗi; truy vấn tìm thêm tài liệu
    - câu trả lời, cảnh báo, thời gian từng bước

Xem lại:  chatbot traces            (20 lượt gần nhất)
          chatbot traces --show 15  (chi tiết lượt số 15)
          hoặc tab "Dev" trên giao diện (DEV_MODE=true)
Tắt ghi: TRACE_ENABLED=false. Xoá sạch: xoá tệp data/traces.sqlite.
Tệp này nằm trong data/ (đã bị .gitignore) vì chứa câu hỏi của người dùng.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime

from chatbot.config import settings

_SCHEMA = """
CREATE TABLE IF NOT EXISTS traces (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    session     TEXT,
    question    TEXT,
    standalone  TEXT,
    history_turns INTEGER,
    answer      TEXT,
    data        TEXT          -- JSON: retrievals, tools, sources, warnings, timings
);
CREATE INDEX IF NOT EXISTS ix_traces_session ON traces(session);
CREATE INDEX IF NOT EXISTS ix_traces_answer ON traces(answer);
"""


class TraceStore:
    """Kho trace dạng SQLite một tệp (data/traces.sqlite): ghi, đọc gần đây, đọc theo số, tra SQL theo câu trả lời."""

    def __init__(self) -> None:
        """Tạo tệp + bảng nếu chưa có (CREATE ... IF NOT EXISTS nên gọi nhiều lần vẫn an toàn)."""
        self.path = settings.traces_path
        with self._conn() as c:
            c.executescript(_SCHEMA)

    def _conn(self) -> sqlite3.Connection:
        """Mở kết nối mới cho mỗi thao tác (không giữ lâu -> dùng được từ nhiều luồng); timeout chờ khoá ghi 10 giây."""
        return sqlite3.connect(self.path, timeout=10)

    def save(self, session: str, question: str, standalone: str, history_turns: int,
             answer: str, data: dict) -> int:
        """Ghi một lượt hỏi; `data` (retrievals, tools, sources, warnings, timings) lưu thành JSON. Trả về id trace."""
        with self._conn() as c:
            cur = c.execute(
                "INSERT INTO traces (ts, session, question, standalone, history_turns, answer, data) VALUES (?,?,?,?,?,?,?)",
                (datetime.now().isoformat(timespec="seconds"), session, question, standalone, history_turns,
                 answer, json.dumps(data, ensure_ascii=False, default=str)),
            )
            return int(cur.lastrowid)

    def recent(self, limit: int = 20, session: str | None = None) -> list[dict]:
        """`limit` trace mới nhất (mới nhất trước), có thể lọc theo phiên."""
        sql = "SELECT id, ts, session, question, standalone, history_turns, answer, data FROM traces"
        args: tuple = ()
        if session:
            sql += " WHERE session = ?"
            args = (session,)
        sql += " ORDER BY id DESC LIMIT ?"
        with self._conn() as c:
            rows = c.execute(sql, args + (limit,)).fetchall()
        return [self._row(r) for r in rows]

    def get(self, trace_id: int) -> dict | None:
        """Một trace theo id; None nếu không có."""
        with self._conn() as c:
            r = c.execute("SELECT id, ts, session, question, standalone, history_turns, answer, data FROM traces "
                          "WHERE id = ?", (trace_id,)).fetchone()
        return self._row(r) if r else None

    def sql_for_answer(self, answer: str) -> list[dict]:
        """
        Các câu SQL (chạy thành công) đã tạo ra một câu trả lời cũ – tìm theo
        đúng nội dung câu trả lời. Dùng để chú thích lịch sử hội thoại: model
        biết số liệu lượt trước đến từ CSDL nào, bằng câu SQL nào.
        """
        if not answer.strip():
            return []
        # Khớp chính xác nội dung câu trả lời; nếu trùng nhiều lượt thì lấy lượt mới nhất (id lớn nhất)
        with self._conn() as c:
            r = c.execute("SELECT data FROM traces WHERE answer = ? ORDER BY id DESC LIMIT 1", (answer,)).fetchone()
        if not r:
            return []
        out = []
        for t in json.loads(r[0] or "{}").get("tools") or []:
            res = t.get("result") or {}
            if t.get("name") == "run_sql" and res.get("sql") and not res.get("error"):
                out.append({"database": res.get("database"), "sql": res["sql"]})
        return out

    @staticmethod
    def _row(r) -> dict:
        """Dòng SQLite -> dict phẳng: các cột cố định + các khoá trong cột JSON `data` trải ra cùng cấp."""
        d = {"id": r[0], "ts": r[1], "session": r[2], "question": r[3], "standalone": r[4],
             "history_turns": r[5], "answer": r[6]}
        d.update(json.loads(r[7] or "{}"))
        return d


def format_trace(t: dict, max_candidates: int = 40) -> str:
    """Một trace -> chữ dễ đọc (dùng cho "chatbot traces --show" và giao diện)."""
    # Dòng đầu: nhận dạng lượt. Các phần sau chỉ in khi có dữ liệu (trace cũ có thể thiếu khoá)
    lines = [f"#{t['id']}  {t['ts']}  phiên={t.get('session') or '-'}  lịch sử={t.get('history_turns', 0)} lượt",
             f"Câu hỏi        : {t['question']}"]
    if t.get("standalone") and t["standalone"] != t["question"]:
        lines.append(f"Câu đã viết lại: {t['standalone']}")
    tm = t.get("timings") or {}
    if tm:
        lines.append("Thời gian      : " + ", ".join(f"{k}={v:.1f}s" for k, v in tm.items()))
    for i, r in enumerate(t.get("retrievals") or [], 1):
        lines.append(f"\n--- Tìm tài liệu #{i} ({r.get('by', '')}): \"{r.get('query', '')}\" ---")
        lines.append(format_candidates(r.get("candidates") or [], max_candidates))
    for i, tc in enumerate(t.get("tools") or [], 1):
        lines.append(f"\n--- Công cụ #{i}: {tc.get('name')} ---")
        if tc.get("name") == "run_sql":
            res = tc.get("result") or {}
            lines.append(f"CSDL: {res.get('database')}  ({res.get('seconds', 0)}s)")
            lines.append(res.get("sql", ""))
            lines.append(f"=> LỖI: {res['error']}" if res.get("error") else
                         f"=> {res.get('row_count')} dòng" + (" (bị cắt)" if res.get("truncated") else ""))
        else:
            lines.append(json.dumps(tc.get("args"), ensure_ascii=False))
    for w in t.get("warnings") or []:
        lines.append(f"CẢNH BÁO: {w}")
    lines.append(f"\nTrả lời:\n{t.get('answer', '')}")
    return "\n".join(lines)


def format_candidates(rows: list[dict], limit: int = 40) -> str:
    """Bảng ứng viên: thứ hạng RRF, điểm rerank, trạng thái, tệp, vị trí."""
    out = [f"{'RRF':>4} {'rerank':>7}  {'trạng thái':<22} tệp / vị trí"]
    for r in rows[:limit]:
        rr = "-" if r.get("rerank") is None else f"{r['rerank']:.3f}"
        loc = " · ".join(x for x in (r.get("location"), r.get("section")) if x)
        out.append(f"{r.get('rrf_rank', 0):>4} {rr:>7}  {r.get('status', ''):<22} {r.get('file', '')}"
                   + (f"  [{loc}]" if loc else "") + f"  #{r.get('chunk')}")
    if len(rows) > limit:
        out.append(f"... và {len(rows) - limit} ứng viên khác")
    return "\n".join(out)
