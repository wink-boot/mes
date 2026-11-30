"""LangGraph 编排层测试 — 用假模型驱动图，不依赖真实 LLM / 后端服务

覆盖：
- 单次工具调用 → 二轮收口的正常链路
- 非可重复工具去重（同一轮任务内只打一次后端）
- max_iterations 到顶后强制收口，不死循环
- 工具失败触发的知识库兜底注入
- 无 tool_calls 时直接给出最终回复
"""

import asyncio
from typing import List

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from src.services import agent_graph
from src.services.agent_graph import AgentGraphBuilder


class ScriptedModel:
    """按脚本逐轮返回 AIMessage；记录 bind_tools 收到的工具定义"""

    def __init__(self, script: List[AIMessage]):
        self._script = list(script)
        self.calls = 0
        self.bound_tools = None

    def bind_tools(self, tools):
        self.bound_tools = tools
        return self

    async def ainvoke(self, messages):
        self.calls += 1
        if self._script:
            return self._script.pop(0)
        return AIMessage(content="默认收口", tool_calls=[])


def _tool_call(name: str, args: dict, call_id: str) -> AIMessage:
    return AIMessage(content="", tool_calls=[{"name": name, "args": args, "id": call_id}])


@pytest.fixture
def stub_tool(monkeypatch):
    """替换 execute_tool，记录真实后端调用次数"""
    calls = []

    async def fake_execute(func_name, args, headers=None):
        calls.append((func_name, args))
        return {"success": True, "devices": [{"deviceCode": "DEV-001"}], "summary": {"total": 1}}

    monkeypatch.setattr(agent_graph, "execute_tool", fake_execute)
    return calls


def test_single_tool_call_then_finish(stub_tool):
    model = ScriptedModel([
        _tool_call("list_devices", {}, "c1"),
        AIMessage(content="共有 1 台设备。", tool_calls=[]),
    ])
    builder = AgentGraphBuilder(model, knowledge_base=None, max_iterations=8)

    result = asyncio.run(builder.run(
        [SystemMessage(content="sys"), HumanMessage(content="查看所有设备")],
        thread_id="t-single",
        user_message="查看所有设备",
    ))

    assert model.calls == 2
    assert result["content"] == "共有 1 台设备。"
    assert result["iterations"] == 2
    assert [s["tool"] for s in result["steps"]] == ["list_devices"]
    assert len(stub_tool) == 1
    # 工具定义原样绑定给模型（22 个：新增手册图片检索、图纸检索、图纸字段抽取）
    assert model.bound_tools is not None
    assert len(model.bound_tools) == 22


def test_duplicate_tool_is_skipped(stub_tool):
    model = ScriptedModel([
        _tool_call("list_devices", {}, "a1"),
        _tool_call("list_devices", {}, "a2"),
        AIMessage(content="完成", tool_calls=[]),
    ])
    builder = AgentGraphBuilder(model, knowledge_base=None, max_iterations=8)

    result = asyncio.run(builder.run([HumanMessage(content="x")], thread_id="t-dup"))

    # 只打一次后端，第二次命中去重
    assert len(stub_tool) == 1
    skipped = [bool(s["result"].get("skipped")) for s in result["steps"]]
    assert skipped == [False, True]


def test_repeatable_tool_is_not_deduped(stub_tool):
    model = ScriptedModel([
        _tool_call("get_device_alarms", {"device_code": "DEV-001"}, "r1"),
        _tool_call("get_device_alarms", {"device_code": "DEV-002"}, "r2"),
        AIMessage(content="完成", tool_calls=[]),
    ])
    builder = AgentGraphBuilder(model, knowledge_base=None, max_iterations=8)

    asyncio.run(builder.run([HumanMessage(content="x")], thread_id="t-repeat"))

    # 可重复工具两次都真实执行
    assert len(stub_tool) == 2


def test_max_iterations_stops_loop(stub_tool):
    class LoopModel(ScriptedModel):
        async def ainvoke(self, messages):
            self.calls += 1
            return _tool_call("get_device_alarms", {"device_code": "DEV-001"}, f"i{self.calls}")

    model = LoopModel([])
    builder = AgentGraphBuilder(model, knowledge_base=None, max_iterations=3)

    result = asyncio.run(builder.run([HumanMessage(content="x")], thread_id="t-loop"))

    assert result["iterations"] == 3
    assert result["content"]  # 收口有兜底文案，不会空返回


def test_no_tool_call_returns_immediately(stub_tool):
    model = ScriptedModel([AIMessage(content="这是直接回答。", tool_calls=[])])
    builder = AgentGraphBuilder(model, knowledge_base=None, max_iterations=8)

    result = asyncio.run(builder.run([HumanMessage(content="你好")], thread_id="t-chat"))

    assert model.calls == 1
    assert result["steps"] == []
    assert result["content"] == "这是直接回答。"
    assert stub_tool == []


def test_kb_fallback_injected_on_tool_failure(monkeypatch):
    """get_device_alarms 标记了 kb_fallback，失败时应注入知识库片段"""
    from src.services import knowledge_base as kb_module

    async def failing_execute(func_name, args, headers=None):
        return {"success": False, "error": "后端服务不可用或响应异常: timeout"}

    monkeypatch.setattr(agent_graph, "execute_tool", failing_execute)

    class FakeKB:
        def __init__(self):
            self.queries = []

        def search(self, query, top_k=3):
            return {"success": True, "results": []}

        def retrieve_context(self, query, top_k=2):
            self.queries.append(query)
            return "【知识库参考】辊压机异常处理建议..."

    kb = FakeKB()
    model = ScriptedModel([
        _tool_call("get_device_alarms", {"device_code": "DEV-011"}, "f1"),
        AIMessage(content="告警接口暂不可用。", tool_calls=[]),
    ])
    builder = AgentGraphBuilder(model, knowledge_base=kb, max_iterations=8)

    asyncio.run(builder.run([HumanMessage(content="DEV-011 告警")], thread_id="t-kb"))

    # 兜底检索以设备编码为关键词触发了一次
    assert kb.queries == ["DEV-011"]


def test_agent_state_messages_use_langchain_types(stub_tool):
    """图内部消息必须是 LangChain 消息对象，ToolMessage 需带 tool_call_id"""
    captured = {}

    class CapturingModel(ScriptedModel):
        async def ainvoke(self, messages):
            captured["messages"] = list(messages)
            return await super().ainvoke(messages)

    model = CapturingModel([
        _tool_call("list_devices", {}, "cap-1"),
        AIMessage(content="完成", tool_calls=[]),
    ])
    builder = AgentGraphBuilder(model, knowledge_base=None, max_iterations=8)
    asyncio.run(builder.run([HumanMessage(content="x")], thread_id="t-types"))

    tool_msgs = [m for m in captured["messages"] if isinstance(m, ToolMessage)]
    assert tool_msgs, "工具结果应以 ToolMessage 回灌"
    assert tool_msgs[0].tool_call_id == "cap-1"
