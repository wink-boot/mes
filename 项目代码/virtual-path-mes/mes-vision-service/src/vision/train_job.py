"""训练子进程入口：正常样本建档（PatchCore memory bank）+ 阈值标定。

由 ``src.vision.jobs`` 以子进程方式启动：

    python -m src.vision.train_job --model-id <id> --models-dir <dir>

为什么要独立进程：Lightning/PyTorch 会改动全局状态（Trainer、加速器探测、signal handler、
线程池），在正在服务的进程里跑会干扰推理；崩溃也能与主进程隔离。
"""
from __future__ import annotations

import argparse
import logging
import os
import random
import shutil
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Any

from .store import CKPT_FILENAME, ModelStore

logger = logging.getLogger("train_job")

SEED = 42


def _configure_logging() -> None:
    # Windows 控制台默认 GBK，中文/特殊符号写入会抛 UnicodeEncodeError
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, OSError):
            pass
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        stream=sys.stdout,
    )


def _numeric(value: Any) -> float | None:
    """把 torch 标量安全转成 float；NaN 返回 None。"""
    if value is None:
        return None
    try:
        scalar = float(value.detach().cpu().item() if hasattr(value, "detach") else value)
    except (TypeError, ValueError):
        return None
    return None if scalar != scalar else round(scalar, 8)  # NaN 检查


def _split_holdout(files: list[Path], ratio: float) -> tuple[list[Path], list[Path]]:
    """把样本切成「建档用」和「标定用（不进记忆库）」两份。

    必须留出一份：PatchCore 的分数是到记忆库的最近邻距离，训练时进了记忆库的图片分数会
    明显低于同分布的新图（实测训练样本中位 5.3，未见正常图中位 6.1）。用训练样本标定出来的
    阈值落在两者之间，会让一部分正常图直接误报。
    """
    if len(files) <= 3:
        return files, []
    holdout = max(2, min(int(round(len(files) * ratio)), len(files) - 3))
    return files[:-holdout], files[-holdout:]


def _robust_threshold(values: list[float], margin: float) -> float:
    """由「全为正常样本」的分布推出判定阈值。

    anomalib 在验证集无异常样本时直接把阈值取成验证集最大值，完全没有余量 —— 新的正常
    图片稍微偏离就会误判。这里用「中位数 + 6×稳健标准差」与「最大值 × margin」取较大者：
    - 前者跟随分布，样本越多阈值越稳；
    - 后者保证阈值高于所有留出样本，覆盖留出样本较小时看不到的尾部。
    """
    import statistics

    clean = [float(v) for v in values if v is not None and v == v]
    if not clean:
        return 1.0
    median = statistics.median(clean)
    mad = statistics.median([abs(v - median) for v in clean])
    sigma = 1.4826 * mad
    if sigma <= 1e-9:
        sigma = statistics.pstdev(clean) if len(clean) > 1 else 0.0
    best = max(clean)
    return max(median + 6.0 * sigma, best * margin, median + 1e-6)


def _calibrate(model: Any, sample_paths: list[Path], margin: float) -> dict[str, float | None]:
    """在全部正常样本上重算阈值与归一化区间，并写回模型的 post_processor 缓冲区。

    返回可直接落盘的统计量。
    """
    import numpy as np
    import torch
    from PIL import Image

    post = getattr(model, "post_processor", None)
    image_scores: list[float] = []
    pixel_maxima: list[float] = []
    pixel_values_sample: list[float] = []

    model.eval()
    with torch.no_grad():
        for path in sample_paths:
            with Image.open(path) as image:
                array = np.asarray(image.convert("RGB"), dtype=np.float32) / 255.0
            tensor = torch.from_numpy(np.ascontiguousarray(array)).permute(2, 0, 1).unsqueeze(0)
            pre = model.pre_processor(tensor) if model.pre_processor else tensor
            raw = model.model(pre)
            score = raw.pred_score
            if score is None and raw.anomaly_map is not None:
                score = raw.anomaly_map.amax()
            anomaly_map = raw.anomaly_map
            if anomaly_map is None:
                continue
            anomaly_map = anomaly_map.detach().cpu().numpy()
            while anomaly_map.ndim > 2:
                anomaly_map = anomaly_map[0]
            anomaly_map = np.nan_to_num(anomaly_map, nan=0.0, posinf=0.0, neginf=0.0)
            image_scores.append(float(score.reshape(-1)[0].item()))
            pixel_maxima.append(float(anomaly_map.max()))
            # 抽样记录像素值分布，用于估计归一化下界
            pixel_values_sample.append(float(np.percentile(anomaly_map, 99.9)))

    if not image_scores or not pixel_maxima:
        return {
            "image_threshold": None,
            "pixel_threshold": None,
            "image_min": None,
            "image_max": None,
            "pixel_min": None,
            "pixel_max": None,
        }

    image_threshold = _robust_threshold(image_scores, margin)
    pixel_threshold = _robust_threshold(pixel_maxima, margin)

    # 归一化区间：让阈值落在区间 75% 处，缺陷分数才不会一上来就顶到 1.0
    image_min = min(image_scores)
    pixel_min = min(pixel_values_sample)
    if image_min >= image_threshold:
        image_min = image_threshold * 0.9
    if pixel_min >= pixel_threshold:
        pixel_min = pixel_threshold * 0.9
    image_max = image_threshold + (image_threshold - image_min)
    pixel_max = pixel_threshold + (pixel_threshold - pixel_min)

    if post is not None:
        def _set(name: str, value: float) -> None:
            buffer = getattr(post, name, None)
            if buffer is not None:
                buffer.fill_(float(value))

        _set("_image_threshold", image_threshold)
        _set("_pixel_threshold", pixel_threshold)
        _set("image_min", image_min)
        _set("image_max", image_max)
        _set("pixel_min", pixel_min)
        _set("pixel_max", pixel_max)

    return {
        "image_threshold": round(image_threshold, 8),
        "pixel_threshold": round(pixel_threshold, 8),
        "image_min": round(image_min, 8),
        "image_max": round(image_max, 8),
        "pixel_min": round(pixel_min, 8),
        "pixel_max": round(pixel_max, 8),
        "image_score_median": round(float(np.median(image_scores)), 8),
        "image_score_max": round(float(max(image_scores)), 8),
    }


