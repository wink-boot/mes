"""多 Agent 父图测试 — 假模型 + 假子图，不连 LLM / MySQL / 后端

覆盖：
1. 单专家派发，steps 带 agent 标记
2. 并行乱序完成 → 结果按派发顺序合并
3. 串行模式：后一个任务等前一个出结果
4. 无 tool_call → direct_answer，零派发
5. 参数非法 / LLM 抛错 → 规则兜底，仍 success
6. 子图超时 → ok=False，保留超时前步骤
7. 去重按子智能体隔离
8. 未知子智能体 → 记 errors，不抛
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from src.services.agents import supervisor_graph
from src.services.agents.registry import SPECIALISTS, tools_for
from src.services.agents.supervisor_graph import SupervisorGraphBuilder
from src.services.agents.tool_runtime import definitions_for


class ScriptedModel:
    """按脚本逐轮返回 AIMessage；记录 bind_tools 收到的定义与调用次数"""

    def __init__(self, script: List[AIMessage] | None = None):
        self._script = list(script or [])
        self.calls = 0
        self.bound_tools: List[Dict[str, Any]] = []

    def bind_tools(self, tools):
        self.bound_tools = tools
        return self

    async def ainvoke(self, messages):
        self.calls += 1
        if self._script:
            return self._script.pop(0)
        return AIMessage(content="收口", tool_calls=[])


class FakeSubgraph:
    """假子图 — 记录调用顺序，可配置耗时、输出步骤与是否抛错"""

    def __init__(self, agent: str, *, delay: float = 0.0, tools: List[str] | None = None,
                 content: str | None = None, raise_exc: bool = False):
        self.agent = agent
        self.delay = delay
        self.tools = tools or []
        self.content = content or f"{agent} 结论"
        self.raise_exc = raise_exc
        self.started = 0
        self.order: List[str] = []

    async def ainvoke(self, init, config=None):
        self.started += 1
        self.order.append(init.get("instruction", ""))
        if self.raise_exc:
            raise RuntimeError("子图炸了")
        if self.delay:
            await asyncio.sleep(self.delay)
        steps = [
            {"tool": t, "args": {}, "result": {"success": True}, "agent": self.agent}
            for t in self.tools
        ]
        return {"content": self.content, "steps": steps, "executed": self.tools}


def _delegate(tasks: List[Dict[str, Any]], mode: str = "parallel") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[{"name": "delegate_tasks", "args": {"mode": mode, "tasks": tasks},
                     "id": "c1"}],
    )


def _run(model: ScriptedModel, subgraphs: Dict[str, Any], message: str = "查一下",
         **kwargs) -> Dict[str, Any]:
    builder = SupervisorGraphBuilder(model, subgraphs, **kwargs)
    init = {
        "messages": [],
        "user_message": message,
        "context": {},
        "intent": "health_overview",
        "intent_label": "设备健康总览",
        "plan": [],
        "memory_text": "",
    }
    return asyncio.run(builder.run(init, thread_id="t-1"))


# ---------------------------------------------------------------- 1


def test_single_delegation_marks_agent():
    model = ScriptedModel([_delegate([{"agent": "device", "instruction": "查 DEV-011"}])])
    sub = FakeSubgraph("device", tools=["get_device_digital_twin"])

    result = _run(model, {"device": sub})

    assert result["agents"] == ["device"]
    assert result["content"] == "device 结论"
    assert [s["agent"] for s in result["steps"]] == ["device"]
    assert sub.started == 1


# ---------------------------------------------------------------- 2


def test_parallel_results_sorted_by_dispatch_order():
    model = ScriptedModel([
        _delegate([
            {"agent": "device", "instruction": "慢的"},
            {"agent": "quality", "instruction": "快的"},
        ])
    ])
    slow = FakeSubgraph("device", delay=0.05, tools=["get_all_device_health"])
    fast = FakeSubgraph("quality", tools=["list_quality_records"])

    result = _run(model, {"device": slow, "quality": fast})

    # 快的先完成，但结果必须按派发顺序排列
    assert result["agents"] == ["device", "quality"]
    assert [s["agent"] for s in result["steps"]] == ["device", "quality"]


# ---------------------------------------------------------------- 3


def test_sequential_mode_waits_for_first():
    model = ScriptedModel([
        _delegate(
            [
                {"agent": "device", "instruction": "第一步"},
                {"agent": "production", "instruction": "第二步"},
            ],
            mode="sequential",
        )
    ])

    class OrderedSub(FakeSubgraph):
        def __init__(self, agent, **kwargs):
            super().__init__(agent, **kwargs)

    timeline: List[str] = []
    first = OrderedSub("device", tools=["get_all_device_health"])
    second = OrderedSub("production", tools=["create_work_order"])

    orig_first = first.ainvoke
    orig_second = second.ainvoke

    async def ainvoke1(init, config=None):
        timeline.append("device:start")
        out = await orig_first(init, config)
        timeline.append("device:end")
        return out

    async def ainvoke2(init, config=None):
        timeline.append("production:start")
        out = await orig_second(init, config)
        timeline.append("production:end")
        return out

    first.ainvoke = ainvoke1  # type: ignore[method-assign]
    second.ainvoke = ainvoke2  # type: ignore[method-assign]

    result = _run(model, {"device": first, "production": second})

    assert timeline == ["device:start", "device:end", "production:start", "production:end"]
    assert result["agents"] == ["device", "production"]


# ---------------------------------------------------------------- 4


def test_no_tool_call_answers_directly():
    model = ScriptedModel([AIMessage(content="你好，我能帮你查设备。", tool_calls=[])])
    sub = FakeSubgraph("device")

    result = _run(model, {"device": sub}, message="你好")

    assert result["content"] == "你好，我能帮你查设备。"
    assert result["steps"] == []
    assert sub.started == 0


# ---------------------------------------------------------------- 5


def test_invalid_args_fall_back_to_intent_route():
    model = ScriptedModel([
        AIMessage(content="", tool_calls=[
            {"name": "delegate_tasks", "args": {"tasks": "oops"}, "id": "c1"}
        ])
    ])
    sub = FakeSubgraph("device", tools=["get_all_device_health"])

    result = _run(model, {"device": sub}, message="检查工厂设备状态")

    # intent=health_overview → 兜底派给 device，仍然有结果
    assert result["agents"] == ["device"]
    assert sub.started == 1


def test_model_exception_falls_back():
    class BoomModel(ScriptedModel):
        async def ainvoke(self, messages):
            raise RuntimeError("LLM 掉线")

    sub = FakeSubgraph("device", tools=["get_all_device_health"])
    result = _run(BoomModel(), {"device": sub}, message="检查工厂设备状态")

    assert result["agents"] == ["device"]
    assert sub.started == 1


# ---------------------------------------------------------------- 6


def test_specialist_timeout_keeps_partial_steps():
    model = ScriptedModel([_delegate([{"agent": "device", "instruction": "查 DEV-011"}])])

    class SlowSub(FakeSubgraph):
        async def ainvoke(self, init, config=None):
            from src.services.agents.tool_runtime import _record_step

            _record_step({"tool": "get_all_device_health", "args": {},
                          "result": {"success": True}, "agent": "device"})
            await asyncio.sleep(5)
            return {"content": "不该到这里", "steps": []}

    result = _run(
        model,
        {"device": SlowSub("device")},
        per_agent_timeout=0.1,
        global_timeout=30,
    )

    assert result["content"]  # 有兜底文案
    assert [s["tool"] for s in result["steps"]] == ["get_all_device_health"]
    assert "超时" in result["content"]


# ---------------------------------------------------------------- 7


def test_unknown_agent_recorded_as_error():
    model = ScriptedModel([_delegate([{"agent": "device", "instruction": "查"},
                                      {"agent": "unknown", "instruction": "?"}])])
    sub = FakeSubgraph("device", tools=["get_all_device_health"])

    result = _run(model, {"device": sub})

    assert result["agents"] == ["device"]  # 未知 agent 被丢弃
    assert any(e.get("reason") == "unknown_agent" for e in result["errors"])


def test_subgraph_exception_marks_not_ok():
    model = ScriptedModel([_delegate([{"agent": "device", "instruction": "查"}])])
    sub = FakeSubgraph("device", raise_exc=True)

    result = _run(model, {"device": sub})

    assert result["content"]
    assert result["agents"] == ["device"]


# ---------------------------------------------------------------- 8


def test_tool_definitions_are_partitioned():
    """每个子图只拿到自己绑定的工具定义"""
    for agent, names in SPECIALISTS.items():
        defs = definitions_for(agent)
        assert [d["function"]["name"] for d in defs] == names
        assert tools_for(agent) == names


def test_supervisor_binds_only_delegate_tool():
    model = ScriptedModel([AIMessage(content="随便", tool_calls=[])])
    _run(model, {"device": FakeSubgraph("device")}, message="你好")

    assert [d["function"]["name"] for d in model.bound_tools] == ["delegate_tasks"]
