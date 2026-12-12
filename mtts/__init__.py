"""MTTS — 跨平台本地中英文语音合成服务（Kokoro-82M）。

模块结构：
  config   路径与配置（跨平台数据目录）
  engine   Kokoro 双模型封装（中英各一个权重）
  audio    音频编码（wav/mp3/opus/…）
  server   FastAPI HTTP 服务（OpenAI 兼容）
  service  后台进程管理 / 开机自启
  cli      命令行入口（serve/start/stop/say/voices/doctor…）
"""

__version__ = "2.0.0"
