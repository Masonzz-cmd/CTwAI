"""FFmpeg hardsub cleaner plugin supporting boxblur, delogo, drawbox, and pixelate.

Strictly implements Skill 01 section 3 guardrails:
  - `boxblur`: dynamic YUV420 chroma-safe radius `max(1, min(20, min(w, h) // 4 - 1))`.
  - `delogo`: edge-clamped so `x >= 1, y >= 1, x+w < W, y+h < H`.
  - `drawbox`: computes median RGB of a 4px border ring around each ROI (or solid black).
  - `pixelate`: downscale (`max(2, w // 16)` x `max(2, h // 16)`) and nearest-neighbor upscale.
  - Supports optional per-ROI `enable='between(t,start_s,end_s)'`.
  - Never hardcodes `libx264`; uses probed encoder and quality arguments.
"""

from __future__ import annotations

import os
import statistics
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from engine.contracts.plugin_base import (
    HardsubCleaner,
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
)
from engine.contracts.schemas import RoiBox
from engine.core.ffmpeg_utils import probe_media_info, run_ffmpeg
from engine.core.hardware_probe import resolve_ffmpeg_binaries

PLUGIN_MANIFEST = {
    "class_name": "FFmpegHardsubCleaner",
    "metadata": {
        "plugin_id": "inpaint.ffmpeg",
        "name": "FFmpeg Hardsub Cleaner (drawbox/boxblur/delogo/pixelate)",
        "kind": "hardsub_cleaner",
        "version": "1.0.0",
        "code_license_spdx": "MIT",
        "weights_license_spdx": "N/A",
        "commercial_ok": True,
        "license_verified": False,
        "required_packages": [],
        "isolated_extension": None,
    },
}


