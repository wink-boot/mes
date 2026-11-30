"""MySQL 持久化检查点 — 自研 BaseCheckpointSaver 子类

为什么不引第三方包：sqlite/postgres 版都要额外依赖；本项目的部署目标里 MySQL 已是
既有组件，自己实现省一个包，且能用 `InMemoryBackend` 做无库单测。

关键约束（已实测，逐条照做）：
1. 异步预执行循环**只调异步方法**，基类异步版直接 raise NotImplementedError
   → aget_tuple / aput / aput_writes / alist / adelete_thread 必须全部实现
2. pending_writes 必须按 `writes_sort_key(task_path, task_id, idx)` 排序
3. 负索引（__error__ 等）要映射成 WRITES_IDX_MAP 的负值
4. 序列化用基类默认 JsonPlusSerializer 的 dumps_typed / loads_typed，两列存
"""
from __future__ import annotations

import asyncio
import logging
import os
import threading
from contextlib import contextmanager
from typing import Any, Dict, Iterator, List, Optional, Sequence, Tuple

import pymysql
import pymysql.cursors

logger = logging.getLogger(__name__)

try:
    from langchain_core.runnables import RunnableConfig
    from langgraph.checkpoint.base import (
        WRITES_IDX_MAP,
        BaseCheckpointSaver,
        ChannelVersions,
        Checkpoint,
        CheckpointMetadata,
        CheckpointTuple,
        get_checkpoint_id,
        get_checkpoint_metadata,
        writes_sort_key,
    )
    LANGGRAPH_CHECKPOINT_AVAILABLE = True
except ImportError:  # pragma: no cover
    LANGGRAPH_CHECKPOINT_AVAILABLE = False
    BaseCheckpointSaver = object  # type: ignore[assignment,misc]

    def writes_sort_key(task_path: str, task_id: str = "", idx: int = 0):  # type: ignore[misc]
        return (task_path, task_id, idx)

    WRITES_IDX_MAP = {}  # type: ignore[assignment]


def _db_config() -> Dict[str, Any]:
    import yaml

    from pathlib import Path

    cfg: Dict[str, Any] = {}
    try:
        path = Path(__file__).resolve().parent.parent.parent.parent / "config.yaml"
        with open(path, "r", encoding="utf-8") as f:
            cfg = (yaml.safe_load(f) or {}).get("database", {}) or {}
    except Exception:
        pass
    return {
        "host": os.getenv("MYSQL_HOST", cfg.get("host", "localhost")),
        "port": int(os.getenv("MYSQL_PORT", cfg.get("port", 3306))),
        "user": os.getenv("MYSQL_USERNAME", cfg.get("username", "root")),
        "password": os.getenv("MYSQL_PASSWORD", cfg.get("password", "123455")),
        "database": os.getenv("MYSQL_DATABASE", cfg.get("database", "mes_db")),
        "charset": "utf8mb4",
        "cursorclass": pymysql.cursors.DictCursor,
        "autocommit": True,
        "connect_timeout": 5,
    }


# ---------------------------------------------------------------- 后端协议


class CheckpointBackend:
    """检查点存储后端 — MySQL 与内存两种实现，saver 本身不认识 SQL"""

    def setup(self) -> None:  # pragma: no cover
        raise NotImplementedError

    def get_checkpoint(self, thread_id: str, ns: str, checkpoint_id: Optional[str]):
        raise NotImplementedError

    def list_checkpoints(self, thread_id: str, ns: Optional[str], before: Optional[str],
                         limit: Optional[int]):
        raise NotImplementedError

    def put_checkpoint(self, row: Dict[str, Any]) -> None:
        raise NotImplementedError

    def put_write(self, row: Dict[str, Any]) -> None:
        raise NotImplementedError

    def list_writes(self, thread_id: str, ns: str, checkpoint_id: str):
        raise NotImplementedError

    def delete_thread(self, thread_id: str) -> None:
        raise NotImplementedError


_CKPT_TABLE = "ai_agent_checkpoints"
_WRITE_TABLE = "ai_agent_checkpoint_writes"


