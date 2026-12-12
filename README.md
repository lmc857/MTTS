# MTTS — 本地中英文语音合成服务

**Windows / macOS / Linux 通用**的一键安装 TTS 服务：中英文合成、完全离线、OpenAI 兼容 HTTP 接口。

- 模型 **Kokoro-82M**（Apache-2.0，82M 参数，体积小、速度快）
  - 中文：`Kokoro-82M-v1.1-zh` → 103 个中文音色，原生支持**中英混排**
  - 英文：`Kokoro-82M` → 8 语种、54 个音色
- 推理：macOS 用 MPS、有 N 卡用 CUDA、其余走 CPU（都在 1 秒内出几秒语音）
- 安装好后：桌面有个「MTTS 启动」图标，命令行有 `mtts` 命令，程序里有 `http://127.0.0.1:8399`
- 接口对接文档：**[docs/API.md](docs/API.md)**（字段、错误码、多语言示例、长文本与并发建议、可直接拷走的客户端）

---

## 1. 一键安装

安装脚本会自动搞定：Python 3.12（用 uv 独立安装，不动系统环境）→ 依赖 → 模型 → 快捷方式。
**不需要预先装 Python**，也不需要用管理员权限。

### Windows 10/11

1. 把整个项目文件夹解压到任意位置（**不要单独拷 install.bat**）
2. 双击 **`install.bat`**
3. 等 5–15 分钟（看网速），装完会自动启动服务并打开浏览器

国内网络建议用镜像下载模型：

```powershell
.\scripts\install.ps1 -Mirror auto
```

| 参数 | 说明 |
|------|------|
| `-Mirror auto` | 模型走 hf-mirror.com 镜像（国内推荐） |
| `-Cuda` | 装 CUDA 版 torch（NVIDIA 显卡，下载约 2.5GB） |
| `-NoModels` | 先不下模型（之后 `mtts models`） |
| `-NoDeps` | 只更新程序代码，不动依赖（升级用） |
| `-AutoStart` | 设置登录自启 |
| `-InstallDir D:\MTTS` | 自定义安装目录（默认 `%LOCALAPPDATA%\MTTS`） |

装好后：桌面有「MTTS 语音服务」快捷方式；**新开一个终端**后可直接用 `mtts` 命令。
卸载：`.\scripts\uninstall.ps1`（加 `-Purge` 连模型一起删）。

### macOS

双击 **`install.command`**，或者：

```bash
./scripts/install.sh                       # 默认装到 ~/Library/Application Support/MTTS
./scripts/install.sh --mirror auto         # 国内网络走镜像
./scripts/install.sh --autostart           # 同时设置登录自启
```

装完会在 `~/Applications/` 生成「MTTS 启动」和「MTTS 停止」两个双击启动器。

### Linux

```bash
./scripts/install.sh
./scripts/install.sh --autostart          # systemd --user 自启
```

### Docker（服务器 / NAS）

```bash
docker build -t mtts .
docker run -d --name mtts -p 8399:8399 -v mtts-data:/data mtts
```

模型缓存在 `/data` 卷里，容器重启不用重新下载。

### 安装后目录

| 平台 | 位置 |
|------|------|
| Windows | `%LOCALAPPDATA%\MTTS` |
| macOS | `~/Library/Application Support/MTTS` |
| Linux | `~/.local/share/MTTS`（或 `$XDG_DATA_HOME/MTTS`） |

里面是 `venv/`（Python 环境）、`app/`（程序）、`hf/`（模型，约 700MB）、`logs/`、`bin/`。
用环境变量 `MTTS_HOME` 可以整体换位置。

---

## 2. 一键调用

```bash
mtts say "你好，欢迎使用本地语音合成服务。"          # 直接朗读出声
mtts say -o out.mp3 "存成文件，语速 1.2" -s 1.2
mtts say -v af_heart "Hello, this runs entirely on your machine."
echo "也支持管道输入" | mtts say -o out.wav
mtts voices                 # 列出所有音色
mtts voices zh              # 只看中文音色
mtts status                 # 看服务状态
```

没装 PATH 时（Windows 新终端才有），用绝对路径：

```powershell
& "$env:LOCALAPPDATA\MTTS\venv\Scripts\python.exe" -m mtts say "你好"
```

其他程序调用：服务地址 **http://127.0.0.1:8399**，接口是 **OpenAI 兼容**的：

```bash
curl -X POST http://127.0.0.1:8399/v1/audio/speech \
  -H 'Content-Type: application/json' \
  -d '{"input":"你好，我是本地语音服务。","voice":"zf_001","response_format":"mp3"}' \
  -o hello.mp3
```

