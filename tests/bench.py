"""基准测试：CPU vs MPS 的实时率（RTF = 合成耗时 / 音频时长）。

用法: .venv/bin/python tests/bench.py [cpu|mps] [--repeat N]
"""
from __future__ import annotations

import sys
import time

import numpy as np
import torch

from kokoro import KModel, KPipeline

DEVICE = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith("-") else "cpu"

CASES = [
    ("zh", "z", "zf_xiaoxiao", "你好，我是你的语音助手，今天天气不错，适合出去走走。"),
    ("en", "a", "af_heart", "Hello! This is a local text to speech engine running on Apple Silicon."),
    ("zh-mixed", "z", "zf_xiaoxiao", "请把 README 文件更新一下，然后 push 到 GitHub。"),
]


def main() -> None:
    print(f"device={DEVICE} torch={torch.__version__}")
    t0 = time.time()
    model = KModel(repo_id="hexgrad/Kokoro-82M").to(DEVICE).eval()
    print(f"model load: {time.time() - t0:.2f}s")
    pipes = {}
    for _, lang, _, _ in CASES:
        if lang not in pipes:
            pipes[lang] = KPipeline(lang_code=lang, model=model, repo_id="hexgrad/Kokoro-82M")

    for name, lang, voice, text in CASES:
        pipe = pipes[lang]
        pipe(text, voice=voice)  # warmup（含音色加载/G2P 首次初始化）
        ts = []
        for _ in range(3):
            t = time.time()
            chunks = [a for _, _, a in pipe(text, voice=voice)]
            ts.append(time.time() - t)
        audio = torch.cat(chunks).numpy()
        dur = len(audio) / 24000
        best = min(ts)
        print(f"{name:9s} audio={dur:5.2f}s  synth={best:5.2f}s  RTF={best / dur:5.2f}x  "
              f"peak={np.abs(audio).max():.2f}")


if __name__ == "__main__":
    main()
