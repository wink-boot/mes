"""设备子智能体 — 流程：定位设备 → 孪生/健康度并行取数 → 告警关联 → 诊断 → 结论

与通用 ReAct 的差别：
1. 定位与健康总览**不交给 LLM 决策**，规则直接跑（省一轮往返）
2. `get_device_digital_twin` 与 `get_all_device_health` 同一批发出去（共享墙钟）
3. 告警是独立关联节点，把「趋势 + 告警」拼成因果线索
4. LLM 只在最后一轮诊断里出现，且只做「补查缺失项 + 组织结论」
"""
from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Dict, Optional

from langchain_core.messages import HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from src.services.agents.events import emit
from src.services.agents.specialist_common import call_model
from src.services.agents.state import SpecialistState
from src.services.agents.tool_runtime import (
    definitions_for,
    execute_calls,
    extract_tool_calls,
)

logger = logging.getLogger(__name__)

SYSTEM_PROMPT = """你是 MES 设备运维专家，负责设备状态、数字孪生、告警与故障诊断。

## 工作方式
1. 定位设备后，先看数字孪生数据与全工厂健康总览
2. 发现异常 → 关联历史告警与运行趋势，判断因果
3. 需要处置方案时检索设备手册
4. 给出结论时必须引用具体数值（温度、健康评分、告警条数）

## 规则
- 不要编造设备编码；没有设备编码时先 list_devices 定位
- 同一工具不要重复调用
- 用中文回复，结论 + 依据 + 建议三段
"""

_DEVICE_RE = re.compile(r"(?:DEV|MES|CNC)[-_]?[A-Za-z0-9]{2,12}", re.IGNORECASE)


def _resolve_device_code(state: SpecialistState) -> Optional[str]:
    if state.get("device_code"):
        return state["device_code"]
    text = state.get("instruction") or ""
    match = _DEVICE_RE.findall(text)
    return match[0].upper() if match else None


async def _node_resolve(state: SpecialistState) -> Dict[str, Any]:
    code = _resolve_device_code(state)
    emit("agent_step", agent="device", node="resolve", phase="done", ok=bool(code), elapsed_ms=0)
    return {"device_code": code or "", "messages": [], "steps": state.get("steps") or []}


async def _node_fetch(state: SpecialistState) -> Dict[str, Any]:
    """并行取数：数字孪生与全工厂健康度**同时**发出，共享墙钟"""
    import json
    import time

    from langchain_core.messages import ToolMessage

    from src.services.tools import execute_tool

    code = state.get("device_code") or ""
    specs = [("get_all_device_health", {}, "dev-health")]
    if code:
        specs.insert(0, ("get_device_digital_twin", {"device_code": code}, "dev-twin"))

    for name, args, call_id in specs:
        emit("tool_call", agent="device", tool=name, args=args, call_id=call_id, step=0)

    started = time.monotonic()
    # 同一批并行发出 —— 两个取数互不依赖
    raw = await asyncio.gather(
        *[execute_tool(name, args) for name, args, _ in specs], return_exceptions=True
    )
    elapsed_ms = int((time.monotonic() - started) * 1000)

    executed = list(state.get("executed") or [])
    steps = list(state.get("steps") or [])
    new_messages = []
    for (name, args, call_id), res in zip(specs, raw):
        if isinstance(res, BaseException):
            res = {"success": False, "error": f"工具执行异常: {res}"}
        if res.get("success") and name not in executed:
            executed.append(name)
        payload = json.dumps(res, ensure_ascii=False, default=str)
        new_messages.append(ToolMessage(content=payload, tool_call_id=call_id))
        steps.append(
            {"tool": name, "args": args, "result": res, "agent": "device", "elapsed_ms": elapsed_ms}
        )
        emit(
            "tool_result",
            agent="device",
            tool=name,
            call_id=call_id,
            step=0,
            success=bool(res.get("success")),
            elapsed_ms=elapsed_ms,
        )

    emit("agent_step", agent="device", node="fetch", phase="done", ok=True, elapsed_ms=elapsed_ms)
    return {"messages": new_messages, "executed": executed, "steps": steps}


