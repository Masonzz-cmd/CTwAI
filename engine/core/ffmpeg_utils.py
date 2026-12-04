"""Windows-safe FFmpeg/FFprobe wrapper, path escaping, atempo chaining, and WAV normalization.

All subprocess calls strictly use argument lists with `shell=False`, UTF-8
decoding, and `CREATE_NO_WINDOW` on Windows. Never hardcodes `libx264`.
"""

from __future__ import annotations

import json
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any, Literal

from engine.core.hardware_probe import (
    get_encoder_quality_args,
    resolve_ffmpeg_binaries,
)

AUDIO_SR: int = 24000


class FFmpegError(RuntimeError):
    """Raised when an FFmpeg or FFprobe subprocess exits with a non-zero status."""


def _subprocess_kwargs(timeout: float = 300.0) -> dict[str, Any]:
    """Return safe subprocess keyword arguments for Windows and POSIX."""
    kwargs: dict[str, Any] = {
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": timeout,
    }
    if sys.platform == "win32":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return kwargs


_FFMPEG_FILTER_ESCAPE_CHARS: tuple[str, ...] = (":", "'", "[", "]", ",", ";", "#", "(", ")")


def escape_ffmpeg_filter_path(path: Path | str) -> str:
    """Escape a filesystem path for FFmpeg `ass='...'` / `fontsdir='...'` options on Windows/POSIX.

    Converts Windows backslashes (`\\`) to forward slashes (`/`), then escapes
    filtergraph / option delimiter characters (`:`, `'`, `[`, `]`, `,`, `;`, `#`, `(`, `)`)
    so paths like `C:\\Users\\Test\\Thư mục (mới) #1\\sub.ass` pass safely through
    FFmpeg's filtergraph parser on Windows 10/11.
    """
    if isinstance(path, str):
        raw = path.strip()
        if len(raw) >= 2 and raw[1] == ":" and raw[0].isalpha():
            posix = raw.replace("\\", "/")
        else:
            posix = Path(raw).resolve().as_posix()
    else:
        raw_str = str(path)
        if len(raw_str) >= 2 and raw_str[1] == ":" and raw_str[0].isalpha():
            posix = raw_str.replace("\\", "/")
        else:
            posix = path.resolve().as_posix()

    escaped = posix.replace("\\", "/")
    for char in _FFMPEG_FILTER_ESCAPE_CHARS:
        escaped = escaped.replace(char, f"\\{char}")
    return escaped


def build_atempo_chain(speed: float) -> str:
    """Build a valid FFmpeg atempo filter chain for any positive playback speed.

    FFmpeg's `atempo` accepts [0.5, 2.0]. Values outside this range are
    decomposed into chained filters (e.g. 2.4 -> 'atempo=2.0,atempo=1.2').
    """
    if speed <= 0.0:
        raise ValueError(f"atempo speed must be > 0, got {speed}")

    factors: list[float] = []
    remaining = float(speed)

    while remaining > 2.0:
        factors.append(2.0)
        remaining /= 2.0

    while remaining < 0.5:
        factors.append(0.5)
        remaining /= 0.5

    factors.append(remaining)
    formatted = [f"atempo={round(factor, 4):g}" for factor in factors]
    return ",".join(formatted)


def get_video_encode_args(
    encoder: str,
    quality: Literal["fast", "balanced", "quality"] = "balanced",
) -> list[str]:
    """Return full `-c:v <encoder>` plus encoder-specific quality flags."""
    return ["-c:v", encoder, *get_encoder_quality_args(encoder, quality=quality)]


def run_ffmpeg(
    args: list[str],
    *,
    ffmpeg_path: Path | str | None = None,
    timeout: float = 300.0,
) -> subprocess.CompletedProcess[str]:
    """Invoke FFmpeg with shell=False and raise FFmpegError on non-zero returncode."""
    resolved_ffmpeg = (
        Path(ffmpeg_path)
        if ffmpeg_path is not None
        else resolve_ffmpeg_binaries()[0]
    )
    if resolved_ffmpeg is None:
        raise FFmpegError("FFmpeg binary not found in runtime/bin/ or system PATH.")

    cmd = [str(resolved_ffmpeg), "-hide_banner", "-loglevel", "error", *args]
    result = subprocess.run(cmd, shell=False, **_subprocess_kwargs(timeout=timeout))
    if result.returncode != 0:
        stderr_tail = result.stderr.strip()[-1200:]
        raise FFmpegError(
            f"FFmpeg failed (exit {result.returncode}): {stderr_tail}"
        )
    return result


def run_ffprobe_json(
    media_path: Path,
    *,
    ffprobe_path: Path | str | None = None,
    timeout: float = 30.0,
) -> dict[str, Any]:
    """Run ffprobe on media_path and return parsed format/streams JSON."""
    resolved_ffprobe = (
        Path(ffprobe_path)
        if ffprobe_path is not None
        else resolve_ffmpeg_binaries()[1]
    )
    if resolved_ffprobe is None:
        raise FFmpegError("FFprobe binary not found in runtime/bin/ or system PATH.")

    cmd = [
        str(resolved_ffprobe),
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-of",
        "json",
        str(media_path),
    ]
    result = subprocess.run(cmd, shell=False, **_subprocess_kwargs(timeout=timeout))
    if result.returncode != 0:
        raise FFmpegError(
            f"FFprobe failed for '{media_path}' (exit {result.returncode}): {result.stderr.strip()}"
        )
    return json.loads(result.stdout)


