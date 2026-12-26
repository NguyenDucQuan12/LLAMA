"""
Kiểm thử các phần thêm đợt 4: giới hạn số câu SQL, ẩn câu SQL khi không ở chế độ
dev, tóm tắt hội thoại (chọn lượt cần tóm tắt), hết hạn lưu trữ, giữ máy thức,
và JSON của REST API. Không cần server nào (Qdrant, Strata, SQL Server).

Chạy:  .venv\\Scripts\\python -m pytest -q
"""

from datetime import datetime, timedelta

import pytest

from chatbot.config import settings
from chatbot.query.answer import (LIMIT_NOTICE, Answer, QAEngine, Source, format_sources_md, hide_sql,
                                sources_to_dicts, sql_note)
from chatbot.query.memory import SQL_NOTE_PREFIX, clean_answer
from chatbot.sql.db import QueryResult


def _sql_answer() -> Answer:
    ans = Answer(question="q", text="Có 3 lỗi [1].")
    ans.sources = [Source(sql=QueryResult("LabelHistTest", "SELECT COUNT(*) FROM Inspection.Issues",
                                          ["n"], [[3]]))]
    return ans


# --------------------------------------------------------------------------- #
# Ẩn câu SQL khi không ở chế độ dev
# --------------------------------------------------------------------------- #
def test_sources_hide_sql_unless_dev(monkeypatch):
    ans = _sql_answer()
    monkeypatch.setattr(settings, "dev_mode", False)
    md = format_sources_md(ans.sources)
    assert "LabelHistTest" in md and "SELECT" not in md
    assert "sql" not in sources_to_dicts(ans)[0]
    monkeypatch.setattr(settings, "dev_mode", True)
    assert "SELECT" in format_sources_md(ans.sources)
    assert sources_to_dicts(ans)[0]["sql"].startswith("SELECT")
    # Gọi tường minh luôn thắng cấu hình
    assert "SELECT" not in format_sources_md(ans.sources, show_sql=False)


def test_hide_sql_block():
    text = "Có 3 lỗi [1].\n\n```sql\nSELECT COUNT(*) FROM x\n```\nKết luận."
    out = hide_sql(text)
    assert "SELECT" not in out and "Có 3 lỗi" in out and "Kết luận" in out


# --------------------------------------------------------------------------- #
# Giới hạn số câu SQL cho một câu hỏi
# --------------------------------------------------------------------------- #
class _Call:
    def __init__(self, n):
        self.id, self.name, self.n = f"c{n}", "run_sql", n

    def args(self):
        return {"database": "LabelHistTest", "sql": f"SELECT {self.n}"}


def test_sql_query_limit(monkeypatch):
    import chatbot.sql.db as db
    ran = []
    monkeypatch.setattr(db, "run_query", lambda d, s: ran.append(s) or QueryResult(d, s, ["x"], [[1]]))
    monkeypatch.setattr(settings, "sql_max_queries", 5)
    eng = object.__new__(QAEngine)          # không khởi tạo Qdrant / LLM
    eng.sql_enabled = True
    ans = Answer(question="q")
    outs = [eng._exec_tool(_Call(i), ans, None) for i in range(1, 7)]
    assert len(ran) == 5 and ans.sql_queries == 5          # câu thứ 6 KHÔNG được chạy
    assert ans.sql_limit_hit and outs[-1].startswith("TỪ CHỐI")
    assert "5/5" in outs[4]                                   # câu thứ 5 được báo đã hết lượt


def test_limit_notice_not_kept_in_history():
    text = "Trạm ST-03 cao nhất [1]." + LIMIT_NOTICE.format(n=5)
    assert clean_answer(text, 1000) == "Trạm ST-03 cao nhất."


def test_sql_note():
    note = sql_note([{"database": "LabelHistTest", "sql": "SELECT\n  1"}])
    assert note.startswith(SQL_NOTE_PREFIX) and "CSDL LabelHistTest: SELECT 1" in note
    assert sql_note([]) == ""


