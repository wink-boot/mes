"""图纸子智能体 — 固定链：检索图纸 → 抽字段 → 版本对比 → 回答

**不 bind_tools、不走 ReAct**。版本对比是独立节点，不是工具调用。
图纸库为空 / 未命中时重定向到知识子图（标记 `redirected=True`），不空转。
"""
from __future__ import annotations

import json
import logging
from typing import Any, Dict, List

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from src.services.agents.events import emit
from src.services.agents.specialist_common import call_model
from src.services.agents.state import SpecialistState

logger = logging.getLogger(__name__)

ANSWER_PROMPT = """你是 MES 图纸与工艺文件助手。下面是检索到的图纸记录与字段抽取结果。

要求：
1. 回答图号、版本、材质、公差、关键尺寸时逐项列出
2. 涉及版本差异时，明确写出「新增 / 删除 / 变更」三类
3. 图纸库没有的资料不要编造
4. 用中文，先给结论"""

# 版本号可能是 A / B2 / V1 / 1.2 —— 字母与数字都要接受
_VERSION_TOKEN = r"(V?\d+(?:\.\d+)*|[A-Za-z])"

_VERSION_PATTERNS = (
    rf"从\s*{_VERSION_TOKEN}\s*版?\s*(?:到|改成|改为|变成)\s*{_VERSION_TOKEN}",
    rf"{_VERSION_TOKEN}\s*版?\s*(?:和|与|跟|及|vs\.?|对比)\s*{_VERSION_TOKEN}",
    r"V(\d+)\s*(?:相对|对比)\s*V(\d+)",
)


def _extract_version_hint(text: str) -> tuple[str, str] | tuple[None, None]:
    """从问题里识别「V1 到 V2」「A 版改 B 版」这类版本对比意图"""
    import re

    normalized = (text or "").replace("ｖ", "V")
    for pattern in _VERSION_PATTERNS:
        match = re.search(pattern, normalized, re.IGNORECASE)
        if not match:
            continue
        a, b = match.group(1), match.group(2)
        return (a.upper() if a.upper().startswith("V") else a,
                b.upper() if b.upper().startswith("V") else b)
    return None, None


async def _node_search(state: SpecialistState, kb: Any) -> Dict[str, Any]:
    from src.services.drawings import drawing_store

    query = state.get("rewritten_query") or state.get("instruction") or ""
    emit("tool_call", agent="drawing", tool="search_drawings",
         args={"query": query}, call_id="d-search", step=1)
    result = await drawing_store.search(query, top_k=10)
    emit("tool_result", agent="drawing", tool="search_drawings", call_id="d-search",
         step=1, success=bool(result.get("success")),
         elapsed_ms=0)

    drawings = result.get("drawings") or []
    steps = [{"tool": "search_drawings", "args": {"query": query},
              "result": result, "agent": "drawing"}]

    # 图纸库为空 → 重定向知识子图，不空转
    if not drawings:
        emit("agent_step", agent="drawing", node="search", phase="done",
             ok=False, redirected=True)
        fallback = ""
        if kb is not None:
            try:
                fallback = kb.retrieve_context(query, top_k=2)
            except Exception:
                fallback = ""
        content = "图纸库中未检索到相关图纸。"
        if fallback:
            content += f"\n已转向知识库检索，参考资料：\n{fallback}"
        return {"steps": steps, "content": content, "finished": True,
                "candidates": [], "fields": {"redirected": True}}

    return {"steps": steps, "candidates": drawings, "finished": False}


async def _node_extract(state: SpecialistState) -> Dict[str, Any]:
    """对首个命中图纸抽字段（已 ready 直接复用）"""
    from src.services.drawings import drawing_store

    drawings = state.get("candidates") or []
    if not drawings:
        return {}

    target = drawings[0]
    emit("tool_call", agent="drawing", tool="extract_drawing_fields",
         args={"drawing_id": target.get("id")}, call_id="d-extract", step=2)
    result = await drawing_store.extract_fields(target.get("id", ""))
    emit("tool_result", agent="drawing", tool="extract_drawing_fields",
         call_id="d-extract", step=2, success=bool(result.get("success")), elapsed_ms=0)

    return {
        "steps": (state.get("steps") or []) + [
            {"tool": "extract_drawing_fields", "args": {"drawing_id": target.get("id")},
             "result": result, "agent": "drawing"}
        ],
        "fields": {**result.get("fields", {}), "drawing_id": target.get("id"),
                   "extract_state": result.get("extract_state")},
    }


