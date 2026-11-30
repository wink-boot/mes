"""知识库管理测试 — 分块 / 解析 / 向量化 / 上传删除链路

不依赖 MySQL 与 Milvus：文档仓库走 JSON 兜底，向量库用假实现替换。
"""

import json
from pathlib import Path

import pytest

from src.services import documents as doc_module
from src.services.embeddings import EmbeddingService, hash_embedding
from src.services.knowledge_base import KnowledgeBase
from src.services.vector_store import VectorStore


# ---------------------------------------------------------------- 分块


def test_chunk_text_short_document_single_chunk():
    assert doc_module.chunk_text("短文档内容") == ["短文档内容"]


def test_chunk_text_splits_long_document_with_overlap():
    text = "\n\n".join(f"第{i}段：" + "极片涂布工艺参数说明。" * 8 for i in range(12))
    chunks = doc_module.chunk_text(text, size=200, overlap=40)
    assert len(chunks) > 1
    assert all(len(c) <= 260 for c in chunks)


def test_chunk_text_empty():
    assert doc_module.chunk_text("   ") == []


# ---------------------------------------------------------------- 解析


def test_extract_text_markdown(tmp_path):
    path = tmp_path / "a.md"
    path.write_text("# 标题\n\n正文内容", encoding="utf-8")
    assert "正文内容" in doc_module.extract_text(path, ".md")


def test_extract_text_unsupported_raises(tmp_path):
    path = tmp_path / "a.bin"
    path.write_bytes(b"\x00\x01")
    with pytest.raises(ValueError):
        doc_module.extract_text(path, ".bin")


# ---------------------------------------------------------------- 向量化


def test_hash_embedding_is_deterministic_and_normalized():
    a = hash_embedding("涂布机烘箱温度", dim=128)
    b = hash_embedding("涂布机烘箱温度", dim=128)
    assert a == b
    assert len(a) == 128
    norm = sum(v * v for v in a) ** 0.5
    assert norm == pytest.approx(1.0, abs=1e-4)


def test_hash_embedding_similar_texts_closer():
    def cosine(x, y):
        return sum(i * j for i, j in zip(x, y))

    base = hash_embedding("涂布烘箱温度设定", dim=256)
    near = hash_embedding("涂布烘箱温度控制", dim=256)
    far = hash_embedding("库存物料盘点流程", dim=256)
    assert cosine(base, near) > cosine(base, far)


def test_embedding_service_falls_back_to_hash(monkeypatch):
    service = EmbeddingService(dimension=64)
    service.api_base = "http://127.0.0.1:1"
    service.api_key = "k"
    service.model = "m"
    vectors = service.embed(["测试文本"])
    assert len(vectors) == 1 and len(vectors[0]) == 64
    assert service.provider == "hash"


# ---------------------------------------------------------------- 上传 / 删除


class FakeVectorStore:
    """替身：记录写入内容，不做真实向量计算"""

    def __init__(self):
        self.rows = []
        self.available = True
        self.mode = "fake"

    def upsert_chunks(self, chunks, vectors):
        self.rows = list(chunks)
        return len(chunks)

    def delete_doc(self, doc_id):
        self.rows = [r for r in self.rows if r["doc_id"] != doc_id]

    def status(self):
        return {"available": True, "mode": "fake", "rows": len(self.rows),
                "collection": "c", "dimension": 512, "uri": "fake", "error": None}


@pytest.fixture()
def isolated_store(tmp_path, monkeypatch):
    monkeypatch.setattr(doc_module, "DATA_DIR", tmp_path)
    monkeypatch.setattr(doc_module, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(doc_module, "FALLBACK_JSON", tmp_path / "kb.json")
    fake = FakeVectorStore()
    monkeypatch.setattr(doc_module, "_get_conn", lambda: (_ for _ in ()).throw(RuntimeError("no mysql")))
    return fake, tmp_path


def test_save_upload_writes_metadata_and_vectors(isolated_store, monkeypatch):
    fake, tmp_path = isolated_store
    monkeypatch.setattr("src.services.vector_store.vector_store", fake)
    content = ("# 卷绕张力\n\n卷绕张力控制在 8 到 15 牛。\n\n" * 30).encode("utf-8")

    row = doc_module.save_upload("卷绕作业指导书.md", content, uploaded_by="tester", category="作业指导书")

    assert row["vector_state"] == "ready"
    assert row["chunk_count"] >= 1
    assert fake.rows and fake.rows[0]["file_name"] == "卷绕作业指导书.md"
    assert (tmp_path / "kb.json").exists()
    saved = json.loads((tmp_path / "kb.json").read_text(encoding="utf-8"))
    assert saved[0]["category"] == "作业指导书"


def test_save_upload_rejects_unsupported_extension(isolated_store):
    with pytest.raises(ValueError):
        doc_module.save_upload("virus.exe", b"MZ")


def test_delete_document_removes_row_and_vectors(isolated_store, monkeypatch):
    fake, _ = isolated_store
    monkeypatch.setattr("src.services.vector_store.vector_store", fake)
    row = doc_module.save_upload("手册.md", "# 手册\n\n内容".encode("utf-8"))
    assert doc_module.delete_document(row["id"]) is True
    assert fake.rows == []
    assert all(d.get("id") != row["id"] for d in doc_module.KnowledgeDocumentStore().list())
    assert doc_module.delete_document(row["id"]) is False


# ---------------------------------------------------------------- 检索融合


class _FakeKB(KnowledgeBase):
    def _vector_search(self, query, top_k=3):
        return [{"id": "up-1", "title": "上传文档", "category": "通用文档",
                 "content": "向量命中", "score": 0.9, "source": "milvus"}]

    def _tfidf_search(self, query, top_k=3):
        return [{"id": "doc-device-001", "title": "涂布机手册", "category": "设备手册",
                 "content": "关键词命中", "score": 5.0, "source": "builtin"}]

    def refresh_uploaded_documents(self):
        return 1


def test_search_fuses_vector_and_tfidf_hits():
    result = _FakeKB().search("烘箱温度", top_k=3)
    assert result["retriever"] == "milvus+tfidf"
    assert {r["id"] for r in result["results"]} == {"up-1", "doc-device-001"}
    # 展示分为归一化融合分，最高为 1.0
    assert result["results"][0]["score"] == 1.0
    assert all(0 <= r["score"] <= 1 for r in result["results"])


def test_vector_store_disabled_without_pymilvus(monkeypatch):
    monkeypatch.setattr("src.services.vector_store.PYMILVUS_AVAILABLE", False)
    store = VectorStore({"milvus": {"uri": "http://127.0.0.1:1"}})
    assert store.ensure_ready() is False
    assert store.available is False
    assert store.search([0.0] * 8) == []
    assert store.upsert_chunks([{"id": "x", "doc_id": "d", "chunk_index": 0,
                                 "content": "c"}], [[0.0] * 8]) == 0
