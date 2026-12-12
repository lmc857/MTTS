# MTTS 接口对接文档

> 适用版本：MTTS **2.0.0** · 最后更新：2026-12-03
> 服务默认地址：`http://127.0.0.1:8399` · 在线调试：`http://127.0.0.1:8399/docs`

本文档面向**调用方**（你的程序），说明如何把 MTTS 接进自己的应用。
部署、安装、音色挑选的说明见 [README](../README.md)。

---

## 1. 基础信息

| 项目 | 值 |
|------|-----|
| 传输协议 | HTTP/1.1（支持 keep-alive；本机回环，无 TLS） |
| 默认地址 | `http://127.0.0.1:8399`（可用 `MTTS_PORT` / `MTTS_HOST` 改） |
| 鉴权 | **无**。`Authorization` 头随便填或不填；仅监听本机回环，不对外网开放 |
| 请求编码 | `application/json; charset=utf-8` |
| 响应编码 | JSON 为 UTF-8；合成接口返回音频二进制 |
| 音频规格 | **24 kHz / 单声道 / 16-bit**（mp3、opus 等转码后仍以 24 kHz 为源） |
| 单请求文本上限 | **5 000 字符**（超出返回 400） |
| 并发 | 默认最多 2 个请求同时进入处理（`MTTS_MAX_CONCURRENCY`），底层合成串行，其余请求排队 |
| 结果缓存 | 默认开启，相同（文本+音色+语速+格式）直接命中，LRU 上限 256 MB |
| 接口描述 | OpenAPI：`GET /openapi.json`；Swagger UI：`GET /docs` |

**调用前唯一要做的事**：确认服务已就绪。

```bash
curl -s http://127.0.0.1:8399/health
# {"status":"ok","ready":true,"device":"mps",...}
```

`ready: true` 才能正常合成；首次启动模型加载约 **20–60 秒**，这期间合成接口会挂起等待（最多 300 秒），超时返回 `503`。

---

## 2. 30 秒跑通

```bash
# 中文
curl -X POST http://127.0.0.1:8399/v1/audio/speech \
  -H "Content-Type: application/json" \
  -d '{"input":"你好，我是本地语音合成服务。","voice":"zf_001","response_format":"mp3"}' \
  -o hello.mp3

# 英文（不传 voice 也行，会自动判断语言）
curl -X POST http://127.0.0.1:8399/v1/audio/speech \
  -H "Content-Type: application/json" \
  -d '{"input":"Hello from the local TTS engine."}' \
  -o hello.mp3
```

最简请求体只需要 `input`，其余全部有默认值：

```json
{ "input": "你好，世界" }
```

---

## 3. 端点总览

| 方法 | 路径 | 用途 | 成功响应 |
|------|------|------|----------|
| POST | `/v1/audio/speech` | **OpenAI 兼容**语音合成（主接口） | 音频二进制 |
| POST | `/tts` | 简化合成接口，可选 base64 JSON | 音频二进制 / JSON |
| GET | `/v1/voices`（别名 `/api/voices`） | 音色列表 | JSON |
| GET | `/v1/models` | OpenAI 兼容模型列表 | JSON |
| GET | `/health` | 健康检查、就绪状态 | JSON |
| GET | `/info` | 版本、设备、可用编码格式 | JSON |
| GET | `/api/languages` | 支持的语言代码 | JSON |
| GET | `/api/detect?text=…` | 判断文本语言并建议音色 | JSON |
| GET | `/` | 浏览器测试页（人工验证用） | HTML |
| GET | `/docs` · `/openapi.json` | Swagger 在线调试 / OpenAPI 描述 | HTML / JSON |

---

## 4. 通用约定

### 4.1 响应头

合成接口（`/v1/audio/speech`、`/tts` 二进制模式）会带这些头，头名**大小写不敏感**（服务端实际输出小写）：

| 响应头 | 示例 | 说明 |
|--------|------|------|
| `Content-Type` | `audio/mpeg` | 与请求的格式一致 |
| `Content-Disposition` | `inline; filename="speech.mp3"` | 仅 `/v1/audio/speech` |
| `x-voice` | `zf_001` | **实际使用**的音色（自动选择时也能看到） |
| `x-duration-seconds` | `3.275` | 音频时长（秒） |
| `x-cached` | `0` / `1` | 是否命中缓存 |

### 4.2 鉴权

不需要。为了兼容 OpenAI SDK，`Authorization: Bearer anything` 会被忽略，不会校验。

> 安全前提：服务只监听 `127.0.0.1`，同机任何进程都能调用（包括恶意程序）。确实需要跨机访问时见 9.6 节。

