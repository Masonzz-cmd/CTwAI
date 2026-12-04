"""Ordered 9-stage pipeline exports for AutoDub Studio."""

from __future__ import annotations

from engine.stages.align import AlignStage
from engine.stages.base import PauseRequested, Stage, StageContext, digest, file_sha256
from engine.stages.compose import ComposeStage
from engine.stages.ingest import IngestStage
from engine.stages.inpaint import InpaintStage, compute_roi_hash
from engine.stages.review import ReviewStage
from engine.stages.separate import SeparateStage
from engine.stages.synthesize import SynthesizeStage, compute_tts_input_hash
from engine.stages.transcribe import TranscribeStage
from engine.stages.translate import TranslateStage

ALL_STAGES: tuple[Stage, ...] = (
    IngestStage(),
    TranscribeStage(),
    TranslateStage(),
    ReviewStage(),
    SeparateStage(),
    SynthesizeStage(),
    AlignStage(),
    InpaintStage(),
    ComposeStage(),
)

STAGE_NAMES: tuple[str, ...] = tuple(stage.name for stage in ALL_STAGES)

__all__ = [
    "ALL_STAGES",
    "STAGE_NAMES",
    "AlignStage",
    "ComposeStage",
    "IngestStage",
    "InpaintStage",
    "PauseRequested",
    "ReviewStage",
    "SeparateStage",
    "Stage",
    "StageContext",
    "SynthesizeStage",
    "TranscribeStage",
    "TranslateStage",
    "compute_roi_hash",
    "compute_tts_input_hash",
    "digest",
    "file_sha256",
]
