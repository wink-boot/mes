"""Agent API 路由 — 智能生产助理"""

import asyncio
import json

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from datetime import datetime
import logging
import yaml
import os

from src.security import verify_token

from src.services.llm_service import LLmService
from src.services.knowledge_base import KnowledgeBase
from src.services.agent_service import AgentService
from src.services.conversation_store import conversation_store, init_db
from src.schemas.conversation import (
    ConversationListResponse, ConversationListItem,
    ConversationDetailResponse, ConversationResponse, MessageResponse,
    CreateConversationRequest, CreateConversationResponse,
    AddMessageRequest, AddMessageResponse, DeleteResponse,
)

logger = logging.getLogger(__name__)

config_path = os.path.join(os.path.dirname(__file__), "..", "..", "config.yaml")
try:
    with open(config_path, "r", encoding="utf-8") as f:
        config = yaml.safe_load(f)
except Exception:
    config = {"llm": {"model": "deepseek-chat"}}

llm_service = LLmService(config)
kb = KnowledgeBase()
agent_service = AgentService(llm_service, knowledge_base=kb)

router = APIRouter(prefix="/api/v1/agent", tags=["AI 生产助理"])


class AgentRequest(BaseModel):
    """Agent 请求模型"""
    message: str = Field(..., description="用户消息", min_length=1, max_length=2000)
    history: Optional[List[Dict[str, str]]] = Field(None, description="对话历史")
    session_id: Optional[str] = Field(None, description="会话ID（用于保持上下文）")
    context: Optional[Dict[str, Any]] = Field(None, description="页面上下文（用户所在页面/筛选/数据摘要）")


class AgentStep(BaseModel):
    """Agent 执行步骤"""
    tool: str = Field(..., description="调用的工具名称")
    args: Dict[str, Any] = Field(default_factory=dict, description="工具参数")
    result: Dict[str, Any] = Field(default_factory=dict, description="工具执行结果")
    # 产生该步骤的子智能体（production/device/quality/knowledge/drawing；旧单图为空串）
    agent: str = Field("", description="子智能体标识")
    elapsed_ms: int = Field(0, description="工具耗时（毫秒）")


class AgentPlanStep(BaseModel):
    """执行计划步骤"""
    step: int = Field(0, description="步骤序号")
    tool: str = Field("", description="建议工具")
    args: Dict[str, Any] = Field(default_factory=dict, description="建议参数")
    purpose: str = Field("", description="步骤目的")


class AgentReport(BaseModel):
    """结构化交付报告"""
    summary: str = Field("", description="执行结果摘要")
    key_points: List[str] = Field(default_factory=list, description="关键结论")
    tables: List[Dict[str, Any]] = Field(default_factory=list, description="数据表格")
    recommendations: List[str] = Field(default_factory=list, description="处置建议")
    follow_ups: List[str] = Field(default_factory=list, description="后续追问")


class AgentResponse(BaseModel):
    """Agent 响应模型"""
    success: bool = Field(..., description="是否成功")
    content: Optional[str] = Field(None, description="回复内容")
    steps: List[AgentStep] = Field(default_factory=list, description="执行步骤")
    plan: List[AgentPlanStep] = Field(default_factory=list, description="执行计划")
    report: Optional[AgentReport] = Field(None, description="结构化交付报告")
    intent: Optional[str] = Field(None, description="识别到的任务意图")
    intent_label: Optional[str] = Field(None, description="意图中文名")
    session_id: Optional[str] = Field(None, description="会话ID")
    # 参与本轮的子智能体（按派发顺序）；旧单 Agent 路径为空列表
    agents: List[str] = Field(default_factory=list, description="参与的子智能体")
    timestamp: datetime = Field(..., description="时间戳")


def _user_id_from(payload: Dict[str, Any]) -> str:
    """用户身份只认 JWT，不认前端传参"""
    return str(payload.get("userId") or payload.get("sub") or "default")


def _to_response(result: Dict[str, Any], request: AgentRequest) -> AgentResponse:
    """把编排结果映射成响应模型（/run 与 /stream 的 done 共用）"""
    steps = [
        AgentStep(
            tool=s.get("tool", ""),
            args=s.get("args", {}),
            result=s.get("result", {}),
            agent=s.get("agent", "") or "",
            elapsed_ms=int(s.get("elapsed_ms") or 0),
        )
        for s in result.get("steps", [])
    ]
    plan = [
        AgentPlanStep(step=p.get("step", 0), tool=p.get("tool", ""),
                      args=p.get("args", {}), purpose=p.get("purpose", ""))
        for p in result.get("plan", [])
    ]
    report = None
    if result.get("report"):
        r = result["report"]
        report = AgentReport(
            summary=r.get("summary", ""),
            key_points=r.get("key_points", []),
            tables=r.get("tables", []),
            recommendations=r.get("recommendations", []),
            follow_ups=r.get("follow_ups", []),
        )
    return AgentResponse(
        success=result.get("success", False),
        content=result.get("content"),
        steps=steps,
        plan=plan,
        report=report,
        intent=result.get("intent"),
        intent_label=result.get("intent_label"),
        # 回传 LangGraph thread_id（服务端可能在请求未带 session_id 时自行生成），
        # 前端据此在后续轮次复用同一会话状态
        session_id=result.get("session_id") or request.session_id,
        agents=result.get("agents") or [],
        timestamp=datetime.utcnow(),
    )


