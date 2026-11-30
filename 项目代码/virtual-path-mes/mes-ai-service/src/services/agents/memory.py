"""会话语义记忆 — 跨轮指代消解用的轻量摘要

存储：MySQL `ai_agent_session_memory`（权威）+ Redis `agent:memory:{sid}` 镜像（TTL 1800s，
与设备焦点缓存一致）。Redis 只是加速，丢了不影响正确性。

为什么不直接塞历史正文：多 Agent 一轮会产生十几个工具结果，正文进上下文会挤掉
真正的任务指令。这里只保留「设备 / 异常 / 工单 / 结论」四类事实，注入预算 900 字。

抽取策略：LLM 严格 JSON 为主，失败/超时/非法 JSON 一律走规则兜底（从 steps 直接抽），
因此记忆功能在模型不可用时依然工作。
"""
from __future__ import annotations

import json
import logging
import os
import time
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

import pymysql
import pymysql.cursors

from src.services.redis_store import redis_store

logger = logging.getLogger(__name__)

_BASE_DIR = os.path.join(os.path.dirname(__file__), "..", "..", "..")
_CONFIG_PATH = os.path.join(_BASE_DIR, "config.yaml")

try:
    import yaml

    with open(_CONFIG_PATH, "r", encoding="utf-8") as _f:
        _cfg = (yaml.safe_load(_f) or {}).get("database", {}) or {}
except Exception:
    _cfg = {}

DB_CONFIG = {
    "host": os.getenv("MYSQL_HOST", _cfg.get("host", "localhost")),
    "port": int(os.getenv("MYSQL_PORT", _cfg.get("port", 3306))),
    "user": os.getenv("MYSQL_USERNAME", _cfg.get("username", "root")),
    "password": os.getenv("MYSQL_PASSWORD", _cfg.get("password", "123455")),
    "database": os.getenv("MYSQL_DATABASE", _cfg.get("database", "mes_db")),
    "charset": "utf8mb4",
    "cursorclass": pymysql.cursors.DictCursor,
    "autocommit": True,
    "connect_timeout": 5,
}

MEMORY_TABLE = "ai_agent_session_memory"
REDIS_KEY = "agent:memory:{sid}"
REDIS_TTL = 1800

MAX_DEVICES = 20
MAX_ANOMALIES = 20
MAX_WORK_ORDERS = 10
MAX_CONCLUSIONS = 10

SUMMARY_PROMPT = """你在维护 MES 会话记忆。根据本轮问答，输出严格 JSON（不要解释、不要代码块）：
{"devices":[{"code":"","name":"","status":"","health":0}],
 "anomalies":[{"device":"","kind":"","detail":""}],
 "work_orders":[{"code":"","device":"","status":""}],
 "conclusion":""}

规则：
- devices 只收本轮真实查到或用户明确提到的设备
- anomalies 只收告警 / 超差 / 不良等异常事实，kind 用短语（如「辊缝压力波动」）
- work_orders 只收本轮创建成功的工单
- conclusion 一句话概括本轮结论，不超过 120 字
- 没有的项给空数组 / 空串"""


def _get_conn() -> pymysql.Connection:
    return pymysql.connect(**DB_CONFIG)


def init_memory_table() -> None:
    """建表 — 正式环境用 sql/V23__multi_agent.sql"""
    try:
        conn = _get_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    f"""CREATE TABLE IF NOT EXISTS `{MEMORY_TABLE}` (
                      `session_id` varchar(64) NOT NULL,
                      `user_id` varchar(50) NOT NULL DEFAULT 'default',
                      `turn_count` int NOT NULL DEFAULT 0,
                      `summary_text` varchar(2000) NOT NULL DEFAULT '',
                      `devices` json DEFAULT NULL,
                      `anomalies` json DEFAULT NULL,
                      `work_orders` json DEFAULT NULL,
                      `conclusions` json DEFAULT NULL,
                      `last_intent` varchar(32) DEFAULT NULL,
                      `last_agents` varchar(255) DEFAULT NULL,
                      `update_time` datetime DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
                      `expire_time` datetime DEFAULT NULL,
                      PRIMARY KEY (`session_id`),
                      KEY `idx_mem_expire` (`expire_time`)
                    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4"""
                )
            conn.commit()
        finally:
            conn.close()
        logger.info("会话记忆表已就绪（%s）", MEMORY_TABLE)
    except Exception as exc:
        logger.warning("会话记忆表初始化失败（记忆功能降级为规则直连）：%s", exc)


