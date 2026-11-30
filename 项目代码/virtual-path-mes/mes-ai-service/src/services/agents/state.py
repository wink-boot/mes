"""父图 / 子图状态定义与 reducer"""
from __future__ import annotations

import operator
from typing import Annotated, Any, Dict, List, Literal, TypedDict

from langchain_core.messages import BaseMessage
from langgraph.graph.message import add_messages


def merge_results(left: List[Dict[str, Any]] | None, right: List[Dict[str, Any]] | None) -> List[Dict[str, Any]]:
    """Send 扇出的 fan-in 合并

    LangGraph 不保证并行分支的合并顺序，因此按派发 index 排序；
    缺少 index 的条目排在最后，保持稳定（sort 是稳定的）。
    """
    merged = (left or []) + (right or [])
    return sorted(merged, key=lambda r: r.get("index", 1 << 30))


def merge_pending(left: List[Dict[str, Any]] | None, right: List[Dict[str, Any]] | None) -> List[Dict[str, Any]]:
    """串行队列的「后者覆盖」reducer

    并行扇出时多个 specialist 分支都会写这个键，普通 channel 会报
    「Can receive only one value per step」；配 reducer 后允许并发写，
    语义取最后写入那个（并行时各分支写的都是同一个空队列，结果一致）。
    """
    return list(right or [])


class SupervisorState(TypedDict):
    """父图状态"""

    messages: Annotated[List[BaseMessage], add_messages]
    user_message: str
    context: Dict[str, Any]
    intent: str
    intent_label: str
    plan: List[Dict[str, Any]]
    memory_text: str
    mode: Literal["parallel", "sequential"]
    delegations: List[Dict[str, Any]]
    pending: Annotated[List[Dict[str, Any]], merge_pending]
    results: Annotated[List[Dict[str, Any]], merge_results]
    errors: Annotated[List[Dict[str, Any]], operator.add]
    deadline: float
    direct_answer: str
    final_content: str
    confirmed: bool
    merged_steps: List[Dict[str, Any]]


class SpecialistState(TypedDict):
    """子图状态 — 五个子图共用外壳，内部节点各异"""

    messages: Annotated[List[BaseMessage], add_messages]
    instruction: str
    device_code: str
    agent: str
    index: int
    executed: List[str]
    steps: List[Dict[str, Any]]
    iteration: int
    max_iterations: int
    finished: bool
    user_message: str
    # 固定链专用
    rewritten_query: str
    candidates: List[Dict[str, Any]]
    fields: Dict[str, Any]
    # 生产子图写确认
    draft: Dict[str, Any]
    write_confirmed: bool
    # 结果
    content: str


def initial_specialist_state(task: Dict[str, Any], user_message: str = "") -> Dict[str, Any]:
    """构造子图首帧状态 — 每次派发独立，天然按子图隔离去重"""
    return {
        "messages": [],
        "instruction": task.get("instruction", ""),
        "device_code": task.get("device_code") or "",
        "agent": task.get("agent", ""),
        "index": int(task.get("index", 0)),
        "executed": [],
        "steps": [],
        "iteration": 0,
        "max_iterations": int(task.get("max_iterations", 4)),
        "finished": False,
        "user_message": user_message or task.get("instruction", ""),
        "rewritten_query": "",
        "candidates": [],
        "fields": {},
        "draft": {},
        "write_confirmed": bool(task.get("confirmed")),
        "content": "",
    }


def steps_with_agent(steps: List[Dict[str, Any]], agent: str) -> List[Dict[str, Any]]:
    """给子图产生的步骤补上 agent 标记（前端按子智能体分组）"""
    return [{**s, "agent": agent} for s in (steps or [])]
