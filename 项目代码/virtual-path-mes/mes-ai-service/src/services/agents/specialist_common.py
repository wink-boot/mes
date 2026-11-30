"""子图共用构件 — ReAct 循环 / LLM 收敛 / 消息拼装

五个子图流程不同，但都建立在同样的三块积木上：
1. `react_subgraph`：`agent ⇄ tools` 循环（生产/设备/质量使用，工具集各异）
2. `call_model`：一次 LLM 调用 + 超时 + 异常降级
3. `summarize`：把步骤压成一段中文结论

知识 / 图纸子图不使用 ReAct，因此只复用第 2、3 块。
"""
from __future__ import annotations

import asyncio
import logging
from typing import Any, Callable, Dict, List, Optional, Sequence

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph

from src.services.agents.events import emit
from src.services.agents.state import SpecialistState
from src.services.agents.tool_runtime import (
    definitions_for,
    execute_calls,
    extract_tool_calls,
)

logger = logging.getLogger(__name__)

_RECURSION_PER_ITERATION = 2


async def call_model(
    model: Any,
    messages: Sequence[BaseMessage],
    *,
    timeout: float = 20.0,
    label: str = "llm",
) -> Optional[AIMessage]:
    """一次模型调用 — 超时/异常返回 None，由调用方降级"""
    try:
        return await asyncio.wait_for(model.ainvoke(list(messages)), timeout=timeout)
    except asyncio.TimeoutError:
        logger.warning("%s 调用超时 %.1fs", label, timeout)
    except Exception as exc:
        logger.warning("%s 调用失败：%s", label, exc)
    return None


def _content_of(message: Any) -> str:
    if message is None:
        return ""
    content = getattr(message, "content", "")
    return content if isinstance(content, str) else str(content)


def build_summarize_node(
    model: Any,
    prompt: str,
    *,
    timeout: float = 20.0,
    fallback: str = "已完成本轮任务，请查看执行步骤。",
) -> Callable[[SpecialistState], Any]:
    """生成收敛节点 — 把 steps 交给 LLM 汇成一段结论；失败走规则拼接"""

    async def node(state: SpecialistState) -> Dict[str, Any]:
        steps = state.get("steps") or []
        if not steps:
            return {"content": state.get("content") or fallback, "finished": True}

        digest = _steps_digest(steps)
        messages = [
            SystemMessage(content=prompt),
            HumanMessage(
                content=(
                    f"用户问题：{state.get('instruction', '')}\n\n"
                    f"工具执行结果（JSON）：\n{digest}\n\n请据此给出结论。"
                )
            ),
        ]
        response = await call_model(model, messages, timeout=timeout, label="summarize")
        content = _content_of(response).strip() or _rule_summary(state, steps)
        return {"content": content, "finished": True, "messages": [response] if response else []}

    return node


def _steps_digest(steps: List[Dict[str, Any]], per_step: int = 900) -> str:
    import json

    parts = []
    for s in steps:
        try:
            payload = json.dumps(s.get("result", {}), ensure_ascii=False, default=str)
        except Exception:
            payload = str(s.get("result"))
        parts.append(f"- {s.get('tool')}: {payload[:per_step]}")
    return "\n".join(parts)


def _rule_summary(state: SpecialistState, steps: List[Dict[str, Any]]) -> str:
    ok = [s for s in steps if (s.get("result") or {}).get("success")]
    failed = [s for s in steps if not (s.get("result") or {}).get("success")]
    names = "、".join(dict.fromkeys(str(s.get("tool")) for s in ok)) or "无"
    text = f"已完成 {len(ok)} 项查询（{names}）。"
    if failed:
        text += f" 另有 {len(failed)} 项未取到数据，建议稍后重试。"
    return text


def react_subgraph(
    model: Any,
    *,
    agent: str,
    kb: Any = None,
    include_tools: Optional[Sequence[str]] = None,
    max_iterations: int = 4,
    system_prompt: str,
    on_step: Optional[Callable[[Dict[str, Any]], None]] = None,
):
    """构建 agent ⇄ tools 子图：只能调用本子图绑定的工具"""
    definitions = definitions_for(agent, include=include_tools)

    async def agent_node(state: SpecialistState) -> Dict[str, Any]:
        iteration = state.get("iteration", 0) + 1
        messages = list(state.get("messages") or [])
        if not messages:
            messages = [SystemMessage(content=system_prompt)]
            if state.get("device_code"):
                messages.append(
                    SystemMessage(content=f"## 当前设备编码: {state['device_code']}")
                )
            messages.append(HumanMessage(content=state.get("instruction", "")))
        llm = model.bind_tools(definitions)
        response = await call_model(llm, messages, timeout=25.0, label=f"{agent}.agent")
        if response is None:
            return {
                "messages": [AIMessage(content="模型暂不可用，已终止本轮分析。")],
                "iteration": iteration,
                "finished": True,
            }
        logger.info("[%s] 第 %s 轮，tool_calls=%s", agent, iteration, len(response.tool_calls or []))
        return {
            "messages": [response],
            "iteration": iteration,
            "finished": not bool(response.tool_calls),
        }

    async def tools_node(state: SpecialistState) -> Dict[str, Any]:
        last = (state.get("messages") or [None])[-1]
        calls = extract_tool_calls(last) if isinstance(last, AIMessage) else []
        result = await execute_calls(
            calls,
            agent=agent,
            kb=kb,
            executed=state.get("executed") or [],
            user_message=state.get("user_message", ""),
            on_step=on_step,
        )
        emit("agent_step", agent=agent, node="tools", phase="done",
             iterations=state.get("iteration", 0), ok=True)
        return {
            "messages": result["messages"],
            "executed": result["executed"],
            "steps": (state.get("steps") or []) + result["steps"],
        }

    def route(state: SpecialistState) -> str:
        if state.get("finished"):
            return "finish"
        if state.get("iteration", 0) >= state.get("max_iterations", max_iterations):
            return "finish"
        return "tools"

    graph = StateGraph(SpecialistState)
    graph.add_node("agent", agent_node)
    graph.add_node("tools", tools_node)
    graph.add_node("finish", build_summarize_node(model, system_prompt))
    graph.add_edge(START, "agent")
    graph.add_conditional_edges("agent", route, {"tools": "tools", "finish": "finish"})
    graph.add_edge("tools", "agent")
    graph.add_edge("finish", END)

    return graph.compile(), definitions


def recursion_limit(max_iterations: int, fixed_nodes: int = 0) -> int:
    """子图递归上限 — ReAct 每轮两跳，固定链按节点数"""
    return _RECURSION_PER_ITERATION * max_iterations + fixed_nodes + 6


async def run_parallel(tasks: List[Callable[[], Any]]) -> List[Any]:
    """并行执行并保持顺序；单个失败不影响其余"""
    results = await asyncio.gather(*[t() for t in tasks], return_exceptions=True)
    out: List[Any] = []
    for r in results:
        if isinstance(r, BaseException):
            logger.warning("并行任务失败：%s", r)
            out.append(None)
        else:
            out.append(r)
    return out
