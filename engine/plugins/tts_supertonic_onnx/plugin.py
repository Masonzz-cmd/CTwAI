"""Supertonic ONNX offline TTS plugin.

Implements Skill 04 section 4 & MASTER.md compliance rules:
  - Runs 100% offline using `onnxruntime` (CUDA -> DirectML -> CPU priority).
  - Validates requested language against `supported_languages` before inference.
  - Defaults to `commercial_ok=True, license_verified=False` matching
    `compliance/third_party_licenses.json` until checkpoint checksums are audited.
  - Releases ONNX InferenceSession objects and runs GC/CUDA cache cleanup in `unload()`.
"""

from __future__ import annotations

import array
import json
import wave
from pathlib import Path
from typing import Any, Iterable

from engine.contracts.plugin_base import (
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
    TTSEngine,
)
from engine.plugins.vocal_audio_separator.plugin import select_onnx_providers
from engine.workers.subprocess_bridge import release_process_vram

DEFAULT_MODEL_DIR = (
    Path(__file__).resolve().parents[3] / "runtime" / "models" / "supertonic_onnx"
)
DEFAULT_SUPPORTED_LANGUAGES: tuple[str, ...] = (
    "vi",
    "en",
    "ko",
    "ja",
    "zh",
    "es",
    "fr",
    "pt",
)
DEFAULT_SAMPLE_RATE = 24000

PLUGIN_MANIFEST = {
    "class_name": "SupertonicOnnxTTS",
    "metadata": {
        "plugin_id": "tts.supertonic_onnx",
        "name": "Supertonic ONNX Offline TTS",
        "kind": "tts",
        "version": "1.0.0",
        "code_license_spdx": "MIT",
        "weights_license_spdx": "MIT",
        "commercial_ok": True,
        "license_verified": False,
        "required_packages": ["onnxruntime", "numpy"],
        "isolated_extension": None,
    },
}


