#Requires -Version 5.1
<#
  MTTS 一键安装（Windows）

  双击 install.bat 即可；也可以在 PowerShell 里运行：
    .\scripts\install.ps1                     安装到 %LOCALAPPDATA%\MTTS
    .\scripts\install.ps1 -Mirror auto        国内网络：模型走 hf-mirror
    .\scripts\install.ps1 -Cuda               安装 CUDA 版 torch（NVIDIA 显卡）
    .\scripts\install.ps1 -NoModels           先不下载模型
    .\scripts\install.ps1 -NoDeps             只更新程序（升级用）
    .\scripts\install.ps1 -AutoStart          设置登录自启
    .\scripts\install.ps1 -InstallDir D:\MTTS 自定义安装目录
    .\scripts\install.ps1 -NoStart            装完不自动启动服务
#>
[CmdletBinding()]
param(
  [Alias("Home")][string]$InstallDir = "",
  [string]$Mirror = "",
  [switch]$Cuda,
  [switch]$NoModels,
  [switch]$NoDeps,
  [switch]$AutoStart,
  [switch]$NoPath,
  [switch]$NoStart
)

$ErrorActionPreference = "Stop"
try {
  [Net.ServicePointManager]::SecurityProtocol = `
    [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls11
} catch {}
try {
  [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
  $null = chcp 65001
} catch {}

function Step([string]$msg) { Write-Host ""; Write-Host "==> $msg" -ForegroundColor Cyan }
function Warn([string]$msg) { Write-Host "[注意] $msg" -ForegroundColor Yellow }
function Fail([string]$msg) { Write-Host "[错误] $msg" -ForegroundColor Red; exit 1 }

$SourceDir = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path (Join-Path $SourceDir "pyproject.toml"))) {
  Fail "找不到程序文件（pyproject.toml）。请把整个安装包解压后再运行，不要单独拷走 install.bat"
}

if (-not $env:LOCALAPPDATA) { $env:LOCALAPPDATA = Join-Path $env:USERPROFILE "AppData\Local" }
if (-not $InstallDir) { $InstallDir = Join-Path $env:LOCALAPPDATA "MTTS" }
$Root = [System.IO.Path]::GetFullPath($InstallDir)
$env:MTTS_HOME = $Root
$BinDir = Join-Path $Root "bin"
foreach ($d in @($Root, $BinDir, (Join-Path $Root "logs"), (Join-Path $Root "cache"))) {
  New-Item -ItemType Directory -Force -Path $d | Out-Null
}

Write-Host "MTTS 安装程序" -ForegroundColor White
Write-Host "  系统      Windows $env:PROCESSOR_ARCHITECTURE"
Write-Host "  安装目录  $Root"

# ---------------------------------------------------------------- uv
function Get-Uv {
  $cmd = Get-Command uv -ErrorAction SilentlyContinue
  if ($cmd) { return $cmd.Source }
  $local = Join-Path $BinDir "uv.exe"
  if (Test-Path $local) { return $local }

  Step "下载 uv（Python 包管理器）"
  $arch = if ($env:PROCESSOR_ARCHITECTURE -eq "ARM64") { "aarch64-pc-windows-msvc" } else { "x86_64-pc-windows-msvc" }
  $url = "https://github.com/astral-sh/uv/releases/latest/download/uv-$arch.zip"
  $zip = Join-Path $env:TEMP "mtts-uv.zip"
  $ok = $false
  if (Get-Command curl.exe -ErrorAction SilentlyContinue) {
    & curl.exe -L --retry 3 --connect-timeout 20 --max-time 900 -o $zip $url
    $ok = ($LASTEXITCODE -eq 0) -and (Test-Path $zip)
  }
  if (-not $ok) {
    try {
      Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
      $ok = Test-Path $zip
    } catch { $ok = $false }
  }
  if (-not $ok) { return $null }

  $tmp = Join-Path $BinDir "_uv_tmp"
  Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  Expand-Archive -Path $zip -DestinationPath $tmp -Force
  $exe = Get-ChildItem $tmp -Recurse -Filter uv.exe | Select-Object -First 1
  if (-not $exe) { return $null }
  Copy-Item $exe.FullName $local -Force
  Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue
  Remove-Item -Force $zip -ErrorAction SilentlyContinue
  return $local
}

$Uv = $null
try { $Uv = Get-Uv } catch { $Uv = $null }

# ---------------------------------------------------------------- Python
$Venv = Join-Path $Root "venv"
$Py = Join-Path $Venv "Scripts\python.exe"

if ($Uv) {
  Step "准备 Python 3.12"
  try { & $Uv python install 3.12 } catch { Warn "Python 下载失败，尝试使用系统 Python" }
  if (-not (Test-Path $Py)) {
    try { & $Uv venv --python 3.12 $Venv } catch { Warn "虚拟环境创建失败，尝试使用系统 Python" }
  }
}

if (-not (Test-Path $Py)) {
  Warn "改用系统 Python（需要 3.10 以上）"
  $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
  if ($pyLauncher) {
    & py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)" 2>$null
    if ($LASTEXITCODE -ne 0) {
      Fail "系统 Python 版本过低，请安装 Python 3.12：https://www.python.org/downloads/"
    }
    & py -3 -m venv $Venv
  } else {
    $sysPy = Get-Command python -ErrorAction SilentlyContinue
    if (-not $sysPy) {
      Fail "未找到 Python。请安装 https://www.python.org/downloads/ 后重试（勾选 Add to PATH）"
    }
    & python -m venv $Venv
  }
}
if (-not (Test-Path $Py)) { Fail "虚拟环境创建失败：$Venv" }
Write-Host "  $(& $Py -V)"

# 停掉正在运行的服务，避免替换程序文件时出错
try {
  & $Py -m mtts stop 2>$null | Out-Null
} catch {}

# ---------------------------------------------------------------- 程序
Step "安装 MTTS 程序到 $Root\app"
$AppDir = Join-Path $Root "app"
Remove-Item -Recurse -Force $AppDir -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
Copy-Item (Join-Path $SourceDir "mtts") $AppDir -Recurse
Copy-Item (Join-Path $SourceDir "pyproject.toml") $AppDir
if (Test-Path (Join-Path $SourceDir "README.md")) {
  Copy-Item (Join-Path $SourceDir "README.md") $AppDir
}
Get-ChildItem $AppDir -Recurse -Force -Directory |
  Where-Object { $_.Name -eq "__pycache__" } |
  Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

function Invoke-Pip([string[]]$pipArgs) {
  if ($Uv) { & $Uv pip install --python $Py @pipArgs } else { & $Py -m pip install @pipArgs }
  if ($LASTEXITCODE -ne 0) { throw ("依赖安装失败：" + ($pipArgs -join " ")) }
}

if (-not $NoDeps) {
  if ($Cuda) {
    Step "安装 CUDA 版 torch（NVIDIA 显卡，下载较大）"
    $cudaOk = $false
    try {
      if ($Uv) {
        & $Uv pip install --python $Py torch torchaudio --index-url https://download.pytorch.org/whl/cu126
      } else {
        & $Py -m pip install torch torchaudio --index-url https://download.pytorch.org/whl/cu126
      }
      $cudaOk = ($LASTEXITCODE -eq 0)
    } catch { $cudaOk = $false }
    if (-not $cudaOk) { Warn "CUDA 版安装失败，回退到 CPU 版（不影响使用，只是慢一些）" }
  }
  Step "安装依赖（torch / kokoro / fastapi …，首次约 1-2 GB）"
  Invoke-Pip @($AppDir)
} else {
  Step "跳过依赖安装，仅更新程序"
  if ($Uv) {
    & $Uv pip install --python $Py -e $AppDir --no-deps
  } else {
    & $Py -m pip install -e $AppDir --no-deps
  }
}

Step "安装 spaCy 英文模型（英文发音必需）"
& $Py -c "import importlib.util,sys; sys.exit(0 if importlib.util.find_spec('en_core_web_sm') else 1)"
if ($LASTEXITCODE -ne 0) {
  $wheel = "https://github.com/explosion/spacy-models/releases/download/en_core_web_sm-3.8.0/en_core_web_sm-3.8.0-py3-none-any.whl"
  try {
    Invoke-Pip @($wheel)
  } catch {
    Warn "spaCy 英文模型安装失败，英文合成可能不可用。可手动执行：`"$Py`" -m spacy download en_core_web_sm"
  }
}

