"""Agent 编排服务 — 任务理解 → 流程编排 → 工具调用 → 知识增强 → 多轮交互 → 结果交付

执行流水线：
  阶段一 任务理解: TaskPlanner 解析意图/实体/执行计划（含上轮焦点继承）
  阶段二 流程编排: LangGraph StateGraph（agent ⇄ tools 条件循环），去重防止重复调用
  阶段三 知识增强: 工具失败自动检索知识库兜底，知识类任务预注入上下文
  阶段四 结果交付: ReportBuilder 生成结构化交付报告（LLM + 规则兜底）
"""

import asyncio
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from src.services.llm_service import LLmService
from src.services.tools import TOOL_DEFINITIONS, TOOL_META, execute_tool
from src.services.knowledge_base import KnowledgeBase
from src.services.task_planner import TaskPlanner
from src.services.report_builder import ReportBuilder
from src.services.agent_graph import AgentGraphBuilder
from src.services.agents.config import get_settings
from src.services.agents.memory import init_memory_table
from src.services.agents.checkpoint_mysql import build_checkpointer, init_checkpoint_db

logger = logging.getLogger(__name__)

AGENT_SYSTEM_PROMPT = """你是一个虚拟路径MES系统的 AI 生产助理，集成了数字孪生能力。你的职责是帮助用户完成生产管理、设备监控、预测性维护等任务。

## 核心能力
1. **数字孪生监控**: 通过 get_device_digital_twin 获取设备完整孪生数据（3D模型、实时指标、健康评分）
2. **全工厂健康总览**: 通过 get_all_device_health 获取所有设备健康状态，识别异常
3. **告警分析**: 通过 get_device_alarms 获取设备历史告警，分析根因
4. **趋势分析**: 通过 get_device_trend 获取设备运行趋势，预判潜在故障
5. **知识增强**: 通过 query_device_docs 搜索设备手册和维修指南
6. **工单管理**: 通过 list_work_orders / get_work_order_detail / create_work_order 管理工单

## 工具使用规则
1. 用户询问设备状态时，优先使用 get_device_digital_twin 获取完整数字孪生数据
2. 用户要求总览时，使用 get_all_device_health 获取全工厂健康图
3. 发现异常设备时，自动调用 get_device_alarms 和 get_device_trend 深入分析
4. 结合知识库 query_device_docs 给出维修建议
5. 必要时自动创建工单 create_work_order
6. 同一工具不要重复调用；若工具参数不足（如缺少设备编码），先调用 list_devices 获取后再分析

## 数据分析规则（数字孪生增强版）
1. **健康评分**: 使用 get_all_device_health 的 health_score 排序，优先关注 critical 级别设备
2. **温度异常**: 标记 55°C 以上（偏高）和 70°C 以上（超标）的设备
3. **状态异常**: 标记 ALARM、OFFLINE、MAINTENANCE 状态
4. **趋势预警**: 如果设备温度持续上升，提前预警并建议维护
5. **主动闭环**: 检测到异常 → 查手册 → 创建工单，形成完整监控闭环

## 回复格式
- 用中文回复，专业清晰
- 数据用表格展示（设备名称 | 状态 | 温度 | 健康评分 | 建议）
- 异常设备标出具体数值和严重程度
- 给出可执行的操作建议（查看3D模型 / 创工单 / 查手册）

## 数字孪生闭环示例
用户: "检查工厂设备状态"
步骤: get_all_device_health → 发现 DEV-011（辊压机 02）critical
     → get_device_digital_twin("DEV-011") → 辊缝压力波动 8%，超出 ±5% 控制要求
     → get_device_alarms("DEV-011") → 查历史告警（辊缝压力波动 / 压实密度偏低）
     → query_device_docs("辊压压实密度超差处理") → 找到作业指导书
     → 建议: 立即创建维修工单并隔离当前极片卷
"""

# 允许重复调用的工具（多设备场景需要逐一查询）
_REPEATABLE_TOOLS = {"get_device_digital_twin", "get_device_alarms", "get_device_trend", "query_device_docs"}