### 4.3 版本

- 当前接口为 `v1`（`/v1/...`），另有不带版本的 `/tts`、`/health` 等辅助端点；
- 新字段只增不改，客户端应忽略未知字段；
- 版本号见 `GET /health` 的 `version`。

### 4.4 跨域（浏览器 / Electron / 本地 Web 应用）

默认**关闭**。直接用网页 `fetch` 会被 CORS 拦截。需要时在启动前设置：

```bash
# 允许任意来源（仅建议本机开发用）
MTTS_CORS="*" ./scripts/start.sh
# 只允许特定来源
MTTS_CORS="http://localhost:3000,http://127.0.0.1:5173" ./scripts/start.sh
```

开启后会返回 `Access-Control-Allow-Origin`，并暴露 `x-voice`、`x-cached`、`x-duration-seconds`、`content-disposition` 四个头。
桌面端（Electron 主进程、Python、Node、Java、C#）不经过浏览器同源策略，**不需要开 CORS**。

---

## 5. 端点详解

### 5.1 `POST /v1/audio/speech` —— 语音合成（主接口）

OpenAI `/v1/audio/speech` 的兼容实现：现有 OpenAI TTS 客户端改 `base_url` 即可用。

#### 请求体

| 字段 | 类型 | 必填 | 默认 | 说明 |
|------|------|------|------|------|
| `input` | string | ✅ | — | 待合成文本。首尾空白会被去掉；空串返回 400；上限 5000 字符 |
| `voice` | string | | 自动 | 音色 id（`zf_001`、`af_heart`…）或 OpenAI 通用名（`alloy`…）。不传时按文本语言取默认音色 |
| `response_format` | string | | `mp3` | `wav` / `mp3` / `opus` / `aac` / `flac` / `pcm`（另接受 `ogg`=opus，`m4a`=aac） |
| `speed` | number | | `1.0` | 语速，范围 **0.5–2.0**，越界返回 400 |
| `model` | string | | `kokoro` | OpenAI 兼容字段，**任意值都被忽略** |
| `lang` | string | | 自动 | 扩展字段，强制指定语言：`a` 美英 / `b` 英英 / `z` 中文 / `j` 日 / `e` 西 / `f` 法 / `h` 印地 / `i` 意 / `p` 葡。一般不用传 |
| `text` | string | | — | 扩展字段，`input` 的别名（`input` 为空时使用） |
| `format` | string | | — | 扩展字段，`response_format` 的别名（优先级更高） |

> - 只想改语速/音色时，最稳妥的写法是显式传 `voice`，不要依赖自动判断。
> - `voice` 不区分大小写（`ZF_001` 与 `zf_001` 等价）。
> - **不支持流式返回**：接口一次性返回完整音频（OpenAI 的 `stream_format` 会被忽略）。
>   需要“边生成边播放”，请按 9.2 节自行分段请求。

#### 成功响应

```
HTTP/1.1 200 OK
content-type: audio/mpeg
content-disposition: inline; filename="speech.mp3"
x-voice: zf_001
x-cached: 0
x-duration-seconds: 3.275
content-length: 53376

<二进制音频数据>
```

#### 音频格式支持矩阵

| 格式 | MIME | 依赖 | 说明 |
|------|------|------|------|
| `wav` | `audio/wav` | 内置 | PCM 16-bit 24 kHz，体积大、兼容性最好 |
| `mp3` | `audio/mpeg` | lameenc | **默认**，128 kbps，体积小，绝大多数程序能播 |
| `flac` | `audio/flac` | 内置 | 无损压缩 |
| `pcm` | `audio/pcm` | 内置 | 裸 s16le 单声道 24 kHz，适合喂给音频库 |
| `opus` / `ogg` | `audio/ogg` | ffmpeg | 低码率实时通话场景 |
| `aac` / `m4a` | `audio/mp4` | ffmpeg | 苹果生态常用 |

部署环境是否具备 mp3/opus/aac 能力，以 `GET /info` 的 `formats` 为准：

```json
{ "formats": { "wav": "soundfile", "mp3": "lameenc", "opus": "ffmpeg", "aac": "ffmpeg" } }
```

`null` 表示该格式不可用，调用会返回 400 并说明原因。
若不确定目标机器装了什么，**用 wav 最稳**（不依赖任何外部工具），mp3 次之（默认安装自带 lameenc）。

#### 语言与音色是怎么定的

