"""单元测试（不依赖运行中的服务、不下载模型）。

用法：.venv/bin/python tests/test_unit.py
"""
from __future__ import annotations

import importlib
import io
import os
import sys
import tempfile
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

FAILS: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    if not cond:
        FAILS.append(name)


# ---------------------------------------------------------------- 跨平台路径
def test_config_paths() -> None:
    import mtts.config as cfg

    real_platform = sys.platform
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp).resolve()
        cases = {
            "win32": ({"LOCALAPPDATA": tmp}, base / "MTTS"),
            "darwin": ({}, (Path.home() / "Library" / "Application Support" / "MTTS").resolve()),
            "linux": ({"XDG_DATA_HOME": tmp}, base / "MTTS"),
        }
        for platform, (env, expect) in cases.items():
            keys = ("LOCALAPPDATA", "XDG_DATA_HOME", "MTTS_HOME",
                    "MTTS_HF_HOME", "HF_HOME", "HF_HUB_CACHE")
            old = {k: os.environ.get(k) for k in keys}
            for k in old:
                os.environ.pop(k, None)
            os.environ.update(env)
            sys.platform = platform
            try:
                importlib.reload(cfg)
                check(f"config.home[{platform}]", cfg.HOME == expect, str(cfg.HOME))
                check(f"config.hf[{platform}]",
                      cfg.HF_HUB_CACHE.parent == (cfg.HOME / "hf").resolve())
            finally:
                for k, v in old.items():
                    if v is None:
                        os.environ.pop(k, None)
                    else:
                        os.environ[k] = v
    sys.platform = real_platform
    importlib.reload(cfg)


def test_mtts_home_override() -> None:
    import mtts.config as cfg

    with tempfile.TemporaryDirectory() as tmp:
        old = os.environ.get("MTTS_HOME")
        os.environ["MTTS_HOME"] = tmp
        try:
            importlib.reload(cfg)
            check("MTTS_HOME 覆盖", cfg.HOME == Path(tmp).resolve(), str(cfg.HOME))
        finally:
            if old is None:
                os.environ.pop("MTTS_HOME", None)
            else:
                os.environ["MTTS_HOME"] = old
    importlib.reload(cfg)


# ---------------------------------------------------------------- 引擎逻辑
def test_voice_logic() -> None:
    from mtts.engine import TTSError, detect_lang, resolve_voice, voice_lang

    check("detect_lang 中文", detect_lang("你好，世界") == "z")
    check("detect_lang 英文", detect_lang("Hello world") == "a")
    check("detect_lang 中英混排", detect_lang("请 push 一下") == "z")
    check("voice_lang zf", voice_lang("zf_001") == "z")
    check("voice_lang am", voice_lang("am_michael") == "a")
    check("默认中文音色", resolve_voice(None, "z", "你好") == "zf_001")
    check("默认英文音色", resolve_voice(None, None, "hi") == "af_heart")
    check("OpenAI 别名 alloy", resolve_voice("alloy", None, "hi") == "af_heart")
    try:
        resolve_voice("af_heart", "z", "你好")
        check("语言不匹配应报错", False)
    except TTSError:
        check("语言不匹配应报错", True)
    try:
        resolve_voice("nope_voice", None, "hi")
        check("未知音色应报错", False)
    except TTSError:
        check("未知音色应报错", True)

    # 中文文本 + 英文音色：明确报错（否则只会合成出静音）
    try:
        resolve_voice("af_heart", None, "你好，世界")
        check("中文文本配英文音色应报错", False)
    except TTSError as e:
        check("中文文本配英文音色应报错", "中文" in str(e), str(e)[:24])

    # OpenAI 通用音色名跟随文本语言
    check("alloy + 中文文本 -> 中文音色", resolve_voice("alloy", None, "你好") == "zf_001")
    check("alloy + 英式 -> bf_emma", resolve_voice("alloy", "b", "Hello") == "bf_emma")

    # 英文文本 + 中文音色允许（中文模型能读英文）
    check("英文文本 + 中文音色允许", resolve_voice("zf_001", None, "Hello there") == "zf_001")


