"""配置加载：config.yaml 为默认值，环境变量优先覆盖。

环境变量：
  VISION_HOST / VISION_PORT      监听地址与端口（默认 0.0.0.0:8088）
  MODELS_DIR                     模型仓库根目录（默认 config.yaml 的 vision.models_dir）
  VISION_BACKBONE                默认 backbone（默认 wide_resnet50_2）
  VISION_MAX_CACHED_MODELS       内存中同时缓存的模型数（默认 2）
  JWT_SECRET                     与 Java 后端共享的鉴权密钥（仅从环境变量读取）
"""
from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

logger = logging.getLogger(__name__)

_SERVICE_ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = _SERVICE_ROOT / "config.yaml"

_DEFAULT_CONFIG: dict[str, Any] = {
    "server": {"host": "0.0.0.0", "port": 8088},
    "vision": {
        "models_dir": "data/models",
        "backbone": "wide_resnet50_2",
        "input_size": [256, 256],
        "max_upload_mb": 8,
        "min_samples": 5,
        "max_cached_models": 2,
        "coreset_sampling_ratio": 0.1,
        "num_neighbors": 9,
        "train_batch_size": 8,
        "val_split_ratio": 0.2,
        "torch_num_threads": 4,
        "threshold_margin": 1.05,
    },
}


@dataclass
class Settings:
    """运行期配置。"""

    host: str = "0.0.0.0"
    port: int = 8088
    models_dir: Path = field(default_factory=lambda: Path("data/models"))
    backbone: str = "wide_resnet50_2"
    input_size: tuple[int, int] = (256, 256)
    max_upload_mb: int = 8
    min_samples: int = 5
    max_cached_models: int = 2
    coreset_sampling_ratio: float = 0.1
    num_neighbors: int = 9
    train_batch_size: int = 8
    val_split_ratio: float = 0.2
    torch_num_threads: int = 4
    threshold_margin: float = 1.05

    def ensure_models_dir(self) -> Path:
        """确保模型仓库目录存在并返回。"""
        self.models_dir.mkdir(parents=True, exist_ok=True)
        return self.models_dir


def _read_yaml() -> dict[str, Any]:
    if not CONFIG_PATH.is_file():
        logger.warning("未找到配置文件 %s，使用内置默认值", CONFIG_PATH)
        return {}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except (OSError, yaml.YAMLError) as exc:  # pragma: no cover - 部署期问题
        logger.warning("配置文件解析失败（%s），使用内置默认值", exc)
        return {}


def _as_int(value: Any, fallback: int) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return fallback


def _as_float(value: Any, fallback: float) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return fallback


def load_settings() -> Settings:
    """读取 config.yaml，并被环境变量覆盖。"""
    file_config = _read_yaml()
    server = {**_DEFAULT_CONFIG["server"], **{k: v for k, v in (file_config.get("server") or {}).items()}}
    vision = {**_DEFAULT_CONFIG["vision"], **{k: v for k, v in (file_config.get("vision") or {}).items()}}

    raw_size = vision.get("input_size") or [256, 256]
    try:
        input_size = (int(raw_size[0]), int(raw_size[1]))
    except (TypeError, ValueError, IndexError):
        input_size = (256, 256)

    models_dir_raw = os.environ.get("MODELS_DIR") or vision.get("models_dir") or "data/models"
    models_dir = Path(models_dir_raw)
    if not models_dir.is_absolute():
        models_dir = (_SERVICE_ROOT / models_dir).resolve()

    return Settings(
        host=os.environ.get("VISION_HOST", str(server.get("host", "0.0.0.0"))),
        port=_as_int(os.environ.get("VISION_PORT"), _as_int(server.get("port"), 8088)),
        models_dir=models_dir,
        backbone=os.environ.get("VISION_BACKBONE") or str(vision.get("backbone", "wide_resnet50_2")),
        input_size=input_size,
        max_upload_mb=_as_int(vision.get("max_upload_mb"), 8),
        min_samples=_as_int(vision.get("min_samples"), 5),
        max_cached_models=_as_int(os.environ.get("VISION_MAX_CACHED_MODELS"), _as_int(vision.get("max_cached_models"), 2)),
        coreset_sampling_ratio=_as_float(vision.get("coreset_sampling_ratio"), 0.1),
        num_neighbors=_as_int(vision.get("num_neighbors"), 9),
        train_batch_size=_as_int(vision.get("train_batch_size"), 8),
        val_split_ratio=_as_float(vision.get("val_split_ratio"), 0.2),
        torch_num_threads=_as_int(vision.get("torch_num_threads"), 4),
        threshold_margin=_as_float(vision.get("threshold_margin"), 1.05),
    )
