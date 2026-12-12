"""配置与路径：所有持久化文件都放在跨平台的数据目录里。

默认位置：
  Windows  %LOCALAPPDATA%\\MTTS
  macOS    ~/Library/Application Support/MTTS
  Linux    $XDG_DATA_HOME/MTTS 或 ~/.local/share/MTTS

可用环境变量 MTTS_HOME 整体覆盖。
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "MTTS"


def _default_home() -> Path:
    env = os.environ.get("MTTS_HOME", "").strip()
    if env:
        return Path(env).expanduser().resolve()
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base).expanduser().resolve() / APP_NAME
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / APP_NAME).resolve()
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base).expanduser().resolve() / APP_NAME


HOME = _default_home()
CONFIG_DIR = HOME
CACHE_DIR = HOME / "cache"
LOG_DIR = HOME / "logs"
RUN_DIR = HOME / "run"
BIN_DIR = HOME / "bin"

HF_HOME = Path(os.environ.get("MTTS_HF_HOME", HOME / "hf")).expanduser().resolve()
HF_HUB_CACHE = HF_HOME / "hub"

for _d in (HOME, CACHE_DIR, LOG_DIR, RUN_DIR, BIN_DIR, HF_HOME, HF_HUB_CACHE):
    try:
        _d.mkdir(parents=True, exist_ok=True)
    except OSError:  # 只读环境下不致命
        pass

# 必须在 import huggingface_hub 之前设置
os.environ.setdefault("HF_HOME", str(HF_HOME))
os.environ.setdefault("HF_HUB_CACHE", str(HF_HUB_CACHE))
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

# ---- 模型（Apache-2.0） ----
EN_REPO = os.environ.get("MTTS_EN_REPO", "hexgrad/Kokoro-82M")
ZH_REPO = os.environ.get("MTTS_ZH_REPO", "hexgrad/Kokoro-82M-v1.1-zh")

# 国内网络可用 https://hf-mirror.com
HF_ENDPOINT_OVERRIDE = os.environ.get("MTTS_HF_ENDPOINT", "").strip()
if HF_ENDPOINT_OVERRIDE:
    os.environ["HF_ENDPOINT"] = HF_ENDPOINT_OVERRIDE

# ---- 服务 ----
HOST = os.environ.get("MTTS_HOST", "127.0.0.1")
PORT = int(os.environ.get("MTTS_PORT", "8399"))
DEVICE = os.environ.get("MTTS_DEVICE", "auto")   # auto / cpu / mps / cuda
MAX_CONCURRENCY = int(os.environ.get("MTTS_MAX_CONCURRENCY", "2"))
# 浏览器跨域调用开关：留空=关闭；"*"=允许任意来源；也可写逗号分隔的白名单
CORS_ORIGINS = os.environ.get("MTTS_CORS", "").strip()

# ---- 默认语音 ----
DEFAULT_VOICE_ZH = os.environ.get("MTTS_DEFAULT_VOICE_ZH", "zf_001")
DEFAULT_VOICE_EN = os.environ.get("MTTS_DEFAULT_VOICE_EN", "af_heart")
DEFAULT_SPEED = float(os.environ.get("MTTS_DEFAULT_SPEED", "1.0"))

# ---- 结果缓存 ----
CACHE_ENABLED = os.environ.get("MTTS_CACHE", "1").lower() not in ("0", "false", "no")
CACHE_MAX_BYTES = int(os.environ.get("MTTS_CACHE_MAX_BYTES", str(256 * 1024 * 1024)))

# ---- 外部工具 ----
FFMPEG = os.environ.get("MTTS_FFMPEG", "").strip()

SAMPLE_RATE = 24000

# ---- 离线解析 ----
# 模型已在本机时强制离线：避免每次换用新音色都向 HF 发 HEAD 请求（国内会慢 2-3 秒）
_HF_OFFLINE = os.environ.get("MTTS_HF_OFFLINE", "auto").lower()
if _HF_OFFLINE in ("1", "true", "auto", ""):
    _repos_ready = all(
        (HF_HUB_CACHE / f"models--{r.replace('/', '--')}").is_dir()
        for r in (EN_REPO, ZH_REPO)
    )
    if _HF_OFFLINE in ("1", "true") or (_HF_OFFLINE == "auto" and _repos_ready):
        os.environ["HF_HUB_OFFLINE"] = "1"


def url(host: str = "", port: int | None = None) -> str:
    h = host or HOST
    p = port or PORT
    if h in ("0.0.0.0", "::", ""):
        h = "127.0.0.1"
    return f"http://{h}:{p}"


def summary() -> dict:
    return {
        "home": str(HOME),
        "hf": str(HF_HOME),
        "host": HOST,
        "port": PORT,
        "device": DEVICE,
        "platform": sys.platform,
        "offline": os.environ.get("HF_HUB_OFFLINE") == "1",
    }
