"""Địa chỉ server embedding/rerank: kiểu mới (EMBED_URL...) và kiểu cũ (EMBED_TARGET + LOCAL_/REMOTE_*).

Mỗi server khai báo riêng; biến kiểu mới để trống thì lấy theo kiểu cũ, để .env cũ không hỏng.
"""
from chatbot.config import Settings


def make(**env) -> Settings:
    # _env_file=None: không đọc .env thật của máy, chỉ dùng giá trị truyền vào
    return Settings(_env_file=None, **env)


def test_new_style_each_server_independent(monkeypatch):
    monkeypatch.setenv("EMBED_URL", "http://172.16.34.102:8001/v1")
    monkeypatch.setenv("EMBED_MODEL", "Qwen3-Embedding-4B")
    monkeypatch.setenv("RERANK_URL", "http://127.0.0.1:8002/v1")
    monkeypatch.setenv("RERANK_MODEL", "Qwen3-Reranker-4B")
    s = make()
    assert s.embed_url == "http://172.16.34.102:8001/v1"
    assert s.rerank_url == "http://127.0.0.1:8002/v1"
    assert s.rerank_model == "Qwen3-Reranker-4B"
    assert s.collection_name == "docs__qwen3-embedding-4b"
    assert s.legacy_server_vars == []
    assert s.where(s.embed_url) == "máy 172.16.34.102"
    assert s.where(s.rerank_url) == "cùng máy chatbot"
    assert "kiểu cũ" not in s.describe()


def test_legacy_target_still_works(monkeypatch):
    for k in ("EMBED_URL", "EMBED_MODEL", "RERANK_URL", "RERANK_MODEL"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("EMBED_TARGET", "remote")
    monkeypatch.setenv("REMOTE_EMBED_URL", "http://10.0.0.5:8001/v1")
    s = make()
    assert s.embed_url == "http://10.0.0.5:8001/v1"
    assert s.embed_model == "Qwen3-Embedding-4B"
    assert len(s.legacy_server_vars) == 4
    assert "kiểu cũ" in s.describe()


def test_mixed_new_overrides_only_its_own_variable(monkeypatch):
    for k in ("EMBED_MODEL", "RERANK_URL", "RERANK_MODEL", "EMBED_TARGET"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("EMBED_URL", "http://172.16.34.102:8001/v1")
    s = make()
    assert s.embed_url == "http://172.16.34.102:8001/v1"   # kiểu mới
    assert s.rerank_url == "http://127.0.0.1:8002/v1"      # kiểu cũ, EMBED_TARGET=local mặc định
    assert s.legacy_server_vars == ["EMBED_MODEL", "RERANK_URL", "RERANK_MODEL"]
