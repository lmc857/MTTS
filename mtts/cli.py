"""命令行入口：mtts <子命令>

  mtts serve                 前台运行服务
  mtts start | stop | restart | status
  mtts say "文字" [-o out.mp3] [-v zf_001] [-s 1.1]
  mtts voices [zh|en]
  mtts doctor                环境自检
  mtts models [--mirror]     下载/校验模型
  mtts autostart install|uninstall|status
  mtts open                  打开浏览器界面

接口文档：docs/API.md；服务启动后在线调试 http://127.0.0.1:8399/docs
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from . import __version__, config

IS_WIN = os.name == "nt"


# ---------------------------------------------------------------- 工具
def _utf8_console() -> None:
    """Windows 控制台默认 GBK，中文会乱码/报错，这里统一切到 UTF-8。"""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _say(text: str) -> None:
    print(text)


def _post_json(path: str, payload: dict, timeout: float = 300) -> tuple[bytes, dict]:
    req = urllib.request.Request(
        config.url() + path, data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        try:
            msg = json.loads(e.read())["error"]["message"]
        except Exception:
            msg = e.reason
        raise RuntimeError(f"{e.code}: {msg}") from None
    except urllib.error.URLError as e:
        raise RuntimeError(f"无法连接 {config.url()}（{e.reason}）") from None


def _get_json(path: str, timeout: float = 10) -> dict:
    with urllib.request.urlopen(config.url() + path, timeout=timeout) as r:
        return json.loads(r.read())


def _hdr(headers: dict, name: str) -> str:
    for k, v in headers.items():
        if k.lower() == name.lower():
            return v
    return ""


def _need_server(auto_start: bool = True) -> None:
    from . import service

    h = service.health()
    if h and h.get("ready"):
        return
    if not auto_start:
        raise RuntimeError(f"服务未就绪（{config.url()}），请先运行 mtts start")
    _say(f"服务未运行，正在启动…（首次加载模型约 20-60 秒）")
    service.start(quiet=False)


def _play(path: str) -> None:
    """尽量用系统自带播放器播放，失败就提示文件位置。"""
    try:
        if IS_WIN:
            if path.lower().endswith(".wav"):
                import winsound

                winsound.PlaySound(path, winsound.SND_FILENAME)
                return
            os.startfile(path)  # noqa: S606  用默认播放器打开
            return
        if sys.platform == "darwin" and shutil.which("afplay"):
            subprocess.run(["afplay", path], check=False)
            return
        for cmd in (["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"],
                    ["paplay"], ["aplay", "-q"]):
            if shutil.which(cmd[0]):
                subprocess.run(cmd + [path], check=False)
                return
    except Exception:
        pass
    _say(f"（没找到可用播放器，音频已保存到 {path}）")


# ---------------------------------------------------------------- 子命令
def cmd_serve(args) -> int:
    import uvicorn

    host = args.host or config.HOST
    port = int(args.port or config.PORT)
    device = args.device or config.DEVICE
    # 先改配置，再导入 server（引擎单例在导入时创建）
    config.HOST, config.PORT, config.DEVICE = host, port, device
    os.environ.update(MTTS_HOST=host, MTTS_PORT=str(port), MTTS_DEVICE=device)

    from .server import app

    _say(f"MTTS {__version__}  http://{(host if host not in ('0.0.0.0', '::') else '127.0.0.1')}:{port}"
         f"  device={device}  home={config.HOME}")
    uvicorn.run(app, host=host, port=port, workers=1, log_level=args.log_level)
    return 0


def cmd_start(args) -> int:
    from . import service

    try:
        r = service.start(args.host, args.port)
    except Exception as e:
        _say(f"启动失败：{e}")
        return 1
    if r.get("already"):
        _say(f"服务已在运行：{r['url']}")
    else:
        _say(f"服务已启动：{r['url']}  (PID {r['pid']})")
    dev = (r.get("health") or {}).get("device")
    if dev:
        _say(f"推理设备：{dev}")
    return 0


def cmd_stop(args) -> int:
    from . import service

    ok = service.stop()
    _say("已停止" if ok else "服务没有在运行")
    return 0


def cmd_restart(args) -> int:
    from . import service

    service.stop()
    return cmd_start(args)


def cmd_status(args) -> int:
    from . import service

    s = service.status()
    if not s["running"]:
        _say(f"服务未运行（数据目录 {s['home']}）")
        _say(f"启动命令：mtts start      日志：{s['log']}")
        return 1
    h = s["health"] or {}
    _say(f"运行中   {s['url']}   PID {s['pid']}")
    _say(f"版本     {h.get('version', '?')}   设备 {h.get('device', '?')}   "
         f"采样率 {h.get('sample_rate', '?')} Hz")
    _say(f"模型     中文 {h.get('models', {}).get('zh', '?')}")
    _say(f"         英文 {h.get('models', {}).get('en', '?')}")
    _say(f"数据目录 {h.get('home', '?')}")
    _say(f"日志     {s['log']}")
    return 0


def cmd_say(args) -> int:
    text = args.text
    if not text:
        if sys.stdin.isatty():
            _say("用法：mtts say \"要朗读的文字\" [-o 输出文件]")
            return 2
        text = sys.stdin.read().strip()
    if not text:
        _say("输入为空")
        return 2

    out = args.out
    fmt = args.format
    if not fmt:
        fmt = Path(out).suffix.lstrip(".").lower() if out and Path(out).suffix else "wav"
    if fmt in ("ogg",):
        fmt = "opus"

    try:
        _need_server(auto_start=not args.no_start)
        audio, headers = _post_json("/v1/audio/speech", {
            "input": text, "voice": args.voice, "speed": args.speed,
            "response_format": fmt})
    except RuntimeError as e:
        _say(f"合成失败：{e}")
        return 1

    if out:
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        Path(out).write_bytes(audio)
        _say(f"已保存 {out}  ({_hdr(headers, 'x-duration-seconds')}s, "
             f"voice={_hdr(headers, 'x-voice')})")
        return 0

    fd, tmp = tempfile.mkstemp(prefix="mtts_", suffix="." + fmt)
    os.close(fd)
    Path(tmp).write_bytes(audio)
    _play(tmp)
    try:
        os.unlink(tmp)
    except OSError:
        pass
    return 0


def cmd_voices(args) -> int:
    try:
        _need_server(auto_start=True)
        data = _get_json("/v1/voices")["data"]
    except (RuntimeError, urllib.error.URLError) as e:
        _say(f"读取音色失败：{e}")
        return 1
    want = {"zh": "zh-CN", "en": "en-US", "en-gb": "en-GB"}.get((args.lang or "").lower())
    groups: dict[str, list[str]] = {}
    for v in data:
        if want and v["language"] != want and not (args.lang == "en" and v["language"].startswith("en-")):
            continue
        groups.setdefault(v["language"], []).append(v["id"])
    for lang in sorted(groups):
        _say(f"{lang:6s} ({len(groups[lang])})  {'  '.join(groups[lang])}")
    return 0


MIRROR = "https://hf-mirror.com"


def cmd_models(args) -> int:
    mirror = (MIRROR if args.mirror == "auto" else args.mirror) if args.mirror else ""
    if mirror:
        os.environ["MTTS_HF_ENDPOINT"] = mirror
        os.environ["HF_ENDPOINT"] = mirror

    from .engine import TTSEngine

    eng = TTSEngine()
    _say(f"模型目录：{config.HF_HOME}")
    try:
        eng.ensure_models()
    except Exception as e:
        if mirror:
            _say(f"下载失败：{e}")
            return 1
        _say(f"直连 HuggingFace 失败（{type(e).__name__}），改用镜像 {MIRROR} 重试…")
        env = {**os.environ, "MTTS_HF_ENDPOINT": MIRROR, "HF_ENDPOINT": MIRROR}
        return subprocess.call([sys.executable, "-m", "mtts", "models", "--mirror", MIRROR],
                               env=env)
    voices = eng.voices()
    _say(f"已就绪：中文 {config.ZH_REPO} / 英文 {config.EN_REPO}，共 {len(voices)} 个音色")
    return 0


def cmd_doctor(args) -> int:
    from . import audio, service

    ok = True
    _say(f"MTTS {__version__}  ({sys.platform}, Python {sys.version.split()[0]})")
    _say(f"数据目录  {config.HOME}")
    _say(f"模型缓存  {config.HF_HOME}")

    # 模型
    from .engine import TTSEngine

    eng = TTSEngine()
    snap_ok = all(eng._local_snapshot(r, ["config.json"]) for r in (config.EN_REPO, config.ZH_REPO))
    voices = len(eng.voices()) if snap_ok else 0
    _say(f"模型文件  {'已就绪' if snap_ok else '缺失'}   音色 {voices} 个")
    if not snap_ok:
        ok = False
        _say("          → 运行 mtts models 下载（国内可加 --mirror auto）")

    # 推理设备
    try:
        import torch

        dev = eng.device
        extra = ""
        if dev == "cuda":
            extra = f" ({torch.cuda.get_device_name(0)})"
        _say(f"推理设备  {dev}{extra}   torch {torch.__version__}")
    except Exception as e:  # pragma: no cover
        ok = False
        _say(f"推理设备  不可用：{e}")

    # 编码器
    caps = audio.capabilities()
    _say(f"音频编码  wav={caps['wav']}  mp3={caps['mp3'] or '无'}  "
         f"opus={caps['opus'] or '无'}  aac={caps['aac'] or '无'}")
    if not caps["mp3"]:
        _say("          → mp3 不可用：pip install lameenc，或安装 ffmpeg")

    # 服务
    h = service.health()
    if h and h.get("ready"):
        _say(f"服务      {config.url()}  运行中（device={h.get('device')}）")
        if h.get("device") != eng.device:
            _say(f"          注意：服务进程用的是 {h.get('device')}，与当前检查环境不同")
    else:
        _say(f"服务      {config.url()}  未运行（mtts start 启动）")

    # 端口
    import socket

    with socket.socket() as s:
        s.settimeout(0.5)
        busy = s.connect_ex(("127.0.0.1", config.PORT)) == 0
    if busy and not h:
        _say(f"端口      {config.PORT} 被其他程序占用，可设 MTTS_PORT=8400")
        ok = False

    _say("")
    _say("自检通过，可以直接用。" if ok else "自检发现问题，见上面 → 提示。")
    return 0 if ok else 1


def cmd_autostart(args) -> int:
    from . import service

    if args.action == "install":
        _say(service.autostart_install())
    elif args.action == "uninstall":
        _say(service.autostart_uninstall())
    else:
        _say(f"登录自启：{'已开启' if service.autostart_status() else '未开启'}")
    return 0


def cmd_open(args) -> int:
    from . import service

    service.open_url(args.port)
    _say(f"已在浏览器打开 {config.url()}")
    return 0


# ---------------------------------------------------------------- 入口
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="mtts", description="本地中英文 TTS 服务（Kokoro-82M）",
        formatter_class=argparse.RawDescriptionHelpFormatter, epilog=__doc__)
    p.add_argument("-V", "--version", action="version", version=f"mtts {__version__}")
    sub = p.add_subparsers(dest="cmd")

    def add(name: str, fn, help_: str, **kw):
        sp = sub.add_parser(name, help=help_, **kw)
        sp.set_defaults(func=fn)
        return sp

    sp = add("serve", cmd_serve, "前台运行服务（调试用）")
    sp.add_argument("--host", default=None)
    sp.add_argument("--port", type=int, default=None)
    sp.add_argument("--device", default=None, help="auto|cpu|mps|cuda")
    sp.add_argument("--log-level", default="info")

    sp = add("start", cmd_start, "后台启动服务并等待就绪")
    sp.add_argument("--host", default=None)
    sp.add_argument("--port", type=int, default=None)

    for name, fn, hlp in (("stop", cmd_stop, "停止服务"),
                          ("restart", cmd_restart, "重启服务"),
                          ("status", cmd_status, "查看运行状态")):
        sp = add(name, fn, hlp)
        sp.add_argument("--port", type=int, default=None)
        if name == "restart":
            sp.add_argument("--host", default=None)

    sp = add("say", cmd_say, "合成一段文字（默认直接播放）")
    sp.add_argument("text", nargs="?", help="要合成的文字；省略则从标准输入读取")
    sp.add_argument("-o", "--out", help="输出文件（按扩展名决定格式）")
    sp.add_argument("-v", "--voice", default=None, help="音色，如 zf_001 / af_heart")
    sp.add_argument("-s", "--speed", type=float, default=1.0, help="语速 0.5-2.0")
    sp.add_argument("-f", "--format", default=None, help="wav|mp3|opus|aac|flac")
    sp.add_argument("--no-start", action="store_true", help="服务未运行时不自动启动")

    sp = add("voices", cmd_voices, "列出音色")
    sp.add_argument("lang", nargs="?", choices=["zh", "en", "en-gb"], help="只看某一种语言")

    sp = add("models", cmd_models, "下载/校验模型")
    sp.add_argument("--mirror", nargs="?", const="auto", default=None,
                    help="走镜像下载：--mirror auto 用 hf-mirror.com，或指定 URL")

    add("doctor", cmd_doctor, "环境自检")

    sp = add("autostart", cmd_autostart, "开机/登录自启")
    sp.add_argument("action", nargs="?", default="status",
                    choices=["install", "uninstall", "status"])

    sp = add("open", cmd_open, "打开浏览器测试页")
    sp.add_argument("--port", type=int, default=None)

    return p


def main(argv: list[str] | None = None) -> int:
    _utf8_console()
    p = build_parser()
    args = p.parse_args(argv)
    if not getattr(args, "func", None):
        p.print_help()
        return 0
    try:
        return int(args.func(args) or 0)
    except KeyboardInterrupt:
        return 130
    except Exception as e:
        _say(f"错误：{e}")
        return 1
