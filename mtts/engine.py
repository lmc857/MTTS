"""TTS 引擎封装：Kokoro-82M 系列（双模型）。

- 英文：hexgrad/Kokoro-82M（v1.0，8 语种 54 音色，英文质量最佳）
- 中文：hexgrad/Kokoro-82M-v1.1-zh（v1.1，103 音色，中英混排原生支持）

对外提供：
  warmup()        预热（下载/加载模型 + 试合成）
  synthesize()    返回 (float32 numpy, 采样率)
  voices()        可用音色 id 列表
  voices_info()   带语言/性别/来源模型的音色元信息

语言代码沿用 Kokoro 约定：
  a=美式英语  b=英式英语  z=普通话(中文)  j=日语  e=西班牙语  f=法语
  h=印地语    i=意大利语  p=葡萄牙语
"""
from __future__ import annotations

import logging
import re
import threading
from typing import Dict, List, Optional, Tuple

import numpy as np

from . import config

log = logging.getLogger("mtts.engine")

SAMPLE_RATE = config.SAMPLE_RATE

CJK_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]")
KANA_RE = re.compile(r"[\u3040-\u30ff]")

LANG_NAMES = {
    "a": "en-US", "b": "en-GB", "z": "zh-CN", "j": "ja-JP", "e": "es-ES",
    "f": "fr-FR", "h": "hi-IN", "i": "it-IT", "p": "pt-BR",
}

# 音色前缀 -> 语言代码（Kokoro 音色命名规则：{lang}{gender}_{name}）
VOICE_PREFIX_LANG = {
    "zf": "z", "zm": "z",
    "af": "a", "am": "a",
    "bf": "b", "bm": "b",
    "ef": "e", "em": "e",
    "ff": "f", "fm": "f",
    "hf": "h", "hm": "h",
    "if": "i", "im": "i",
    "jf": "j", "jm": "j",
    "pf": "p", "pm": "p",
}

# OpenAI 音色别名 -> Kokoro 音色
OPENAI_ALIASES = {
    "alloy": "af_heart",
    "echo": "am_michael",
    "fable": "af_bella",
    "onyx": "am_onyx",
    "nova": "af_nova",
    "shimmer": "af_sky",
    "coral": "af_sarah",
    "sage": "af_kore",
    "ballad": "bf_emma",
    "verse": "bm_george",
}

MODEL_LABELS = {
    config.EN_REPO: "v1.0",
    config.ZH_REPO: "v1.1-zh",
}


class TTSError(Exception):
    """可预期的引擎错误（参数/文本问题）。"""


def detect_lang(text: str) -> str:
    if KANA_RE.search(text):
        return "j"
    if CJK_RE.search(text):
        return "z"
    return "a"


def voice_lang(voice: str) -> Optional[str]:
    return VOICE_PREFIX_LANG.get((voice or "").lower()[:2])


def resolve_voice(voice: Optional[str], lang: Optional[str], text: str) -> str:
    """把用户给的 voice 解析成 Kokoro 音色 id，并校验语言匹配。

    规则：
      1. 不传 voice：按语言（lang > 文本自动识别）取默认音色
      2. 传 OpenAI 通用音色名（alloy/echo/…）：自动换成对应语言的音色，
         中文文本会换成中文默认音色，方便直接套用 OpenAI 客户端
      3. 传 Kokoro 音色 id：语言必须与文本语言一致，
         中文文本配英文音色会明确报错（否则只会合成出空音频）
    """
    text_lang = detect_lang(text)
    lang = lang or (voice_lang(voice) if voice else None) or text_lang
    if lang not in LANG_NAMES:
        raise TTSError(f"不支持的语言代码 {lang}，可选：{', '.join(LANG_NAMES)}")
    if not voice:
        return config.DEFAULT_VOICE_ZH if lang == "z" else config.DEFAULT_VOICE_EN

    alias = OPENAI_ALIASES.get(voice.lower())
    if alias:
        # 通用音色名：跟随语言，避免中文文本被送进英文模型
        if lang == "z":
            return config.DEFAULT_VOICE_ZH
        if lang == "b":
            return "bf_emma"
        return alias

    v = voice.lower()
    vlang = voice_lang(v)
    if not vlang:
        raise TTSError(f"未知音色 {voice}；可用 GET /v1/voices 查看")
    if vlang != lang:
        raise TTSError(
            f"音色 {v} 属于 {LANG_NAMES[vlang]}，与请求语言 {LANG_NAMES[lang]} 不匹配")
    if text_lang == "z" and vlang != "z":
        # 英文模型读中文只会得到接近静音的音频，这里直接报错而不是静默返回
        raise TTSError(
            f"文本是中文，但音色 {v} 是 {LANG_NAMES[vlang]} 音色；"
            f"中文请用 zf_*/zm_* 系列（如 {config.DEFAULT_VOICE_ZH}），"
            f"或显式传 lang 指定语言")
    return v


