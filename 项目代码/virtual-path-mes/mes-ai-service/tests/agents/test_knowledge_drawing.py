"""知识 / 图纸子图测试 — 固定链，不 bind_tools

覆盖：
- 知识子图：改写 → 检索 → 重排 → 父块展开 → 回答，全程零工具定义绑定
- 检索为空时的兜底文案
- 图片检索参与融合重排
- 图纸子图：字段正则抽取、版本对比、图纸库为空时重定向知识库
"""
from __future__ import annotations

import asyncio
from typing import Any, Dict, List

import pytest

from src.services.agents import specialist_drawing, specialist_knowledge, tool_runtime
from src.services.agents.state import initial_specialist_state
from src.services.drawings import DrawingStore, extract_fields_by_rules


class ScriptedModel:
    """按脚本返回 AIMessage；记录是否被 bind_tools 绑定过"""

    def __init__(self, contents: List[str]):
        self._contents = list(contents)
        self.bind_count = 0
        self.calls = 0

    def bind_tools(self, tools):
        self.bind_count += 1
        return self

    async def ainvoke(self, messages):
        from langchain_core.messages import AIMessage

        self.calls += 1
        content = self._contents.pop(0) if self._contents else "默认回复"
        return AIMessage(content=content)


class FakeKB:
    def __init__(self, results: List[Dict[str, Any]] | None = None):
        self.results = results or []
        self.queries: List[str] = []

    def search(self, query: str, top_k: int = 3) -> Dict[str, Any]:
        self.queries.append(query)
        return {"success": True, "query": query, "results": self.results}

    def retrieve_context(self, query: str, top_k: int = 2) -> str:
        return "资料：辊压机辊缝压力需保持在 ±5% 以内"


def _init(instruction: str, agent: str) -> Dict[str, Any]:
    return initial_specialist_state(
        {"agent": agent, "instruction": instruction, "index": 0}, instruction
    )


# ---------------------------------------------------------------- 知识子图


def test_knowledge_chain_binds_no_tools(monkeypatch):
    model = ScriptedModel(["辊压压实密度超差处理", "按手册：先检查辊缝压力闭环。"])
    kb = FakeKB([{"id": "d1", "title": "辊压机作业指导书", "page": 12,
                  "content": "辊缝压力应保持在 ±5% 以内", "score": 0.9}])

    async def fake_execute(name, args, headers=None):
        if name == "search_manual_images":
            return {"success": True, "results": [
                {"id": "img1", "title": "辊压机作业指导书", "page": 13,
                 "caption": "辊缝结构示意图", "score": 0.7}
            ]}
        return {"success": True, "results": []}

    monkeypatch.setattr(tool_runtime, "execute_tool", fake_execute)
    # knowledge 子图直接 import execute_tool，需在模块上替换
    monkeypatch.setattr(specialist_knowledge, "execute_tool", fake_execute, raising=False)

    graph, definitions = specialist_knowledge.build(model, kb, 1)
    assert definitions == []
    assert model.bind_count == 0  # 固定链不 bind_tools

    result = asyncio.run(graph.ainvoke(_init("辊压压实密度超差了怎么办", "knowledge")))

    assert model.bind_count == 0
    assert result["rewritten_query"] == "辊压压实密度超差处理"
    assert [s["tool"] for s in result["steps"]] == ["query_device_docs", "search_manual_images"]
    assert result["content"] == "按手册：先检查辊缝压力闭环。"


def test_knowledge_empty_result_gives_fallback():
    model = ScriptedModel(["改写后的问题"])
    kb = FakeKB([])

    graph, _ = specialist_knowledge.build(model, kb, 1)

    async def fake_execute(name, args, headers=None):
        return {"success": True, "results": []}

    import src.services.agents.specialist_knowledge as mod

    original = mod.execute_tool if hasattr(mod, "execute_tool") else None
    try:
        mod.execute_tool = fake_execute  # type: ignore[attr-defined]
        result = asyncio.run(graph.ainvoke(_init("不存在的问题", "knowledge")))
    finally:
        if original is not None:
            mod.execute_tool = original
        else:
            delattr(mod, "execute_tool")

    assert "未检索到" in result["content"]


