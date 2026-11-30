"""FastAPI 应用构建。"""
from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import __version__
from .config import Settings, load_settings
from .router.vision import router as vision_router
from .schemas.vision import ModelStatusResponse
from .security import verify_token
from .vision import Detector, ModelStore, TrainingJobs

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    """创建并配置 FastAPI 应用实例。"""
    settings = settings or load_settings()
    settings.ensure_models_dir()

    store = ModelStore(settings.models_dir)
    detector = Detector(store, max_cached_models=settings.max_cached_models)
    jobs = TrainingJobs(store, settings, detector)

    app = FastAPI(
        title="MES Vision Service",
        description="虚拟路径 MES - 视觉缺陷检测服务（anomalib PatchCore）",
        version=__version__,
    )
    app.state.settings = settings
    app.state.store = store
    app.state.detector = detector
    app.state.jobs = jobs

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:3000", "http://localhost:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get("/api/v1/health")
    def health_check() -> dict:
        return {"status": "healthy", "timestamp": datetime.now(timezone.utc).isoformat()}

    @app.get("/api/v1/vision/status", response_model=ModelStatusResponse)
    def model_status() -> ModelStatusResponse:
        metas = store.list_models()
        return ModelStatusResponse(
            version=__version__,
            models_dir=str(settings.models_dir),
            default_backbone=settings.backbone,
            cached_models=detector.cached_models(),
            model_count=len(metas),
            ready_count=sum(1 for m in metas if m.is_ready),
        )

    # 除健康检查与 /vision/status 外，全部接口要求 JWT（与 Java 后端共享 JWT_SECRET）
    app.include_router(vision_router, dependencies=[Depends(verify_token)])
    return app