1. 传了 `voice`（Kokoro 音色 id）：语言由音色前缀决定，例如 `zf_*` 中文、`af_*` 美英。
2. 传了 OpenAI 通用名（`alloy` / `echo` / `fable` / `onyx` / `nova` / `shimmer` / `coral` / `sage` / `ballad` / `verse`）：**跟随文本语言**——中文文本映射到中文默认音色，英文映射到对应英文音色。
3. 都没传：自动判断文本语言（含汉字/假名 → 中文/日文，否则英文），取该语言默认音色。

典型结果：

| 文本 | voice | 实际使用 | 结果 |
|------|-------|----------|------|
| `你好，今天天气不错。` | `zf_001` | `zf_001` | ✅ |
| `你好，今天天气不错。` | `alloy` | `zf_001` | ✅（自动换成中文音色） |
| `你好，今天天气不错。` | `af_heart` | — | ❌ 400：中文文本不能用英文音色 |
| `Hello there.` | `zf_001` | `zf_001` | ✅（中文模型也能读英文） |
| `请把 README 更新一下，再 push 到 GitHub。` | `zf_001` | `zf_001` | ✅ 中英混排，英文词按英文发音 |

> 中文文本配英文音色会**直接报错**而不是返回一段近乎静音的音频——这是为了避免“看起来成功、其实没声音”的坑。

#### 缓存

相同 `input + voice + speed + response_format` 的重复请求直接返回缓存字节，响应头 `x-cached: 1`，耗时通常 < 20 ms。调用方无需自己做去重；对固定话术（告警、提示音）尤其划算。
关闭方式：启动前 `MTTS_CACHE=0`。

---

### 5.2 `POST /tts` —— 简化接口

比 OpenAI 接口更直白，适合脚本/内部服务；最大区别是可以直接拿 **base64**，省去落文件。

#### 请求体

| 字段 | 类型 | 必填 | 默认 | 说明 |
|------|------|------|------|------|
| `text` | string | ✅ | — | 待合成文本（字段名是 `text`，不是 `input`，缺失会 422） |
| `voice` | string | | 自动 | 同 5.1 |
| `lang` | string | | 自动 | 同 5.1 |
| `speed` | number | | `1.0` | 0.5–2.0 |
| `format` | string | | `wav` | 同上表（**默认是 wav**） |
| `base64` | boolean | | `false` | `true` 时返回 JSON 而非二进制 |

#### 响应

`base64=false`（默认）：音频二进制，带 `x-voice` / `x-duration-seconds` / `x-cached` 头。

`base64=true`：

```json
{
  "cached": false,
  "voice": "zf_002",
  "format": "mp3",
  "duration": 2.575,
  "sample_rate": 24000,
  "audio_base64": "//PExAAAAANIAAAAA...",
  "mime": "audio/mpeg"
}
```

---

### 5.3 `GET /v1/voices` —— 音色列表

```json
{
  "object": "list",
  "data": [
    { "id": "zf_001", "name": "001", "language": "zh-CN", "lang_code": "z",
      "gender": "female", "model": "v1.1-zh" },
    { "id": "af_heart", "name": "heart", "language": "en-US", "lang_code": "a",
      "gender": "female", "model": "v1.0" }
  ],
  "languages": { "a": "en-US", "b": "en-GB", "z": "zh-CN", "j": "ja-JP" },
  "defaults": { "zh": "zf_001", "en": "af_heart" }
}
```

字段说明：`id` 是调用时传的值；`language` 是 BCP-47 风格的语言标签；`gender` 是 `female`/`male`；`model` 标明来自哪个权重（中文 `v1.1-zh`，英文 `v1.0`）。

**建议**：客户端启动时拉一次列表缓存，不要每次合成前都请求。

---

### 5.4 `GET /v1/models` —— 模型列表（OpenAI 兼容）

```json
{ "object": "list", "data": [
  { "id": "kokoro", "object": "model", "created": 1764... , "owned_by": "local" },
  { "id": "kokoro-v1.0", "object": "model", ... },
  { "id": "kokoro-v1.1-zh", "object": "model", ... }
] }
```

`model` 字段在本服务不参与路由，仅用于兼容 OpenAI 客户端。

---

### 5.5 `GET /health` —— 健康检查

```json
{
  "status": "ok",
  "version": "2.0.0",
  "home": "/Users/me/Library/Application Support/MTTS",
  "models": { "en": "hexgrad/Kokoro-82M", "zh": "hexgrad/Kokoro-82M-v1.1-zh" },
  "device": "mps",
  "sample_rate": 24000,
  "ready": true,
  "load_error": null,
  "uptime_seconds": 4336.7,
  "cache": { "entries": 6, "bytes": 554961 }
}
```

