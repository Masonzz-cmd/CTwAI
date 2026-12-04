"""Pydantic v2 data contracts for AutoDub Studio v2.

All timestamps MUST be integer milliseconds (int). Floating-point seconds and
booleans are explicitly rejected to guarantee deterministic synchronization.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Annotated, Any, Literal

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)


def _validate_non_negative_ms(value: Any) -> int:
    """Reject booleans, floats, and negative values for millisecond fields."""
    if isinstance(value, bool):
        raise ValueError("Millisecond timestamp must be an int, not bool.")
    if isinstance(value, float):
        raise ValueError("Millisecond timestamp must be an integer (ms), not float seconds.")
    if not isinstance(value, int):
        raise ValueError(f"Millisecond timestamp must be an int, got {type(value).__name__}.")
    if value < 0:
        raise ValueError("Millisecond timestamp must be >= 0.")
    return value


MsTimestamp = Annotated[int, BeforeValidator(_validate_non_negative_ms)]


def utc_now_iso() -> str:
    """Return an ISO-8601 UTC timestamp string."""
    return datetime.now(timezone.utc).isoformat()


class Edition(str, Enum):
    """Distribution edition controlling the 2-lock plugin compliance gate."""

    PERSONAL = "personal"
    COMMERCIAL = "commercial"


class ProfileName(str, Enum):
    """Hardware capability profile tiers mapped from GPU VRAM."""

    LIGHT = "light"
    BALANCED = "balanced"
    POWER = "power"


class StageStatus(str, Enum):
    """Execution status persisted per stage inside state.json."""

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    PAUSED = "paused"
    FAILED = "failed"
    SKIPPED = "skipped"


SyncMode = Literal[
    "pad",
    "speed",
    "borrow",
    "needs_rewrite",
    "overflow_unresolved",
    "video_slowed",
]


class SegmentFlag(str, Enum):
    """Editorial and alignment diagnostic markers on a dialogue segment."""

    OK = "ok"
    NEEDS_REWRITE = "needs_rewrite"
    OVERFLOW = "overflow"
    MANUAL_EDITED = "manual_edited"
    MUTED = "muted"


class RoiBox(BaseModel):
    """Rectangular region of interest in video pixel coordinates."""

    model_config = ConfigDict(extra="forbid")

    x: int = Field(..., ge=0, description="Left pixel coordinate.")
    y: int = Field(..., ge=0, description="Top pixel coordinate.")
    w: int = Field(..., gt=0, description="Region width in pixels.")
    h: int = Field(..., gt=0, description="Region height in pixels.")
    label: str = Field(default="hardsub", min_length=1)
    mode: Literal["clean", "ocr", "logo"] = "clean"
    start_ms: MsTimestamp | None = None
    end_ms: MsTimestamp | None = None

    @field_validator("x", "y", "w", "h", mode="before")
    @classmethod
    def _reject_bool_and_float_coords(cls, value: Any) -> int:
        if isinstance(value, bool) or isinstance(value, float):
            raise ValueError("ROI pixel coordinates must be strict integers.")
        return value

    @model_validator(mode="after")
    def _check_optional_time_window(self) -> RoiBox:
        if self.start_ms is not None and self.end_ms is not None:
            if self.end_ms <= self.start_ms:
                raise ValueError(
                    f"RoiBox end_ms ({self.end_ms}) must be greater than start_ms ({self.start_ms})."
                )
        return self


class TimelineCut(BaseModel):
    """Non-destructive timeline interval cut or recap keep-range in milliseconds."""

    model_config = ConfigDict(extra="forbid")

    start_ms: MsTimestamp
    end_ms: MsTimestamp
    action: Literal["cut", "keep"] = "cut"

    @model_validator(mode="after")
    def _check_interval_order(self) -> TimelineCut:
        if self.end_ms <= self.start_ms:
            raise ValueError(
                f"TimelineCut end_ms ({self.end_ms}) must be greater than start_ms ({self.start_ms})."
            )
        return self


class Segment(BaseModel):
    """Single dialogue segment stored in workspaces/{project_id}/segments.json."""

    model_config = ConfigDict(extra="forbid")

    id: int = Field(..., ge=1)
    start_ms: MsTimestamp
    end_ms: MsTimestamp
    src: str = Field(default="")
    tgt: str = Field(default="")
    speaker: str = Field(default="SPEAKER_00", min_length=1)
    voice_id: str | None = None
    pitch: str = Field(default="+0Hz")
    input_hash: str | None = None
    audio_path: str | None = None
    actual_audio_ms: MsTimestamp | None = None
    aligned_audio_path: str | None = None
    aligned_duration_ms: MsTimestamp | None = None
    overflow_ms: MsTimestamp = 0
    speed_ratio: float = Field(default=1.0, gt=0.0)
    applied_atempo: float = Field(default=1.0, gt=0.0)
    applied_video_pts: float = Field(default=1.0, gt=0.0)
    sync_mode: SyncMode = "pad"
    warning: str | None = None
    flags: list[SegmentFlag] = Field(default_factory=list)
    locked: bool = False

    @property
    def speaker_id(self) -> str:
        """Alias for speaker identifier (e.g. 'SPEAKER_00', 'narrator', 'reactor')."""
        return self.speaker

    @property
    def duration_ms(self) -> int:
        """Return target slot duration in integer milliseconds."""
        return self.end_ms - self.start_ms

    @model_validator(mode="after")
    def _check_segment_bounds(self) -> Segment:
        if self.end_ms <= self.start_ms:
            raise ValueError(
                f"Segment {self.id}: end_ms ({self.end_ms}) must be greater than start_ms ({self.start_ms})."
            )
        return self


class SegmentsDocument(BaseModel):
    """Top-level persisted schema for workspaces/{project_id}/segments.json."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(default=1, ge=1)
    project_id: str = Field(..., min_length=1)
    segments: list[Segment] = Field(default_factory=list)


