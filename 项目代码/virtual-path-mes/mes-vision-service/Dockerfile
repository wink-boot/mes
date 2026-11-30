# Virtual Path MES - 视觉缺陷检测服务镜像
# 构建：docker build -t mes-vision-service .
#
# 说明：含 PyTorch（CPU 版）+ anomalib，镜像约 3-4 GB；与 mes-ai-service 完全独立，
# 后者保持无 torch 的轻量。torch 从 PyTorch 官方 CPU 索引安装，避免 pip 默认拉 CUDA 轮子。
FROM python:3.12-slim

ARG PIP_INDEX=https://pypi.tuna.tsinghua.edu.cn/simple
ARG TORCH_INDEX=https://download.pytorch.org/whl/cpu

# opencv-python-headless 需要 libgl/libglib（slim 镜像默认缺失）
RUN apt-get update && \
    apt-get install -y --no-install-recommends libglib2.0-0 libgl1 && \
    rm -rf /var/lib/apt/lists/*

ENV PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    HF_HOME=/opt/model-cache/hf \
    TORCH_HOME=/opt/model-cache/torch

WORKDIR /app

RUN pip install --no-cache-dir --upgrade pip -i ${PIP_INDEX}

COPY requirements.txt .
# 1) PyTorch CPU 轮子（先装，保证后面 anomalib 不会把 CUDA 版拖进来）
RUN pip install --no-cache-dir torch torchvision --index-url ${TORCH_INDEX}
# 2) 其余依赖
RUN pip install --no-cache-dir -r requirements.txt -i ${PIP_INDEX}

# 预下载 backbone 权重（离线容器首次训练时无需联网；宽度/深度按 config.yaml 可能不同，两种都缓存）
RUN python -c "import timm; timm.create_model('wide_resnet50_2', pretrained=True)" && \
    python -c "import timm; timm.create_model('resnet18', pretrained=True)"

COPY src/ ./src/
COPY config.yaml ./config.yaml

# 模型仓库（compose 中挂卷）
RUN mkdir -p /app/data/models
ENV MODELS_DIR=/app/data/models

EXPOSE 8088

# slim 镜像无 curl，用标准库 urllib 做健康检查（/api/v1/health 无需鉴权）
HEALTHCHECK --interval=30s --timeout=5s --retries=3 --start-period=60s \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8088/api/v1/health', timeout=3)" || exit 1

CMD ["python", "-m", "src.main"]
