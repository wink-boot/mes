"""父图 — Supervisor 路由 → Send 扇出 → 子图执行 → 合并 → 汇总 → 收口

拓扑：

    START → prepare → supervisor ──┬─ finish → finalize → END
                                   ├─ parallel   → Send("specialist") × N
                                   └─ sequential → Send("specialist") 第一个
                                   specialist ──┬─ pending 还有 → Send 下一个
                                                └─ 否则 → merge
    merge → synthesize → finalize → END

预算：Supervisor 18s、单个子图 30s、汇总 20s，总量仍由 Orchestrator 的 100s 兜底。
"""
from __future__ import annotations

import asyncio
import json
import logging
import time
from typing import Annotated, Any, Dict, List, Optional

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from src.services.agents.events import emit
from src.services.agents.registry import AGENT_LABELS, INTENT_TO_AGENTS
from src.services.agents.specialist_common import call_model
from src.services.agents.state import SpecialistState, SupervisorState
from src.services.agents.tool_runtime import bind_step_buffer, reset_step_buffer

logger = logging.getLogger(__name__)

SUPERVISOR_PROMPT = """你是 MES 生产助手的任务调度器。你的唯一职责是判断用户问题涉及哪些业务域，
并通过 delegate_tasks 把任务分派给对应的子智能体。你自己不查数据、不编造结论。

## 可用子智能体
- production（生产）：工单、产线、工位、BOM、物料、库存、排产、产量报表
- device（设备）：设备状态、数字孪生、健康总览、告警、趋势、故障诊断
- quality（质量）：质检记录、PACK 检查、不良判定、追因到工单与批次
- knowledge（知识）：设备手册、质量标准、工艺文档、规范查询、手册图片
- drawing（图纸）：图号检索、图纸字段抽取、图纸版本对比

## 派发规则
1. 一个独立业务域一条任务；不要把一个领域的活拆给两个子智能体
2. 「巡检 / 多台设备 / 全工厂」只派 device，不要按设备逐台扇出（成本翻倍）
3. 「查存量 / 排产 / 建单 / 物料齐套」→ production
4. 「这批电芯为什么不良 / CpK / 复检」→ quality
5. 「手册怎么写的 / 规范要求 / 保养周期」→ knowledge
6. 「图纸 / 图号 / 版本差异 / 尺寸标注」→ drawing
7. 只有出现 2 个以上不同业务域时才用 parallel
8. 「针对你发现的异常建工单」这类依赖前一步产出的，用 sequential
9. 不要把设备编码编出来；用户没给的不要在指令里出现具体编码
10. 问候、常识解释、对上一轮的追问 → 不要调用工具，直接回答
11. 最多派发 4 条任务

## 指令写法
每条 instruction 必须是自包含的中文句子：说清要查什么、要回答到什么程度。
例如：『查询 DEV-011 的最近告警并判断是否存在辊缝压力异常，给出可能原因』。

## 会话记忆
记忆块仅用于指代消解（如「那台设备」→ 具体编码）。
实时状态（温度、告警、工单进度）必须重新查，不能直接引用记忆里的数值。"""

DELEGATE_TASKS_SCHEMA: Dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "delegate_tasks",
        "description": "把用户任务拆分并派发给一个或多个业务子智能体；无需派发（闲聊/直接回答）时不要调用。",
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["parallel", "sequential"],
                    "description": "子任务相互独立选 parallel；后者依赖前者产出选 sequential",
                },
                "tasks": {
                    "type": "array",
                    "minItems": 1,
                    "maxItems": 4,
                    "items": {
                        "type": "object",
                        "properties": {
                            "agent": {
                                "type": "string",
                                "enum": list(AGENT_LABELS),
                                "description": "业务子智能体",
                            },
                            "instruction": {
                                "type": "string",
                                "description": "自包含中文指令，含设备编码与要回答的要点",
                            },
                            "device_code": {
                                "type": "string",
                                "description": "设备编码，如 DEV-011；无则空串",
                            },
                        },
                        "required": ["agent", "instruction"],
                    },
                },
            },
            "required": ["tasks"],
        },
    },
}