def _node_correlate(state: SpecialistState) -> Dict[str, Any]:
    """告警关联 — 从前面步骤里挑出异常设备编码，作为下一轮 LLM 的线索"""
    steps = state.get("steps") or []
    code = state.get("device_code") or ""
    alerts: list[Dict[str, Any]] = []

    for s in steps:
        result = s.get("result") or {}
        if s.get("tool") == "get_all_device_health":
            for d in result.get("devices") or []:
                if d.get("health_level") in ("critical", "warning") or d.get("status") in (
                    "ALARM",
                    "OFFLINE",
                ):
                    alerts.append(
                        {
                            "device_code": d.get("device_code"),
                            "status": d.get("status"),
                            "temperature": d.get("temperature"),
                            "health_score": d.get("health_score"),
                            "issues": d.get("issues", []),
                        }
                    )
        if s.get("tool") == "get_device_digital_twin":
            twin = result.get("digital_twin") or {}
            if twin.get("health_level") in ("critical", "warning"):
                alerts.append(
                    {
                        "device_code": twin.get("device_code"),
                        "status": twin.get("status"),
                        "temperature": twin.get("temperature"),
                        "health_score": twin.get("health_score"),
                        "issues": twin.get("health_issues", []),
                    }
                )

    summary = {"alert_count": len(alerts), "alerts": alerts[:10]}
    emit("agent_step", agent="device", node="correlate", phase="done",
         ok=bool(alerts), iterations=len(alerts), elapsed_ms=0)
    return {
        "candidates": alerts,
        "steps": steps + [{"tool": "correlate_alerts", "args": {}, "result": summary, "agent": "device"}],
    }


def _finish_with_rule(state: SpecialistState) -> Dict[str, Any]:
    alerts = state.get("candidates") or []
    if not alerts:
        return {
            "content": "当前没有处于告警或健康度异常的设备。",
            "finished": True,
            "messages": [],
        }
    lines = [
        f"- {a.get('device_code')} 状态 {a.get('status')}，健康评分 {a.get('health_score')}，"
        f"温度 {a.get('temperature')}°C" + (f"（{'、'.join(a.get('issues') or [])}）" if a.get("issues") else "")
        for a in alerts[:10]
    ]
    return {"content": "发现以下异常设备：\n" + "\n".join(lines), "finished": True, "messages": []}


def build(model: Any, kb: Any = None, max_iterations: int = 3):
    """编译设备子图"""
    definitions = definitions_for("device")

    async def node_resolve(state):
        return await _node_resolve(state)

    async def node_fetch(state):
        return await _node_fetch(state)

    def node_correlate(state):
        return _node_correlate(state)

    async def node_diagnose(state):
        alerts = state.get("candidates") or []
        if not alerts:
            return _finish_with_rule(state)

        # 诊断：一轮 LLM 决策 + 至多 max_iterations 轮工具补查
        executed = list(state.get("executed") or [])
        steps = list(state.get("steps") or [])
        msgs = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(
                content=(
                    f"用户问题：{state.get('instruction', '')}\n"
                    f"已发现异常：{alerts[:5]}\n"
                    "如需补充信息可调用工具（告警细节、运行趋势、设备手册），"
                    "否则直接输出诊断结论（现象 → 可能原因 → 处置建议）。"
                )
            ),
        ]
        iteration = 0
        while iteration < max_iterations:
            iteration += 1
            response = await call_model(
                model.bind_tools(definitions), msgs, timeout=25.0, label="device.diagnose"
            )
            if response is None:
                break
            msgs.append(response)
            calls = getattr(response, "tool_calls", None) or []
            if not calls:
                break
            result = await execute_calls(
                extract_tool_calls(response),
                agent="device",
                kb=kb,
                executed=executed,
                user_message=state.get("instruction", ""),
            )
            executed = result["executed"]
            steps.extend(result["steps"])
            msgs.extend(result["messages"])

        content = ""
        for m in reversed(msgs):
            text = getattr(m, "content", "")
            if isinstance(text, str) and text.strip() and not getattr(m, "tool_calls", None):
                content = text
                break
        if not content:
            content = _finish_with_rule(state)["content"]

        return {
            "messages": [],
            "steps": steps,
            "executed": executed,
            "content": content,
            "finished": True,
        }

    graph = StateGraph(SpecialistState)
    graph.add_node("resolve", node_resolve)
    graph.add_node("fetch", node_fetch)
    graph.add_node("correlate", node_correlate)
    graph.add_node("diagnose", node_diagnose)
    graph.add_edge(START, "resolve")
    graph.add_edge("resolve", "fetch")
    graph.add_edge("fetch", "correlate")
    graph.add_edge("correlate", "diagnose")
    graph.add_edge("diagnose", END)
    return graph.compile(), definitions
