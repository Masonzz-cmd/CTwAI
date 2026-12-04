"""Core utilities for configuration, hardware probing, FFmpeg, sync, and pipeline execution."""

from engine.core.config import (
    deep_merge,
    get_edition,
    list_profiles,
    load_profile,
    recommend_profile_name,
    resolve_project_config,
)
from engine.core.event_bus import EventBus, ProgressEvent
from engine.core.ffmpeg_utils import (
    AUDIO_SR,
    FFmpegError,
    apply_atempo_wav,
    build_atempo_chain,
    escape_ffmpeg_filter_path,
    extract_audio_wav,
    get_video_encode_args,
    measure_wav_duration_ms,
    normalize_tts_wav,
    probe_media_info,
    run_ffmpeg,
    run_ffprobe_json,
)
from engine.core.hardware_probe import (
    get_encoder_quality_args,
    probe_hardware,
    resolve_ffmpeg_binaries,
)
from engine.core.pipeline_runner import PipelineRunner, RunResult
from engine.core.sync_calculator import (
    FitPlan,
    SyncPolicy,
    TrackPlacement,
    assemble_track,
    plan_all_segments,
    plan_fit,
)

__all__ = [
    "AUDIO_SR",
    "EventBus",
    "FFmpegError",
    "FitPlan",
    "PipelineRunner",
    "ProgressEvent",
    "RunResult",
    "SyncPolicy",
    "TrackPlacement",
    "apply_atempo_wav",
    "assemble_track",
    "build_atempo_chain",
    "deep_merge",
    "escape_ffmpeg_filter_path",
    "extract_audio_wav",
    "get_edition",
    "get_encoder_quality_args",
    "get_video_encode_args",
    "list_profiles",
    "load_profile",
    "measure_wav_duration_ms",
    "normalize_tts_wav",
    "plan_all_segments",
    "plan_fit",
    "probe_hardware",
    "probe_media_info",
    "recommend_profile_name",
    "resolve_ffmpeg_binaries",
    "resolve_project_config",
    "run_ffmpeg",
    "run_ffprobe_json",
]
