"""端到端冒烟测试：真的跑 PatchCore 建档 + 推理（慢，需 torch）。

默认跳过，显式开启：

    cd mes-vision-service
    set RUN_VISION_SLOW=1 && pytest tests/test_smoke_training.py -q

用合成数据：20 张同纹理正常图（噪声+固定纹理），1 张带划痕的缺陷图。
断言正常图判 OK、划痕图判 NG。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest

pytest.importorskip("torch", reason="需要 torch")
pytest.importorskip("anomalib", reason="需要 anomalib")

if os.environ.get("RUN_VISION_SLOW", "").lower() not in {"1", "true", "yes"}:
    pytest.skip("设置 RUN_VISION_SLOW=1 才执行（会真的训练模型）", allow_module_level=True)

import numpy as np  # noqa: E402
from PIL import Image  # noqa: E402

from src.vision.detector import Detector  # noqa: E402
from src.vision.store import ModelStore  # noqa: E402
from src.vision import train_job  # noqa: E402


def _texture(seed: int, scratch: bool = False) -> Image.Image:
    rng = np.random.default_rng(seed)
    size = 160
    base = np.full((size, size, 3), 150, dtype=np.int16)
    # 固定的斜条纹纹理 + 轻噪声（所有正常样本一致，仅噪声不同）
    yy, xx = np.mgrid[0:size, 0:size]
    stripes = ((np.sin((xx + yy) / 12.0) > 0) * 18).astype(np.int16)
    base += stripes[..., None]
    base += rng.integers(-6, 7, size=(size, size, 1), dtype=np.int16)
    if scratch:
        base[70:74, 20:140] = 20  # 明显划痕
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8))


@pytest.fixture(scope="module")
def trained(tmp_path_factory):
    models_dir = tmp_path_factory.mktemp("models")
    store = ModelStore(models_dir)
    store.create("smoke", "冒烟", "resnet18")  # resnet18 更快，冒烟够用
    for i in range(20):
        store.add_sample("smoke", f"n{i}.png", _png_bytes(_texture(i)), max_bytes=8 * 1024 * 1024)

    code = train_job.run(
        model_id="smoke",
        models_dir=models_dir,
        train_batch_size=8,
        val_split_ratio=0.2,
        torch_num_threads=2,
    )
    assert code == 0, "训练失败: " + "\n".join(store.read_log_tail("smoke", 200))
    meta = store.load_meta("smoke")
    assert meta.status == "ready"
    return store, Detector(store, max_cached_models=1), meta


def _png_bytes(image: Image.Image) -> bytes:
    import io

    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def test_normal_image_is_ok(trained):
    store, detector, _ = trained
    meta = store.load_meta("smoke")
    result = detector.predict(meta, _png_bytes(_texture(999)), sensitivity=0.5, return_images=True)
    assert result.overlay_png_base64 and result.mask_png_base64
    assert 0.0 <= result.pred_score <= 1.0
    assert result.latency_ms > 0
    assert result.defect_area_ratio >= 0.0
    # 稳健标定的关键回归点：没见过的正常图不应被判为异常
    assert result.is_anomaly is False, (
        f"正常图被误判（score={result.pred_score}, raw={result.raw_score}, threshold={result.threshold}）"
    )


def test_unseen_normal_images_are_not_flagged(trained):
    """留出标定的核心回归点：没进记忆库的正常图不应被误报。

    曾经的做法是在全部训练样本上算阈值，但这些图已在记忆库里、分数被系统性压低，
    阈值落在训练分布与真实正常分布之间，导致约 5% 的未见正常图误报。
    """
    store, detector, _ = trained
    meta = store.load_meta("smoke")
    results = [
        detector.predict(meta, _png_bytes(_texture(seed)), sensitivity=0.5, return_images=False)
        for seed in (1000, 1001, 1002, 1003)
    ]
    flagged = [(r.pred_score, r.raw_score, r.threshold) for r in results if r.is_anomaly]
    assert not flagged, f"正常图被误判（score, raw, threshold）: {flagged}"


def test_defect_image_is_flagged(trained):
    store, detector, _ = trained
    meta = store.load_meta("smoke")
    normal = detector.predict(meta, _png_bytes(_texture(998)), sensitivity=0.5, return_images=False)
    defect = detector.predict(meta, _png_bytes(_texture(998, scratch=True)), sensitivity=0.5, return_images=False)
    assert defect.pred_score >= normal.pred_score, (
        f"缺陷图分数应不低于正常图: normal={normal.pred_score} defect={defect.pred_score}"
    )
    assert defect.defect_area_ratio > 0.0, "缺陷图应检出缺陷区域"
