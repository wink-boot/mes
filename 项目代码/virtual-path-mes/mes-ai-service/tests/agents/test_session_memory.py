"""会话语义记忆测试 — 不连 MySQL / Redis

覆盖：
1. 规则兜底抽取设备 / 异常 / 工单 / 结论
2. 设备按 code 覆盖合并，上限 20
3. 结论上限 10，保留最新
4. 渲染不超预算，超限先丢旧结论
5. Redis 镜像读写（假 Redis）
6. LLM 返回非法 JSON → 规则兜底
7. 无记忆时渲染为空串
"""
from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, List

import pytest

from src.services.agents import memory as mem_mod
from src.services.agents.memory import (
    MemorySummarizer,
    SessionMemory,
    extract_by_rules,
    merge_memory,
    render_memory,
)


# ---------------------------------------------------------------- 1


STEPS = [
    {
        "tool": "get_device_digital_twin",
        "result": {"success": True, "device": {
            "device_code": "DEV-011", "device_name": "辊压机02",
            "status": "ALARM", "health_score": 42,
        }},
    },
    {
        "tool": "get_device_alarms",
        "result": {"success": True, "device_code": "DEV-011", "alarms": [
            {"alarm_type": "辊缝压力波动", "level": "critical",
             "alarm_content": "波动 8%，超出 ±5%"},
        ]},
    },
    {
        "tool": "create_work_order",
        "result": {"success": True, "work_order": {
            "work_order_no": "WO-BAT-20261120-001", "device_code": "DEV-011",
            "status": "待处理",
        }},
    },
]


def test_rule_extraction():
    turn = extract_by_rules("查 DEV-011", STEPS, "建议停机检查辊缝压力闭环")

    assert turn["devices"][0]["code"] == "DEV-011"
    assert turn["devices"][0]["health"] == 42
    assert turn["anomalies"][0]["kind"] == "辊缝压力波动"
    assert turn["work_orders"][0]["code"] == "WO-BAT-20261120-001"
    assert turn["conclusion"].startswith("建议停机")


def test_failed_tool_ignored():
    steps = [{"tool": "get_device_digital_twin",
              "result": {"success": False, "error": "后端超时"}}]
    turn = extract_by_rules("查一下", steps, "没查到")
    assert turn["devices"] == []
    assert turn["work_orders"] == []


# ---------------------------------------------------------------- 2


def test_device_merge_by_code_and_cap():
    prev = {"session_id": "s1", "turn_count": 1, "devices": [
        {"code": "DEV-011", "name": "旧名字", "status": "RUNNING", "health": 90}
    ]}
    turn = {"devices": [{"code": "DEV-011", "name": "辊压机02", "status": "ALARM",
                         "health": 42}], "anomalies": [], "work_orders": [],
            "conclusion": "异常"}

    merged = merge_memory(prev, turn)

    assert len(merged["devices"]) == 1
    assert merged["devices"][0]["status"] == "ALARM"
    assert merged["devices"][0]["health"] == 42
    assert merged["turn_count"] == 2


def test_device_cap_at_twenty():
    devices = [{"code": f"DEV-{i:03d}", "health": 80} for i in range(25)]
    merged = merge_memory({"session_id": "s", "turn_count": 0, "devices": []},
                          {"devices": devices, "anomalies": [], "work_orders": [],
                           "conclusion": ""})
    assert len(merged["devices"]) == 20
    assert merged["devices"][-1]["code"] == "DEV-024"


def test_anomaly_dedupe_by_device_and_kind():
    prev = {"session_id": "s", "turn_count": 1, "anomalies": [
        {"device": "DEV-011", "kind": "辊缝压力波动", "detail": "旧"}
    ]}
    turn = {"devices": [], "work_orders": [], "conclusion": "",
            "anomalies": [{"device": "DEV-011", "kind": "辊缝压力波动", "detail": "新"}]}

    merged = merge_memory(prev, turn)
    assert len(merged["anomalies"]) == 1
    assert merged["anomalies"][0]["detail"] == "新"


# ---------------------------------------------------------------- 3


def test_conclusions_cap_keeps_latest():
    prev = {"session_id": "s", "turn_count": 0, "conclusions": [
        {"turn": i, "intent": "x", "text": f"第{i}条"} for i in range(1, 11)
    ]}
    merged = merge_memory(prev, {"devices": [], "anomalies": [], "work_orders": [],
                                 "conclusion": "最新一条"})

    assert len(merged["conclusions"]) == 10
    assert merged["conclusions"][-1]["text"] == "最新一条"
    assert merged["conclusions"][0]["turn"] == 2


