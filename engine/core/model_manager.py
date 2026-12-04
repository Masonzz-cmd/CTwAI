"""On-demand streaming model downloader with HTTP Range resume and SHA-256 verification.

Implements Skill 06 section 3:
  - Reads `runtime/model_catalog.json` (`model_id`, `url`, `size_bytes`, `sha256`,
    `target_dir`, `filename`, `license_id`).
  - Streams via `httpx` into `<target>.part`, automatically resuming partial downloads
    with HTTP `Range: bytes=<offset>-` when the server supports `206 Partial Content`.
  - Verifies exact SHA-256 digest before atomically promoting `.part` -> final file
    via `os.replace()`. Deletes corrupted `.part` on checksum mismatch.
  - Emits `model_download_progress` events over `EventBus` for real-time UI updates.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, ConfigDict, Field, field_validator

from engine.contracts.plugin_registry import LicenseError, PluginRegistry
from engine.contracts.schemas import Edition
from engine.core.config import get_edition
from engine.core.event_bus import EventBus

DEFAULT_CATALOG_PATH = (
    Path(__file__).resolve().parents[2] / "runtime" / "model_catalog.json"
)
DEFAULT_MODELS_ROOT = (
    Path(__file__).resolve().parents[2] / "runtime" / "models"
)
_SHA256_RE = re.compile(r"^[0-9a-fA-F]{64}$")

DownloadProgressCallback = Callable[[dict[str, Any]], None]


class ModelChecksumError(RuntimeError):
    """Raised when a downloaded model fails SHA-256 verification."""


class ModelUnverifiedError(RuntimeError):
    """Raised when attempting to download a catalog entry without a verified SHA-256 digest."""


class ModelNotFoundError(KeyError):
    """Raised when requesting a model_id not present in model_catalog.json."""


class ModelCatalogEntry(BaseModel):
    """Validated entry inside runtime/model_catalog.json."""

    model_config = ConfigDict(extra="forbid")

    model_id: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1)
    url: str = Field(..., min_length=1)
    size_bytes: int | None = Field(default=None, gt=0)
    sha256: str | None = Field(default=None)
    verified: bool = Field(default=False)
    target_dir: str = Field(..., min_length=1)
    filename: str = Field(default="", min_length=0)
    license_id: str = Field(..., min_length=1)

    @field_validator("sha256")
    @classmethod
    def _validate_sha256_hex(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _SHA256_RE.match(cleaned):
            raise ValueError("sha256 must be a 64-character hexadecimal string or null.")
        return cleaned.lower()

    @field_validator("target_dir")
    @classmethod
    def _reject_path_traversal(cls, value: str) -> str:
        clean = value.strip()
        if not clean or ".." in Path(clean).parts or Path(clean).is_absolute():
            raise ValueError(f"Unsafe target_dir '{value}' in model catalog.")
        return clean

    def resolved_filename(self) -> str:
        """Return explicit filename or derive basename safely from URL."""
        if self.filename.strip():
            base = Path(self.filename.strip()).name
            if base and base not in {".", ".."}:
                return base
        url_base = self.url.split("?", 1)[0].rstrip("/").rsplit("/", 1)[-1]
        return url_base or f"{self.model_id}.bin"


class ModelCatalogDocument(BaseModel):
    """Top-level schema for runtime/model_catalog.json."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = Field(default=1, ge=1)
    updated_at: str = Field(default="")
    verification_policy: str = Field(default="")
    models: list[ModelCatalogEntry] = Field(default_factory=list)


def compute_file_sha256(path: Path, *, chunk_size: int = 1024 * 1024) -> str:
    """Stream a file in fixed-size chunks and return its lowercase SHA-256 hex digest."""
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(chunk_size)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest().lower()