| 字段 | 说明 |
|------|------|
| `status` | `ok` / `loading` / `error` |
| `ready` | **唯一可靠的就绪判断** |
| `device` | `mps` / `cuda` / `cpu` |
| `load_error` | 模型加载失败时的原因，正常为 `null` |
| `cache` | 缓存条目数与占用字节数 |

轮询建议：启动脚本每 500 ms–1 s 查一次，超时 90 s。

---

### 5.6 `GET /info` —— 运行环境与能力

```json
{
  "version": "2.0.0",
  "home": "/Users/me/Library/Application Support/MTTS",
  "platform": "darwin",
  "device": "mps",
  "sample_rate": 24000,
  "formats": { "wav": "soundfile", "mp3": "lameenc", "opus": "ffmpeg",
               "aac": "ffmpeg", "flac": "soundfile", "pcm": "builtin",
               "ffmpeg": "/opt/homebrew/bin/ffmpeg" },
  "languages": { "a": "en-US", "z": "zh-CN", ... },
  "defaults": { "zh": "zf_001", "en": "af_heart" }
}
```

**建议**：客户端首次启动时读一次 `formats`，决定请求哪种音频格式（例如目标机器没装 ffmpeg 就避开 opus/aac）。

---

### 5.7 `GET /api/languages` 与 `GET /api/detect`

```bash
curl -s "http://127.0.0.1:8399/api/detect?text=%E4%BD%A0%E5%A5%BD"
```

```json
{ "text": "你好", "lang": "z", "language": "zh-CN", "suggest_voice": "zf_001" }
```

`/api/languages` 返回语言代码表、默认音色和采样率。`/api/detect` 用于不确定文本语言时先问一次（也可以传 URL 编码后的长文本）。

### 5.8 测试页与 Swagger

- `GET /`：浏览器测试页，可选音色、试听、看耗时——**联调时先在这里确认声音正常**；
- `GET /docs`：Swagger UI，可直接填参数点 “Try it out”，`/openapi.json` 可用于生成客户端 SDK。

---

## 6. 音色

### 6.1 命名规则

`{语言}{性别}_{名字}`：`z`=中文、`a`=美式英语、`b`=英式英语、`j`=日语、`e`=西语、`f`=法语、`h`=印地语、`i`=意语、`p`=葡语；`f`=女声、`m`=男声。

### 6.2 常用音色

| 场景 | 推荐 | 备注 |
|------|------|------|
| 中文女声（默认） | `zf_001` | 中文模型 v1.1-zh 的主推音色 |
| 中文男声 | `zm_009` / `zm_010` / `zm_020` | 低沉稳重 |
| 中文（旧版权重） | `zf_xiaoxiao` / `zf_xiaoni` | 8 个旧音色，风格不同 |
| 英文女声（默认） | `af_heart` | 清晰中性，最适合播报 |
| 英文女声（更柔和） | `af_bella` / `af_nova` / `af_sarah` | |
| 英文男声 | `am_michael` / `am_onyx` / `am_adam` | `onyx` 更低沉 |
| 英式英语 | `bf_emma` / `bm_george` | 用 `af_*` 读英式文本会有美式口音 |

共 **157** 个音色，完整列表见 `GET /v1/voices` 或命令行 `mtts voices`。

### 6.3 OpenAI 通用音色名映射

传这些名字时按文本语言自动映射（中文文本 → 中文默认音色）：

| OpenAI 名 | 英文实际音色 | 中文实际音色 |
|-----------|--------------|--------------|
| `alloy` | `af_heart` | `zf_001` |
| `echo` | `am_michael` | `zf_001` |
| `fable` | `af_bella` | `zf_001` |
| `onyx` | `am_onyx` | `zf_001` |
| `nova` | `af_nova` | `zf_001` |
| `shimmer` | `af_sky` | `zf_001` |
| `coral` | `af_sarah` | `zf_001` |
| `sage` | `af_kore` | `zf_001` |
| `ballad` | `bf_emma`（英式） | `zf_001` |
| `verse` | `bm_george`（英式） | `zf_001` |

> 中文下所有通用名都落到默认音色；想区分男女声/不同风格，请直接用 `zf_*` / `zm_*`。

### 6.4 中英混排

- 中文文本里夹英文单词、缩写、品牌名：用**中文音色**（`zf_*` / `zm_*`），英文部分会按英文发音；
- 纯英文长句：用英文音色，发音更自然；
- 一篇文章中英交替：按句子切分，分别用对应音色合成后再拼接（见 9.2）。

### 6.5 获取音色列表

```python
import requests
voices = requests.get("http://127.0.0.1:8399/v1/voices", timeout=10).json()["data"]
zh_female = [v["id"] for v in voices if v["language"] == "zh-CN" and v["gender"] == "female"]
```

---

