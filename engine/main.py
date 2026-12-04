"""AutoDub Studio v2 Local FastAPI Server & WebSocket Event Stream.

Binds strictly to loopback `127.0.0.1` for the local Desktop UI.
Features:
  - Async SQLite batch queue (`QueueDB` + `QueueWorker`, `parallel_jobs = 1`)
  - Automatic crash recovery (`recover_interrupted_jobs()`) on startup via FastAPI lifespan
  - Full REST API for hardware probe, plugins, projects, segments, glossary, config,
    review approval, re-export, batch queue management, TTS voice catalog & preview,
    model catalog & streaming download, Chrome persistent profile management, and
    local `.env.local` API credential configuration
  - HTTP Range Request (`206 Partial Content`) media streaming for smooth video scrubbing
  - Real-time `WS /ws/events` streaming progress from background worker threads
"""

from __future__ import annotations

import asyncio
import importlib.util
import mimetypes
import os
import re
import tempfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Iterator, Literal

from fastapi import (
    FastAPI,
    Header,
    HTTPException,
    Query,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from engine.contracts.plugin_base import PluginKind, TTSEngine
from engine.contracts.plugin_registry import LicenseError
from engine.contracts.schemas import (
    Edition,
    GlossaryDocument,
    GlossaryEntry,
    ProfileName,
    ProjectConfig,
    RoiBox,
    Segment,
    SegmentsDocument,
    TimelineCut,
)
from engine.core.config import deep_merge, get_edition, resolve_project_config
from engine.core.event_bus import EventBus, ProgressEvent
from engine.core.hardware_probe import probe_hardware
from engine.core.model_manager import (
    DEFAULT_CATALOG_PATH,
    DEFAULT_MODELS_ROOT,
    ModelChecksumError,
    ModelManager,
    ModelNotFoundError,
    ModelUnverifiedError,
)
from engine.core.pipeline_runner import PipelineRunner
from engine.core.runtime_settings import (
    DEFAULT_CHROME_PROFILES_ROOT,
    DEFAULT_ENV_LOCAL_PATH,
    build_config_overrides_patch,
    create_chrome_profile,
    get_secrets_status,
    list_chrome_profiles,
    list_tts_voices,
    load_local_secrets,
    normalize_tts_plugin_id,
    resolve_chrome_profile_path,
    update_local_secrets,
)
from engine.plugins import create_default_registry
from engine.stages import STAGE_NAMES
from engine.storage.project_store import ProjectStore
from engine.storage.queue_db import JobRecord, JobStatus, QueueDB, QueueWorker

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765
RANGE_CHUNK_SIZE = 65536
_TTS_KIND_RE = re.compile(r"^tts:([0-9a-f]{16})$")
_RANGE_HEADER_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


# ---------------------------------------------------------------------------
# Request / Response Pydantic v2 Models
# ---------------------------------------------------------------------------


class CreateProjectRequest(BaseModel):
    """Payload for `POST /api/projects`."""

    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(..., min_length=1, max_length=128)
    name: str | None = None
    source_video: str = Field(..., min_length=1)
    profile: ProfileName | None = None
    source_lang: str = Field(default="auto", min_length=2)
    target_lang: str = Field(default="vi", min_length=2)
    overrides: dict[str, Any] = Field(default_factory=dict)
    roi_boxes: list[RoiBox] = Field(default_factory=list)
    timeline_cuts: list[TimelineCut] = Field(default_factory=list)

    # First-class UI configuration fields mapped directly into stage overrides
    extract_mode: Literal["asr", "ocr", "srt"] | None = None
    srt_path: str | None = None
    pipeline_mode: Literal["translate", "standard", "recap", "reaction"] | None = None
    recap_pov: Literal["first_person", "third_person"] | None = None
    translator_engine: str | None = None
    translator_provider: str | None = None
    chrome_profile: str | None = None
    tts_engine: str | None = None
    tts_voice: str | None = None
    vocal_separation_enabled: bool | None = None
    original_volume: float | None = Field(default=None, ge=0.0, le=2.0)
    bgm_volume: float | None = Field(default=None, ge=0.0, le=2.0)
    dub_volume: float | None = Field(default=None, ge=0.0, le=2.0)
    audio_ducking: bool | None = None


class UpdateSegmentsRequest(BaseModel):
    """Payload for `PUT /api/projects/{project_id}/segments`."""

    model_config = ConfigDict(extra="forbid")

    segments: list[Segment]


class UpdateGlossaryRequest(BaseModel):
    """Payload for `PUT /api/projects/{project_id}/glossary`."""

    model_config = ConfigDict(extra="forbid")

    characters: dict[str, str] = Field(default_factory=dict)
    pronouns: dict[str, str] = Field(default_factory=dict)
    terms: dict[str, str] = Field(default_factory=dict)
    entries: list[GlossaryEntry] = Field(default_factory=list)


class UpdateConfigRequest(BaseModel):
    """Payload for `PUT /api/projects/{project_id}/config`."""

    model_config = ConfigDict(extra="forbid")

    name: str | None = None
    profile: ProfileName | None = None
    source_lang: str | None = Field(default=None, min_length=2)
    target_lang: str | None = Field(default=None, min_length=2)
    overrides: dict[str, Any] | None = None
    merge_overrides: bool = True
    roi_boxes: list[RoiBox] | None = None
    timeline_cuts: list[TimelineCut] | None = None

    # First-class UI configuration fields mapped directly into stage overrides
    extract_mode: Literal["asr", "ocr", "srt"] | None = None
    srt_path: str | None = None
    pipeline_mode: Literal["translate", "standard", "recap", "reaction"] | None = None
    recap_pov: Literal["first_person", "third_person"] | None = None
    translator_engine: str | None = None
    translator_provider: str | None = None
    chrome_profile: str | None = None
    tts_engine: str | None = None
    tts_voice: str | None = None
    vocal_separation_enabled: bool | None = None
    original_volume: float | None = Field(default=None, ge=0.0, le=2.0)
    bgm_volume: float | None = Field(default=None, ge=0.0, le=2.0)
    dub_volume: float | None = Field(default=None, ge=0.0, le=2.0)
    audio_ducking: bool | None = None


class ApproveRequest(BaseModel):
    """Optional payload for `POST /api/projects/{project_id}/approve`."""

    model_config = ConfigDict(extra="forbid")

    enqueue: bool = False
    edition: Edition | None = None
    priority: int = 0


class ReExportRequest(BaseModel):
    """Optional payload for `POST /api/projects/{project_id}/re-export`."""

    model_config = ConfigDict(extra="forbid")

    burn_subtitles: bool | None = None
    neon: bool | None = None
    neon_hex: str | None = None
    font_name: str | None = None
    font_size: int | None = Field(default=None, ge=12, le=180)
    primary_hex: str | None = None
    outline_hex: str | None = None
    back_hex: str | None = None
    opacity: float | None = Field(default=None, ge=0.0, le=1.0)
    margin_v: int | None = Field(default=None, ge=0, le=400)
    mirror: bool | None = None
    playback_speed: float | None = Field(default=None, ge=0.5, le=2.5)
    logo_path: str | None = None
    quality_preset: str | None = None
    original_volume: float | None = Field(default=None, ge=0.0, le=2.0)
    bgm_volume: float | None = Field(default=None, ge=0.0, le=2.0)
    dub_volume: float | None = Field(default=None, ge=0.0, le=2.0)
    audio_ducking: bool | None = None
    edition: Edition | None = None
    priority: int = 10


class EnqueueJobRequest(BaseModel):
    """Payload for `POST /api/queue`."""

    model_config = ConfigDict(extra="forbid")

    project_id: str = Field(..., min_length=1)
    priority: int = 0
    until_stage: str | None = None
    force_run: bool = False
    force_stages: list[str] = Field(default_factory=list)
    edition: Edition | None = None


class QueueSnapshotResponse(BaseModel):
    """Response payload for `GET /api/queue`."""

    model_config = ConfigDict(extra="forbid")

    parallel_jobs: int
    worker_running: bool
    worker_paused: bool
    active_job_ids: list[str]
    jobs: list[JobRecord]


class TtsPreviewRequest(BaseModel):
    """Payload for `POST /api/tts/preview`."""

    model_config = ConfigDict(extra="forbid")

    plugin_id: str = Field(..., min_length=1, max_length=64)
    voice_id: str | None = Field(default=None, max_length=128)
    text: str = Field(..., min_length=1, max_length=500)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)
    language: str = Field(default="vi", min_length=2, max_length=16)
    edition: Edition | None = None


