"""First-party deterministic mock/CI plugins (zero heavy dependencies).

All three plugins in this module (`transcribe.srt`, `translate.echo`, `tts.dummy`)
are pure Python standard library implementations with `commercial_ok=True` and
`license_verified=True` so CI pipelines and offline E2E verification work on both
`personal` and `commercial` editions.
"""

from __future__ import annotations

import array
import math
import re
import wave
from pathlib import Path
from typing import Any

from engine.contracts.plugin_base import (
    Extractor,
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
    Translator,
    TTSEngine,
)
from engine.contracts.schemas import GlossaryEntry, RoiBox, Segment
from engine.core.ffmpeg_utils import AUDIO_SR, probe_media_info

_SRT_TIME_RE = re.compile(
    r"(?P<sh>\d{1,2}):(?P<sm>\d{2}):(?P<ss>\d{2})[,.](?P<sms>\d{1,3})"
    r"\s*-->\s*"
    r"(?P<eh>\d{1,2}):(?P<em_>\d{2}):(?P<es>\d{2})[,.](?P<ems>\d{1,3})"
)


def _to_ms(hours: str, minutes: str, seconds: str, millis: str) -> int:
    """Convert parsed SRT timestamp components to integer milliseconds."""
    padded_ms = int(millis.ljust(3, "0")[:3])
    return (
        (int(hours) * 3600 + int(minutes) * 60 + int(seconds)) * 1000 + padded_ms
    )


def parse_srt_text(content: str) -> list[Segment]:
    """Parse UTF-8 SRT subtitle text into ordered Segments with integer ms bounds."""
    normalized = content.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", normalized.strip())
    segments: list[Segment] = []
    next_id = 1

    for block in blocks:
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        if not lines:
            continue
        time_idx: int | None = None
        match: re.Match[str] | None = None
        for idx, line in enumerate(lines):
            candidate = _SRT_TIME_RE.search(line)
            if candidate is not None:
                time_idx = idx
                match = candidate
                break
        if time_idx is None or match is None:
            continue

        start_ms = _to_ms(
            match.group("sh"),
            match.group("sm"),
            match.group("ss"),
            match.group("sms"),
        )
        end_ms = _to_ms(
            match.group("eh"),
            match.group("em_"),
            match.group("es"),
            match.group("ems"),
        )
        if end_ms <= start_ms:
            end_ms = start_ms + 250

        text = " ".join(lines[time_idx + 1 :]).strip()
        if not text:
            continue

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


