"""MTTS HTTP 服务：本地 TTS 接口（含 OpenAI 兼容端点）。

端点：
  GET  /                     浏览器测试页
  GET  /health               健康检查
  GET  /v1/models            OpenAI 兼容模型列表
  GET  /v1/voices            音色列表
  POST /v1/audio/speech      OpenAI 兼容语音合成（返回音频二进制）
  POST /tts                  简化接口（可返回 base64 JSON）
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import threading
import time
from collections import OrderedDict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, Field

from . import __version__, audio, config
from .engine import LANG_NAMES, TTSError, detect_lang, engine

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s | %(message)s",
)
log = logging.getLogger("mtts")

STARTED_AT = time.time()
READY = threading.Event()
LOAD_ERROR: list[str] = []


# ---------------------------------------------------------------- 缓存
class AudioCache:
    """按 (text,voice,speed,fmt) 缓存编码后的音频，LRU + 总量上限。"""

    def __init__(self, max_bytes: int = config.CACHE_MAX_BYTES) -> None:
        self.max_bytes = max_bytes
        self._data: "OrderedDict[str, tuple[bytes, float]]" = OrderedDict()
        self._size = 0
        self._lock = threading.Lock()

    @staticmethod
    def key(text: str, voice: str, speed: float, fmt: str) -> str:
        raw = json.dumps([text, voice, round(speed, 3), fmt], ensure_ascii=False)
        return hashlib.sha256(raw.encode()).hexdigest()

    def get(self, key: str) -> Optional[tuple[bytes, float]]:
        with self._lock:
            item = self._data.get(key)
            if item is not None:
                self._data.move_to_end(key)
            return item

    def put(self, key: str, data: bytes, duration: float = 0.0) -> None:
        with self._lock:
            if key in self._data:
                self._size -= len(self._data[key][0])
                del self._data[key]
            self._data[key] = (data, duration)
            self._size += len(data)
            while self._size > self.max_bytes and self._data:
                _, old = self._data.popitem(last=False)
                self._size -= len(old[0])

    def stats(self) -> dict:
        with self._lock:
            return {"entries": len(self._data), "bytes": self._size}


cache = AudioCache() if config.CACHE_ENABLED else None
_sem = asyncio.Semaphore(config.MAX_CONCURRENCY)


def _warmup() -> None:
    try:
        engine.warmup(("a", "z"))
        READY.set()
        log.info("模型预热完成，device=%s", engine.device)
    except Exception as e:  # pragma: no cover
        LOAD_ERROR.append(str(e))
        log.exception("模型预热失败")
        READY.set()


@asynccontextmanager
async def _lifespan(app: FastAPI):
    threading.Thread(target=_warmup, daemon=True, name="warmup").start()
    yield


app = FastAPI(title="MTTS", version=__version__,
              description="本地中英文 TTS 服务（Kokoro-82M）", lifespan=_lifespan)

if config.CORS_ORIGINS:
    from fastapi.middleware.cors import CORSMiddleware

    _origins = (["*"] if config.CORS_ORIGINS == "*"
                else [o.strip() for o in config.CORS_ORIGINS.split(",") if o.strip()])
    app.add_middleware(
        CORSMiddleware, allow_origins=_origins, allow_methods=["*"],
        allow_headers=["*"], expose_headers=["x-voice", "x-cached",
                                             "x-duration-seconds", "content-disposition"])


# ---------------------------------------------------------------- 模型定义
class SpeechRequest(BaseModel):
    """兼容 OpenAI /v1/audio/speech 请求体。"""

    model: str = "kokoro"
    input: str = Field("", description="待合成文本")
    voice: Optional[str] = Field(None, description="音色 id，如 zf_xiaoxiao / af_heart")
    response_format: str = Field("mp3", description="wav|mp3|opus|aac|flac|pcm")
    speed: float = config.DEFAULT_SPEED
    # 以下为扩展字段（OpenAI 没有）
    text: Optional[str] = None
    lang: Optional[str] = Field(None, description="a/b/z/j/e/f/h/i/p，留空自动判断")
    format: Optional[str] = None

    def resolved_text(self) -> str:
        return (self.input or self.text or "").strip()

    def resolved_format(self) -> str:
        return (self.format or self.response_format or "mp3").lower()


def _error(message: str, status: int = 400, etype: str = "invalid_request_error"):
    return JSONResponse(status_code=status, content={"error": {
        "message": message, "type": etype, "param": None, "code": None}})


async def _wait_ready(timeout: float = 300.0) -> bool:
    if READY.is_set():
        return True
    await asyncio.to_thread(READY.wait, timeout)
    return READY.is_set()


async def _synth(text: str, voice: Optional[str], lang: Optional[str],
                 speed: float, fmt: str) -> tuple[bytes, dict]:
    key = None
    if cache is not None:
        from .engine import resolve_voice

        v = resolve_voice(voice, lang, text)
        key = cache.key(text, v, speed, fmt)
        hit = cache.get(key)
        if hit is not None:
            data, duration = hit
            return data, {"cached": True, "voice": v, "format": fmt,
                          "duration": duration, "sample_rate": config.SAMPLE_RATE}

    async with _sem:
        wav, sr = await asyncio.to_thread(engine.synthesize, text, voice, lang, speed)
    data, _mime = await asyncio.to_thread(audio.encode, wav, sr, fmt)
    duration = audio.duration_seconds(wav, sr)
    info = {"cached": False, "voice": resolve_voice(voice, lang, text),
            "format": fmt, "duration": duration, "sample_rate": sr}
    if cache is not None and key:
        cache.put(key, data, duration)
    return data, info


# ---------------------------------------------------------------- 端点
@app.get("/health")
async def health():
    return {
        "status": "ok" if READY.is_set() and not LOAD_ERROR else ("loading" if not READY.is_set() else "error"),
        "version": __version__,
        "home": str(config.HOME),
        "models": {"en": config.EN_REPO, "zh": config.ZH_REPO},
        "device": engine.device,
        "sample_rate": config.SAMPLE_RATE,
        "ready": READY.is_set(),
        "load_error": LOAD_ERROR[0] if LOAD_ERROR else None,
        "uptime_seconds": round(time.time() - STARTED_AT, 1),
        "cache": cache.stats() if cache else None,
    }


@app.get("/info")
async def info():
    return {
        "version": __version__,
        "home": str(config.HOME),
        "platform": config.summary()["platform"],
        "device": engine.device,
        "sample_rate": config.SAMPLE_RATE,
        "formats": audio.capabilities(),
        "languages": LANG_NAMES,
        "defaults": {"zh": config.DEFAULT_VOICE_ZH, "en": config.DEFAULT_VOICE_EN},
    }


@app.get("/v1/models")
async def models():
    return {"object": "list", "data": [
        {"id": "kokoro", "object": "model", "created": int(STARTED_AT),
         "owned_by": "local", "root": config.EN_REPO},
        {"id": "kokoro-v1.0", "object": "model", "created": int(STARTED_AT),
         "owned_by": "local", "root": config.EN_REPO},
        {"id": "kokoro-v1.1-zh", "object": "model", "created": int(STARTED_AT),
         "owned_by": "local", "root": config.ZH_REPO},
    ]}


@app.get("/v1/voices")
@app.get("/api/voices")
async def voices():
    return {"object": "list", "data": engine.voices_info(),
            "languages": LANG_NAMES,
            "defaults": {"zh": config.DEFAULT_VOICE_ZH, "en": config.DEFAULT_VOICE_EN}}


@app.post("/v1/audio/speech")
async def speech(req: SpeechRequest):
    text = req.resolved_text()
    if not text:
        return _error("input 不能为空")
    if not await _wait_ready(300):
        return _error("模型仍在加载，请稍后重试", 503, "server_error")
    if LOAD_ERROR:
        return _error(f"模型加载失败：{LOAD_ERROR[0]}", 503, "server_error")
    fmt = req.resolved_format()
    try:
        data, info = await _synth(text, req.voice, req.lang, req.speed, fmt)
    except TTSError as e:
        return _error(str(e))
    except ValueError as e:
        return _error(str(e))
    mime = audio.MIME.get(fmt, "application/octet-stream")
    headers = {
        "Content-Disposition": f'inline; filename="speech.{fmt}"',
        "X-Voice": str(info.get("voice", "")),
        "X-Cached": "1" if info.get("cached") else "0",
    }
    if "duration" in info:
        headers["X-Duration-Seconds"] = str(info["duration"])
    return Response(content=data, media_type=mime, headers=headers)


class TTSJsonRequest(BaseModel):
    text: str
    voice: Optional[str] = None
    lang: Optional[str] = None
    speed: float = config.DEFAULT_SPEED
    format: str = "wav"
    base64: bool = False


@app.post("/tts")
async def tts(req: TTSJsonRequest):
    """简化接口：默认返回音频二进制；base64=true 时返回 JSON。"""
    if not await _wait_ready(300):
        return _error("模型仍在加载，请稍后重试", 503, "server_error")
    try:
        data, info = await _synth(req.text, req.voice, req.lang, req.speed, req.format)
    except TTSError as e:
        return _error(str(e))
    except ValueError as e:
        return _error(str(e))
    if req.base64:
        return {**info, "audio_base64": base64.b64encode(data).decode(),
                "mime": audio.MIME.get(req.format, "application/octet-stream")}
    return Response(content=data, media_type=audio.MIME.get(req.format, "application/octet-stream"),
                    headers={"X-Voice": str(info.get("voice", "")),
                             "X-Cached": "1" if info.get("cached") else "0",
                             "X-Duration-Seconds": str(info.get("duration", ""))})


@app.get("/api/languages")
async def languages():
    return {"languages": [{"code": k, "name": v} for k, v in LANG_NAMES.items()],
            "defaults": {"zh": config.DEFAULT_VOICE_ZH, "en": config.DEFAULT_VOICE_EN},
            "sample_rate": config.SAMPLE_RATE}


@app.get("/api/detect")
async def detect(text: str = ""):
    """根据文本判断语言，并给出建议音色（便于客户端决定 voice）。"""
    lang = detect_lang(text) if text.strip() else None
    return {
        "text": text,
        "lang": lang,
        "language": LANG_NAMES.get(lang) if lang else None,
        "suggest_voice": ((config.DEFAULT_VOICE_ZH if lang == "z"
                           else config.DEFAULT_VOICE_EN) if lang else None),
    }


STATIC = Path(__file__).resolve().parent / "static"


@app.get("/")
async def index():
    return FileResponse(STATIC / "index.html")