@router.post("/run", response_model=AgentResponse)
async def run_agent(request: AgentRequest, payload: Dict[str, Any] = Depends(verify_token)):
    """执行 Agent 任务

    接收用户自然语言指令，自动编排工具调用并返回结果。
    支持多步推理、工具调用、知识库查询。

    Args:
        request: Agent 请求（消息 + 历史记录）

    Returns:
        Agent 响应（回复内容 + 执行步骤）
    """
    try:
        if not llm_service.is_available():
            return AgentResponse(
                success=False,
                content="大模型服务暂不可用，请配置 DeepSeek API Key（DEEPSEEK_API_KEY）",
                session_id=request.session_id,
                timestamp=datetime.utcnow(),
            )
        result = await agent_service.run(
            message=request.message,
            history=request.history,
            session_id=request.session_id,
            context=request.context,
            user_id=_user_id_from(payload),
        )
        return _to_response(result, request)

    except Exception as e:
        logger.error(f"Agent 执行失败: {e}")
        raise HTTPException(status_code=500, detail=str(e))


class _QueueSink:
    """事件 sink → asyncio.Queue（有界；满则丢事件并告警，绝不阻塞编排）"""

    def __init__(self, queue: "asyncio.Queue", max_size: int = 256) -> None:
        self.queue = queue
        self.max_size = max_size
        self.dropped = 0

    def emit(self, event: str, payload: Dict[str, Any]) -> None:
        try:
            if self.queue.qsize() >= self.max_size:
                self.dropped += 1
                if self.dropped % 20 == 1:
                    logger.warning("SSE 事件队列已满，已丢弃 %s 条", self.dropped)
                return
            self.queue.put_nowait((event, payload))
        except Exception:
            pass


def _sse(event: str, payload: Dict[str, Any]) -> str:
    data = json.dumps(payload, ensure_ascii=False, default=str)
    return f"event: {event}\ndata: {data}\n\n"


@router.post("/stream")
async def stream_agent(request: AgentRequest, payload: Dict[str, Any] = Depends(verify_token)):
    """SSE 流式执行 — 逐步推送子智能体、工具调用与最终结果

    事件序列：agent_start → supervisor → dispatch → (agent_step|tool_call|tool_result)*
              → agent_result → report → done。`done` 的 data 与 `/run` 同构，前端以它为准。
    """
    from src.services.agents.config import get_settings
    from src.services.agents.events import bind_sink, reset_sink

    if not get_settings().multi_agent:
        raise HTTPException(status_code=501, detail="multi_agent disabled")

    queue: "asyncio.Queue" = asyncio.Queue()
    sink = _QueueSink(queue)

    async def producer() -> None:
        token = bind_sink(sink)
        try:
            result = await agent_service.run(
                message=request.message,
                history=request.history,
                session_id=request.session_id,
                context=request.context,
                user_id=_user_id_from(payload),
            )
            if result.get("success") is False and not result.get("steps"):
                queue.put_nowait(
                    (
                        "error",
                        {
                            "code": "llm_unavailable"
                            if "大模型" in str(result.get("content"))
                            else "internal",
                            "message": result.get("content") or "执行失败",
                        },
                    )
                )
                return
            response = _to_response(result, request)
            queue.put_nowait(("done", response.model_dump(mode="json")))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("流式执行失败")
            queue.put_nowait(("error", {"code": "internal", "message": str(exc)}))
        finally:
            reset_sink(token)
            queue.put_nowait(None)

    async def gen():
        task = asyncio.create_task(producer())
        try:
            while True:
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                if item is None:
                    break
                event, event_payload = item
                yield _sse(event, event_payload)
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/kb/categories")
async def get_kb_categories():
    """获取知识库分类列表"""
    return {
        "success": True,
        "categories": kb.get_all_categories(),
        "total_docs": len(kb.documents),
    }


@router.post("/kb/search")
async def search_kb(query: str, top_k: int = 3):
    """搜索知识库

    Args:
        query: 搜索关键词
        top_k: 返回结果数量

    Returns:
        匹配的知识库文档
    """
    return kb.search(query, top_k=top_k)


