"""FFmpeg video/audio composer and ASS subtitle renderer plugin.

Implements Skill 01 sections 4 & 5 plus non-destructive timeline cutting and audio ducking:
  - Uses `pysubs2` (with exact ASS v4+ stdlib fallback if pysubs2 is absent)
    to emit UTF-8 `.ass` files with `PlayResX`, `PlayResY`, and `ScaledBorderAndShadow: yes`.
  - Converts CSS RGB `#RRGGBB` to ASS `&HAABBGGRR` via `hex_rgb_to_ass()`.
  - Supports Vietnamese fonts via `fontsdir` escaped with `escape_ffmpeg_filter_path()`.
  - Supports Neon subtitle glow (`BorderStyle=1, Outline=3, Shadow=0, {\\blur6\\3c&H...&}`).
  - Executes real non-destructive `timeline_cuts` via FFmpeg `trim`/`atrim` + `setpts`/`asetpts`
    + `concat`, while remapping `.ass` subtitle cues and audio tracks to stay 100% in sync.
  - Supports automatic Audio Ducking via FFmpeg `sidechaincompress` when mixing dub audio with
    either retained original video audio (`original_volume > 0`) or separated BGM.
  - Uses `-c:v copy` fast path when no video filter/cut/transform is needed; otherwise encodes
    via probed hardware/LGPL encoder without ever hardcoding `libx264`.
"""

from __future__ import annotations

import importlib.util
import os
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from engine.contracts.plugin_base import (
    BasePlugin,
    HealthcheckResult,
    PluginMetadata,
)
from engine.contracts.schemas import RoiBox, Segment, TimelineCut
from engine.core.ffmpeg_utils import (
    build_atempo_chain,
    escape_ffmpeg_filter_path,
    run_ffmpeg,
)
from engine.core.hardware_probe import resolve_ffmpeg_binaries

PLUGIN_MANIFEST = {
    "class_name": "FFmpegRenderer",
    "metadata": {
        "plugin_id": "renderer.ffmpeg",
        "name": "FFmpeg Composer & ASS Renderer",
        "kind": "renderer",
        "version": "1.2.0",
        "code_license_spdx": "MIT",
        "weights_license_spdx": "N/A",
        "commercial_ok": True,
        "license_verified": False,
        "required_packages": [],
        "isolated_extension": None,
    },
}


# ---------------------------------------------------------------------------
# Pure Non-Destructive Timeline Cut & Segment Remapping Helpers
# ---------------------------------------------------------------------------


def compute_keep_intervals(
    duration_ms: int,
    timeline_cuts: list[TimelineCut] | None,
) -> list[tuple[int, int]]:
    """Compute sorted kept `(start_ms, end_ms)` intervals from `action=='cut'` ranges.

    All timestamps are strictly integer milliseconds. Overlapping or adjacent cut ranges
    are merged and clamped to `[0, duration_ms]`.
    """
    total_ms = max(0, int(duration_ms))
    if total_ms <= 0:
        return []
    if not timeline_cuts:
        return [(0, total_ms)]

    raw_cuts: list[tuple[int, int]] = []
    for cut in timeline_cuts:
        if cut.action != "cut":
            continue
        start = max(0, min(total_ms, int(cut.start_ms)))
        end = max(0, min(total_ms, int(cut.end_ms)))
        if end > start:
            raw_cuts.append((start, end))

    if not raw_cuts:
        return [(0, total_ms)]

    raw_cuts.sort(key=lambda pair: (pair[0], pair[1]))
    merged_cuts: list[tuple[int, int]] = []
    for start, end in raw_cuts:
        if merged_cuts and start <= merged_cuts[-1][1]:
            merged_cuts[-1] = (merged_cuts[-1][0], max(merged_cuts[-1][1], end))
        else:
            merged_cuts.append((start, end))

    keep: list[tuple[int, int]] = []
    cursor = 0
    for cut_start, cut_end in merged_cuts:
        if cut_start > cursor:
            keep.append((cursor, cut_start))
        cursor = max(cursor, cut_end)
    if cursor < total_ms:
        keep.append((cursor, total_ms))

    if not keep:
        raise ValueError(
            "timeline_cuts remove 100% of the source video duration; at least one kept range is required."
        )
    return keep