class TTSEngine:
    """懒加载 + 线程安全的 Kokoro 封装（支持中英双模型）。"""

    def __init__(self) -> None:
        self._pipelines: Dict[Tuple[str, str], object] = {}
        self._models: Dict[str, object] = {}
        self._en_g2p = None
        self._lock = threading.Lock()
        self._synth_lock = threading.Lock()
        self.device = self._pick_device()
        self._voice_index: Optional[Dict[str, str]] = None

    # ---------- 设备 ----------
    @staticmethod
    def _pick_device() -> str:
        want = config.DEVICE.lower()
        if want in ("cpu", "mps", "cuda"):
            return want
        try:
            import torch

            if torch.cuda.is_available():
                return "cuda"
            if getattr(torch.backends, "mps", None) and torch.backends.mps.is_available():
                return "mps"
        except Exception:  # pragma: no cover
            pass
        return "cpu"

    # ---------- 模型 ----------
    @staticmethod
    def _local_snapshot(repo: str, patterns: List[str]) -> Optional[str]:
        from huggingface_hub import snapshot_download

        try:
            return snapshot_download(repo_id=repo, allow_patterns=patterns,
                                     cache_dir=str(config.HF_HUB_CACHE),
                                     local_files_only=True)
        except Exception:
            return None

    def ensure_models(self, ) -> None:
        """确保两个模型都已下载到本地缓存（已存在则秒过）。"""
        for repo, weight in ((config.EN_REPO, "kokoro-v1_0.pth"),
                             (config.ZH_REPO, "kokoro-v1_1-zh.pth")):
            patterns = ["config.json", weight, "voices/*.pt"]
            if self._local_snapshot(repo, patterns):
                continue
            from huggingface_hub import snapshot_download

            log.info("下载模型 %s（首次需要几分钟）", repo)
            snapshot_download(repo_id=repo, allow_patterns=patterns,
                              cache_dir=str(config.HF_HUB_CACHE))

    def _get_model(self, repo: str):
        model = self._models.get(repo)
        if model is not None:
            return model
        from kokoro import KModel

        log.info("加载 %s -> %s", repo, self.device)
        model = KModel(repo_id=repo).to(self.device).eval()
        self._models[repo] = model
        return model

    def _english_g2p(self):
        """英文 G2P，也用于中英混排中的英文单词。"""
        if self._en_g2p is None:
            from misaki import en

            self._en_g2p = en.G2P(trf=False, british=False, unk="")
        return self._en_g2p

    def _en_callable(self, text: str) -> str:
        try:
            return self._english_g2p()(text)[0]
        except Exception as e:  # 英文片段失败不该拖垮整句
            log.warning("英文片段转换失败 %r: %s", text, e)
            return ""

    def _pipeline(self, repo: str, lang_code: str):
        key = (repo, lang_code)
        pipe = self._pipelines.get(key)
        if pipe is not None:
            return pipe
        with self._lock:
            if key in self._pipelines:
                return self._pipelines[key]
            from kokoro import KPipeline

            model = self._get_model(repo)
            kwargs = dict(lang_code=lang_code, repo_id=repo, model=model)
            if repo == config.ZH_REPO and lang_code == "z":
                # v1.1-zh 前端支持中英混排，英文片段交给 misaki.en 转音素
                self._english_g2p()
                kwargs["en_callable"] = self._en_callable
            try:
                pipe = KPipeline(device=self.device, **kwargs)
            except TypeError:  # 兼容旧版本签名
                pipe = KPipeline(**kwargs)
            self._pipelines[key] = pipe
            log.info("pipeline 就绪 %s/%s", MODEL_LABELS.get(repo, repo), lang_code)
            return pipe

    def warmup(self, langs: Tuple[str, ...] = ("a", "z")) -> None:
        self.ensure_models()
        for lang in langs:
            try:
                text = ("你好，这是本地语音合成测试。" if lang == "z"
                        else "Hello, this is a warmup.")
                self.synthesize(text, lang=lang)
                log.info("预热完成 lang=%s", lang)
            except Exception as e:
                log.warning("预热 lang=%s 失败: %s", lang, e)

    # ---------- 音色 ----------
    def _build_voice_index(self) -> Dict[str, str]:
        index: Dict[str, str] = {}
        # 中文模型优先注册（zf_001 等新音色），英文模型再补齐
        for repo in (config.ZH_REPO, config.EN_REPO):
            snap = self._local_snapshot(repo, ["voices/*.pt"])
            if not snap:
                continue
            from pathlib import Path

            for p in sorted((Path(snap) / "voices").glob("*.pt")):
                index.setdefault(p.stem, repo)
        return index

    def voices(self) -> List[str]:
        if self._voice_index is None:
            self._voice_index = self._build_voice_index()
        return sorted(self._voice_index)

    def voices_info(self) -> List[dict]:
        if self._voice_index is None:
            self._voice_index = self._build_voice_index()
        out = []
        for v, repo in sorted(self._voice_index.items()):
            lang = voice_lang(v) or "a"
            out.append({
                "id": v,
                "name": v.split("_", 1)[-1],
                "language": LANG_NAMES.get(lang, lang),
                "lang_code": lang,
                "gender": "female" if v[1] == "f" else "male",
                "model": MODEL_LABELS.get(repo, repo),
            })
        return out

    # ---------- 合成 ----------
    def synthesize(
        self,
        text: str,
        voice: Optional[str] = None,
        lang: Optional[str] = None,
        speed: float = config.DEFAULT_SPEED,
        split_pattern: str = r"\n+",
    ) -> Tuple[np.ndarray, int]:
        text = (text or "").strip()
        if not text:
            raise TTSError("text 不能为空")
        if len(text) > 5000:
            raise TTSError("单次请求文本过长（上限 5000 字符），请分段调用")
        if not re.search(r"[0-9A-Za-z\u3400-\u4dbf\u4e00-\u9fff\u3040-\u30ff]", text):
            raise TTSError("文本中没有可朗读的文字（只有符号/空白）")
        speed = float(speed)
        if not 0.5 <= speed <= 2.0:
            raise TTSError("speed 需在 0.5 - 2.0 之间")

        voice = resolve_voice(voice, lang, text)
        if self._voice_index is None:
            self._voice_index = self._build_voice_index()
        repo = self._voice_index.get(voice)
        if repo is None:
            raise TTSError(f"音色 {voice} 不可用（模型文件缺失？）")
        lang_code = voice_lang(voice) or detect_lang(text)

        pipe = self._pipeline(repo, lang_code)
        chunks: List[np.ndarray] = []
        try:
            with self._synth_lock:
                for _gs, _ps, audio in pipe(text, voice=voice, speed=speed,
                                            split_pattern=split_pattern):
                    if audio is None:
                        continue
                    if hasattr(audio, "detach"):
                        audio = audio.detach().cpu().numpy()
                    arr = np.asarray(audio, dtype=np.float32).reshape(-1)
                    if arr.size:
                        chunks.append(arr)
        except TTSError:
            raise
        except Exception as e:
            raise TTSError(f"合成失败（{type(e).__name__}）：{e}") from e

        if not chunks:
            raise TTSError("合成结果为空：文本可能只含符号/空白")
        return np.concatenate(chunks), SAMPLE_RATE


engine = TTSEngine()
