"""SSE 流式端点测试 — httpx ASGITransport，不连真实 LLM

覆盖：
- 事件顺序与帧格式
- done 与 /run 同构
- 多 Agent 关闭时 /stream 返回 501
- 未带 token → 401
"""
from __future__ import annotations

import asyncio
import json
import os
from typing import Any, Dict, List

import pytest
from httpx import ASGITransport, AsyncClient

os.environ["JWT_SECRET"] = "test-secret-key-for-stream-tests-0123456789"
# 流式端点只在多 Agent 开启时可用；测试不依赖外部环境变量
os.environ["AGENT_MULTI_AGENT"] = "true"

from src import app as app_module  # noqa: E402
from src.router import agent as agent_router  # noqa: E402
from src.security import verify_token  # noqa: E402


def _token() -> str:
    import base64
    import hashlib
    import hmac
    import time

    header = base64.urlsafe_b64encode(
        json.dumps({"alg": "HS256", "typ": "JWT"}).encode()
    ).rstrip(b"=").decode()
    payload = base64.urlsafe_b64encode(
        json.dumps({"sub": "u1", "exp": int(time.time()) + 3600}).encode()
    ).rstrip(b"=").decode()
    signature = base64.urlsafe_b64encode(
        hmac.new(os.environ["JWT_SECRET"].encode(),
                 f"{header}.{payload}".encode(), hashlib.sha256).digest()
    ).rstrip(b"=").decode()
    return f"{header}.{payload}.{signature}"


def _parse_sse(raw: str) -> List[Dict[str, Any]]:
    events: List[Dict[str, Any]] = []
    for block in raw.split("\n\n"):
        block = block.strip()
        if not block or block.startswith(":"):
            continue
        event, data = None, None
        for line in block.splitlines():
            if line.startswith("event:"):
                event = line[len("event:"):].strip()
            elif line.startswith("data:"):
                data = line[len("data:"):].strip()
        if event:
            events.append({"event": event, "data": json.loads(data) if data else {}})
    return events


class FakeAgentService:
    """假编排器 — 按 SSE 契约发事件并返回 /run 同构结果"""

    def __init__(self) -> None:
        self.multi_agent_enabled = True
        self.seen: Dict[str, Any] = {}

    def ensure_tables(self) -> None:
        return None

    async def run(self, message: str, history=None, session_id=None, context=None,
                  user_id: str = "default") -> Dict[str, Any]:
        from src.services.agents.events import emit

        self.seen = {"user_id": user_id, "message": message}
        emit("agent_start", session_id="s-1", intent="health_overview",
             intent_label="设备健康总览", message=message)
        emit("supervisor", phase="route", agents=["device"], mode="parallel", latency_ms=12)
        emit("dispatch", mode="parallel",
             tasks=[{"index": 0, "agent": "device", "instruction": "查设备", "device_code": ""}])
        emit("agent_step", agent="device", index=0, phase="start", ok=True)
        emit("tool_call", agent="device", tool="get_all_device_health", args={},
             call_id="c1", step=1)
        emit("tool_result", agent="device", tool="get_all_device_health", call_id="c1",
             step=1, success=True, result={"devices": []}, elapsed_ms=80)
        emit("agent_result", agent="device", index=0, content="设备正常", steps_count=1, ok=True)
        report = {"summary": "设备正常", "key_points": [], "tables": [],
                  "recommendations": [], "follow_ups": []}
        emit("report", **report)
        return {
            "success": True,
            "content": "设备正常",
            "steps": [{"tool": "get_all_device_health", "args": {}, "result": {"success": True},
                       "agent": "device", "elapsed_ms": 80}],
            "plan": [],
            "report": report,
            "intent": "health_overview",
            "intent_label": "设备健康总览",
            "session_id": "s-1",
            "agents": ["device"],
        }


@pytest.fixture
def client(monkeypatch):
    fake = FakeAgentService()
    monkeypatch.setattr(agent_router, "agent_service", fake)
    app = app_module.create_app()
    app.dependency_overrides[verify_token] = lambda: {"sub": "u1", "userId": "u1"}
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test"), fake, app


def test_stream_event_sequence(client):
    http, fake, _ = client

    async def scenario():
        async with http.stream(
            "POST", "/api/v1/agent/stream",
            json={"message": "检查工厂设备状态"},
            headers={"Authorization": f"Bearer {_token()}"},
        ) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            body = ""
            async for chunk in response.aiter_text():
                body += chunk
            return body

    body = asyncio.run(scenario())
    events = _parse_sse(body)
    names = [e["event"] for e in events]

    expected_prefix = ["agent_start", "supervisor", "dispatch", "agent_step", "tool_call",
                       "tool_result", "agent_result", "report", "done"]
    assert names == expected_prefix
    # done 与 /run 同构
    done = events[-1]["data"]
    assert done["success"] is True
    assert done["session_id"] == "s-1"
    assert done["agents"] == ["device"]
    assert done["steps"][0]["agent"] == "device"
    assert fake.seen["user_id"] == "u1"


def test_stream_requires_token(client):
    http, _, app = client
    app.dependency_overrides.clear()

    async def scenario():
        async with http.stream(
            "POST", "/api/v1/agent/stream", json={"message": "hi"}
        ) as response:
            return response.status_code

    assert asyncio.run(scenario()) == 401


def test_stream_disabled_returns_501(client, monkeypatch):
    http, _, app = client
    from src.services.agents import config as cfg

    settings = cfg.get_settings()
    monkeypatch.setattr(settings, "multi_agent", False)

    async def scenario():
        response = await http.post(
            "/api/v1/agent/stream",
            json={"message": "hi"},
            headers={"Authorization": f"Bearer {_token()}"},
        )
        return response.status_code

    assert asyncio.run(scenario()) == 501


def test_stream_error_event_when_llm_down(client):
    http, fake, _ = client

    async def failing_run(*args, **kwargs):
        return {"success": False, "content": "大模型服务暂不可用，请配置 API Key",
                "steps": [], "plan": [], "report": None, "intent": "general_chat"}

    fake.run = failing_run

    async def scenario():
        async with http.stream(
            "POST", "/api/v1/agent/stream", json={"message": "hi"},
            headers={"Authorization": f"Bearer {_token()}"},
        ) as response:
            body = ""
            async for chunk in response.aiter_text():
                body += chunk
            return body

    events = _parse_sse(asyncio.run(scenario()))
    assert events[-1]["event"] == "error"
    assert events[-1]["data"]["code"] == "llm_unavailable"
    assert "done" not in [e["event"] for e in events]


def test_run_response_has_agents_field(client):
    http, _, _ = client

    async def scenario():
        return await http.post(
            "/api/v1/agent/run", json={"message": "检查工厂设备状态"},
            headers={"Authorization": f"Bearer {_token()}"},
        )

    response = asyncio.run(scenario())
    payload = response.json()
    assert payload["agents"] == ["device"]
    assert payload["steps"][0]["agent"] == "device"


def test_tools_endpoint_lists_agents(client):
    http, _, _ = client

    async def scenario():
        return await http.get(
            "/api/v1/agent/tools", headers={"Authorization": f"Bearer {_token()}"}
        )

    payload = asyncio.run(scenario()).json()
    names = [a["name"] for a in payload["agents"]]
    assert names == ["production", "device", "quality", "knowledge", "drawing"]
    device = next(a for a in payload["agents"] if a["name"] == "device")
    assert "get_device_alarms" in device["tools"]
