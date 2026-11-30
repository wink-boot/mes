"""事件发射器 — 编排层与传输层解耦

设计要点（已实测）：
- `get_stream_writer()` 的事件在嵌套子图内部传不到父图，因此不用它。
- 改用 contextvar 持有 sink，能穿透 `Send` 并行节点与 `ainvoke` 子图。
- `/run` 不绑 sink（调用即开销为零），`/stream` 绑一个把事件塞进队列的 sink。

节点代码只写 `emit("tool_call", ...)`，不认识 FastAPI，也不认识 SSE。
"""
from __future__ import annotations

import logging
import time
from contextvars import ContextVar
from typing import Any, Dict, Optional, Protocol

logger = logging.getLogger(__name__)


class EventSink(Protocol):
    """事件接收端协议 — 实现方负责放入队列 / 写日志 / 落库"""

    def emit(self, event: str, payload: Dict[str, Any]) -> None:  # pragma: no cover
        ...


_sink: ContextVar[Optional[EventSink]] = ContextVar("agent_event_sink", default=None)


def bind_sink(sink: Optional[EventSink]) -> Any:
    """绑定事件 sink，返回 token 供复位（异步任务内使用）"""
    return _sink.set(sink)


def reset_sink(token: Any) -> None:
    try:
        _sink.reset(token)
    except (ValueError, RuntimeError):  # token 跨 task 复位会报错，忽略即可
        pass


def emit(event: str, **payload: Any) -> None:
    """发出事件 — 无 sink 时零开销直接返回，绝不阻塞编排"""
    sink = _sink.get()
    if sink is None:
        return
    try:
        payload.setdefault("ts", int(time.time() * 1000))
        sink.emit(event, payload)
    except Exception as exc:  # 事件失败不能影响业务
        logger.debug("事件发射失败 %s: %s", event, exc)


def current_sink() -> Optional[EventSink]:
    return _sink.get()
