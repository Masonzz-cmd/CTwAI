"""Base plugin contract and the 5 core adapter interfaces for AutoDub Studio.

Enforces lifecycle methods (`healthcheck`, `load`, `unload`) and
Zero-Heavy-Dependency checks via `importlib.util.find_spec()`.
"""

from __future__ import annotations

import importlib.util
from abc import ABC, abstractmethod
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from engine.contracts.schemas import GlossaryEntry, RoiBox, Segment


class PluginKind(str, Enum):
    """Supported adapter categories across the 9-stage pipeline."""

    EXTRACTOR = "extractor"
    TRANSLATOR = "translator"
    TTS = "tts"
    VOCAL_SPLITTER = "vocal_splitter"
    HARDSUB_CLEANER = "hardsub_cleaner"
    RENDERER = "renderer"


class PluginMetadata(BaseModel):
    """Declarative metadata attached to every plugin implementation."""

    model_config = ConfigDict(extra="forbid")

    plugin_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    kind: PluginKind
    version: str = Field(default="0.1.0", min_length=1)
    code_license_spdx: str = Field(..., min_length=1)
    weights_license_spdx: str = Field(default="N/A", min_length=1)
    commercial_ok: bool = False
    license_verified: bool = False
    required_packages: list[str] = Field(default_factory=list)
    isolated_extension: str | None = None


class HealthcheckResult(BaseModel):
    """Structured outcome returned by BasePlugin.healthcheck()."""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    plugin_id: str
    detail: str
    missing_packages: list[str] = Field(default_factory=list)


class BasePlugin(ABC):
    """Abstract base contract with explicit RAM/VRAM lifecycle management."""

    metadata: PluginMetadata

    def __init__(self) -> None:
        self._loaded: bool = False
        self._device: str | None = None

    @property
    def is_loaded(self) -> bool:
        """Return True when this plugin currently holds loaded runtime/model resources."""
        return self._loaded

    @property
    def device(self) -> str | None:
        """Return the active compute device ('cpu', 'cuda', etc.) when loaded."""
        return self._device

    def find_missing_packages(self) -> list[str]:
        """Check optional Python dependencies via find_spec without importing them."""
        missing: list[str] = []
        for package_name in self.metadata.required_packages:
            if importlib.util.find_spec(package_name) is None:
                missing.append(package_name)
        return missing

    @abstractmethod
    def healthcheck(self) -> HealthcheckResult:
        """Verify runtime availability without allocating heavy GPU memory."""

    @abstractmethod
    def load(self, device: str = "cpu") -> None:
        """Allocate runtime or model handles on the requested compute device."""

    @abstractmethod
    def unload(self) -> None:
        """Release all model handles, RAM, and GPU VRAM owned by this plugin."""


class Extractor(BasePlugin, ABC):
    """Adapter group 1: Extract timed dialogue segments via ASR, OCR, or SRT."""

    @abstractmethod
    def extract(
        self,
        media_path: Path,
        *,
        language: str = "auto",
        roi_boxes: list[RoiBox] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        """Extract ordered dialogue segments with integer millisecond bounds."""


class Translator(BasePlugin, ABC):
    """Adapter group 2: Translate dialogue segments with optional glossary terms."""

    @abstractmethod
    def translate(
        self,
        segments: list[Segment],
        *,
        source_lang: str,
        target_lang: str,
        glossary: list[GlossaryEntry] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        """Return segments with updated target-language text while preserving IDs."""


class TTSEngine(BasePlugin, ABC):
    """Adapter group 3: Synthesize a single dialogue line into a cached WAV file."""

    @abstractmethod
    def synthesize(
        self,
        text: str,
        output_wav: Path,
        *,
        voice_id: str | None = None,
        speed: float = 1.0,
        options: dict[str, Any] | None = None,
    ) -> Path:
        """Render spoken audio to output_wav and return the written Path."""


class VocalSplitter(BasePlugin, ABC):
    """Adapter group 4: Separate dialogue vocals from background music and SFX."""

    @abstractmethod
    def separate(
        self,
        input_audio: Path,
        output_dir: Path,
        *,
        options: dict[str, Any] | None = None,
    ) -> tuple[Path, Path]:
        """Split input_audio and return (vocals_wav_path, accompaniment_wav_path)."""


class HardsubCleaner(BasePlugin, ABC):
    """Adapter group 5: Obscure or inpaint hardcoded subtitles inside ROI boxes."""

    @abstractmethod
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
        """Produce a cleaned video file at output_video and return its Path."""
