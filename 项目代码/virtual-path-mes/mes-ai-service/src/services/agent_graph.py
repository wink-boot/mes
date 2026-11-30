"""LangGraph 编排层 — 自研四阶段流水线迁移到 StateGraph

图结构（与迁移前 while 循环行为等价）：

    START → prepare（提示词/上下文/计划/知识注入已由 AgentService 完成）
         → agent（LLM 决策：是否调用工具）
         → [条件边] tools（执行工具、去重、知识库兜底、结果回灌）
                    → agent …… 最多 max_iterations 轮
                    → finish（输出最终回复）

关键约束：
- 工具定义直接复用 tools.py 的 OpenAI 格式 TOOL_DEFINITIONS，不新增/不减少工具（19 个）。
- 非可重复工具在同一轮任务内只执行一次（_REPEATABLE_TOOLS 例外），与迁移前一致。
- 工具失败且 TOOL_META 标记 kb_fallback 的，自动检索知识库并把片段注入消息。
- 整体超时仍由 AgentService 的 asyncio.wait_for(100s) 兜底。
"""

import json
import logging
from typing import Annotated, Any, Dict, List, Optional, Sequence, TypedDict

from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from src.services.agents.events import emit
from src.services.agents.registry import REPEATABLE_TOOLS as _REPEATABLE_TOOLS
from src.services.tools import TOOL_DEFINITIONS, TOOL_META, execute_tool

logger = logging.getLogger(__name__)


class AgentState(TypedDict):
    """图状态 — messages 走 LangGraph 的 reducer，其余字段每轮覆盖写入"""

    messages: Annotated[List[BaseMessage], add_messages]
    # 本轮已执行成功的工具名（去重依据）
    executed: List[str]
    # 供报告层组装的结构化步骤 [{tool, args, result}]
    steps: List[Dict[str, Any]]
    # 循环计数与终止标记
    iteration: int
    max_iterations: int
    finished: bool
    # 原始用户输入（知识库兜底检索用）
    user_message: str


def _tool_result_to_json(result: Any) -> str:
    return json.dumps(result, ensure_ascii=False, default=str)


def _extract_tool_calls(message: AIMessage) -> List[Dict[str, Any]]:
    """兼容 LangChain 的 tool_calls 与遗留 tool_call_chunks"""
    calls: List[Dict[str, Any]] = []
    for tc in message.tool_calls or []:
        name = tc.get("name") if isinstance(tc, dict) else getattr(tc, "name", None)
        args = tc.get("args") if isinstance(tc, dict) else getattr(tc, "args", {})
        call_id = tc.get("id") if isinstance(tc, dict) else getattr(tc, "id", None)
        if not name:
            continue
        if not isinstance(args, dict):
            args = {}
        calls.append({"name": name, "args": args, "id": call_id or f"call_{name}"})
    return calls


