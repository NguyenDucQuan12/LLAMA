"""
Test: nạp mã nguồn (ingest/code.py) – chia đoạn theo định nghĩa, che bí mật, lọc tệp, tìm theo CamelCase.
"""

from __future__ import annotations

import pytest

from chatbot.config import settings
from chatbot.index.bm25 import tokenize
from chatbot.ingest import code
from chatbot.ingest.scan import SourceFile, iter_source_files, make_doc_id


@pytest.fixture()
def code_on(monkeypatch):
    monkeypatch.setattr(settings, "code_enabled", True)
    monkeypatch.setattr(settings, "code_max_chars", 600)


def _src(root, rel: str, content: str) -> SourceFile:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(content, encoding="utf-8")
    return SourceFile(path=p, rel_path=rel, doc_id=make_doc_id(rel))


PY = '''import os


class DocumentWorker:
    """Giữ tiến trình con."""

    def __init__(self, name):
        self.name = name
''' + "".join(f'''
    @staticmethod
    def method_{i}(x):
        # tính toán {i}
        total = x * {i}
        return total + {i}
''' for i in range(12))


def test_code_chunks_cut_at_definitions_and_keep_indent(tmp_path, code_on):
    chunks = code.convert_code(_src(tmp_path, "Source Code/App/worker.py", PY), "h")
    assert len(chunks) > 1
    for c in chunks:
        assert len(c.text) < 600 + 300                         # header + đoạn <= CODE_MAX_CHARS
        assert c.file_type == "py" and c.location.startswith("dòng ")
        assert c.department == "Source Code"
    later = chunks[1:]
    # Đoạn sau bắt đầu bằng decorator của một method (cắt trước định nghĩa, kéo decorator theo)
    assert all(c.text.split("\n", 2)[2].lstrip().startswith("@staticmethod") for c in later
               if c.text.count("\n") >= 2)
    # Đoạn nằm trong lớp biết mình thuộc lớp nào; thụt lề được giữ nguyên
    assert later[0].section_path == "class DocumentWorker"
    assert "trong: class DocumentWorker" in later[0].text
    assert "\n    def method_" in later[0].text
    # Khoảng dòng liền nhau, không mất dòng nào
    first, last = chunks[0].lines.split("-"), chunks[-1].lines.split("-")
    assert first[0] == "1" and int(last[1]) == len(PY.rstrip("\n").split("\n"))


def test_markdown_split_by_headings(tmp_path, code_on):
    md = "# Dự án A\n\n" + "".join(f"## Mục {i}\n\n" + ("Nội dung dài. " * 30) + "\n\n" for i in range(5))
    chunks = code.convert_code(_src(tmp_path, "Source Code/App/README.md", md), "h")
    assert len(chunks) > 1
    assert chunks[1].text.split("\n")[2].startswith("## Mục")     # dòng 0: ngữ cảnh, 1: "Mục: ..."
    assert chunks[1].section_path == "# Dự án A"


def test_markdown_hash_comment_in_code_fence_is_not_heading():
    lines = ["# Tiêu đề", "```bash", "# chú thích bash", "```", "## Mục con"]
    assert code._marks(lines, markdown=True) == [1, 0, 0, 0, 2]


def test_redact_secrets():
    src = '\n'.join([
        'API_KEY = "sk-123456"',
        'password: str = "abc"',
        'conn = "Server=.;Database=X;User Id=sa;Password=Sup3r;"',
        'password = settings.sql_password',          # không phải giá trị thật -> giữ
        'max_tokens = 512',                           # "tokens" không phải bí mật -> giữ
        'tokenizer = "Qwen/Qwen3"',                    # giữ
        'empty_secret = ""',                           # rỗng -> giữ
    ])
    out = code.redact_secrets(src)
    assert "sk-123456" not in out and 'API_KEY = "***"' in out
    assert 'password: str = "***"' in out
    assert "Sup3r" not in out and "Password=***;" in out and "Server=.;Database=X" in out
    assert "password = settings.sql_password" in out
    assert "max_tokens = 512" in out and 'tokenizer = "Qwen/Qwen3"' in out
    assert 'empty_secret = ""' in out


def test_redact_config_plain_values():
    out = code.redact_secrets("db:\n  host: srv\n  password: abc123\n  max_tokens: 10\n", config_like=True)
    assert "abc123" not in out and "password: ***" in out and "max_tokens: 10" in out


def test_scan_filters_code_files(tmp_path, monkeypatch):
    for rel in ("A/doc.docx", "Code/App/main.py", "Code/App/node_modules/x/index.js", "Code/App/bin/Debug/a.json",
                "Code/App/app.min.js", "Code/App/client_secret.json", "Code/App/.env", "Code/App/Form1.Designer.cs"):
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"x")
    monkeypatch.setattr(settings, "code_enabled", False)
    assert [f.rel_path for f in iter_source_files(tmp_path)] == ["A/doc.docx"]
    monkeypatch.setattr(settings, "code_enabled", True)
    assert sorted(f.rel_path for f in iter_source_files(tmp_path)) == ["A/doc.docx", "Code/App/main.py"]


def test_binary_and_minified_skipped(tmp_path, code_on):
    p = tmp_path / "a.js"
    p.write_bytes(b"\x00\x01binary")
    assert code.convert_code(SourceFile(path=p, rel_path="a.js", doc_id="x"), "h") == []
    assert code.convert_code(_src(tmp_path, "b.js", "var a=1;" * 200), "h") == []


def test_bm25_splits_camel_case():
    toks = tokenize("class DocumentWorker: getUserById")
    assert {"documentworker", "document", "worker", "getuserbyid", "user", "by", "id"} <= set(toks)
    assert "worker" in tokenize("worker")