# ---------------------------------------------------------------- 模型
if (-not $NoModels) {
  Step "下载语音模型（约 700 MB，首次较慢）"
  $mArgs = @("-m", "mtts", "models")
  if ($Mirror) { $mArgs += @("--mirror", $Mirror) }
  & $Py @mArgs
  if ($LASTEXITCODE -ne 0) {
    Warn "模型下载失败。可稍后执行：mtts models --mirror auto"
  }
} else {
  Warn "已跳过模型下载，稍后执行：mtts models"
}

# ---------------------------------------------------------------- 命令与快捷方式
Step "生成快捷命令与快捷方式"
$shim = Join-Path $BinDir "mtts.cmd"
"@echo off`r`n`"%~dp0..\venv\Scripts\python.exe`" -m mtts %*" | Set-Content -Path $shim -Encoding ASCII

$startCmd = Join-Path $Root "MTTS 启动.cmd"
@"
@echo off
chcp 65001 >nul
title MTTS
"%~dp0venv\Scripts\python.exe" -m mtts start
if not errorlevel 1 start "" http://127.0.0.1:8399
pause
"@ | Set-Content -Path $startCmd -Encoding ASCII

$stopCmd = Join-Path $Root "MTTS 停止.cmd"
"@echo off`r`n`"%~dp0venv\Scripts\python.exe`" -m mtts stop`r`npause" | Set-Content -Path $stopCmd -Encoding ASCII