```python
from openai import OpenAI
client = OpenAI(base_url="http://127.0.0.1:8399/v1", api_key="not-needed")
with client.audio.speech.with_streaming_response.create(
        model="kokoro", voice="af_heart", input="Hello!") as r:
    r.stream_to_file("a.mp3")
```

浏览器打开 **http://127.0.0.1:8399/** 是测试页（选音色、调语速、直接试听）。

---

## 3. 命令行参考

| 命令 | 说明 |
|------|------|
| `mtts start` / `stop` / `restart` / `status` | 后台启动 / 停止 / 重启 / 状态 |
| `mtts serve` | 前台运行（调试，日志直接打到终端） |
| `mtts say "文字" [-o 文件] [-v 音色] [-s 语速] [-f 格式]` | 合成一段语音，默认播放 |
| `mtts voices [zh\|en]` | 列出音色 |
| `mtts doctor` | 环境自检（模型、设备、编码器、端口） |
| `mtts models [--mirror auto]` | 下载/校验模型 |
| `mtts autostart install\|uninstall\|status` | 开机自启 |
| `mtts open` | 浏览器打开测试页 |

`mtts serve --host 0.0.0.0` 可以让局域网其他设备调用（注意 Windows 防火墙会弹提示）。

---

## 4. HTTP 接口

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/v1/audio/speech` | OpenAI 兼容语音合成，返回音频二进制 |
| POST | `/tts` | 简化接口，可返回 base64 JSON |
| GET | `/v1/voices` | 音色列表（含语言、性别、来源模型） |
| GET | `/v1/models` | OpenAI 兼容模型列表 |
| GET | `/health` | 健康检查（`ready:true` 表示模型已加载） |
| GET | `/info` | 版本、设备、可用编码格式 |
| GET | `/api/detect?text=…` | 判断文本语言并建议音色 |
| GET | `/docs` · `/openapi.json` | Swagger 在线调试 / OpenAPI 描述 |
| GET | `/` | 浏览器测试页 |

最核心的一个调用：

```bash
curl -X POST http://127.0.0.1:8399/v1/audio/speech \
  -H 'Content-Type: application/json' \
  -d '{"input":"你好，我是本地语音服务。","voice":"zf_001","response_format":"mp3"}' \
  -o hello.mp3
```

字段速查：`input`（必填，≤5000 字符）、`voice`（不传自动判断）、
`response_format`（默认 `mp3`，可选 `wav`/`opus`/`aac`/`flac`/`pcm`）、`speed`（0.5–2.0）。
响应头带 `x-voice`、`x-duration-seconds`、`x-cached`。

> 完整接口文档（字段、错误码、各语言示例、长文本分段、CORS、局域网、默认客户端代码）：
> **[docs/API.md](docs/API.md)**

---

## 5. 音色

157 个音色，前缀：`z`中文 / `a`美式英语 / `b`英式英语，后面 `f` 女声、`m` 男声。

| 用途 | 推荐 |
|------|------|
| 中文女声（默认） | `zf_001`，还有 `zf_002`…`zf_099` |
| 中文男声 | `zm_009`…`zm_100` |
| 英文女声（默认） | `af_heart`、`af_bella`、`af_nova` |
| 英文男声 | `am_michael`、`am_adam`、`am_onyx` |
| 英式英语 | `bf_emma`、`bm_george` |
| 中英混排 | 用中文音色（如 `zf_001`），英文词自动按英文发音 |

---

## 6. 配置

| 环境变量 | 默认 | 说明 |
|----------|------|------|
| `MTTS_PORT` | `8399` | 监听端口 |
| `MTTS_HOST` | `127.0.0.1` | 监听地址，`0.0.0.0` 允许局域网访问 |
| `MTTS_HOME` | 见上表 | 数据目录 |
| `MTTS_DEVICE` | `auto` | `auto`/`cpu`/`mps`/`cuda` |
| `MTTS_DEFAULT_VOICE_ZH` | `zf_001` | 中文默认音色 |
| `MTTS_DEFAULT_VOICE_EN` | `af_heart` | 英文默认音色 |
| `MTTS_CACHE` | `1` | 相同文本命中缓存（LRU 256MB） |
| `MTTS_CORS` | 空（关闭） | 浏览器跨域白名单，`*` 或逗号分隔的来源 |
| `MTTS_MAX_CONCURRENCY` | `2` | 同时处理的请求数上限 |
| `MTTS_HF_ENDPOINT` | 空 | 模型下载镜像，如 `https://hf-mirror.com` |
| `MTTS_HF_OFFLINE` | `auto` | 模型已在本机时离线解析，避免换音色时联网 |
| `MTTS_FFMPEG` | 自动探测 | 指定 ffmpeg 路径（opus/aac 需要） |

