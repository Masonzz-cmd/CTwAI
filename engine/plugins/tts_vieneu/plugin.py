"""VieNeu-TTS 0.3B Vietnamese/English local TTS adapter (Personal Edition ONLY).

LEGAL COMPLIANCE NOTICE (per compliance/third_party_licenses.json & Skill 04):
  - Code license: Apache-2.0
  - Weights license (0.3B checkpoint): CC-BY-NC-4.0 (Non-Commercial)
  - Strictly locked with `commercial_ok=False` and `license_verified=False`.
  - Automatically blocked by `PluginRegistry` whenever `AUTODUB_EDITION=commercial`.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from engine.contracts.plugin_base import (
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
    TTSEngine,
)
from engine.plugins.tts_supertonic_onnx.plugin import write_pcm16_wav
from engine.workers.subprocess_bridge import release_process_vram

CC_BY_NC_WARNING = (
    "WARNING: VieNeu-TTS 0.3B weights are licensed under CC-BY-NC-4.0 "
    "(Non-Commercial). Strictly restricted to AUTODUB_EDITION=personal and "
    "permanently blocked in commercial builds."
)

DEFAULT_MODEL_DIR = (
    Path(__file__).resolve().parents[3] / "runtime" / "models" / "vieneu_tts_03b"
)
DEFAULT_SUPPORTED_LANGUAGES: tuple[str, ...] = ("vi", "en")
DEFAULT_SAMPLE_RATE = 24000

PLUGIN_MANIFEST = {
    "class_name": "VieNeu03bTTS",
    "metadata": {
        "plugin_id": "tts.vieneu_03b",
        "name": "VieNeu-TTS 0.3B",
        "kind": "tts",
        "version": "1.0.0",
        "code_license_spdx": "Apache-2.0",
        "weights_license_spdx": "CC-BY-NC-4.0",
        "commercial_ok": False,
        "license_verified": False,
        "required_packages": ["onnxruntime", "numpy"],
        "isolated_extension": None,
    },
}


class VieNeu03bTTS(TTSEngine):
    """Vietnamese neural TTS adapter locked to Personal edition (`CC-BY-NC-4.0`)."""

    metadata = PluginMetadata.model_validate(PLUGIN_MANIFEST["metadata"])
    supported_languages: tuple[str, ...] = DEFAULT_SUPPORTED_LANGUAGES
    license_warning: str = CC_BY_NC_WARNING

    def __init__(self, *, model_dir: Path | None = None) -> None:
        super().__init__()
        self._model_dir = (model_dir or DEFAULT_MODEL_DIR).resolve()
        self._engine: Any = None
        self._sample_rate: int = DEFAULT_SAMPLE_RATE

    def validate_language(self, language: str) -> str:
        """Ensure target language is supported by VieNeu-TTS 0.3B (`vi` or `en`)."""
        normalized = language.strip().lower().split("-")[0]
        if normalized not in self.supported_languages:
            raise ValueError(
                f"Language '{language}' is not supported by {self.metadata.plugin_id}. "
                f"Supported languages: {', '.join(self.supported_languages)}."
            )
        return normalized

    def healthcheck(self) -> HealthcheckResult:
        """Verify runtime availability via find_spec and include CC-BY-NC warning."""
        has_vieneu = importlib.util.find_spec("vieneu_tts") is not None
        missing = self.find_missing_packages()
        if not has_vieneu and missing:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=(
                    f"Missing packages ({', '.join(missing)}). {CC_BY_NC_WARNING}"
                ),
                missing_packages=missing,
            )

        has_weights = self._model_dir.is_dir() and any(self._model_dir.iterdir())
        if not has_vieneu and not has_weights:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=(
                    f"VieNeu-TTS 0.3B weights not found in '{self._model_dir}'. "
                    f"{CC_BY_NC_WARNING}"
                ),
                missing_packages=[],
            )

        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail=f"VieNeu-TTS 0.3B ready (personal edition only). {CC_BY_NC_WARNING}",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Record active compute device; model initializes lazily on synthesize()."""
        self._device = device
        self._loaded = True

    def unload(self) -> None:
        """Release VieNeu-TTS model handles and reclaim RAM/VRAM."""
        if self._engine is not None:
            close_fn = getattr(self._engine, "close", None)
            if callable(close_fn):
                try:
                    close_fn()
                except Exception as exc:
                    _ = exc
            self._engine = None
        self._loaded = False
        self._device = None
        release_process_vram()

    def synthesize(
        self,
        text: str,
        output_wav: Path,
        *,
        voice_id: str | None = None,
        speed: float = 1.0,
        options: dict[str, Any] | None = None,
    ) -> Path:
        """Synthesize Vietnamese/English speech WAV with VieNeu-TTS 0.3B."""
        clean_text = text.strip()
        if not clean_text:
            raise ValueError("Cannot synthesize empty text with VieNeu03bTTS.")

        opts = dict(options or {})
        language = str(opts.get("language", opts.get("target_lang", "vi")))
        self.validate_language(language)
        sample_rate = int(opts.get("sample_rate", self._sample_rate))
        effective_speed = max(0.5, min(2.0, float(speed)))

        custom_runner = opts.get("vieneu_runner")
        if callable(custom_runner):
            waveform = custom_runner(
                text=clean_text,
                voice_id=voice_id or "default",
                speed=effective_speed,
                language=language,
                sample_rate=sample_rate,
            )
            return write_pcm16_wav(waveform, output_wav, sample_rate=sample_rate)

        if importlib.util.find_spec("vieneu_tts") is None:
            raise ModuleNotFoundError(
                "Optional package 'vieneu_tts' is not installed. "
                f"{CC_BY_NC_WARNING}"
            )

        if self._engine is None:
            from vieneu_tts import VieNeuTTS

            model_dir = (
                Path(str(opts["model_dir"])).resolve()
                if opts.get("model_dir")
                else self._model_dir
            )
            self._engine = VieNeuTTS(
                model_dir=str(model_dir),
                device=str(opts.get("device", self._device or "cpu")),
            )

        ref_audio = opts.get("ref_audio_path")
        ref_text = opts.get("ref_text")
        waveform = self._engine.infer(
            text=clean_text,
            voice_id=voice_id,
            speed=effective_speed,
            ref_audio=str(ref_audio) if ref_audio else None,
            ref_text=str(ref_text) if ref_text else None,
        )
        return write_pcm16_wav(waveform, output_wav, sample_rate=sample_rate)