def _node_compare(state: SpecialistState) -> Dict[str, Any]:
    """版本对比 — 只在一个图号存在多版本、且问题里点名了版本时执行"""
    from src.services.drawings import drawing_store

    drawings = state.get("candidates") or []
    if not drawings:
        return {}

    by_no: Dict[str, List[Dict[str, Any]]] = {}
    for d in drawings:
        by_no.setdefault(str(d.get("drawing_no")), []).append(d)

    drawing_no, versions = None, []
    for no, items in by_no.items():
        if len(items) >= 2:
            drawing_no = no
            versions = sorted({str(i.get("version")) for i in items})
            break

    if not drawing_no:
        emit("agent_step", agent="drawing", node="compare", phase="done",
             ok=True, iterations=0)
        return {"steps": state.get("steps") or []}

    hint_from, hint_to = _extract_version_hint(state.get("instruction") or "")
    if hint_from and hint_from in versions:
        v1 = hint_from
    else:
        v1 = versions[0]
    if hint_to and hint_to in versions:
        v2 = hint_to
    else:
        v2 = versions[-1]
    if v1 == v2:
        return {"steps": state.get("steps") or []}

    diff = drawing_store.compare_versions(drawing_no, v1, v2)
    emit("agent_step", agent="drawing", node="compare", phase="done",
         ok=bool(diff.get("success")), iterations=diff.get("change_count", 0))
    return {
        "steps": (state.get("steps") or []) + [
            {"tool": "compare_versions", "args": {"drawing_no": drawing_no,
                                                  "from": v1, "to": v2},
             "result": diff, "agent": "drawing"}
        ],
    }


async def _node_answer(state: SpecialistState, model: Any) -> Dict[str, Any]:
    drawings = state.get("candidates") or []
    if not drawings:
        return {"content": state.get("content") or "图纸库中未检索到相关图纸。",
                "finished": True, "messages": []}

    payload = {
        "drawings": [
            {
                "drawing_no": d.get("drawing_no"),
                "version": d.get("version"),
                "title": d.get("title"),
                "product_model": d.get("product_model"),
                "part_no": d.get("part_no"),
            }
            for d in drawings[:6]
        ],
        "fields": state.get("fields") or {},
        "version_diff": [
            s.get("result")
            for s in (state.get("steps") or [])
            if s.get("tool") == "compare_versions"
        ],
    }
    response = await call_model(
        model,
        [
            SystemMessage(content=ANSWER_PROMPT),
            HumanMessage(
                content=f"用户问题：{state.get('instruction', '')}\n\n"
                        f"图纸资料：{json.dumps(payload, ensure_ascii=False, default=str)[:6000]}"
            ),
        ],
        timeout=25.0,
        label="drawing.answer",
    )
    content = ""
    if response is not None and isinstance(getattr(response, "content", ""), str):
        content = response.content.strip()
    if not content:
        content = _rule_answer(state)
    emit("agent_step", agent="drawing", node="answer", phase="done", ok=True)
    return {"content": content, "finished": True, "messages": []}


def _rule_answer(state: SpecialistState) -> str:
    lines = ["检索到的图纸："]
    for d in (state.get("candidates") or [])[:5]:
        lines.append(
            f"- {d.get('drawing_no')} {d.get('version')} 版《{d.get('title') or ''}》"
            f" 型号 {d.get('product_model') or '—'}"
        )
    fields = state.get("fields") or {}
    if fields and not fields.get("redirected"):
        lines.append("字段抽取：")
        for k in ("drawing_no", "version", "material", "tolerance", "key_dims"):
            if fields.get(k):
                lines.append(f"- {k}: {fields[k]}")
    for s in state.get("steps") or []:
        if s.get("tool") == "compare_versions":
            diff = s.get("result") or {}
            lines.append(
                f"版本对比 {diff.get('from_version')} → {diff.get('to_version')}："
                f"新增 {len(diff.get('added') or {})} 项、"
                f"删除 {len(diff.get('removed') or {})} 项、"
                f"变更 {len(diff.get('changed') or {})} 项"
            )
    return "\n".join(lines)


def build(model: Any, kb: Any = None, max_iterations: int = 1):
    async def node_search(state):
        return await _node_search(state, kb)

    async def node_extract(state):
        return await _node_extract(state)

    def node_compare(state):
        return _node_compare(state)

    async def node_answer(state):
        return await _node_answer(state, model)

    graph = StateGraph(SpecialistState)
    graph.add_node("search", node_search)
    graph.add_node("extract", node_extract)
    graph.add_node("compare", node_compare)
    graph.add_node("answer", node_answer)
    graph.add_edge(START, "search")
    graph.add_conditional_edges(
        "search",
        lambda s: END if s.get("finished") else "extract",
        {"extract": "extract", END: END},
    )
    graph.add_edge("extract", "compare")
    graph.add_edge("compare", "answer")
    graph.add_edge("answer", END)
    return graph.compile(), []
