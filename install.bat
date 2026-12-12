@echo off
chcp 65001 >nul
setlocal
title MTTS installer

set "HERE=%~dp0"
where powershell >nul 2>nul
if errorlevel 1 (
  echo [ERROR] PowerShell not found.
  echo Please run scripts\install.ps1 manually.
  pause
  exit /b 1
)

powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%scripts\install.ps1" %*
echo.
pause
