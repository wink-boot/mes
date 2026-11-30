"""图纸知识库 — 上传、检索、字段抽取、版本对比

存储：`ai_drawings`（MySQL 优先，不可用降级 JSON）
- 唯一键 (drawing_no, version)：同一图号可有多版本
- fields：结构化字段，抽取状态 pending / ready / failed
- 原文走 `data/drawings/`，与知识库上传目录分离

字段抽取口径：文本层正则优先（图号 / 版本 / 材质 / 公差 / 关键尺寸），
缺失字段再用 LLM 一轮 JSON 抽取；两者都失败时 `extract_state='failed'`，不抛异常。
"""
from __future__ import annotations

import json
import logging
import os
import re
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

import pymysql
import pymysql.cursors

logger = logging.getLogger(__name__)

_BASE_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = Path(os.environ.get("KB_DATA_DIR", str(_BASE_DIR / "data")))
DRAWING_DIR = Path(os.environ.get("DRAWING_DIR", str(DATA_DIR / "drawings")))
FALLBACK_JSON = DATA_DIR / "drawings.json"

ALLOWED_EXTENSIONS = {".txt", ".md", ".json", ".csv"}

# ---------- 字段正则 ----------
_FIELD_PATTERNS: Dict[str, re.Pattern] = {
    "drawing_no": re.compile(r"图\s*号\s*[:：]\s*([A-Za-z0-9\-_/]+)"),
    # 版本号形态多样：A / B2 / 1.0 / V1.2，因此允许纯字母开头
    "version": re.compile(r"版\s*本\s*[:：]\s*([A-Za-z0-9][A-Za-z0-9.\-]{0,15})"),
    "material": re.compile(r"材\s*质\s*[:：]\s*([^\s,，;；]+)"),
    "tolerance": re.compile(r"公\s*差\s*[:：]\s*([^\n]{1,60})"),
    "key_dims": re.compile(r"(?:关键)?尺\s*寸\s*[:：]\s*([^\n]{1,120})"),
}
_EXTRA_PATTERNS: Dict[str, re.Pattern] = {
    "title": re.compile(r"名\s*称\s*[:：]\s*([^\n]{1,80})"),
    "part_no": re.compile(r"零件\s*号\s*[:：]\s*([A-Za-z0-9\-_/]+)"),
    "product_model": re.compile(r"型\s*号\s*[:：]\s*([A-Za-z0-9\-_.]+)"),
}


def _db_config() -> Dict[str, Any]:
    import yaml

    db: Dict[str, Any] = {}
    try:
        with open(_BASE_DIR / "config.yaml", "r", encoding="utf-8") as f:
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


def db_available() -> bool:
    try:
        conn = _get_conn()
        conn.close()
        return True
    except Exception:
        return False


