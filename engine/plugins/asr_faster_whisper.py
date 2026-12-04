"""Faster-Whisper ASR extractor plugin with Silero VAD and strict int-ms timestamps.

Complies with MASTER.md Zero-Heavy-Dependency & 2-lock rules:
  - `faster_whisper` is imported lazily inside `load()` only.
  - `vad_filter=True` and `condition_on_previous_text=False` are enforced.
  - Defaults to `license_verified=False` until legal notices are audited.
"""

from __future__ import annotations

import gc
import sys
from pathlib import Path
from typing import Any

from engine.contracts.plugin_base import (
    Extractor,
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
)
from engine.contracts.schemas import RoiBox, Segment

PLUGIN_MANIFEST = {
    "class_name": "FasterWhisperExtractor",
    "metadata": {
        "plugin_id": "asr.faster_whisper",
        "name": "Faster-Whisper + Silero VAD",
        "kind": "extractor",
        "version": "1.0.0",
        "code_license_spdx": "MIT",
        "weights_license_spdx": "MIT",
        "commercial_ok": True,
        "license_verified": False,
        "required_packages": ["faster_whisper"],
        "isolated_extension": None,
    },
}


class FasterWhisperExtractor(Extractor):
    """ASR Extractor powered by CTranslate2 Faster-Whisper with Silero VAD."""

    metadata = PluginMetadata.model_validate(PLUGIN_MANIFEST["metadata"])

    def __init__(self) -> None:
        super().__init__()
        self._model: Any = None
        self._model_size: str = "base"
        self._compute_type: str = "int8"

    def healthcheck(self) -> HealthcheckResult:
        """Probe optional `faster_whisper` dependency via importlib.util.find_spec."""
        missing = self.find_missing_packages()
        if missing:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=(
                    "Missing optional ASR package(s). Install with: "
                    "pip install -e .[asr]"
                ),
                missing_packages=missing,
            )
        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail="faster-whisper is installed and ready.",
            missing_packages=[],
        )

    def load(
        self,
        device: str = "cpu",
        *,
        model_size: str = "base",
        compute_type: str | None = None,
    ) -> None:
        """Lazily import faster_whisper and initialize WhisperModel on device."""
        from faster_whisper import WhisperModel

        resolved_device = "cuda" if device.lower().startswith("cuda") else "cpu"
        resolved_compute = compute_type or (
            "float16" if resolved_device == "cuda" else "int8"
        )
        self._model = WhisperModel(
            model_size,
            device=resolved_device,
            compute_type=resolved_compute,
        )
        self._model_size = model_size
        self._compute_type = resolved_compute
        self._device = resolved_device
        self._loaded = True

    def unload(self) -> None:
        """Release WhisperModel and clear GPU cache if torch CUDA is active."""
        self._model = None
        self._loaded = False
        self._device = None
        gc.collect()

        torch_mod = sys.modules.get("torch")
        if torch_mod is not None and hasattr(torch_mod, "cuda"):
            try:
                if torch_mod.cuda.is_available():
                    torch_mod.cuda.empty_cache()
            except Exception as exc:
                _ = exc

    def extract(
        self,
        media_path: Path,
        *,
        language: str = "auto",
        roi_boxes: list[RoiBox] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        """Transcribe media_path with vad_filter=True and return integer-ms Segments."""
        _ = roi_boxes
        opts = options or {}
        requested_model_size = str(opts.get("model_size", self._model_size))
        requested_device = str(opts.get("device", self._device or "cpu"))
        requested_compute = opts.get("compute_type")

        if (
            self._model is None
            or requested_model_size != self._model_size
            or (requested_compute and requested_compute != self._compute_type)
        ):
            self.unload()
            self.load(
                device=requested_device,
                model_size=requested_model_size,
                compute_type=str(requested_compute) if requested_compute else None,
            )

        assert self._model is not None
        beam_size = int(opts.get("beam_size", 5))
        vad_parameters = opts.get(
            "vad_parameters",
            {"min_silence_duration_ms": 500},
        )
        whisper_lang = None if not language or language.lower() == "auto" else language

        raw_segments, _info = self._model.transcribe(
            str(media_path),
            language=whisper_lang,
            beam_size=beam_size,
            vad_filter=True,
            vad_parameters=vad_parameters,
            condition_on_previous_text=False,
        )

        segments: list[Segment] = []
        next_id = 1
        for raw_seg in raw_segments:
            text = str(getattr(raw_seg, "text", "")).strip()
            if not text:
                continue
            start_ms = max(0, int(round(float(raw_seg.start) * 1000.0)))
            end_ms = int(round(float(raw_seg.end) * 1000.0))
            if end_ms <= start_ms:
                end_ms = start_ms + 200
            segments.append(
                Segment(
                    id=next_id,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    src=text,
                    tgt="",
                )
            )
            next_id += 1
        return segments