## 7. 错误处理

### 7.1 两种错误结构

**业务错误**（4xx/5xx，本服务主动返回）：

```json
{ "error": { "message": "音色 af_heart 属于 en-US，与请求语言 zh-CN 不匹配",
             "type": "invalid_request_error", "param": null, "code": null } }
```

**框架错误**（请求体结构不合法，由 FastAPI 返回，HTTP 422）：

```json
{ "detail": [ { "type": "float_parsing", "loc": ["body", "speed"],
                "msg": "Input should be a valid number..." } ] }
```

客户端解析时两者都要兜底：优先读 `error.message`，否则读 `detail`，再否则用 HTTP 状态码。

### 7.2 状态码

| 状态码 | 含义 | 客户端处理 |
|--------|------|------------|
| 200 | 成功 | — |
| 400 | 参数/文本问题（空文本、超长、未知音色、格式不支持、语言不匹配、语速越界） | **不要重试**，修正请求 |
| 404 | 路径不存在 | 检查 URL |
| 405 | 方法不对（如 GET 了合成接口） | 检查方法 |
| 422 | 请求体 JSON 结构/类型错误 | 不要重试，修正字段 |
| 503 | 模型加载中或加载失败 | 等 2–5 s 重试（最多 300 s 内可一直等） |

### 7.3 常见错误消息与处理

| message | 原因 | 处理 |
|---------|------|------|
| `input 不能为空` | `input`/`text` 全空 | 检查文本 |
| `文本中没有可朗读的文字（只有符号/空白）` | 只有标点/emoji | 过滤后再请求 |
| `单次请求文本过长（上限 5000 字符），请分段调用` | 超长 | 按段落/句子切分 |
| `未知音色 xx；可用 GET /v1/voices 查看` | 音色 id 拼错 | 用列表里的 id |
| `音色 af_heart 属于 en-US，与请求语言 zh-CN 不匹配` | 同时传了冲突的 `voice` 和 `lang` | 二选一 |
| `文本是中文，但音色 af_heart 是 en-US 音色…` | 中文文本配英文音色 | 改用 `zf_*`/`zm_*`，或传 `voice: alloy` 让服务自动选 |
| `不支持的音频格式: ogg2（可选 wav, flac, mp3, …）` | 格式拼错 | 用支持的格式 |
| `speed 需在 0.5 - 2.0 之间` | 语速越界 | 夹到区间内 |
| `输出 opus 需要 ffmpeg，但系统里没找到…` | 缺 ffmpeg | 换 mp3/wav，或安装 ffmpeg |
| `模型仍在加载，请稍后重试` | 启动未完成 | 轮询 `/health` 后重试 |

### 7.4 重试策略建议

- `400` / `422`：**不重试**（同样的请求必然再失败）；
- `503`：指数退避重试（1 s、2 s、4 s…，总时长 ≤ 300 s）；
- 网络错误 / 超时：重试 1–2 次，注意超时设置（见 9.1）。

---

## 8. 客户端示例

### 8.1 Python（requests，含超时与重试）

```python
import time
import requests

BASE = "http://127.0.0.1:8399"

def tts(text: str, voice: str | None = None, out: str = "out.mp3", **kw) -> bytes:
    payload = {"input": text, "response_format": "mp3", **kw}
    if voice:
        payload["voice"] = voice
    for attempt in range(3):
        try:
            r = requests.post(f"{BASE}/v1/audio/speech", json=payload, timeout=180)
        except requests.RequestException:
            if attempt == 2:
                raise
            time.sleep(1 + attempt)
            continue
        if r.status_code == 503:          # 模型还在加载
            time.sleep(2)
            continue
        if r.status_code >= 400:
            msg = r.json().get("error", {}).get("message") or r.text[:200]
            raise RuntimeError(f"合成失败 {r.status_code}: {msg}")
        data = r.content
        open(out, "wb").write(data)
        return data
    raise RuntimeError("重试后仍失败")

tts("你好，这是接口对接示例。", "zf_001", "hello.mp3")
```

### 8.2 Python（OpenAI SDK）

```python
from openai import OpenAI

client = OpenAI(base_url="http://127.0.0.1:8399/v1", api_key="not-needed", timeout=180)
with client.audio.speech.with_streaming_response.create(
        model="kokoro", voice="alloy", input="Hello, this is a local engine.") as resp:
    resp.stream_to_file("hello.mp3")
```

注意：本服务**不支持** OpenAI 的 `stream_format` 分块流式；响应是一次性返回的完整音频（SDK 仍可正常保存）。

### 8.3 Node.js（fetch）