def test_knowledge_rerank_dedupes_and_expands_parent():
    from src.services.agents.specialist_knowledge import _node_expand, _node_rerank

    state = {
        "candidates": [
            {"id": "c1", "parent_id": "p1", "content": "短", "score": 0.9},
            {"id": "c1", "content": "重复分块", "score": 0.5},
            {"id": "p1", "content": "父块完整内容，包含上下文", "score": 0.1},
        ]
    }
    ranked = _node_rerank(state)
    expanded = _node_expand({**state, **ranked})

    ids = [c["id"] for c in ranked["candidates"]]
    assert ids.count("c1") == 1
    c1 = next(c for c in expanded["candidates"] if c["id"] == "c1")
    assert c1["content"].startswith("父块完整内容")


# ---------------------------------------------------------------- 图纸子图


def test_extract_fields_by_rules():
    text = "图号：DR-BAT-007\n版本：B\n材质：304不锈钢\n公差：±0.02mm\n尺寸：120x80x15"
    fields = extract_fields_by_rules(text)

    assert fields["drawing_no"] == "DR-BAT-007"
    assert fields["version"] == "B"
    assert fields["material"] == "304不锈钢"
    assert "±0.02" in fields["tolerance"]
    assert "120x80x15" in fields["key_dims"]


def test_drawing_version_compare(tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.drawings.FALLBACK_JSON", tmp_path / "drawings.json")
    store = DrawingStore()
    store._json_mode = True

    store.save({"id": "1", "drawing_no": "DR-1", "version": "A", "title": "壳体",
                "fields": {"material": "304", "tolerance": "±0.05"},
                "extract_state": "ready"})
    store.save({"id": "2", "drawing_no": "DR-1", "version": "B", "title": "壳体",
                "fields": {"material": "316L", "tolerance": "±0.05", "key_dims": "120x80"},
                "extract_state": "ready"})

    diff = store.compare_versions("DR-1", "A", "B")

    assert diff["success"] is True
    assert diff["added"] == {"key_dims": "120x80"}
    assert diff["changed"]["material"] == {"from": "304", "to": "316L"}
    assert diff["removed"] == {}
    assert diff["change_count"] == 2


def test_drawing_search_and_redirect(tmp_path, monkeypatch):
    monkeypatch.setattr("src.services.drawings.FALLBACK_JSON", tmp_path / "drawings.json")
    monkeypatch.setattr("src.services.drawings.drawing_store", DrawingStore())
    from src.services import drawings as dr_mod

    dr_mod.drawing_store._json_mode = True
    dr_mod.drawing_store.save({"id": "1", "drawing_no": "DR-1", "version": "A",
                               "title": "壳体图", "fields": {}, "extract_state": "ready"})

    monkeypatch.setattr("src.services.agents.specialist_drawing.drawing_store",
                        dr_mod.drawing_store, raising=False)
    # specialist_drawing 内部 from src.services.drawings import drawing_store → 用模块属性
    graph, definitions = specialist_drawing.build(ScriptedModel(["结论"]), None, 1)
    assert definitions == []

    result = asyncio.run(graph.ainvoke(_init("DR-1 的材质是什么", "drawing")))
    assert result["candidates"][0]["drawing_no"] == "DR-1"
    assert result["finished"] is True


def test_drawing_redirects_to_kb_when_empty(monkeypatch):
    import src.services.drawings as dr_mod

    store = DrawingStore.__new__(DrawingStore)
    store._json_mode = True
    monkeypatch.setattr(dr_mod, "drawing_store", store)
    monkeypatch.setattr(store, "_read_json", lambda: [])
    monkeypatch.setattr("src.services.agents.specialist_drawing.drawing_store", store,
                        raising=False)

    graph, _ = specialist_drawing.build(ScriptedModel(["不该被调用"]), FakeKB(), 1)
    result = asyncio.run(graph.ainvoke(_init("DR-999 的尺寸", "drawing")))

    assert result["finished"] is True
    assert result["fields"]["redirected"] is True
    assert "未检索到" in result["content"]


def test_version_hint_parsing():
    assert specialist_drawing._extract_version_hint("从V1到V2改了什么") == ("V1", "V2")
    assert specialist_drawing._extract_version_hint("A版和B版对比") == ("A", "B")
    assert specialist_drawing._extract_version_hint("没有版本信息") == (None, None)
