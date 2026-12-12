"""跨平台进程管理：后台启动 / 停止 / 状态 / 开机自启。

不依赖任何第三方库；Windows 用 DETACHED_PROCESS，macOS/Linux 用 setsid。
"""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path
from typing import Optional

from . import config

PID_FILE = config.RUN_DIR / "mtts.pid"
LOG_FILE = config.LOG_DIR / "server.log"
IS_WIN = os.name == "nt"


# ---------------------------------------------------------------- 基础
def health(timeout: float = 2.0, port: Optional[int] = None) -> Optional[dict]:
    url = config.url(port=port) + "/health"
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return json.loads(r.read())
    except Exception:
        return None


def _pid() -> Optional[int]:
    try:
        pid = int(PID_FILE.read_text().strip())
    except Exception:
        return None
    return pid if _alive(pid) else None


def _alive(pid: int) -> bool:
    if PID_FILE.exists() and not PID_FILE.read_text().strip():
        return False
    if IS_WIN:
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                             capture_output=True, text=True,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return str(pid) in (out.stdout or "")
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def is_running(port: Optional[int] = None) -> bool:
    h = health(timeout=1.5, port=port)
    return bool(h)


# ---------------------------------------------------------------- 启停
def _spawn(host: str, port: int) -> subprocess.Popen:
    cmd = [sys.executable, "-m", "mtts", "serve", "--host", host, "--port", str(port)]
    LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
    log = open(LOG_FILE, "ab", buffering=0)
    kwargs = dict(stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                  cwd=str(Path.home()), close_fds=True)
    if IS_WIN:
        kwargs["creationflags"] = (subprocess.CREATE_NEW_PROCESS_GROUP
                                   | subprocess.DETACHED_PROCESS
                                   | getattr(subprocess, "CREATE_NO_WINDOW", 0))
    else:
        kwargs["start_new_session"] = True
    return subprocess.Popen(cmd, **kwargs)


def start(host: str = "", port: int = 0, wait: float = 180.0, quiet: bool = False) -> dict:
    """后台启动服务并等待就绪。已在运行则直接返回。"""
    host = host or config.HOST
    port = int(port or config.PORT)
    if is_running(port):
        return {"started": False, "already": True, "url": config.url(host, port),
                "pid": _pid()}
    proc = _spawn(host, port)
    PID_FILE.parent.mkdir(parents=True, exist_ok=True)
    PID_FILE.write_text(str(proc.pid))
    if not quiet:
        print(f"  启动中（PID {proc.pid}，首次加载模型约 20-60 秒）…", flush=True)
    deadline = time.time() + wait
    last = 0.0
    while time.time() < deadline:
        if proc.poll() is not None:
            tail = _tail_log(12)
            raise RuntimeError(f"服务启动失败，进程已退出。日志：\n{tail}")
        h = health(timeout=1.5, port=port)
        if h and h.get("ready"):
            return {"started": True, "url": config.url(host, port), "pid": proc.pid,
                    "health": h}
        if not quiet and time.time() - last > 5:
            print("  仍在加载模型…", flush=True)
            last = time.time()
        time.sleep(0.6)
    raise TimeoutError(f"等待服务就绪超时（{wait:.0f}s），请看日志 {LOG_FILE}")


def stop(timeout: float = 15.0) -> bool:
    pid = _pid()
    if pid is None:
        PID_FILE.unlink(missing_ok=True)
        return False
    try:
        if IS_WIN:
            subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            os.kill(pid, signal.SIGTERM)
            dl = time.time() + timeout
            while time.time() < dl:
                if not _alive(pid):
                    break
                time.sleep(0.2)
            else:
                os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    finally:
        PID_FILE.unlink(missing_ok=True)
    return True


def restart(host: str = "", port: int = 0) -> dict:
    stop()
    time.sleep(0.5)
    return start(host, port)


def status(port: Optional[int] = None) -> dict:
    pid = _pid()
    h = health(timeout=2.0, port=port)
    return {
        "running": bool(h),
        "pid": pid,
        "url": config.url(port=port),
        "health": h,
        "log": str(LOG_FILE),
        "home": str(config.HOME),
    }


