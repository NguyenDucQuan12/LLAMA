"""
Kiểm thử các phần mới: lớp bảo vệ SQL, bộ nhớ hội thoại, mốc ngày, trích dẫn có
nguồn SQL, đo nhiễu OCR. Không cần server nào (Qdrant, Strata, SQL Server).

Chạy:  .venv\\Scripts\\python -m pytest -q
"""

from datetime import datetime

import pytest

from chatbot.sql.guard import SqlRejected, check_select

EXCLUDED = {"dbo.users", "dbo.authsessions"}


# --------------------------------------------------------------------------- #
# Lớp bảo vệ SQL
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("sql", [
    "SELECT TOP 5 station, COUNT(*) n FROM Inspection.Records GROUP BY station ORDER BY n DESC",
    "WITH x AS (SELECT station FROM Inspection.Records) SELECT station, COUNT(*) FROM x GROUP BY station;",
    "SELECT a FROM dbo.t1 UNION ALL SELECT b FROM dbo.t2",
    "SELECT * FROM dbo.Machine WITH (NOLOCK)",
    "SELECT * FROM TestDb.dbo.Machine",          # cùng CSDL đang chạy -> được phép
])
def test_guard_allows_select(sql):
    r = check_select(sql, "TestDb", EXCLUDED)
    assert r.tables


@pytest.mark.parametrize("sql, why", [
    ("DELETE FROM dbo.Machine", "SELECT"),
    ("UPDATE dbo.Machine SET Area = 'x'", "SELECT"),
    ("INSERT INTO dbo.Machine (MachineCode) VALUES ('x')", "SELECT"),
    ("SELECT * INTO dbo.copy FROM dbo.Machine", "INTO"),
    ("SELECT 1; DROP TABLE dbo.Machine", "MỘT"),
    ("EXEC sp_who", "sp_who"),
    ("TRUNCATE TABLE dbo.Machine", "SELECT"),
    ("SELECT * FROM dbo.Users", "ẩn"),
    ("SELECT * FROM users", "ẩn"),                # thiếu schema -> mặc định dbo
    ("SELECT * FROM OtherDb.dbo.Machine", "CSDL khác"),
    ("SELECT * FROM sys.sql_logins", "sys"),
    ("SELECT * FROM OPENROWSET('SQLNCLI', 'x', 'select 1')", "OPENROWSET"),
    ("WAITFOR DELAY '00:00:10'", "WAITFOR"),
    ("", "rỗng"),
])
def test_guard_rejects(sql, why):
    with pytest.raises(SqlRejected) as e:
        check_select(sql, "TestDb", EXCLUDED)
    assert why.lower() in str(e.value).lower()


# --------------------------------------------------------------------------- #
# Bộ nhớ hội thoại
# --------------------------------------------------------------------------- #
def test_text_of_formats():
    from chatbot.query.memory import text_of
    assert text_of("abc") == "abc"
    assert text_of([{"type": "text", "text": "a"}, {"type": "image_url", "image_url": {}}, {"type": "text", "text": "b"}]) == "a b"
    assert text_of({"text": "x"}) == "x"
    assert text_of(None) == ""


def test_clean_answer_strips_sources_and_citations():
    from chatbot.query.memory import clean_answer
    t = "Anh Quân OT 22.5 giờ [1][2].\n\n---\n**Nguồn:**\n\n**[1]** OT Plan.xlsx"
    assert clean_answer(t, 1000) == "Anh Quân OT 22.5 giờ."
    assert clean_answer("x" * 50, 10).endswith("…")


def test_trim_history_keeps_last_turns():
    from chatbot.query.memory import trim_history
    msgs = [{"role": "system", "content": "hệ thống"}]
    for i in range(5):
        msgs += [{"role": "user", "content": f"hỏi {i}"}, {"role": "assistant", "content": f"đáp {i} [1]"}]
    h = trim_history(msgs, max_turns=2, max_answer_chars=100)
    assert [m["content"] for m in h] == ["hỏi 3", "đáp 3", "hỏi 4", "đáp 4"]
    assert trim_history(msgs, max_turns=0) == []


def test_trim_history_skips_errors_and_dangling_user():
    from chatbot.query.memory import trim_history
    msgs = [{"role": "user", "content": "q1"}, {"role": "assistant", "content": "Lỗi: ConnectError"},
            {"role": "user", "content": "q2"}, {"role": "assistant", "content": "a2"},
            {"role": "user", "content": "q3 chưa có trả lời"}]
    h = trim_history(msgs, max_turns=5, max_answer_chars=100)
    # q1 không có trả lời hợp lệ -> bị q2 thay; q3 lơ lửng cuối -> bỏ
    assert [m["content"] for m in h] == ["q2", "a2"]