# ---------------------------------------------------------------- 4


def test_render_within_budget_drops_oldest_conclusions():
    mem = {
        "turn_count": 6,
        "summary_text": "",
        "devices": [{"code": "DEV-011", "name": "辊压机02", "status": "ALARM",
                     "health": 42, "turn": 3}],
        "anomalies": [{"device": "DEV-011", "kind": "辊缝压力波动", "detail": "波动8%",
                       "turn": 3}],
        "work_orders": [{"code": "WO-1", "device": "DEV-011", "status": "待处理", "turn": 4}],
        "conclusions": [
            {"turn": i, "text": "很长的结论" * 40} for i in range(1, 7)
        ],
    }
    text = render_memory(mem, max_chars=900)

    assert len(text) <= 900
    assert "会话历史记忆" in text
    assert "DEV-011" in text  # 设备块优先保留


def test_render_empty_memory_has_no_facts():
    """空记忆只留标题，不出现任何事实行（load_context 会直接返回空串）"""
    text = render_memory({"turn_count": 0, "devices": [], "anomalies": [],
                          "work_orders": [], "conclusions": []})
    assert "设备:" not in text
    assert "异常:" not in text
    assert "工单:" not in text


# ---------------------------------------------------------------- 5


class FakeRedis:
    enabled = True

    def __init__(self) -> None:
        self.store: Dict[str, Any] = {}

    def get(self, key: str):
        return self.store.get(key)

    def set_json(self, key: str, ttl: int, value: Any) -> bool:
        self.store[key] = json.dumps(value, ensure_ascii=False)
        return True

    def delete(self, *keys: str) -> int:
        for k in keys:
            self.store.pop(k, None)
        return len(keys)


def test_redis_mirror_roundtrip(monkeypatch):
    fake = FakeRedis()
    monkeypatch.setattr(mem_mod, "redis_store", fake)
    monkeypatch.setattr(mem_mod.SessionMemory, "_db_save", lambda self, mem: None)
    monkeypatch.setattr(mem_mod.SessionMemory, "_db_get", lambda self, sid: None)

    memory = SessionMemory()
    memory.write_turn(
        "s-redis",
        {"devices": [{"code": "DEV-011", "health": 42}], "anomalies": [],
         "work_orders": [], "conclusion": "设备异常"},
        intent="device_monitor",
        agents=["device"],
    )

    cached = json.loads(fake.store["agent:memory:s-redis"])
    assert cached["devices"][0]["code"] == "DEV-011"

    text = memory.load_context("s-redis")
    assert "DEV-011" in text
    assert "设备异常" in text


# ---------------------------------------------------------------- 6


def test_llm_invalid_json_falls_back_to_rules(monkeypatch):
    class BadModel:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            from langchain_core.messages import AIMessage

            return AIMessage(content="这不是 JSON")

    summarizer = MemorySummarizer(BadModel())
    turn = asyncio.run(summarizer.summarize("查 DEV-011", STEPS, "建议停机"))

    assert turn["devices"][0]["code"] == "DEV-011"
    assert turn["conclusion"].startswith("建议停机")


def test_llm_valid_json_used(monkeypatch):
    class GoodModel:
        def bind_tools(self, tools):
            return self

        async def ainvoke(self, messages):
            from langchain_core.messages import AIMessage

            return AIMessage(content=json.dumps({
                "devices": [{"code": "DEV-022", "name": "涂布机01", "status": "RUNNING",
                             "health": 95}],
                "anomalies": [],
                "work_orders": [],
                "conclusion": "设备正常",
            }, ensure_ascii=False))

    turn = asyncio.run(MemorySummarizer(GoodModel()).summarize("查", [], "正常"))
    assert turn["devices"][0]["code"] == "DEV-022"
    assert turn["conclusion"] == "设备正常"


# ---------------------------------------------------------------- 7


def test_no_memory_renders_empty(monkeypatch):
    monkeypatch.setattr(mem_mod, "redis_store", FakeRedis())
    memory = SessionMemory()
    assert memory.load_context("never-seen") == ""


def test_expired_memory_not_injected(monkeypatch):
    monkeypatch.setattr(mem_mod, "redis_store", FakeRedis())
    monkeypatch.setattr(mem_mod.SessionMemory, "_db_get", lambda self, sid: None)
    memory = SessionMemory()
    assert memory.load("expired")["turn_count"] == 0
    assert memory.load_context("expired") == ""