def compute_boxblur_radius(w: int, h: int) -> int:
    """Compute YUV420 chroma-plane safe FFmpeg boxblur radius for an ROI (Skill 01)."""
    return max(1, min(20, min(w, h) // 4 - 1))


def clamp_roi_to_frame(
    roi: RoiBox,
    frame_w: int,
    frame_h: int,
) -> tuple[int, int, int, int]:
    """Clamp ROI coordinates safely inside [0, frame_w) x [0, frame_h) with even-safe sizes."""
    x = max(0, min(roi.x, max(0, frame_w - 4)))
    y = max(0, min(roi.y, max(0, frame_h - 4)))
    w = max(4, min(roi.w, frame_w - x))
    h = max(4, min(roi.h, frame_h - y))
    return x, y, w, h


def clamp_delogo_box(
    x: int,
    y: int,
    w: int,
    h: int,
    frame_w: int,
    frame_h: int,
) -> tuple[int, int, int, int]:
    """Clamp FFmpeg `delogo` rectangle strictly away from 1px video edges."""
    cx = max(1, min(x, max(1, frame_w - 4)))
    cy = max(1, min(y, max(1, frame_h - 4)))
    cw = max(2, min(w, frame_w - cx - 1))
    ch = max(2, min(h, frame_h - cy - 1))
    return cx, cy, cw, ch


def _enable_expr(roi: RoiBox) -> str:
    """Return optional FFmpeg timeline enable expression for a timed ROI."""
    if roi.start_ms is not None and roi.end_ms is not None:
        start_s = roi.start_ms / 1000.0
        end_s = roi.end_ms / 1000.0
        return f":enable='between(t,{start_s:.3f},{end_s:.3f})'"
    return ""


def sample_border_median_hex(
    input_video: Path,
    roi: RoiBox,
    frame_w: int,
    frame_h: int,
    *,
    border_px: int = 4,
    ffmpeg_path: Path | None = None,
) -> str:
    """Sample median RGB color from a 4px border ring around ROI using FFmpeg RGB24 pipe.

    Uses only Python stdlib (`statistics.median`) so zero OpenCV/NumPy install is required.
    """
    resolved_ffmpeg = ffmpeg_path or resolve_ffmpeg_binaries()[0]
    if resolved_ffmpeg is None or frame_w <= 0 or frame_h <= 0:
        return "0x000000"

    x, y, w, h = clamp_roi_to_frame(roi, frame_w, frame_h)
    bx0 = max(0, x - border_px)
    by0 = max(0, y - border_px)
    bx1 = min(frame_w, x + w + border_px)
    by1 = min(frame_h, y + h + border_px)
    crop_w = max(2, bx1 - bx0)
    crop_h = max(2, by1 - by0)

    seek_s = (roi.start_ms / 1000.0) if roi.start_ms is not None else 0.5
    cmd = [
        str(resolved_ffmpeg),
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{seek_s:.3f}",
        "-i",
        str(input_video),
        "-frames:v",
        "1",
        "-vf",
        f"crop={crop_w}:{crop_h}:{bx0}:{by0}",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-",
    ]
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "timeout": 15.0,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    try:
        res = subprocess.run(cmd, shell=False, **kwargs)
    except Exception:
        return "0x000000"

    raw = res.stdout
    expected_bytes = crop_w * crop_h * 3
    if res.returncode != 0 or len(raw) < expected_bytes:
        return "0x000000"

    inner_x0 = x - bx0
    inner_y0 = y - by0
    inner_x1 = inner_x0 + w
    inner_y1 = inner_y0 + h

    reds: list[int] = []
    greens: list[int] = []
    blues: list[int] = []

    for row in range(crop_h):
        row_offset = row * crop_w * 3
        for col in range(crop_w):
            in_inner = inner_x0 <= col < inner_x1 and inner_y0 <= row < inner_y1
            if in_inner:
                continue
            idx = row_offset + col * 3
            reds.append(raw[idx])
            greens.append(raw[idx + 1])
            blues.append(raw[idx + 2])

    if not reds:
        return "0x000000"

    r_med = int(round(statistics.median(reds)))
    g_med = int(round(statistics.median(greens)))
    b_med = int(round(statistics.median(blues)))
    return f"0x{r_med:02X}{g_med:02X}{b_med:02X}"


def build_clean_filter_complex(
    roi_boxes: list[RoiBox],
    frame_w: int,
    frame_h: int,
    *,
    method: str = "boxblur",
    border_colors: list[str] | None = None,
) -> tuple[str, str]:
    """Build FFmpeg `-filter_complex` string and final video output label."""
    normalized_method = method.strip().lower()
    if normalized_method not in {"boxblur", "delogo", "drawbox", "pixelate"}:
        raise ValueError(
            f"Unsupported FFmpeg clean method '{method}'. "
            "Expected one of: boxblur, delogo, drawbox, pixelate."
        )

    filters: list[str] = []
    current_label = "0:v"

    for idx, roi in enumerate(roi_boxes):
        x, y, w, h = clamp_roi_to_frame(roi, frame_w, frame_h)
        enable = _enable_expr(roi)
        next_label = f"v{idx + 1}"

        if normalized_method == "boxblur":
            radius = compute_boxblur_radius(w, h)
            roi_label = f"roi{idx}"
            base_label = f"base{idx}"
            blur_label = f"blur{idx}"
            filters.append(f"[{current_label}]split=2[{base_label}][{roi_label}]")
            filters.append(
                f"[{roi_label}]crop={w}:{h}:{x}:{y},boxblur={radius}:2[{blur_label}]"
            )
            filters.append(
                f"[{base_label}][{blur_label}]overlay={x}:{y}{enable}[{next_label}]"
            )
        elif normalized_method == "pixelate":
            pw = max(2, w // 16)
            ph = max(2, h // 16)
            roi_label = f"roi{idx}"
            base_label = f"base{idx}"
            pix_label = f"pix{idx}"
            filters.append(f"[{current_label}]split=2[{base_label}][{roi_label}]")
            filters.append(
                f"[{roi_label}]crop={w}:{h}:{x}:{y},"
                f"scale={pw}:{ph}:flags=area,"
                f"scale={w}:{h}:flags=neighbor[{pix_label}]"
            )
            filters.append(
                f"[{base_label}][{pix_label}]overlay={x}:{y}{enable}[{next_label}]"
            )
        elif normalized_method == "delogo":
            dx, dy, dw, dh = clamp_delogo_box(x, y, w, h, frame_w, frame_h)
            filters.append(
                f"[{current_label}]delogo=x={dx}:y={dy}:w={dw}:h={dh}:show=0{enable}[{next_label}]"
            )
        else:
            color = (
                border_colors[idx]
                if border_colors is not None and idx < len(border_colors)
                else "0x000000"
            )
            filters.append(
                f"[{current_label}]drawbox=x={x}:y={y}:w={w}:h={h}:color={color}@1.0:t=fill{enable}[{next_label}]"
            )

        current_label = next_label

    return ";".join(filters), current_label


class FFmpegHardsubCleaner(HardsubCleaner):
    """Hardsub cleaner executing safe FFmpeg filter graphs via shell=False subprocess."""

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
            detail=f"FFmpeg hardsub cleaner ready ({ffmpeg_path}).",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Mark FFmpeg cleaner loaded."""
        self._device = device
        self._loaded = True

    def unload(self) -> None:
        """Mark FFmpeg cleaner unloaded."""
        self._loaded = False
        self._device = None

    def clean(
        self,
        input_video: Path,
        output_video: Path,
        roi_boxes: list[RoiBox],
        *,
        encoder: str,
        encoder_args: list[str],
        options: dict[str, Any] | None = None,
    ) -> Path:
        """Apply hardsub cleaning across roi_boxes and write atomically to output_video."""
        opts = options or {}
        method = str(opts.get("method", "boxblur")).strip().lower()
        black_box = bool(opts.get("black_box", False))
        ffmpeg_path = opts.get("ffmpeg_path")

        if not roi_boxes:
            return input_video

        media_info = probe_media_info(input_video)
        frame_w = int(media_info.get("width", 0))
        frame_h = int(media_info.get("height", 0))
        if frame_w <= 0 or frame_h <= 0:
            raise ValueError(f"Could not determine video dimensions for '{input_video}'.")

        border_colors: list[str] | None = None
        if method == "drawbox":
            if black_box:
                border_colors = ["0x000000" for _ in roi_boxes]
            else:
                border_colors = [
                    sample_border_median_hex(
                        input_video,
                        roi,
                        frame_w,
                        frame_h,
                        ffmpeg_path=Path(ffmpeg_path) if ffmpeg_path else None,
                    )
                    for roi in roi_boxes
                ]

        filter_complex, out_label = build_clean_filter_complex(
            roi_boxes,
            frame_w,
            frame_h,
            method=method,
            border_colors=border_colors,
        )

        output_video.parent.mkdir(parents=True, exist_ok=True)
        tmp_video = output_video.parent / f".{output_video.stem}.{uuid.uuid4().hex}.tmp.mp4"

        cmd = [
            "-y",
            "-i",
            str(input_video),
            "-filter_complex",
            filter_complex,
            "-map",
            f"[{out_label}]",
            "-map",
            "0:a?",
            "-c:v",
            encoder,
            *encoder_args,
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(tmp_video),
        ]

        try:
            run_ffmpeg(cmd, ffmpeg_path=ffmpeg_path)
            os.replace(tmp_video, output_video)
        except BaseException:
            if tmp_video.exists():
                try:
                    tmp_video.unlink()
                except OSError as cleanup_err:
                    _ = cleanup_err
            raise

        return output_video