def write_pcm16_wav(
    samples: Iterable[float],
    output_wav: Path,
    *,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
) -> Path:
    """Clamp float waveform values in [-1.0, 1.0] and write mono PCM16 WAV via stdlib wave."""
    pcm = array.array("h")
    for sample in samples:
        clamped = max(-1.0, min(1.0, float(sample)))
        pcm.append(int(round(clamped * 32767.0)))
    if len(pcm) == 0:
        pcm.extend([0] * max(1, sample_rate // 10))

    output_wav.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(output_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm.tobytes())
    return output_wav


class SupertonicOnnxTTS(TTSEngine):
    """Offline ONNX TTS synthesizer with language validation and strict unload()."""

    metadata = PluginMetadata.model_validate(PLUGIN_MANIFEST["metadata"])
    supported_languages: tuple[str, ...] = DEFAULT_SUPPORTED_LANGUAGES

    def __init__(self, *, model_dir: Path | None = None) -> None:
        super().__init__()
        self._model_dir = (model_dir or DEFAULT_MODEL_DIR).resolve()
        self._session: Any = None
        self._vocoder_session: Any = None
        self._vocab: dict[str, int] = {}
        self._active_providers: list[str] = []
        self._sample_rate: int = DEFAULT_SAMPLE_RATE

    @property
    def active_providers(self) -> list[str]:
        """Return ONNX execution providers active on this plugin instance."""
        return list(self._active_providers)

    def _resolve_supported_languages(self, model_dir: Path) -> tuple[str, ...]:
        config_path = model_dir / "config.json"
        if config_path.is_file():
            try:
                cfg = json.loads(config_path.read_text(encoding="utf-8"))
                langs = cfg.get("supported_languages")
                if isinstance(langs, list) and langs:
                    return tuple(str(lang).strip().lower() for lang in langs if str(lang).strip())
            except Exception as exc:
                _ = exc
        return self.supported_languages

    def validate_language(self, language: str, *, model_dir: Path | None = None) -> str:
        """Validate requested TTS language against supported_languages before synthesis."""
        normalized = language.strip().lower().split("-")[0]
        allowed = self._resolve_supported_languages(model_dir or self._model_dir)
        if normalized not in allowed:
            raise ValueError(
                f"Language '{language}' is not supported by {self.metadata.plugin_id}. "
                f"Supported languages: {', '.join(allowed)}."
            )
        return normalized

    def healthcheck(self) -> HealthcheckResult:
        """Check onnxruntime + numpy via find_spec and inspect local ONNX model directory."""
        missing = self.find_missing_packages()
        if missing:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=(
                    f"Missing packages ({', '.join(missing)}). "
                    "Install via: pip install -e .[tts-onnx]"
                ),
                missing_packages=missing,
            )

        onnx_files = list(self._model_dir.glob("*.onnx")) if self._model_dir.is_dir() else []
        if not onnx_files:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=(
                    f"No Supertonic ONNX model files found in '{self._model_dir}'. "
                    "Place verified model .onnx weights inside runtime/models/supertonic_onnx/."
                ),
                missing_packages=[],
            )

        providers = select_onnx_providers("auto")
        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail=(
                f"Supertonic ONNX ready ({len(onnx_files)} .onnx file(s), "
                f"providers: {', '.join(providers)})."
            ),
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Select ONNX providers and load vocabulary metadata if present."""
        self._device = device
        self._active_providers = select_onnx_providers(device)
        vocab_path = self._model_dir / "vocab.json"
        if vocab_path.is_file():
            raw_vocab = json.loads(vocab_path.read_text(encoding="utf-8"))
            if isinstance(raw_vocab, dict):
                self._vocab = {str(k): int(v) for k, v in raw_vocab.items()}
        config_path = self._model_dir / "config.json"
        if config_path.is_file():
            raw_cfg = json.loads(config_path.read_text(encoding="utf-8"))
            if isinstance(raw_cfg, dict) and raw_cfg.get("sample_rate"):
                self._sample_rate = int(raw_cfg["sample_rate"])
        self._loaded = True

    def unload(self) -> None:
        """Release all ONNX InferenceSessions and free RAM/VRAM immediately."""
        self._session = None
        self._vocoder_session = None
        self._vocab = {}
        self._active_providers = []
        self._loaded = False
        self._device = None
        release_process_vram()

    def _encode_tokens(self, text: str) -> list[int]:
        """Encode UTF-8 text into integer token IDs using model vocab or UTF-8 codepoints."""
        if self._vocab:
            unk_id = int(self._vocab.get("<unk>", 0))
            return [int(self._vocab.get(ch, unk_id)) for ch in text]
        return [ord(ch) % 256 for ch in text]

    def _ensure_session(self, model_dir: Path, providers: list[str]) -> Any:
        if self._session is not None:
            return self._session
        import onnxruntime as ort

        model_file = model_dir / "tts.onnx"
        if not model_file.is_file():
            candidates = sorted(model_dir.glob("*.onnx"))
            if not candidates:
                raise FileNotFoundError(
                    f"Supertonic ONNX weights not found in '{model_dir}'."
                )
            model_file = candidates[0]

        sess_opts = ort.SessionOptions()
        sess_opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
        self._session = ort.InferenceSession(
            str(model_file),
            sess_options=sess_opts,
            providers=providers,
        )
        return self._session

    def synthesize(
        self,
        text: str,
        output_wav: Path,
        *,
        voice_id: str | None = None,
        speed: float = 1.0,
        options: dict[str, Any] | None = None,
    ) -> Path:
        """Synthesize offline speech WAV via ONNX Runtime (or injected test runner)."""
        clean_text = text.strip()
        if not clean_text:
            raise ValueError("Cannot synthesize empty text with SupertonicOnnxTTS.")

        opts = dict(options or {})
        model_dir = (
            Path(str(opts["model_dir"])).resolve()
            if opts.get("model_dir")
            else self._model_dir
        )
        language = str(opts.get("language", opts.get("target_lang", "vi")))
        self.validate_language(language, model_dir=model_dir)

        sample_rate = int(opts.get("sample_rate", self._sample_rate))
        effective_speed = max(0.5, min(2.0, float(speed)))
        providers = select_onnx_providers(
            str(opts.get("device", self._device or "cpu"))
        )
        self._active_providers = providers

        # Optional deterministic offline inference runner for CI/unit testing.
        custom_runner = opts.get("onnx_runner")
        if callable(custom_runner):
            waveform = custom_runner(
                text=clean_text,
                voice_id=voice_id or "default",
                speed=effective_speed,
                language=language,
                sample_rate=sample_rate,
                providers=providers,
            )
            return write_pcm16_wav(waveform, output_wav, sample_rate=sample_rate)

        import numpy as np

        session = self._ensure_session(model_dir, providers)
        token_ids = self._encode_tokens(clean_text)
        inputs: dict[str, Any] = {}
        input_names = [inp.name for inp in session.get_inputs()]

        if input_names:
            inputs[input_names[0]] = np.asarray([token_ids], dtype=np.int64)
        for name in input_names[1:]:
            lower = name.lower()
            if "len" in lower:
                inputs[name] = np.asarray([len(token_ids)], dtype=np.int64)
            elif "speed" in lower or "scale" in lower or "rate" in lower:
                inputs[name] = np.asarray([effective_speed], dtype=np.float32)
            elif "speaker" in lower or "sid" in lower or "voice" in lower:
                speaker_idx = int(opts.get("speaker_id_int", 0))
                if voice_id and voice_id.isdigit():
                    speaker_idx = int(voice_id)
                inputs[name] = np.asarray([speaker_idx], dtype=np.int64)

        outputs = session.run(None, inputs)
        audio = np.asarray(outputs[0], dtype=np.float32).reshape(-1)
        return write_pcm16_wav(audio.tolist(), output_wav, sample_rate=sample_rate)
