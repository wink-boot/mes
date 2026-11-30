"""工具执行器 — 五个子图共用的执行核心

从原 `agent_graph._tools_node` 抽取而来，新增：
1. 工具定义按子图过滤（`definitions_for(agent)`），单图只绑自己的工具
2. `on_step` 回调：每个工具执行完即回调，超时也能保留已完成步骤
3. `emit("tool_call" / "tool_result")`：SSE 逐步展示
4. 去重按子图隔离：`executed` 由调用方传入（每子图独立）
"""
from __future__ import annotations

import json
import logging
import time
from contextvars import ContextVar
from typing import Any, Callable, Dict, List, Optional, Sequence

from langchain_core.messages import AIMessage, BaseMessage, SystemMessage, ToolMessage

from src.services.agents.events import emit
from src.services.agents.registry import REPEATABLE_TOOLS, tools_for
from src.services.tools import TOOL_DEFINITIONS, TOOL_META, execute_tool

logger = logging.getLogger(__name__)

# 工具定义索引（按名查 schema）
_DEF_BY_NAME: Dict[str, Dict[str, Any]] = {
    d.get("function", {}).get("name", ""): d for d in TOOL_DEFINITIONS
}

# 单条结果进事件时的最大字符数（超出给截断预览，前端不至于卡死）
_MAX_EVENT_RESULT = 4000


# 子图超时保护用的步骤缓冲：父图在调用前绑定，工具执行时同步追加，
# 超时也能拿到「已经跑完的步骤」（contextvar 在同 task 内共享同一个 list）。
_step_buffer: ContextVar[Optional[List[Dict[str, Any]]]] = ContextVar(
    "agent_step_buffer", default=None
)


def bind_step_buffer(buf: List[Dict[str, Any]]) -> None:
    _step_buffer.set(buf)


def reset_step_buffer() -> None:
    _step_buffer.set(None)


def _record_step(step: Dict[str, Any]) -> None:
    buf = _step_buffer.get()
    if buf is not None:
        buf.append(step)


def definitions_for(agent: str, *, include: Optional[Sequence[str]] = None) -> List[Dict[str, Any]]:
    """取某子图绑定的工具定义（保持注册表顺序，跳过未知工具）"""
    names = list(include) if include is not None else tools_for(agent)
    out: List[Dict[str, Any]] = []
    for name in names:
        d = _DEF_BY_NAME.get(name)
        if d is None:
            logger.warning("子图 %s 绑定了未定义工具 %s，已跳过", agent, name)
            continue
        out.append(d)
    return out


def _json(result: Any) -> str:
    return json.dumps(result, ensure_ascii=False, default=str)


def _event_result(result: Dict[str, Any]) -> Dict[str, Any]:
    """事件内结果裁剪 — 超长不截断业务数据，只截断事件负载"""
    text = _json(result)
    if len(text) <= _MAX_EVENT_RESULT:
        return {"result": result}
    return {
        "truncated": True,
        "preview": text[:_MAX_EVENT_RESULT],
        "size": len(text),
    }


def extract_tool_calls(message: AIMessage) -> List[Dict[str, Any]]:
    """兼容 LangChain 的 tool_calls / dict 两种形态"""
    calls: List[Dict[str, Any]] = []
    for tc in getattr(message, "tool_calls", None) or []:
        name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", None)
        args = tc.get("args") if isinstance(tc, dict) else getattr(tc, "args", {})
        call_id = tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)
        if not name:
            continue
        if not isinstance(args, dict):
            args = {}
        calls.append({"name": name, "args": args, "id": call_id or f"call_{name}"})
    return calls


async def execute_calls(
    calls: Sequence[Dict[str, Any]],
    *,
    agent: str,
    kb: Any = None,
    executed: Optional[List[str]] = None,
    user_message: str = "",
    on_step: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """执行一批工具调用

    返回 `{messages, executed, steps, injected}`：
    - messages: ToolMessage + 知识库兜底注入的 SystemMessage
    - executed: 更新后的已成功工具名列表
    - steps: 本轮新增步骤（含时间与子图标记）
    - injected: 注入的知识库片段数量（便于测试）
    """
    executed = list(executed or [])
    steps: List[Dict[str, Any]] = []
    new_messages: List[BaseMessage] = []
    injected_systems: List[BaseMessage] = []
    injected = 0

    for call in calls:
        name, args, call_id = call["name"], call["args"], call["id"]
        started = time.monotonic()
        step_no = len(steps) + 1
        emit("tool_call", agent=agent, tool=name, args=args, call_id=call_id, step=step_no)
        logger.info("[%s] 调用工具: %s(%s)", agent, name, args)

        if name in executed and name not in REPEATABLE_TOOLS:
            result: Dict[str, Any] = {
                "success": False,
                "skipped": True,
                "error": f"工具 {name} 已执行过，请基于已有结果继续分析",
            }
        elif name == "query_device_docs" and kb is not None:
            result = kb.search(args.get("query", ""), top_k=3)
        else:
            try:
                result = await execute_tool(name, args)
            except Exception as exc:  # execute_tool 约定不抛，这里再兜一层
                logger.exception("[%s] 工具 %s 异常", agent, name)
                result = {"success": False, "error": f"工具执行异常: {exc}"}

        if not isinstance(result, dict):
            result = {"success": False, "error": "工具返回类型异常"}

        if result.get("success") and name not in executed:
            executed.append(name)

        # 知识增强：诊断类工具失败 → 检索知识库兜底注入
        if (
            not result.get("success")
            and TOOL_META.get(name, {}).get("kb_fallback")
            and kb is not None
            and name != "query_device_docs"
        ):
            try:
                kb_ctx = kb.retrieve_context(
                    args.get("device_code", "") or user_message, top_k=2
                )
            except Exception:
                kb_ctx = ""
            if kb_ctx:
                injected_systems.append(SystemMessage(content=kb_ctx))
                injected += 1

        elapsed_ms = int((time.monotonic() - started) * 1000)
        new_messages.append(ToolMessage(content=_json(result), tool_call_id=call_id))
        step = {
            "tool": name,
            "args": args,
            "result": result,
            "agent": agent,
            "elapsed_ms": elapsed_ms,
        }
        steps.append(step)
        _record_step(step)
        if on_step is not None:
            try:
                on_step(step)
            except Exception:  # 回调只做记录，失败不能影响执行
                logger.debug("on_step 回调失败", exc_info=True)

        emit(
            "tool_result",
            agent=agent,
            tool=name,
            call_id=call_id,
            step=step_no,
            success=bool(result.get("success")),
            skipped=bool(result.get("skipped")),
            elapsed_ms=elapsed_ms,
            **_event_result(result),
        )

    return {
        "messages": new_messages + injected_systems,
        "executed": executed,
        "steps": steps,
        "injected": injected,
    }