class SrtExtractor(Extractor):
    """Pure-stdlib SRT importer with deterministic fallback segments for bare fixtures."""

    metadata = PluginMetadata(
        plugin_id="transcribe.srt",
        name="Built-in SRT Subtitle Importer",
        kind=PluginKind.EXTRACTOR,
        version="1.0.0",
        code_license_spdx="MIT",
        weights_license_spdx="N/A",
        commercial_ok=True,
        license_verified=True,
        required_packages=[],
    )

    def healthcheck(self) -> HealthcheckResult:
        """Always healthy because SRT parsing uses only Python stdlib."""
        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail="Built-in SRT importer ready (stdlib only).",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Mark extractor loaded without allocating GPU memory."""
        self._device = device
        self._loaded = True

    def unload(self) -> None:
        """Mark extractor unloaded."""
        self._loaded = False
        self._device = None

    def extract(
        self,
        media_path: Path,
        *,
        language: str = "auto",
        roi_boxes: list[RoiBox] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        """Load segments from an explicit/sidecar .srt file or deterministic demo cues."""
        _ = (language, roi_boxes)
        opts = options or {}
        srt_candidate: Path | None = None

        explicit_srt = opts.get("srt_path")
        if explicit_srt:
            srt_candidate = Path(str(explicit_srt))
            if not srt_candidate.is_file():
                raise FileNotFoundError(f"Configured SRT file not found: {srt_candidate}")
        elif media_path.suffix.lower() == ".srt" and media_path.is_file():
            srt_candidate = media_path
        else:
            sidecar = media_path.with_suffix(".srt")
            if sidecar.is_file():
                srt_candidate = sidecar

        if srt_candidate is not None:
            raw_text = srt_candidate.read_text(encoding="utf-8")
            segments = parse_srt_text(raw_text)
            if not segments:
                raise ValueError(f"SRT file '{srt_candidate}' contained no valid cues.")
            return segments

        custom_cues = opts.get("demo_segments")
        if isinstance(custom_cues, list) and custom_cues:
            return [Segment.model_validate(item) for item in custom_cues]

        duration_ms = int(opts.get("duration_ms", 0))
        if duration_ms <= 0 and media_path.is_file():
            try:
                duration_ms = int(probe_media_info(media_path).get("duration_ms", 15000))
            except Exception:
                duration_ms = 15000
        if duration_ms <= 0:
            duration_ms = 15000

        cues = [
            (500, min(3500, max(1500, duration_ms // 4)), "Xin chào mừng đến với AutoDub Studio."),
            (
                min(4200, max(2000, duration_ms // 3)),
                min(8000, max(3500, (duration_ms * 2) // 3)),
                "Hệ thống kiểm thử pipeline đồng bộ mili-giây.",
            ),
            (
                min(9000, max(4000, (duration_ms * 2) // 3 + 400)),
                max(min(13500, duration_ms - 300), min(9000, max(4000, (duration_ms * 2) // 3 + 400)) + 1200),
                "Hoàn tất xuất video tự động an toàn trên Windows.",
            ),
        ]
        return [
            Segment(id=idx, start_ms=start_ms, end_ms=end_ms, src=text, tgt="")
            for idx, (start_ms, end_ms, text) in enumerate(cues, start=1)
            if end_ms > start_ms
        ]


class EchoTranslator(Translator):
    """Deterministic CI translator copying src -> tgt with optional prefix & glossary."""

    metadata = PluginMetadata(
        plugin_id="translate.echo",
        name="Echo Mock Translator (CI)",
        kind=PluginKind.TRANSLATOR,
        version="1.0.0",
        code_license_spdx="MIT",
        weights_license_spdx="N/A",
        commercial_ok=True,
        license_verified=True,
        required_packages=[],
    )

    def healthcheck(self) -> HealthcheckResult:
        """Always healthy because EchoTranslator has zero external dependencies."""
        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail="Echo mock translator ready.",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Mark translator loaded."""
        self._device = device
        self._loaded = True

    def unload(self) -> None:
        """Mark translator unloaded."""
        self._loaded = False
        self._device = None

    def translate(
        self,
        segments: list[Segment],
        *,
        source_lang: str,
        target_lang: str,
        glossary: list[GlossaryEntry] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        """Echo source text into target text, honoring locked segments and glossary."""
        _ = (source_lang, target_lang)
        opts = options or {}
        prefix = str(opts.get("prefix", ""))
        entries = glossary or []

        updated: list[Segment] = []
        for seg in segments:
            if seg.locked and seg.tgt.strip():
                updated.append(seg.model_copy())
                continue
            text = seg.src.strip()
            for entry in entries:
                if entry.case_sensitive:
                    text = text.replace(entry.source, entry.target)
                else:
                    text = re.sub(
                        re.escape(entry.source),
                        entry.target,
                        text,
                        flags=re.IGNORECASE,
                    )
            translated = f"{prefix}{text}".strip()
            updated.append(seg.model_copy(update={"tgt": translated}))
        return updated


class DummyTTS(TTSEngine):
    """Pure-stdlib sine-wave TTS synthesizer whose clip length scales with text length."""

    metadata = PluginMetadata(
        plugin_id="tts.dummy",
        name="Dummy Sine-Wave TTS (CI)",
        kind=PluginKind.TTS,
        version="1.0.0",
        code_license_spdx="MIT",
        weights_license_spdx="N/A",
        commercial_ok=True,
        license_verified=True,
        required_packages=[],
    )

    def healthcheck(self) -> HealthcheckResult:
        """Always healthy because DummyTTS uses only stdlib wave/array/math."""
        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail="Dummy stdlib WAV TTS ready.",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Mark dummy TTS loaded."""
        self._device = device
        self._loaded = True

    def unload(self) -> None:
        """Mark dummy TTS unloaded."""
        self._loaded = False
        self._device = None

    def synthesize(
        self,
        text: str,
        output_wav: Path,
        *,
        voice_id: str | None = None,
        speed: float = 1.0,
        options: dict[str, Any] | None = None,
    ) -> Path:
        """Render a clean PCM16 mono 24kHz WAV tone proportional to text length."""
        opts = options or {}
        sample_rate = int(opts.get("sample_rate", AUDIO_SR))
        ms_per_char = int(opts.get("ms_per_char", 65))
        min_ms = int(opts.get("min_ms", 450))
        base_freq_hz = float(opts.get("freq_hz", 440.0))

        if voice_id:
            voice_shift = (sum(ord(ch) for ch in voice_id) % 5) * 35.0
            freq_hz = base_freq_hz + voice_shift
        else:
            freq_hz = base_freq_hz

        clean_text = text.strip()
        effective_speed = max(0.5, float(speed))
        duration_ms = max(
            min_ms,
            int(round((len(clean_text) * ms_per_char) / effective_speed)),
        )
        num_samples = max(1, int(duration_ms * sample_rate // 1000))
        envelope_samples = min(num_samples // 4, int(0.015 * sample_rate))
        amplitude = 11000.0

        samples = array.array("h", [0]) * num_samples
        two_pi_f = 2.0 * math.pi * freq_hz / sample_rate
        for idx in range(num_samples):
            gain = 1.0
            if envelope_samples > 0:
                if idx < envelope_samples:
                    gain = idx / envelope_samples
                elif idx >= num_samples - envelope_samples:
                    gain = (num_samples - 1 - idx) / envelope_samples
            val = int(round(amplitude * gain * math.sin(two_pi_f * idx)))
            samples[idx] = max(-32768, min(32767, val))

        output_wav.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(output_wav), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            wf.writeframes(samples.tobytes())

        return output_wav