def has_effective_timeline_cuts(
    duration_ms: int,
    timeline_cuts: list[TimelineCut] | None,
) -> bool:
    """Return True if `timeline_cuts` actually remove any positive duration from the video."""
    total_ms = max(0, int(duration_ms))
    if total_ms <= 0 or not timeline_cuts:
        return False
    keep = compute_keep_intervals(total_ms, timeline_cuts)
    return keep != [(0, total_ms)]


def remap_segments_for_timeline_cuts(
    segments: list[Segment],
    keep_intervals: list[tuple[int, int]],
) -> list[Segment]:
    """Project segments onto compacted `keep_intervals`, dropping cut cues and shifting timestamps.

    Any segment fully inside a cut region is omitted. Any segment partially overlapping a kept
    interval is clipped to the kept interval and shifted by the cumulative duration of preceding
    kept intervals so `.ass` subtitles remain frame-accurate after FFmpeg `trim`/`concat`.
    """
    if not segments or not keep_intervals:
        return [seg.model_copy() for seg in segments]

    # Precompute compacted timeline start offset for each kept interval.
    interval_offsets: list[tuple[int, int, int]] = []
    cursor_ms = 0
    for keep_start, keep_end in keep_intervals:
        if keep_end <= keep_start:
            continue
        interval_offsets.append((keep_start, keep_end, cursor_ms))
        cursor_ms += keep_end - keep_start

    if not interval_offsets:
        return []

    remapped: list[Segment] = []
    used_ids: set[int] = set()
    next_fallback_id = max((seg.id for seg in segments), default=0) + 1

    for seg in segments:
        seg_start = int(seg.start_ms)
        seg_end = int(seg.end_ms)
        if seg_end <= seg_start:
            continue

        for keep_start, keep_end, out_offset in interval_offsets:
            overlap_start = max(seg_start, keep_start)
            overlap_end = min(seg_end, keep_end)
            if overlap_end <= overlap_start:
                continue

            new_start = out_offset + (overlap_start - keep_start)
            new_end = out_offset + (overlap_end - keep_start)
            if new_end <= new_start:
                continue

            seg_id = seg.id
            if seg_id in used_ids:
                seg_id = next_fallback_id
                next_fallback_id += 1
            used_ids.add(seg_id)

            remapped.append(
                seg.model_copy(
                    update={
                        "id": seg_id,
                        "start_ms": int(new_start),
                        "end_ms": int(new_end),
                    }
                )
            )

    remapped.sort(key=lambda item: (item.start_ms, item.end_ms, item.id))
    return remapped


# ---------------------------------------------------------------------------
# Pure FFmpeg Filtergraph Builder (Unit-Testable Without FFmpeg Binary)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ComposeFilterGraph:
    """Computed FFmpeg filtergraph wiring for video/audio composition."""

    filter_parts: tuple[str, ...]
    video_map: str
    audio_map: str
    needs_video_encode: bool
    keep_intervals: tuple[tuple[int, int], ...]
    ducking_applied: bool


def _format_sec(ms: int) -> str:
    """Format integer milliseconds into a concise FFmpeg seconds string."""
    return f"{ms / 1000.0:.3f}"


def _build_video_cut_filters(
    input_pad: str,
    keep_intervals: list[tuple[int, int]],
    out_label: str,
) -> list[str]:
    """Emit FFmpeg `trim` + `setpts=PTS-STARTPTS` (+ `concat`) filters for video."""
    if len(keep_intervals) == 1:
        start_ms, end_ms = keep_intervals[0]
        return [
            f"[{input_pad}]trim=start={_format_sec(start_ms)}:end={_format_sec(end_ms)},"
            f"setpts=PTS-STARTPTS[{out_label}]"
        ]

    parts: list[str] = []
    seg_labels: list[str] = []
    for idx, (start_ms, end_ms) in enumerate(keep_intervals):
        seg_label = f"vcut_{idx}"
        parts.append(
            f"[{input_pad}]trim=start={_format_sec(start_ms)}:end={_format_sec(end_ms)},"
            f"setpts=PTS-STARTPTS[{seg_label}]"
        )
        seg_labels.append(f"[{seg_label}]")
    parts.append(
        f"{''.join(seg_labels)}concat=n={len(keep_intervals)}:v=1:a=0[{out_label}]"
    )
    return parts