def _parse_fps(rate_str: str | None) -> float:
    """Parse an FFprobe rational frame rate like '30000/1001' into float FPS."""
    if not rate_str or rate_str == "0/0":
        return 30.0
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        try:
            num = float(num_s)
            den = float(den_s)
            return round(num / den, 4) if den > 0 else 30.0
        except ValueError:
            return 30.0
    try:
        return round(float(rate_str), 4)
    except ValueError:
        return 30.0


def probe_media_info(
    media_path: Path,
    *,
    ffprobe_path: Path | str | None = None,
) -> dict[str, Any]:
    """Return normalized video/audio metadata with integer millisecond duration."""
    data = run_ffprobe_json(media_path, ffprobe_path=ffprobe_path)
    streams = data.get("streams", [])
    fmt = data.get("format", {})

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration_s_raw = fmt.get("duration") or (
        video_stream.get("duration") if video_stream else None
    )
    duration_ms = (
        max(1, int(round(float(duration_s_raw) * 1000.0)))
        if duration_s_raw is not None
        else 0
    )

    return {
        "width": int(video_stream["width"]) if video_stream and "width" in video_stream else 0,
        "height": int(video_stream["height"]) if video_stream and "height" in video_stream else 0,
        "fps": _parse_fps(
            video_stream.get("r_frame_rate") or video_stream.get("avg_frame_rate")
            if video_stream
            else None
        ),
        "duration_ms": duration_ms,
        "has_video": video_stream is not None,
        "has_audio": audio_stream is not None,
        "video_codec": video_stream.get("codec_name") if video_stream else None,
        "audio_codec": audio_stream.get("codec_name") if audio_stream else None,
    }


def measure_wav_duration_ms(wav_path: Path) -> int:
    """Measure exact WAV duration in integer milliseconds using Python stdlib wave."""
    with wave.open(str(wav_path), "rb") as wf:
        frames = wf.getnframes()
        rate = wf.getframerate()
        if rate <= 0:
            return 0
        return int(round((frames * 1000.0) / rate))


def extract_audio_wav(
    media_path: Path,
    output_wav: Path,
    *,
    sample_rate: int = AUDIO_SR,
    ffmpeg_path: Path | str | None = None,
) -> Path:
    """Extract mono PCM16 WAV from media_path (or create silence if video has no audio)."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    run_ffmpeg(
        [
            "-y",
            "-i",
            str(media_path),
            "-vn",
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-c:a",
            "pcm_s16le",
            str(output_wav),
        ],
        ffmpeg_path=ffmpeg_path,
    )
    return output_wav


def normalize_tts_wav(
    input_audio: Path,
    output_wav: Path,
    *,
    sample_rate: int = AUDIO_SR,
    loudnorm_i: float = -16.0,
    silence_threshold_db: float = -42.0,
    pad_ms: int = 30,
    trim_silence: bool = True,
    ffmpeg_path: Path | str | None = None,
) -> int:
    """Normalize any TTS clip into PCM16 mono WAV at AUDIO_SR with silence trim and loudnorm.

    Per Skill 02 section 2:
      1. Trims leading/trailing silence at -42dB while preserving 30ms padding.
      2. Normalizes loudness to -16 LUFS and converts to mono PCM16 at AUDIO_SR.
      3. Falls back to loudnorm-only if silence removal strips a very quiet clip empty.
    Returns measured duration in integer milliseconds.
    """
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    pad_s = round(max(0, pad_ms) / 1000.0, 4)

    loudnorm_filter = f"loudnorm=I={loudnorm_i}:TP=-1.5:LRA=11"
    if trim_silence:
        trim_filter = (
            f"silenceremove=start_periods=1:start_duration=0:start_threshold={silence_threshold_db}dB,"
            f"areverse,"
            f"silenceremove=start_periods=1:start_duration=0:start_threshold={silence_threshold_db}dB,"
            f"areverse,"
            f"adelay={pad_ms}:all=1,"
            f"apad=pad_dur={pad_s},"
            f"{loudnorm_filter}"
        )
        run_ffmpeg(
            [
                "-y",
                "-i",
                str(input_audio),
                "-af",
                trim_filter,
                "-ac",
                "1",
                "-ar",
                str(sample_rate),
                "-c:a",
                "pcm_s16le",
                str(output_wav),
            ],
            ffmpeg_path=ffmpeg_path,
        )
        duration_ms = measure_wav_duration_ms(output_wav)
        if duration_ms > max(pad_ms * 2, 40):
            return duration_ms

    run_ffmpeg(
        [
            "-y",
            "-i",
            str(input_audio),
            "-af",
            loudnorm_filter,
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-c:a",
            "pcm_s16le",
            str(output_wav),
        ],
        ffmpeg_path=ffmpeg_path,
    )
    return measure_wav_duration_ms(output_wav)


def apply_atempo_wav(
    input_wav: Path,
    output_wav: Path,
    speed: float,
    *,
    sample_rate: int = AUDIO_SR,
    ffmpeg_path: Path | str | None = None,
) -> int:
    """Time-stretch a mono PCM16 WAV with build_atempo_chain and return new duration in ms."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    chain = build_atempo_chain(speed)
    run_ffmpeg(
        [
            "-y",
            "-i",
            str(input_wav),
            "-af",
            chain,
            "-ac",
            "1",
            "-ar",
            str(sample_rate),
            "-c:a",
            "pcm_s16le",
            str(output_wav),
        ],
        ffmpeg_path=ffmpeg_path,
    )
    return measure_wav_duration_ms(output_wav)
