"""冒烟测试：对运行中的 MTTS 服务做端到端检查。

用法：.venv/bin/python tests/test_api.py [base_url]
"""
from __future__ import annotations

import json
import sys
import urllib.request

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8399"


def call(path: str, payload: dict | None = None) -> tuple[int, bytes, dict]:
    data = None if payload is None else json.dumps(payload).encode()
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=300) as r:
            return r.status, r.read(), dict(r.headers)
    except urllib.error.HTTPError as e:
        return e.code, e.read(), dict(e.headers or {})


def hdr(headers: dict, name: str):
    """HTTP 头大小写不敏感。"""
    for k, v in headers.items():
        if k.lower() == name.lower():
            return v
    return None


def check(name: str, cond: bool, detail: str = "") -> bool:
    print(f"{'PASS' if cond else 'FAIL'}  {name}" + (f"  [{detail}]" if detail else ""))
    return cond


def main() -> int:
    ok = True

    code, body, _ = call("/health")
    health = json.loads(body)
    ok &= check("health", code == 200 and health.get("ready"), f"{health.get('device')}, ready={health.get('ready')}")

    code, body, _ = call("/v1/voices")
    voices = json.loads(body)["data"]
    langs = {v["language"] for v in voices}
    ok &= check("voices", code == 200 and len(voices) > 10, f"{len(voices)} voices, {sorted(langs)}")

    for fmt in ("wav", "mp3", "opus"):
        code, body, headers = call("/v1/audio/speech", {
            "input": "你好，这是语音合成测试。", "voice": "zf_xiaoxiao",
            "response_format": fmt, "speed": 1.0})
        ok &= check(f"zh speech -> {fmt}", code == 200 and len(body) > 2000,
                    f"{len(body)} bytes, {hdr(headers, 'x-duration-seconds')}s")

    code, body, headers = call("/v1/audio/speech", {
        "input": "Hello, this is a test of the local text to speech service.",
        "voice": "af_heart", "response_format": "mp3"})
    ok &= check("en speech", code == 200 and len(body) > 2000,
                f"{len(body)} bytes, {hdr(headers, 'x-duration-seconds')}s")

    # 自动语言识别（不给 voice）
    code, body, headers = call("/v1/audio/speech",
                               {"input": "自动识别语言的测试。", "response_format": "wav"})
    voice_hdr = hdr(headers, "x-voice") or ""
    ok &= check("auto lang zh", code == 200 and voice_hdr.startswith("z"), voice_hdr)

    # 缓存命中
    code, body, headers = call("/v1/audio/speech",
                               {"input": "自动识别语言的测试。", "response_format": "wav"})
    ok &= check("cache hit", code == 200 and hdr(headers, "x-cached") == "1")

    # 错误处理
    code, body, _ = call("/v1/audio/speech", {"input": ""})
    ok &= check("empty input -> 400", code == 400)
    code, body, _ = call("/v1/audio/speech",
                         {"input": "hello", "voice": "af_heart", "lang": "z"})
    try:
        msg = json.loads(body)["error"]["message"][:40]
    except Exception:
        msg = body[:60].decode(errors="replace")
    ok &= check("voice/lang mismatch -> 400", code == 400, msg)

    # 中文文本 + 英文音色：必须明确报错，而不是返回静音
    code, body, _ = call("/v1/audio/speech",
                         {"input": "你好，今天天气不错。", "voice": "af_heart"})
    try:
        msg = json.loads(body)["error"]["message"]
    except Exception:
        msg = ""
    ok &= check("zh text + en voice -> 400", code == 400 and "中文" in msg, msg[:36])

    # OpenAI 通用音色名 + 中文：自动落到中文音色
    code, body, headers = call("/v1/audio/speech",
                               {"input": "通用音色名自动适配。", "voice": "alloy",
                                "response_format": "wav"})
    ok &= check("alloy + zh -> 中文音色", code == 200 and
                (hdr(headers, "x-voice") or "").startswith("z"),
                hdr(headers, "x-voice") or "")

    # 英文文本 + 中文音色：允许（中文模型能读英文）
    code, _, headers = call("/v1/audio/speech",
                            {"input": "English read by a Chinese voice.",
                             "voice": "zf_001"})
    ok &= check("en text + zh voice -> 200", code == 200, hdr(headers, "x-voice") or "")

    # 元信息端点
    code, body, _ = call("/info")
    info = json.loads(body)
    ok &= check("/info formats", code == 200 and "mp3" in info.get("formats", {}),
                str(info.get("device")))
    code, body, _ = call("/api/detect?text=%E4%BD%A0%E5%A5%BD")
    det = json.loads(body)
    ok &= check("/api/detect", code == 200 and det.get("lang") == "z",
                str(det.get("suggest_voice")))
    code, body, _ = call("/api/languages")
    ok &= check("/api/languages", code == 200 and len(json.loads(body)["languages"]) >= 2)

    # base64 JSON 接口
    code, body, _ = call("/tts", {"text": "JSON 接口测试", "voice": "zf_xiaoni", "base64": True})
    j = json.loads(body)
    ok &= check("/tts base64", code == 200 and len(j["audio_base64"]) > 1000)

    print("\n结果:", "全部通过" if ok else "存在失败项")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