```js
import fs from "node:fs/promises";

const BASE = "http://127.0.0.1:8399";

async function tts(text, voice = "zf_001", format = "mp3") {
  const res = await fetch(`${BASE}/v1/audio/speech`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ input: text, voice, response_format: format }),
    signal: AbortSignal.timeout(180_000),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(`TTS ${res.status}: ${err.error?.message ?? res.statusText}`);
  }
  return Buffer.from(await res.arrayBuffer());
}

await fs.writeFile("hello.mp3", await tts("你好，世界"));
```

### 8.4 Java（OkHttp）

```java
import okhttp3.*;
import java.nio.file.*;

OkHttpClient client = new OkHttpClient.Builder()
        .readTimeout(180, java.util.concurrent.TimeUnit.SECONDS)
        .build();

String body = "{\"input\":\"你好，世界\",\"voice\":\"zf_001\",\"response_format\":\"mp3\"}";
Request req = new Request.Builder()
        .url("http://127.0.0.1:8399/v1/audio/speech")
        .post(RequestBody.create(body, MediaType.parse("application/json")))
        .build();

try (Response resp = client.newCall(req).execute()) {
    if (!resp.isSuccessful()) throw new RuntimeException("TTS " + resp.code());
    Files.write(Path.of("hello.mp3"), resp.body().bytes());
}
```

### 8.5 C#（HttpClient）

```csharp
using var http = new HttpClient { Timeout = TimeSpan.FromSeconds(180) };
var payload = new StringContent(
    """{"input":"你好，世界","voice":"zf_001","response_format":"mp3"}""",
    System.Text.Encoding.UTF8, "application/json");

using var resp = await http.PostAsync("http://127.0.0.1:8399/v1/audio/speech", payload);
resp.EnsureSuccessStatusCode();
await using var fs = File.Create("hello.mp3");
await resp.Content.CopyToAsync(fs);
```

### 8.6 Go

```go
body := strings.NewReader(`{"input":"你好，世界","voice":"zf_001","response_format":"mp3"}`)
ctx, cancel := context.WithTimeout(context.Background(), 180*time.Second)
defer cancel()

req, _ := http.NewRequestWithContext(ctx, "POST",
    "http://127.0.0.1:8399/v1/audio/speech", body)
req.Header.Set("Content-Type", "application/json")

resp, err := http.DefaultClient.Do(req)
if err != nil { log.Fatal(err) }
defer resp.Body.Close()
if resp.StatusCode != 200 { log.Fatalf("TTS %d", resp.StatusCode) }

f, _ := os.Create("hello.mp3")
io.Copy(f, resp.Body)
```

### 8.7 常用 curl 片段

```bash
BASE=http://127.0.0.1:8399

# 换语速
curl -s -X POST $BASE/v1/audio/speech -H 'Content-Type: application/json' \
  -d '{"input":"慢一点说","voice":"zf_001","speed":0.85}' -o slow.mp3

# 只要 base64（塞进 JSON 消息队列）
curl -s -X POST $BASE/tts -H 'Content-Type: application/json' \
  -d '{"text":"你好","format":"mp3","base64":true}'

# 看列表 / 能力 / 状态
curl -s $BASE/v1/voices | jq -r '.data[] | select(.language=="zh-CN") | .id'
curl -s $BASE/info | jq .formats
curl -s $BASE/health | jq '{ready,device,cache}'
```

---

## 9. 集成建议

### 9.1 超时

合成耗时约为音频时长的 1/12（M1/MPS）到 1/3（普通 Windows CPU）。建议：

| 文本长度 | 建议客户端超时 |
|----------|----------------|
| ≤ 200 字 | 60 s |
| ≤ 5 000 字（上限） | 300 s |

不要把超时设成 5–10 秒：长文本会被误判为失败。

### 9.2 长文本分段

单次上限 5 000 字符，但**不建议一次发满**：

- 用户要“边生成边播放”时，按句号/问号/换行切成 < 100 字的片段，逐段请求、逐段播放，首字延迟从十几秒降到 1 秒内；
- 批量生成长文时，按段落切分后串行请求，可复用缓存、便于断点续传；
- 拼接音频时注意：每段都是独立的 24 kHz PCM，直接字节拼接 WAV 需要重写头部（用 `ffmpeg -f concat` 更简单）。

```python
import re
def split_text(text: str, limit: int = 80) -> list[str]:
    parts = re.split(r"(?<=[。！？!?；;\n])", text)
    out, buf = [], ""
    for p in parts:
        if len(buf) + len(p) > limit and buf:
            out.append(buf); buf = p
        else:
            buf += p
    if buf.strip(): out.append(buf)
    return [p for p in out if p.strip()]
```

