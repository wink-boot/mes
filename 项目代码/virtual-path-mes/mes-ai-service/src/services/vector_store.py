"""Milvus 向量库封装 — 知识库文档分块向量的写入 / 检索 / 删除。

设计要点：
- **双模式**：
  * `server` —— 连接独立部署的 Milvus（配置 `milvus.uri`，如 http://localhost:19530）。
  * `lite`   —— 无法访问 Milvus 时，退化为 Milvus Lite 本地文件库
    （`milvus-lite` 包，数据落在 `milvus.lite_path`），API 完全一致。
  * `disabled` —— 两种方式均不可用时，知识库退化为 TF-IDF 检索，上传功能仍可用。
- 向量由 `embeddings.py` 生成（DeepSeek 未提供 embedding，默认走本地哈希向量）。
- 集合结构：
    id(VARCHAR primary) | doc_id | chunk_index | title | category | file_name | content | vector
- 检索用 COSINE 度量，过滤条件走 Milvus 标量过滤表达式。
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

COLLECTION_NAME = "mes_knowledge_chunks"

# 依赖检查：pymilvus 可选，缺失时整个向量库降级
try:
    from pymilvus import DataType, MilvusClient  # type: ignore

    PYMILVUS_AVAILABLE = True
except Exception:  # pragma: no cover - 环境缺包时降级
    MilvusClient = None  # type: ignore
    DataType = None  # type: ignore
    PYMILVUS_AVAILABLE = False


class VectorStore:
    """Milvus 向量库客户端（进程内单例使用）

    线程安全：MilvusClient 自身支持并发调用；本类只额外保护「首次建集合」。
    """

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        conf = (config or {}).get("milvus", {}) or {}
        self.uri: str = os.environ.get("MILVUS_URI", conf.get("uri", "http://localhost:19530"))
        self.token: Optional[str] = os.environ.get("MILVUS_TOKEN", conf.get("token") or None)
        self.db_name: str = os.environ.get("MILVUS_DB", conf.get("db", "default"))
        self.dimension: int = int(os.environ.get("MILVUS_DIM", conf.get("dimension", 512)))
        self.collection: str = conf.get("collection", COLLECTION_NAME)
        # Milvus 不可用时落到的本地目录（Milvus Lite）；相对路径按 mes-ai-service/ 解析
        base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        lite_path = os.environ.get("MILVUS_LITE_PATH") or conf.get("lite_path") or "data/milvus_lite.db"
        self.lite_path: str = lite_path if os.path.isabs(lite_path) else os.path.join(base_dir, lite_path)
        self.timeout: float = float(conf.get("timeout", 5))

        self._client: Any = None
        self._mode: str = "uninitialized"  # server | lite | disabled
        self._lock = threading.Lock()
        self._error: Optional[str] = None

    # ------------------------------------------------------------------ 初始化

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def available(self) -> bool:
        return self._mode in ("server", "lite")

    def _connect(self) -> Any:
        if not PYMILVUS_AVAILABLE:
            raise RuntimeError("pymilvus 未安装")
        client = MilvusClient(uri=self.uri, token=self.token, db_name=self.db_name,
                              timeout=self.timeout)
        # 轻量探活（Milvus Lite 走本地文件，无服务端连接）
        client.list_collections()
        return client

    def _connect_lite(self) -> Any:
        if not PYMILVUS_AVAILABLE:
            raise RuntimeError("pymilvus 未安装")
        try:
            import milvus_lite  # noqa: F401  仅用于确认可用
        except ImportError as exc:
            raise RuntimeError("milvus-lite 未安装，且无法连接 Milvus 服务端") from exc
        os.makedirs(os.path.dirname(os.path.abspath(self.lite_path)), exist_ok=True)
        return MilvusClient(uri=self.lite_path)

    def ensure_ready(self) -> bool:
        """懒初始化：先连服务端，失败再退 Milvus Lite，最终都失败则禁用"""
        if self._mode != "uninitialized":
            return self.available
        with self._lock:
            if self._mode != "uninitialized":
                return self.available
            try:
                client = self._connect()
                self._client, self._mode = client, "server"
                logger.info("Milvus 向量库已连接（服务端 %s）", self.uri)
            except Exception as exc:
                self._error = str(exc)
                logger.warning("Milvus 服务端不可用（%s），尝试 Milvus Lite…", exc)
                try:
                    client = self._connect_lite()
                    self._client, self._mode = client, "lite"
                    logger.info("Milvus 向量库已启用（Lite 本地库 %s）", self.lite_path)
                except Exception as lite_exc:
                    self._client, self._mode = None, "disabled"
                    self._error = f"server: {exc}; lite: {lite_exc}"
                    logger.warning("向量库不可用，知识库检索降级为 TF-IDF：%s", self._error)
                    return False
            try:
                self._ensure_collection()
            except Exception as exc:  # 建集合失败也降级，不影响上传
                logger.warning("向量库集合初始化失败：%s", exc)
                self._client, self._mode = None, "disabled"
                self._error = str(exc)
            return self.available

    def _ensure_collection(self) -> None:
        if self._client.has_collection(self.collection):
            return
        schema = self._client.create_schema(auto_id=False, enable_dynamic_field=False)
        schema.add_field("id", DataType.VARCHAR, is_primary=True, max_length=128)
        schema.add_field("doc_id", DataType.VARCHAR, max_length=64)
        schema.add_field("chunk_index", DataType.INT64)
        schema.add_field("title", DataType.VARCHAR, max_length=512)
        schema.add_field("category", DataType.VARCHAR, max_length=128)
        schema.add_field("file_name", DataType.VARCHAR, max_length=512)
        schema.add_field("content", DataType.VARCHAR, max_length=8192)
        schema.add_field("vector", DataType.FLOAT_VECTOR, dim=self.dimension)

        index = self._client.prepare_index_params()
        index.add_index(field_name="vector", index_type="AUTOINDEX", metric_type="COSINE")
        index.add_index(field_name="doc_id", index_type="INVERTED")
        self._client.create_collection(
            collection_name=self.collection,
            schema=schema,
            index_params=index,
        )
        logger.info("已创建 Milvus 集合 %s（dim=%d）", self.collection, self.dimension)

    # ------------------------------------------------------------------ 写入

    def upsert_chunks(self, chunks: List[Dict[str, Any]], vectors: List[List[float]]) -> int:
        """写入或覆盖一篇文档的分块向量"""
        if not self.ensure_ready():
            return 0
        rows = []
        for chunk, vec in zip(chunks, vectors):
            rows.append({
                "id": chunk["id"],
                "doc_id": chunk["doc_id"],
                "chunk_index": int(chunk["chunk_index"]),
                "title": (chunk.get("title") or "")[:500],
                "category": (chunk.get("category") or "")[:120],
                "file_name": (chunk.get("file_name") or "")[:500],
                "content": (chunk.get("content") or "")[:8000],
                "vector": vec,
            })
        if not rows:
            return 0
        self._client.upsert(collection_name=self.collection, data=rows)
        # 立即 flush，保证列表/检索能马上看到新数据（standalone 模式下开销可接受）
        try:
            self._client.flush(self.collection)
        except Exception:
            pass
        return len(rows)

    def delete_doc(self, doc_id: str) -> None:
        if not self.ensure_ready():
            return
        self._client.delete(collection_name=self.collection, filter=f'doc_id == "{_esc(doc_id)}"')

    # ------------------------------------------------------------------ 检索

    def search(self, vector: List[float], top_k: int = 5) -> List[Dict[str, Any]]:
        if not self.ensure_ready():
            return []
        try:
            hits = self._client.search(
                collection_name=self.collection,
                data=[vector],
                limit=top_k,
                output_fields=["doc_id", "title", "category", "file_name", "chunk_index", "content"],
            )
        except Exception as exc:
            logger.warning("Milvus 检索失败：%s", exc)
            return []
        results: List[Dict[str, Any]] = []
        for row in (hits[0] if hits else []):
            entity = row.get("entity", {}) if isinstance(row, dict) else {}
            results.append({
                "id": entity.get("doc_id") or row.get("id"),
                "title": entity.get("title", ""),
                "category": entity.get("category", ""),
                "file_name": entity.get("file_name", ""),
                "chunk_index": entity.get("chunk_index", 0),
                "content": entity.get("content", ""),
                "score": round(float(row.get("distance", 0.0)), 4),
            })
        return results

    def count(self) -> int:
        """当前有效分块数。

        注意不能用 get_collection_stats().row_count：Milvus 的统计含已被标记删除、
        尚未压缩的实体，删除文档后仍会偏高。count(*) 查询走的是有效数据。
        """
        if not self.ensure_ready():
            return 0
        try:
            result = self._client.query(
                self.collection, filter="", output_fields=["count(*)"]
            )
            if result:
                return int(result[0].get("count(*)", 0))
            return 0
        except Exception:
            return 0

    def status(self) -> Dict[str, Any]:
        self.ensure_ready()
        return {
            "available": self.available,
            "mode": self._mode,
            "uri": self.uri if self._mode == "server" else self.lite_path,
            "collection": self.collection,
            "dimension": self.dimension,
            "rows": self.count() if self.available else 0,
            "error": self._error,
        }


def _esc(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


vector_store = VectorStore()
