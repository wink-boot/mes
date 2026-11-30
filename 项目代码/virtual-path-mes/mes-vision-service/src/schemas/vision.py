"""视觉检测数据模型（Pydantic）。"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator

MODEL_ID_PATTERN = r"^[a-z0-9][a-z0-9_-]{1,63}$"


class CreateModelRequest(BaseModel):
    """新建模型。"""

    model_id: str = Field(..., description="模型唯一标识（小写字母/数字/下划线/连字符，2-64 位）")
    name: str = Field(..., min_length=1, max_length=100, description="模型显示名")
    backbone: str | None = Field(None, description="PatchCore backbone，默认取服务配置")
    description: str | None = Field(None, max_length=500)

    @field_validator("model_id")
    @classmethod
    def _validate_model_id(cls, value: str) -> str:
        import re

        if not re.fullmatch(MODEL_ID_PATTERN, value):
            msg = "model_id 仅允许小写字母、数字、下划线与连字符，且需以字母或数字开头（2-64 位）"
            raise ValueError(msg)
        return value


class ModelInfo(BaseModel):
    """模型元数据（对外）。"""

    model_id: str
    name: str
    backbone: str
    status: Literal["draft", "training", "ready", "failed"]
    sample_count: int = 0
    created_at: str | None = None
    trained_at: str | None = None
    model_version: str | None = None
    input_size: list[int] = Field(default_factory=lambda: [256, 256])
    image_threshold: float | None = None
    pixel_threshold: float | None = None
    image_min: float | None = None
    image_max: float | None = None
    nan_ratio: float | None = None
    description: str | None = None
    error: str | None = None
    coreset_sampling_ratio: float | None = None
    num_neighbors: int | None = None


class ModelListResponse(BaseModel):
    """模型列表。"""

    total: int
    models: list[ModelInfo]


class SampleInfo(BaseModel):
    """样本文件。"""

    name: str
    size_bytes: int
    uploaded_at: str | None = None


class SampleListResponse(BaseModel):
    """样本列表。"""

    model_id: str
    total: int
    samples: list[SampleInfo]


class UploadSamplesResponse(BaseModel):
    """批量上传结果。"""

    model_id: str
    accepted: list[str]
    rejected: list[dict[str, str]]
    sample_count: int


class TrainStartResponse(BaseModel):
    """训练启动结果。"""

    model_id: str
    status: str
    message: str


class TrainStatusResponse(BaseModel):
    """训练状态。"""

    model_id: str
    status: str
    sample_count: int
    trained_at: str | None = None
    error: str | None = None
    log_tail: list[str] = Field(default_factory=list)


class PredictResponse(BaseModel):
    """单图检测结果。"""

    model_id: str
    model_version: str | None
    pred_score: float = Field(..., description="归一化异常分数，0..1，越大越异常")
    raw_score: float = Field(..., description="原始距离分数（未归一化）")
    threshold: float = Field(..., description="归一化判定阈值 = 1 - sensitivity")
    sensitivity: float
    is_anomaly: bool
    defect_area_ratio: float = Field(..., description="二值掩膜前景像素占比，0..1")
    latency_ms: float
    image_width: int
    image_height: int
    overlay_png_base64: str | None = None
    heatmap_png_base64: str | None = None
    mask_png_base64: str | None = None


class ModelStatusResponse(BaseModel):
    """服务与模型概览（免鉴权）。"""

    service: str = "mes-vision-service"
    version: str
    models_dir: str
    default_backbone: str
    cached_models: list[str]
    model_count: int
    ready_count: int