class ModelDownloadRequest(BaseModel):
    """Optional payload for `POST /api/models/{model_id}/download`."""

    model_config = ConfigDict(extra="forbid")

    edition: Edition | None = None
    force: bool = False


class CreateChromeProfileRequest(BaseModel):
    """Payload for `POST /api/chrome/profiles`."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(..., min_length=1, max_length=64)


class ChromeLoginRequest(BaseModel):
    """Optional payload for `POST /api/chrome/profiles/{name}/login`."""

    model_config = ConfigDict(extra="forbid")

    target_name: str = Field(default="google_ai_studio", min_length=1, max_length=64)
    target_url: str | None = Field(default=None, max_length=512)
    edition: Edition | None = None


class UpdateSecretsRequest(BaseModel):
    """Payload for `PUT /api/settings/secrets`."""

    model_config = ConfigDict(extra="forbid")

    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    openai_base_url: str | None = None


# ---------------------------------------------------------------------------
# Media Path Confinement & HTTP Range Helpers
# ---------------------------------------------------------------------------


def _ensure_within(candidate: Path, base_dir: Path) -> Path:
    """Resolve candidate and guarantee it remains strictly inside base_dir."""
    resolved_base = base_dir.resolve()
    resolved_target = candidate.resolve()
    if not resolved_target.is_relative_to(resolved_base):
        raise HTTPException(status_code=403, detail="Access outside project workspace is forbidden.")
    return resolved_target


def _resolve_project_dir_or_404(store: ProjectStore, project_id: str) -> Path:
    """Validate project_id safely and verify project.json exists."""
    try:
        proj_dir = store.project_dir(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _ensure_within(proj_dir, store.workspaces_root)
    if not (proj_dir / "project.json").is_file():
        raise HTTPException(status_code=404, detail=f"Project '{project_id}' not found.")
    return proj_dir


def _resolve_media_file(
    store: ProjectStore,
    project_id: str,
    kind: str,
) -> tuple[Path, str]:
    """Resolve an allowed media `kind` for project_id to (file_path, mime_type)."""
    proj_dir = _resolve_project_dir_or_404(store, project_id)
    project = store.load_project(project_id)
    state = store.load_state(project_id)

    normalized_kind = kind.strip()
    target: Path | None = None
    mime_type = "application/octet-stream"

    if normalized_kind == "source":
        src = Path(project.source_video)
        target = src.resolve() if src.is_absolute() else (proj_dir / src).resolve()
        mime_type = mimetypes.guess_type(target.name)[0] or "video/mp4"
    elif normalized_kind == "final":
        raw_out = state.artifacts.get("output_mp4")
        candidate = Path(str(raw_out)) if raw_out else (proj_dir / "exports" / "final.mp4")
        target = _ensure_within(candidate, proj_dir)
        mime_type = "video/mp4"
    elif normalized_kind == "clean":
        raw_clean = state.artifacts.get("clean_video")
        if raw_clean:
            candidate = Path(str(raw_clean)).resolve()
            src_resolved = Path(project.source_video).resolve()
            if candidate != src_resolved:
                _ensure_within(candidate, proj_dir)
            target = candidate
        else:
            target = Path(project.source_video).resolve()
        mime_type = "video/mp4"
    elif normalized_kind == "dub":
        raw_dub = state.artifacts.get("dub_track_wav")
        candidate = Path(str(raw_dub)) if raw_dub else (proj_dir / "cache" / "04_align" / "dub_track.wav")
        target = _ensure_within(candidate, proj_dir)
        mime_type = "audio/wav"
    elif normalized_kind == "audio":
        raw_audio = state.artifacts.get("audio_wav")
        candidate = Path(str(raw_audio)) if raw_audio else (proj_dir / "cache" / "01_ingest" / "source_audio.wav")
        target = _ensure_within(candidate, proj_dir)
        mime_type = "audio/wav"
    elif normalized_kind == "bgm":
        raw_bgm = state.artifacts.get("bgm_wav")
        if not raw_bgm:
            raise HTTPException(status_code=404, detail="No separated BGM audio exists for this project.")
        target = _ensure_within(Path(str(raw_bgm)), proj_dir)
        mime_type = "audio/wav"
    elif normalized_kind == "ass":
        raw_ass = state.artifacts.get("ass_path")
        candidate = Path(str(raw_ass)) if raw_ass else (proj_dir / "exports" / "subtitles.ass")
        target = _ensure_within(candidate, proj_dir)
        mime_type = "text/plain; charset=utf-8"
    else:
        tts_match = _TTS_KIND_RE.match(normalized_kind)
        if tts_match is None:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Unsupported media kind '{kind}'. Allowed: "
                    "source, final, clean, dub, audio, bgm, ass, tts:<16-hex-hash>."
                ),
            )
        tts_hash = tts_match.group(1)
        tts_dir = proj_dir / "cache" / "04_tts"
        target = _ensure_within(tts_dir / f"{tts_hash}.wav", tts_dir)
        mime_type = "audio/wav"

    if target is None or not target.is_file():
        raise HTTPException(
            status_code=404,
            detail=f"Media artifact '{kind}' does not exist yet for project '{project_id}'.",
        )
    return target, mime_type


def _parse_byte_range(range_header: str, file_size: int) -> tuple[int, int] | None:
    """Parse an HTTP `Range: bytes=start-end` header; return None if unsatisfiable."""
    match = _RANGE_HEADER_RE.match(range_header.strip())
    if match is None or file_size <= 0:
        return None
    start_str, end_str = match.group(1), match.group(2)
    if not start_str and not end_str:
        return None

    if start_str and end_str:
        start = int(start_str)
        end = min(int(end_str), file_size - 1)
    elif start_str:
        start = int(start_str)
        end = file_size - 1
    else:
        suffix_len = int(end_str)
        if suffix_len <= 0:
            return None
        start = max(0, file_size - suffix_len)
        end = file_size - 1

    if start < 0 or start >= file_size or start > end:
        return None
    return start, end


def _iter_file_range(file_path: Path, start: int, end: int) -> Iterator[bytes]:
    """Yield binary chunks from [start, end] inclusive without loading file into RAM."""
    remaining = end - start + 1
    with file_path.open("rb") as handle:
        handle.seek(start)
        while remaining > 0:
            chunk = handle.read(min(RANGE_CHUNK_SIZE, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


def _synthesize_preview_bytes(
    plugin: TTSEngine,
    *,
    text: str,
    voice_id: str | None,
    speed: float,
    language: str,
) -> bytes:
    """Run TTS synthesis into a temporary WAV, read bytes, and always unload & clean up."""
    plugin.load(device="cpu")
    try:
        with tempfile.TemporaryDirectory(prefix="autodub_tts_preview_") as tmp_dir:
            out_wav = Path(tmp_dir) / "preview.wav"
            plugin.synthesize(
                text.strip(),
                out_wav,
                voice_id=voice_id,
                speed=speed,
                options={
                    "language": language,
                    "target_lang": language,
                    "sample_rate": 24000,
                },
            )
            if not out_wav.is_file() or out_wav.stat().st_size <= 44:
                raise RuntimeError("TTS plugin produced an empty or invalid WAV file.")
            return out_wav.read_bytes()
    finally:
        plugin.unload()


# ---------------------------------------------------------------------------
# FastAPI Application Factory
# ---------------------------------------------------------------------------


def create_app(
    *,
    workspaces_root: Path | None = None,
    db_path: Path | None = None,
    auto_start_worker: bool = True,
    parallel_jobs: int = 1,
    static_dir: Path | None = None,
    env_local_path: Path | None = None,
    chrome_profiles_root: Path | None = None,
    models_root: Path | None = None,
    model_catalog_path: Path | None = None,
) -> FastAPI:
    """Create and wire the AutoDub Studio local FastAPI application."""
    resolved_env_local = (env_local_path or DEFAULT_ENV_LOCAL_PATH).resolve()
    load_local_secrets(env_path=resolved_env_local)

    resolved_workspaces = (
        workspaces_root
        or Path(os.environ.get("AUTODUB_WORKSPACES_DIR", str(Path.cwd() / "workspaces")))
    ).resolve()
    resolved_db = (
        db_path
        or Path(os.environ.get("AUTODUB_QUEUE_DB", str(resolved_workspaces / "queue.sqlite3")))
    ).resolve()
    resolved_chrome_profiles = (chrome_profiles_root or DEFAULT_CHROME_PROFILES_ROOT).resolve()
    resolved_models_root = (models_root or DEFAULT_MODELS_ROOT).resolve()
    resolved_catalog_path = (model_catalog_path or DEFAULT_CATALOG_PATH).resolve()

    store = ProjectStore(resolved_workspaces)
    registry = create_default_registry()
    runner = PipelineRunner(store, registry=registry)
    event_bus = EventBus()
    queue_db = QueueDB(resolved_db)
    worker = QueueWorker(
        queue_db,
        runner,
        event_bus,
        parallel_jobs=parallel_jobs,
    )
    model_manager = ModelManager(
        catalog_path=resolved_catalog_path,
        models_root=resolved_models_root,
        event_bus=event_bus,
    )
    download_tasks: dict[str, asyncio.Task[None]] = {}
    download_states: dict[str, dict[str, Any]] = {}
    chrome_login_tasks: dict[str, asyncio.Task[None]] = {}

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        loop = asyncio.get_running_loop()
        event_bus.bind_loop(loop)
        if auto_start_worker:
            recovered = await worker.start()
        else:
            await queue_db.initialize()
            recovered = await queue_db.recover_interrupted_jobs()
            if recovered > 0:
                event_bus.emit(
                    event_type="recovery",
                    status="recovered",
                    percent=0,
                    message=f"Recovered {recovered} interrupted job(s) on startup.",
                    extra={"recovered_count": recovered},
                )
        application.state.recovered_jobs = recovered
        try:
            yield
        finally:
            for task_map in (download_tasks, chrome_login_tasks):
                for task in list(task_map.values()):
                    if not task.done():
                        task.cancel()
            event_bus.close()
            await worker.shutdown()
            await queue_db.close()
            event_bus.unbind_loop()

    app = FastAPI(
        title="AutoDub Studio Engine",
        version="0.3.0",
        description="Local FastAPI + WebSocket engine for AutoDub Studio v2.",
        lifespan=lifespan,
    )

    # Loopback-only CORS for pywebview / local Vite desktop UI
    app.add_middleware(
        CORSMiddleware,
        allow_origin_regex=r"^https?://(127\.0\.0\.1|localhost)(:\d+)?$",
        allow_credentials=False,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=["Content-Type", "Range", "Accept"],
        expose_headers=["Content-Range", "Accept-Ranges", "Content-Length"],
    )

    # Expose engine components on app.state for programmatic tests and inspection
    app.state.store = store
    app.state.registry = registry
    app.state.runner = runner
    app.state.event_bus = event_bus
    app.state.queue_db = queue_db
    app.state.worker = worker
    app.state.model_manager = model_manager
    app.state.env_local_path = resolved_env_local
    app.state.chrome_profiles_root = resolved_chrome_profiles
    app.state.recovered_jobs = 0

    # --- Hardware & Plugins ---

    @app.get("/api/hardware")
    async def api_hardware(
        edition: Edition | None = Query(default=None),
        verify_encoders: bool = Query(default=True),
    ) -> dict[str, Any]:
        report = await asyncio.to_thread(
            probe_hardware,
            edition=edition,
            verify_encoders=verify_encoders,
        )
        return report.model_dump(mode="json")

    @app.get("/api/plugins")
    async def api_plugins(
        kind: PluginKind | None = Query(default=None),
        edition: Edition | None = Query(default=None),
        include_blocked: bool = Query(default=True, alias="all"),
    ) -> dict[str, Any]:
        active_edition = edition if edition is not None else get_edition()
        rows = registry.list_plugins(
            kind=kind,
            edition=active_edition,
            include_blocked=include_blocked,
        )
        return {
            "edition": active_edition.value,
            "plugins": [
                {
                    **meta.model_dump(mode="json"),
                    "allowed": decision.allowed,
                    "reason": decision.reason,
                    "missing_packages": list(decision.missing_packages),
                }
                for meta, decision in rows
            ],
        }

    @app.get("/api/translators/providers")
    async def api_translator_providers(
        edition: Edition | None = Query(default=None),
    ) -> dict[str, Any]:
        active_edition = edition if edition is not None else get_edition()
        is_commercial = active_edition == Edition.COMMERCIAL
        return {
            "edition": active_edition.value,
            "providers": [
                {
                    "id": "gemini",
                    "engine": "translate.llm_api",
                    "name": "Gemini API (Google AI)",
                    "supports_failover": False,
                    "commercial_ok": True,
                    "allowed": True,
                },
                {
                    "id": "openai_compatible",
                    "engine": "translate.llm_api",
                    "name": "OpenAI / DeepSeek / Ollama",
                    "supports_failover": False,
                    "commercial_ok": True,
                    "allowed": True,
                },
                {
                    "id": "freellmapi",
                    "engine": "translate.llm_api",
                    "name": "FreeLLMAPI (Chuỗi API miễn phí tự động chuyển dự phòng)",
                    "supports_failover": True,
                    "commercial_ok": False,
                    "allowed": not is_commercial,
                },
                {
                    "id": "chrome_web",
                    "engine": "translate.chrome_web",
                    "name": "Trình duyệt Chrome (Google AI Studio / Gemini Web)",
                    "supports_failover": False,
                    "commercial_ok": False,
                    "allowed": not is_commercial,
                },
            ],
        }

    # --- TTS Voices & Live Preview ---

    @app.get("/api/tts/voices")
    async def api_list_tts_voices(
        plugin_id: str | None = Query(default=None),
        lang: str | None = Query(default=None),
    ) -> dict[str, Any]:
        normalized_plugin = normalize_tts_plugin_id(plugin_id) if plugin_id else None
        voices = list_tts_voices(plugin_id=normalized_plugin, lang=lang)
        return {
            "plugin_id": normalized_plugin,
            "lang": lang,
            "voices": voices,
        }

    @app.post("/api/tts/preview")
    async def api_tts_preview(payload: TtsPreviewRequest) -> Response:
        normalized_plugin = normalize_tts_plugin_id(payload.plugin_id)
        try:
            meta = registry.get_metadata(normalized_plugin)
        except KeyError as exc:
            raise HTTPException(
                status_code=404,
                detail=f"Unknown TTS plugin '{payload.plugin_id}'.",
            ) from exc

        if meta.kind != PluginKind.TTS:
            raise HTTPException(
                status_code=400,
                detail=f"Plugin '{normalized_plugin}' is not a TTS plugin (kind={meta.kind.value}).",
            )

        active_edition = payload.edition if payload.edition is not None else get_edition()
        try:
            plugin = registry.create(normalized_plugin, edition=active_edition)
        except LicenseError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except ModuleNotFoundError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc

        if not isinstance(plugin, TTSEngine):
            raise HTTPException(
                status_code=400,
                detail=f"Plugin '{normalized_plugin}' does not implement TTSEngine.",
            )

        try:
            wav_bytes = await asyncio.to_thread(
                _synthesize_preview_bytes,
                plugin,
                text=payload.text,
                voice_id=payload.voice_id,
                speed=payload.speed,
                language=payload.language,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except (ModuleNotFoundError, FileNotFoundError) as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(
                status_code=500,
                detail=f"TTS preview synthesis failed: {exc}",
            ) from exc

        return Response(
            content=wav_bytes,
            media_type="audio/wav",
            headers={"Cache-Control": "no-store"},
        )

    # --- Model Catalog & Streaming Downloads ---

    @app.get("/api/models")
    async def api_list_models(
        edition: Edition | None = Query(default=None),
    ) -> dict[str, Any]:
        active_edition = edition if edition is not None else get_edition()
        raw_models = model_manager.list_models(edition=active_edition)
        enriched: list[dict[str, Any]] = []
        for item in raw_models:
            model_id = str(item["id"])
            dl_state = download_states.get(model_id)
            is_downloading = bool(dl_state and dl_state.get("active"))
            if is_downloading:
                status = "downloading"
            elif item["installed"]:
                status = "installed"
            elif not item["verified"] or not item["sha256"]:
                status = "unverified"
            else:
                status = "ready"

            enriched.append(
                {
                    **item,
                    "status": status,
                    "progress_percent": int(dl_state.get("percent", 0)) if dl_state else (100 if item["installed"] else 0),
                    "error": dl_state.get("error") if dl_state else None,
                }
            )
        return {
            "edition": active_edition.value,
            "models": enriched,
        }

    @app.post("/api/models/{model_id}/download", status_code=202)
    async def api_download_model(
        model_id: str,
        payload: ModelDownloadRequest | None = None,
    ) -> dict[str, Any]:
        req = payload or ModelDownloadRequest()
        active_edition = req.edition if req.edition is not None else get_edition()

        try:
            entry = model_manager.get_entry(model_id)
        except ModelNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc

        if not entry.verified or not entry.sha256:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Model '{entry.id}' is marked unverified or lacks a SHA-256 checksum "
                    "in runtime/model_catalog.json."
                ),
            )
        if active_edition == Edition.COMMERCIAL and not entry.commercial_ok:
            raise HTTPException(
                status_code=403,
                detail=(
                    f"Model '{entry.id}' ({entry.license_spdx}) is blocked in "
                    "AUTODUB_EDITION=commercial."
                ),
            )

        existing_task = download_tasks.get(entry.id)
        if existing_task is not None and not existing_task.done():
            return {
                "model_id": entry.id,
                "status": "downloading",
                "message": f"Model '{entry.id}' download is already in progress.",
            }

        target_path = model_manager.resolve_model_path(entry)
        if target_path.is_file() and not req.force:
            return {
                "model_id": entry.id,
                "status": "installed",
                "message": f"Model '{entry.id}' is already installed.",
                "local_path": str(target_path),
            }

        download_states[entry.id] = {"active": True, "percent": 0, "error": None}
        event_bus.emit(
            event_type="model_download_progress",
            stage="model_download",
            percent=0,
            status="downloading",
            message=f"Starting download for model '{entry.id}'...",
            extra={"model_id": entry.id},
        )

        async def _run_download() -> None:
            def _on_progress(downloaded: int, total: int | None) -> None:
                pct = (
                    int(min(100, round(downloaded * 100.0 / total)))
                    if total and total > 0
                    else 0
                )
                download_states[entry.id] = {
                    "active": True,
                    "percent": pct,
                    "error": None,
                }

            try:
                await asyncio.to_thread(
                    model_manager.download_model,
                    entry.id,
                    edition=active_edition,
                    force=req.force,
                    on_progress=_on_progress,
                )
                download_states[entry.id] = {
                    "active": False,
                    "percent": 100,
                    "error": None,
                }
            except (ModelUnverifiedError, ModelChecksumError, LicenseError, Exception) as exc:
                download_states[entry.id] = {
                    "active": False,
                    "percent": 0,
                    "error": str(exc),
                }
                event_bus.emit(
                    event_type="model_download_progress",
                    stage="model_download",
                    percent=0,
                    status="failed",
                    message=f"Model '{entry.id}' download failed: {exc}",
                    extra={"model_id": entry.id, "error": str(exc)},
                )
            finally:
                download_tasks.pop(entry.id, None)

        download_tasks[entry.id] = asyncio.create_task(_run_download())
        return {
            "model_id": entry.id,
            "status": "downloading",
            "message": f"Download started for model '{entry.id}'. Track progress on /ws/events.",
        }

    # --- Chrome Persistent Profiles (Personal Edition Only) ---

    @app.get("/api/chrome/profiles")
    async def api_list_chrome_profiles() -> dict[str, Any]:
        profiles = list_chrome_profiles(profiles_root=resolved_chrome_profiles)
        return {
            "profiles_root": str(resolved_chrome_profiles),
            "profiles": profiles,
        }

    @app.post("/api/chrome/profiles", status_code=201)
    async def api_create_chrome_profile(payload: CreateChromeProfileRequest) -> dict[str, Any]:
        try:
            created = create_chrome_profile(
                payload.name,
                profiles_root=resolved_chrome_profiles,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        return created

    @app.post("/api/chrome/profiles/{name}/login", status_code=202)
    async def api_login_chrome_profile(
        name: str,
        payload: ChromeLoginRequest | None = None,
    ) -> dict[str, Any]:
        req = payload or ChromeLoginRequest()
        active_edition = req.edition if req.edition is not None else get_edition()
        if active_edition == Edition.COMMERCIAL:
            raise HTTPException(
                status_code=403,
                detail=(
                    "Chrome Web Translator login is restricted to AUTODUB_EDITION=personal "
                    "and permanently blocked in commercial builds."
                ),
            )

        try:
            profile_dir = resolve_chrome_profile_path(
                name,
                profiles_root=resolved_chrome_profiles,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if req.target_url and not req.target_url.startswith(("https://", "http://")):
            raise HTTPException(
                status_code=400,
                detail="target_url must start with 'http://' or 'https://'.",
            )

        if importlib.util.find_spec("patchright") is None:
            raise HTTPException(
                status_code=503,
                detail=(
                    "Optional package 'patchright' is not installed. "
                    "Install via: pip install patchright && patchright install chrome"
                ),
            )

        existing = chrome_login_tasks.get(profile_dir.name)
        if existing is not None and not existing.done():
            return {
                "profile": profile_dir.name,
                "status": "already_open",
                "message": f"Chrome login window for profile '{profile_dir.name}' is already open.",
            }

        profile_dir.mkdir(parents=True, exist_ok=True)
        from engine.plugins.trans_chrome_web.adapter import ChromeWebTranslator

        def _launch_login_window() -> None:
            translator = ChromeWebTranslator(profiles_root=resolved_chrome_profiles)
            try:
                translator.open_for_manual_login(
                    profile_dir.name,
                    target_name=req.target_name,
                    target_url=req.target_url,
                    wait_for_close=True,
                )
                event_bus.emit(
                    event_type="chrome_login",
                    status="done",
                    percent=100,
                    message=f"Chrome manual login session closed for profile '{profile_dir.name}'.",
                    extra={"profile": profile_dir.name},
                )
            except Exception as exc:
                event_bus.emit(
                    event_type="chrome_login",
                    status="failed",
                    percent=0,
                    message=f"Chrome manual login failed for '{profile_dir.name}': {exc}",
                    extra={"profile": profile_dir.name, "error": str(exc)},
                )
            finally:
                translator.unload()

        async def _run_login() -> None:
            try:
                await asyncio.to_thread(_launch_login_window)
            finally:
                chrome_login_tasks.pop(profile_dir.name, None)

        event_bus.emit(
            event_type="chrome_login",
            status="running",
            percent=0,
            message=f"Opening persistent Chrome window for profile '{profile_dir.name}'...",
            extra={"profile": profile_dir.name},
        )
        chrome_login_tasks[profile_dir.name] = asyncio.create_task(_run_login())
        return {
            "profile": profile_dir.name,
            "path": str(profile_dir),
            "status": "launched",
            "message": (
                f"Chrome login window launched for profile '{profile_dir.name}'. "
                "Sign in and close the Chrome window when finished."
            ),
        }

    # --- Local Secrets Settings (`runtime/.env.local`) ---

    @app.get("/api/settings/secrets")
    async def api_get_secrets_status() -> dict[str, bool]:
        return get_secrets_status(env_path=resolved_env_local)

    @app.put("/api/settings/secrets")
    async def api_update_secrets(payload: UpdateSecretsRequest) -> dict[str, bool]:
        try:
            return update_local_secrets(
                gemini_api_key=payload.gemini_api_key,
                openai_api_key=payload.openai_api_key,
                openai_base_url=payload.openai_base_url,
                env_path=resolved_env_local,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    # --- Projects, Segments, Glossary & Config ---

    @app.get("/api/projects")
    async def api_list_projects() -> dict[str, Any]:
        projects: list[dict[str, Any]] = []
        if store.workspaces_root.is_dir():
            for child in sorted(store.workspaces_root.iterdir()):
                if child.is_dir() and (child / "project.json").is_file():
                    cfg = store.load_project(child.name)
                    st = store.load_state(child.name)
                    projects.append(
                        {
                            "project_id": cfg.project_id,
                            "name": cfg.name,
                            "profile": cfg.profile.value,
                            "source_video": cfg.source_video,
                            "review_approved": st.review_approved,
                            "updated_at": cfg.updated_at,
                        }
                    )
        return {"projects": projects}

    @app.post("/api/projects", status_code=201)
    async def api_create_project(payload: CreateProjectRequest) -> dict[str, Any]:
        try:
            proj_dir = store.project_dir(payload.project_id)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        _ensure_within(proj_dir, store.workspaces_root)

        source_path = Path(payload.source_video).resolve()
        if not source_path.is_file():
            raise HTTPException(
                status_code=400,
                detail=f"Source video file not found: {source_path}",
            )

        try:
            structured_patch = build_config_overrides_patch(
                extract_mode=payload.extract_mode,
                srt_path=payload.srt_path,
                pipeline_mode=payload.pipeline_mode,
                recap_pov=payload.recap_pov,
                translator_engine=payload.translator_engine,
                translator_provider=payload.translator_provider,
                chrome_profile=payload.chrome_profile,
                tts_engine=payload.tts_engine,
                tts_voice=payload.tts_voice,
                vocal_separation_enabled=payload.vocal_separation_enabled,
                original_volume=payload.original_volume,
                bgm_volume=payload.bgm_volume,
                dub_volume=payload.dub_volume,
                audio_ducking=payload.audio_ducking,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        merged_overrides = (
            deep_merge(payload.overrides, structured_patch)
            if structured_patch
            else dict(payload.overrides)
        )

        profile = payload.profile
        if profile is None:
            hw = await asyncio.to_thread(probe_hardware, verify_encoders=False)
            profile = hw.recommended_profile

        config = ProjectConfig(
            project_id=payload.project_id,
            name=payload.name or payload.project_id,
            source_video=str(source_path),
            profile=profile,
            source_lang=payload.source_lang,
            target_lang=payload.target_lang,
            overrides=merged_overrides,
            roi_boxes=payload.roi_boxes,
            timeline_cuts=payload.timeline_cuts,
        )
        workspace_dir = store.init_workspace(config)
        saved = store.load_project(config.project_id)
        state = store.load_state(config.project_id)
        return {
            "project": saved.model_dump(mode="json"),
            "workspace": str(workspace_dir),
            "resolved_config": resolve_project_config(saved.profile, saved.overrides),
            "state": state.model_dump(mode="json"),
        }

    @app.get("/api/projects/{project_id}")
    async def api_get_project(project_id: str) -> dict[str, Any]:
        _resolve_project_dir_or_404(store, project_id)
        project = store.load_project(project_id)
        state = store.load_state(project_id)
        segments_doc = store.load_segments(project_id)
        return {
            "project": project.model_dump(mode="json"),
            "resolved_config": resolve_project_config(project.profile, project.overrides),
            "state": state.model_dump(mode="json"),
            "segment_count": len(segments_doc.segments),
        }

    @app.get("/api/projects/{project_id}/segments")
    async def api_get_segments(project_id: str) -> dict[str, Any]:
        _resolve_project_dir_or_404(store, project_id)
        doc = store.load_segments(project_id)
        return doc.model_dump(mode="json")

    @app.put("/api/projects/{project_id}/segments")
    async def api_put_segments(
        project_id: str,
        payload: UpdateSegmentsRequest,
    ) -> dict[str, Any]:
        _resolve_project_dir_or_404(store, project_id)
        updated = SegmentsDocument(
            project_id=project_id,
            segments=payload.segments,
        )
        store.save_segments(updated)
        return updated.model_dump(mode="json")

    @app.get("/api/projects/{project_id}/glossary")
    async def api_get_glossary(project_id: str) -> dict[str, Any]:
        _resolve_project_dir_or_404(store, project_id)
        glossary = store.load_glossary(project_id)
        return glossary.model_dump(mode="json")

    @app.put("/api/projects/{project_id}/glossary")
    async def api_put_glossary(
        project_id: str,
        payload: UpdateGlossaryRequest,
    ) -> dict[str, Any]:
        _resolve_project_dir_or_404(store, project_id)
        updated = GlossaryDocument(
            project_id=project_id,
            characters=payload.characters,
            pronouns=payload.pronouns,
            terms=payload.terms,
            entries=payload.entries,
        )
        store.save_glossary(updated)
        return updated.model_dump(mode="json")

    @app.put("/api/projects/{project_id}/config")
    async def api_put_config(
        project_id: str,
        payload: UpdateConfigRequest,
    ) -> dict[str, Any]:
        _resolve_project_dir_or_404(store, project_id)
        project = store.load_project(project_id)
        updates: dict[str, Any] = {}
        if payload.name is not None:
            updates["name"] = payload.name
        if payload.profile is not None:
            updates["profile"] = payload.profile
        if payload.source_lang is not None:
            updates["source_lang"] = payload.source_lang
        if payload.target_lang is not None:
            updates["target_lang"] = payload.target_lang

        try:
            structured_patch = build_config_overrides_patch(
                extract_mode=payload.extract_mode,
                srt_path=payload.srt_path,
                pipeline_mode=payload.pipeline_mode,
                recap_pov=payload.recap_pov,
                translator_engine=payload.translator_engine,
                translator_provider=payload.translator_provider,
                chrome_profile=payload.chrome_profile,
                tts_engine=payload.tts_engine,
                tts_voice=payload.tts_voice,
                vocal_separation_enabled=payload.vocal_separation_enabled,
                original_volume=payload.original_volume,
                bgm_volume=payload.bgm_volume,
                dub_volume=payload.dub_volume,
                audio_ducking=payload.audio_ducking,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        if payload.overrides is not None or structured_patch:
            base_overrides = (
                deep_merge(project.overrides, payload.overrides)
                if payload.overrides is not None and payload.merge_overrides
                else (
                    dict(payload.overrides)
                    if payload.overrides is not None
                    else dict(project.overrides)
                )
            )
            updates["overrides"] = (
                deep_merge(base_overrides, structured_patch)
                if structured_patch
                else base_overrides
            )

        if payload.roi_boxes is not None:
            updates["roi_boxes"] = payload.roi_boxes
        if payload.timeline_cuts is not None:
            updates["timeline_cuts"] = payload.timeline_cuts

        updated = project.model_copy(update=updates)
        store.save_project(updated)
        reloaded = store.load_project(project_id)
        return {
            "project": reloaded.model_dump(mode="json"),
            "resolved_config": resolve_project_config(reloaded.profile, reloaded.overrides),
        }

    # --- Review Approval & Re-Export ---

    @app.post("/api/projects/{project_id}/approve")
    async def api_approve_project(
        project_id: str,
        payload: ApproveRequest | None = None,
    ) -> dict[str, Any]:
        _resolve_project_dir_or_404(store, project_id)
        req = payload or ApproveRequest()
        state = runner.approve_review(project_id)
        job: JobRecord | None = None
        if req.enqueue:
            job = await queue_db.enqueue(
                project_id,
                priority=req.priority,
                edition=req.edition,
                detail="approved_resume",
            )
            worker.notify()
        return {
            "project_id": project_id,
            "review_approved": state.review_approved,
            "job": job.model_dump(mode="json") if job is not None else None,
        }

    @app.post("/api/projects/{project_id}/re-export")
    async def api_re_export_project(
        project_id: str,
        payload: ReExportRequest | None = None,
    ) -> dict[str, Any]:
        _resolve_project_dir_or_404(store, project_id)
        req = payload or ReExportRequest()
        compose_patch: dict[str, Any] = {}
        if req.burn_subtitles is not None:
            compose_patch["burn_subtitles"] = req.burn_subtitles
        if req.neon is not None:
            compose_patch["neon"] = req.neon
        if req.neon_hex is not None:
            compose_patch["neon_hex"] = req.neon_hex
        if req.font_name is not None:
            compose_patch["font_name"] = req.font_name
        if req.font_size is not None:
            compose_patch["font_size"] = req.font_size
        if req.primary_hex is not None:
            compose_patch["primary_hex"] = req.primary_hex
        if req.outline_hex is not None:
            compose_patch["outline_hex"] = req.outline_hex
        if req.back_hex is not None:
            compose_patch["back_hex"] = req.back_hex
        if req.opacity is not None:
            compose_patch["opacity"] = req.opacity
        if req.margin_v is not None:
            compose_patch["margin_v"] = req.margin_v
        if req.mirror is not None:
            compose_patch["mirror"] = req.mirror
        if req.playback_speed is not None:
            compose_patch["playback_speed"] = req.playback_speed
        if req.logo_path is not None:
            compose_patch["logo_path"] = req.logo_path
        if req.original_volume is not None:
            compose_patch["original_volume"] = req.original_volume
        if req.bgm_volume is not None:
            compose_patch["bgm_volume"] = req.bgm_volume
        if req.dub_volume is not None:
            compose_patch["dub_volume"] = req.dub_volume
        if req.audio_ducking is not None:
            compose_patch["audio_ducking"] = req.audio_ducking
        if req.quality_preset is not None:
            if req.quality_preset not in {"fast", "balanced", "quality"}:
                raise HTTPException(
                    status_code=400,
                    detail="quality_preset must be one of: fast, balanced, quality.",
                )
            compose_patch["quality_preset"] = req.quality_preset

        if compose_patch:
            project = store.load_project(project_id)
            project.overrides = deep_merge(project.overrides, {"compose": compose_patch})
            store.save_project(project)

        job = await queue_db.enqueue(
            project_id,
            priority=req.priority,
            force_stages=["compose"],
            edition=req.edition,
            detail="re_export",
        )
        worker.notify()
        return {
            "project_id": project_id,
            "job": job.model_dump(mode="json"),
        }

    # --- Batch Queue Endpoints ---

    @app.post("/api/queue", status_code=201)
    async def api_enqueue_job(payload: EnqueueJobRequest) -> dict[str, Any]:
        _resolve_project_dir_or_404(store, payload.project_id)
        if payload.until_stage is not None and payload.until_stage not in STAGE_NAMES:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown until_stage '{payload.until_stage}'. Valid: {', '.join(STAGE_NAMES)}",
            )
        invalid_forced = [s for s in payload.force_stages if s not in STAGE_NAMES]
        if invalid_forced:
            raise HTTPException(
                status_code=400,
                detail=f"Unknown force_stages: {', '.join(invalid_forced)}",
            )

        job = await queue_db.enqueue(
            payload.project_id,
            priority=payload.priority,
            until_stage=payload.until_stage,
            force_run=payload.force_run,
            force_stages=payload.force_stages,
            edition=payload.edition,
        )
        worker.notify()
        event_bus.emit(
            event_type="queue",
            job_id=job.id,
            project_id=job.project_id,
            status="queued",
            percent=0,
            message=f"Queued job '{job.id[:8]}' for project '{job.project_id}'.",
        )
        return job.model_dump(mode="json")

    @app.get("/api/queue", response_model=QueueSnapshotResponse)
    async def api_list_queue(
        status: JobStatus | None = Query(default=None),
        limit: int = Query(default=200, ge=1, le=1000),
    ) -> QueueSnapshotResponse:
        jobs = await queue_db.list_jobs(status=status, limit=limit)
        return QueueSnapshotResponse(
            parallel_jobs=worker.parallel_jobs,
            worker_running=worker.is_running,
            worker_paused=worker.is_paused,
            active_job_ids=worker.active_job_ids,
            jobs=jobs,
        )

    @app.post("/api/queue/start")
    async def api_start_queue() -> dict[str, Any]:
        recovered = await worker.start()
        return {
            "worker_running": worker.is_running,
            "worker_paused": worker.is_paused,
            "recovered_jobs": recovered,
        }

    @app.post("/api/queue/pause")
    async def api_pause_queue() -> dict[str, Any]:
        await worker.pause()
        return {
            "worker_running": worker.is_running,
            "worker_paused": worker.is_paused,
        }

    @app.delete("/api/queue/{job_id}")
    async def api_delete_queue_job(job_id: str) -> dict[str, Any]:
        outcome = await queue_db.delete_job(job_id)
        if outcome == "not_found":
            raise HTTPException(status_code=404, detail=f"Job '{job_id}' not found.")
        return {"job_id": job_id, "outcome": outcome}

    # --- Media Streaming with HTTP Range 206 ---

    @app.get("/api/media/{project_id}/{kind}")
    async def api_stream_media(
        project_id: str,
        kind: str,
        range_header: str | None = Header(default=None, alias="Range"),
    ) -> Response:
        file_path, mime_type = _resolve_media_file(store, project_id, kind)
        file_size = file_path.stat().st_size

        if range_header:
            byte_range = _parse_byte_range(range_header, file_size)
            if byte_range is None:
                return Response(
                    status_code=416,
                    headers={
                        "Content-Range": f"bytes */{file_size}",
                        "Accept-Ranges": "bytes",
                    },
                )
            start, end = byte_range
            content_length = end - start + 1
            return StreamingResponse(
                _iter_file_range(file_path, start, end),
                status_code=206,
                media_type=mime_type,
                headers={
                    "Content-Range": f"bytes {start}-{end}/{file_size}",
                    "Accept-Ranges": "bytes",
                    "Content-Length": str(content_length),
                    "Cache-Control": "no-store",
                },
            )

        return StreamingResponse(
            _iter_file_range(file_path, 0, max(0, file_size - 1)),
            status_code=200,
            media_type=mime_type,
            headers={
                "Accept-Ranges": "bytes",
                "Content-Length": str(file_size),
                "Cache-Control": "no-store",
            },
        )

    # --- Real-Time WebSocket Events ---

    @app.websocket("/ws/events")
    async def ws_events(websocket: WebSocket) -> None:
        await websocket.accept()
        replay = websocket.query_params.get("replay", "false").lower() == "true"
        sub_queue = event_bus.register()

        try:
            hello = ProgressEvent(
                event_type="system",
                status="connected",
                percent=0,
                message="Connected to AutoDub Studio event stream.",
                extra={
                    "parallel_jobs": worker.parallel_jobs,
                    "worker_paused": worker.is_paused,
                },
            )
            await websocket.send_json(hello.model_dump(mode="json"))

            if replay:
                for past_event in event_bus.get_history():
                    await websocket.send_json(past_event.model_dump(mode="json"))

            while True:
                send_task: asyncio.Task[ProgressEvent | None] = asyncio.create_task(sub_queue.get())
                recv_task: asyncio.Task[str] = asyncio.create_task(websocket.receive_text())
                done, pending = await asyncio.wait(
                    {send_task, recv_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()
                    try:
                        await task
                    except (asyncio.CancelledError, Exception):
                        continue

                if recv_task in done:
                    try:
                        inbound = recv_task.result()
                    except WebSocketDisconnect:
                        break
                    if inbound.strip().lower() == "ping":
                        await websocket.send_json(
                            ProgressEvent(
                                event_type="system",
                                status="pong",
                                percent=0,
                                message="pong",
                            ).model_dump(mode="json")
                        )

                if send_task in done:
                    event = send_task.result()
                    if event is None:
                        await websocket.close(code=1001)
                        break
                    await websocket.send_json(event.model_dump(mode="json"))
        except WebSocketDisconnect:
            return
        finally:
            event_bus.unregister(sub_queue)

    # --- Optional Desktop UI Static SPA Serving (apps/desktop/dist) ---
    resolved_static = static_dir
    if resolved_static is None:
        default_dist = Path(__file__).resolve().parents[1] / "apps" / "desktop" / "dist"
        if (default_dist / "index.html").is_file():
            resolved_static = default_dist

    if resolved_static is not None and (resolved_static / "index.html").is_file():
        dist_root = resolved_static.resolve()
        index_html = dist_root / "index.html"

        @app.get("/", include_in_schema=False)
        async def serve_spa_root() -> FileResponse:
            return FileResponse(index_html)

        @app.get("/{full_path:path}", include_in_schema=False)
        async def serve_spa_asset(full_path: str) -> FileResponse:
            if full_path.startswith("api/") or full_path == "api" or full_path.startswith("ws/"):
                raise HTTPException(status_code=404, detail="Not found.")
            candidate = (dist_root / full_path).resolve()
            if candidate.is_relative_to(dist_root) and candidate.is_file():
                return FileResponse(candidate)
            return FileResponse(index_html)

    return app


app = create_app()


def main() -> None:
    """Launch uvicorn bound strictly to loopback 127.0.0.1 (Windows ProactorEventLoop safe)."""
    import uvicorn

    host = os.environ.get("AUTODUB_HOST", DEFAULT_HOST)
    port = int(os.environ.get("AUTODUB_PORT", str(DEFAULT_PORT)))
    uvicorn.run(
        "engine.main:app",
        host=host,
        port=port,
        reload=False,
        loop="asyncio",
        log_level="info",
    )


if __name__ == "__main__":
    main()
