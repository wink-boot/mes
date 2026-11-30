"""检查点存储测试 — 用 InMemoryBackend 驱动，不连 MySQL

覆盖：
- put → get_tuple 往返（checkpoint / metadata / parent_config）
- 无 checkpoint_id 取最新；指定不存在的 id 返回 None
- pending_writes 按 writes_sort_key 排序
- 负索引走 WRITES_IDX_MAP；普通重复写入被忽略
- list 的 before / limit
- delete_thread 两表清空
- 异步方法委托
- 用该 saver 编译图跑两轮，消息累积正常
- 主 saver 抛错 → FallbackCheckpointSaver 自动降级
"""
from __future__ import annotations

import asyncio
from typing import Annotated, Any, Dict, List, TypedDict

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.checkpoint.base import ChannelVersions, Checkpoint, CheckpointMetadata
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from src.services.agents.checkpoint_mysql import (
    FallbackCheckpointSaver,
    InMemoryBackend,
    MySQLCheckpointSaver,
)


def _saver() -> MySQLCheckpointSaver:
    backend = InMemoryBackend()
    backend.setup()
    return MySQLCheckpointSaver(backend)


def _put(saver: MySQLCheckpointSaver, ckpt_id: str, *, ns: str = "", thread: str = "t-1",
         step: int = 0, parent: str | None = None, values: Dict[str, Any] | None = None):
    config = {"configurable": {"thread_id": thread, "checkpoint_ns": ns}}
    if parent:
        config["configurable"]["checkpoint_id"] = parent
    checkpoint: Checkpoint = {
        "v": 1,
        "id": ckpt_id,
        "ts": "2026-11-20T00:00:00+00:00",
        "channel_values": {"messages": [], **(values or {})},
        "channel_versions": {},
        "versions_seen": {},
        "pending_sends": [],
    }
    metadata: CheckpointMetadata = {"source": "loop", "step": step, "writes": {}}
    return saver.put(config, checkpoint, metadata, {})


# ---------------------------------------------------------------- 1


def test_put_get_roundtrip():
    saver = _saver()
    _put(saver, "ck1", values={"counter": 3})
    out = saver.get_tuple({"configurable": {"thread_id": "t-1", "checkpoint_id": "ck1"}})

    assert out is not None
    assert out.checkpoint["channel_values"]["counter"] == 3
    assert out.metadata["step"] == 0
    assert out.config["configurable"]["checkpoint_id"] == "ck1"


def test_parent_config_linked():
    saver = _saver()
    _put(saver, "ck1")
    _put(saver, "ck2", parent="ck1", step=1)

    out = saver.get_tuple({"configurable": {"thread_id": "t-1", "checkpoint_id": "ck2"}})
    assert out is not None
    assert out.parent_config["configurable"]["checkpoint_id"] == "ck1"


# ---------------------------------------------------------------- 2


def test_latest_without_checkpoint_id():
    saver = _saver()
    _put(saver, "ck1")
    _put(saver, "ck3")
    _put(saver, "ck2")

    out = saver.get_tuple({"configurable": {"thread_id": "t-1"}})
    assert out is not None
    assert out.config["configurable"]["checkpoint_id"] == "ck3"


def test_missing_or_unknown_id_returns_none():
    saver = _saver()
    _put(saver, "ck1")

    assert saver.get_tuple({"configurable": {"thread_id": "nope"}}) is None
    assert saver.get_tuple(
        {"configurable": {"thread_id": "t-1", "checkpoint_id": "missing"}}
    ) is None


# ---------------------------------------------------------------- 3


def test_pending_writes_sorted():
    saver = _saver()
    _put(saver, "ck1")
    config = {"configurable": {"thread_id": "t-1", "checkpoint_ns": "",
                               "checkpoint_id": "ck1"}}

    saver.put_writes(config, [("b", 2)], task_id="task-b", task_path="p")
    saver.put_writes(config, [("a", 1)], task_id="task-a", task_path="p")

    out = saver.get_tuple({"configurable": {"thread_id": "t-1", "checkpoint_id": "ck1"}})
    assert out is not None
    assert [w[1] for w in out.pending_writes] == ["a", "b"]


def test_negative_index_uses_writes_idx_map():
    saver = _saver()
    _put(saver, "ck1")
    config = {"configurable": {"thread_id": "t-1", "checkpoint_ns": "",
                               "checkpoint_id": "ck1"}}

    saver.put_writes(config, [("__error__", "boom")], task_id="task-e")
    rows = saver.backend.list_writes("t-1", "", "ck1")
    assert rows[0]["idx"] == -1


def test_duplicate_positive_write_ignored():
    saver = _saver()
    _put(saver, "ck1")
    config = {"configurable": {"thread_id": "t-1", "checkpoint_ns": "",
                               "checkpoint_id": "ck1"}}

    saver.put_writes(config, [("a", 1)], task_id="task-a")
    saver.put_writes(config, [("a", 2)], task_id="task-a")

    out = saver.get_tuple({"configurable": {"thread_id": "t-1", "checkpoint_id": "ck1"}})
    assert out is not None
    assert [w[2] for w in out.pending_writes] == [1]


