@echo off
chcp 65001 >nul
setlocal

set "ROOT=%~dp0"
set "AI_DIR=%ROOT%mes-ai-service"
set "VISION_DIR=%ROOT%mes-vision-service"
set "AI_PY=%AI_DIR%\.venv\Scripts\python.exe"
set "VISION_PY=%VISION_DIR%\.venv\Scripts\python.exe"

echo ============================================
echo  启动 MES Python 服务
echo ============================================
echo.

if not exist "%AI_PY%" goto :no_ai
if not exist "%VISION_PY%" goto :no_vision

echo [1/2] 启动 AI 服务 (8087)...
start "MES AI 服务 :8087" /D "%AI_DIR%" cmd /k "set PYTHONUTF8=1&& set PYTHONIOENCODING=utf-8&& "%AI_PY%" -m src.main"

echo [2/2] 启动 视觉服务 (8088)...
start "MES 视觉服务 :8088" /D "%VISION_DIR%" cmd /k "set PYTHONUTF8=1&& set PYTHONIOENCODING=utf-8&& set HF_ENDPOINT=https://hf-mirror.com&& "%VISION_PY%" -m src.main"

echo.
echo 两个服务已在各自窗口启动，关闭窗口即停止。
echo   AI 服务   http://localhost:8087/api/v1/health
echo   视觉服务  http://localhost:8088/api/v1/health
echo.
pause
exit /b 0

:no_ai
echo [错误] 找不到 AI 服务解释器: %AI_PY%
pause
exit /b 1

:no_vision
echo [错误] 找不到视觉服务解释器: %VISION_PY%
pause
exit /b 1