def _build_audio_cut_filters(
    input_pad: str,
    prefix: str,
    keep_intervals: list[tuple[int, int]],
    out_label: str,
) -> list[str]:
    """Emit FFmpeg `atrim` + `asetpts=PTS-STARTPTS` (+ `concat`) filters for audio."""
    if len(keep_intervals) == 1:
        start_ms, end_ms = keep_intervals[0]
        return [
            f"[{input_pad}]atrim=start={_format_sec(start_ms)}:end={_format_sec(end_ms)},"
            f"asetpts=PTS-STARTPTS[{out_label}]"
        ]

    parts: list[str] = []
    seg_labels: list[str] = []
    for idx, (start_ms, end_ms) in enumerate(keep_intervals):
        seg_label = f"{prefix}_{idx}"
        parts.append(
            f"[{input_pad}]atrim=start={_format_sec(start_ms)}:end={_format_sec(end_ms)},"
            f"asetpts=PTS-STARTPTS[{seg_label}]"
        )
        seg_labels.append(f"[{seg_label}]")
    parts.append(
        f"{''.join(seg_labels)}concat=n={len(keep_intervals)}:v=0:a=1[{out_label}]"
    )
    return parts


def build_compose_filtergraph(
    *,
    use_bgm: bool,
    bgm_idx: int | None,
    use_logo: bool,
    logo_idx: int | None,
    logo_box: RoiBox | None,
    use_ass: bool,
    ass_path: Path | None,
    fonts_dir: Path | None,
    mirror: bool,
    playback_speed: float,
    bgm_volume: float,
    dub_volume: float,
    original_volume: float = 0.0,
    has_source_audio: bool = True,
    audio_ducking: bool = False,
    ducking_threshold: float = 0.03,
    ducking_ratio: float = 6.0,
    ducking_attack_ms: float = 20.0,
    ducking_release_ms: float = 250.0,
    timeline_cuts: list[TimelineCut] | None = None,
    source_duration_ms: int | None = None,
) -> ComposeFilterGraph:
    """Build deterministic FFmpeg `-filter_complex` parts for video, timeline cuts, and audio."""
    speed = max(0.5, min(2.5, float(playback_speed)))
    speed_changed = abs(speed - 1.0) > 1e-3

    duration_ms = int(source_duration_ms or 0)
    if duration_ms <= 0 and timeline_cuts:
        cut_max = max((int(c.end_ms) for c in timeline_cuts if c.action == "cut"), default=0)
        duration_ms = cut_max

    keep_intervals: list[tuple[int, int]] = []
    apply_cuts = False
    if duration_ms > 0 and timeline_cuts:
        keep_intervals = compute_keep_intervals(duration_ms, timeline_cuts)
        apply_cuts = keep_intervals != [(0, duration_ms)]

    needs_video_encode = use_ass or mirror or speed_changed or use_logo or apply_cuts
    filter_parts: list[str] = []
    video_map = "0:v:0"

    if needs_video_encode:
        current_v = "0:v:0"
        if apply_cuts:
            filter_parts.extend(_build_video_cut_filters(current_v, keep_intervals, "vcut"))
            current_v = "vcut"

        v_chain: list[str] = []
        if mirror:
            v_chain.append("hflip")
        if use_ass and ass_path is not None:
            escaped_ass = escape_ffmpeg_filter_path(ass_path)
            if fonts_dir is not None and fonts_dir.is_dir():
                escaped_fonts = escape_ffmpeg_filter_path(fonts_dir)
                ass_filter = f"ass='{escaped_ass}':fontsdir='{escaped_fonts}'"
            else:
                ass_filter = f"ass='{escaped_ass}'"
            v_chain.append(ass_filter)
        if speed_changed:
            v_chain.append(f"setpts={1.0 / speed:.4f}*PTS")

        if v_chain:
            filter_parts.append(f"[{current_v}]{','.join(v_chain)}[vbase]")
            current_v = "vbase"

        if use_logo and logo_idx is not None and logo_box is not None:
            filter_parts.append(
                f"[{logo_idx}:v]scale={logo_box.w}:{logo_box.h}[vlogo];"
                f"[{current_v}][vlogo]overlay={logo_box.x}:{logo_box.y}[vout]"
            )
            video_map = "[vout]"
        else:
            video_map = f"[{current_v}]" if current_v != "0:v:0" else "0:v:0"

    # Audio chain: apply identical non-destructive cuts to dub, BGM, and/or retained source audio.
    dub_pad = "1:a:0"
    if apply_cuts:
        filter_parts.extend(_build_audio_cut_filters(dub_pad, "acut_dub", keep_intervals, "adub_cut"))
        dub_pad = "adub_cut"

    clamped_orig_vol = max(0.0, min(2.0, float(original_volume)))
    clamped_bgm_vol = max(0.0, min(2.0, float(bgm_volume)))
    clamped_dub_vol = max(0.0, min(2.0, float(dub_volume)))
    use_original_audio = (not use_bgm) and bool(has_source_audio) and (clamped_orig_vol > 1e-3)

    threshold = max(0.001, min(1.0, float(ducking_threshold)))
    ratio = max(1.0, min(20.0, float(ducking_ratio)))
    attack = max(0.01, min(2000.0, float(ducking_attack_ms)))
    release = max(0.01, min(9000.0, float(ducking_release_ms)))
    audio_tail = f",{build_atempo_chain(speed)}" if speed_changed else ""
    ducking_applied = False

    if use_bgm and bgm_idx is not None:
        bgm_pad = f"{bgm_idx}:a:0"
        if apply_cuts:
            filter_parts.extend(
                _build_audio_cut_filters(bgm_pad, "acut_bgm", keep_intervals, "abgm_cut")
            )
            bgm_pad = "abgm_cut"

        if audio_ducking:
            ducking_applied = True
            filter_parts.append(
                f"[{dub_pad}]volume={clamped_dub_vol:g},asplit=2[adub_mix][adub_sc];"
                f"[{bgm_pad}]volume={clamped_bgm_vol:g}[abgm_vol];"
                f"[abgm_vol][adub_sc]sidechaincompress="
                f"threshold={threshold:g}:ratio={ratio:g}:attack={attack:g}:release={release:g}"
                f"[abgm_duck];"
                f"[adub_mix][abgm_duck]amix=inputs=2:duration=first:dropout_transition=0:"
                f"normalize=0{audio_tail}[aout]"
            )
        else:
            filter_parts.append(
                f"[{dub_pad}]volume={clamped_dub_vol:g}[adub];"
                f"[{bgm_pad}]volume={clamped_bgm_vol:g}[abgm];"
                f"[adub][abgm]amix=inputs=2:duration=first:dropout_transition=0:"
                f"normalize=0{audio_tail}[aout]"
            )
        audio_map = "[aout]"
    elif use_original_audio:
        orig_pad = "0:a:0"
        if apply_cuts:
            filter_parts.extend(
                _build_audio_cut_filters(orig_pad, "acut_orig", keep_intervals, "aorig_cut")
            )
            orig_pad = "aorig_cut"

        if audio_ducking:
            ducking_applied = True
            filter_parts.append(
                f"[{dub_pad}]volume={clamped_dub_vol:g},asplit=2[adub_mix][adub_sc];"
                f"[{orig_pad}]volume={clamped_orig_vol:g}[aorig_vol];"
                f"[aorig_vol][adub_sc]sidechaincompress="
                f"threshold={threshold:g}:ratio={ratio:g}:attack={attack:g}:release={release:g}"
                f"[aorig_duck];"
                f"[adub_mix][aorig_duck]amix=inputs=2:duration=first:dropout_transition=0:"
                f"normalize=0{audio_tail}[aout]"
            )
        else:
            filter_parts.append(
                f"[{dub_pad}]volume={clamped_dub_vol:g}[adub];"
                f"[{orig_pad}]volume={clamped_orig_vol:g}[aorig];"
                f"[adub][aorig]amix=inputs=2:duration=first:dropout_transition=0:"
                f"normalize=0{audio_tail}[aout]"
            )
        audio_map = "[aout]"
    else:
        a_filters: list[str] = []
        if abs(clamped_dub_vol - 1.0) > 1e-3:
            a_filters.append(f"volume={clamped_dub_vol:g}")
        if speed_changed:
            a_filters.append(build_atempo_chain(speed))
        if a_filters:
            filter_parts.append(f"[{dub_pad}]{','.join(a_filters)}[aout]")
            audio_map = "[aout]"
        elif dub_pad != "1:a:0":
            audio_map = f"[{dub_pad}]"
        else:
            audio_map = "1:a:0"

    return ComposeFilterGraph(
        filter_parts=tuple(filter_parts),
        video_map=video_map,
        audio_map=audio_map,
        needs_video_encode=needs_video_encode,
        keep_intervals=tuple(keep_intervals),
        ducking_applied=ducking_applied,
    )


