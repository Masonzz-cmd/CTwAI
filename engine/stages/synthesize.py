"""Stage 6: Synthesize — Per-segment input_hash cached TTS synthesis + WAV normalization.

Implements Skill 02 sections 1 & 2:
  - Per-segment cache hash: sha256({text, plugin, voice, speed, pitch})[:16].
  - Cache file: `cache/04_tts/{input_hash}.wav` (hit when exists and > 44 bytes).
  - Normalizes every newly generated clip via `normalize_tts_wav()`
    (trim silence -42dB + 30ms pad + PCM16 mono 24kHz + loudnorm -16 LUFS).
  - Guarantees `plugin.unload()` via `ctx.use_plugin()` and avoids loading the
    TTS plugin altogether on 100% cache hits.
"""

from __future__ import annotations

import hashlib
import json
import os
import uuid
from pathlib import Path

from engine.contracts.plugin_base import TTSEngine
from engine.contracts.schemas import Segment
from engine.core.ffmpeg_utils import (
    AUDIO_SR,
    measure_wav_duration_ms,
    normalize_tts_wav,
)
from engine.stages.base import Stage, StageContext, digest


def compute_tts_input_hash(
    seg: Segment,
    *,
    plugin_id: str,
    default_voice: str | None = None,
) -> str:
    """Compute the 16-char SHA-256 cache key for a single TTS dialogue segment."""
    payload = {
        "text": seg.tgt.strip(),
        "plugin": plugin_id,
        "voice": seg.voice_id or default_voice or "default",
        "speed": round(float(seg.speed_ratio), 3),
        "pitch": seg.pitch,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


class SynthesizeStage(Stage):
    """Stage 6: Synthesize normalized mono PCM16 WAV per segment with input_hash cache."""

    name = "synthesize"
    version = 1

    def fingerprint(self, ctx: StageContext) -> str:
        """Hash TTS config, normalization settings, and per-segment TTS input tuples."""
        tts_cfg = ctx.config.get("tts", {})
        align_cfg = ctx.config.get("align", {})
        norm_sig = {
            "trim_silence": bool(align_cfg.get("trim_silence", True)),
            "loudnorm_i": float(align_cfg.get("loudnorm_i", -16.0)),
        }
        seg_inputs = [
            (
                seg.id,
                seg.tgt.strip(),
                seg.voice_id,
                round(float(seg.speed_ratio), 3),
                seg.pitch,
            )
            for seg in ctx.segments_doc.segments
        ]
        return digest(self.name, self.version, tts_cfg, norm_sig, seg_inputs)

    def run(self, ctx: StageContext) -> None:
        """Reuse cached WAVs where possible and synthesize only cache misses."""
        tts_cfg = dict(ctx.config.get("tts", {}))
        align_cfg = dict(ctx.config.get("align", {}))

        engine_id = str(tts_cfg.get("engine", "tts.dummy"))
        device = str(tts_cfg.get("device", "cpu"))
        default_voice = tts_cfg.get("default_voice")
        raw_speaker_voices = tts_cfg.get("speaker_voices")
        speaker_voices: dict[str, str] = (
            {str(k): str(v) for k, v in raw_speaker_voices.items() if str(v).strip()}
            if isinstance(raw_speaker_voices, dict)
            else {}
        )
        trim_silence = bool(align_cfg.get("trim_silence", True))
        loudnorm_i = float(align_cfg.get("loudnorm_i", -16.0))

        tts_cache_dir = ctx.project_dir / "cache" / "04_tts"
        tts_cache_dir.mkdir(parents=True, exist_ok=True)

        work_items: list[tuple[int, Segment, str, Path, str | None]] = []
        cache_hits: list[str] = []
        synthesized_hashes: list[str] = []
        updated_segments = [seg.model_copy() for seg in ctx.segments_doc.segments]

        for idx, seg in enumerate(updated_segments):
            clean_text = seg.tgt.strip()
            if not clean_text:
                updated_segments[idx] = seg.model_copy(
                    update={
                        "input_hash": None,
                        "audio_path": None,
                        "actual_audio_ms": 0,
                    }
                )
                continue

            resolved_voice = (
                seg.voice_id
                or speaker_voices.get(seg.speaker)
                or (str(default_voice) if default_voice else None)
            )
            input_hash = compute_tts_input_hash(
                seg,
                plugin_id=engine_id,
                default_voice=resolved_voice,
            )
            cached_wav = tts_cache_dir / f"{input_hash}.wav"
            rel_path = cached_wav.relative_to(ctx.project_dir).as_posix()

            if cached_wav.is_file() and cached_wav.stat().st_size > 44:
                actual_ms = measure_wav_duration_ms(cached_wav)
                updated_segments[idx] = seg.model_copy(
                    update={
                        "voice_id": resolved_voice,
                        "input_hash": input_hash,
                        "audio_path": rel_path,
                        "actual_audio_ms": actual_ms,
                    }
                )
                cache_hits.append(input_hash)
            else:
                work_items.append((idx, seg, input_hash, cached_wav, resolved_voice))

        if work_items:
            with ctx.use_plugin(engine_id, device=device) as plugin:
                if not isinstance(plugin, TTSEngine):
                    raise TypeError(f"Plugin '{engine_id}' is not a TTSEngine adapter.")

                seen_hashes: dict[str, tuple[str, int]] = {}
                for idx, seg, input_hash, cached_wav, resolved_voice in work_items:
                    if input_hash in seen_hashes:
                        rel_path, actual_ms = seen_hashes[input_hash]
                        updated_segments[idx] = seg.model_copy(
                            update={
                                "voice_id": resolved_voice,
                                "input_hash": input_hash,
                                "audio_path": rel_path,
                                "actual_audio_ms": actual_ms,
                            }
                        )
                        cache_hits.append(input_hash)
                        continue

                    raw_tmp = tts_cache_dir / f".raw_{input_hash}_{uuid.uuid4().hex}.wav"
                    norm_tmp = tts_cache_dir / f".norm_{input_hash}_{uuid.uuid4().hex}.wav"
                    seg_opts = dict(tts_cfg)
                    seg_opts["pitch"] = seg.pitch
                    seg_opts["sample_rate"] = AUDIO_SR
                    seg_opts.setdefault("language", ctx.project.target_lang)
                    seg_opts["target_lang"] = ctx.project.target_lang

                    try:
                        plugin.synthesize(
                            seg.tgt.strip(),
                            raw_tmp,
                            voice_id=resolved_voice,
                            speed=float(seg.speed_ratio),
                            options=seg_opts,
                        )
                        actual_ms = normalize_tts_wav(
                            raw_tmp,
                            norm_tmp,
                            sample_rate=AUDIO_SR,
                            loudnorm_i=loudnorm_i,
                            trim_silence=trim_silence,
                        )
                        os.replace(norm_tmp, cached_wav)
                    finally:
                        for temp_file in (raw_tmp, norm_tmp):
                            if temp_file.exists():
                                try:
                                    temp_file.unlink()
                                except OSError as cleanup_err:
                                    _ = cleanup_err

                    rel_path = cached_wav.relative_to(ctx.project_dir).as_posix()
                    seen_hashes[input_hash] = (rel_path, actual_ms)
                    synthesized_hashes.append(input_hash)
                    updated_segments[idx] = seg.model_copy(
                        update={
                            "voice_id": resolved_voice,
                            "input_hash": input_hash,
                            "audio_path": rel_path,
                            "actual_audio_ms": actual_ms,
                        }
                    )

        ctx.segments_doc.segments = updated_segments
        ctx.save_segments()

        ctx.state.artifacts["tts_cache_hits"] = cache_hits
        ctx.state.artifacts["tts_synthesized_hashes"] = synthesized_hashes
        ctx.save_state()
