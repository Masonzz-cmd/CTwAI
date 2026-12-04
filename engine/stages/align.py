"""Stage 7: Align — 4-mode millisecond synchronization and stdlib dub-track assembly.

Applies `plan_all_segments()` from `engine.core.sync_calculator`, stretches audio
via `apply_atempo_wav()` only when `applied_atempo > 1.0`, flags `needs_rewrite`
segments with `overflow_ms > 0`, and assembles `cache/04_align/dub_track.wav`
using pure stdlib `assemble_track()` with 40ms fade-out protection.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

from engine.contracts.schemas import SegmentFlag
from engine.core.ffmpeg_utils import AUDIO_SR, apply_atempo_wav, measure_wav_duration_ms
from engine.core.sync_calculator import (
    SyncPolicy,
    TrackPlacement,
    assemble_track,
    plan_all_segments,
)
from engine.stages.base import Stage, StageContext, digest


def _resolve_workspace_path(project_dir: Path, raw_path: str) -> Path:
    """Resolve a relative workspace path or absolute path."""
    candidate = Path(raw_path)
    return candidate if candidate.is_absolute() else (project_dir / candidate)


class AlignStage(Stage):
    """Stage 7: Synchronize segment WAV clips into a unified mono PCM16 dub track."""

    name = "align"
    version = 1

    def fingerprint(self, ctx: StageContext) -> str:
        """Hash align settings, video duration_ms, and segment timing + audio hashes."""
        align_cfg = ctx.config.get("align", {})
        duration_ms = int(ctx.state.media_info.get("duration_ms", 0))
        seg_sig = [
            (
                seg.id,
                seg.start_ms,
                seg.end_ms,
                seg.input_hash,
                seg.audio_path,
                seg.actual_audio_ms,
            )
            for seg in ctx.segments_doc.segments
        ]
        return digest(self.name, self.version, align_cfg, duration_ms, seg_sig)

    def run(self, ctx: StageContext) -> None:
        """Plan fit modes, apply atempo where needed, update flags, and assemble dub_track.wav."""
        align_cfg = dict(ctx.config.get("align", {}))
        max_atempo = float(
            align_cfg.get(
                "max_atempo",
                align_cfg.get("max_speed_ratio", 1.25),
            )
        )
        policy = SyncPolicy(
            max_atempo=max_atempo,
            min_gap_ms=int(align_cfg.get("min_gap_ms", 80)),
            max_borrow_ms=int(align_cfg.get("max_borrow_ms", 600)),
            allow_video_slowdown=bool(align_cfg.get("allow_video_slowdown", False)),
            max_video_slowdown=float(align_cfg.get("max_video_slowdown", 1.35)),
            fade_out_ms=int(align_cfg.get("fade_out_ms", 40)),
        )

        align_dir = ctx.project_dir / "cache" / "04_align"
        align_dir.mkdir(parents=True, exist_ok=True)

        plans = plan_all_segments(ctx.segments_doc.segments, policy=policy)
        plan_by_id = {plan.segment_id: plan for plan in plans}

        updated_segments = []
        placements: list[TrackPlacement] = []
        max_end_ms = int(ctx.state.media_info.get("duration_ms", 0))

        for seg in ctx.segments_doc.segments:
            plan = plan_by_id[seg.id]
            if not seg.audio_path:
                updated_segments.append(
                    seg.model_copy(
                        update={
                            "aligned_audio_path": None,
                            "aligned_duration_ms": 0,
                            "applied_atempo": 1.0,
                            "applied_video_pts": 1.0,
                            "sync_mode": "pad",
                            "overflow_ms": 0,
                            "warning": None,
                        }
                    )
                )
                continue

            src_wav = _resolve_workspace_path(ctx.project_dir, seg.audio_path)
            if not src_wav.is_file():
                raise FileNotFoundError(
                    f"Segment {seg.id} audio file missing before AlignStage: {src_wav}"
                )

            if plan.applied_atempo > 1.001:
                stem_key = seg.input_hash or f"seg_{seg.id}"
                aligned_wav = (
                    align_dir / f"{stem_key}_atempo_{plan.applied_atempo:.4f}.wav"
                )
                if not (aligned_wav.is_file() and aligned_wav.stat().st_size > 44):
                    tmp_wav = align_dir / f".{aligned_wav.stem}_{uuid.uuid4().hex}.tmp.wav"
                    try:
                        apply_atempo_wav(
                            src_wav,
                            tmp_wav,
                            plan.applied_atempo,
                            sample_rate=AUDIO_SR,
                        )
                        os.replace(tmp_wav, aligned_wav)
                    except BaseException:
                        if tmp_wav.exists():
                            try:
                                tmp_wav.unlink()
                            except OSError as cleanup_err:
                                _ = cleanup_err
                        raise
                aligned_ms = measure_wav_duration_ms(aligned_wav)
                aligned_rel = aligned_wav.relative_to(ctx.project_dir).as_posix()
                chosen_wav = aligned_wav
            else:
                aligned_ms = seg.actual_audio_ms or measure_wav_duration_ms(src_wav)
                aligned_rel = seg.audio_path
                chosen_wav = src_wav

            flags = [
                flag
                for flag in seg.flags
                if flag not in {SegmentFlag.NEEDS_REWRITE, SegmentFlag.OVERFLOW}
            ]
            if plan.mode == "needs_rewrite":
                flags.append(SegmentFlag.NEEDS_REWRITE)
                if plan.overflow_ms > 0:
                    flags.append(SegmentFlag.OVERFLOW)
            elif plan.mode == "overflow_unresolved":
                flags.append(SegmentFlag.OVERFLOW)

            updated_segments.append(
                seg.model_copy(
                    update={
                        "aligned_audio_path": aligned_rel,
                        "aligned_duration_ms": aligned_ms,
                        "applied_atempo": plan.applied_atempo,
                        "applied_video_pts": plan.applied_video_pts,
                        "sync_mode": plan.mode,
                        "overflow_ms": plan.overflow_ms,
                        "warning": plan.warning,
                        "flags": flags,
                    }
                )
            )
            placements.append(
                TrackPlacement(
                    wav_path=chosen_wav,
                    start_ms=seg.start_ms,
                    limit_ms=plan.limit_ms,
                    fade_out_ms=plan.fade_out_ms,
                )
            )
            max_end_ms = max(max_end_ms, seg.start_ms + plan.limit_ms)

        dub_track_wav = align_dir / "dub_track.wav"
        tmp_track = align_dir / f".dub_track_{uuid.uuid4().hex}.tmp.wav"
        try:
            assemble_track(
                placements,
                tmp_track,
                total_duration_ms=max(1000, max_end_ms),
                sample_rate=AUDIO_SR,
                default_fade_out_ms=policy.fade_out_ms,
            )
            os.replace(tmp_track, dub_track_wav)
        except BaseException:
            if tmp_track.exists():
                try:
                    tmp_track.unlink()
                except OSError as cleanup_err:
                    _ = cleanup_err
            raise

        ctx.segments_doc.segments = updated_segments
        ctx.save_segments()

        ctx.state.artifacts["dub_track_wav"] = str(dub_track_wav)
        ctx.save_state()
