"""Base 9-stage pipeline contracts: Stage ABC, StageContext, PauseRequested, and digest.

Enforces:
  - Deterministic SHA-256 fingerprinting across stage versions and inputs.
  - Guaranteed `plugin.unload()` via `StageContext.use_plugin()` context manager.
  - Atomic persistence helpers delegating to `ProjectStore`.
"""

from __future__ import annotations

import hashlib
import json
from abc import ABC, abstractmethod
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

from engine.contracts.plugin_base import BasePlugin
from engine.contracts.plugin_registry import PluginRegistry
from engine.contracts.schemas import (
    Edition,
    GlossaryDocument,
    HardwareReport,
    PipelineState,
    ProjectConfig,
    SegmentsDocument,
)
from engine.core.hardware_probe import probe_hardware
from engine.storage.project_store import ProjectStore
from engine.workers.subprocess_bridge import release_process_vram


class PauseRequested(Exception):
    """Control-flow exception raised by ReviewStage or interactive plugins to pause execution."""

    def __init__(
        self,
        reason: str = "Human review required before synthesis.",
        *,
        status_code: str = "PAUSED",
    ) -> None:
        super().__init__(reason)
        self.reason = reason
        self.status_code = status_code


def digest(*parts: Any, length: int = 32) -> str:
    """Compute a deterministic SHA-256 hex digest from arbitrary JSON-serializable parts."""
    hasher = hashlib.sha256()
    for part in parts:
        serialized = json.dumps(
            part,
            sort_keys=True,
            ensure_ascii=False,
            default=str,
        )
        hasher.update(serialized.encode("utf-8"))
        hasher.update(b"\x1f")
    return hasher.hexdigest()[:length]


def file_sha256(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    """Stream a file in fixed-size chunks to compute its SHA-256 hex digest safely."""
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


@dataclass
class StageContext:
    """Mutable runtime context shared across all 9 stages of a single pipeline run."""

    project_dir: Path
    store: ProjectStore
    project: ProjectConfig
    config: dict[str, Any]
    segments_doc: SegmentsDocument
    state: PipelineState
    glossary: GlossaryDocument
    registry: PluginRegistry
    edition: Edition
    hardware_report: HardwareReport | None = None
    unloaded_plugins: list[str] = field(default_factory=list)

    def resolve_source_video(self) -> Path:
        """Resolve project.source_video to an absolute Path."""
        candidate = Path(self.project.source_video)
        if candidate.is_absolute():
            return candidate
        in_project = (self.project_dir / candidate).resolve()
        if in_project.exists():
            return in_project
        return candidate.resolve()

    def get_hardware(self) -> HardwareReport:
        """Return cached HardwareReport or probe the current machine once per run."""
        if self.hardware_report is None:
            self.hardware_report = probe_hardware(edition=self.edition)
        return self.hardware_report

    def save_segments(self) -> Path:
        """Atomically persist segments.json via ProjectStore."""
        return self.store.save_segments(self.segments_doc)

    def save_state(self) -> Path:
        """Atomically persist state.json via ProjectStore."""
        return self.store.save_state(self.state)

    def save_glossary(self) -> Path:
        """Atomically persist glossary.json via ProjectStore."""
        return self.store.save_glossary(self.glossary)

    @contextmanager
    def use_plugin(
        self,
        plugin_id: str,
        *,
        device: str = "cpu",
    ) -> Iterator[BasePlugin]:
        """Acquire, load, yield, and unconditionally unload a plugin after stage use."""
        plugin = self.registry.get_plugin(plugin_id, edition=self.edition)
        plugin.load(device=device)
        try:
            yield plugin
        finally:
            try:
                plugin.unload()
            finally:
                release_process_vram()
                self.unloaded_plugins.append(plugin_id)


class Stage(ABC):
    """Abstract base contract for each of the 9 AutoDub Studio pipeline stages."""

    name: str
    version: int = 1

    @abstractmethod
    def fingerprint(self, ctx: StageContext) -> str:
        """Return a deterministic fingerprint string for caching & skip detection."""

    @abstractmethod
    def run(self, ctx: StageContext) -> None:
        """Execute the stage mutation against ctx and persist its outputs."""
