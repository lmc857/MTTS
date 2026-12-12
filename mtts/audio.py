"""音频编码：wav / flac / mp3 / opus / aac / pcm。

- wav、flac：soundfile（自带 libsndfile，三平台通用）
- mp3：优先 lameenc（纯 Python 依赖，无需装 ffmpeg），否则回退 ffmpeg
- opus、aac：需要 ffmpeg

返回 MIME 与字节串；不支持时抛 UnsupportedFormat（服务端会转成 400）。
"""
from __future__ import annotations

import io
import os
import shutil
import subprocess
import sys
from typing import Optional

import numpy as np

MIME = {
    "wav": "audio/wav",
    "flac": "audio/flac",
    "mp3": "audio/mpeg",
    "opus": "audio/ogg",
    "ogg": "audio/ogg",
    "aac": "audio/mp4",
    "m4a": "audio/mp4",
    "pcm": "audio/pcm",
}
FORMATS = tuple(MIME)


class UnsupportedFormat(ValueError):
    pass


# ---------------------------------------------------------------- 外部工具
def find_ffmpeg() -> Optional[str]:
    explicit = os.environ.get("MTTS_FFMPEG", "").strip()
    if explicit and os.path.isfile(explicit):
        return explicit
    found = shutil.which("ffmpeg")
    if found:
        return found
    candidates = []
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "")
        candidates += [
            os.path.join(local, r"Microsoft\WinGet\Links\ffmpeg.exe"),
            r"C:\ffmpeg\bin\ffmpeg.exe",
            r"C:\Program Files\ffmpeg\bin\ffmpeg.exe",
        ]
    else:
        candidates += ["/opt/homebrew/bin/ffmpeg", "/usr/local/bin/ffmpeg", "/usr/bin/ffmpeg"]
    for c in candidates:
        if c and os.path.isfile(c):
            return c
    return None


def _lameenc() -> Optional[object]:
    try:
        import lameenc

        return lameenc
    except Exception:
        return None


def capabilities() -> dict:
    lame = _lameenc()
    ff = find_ffmpeg()
    return {
        "wav": "soundfile",
        "flac": "soundfile",
        "mp3": "lameenc" if lame else ("ffmpeg" if ff else None),
        "opus": "ffmpeg" if ff else None,
        "aac": "ffmpeg" if ff else None,
        "pcm": "builtin",
        "ffmpeg": ff,
    }


# ---------------------------------------------------------------- 编码
def to_wav_bytes(wav: np.ndarray, sr: int) -> bytes:
    import soundfile as sf

    buf = io.BytesIO()
    sf.write(buf, wav, sr, format="WAV", subtype="PCM_16")
    return buf.getvalue()


def _pcm16(wav: np.ndarray) -> bytes:
    return (np.clip(wav, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


def _encode_mp3(wav: np.ndarray, sr: int) -> bytes:
    lameenc = _lameenc()
    if lameenc is not None:
        enc = lameenc.Encoder()
        enc.set_bit_rate(128)
        enc.set_in_sample_rate(int(sr))
        enc.set_channels(1)
        enc.set_quality(2)
        data = enc.encode(_pcm16(wav)) + enc.flush()
        return bytes(data)
    ff = find_ffmpeg()
    if not ff:
        raise UnsupportedFormat(
            "当前环境没有 MP3 编码器（lameenc 未安装且找不到 ffmpeg）；"
            "请改用 wav，或执行 pip install lameenc")
    return _ffmpeg(ff, to_wav_bytes(wav, sr),
                   ["-f", "mp3", "-codec:a", "libmp3lame", "-b:a", "128k"])


def _ffmpeg(exe: str, src: bytes, args: list[str]) -> bytes:
    proc = subprocess.run(
        [exe, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", *args, "pipe:1"],
        input=src, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode(errors="ignore")[:300]
        raise UnsupportedFormat(f"音频转码失败：{err}")
    return proc.stdout


def encode(wav: np.ndarray, sr: int, fmt: str = "wav") -> tuple[bytes, str]:
    fmt = (fmt or "wav").lower().strip().lstrip(".")
    if fmt == "wav":
        return to_wav_bytes(wav, sr), MIME["wav"]
    if fmt == "pcm":
        return _pcm16(wav), MIME["pcm"]
    if fmt == "flac":
        import soundfile as sf

        buf = io.BytesIO()
        sf.write(buf, wav, sr, format="FLAC")
        return buf.getvalue(), MIME["flac"]
    if fmt == "mp3":
        return _encode_mp3(wav, sr), MIME["mp3"]
    if fmt in ("opus", "ogg", "aac", "m4a"):
        ff = find_ffmpeg()
        if not ff:
            raise UnsupportedFormat(
                f"输出 {fmt} 需要 ffmpeg，但系统里没找到；请改用 mp3 或 wav"
                "（Windows 可 winget install Gyan.FFmpeg）")
        src = to_wav_bytes(wav, sr)
        if fmt in ("opus", "ogg"):
            return _ffmpeg(ff, src, ["-f", "ogg", "-codec:a", "libopus", "-b:a", "48k"]), MIME["opus"]
        return _ffmpeg(ff, src, ["-f", "mp4", "-codec:a", "aac", "-b:a", "128k"]), MIME["aac"]
    raise UnsupportedFormat(f"不支持的音频格式: {fmt}（可选 {', '.join(FORMATS)}）")


def duration_seconds(wav: np.ndarray, sr: int) -> float:
    return round(len(wav) / float(sr), 3)