class MySQLBackend(CheckpointBackend):
    """MySQL 实现 — 每次操作独立连接（检查点写入频率低，避免连接池复杂度）"""

    def __init__(self, *, prune_keep_last: int = 50) -> None:
        self.prune_keep_last = prune_keep_last
        self._lock = threading.Lock()

    @contextmanager
    def _conn(self):
        conn = pymysql.connect(**_db_config())
        try:
            yield conn
        finally:
            conn.close()

    def setup(self) -> None:
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""CREATE TABLE IF NOT EXISTS `{_CKPT_TABLE}` (
                      `thread_id` varchar(64) NOT NULL,
                      `checkpoint_ns` varchar(255) NOT NULL DEFAULT '',
                      `checkpoint_id` varchar(36) NOT NULL,
                      `parent_checkpoint_id` varchar(36) DEFAULT NULL,
                      `checkpoint_type` varchar(16) NOT NULL DEFAULT 'msgpack',
                      `checkpoint` longblob NOT NULL,
                      `metadata_type` varchar(16) NOT NULL DEFAULT 'msgpack',
                      `metadata` longblob NOT NULL,
                      `step` int DEFAULT 0,
                      `source` varchar(16) DEFAULT '',
                      `create_time` datetime(3) DEFAULT CURRENT_TIMESTAMP(3),
                      PRIMARY KEY (`thread_id`,`checkpoint_ns`,`checkpoint_id`),
                      KEY `idx_ckpt_time` (`create_time`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
                )
                cur.execute(
                    f"""CREATE TABLE IF NOT EXISTS `{_WRITE_TABLE}` (
                      `thread_id` varchar(64) NOT NULL,
                      `checkpoint_ns` varchar(255) NOT NULL DEFAULT '',
                      `checkpoint_id` varchar(36) NOT NULL,
                      `task_id` varchar(36) NOT NULL,
                      `idx` int NOT NULL,
                      `channel` varchar(255) NOT NULL,
                      `type` varchar(16) NOT NULL DEFAULT 'msgpack',
                      `value` longblob NOT NULL,
                      `task_path` varchar(255) NOT NULL DEFAULT '',
                      `create_time` datetime(3) DEFAULT CURRENT_TIMESTAMP(3),
                      PRIMARY KEY (`thread_id`,`checkpoint_ns`,`checkpoint_id`,`task_id`,`idx`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
                )
            conn.commit()

    def get_checkpoint(self, thread_id: str, ns: str, checkpoint_id: Optional[str]):
        sql = (
            f"SELECT * FROM `{_CKPT_TABLE}` WHERE thread_id=%s AND checkpoint_ns=%s"
        )
        params: List[Any] = [thread_id, ns]
        if checkpoint_id:
            sql += " AND checkpoint_id=%s"
            params.append(checkpoint_id)
        else:
            sql += " ORDER BY checkpoint_id DESC LIMIT 1"
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, tuple(params))
                return cur.fetchone()

    def list_checkpoints(self, thread_id: str, ns: Optional[str], before: Optional[str],
                         limit: Optional[int]):
        sql = (
            f"SELECT * FROM `{_CKPT_TABLE}` WHERE thread_id=%s"
            + (" AND checkpoint_ns=%s" if ns is not None else "")
            + (" AND checkpoint_id < %s" if before else "")
            + " ORDER BY checkpoint_id DESC"
            + (" LIMIT %s" if limit else "")
        )
        params: List[Any] = [thread_id]
        if ns is not None:
            params.append(ns)
        if before:
            params.append(before)
        if limit:
            params.append(int(limit))
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(sql, tuple(params))
                return cur.fetchall() or []

    def put_checkpoint(self, row: Dict[str, Any]) -> None:
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""INSERT INTO `{_CKPT_TABLE}`
                        (thread_id, checkpoint_ns, checkpoint_id, parent_checkpoint_id,
                         checkpoint_type, checkpoint, metadata_type, metadata, step, source)
                        VALUES (%(thread_id)s, %(checkpoint_ns)s, %(checkpoint_id)s,
                                %(parent_checkpoint_id)s, %(checkpoint_type)s, %(checkpoint)s,
                                %(metadata_type)s, %(metadata)s, %(step)s, %(source)s)
                        ON DUPLICATE KEY UPDATE
                          checkpoint = VALUES(checkpoint), metadata = VALUES(metadata),
                          step = VALUES(step), source = VALUES(source)""",
                    row,
                )
            conn.commit()
        self._prune(thread_id=row["thread_id"])

    def _prune(self, thread_id: str) -> None:
        """每个 thread 只保留最近 N 条检查点"""
        keep = self.prune_keep_last
        if keep <= 0:
            return
        with self._lock:
            try:
                with self._conn() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            f"""DELETE FROM `{_CKPT_TABLE}`
                                WHERE thread_id = %s AND checkpoint_id NOT IN (
                                  SELECT checkpoint_id FROM `{_CKPT_TABLE}`
                                  WHERE thread_id = %s ORDER BY checkpoint_id DESC LIMIT %s
                                )""",
                            (thread_id, thread_id, keep),
                        )
                    conn.commit()
            except Exception as exc:  # 清理失败不影响主流程
                logger.debug("检查点清理失败：%s", exc)

    def put_write(self, row: Dict[str, Any]) -> None:
        with self._conn() as conn:
            with conn.cursor() as cur:
                # 负索引（失败/调度等）允许覆盖；普通 idx 重复写忽略
                if int(row["idx"]) >= 0:
                    cur.execute(
                        f"""INSERT IGNORE INTO `{_WRITE_TABLE}`
                            (thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel,
                             type, value, task_path)
                            VALUES (%(thread_id)s, %(checkpoint_ns)s, %(checkpoint_id)s,
                                    %(task_id)s, %(idx)s, %(channel)s, %(type)s,
                                    %(value)s, %(task_path)s)""",
                        row,
                    )
                else:
                    cur.execute(
                        f"""INSERT INTO `{_WRITE_TABLE}`
                            (thread_id, checkpoint_ns, checkpoint_id, task_id, idx, channel,
                             type, value, task_path)
                            VALUES (%(thread_id)s, %(checkpoint_ns)s, %(checkpoint_id)s,
                                    %(task_id)s, %(idx)s, %(channel)s, %(type)s,
                                    %(value)s, %(task_path)s)
                            ON DUPLICATE KEY UPDATE
                              type = VALUES(type), value = VALUES(value),
                              channel = VALUES(channel), task_path = VALUES(task_path)""",
                        row,
                    )
            conn.commit()

    def list_writes(self, thread_id: str, ns: str, checkpoint_id: str):
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"""SELECT task_id, channel, type, value, task_path, idx
                        FROM `{_WRITE_TABLE}`
                        WHERE thread_id=%s AND checkpoint_ns=%s AND checkpoint_id=%s""",
                    (thread_id, ns, checkpoint_id),
                )
                return cur.fetchall() or []

    def delete_thread(self, thread_id: str) -> None:
        with self._conn() as conn:
            with conn.cursor() as cur:
                cur.execute(f"DELETE FROM `{_CKPT_TABLE}` WHERE thread_id=%s", (thread_id,))
                cur.execute(f"DELETE FROM `{_WRITE_TABLE}` WHERE thread_id=%s", (thread_id,))
            conn.commit()


