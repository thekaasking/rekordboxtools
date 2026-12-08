@echo off
cd /d "%~dp0"
uv sync --quiet || (pause & exit /b 1)
start "" ..\..\.venv\Scripts\rbtagger.exe %*
