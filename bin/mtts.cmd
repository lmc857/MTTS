@echo off
rem 便携模式（Windows 开发用）：使用本仓库的 .venv 和 hf/ 目录
setlocal
set "MTTS_HOME=%~dp0.."
"%~dp0..\venv\Scripts\python.exe" -m mtts %*
