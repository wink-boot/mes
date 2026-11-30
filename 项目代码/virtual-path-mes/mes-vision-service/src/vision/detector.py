"""推理：加载 PatchCore checkpoint，跑单图检测，输出分数 + 热力图。

要点（对应 anomalib 2.7 源码）：
- ``Patchcore.load_from_checkpoint(..., weights_only=True)`` 可恢复 memory_bank（它是 buffer）。
- ``AnomalibModule.forward`` 内部依次执行 pre_processor（Resize+ImageNet Normalize）
  → PatchCore → post_processor，因此这里只需喂 float32、0..1、CHW 的 RGB 张量。
- post_processor 的归一化统计量与阈值随 checkpoint 保存（fit 时 validation 阶段写入），
  所以 ``pred_score`` 已经是 0..1 的归一化分数，``pred_label`` 也已按阈值算好。
"""
from __future__ import annotations

import base64
import io
import logging
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
from PIL import Image

from .store import ModelMeta, ModelStore

logger = logging.getLogger(__name__)


class ModelNotReadyError(RuntimeError):
    """模型尚未训练完成。"""


class ModelLoadError(RuntimeError):
    """checkpoint 加载失败。"""


@dataclass
class DetectionResult:
    """单图检测结果（纯 Python 类型，便于直接序列化）。"""

    pred_score: float
    raw_score: float
    threshold: float
    sensitivity: float
    is_anomaly: bool
    defect_area_ratio: float
    latency_ms: float
    image_width: int
    image_height: int
    overlay_png_base64: str | None = None
    heatmap_png_base64: str | None = None
    mask_png_base64: str | None = None