# ---------------------------------------------------------------- 音频编码
def test_audio() -> None:
    from mtts import audio

    sr = 24000
    t = np.linspace(0, 1.0, sr, endpoint=False)
    wav = (0.3 * np.sin(2 * np.pi * 440 * t)).astype(np.float32)
    caps = audio.capabilities()
    print(f"      编码能力: {caps}")

    data, mime = audio.encode(wav, sr, "wav")
    check("wav 编码", data[:4] == b"RIFF" and mime == "audio/wav", f"{len(data)}B")

    data, _ = audio.encode(wav, sr, "pcm")
    check("pcm 编码", len(data) == sr * 2, f"{len(data)}B")

    data, _ = audio.encode(wav, sr, "flac")
    check("flac 编码", data[:4] == b"fLaC", f"{len(data)}B")

    if caps["mp3"]:
        data, mime = audio.encode(wav, sr, "mp3")
        check("mp3 编码", data[:2] == b"\xff\xfb" or data[:3] == b"ID3" or data[:1] == b"\xff",
              f"{caps['mp3']}, {len(data)}B")
        check("mp3 MIME", mime == "audio/mpeg")
    else:
        print("SKIP  mp3 编码（无 lameenc / ffmpeg）")

    if caps["opus"]:
        data, _ = audio.encode(wav, sr, "opus")
        check("opus 编码", data[:4] == b"OggS", f"{len(data)}B")
    else:
        print("SKIP  opus 编码（无 ffmpeg）")

    try:
        audio.encode(wav, sr, "xyz")
        check("非法格式应报错", False)
    except audio.UnsupportedFormat:
        check("非法格式应报错", True)


# ---------------------------------------------------------------- CLI
def test_cli() -> None:
    from mtts.cli import build_parser

    p = build_parser()
    a = p.parse_args(["say", "hello", "-o", "out.mp3", "-v", "af_heart", "-s", "1.2"])
    check("CLI say 参数", a.text == "hello" and a.out == "out.mp3"
          and a.voice == "af_heart" and abs(a.speed - 1.2) < 1e-6)
    a = p.parse_args(["start", "--port", "9000"])
    check("CLI start 参数", a.port == 9000)
    a = p.parse_args(["models", "--mirror", "auto"])
    check("CLI models 镜像", a.mirror == "auto")
    a = p.parse_args(["autostart", "install"])
    check("CLI autostart", a.action == "install")


# ---------------------------------------------------------------- 服务
def test_windows_helpers() -> None:
    """Windows 相关的字符串生成（在 mac 上也能验证引号/路径拼接是否正确）。"""
    from mtts import service

    vbs = service._windows_autostart_vbs()
    check("VBS 含 WScript.Shell", "CreateObject(\"WScript.Shell\")" in vbs)
    check("VBS 静默启动", ", 0, False" in vbs)
    check("VBS 调用 mtts serve", "-m mtts serve" in vbs)

    plist = service._launchd_plist()
    check("launchd plist 结构", "<key>Label</key>" in plist and "com.mtts.service" in plist)

    unit = service._systemd_unit()
    check("systemd unit 结构", "[Service]" in unit and "mtts serve" in unit)

    from mtts import config

    old = config.HOST
    config.HOST = "0.0.0.0"
    check("0.0.0.0 显示成 127.0.0.1", config.url().startswith("http://127.0.0.1:"))
    config.HOST = old


def test_server_import() -> None:
    import mtts.server as srv

    routes = {r.path for r in srv.app.routes}
    for path in ("/health", "/info", "/v1/audio/speech", "/tts", "/v1/voices", "/v1/models", "/"):
        check(f"路由 {path}", path in routes)


def main() -> int:
    test_config_paths()
    test_mtts_home_override()
    test_voice_logic()
    test_audio()
    test_cli()
    test_windows_helpers()
    test_server_import()
    print()
    if FAILS:
        print(f"失败 {len(FAILS)} 项：{', '.join(FAILS)}")
        return 1
    print("全部通过")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