def run(model_id: str, models_dir: Path, backbone: str | None = None,
        coreset_sampling_ratio: float = 0.1, num_neighbors: int = 9,
        train_batch_size: int = 8, val_split_ratio: float = 0.2,
        input_size: tuple[int, int] | None = None, torch_num_threads: int = 4,
        threshold_margin: float = 1.05) -> int:
    """执行训练。返回退出码（0 成功）。"""
    import torch
    from anomalib.callbacks import ModelCheckpoint
    from anomalib.data import Folder
    from anomalib.data.utils import TestSplitMode, ValSplitMode
    from anomalib.engine import Engine
    from anomalib.models import Patchcore

    torch.set_num_threads(max(1, min(torch_num_threads, os.cpu_count() or 1)))

    store = ModelStore(models_dir)
    meta = store.load_meta(model_id)
    meta.status = "training"
    meta.error = None
    store.save_meta(meta)

    backbone = backbone or meta.backbone
    samples = store.samples_dir(model_id)
    sample_files = sorted(p for p in samples.iterdir() if p.is_file())
    if not sample_files:
        raise RuntimeError(f"模型 {model_id} 没有任何训练样本")

    # 训练在临时目录内完成，成功后再覆盖正式 ckpt，避免推理读到半成品
    work_dir = Path(tempfile.mkdtemp(prefix=f"vision-train-{model_id}-"))
    try:
        # Folder 按路径排序取样；这里按种子打散后重命名，保证划分可复现
        shuffled = list(sample_files)
        random.Random(SEED).shuffle(shuffled)
        # 留出一份不进记忆库的样本，专门用来标定阈值（见 _split_holdout 的说明）
        bank_files, holdout_files = _split_holdout(shuffled, val_split_ratio)
        normal_dir = work_dir / "dataset" / "normal"
        normal_dir.mkdir(parents=True, exist_ok=True)
        for index, path in enumerate(bank_files):
            shutil.copy2(path, normal_dir / f"{index:05d}{path.suffix.lower()}")

        datamodule = Folder(
            name=model_id,
            normal_dir=str(normal_dir),
            # 只有正常样本：从建档集里切一份验证集，让 Lightning 有 val_dataloader 可跑
            # （NONE 会让 fit 阶段找不到 val_data 而报错）。它算出的阈值没有余量，随后会被
            # 下面的 _calibrate 在留出集上覆盖。
            # 不能用 SYNTHETIC（会下载 DTD 数据集，离线容器会失败）。
            val_split_mode=ValSplitMode.FROM_TRAIN,
            val_split_ratio=min(val_split_ratio, 0.5),
            test_split_mode=TestSplitMode.NONE,
            train_batch_size=train_batch_size,
            eval_batch_size=train_batch_size,
            num_workers=0,  # Windows / 容器内 0 最稳，样本量也小
        )

        model = Patchcore(
            backbone=backbone,
            coreset_sampling_ratio=coreset_sampling_ratio,
            num_neighbors=num_neighbors,
            evaluator=False,
            visualizer=False,
        )

        ckpt_dir = work_dir / "weights"
        checkpoint = ModelCheckpoint(
            dirpath=str(ckpt_dir),
            filename="model",
            auto_insert_metric_name=False,
        )
        engine = Engine(
            accelerator="cpu",
            devices=1,
            max_epochs=1,
            logger=False,
            default_root_dir=str(work_dir / "runs"),
            callbacks=[checkpoint],
            enable_checkpointing=True,
            # PatchCore 只有 1 个 epoch，进度条没有意义；更重要的是 rich 的进度条在
            # Windows GBK 控制台会因不可编码字符（•）抛 UnicodeEncodeError 而中断训练。
            enable_progress_bar=False,
            enable_model_summary=False,
        )
        logger.info("开始训练 %s：%d 张正常样本，backbone=%s", model_id, len(shuffled), backbone)
        engine.fit(model=model, datamodule=datamodule)

        produced = ckpt_dir / CKPT_FILENAME
        if not produced.is_file():
            # 兜底：不同版本可能把 ckpt 落在别处，搜索 work_dir
            candidates = list(work_dir.rglob("*.ckpt"))
            if not candidates:
                raise RuntimeError("训练结束但未生成 checkpoint")
            produced = max(candidates, key=lambda p: p.stat().st_mtime)

        post = getattr(model, "post_processor", None)
        image_threshold = _numeric(getattr(post, "image_threshold", None)) if post else None
        pixel_threshold = _numeric(getattr(post, "pixel_threshold", None)) if post else None
        image_min = _numeric(getattr(post, "image_min", None)) if post else None
        image_max = _numeric(getattr(post, "image_max", None)) if post else None
        pixel_min = _numeric(getattr(post, "pixel_min", None)) if post else None
        pixel_max = _numeric(getattr(post, "pixel_max", None)) if post else None

        # anomalib 在「验证集无异常样本」时把阈值取成验证集最大值，余量为 0，
        # 新的正常图稍一偏离就误报。这里在全部正常样本上重新做稳健标定。
        try:
            calibrated = _calibrate(model, holdout_files or shuffled, threshold_margin)
            image_threshold = calibrated.get("image_threshold")
            pixel_threshold = calibrated.get("pixel_threshold")
            image_min = calibrated.get("image_min")
            image_max = calibrated.get("image_max")
            pixel_min = calibrated.get("pixel_min")
            pixel_max = calibrated.get("pixel_max")
            # 缓冲区改过了，需要重写 checkpoint 才能被推理端读到
            engine.trainer.save_checkpoint(str(produced))
        except Exception as exc:  # noqa: BLE001 - 标定失败则退回 anomalib 默认阈值
            logger.warning("稳健标定失败，沿用 anomalib 默认阈值: %s", exc)

        logger.info(
            "阈值标定完成: image_threshold=%s pixel_threshold=%s (image_min/max=%s/%s)",
            image_threshold,
            pixel_threshold,
            image_min,
            image_max,
        )

        effective_size = None
        try:
            effective_size = model.input_size
        except Exception:  # noqa: BLE001 - 只是元数据，失败不影响训练
            effective_size = None

        target = store.ckpt_path(model_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        staged = target.with_suffix(".ckpt.tmp")
        shutil.copy2(produced, staged)
        os.replace(staged, target)

        from datetime import datetime, timezone

        trained_at = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
        meta = store.load_meta(model_id)
        meta.status = "ready"
        meta.error = None
        meta.backbone = backbone
        meta.trained_at = trained_at
        meta.model_version = str(int(Path(target).stat().st_mtime))
        meta.sample_count = len(shuffled)
        meta.coreset_sampling_ratio = coreset_sampling_ratio
        meta.num_neighbors = num_neighbors
        meta.image_threshold = image_threshold
        meta.pixel_threshold = pixel_threshold
        meta.image_min = image_min
        meta.image_max = image_max
        meta.pixel_min = pixel_min
        meta.pixel_max = pixel_max
        if effective_size:
            meta.input_size = [int(effective_size[0]), int(effective_size[1])]
        elif input_size:
            meta.input_size = [int(input_size[0]), int(input_size[1])]
        store.save_meta(meta)
        logger.info("训练完成，checkpoint 已保存到 %s", target)
        return 0

    except BaseException as exc:  # noqa: BLE001 - 统一落盘失败原因
        logger.error("训练失败: %s", exc)
        traceback.print_exc()
        try:
            meta = store.load_meta(model_id)
            meta.status = "failed"
            meta.error = f"{type(exc).__name__}: {exc}"
            store.save_meta(meta)
        except Exception:  # noqa: BLE001 - 元数据也写不了就只能退回退出码
            logger.exception("写入失败状态时出错")
        return 1
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PatchCore 正常样本建档训练")
    parser.add_argument("--model-id", required=True)
    parser.add_argument("--models-dir", required=True)
    parser.add_argument("--backbone", default=None)
    parser.add_argument("--coreset-sampling-ratio", type=float, default=0.1)
    parser.add_argument("--num-neighbors", type=int, default=9)
    parser.add_argument("--train-batch-size", type=int, default=8)
    parser.add_argument("--val-split-ratio", type=float, default=0.2)
    parser.add_argument("--input-size", type=int, nargs=2, default=None)
    parser.add_argument("--torch-num-threads", type=int, default=4)
    parser.add_argument("--threshold-margin", type=float, default=1.05)
    args = parser.parse_args(argv)

    _configure_logging()
    return run(
        model_id=args.model_id,
        models_dir=Path(args.models_dir),
        backbone=args.backbone,
        coreset_sampling_ratio=args.coreset_sampling_ratio,
        num_neighbors=args.num_neighbors,
        train_batch_size=args.train_batch_size,
        val_split_ratio=args.val_split_ratio,
        input_size=tuple(args.input_size) if args.input_size else None,
        torch_num_threads=args.torch_num_threads,
        threshold_margin=args.threshold_margin,
    )


if __name__ == "__main__":
    raise SystemExit(main())