# ---------------------------------------------------------------------------
# ASS Subtitle Generation Helpers
# ---------------------------------------------------------------------------


def hex_rgb_to_ass(hex_rgb: str, alpha: float | int = 0) -> str:
    """Convert `#RRGGBB` and alpha (int 0..255 or float 0.0..1.0 transparency) to ASS `&HAABBGGRR`."""
    cleaned = hex_rgb.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Expected 6-digit RGB hex color, got '{hex_rgb}'.")
    r = int(cleaned[0:2], 16)
    g = int(cleaned[2:4], 16)
    b = int(cleaned[4:6], 16)
    if isinstance(alpha, float) and 0.0 <= alpha <= 1.0:
        a = int(round(alpha * 255.0))
    else:
        a = max(0, min(255, int(alpha)))
    return f"&H{a:02X}{b:02X}{g:02X}{r:02X}"


def opacity_to_ass_alpha(opacity: float) -> int:
    """Convert UI opacity (1.0=opaque, 0.0=transparent) to ASS alpha byte (0=opaque, 255=transparent)."""
    clamped = max(0.0, min(1.0, float(opacity)))
    return int(round((1.0 - clamped) * 255.0))


def format_ass_timestamp(ms: int) -> str:
    """Format integer milliseconds into ASS `H:MM:SS.cc` timestamp."""
    total_cs = max(0, int(round(ms / 10.0)))
    cs = total_cs % 100
    total_s = total_cs // 100
    secs = total_s % 60
    total_m = total_s // 60
    mins = total_m % 60
    hours = total_m // 60
    return f"{hours}:{mins:02d}:{secs:02d}.{cs:02d}"


