"""模型仓库（磁盘）：元数据读写、样本管理、路径约定。

布局::

    <models_dir>/<model_id>/
        meta.json      # 模型元数据（原子写）
        samples/       # 正常样本（训练输入）
        model.ckpt     # 训练产物
        train.log      # 训练子进程输出

状态机：draft --train--> training --> ready / failed
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import tempfile
import threading
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from PIL import Image, UnidentifiedImageError

logger = logging.getLogger(__name__)

META_FILENAME = "meta.json"
CKPT_FILENAME = "model.ckpt"
SAMPLES_DIRNAME = "samples"
LOG_FILENAME = "train.log"

ALLOWED_SUFFIXES = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
_MODEL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{1,63}$")

_LOCK = threading.RLock()


class ModelNotFoundError(KeyError):
    """模型不存在。"""


class ModelStateError(RuntimeError):
    """状态不允许当前操作（如训练中的模型不可删除）。"""


def utc_now_iso() -> str:
    """当前 UTC 时间的 ISO 字符串（秒级）。"""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def is_valid_model_id(model_id: str) -> bool:
    """校验 model_id 格式（同时杜绝路径穿越）。"""
    return bool(_MODEL_ID_RE.fullmatch(model_id or ""))


@dataclass
class ModelMeta:
    """模型元数据（对应 meta.json）。"""

    model_id: str
    name: str
    backbone: str
    status: str = "draft"
    sample_count: int = 0
    created_at: str = field(default_factory=utc_now_iso)
    trained_at: str | None = None
    model_version: str | None = None
    input_size: list[int] = field(default_factory=lambda: [256, 256])
    image_threshold: float | None = None
    pixel_threshold: float | None = None
    image_min: float | None = None
    image_max: float | None = None
    pixel_min: float | None = None
    pixel_max: float | None = None
    nan_ratio: float | None = None
    description: str | None = None
    error: str | None = None
    coreset_sampling_ratio: float | None = None
    num_neighbors: int | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "ModelMeta":
        known = {f for f in cls.__dataclass_fields__}  # type: ignore[attr-defined]
        return cls(**{k: v for k, v in data.items() if k in known})

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def is_ready(self) -> bool:
        return self.status == "ready"

    @property
    def is_training(self) -> bool:
        return self.status == "training"


class ModelStore:
    """模型目录的 CRUD。所有写入都在进程内串行（RLock），并做原子替换。"""

    def __init__(self, models_dir: str | Path) -> None:
        self.root = Path(models_dir)
        self.root.mkdir(parents=True, exist_ok=True)

    # ---------- 路径 ----------

    def model_dir(self, model_id: str) -> Path:
        if not is_valid_model_id(model_id):
            msg = f"非法 model_id: {model_id!r}"
            raise ValueError(msg)
        return self.root / model_id

    def samples_dir(self, model_id: str) -> Path:
        return self.model_dir(model_id) / SAMPLES_DIRNAME

    def ckpt_path(self, model_id: str) -> Path:
        return self.model_dir(model_id) / CKPT_FILENAME

    def log_path(self, model_id: str) -> Path:
        return self.model_dir(model_id) / LOG_FILENAME

    def meta_path(self, model_id: str) -> Path:
        return self.model_dir(model_id) / META_FILENAME

    def exists(self, model_id: str) -> bool:
        return is_valid_model_id(model_id) and self.meta_path(model_id).is_file()

    # ---------- 元数据 ----------

    def load_meta(self, model_id: str) -> ModelMeta:
        path = self.meta_path(model_id)
        if not path.is_file():
            raise ModelNotFoundError(model_id)
        with _LOCK:
            with open(path, "r", encoding="utf-8") as f:
                return ModelMeta.from_dict(json.load(f))

    def save_meta(self, meta: ModelMeta) -> None:
        """原子写 meta.json（临时文件 + os.replace）。"""
        path = self.meta_path(meta.model_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(meta.to_dict(), ensure_ascii=False, indent=2)
        with _LOCK:
            fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=".meta-", suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(payload)
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_name, path)
            except BaseException:
                Path(tmp_name).unlink(missing_ok=True)
                raise

    def list_models(self) -> list[ModelMeta]:
        metas: list[ModelMeta] = []
        for child in sorted(self.root.iterdir()):
            if not child.is_dir() or not (child / META_FILENAME).is_file():
                continue
            try:
                metas.append(self.load_meta(child.name))
            except (ModelNotFoundError, json.JSONDecodeError, OSError) as exc:  # pragma: no cover
                logger.warning("跳过损坏的模型目录 %s: %s", child.name, exc)
        return metas

    # ---------- 模型生命周期 ----------

    def create(self, model_id: str, name: str, backbone: str, **extra: Any) -> ModelMeta:
        if not is_valid_model_id(model_id):
            raise ValueError(f"非法 model_id: {model_id!r}")
        if self.exists(model_id):
            raise ModelStateError(f"模型 {model_id} 已存在")
        meta = ModelMeta(model_id=model_id, name=name, backbone=backbone, **extra)
        self.samples_dir(model_id).mkdir(parents=True, exist_ok=True)
        self.save_meta(meta)
        return meta

    def delete(self, model_id: str) -> None:
        meta = self.load_meta(model_id)
        if meta.is_training:
            raise ModelStateError("模型正在训练，无法删除")
        with _LOCK:
            shutil.rmtree(self.model_dir(model_id), ignore_errors=True)

    def set_status(self, model_id: str, status: str, error: str | None = None) -> ModelMeta:
        meta = self.load_meta(model_id)
        meta.status = status
        meta.error = error
        self.save_meta(meta)
        return meta

    # ---------- 样本 ----------

    def list_samples(self, model_id: str) -> list[dict[str, Any]]:
        directory = self.samples_dir(model_id)
        if not directory.is_dir():
            return []
        items = []
        for path in sorted(directory.iterdir()):
            if not path.is_file() or path.suffix.lower() not in ALLOWED_SUFFIXES:
                continue
            stat = path.stat()
            items.append(
                {
                    "name": path.name,
                    "size_bytes": stat.st_size,
                    "uploaded_at": datetime.fromtimestamp(stat.st_mtime, timezone.utc)
                    .replace(microsecond=0)
                    .isoformat(),
                }
            )
        return items

    def count_samples(self, model_id: str) -> int:
        return len(self.list_samples(model_id))

    def add_sample(self, model_id: str, filename: str, data: bytes, max_bytes: int) -> tuple[str, str | None]:
        """保存一张样本。

        Returns:
            (保存后的文件名, 跳过原因)。写入成功时原因为 ``None``。
        """
        if len(data) > max_bytes:
            return "", f"文件超过 {max_bytes // (1024 * 1024)} MB 上限"
        suffix = Path(filename or "").suffix.lower()
        if suffix not in ALLOWED_SUFFIXES:
            return "", f"不支持的图片格式: {suffix or '(无后缀)'}"
        digest = hashlib.sha256(data).hexdigest()
        # 一律转存为 PNG：统一 RGB、去除 EXIF/调色板/透明通道/16bit 干扰，命名取内容哈希便于去重
        target_name = f"{digest[:16]}.png"
        target = self.samples_dir(model_id) / target_name
        if target.exists():
            return target_name, "重复图片（同一内容已上传）"

        # 必须是能解码的图片
        try:
            with Image.open(_BytesReader(data)) as img:
                img.load()
                rgb = img.convert("RGB")
        except (UnidentifiedImageError, OSError, ValueError) as exc:
            return "", f"无法解析为图片: {exc}"

        target.parent.mkdir(parents=True, exist_ok=True)
        with _LOCK:
            fd, tmp_name = tempfile.mkstemp(dir=str(target.parent), prefix=".upload-", suffix=".png")
            try:
                with os.fdopen(fd, "wb") as f:
                    rgb.save(f, format="PNG")
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_name, target)
            except BaseException:
                Path(tmp_name).unlink(missing_ok=True)
                raise

        meta = self.load_meta(model_id)
        meta.sample_count = self.count_samples(model_id)
        # 样本变了，已训练的模型即过期
        if meta.status == "ready":
            meta.status = "draft"
        self.save_meta(meta)
        return target_name, None

    def delete_sample(self, model_id: str, name: str) -> None:
        safe_name = Path(name).name
        if safe_name != name:
            raise ValueError("非法样本文件名")
        target = self.samples_dir(model_id) / safe_name
        if not target.is_file():
            raise FileNotFoundError(name)
        with _LOCK:
            target.unlink()
        meta = self.load_meta(model_id)
        meta.sample_count = self.count_samples(model_id)
        if meta.status == "ready":
            meta.status = "draft"
        self.save_meta(meta)

    # ---------- 训练日志 ----------

    def read_log_tail(self, model_id: str, lines: int = 40) -> list[str]:
        path = self.log_path(model_id)
        if not path.is_file():
            return []
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                content = f.readlines()
        except OSError:
            return []
        return [line.rstrip("\n") for line in content[-lines:]]


class _BytesReader:
    """给 PIL 用的最小可 seek 文件对象（BytesIO 的薄封装，便于统一 close 语义）。"""

    def __init__(self, data: bytes) -> None:
        import io

        self._buffer = io.BytesIO(data)

    def __getattr__(self, item: str) -> Any:
        return getattr(self._buffer, item)

    def __enter__(self) -> "_BytesReader":
        return self

    def __exit__(self, *exc_info: Any) -> None:
        self._buffer.close()