class AgentService:
    """Agent 编排服务 — 四阶段流水线（LangGraph 编排）"""

    def __init__(self, llm_service: LLmService, knowledge_base: Optional[KnowledgeBase] = None):
        self.llm = llm_service
        self.kb = knowledge_base
        self.planner = TaskPlanner()
        self.report_builder = ReportBuilder(llm_service)
        self.max_iterations = 8
        self._graph: Optional[AgentGraphBuilder] = None
        self._multi: Optional[Any] = None
        self._settings = get_settings()

    @property
    def multi_agent_enabled(self) -> bool:
        """多 Agent 开关 — config.yaml:agent.multi_agent 或 AGENT_MULTI_AGENT"""
        return bool(self._settings.multi_agent)

    def _get_multi(self) -> Optional[Any]:
        """惰性构建多 Agent 编排器 —— 构建失败自动回退单图"""
        if self._multi is None and self.llm.is_agent_available():
            try:
                from src.services.agents.orchestrator import MultiAgentOrchestrator

                checkpointer = None
                if self._settings.checkpoint.enabled:
                    checkpointer = build_checkpointer(
                        enabled=True,
                        ttl_days=self._settings.checkpoint.ttl_days,
                        prune_keep_last=self._settings.checkpoint.prune_keep_last,
                    )
                self._multi = MultiAgentOrchestrator(
                    self.llm.langchain_model,
                    knowledge_base=self.kb,
                    report_builder=self.report_builder,
                    settings=self._settings,
                    checkpointer=checkpointer,
                )
            except Exception as e:
                logger.error(f"多 Agent 编排器构建失败，回退单 Agent：{e}")
                self._multi = None
                self._settings.multi_agent = False
        return self._multi

    def ensure_tables(self) -> None:
        """建 AI 相关表（检查点 / 语义记忆）—— 失败只告警"""
        init_checkpoint_db()
        init_memory_table()

    def _get_graph(self) -> Optional[AgentGraphBuilder]:
        """惰性构建 LangGraph —— 模型不可用时不建图，避免 500"""
        if self._graph is None and self.llm.is_agent_available():
            try:
                self._graph = AgentGraphBuilder(
                    self.llm.langchain_model,
                    knowledge_base=self.kb,
                    max_iterations=self.max_iterations,
                )
            except Exception as e:
                logger.error(f"LangGraph 构建失败: {e}")
                return None
        return self._graph

    async def run(self, message: str, history: Optional[List[Dict]] = None,
                  session_id: Optional[str] = None,
                  context: Optional[Dict[str, Any]] = None,
                  user_id: str = "default") -> Dict[str, Any]:
        """执行 Agent 任务 — 任务理解 → 编排执行 → 结果交付"""
        if not self.llm.is_available():
            return {
                "success": False,
                "content": "大模型服务暂不可用，请配置 DeepSeek API Key（DEEPSEEK_API_KEY）",
                "steps": [],
                "plan": [],
                "report": None,
                "intent": "general_chat",
            }

        # ============ 阶段一：任务理解 ============
        task = self.planner.parse(message, session_id)
        intent = task["intent"]
        plan = task["plan"]
        device_code = task["entities"].get("device_code")

        # 多 Agent 路径：任务理解仍由 TaskPlanner 完成（兜底路由用），执行交给 Supervisor
        multi = self._get_multi() if self.multi_agent_enabled else None
        if multi is not None:
            return await multi.run(
                message,
                history=history,
                session_id=session_id,
                context=context,
                user_id=user_id,
                intent=intent,
                intent_label=TaskPlanner.intent_label(intent),
                plan=plan,
            )

        messages: List[Any] = [SystemMessage(content=AGENT_SYSTEM_PROMPT)]

        # 页面上下文注入：用户当前所在页面/筛选/数据摘要，辅助 LLM 精准回答
        if context:
            messages.append(SystemMessage(
                content="## 用户当前所在页面与上下文\n"
                        + json.dumps(context, ensure_ascii=False, default=str),
            ))

        # 执行计划注入（流程编排提示）
        if plan:
            plan_text = "\n".join(
                f"{p['step']}. 调用 {p['tool']} — {p['purpose']}" for p in plan
            )
            messages.append(SystemMessage(
                content=f"## 本轮执行计划（可按实际情况灵活调整）\n{plan_text}",
            ))

        # 实体上下文注入（辅助 LLM 准确填参）
        if device_code:
            messages.append(SystemMessage(
                content=f"## 用户关注设备: {device_code}（涉及该设备的问题优先使用此编码）",
            ))

        # 知识增强：知识类任务预注入检索上下文，即使不调用工具也有知识可用
        if intent == "knowledge_query" and self.kb:
            kb_ctx = self.kb.retrieve_context(message, top_k=3)
            if kb_ctx:
                messages.append(SystemMessage(content=kb_ctx))

        if history:
            for h in history[-10:]:
                role, content = h.get("role"), h.get("content") or ""
                if role == "user":
                    messages.append(HumanMessage(content=content))
                elif role == "assistant":
                    messages.append(AIMessage(content=content))
        messages.append(HumanMessage(content=message))

        # ============ 阶段二 + 阶段三：LangGraph 编排执行 + 知识增强 ============
        graph = self._get_graph()
        steps: List[Dict] = []
        final_content: Optional[str] = None

        if graph is None:
            return {
                "success": False,
                "content": "AI 编排服务不可用，请确认 langgraph / langchain-openai 已安装并配置 DeepSeek API Key",
                "steps": [],
                "plan": plan,
                "report": None,
                "intent": intent,
                "intent_label": TaskPlanner.intent_label(intent),
                "session_id": session_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        # 每个会话一个 thread_id：显式入参优先，其次用对话历史派生，最后新建，
        # 保证同一会话的多轮状态由 LangGraph checkpointer 隔离且可复用。
        thread_id = session_id or f"anon-{uuid.uuid4().hex[:12]}"

        try:
            # 整体执行超时保护（LLM 多轮往返 + 工具调用），避免无限卡住
            result = await asyncio.wait_for(
                graph.run(messages, thread_id=thread_id, user_message=message),
                timeout=100.0,
            )
            final_content = result["content"]
            steps = result["steps"]
        except asyncio.TimeoutError:
            logger.warning("Agent 编排执行超过 100s，提前返回已有结果")
            final_content = "任务执行超时，请稍后重试或缩小问题范围。"
        except Exception as e:
            logger.exception("Agent 执行失败（LangGraph / LLM 或工具异常）")
            return {
                "success": False,
                "content": "AI 服务执行失败，请稍后重试",
                "steps": steps,
                "plan": plan,
                "report": None,
                "intent": intent,
                "intent_label": TaskPlanner.intent_label(intent),
                "session_id": session_id,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }

        # ============ 阶段四：结果交付 ============
        report = await self.report_builder.build(intent, message, steps)

        return {
            "success": True,
            "content": final_content,
            "steps": steps,
            "plan": plan,
            "report": report,
            "intent": intent,
            "intent_label": TaskPlanner.intent_label(intent),
            "session_id": thread_id,
        }
