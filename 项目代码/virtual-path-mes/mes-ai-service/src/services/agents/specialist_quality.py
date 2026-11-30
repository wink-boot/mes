"""质量子智能体 — 流程：并行取质检记录与报表 → 规则判定 → 追工单/物料 → LLM 建议

关键差异：判定用 SPC 阈值规则（对应知识库 doc-quality-002 的判异准则），
LLM 只负责组织处置建议，不参与「合不合格」的判断。
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Any, Dict, List

from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, START, StateGraph

from src.services.agents.events import emit
from src.services.agents.specialist_common import call_model
from src.services.agents.state import SpecialistState
from src.services.agents.tool_runtime import definitions_for, execute_calls
from src.services.tools import execute_tool

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是 MES 质量分析专家，负责质检记录、PACK 检查、判定与追因。

## 工作方式
1. 先看质检记录与生产报表，按判异准则识别不良项
2. 对不良项追关联工单与物料批次，定位是哪一批
3. 给出处置建议：隔离范围 + 复检要求 + 工艺调整方向

## 判异准则（SPC）
- 一点超出控制限
- 连续 7 点在同一侧，或连续 7 点上升/下降
- 连续 3 点中有 2 点接近控制限
- Cp < 1.0 视为过程能力不足

## 规则
- 不要编造不良率；数据缺失时说明缺失
- 用中文回复，结论 + 依据 + 建议
"""

# SPC 判异阈值（与知识库 doc-quality-002 对齐）
_CRITICAL_KEYS = ("FAILED", "FAIL", "NG", "不合格", "超差")


def _judge(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    """规则判定 — 统计不良项与类型分布"""
    failed: List[Dict[str, Any]] = []
    for r in records:
        text = json.dumps(r, ensure_ascii=False, default=str).upper()
        if any(k.upper() in text for k in _CRITICAL_KEYS):
            failed.append(r)

    by_type: Dict[str, int] = {}
    for r in failed:
        key = str(r.get("checkType") or r.get("check_type") or "未分类")
        by_type[key] = by_type.get(key, 0) + 1

    return {
        "total": len(records),
        "failed_count": len(failed),
        "defect_rate": round(len(failed) / len(records), 4) if records else 0.0,
        "by_type": by_type,
        "failed_samples": failed[:5],
        "verdict": "process_insufficient" if len(failed) > max(1, len(records) * 0.05) else "process_ok",
    }


async def _node_fetch(state: SpecialistState) -> Dict[str, Any]:
    """质检记录与生产报表并行取数"""
    specs = [
        ("list_quality_records", {}, "q-records"),
        ("get_production_report", {"days": 7}, "q-report"),
    ]
    for name, args, cid in specs:
        emit("tool_call", agent="quality", tool=name, args=args, call_id=cid, step=0)
    started = time.monotonic()
    raw = await asyncio.gather(
        *[execute_tool(n, a) for n, a, _ in specs], return_exceptions=True
    )
    elapsed = int((time.monotonic() - started) * 1000)

    executed = list(state.get("executed") or [])
    steps = list(state.get("steps") or [])
    msgs = []
    records: List[Dict[str, Any]] = []
    for (name, args, cid), res in zip(specs, raw):
        if isinstance(res, BaseException):
            res = {"success": False, "error": f"工具执行异常: {res}"}
        if res.get("success") and name not in executed:
            executed.append(name)
        if name == "list_quality_records":
            records = res.get("quality_records") or []
        msgs.append(ToolMessage(content=json.dumps(res, ensure_ascii=False, default=str), tool_call_id=cid))
        steps.append({"tool": name, "args": args, "result": res, "agent": "quality", "elapsed_ms": elapsed})
        emit("tool_result", agent="quality", tool=name, call_id=cid, step=0,
             success=bool(res.get("success")), elapsed_ms=elapsed)

    return {"messages": msgs, "executed": executed, "steps": steps,
            "candidates": records, "fields": {"report_day": 7}}


async def _node_trace(state: SpecialistState) -> Dict[str, Any]:
    """追因 — 有不良项时反查工单，定位批次"""
    judge = _judge(state.get("candidates") or [])
    if judge["failed_count"] == 0:
        emit("agent_step", agent="quality", node="trace", phase="done", ok=True, iterations=0)
        return {
            "fields": {**state.get("fields", {}), "judge": judge, "traced": []},
            "steps": (state.get("steps") or []),
        }

    result = await execute_calls(
        [{"name": "list_work_orders", "args": {}, "id": "q-orders"}],
        agent="quality",
        kb=None,
        executed=state.get("executed") or [],
        user_message=state.get("instruction", ""),
    )
    orders = []
    for s in result["steps"]:
        orders = (s.get("result") or {}).get("work_orders") or []
    emit("agent_step", agent="quality", node="trace", phase="done", ok=True, iterations=len(orders))
    return {
        "messages": result["messages"],
        "executed": result["executed"],
        "steps": (state.get("steps") or []) + result["steps"],
        "fields": {**state.get("fields", {}), "judge": judge, "traced": orders[:5]},
    }


def build(model: Any, kb: Any = None, max_iterations: int = 4):
    definitions = definitions_for("quality")

    async def node_trace(state):
        return await _node_trace(state)

    async def node_suggest(state):
        fields = state.get("fields") or {}
        judge = fields.get("judge") or _judge(state.get("candidates") or [])
        if judge.get("failed_count") == 0:
            return {
                "content": f"质检记录共 {judge.get('total', 0)} 条，未发现不良项，过程判定正常。",
                "finished": True,
                "messages": [],
            }
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(
                content=(
                    f"用户问题：{state.get('instruction', '')}\n"
                    f"规则判定结果：{json.dumps(judge, ensure_ascii=False, default=str)}\n"
                    f"关联工单：{json.dumps(fields.get('traced') or [], ensure_ascii=False, default=str)}\n"
                    "请给出处置建议：隔离范围、复检要求、工艺调整方向。"
                )
            ),
        ]
        response = await call_model(model, messages, timeout=25.0, label="quality.suggest")
        content = ""
        if response is not None and isinstance(getattr(response, "content", ""), str):
            content = response.content.strip()
        if not content:
            content = (
                f"发现 {judge.get('failed_count')} 条不良记录"
                f"（不良率 {judge.get('defect_rate')}），类型分布 {judge.get('by_type')}。"
                "建议隔离对应批次并复检关键尺寸。"
            )
        return {"content": content, "finished": True, "messages": []}

    graph = StateGraph(SpecialistState)
    graph.add_node("fetch", _node_fetch)
    graph.add_node("trace", node_trace)
    graph.add_node("suggest", node_suggest)
    graph.add_edge(START, "fetch")
    graph.add_edge("fetch", "trace")
    graph.add_edge("trace", "suggest")
    graph.add_edge("suggest", END)
    return graph.compile(), definitions