def _tail_log(lines: int = 12) -> str:
    try:
        data = LOG_FILE.read_text(errors="replace").splitlines()
        return "\n".join(data[-lines:])
    except Exception:
        return "（暂无日志）"


def open_url(port: Optional[int] = None) -> None:
    try:
        webbrowser.open(config.url(port=port))
    except Exception:
        pass


# ---------------------------------------------------------------- 开机自启
def _python() -> str:
    return sys.executable


def autostart_install() -> str:
    """写入各平台的开机自启配置，返回说明文字。"""
    if sys.platform == "darwin":
        plist = Path.home() / "Library" / "LaunchAgents" / "com.mtts.service.plist"
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_text(_launchd_plist(), encoding="utf-8")
        uid = os.getuid()
        subprocess.run(["launchctl", "bootout", f"gui/{uid}/com.mtts.service"],
                       capture_output=True)
        subprocess.run(["launchctl", "bootstrap", f"gui/{uid}", str(plist)],
                       capture_output=True)
        return f"已写入 {plist}（登录后自动启动）"
    if IS_WIN:
        startup = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming")) \
            / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
        startup.mkdir(parents=True, exist_ok=True)
        vbs = startup / "MTTS.vbs"
        # WSH 对中文路径敏感，必须用 UTF-16LE + BOM 保存
        vbs.write_text(_windows_autostart_vbs(), encoding="utf-16")
        return f"已写入 {vbs}（登录后自动启动）"
    unit = Path.home() / ".config" / "systemd" / "user" / "mtts.service"
    unit.parent.mkdir(parents=True, exist_ok=True)
    unit.write_text(_systemd_unit(), encoding="utf-8")
    subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
    subprocess.run(["systemctl", "--user", "enable", "mtts.service"], capture_output=True)
    return f"已写入 {unit}（已 systemctl --user enable）"


def autostart_uninstall() -> str:
    if sys.platform == "darwin":
        plist = Path.home() / "Library" / "LaunchAgents" / "com.mtts.service.plist"
        subprocess.run(["launchctl", "bootout", f"gui/{os.getuid()}/com.mtts.service"],
                       capture_output=True)
        plist.unlink(missing_ok=True)
        return "已移除登录自启"
    if IS_WIN:
        startup = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" \
            / "Start Menu" / "Programs" / "Startup" / "MTTS.vbs"
        startup.unlink(missing_ok=True)
        return "已移除登录自启"
    subprocess.run(["systemctl", "--user", "disable", "mtts.service"], capture_output=True)
    (Path.home() / ".config" / "systemd" / "user" / "mtts.service").unlink(missing_ok=True)
    return "已移除登录自启"


def autostart_status() -> bool:
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "LaunchAgents" / "com.mtts.service.plist").exists()
    if IS_WIN:
        return (Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows"
                / "Start Menu" / "Programs" / "Startup" / "MTTS.vbs").exists()
    return (Path.home() / ".config" / "systemd" / "user" / "mtts.service").exists()


def _launchd_plist() -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.mtts.service</string>
  <key>ProgramArguments</key>
  <array>
    <string>{_python()}</string>
    <string>-m</string>
    <string>mtts</string>
    <string>serve</string>
  </array>
  <key>WorkingDirectory</key><string>{config.HOME}</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>
  <key>ThrottleInterval</key><integer>10</integer>
  <key>StandardOutPath</key><string>{LOG_FILE}</string>
  <key>StandardErrorPath</key><string>{LOG_FILE}</string>
</dict>
</plist>
"""


def _systemd_unit() -> str:
    return f"""[Unit]
Description=MTTS local text-to-speech service
After=network.target

[Service]
Type=simple
WorkingDirectory={config.HOME}
ExecStart={_python()} -m mtts serve
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
"""


def _windows_autostart_vbs() -> str:
    py = _python().replace('"', '""')
    home = str(config.HOME).replace('"', '""')
    return (
        '\' MTTS 登录自启（由 mtts autostart install 生成）\n'
        'Set sh = CreateObject("WScript.Shell")\n'
        f'sh.CurrentDirectory = "{home}"\n'
        f'sh.Run """{py}"" -m mtts serve", 0, False\n'
    )
