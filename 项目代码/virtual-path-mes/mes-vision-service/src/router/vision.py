"""视觉缺陷检测 REST API（前缀 /api/v1/vision）。"""
from __future__ import annotations

import logging
from typing import Annotated

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import Response

from ..schemas.vision import (
    CreateModelRequest,
    ModelInfo,
    ModelListResponse,
    PredictResponse,
    SampleInfo,
    SampleListResponse,
    TrainStartResponse,
    TrainStatusResponse,
    UploadSamplesResponse,
)
from ..vision import (
    DetectionResult,
    Detector,
    ModelLoadError,
    ModelMeta,
    ModelNotFoundError,
    ModelNotReadyError,
    ModelStateError,
    ModelStore,
    TrainingJobs,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/vision", tags=["vision"])


# ---------- 依赖 ----------


def _store(request: Request) -> ModelStore:
    return request.app.state.store


def _detector(request: Request) -> Detector:
    return request.app.state.detector


def _jobs(request: Request) -> TrainingJobs:
    return request.app.state.jobs


def _meta_for(request: Request, model_id: str) -> ModelMeta:
    store = _store(request)
    try:
        return store.load_meta(model_id)
    except (ModelNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=f"模型 {model_id} 不存在") from exc


def _to_info(meta: ModelMeta) -> ModelInfo:
    return ModelInfo(**meta.to_dict())


def _max_bytes(request: Request) -> int:
    return int(request.app.state.settings.max_upload_mb) * 1024 * 1024


# ---------- 模型管理 ----------


@router.get("/models", response_model=ModelListResponse)
def list_models(request: Request) -> ModelListResponse:
    """列出所有模型。"""
    metas = _store(request).list_models()
    jobs = _jobs(request)
    metas = [jobs.status(meta) for meta in metas]
    return ModelListResponse(total=len(metas), models=[_to_info(m) for m in metas])


@router.post("/models", response_model=ModelInfo, status_code=201)
def create_model(request: Request, payload: CreateModelRequest) -> ModelInfo:
    """新建（空的）视觉模型。"""
    settings = request.app.state.settings
    store = _store(request)
    try:
        meta = store.create(
            model_id=payload.model_id,
            name=payload.name,
            backbone=payload.backbone or settings.backbone,
            description=payload.description,
            input_size=list(settings.input_size),
        )
    except ModelStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _to_info(meta)


@router.get("/models/{model_id}", response_model=ModelInfo)
def get_model(request: Request, model_id: str) -> ModelInfo:
    """模型详情。"""
    return _to_info(_jobs(request).status(_meta_for(request, model_id)))


@router.delete("/models/{model_id}", status_code=204)
def delete_model(request: Request, model_id: str) -> Response:
    """删除模型（训练中拒绝）。"""
    store = _store(request)
    _meta_for(request, model_id)
    if _jobs(request).is_running(model_id):
        raise HTTPException(status_code=409, detail="模型正在训练，无法删除")
    try:
        store.delete(model_id)
    except ModelStateError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    _detector(request).invalidate(model_id)
    return Response(status_code=204)


# ---------- 样本 ----------


@router.get("/models/{model_id}/samples", response_model=SampleListResponse)
def list_samples(request: Request, model_id: str) -> SampleListResponse:
    """样本列表。"""
    _meta_for(request, model_id)
    samples = _store(request).list_samples(model_id)
    return SampleListResponse(
        model_id=model_id,
        total=len(samples),
        samples=[SampleInfo(**item) for item in samples],
    )


@router.post("/models/{model_id}/samples", response_model=UploadSamplesResponse)
async def upload_samples(
    request: Request,
    model_id: str,
    files: Annotated[list[UploadFile], File(description="正常样本图片，可多张")],
) -> UploadSamplesResponse:
    """批量上传正常样本（自动去重、统一转 PNG）。"""
    store = _store(request)
    meta = _meta_for(request, model_id)
    if meta.is_training:
        raise HTTPException(status_code=409, detail="模型正在训练，暂不能修改样本")

    max_bytes = _max_bytes(request)
    accepted: list[str] = []
    rejected: list[dict[str, str]] = []
    for upload in files:
        data = await upload.read()
        name, reason = store.add_sample(model_id, upload.filename or "", data, max_bytes)
        if reason is None:
            accepted.append(name)
        else:
            rejected.append({"name": upload.filename or "", "reason": reason})

    if accepted and meta.status == "ready":
        # 加样本会让已训练模型失效：store.add_sample 已把状态改回 draft
        _detector(request).invalidate(model_id)

    return UploadSamplesResponse(
        model_id=model_id,
        accepted=accepted,
        rejected=rejected,
        sample_count=store.count_samples(model_id),
    )


@router.delete("/models/{model_id}/samples/{name}", status_code=204)
def delete_sample(request: Request, model_id: str, name: str) -> Response:
    """删除单张样本。"""
    meta = _meta_for(request, model_id)
    if meta.is_training:
        raise HTTPException(status_code=409, detail="模型正在训练，暂不能修改样本")
    try:
        _store(request).delete_sample(model_id, name)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"样本 {name} 不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _detector(request).invalidate(model_id)
    return Response(status_code=204)


@router.get("/models/{model_id}/samples/{name}/thumbnail")
def sample_thumbnail(request: Request, model_id: str, name: str, size: int = 160) -> Response:
    """样本缩略图（JPEG）。"""
    _meta_for(request, model_id)
    from io import BytesIO
    from pathlib import Path as _Path

    from PIL import Image

    if _Path(name).name != name:
        raise HTTPException(status_code=400, detail="非法样本文件名")
    path = _store(request).samples_dir(model_id) / name
    if not path.is_file():
        raise HTTPException(status_code=404, detail="样本不存在")
    size = max(32, min(size, 512))
    try:
        with Image.open(path) as image:
            image.thumbnail((size, size))
            buffer = BytesIO()
            image.convert("RGB").save(buffer, format="JPEG", quality=85)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=415, detail=f"无法生成缩略图: {exc}") from exc
    return Response(content=buffer.getvalue(), media_type="image/jpeg")


