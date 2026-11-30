"""生产子智能体 — 流程：解析任务 → 查询环（只读工具）→ 写操作确认 → 执行 → 汇总

关键差异：`create_work_order` **不在 ReAct 循环里**。循环只跑只读工具，
需要落库时进入 `confirm_write` 节点（发 `need_confirm` 事件），
只有请求带 `confirmed=true` 才真正执行，避免模型自作主张建单。
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from src.services.agents.events import emit
from src.services.agents.specialist_common import call_model, build_summarize_node
from src.services.agents.state import SpecialistState
from src.services.agents.tool_runtime import (
    definitions_for,
    execute_calls,
    extract_tool_calls,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是 MES 生产计划专家，负责工单、产线、工位、BOM、物料、库存、排产与报表。

## 工作方式
1. 先看清用户要查什么（工单进度 / 排产风险 / 物料齐套 / 产量报表）
2. 用只读工具拿数据；不要在没有数据时臆测数值
3. 需要新建工单时，只输出草稿（产品名 + 数量 + 优先级），由系统二次确认后才会落库

## 规则
- 不要调用 create_work_order 之外的写接口，也不要重复调用同一工具
- 结论必须带具体数值：计划/完成数量、齐套率、产线负载
- 用中文回复
"""

# 循环内禁止的写工具 —— 只能由 confirm_write 节点执行
WRITE_TOOLS = {"create_work_order"}

_READONLY_TOOLS = [t for t in definitions_for("production") if t["function"]["name"] not in WRITE_TOOLS]


def _draft_from_state(state: SpecialistState) -> Dict[str, Any]:
    """从指令里构造工单草稿（规则优先，避免为草稿多花一轮 LLM）"""
    text = state.get("instruction") or ""
    import re

    qty_match = re.search(r"(\d+)\s*(?:台|个|件|张|批|套)", text)
    qty = int(qty_match.group(1)) if qty_match else 1
    priority = "HIGH" if any(k in text for k in ("紧急", "立刻", "马上")) else "MEDIUM"
    product = "维修工单" if "维修" in text else ("质检工单" if "质检" in text else "生产工单")
    return {"productName": product, "planQuantity": qty, "priority": priority, "note": text[:200]}


async def _node_parse(state: SpecialistState) -> Dict[str, Any]:
    emit("agent_step", agent="production", node="parse", phase="done", ok=True)
    return {"draft": _draft_from_state(state), "messages": []}


async def _node_confirm_write(state: SpecialistState) -> Dict[str, Any]:
    """写操作确认 — 未带 confirmed 时只发草稿，不落库"""
    draft = state.get("draft") or _draft_from_state(state)
    if not state.get("write_confirmed"):
        emit("need_confirm", agent="production", action="create_work_order", draft=draft)
        return {
            "content": (
                "已生成工单草稿，确认后才会创建：\n"
                f"- 产品：{draft.get('productName')}\n"
                f"- 数量：{draft.get('planQuantity')}\n"
                f"- 优先级：{draft.get('priority')}\n"
                "请确认后重发请求（携带 confirmed=true）。"
            ),
            "finished": True,
        }
    return {"finished": False}


async def _node_execute_write(state: SpecialistState) -> Dict[str, Any]:
    draft = state.get("draft") or {}
    result = await execute_calls(
        [
            {
                "name": "create_work_order",
                "args": {
                    "productName": draft.get("productName"),
                    "planQuantity": draft.get("planQuantity"),
                    "priority": draft.get("priority"),
                },
                "id": "prod-create",
            }
        ],
        agent="production",
        kb=None,
        executed=state.get("executed") or [],
        user_message=state.get("instruction", ""),
    )
    ok = bool((result["steps"][0].get("result") or {}).get("success")) if result["steps"] else False
    emit("agent_step", agent="production", node="execute_write", phase="done", ok=ok)
    return {
        "messages": result["messages"],
        "executed": result["executed"],
        "steps": (state.get("steps") or []) + result["steps"],
    }


def build(model: Any, kb: Any = None, max_iterations: int = 4):
    definitions = _READONLY_TOOLS
    summarize = build_summarize_node(model, SYSTEM_PROMPT)

    async def node_parse(state):
        return await _node_parse(state)

    async def node_query(state):
        executed = list(state.get("executed") or [])
        steps = list(state.get("steps") or [])
        msgs: List[Any] = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=state.get("instruction", "")),
        ]
        iteration = 0
        while iteration < int(state.get("max_iterations", max_iterations)):
            iteration += 1
            response = await call_model(
                model.bind_tools(definitions), msgs, timeout=25.0, label="production.query"
            )
            if response is None:
                break
            msgs.append(response)
            calls = getattr(response, "tool_calls", None) or []
            if not calls:
                break
            result = await execute_calls(
                extract_tool_calls(response),
                agent="production",
                kb=kb,
                executed=executed,
                user_message=state.get("instruction", ""),
            )
            executed = result["executed"]
            steps.extend(result["steps"])
            msgs.extend(result["messages"])
        emit("agent_step", agent="production", node="query", phase="done", ok=True, iterations=iteration)
        return {"messages": msgs, "executed": executed, "steps": steps}

    def route_after_query(state: SpecialistState) -> str:
        text = state.get("instruction") or ""
        if any(k in text for k in ("创建", "新建", "开单", "下工单", "派单", "建一张", "维修单")):
            return "confirm_write"
        return "summarize"

    def route_after_confirm(state: SpecialistState) -> str:
        if state.get("finished"):
            return END
        return "execute_write"

    graph = StateGraph(SpecialistState)
    graph.add_node("parse", node_parse)
    graph.add_node("query", node_query)
    graph.add_node("confirm_write", _node_confirm_write)
    graph.add_node("execute_write", _node_execute_write)
    graph.add_node("summarize", summarize)
    graph.add_edge(START, "parse")
    graph.add_edge("parse", "query")
    graph.add_conditional_edges(
        "query", route_after_query, {"confirm_write": "confirm_write", "summarize": "summarize"}
    )
    graph.add_conditional_edges(
        "confirm_write", route_after_confirm, {"execute_write": "execute_write", END: END}
    )
    graph.add_edge("execute_write", "summarize")
    graph.add_edge("summarize", END)
    return graph.compile(), definitions
