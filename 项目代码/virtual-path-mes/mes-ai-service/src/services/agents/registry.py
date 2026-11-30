"""五个业务子智能体的注册表 — 工具绑定 / 标签 / 兜底路由

设计原则（与单 Agent 的差异）：
- 工具**按业务绑定、允许跨子图复用**：同一工具可出现在多个子图（如 query_device_docs
  既服务设备诊断，也服务质量追因），不做互斥切分。
- 每个子图有自己的执行流程（见 specialist_*.py），因此工具只是流程里的资源，
  不是子图的定义。

唯一工具 22 个，绑定合计 38 个。
"""
from __future__ import annotations

from typing import Dict, List

# 允许重复调用的工具（多设备/多关键词场景需要逐一查询）
REPEATABLE_TOOLS = {
    "get_device_digital_twin",
    "get_device_alarms",
    "get_device_trend",
    "query_device_docs",
    "search_manual_images",
}

AGENT_LABELS: Dict[str, str] = {
    "production": "生产",
    "device": "设备",
    "quality": "质量",
    "knowledge": "知识",
    "drawing": "图纸",
}

# 子图流程类型：react = agent⇄tools 循环；fixed = 固定检索链（不 bind_tools）
FLOW_KIND: Dict[str, str] = {
    "production": "react",
    "device": "react",
    "quality": "react",
    "knowledge": "fixed",
    "drawing": "fixed",
}

# 子图 → 工具绑定（允许重复，合计 38）
SPECIALISTS: Dict[str, List[str]] = {
    "production": [
        "list_work_orders",
        "get_work_order_detail",
        "create_work_order",
        "list_production_lines",
        "list_workstations",
        "list_boms",
        "list_materials",
        "get_inventory",
        "get_planning_board",
        "get_production_report",
        "list_process_templates",
        "query_device_docs",
    ],
    "device": [
        "list_devices",
        "get_device_detail",
        "get_device_digital_twin",
        "get_all_device_health",
        "get_device_alarms",
        "get_device_trend",
        "list_production_lines",
        "list_workstations",
        "list_process_templates",
        "get_production_report",
        "query_device_docs",
    ],
    "quality": [
        "list_quality_records",
        "get_production_report",
        "get_work_order_detail",
        "list_work_orders",
        "list_materials",
        "get_inventory",
        "query_device_docs",
    ],
    "knowledge": [
        "query_device_docs",
        "search_manual_images",
        "list_process_templates",
        "list_quality_records",
    ],
    "drawing": [
        "search_drawings",
        "extract_drawing_fields",
        "query_device_docs",
        "list_process_templates",
    ],
}

# 各子图 ReAct 循环上限（fixed 链不使用）
MAX_ITERATIONS: Dict[str, int] = {
    "production": 4,
    "device": 3,
    "quality": 4,
    "knowledge": 1,
    "drawing": 1,
}

# 兜底路由 — TaskPlanner 的 8 类意图 → 子图（LLM 路由失败时使用）
INTENT_TO_AGENTS: Dict[str, List[str]] = {
    "health_overview": ["device"],
    "device_monitor": ["device"],
    "alarm_diagnosis": ["device"],
    "work_order": ["production"],
    "knowledge_query": ["knowledge"],
    "analysis": ["quality", "device"],
    "inventory": ["production"],
    "general_chat": [],
}


def tools_for(agent: str) -> List[str]:
    """子图可用工具名列表（未知子图返回空列表）"""
    return list(SPECIALISTS.get(agent, []))


def tool_definition_names(definitions: List[dict]) -> List[str]:
    """从 OpenAI 工具定义里取工具名，供断言/日志使用"""
    return [d.get("function", {}).get("name", "") for d in definitions]


def unique_tool_names() -> List[str]:
    """全部唯一工具名（按注册表顺序去重）"""
    seen: List[str] = []
    for names in SPECIALISTS.values():
        for n in names:
            if n not in seen:
                seen.append(n)
    return seen


def binding_count() -> int:
    """绑定总数（含跨子图复用）"""
    return sum(len(v) for v in SPECIALISTS.values())