# --------------------------------------------------------------------------- #
# Tóm tắt + hết hạn
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize("turns, done, keep, expect", [
    (10, 0, 10, None),        # đủ 10 lượt: chưa cần tóm tắt
    (11, 0, 10, (1, 1)),      # lượt 1 vừa rơi khỏi cửa sổ
    (13, 1, 10, (2, 3)),
    (13, 3, 10, None),
    (5, 0, 0, (1, 5)),        # MEMORY_MAX_TURNS=0: tóm tắt hết
])
def test_turns_to_summarize(turns, done, keep, expect):
    from chatbot.chat.summary import turns_to_summarize
    assert turns_to_summarize(turns, done, keep) == expect


def test_format_turns_marks_database():
    from chatbot.chat.summary import format_turns
    msgs = [{"turn": 1, "role": "user", "content": "Tỉ lệ NG tuần trước?"},
            {"turn": 1, "role": "assistant", "content": "ST-03 cao nhất [1].",
             "meta": {"sql": [{"database": "LabelHistTest", "sql": "SELECT 1"}]}}]
    out = format_turns(msgs)
    assert "(số liệu từ CSDL LabelHistTest)" in out and "[1]" not in out and "SELECT" not in out


def test_expires_at(monkeypatch):
    from chatbot.chat.store import expires_at
    created, last = datetime(2026, 12, 1), datetime(2026, 12, 10)
    conv = {"created_at": created, "last_activity_at": last}
    monkeypatch.setattr(settings, "chat_retention_days", 30)
    monkeypatch.setattr(settings, "chat_retention_from", "created")
    assert expires_at(conv) == created + timedelta(days=30)
    monkeypatch.setattr(settings, "chat_retention_from", "last_activity")
    assert expires_at(conv) == last + timedelta(days=30)
    monkeypatch.setattr(settings, "chat_retention_days", 0)
    assert expires_at(conv) is None


def test_bad_conversation_id():
    from chatbot.chat.store import ConversationNotFound, normalize_id
    with pytest.raises(ConversationNotFound):
        normalize_id("'; DROP TABLE x --")
    assert normalize_id("6F9619FF-8B86-D011-B42D-00C04FC964FF") == "6f9619ff-8b86-d011-b42d-00c04fc964ff"


# --------------------------------------------------------------------------- #
# Giữ máy thức + JSON API
# --------------------------------------------------------------------------- #
def test_keep_awake_refcount(monkeypatch):
    import sys

    from chatbot import power
    monkeypatch.setattr(settings, "keep_awake", "busy")
    with power.keep_awake():
        with power.keep_awake():          # lồng nhau vẫn an toàn
            if sys.platform == "win32":
                assert power.active()
        if sys.platform == "win32":
            assert power.active()
    assert not power.active()


def test_answer_json_hides_debug(monkeypatch):
    from chatbot.api.rest import answer_json
    ans = _sql_answer()
    monkeypatch.setattr(settings, "dev_mode", False)
    out = answer_json(ans)
    assert out["cited"] == [1] and "debug" not in out and "sql" not in out["sources"][0]
    assert out["sources"][0]["type"] == "database"


def test_message_json_strips_sql(monkeypatch):
    from chatbot.api.rest import message_json
    m = {"turn": 1, "role": "assistant", "content": "x", "created_at": datetime(2026, 12, 16, 9, 0),
         "meta": {"sources": [{"n": 1, "type": "database", "database": "A", "sql": "SELECT 1"}],
                  "sql": [{"database": "A", "sql": "SELECT 1"}]}}
    monkeypatch.setattr(settings, "dev_mode", False)
    out = message_json(m)
    assert "sql" not in out["sources"][0] and "debug" not in out and out["created_at"] == "2026-12-16T09:00:00"


def test_unavailable_database_not_retried(monkeypatch):
    """Lỗi kết nối/quyền vào CSDL: model được dặn KHÔNG thử lại (khác lỗi câu SQL)."""
    import chatbot.sql.db as db
    monkeypatch.setattr(db, "run_query", lambda d, s: QueryResult(d, s, error="Cannot execute as ...", unavailable=True))
    eng = object.__new__(QAEngine)
    eng.sql_enabled = True
    ans = Answer(question="q")
    out = eng._exec_tool(_Call(1), ans, None)
    assert "KHÔNG gọi run_sql vào CSDL này nữa" in out and ans.warnings and not ans.sources
