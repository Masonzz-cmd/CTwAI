"""Windows-safe hardware, GPU VRAM, FFmpeg, and H.264 encoder prober.

Never hardcodes libx264. Commercial edition restricts encoder selection to
hardware encoders (h264_nvenc, h264_qsv, h264_amf) and LGPL-compatible
libopenh264.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Literal

from engine.contracts.schemas import (
    Edition,
    GpuInfo,
    HardwareEncoderInfo,
    HardwareReport,
)
from engine.core.config import get_edition, recommend_profile_name

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_RUNTIME_BIN_DIR = REPO_ROOT / "runtime" / "bin"

COMMERCIAL_ENCODER_PRIORITY: tuple[str, ...] = (
    "h264_nvenc",
    "h264_qsv",
    "h264_amf",
    "libopenh264",
)
PERSONAL_ENCODER_PRIORITY: tuple[str, ...] = (
    "h264_nvenc",
    "h264_qsv",
    "h264_amf",
    "libopenh264",
    "libx264",
)

HARDWARE_ENCODERS: frozenset[str] = frozenset(
    {"h264_nvenc", "h264_qsv", "h264_amf"}
)
GPL_ENCODERS: frozenset[str] = frozenset({"libx264", "libx265"})


def _subprocess_kwargs(timeout: float = 10.0) -> dict:
    """Return safe subprocess.run keyword arguments for Windows and POSIX."""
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


def _run_command(args: list[str], timeout: float = 10.0) -> subprocess.CompletedProcess[str] | None:
    """Execute a command list with shell=False, returning None on OS or timeout failure."""
    try:
        return subprocess.run(args, shell=False, **_subprocess_kwargs(timeout=timeout))
    except (FileNotFoundError, PermissionError, OSError, subprocess.TimeoutExpired):
        return None


def resolve_ffmpeg_binaries(
    runtime_bin_dir: Path | None = None,
) -> tuple[Path | None, Path | None]:
    """Locate ffmpeg and ffprobe, preferring runtime/bin/ before system PATH."""
    bin_dir = runtime_bin_dir or DEFAULT_RUNTIME_BIN_DIR
    exe_suffix = ".exe" if sys.platform == "win32" else ""

    def _find_one(tool: str) -> Path | None:
        local_candidate = bin_dir / f"{tool}{exe_suffix}"
        if local_candidate.is_file():
            return local_candidate.resolve()
        if exe_suffix:
            fallback_candidate = bin_dir / tool
            if fallback_candidate.is_file():
                return fallback_candidate.resolve()
        from_path = shutil.which(tool)
        return Path(from_path).resolve() if from_path else None

    return _find_one("ffmpeg"), _find_one("ffprobe")


def inspect_ffmpeg_banner(ffmpeg_path: Path) -> tuple[str | None, bool]:
    """Read FFmpeg version banner and detect whether the binary was built with --enable-gpl."""
    result = _run_command([str(ffmpeg_path), "-version"], timeout=8.0)
    if result is None or result.returncode != 0:
        return None, False
    lines = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    version_line = lines[0] if lines else None
    is_gpl = "--enable-gpl" in result.stdout
    return version_line, is_gpl


def list_ffmpeg_encoders(ffmpeg_path: Path) -> set[str]:
    """Return the set of video encoder names listed by `ffmpeg -hide_banner -encoders`."""
    result = _run_command(
        [str(ffmpeg_path), "-hide_banner", "-encoders"],
        timeout=10.0,
    )
    if result is None or result.returncode != 0:
        return set()
    encoders: set[str] = set()
    pattern = re.compile(r"^\s*[A-Z\.]{6}\s+([a-zA-Z0-9_]+)\s+")
    for line in result.stdout.splitlines():
        match = pattern.match(line)
        if match:
            encoders.add(match.group(1))
    return encoders


def verify_encoder_works(ffmpeg_path: Path, encoder: str) -> bool:
    """Run a 1-frame synthetic null encode to confirm an encoder actually initializes."""
    args = [
        str(ffmpeg_path),
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "lavfi",
        "-i",
        "color=c=black:s=256x256:r=25:d=0.04",
        "-frames:v",
        "1",
        "-pix_fmt",
        "yuv420p",
        "-c:v",
        encoder,
        *get_encoder_quality_args(encoder, quality="fast"),
        "-f",
        "null",
        "-",
    ]
    result = _run_command(args, timeout=12.0)
    return result is not None and result.returncode == 0


def get_encoder_quality_args(
    encoder: str,
    quality: Literal["fast", "balanced", "quality"] = "balanced",
) -> list[str]:
    """Return encoder-specific rate-control flags without hardcoding libx264 flags."""
    if encoder == "h264_nvenc":
        preset_map = {"fast": "p3", "balanced": "p4", "quality": "p6"}
        cq_map = {"fast": "24", "balanced": "21", "quality": "18"}
        return [
            "-preset",
            preset_map[quality],
            "-rc",
            "vbr",
            "-cq",
            cq_map[quality],
            "-b:v",
            "0",
        ]
    if encoder == "h264_qsv":
        gq_map = {"fast": "25", "balanced": "22", "quality": "19"}
        preset_map = {"fast": "veryfast", "balanced": "medium", "quality": "veryslow"}
        return [
            "-preset",
            preset_map[quality],
            "-global_quality",
            gq_map[quality],
        ]
    if encoder == "h264_amf":
        usage_map = {"fast": "speed", "balanced": "balanced", "quality": "quality"}
        qp_map = {"fast": "24", "balanced": "21", "quality": "18"}
        return [
            "-quality",
            usage_map[quality],
            "-rc",
            "cqp",
            "-qp_i",
            qp_map[quality],
            "-qp_p",
            qp_map[quality],
        ]
    if encoder == "libopenh264":
        bitrate_map = {"fast": "3500k", "balanced": "5000k", "quality": "8000k"}
        return ["-b:v", bitrate_map[quality]]
    if encoder == "libx264":
        preset_map = {"fast": "veryfast", "balanced": "medium", "quality": "slow"}
        crf_map = {"fast": "23", "balanced": "20", "quality": "18"}
        return ["-preset", preset_map[quality], "-crf", crf_map[quality]]
    raise ValueError(f"Unsupported encoder '{encoder}' for quality argument mapping.")


def detect_gpus() -> list[GpuInfo]:
    """Detect installed GPUs and VRAM via nvidia-smi (and Windows CIM fallback)."""
    gpus: list[GpuInfo] = []
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        result = _run_command(
            [
                nvidia_smi,
                "--query-gpu=name,memory.total",
                "--format=csv,noheader,nounits",
            ],
            timeout=6.0,
        )
        if result is not None and result.returncode == 0:
            for line in result.stdout.splitlines():
                parts = [part.strip() for part in line.split(",")]
                if len(parts) >= 2 and parts[0]:
                    vram_mb = int(float(parts[1])) if parts[1].replace(".", "", 1).isdigit() else None
                    gpus.append(GpuInfo(name=parts[0], vendor="nvidia", vram_mb=vram_mb))

    if not gpus and sys.platform == "win32":
        ps_cmd = [
            "powershell",
            "-NoProfile",
            "-Command",
            "Get-CimInstance Win32_VideoController | Select-Object Name,AdapterRAM | ConvertTo-Json -Compress",
        ]
        result = _run_command(ps_cmd, timeout=8.0)
        if result is not None and result.returncode == 0 and result.stdout.strip():
            try:
                parsed = json.loads(result.stdout)
                items = parsed if isinstance(parsed, list) else [parsed]
                for item in items:
                    name = str(item.get("Name") or "").strip()
                    if not name:
                        continue
                    ram_bytes = item.get("AdapterRAM")
                    vram_mb = (
                        int(ram_bytes) // (1024 * 1024)
                        if isinstance(ram_bytes, (int, float)) and ram_bytes > 0
                        else None
                    )
                    lowered = name.lower()
                    if "nvidia" in lowered:
                        vendor = "nvidia"
                    elif "amd" in lowered or "radeon" in lowered:
                        vendor = "amd"
                    elif "intel" in lowered:
                        vendor = "intel"
                    else:
                        vendor = "unknown"
                    gpus.append(GpuInfo(name=name, vendor=vendor, vram_mb=vram_mb))
            except (ValueError, TypeError):
                return gpus
    return gpus


def probe_hardware(
    *,
    edition: Edition | None = None,
    runtime_bin_dir: Path | None = None,
    verify_encoders: bool = True,
    quality: Literal["fast", "balanced", "quality"] = "balanced",
) -> HardwareReport:
    """Probe FFmpeg binaries, GPU VRAM, compliant H.264 encoders, and recommended profile."""
    active_edition = edition if edition is not None else get_edition()
    ffmpeg_path, ffprobe_path = resolve_ffmpeg_binaries(runtime_bin_dir=runtime_bin_dir)
    gpus = detect_gpus()

    vram_values = [gpu.vram_gb for gpu in gpus if gpu.vram_gb is not None]
    max_vram_gb = max(vram_values) if vram_values else None
    recommended_profile = recommend_profile_name(max_vram_gb)

    ffmpeg_version: str | None = None
    ffmpeg_is_gpl = False
    listed_encoders: set[str] = set()
    if ffmpeg_path is not None:
        ffmpeg_version, ffmpeg_is_gpl = inspect_ffmpeg_banner(ffmpeg_path)
        listed_encoders = list_ffmpeg_encoders(ffmpeg_path)

    candidate_order = (
        COMMERCIAL_ENCODER_PRIORITY
        if active_edition is Edition.COMMERCIAL
        else PERSONAL_ENCODER_PRIORITY
    )

    encoder_infos: list[HardwareEncoderInfo] = []
    selected_encoder: str | None = None
    for enc in candidate_order:
        is_listed = enc in listed_encoders
        works = False
        if is_listed and ffmpeg_path is not None:
            works = verify_encoder_works(ffmpeg_path, enc) if verify_encoders else True
        encoder_infos.append(
            HardwareEncoderInfo(
                name=enc,
                kind="hardware" if enc in HARDWARE_ENCODERS else "software",
                gpl_only=enc in GPL_ENCODERS,
                listed_by_ffmpeg=is_listed,
                verified_working=works,
            )
        )
        if selected_encoder is None and works:
            selected_encoder = enc

    selected_args = (
        get_encoder_quality_args(selected_encoder, quality=quality)
        if selected_encoder is not None
        else []
    )

    return HardwareReport(
        platform=sys.platform,
        edition=active_edition,
        ffmpeg_path=str(ffmpeg_path) if ffmpeg_path else None,
        ffprobe_path=str(ffprobe_path) if ffprobe_path else None,
        ffmpeg_version=ffmpeg_version,
        ffmpeg_is_gpl=ffmpeg_is_gpl,
        gpus=gpus,
        max_vram_gb=max_vram_gb,
        recommended_profile=recommended_profile,
        encoders=encoder_infos,
        selected_encoder=selected_encoder,
        selected_encoder_args=selected_args,
    )