try {
  $ws = New-Object -ComObject WScript.Shell
  $desktop = [Environment]::GetFolderPath("Desktop")
  if ($desktop) {
    $lnk = $ws.CreateShortcut((Join-Path $desktop "MTTS 语音服务.lnk"))
    $lnk.TargetPath = $startCmd
    $lnk.WorkingDirectory = $Root
    $lnk.IconLocation = "$env:SystemRoot\System32\SHELL32.dll,138"
    $lnk.Description = "MTTS 本地语音合成服务"
    $lnk.Save()
    Write-Host "  已创建桌面快捷方式：MTTS 语音服务"
  }
} catch {
  Warn "桌面快捷方式创建失败（不影响使用）：$_"
}

if (-not $NoPath) {
  $userPath = [Environment]::GetEnvironmentVariable("Path", "User")
  if (-not $userPath) { $userPath = "" }
  if ($userPath -notlike "*$BinDir*") {
    if ($userPath.TrimEnd(";")) { $newPath = "$userPath;$BinDir" } else { $newPath = $BinDir }
    [Environment]::SetEnvironmentVariable("Path", $newPath, "User")
    $env:Path = "$env:Path;$BinDir"
    Write-Host "  已把 $BinDir 加入用户 PATH"
  }
}

if ($AutoStart) {
  Step "设置登录自启"
  & $Py -m mtts autostart install
} else {
  Write-Host "  未设置登录自启（需要时执行：mtts autostart install）"
}

# ---------------------------------------------------------------- 自检
Step "环境自检"
& $Py -m mtts doctor
$doctorOk = ($LASTEXITCODE -eq 0)

if ((-not $NoStart) -and (-not $NoModels)) {
  Step "启动服务"
  & $Py -m mtts start
  if ($LASTEXITCODE -eq 0) {
    Write-Host "  浏览器界面：http://127.0.0.1:8399" -ForegroundColor Green
    try { Start-Process "http://127.0.0.1:8399" } catch {}
  }
}

Write-Host ""
if ($doctorOk) {
  Write-Host "安装完成" -ForegroundColor Green
} else {
  Write-Host "安装完成（自检有提示，见上）" -ForegroundColor Yellow
}
Write-Host ""
Write-Host "  启动服务    $Root\MTTS 启动.cmd"
Write-Host "  停止服务    $Root\MTTS 停止.cmd"
Write-Host "  命令行合成  mtts say `"你好，世界`""
Write-Host "  查看状态    mtts status"
Write-Host "  浏览器界面  http://127.0.0.1:8399"
Write-Host ""
Write-Host "  提示：mtts 命令需要新开一个终端（PATH 已更新）"
Write-Host ""
