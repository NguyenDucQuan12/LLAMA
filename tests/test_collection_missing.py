"""
Test: Qdrant chưa có collection của model embedding đang cấu hình.

Tình huống thật (17/12/2026): máy hỏi đáp chạy API, Qdrant ở máy khác, nhưng Qdrant đó không có
collection "docs__qwen3-embedding-4b" -> trước đây API in "404 Not Found" khó hiểu.
Giờ phải:
  1. báo CollectionMissingError (HTTP 503) kèm tên các collection đang có;
  2. khi nạp, nếu sổ ghi đã ghi tệp cho collection đó (nạp vào Qdrant khác/cũ) thì
     xoá phần sổ đó để nạp lại tất cả, thay vì "bỏ qua" mọi tệp và để Qdrant rỗng.

Dùng Qdrant chế độ local trong thư mục tạm, không cần server nào.
"""

from __future__ import annotations

import pytest

from chatbot.config import settings
from chatbot.index import store as store_mod
from chatbot.index.store import CollectionMissingError, VectorStore
from chatbot.ingest import pipeline
from chatbot.ingest.scan import Registry


@pytest.fixture()
def tmp_env(tmp_path, monkeypatch):
    """Qdrant local + thư mục dữ liệu + Documents riêng trong thư mục tạm."""
    monkeypatch.setattr(settings, "qdrant_url", "")
    # Các đường dẫn là cached_property: ghi thẳng vào __dict__ của settings (monkeypatch tự trả lại)
    monkeypatch.setitem(settings.__dict__, "qdrant_local_path", tmp_path / "qdrant")
    monkeypatch.setitem(settings.__dict__, "data_path", tmp_path / "data")
    monkeypatch.setitem(settings.__dict__, "docs_path", tmp_path / "Documents")
    (tmp_path / "data").mkdir()
    (tmp_path / "Documents" / "PhongA").mkdir(parents=True)
    from openpyxl import Workbook        # chatbot chỉ nạp pdf/docx/xlsx -> tạo một tệp Excel nhỏ
    wb = Workbook()
    wb.active.append(["Mã", "Tên"])
    wb.active.append(["A1", "Nội dung thử"])
    wb.save(tmp_path / "Documents" / "PhongA" / "a.xlsx")
    return tmp_path


def test_search_missing_collection_gives_clear_error(tmp_env):
    vs = VectorStore()
    vs.client.create_collection("docs__model-khac", vectors_config={})   # collection của "máy khác"
    with pytest.raises(CollectionMissingError) as ei:
        vs.hybrid_search([0.1] * 4, "câu hỏi", 5)
    msg = str(ei.value)
    assert vs.collection in msg and "docs__model-khac" in msg
    assert ei.value.status == 503
    vs.client.close()


class FakeEmbedder:
    dim = 4

    def embed_documents(self, texts):
        return [[0.1, 0.2, 0.3, 0.4] for _ in texts]


def test_ingest_reloads_when_registry_is_stale(tmp_env, monkeypatch):
    # Qdrant local chỉ cho MỘT kết nối mở thư mục -> mọi lần nạp dùng chung một VectorStore
    vs = VectorStore()
    monkeypatch.setattr(pipeline, "VectorStore", lambda: vs)
    monkeypatch.setattr(pipeline, "EmbedderClient", FakeEmbedder)
    monkeypatch.setattr(pipeline, "save_chunks_json", lambda *a, **k: None)
    try:
        # Lần 1: nạp bình thường
        r1 = pipeline.run_ingest()
        assert len(r1.added) == 1 and vs.count() > 0

        # Giả lập "đổi sang Qdrant khác": collection không còn, sổ ghi vẫn ghi tệp đã nạp
        vs.drop()
        assert Registry(settings.registry_path).known(settings.collection_name)

        # Lần 2: trước đây mọi tệp bị "bỏ qua" (hash trùng) -> Qdrant rỗng. Giờ phải nạp lại.
        r2 = pipeline.run_ingest()
        assert len(r2.added) == 1 and r2.skipped == 0
        assert vs.count() > 0

        # Lần 3: collection đã có -> tệp không đổi được bỏ qua như cũ
        r3 = pipeline.run_ingest()
        assert r3.skipped == 1 and not r3.added
    finally:
        vs.client.close()


def test_store_module_exports_error():
    assert issubclass(store_mod.CollectionMissingError, RuntimeError)