class ModelManager:
    """Manages catalog lookup, resumable streaming downloads, SHA-256 verification, and events."""

    def __init__(
        self,
        *,
        catalog_path: Path | None = None,
        models_root: Path | None = None,
        event_bus: EventBus | None = None,
        compliance_path: Path | None = None,
    ) -> None:
        self._catalog_path = (catalog_path or DEFAULT_CATALOG_PATH).resolve()
        self._models_root = (models_root or DEFAULT_MODELS_ROOT).resolve()
        self._event_bus = event_bus
        self._compliance_path = compliance_path
        self._catalog = self.reload_catalog()

    @property
    def catalog_path(self) -> Path:
        """Return path to runtime/model_catalog.json."""
        return self._catalog_path

    @property
    def models_root(self) -> Path:
        """Return root directory where verified models are stored."""
        return self._models_root

    def reload_catalog(self) -> ModelCatalogDocument:
        """Load and validate model_catalog.json with UTF-8 encoding."""
        if not self._catalog_path.is_file():
            raise FileNotFoundError(f"Model catalog not found at {self._catalog_path}")
        raw = json.loads(self._catalog_path.read_text(encoding="utf-8"))
        self._catalog = ModelCatalogDocument.model_validate(raw)
        return self._catalog

    def list_models(self) -> list[dict[str, Any]]:
        """List all catalog models together with their local installation status."""
        items: list[dict[str, Any]] = []
        for entry in self._catalog.models:
            target_path = self.target_file_path(entry)
            part_path = self.part_file_path(entry)
            items.append(
                {
                    **entry.model_dump(mode="json"),
                    "local_path": str(target_path),
                    "installed": target_path.is_file(),
                    "partial_bytes": part_path.stat().st_size if part_path.is_file() else 0,
                }
            )
        return items

    def get_entry(self, model_id: str) -> ModelCatalogEntry:
        """Look up a ModelCatalogEntry by model_id or raise ModelNotFoundError."""
        for entry in self._catalog.models:
            if entry.model_id == model_id:
                return entry
        raise ModelNotFoundError(f"Model '{model_id}' not found in {self._catalog_path.name}.")

    def target_file_path(self, entry: ModelCatalogEntry) -> Path:
        """Resolve the safe final destination path strictly under models_root."""
        dest_dir = (self._models_root / entry.target_dir).resolve()
        try:
            dest_dir.relative_to(self._models_root)
        except ValueError as exc:
            raise ValueError(
                f"Model target_dir '{entry.target_dir}' escapes models_root."
            ) from exc
        return dest_dir / entry.resolved_filename()

    def part_file_path(self, entry: ModelCatalogEntry) -> Path:
        """Return the resumable `.part` staging path adjacent to the target file."""
        target = self.target_file_path(entry)
        return target.with_name(f"{target.name}.part")

    def _emit_progress(
        self,
        *,
        model_id: str,
        downloaded_bytes: int,
        total_bytes: int,
        status: str,
        message: str,
        resumed: bool,
        on_progress: DownloadProgressCallback | None,
    ) -> None:
        pct = (
            min(100, int((downloaded_bytes * 100) // total_bytes))
            if total_bytes > 0
            else 0
        )
        payload = {
            "event_type": "model_download_progress",
            "model_id": model_id,
            "percent": pct,
            "downloaded_bytes": int(downloaded_bytes),
            "total_bytes": int(total_bytes),
            "resumed": bool(resumed),
            "status": status,
            "message": message,
        }
        if self._event_bus is not None:
            self._event_bus.emit(
                event_type="model_download_progress",
                stage="model_download",
                percent=pct,
                status=status,
                message=message,
                extra={
                    "model_id": model_id,
                    "downloaded_bytes": int(downloaded_bytes),
                    "total_bytes": int(total_bytes),
                    "resumed": bool(resumed),
                },
            )
        if on_progress is not None:
            on_progress(payload)

    def _enforce_edition_compliance(
        self,
        entry: ModelCatalogEntry,
        edition: Edition | None,
    ) -> None:
        active_edition = edition if edition is not None else get_edition()
        if active_edition is Edition.PERSONAL:
            return

        registry = PluginRegistry(compliance_path=self._compliance_path)
        record = registry.get_ledger_record(entry.license_id)
        if record is None:
            raise LicenseError(
                f"Model '{entry.model_id}' references unknown license_id '{entry.license_id}' "
                "and is blocked in commercial edition."
            )
        if not (record.commercial_ok and record.license_verified):
            raise LicenseError(
                f"Model '{entry.model_id}' ({entry.license_id}) is blocked in commercial "
                f"edition (commercial_ok={record.commercial_ok}, "
                f"license_verified={record.license_verified})."
            )

    def download_model(
        self,
        model_id: str,
        *,
        on_progress: DownloadProgressCallback | None = None,
        edition: Edition | None = None,
        chunk_size: int = 256 * 1024,
        timeout_s: float = 60.0,
        http_client: Any | None = None,
    ) -> Path:
        """Download model via httpx streaming with Range resume and strict SHA-256 check."""
        entry = self.get_entry(model_id)
        self._enforce_edition_compliance(entry, edition)

        if not entry.verified or not entry.sha256:
            raise ModelUnverifiedError(
                f"Model '{model_id}' chưa được xác minh SHA-256/URL chính chủ trong "
                f"'{self._catalog_path.name}' (verified={entry.verified}, sha256={entry.sha256!r}). "
                "Vui lòng tải hoặc đối chiếu tệp nguồn chính thức, tính mã băm bằng "
                "`Get-FileHash -Algorithm SHA256 <file>` trên Windows, điền trường `sha256` "
                "và đặt `verified: true` trước khi tải tự động."
            )

        target_path = self.target_file_path(entry)
        target_path.parent.mkdir(parents=True, exist_ok=True)

        if target_path.is_file():
            existing_sha = compute_file_sha256(target_path)
            if existing_sha == entry.sha256:
                size = target_path.stat().st_size
                self._emit_progress(
                    model_id=model_id,
                    downloaded_bytes=size,
                    total_bytes=size,
                    status="done",
                    message=f"Model '{model_id}' already verified on disk.",
                    resumed=False,
                    on_progress=on_progress,
                )
                return target_path

        part_path = self.part_file_path(entry)
        existing_part_bytes = part_path.stat().st_size if part_path.is_file() else 0
        if entry.size_bytes is not None and existing_part_bytes > entry.size_bytes:
            part_path.unlink(missing_ok=True)
            existing_part_bytes = 0

        headers: dict[str, str] = {}
        if existing_part_bytes > 0:
            headers["Range"] = f"bytes={existing_part_bytes}-"

        owns_client = http_client is None
        if owns_client:
            import httpx

            client = httpx.Client(timeout=timeout_s, follow_redirects=True)
        else:
            client = http_client

        try:
            with client.stream("GET", entry.url, headers=headers) as response:
                status_code = int(response.status_code)
                if status_code == 416 and existing_part_bytes > 0:
                    resumed = True
                    downloaded = existing_part_bytes
                    total_bytes = entry.size_bytes or existing_part_bytes
                else:
                    response.raise_for_status()
                    resumed = status_code == 206 and existing_part_bytes > 0
                    file_mode = "ab" if resumed else "wb"
                    downloaded = existing_part_bytes if resumed else 0
                    content_length_raw = response.headers.get("content-length")
                    if content_length_raw and content_length_raw.isdigit():
                        total_bytes = downloaded + int(content_length_raw)
                    else:
                        total_bytes = max(entry.size_bytes or 0, downloaded)

                    self._emit_progress(
                        model_id=model_id,
                        downloaded_bytes=downloaded,
                        total_bytes=total_bytes,
                        status="downloading",
                        message=(
                            f"Resuming '{model_id}' from {downloaded} bytes..."
                            if resumed
                            else f"Downloading '{model_id}'..."
                        ),
                        resumed=resumed,
                        on_progress=on_progress,
                    )

                    with part_path.open(file_mode) as out_handle:
                        for chunk in response.iter_bytes(chunk_size=max(1024, chunk_size)):
                            if not chunk:
                                continue
                            out_handle.write(chunk)
                            downloaded += len(chunk)
                            self._emit_progress(
                                model_id=model_id,
                                downloaded_bytes=downloaded,
                                total_bytes=max(total_bytes, downloaded),
                                status="downloading",
                                message=f"Downloading '{model_id}' ({downloaded}/{max(total_bytes, downloaded)} B)",
                                resumed=resumed,
                                on_progress=on_progress,
                            )
                        out_handle.flush()
                        os.fsync(out_handle.fileno())
        finally:
            if owns_client:
                client.close()

        actual_sha = compute_file_sha256(part_path)
        if actual_sha != entry.sha256:
            part_path.unlink(missing_ok=True)
            self._emit_progress(
                model_id=model_id,
                downloaded_bytes=0,
                total_bytes=entry.size_bytes or 0,
                status="failed",
                message=f"SHA-256 checksum mismatch for '{model_id}'.",
                resumed=False,
                on_progress=on_progress,
            )
            raise ModelChecksumError(
                f"SHA-256 verification failed for '{model_id}': "
                f"expected {entry.sha256}, got {actual_sha}."
            )

        os.replace(part_path, target_path)
        final_size = target_path.stat().st_size
        self._emit_progress(
            model_id=model_id,
            downloaded_bytes=final_size,
            total_bytes=final_size,
            status="done",
            message=f"Verified SHA-256 and installed '{model_id}'.",
            resumed=resumed,
            on_progress=on_progress,
        )
        return target_path