def _png_base64(array: np.ndarray) -> str:
    image = array if array.dtype == np.uint8 else np.clip(array * 255, 0, 255).astype(np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(image).save(buffer, format="PNG", optimize=False)
    return base64.b64encode(buffer.getvalue()).decode("ascii")


class Detector:
    """带 LRU 缓存的 PatchCore 推理器。

    ``torch`` / ``anomalib`` 是重依赖，故意延迟导入：这样处理器注册、健康检查、
    参数校验等路径在没有装 torch 的环境下也能工作（例如单测 / CI 的轻量环境）。
    """

    def __init__(self, store: ModelStore, max_cached_models: int = 2) -> None:
        self._store = store
        self._max_cached = max(1, max_cached_models)
        self._cache: OrderedDict[str, tuple[str, Any]] = OrderedDict()  # model_id -> (version, module)
        self._lock = threading.RLock()

    # ---------- 模型加载 ----------

    def _version_of(self, meta: ModelMeta) -> str:
        ckpt = self._store.ckpt_path(meta.model_id)
        try:
            stat = ckpt.stat()
        except OSError:
            return "missing"
        return f"{meta.trained_at}-{int(stat.st_mtime)}-{stat.st_size}"

    def _load(self, meta: ModelMeta) -> Any:
        ckpt = self._store.ckpt_path(meta.model_id)
        if not ckpt.is_file():
            raise ModelNotReadyError(f"模型 {meta.model_id} 尚未训练完成（缺少 checkpoint）")
        try:
            import torch
            from anomalib.models import Patchcore
        except ImportError as exc:  # pragma: no cover - 部署期问题
            raise ModelLoadError(f"缺少 torch/anomalib 依赖: {exc}") from exc

        torch.set_num_threads(min(4, torch.get_num_threads() or 4))
        try:
            model = Patchcore.load_from_checkpoint(
                ckpt,
                map_location="cpu",
                weights_only=True,
                # 推理只需要 backbone + memory bank；关掉评测/可视化，省内存
                evaluator=False,
                visualizer=False,
            )
        except Exception as exc:  # noqa: BLE001 - 转成服务内可读错误
            raise ModelLoadError(f"checkpoint 加载失败: {exc}") from exc
        model.eval()
        return model

    def get_model(self, meta: ModelMeta) -> Any:
        """取（并缓存）已加载模型。ckpt 变化会自动失效。"""
        version = self._version_of(meta)
        with self._lock:
            cached = self._cache.get(meta.model_id)
            if cached and cached[0] == version:
                self._cache.move_to_end(meta.model_id)
                return cached[1]
        model = self._load(meta)
        with self._lock:
            self._cache[meta.model_id] = (version, model)
            self._cache.move_to_end(meta.model_id)
            while len(self._cache) > self._max_cached:
                evicted, _ = self._cache.popitem(last=False)
                logger.info("模型缓存淘汰: %s", evicted)
        return model

    def invalidate(self, model_id: str) -> None:
        """训练完成 / 模型删除后调用，丢弃缓存。"""
        with self._lock:
            self._cache.pop(model_id, None)

    def cached_models(self) -> list[str]:
        with self._lock:
            return list(self._cache.keys())

    def reset_for_tests(self) -> None:
        with self._lock:
            self._cache.clear()

    # ---------- 推理 ----------

    @staticmethod
    def _to_tensor(image: np.ndarray) -> Any:
        import torch

        # HWC uint8 -> CHW float32 [0,1]；Resize 与 Normalize 由模型的 pre_processor 完成
        array = np.ascontiguousarray(image, dtype=np.float32) / 255.0
        return torch.from_numpy(array).permute(2, 0, 1)

    def predict(
        self,
        meta: ModelMeta,
        image_bytes: bytes,
        sensitivity: float = 0.5,
        return_images: bool = True,
    ) -> DetectionResult:
        """对单张图片做异常检测。"""
        sensitivity = float(min(max(sensitivity, 0.0), 1.0))
        started = time.perf_counter()

        try:
            with Image.open(io.BytesIO(image_bytes)) as pil_image:
                pil_image.load()
                rgb_image = pil_image.convert("RGB")
        except Exception as exc:  # noqa: BLE001
            raise ValueError(f"无法解析上传的图片: {exc}") from exc

        image_np = np.asarray(rgb_image, dtype=np.uint8)
        height, width = image_np.shape[:2]

        model = self.get_model(meta)

        import torch

        input_tensor = self._to_tensor(image_np).unsqueeze(0)
        with torch.no_grad():
            # 手动拆成 pre -> model -> post，一次 backbone 前向同时拿到原始分与归一化分。
            # 这与 AnomalibModule.forward 的执行顺序一致，但避免了重复推理。
            pre_processed = model.pre_processor(input_tensor) if model.pre_processor else input_tensor
            raw_output = model.model(pre_processed)
            output = model.post_processor(raw_output) if model.post_processor else raw_output

        raw_score_tensor = raw_output.pred_score
        if raw_score_tensor is None and raw_output.anomaly_map is not None:
            raw_score_tensor = raw_output.anomaly_map.amax()
        raw_score = float(raw_score_tensor.reshape(-1)[0].item()) if raw_score_tensor is not None else 0.0

        norm_score_tensor = output.pred_score
        if norm_score_tensor is None:
            norm_score_tensor = raw_score_tensor
        norm_score = float(norm_score_tensor.reshape(-1)[0].item()) if norm_score_tensor is not None else raw_score

        anomaly_map = output.anomaly_map if output.anomaly_map is not None else raw_output.anomaly_map
        if anomaly_map is None:
            anomaly_map_np = np.zeros((height, width), dtype=np.float32)
            nan_ratio = 1.0
        else:
            anomaly_map_np = anomaly_map.detach().cpu().numpy().astype(np.float32)
            while anomaly_map_np.ndim > 2:
                anomaly_map_np = anomaly_map_np[0]
            nan_ratio = float(np.isnan(anomaly_map_np).mean())
            anomaly_map_np = np.nan_to_num(anomaly_map_np, nan=0.0, posinf=0.0, neginf=0.0)

        # 判定阈值必须由 sensitivity 推导，不能用 anomalib 的 pred_label：
        # 后者对应建档时标定的固定 image_threshold（归一化后恒为 0.5），
        # 直接用会让前端灵敏度滑块完全失效。
        threshold = 1.0 - sensitivity
        is_anomaly = bool(norm_score > threshold)

        # 掩膜按本次阈值二值化，保证与判定结论一致。
        # 注意先在原图分辨率上重采样再二值化：异常图只有 256×256，细条纹/针孔在
        # 该尺度上可能只占个位数像素，直接二值化再放大就会被最近邻擦成空掩膜。
        import cv2

        map_full = cv2.resize(anomaly_map_np, (width, height), interpolation=cv2.INTER_LINEAR)
        mask_np = np.nan_to_num(map_full, nan=0.0) > threshold
        defect_area_ratio = float(mask_np.mean()) if mask_np.size else 0.0

        result = DetectionResult(
            pred_score=round(float(np.clip(norm_score, 0.0, 1.0)), 6),
            raw_score=round(raw_score, 6),
            threshold=threshold,
            sensitivity=sensitivity,
            is_anomaly=is_anomaly,
            defect_area_ratio=round(defect_area_ratio, 6),
            latency_ms=0.0,
            image_width=width,
            image_height=height,
        )

        if return_images:
            heatmap_rgb = cv2.applyColorMap(
                (np.clip(map_full, 0.0, 1.0) * 255).astype(np.uint8),
                cv2.COLORMAP_JET,
            )
            heatmap_rgb = cv2.cvtColor(heatmap_rgb, cv2.COLOR_BGR2RGB)
            overlay = cv2.addWeighted(heatmap_rgb, 0.4, image_np, 0.6, 0)

            result.overlay_png_base64 = _png_base64(overlay)
            result.heatmap_png_base64 = _png_base64(heatmap_rgb)
            result.mask_png_base64 = _png_base64(mask_np.astype(np.uint8) * 255)

        result.latency_ms = round((time.perf_counter() - started) * 1000, 2)
        return result
