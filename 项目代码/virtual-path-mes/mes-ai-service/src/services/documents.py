"""知识库文档管理 — 上传文件的解析、分块、持久化与检索编排。

存储设计（与对话历史一致，MySQL 优先）：
- 元数据表 `ai_kb_documents`：文件名、标题、分类、大小、字符数、分块数、上传人、上传时间、状态
- 原文：`data/knowledge_uploads/{doc_id}_{安全文件名}`（默认路径，可用 KB_UPLOAD_DIR 覆盖）
- 向量：Milvus（`vector_store.py`），TF-IDF 检索作为兜底（`knowledge_base.py`）

MySQL 不可用时降级到 `data/kb_documents.json`，保证页面仍可上传与查看列表。
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import pymysql
import pymysql.cursors

logger = logging.getLogger(__name__)

_BASE_DIR = Path(__file__).resolve().parent.parent.parent  # mes-ai-service/
DATA_DIR = Path(os.environ.get("KB_DATA_DIR", str(_BASE_DIR / "data")))
UPLOAD_DIR = Path(os.environ.get("KB_UPLOAD_DIR", str(DATA_DIR / "knowledge_uploads")))
FALLBACK_JSON = DATA_DIR / "kb_documents.json"

MAX_FILE_BYTES = int(os.environ.get("KB_MAX_FILE_MB", "20")) * 1024 * 1024
ALLOWED_EXTENSIONS = {".txt", ".md", ".markdown", ".json", ".csv", ".pdf", ".docx"}

CHUNK_SIZE = int(os.environ.get("KB_CHUNK_SIZE", "600"))
CHUNK_OVERLAP = int(os.environ.get("KB_CHUNK_OVERLAP", "80"))


# ---------------------------------------------------------------- MySQL 连接

def _db_config() -> Dict[str, Any]:
    import yaml

    cfg_path = _BASE_DIR / "config.yaml"
    db = {}
    try:
        with open(cfg_path, "r", encoding="utf-8") as f:
            db = (yaml.safe_load(f) or {}).get("database", {}) or {}
    except Exception:
        pass
    return {
        "host": os.getenv("MYSQL_HOST", db.get("host", "localhost")),
        "port": int(os.getenv("MYSQL_PORT", db.get("port", 3306))),
        "user": os.getenv("MYSQL_USERNAME", db.get("username", "root")),
        "password": os.getenv("MYSQL_PASSWORD", db.get("password", "123455")),
        "database": os.getenv("MYSQL_DATABASE", db.get("database", "mes_db")),
        "charset": "utf8mb4",
        "cursorclass": pymysql.cursors.DictCursor,
        "autocommit": True,
        "connect_timeout": 5,
    }


def _get_conn() -> pymysql.Connection:
    return pymysql.connect(**_db_config())


def init_db() -> None:
    """建表（幂等）；MySQL 不可用时只告警，页面降级到 JSON 存储"""
    try:
        conn = _get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS `ai_kb_documents` (
                        `id` varchar(36) NOT NULL COMMENT '文档ID(UUID)',
                        `file_name` varchar(255) NOT NULL COMMENT '原始文件名',
                        `title` varchar(255) NOT NULL COMMENT '文档标题',
                        `category` varchar(64) NOT NULL DEFAULT '通用文档' COMMENT '知识分类',
                        `file_ext` varchar(16) NOT NULL DEFAULT '' COMMENT '扩展名',
                        `file_size` bigint NOT NULL DEFAULT 0 COMMENT '文件字节数',
                        `char_count` int NOT NULL DEFAULT 0 COMMENT '正文字符数',
                        `chunk_count` int NOT NULL DEFAULT 0 COMMENT '向量分块数',
                        `storage_path` varchar(512) NOT NULL DEFAULT '' COMMENT '原文存储路径',
                        `vector_state` varchar(16) NOT NULL DEFAULT 'pending' COMMENT '向量状态: ready/pending/failed',
                        `summary` text DEFAULT NULL COMMENT '正文摘要(前200字)',
                        `uploaded_by` varchar(64) NOT NULL DEFAULT 'default' COMMENT '上传人',
                        `create_time` datetime DEFAULT CURRENT_TIMESTAMP COMMENT '上传时间',
                        `deleted` int NOT NULL DEFAULT 0 COMMENT '逻辑删除',
                        PRIMARY KEY (`id`),
                        KEY `idx_create_time` (`create_time`),
                        KEY `idx_deleted` (`deleted`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                      COMMENT='知识库文档'
                """)
        finally:
            conn.close()
        init_image_table()
    except Exception as exc:
        logger.warning("知识库文档表初始化失败，降级为本地 JSON 存储：%s", exc)