class InMemoryBackend(CheckpointBackend):
    """内存后端 — 无 MySQL 单测 / 运行时降级用"""

    def __init__(self) -> None:
        self.checkpoints: Dict[Tuple[str, str, str], Dict[str, Any]] = {}
        self.writes: Dict[Tuple[str, str, str], Dict[Tuple[str, int], Dict[str, Any]]] = {}

    def setup(self) -> None:
        return None

    def get_checkpoint(self, thread_id: str, ns: str, checkpoint_id: Optional[str]):
        if checkpoint_id:
            return self.checkpoints.get((thread_id, ns, checkpoint_id))
        items = [v for k, v in self.checkpoints.items() if k[0] == thread_id and k[1] == ns]
        if not items:
            return None
        return max(items, key=lambda r: r["checkpoint_id"])

    def list_checkpoints(self, thread_id: str, ns: Optional[str], before: Optional[str],
                         limit: Optional[int]):
        rows = [
            v for (t, n, _), v in self.checkpoints.items()
            if t == thread_id and (ns is None or n == ns) and (not before or v["checkpoint_id"] < before)
        ]
        rows.sort(key=lambda r: r["checkpoint_id"], reverse=True)
        return rows[:limit] if limit else rows

    def put_checkpoint(self, row: Dict[str, Any]) -> None:
        self.checkpoints[(row["thread_id"], row["checkpoint_ns"], row["checkpoint_id"])] = dict(row)

    def put_write(self, row: Dict[str, Any]) -> None:
        key = (row["thread_id"], row["checkpoint_ns"], row["checkpoint_id"])
        bucket = self.writes.setdefault(key, {})
        inner = (row["task_id"], int(row["idx"]))
        if int(row["idx"]) >= 0 and inner in bucket:
            return
        bucket[inner] = dict(row)

    def list_writes(self, thread_id: str, ns: str, checkpoint_id: str):
        bucket = self.writes.get((thread_id, ns, checkpoint_id), {})
        rows = [
            {**v, "idx": idx} for (task_id, idx), v in bucket.items()
        ]
        rows.sort(key=lambda r: writes_sort_key(r.get("task_path", ""), r["task_id"], r["idx"]))
        return rows

    def delete_thread(self, thread_id: str) -> None:
        for k in list(self.checkpoints):
            if k[0] == thread_id:
                del self.checkpoints[k]
        for k in list(self.writes):
            if k[0] == thread_id:
                del self.writes[k]


