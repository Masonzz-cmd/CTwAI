"""Lazy built-in plugin registration for AutoDub Studio Milestone M1.

Registers all CI mock plugins and M1 real plugins into a `PluginRegistry`
without importing any heavy optional AI packages during startup.
"""

from __future__ import annotations

from pathlib import Path

from engine.contracts.plugin_base import PluginKind, PluginMetadata
from engine.contracts.plugin_registry import PluginRegistry

BUILTIN_PLUGIN_SPECS: tuple[tuple[PluginMetadata, str, str], ...] = (
    (
        PluginMetadata(
            plugin_id="transcribe.srt",
            name="Built-in SRT Subtitle Importer",
            kind=PluginKind.EXTRACTOR,
            version="1.0.0",
            code_license_spdx="MIT",
            weights_license_spdx="N/A",
            commercial_ok=True,
            license_verified=True,
            required_packages=[],
        ),
        "engine.plugins.mock_testing",
        "SrtExtractor",
    ),
    (
        PluginMetadata(
            plugin_id="translate.echo",
            name="Echo Mock Translator (CI)",
            kind=PluginKind.TRANSLATOR,
            version="1.0.0",
            code_license_spdx="MIT",
            weights_license_spdx="N/A",
            commercial_ok=True,
            license_verified=True,
            required_packages=[],
        ),
        "engine.plugins.mock_testing",
        "EchoTranslator",
    ),
    (
        PluginMetadata(
            plugin_id="tts.dummy",
            name="Dummy Sine-Wave TTS (CI)",
            kind=PluginKind.TTS,
            version="1.0.0",
            code_license_spdx="MIT",
            weights_license_spdx="N/A",
            commercial_ok=True,
            license_verified=True,
            required_packages=[],
        ),
        "engine.plugins.mock_testing",
        "DummyTTS",
    ),
    (
        PluginMetadata(
            plugin_id="asr.faster_whisper",
            name="Faster-Whisper + Silero VAD",
            kind=PluginKind.EXTRACTOR,
            version="1.0.0",
            code_license_spdx="MIT",
            weights_license_spdx="MIT",
            commercial_ok=True,
            license_verified=False,
            required_packages=["faster_whisper"],
        ),
        "engine.plugins.asr_faster_whisper",
        "FasterWhisperExtractor",
    ),
    (
        PluginMetadata(
            plugin_id="translate.llm_api",
            name="LLM API Translator (google-genai / OpenAI-compatible)",
            kind=PluginKind.TRANSLATOR,
            version="1.0.0",
            code_license_spdx="Apache-2.0",
            weights_license_spdx="Commercial-API",
            commercial_ok=True,
            license_verified=False,
            required_packages=[],
        ),
        "engine.plugins.trans_llm_api",
        "LlmApiTranslator",
    ),
    (
        PluginMetadata(
            plugin_id="tts.edge",
            name="Edge-TTS Unofficial Endpoint",
            kind=PluginKind.TTS,
            version="1.0.0",
            code_license_spdx="LGPL-3.0-or-later",
            weights_license_spdx="Proprietary-Unofficial",
            commercial_ok=False,
            license_verified=False,
            required_packages=["edge_tts"],
        ),
        "engine.plugins.tts_edge",
        "EdgeTTSPlugin",
    ),
    (
        PluginMetadata(
            plugin_id="inpaint.ffmpeg",
            name="FFmpeg Hardsub Cleaner (drawbox/boxblur/delogo/pixelate)",
            kind=PluginKind.HARDSUB_CLEANER,
            version="1.0.0",
            code_license_spdx="MIT",
            weights_license_spdx="N/A",
            commercial_ok=True,
            license_verified=False,
            required_packages=[],
        ),
        "engine.plugins.cleaner_ffmpeg",
        "FFmpegHardsubCleaner",
    ),
    (
        PluginMetadata(
            plugin_id="renderer.ffmpeg",
            name="FFmpeg Composer & ASS Renderer",
            kind=PluginKind.RENDERER,
            version="1.0.0",
            code_license_spdx="MIT",
            weights_license_spdx="N/A",
            commercial_ok=True,
            license_verified=False,
            required_packages=[],
        ),
        "engine.plugins.renderer_ffmpeg",
        "FFmpegRenderer",
    ),
    (
        PluginMetadata(
            plugin_id="ocr.paddle",
            name="PaddleOCR Subprocess Extension",
            kind=PluginKind.EXTRACTOR,
            version="1.0.0",
            code_license_spdx="Apache-2.0",
            weights_license_spdx="Apache-2.0",
            commercial_ok=True,
            license_verified=False,
            required_packages=[],
            isolated_extension="ocr_paddle",
        ),
        "engine.plugins.ocr_paddle",
        "PaddleOcrExtractor",
    ),
    (
        PluginMetadata(
            plugin_id="vocal.audio_separator",
            name="Audio Separator (ONNX Vocal Split)",
            kind=PluginKind.VOCAL_SPLITTER,
            version="1.0.0",
            code_license_spdx="MIT",
            weights_license_spdx="MIT",
            commercial_ok=True,
            license_verified=False,
            required_packages=["audio_separator", "onnxruntime"],
        ),
        "engine.plugins.vocal_audio_separator",
        "AudioSeparatorVocalSplitter",
    ),
    (
        PluginMetadata(
            plugin_id="tts.supertonic_onnx",
            name="Supertonic ONNX Offline TTS",
            kind=PluginKind.TTS,
            version="1.0.0",
            code_license_spdx="MIT",
            weights_license_spdx="MIT",
            commercial_ok=True,
            license_verified=False,
            required_packages=["onnxruntime", "numpy"],
        ),
        "engine.plugins.tts_supertonic_onnx",
        "SupertonicOnnxTTS",
    ),
    (
        PluginMetadata(
            plugin_id="tts.vieneu_03b",
            name="VieNeu-TTS 0.3B",
            kind=PluginKind.TTS,
            version="1.0.0",
            code_license_spdx="Apache-2.0",
            weights_license_spdx="CC-BY-NC-4.0",
            commercial_ok=False,
            license_verified=False,
            required_packages=["onnxruntime", "numpy"],
        ),
        "engine.plugins.tts_vieneu",
        "VieNeu03bTTS",
    ),
    (
        PluginMetadata(
            plugin_id="cleaner.vsr_inpaint",
            name="VSR Inpaint Extension (STTN / LaMa)",
            kind=PluginKind.HARDSUB_CLEANER,
            version="1.0.0",
            code_license_spdx="Apache-2.0",
            weights_license_spdx="Apache-2.0",
            commercial_ok=True,
            license_verified=False,
            required_packages=[],
            isolated_extension="cleaner_vsr_inpaint",
        ),
        "engine.plugins.cleaner_vsr_inpaint",
        "VsrInpaintCleaner",
    ),
    (
        PluginMetadata(
            plugin_id="translate.chrome_web",
            name="Browser Web Translator (Patchright)",
            kind=PluginKind.TRANSLATOR,
            version="1.0.0",
            code_license_spdx="Apache-2.0",
            weights_license_spdx="Proprietary-Web-Unofficial",
            commercial_ok=False,
            license_verified=False,
            required_packages=["patchright"],
        ),
        "engine.plugins.trans_chrome_web",
        "ChromeWebTranslator",
    ),
)


def register_builtin_plugins(registry: PluginRegistry) -> PluginRegistry:
    """Register all built-in M1-M5 plugins lazily into registry."""
    for metadata, module_path, class_name in BUILTIN_PLUGIN_SPECS:
        registry.register_lazy(
            metadata,
            module_path=module_path,
            class_name=class_name,
            require_ledger_entry=True,
        )
    return registry


def create_default_registry(compliance_path: Path | None = None) -> PluginRegistry:
    """Create a PluginRegistry populated with all built-in M1-M5 plugins."""
    registry = PluginRegistry(compliance_path=compliance_path)
    return register_builtin_plugins(registry)


__all__ = [
    "BUILTIN_PLUGIN_SPECS",
    "create_default_registry",
    "register_builtin_plugins",
]
