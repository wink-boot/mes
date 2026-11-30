"""多 Agent 编排器 — 组装子图、分级超时、记忆回写、报告交付

对外只有一个入口对象，`agent_service` 按 `agent.multi_agent` 开关委托到这里。

职责边界：
- 子图构建：五个业务子智能体各自的 `build(model, kb, max_iterations)`
- 父图执行：`SupervisorGraphBuilder.run()`（含 Send 扇出 / 串行队列 / 汇总）
- 记忆：开跑前注入 `memory_text`，跑完 `create_task` 回写（不计入 100s 预算）
- 交付：复用既有 `ReportBuilder`，响应结构与单 Agent 路径完全一致
"""
from __future__ import annotations

import asyncio
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from src.services.agents.config import AgentSettings, get_settings
from src.services.agents.events import emit
from src.services.agents.memory import MemorySummarizer, SessionMemory
from src.services.agents.registry import AGENT_LABELS, MAX_ITERATIONS
from src.services.agents.supervisor_graph import SupervisorGraphBuilder

logger = logging.getLogger(__name__)


class MultiAgentOrchestrator:
    """多 Agent 编排器 — 构建一次、复用多次（图无状态，会话靠 thread_id 隔离）"""

    def __init__(
        self,
        model: Any,
        *,
        knowledge_base: Any = None,
        report_builder: Any = None,
        settings: Optional[AgentSettings] = None,
        memory: Optional[SessionMemory] = None,
        checkpointer: Any = None,
    ):
        self.model = model
        self.kb = knowledge_base
        self.report_builder = report_builder
        self.settings = settings or get_settings()
        self.memory = memory or SessionMemory(
            ttl_days=self.settings.memory.ttl_days,
            max_chars=self.settings.memory.max_chars,
        )
        self.summarizer = MemorySummarizer(model)
        self.checkpointer = checkpointer
        self._subgraphs: Dict[str, Any] = {}
        self._graph: Optional[SupervisorGraphBuilder] = None
        self._build()

    # ---------------- 构建 ----------------

    def _build(self) -> None:
        from src.services.agents import (
            specialist_device,
            specialist_drawing,
            specialist_knowledge,
            specialist_production,
            specialist_quality,
        )

        builders = {
            "production": specialist_production.build,
            "device": specialist_device.build,
            "quality": specialist_quality.build,
            "knowledge": specialist_knowledge.build,
            "drawing": specialist_drawing.build,
        }
        if not self.settings.drawing_enabled:
            builders.pop("drawing", None)

        for agent, builder in builders.items():
            try:
                compiled, _definitions = builder(
                    self.model, self.kb, MAX_ITERATIONS.get(agent, 3)
                )
                self._subgraphs[agent] = compiled
            except Exception as exc:
                logger.error("子智能体 %s 构建失败，本轮将跳过：%s", agent, exc)

        if not self._subgraphs:
            raise RuntimeError("没有任何子智能体构建成功，多 Agent 不可用")

        self._graph = SupervisorGraphBuilder(
            self.model,
            self._subgraphs,
            per_agent_timeout=self.settings.per_agent_timeout,
            global_timeout=self.settings.global_timeout,
            max_delegations=self.settings.max_delegations,
            checkpointer=self.checkpointer,
        )
        logger.info(
            "多 Agent 就绪：%s（per_agent=%.0fs, global=%.0fs）",
            ", ".join(self._subgraphs),
            self.settings.per_agent_timeout,
            self.settings.global_timeout,
        )

    @property
    def agents(self) -> List[str]:
        return list(self._subgraphs)

    # ---------------- 执行 ----------------

    async def run(
        self,
        message: str,
        *,
        history: Optional[List[Dict]] = None,
        session_id: Optional[str] = None,
        context: Optional[Dict[str, Any]] = None,
        user_id: str = "default",
        intent: str = "general_chat",
        intent_label: str = "",
        plan: Optional[List[Dict[str, Any]]] = None,
    ) -> Dict[str, Any]:
        """执行一轮多 Agent 任务 — 返回结构与单 Agent 路径同构"""
        if self._graph is None:
            return {
                "success": False,
                "content": "多 Agent 编排不可用，请检查模型配置",
                "steps": [],
                "plan": plan or [],
                "report": None,
                "intent": intent,
                "intent_label": intent_label,
                "session_id": session_id,
                "agents": [],
            }

        thread_id = session_id or f"anon-{uuid.uuid4().hex[:12]}"
        started = time.monotonic()
        emit(
            "agent_start",
            session_id=thread_id,
            intent=intent,
            intent_label=intent_label,
            message=message[:200],
        )

        memory_text = ""
        if self.settings.memory.enabled and session_id:
            try:
                memory_text = self.memory.load_context(
                    session_id, max_chars=self.settings.memory.max_chars
                )
            except Exception as exc:
                logger.debug("读取会话记忆失败：%s", exc)

        init = {
            "messages": [],
            "user_message": message,
            "context": context or {},
            "intent": intent,
            "intent_label": intent_label,
            "plan": plan or [],
            "memory_text": memory_text,
            "delegations": [],
            "pending": [],
            "results": [],
            "errors": [],
            "deadline": time.monotonic() + self.settings.global_timeout,
            "direct_answer": "",
            "final_content": "",
            "merged_steps": [],
            "confirmed": False,
        }

        try:
            result = await asyncio.wait_for(
                self._graph.run(init, thread_id=thread_id),
                timeout=self.settings.global_timeout + 5,
            )
        except asyncio.TimeoutError:
            logger.warning("多 Agent 编排超过 %.0fs", self.settings.global_timeout)
            return self._degraded(
                "任务执行超时，请缩小问题范围后重试。",
                intent,
                intent_label,
                thread_id,
                plan,
            )
        except Exception as exc:
            logger.exception("多 Agent 编排失败")
            return self._degraded(
                f"AI 服务执行失败：{exc}", intent, intent_label, thread_id, plan
            )

        steps = result.get("steps") or []
        agents = result.get("agents") or []
        content = result.get("content") or "任务已完成，请查看下方执行步骤。"

        report = None
        if self.report_builder is not None and steps:
            try:
                report = await asyncio.wait_for(
                    self.report_builder.build(intent, message, steps), timeout=15.0
                )
            except Exception as exc:
                logger.warning("报告生成失败（不影响主回复）：%s", exc)
                report = None

        emit("report", **(report or {}))
        elapsed = int((time.monotonic() - started) * 1000)
        payload = {
            "success": True,
            "content": content,
            "steps": steps,
            "plan": plan or [],
            "report": report,
            "intent": intent,
            "intent_label": intent_label,
            "session_id": thread_id,
            "agents": agents,
            "elapsed_ms": elapsed,
        }
        emit(
            "done",
            success=True,
            content=content,
            steps=steps,
            plan=plan or [],
            report=report,
            intent=intent,
            intent_label=intent_label,
            session_id=thread_id,
            agents=agents,
            timestamp=datetime.now(timezone.utc).isoformat(),
        )

        self._schedule_memory_write(thread_id, message, steps, content, user_id, intent, agents)
        logger.info(
            "多 Agent 完成：intent=%s agents=%s steps=%s %sms",
            intent,
            agents,
            len(steps),
            elapsed,
        )
        return payload

    def _degraded(
        self,
        content: str,
        intent: str,
        intent_label: str,
        thread_id: str,
        plan: Optional[List[Dict[str, Any]]],
    ) -> Dict[str, Any]:
        return {
            "success": False,
            "content": content,
            "steps": [],
            "plan": plan or [],
            "report": None,
            "intent": intent,
            "intent_label": intent_label,
            "session_id": thread_id,
            "agents": [],
        }

    # ---------------- 记忆回写 ----------------

    def _schedule_memory_write(
        self,
        session_id: str,
        message: str,
        steps: List[Dict[str, Any]],
        content: str,
        user_id: str,
        intent: str,
        agents: List[str],
    ) -> None:
        if not self.settings.memory.enabled or not session_id:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # 无事件循环（同步调用场景）→ 同步写规则版
            self._write_memory_sync(session_id, message, steps, content, user_id, intent, agents)
            return
        loop.create_task(
            self._write_memory(session_id, message, steps, content, user_id, intent, agents)
        )

    async def _write_memory(
        self,
        session_id: str,
        message: str,
        steps: List[Dict[str, Any]],
        content: str,
        user_id: str,
        intent: str,
        agents: List[str],
    ) -> None:
        try:
            turn = await self.summarizer.summarize(message, steps, content, agents)
            self.memory.write_turn(
                session_id, turn, user_id=user_id, intent=intent, agents=agents
            )
        except Exception as exc:  # 记忆失败绝不影响主流程
            logger.warning("会话记忆回写失败：%s", exc)

    def _write_memory_sync(self, *args: Any) -> None:
        from src.services.agents.memory import extract_by_rules

        session_id, message, steps, content, user_id, intent, agents = args
        try:
            turn = extract_by_rules(message, steps, content, agents)
            self.memory.write_turn(session_id, turn, user_id=user_id, intent=intent, agents=agents)
        except Exception as exc:
            logger.warning("会话记忆同步回写失败：%s", exc)

    # ---------------- 描述 ----------------

    @staticmethod
    def describe() -> Dict[str, Any]:
        """给 `/tools` 与健康检查用的子智能体清单"""
        return {
            "agents": [
                {"name": k, "label": v, "max_iterations": MAX_ITERATIONS.get(k, 3)}
                for k, v in AGENT_LABELS.items()
            ]
        }
