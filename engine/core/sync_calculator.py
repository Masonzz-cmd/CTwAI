"""Pure timing planner (`plan_fit`) and stdlib PCM16 track assembler (`assemble_track`).

All timestamps and durations are strict integer milliseconds (`int`).
Track assembly uses only Python standard library (`array.array('h')` + `wave`)
with zero NumPy dependency and 40ms fade-out protection at overflow cuts.
"""

from __future__ import annotations

import array
import wave
from dataclasses import dataclass
from pathlib import Path
from engine.contracts.schemas import Segment, SegmentFlag, SyncMode
from engine.core.ffmpeg_utils import AUDIO_SR


@dataclass(frozen=True)
class SyncPolicy:
    """Timing synchronization limits configurable per hardware profile/project."""

    max_atempo: float = 1.25
    min_gap_ms: int = 80
    max_borrow_ms: int = 600
    allow_video_slowdown: bool = False
    max_video_slowdown: float = 1.35
    fade_out_ms: int = 40


@dataclass(frozen=True)
class FitPlan:
    """Deterministic synchronization plan produced by `plan_fit()` for one segment."""

    segment_id: int
    slot_ms: int
    tts_ms: int
    avail_ms: int
    mode: SyncMode
    applied_atempo: float
    applied_video_pts: float
    overflow_ms: int
    limit_ms: int
    fade_out_ms: int
    warning: str | None = None


@dataclass(frozen=True)
class TrackPlacement:
    """Single aligned WAV placement instruction passed into `assemble_track()`."""

    wav_path: Path
    start_ms: int
    limit_ms: int | None = None
    fade_out_ms: int = 40


def plan_fit(
    *,
    segment_id: int,
    start_ms: int,
    end_ms: int,
    tts_ms: int,
    next_start_ms: int | None = None,
    policy: SyncPolicy | None = None,
    rewrite_attempted: bool = False,
) -> FitPlan:
    """Compute the unified fit plan using pure integer millisecond arithmetic.

    Modes (unified across backend & desktop UI):
      1. `pad`: tts_ms <= slot_ms -> atempo=1.0, video_pts=1.0
      2. `speed`: 1.0 < tts_ms / slot_ms <= max_atempo -> speed up audio within ceiling
      3. `borrow`: borrow up to min(max_borrow_ms, gap_ms) from silence before next_start_ms
      4. `video_slowed` | `needs_rewrite` | `overflow_unresolved`:
         still overflows -> slow video if enabled and within max_video_slowdown;
         otherwise flag `overflow_unresolved` if rewrite was already attempted/locked,
         or `needs_rewrite` on first-pass overflow (with 40ms fade-out at limit_ms).
    """
    cfg = policy or SyncPolicy()
    if end_ms <= start_ms:
        raise ValueError(f"Segment {segment_id}: end_ms ({end_ms}) must be > start_ms ({start_ms}).")
    if tts_ms < 0:
        raise ValueError(f"Segment {segment_id}: tts_ms ({tts_ms}) must be >= 0.")

    slot_ms = end_ms - start_ms

    # Mode 1: Fits naturally inside slot
    if tts_ms <= slot_ms:
        return FitPlan(
            segment_id=segment_id,
            slot_ms=slot_ms,
            tts_ms=tts_ms,
            avail_ms=slot_ms,
            mode="pad",
            applied_atempo=1.0,
            applied_video_pts=1.0,
            overflow_ms=0,
            limit_ms=slot_ms,
            fade_out_ms=0,
            warning=None,
        )

    # Mode 2: Speed up audio within max_atempo
    ratio_slot = tts_ms / slot_ms
    if ratio_slot <= cfg.max_atempo:
        return FitPlan(
            segment_id=segment_id,
            slot_ms=slot_ms,
            tts_ms=tts_ms,
            avail_ms=slot_ms,
            mode="speed",
            applied_atempo=round(ratio_slot, 4),
            applied_video_pts=1.0,
            overflow_ms=0,
            limit_ms=slot_ms,
            fade_out_ms=0,
            warning=None,
        )

    # Mode 3: Borrow trailing silence before next segment
    if next_start_ms is None:
        gap_ms = cfg.max_borrow_ms
    else:
        gap_ms = max(0, next_start_ms - end_ms - cfg.min_gap_ms)
    borrowed_ms = min(cfg.max_borrow_ms, gap_ms)
    avail_ms = slot_ms + borrowed_ms

    ratio_avail = tts_ms / avail_ms
    if ratio_avail <= cfg.max_atempo:
        return FitPlan(
            segment_id=segment_id,
            slot_ms=slot_ms,
            tts_ms=tts_ms,
            avail_ms=avail_ms,
            mode="borrow",
            applied_atempo=max(1.0, round(ratio_avail, 4)),
            applied_video_pts=1.0,
            overflow_ms=0,
            limit_ms=avail_ms,
            fade_out_ms=0,
            warning=None,
        )

    # Mode 4: Overflow beyond audio speed + borrow capacity
    stretched_ms = int(round(tts_ms / cfg.max_atempo))
    overflow_ms = max(1, stretched_ms - avail_ms)
    required_pts = round(stretched_ms / slot_ms, 4)

    if cfg.allow_video_slowdown and required_pts <= cfg.max_video_slowdown:
        return FitPlan(
            segment_id=segment_id,
            slot_ms=slot_ms,
            tts_ms=tts_ms,
            avail_ms=avail_ms,
            mode="video_slowed",
            applied_atempo=cfg.max_atempo,
            applied_video_pts=min(required_pts, cfg.max_video_slowdown),
            overflow_ms=0,
            limit_ms=stretched_ms,
            fade_out_ms=0,
            warning="video_slowed_to_fit_tts",
        )

    overflow_mode: SyncMode = "overflow_unresolved" if rewrite_attempted else "needs_rewrite"
    overflow_warning = (
        f"overflow_unresolved_{overflow_ms}ms"
        if rewrite_attempted
        else f"overflow_{overflow_ms}ms_needs_rewrite"
    )
    return FitPlan(
        segment_id=segment_id,
        slot_ms=slot_ms,
        tts_ms=tts_ms,
        avail_ms=avail_ms,
        mode=overflow_mode,
        applied_atempo=cfg.max_atempo,
        applied_video_pts=1.0,
        overflow_ms=overflow_ms,
        limit_ms=avail_ms,
        fade_out_ms=cfg.fade_out_ms,
        warning=overflow_warning,
    )


