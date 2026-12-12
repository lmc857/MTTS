#Requires -Version 5.1
<#
  MTTS 卸载（Windows）

    .\scripts\uninstall.ps1            停止服务、移除快捷方式/PATH/自启，保留模型和程序
    .\scripts\uninstall.ps1 -Purge     连安装目录一起删除（含模型，约 2 GB）
#>
[CmdletBinding()]
param(
  [Alias("Home")][string]$InstallDir = "",
  [switch]$Purge
)

$ErrorActionPreference = "Continue"
try {
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
  $null = chcp 65001
} catch {}

if (-not $env:LOCALAPPDATA) { $env:LOCALAPPDATA = Join-Path $env:USERPROFILE "AppData\Local" }
if (-not $InstallDir) { $InstallDir = Join-Path $env:LOCALAPPDATA "MTTS" }
$Root = [System.IO.Path]::GetFullPath($InstallDir)
$Py = Join-Path $Root "venv\Scripts\python.exe"

Write-Host "MTTS 卸载程序" -ForegroundColor White
Write-Host "  安装目录  $Root"

if (Test-Path $Py) {
  Write-Host "==> 停止服务"
  & $Py -m mtts stop 2>$null | Out-Null
  & $Py -m mtts autostart uninstall 2>$null | Out-Null
}

Write-Host "==> 移除快捷方式"
$desktop = [Environment]::GetFolderPath("Desktop")
if ($desktop) {
  Remove-Item -Force (Join-Path $desktop "MTTS 语音服务.lnk") -ErrorAction SilentlyContinue
}
$startup = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\Startup\MTTS.vbs"
Remove-Item -Force $startup -ErrorAction SilentlyContinue

Write-Host "==> 从 PATH 移除 $Root\bin"
$BinDir = Join-Path $Root "bin"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($userPath -and $userPath -like "*$BinDir*") {
  $parts = $userPath.Split(";") | Where-Object { $_ -and ($_ -ne $BinDir) }
  [Environment]::SetEnvironmentVariable("Path", ($parts -join ";"), "User")
}

if ($Purge) {
  if (-not $Root.StartsWith($env:LOCALAPPDATA) -and -not (Test-Path (Join-Path $Root "venv"))) {
    Write-Host "[错误] $Root 看起来不是 MTTS 安装目录，已中止删除" -ForegroundColor Red
    exit 1
  }
  Write-Host "==> 删除 $Root" -ForegroundColor Yellow
  Start-Sleep -Seconds 1
  Remove-Item -Recurse -Force $Root -ErrorAction SilentlyContinue
  Write-Host "已删除" -ForegroundColor Green
} else {
  Write-Host ""
  Write-Host "已卸载快捷方式、PATH 和自启；程序与模型仍保留在 $Root" -ForegroundColor Green
  Write-Host "要彻底删除请执行：.\scripts\uninstall.ps1 -Purge" -ForegroundColor Gray
}
