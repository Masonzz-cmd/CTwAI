"""Generate a deterministic 15-second portrait MP4 fixture video (720x1280, 30fps).

Follows Skill 06 section 2:
  - testsrc2=size=720x1280:rate=30:duration=15
  - 3 hardcoded subtitle lines at the bottom switching every 5 seconds via drawtext
    (with safe Windows font path escaping and timed drawbox fallback if libfreetype
    is absent from a minimal FFmpeg build)
  - sine=frequency=220 audio track
  - Encoder selected dynamically via hardware_probe.py (never hardcodes libx264)
"""

from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

from engine.contracts.schemas import Edition
from engine.core.ffmpeg_utils import escape_ffmpeg_filter_path
from engine.core.hardware_probe import probe_hardware


def _subprocess_kwargs(timeout: float = 60.0) -> dict:
    """Return Windows-safe subprocess.run arguments."""
    kwargs: dict = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kwargs


def _ffmpeg_has_drawtext(ffmpeg_path: str) -> bool:
    """Check whether the detected FFmpeg binary supports the drawtext filter."""
    result = subprocess.run(
        [ffmpeg_path, "-hide_banner", "-filters"],
        shell=False,
        **_subprocess_kwargs(timeout=10.0),
    )
    return result.returncode == 0 and " drawtext " in result.stdout


def _find_system_ttf_font() -> Path | None:
    """Locate a standard TrueType font on Windows or Linux for drawtext."""
    candidates: list[Path] = []
    if sys.platform == "win32":
        candidates.extend(
            [
                Path("C:/Windows/Fonts/arial.ttf"),
                Path("C:/Windows/Fonts/segoeui.ttf"),
                Path("C:/Windows/Fonts/tahoma.ttf"),
            ]
        )
    else:
        candidates.extend(
            [
                Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
                Path("/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf"),
            ]
        )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    return None


def _build_subtitle_video_filter(
    ffmpeg_path: str,
    width: int,
    height: int,
    duration_seconds: int,
) -> str:
    """Build bottom hardsub filter switching 3 lines every 5 seconds."""
    box_x = 40
    box_w = max(120, width - 80)
    box_h = 110
    box_y = max(0, height - 180)
    base_box = f"drawbox=x={box_x}:y={box_y}:w={box_w}:h={box_h}:color=black@0.78:t=fill"

    font_path = _find_system_ttf_font()
    if _ffmpeg_has_drawtext(ffmpeg_path) and font_path is not None:
        escaped_font = escape_ffmpeg_filter_path(font_path)
        segment_len = max(1, duration_seconds // 3)
        t1 = segment_len
        t2 = min(duration_seconds, segment_len * 2)
        lines = [
            (0, t1, "Line 1 - AutoDub Studio test subtitle"),
            (t1, t2, "Line 2 - Hardware encoder and ROI check"),
            (t2, duration_seconds, "Line 3 - Final 5s verification clip"),
        ]
        filters = [base_box]
        text_y = box_y + 36
        for start_s, end_s, caption in lines:
            filters.append(
                f"drawtext=fontfile='{escaped_font}':text='{caption}':"
                f"fontcolor=white:fontsize=28:x=(w-text_w)/2:y={text_y}:"
                f"enable='between(t,{start_s},{end_s})'"
            )
        return ",".join(filters)

    bar_w = max(80, width - 160)
    return (
        f"{base_box},"
        f"drawbox=x=80:y={box_y + 40}:w={bar_w}:h=28:color=white@0.95:t=fill"
    )


def generate_fixture_video(
    output_path: Path,
    *,
    duration_seconds: int = 15,
    width: int = 720,
    height: int = 1280,
    fps: int = 30,
    edition: Edition | None = None,
) -> Path:
    """Create a synthetic 720x1280 MP4 clip with 220Hz sine audio and 3 hardsub lines."""
    report = probe_hardware(edition=edition, verify_encoders=True, quality="fast")
    if report.ffmpeg_path is None:
        raise RuntimeError(
            "FFmpeg binary not found in runtime/bin/ or system PATH."
        )
    if report.selected_encoder is None:
        raise RuntimeError(
            f"No working H.264 encoder available for edition='{report.edition.value}'."
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    video_filter = _build_subtitle_video_filter(
        report.ffmpeg_path,
        width=width,
        height=height,
        duration_seconds=duration_seconds,
    )

    cmd = [
        report.ffmpeg_path,
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={width}x{height}:rate={fps}:duration={duration_seconds}",
        "-f",
        "lavfi",
        "-i",
        f"sine=frequency=220:sample_rate=44100:duration={duration_seconds}",
        "-vf",
        video_filter,
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        report.selected_encoder,
        *report.selected_encoder_args,
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-shortest",
        str(output_path),
    ]

    result = subprocess.run(cmd, shell=False, **_subprocess_kwargs(timeout=60.0))
    if result.returncode != 0:
        raise RuntimeError(
            f"FFmpeg fixture generation failed ({result.returncode}): {result.stderr.strip()}"
        )
    return output_path


def main() -> int:
    """CLI entry point for generating tests/fixtures/sample_15s.mp4."""
    parser = argparse.ArgumentParser(
        description="Generate deterministic 720x1280 15s AutoDub Studio fixture video."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("tests") / "fixtures" / "sample_15s.mp4",
        help="Destination MP4 file path.",
    )
    parser.add_argument(
        "--duration",
        type=int,
        default=15,
        help="Clip duration in integer seconds.",
    )
    args = parser.parse_args()
    created = generate_fixture_video(args.output, duration_seconds=args.duration)
    print(f"Created fixture video: {created.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