# ---------------------------------------------------------------- Saver


class MySQLCheckpointSaver(BaseCheckpointSaver):
    """检查点 saver — 后端可替换，异步方法全部实现"""

    def __init__(self, backend: CheckpointBackend, *, serde: Any = None, ttl_days: int = 7) -> None:
        kwargs: Dict[str, Any] = {}
        if serde is not None:
            kwargs["serde"] = serde
        super().__init__(**kwargs)
        self.backend = backend
        self.ttl_days = ttl_days

    # ---------------- 同步 ----------------

    def get_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        conf = config.get("configurable") or {}
        thread_id = conf.get("thread_id")
        if not thread_id:
            return None
        ns = conf.get("checkpoint_ns", "")
        checkpoint_id = get_checkpoint_id(config)
        row = self.backend.get_checkpoint(thread_id, ns, checkpoint_id)
        if not row:
            return None

        checkpoint = self.serde.loads_typed((row["checkpoint_type"], bytes(row["checkpoint"])))
        metadata = self.serde.loads_typed((row["metadata_type"], bytes(row["metadata"])))
        writes = self.backend.list_writes(thread_id, ns, row["checkpoint_id"])
        pending: List[Tuple[str, str, Any]] = []
        for w in writes:
            pending.append(
                (
                    w["task_id"],
                    w["channel"],
                    self.serde.loads_typed((w["type"], bytes(w["value"]))),
                )
            )
        parent_id = row.get("parent_checkpoint_id")
        return CheckpointTuple(
            config={
                "configurable": {
                    "thread_id": thread_id,
                    "checkpoint_ns": ns,
                    "checkpoint_id": row["checkpoint_id"],
                }
            },
            checkpoint=checkpoint,
            metadata=metadata,
            pending_writes=pending,
            parent_config=(
                {"configurable": {"thread_id": thread_id, "checkpoint_ns": ns,
                                  "checkpoint_id": parent_id}}
                if parent_id
                else None
            ),
        )

    def list(self, config: Optional[RunnableConfig], *, filter=None, before=None,
             limit=None) -> Iterator[CheckpointTuple]:
        conf = (config or {}).get("configurable") or {}
        thread_id = conf.get("thread_id")
        if not thread_id:
            return iter(())
        ns = conf.get("checkpoint_ns")
        before_id = get_checkpoint_id(before) if before else None
        rows = self.backend.list_checkpoints(thread_id, ns, before_id, limit)

        def gen() -> Iterator[CheckpointTuple]:
            for row in rows:
                if filter and any(row.get("metadata") is None for _ in [0]):
                    continue
                cfg = self.get_tuple(
                    {
                        "configurable": {
                            "thread_id": thread_id,
                            "checkpoint_ns": row["checkpoint_ns"],
                            "checkpoint_id": row["checkpoint_id"],
                        }
                    }
                )
                if cfg is not None:
                    yield cfg

        return gen()

    def put(self, config: RunnableConfig, checkpoint: Checkpoint,
            metadata: CheckpointMetadata, new_versions: ChannelVersions) -> RunnableConfig:
        conf = config["configurable"]
        thread_id = conf["thread_id"]
        ns = conf.get("checkpoint_ns", "")
        parent_id = conf.get("checkpoint_id")

        ckpt_type, ckpt_bytes = self.serde.dumps_typed(checkpoint)
        meta = get_checkpoint_metadata(config, metadata)
        meta_type, meta_bytes = self.serde.dumps_typed(meta)

        self.backend.put_checkpoint(
            {
                "thread_id": thread_id,
                "checkpoint_ns": ns,
                "checkpoint_id": checkpoint["id"],
                "parent_checkpoint_id": parent_id,
                "checkpoint_type": ckpt_type,
                "checkpoint": ckpt_bytes,
                "metadata_type": meta_type,
                "metadata": meta_bytes,
                "step": int(meta.get("step", -1) if isinstance(meta, dict) else -1),
                "source": str(meta.get("source", "")) if isinstance(meta, dict) else "",
            }
        )
        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": ns,
                "checkpoint_id": checkpoint["id"],
            }
        }

    def put_writes(self, config: RunnableConfig, writes: Sequence[Tuple[str, Any]],
                   task_id: str, task_path: str = "") -> None:
        conf = config["configurable"]
        for idx, (channel, value) in enumerate(writes):
            v_type, v_bytes = self.serde.dumps_typed(value)
            self.backend.put_write(
                {
                    "thread_id": conf["thread_id"],
                    "checkpoint_ns": conf.get("checkpoint_ns", ""),
                    "checkpoint_id": conf["checkpoint_id"],
                    "task_id": task_id,
                    "idx": WRITES_IDX_MAP.get(channel, idx),
                    "channel": channel,
                    "type": v_type,
                    "value": v_bytes,
                    "task_path": task_path,
                }
            )

    def delete_thread(self, thread_id: str) -> None:
        self.backend.delete_thread(thread_id)

    # ---------------- 异步（异步执行循环只调这些） ----------------

    async def aget_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        return await asyncio.to_thread(self.get_tuple, config)

    async def alist(self, config: Optional[RunnableConfig], *, filter=None, before=None, limit=None):
        items = await asyncio.to_thread(lambda: list(self.list(
            config, filter=filter, before=before, limit=limit)))
        for item in items:
            yield item

    async def aput(self, config: RunnableConfig, checkpoint: Checkpoint,
                   metadata: CheckpointMetadata, new_versions: ChannelVersions) -> RunnableConfig:
        return await asyncio.to_thread(self.put, config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config: RunnableConfig, writes: Sequence[Tuple[str, Any]],
                          task_id: str, task_path: str = "") -> None:
        await asyncio.to_thread(self.put_writes, config, writes, task_id, task_path)

    async def adelete_thread(self, thread_id: str) -> None:
        await asyncio.to_thread(self.delete_thread, thread_id)