def init_drawings_table() -> None:
    """建表（正式环境用 sql/V23__multi_agent.sql），失败只告警"""
    try:
        conn = _get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    CREATE TABLE IF NOT EXISTS `ai_drawings` (
                      `id` varchar(64) NOT NULL,
                      `drawing_no` varchar(64) NOT NULL,
                      `version` varchar(32) NOT NULL DEFAULT 'A',
                      `title` varchar(255) NOT NULL DEFAULT '',
                      `product_model` varchar(64) DEFAULT NULL,
                      `part_no` varchar(64) DEFAULT NULL,
                      `file_name` varchar(255) DEFAULT '',
                      `storage_path` varchar(512) DEFAULT '',
                      `fields` json DEFAULT NULL,
                      `extract_state` varchar(16) NOT NULL DEFAULT 'pending',
                      `uploaded_by` varchar(50) DEFAULT 'default',
                      `create_time` datetime DEFAULT CURRENT_TIMESTAMP,
                      `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                      PRIMARY KEY (`id`),
                      UNIQUE KEY `uk_drawing_ver` (`drawing_no`, `version`),
                      KEY `idx_drawing_model` (`product_model`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
                    """
                )
            conn.commit()
        finally:
            conn.close()
    except Exception as exc:
        logger.warning("图纸表初始化失败（将降级 JSON 存储）：%s", exc)


def extract_fields_by_rules(text: str) -> Dict[str, Any]:
    """文本层规则抽取 — 命中即填，未命中留空由 LLM 兜底"""
    fields: Dict[str, Any] = {}
    for key, pattern in {**_FIELD_PATTERNS, **_EXTRA_PATTERNS}.items():
        match = pattern.search(text or "")
        if match:
            fields[key] = match.group(1).strip()
    return fields


class DrawingStore:
    """图纸仓储 — MySQL 优先，失败降级 JSON"""

    def __init__(self) -> None:
        DRAWING_DIR.mkdir(parents=True, exist_ok=True)
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        self._json_mode: Optional[bool] = None

    @property
    def json_mode(self) -> bool:
        if self._json_mode is None:
            self._json_mode = not db_available()
            if self._json_mode:
                logger.warning("MySQL 不可用，图纸元数据使用本地 JSON：%s", FALLBACK_JSON)
        return self._json_mode

    # ---------------- JSON 兜底 ----------------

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

    # ---------------- 写入 ----------------

    def save(self, meta: Dict[str, Any]) -> Dict[str, Any]:
        if self.json_mode:
            rows = self._read_json()
            rows = [r for r in rows if r.get("id") != meta["id"]
                    and not (r.get("drawing_no") == meta["drawing_no"]
                             and r.get("version") == meta["version"])]
            rows.append(meta)
            self._write_json(rows)
            return meta
        try:
            conn = _get_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        """INSERT INTO ai_drawings
                           (id, drawing_no, version, title, product_model, part_no,
                            file_name, storage_path, fields, extract_state, uploaded_by)
                           VALUES (%(id)s, %(drawing_no)s, %(version)s, %(title)s,
                                   %(product_model)s, %(part_no)s, %(file_name)s,
                                   %(storage_path)s, %(fields)s, %(extract_state)s,
                                   %(uploaded_by)s)
                           ON DUPLICATE KEY UPDATE
                             title = VALUES(title), product_model = VALUES(product_model),
                             part_no = VALUES(part_no), file_name = VALUES(file_name),
                             storage_path = VALUES(storage_path), fields = VALUES(fields),
                             extract_state = VALUES(extract_state)""",
                        {**meta, "fields": json.dumps(meta.get("fields") or {}, ensure_ascii=False)},
                    )
            finally:
                conn.close()
            return meta
        except Exception as exc:
            logger.warning("图纸写入 MySQL 失败，改存 JSON：%s", exc)
            self._json_mode = True
            return self.save(meta)

    # ---------------- 查询 ----------------

    def _rows(self) -> List[Dict[str, Any]]:
        if self.json_mode:
            return self._read_json()
        try:
            conn = _get_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute("SELECT * FROM ai_drawings ORDER BY create_time DESC LIMIT 500")
                    rows = cur.fetchall() or []
            finally:
                conn.close()
            out = []
            for r in rows:
                if isinstance(r.get("fields"), str):
                    try:
                        r["fields"] = json.loads(r["fields"])
                    except Exception:
                        r["fields"] = {}
                out.append(r)
            return out
        except Exception as exc:
            logger.warning("图纸查询 MySQL 失败，改读 JSON：%s", exc)
            self._json_mode = True
            return self._read_json()

    @staticmethod
    def _tokens(query: str) -> List[str]:
        """整句问题切成检索词：去掉疑问词与虚词，保留图号 / 型号形态的片段"""
        text = (query or "").strip().lower()
        if not text:
            return []
        raw = re.split(r"[\s,，。、;；:：()（）?？!！的了吗呢是什么]+", text)
        tokens = [t for t in raw if len(t) >= 2]
        # 图号/型号常带连字符，整句里也要能命中
        tokens.extend(re.findall(r"[a-z]{2,}[-_][a-z0-9\-_]{1,}", text))
        # 整句兜底（短查询时才能用）
        if len(text) <= 32:
            tokens.append(text)
        return list(dict.fromkeys(tokens))

    async def search(self, query: str, top_k: int = 10) -> Dict[str, Any]:
        """按图号 / 名称 / 产品型号 / 零件号模糊匹配，返回全部版本

        打分：命中的检索词越多分越高，图号精确命中额外加权，便于版本对比取第一条。
        """
        tokens = self._tokens(query)
        rows = self._rows()
        if not tokens:
            return {"success": True, "query": query, "drawing_count": 0, "drawings": []}

        scored: List[tuple[float, Dict[str, Any]]] = []
        for row in rows:
            drawing_no = str(row.get("drawing_no") or "").lower()
            haystack = " ".join(
                str(row.get(k) or "").lower()
                for k in ("drawing_no", "title", "product_model", "part_no")
            )
            matched = [t for t in tokens if t in haystack]
            if not matched:
                continue
            score = len(matched) / len(tokens)
            if drawing_no and drawing_no in tokens:
                score += 1.0
            scored.append((score, row))

        scored.sort(key=lambda x: (-x[0], str(x[1].get("drawing_no"))))
        hits = [row for _, row in scored]
        return {"success": True, "query": query, "drawing_count": len(hits),
                "drawings": hits[:top_k]}

    async def extract_fields(self, drawing_id: str) -> Dict[str, Any]:
        """字段抽取 — 先规则后 LLM；已 ready 直接返回"""
        rows = self._rows()
        row = next((r for r in rows if r.get("id") == drawing_id), None)
        if row is None:
            return {"success": False, "error": f"图纸 {drawing_id} 未找到"}

        if row.get("extract_state") == "ready" and row.get("fields"):
            return {"success": True, "drawing_id": drawing_id, "fields": row["fields"]}

        text = self._read_text(row.get("storage_path") or "")
        fields = extract_fields_by_rules(text) or dict(row.get("fields") or {})
        state = "ready" if fields else "failed"

        if not fields and text:
            llm_fields = await self._llm_extract(text)
            if llm_fields:
                fields, state = llm_fields, "ready"

        if state == "ready":
            row["fields"] = fields
            row["extract_state"] = state
            self.save(row)

        return {"success": state == "ready", "drawing_id": drawing_id,
                "fields": fields, "extract_state": state}

    async def _llm_extract(self, text: str) -> Dict[str, Any]:
        """LLM 兜底抽取 — 不可用时返回空，不抛异常"""
        try:
            from src.services.llm_service import LLmService

            svc = LLmService({"llm": {"model": "deepseek-chat"}})
            if not svc.is_available():
                return {}
            prompt = (
                "从下面的图纸说明中抽取字段，只输出 JSON："
                '{"drawing_no":"","version":"","material":"","tolerance":"","key_dims":"","title":""}\n\n'
                f"{text[:3000]}"
            )
            result = svc.chat(prompt)
            if not result.get("success"):
                return {}
            raw = (result.get("content") or "").strip()
            match = re.search(r"\{.*\}", raw, re.S)
            return json.loads(match.group(0)) if match else {}
        except Exception as exc:
            logger.debug("图纸 LLM 抽取失败：%s", exc)
            return {}

    def _read_text(self, storage_path: str) -> str:
        if not storage_path:
            return ""
        path = Path(storage_path)
        if not path.is_absolute():
            path = DATA_DIR / storage_path
        try:
            return path.read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return ""

    # ---------------- 版本对比 ----------------

    def compare_versions(self, drawing_no: str, v1: str, v2: str) -> Dict[str, Any]:
        """同图号两版本字段 diff"""
        rows = [r for r in self._rows() if r.get("drawing_no") == drawing_no]
        by_ver = {str(r.get("version")): r for r in rows}
        a, b = by_ver.get(v1), by_ver.get(v2)
        if not a or not b:
            return {"success": False, "error": f"图号 {drawing_no} 未找到版本 {v1} 或 {v2}",
                    "versions": sorted(by_ver)}

        fa = a.get("fields") or {}
        fb = b.get("fields") or {}
        added = {k: fb[k] for k in fb if k not in fa}
        removed = {k: fa[k] for k in fa if k not in fb}
        changed = {k: {"from": fa[k], "to": fb[k]} for k in fa if k in fb and fa[k] != fb[k]}
        return {
            "success": True,
            "drawing_no": drawing_no,
            "from_version": v1,
            "to_version": v2,
            "added": added,
            "removed": removed,
            "changed": changed,
            "change_count": len(added) + len(removed) + len(changed),
        }

    def save_upload(self, file_name: str, content: bytes, *, drawing_no: str = "",
                    version: str = "A", title: str = "", product_model: str = "",
                    part_no: str = "", uploaded_by: str = "default") -> Dict[str, Any]:
        """保存上传的图纸说明文件并抽字段（图纸本体常为二进制，这里存文本说明）"""
        ext = Path(file_name).suffix.lower()
        if ext not in ALLOWED_EXTENSIONS:
            raise ValueError(f"不支持的图纸文件类型：{ext}（支持 {sorted(ALLOWED_EXTENSIONS)}）")

        doc_id = uuid.uuid4().hex[:16]
        safe_name = re.sub(r"[^\w\-.]+", "_", Path(file_name).name)
        stored = DRAWING_DIR / f"{doc_id}_{safe_name}"
        text = content.decode("utf-8", errors="ignore")
        stored.write_text(text, encoding="utf-8")

        fields = extract_fields_by_rules(text)
        meta = {
            "id": doc_id,
            "drawing_no": drawing_no or fields.get("drawing_no") or Path(file_name).stem,
            "version": version or fields.get("version") or "A",
            "title": title or fields.get("title") or Path(file_name).stem,
            "product_model": product_model or fields.get("product_model"),
            "part_no": part_no or fields.get("part_no"),
            "file_name": file_name,
            "storage_path": str(stored),
            "fields": fields,
            "extract_state": "ready" if fields else "pending",
            "uploaded_by": uploaded_by,
            "create_time": datetime.now().isoformat(timespec="seconds"),
        }
        return self.save(meta)

    def list_all(self, limit: int = 200) -> List[Dict[str, Any]]:
        return self._rows()[:limit]


drawing_store = DrawingStore()