def _escape_ass_text(text: str) -> str:
    """Escape line breaks and braces for ASS Dialogue text."""
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}").replace("\n", "\\N")


def generate_ass_subtitles(
    segments: list[Segment],
    output_ass: Path,
    *,
    video_width: int,
    video_height: int,
    font_name: str = "Be Vietnam Pro",
    font_size: int | None = None,
    primary_hex: str = "#FFFFFF",
    outline_hex: str = "#000000",
    back_hex: str = "#000000",
    opacity: float = 1.0,
    neon: bool = False,
    neon_hex: str = "#00F0FF",
    margin_v: int | None = None,
) -> Path:
    """Write a UTF-8 `.ass` subtitle script scaled to `PlayResX`/`PlayResY`."""
    play_res_x = max(16, int(video_width))
    play_res_y = max(16, int(video_height))
    resolved_font_size = font_size or max(20, int(round(play_res_y * 0.042)))
    resolved_margin_v = margin_v if margin_v is not None else max(24, int(round(play_res_y * 0.06)))

    primary_alpha = opacity_to_ass_alpha(opacity)
    back_alpha = min(255, max(128, primary_alpha + 96))
    outline_width = 3.0 if neon else 2.2
    shadow_depth = 0.0 if neon else 1.0
    effective_outline_hex = neon_hex if neon else outline_hex
    neon_ass_color = hex_rgb_to_ass(neon_hex, alpha=primary_alpha)

    output_ass.parent.mkdir(parents=True, exist_ok=True)

    if importlib.util.find_spec("pysubs2") is not None:
        import pysubs2

        subs = pysubs2.SSAFile()
        subs.info["PlayResX"] = str(play_res_x)
        subs.info["PlayResY"] = str(play_res_y)
        subs.info["ScaledBorderAndShadow"] = "yes"
        subs.info["WrapStyle"] = "0"

        def _hex_to_pysubs_color(hex_str: str, alpha: int = 0) -> Any:
            cleaned = hex_str.strip().lstrip("#")
            return pysubs2.Color(
                r=int(cleaned[0:2], 16),
                g=int(cleaned[2:4], 16),
                b=int(cleaned[4:6], 16),
                a=max(0, min(255, alpha)),
            )

        style = pysubs2.SSAStyle(
            fontname=font_name,
            fontsize=float(resolved_font_size),
            primarycolor=_hex_to_pysubs_color(primary_hex, primary_alpha),
            outlinecolor=_hex_to_pysubs_color(effective_outline_hex, primary_alpha),
            backcolor=_hex_to_pysubs_color(back_hex, back_alpha),
            bold=True,
            borderstyle=1,
            outline=outline_width,
            shadow=shadow_depth,
            alignment=2,
            marginl=36,
            marginr=36,
            marginv=resolved_margin_v,
        )
        subs.styles["Default"] = style

        for seg in segments:
            line_text = (seg.tgt or seg.src).strip()
            if not line_text:
                continue
            ass_line = _escape_ass_text(line_text)
            if neon:
                ass_line = f"{{\\blur6\\3c{neon_ass_color}&}}{ass_line}"
            subs.events.append(
                pysubs2.SSAEvent(
                    start=seg.start_ms,
                    end=seg.end_ms,
                    style="Default",
                    text=ass_line,
                )
            )
        subs.save(str(output_ass), encoding="utf-8")
        return output_ass

    primary_ass = hex_rgb_to_ass(primary_hex, alpha=primary_alpha)
    outline_ass = hex_rgb_to_ass(effective_outline_hex, alpha=primary_alpha)
    back_ass = hex_rgb_to_ass(back_hex, alpha=back_alpha)
    lines = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {play_res_x}",
        f"PlayResY: {play_res_y}",
        "ScaledBorderAndShadow: yes",
        "WrapStyle: 0",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding",
        f"Style: Default,{font_name},{resolved_font_size},{primary_ass},{primary_ass},"
        f"{outline_ass},{back_ass},-1,0,0,0,100,100,0,0,1,{outline_width:g},{shadow_depth:g},2,36,36,{resolved_margin_v},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    for seg in segments:
        line_text = (seg.tgt or seg.src).strip()
        if not line_text:
            continue
        ass_line = _escape_ass_text(line_text)
        if neon:
            ass_line = f"{{\\blur6\\3c{neon_ass_color}&}}{ass_line}"
        lines.append(
            f"Dialogue: 0,{format_ass_timestamp(seg.start_ms)},{format_ass_timestamp(seg.end_ms)},"
            f"Default,,0,0,0,,{ass_line}"
        )

    output_ass.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return output_ass