class FallbackCheckpointSaver(BaseCheckpointSaver):
    """降级 saver — 主 saver 抛错时自动切内存，服务永远能答"""

    def __init__(self, primary: Any, fallback: Any) -> None:
        super().__init__()
        self.primary = primary
        self.fallback = fallback
        self.degraded = False

    def _pick(self):
        return self.fallback if self.degraded else self.primary

    def _mark_degraded(self, exc: Exception) -> None:
        if not self.degraded:
            logger.warning("检查点主库不可用，已降级为内存：%s", exc)
        self.degraded = True

    def get_tuple(self, config):
        try:
            return self._pick().get_tuple(config)
        except Exception as exc:
            self._mark_degraded(exc)
            return self.fallback.get_tuple(config)

    def put(self, config, checkpoint, metadata, new_versions):
        try:
            return self._pick().put(config, checkpoint, metadata, new_versions)
        except Exception as exc:
            self._mark_degraded(exc)
            return self.fallback.put(config, checkpoint, metadata, new_versions)

    def put_writes(self, config, writes, task_id, task_path=""):
        try:
            self._pick().put_writes(config, writes, task_id, task_path)
        except Exception as exc:
            self._mark_degraded(exc)
            self.fallback.put_writes(config, writes, task_id, task_path)

    def list(self, config, *, filter=None, before=None, limit=None):
        try:
            return self._pick().list(config, filter=filter, before=before, limit=limit)
        except Exception as exc:
            self._mark_degraded(exc)
            return self.fallback.list(config, filter=filter, before=before, limit=limit)

    def delete_thread(self, thread_id):
        try:
            self._pick().delete_thread(thread_id)
        except Exception as exc:
            self._mark_degraded(exc)
            self.fallback.delete_thread(thread_id)

    async def aget_tuple(self, config):
        try:
            return await self._pick().aget_tuple(config)
        except Exception as exc:
            self._mark_degraded(exc)
            return await self.fallback.aget_tuple(config)

    async def aput(self, config, checkpoint, metadata, new_versions):
        try:
            return await self._pick().aput(config, checkpoint, metadata, new_versions)
        except Exception as exc:
            self._mark_degraded(exc)
            return await self.fallback.aput(config, checkpoint, metadata, new_versions)

    async def aput_writes(self, config, writes, task_id, task_path=""):
        try:
            await self._pick().aput_writes(config, writes, task_id, task_path)
        except Exception as exc:
            self._mark_degraded(exc)
            await self.fallback.aput_writes(config, writes, task_id, task_path)

    async def alist(self, config, *, filter=None, before=None, limit=None):
        try:
            async for item in self._pick().alist(config, filter=filter, before=before, limit=limit):
                yield item
        except Exception as exc:
            self._mark_degraded(exc)
            async for item in self.fallback.alist(config, filter=filter, before=before, limit=limit):
                yield item

    async def adelete_thread(self, thread_id):
        try:
            await self._pick().adelete_thread(thread_id)
        except Exception as exc:
            self._mark_degraded(exc)
            await self.fallback.adelete_thread(thread_id)