# ---------------------------------------------------------------- 4


def test_list_before_and_limit():
    saver = _saver()
    for cid in ("ck1", "ck2", "ck3", "ck4"):
        _put(saver, cid)

    all_rows = list(saver.list({"configurable": {"thread_id": "t-1"}}))
    assert [r.config["configurable"]["checkpoint_id"] for r in all_rows] == [
        "ck4", "ck3", "ck2", "ck1"
    ]

    limited = list(saver.list({"configurable": {"thread_id": "t-1"}}, limit=2))
    assert len(limited) == 2

    older = list(
        saver.list(
            {"configurable": {"thread_id": "t-1"}},
            before={"configurable": {"thread_id": "t-1", "checkpoint_id": "ck3"}},
        )
    )
    assert [r.config["configurable"]["checkpoint_id"] for r in older] == ["ck2", "ck1"]


def test_delete_thread_clears_both_tables():
    saver = _saver()
    _put(saver, "ck1")
    config = {"configurable": {"thread_id": "t-1", "checkpoint_ns": "",
                               "checkpoint_id": "ck1"}}
    saver.put_writes(config, [("a", 1)], task_id="task-a")

    saver.delete_thread("t-1")

    assert saver.get_tuple({"configurable": {"thread_id": "t-1"}}) is None
    assert saver.backend.list_writes("t-1", "", "ck1") == []


# ---------------------------------------------------------------- 5


def test_async_methods_delegate():
    saver = _saver()

    async def scenario():
        await saver.aput(
            {"configurable": {"thread_id": "t-a"}},
            {
                "v": 1, "id": "ck1", "ts": "2026-11-20T00:00:00+00:00",
                "channel_values": {}, "channel_versions": {}, "versions_seen": {},
                "pending_sends": [],
            },
            {"source": "loop", "step": 0, "writes": {}},
            {},
        )
        await saver.aput_writes(
            {"configurable": {"thread_id": "t-a", "checkpoint_ns": "", "checkpoint_id": "ck1"}},
            [("a", 1)], "task-a",
        )
        out = await saver.aget_tuple({"configurable": {"thread_id": "t-a"}})
        rows = [r async for r in saver.alist({"configurable": {"thread_id": "t-a"}})]
        await saver.adelete_thread("t-a")
        gone = await saver.aget_tuple({"configurable": {"thread_id": "t-a"}})
        return out, rows, gone

    out, rows, gone = asyncio.run(scenario())
    assert out is not None and len(out.pending_writes) == 1
    assert len(rows) == 1
    assert gone is None


# ---------------------------------------------------------------- 6


class ChatState(TypedDict):
    messages: Annotated[List[Any], add_messages]


def _chat_graph(saver):
    def node(state):
        return {"messages": [AIMessage(content="收到")]}

    graph = StateGraph(ChatState)
    graph.add_node("bot", node)
    graph.add_edge(START, "bot")
    graph.add_edge("bot", END)
    return graph.compile(checkpointer=saver)


def test_graph_runs_two_turns_with_saver():
    saver = _saver()
    app = _chat_graph(saver)
    config = {"configurable": {"thread_id": "t-graph"}}

    asyncio.run(app.ainvoke({"messages": [HumanMessage(content="第一轮")]}, config))
    state = asyncio.run(app.ainvoke({"messages": [HumanMessage(content="第二轮")]}, config))

    contents = [m.content for m in state["messages"]]
    assert contents == ["第一轮", "收到", "第二轮", "收到"]


def test_fallback_saver_survives_primary_failure():
    class BoomSaver:
        """同步/异步方法全抛错 —— 模拟 MySQL 中途掉线"""

        async def aget_tuple(self, config):
            raise RuntimeError("mysql down")

        async def aput(self, *args, **kwargs):
            raise RuntimeError("mysql down")

        async def aput_writes(self, *args, **kwargs):
            raise RuntimeError("mysql down")

        async def alist(self, *args, **kwargs):
            raise RuntimeError("mysql down")
            yield  # pragma: no cover

        async def adelete_thread(self, *args, **kwargs):
            raise RuntimeError("mysql down")

        def get_tuple(self, config):
            raise RuntimeError("mysql down")

        def put(self, *args, **kwargs):
            raise RuntimeError("mysql down")

        def put_writes(self, *args, **kwargs):
            raise RuntimeError("mysql down")

        def list(self, *args, **kwargs):
            raise RuntimeError("mysql down")

        def delete_thread(self, *args, **kwargs):
            raise RuntimeError("mysql down")

    from langgraph.checkpoint.memory import InMemorySaver

    saver = FallbackCheckpointSaver(BoomSaver(), InMemorySaver())
    app = _chat_graph(saver)
    config = {"configurable": {"thread_id": "t-degraded"}}

    state = asyncio.run(app.ainvoke({"messages": [HumanMessage(content="降级")]}, config))

    assert saver.degraded is True
    assert [m.content for m in state["messages"]] == ["降级", "收到"]
