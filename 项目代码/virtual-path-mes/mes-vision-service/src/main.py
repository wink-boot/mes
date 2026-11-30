"""MES Vision Service 启动模块。"""
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 必须在任何业务模块 import 之前加载项目根目录 .env（JWT_SECRET 等）
from src.env_loader import load_project_env  # noqa: E402

load_project_env()

import uvicorn  # noqa: E402

from src.app import create_app  # noqa: E402
from src.config import load_settings  # noqa: E402

logging.basicConfig(
    level=os.environ.get("VISION_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)

_settings = load_settings()
app = create_app(_settings)

if __name__ == "__main__":
    uvicorn.run(app, host=_settings.host, port=_settings.port)