# --------------------------------------------------------------------------- #
# Mốc ngày cho model
# --------------------------------------------------------------------------- #
def test_today_text_anchors():
    from chatbot.query.answer import today_text
    t = today_text(datetime(2026, 12, 16, 10, 0))   # thứ Tư
    assert "thứ Tư" in t
    assert "tuần này = từ thứ Hai 2026-12-14" in t
    assert "tuần trước = 2026-12-07 đến 2026-12-13" in t
    assert "tháng trước = 2026-11-01 đến 2026-11-30" in t
    assert "2026-01-01" in today_text(datetime(2026, 1, 1))


# --------------------------------------------------------------------------- #
# Trích dẫn khi có cả nguồn tài liệu lẫn nguồn SQL
# --------------------------------------------------------------------------- #
def _hit(name="a.pdf"):
    from chatbot.query.retrieve import Hit
    from chatbot.schema import Chunk
    c = Chunk(doc_id="d", chunk_index=0, text="t", file_name=name, file_path=f"X/{name}", file_type="pdf",
              department="X", folder="X")
    return Hit(chunk=c, fusion_score=0.1, rerank_score=0.9)


def test_citations_with_sql_source():
    from chatbot.query.answer import Answer, Source, check_citations, format_sources_md
    from chatbot.sql.db import QueryResult
    res = QueryResult(database="LabelHistTest", sql="SELECT 1", columns=["n"], rows=[[1]])
    ans = Answer("q", "Theo tài liệu [1] và dữ liệu [2].", sources=[Source(hit=_hit()), Source(sql=res)])
    check_citations(ans)
    assert ans.warnings == []
    assert [h.chunk.file_name for h in ans.cited_hits] == ["a.pdf"]
    md = format_sources_md(ans.sources, ans.cited)
    assert "[2]** Dữ liệu từ CSDL `LabelHistTest`" in md and "a.pdf" in md
    ans2 = Answer("q", "Sai [3].", sources=[Source(hit=_hit())])
    check_citations(ans2)
    assert any("không tồn tại" in w for w in ans2.warnings)


def test_query_result_text():
    from chatbot.sql.db import QueryResult
    r = QueryResult(database="D", sql="s", columns=["a", "b"], rows=[[1, None], [b"\x00\x01", 2.5]], truncated=True)
    t = r.as_text()
    assert "a | b" in t and "NULL" in t and "nhị phân 2 byte" in t and "CHỈ HIỂN THỊ" in t
    assert QueryResult(database="D", sql="s", error="sai").as_text().startswith("LỖI")


# --------------------------------------------------------------------------- #
# Đo nhiễu OCR
# --------------------------------------------------------------------------- #
def test_noise_ratio():
    from chatbot.dev.chunks import noise_ratio
    assert noise_ratio("Áp suất khí nén phải đạt 0.4~0.6 MPa trước khi vận hành") < 0.15
    assert noise_ratio("đ m b o | ~~ ;; ., ., 'l ¦ ¦ ¦ i") > 0.5


def test_trim_history_keeps_sql_note_first():
    from chatbot.query.memory import trim_history
    msgs = [{"role": "user", "content": "q"},
            {"role": "assistant", "content": "x" * 3000 + " [1]", "note": "(Số liệu lấy bằng run_sql – CSDL A: SELECT 1)"}]
    h = trim_history(msgs, max_turns=3, max_answer_chars=100)
    # Chú thích SQL đứng đầu, không bị cắt; phần trả lời bị cắt còn 100 ký tự
    assert h[1]["content"].startswith("(Số liệu lấy bằng run_sql")
    assert len(h[1]["content"]) < 200


def test_format_history_puts_sql_note_after_answer():
    from chatbot.query.memory import SQL_NOTE_PREFIX, format_history
    h = [{"role": "user", "content": "Trạm nào NG cao nhất?"},
         {"role": "assistant", "content": f"{SQL_NOTE_PREFIX} – CSDL A: SELECT {'x, ' * 300}1)\nTrạm ST-03 cao nhất."}]
    out = format_history(h, answer_chars=600)
    assert out.index("ST-03") < out.index(SQL_NOTE_PREFIX)
