"""训练任务编排：以子进程运行 ``src.vision.train_job``，并跟踪状态。"""
from __future__ import annotations

import logging
import os
import subprocess
import sys
import threading
from pathlib import Path

from ..config import Settings
from .detector import Detector
from .store import ModelMeta, ModelStateError, ModelStore

logger = logging.getLogger(__name__)

_SERVICE_ROOT = Path(__file__).resolve().parent.parent.parent


class TrainingJobs:
    """启动训练、查询状态。

    训练进程写 ``train.log``，并把最终状态写回 ``meta.json``，因此状态不需要额外持久化；
    这里只维护「本进程内曾经启动过哪些训练」，用于兜底把异常退出的模型标成 failed。
    """

    def __init__(self, store: ModelStore, settings: Settings, detector: Detector | None = None) -> None:
        self._store = store
        self._settings = settings
        self._detector = detector
        self._processes: dict[str, subprocess.Popen] = {}
        self._lock = threading.Lock()

    def is_running(self, model_id: str) -> bool:
        with self._lock:
            process = self._processes.get(model_id)
            if process is None:
                return False
            if process.poll() is None:
                return True
            self._processes.pop(model_id, None)
            return False

    def start(self, meta: ModelMeta) -> None:
        """启动训练子进程。调用方负责校验样本数与状态。"""
        if self.is_running(meta.model_id):
            raise ModelStateError("模型正在训练中")

        sample_count = self._store.count_samples(meta.model_id)
        if sample_count < self._settings.min_samples:
            raise ModelStateError(
                f"训练样本不足：当前 {sample_count} 张，至少需要 {self._settings.min_samples} 张",
            )

        meta.status = "training"
        meta.error = None
        meta.sample_count = sample_count
        self._store.save_meta(meta)

        log_path = self._store.log_path(meta.model_id)
        log_path.parent.mkdir(parents=True, exist_ok=True)

        command = [
            sys.executable,
            "-m",
            "src.vision.train_job",
            "--model-id",
            meta.model_id,
            "--models-dir",
            str(self._settings.models_dir),
            "--coreset-sampling-ratio",
            str(self._settings.coreset_sampling_ratio),
            "--num-neighbors",
            str(self._settings.num_neighbors),
            "--train-batch-size",
            str(self._settings.train_batch_size),
            "--val-split-ratio",
            str(self._settings.val_split_ratio),
            "--input-size",
            str(self._settings.input_size[0]),
            str(self._settings.input_size[1]),
            "--torch-num-threads",
            str(self._settings.torch_num_threads),
            "--threshold-margin",
            str(self._settings.threshold_margin),
        ]
        if meta.backbone:
            command += ["--backbone", meta.backbone]

        env = os.environ.copy()
        # 让子进程用与服务相同的模块根（兼容 cwd 不是服务根目录的情况）
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [str(_SERVICE_ROOT), env.get("PYTHONPATH", "")]))
        # 训练日志含中文与第三方库的特殊符号；Windows 默认 GBK 编码会导致写日志时抛错
        env.setdefault("PYTHONUTF8", "1")
        env.setdefault("PYTHONIOENCODING", "utf-8")
        env.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

        log_file = open(log_path, "w", encoding="utf-8")  # noqa: SIM115 - 交给子进程持有
        try:
            process = subprocess.Popen(  # noqa: S603 - 命令与参数均由本服务构造
                command,
                cwd=str(_SERVICE_ROOT),
                stdout=log_file,
                stderr=subprocess.STDOUT,
                env=env,
            )
        finally:
            log_file.close()

        with self._lock:
            self._processes[meta.model_id] = process

        logger.info("已启动训练进程 pid=%s model_id=%s", process.pid, meta.model_id)
        threading.Thread(
            target=self._reap,
            args=(meta.model_id, process),
            name=f"train-reaper-{meta.model_id}",
            daemon=True,
        ).start()

    def _reap(self, model_id: str, process: subprocess.Popen) -> None:
        """等待子进程结束；异常退出时把状态修正为 failed。"""
        returncode = process.wait()
        with self._lock:
            self._processes.pop(model_id, None)
        try:
            meta = self._store.load_meta(model_id)
        except Exception:  # noqa: BLE001 - 模型可能已被删除
            return

        if returncode == 0:
            # 正常结束：train_job 已写好 ready 状态
            if self._detector is not None:
                self._detector.invalidate(model_id)
            logger.info("训练完成 model_id=%s", model_id)
            return

        logger.warning("训练进程异常退出 model_id=%s returncode=%s", model_id, returncode)
        if meta.status != "failed":
            meta.status = "failed"
            tail = "\n".join(self._store.read_log_tail(model_id, lines=15))
            meta.error = f"训练进程退出码 {returncode}\n{tail}".strip()
            self._store.save_meta(meta)
        if self._detector is not None:
            self._detector.invalidate(model_id)

    def status(self, meta: ModelMeta) -> ModelMeta:
        """读取最新状态（必要时同步进程退出结果）。"""
        if meta.status == "training" and not self.is_running(meta.model_id):
            # 进程已退出但状态还没落盘（例如被 OOM kill）：重新读一次
            fresh = self._store.load_meta(meta.model_id)
            if fresh.status == "training":
                fresh.status = "failed"
                fresh.error = fresh.error or "训练进程已退出（可能被系统终止）"
                self._store.save_meta(fresh)
            return fresh
        return meta