Windows 永久设置：`setx MTTS_PORT 8400`（新终端生效）。
临时设置（当前窗口）：`$env:MTTS_PORT=8400`。

---

## 7. 常见问题

**启动很慢？** 首次加载两个模型 + spaCy + jieba，约 20–60 秒，之后一直常驻。`mtts status` 看 `ready`。

**`mtts` 命令找不到？** Windows 装完要**新开终端**（PATH 已加）。旧终端里可用完整路径，或重开一个。

**Windows 提示"已保护你的电脑"？** 那是 SmartScreen 对 `.bat` 的常规提示，点「更多信息 → 仍要运行」即可。

**模型下载太慢/失败？** `mtts models --mirror auto`（走 hf-mirror）；或先 `setx MTTS_HF_ENDPOINT https://hf-mirror.com`。

**没有 ffmpeg 能出 mp3 吗？** 能。MP3 用 `lameenc` 纯 Python 编码；只有 opus/aac 才需要 ffmpeg（`winget install Gyan.FFmpeg`）。

**想用 NVIDIA 显卡？** 重装时加 `-Cuda`；装完 `mtts doctor` 看设备是否 `cuda`。

**中文里的英文读得怪？** 用中文音色（`zf_*`/`zm_*`）+ 混排支持；整句英文建议直接用英文音色。

**报错"文本是中文，但音色 af_heart 是 en-US 音色"？** 中文文本必须配中文音色（如 `zf_001`）。
如果程序里写死了 OpenAI 的 `voice: "alloy"`，不用改——传通用音色名时服务会按文本语言自动选中文音色。

**网页 / Electron 里 fetch 报 CORS？** 默认关闭跨域，启动时加 `MTTS_CORS="*"`（详见接口文档 4.4）。

**端口被占用？** `netstat -ano | findstr 8399`（Windows）或 `lsof -iTCP:8399`（mac/Linux），或设 `MTTS_PORT`。

**控制台中文乱码？** 脚本里已 `chcp 65001`；若手动运行 python 出现乱码，先执行 `chcp 65001`。

---

## 8. 性能参考

M1 Pro / 16GB（MPS）：

| 文本 | 音频时长 | 合成耗时 | RTF |
|------|----------|----------|-----|
| 中文 28 字 | 5.58s | 0.40s | 0.07 |
| 中英混排 | 5.25s | 0.45s | 0.09 |
| 英文一句 | 3.25s | 0.29s | 0.09 |

RTF = 耗时/音频时长，越小越快。普通 Windows 台式机 CPU 大约 0.2–0.4（仍有 2–5 倍实时）；有 N 卡会快很多。

自测：`python tests/bench.py cpu`（或 `mps`/`cuda`）。

---

## 9. 开发 / 便携模式

不想装到系统目录，也可以直接把本仓库当便携版跑：`bin/mtts` 会把数据目录固定为本仓库
（模型在 `hf/`），不会碰 `~/Library`、`%LOCALAPPDATA%` 等位置。

```bash
./bin/mtts doctor          # 自检（首次需先 uv pip install -e . --no-deps）
./bin/mtts start           # 用仓库里的 .venv 启动
./bin/mtts say "你好"      # 合成
```

从零准备开发环境：

```bash
uv python install 3.12
uv venv --python 3.12 .venv
uv pip install -e .
./bin/mtts models          # 下载模型到 ./hf
```

测试：

```bash
.venv/bin/python tests/test_unit.py      # 单元测试，不需要模型
.venv/bin/python tests/test_api.py       # 接口测试，需要服务在跑
.venv/bin/python tests/bench.py mps      # 性能基准
```

目录结构：

```
MTTS/
├── mtts/                  程序包
│   ├── config.py          跨平台路径与配置
│   ├── engine.py          Kokoro 双模型封装
│   ├── audio.py           音频编码（lameenc / ffmpeg / soundfile）
│   ├── server.py          FastAPI + OpenAI 兼容端点
│   ├── service.py         进程管理 / 开机自启
│   ├── cli.py             命令行入口
│   └── static/index.html  浏览器测试页
├── install.bat            Windows 一键安装（双击）
├── install.command        macOS 一键安装（双击）
├── scripts/install.ps1    Windows 安装脚本
├── scripts/install.sh     macOS / Linux 安装脚本
├── scripts/uninstall.*    卸载
├── docs/API.md            接口对接文档
├── Dockerfile
└── tests/
```

---

## 10. 许可

模型 Apache-2.0（Kokoro），本程序代码可自由使用。中文数据来自 LongMaoData（见模型卡）。
