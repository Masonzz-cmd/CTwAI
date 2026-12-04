"""Audio Separator ONNX vocal/accompaniment splitter plugin package."""

from __future__ import annotations

from engine.plugins.vocal_audio_separator.plugin import (
    DEFAULT_MODEL_NAME,
    ONNX_PROVIDER_PRIORITY,
    PLUGIN_MANIFEST,
    AudioSeparatorVocalSplitter,
    identify_separated_stems,
    select_onnx_providers,
)

__all__ = [
    "AudioSeparatorVocalSplitter",
    "DEFAULT_MODEL_NAME",
    "ONNX_PROVIDER_PRIORITY",
    "PLUGIN_MANIFEST",
    "identify_separated_stems",
    "select_onnx_providers",
]