def plan_all_segments(
    segments: list[Segment],
    policy: SyncPolicy | None = None,
) -> list[FitPlan]:
    """Compute fit plans for an ordered list of dialogue segments."""
    cfg = policy or SyncPolicy()
    ordered = sorted(segments, key=lambda seg: (seg.start_ms, seg.id))
    plans: list[FitPlan] = []
    for idx, seg in enumerate(ordered):
        next_start = ordered[idx + 1].start_ms if idx + 1 < len(ordered) else None
        tts_ms = seg.actual_audio_ms if seg.actual_audio_ms is not None else seg.duration_ms
        rewrite_done = bool(
            seg.locked
            or SegmentFlag.MANUAL_EDITED in seg.flags
            or seg.sync_mode in {"needs_rewrite", "overflow_unresolved"}
        )
        plans.append(
            plan_fit(
                segment_id=seg.id,
                start_ms=seg.start_ms,
                end_ms=seg.end_ms,
                tts_ms=tts_ms,
                next_start_ms=next_start,
                policy=cfg,
                rewrite_attempted=rewrite_done,
            )
        )
    return plans


def assemble_track(
    placements: list[TrackPlacement],
    output_wav: Path,
    total_duration_ms: int,
    *,
    sample_rate: int = AUDIO_SR,
    default_fade_out_ms: int = 40,
) -> Path:
    """Mix aligned mono PCM16 WAV clips into a single dub track using stdlib only.

    Uses `array.array('h')` + `wave` with [-32768, 32767] clipping protection
    and applies a smooth linear fade-out at overflow cut points.
    """
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    total_samples = max(1, int(total_duration_ms * sample_rate // 1000))
    mix_buffer = array.array("h", [0]) * total_samples

    for placement in placements:
        if not placement.wav_path.is_file():
            continue
        with wave.open(str(placement.wav_path), "rb") as wf:
            if wf.getnchannels() != 1 or wf.getsampwidth() != 2:
                raise ValueError(
                    f"assemble_track requires mono PCM16 WAV, got "
                    f"{wf.getnchannels()}ch/{wf.getsampwidth() * 8}bit for {placement.wav_path}"
                )
            if wf.getframerate() != sample_rate:
                raise ValueError(
                    f"Sample rate mismatch for {placement.wav_path}: "
                    f"expected {sample_rate}Hz, got {wf.getframerate()}Hz."
                )
            clip = array.array("h")
            clip.frombytes(wf.readframes(wf.getnframes()))

        truncated = False
        if placement.limit_ms is not None:
            max_samples = max(0, int(placement.limit_ms * sample_rate // 1000))
            if len(clip) > max_samples:
                clip = clip[:max_samples]
                truncated = True

        if truncated and len(clip) > 0:
            fade_ms = placement.fade_out_ms if placement.fade_out_ms > 0 else default_fade_out_ms
            fade_samples = min(len(clip), max(1, int(fade_ms * sample_rate // 1000)))
            fade_start = len(clip) - fade_samples
            for i in range(fade_samples):
                gain = (fade_samples - 1 - i) / max(1, fade_samples - 1) if fade_samples > 1 else 0.0
                clip[fade_start + i] = int(round(clip[fade_start + i] * gain))

        offset = int(placement.start_ms * sample_rate // 1000)
        if offset >= total_samples:
            continue
        copy_len = min(len(clip), total_samples - offset)
        for i in range(copy_len):
            mixed = mix_buffer[offset + i] + clip[i]
            if mixed > 32767:
                mixed = 32767
            elif mixed < -32768:
                mixed = -32768
            mix_buffer[offset + i] = mixed

    with wave.open(str(output_wav), "wb") as out_wf:
        out_wf.setnchannels(1)
        out_wf.setsampwidth(2)
        out_wf.setframerate(sample_rate)
        out_wf.writeframes(mix_buffer.tobytes())

    return output_wav
