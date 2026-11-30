"""文本向量化 — 供知识库写入 Milvus / 语义检索使用。

DeepSeek 目前不提供 embedding 接口，因此本服务默认使用**本地哈希向量**
（character n-gram hashing + L2 归一化，兼容中文，无需联网与额外模型）：
- 稳定：同一段文本永远得到同一向量，可复现
- 轻量：纯 numpy 实现，无 torch
- 够用：与 TF-IDF 关键词检索互补，Milvus 负责分块级近邻召回

如需更高语义精度，设置环境变量 `EMBEDDING_API_BASE` + `EMBEDDING_API_KEY`
+ `EMBEDDING_MODEL` 即可切换到 OpenAI 兼容的 embedding 接口，
接口不可用时自动回退到本地哈希向量。
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from typing import List, Optional

logger = logging.getLogger(__name__)

try:
    import numpy as np

    NUMPY_AVAILABLE = True
except ImportError:  # pragma: no cover
    np = None  # type: ignore
    NUMPY_AVAILABLE = False

DEFAULT_DIM = 512

_TOKEN_RE = re.compile(r"[a-z0-9]+|[一-鿿]")


def _tokens(text: str) -> List[str]:
    """英文/数字按词、中文单字切分；中文额外补双字组合以保留局部语义"""
    lowered = (text or "").lower()
    raw = _TOKEN_RE.findall(lowered)
    cjk = [t for t in raw if len(t) == 1 and "一" <= t <= "鿿"]
    bigrams = [cjk[i] + cjk[i + 1] for i in range(len(cjk) - 1)]
    return raw + bigrams


def hash_embedding(text: str, dim: int = DEFAULT_DIM) -> List[float]:
    """特征哈希向量：每个 token 映射到 [0, dim) 的桶，带符号以降低碰撞偏差"""
    vec = np.zeros(dim, dtype=np.float32)
    for token in _tokens(text):
        digest = hashlib.md5(token.encode("utf-8")).digest()
        bucket = int.from_bytes(digest[:4], "little") % dim
        sign = 1.0 if digest[4] % 2 == 0 else -1.0
        vec[bucket] += sign
    norm = float(np.linalg.norm(vec))
    if norm > 0:
        vec /= norm
    return vec.tolist()


class EmbeddingService:
    """向量化服务：优先远程 embedding 接口，失败回退本地哈希向量"""

    def __init__(self, dimension: int = DEFAULT_DIM):
        self.dimension = dimension
        self.api_base = os.environ.get("EMBEDDING_API_BASE", "").rstrip("/")
        self.api_key = os.environ.get("EMBEDDING_API_KEY", "")
        self.model = os.environ.get("EMBEDDING_MODEL", "")
        self._remote_ok: Optional[bool] = None

    @property
    def provider(self) -> str:
        return "remote" if self._remote_ok else "hash"

    def embed(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []
        if self.api_base and self.api_key and self.model and self._remote_ok is not False:
            try:
                vectors = self._embed_remote(texts)
                self._remote_ok = True
                return vectors
            except Exception as exc:
                logger.warning("远程 embedding 不可用，回退本地哈希向量：%s", exc)
                self._remote_ok = False
        return [hash_embedding(t, self.dimension) for t in texts]

    def embed_one(self, text: str) -> List[float]:
        return self.embed([text])[0]

    def _embed_remote(self, texts: List[str]) -> List[List[float]]:
        import httpx

        resp = httpx.post(
            f"{self.api_base}/embeddings",
            headers={"Authorization": f"Bearer {self.api_key}"},
            json={"model": self.model, "input": texts},
            timeout=30.0,
            trust_env=False,
        )
        resp.raise_for_status()
        data = resp.json().get("data", [])
        vectors = [item["embedding"] for item in data]
        if len(vectors) != len(texts):
            raise ValueError("embedding 返回数量与输入不一致")
        dim = len(vectors[0])
        if dim != self.dimension:
            # 维度与 Milvus 集合不一致时无法写入，视作失败
            raise ValueError(f"embedding 维度 {dim} 与配置 {self.dimension} 不一致")
        return vectors


embedding_service = EmbeddingService()