# ---------------------------------------------------------------------------
# FFmpeg Renderer Plugin
# ---------------------------------------------------------------------------


class FFmpegRenderer(BasePlugin):
    """Final video composer mixing dub/BGM/original audio, timeline cuts, and ASS subtitles."""

    metadata = PluginMetadata.model_validate(PLUGIN_MANIFEST["metadata"])

    def healthcheck(self) -> HealthcheckResult:
        """Verify FFmpeg binary is available."""
        ffmpeg_path, _ = resolve_ffmpeg_binaries()
        if ffmpeg_path is None:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail="FFmpeg binary not found in runtime/bin/ or system PATH.",
                missing_packages=[],
            )
        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail=f"FFmpeg composer ready ({ffmpeg_path}).",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Mark renderer loaded."""
        self._device = device
        self._loaded = True

    def unload(self) -> None:
        """Mark renderer unloaded."""
        self._loaded = False
        self._device = None

    def compose(
        self,
        video_path: Path,
        dub_wav_path: Path,
        output_mp4: Path,
        *,
        encoder: str,
        encoder_args: list[str],
        bgm_wav_path: Path | None = None,
        ass_path: Path | None = None,
        fonts_dir: Path | None = None,
        burn_subtitles: bool = True,
        mirror: bool = False,
        playback_speed: float = 1.0,
        logo_path: Path | None = None,
        logo_box: RoiBox | None = None,
        bgm_volume: float = 0.35,
        dub_volume: float = 1.0,
        original_volume: float = 0.0,
        has_source_audio: bool = True,
        audio_ducking: bool = False,
        ducking_threshold: float = 0.03,
        ducking_ratio: float = 6.0,
        ducking_attack_ms: float = 20.0,
        ducking_release_ms: float = 250.0,
        timeline_cuts: list[TimelineCut] | None = None,
        source_duration_ms: int | None = None,
        audio_bitrate: str = "192k",
        source_fps: float | None = None,
        ffmpeg_path: Path | None = None,
    ) -> Path:
        """Mux video with dub/BGM/original audio, timeline cuts, ducking, logo, and ASS."""
        output_mp4.parent.mkdir(parents=True, exist_ok=True)
        tmp_mp4 = output_mp4.parent / f".{output_mp4.stem}.{uuid.uuid4().hex}.tmp.mp4"

        speed = max(0.5, min(2.5, float(playback_speed)))
        speed_changed = abs(speed - 1.0) > 1e-3
        use_bgm = bgm_wav_path is not None and bgm_wav_path.is_file()
        use_ass = bool(burn_subtitles and ass_path is not None and ass_path.is_file())
        use_logo = bool(logo_path is not None and logo_path.is_file() and logo_box is not None)

        cmd: list[str] = ["-y", "-i", str(video_path), "-i", str(dub_wav_path)]
        next_input_idx = 2
        bgm_idx: int | None = None
        logo_idx: int | None = None
        if use_bgm:
            bgm_idx = next_input_idx
            cmd.extend(["-i", str(bgm_wav_path)])
            next_input_idx += 1
        if use_logo:
            logo_idx = next_input_idx
            cmd.extend(["-i", str(logo_path)])
            next_input_idx += 1

        graph = build_compose_filtergraph(
            use_bgm=use_bgm,
            bgm_idx=bgm_idx,
            use_logo=use_logo,
            logo_idx=logo_idx,
            logo_box=logo_box,
            use_ass=use_ass,
            ass_path=ass_path,
            fonts_dir=fonts_dir,
            mirror=mirror,
            playback_speed=speed,
            bgm_volume=bgm_volume,
            dub_volume=dub_volume,
            original_volume=original_volume,
            has_source_audio=has_source_audio,
            audio_ducking=audio_ducking,
            ducking_threshold=ducking_threshold,
            ducking_ratio=ducking_ratio,
            ducking_attack_ms=ducking_attack_ms,
            ducking_release_ms=ducking_release_ms,
            timeline_cuts=timeline_cuts,
            source_duration_ms=source_duration_ms,
        )

        if graph.filter_parts:
            cmd.extend(["-filter_complex", ";".join(graph.filter_parts)])

        cmd.extend(["-map", graph.video_map, "-map", graph.audio_map])

        if graph.needs_video_encode:
            cmd.extend(["-c:v", encoder, *encoder_args, "-pix_fmt", "yuv420p"])
            if (speed_changed or len(graph.keep_intervals) > 0) and source_fps and source_fps > 0:
                cmd.extend(["-fps_mode", "cfr", "-r", f"{source_fps:.3f}"])
        else:
            cmd.extend(["-c:v", "copy"])

        cmd.extend(
            [
                "-c:a",
                "aac",
                "-b:a",
                audio_bitrate,
                "-shortest",
                "-movflags",
                "+faststart",
                str(tmp_mp4),
            ]
        )

        try:
            run_ffmpeg(cmd, ffmpeg_path=ffmpeg_path)
            os.replace(tmp_mp4, output_mp4)
        except BaseException:
            if tmp_mp4.exists():
                try:
                    tmp_mp4.unlink()
                except OSError as cleanup_err:
                    _ = cleanup_err
            raise

        return output_mp4