@router.get("/tools")
async def list_tools():
    """获取所有可用工具列表与子智能体分区"""
    from src.services.tools import TOOL_DEFINITIONS
    from src.services.agents.registry import AGENT_LABELS, SPECIALISTS

    return {
        "success": True,
        "tools": [
            {
                "name": t["function"]["name"],
                "description": t["function"]["description"],
            }
            for t in TOOL_DEFINITIONS
        ],
        # 子智能体 → 绑定工具（工具可在多个子图复用）
        "agents": [
            {
                "name": agent,
                "label": label,
                "tools": SPECIALISTS.get(agent, []),
            }
            for agent, label in AGENT_LABELS.items()
        ],
        "multi_agent": agent_service.multi_agent_enabled,
    }


# ========== 对话历史 CRUD ==========

@router.post("/conversations", response_model=CreateConversationResponse)
async def create_conversation(req: CreateConversationRequest, user_id: str = "default"):
    conv = await conversation_store.create_conversation(user_id=user_id, title=req.title)
    return CreateConversationResponse(
        conversation=ConversationListItem(
            id=conv["id"], title=conv["title"],
            created_at=conv["created_at"], updated_at=conv["updated_at"],
        )
    )


@router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(user_id: str = "default"):
    convs = await conversation_store.list_conversations(user_id=user_id)
    return ConversationListResponse(conversations=[
        ConversationListItem(id=c["id"], title=c["title"], created_at=c["created_at"], updated_at=c["updated_at"])
        for c in convs
    ])


@router.get("/conversations/{conv_id}", response_model=ConversationDetailResponse)
async def get_conversation(conv_id: str):
    conv = await conversation_store.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="对话不存在")
    return ConversationDetailResponse(conversation=ConversationResponse(
        id=conv["id"], user_id=conv.get("user_id", "default"),
        title=conv["title"], created_at=conv["created_at"], updated_at=conv["updated_at"],
        messages=[MessageResponse(
            id=m["id"], role=m["role"], content=m["content"],
            steps=m.get("steps", []) or [], created_at=m["created_at"],
        ) for m in conv.get("messages", [])],
    ))


@router.post("/conversations/{conv_id}/messages", response_model=AddMessageResponse)
async def add_message(conv_id: str, req: AddMessageRequest):
    conv = await conversation_store.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="对话不存在")
    await conversation_store.add_message(conv_id, req.role, req.content, req.steps)
    if req.auto_title and req.role == "user" and (not conv.get("messages")):
        title = req.content[:30] + ("..." if len(req.content) > 30 else "")
        await conversation_store.update_title(conv_id, title)
    return AddMessageResponse()


@router.delete("/conversations/{conv_id}", response_model=DeleteResponse)
async def delete_conversation(conv_id: str):
    conv = await conversation_store.get_conversation(conv_id)
    if not conv:
        raise HTTPException(status_code=404, detail="对话不存在")
    await conversation_store.delete_conversation(conv_id)
    return DeleteResponse()


# ========== 分析历史 ==========

from pydantic import BaseModel, Field
from typing import Optional as Opt, Any

class SaveAnalysisRequest(BaseModel):
    device_code: str = ""
    device_name: str = ""
    analysis_type: str = Field(..., pattern="^(spc|energy|capacity|llm)$")
    result_data: dict = Field(default_factory=dict)
    user_id: str = "default"

class AnalysisItem(BaseModel):
    id: int
    device_code: str
    device_name: str
    analysis_type: str
    result_data: Any
    created_at: str

class AnalysisListResponse(BaseModel):
    success: bool = True
    analyses: list[AnalysisItem]


@router.post("/analysis")
async def save_analysis(req: SaveAnalysisRequest):
    analysis_id = await conversation_store.save_analysis(
        user_id=req.user_id, device_code=req.device_code,
        device_name=req.device_name, analysis_type=req.analysis_type,
        result_data=req.result_data,
    )
    return {"success": True, "id": analysis_id}


@router.get("/analysis", response_model=AnalysisListResponse)
async def list_analyses(user_id: str = "default", type: Opt[str] = None, device_code: Opt[str] = None):
    rows = await conversation_store.list_analyses(user_id=user_id, analysis_type=type, device_code=device_code)
    return AnalysisListResponse(analyses=[AnalysisItem(**r) for r in rows])


@router.delete("/analysis/{analysis_id}", response_model=DeleteResponse)
async def delete_analysis(analysis_id: int, user_id: str = "default"):
    deleted = await conversation_store.delete_analysis(analysis_id=analysis_id, user_id=user_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="分析记录不存在")
    return DeleteResponse()