def db_available() -> bool:
    try:
        conn = _get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
            return True
        finally:
            conn.close()
    except Exception:
        return False


# ---------------------------------------------------------------- 文本解析

def _safe_name(name: str) -> str:
    name = os.path.basename(name or "document")
    name = re.sub(r"[\\/:*?\"<>|\r\n\t]", "_", name).strip() or "document"
    return name[:180]


def extract_text(path: Path, ext: str) -> str:
    """按扩展名解析正文；不支持的类型抛 ValueError"""
    if ext in {".txt", ".md", ".markdown", ".csv", ".json"}:
        for encoding in ("utf-8-sig", "utf-8", "gbk"):
            try:
                return path.read_text(encoding=encoding)
            except UnicodeDecodeError:
                continue
        return path.read_text(encoding="utf-8", errors="ignore")

    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as exc:  # pragma: no cover
            raise ValueError("服务端未安装 pypdf，暂不支持 PDF 解析") from exc
        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages)

    if ext == ".docx":
        try:
            import docx  # python-docx
        except ImportError as exc:  # pragma: no cover
            raise ValueError("服务端未安装 python-docx，暂不支持 DOCX 解析") from exc
        document = docx.Document(str(path))
        parts = [p.text for p in document.paragraphs]
        for table in document.tables:
            for row in table.rows:
                parts.append(" | ".join(cell.text.strip() for cell in row.cells))
        return "\n".join(parts)

    raise ValueError(f"不支持的文件类型：{ext}")


# ---------------------------------------------------------------- 图片落库

IMAGES_DIR = Path(os.environ.get("KB_IMAGE_DIR", str(DATA_DIR / "knowledge_images")))


