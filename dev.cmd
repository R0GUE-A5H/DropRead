@echo off
setlocal
cd /d "%~dp0"
set "UV_PROJECT_ENVIRONMENT=%LOCALAPPDATA%\DropRead\venv"
if defined DROPREAD_VENV set "UV_PROJECT_ENVIRONMENT=%DROPREAD_VENV%"
set "PYTHONDONTWRITEBYTECODE=1"
if /i "%~1"=="setup" (
 uv sync --locked --group dev
 if errorlevel 1 exit /b 1
)
"%UV_PROJECT_ENVIRONMENT%\Scripts\python.exe" -B dev.py %*
exit /b %errorlevel%
