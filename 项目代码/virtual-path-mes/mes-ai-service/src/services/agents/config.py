"""多 Agent 配置 — config.yaml:agent 段 + AGENT_* 环境变量

优先级：环境变量 > config.yaml > 默认值。所有超时单位均为秒。
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict

logger = logging.getLogger(__name__)

_CONFIG_PATH = Path(__file__).resolve().parent.parent.parent.parent / "config.yaml"


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw)
    except ValueError:
        logger.warning("环境变量 %s=%r 不是整数，使用默认值 %s", name, raw, default)
        return default


def _load_yaml_section() -> Dict[str, Any]:
    try:
        import yaml

        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        section = cfg.get("agent") or {}
        return section if isinstance(section, dict) else {}
    except Exception as exc:  # 配置缺失不影响启动
        logger.debug("读取 config.yaml agent 段失败：%s", exc)
        return {}


@dataclass
class CheckpointSettings:
    enabled: bool = True
    ttl_days: int = 7
    prune_keep_last: int = 50


@dataclass
class MemorySettings:
    enabled: bool = True
    max_chars: int = 900
    ttl_days: int = 7


@dataclass
class AgentSettings:
    """多 Agent 运行参数"""

    multi_agent: bool = True
    per_agent_timeout: float = 30.0
    global_timeout: float = 100.0
    max_delegations: int = 4
    checkpoint: CheckpointSettings = field(default_factory=CheckpointSettings)
    memory: MemorySettings = field(default_factory=MemorySettings)
    knowledge_image_search: bool = True
    drawing_enabled: bool = True
    drawing_compare_on_multi_version: bool = True

    @classmethod
    def load(cls) -> "AgentSettings":
        section = _load_yaml_section()
        ckpt_raw = section.get("checkpoint") or {}
        mem_raw = section.get("memory") or {}
        kn_raw = section.get("knowledge") or {}
        dr_raw = section.get("drawing") or {}

        return cls(
            multi_agent=_env_bool("AGENT_MULTI_AGENT", bool(section.get("multi_agent", True))),
            per_agent_timeout=float(
                os.getenv("AGENT_PER_TIMEOUT", section.get("per_agent_timeout", 30))
            ),
            global_timeout=float(
                os.getenv("AGENT_GLOBAL_TIMEOUT", section.get("global_timeout", 100))
            ),
            max_delegations=int(section.get("max_delegations", 4)),
            checkpoint=CheckpointSettings(
                enabled=_env_bool("AGENT_CHECKPOINT_ENABLED", bool(ckpt_raw.get("enabled", True))),
                ttl_days=int(ckpt_raw.get("ttl_days", 7)),
                prune_keep_last=int(ckpt_raw.get("prune_keep_last", 50)),
            ),
            memory=MemorySettings(
                enabled=_env_bool("AGENT_MEMORY_ENABLED", bool(mem_raw.get("enabled", True))),
                max_chars=int(mem_raw.get("max_chars", 900)),
                ttl_days=int(mem_raw.get("ttl_days", 7)),
            ),
            knowledge_image_search=_env_bool(
                "AGENT_IMAGE_SEARCH", bool(kn_raw.get("image_search", True))
            ),
            drawing_enabled=_env_bool("AGENT_DRAWING_ENABLED", bool(dr_raw.get("enabled", True))),
            drawing_compare_on_multi_version=bool(
                dr_raw.get("compare_on_multi_version", True)
            ),
        )

    @property
    def supervisor_timeout(self) -> float:
        """Supervisor 路由预算：18s，且不超过总量的 60%"""
        return min(18.0, self.global_timeout * 0.6)


_settings: AgentSettings | None = None


def get_settings(refresh: bool = False) -> AgentSettings:
    """进程级单例 — 首次读取后缓存，测试可用 refresh=True 重载"""
    global _settings
    if _settings is None or refresh:
        _settings = AgentSettings.load()
    return _settings
