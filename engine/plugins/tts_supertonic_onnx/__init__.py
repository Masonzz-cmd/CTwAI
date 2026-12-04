"""Supertonic ONNX offline TTS plugin package."""

from __future__ import annotations

from engine.plugins.tts_supertonic_onnx.plugin import (
    DEFAULT_MODEL_DIR,
    DEFAULT_SUPPORTED_LANGUAGES,
    PLUGIN_MANIFEST,
    SupertonicOnnxTTS,
    write_pcm16_wav,
)

__all__ = [
    "DEFAULT_MODEL_DIR",
    "DEFAULT_SUPPORTED_LANGUAGES",
    "PLUGIN_MANIFEST",
    "SupertonicOnnxTTS",
    "write_pcm16_wav",
]
