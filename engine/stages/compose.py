"""Stage 9: Compose — Generate ASS subtitles, apply timeline cuts/ducking, and render final MP4."""

from __future__ import annotations

from pathlib import Path

from engine.core.hardware_probe import get_encoder_quality_args
from engine.plugins.renderer_ffmpeg import (
    FFmpegRenderer,
    compute_keep_intervals,
    generate_ass_subtitles,
    has_effective_timeline_cuts,
    remap_segments_for_timeline_cuts,
)
from engine.stages.base import Stage, StageContext, digest


class ComposeStage(Stage):
    """Stage 9: Render exports/subtitles.ass and exports/final.mp4 via FFmpegRenderer."""

    name = "compose"
    version = 1

    def fingerprint(self, ctx: StageContext) -> str:
        """Hash compose settings, logo ROIs, timeline cuts, clean artifacts, and subtitle cues."""
        compose_cfg = ctx.config.get("compose", {})
        cues = [
            (seg.id, seg.start_ms, seg.end_ms, seg.tgt)
            for seg in ctx.segments_doc.segments
        ]
        logo_rois = [
            roi.model_dump(mode="json")
            for roi in ctx.project.roi_boxes
            if roi.mode == "logo"
        ]
        timeline_cuts = [
            cut.model_dump(mode="json")
            for cut in ctx.project.timeline_cuts
        ]
        return digest(
            self.name,
            self.version,
            compose_cfg,
            logo_rois,
            timeline_cuts,
            ctx.state.artifacts.get("clean_video"),
            ctx.state.artifacts.get("clean_roi_hash"),
            ctx.state.artifacts.get("dub_track_wav"),
            ctx.state.artifacts.get("bgm_wav"),
            cues,
        )

    def run(self, ctx: StageContext) -> None:
        """Build remapped ASS file and invoke FFmpegRenderer with timeline cuts & audio ducking."""
        compose_cfg = dict(ctx.config.get("compose", {}))
        exports_dir = ctx.project_dir / "exports"
        exports_dir.mkdir(parents=True, exist_ok=True)

        video_path = Path(
            str(
                ctx.state.artifacts.get("clean_video")
                or ctx.state.artifacts.get("video_path")
                or ctx.resolve_source_video()
            )
        )
        dub_wav_raw = ctx.state.artifacts.get("dub_track_wav")
        if not dub_wav_raw:
            raise FileNotFoundError("Aligned dub_track.wav missing before ComposeStage.")
        dub_wav_path = Path(str(dub_wav_raw))

        bgm_raw = ctx.state.artifacts.get("bgm_wav")
        bgm_wav_path = Path(str(bgm_raw)) if bgm_raw else None

        width = int(ctx.state.media_info.get("width", 1280) or 1280)
        height = int(ctx.state.media_info.get("height", 720) or 720)
        source_fps_raw = ctx.state.media_info.get("fps")
        source_fps = float(source_fps_raw) if source_fps_raw else None
        duration_ms = int(ctx.state.media_info.get("duration_ms", 0) or 0)
        if duration_ms <= 0 and ctx.segments_doc.segments:
            duration_ms = max(seg.end_ms for seg in ctx.segments_doc.segments)
        has_source_audio = bool(ctx.state.media_info.get("has_audio", True))

        timeline_cuts = list(ctx.project.timeline_cuts)
        effective_cuts = has_effective_timeline_cuts(duration_ms, timeline_cuts)
        keep_intervals = (
            compute_keep_intervals(duration_ms, timeline_cuts)
            if effective_cuts
            else ([(0, duration_ms)] if duration_ms > 0 else [])
        )
        subtitle_segments = (
            remap_segments_for_timeline_cuts(ctx.segments_doc.segments, keep_intervals)
            if effective_cuts
            else ctx.segments_doc.segments
        )

        ass_path = exports_dir / "subtitles.ass"
        generate_ass_subtitles(
            subtitle_segments,
            ass_path,
            video_width=width,
            video_height=height,
            font_name=str(compose_cfg.get("font_name", "Be Vietnam Pro")),
            font_size=int(compose_cfg["font_size"]) if compose_cfg.get("font_size") else None,
            primary_hex=str(compose_cfg.get("primary_hex", "#FFFFFF")),
            outline_hex=str(compose_cfg.get("outline_hex", "#000000")),
            back_hex=str(compose_cfg.get("back_hex", "#000000")),
            opacity=float(compose_cfg.get("opacity", 1.0)),
            neon=bool(compose_cfg.get("neon", False)),
            neon_hex=str(compose_cfg.get("neon_hex", "#00F0FF")),
            margin_v=int(compose_cfg["margin_v"]) if compose_cfg.get("margin_v") is not None else None,
        )

        burn_subtitles = bool(compose_cfg.get("burn_subtitles", True))
        mirror = bool(compose_cfg.get("mirror", False))
        playback_speed = float(compose_cfg.get("playback_speed", 1.0))
        logo_path_raw = compose_cfg.get("logo_path")
        logo_path = Path(str(logo_path_raw)) if logo_path_raw else None
        logo_boxes = [roi for roi in ctx.project.roi_boxes if roi.mode == "logo"]
        logo_box = logo_boxes[0] if logo_boxes else None

        original_volume = max(0.0, min(2.0, float(compose_cfg.get("original_volume", 0.0))))
        bgm_volume = max(0.0, min(2.0, float(compose_cfg.get("bgm_volume", 0.35))))
        dub_volume = max(0.0, min(2.0, float(compose_cfg.get("dub_volume", 1.0))))
        has_bgm_file = bgm_wav_path is not None and bgm_wav_path.is_file()
        default_ducking = (not has_bgm_file) and (original_volume > 1e-3)
        audio_ducking = bool(compose_cfg.get("audio_ducking", default_ducking))
        ducking_threshold = float(compose_cfg.get("ducking_threshold", 0.03))
        ducking_ratio = float(compose_cfg.get("ducking_ratio", 6.0))
        ducking_attack_ms = float(compose_cfg.get("ducking_attack_ms", 20.0))
        ducking_release_ms = float(compose_cfg.get("ducking_release_ms", 250.0))

        quality_preset = str(compose_cfg.get("quality_preset", "balanced"))
        if quality_preset not in {"fast", "balanced", "quality"}:
            quality_preset = "balanced"

        needs_encode = (
            burn_subtitles
            or mirror
            or abs(playback_speed - 1.0) > 1e-3
            or effective_cuts
            or (logo_path is not None and logo_path.is_file() and logo_box is not None)
        )

        hw = ctx.get_hardware()
        selected_encoder = hw.selected_encoder or "libopenh264"
        encoder_args = (
            get_encoder_quality_args(selected_encoder, quality=quality_preset)
            if hw.selected_encoder
            else []
        )
        if needs_encode and not hw.selected_encoder:
            raise RuntimeError(
                "No working H.264 encoder detected by hardware_probe for video encoding."
            )

        fonts_dir_raw = compose_cfg.get("fonts_dir")
        if fonts_dir_raw:
            fonts_dir: Path | None = Path(str(fonts_dir_raw))
        else:
            repo_root = Path(__file__).resolve().parents[2]
            runtime_fonts = repo_root / "runtime" / "fonts"
            assets_fonts = repo_root / "assets" / "fonts"
            if runtime_fonts.is_dir():
                fonts_dir = runtime_fonts
            elif assets_fonts.is_dir():
                fonts_dir = assets_fonts
            else:
                fonts_dir = None

        output_name = str(compose_cfg.get("output_filename", "final.mp4"))
        output_mp4 = exports_dir / output_name
        engine_id = str(compose_cfg.get("engine", "renderer.ffmpeg"))

        with ctx.use_plugin(engine_id, device="cpu") as plugin:
            if not isinstance(plugin, FFmpegRenderer):
                raise TypeError(f"Plugin '{engine_id}' is not an FFmpegRenderer adapter.")
            plugin.compose(
                video_path,
                dub_wav_path,
                output_mp4,
                encoder=selected_encoder,
                encoder_args=encoder_args,
                bgm_wav_path=bgm_wav_path,
                ass_path=ass_path,
                fonts_dir=fonts_dir,
                burn_subtitles=burn_subtitles,
                mirror=mirror,
                playback_speed=playback_speed,
                logo_path=logo_path,
                logo_box=logo_box,
                bgm_volume=bgm_volume,
                dub_volume=dub_volume,
                original_volume=original_volume,
                has_source_audio=has_source_audio,
                audio_ducking=audio_ducking,
                ducking_threshold=ducking_threshold,
                ducking_ratio=ducking_ratio,
                ducking_attack_ms=ducking_attack_ms,
                ducking_release_ms=ducking_release_ms,
                timeline_cuts=timeline_cuts if effective_cuts else None,
                source_duration_ms=duration_ms,
                audio_bitrate=str(compose_cfg.get("audio_bitrate", "192k")),
                source_fps=source_fps,
            )

        ctx.state.artifacts["ass_path"] = str(ass_path)
        ctx.state.artifacts["output_mp4"] = str(output_mp4)
        ctx.state.artifacts["selected_encoder"] = selected_encoder
        ctx.state.artifacts["keep_intervals"] = [list(interval) for interval in keep_intervals]
        ctx.state.artifacts["timeline_cuts_applied"] = effective_cuts
        ctx.state.artifacts["audio_ducking"] = audio_ducking
        ctx.save_state()