# ---------------------------------------------------------------- 数据结构


def empty_memory() -> Dict[str, Any]:
    return {
        "session_id": "",
        "user_id": "default",
        "turn_count": 0,
        "summary_text": "",
        "devices": [],
        "anomalies": [],
        "work_orders": [],
        "conclusions": [],
        "last_intent": "",
        "last_agents": "",
    }


def _as_list(value: Any) -> List[Any]:
    if isinstance(value, list):
        return value
    if isinstance(value, str) and value.strip():
        try:
            parsed = json.loads(value)
            return parsed if isinstance(parsed, list) else []
        except Exception:
            return []
    return []


def normalize(row: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    if not row:
        return empty_memory()
    out = empty_memory()
    out.update({k: row.get(k) for k in ("session_id", "user_id", "turn_count", "last_intent",
                                        "last_agents") if row.get(k) is not None})
    out["summary_text"] = row.get("summary_text") or ""
    for key in ("devices", "anomalies", "work_orders", "conclusions"):
        out[key] = _as_list(row.get(key))
    out["turn_count"] = int(out.get("turn_count") or 0)
    return out


# ---------------------------------------------------------------- 渲染


def _device_line(d: Dict[str, Any]) -> str:
    name = d.get("name") or ""
    status = d.get("status") or ""
    health = d.get("health")
    tail = " ".join(str(x) for x in (name, status) if x)
    if health not in (None, "", 0):
        tail = f"{tail} 评分{health}".strip()
    turn = f"（第{d['turn']}轮）" if d.get("turn") else ""
    return f"- 设备: {d.get('code', '')} {tail}{turn}".rstrip()


def _anomaly_line(a: Dict[str, Any]) -> str:
    turn = f"（第{a['turn']}轮）" if a.get("turn") else ""
    device = a.get("device") or ""
    kind = a.get("kind") or ""
    detail = a.get("detail") or ""
    body = " ".join(x for x in (device, kind) if x)
    if detail:
        body = f"{body}：{detail}"
    return f"- 异常: {body}{turn}"


def _work_order_line(w: Dict[str, Any]) -> str:
    turn = f"（第{w['turn']}轮）" if w.get("turn") else ""
    bits = [w.get("code") or ""]
    if w.get("device"):
        bits.append(f"@{w['device']}")
    if w.get("status"):
        bits.append(w["status"])
    return f"- 已建工单: {' '.join(x for x in bits if x)}{turn}"


def _conclusion_line(c: Dict[str, Any]) -> str:
    turn = f"（第{c['turn']}轮）" if c.get("turn") else ""
    return f"- 结论: {c.get('text', '')}{turn}"


def render_memory(mem: Dict[str, Any], max_chars: int = 900) -> str:
    """渲染注入块 — 超预算先丢最旧结论，再丢设备；摘要首句永不丢"""
    devices = mem.get("devices") or []
    anomalies = mem.get("anomalies") or []
    work_orders = mem.get("work_orders") or []
    conclusions = mem.get("conclusions") or []

    header = (
        f"## 会话历史记忆（近 {min(mem.get('turn_count', 0), 5) or 1} 轮）"
        "— 仅用于指代消解，实时状态须用工具核实"
    )
    lines = [header]
    if mem.get("summary_text"):
        lines.append(mem["summary_text"][:200])

    body: List[str] = []
    body.extend(_device_line(d) for d in devices[:5])
    body.extend(_anomaly_line(a) for a in anomalies[:3])
    body.extend(_work_order_line(w) for w in work_orders[:3])
    body.extend(_conclusion_line(c) for c in conclusions[-3:])

    text = "\n".join(lines + body)
    if len(text) <= max_chars:
        return text

    # 先丢最旧结论
    body_concl = body[len(body) - min(len(conclusions), 3):] if conclusions else []
    body_rest = body[: len(body) - len(body_concl)]
    while body_concl and len("\n".join(lines + body_rest + body_concl)) > max_chars:
        body_concl = body_concl[1:]
    # 再丢设备（从最早查到的开始）
    while body_rest and len("\n".join(lines + body_rest + body_concl)) > max_chars:
        body_rest = body_rest[1:]
    text = "\n".join(lines + body_rest + body_concl)
    return text[:max_chars]


# ---------------------------------------------------------------- 合并


def _dedupe(items: List[Dict[str, Any]], key_fn, limit: int) -> List[Dict[str, Any]]:
    """按 key 覆盖（新数据覆盖旧数据），保留最近 limit 条"""
    out: Dict[Any, Dict[str, Any]] = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        out[key_fn(it)] = it
    # dict 保序：后写覆盖但不改位置 → 用值重新排序
    return list(out.values())[-limit:]


def merge_memory(prev: Dict[str, Any], turn: Dict[str, Any], *, user_id: str = "default",
                 intent: str = "", agents: Optional[List[str]] = None,
                 ttl_days: int = 7) -> Dict[str, Any]:
    """合并一轮抽取结果 — 设备按 code 覆盖、异常按 (device,kind) 去重、工单追加、结论追加"""
    mem = normalize(prev)
    turn_no = int(mem.get("turn_count") or 0) + 1

    devices = list(mem.get("devices") or [])
    for d in turn.get("devices") or []:
        if not isinstance(d, dict) or not d.get("code"):
            continue
        devices = [x for x in devices if x.get("code") != d["code"]]
        devices.append({**d, "turn": turn_no})
    mem["devices"] = devices[-MAX_DEVICES:]

    anomalies = list(mem.get("anomalies") or [])
    for a in turn.get("anomalies") or []:
        if not isinstance(a, dict) or not (a.get("kind") or a.get("detail")):
            continue
        anomalies = [
            x for x in anomalies
            if (x.get("device"), x.get("kind")) != (a.get("device"), a.get("kind"))
        ]
        anomalies.append({**a, "turn": turn_no})
    mem["anomalies"] = anomalies[-MAX_ANOMALIES:]

    work_orders = list(mem.get("work_orders") or [])
    for w in turn.get("work_orders") or []:
        if not isinstance(w, dict) or not w.get("code"):
            continue
        work_orders = [x for x in work_orders if x.get("code") != w["code"]]
        work_orders.append({**w, "turn": turn_no})
    mem["work_orders"] = work_orders[-MAX_WORK_ORDERS:]

    conclusions = list(mem.get("conclusions") or [])
    text = (turn.get("conclusion") or "").strip()
    if text:
        conclusions.append({"turn": turn_no, "intent": intent, "text": text[:120]})
    mem["conclusions"] = conclusions[-MAX_CONCLUSIONS:]

    mem.update(
        {
            "session_id": prev.get("session_id") or turn.get("session_id") or "",
            "user_id": user_id,
            "turn_count": turn_no,
            "summary_text": (mem.get("summary_text") or "")[:2000],
            "last_intent": intent or mem.get("last_intent") or "",
            "last_agents": ",".join(agents or []) or mem.get("last_agents") or "",
            "expire_time": (datetime.now() + timedelta(days=ttl_days)).strftime(
                "%Y-%m-%d %H:%M:%S"
            ),
        }
    )
    return mem


# ---------------------------------------------------------------- 规则兜底抽取


def extract_by_rules(message: str, steps: List[Dict[str, Any]], content: str,
                     agents: Optional[List[str]] = None) -> Dict[str, Any]:
    """无 LLM 时的抽取口径：twin→设备、alarms→异常、create→工单、content→结论"""
    devices: List[Dict[str, Any]] = []
    anomalies: List[Dict[str, Any]] = []
    work_orders: List[Dict[str, Any]] = []

    for step in steps or []:
        tool = step.get("tool")
        result = step.get("result") or {}
        if not isinstance(result, dict):
            continue

        if tool in ("get_device_digital_twin", "get_device_detail"):
            dev = result.get("device") or result.get("data") or {}
            if isinstance(dev, dict) and dev.get("device_code"):
                devices.append(
                    {
                        "code": dev.get("device_code"),
                        "name": dev.get("device_name") or "",
                        "status": dev.get("status") or "",
                        "health": dev.get("health_score") or 0,
                    }
                )

        if tool == "get_all_device_health":
            for dev in result.get("devices") or []:
                if not isinstance(dev, dict):
                    continue
                level = str(dev.get("health_level") or "").lower()
                if level in ("critical", "warning", "alarm") or str(dev.get("status")) == "ALARM":
                    devices.append(
                        {
                            "code": dev.get("device_code"),
                            "name": dev.get("device_name") or "",
                            "status": dev.get("status") or "",
                            "health": dev.get("health_score") or 0,
                        }
                    )

        if tool == "get_device_alarms":
            for alarm in result.get("alarms") or []:
                if not isinstance(alarm, dict):
                    continue
                if str(alarm.get("level") or "").lower() in ("critical", "error", "warning", ""):
                    anomalies.append(
                        {
                            "device": result.get("device_code") or "",
                            "kind": alarm.get("alarm_type") or alarm.get("alarm_name") or "告警",
                            "detail": str(alarm.get("alarm_content") or "")[:60],
                        }
                    )

        if tool == "create_work_order" and result.get("success"):
            wo = result.get("work_order") or result.get("data") or {}
            code = wo.get("work_order_no") or wo.get("order_no") or result.get("work_order_no")
            if code:
                work_orders.append(
                    {
                        "code": code,
                        "device": wo.get("device_code") or result.get("device_code") or "",
                        "status": wo.get("status") or "已创建",
                    }
                )

    conclusion = (content or "").strip().replace("\n", " ")[:120]
    return {
        "devices": _dedupe(devices, lambda d: d.get("code"), MAX_DEVICES),
        "anomalies": _dedupe(anomalies, lambda a: (a.get("device"), a.get("kind")), MAX_ANOMALIES),
        "work_orders": _dedupe(work_orders, lambda w: w.get("code"), MAX_WORK_ORDERS),
        "conclusion": conclusion,
    }


# ---------------------------------------------------------------- Summarizer


class MemorySummarizer:
    """一轮记忆抽取 — LLM 严格 JSON，失败走规则"""

    def __init__(self, model: Any = None) -> None:
        self.model = model

    async def summarize(self, message: str, steps: List[Dict[str, Any]], content: str,
                        agents: Optional[List[str]] = None) -> Dict[str, Any]:
        if self.model is None:
            return extract_by_rules(message, steps, content, agents)

        digest_lines = []
        for s in (steps or [])[:12]:
            res = s.get("result") or {}
            text = json.dumps(res, ensure_ascii=False, default=str)
            digest_lines.append(f"- {s.get('tool')}: {text[:400]}")
        digest = "\n".join(digest_lines) or "（本轮无工具调用）"

        prompt = (
            f"用户问题：{message}\n\n"
            f"执行的工具与结果：\n{digest}\n\n"
            f"最终回复：{(content or '')[:800]}"
        )
        try:
            from src.services.agents.specialist_common import call_model  # 延迟导入避免环
            from langchain_core.messages import HumanMessage, SystemMessage

            response = await call_model(
                self.model,
                [SystemMessage(content=SUMMARY_PROMPT), HumanMessage(content=prompt)],
                timeout=20.0,
                label="memory.summarize",
            )
            raw = ""
            if response is not None and isinstance(getattr(response, "content", ""), str):
                raw = response.content.strip()
            if raw.startswith("```"):
                raw = raw.strip("`")
                raw = raw.split("\n", 1)[1] if "\n" in raw else raw
            start, end = raw.find("{"), raw.rfind("}")
            if start >= 0 and end > start:
                data = json.loads(raw[start : end + 1])
                if isinstance(data, dict):
                    return {
                        "devices": _as_list(data.get("devices")),
                        "anomalies": _as_list(data.get("anomalies")),
                        "work_orders": _as_list(data.get("work_orders")),
                        "conclusion": str(data.get("conclusion") or "")[:120],
                    }
        except Exception as exc:
            logger.debug("记忆 LLM 摘要失败，走规则兜底：%s", exc)

        return extract_by_rules(message, steps, content, agents)


# ---------------------------------------------------------------- 存储


class SessionMemory:
    """会话记忆读写 — Redis 镜像 + MySQL 权威"""

    def __init__(self, *, ttl_days: int = 7, max_chars: int = 900) -> None:
        self.ttl_days = ttl_days
        self.max_chars = max_chars

    # -- Redis --

    def _cache_get(self, session_id: str) -> Optional[Dict[str, Any]]:
        if not session_id or not redis_store.enabled:
            return None
        raw = redis_store.get(REDIS_KEY.format(sid=session_id))
        if not raw:
            return None
        try:
            return json.loads(raw)
        except Exception:
            return None

    def _cache_set(self, session_id: str, mem: Dict[str, Any]) -> None:
        if not session_id or not redis_store.enabled:
            return
        redis_store.set_json(REDIS_KEY.format(sid=session_id), REDIS_TTL, mem)

    # -- MySQL --

    def _db_get(self, session_id: str) -> Optional[Dict[str, Any]]:
        try:
            conn = _get_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        f"SELECT * FROM `{MEMORY_TABLE}` WHERE session_id=%s "
                        "AND (expire_time IS NULL OR expire_time > NOW())",
                        (session_id,),
                    )
                    return cur.fetchone()  # type: ignore[return-value]
            finally:
                conn.close()
        except Exception as exc:
            logger.debug("读取会话记忆失败：%s", exc)
            return None

    def _db_save(self, mem: Dict[str, Any]) -> None:
        if not mem.get("session_id"):
            return
        try:
            conn = _get_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(
                        f"""INSERT INTO `{MEMORY_TABLE}`
                            (session_id, user_id, turn_count, summary_text, devices, anomalies,
                             work_orders, conclusions, last_intent, last_agents, expire_time)
                            VALUES (%(session_id)s, %(user_id)s, %(turn_count)s,
                                    %(summary_text)s, %(devices)s, %(anomalies)s,
                                    %(work_orders)s, %(conclusions)s, %(last_intent)s,
                                    %(last_agents)s, %(expire_time)s)
                            ON DUPLICATE KEY UPDATE
                              user_id = VALUES(user_id), turn_count = VALUES(turn_count),
                              summary_text = VALUES(summary_text), devices = VALUES(devices),
                              anomalies = VALUES(anomalies), work_orders = VALUES(work_orders),
                              conclusions = VALUES(conclusions), last_intent = VALUES(last_intent),
                              last_agents = VALUES(last_agents), expire_time = VALUES(expire_time)""",
                        {
                            **mem,
                            "devices": json.dumps(mem.get("devices") or [], ensure_ascii=False),
                            "anomalies": json.dumps(mem.get("anomalies") or [], ensure_ascii=False),
                            "work_orders": json.dumps(mem.get("work_orders") or [], ensure_ascii=False),
                            "conclusions": json.dumps(mem.get("conclusions") or [], ensure_ascii=False),
                        },
                    )
                conn.commit()
            finally:
                conn.close()
        except Exception as exc:
            logger.warning("写入会话记忆失败：%s", exc)

    # -- 对外 --

    def load(self, session_id: str) -> Dict[str, Any]:
        """取原始记忆（未渲染）"""
        if not session_id:
            return empty_memory()
        cached = self._cache_get(session_id)
        if cached is not None:
            return normalize(cached)
        row = self._db_get(session_id)
        if row is None:
            return empty_memory()
        mem = normalize(row)
        mem["session_id"] = session_id
        self._cache_set(session_id, mem)
        return mem

    def load_context(self, session_id: str, max_chars: Optional[int] = None) -> str:
        """渲染注入块 — 无记忆返回空串（调用方据此决定是否拼 SystemMessage）"""
        mem = self.load(session_id)
        if not mem.get("turn_count") and not mem.get("conclusions"):
            return ""
        return render_memory(mem, max_chars or self.max_chars)

    def write_turn(self, session_id: str, turn: Dict[str, Any], *, user_id: str = "default",
                   intent: str = "", agents: Optional[List[str]] = None) -> Dict[str, Any]:
        if not session_id:
            return empty_memory()
        prev = self.load(session_id)
        prev["session_id"] = session_id
        mem = merge_memory(
            prev, turn, user_id=user_id, intent=intent, agents=agents, ttl_days=self.ttl_days
        )
        mem["session_id"] = session_id
        self._db_save(mem)
        self._cache_set(session_id, mem)
        return mem

    def clear(self, session_id: str) -> None:
        redis_store.delete(REDIS_KEY.format(sid=session_id))
        try:
            conn = _get_conn()
            try:
                with conn.cursor() as cur:
                    cur.execute(f"DELETE FROM `{MEMORY_TABLE}` WHERE session_id=%s", (session_id,))
                conn.commit()
            finally:
                conn.close()
        except Exception as exc:
            logger.warning("清理会话记忆失败：%s", exc)


_memory: Optional[SessionMemory] = None


def get_memory(*, ttl_days: int = 7, max_chars: int = 900) -> SessionMemory:
    global _memory
    if _memory is None:
        _memory = SessionMemory(ttl_days=ttl_days, max_chars=max_chars)
    return _memory