### 9.3 并发与排队

- 服务端默认最多 2 个请求同时在处理，内部合成串行；第 3 个请求会**排队**而不是被拒绝；
- 长文本（如 5 000 字，约 1 分钟合成）会占用队列，导致短请求变慢——交互场景务必分段；
- 批量离线生成建议客户端并发 **2–4**，不要开 20 个线程，否则只是排队 + 超时。

### 9.4 缓存利用

固定话术（“余额不足”“请稍候”）会命中缓存，第二次几乎零耗时。命中与否看 `x-cached`。
缓存键包含文本、音色、语速、格式——**改语速或格式就不命中**，所以对同一句话固定参数更划算。

### 9.5 音频播放与保存

- 保存文件时按 `Content-Type` 或请求格式决定扩展名：`audio/mpeg`→`.mp3`、`audio/wav`→`.wav`、`audio/ogg`→`.opus`；
- Windows 播放：`.wav` 可用 `winsound`（阻塞播放），`.mp3` 用系统默认播放器或集成 NAudio/BASS；
- macOS/Linux 播放：`afplay` / `ffplay` / `paplay`；
- 若要喂给其他音频库（Whisper、播放器引擎），用 `pcm` 格式可省一次解码，注意是 24 kHz 单声道 s16le。

### 9.6 局域网 / 跨机访问

```bash
MTTS_HOST=0.0.0.0 MTTS_PORT=8399 ./scripts/start.sh
```

- Windows 首次会弹防火墙提示，需允许“专用网络”；
- **服务没有鉴权**，只建议放在可信内网；公网暴露必须自己加反向代理和鉴权（如 Nginx + Basic Auth + IP 白名单）；
- 跨机调用时把 `127.0.0.1` 换成运行服务的机器 IP。

### 9.7 浏览器 / Electron 跨域

见 4.4 节。Electron 渲染进程直接 fetch 会受同源策略限制：要么开 `MTTS_CORS`，要么走主进程（Node）请求再 IPC 给前端。

---

## 10. 典型场景

### 10.1 告警 / 通知播报

```python
CACHE = {}  # 固定话术本地缓存，减少请求
def announce(text: str):
    path = CACHE.get(text)
    if not path:
        path = f"/tmp/tts_{hash(text)}.mp3"
        tts(text, "zf_001", path)
        CACHE[text] = path
    play(path)   # afplay / winsound / ffplay
```

要点：短文本 + 固定音色 + mp3；服务端缓存 + 客户端缓存双保险。

### 10.2 LLM 语音回复

1. 模型边输出文本，按标点切句；
2. 每句立即请求 TTS（`speed` 固定为 1.0，音色固定）；
3. 用播放队列按顺序播放，或先合成前 1–2 句再播放，掩盖后续合成延迟。

注意：并发只开 1–2 个合成请求，避免打乱顺序和排队。

### 10.3 批量生成（文稿转语音）

```python
from concurrent.futures import ThreadPoolExecutor
segments = split_text(long_text, 500)
with ThreadPoolExecutor(max_workers=2) as ex:
    files = list(ex.map(lambda s: tts(s, "zf_001", ...), segments))
```

按 5 000 字上限切段，段间保留标点；生成完用 ffmpeg 拼接。

### 10.4 与 ASR 组成对话回路

`麦克风 → ASR → LLM → MTTS → 扬声器`。此时建议：
- `response_format="wav"` 或 `pcm`（省转码、延迟更低）；
- 每句都要快，务必分段；
- 说话方切换时清空播放队列。

---

## 11. 性能参考

| 指标 | M1 Pro（MPS） | 普通 Windows CPU（参考） |
|------|---------------|--------------------------|
| RTF（合成耗时/音频时长） | ≈ 0.08（12× 实时） | ≈ 0.2–0.4（2.5–5× 实时） |
| 10 字中文首次请求 | 0.5–1.0 s（含音色加载） | 1–2 s |
| 10 字中文再次请求（缓存） | < 20 ms | < 20 ms |
| 100 字中文 | ≈ 0.8 s | 2–4 s |
| 服务启动到就绪 | 20–30 s | 30–60 s |
| 常驻内存 | ≈ 1.0–1.5 GB | ≈ 1.0–1.5 GB |

硬件不同差异较大，以实际 `x-duration-seconds` 和耗时比值为准（可用 `mtts doctor`、`tests/bench.py` 复测）。

---

## 12. 变更记录

