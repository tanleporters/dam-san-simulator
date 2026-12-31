"""Japanese speech recognition with Whisper on OpenVINO."""

import re
from pathlib import Path

import numpy as np

# Whisper's well-known outputs for silence or music in Japanese.
HALLUCINATIONS = {"ご視聴ありがとうございました", "ご視聴ありがとうございます", "チャンネル登録お願いします"}
# On noise Whisper can loop on one syllable or phrase until its token limit. Digits are left alone.
LOOP = re.compile(r"(\D{1,10}?)\1{7,}")
MAX_TOKENS = 128  # far above what a few seconds of speech need; bounds the time a loop can take


def clean(text: str) -> str:
    """Recognized text without loops and stock phrases; "" if nothing real is left."""
    text, loops = LOOP.subn("", text.strip())
    if loops and len(text) < 8:
        return ""
    return "" if text.rstrip("。.!！") in HALLUCINATIONS else text


def glossary_terms(profile: str) -> list:
    """Japanese side of the `- 日本語 = translation` lines, used to bias recognition."""
    return re.findall(r"^\s*-\s*([^=\n]*[\u3040-\u30ff\u4e00-\u9fff][^=\n]*?)\s*=", profile, re.M)


def load_recognizer(root: Path, settings: dict, terms: list):
    """The engine chosen in config.toml: streaming tinyasr, or Whisper on finished segments."""
    if settings.get("engine", "tinyasr") == "whisper":
        return Whisper(root / settings["model_dir"], settings["device"], terms)
    from .stream import StreamingRecognizer

    return StreamingRecognizer(terms)


class Whisper:
    def __init__(self, model_dir: Path, device: str, terms: list):
        import openvino
        import openvino_genai

        if not model_dir.is_dir():
            raise RuntimeError(f"Chưa có model: {model_dir}. Xem README, mục Cài đặt.")
        if not any(name.startswith(device) for name in openvino.Core().available_devices):
            device = "CPU"  # no Intel GPU/NPU on this machine
        self.device = device
        cache = model_dir.parent / "cache"
        self.pipeline = openvino_genai.WhisperPipeline(str(model_dir), device, CACHE_DIR=str(cache))
        self.set_terms(terms)

    def set_terms(self, terms: list):
        # A fresh config: assigning hotwords = "" makes Whisper loop on repeated syllables.
        config = self.pipeline.get_generation_config()
        config.language = "<|ja|>"
        config.task = "transcribe"
        config.max_new_tokens = MAX_TOKENS
        if terms:
            config.hotwords = "、".join(terms)
        self.config = config

    def __call__(self, audio: np.ndarray) -> str:
        return clean(self.pipeline.generate(audio, self.config).texts[0])