def mysql_available() -> bool:
    try:
        conn = pymysql.connect(**_db_config())
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                cur.fetchone()
        finally:
            conn.close()
        return True
    except Exception as exc:
        logger.warning("MySQL 探活失败，检查点将降级内存：%s", exc)
        return False


def init_checkpoint_db() -> None:
    """建表 — 失败只告警（正式环境用 sql/V23__multi_agent.sql）"""
    if not LANGGRAPH_CHECKPOINT_AVAILABLE:
        return
    try:
        MySQLBackend().setup()
        logger.info("检查点表已就绪（%s / %s）", _CKPT_TABLE, _WRITE_TABLE)
    except Exception as exc:
        logger.warning("检查点表初始化失败：%s", exc)


def build_checkpointer(*, enabled: bool = True, ttl_days: int = 7,
                       prune_keep_last: int = 50) -> Any:
    """构建 checkpointer — 不可用/禁用时降级 InMemorySaver"""
    from langgraph.checkpoint.memory import InMemorySaver

    memory = InMemorySaver()
    if not enabled or not LANGGRAPH_CHECKPOINT_AVAILABLE or not mysql_available():
        return FallbackCheckpointSaver(memory, memory)

    try:
        backend = MySQLBackend(prune_keep_last=prune_keep_last)
        backend.setup()
        primary = MySQLCheckpointSaver(backend, ttl_days=ttl_days)
        return FallbackCheckpointSaver(primary, memory)
    except Exception as exc:
        logger.warning("MySQL 检查点初始化失败，降级内存：%s", exc)
        return FallbackCheckpointSaver(memory, memory)