class StageState(BaseModel):
    """Cache fingerprint and status record for one pipeline stage."""

    model_config = ConfigDict(extra="forbid")

    stage: str = Field(..., min_length=1)
    version: int = Field(..., ge=1)
    status: StageStatus = StageStatus.PENDING
    fingerprint: str | None = None
    updated_at: str = Field(default_factory=utc_now_iso)
    error: str | None = None


class PipelineState(BaseModel):
    """Top-level persisted schema for workspaces/{project_id}/state.json."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(default=1, ge=1)
    project_id: str = Field(..., min_length=1)
    review_approved: bool = False
    stages: dict[str, StageState] = Field(default_factory=dict)
    media_info: dict[str, Any] = Field(default_factory=dict)
    artifacts: dict[str, Any] = Field(default_factory=dict)


class GlossaryEntry(BaseModel):
    """Domain terminology mapping applied during translation."""

    model_config = ConfigDict(extra="forbid")

    source: str = Field(..., min_length=1)
    target: str = Field(..., min_length=1)
    case_sensitive: bool = False
    notes: str = Field(default="")


class GlossaryDocument(BaseModel):
    """Top-level persisted schema for workspaces/{project_id}/glossary.json."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(default=1, ge=1)
    project_id: str = Field(..., min_length=1)
    characters: dict[str, str] = Field(default_factory=dict)
    pronouns: dict[str, str] = Field(default_factory=dict)
    terms: dict[str, str] = Field(default_factory=dict)
    entries: list[GlossaryEntry] = Field(default_factory=list)


class ProjectConfig(BaseModel):
    """Top-level persisted schema for workspaces/{project_id}/project.json."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(default=1, ge=1)
    project_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    source_video: str = Field(..., min_length=1)
    profile: ProfileName = ProfileName.LIGHT
    source_lang: str = Field(default="auto", min_length=2)
    target_lang: str = Field(default="vi", min_length=2)
    overrides: dict[str, Any] = Field(default_factory=dict)
    roi_boxes: list[RoiBox] = Field(default_factory=list)
    timeline_cuts: list[TimelineCut] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class LicenseRecord(BaseModel):
    """Compliance ledger entry inside compliance/third_party_licenses.json."""

    model_config = ConfigDict(extra="forbid")

    plugin_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    category: str = Field(..., min_length=1)
    code_license_spdx: str = Field(..., min_length=1)
    weights_license_spdx: str = Field(..., min_length=1)
    commercial_ok: bool
    license_verified: bool = False
    notice_file: str | None = None
    warning: str = Field(default="")
    notes: str = Field(default="")


class GpuInfo(BaseModel):
    """Detected GPU hardware summary."""

    model_config = ConfigDict(extra="forbid")

    name: str
    vendor: Literal["nvidia", "amd", "intel", "unknown"] = "unknown"
    vram_mb: int | None = Field(default=None, ge=0)

    @property
    def vram_gb(self) -> float | None:
        """Return GPU VRAM in gibibytes rounded to 2 decimals, or None."""
        if self.vram_mb is None:
            return None
        return round(self.vram_mb / 1024.0, 2)


class HardwareEncoderInfo(BaseModel):
    """Availability and compliance details for one FFmpeg H.264 encoder."""

    model_config = ConfigDict(extra="forbid")

    name: str
    kind: Literal["hardware", "software"]
    gpl_only: bool = False
    listed_by_ffmpeg: bool = False
    verified_working: bool = False


class HardwareReport(BaseModel):
    """Full hardware, FFmpeg, encoder, and profile recommendation report."""

    model_config = ConfigDict(extra="forbid")

    platform: str
    edition: Edition
    ffmpeg_path: str | None = None
    ffprobe_path: str | None = None
    ffmpeg_version: str | None = None
    ffmpeg_is_gpl: bool = False
    gpus: list[GpuInfo] = Field(default_factory=list)
    max_vram_gb: float | None = None
    recommended_profile: ProfileName = ProfileName.LIGHT
    encoders: list[HardwareEncoderInfo] = Field(default_factory=list)
    selected_encoder: str | None = None
    selected_encoder_args: list[str] = Field(default_factory=list)