def init_image_table() -> None:
    """手册图片索引表 —— 上传时随正文一起抽取，供 search_manual_images 检索"""
    try:
        conn = _get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS `ai_kb_images` (
                        `id` varchar(64) NOT NULL COMMENT '图片ID',
                        `doc_id` varchar(36) NOT NULL DEFAULT '' COMMENT '所属文档ID',
                        `doc_title` varchar(255) NOT NULL DEFAULT '' COMMENT '所属文档标题',
                        `category` varchar(64) NOT NULL DEFAULT '' COMMENT '知识分类',
                        `page` int DEFAULT NULL COMMENT '页码',
                        `image_index` int NOT NULL DEFAULT 0 COMMENT '页内序号',
                        `storage_path` varchar(512) NOT NULL DEFAULT '' COMMENT '图片文件路径',
                        `caption` text COMMENT '图片说明(图注/上下文)',
                        `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
                        PRIMARY KEY (`id`),
                        KEY `idx_img_doc` (`doc_id`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
                      COMMENT='手册图片索引'
                """)
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("手册图片表初始化失败（图片检索降级）：%s", exc)


def extract_pdf_images(path: Path, doc_id: str, doc_title: str, category: str) -> List[Dict[str, Any]]:
    """从 PDF 中抽取内嵌图片并落盘，返回索引记录

    pypdf 只能取出图片原始二进制；图片说明用所在页的正文前 200 字充任，
    这样「涂布机烘箱结构图」这类查询可以通过页面正文命中图片。
    """
    try:
        from pypdf import PdfReader
    except ImportError:
        return []

    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        logger.warning("PDF 图片抽取失败 %s：%s", path.name, exc)
        return []

    IMAGES_DIR.mkdir(parents=True, exist_ok=True)
    rows: List[Dict[str, Any]] = []
    for page_no, page in enumerate(reader.pages, start=1):
        try:
            images = list(page.images)
        except Exception:
            continue
        try:
            page_text = (page.extract_text() or "").strip()[:200]
        except Exception:
            page_text = ""
        for idx, image in enumerate(images):
            try:
                suffix = Path(getattr(image, "name", "") or "").suffix or ".png"
                target = IMAGES_DIR / f"{doc_id}-p{page_no}-{idx}{suffix}"
                with open(target, "wb") as fh:
                    fh.write(image.data)
            except Exception as exc:
                logger.debug("图片 %s 第 %s 页第 %s 张保存失败：%s", path.name, page_no, idx, exc)
                continue
            rows.append({
                "id": f"{doc_id}-img-{page_no}-{idx}",
                "doc_id": doc_id,
                "doc_title": doc_title,
                "category": category,
                "page": page_no,
                "image_index": idx,
                "storage_path": str(target),
                "caption": page_text,
            })
    return rows


def save_images(rows: List[Dict[str, Any]]) -> int:
    """写入图片索引；MySQL 不可用时回写 JSON，与文档元数据同源降级"""
    if not rows:
        return 0
    try:
        conn = _get_conn()
        try:
            with conn.cursor() as cur:
                for row in rows:
                    cur.execute(
                        """INSERT INTO ai_kb_images
                           (id, doc_id, doc_title, category, page, image_index,
                            storage_path, caption)
                           VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                           ON DUPLICATE KEY UPDATE caption = VALUES(caption)""",
                        (row["id"], row["doc_id"], row["doc_title"], row["category"],
                         row["page"], row["image_index"], row["storage_path"], row["caption"]),
                    )
            conn.commit()
        finally:
            conn.close()
        return len(rows)
    except Exception as exc:
        logger.warning("图片索引写入 MySQL 失败，改存 JSON：%s", exc)
        fallback = DATA_DIR / "kb_images.json"
        existing = []
        if fallback.exists():
            try:
                existing = json.loads(fallback.read_text(encoding="utf-8")) or []
            except Exception:
                existing = []
        merged = {r.get("id"): r for r in existing if isinstance(r, dict)}
        for row in rows:
            merged[row["id"]] = row
        fallback.write_text(json.dumps(list(merged.values()), ensure_ascii=False, indent=2),
                            encoding="utf-8")
        return len(rows)


def _image_rows() -> List[Dict[str, Any]]:
    try:
        conn = _get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, doc_id, doc_title, category, page, image_index, "
                    "storage_path, caption FROM ai_kb_images ORDER BY create_time DESC LIMIT 2000"
                )
                return cur.fetchall() or []
        finally:
            conn.close()
    except Exception:
        fallback = DATA_DIR / "kb_images.json"
        if not fallback.exists():
            return []
        try:
            data = json.loads(fallback.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []


def search_images(query: str, top_k: int = 3) -> Dict[str, Any]:
    """图片检索 —— 按图注（所在页正文）与文档标题做关键词打分

    OCR / 视觉模型未介入时，图注就是该图最可靠的文本代理：手册里的结构图、
    剖面图，其所在页正文通常已经写明部件名称与参数。
    """
    terms = [t for t in re.split(r"[\s,，、;；:：()（）]+", (query or "").strip()) if t]
    rows = _image_rows()
    if not rows:
        return {"success": True, "query": query, "image_count": 0, "results": []}

    hits: List[Dict[str, Any]] = []
    for row in rows:
        haystack = f"{row.get('doc_title') or ''} {row.get('caption') or ''} " \
                   f"{row.get('category') or ''}".lower()
        if not terms:
            continue
        matched = [t for t in terms if t.lower() in haystack]
        if not matched:
            continue
        hits.append({
            **row,
            "score": round(len(matched) / len(terms), 3),
            "matched_terms": matched,
        })
    hits.sort(key=lambda r: (-r["score"], r.get("doc_title", "")))
    return {
        "success": True,
        "query": query,
        "image_count": len(hits),
        "results": hits[:top_k],
    }


def chunk_text(text: str, size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP) -> List[str]:
    """按段落聚合切块，块间保留 overlap 个字符的重叠以维持上下文"""
    normalized = re.sub(r"\r\n?", "\n", text or "").strip()
    if not normalized:
        return []
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", normalized) if p.strip()]
    # 段落过长时按标点/长度硬切
    segments: List[str] = []
    for para in paragraphs:
        if len(para) <= size:
            segments.append(para)
            continue
        start = 0
        while start < len(para):
            segments.append(para[start:start + size])
            start += max(size - overlap, 1)

    chunks: List[str] = []
    buffer = ""
    for seg in segments:
        candidate = f"{buffer}\n{seg}".strip() if buffer else seg
        if len(candidate) <= size:
            buffer = candidate
            continue
        if buffer:
            chunks.append(buffer)
            tail = buffer[-overlap:] if overlap > 0 else ""
            buffer = (tail + "\n" + seg).strip()
        else:
            chunks.append(seg)
            buffer = ""
        while len(buffer) > size:
            chunks.append(buffer[:size])
            buffer = buffer[max(size - overlap, 1):]
    if buffer:
        chunks.append(buffer)
    return chunks


# ---------------------------------------------------------------- 文档仓库

class KnowledgeDocumentStore:
    """文档元数据仓库：MySQL 优先，失败降级 JSON 文件"""

    def __init__(self) -> None:
        UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self._json_mode: Optional[bool] = None

    @property
    def json_mode(self) -> bool:
        if self._json_mode is None:
            self._json_mode = not db_available()
            if self._json_mode:
                logger.warning("MySQL 不可用，知识库元数据使用本地 JSON：%s", FALLBACK_JSON)
        return self._json_mode

    # ---------------- JSON 兜底

    def _read_json(self) -> List[Dict[str, Any]]:
        if not FALLBACK_JSON.exists():
            return []
        try:
            data = json.loads(FALLBACK_JSON.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _write_json(self, rows: List[Dict[str, Any]]) -> None:
        FALLBACK_JSON.write_text(
            json.dumps(rows, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )

    # ---------------- 写入

    def insert(self, row: Dict[str, Any]) -> Dict[str, Any]:
        if self.json_mode:
            rows = self._read_json()
            rows.append(row)
            self._write_json(rows)
            return row
        try:
            conn = _get_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        """INSERT INTO ai_kb_documents
                           (id, file_name, title, category, file_ext, file_size, char_count,
                            chunk_count, storage_path, vector_state, summary, uploaded_by)
                           VALUES (%(id)s, %(file_name)s, %(title)s, %(category)s, %(file_ext)s,
                                   %(file_size)s, %(char_count)s, %(chunk_count)s, %(storage_path)s,
                                   %(vector_state)s, %(summary)s, %(uploaded_by)s)""",
                        row,
                    )
                    # 回读数据库默认的 create_time，上传响应直接带回给前端
                    cur.execute("SELECT create_time FROM ai_kb_documents WHERE id = %s", (row["id"],))
                    fetched = cur.fetchone()
                    if fetched:
                        row["create_time"] = fetched.get("create_time")
            finally:
                conn.close()
            return row
        except Exception as exc:
            logger.warning("知识库写入 MySQL 失败，改存 JSON：%s", exc)
            self._json_mode = True
            return self.insert(row)

    def update(self, doc_id: str, fields: Dict[str, Any]) -> None:
        if self.json_mode:
            rows = self._read_json()
            for r in rows:
                if r.get("id") == doc_id:
                    r.update(fields)
            self._write_json(rows)
            return
        try:
            conn = _get_conn()
            try:
                sets = ", ".join(f"`{k}` = %s" for k in fields)
                with conn.cursor() as cur:
                    cur.execute(
                        f"UPDATE ai_kb_documents SET {sets} WHERE id = %s",
                        (*fields.values(), doc_id),
                    )
            finally:
                conn.close()
        except Exception as exc:
            logger.warning("知识库更新 MySQL 失败：%s", exc)

    def soft_delete(self, doc_id: str) -> bool:
        if self.json_mode:
            rows = self._read_json()
            kept = [r for r in rows if r.get("id") != doc_id]
            self._write_json(kept)
            return len(kept) != len(rows)
        try:
            conn = _get_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        "UPDATE ai_kb_documents SET deleted = 1 WHERE id = %s AND deleted = 0",
                        (doc_id,),
                    )
                    return cur.rowcount > 0
            finally:
                conn.close()
        except Exception as exc:
            logger.warning("知识库删除 MySQL 失败：%s", exc)
            return False

    # ---------------- 读取

    def list(self, keyword: str = "", limit: int = 200) -> List[Dict[str, Any]]:
        if self.json_mode:
            rows = [r for r in self._read_json() if not r.get("deleted")]
            if keyword:
                kw = keyword.lower()
                rows = [r for r in rows if kw in str(r.get("file_name", "")).lower()
                        or kw in str(r.get("title", "")).lower()]
            rows.sort(key=lambda r: str(r.get("create_time", "")), reverse=True)
            return rows[:limit]
        try:
            conn = _get_conn()
            try:
                sql = ("SELECT id, file_name, title, category, file_ext, file_size, char_count, "
                       "chunk_count, vector_state, summary, uploaded_by, create_time "
                       "FROM ai_kb_documents WHERE deleted = 0")
                params: List[Any] = []
                if keyword:
                    sql += " AND (file_name LIKE %s OR title LIKE %s)"
                    like = f"%{keyword}%"
                    params += [like, like]
                sql += " ORDER BY create_time DESC LIMIT %s"
                params.append(limit)
                with conn.cursor() as cur:
                    cur.execute(sql, params)
                    return list(cur.fetchall())
            finally:
                conn.close()
        except Exception as exc:
            logger.warning("知识库查询 MySQL 失败，改读 JSON：%s", exc)
            self._json_mode = True
            return self.list(keyword, limit)

    def get(self, doc_id: str) -> Optional[Dict[str, Any]]:
        for row in self.list(limit=10000):
            if row.get("id") == doc_id:
                return row
        return None

    def stats(self) -> Dict[str, Any]:
        rows = self.list(limit=100000)
        return {
            "total": len(rows),
            "total_size": sum(int(r.get("file_size") or 0) for r in rows),
            "total_chunks": sum(int(r.get("chunk_count") or 0) for r in rows),
            "categories": sorted({str(r.get("category") or "通用文档") for r in rows}),
        }


def serialize(row: Dict[str, Any]) -> Dict[str, Any]:
    """统一输出格式（MySQL datetime → ISO 字符串，前端可直接展示）"""
    create_time = row.get("create_time")
    if isinstance(create_time, datetime):
        create_time = create_time.strftime("%Y-%m-%d %H:%M:%S")
    return {
        "id": row.get("id"),
        "file_name": row.get("file_name", ""),
        "title": row.get("title", ""),
        "category": row.get("category", "通用文档"),
        "file_ext": row.get("file_ext", ""),
        "file_size": int(row.get("file_size") or 0),
        "char_count": int(row.get("char_count") or 0),
        "chunk_count": int(row.get("chunk_count") or 0),
        "vector_state": row.get("vector_state", "pending"),
        "summary": row.get("summary") or "",
        "uploaded_by": row.get("uploaded_by", "default"),
        "create_time": create_time or "",
        "upload_time": create_time or "",
    }


def save_upload(file_name: str, content: bytes, uploaded_by: str = "default",
                category: str = "通用文档", title: str = "") -> Dict[str, Any]:
    """保存上传文件 → 解析 → 分块 → 写元数据 → 写 Milvus 向量"""
    from src.services.embeddings import embedding_service
    from src.services.vector_store import vector_store

    safe = _safe_name(file_name)
    ext = Path(safe).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise ValueError(f"不支持的文件类型 {ext or '(无扩展名)'}，支持："
                         + "、".join(sorted(ALLOWED_EXTENSIONS)))
    if not content:
        raise ValueError("文件内容为空")
    if len(content) > MAX_FILE_BYTES:
        raise ValueError(f"文件超过 {MAX_FILE_BYTES // (1024 * 1024)}MB 限制")

    doc_id = uuid.uuid4().hex
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    target = UPLOAD_DIR / f"{doc_id}_{safe}"
    target.write_bytes(content)

    text = extract_text(target, ext)
    if not text.strip():
        target.unlink(missing_ok=True)
        raise ValueError("未能从文件中解析出文本内容")

    chunks_text = chunk_text(text)
    store = KnowledgeDocumentStore()
    row: Dict[str, Any] = {
        "id": doc_id,
        "file_name": safe,
        "title": (title or Path(safe).stem)[:255],
        "category": (category or "通用文档")[:64],
        "file_ext": ext,
        "file_size": len(content),
        "char_count": len(text),
        "chunk_count": len(chunks_text),
        "storage_path": str(target),
        "vector_state": "pending",
        "summary": text.strip()[:200],
        "uploaded_by": uploaded_by or "default",
    }
    store.insert(row)

    # 写入 Milvus；失败不阻断上传，标记 vector_state=failed 后走 TF-IDF 兜底
    vector_state = "failed"
    rows_written = 0
    try:
        chunks = [{
            "id": f"{doc_id}-{i}",
            "doc_id": doc_id,
            "chunk_index": i,
            "title": row["title"],
            "category": row["category"],
            "file_name": safe,
            "content": chunk,
        } for i, chunk in enumerate(chunks_text)]
        vectors = embedding_service.embed(chunks_text)
        rows_written = vector_store.upsert_chunks(chunks, vectors)
        vector_state = "ready" if rows_written else "failed"
    except Exception as exc:
        logger.warning("文档 %s 向量写入失败：%s", safe, exc)

    store.update(doc_id, {"vector_state": vector_state})
    row["vector_state"] = vector_state
    row["vector_rows"] = rows_written

    # PDF 内嵌图片索引（供知识子智能体的图片检索；失败不影响上传）
    if ext == ".pdf":
        try:
            images = extract_pdf_images(target, doc_id, row["title"], row["category"])
            row["image_count"] = save_images(images)
        except Exception as exc:
            logger.warning("文档 %s 图片索引失败：%s", safe, exc)
            row["image_count"] = 0
    return row


def delete_document(doc_id: str) -> bool:
    from src.services.vector_store import vector_store

    store = KnowledgeDocumentStore()
    row = store.get(doc_id)
    if not row:
        return False
    try:
        vector_store.delete_doc(doc_id)
    except Exception as exc:
        logger.warning("删除文档 %s 向量失败：%s", doc_id, exc)
    storage_path = row.get("storage_path")
    if storage_path:
        Path(storage_path).unlink(missing_ok=True)
    return store.soft_delete(doc_id)


def uploaded_version() -> str:
    """已上传文档的轻量版本号（文档数 + 最新上传时间），供 TF-IDF 索引判断是否需重建"""
    try:
        store = KnowledgeDocumentStore()
        rows = store.list(limit=100000)
        latest = ""
        for row in rows:
            create_time = row.get("create_time")
            value = create_time.strftime("%Y-%m-%d %H:%M:%S") if isinstance(create_time, datetime) else str(create_time or "")
            if value > latest:
                latest = value
        return f"{len(rows)}@{latest}"
    except Exception:
        return ""


def uploaded_documents_for_rag() -> List[Dict[str, Any]]:
    """供 TF-IDF 兜底检索使用的「已上传文档」列表"""
    store = KnowledgeDocumentStore()
    docs: List[Dict[str, Any]] = []
    for row in store.list(limit=1000):
        path = Path(row.get("storage_path") or "")
        if not path.is_file():
            continue
        try:
            text = extract_text(path, str(row.get("file_ext") or path.suffix))
        except Exception:
            continue
        docs.append({
            "id": row.get("id"),
            "title": row.get("title") or row.get("file_name"),
            "category": row.get("category") or "通用文档",
            "content": text,
        })
    return docs
