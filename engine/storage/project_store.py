"""Atomic JSON persistence and workspace layout management for AutoDub Studio.

Every write uses a same-directory temporary file followed by os.replace() with
bounded retry for transient Windows antivirus/file-indexer locks.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from pathlib import Path
from typing import Any

from engine.contracts.schemas import (
    GlossaryDocument,
    PipelineState,
    ProjectConfig,
    SegmentsDocument,
    utc_now_iso,
)


def atomic_write_text(
    target: Path,
    content: str,
    *,
    max_retries: int = 5,
    retry_delay_s: float = 0.03,
) -> None:
    """Write UTF-8 text atomically via a same-directory .tmp file and os.replace()."""
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target.parent / f".{target.name}.{uuid.uuid4().hex}.tmp"
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())

        last_error: PermissionError | None = None
        for attempt in range(max_retries):
            try:
                os.replace(tmp_path, target)
                return
            except PermissionError as exc:
                last_error = exc
                if attempt + 1 >= max_retries:
                    break
                time.sleep(retry_delay_s * (attempt + 1))

        if last_error is not None:
            raise last_error
    except BaseException:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError as cleanup_err:
                _ = cleanup_err
        raise


def atomic_write_json(target: Path, payload: Any) -> None:
    """Serialize payload as UTF-8 pretty JSON and persist it atomically."""
    serialized = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    atomic_write_text(target, serialized)


class ProjectStore:
    """Workspace storage manager rooted at workspaces/{project_id}/."""

    def __init__(self, workspaces_root: Path) -> None:
        self._root = workspaces_root.resolve()

    @property
    def workspaces_root(self) -> Path:
        """Return the resolved root directory containing all project workspaces."""
        return self._root

    def project_dir(self, project_id: str) -> Path:
        """Return the validated workspace directory path for project_id."""
        clean_id = project_id.strip()
        if not clean_id or "/" in clean_id or "\\" in clean_id or ".." in clean_id:
            raise ValueError(f"Unsafe or empty project_id: '{project_id}'")
        return self._root / clean_id

    def init_workspace(self, config: ProjectConfig) -> Path:
        """Create standard workspace directories and initial JSON files atomically."""
        proj_dir = self.project_dir(config.project_id)
        (proj_dir / "cache" / "04_tts").mkdir(parents=True, exist_ok=True)
        (proj_dir / "cache" / "05_clean").mkdir(parents=True, exist_ok=True)
        (proj_dir / "exports").mkdir(parents=True, exist_ok=True)

        self.save_project(config)

        if not (proj_dir / "segments.json").exists():
            self.save_segments(SegmentsDocument(project_id=config.project_id))
        if not (proj_dir / "state.json").exists():
            self.save_state(PipelineState(project_id=config.project_id))
        if not (proj_dir / "glossary.json").exists():
            self.save_glossary(GlossaryDocument(project_id=config.project_id))
        return proj_dir

    def save_project(self, config: ProjectConfig) -> Path:
        """Persist project.json atomically with updated timestamp."""
        updated = config.model_copy(update={"updated_at": utc_now_iso()})
        target = self.project_dir(config.project_id) / "project.json"
        atomic_write_json(target, updated.model_dump(mode="json"))
        return target

    def load_project(self, project_id: str) -> ProjectConfig:
        """Load and validate project.json via Pydantic v2."""
        target = self.project_dir(project_id) / "project.json"
        raw = json.loads(target.read_text(encoding="utf-8"))
        return ProjectConfig.model_validate(raw)

    def save_segments(self, doc: SegmentsDocument) -> Path:
        """Persist segments.json atomically."""
        target = self.project_dir(doc.project_id) / "segments.json"
        atomic_write_json(target, doc.model_dump(mode="json"))
        return target

    def load_segments(self, project_id: str) -> SegmentsDocument:
        """Load and validate segments.json via Pydantic v2."""
        target = self.project_dir(project_id) / "segments.json"
        raw = json.loads(target.read_text(encoding="utf-8"))
        return SegmentsDocument.model_validate(raw)

    def save_state(self, state: PipelineState) -> Path:
        """Persist state.json atomically."""
        target = self.project_dir(state.project_id) / "state.json"
        atomic_write_json(target, state.model_dump(mode="json"))
        return target

    def load_state(self, project_id: str) -> PipelineState:
        """Load and validate state.json via Pydantic v2."""
        target = self.project_dir(project_id) / "state.json"
        raw = json.loads(target.read_text(encoding="utf-8"))
        return PipelineState.model_validate(raw)

    def save_glossary(self, glossary: GlossaryDocument) -> Path:
        """Persist glossary.json atomically."""
        target = self.project_dir(glossary.project_id) / "glossary.json"
        atomic_write_json(target, glossary.model_dump(mode="json"))
        return target

    def load_glossary(self, project_id: str) -> GlossaryDocument:
        """Load and validate glossary.json via Pydantic v2."""
        target = self.project_dir(project_id) / "glossary.json"
        raw = json.loads(target.read_text(encoding="utf-8"))
        return GlossaryDocument.model_validate(raw)