class AgentGraphBuilder:
    """构建并缓存 LangGraph —— 图本身无状态，会话状态由 checkpointer 按 thread_id 隔离"""

    def __init__(self, model, knowledge_base=None, max_iterations: int = 8):
        self.model = model
        self.kb = knowledge_base
        self.max_iterations = max_iterations
        # InMemorySaver：进程内按 thread_id 保存多轮状态；重启后仅丢失轮内状态，
        # 对话正文仍由 MySQL（ai_chat_messages）持久化，不影响历史展示。
        self.checkpointer = InMemorySaver()
        self._compiled = self._compile()

    # ---------------- 节点 ----------------

    async def _agent_node(self, state: AgentState) -> Dict[str, Any]:
        iteration = state.get("iteration", 0) + 1
        llm = self.model.bind_tools(TOOL_DEFINITIONS)

        response: AIMessage = await llm.ainvoke(state["messages"])
        logger.info(
            "LangGraph agent 第 %s/%s 轮，tool_calls=%s",
            iteration,
            state.get("max_iterations", self.max_iterations),
            len(response.tool_calls or []),
        )

        return {
            "messages": [response],
            "iteration": iteration,
            "finished": not bool(response.tool_calls),
        }

    async def _tools_node(self, state: AgentState) -> Dict[str, Any]:
        last = state["messages"][-1]
        calls = _extract_tool_calls(last) if isinstance(last, AIMessage) else []

        executed = list(state.get("executed") or [])
        steps = list(state.get("steps") or [])
        new_messages: List[BaseMessage] = []
        injected_systems: List[BaseMessage] = []

        for call in calls:
            name, args, call_id = call["name"], call["args"], call["id"]
            logger.info("Agent 调用工具: %s(%s)", name, args)
            emit("tool_call", agent="", tool=name, args=args, call_id=call_id,
                 step=len(steps) + 1)

            # 去重：非可重复工具且已成功执行过 → 返回 skipped，不重复打后端
            if name in executed and name not in _REPEATABLE_TOOLS:
                result: Dict[str, Any] = {
                    "success": False,
                    "skipped": True,
                    "error": f"工具 {name} 已执行过，请基于已有结果继续分析",
                }
            else:
                if name == "query_device_docs" and self.kb is not None:
                    result = self.kb.search(args.get("query", ""), top_k=3)
                else:
                    result = await execute_tool(name, args)

                if result.get("success") and name not in executed:
                    executed.append(name)

                # 知识增强：诊断类工具失败 → 检索知识库兜底注入
                if (
                    not result.get("success")
                    and TOOL_META.get(name, {}).get("kb_fallback")
                    and self.kb is not None
                    and name != "query_device_docs"
                ):
                    kb_ctx = self.kb.retrieve_context(
                        args.get("device_code", "") or state.get("user_message", ""),
                        top_k=2,
                    )
                    if kb_ctx:
                        injected_systems.append(SystemMessage(content=kb_ctx))

            new_messages.append(
                ToolMessage(content=_tool_result_to_json(result), tool_call_id=call_id)
            )
            steps.append({"tool": name, "args": args, "result": result, "agent": ""})
            emit("tool_result", agent="", tool=name, call_id=call_id,
                 step=len(steps), success=bool(result.get("success")),
                 skipped=bool(result.get("skipped")))

        return {
            "messages": new_messages + injected_systems,
            "executed": executed,
            "steps": steps,
        }

    # ---------------- 路由 ----------------

    @staticmethod
    def _route_after_agent(state: AgentState) -> str:
        if state.get("finished"):
            return "finish"
        if state.get("iteration", 0) >= state.get("max_iterations", 8):
            logger.warning("LangGraph 达到 max_iterations=%s，强制收口", state.get("max_iterations"))
            return "finish"
        return "tools"

    # ---------------- 组图 ----------------

    def _compile(self):
        graph = StateGraph(AgentState)
        graph.add_node("agent", self._agent_node)
        graph.add_node("tools", self._tools_node)

        graph.add_edge(START, "agent")
        graph.add_conditional_edges(
            "agent",
            self._route_after_agent,
            {"tools": "tools", "finish": END},
        )
        graph.add_edge("tools", "agent")

        return graph.compile(checkpointer=self.checkpointer)

    # ---------------- 对外执行 ----------------

    async def run(
        self,
        messages: Sequence[BaseMessage],
        thread_id: str,
        user_message: str = "",
    ) -> Dict[str, Any]:
        """执行一轮任务，返回 {content, steps, iterations}"""
        state = await self._compiled.ainvoke(
            {
                "messages": list(messages),
                "executed": [],
                "steps": [],
                "iteration": 0,
                "max_iterations": self.max_iterations,
                "user_message": user_message,
                "finished": False,
            },
            config={"configurable": {"thread_id": thread_id}, "recursion_limit": 60},
        )

        final_content = ""
        for msg in reversed(state.get("messages") or []):
            if isinstance(msg, AIMessage) and (msg.content or "").strip() and not msg.tool_calls:
                final_content = msg.content if isinstance(msg.content, str) else str(msg.content)
                break
        if not final_content:
            for msg in reversed(state.get("messages") or []):
                if isinstance(msg, AIMessage) and msg.content:
                    final_content = msg.content if isinstance(msg.content, str) else str(msg.content)
                    break
        if not final_content:
            final_content = "任务已完成，请查看下方执行步骤。"

        return {
            "content": final_content,
            "steps": state.get("steps") or [],
            "iterations": state.get("iteration", 0),
        }