| 版本 | 变更 |
|------|------|
| 2.0.0 | 跨平台（Windows/macOS/Linux）；新增 `/info`、`/api/detect`；`/api/languages` 修复；可选 CORS（`MTTS_CORS`）；OpenAI 音色名按语言自动映射；中文文本配英文音色改为明确报错 |
| 1.x | 初版：`/v1/audio/speech`、`/tts`、`/v1/voices`、`/health`，中英双模型 |

---

## 13. 对接自检清单

- [ ] 能访问 `/health` 且 `ready=true`
- [ ] 首次调用前读过 `/v1/voices`，确认音色 id 正确
- [ ] 中文文本使用中文音色（或干脆不传 `voice`）
- [ ] 超时设置 ≥ 60 s（长文本 ≥ 300 s）
- [ ] 对 4xx 不重试、对 503 退避重试
- [ ] 按 `Content-Type` 保存正确扩展名
- [ ] 长文本已按句子分段（如需低延迟）
- [ ] 服务重启后客户端能自动恢复（轮询 `/health`，不要长期缓存“服务不可用”状态）
- [ ] 若从浏览器调用，确认已开 `MTTS_CORS`
- [ ] 若跨机调用，确认已设 `MTTS_HOST=0.0.0.0` 且网络/防火墙放行

---

## 附：完整 Python 客户端（可直接拷走）

```python
"""mtts_client.py —— 带健康检查、分句、重试的 MTTS 客户端（仅依赖 requests）"""
from __future__ import annotations

import re
import time
from typing import Iterable, Optional

import requests


class MTTSError(RuntimeError):
    pass


class MTTSClient:
    def __init__(self, base_url: str = "http://127.0.0.1:8399", timeout: float = 180.0):
        self.base = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self._voices: Optional[list[dict]] = None

    # ---------- 就绪 / 元信息 ----------
    def wait_ready(self, timeout: float = 120.0) -> dict:
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                h = self.session.get(f"{self.base}/health", timeout=3).json()
                if h.get("ready"):
                    return h
            except requests.RequestException:
                pass
            time.sleep(0.5)
        raise MTTSError("MTTS 服务未就绪（检查是否启动、端口是否正确）")

    def voices(self, refresh: bool = False) -> list[dict]:
        if self._voices is None or refresh:
            self._voices = self.session.get(f"{self.base}/v1/voices", timeout=10).json()["data"]
        return self._voices

    def pick_voice(self, text: str, gender: Optional[str] = None) -> str:
        lang = "zh-CN" if re.search(r"[\u4e00-\u9fff]", text) else "en-US"
        for v in self.voices():
            if v["language"] == lang and (gender is None or v["gender"] == gender):
                return v["id"]
        return self.voices()[0]["id"]

    # ---------- 合成 ----------
    def synth(self, text: str, voice: Optional[str] = None, fmt: str = "mp3",
              speed: float = 1.0, retries: int = 3) -> bytes:
        text = text.strip()
        if not text:
            raise MTTSError("文本为空")
        payload = {
            "input": text,
            "response_format": fmt,
            "speed": speed,
        }
        if voice:
            payload["voice"] = voice
        for attempt in range(retries):
            try:
                r = self.session.post(f"{self.base}/v1/audio/speech",
                                      json=payload, timeout=self.timeout)
            except requests.RequestException as e:
                if attempt == retries - 1:
                    raise MTTSError(f"网络错误：{e}") from e
                time.sleep(1 + attempt)
                continue
            if r.status_code == 503:
                time.sleep(2 * (attempt + 1))
                continue
            if r.status_code >= 400:
                try:
                    msg = r.json()["error"]["message"]
                except Exception:
                    msg = r.text[:200]
                raise MTTSError(f"合成失败 {r.status_code}: {msg}")
            return r.content
        raise MTTSError("重试多次后仍失败（服务可能一直在加载）")

    def say_to_file(self, text: str, path: str, **kw) -> str:
        with open(path, "wb") as f:
            f.write(self.synth(text, **kw))
        return path

    # ---------- 长文本 ----------
    @staticmethod
    def split(text: str, limit: int = 100) -> Iterable[str]:
        for seg in re.split(r"(?<=[。！？!?；;\n])", text):
            seg = seg.strip()
            if seg:
                yield seg[:limit]

    def synth_long(self, text: str, voice: Optional[str] = None, **kw):
        """逐段合成，返回字节片段列表（调用方可边收边播）。"""
        for seg in self.split(text):
            yield self.synth(seg, voice=voice or self.pick_voice(seg), **kw)
```

用法：

```python
c = MTTSClient()
c.wait_ready()
c.say_to_file("你好，这是完整客户端示例。", "demo.mp3")
```

---

*文档问题或接口需求：先看 [README](../README.md) 的 FAQ，再运行 `mtts doctor` 自检。*