SYNTHESIZE_PROMPT = """你是 MES 生产助手。下面是多个业务子智能体并行/串行得出的结论。

请把它们整合成一段面向生产人员的中文回复：
1. 先给总体结论（一两句话）
2. 分业务域列出关键发现，保留具体数值
3. 若不同子智能体的结论有冲突，指出以哪条为准并说明依据
4. 最后给可执行建议

不要罗列执行步骤，步骤会单独展示。不要编造没有出现的数据。"""


def _per_agent_digest(result: Dict[str, Any], limit: int = 500) -> str:
    content = str(result.get("content") or "")
    return content[:limit]


class SupervisorGraphBuilder:
    """父图构建器 — 子图由调用方注入（各自定制流程）"""

    def __init__(
        self,
        model: Any,
        subgraphs: Dict[str, Any],
        *,
        per_agent_timeout: float = 30.0,
        global_timeout: float = 100.0,
        max_delegations: int = 4,
        checkpointer: Any = None,
    ):
        self.model = model
        self.subgraphs = subgraphs
        self.per_agent_timeout = per_agent_timeout
        self.global_timeout = global_timeout
        self.max_delegations = max_delegations
        # 子图运行中的步骤缓冲（index → steps），超时时用于保留已完成步骤
        self._buffers: Dict[int, List[Dict[str, Any]]] = {}
        self._compiled = self._compile(checkpointer)

    # ---------------- prepare ----------------

    async def _prepare(self, state: SupervisorState) -> Dict[str, Any]:
        messages: List[BaseMessage] = [SystemMessage(content=SUPERVISOR_PROMPT)]
        memory = state.get("memory_text") or ""
        if memory:
            messages.append(SystemMessage(content=memory))
        context = state.get("context") or {}
        if context:
            messages.append(
                SystemMessage(
                    content="## 用户当前所在页面与上下文\n"
                    + json.dumps(context, ensure_ascii=False, default=str)[:2000]
                )
            )
        plan = state.get("plan") or []
        if plan:
            plan_text = "\n".join(f"{p.get('step')}. {p.get('tool')} — {p.get('purpose')}" for p in plan)
            messages.append(SystemMessage(content=f"## 规则层建议的执行计划（可调整）\n{plan_text}"))
        messages.append(HumanMessage(content=state.get("user_message", "")))

        return {
            "messages": messages,
            "deadline": time.monotonic() + self.global_timeout,
            "delegations": [],
            "pending": [],
            "results": [],
            "errors": [],
            "mode": "parallel",
            "direct_answer": "",
            "final_content": "",
            "merged_steps": [],
            "confirmed": bool((state.get("context") or {}).get("confirmed")),
        }

    # ---------------- supervisor ----------------

    def _parse_delegations(self, tool_calls: List[Dict[str, Any]]) -> Tuple_:
        call = next((c for c in tool_calls if c.get("name") == "delegate_tasks"), None)
        if call is None:
            return [], "parallel", []
        args = call.get("args") or {}
        mode = args.get("mode") if args.get("mode") in ("parallel", "sequential") else "parallel"
        tasks = args.get("tasks")
        if not isinstance(tasks, list) or not tasks:
            raise ValueError("tasks 必须是非空数组")

        delegations: List[Dict[str, Any]] = []
        dropped: List[Dict[str, Any]] = []
        for i, t in enumerate(tasks[: self.max_delegations]):
            if not isinstance(t, dict):
                dropped.append({"agent": None, "reason": "task_not_object"})
                continue
            agent = t.get("agent")
            if agent not in AGENT_LABELS:
                logger.warning("Supervisor 返回未知子智能体 %s，已丢弃", agent)
                dropped.append({"agent": agent, "reason": "unknown_agent"})
                continue
            instruction = (t.get("instruction") or "").strip()
            if not instruction:
                dropped.append({"agent": agent, "reason": "empty_instruction"})
                continue
            delegations.append(
                {
                    "index": i,
                    "agent": agent,
                    "instruction": instruction,
                    "device_code": (t.get("device_code") or "").strip(),
                }
            )
        if not delegations:
            raise ValueError("没有合法的派发任务")
        return delegations, mode, dropped

    async def _supervisor(self, state: SupervisorState) -> Dict[str, Any]:
        started = time.monotonic()
        budget = min(18.0, max(1.0, state.get("deadline", time.monotonic() + 60) - time.monotonic() - 55))
        response: Optional[AIMessage] = await call_model(
            self.model.bind_tools([DELEGATE_TASKS_SCHEMA]),
            state["messages"],
            timeout=budget,
            label="supervisor",
        )
        latency = int((time.monotonic() - started) * 1000)

        if response is None:
            return self._fallback_route(state, "模型不可用或超时", latency)

        calls = [
            {"name": tc.get("name"), "args": tc.get("args") or {}}
            for tc in (response.tool_calls or [])
        ]
        if not calls:
            # 无需派发 → 直接回答（闲聊 / 常识）
            content = response.content if isinstance(response.content, str) else str(response.content)
            emit("supervisor", phase="direct", agents=[], mode="none", latency_ms=latency)
            return {
                "messages": [response],
                "direct_answer": content.strip() or "你好，我可以帮你查设备、工单、质量与图纸资料。",
            }

        try:
            delegations, mode, dropped = self._parse_delegations(calls)
        except ValueError as exc:
            return self._fallback_route(state, str(exc), latency)

        agents = [d["agent"] for d in delegations]
        emit("supervisor", phase="route", agents=agents, mode=mode, latency_ms=latency)
        out: Dict[str, Any] = {
            "messages": [response],
            "delegations": delegations,
            "mode": mode,
            "pending": delegations[1:] if mode == "sequential" else [],
        }
        if dropped:
            out["errors"] = [
                {"stage": "supervisor", "reason": d["reason"], "agent": d["agent"]}
                for d in dropped
            ]
        return out

    def _fallback_route(self, state: SupervisorState, reason: str, latency: int = 0) -> Dict[str, Any]:
        """路由失败 → TaskPlanner 意图兜底，保证永远有结果"""
        intent = state.get("intent") or "general_chat"
        agents = INTENT_TO_AGENTS.get(intent, [])
        error = {"stage": "supervisor", "reason": reason, "intent": intent}
        if not agents:
            emit("supervisor", phase="direct", agents=[], mode="none",
                 latency_ms=latency, fallback=True)
            return {
                "errors": [error],
                "direct_answer": "这个问题不需要查询系统数据。如果你需要看设备、工单、质量或图纸信息，告诉我具体对象。",
            }
        delegations = [
            {
                "index": i,
                "agent": a,
                "instruction": state.get("user_message", ""),
                "device_code": "",
            }
            for i, a in enumerate(agents)
        ]
        emit("supervisor", phase="route", agents=agents, mode="parallel",
             latency_ms=latency, fallback=True)
        logger.warning("Supervisor 路由兜底：%s → %s", reason, agents)
        return {"errors": [error], "delegations": delegations, "mode": "parallel", "pending": []}

    # ---------------- 扇出 ----------------

    def _route_after_supervisor(self, state: SupervisorState):
        # 直答也要经过 finalize，否则 final_content 为空（finalize 是唯一出口）
        if state.get("direct_answer") or not state.get("delegations"):
            return "finalize"
        delegations = state["delegations"]
        confirmed = bool(state.get("confirmed"))
        emit(
            "dispatch",
            mode=state.get("mode", "parallel"),
            tasks=[
                {
                    "index": d["index"],
                    "agent": d["agent"],
                    "instruction": d["instruction"],
                    "device_code": d.get("device_code", ""),
                }
                for d in delegations
            ],
        )
        if state.get("mode") == "parallel":
            return [self._send(d, [], confirmed) for d in delegations]
        # 串行：只发第一个，其余作为 rest 随 Send 带下去
        return self._send(delegations[0], delegations[1:], confirmed)

    @staticmethod
    def _send(task: Dict[str, Any], rest: List[Dict[str, Any]], confirmed: bool = False):
        """Send 携带「本任务 + 剩余队列」——子图出结果后由返回值推进，父图无需存队列"""
        return Send(
            "specialist",
            {
                "task": task,
                "index": task["index"],
                "confirmed": confirmed,
                "rest": list(rest or []),
            },
        )

    # ---------------- 子图执行 ----------------

    async def _specialist(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        task = payload.get("task") or payload
        rest = list(payload.get("rest") or [])
        index = int(task.get("index", 0))
        agent = task.get("agent", "")
        sub = self.subgraphs.get(agent)
        started = time.monotonic()
        emit("agent_step", agent=agent, index=index, node="start", phase="start", ok=True)

        if sub is None:
            emit("agent_step", agent=agent, index=index, node="start", phase="done", ok=False)
            return {
                "results": [
                    {"index": index, "agent": agent, "content": f"未知子智能体 {agent}",
                     "steps": [], "ok": False, "error": "unknown_agent"}
                ],
                "errors": [{"stage": "dispatch", "agent": agent, "reason": "unknown_agent"}],
                "pending": rest,
            }

        buffer: List[Dict[str, Any]] = []
        self._buffers[index] = buffer
        bind_step_buffer(buffer)
        init = _specialist_init(task, payload.get("confirmed", False))
        ok, content, steps, error = True, "", [], ""
        try:
            result = await asyncio.wait_for(
                sub.ainvoke(init, config={"recursion_limit": 24}),
                timeout=self.per_agent_timeout,
            )
            content = str(result.get("content") or "").strip()
            steps = list(result.get("steps") or [])
            ok = bool(content)
        except asyncio.TimeoutError:
            ok, error = False, "timeout"
            steps = list(buffer)
            content = _timeout_content(agent, steps)
            logger.warning("[%s] 子图超时 %.1fs，已保留 %d 步", agent, self.per_agent_timeout, len(steps))
        except Exception as exc:
            ok, error = False, str(exc)
            steps = list(buffer)
            logger.exception("[%s] 子图执行失败", agent)
        finally:
            reset_step_buffer()
            self._buffers.pop(index, None)

        elapsed = int((time.monotonic() - started) * 1000)
        emit("agent_step", agent=agent, index=index, node="done", phase="done",
             ok=ok, elapsed_ms=elapsed, iterations=len(steps))
        emit("agent_result", agent=agent, index=index, content=content[:500],
             steps_count=len(steps), ok=ok)

        return {
            "results": [
                {"index": index, "agent": agent, "content": content, "steps": steps,
                 "ok": ok, "error": error if not ok else ""}
            ],
            "errors": [{"stage": "specialist", "agent": agent, "reason": error}] if error else [],
            # 串行推进：这是本 Send 携带的剩余队列
            "pending": rest,
        }

    def _route_after_specialist(self, state: SupervisorState):
        pending = state.get("pending") or []
        if not pending:
            return "merge"
        return self._send(pending[0], pending[1:], bool(state.get("confirmed")))

    # ---------------- 合并 / 汇总 ----------------

    async def _merge(self, state: SupervisorState) -> Dict[str, Any]:
        results = sorted(state.get("results") or [], key=lambda r: r.get("index", 0))
        steps: List[Dict[str, Any]] = []
        for r in results:
            for s in r.get("steps") or []:
                steps.append({**s, "agent": r.get("agent"), "agent_index": r.get("index")})
        return {"merged_steps": steps}

    async def _synthesize(self, state: SupervisorState) -> Dict[str, Any]:
        results = sorted(state.get("results") or [], key=lambda r: r.get("index", 0))
        if not results:
            return {"final_content": "任务已完成，请查看下方执行步骤。"}
        if len(results) == 1:
            return {"final_content": results[0].get("content") or "任务已完成。"}

        remaining = state.get("deadline", time.monotonic()) - time.monotonic()
        if remaining < 12:
            return {"final_content": _rule_merge(results)}

        digest = "\n\n".join(
            f"### {AGENT_LABELS.get(r['agent'], r['agent'])}"
            f"{'（失败）' if not r.get('ok') else ''}\n{_per_agent_digest(r)}"
            for r in results
        )
        response = await call_model(
            self.model,
            [SystemMessage(content=SYNTHESIZE_PROMPT), HumanMessage(content=digest)],
            timeout=min(20.0, max(3.0, remaining - 8)),
            label="synthesize",
        )
        content = ""
        if response is not None and isinstance(getattr(response, "content", ""), str):
            content = response.content.strip()
        return {"final_content": content or _rule_merge(results)}

    async def _finalize(self, state: SupervisorState) -> Dict[str, Any]:
        content = (
            state.get("final_content")
            or state.get("direct_answer")
            or "任务已完成，请查看下方执行步骤。"
        )
        return {"final_content": content}

    # ---------------- 组图 ----------------

    def _compile(self, checkpointer: Any):
        graph = StateGraph(SupervisorState)
        graph.add_node("prepare", self._prepare)
        graph.add_node("supervisor", self._supervisor)
        graph.add_node("specialist", self._specialist)
        graph.add_node("merge", self._merge)
        graph.add_node("synthesize", self._synthesize)
        graph.add_node("finalize", self._finalize)

        graph.add_edge(START, "prepare")
        graph.add_edge("prepare", "supervisor")
        graph.add_conditional_edges(
            "supervisor", self._route_after_supervisor, ["specialist", "finalize"]
        )
        graph.add_conditional_edges("specialist", self._route_after_specialist, ["specialist", "merge"])
        graph.add_edge("merge", "synthesize")
        graph.add_edge("synthesize", "finalize")
        graph.add_edge("finalize", END)
        return graph.compile(checkpointer=checkpointer)

    async def run(self, init: Dict[str, Any], *, thread_id: str) -> Dict[str, Any]:
        config: Dict[str, Any] = {"recursion_limit": 40}
        if thread_id:
            config["configurable"] = {"thread_id": thread_id}
        state = await self._compiled.ainvoke(init, config=config)
        steps = state.get("merged_steps") or []
        return {
            "content": state.get("final_content") or "",
            "steps": steps,
            "errors": state.get("errors") or [],
            "agents": [r.get("agent") for r in sorted(
                state.get("results") or [], key=lambda x: x.get("index", 0)
            )],
            "results": state.get("results") or [],
        }


Tuple_ = tuple[List[Dict[str, Any]], str]


def _specialist_init(task: Dict[str, Any], confirmed: bool = False) -> Dict[str, Any]:
    from src.services.agents.state import initial_specialist_state

    init = initial_specialist_state({**task, "confirmed": confirmed}, task.get("instruction", ""))
    return init


def _timeout_content(agent: str, steps: List[Dict[str, Any]]) -> str:
    label = AGENT_LABELS.get(agent, agent)
    if not steps:
        return f"{label}子智能体执行超时，未取得数据，请稍后重试。"
    done = "、".join(dict.fromkeys(str(s.get("tool")) for s in steps))
    return f"{label}子智能体执行超时，已完成部分查询（{done}），结论可能不完整。"


def _rule_merge(results: List[Dict[str, Any]]) -> str:
    parts = []
    for r in results:
        label = AGENT_LABELS.get(r.get("agent"), r.get("agent"))
        content = (r.get("content") or "").strip()
        if content:
            parts.append(f"【{label}】{content}")
    return "\n\n".join(parts) or "任务已完成，请查看下方执行步骤。"