# ---------- 训练 ----------


@router.post("/models/{model_id}/train", response_model=TrainStartResponse, status_code=202)
def start_training(request: Request, model_id: str) -> TrainStartResponse:
    """启动训练（异步子进程）。"""
    meta = _meta_for(request, model_id)
    jobs = _jobs(request)
    if jobs.is_running(model_id) or meta.status == "training":
        raise HTTPException(status_code=409, detail="模型正在训练中")
    try:
        jobs.start(meta)
    except ModelStateError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return TrainStartResponse(
        model_id=model_id,
        status="training",
        message=f"已开始训练，样本数 {_store(request).count_samples(model_id)}",
    )


@router.get("/models/{model_id}/train", response_model=TrainStatusResponse)
def training_status(request: Request, model_id: str) -> TrainStatusResponse:
    """训练状态 + 日志尾部。"""
    meta = _jobs(request).status(_meta_for(request, model_id))
    return TrainStatusResponse(
        model_id=model_id,
        status=meta.status,
        sample_count=meta.sample_count,
        trained_at=meta.trained_at,
        error=meta.error,
        log_tail=_store(request).read_log_tail(model_id, lines=40),
    )


# ---------- 推理 ----------


@router.post("/predict", response_model=PredictResponse)
async def predict(
    request: Request,
    file: Annotated[UploadFile, File(description="待检图片")],
    model_id: Annotated[str, Form()],
    sensitivity: Annotated[float, Form()] = 0.5,
    return_images: Annotated[bool, Form()] = True,
) -> PredictResponse:
    """单图缺陷检测。"""
    meta = _meta_for(request, model_id)
    if meta.status != "ready":
        raise HTTPException(
            status_code=409,
            detail=f"模型 {model_id} 当前状态为 {meta.status}，请先完成训练",
        )
    if not 0.0 <= sensitivity <= 1.0:
        raise HTTPException(status_code=400, detail="sensitivity 需在 0..1 之间")

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="上传文件为空")
    if len(data) > _max_bytes(request):
        raise HTTPException(
            status_code=413,
            detail=f"图片超过 {request.app.state.settings.max_upload_mb} MB 上限",
        )

    try:
        result: DetectionResult = _detector(request).predict(
            meta,
            data,
            sensitivity=sensitivity,
            return_images=return_images,
        )
    except ModelNotReadyError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ModelLoadError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001 - 推理失败统一 500 并记录
        logger.exception("推理失败 model_id=%s", model_id)
        raise HTTPException(status_code=500, detail=f"推理失败: {exc}") from exc

    return PredictResponse(
        model_id=model_id,
        model_version=meta.model_version,
        pred_score=result.pred_score,
        raw_score=result.raw_score,
        threshold=result.threshold,
        sensitivity=result.sensitivity,
        is_anomaly=result.is_anomaly,
        defect_area_ratio=result.defect_area_ratio,
        latency_ms=result.latency_ms,
        image_width=result.image_width,
        image_height=result.image_height,
        overlay_png_base64=result.overlay_png_base64,
        heatmap_png_base64=result.heatmap_png_base64,
        mask_png_base64=result.mask_png_base64,
    )
