"""Async SQLite batch queue (`aiosqlite`) with VRAM-safe sequential execution & crash recovery.

Implements Skill 02 section 5:
  - Defaults to `parallel_jobs = 1` to avoid GPU VRAM contention.
  - Runs `recover_interrupted_jobs()` immediately on Engine startup:
      `UPDATE jobs SET status = 'queued', detail = 'recovered_after_crash' WHERE status = 'running'`
  - All SQL queries are strictly parameterized and WAL mode is enabled for Windows durability.
  - Executes heavy `PipelineRunner.run()` inside `asyncio.to_thread()` so FastAPI stays responsive.
"""

from __future__ import annotations

import asyncio
import json
import uuid
from pathlib import Path
from typing import Any, Literal

import aiosqlite
from pydantic import BaseModel, ConfigDict, Field

from engine.contracts.schemas import Edition, utc_now_iso
from engine.core.event_bus import EventBus
from engine.core.pipeline_runner import PipelineRunner

JobStatus = Literal["queued", "running", "paused", "done", "failed", "cancelled"]

_CREATE_JOBS_SQL = """
CREATE TABLE IF NOT EXISTS jobs (
    id TEXT PRIMARY KEY,
    project_id TEXT NOT NULL,
    status TEXT NOT NULL,
    priority INTEGER NOT NULL DEFAULT 0,
    until_stage TEXT,
    force_run INTEGER NOT NULL DEFAULT 0,
    force_stages_json TEXT NOT NULL DEFAULT '[]',
    edition TEXT,
    current_stage TEXT,
    progress_percent INTEGER NOT NULL DEFAULT 0,
    detail TEXT NOT NULL DEFAULT '',
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT
);
"""

_CREATE_INDEX_SQL = """
CREATE INDEX IF NOT EXISTS idx_jobs_status_priority_created
ON jobs (status, priority DESC, created_at ASC);
"""


class JobRecord(BaseModel):
    """Pydantic v2 representation of a single row in the SQLite `jobs` queue."""

    model_config = ConfigDict(extra="forbid")

    id: str
    project_id: str
    status: JobStatus
    priority: int = 0
    until_stage: str | None = None
    force_run: bool = False
    force_stages: list[str] = Field(default_factory=list)
    edition: str | None = None
    current_stage: str | None = None
    progress_percent: int = Field(default=0, ge=0, le=100)
    detail: str = ""
    error: str | None = None
    created_at: str
    updated_at: str
    started_at: str | None = None
    finished_at: str | None = None


def _row_to_job(row: aiosqlite.Row) -> JobRecord:
    """Convert an aiosqlite Row mapping into a validated JobRecord."""
    force_stages_raw = row["force_stages_json"] or "[]"
    try:
        parsed_stages = json.loads(force_stages_raw)
        force_stages = [str(item) for item in parsed_stages] if isinstance(parsed_stages, list) else []
    except ValueError:
        force_stages = []

    return JobRecord(
        id=str(row["id"]),
        project_id=str(row["project_id"]),
        status=row["status"],
        priority=int(row["priority"]),
        until_stage=row["until_stage"],
        force_run=bool(row["force_run"]),
        force_stages=force_stages,
        edition=row["edition"],
        current_stage=row["current_stage"],
        progress_percent=max(0, min(100, int(row["progress_percent"]))),
        detail=str(row["detail"] or ""),
        error=row["error"],
        created_at=str(row["created_at"]),
        updated_at=str(row["updated_at"]),
        started_at=row["started_at"],
        finished_at=row["finished_at"],
    )


class QueueDB:
    """Async SQLite repository managing batch dubbing jobs with crash recovery."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path.resolve()
        self._write_lock: asyncio.Lock | None = None
        self._write_lock_loop: asyncio.AbstractEventLoop | None = None

    def _get_write_lock(self) -> asyncio.Lock:
        """Return an asyncio.Lock bound to the currently running event loop."""
        running_loop = asyncio.get_running_loop()
        if self._write_lock is None or self._write_lock_loop is not running_loop:
            self._write_lock = asyncio.Lock()
            self._write_lock_loop = running_loop
        return self._write_lock

    @property
    def db_path(self) -> Path:
        """Return the resolved filesystem path to the SQLite database file."""
        return self._db_path

    async def _connect(self) -> aiosqlite.Connection:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = await aiosqlite.connect(str(self._db_path), timeout=15.0)
        conn.row_factory = aiosqlite.Row
        await conn.execute("PRAGMA journal_mode=WAL;")
        await conn.execute("PRAGMA synchronous=NORMAL;")
        await conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    async def initialize(self) -> None:
        """Create schema and indexes if they do not already exist."""
        async with self._get_write_lock():
            conn = await self._connect()
            try:
                await conn.execute(_CREATE_JOBS_SQL)
                await conn.execute(_CREATE_INDEX_SQL)
                await conn.commit()
            finally:
                await conn.close()

    async def close(self) -> None:
        """Flush SQLite WAL journal cleanly so Windows releases all file handles on exit."""
        if not self._db_path.exists():
            return
        async with self._get_write_lock():
            conn = await aiosqlite.connect(str(self._db_path), timeout=5.0)
            try:
                await conn.execute("PRAGMA busy_timeout=3000;")
                await conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
                await conn.commit()
            except Exception as exc:
                _ = exc
            finally:
                await conn.close()

    async def recover_interrupted_jobs(self) -> int:
        """Recover all jobs stuck in `running` state back to `queued` after an abrupt crash."""
        now = utc_now_iso()
        async with self._get_write_lock():
            conn = await self._connect()
            try:
                cursor = await conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'queued',
                        detail = 'recovered_after_crash',
                        updated_at = ?
                    WHERE status = 'running'
                    """,
                    (now,),
                )
                recovered = cursor.rowcount if cursor.rowcount is not None and cursor.rowcount > 0 else 0
                await conn.commit()
                return recovered
            finally:
                await conn.close()

    async def enqueue(
        self,
        project_id: str,
        *,
        priority: int = 0,
        until_stage: str | None = None,
        force_run: bool = False,
        force_stages: list[str] | None = None,
        edition: Edition | str | None = None,
        detail: str = "queued",
    ) -> JobRecord:
        """Insert a new queued job row and return its JobRecord."""
        job_id = uuid.uuid4().hex
        now = utc_now_iso()
        edition_val = edition.value if isinstance(edition, Edition) else edition
        stages_json = json.dumps(force_stages or [], ensure_ascii=False)

        async with self._get_write_lock():
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    INSERT INTO jobs (
                        id, project_id, status, priority, until_stage,
                        force_run, force_stages_json, edition, current_stage,
                        progress_percent, detail, error, created_at, updated_at,
                        started_at, finished_at
                    ) VALUES (?, ?, 'queued', ?, ?, ?, ?, ?, NULL, 0, ?, NULL, ?, ?, NULL, NULL)
                    """,
                    (
                        job_id,
                        project_id,
                        int(priority),
                        until_stage,
                        1 if force_run else 0,
                        stages_json,
                        edition_val,
                        detail,
                        now,
                        now,
                    ),
                )
                await conn.commit()
                cursor = await conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
                row = await cursor.fetchone()
                assert row is not None
                return _row_to_job(row)
            finally:
                await conn.close()

    async def get_job(self, job_id: str) -> JobRecord | None:
        """Fetch a single job by ID, or None if not found."""
        conn = await self._connect()
        try:
            cursor = await conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
            row = await cursor.fetchone()
            return _row_to_job(row) if row is not None else None
        finally:
            await conn.close()

    async def list_jobs(
        self,
        *,
        status: JobStatus | None = None,
        limit: int = 200,
    ) -> list[JobRecord]:
        """List jobs ordered by priority and creation time."""
        conn = await self._connect()
        try:
            if status is not None:
                cursor = await conn.execute(
                    """
                    SELECT * FROM jobs
                    WHERE status = ?
                    ORDER BY priority DESC, created_at ASC
                    LIMIT ?
                    """,
                    (status, max(1, int(limit))),
                )
            else:
                cursor = await conn.execute(
                    """
                    SELECT * FROM jobs
                    ORDER BY created_at DESC
                    LIMIT ?
                    """,
                    (max(1, int(limit)),),
                )
            rows = await cursor.fetchall()
            return [_row_to_job(row) for row in rows]
        finally:
            await conn.close()

    async def claim_next_job(self) -> JobRecord | None:
        """Atomically claim the next queued job and transition it to `running`."""
        now = utc_now_iso()
        async with self._get_write_lock():
            conn = await self._connect()
            try:
                cursor = await conn.execute(
                    """
                    SELECT * FROM jobs
                    WHERE status = 'queued'
                    ORDER BY priority DESC, created_at ASC
                    LIMIT 1
                    """
                )
                row = await cursor.fetchone()
                if row is None:
                    return None
                job_id = str(row["id"])
                prior_detail = str(row["detail"] or "")
                next_detail = (
                    "resumed_after_crash"
                    if prior_detail == "recovered_after_crash"
                    else "running"
                )
                await conn.execute(
                    """
                    UPDATE jobs
                    SET status = 'running',
                        detail = ?,
                        error = NULL,
                        started_at = COALESCE(started_at, ?),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (next_detail, now, now, job_id),
                )
                await conn.commit()
                cursor2 = await conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
                claimed = await cursor2.fetchone()
                assert claimed is not None
                return _row_to_job(claimed)
            finally:
                await conn.close()

    async def update_progress(
        self,
        job_id: str,
        *,
        current_stage: str | None = None,
        progress_percent: int | None = None,
        detail: str | None = None,
    ) -> None:
        """Persist stage/percent updates for a running job."""
        now = utc_now_iso()
        async with self._get_write_lock():
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    UPDATE jobs
                    SET current_stage = COALESCE(?, current_stage),
                        progress_percent = COALESCE(?, progress_percent),
                        detail = COALESCE(?, detail),
                        updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        current_stage,
                        max(0, min(100, int(progress_percent))) if progress_percent is not None else None,
                        detail,
                        now,
                        job_id,
                    ),
                )
                await conn.commit()
            finally:
                await conn.close()

    async def mark_status(
        self,
        job_id: str,
        status: JobStatus,
        *,
        detail: str = "",
        error: str | None = None,
        current_stage: str | None = None,
        progress_percent: int | None = None,
    ) -> JobRecord | None:
        """Transition a job to a new lifecycle state and persist timestamps."""
        now = utc_now_iso()
        finished_at = now if status in {"done", "failed", "cancelled"} else None
        async with self._get_write_lock():
            conn = await self._connect()
            try:
                await conn.execute(
                    """
                    UPDATE jobs
                    SET status = ?,
                        detail = ?,
                        error = ?,
                        current_stage = COALESCE(?, current_stage),
                        progress_percent = COALESCE(?, progress_percent),
                        updated_at = ?,
                        finished_at = COALESCE(?, finished_at)
                    WHERE id = ?
                    """,
                    (
                        status,
                        detail,
                        error,
                        current_stage,
                        max(0, min(100, int(progress_percent))) if progress_percent is not None else None,
                        now,
                        finished_at,
                        job_id,
                    ),
                )
                await conn.commit()
                cursor = await conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,))
                row = await cursor.fetchone()
                return _row_to_job(row) if row is not None else None
            finally:
                await conn.close()

    async def delete_job(self, job_id: str) -> Literal["deleted", "cancelled", "not_found"]:
        """Delete a non-running job, or mark a running job as `cancelled`."""
        async with self._get_write_lock():
            conn = await self._connect()
            try:
                cursor = await conn.execute("SELECT status FROM jobs WHERE id = ?", (job_id,))
                row = await cursor.fetchone()
                if row is None:
                    return "not_found"
                if row["status"] == "running":
                    now = utc_now_iso()
                    await conn.execute(
                        """
                        UPDATE jobs
                        SET status = 'cancelled',
                            detail = 'cancel_requested',
                            updated_at = ?,
                            finished_at = ?
                        WHERE id = ?
                        """,
                        (now, now, job_id),
                    )
                    await conn.commit()
                    return "cancelled"
                await conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
                await conn.commit()
                return "deleted"
            finally:
                await conn.close()


class QueueWorker:
    """Sequential background worker (`parallel_jobs = 1` default) pulling jobs from QueueDB."""

    def __init__(
        self,
        queue_db: QueueDB,
        runner: PipelineRunner,
        event_bus: EventBus,
        *,
        parallel_jobs: int = 1,
        poll_interval_s: float = 0.15,
    ) -> None:
        self._queue_db = queue_db
        self._runner = runner
        self._event_bus = event_bus
        self._parallel_jobs = max(1, int(parallel_jobs))
        self._poll_interval_s = max(0.05, float(poll_interval_s))
        self._bound_loop: asyncio.AbstractEventLoop | None = None
        self._semaphore: asyncio.Semaphore | None = None
        self._paused: bool = False
        self._stop_event: asyncio.Event | None = None
        self._wake_event: asyncio.Event | None = None
        self._loop_task: asyncio.Task[None] | None = None
        self._active_tasks: set[asyncio.Task[None]] = set()
        self._active_job_ids: set[str] = set()

    def _ensure_loop_primitives(self) -> None:
        """Bind asyncio synchronization primitives to the active running event loop."""
        running_loop = asyncio.get_running_loop()
        if (
            self._bound_loop is not running_loop
            or self._semaphore is None
            or self._stop_event is None
            or self._wake_event is None
        ):
            self._bound_loop = running_loop
            self._semaphore = asyncio.Semaphore(self._parallel_jobs)
            self._stop_event = asyncio.Event()
            self._wake_event = asyncio.Event()

    @property
    def parallel_jobs(self) -> int:
        """Return configured maximum concurrent jobs (default 1 to protect VRAM)."""
        return self._parallel_jobs

    @property
    def is_paused(self) -> bool:
        """Return True when the worker is paused from claiming new queued jobs."""
        return self._paused

    @property
    def active_job_ids(self) -> list[str]:
        """Return IDs of currently executing jobs."""
        return sorted(self._active_job_ids)

    @property
    def is_running(self) -> bool:
        """Return True when the background dispatcher loop is active."""
        return self._loop_task is not None and not self._loop_task.done()

    def notify(self) -> None:
        """Wake the dispatcher loop immediately after new jobs are enqueued."""
        if self._wake_event is not None:
            self._wake_event.set()

    async def start(self) -> int:
        """Initialize DB, recover interrupted jobs, unpause, and start dispatcher loop."""
        self._ensure_loop_primitives()
        await self._queue_db.initialize()
        recovered = await self._queue_db.recover_interrupted_jobs()
        if recovered > 0:
            self._event_bus.emit(
                event_type="recovery",
                status="recovered",
                percent=0,
                message=f"Recovered {recovered} interrupted job(s) after unexpected shutdown.",
                extra={"recovered_count": recovered},
            )

        self._paused = False
        assert self._stop_event is not None and self._wake_event is not None
        self._stop_event.clear()
        if self._loop_task is None or self._loop_task.done():
            self._loop_task = asyncio.create_task(self._dispatch_loop(), name="autodub-queue-worker")
        self._wake_event.set()
        return recovered

    async def pause(self) -> None:
        """Pause claiming new jobs while allowing any active job to finish cleanly."""
        self._paused = True
        self._event_bus.emit(
            event_type="queue",
            status="paused",
            percent=0,
            message="Batch queue paused.",
        )

    async def shutdown(self) -> None:
        """Stop dispatcher loop, await in-flight tasks, and close SQLite WAL cleanly."""
        if self._stop_event is not None:
            self._stop_event.set()
        if self._wake_event is not None:
            self._wake_event.set()
        if self._loop_task is not None:
            try:
                await self._loop_task
            except asyncio.CancelledError:
                self._loop_task = None
            finally:
                self._loop_task = None
        if self._active_tasks:
            await asyncio.gather(*list(self._active_tasks), return_exceptions=True)
        await self._queue_db.close()

    async def wait_until_idle(self, *, timeout_s: float = 120.0) -> None:
        """Wait until there are no queued or running jobs (useful for tests & CLI batch)."""
        deadline = asyncio.get_running_loop().time() + timeout_s
        while True:
            queued = await self._queue_db.list_jobs(status="queued", limit=1)
            running = await self._queue_db.list_jobs(status="running", limit=1)
            if not queued and not running and not self._active_tasks:
                return
            if asyncio.get_running_loop().time() >= deadline:
                raise TimeoutError(
                    f"QueueWorker did not become idle within {timeout_s}s "
                    f"(queued={len(queued)}, running={len(running)})."
                )
            await asyncio.sleep(0.05)

    async def _dispatch_loop(self) -> None:
        """Continuously claim up to `parallel_jobs` jobs from QueueDB when not paused."""
        self._ensure_loop_primitives()
        assert self._stop_event is not None and self._wake_event is not None
        while not self._stop_event.is_set():
            if self._paused:
                self._wake_event.clear()
                try:
                    await asyncio.wait_for(self._wake_event.wait(), timeout=self._poll_interval_s)
                except asyncio.TimeoutError:
                    continue
                continue

            if len(self._active_tasks) >= self._parallel_jobs:
                await asyncio.sleep(0.05)
                continue

            job = await self._queue_db.claim_next_job()
            if job is None:
                self._wake_event.clear()
                try:
                    await asyncio.wait_for(self._wake_event.wait(), timeout=self._poll_interval_s)
                except asyncio.TimeoutError:
                    continue
                continue

            task = asyncio.create_task(self._execute_job(job), name=f"autodub-job-{job.id[:8]}")
            self._active_tasks.add(task)
            task.add_done_callback(self._active_tasks.discard)

    async def _execute_job(self, job: JobRecord) -> None:
        """Run one claimed job inside `asyncio.to_thread` with real-time progress events."""
        self._ensure_loop_primitives()
        assert self._semaphore is not None and self._wake_event is not None
        loop = asyncio.get_running_loop()
        async with self._semaphore:
            self._active_job_ids.add(job.id)
            self._event_bus.emit(
                event_type="job",
                job_id=job.id,
                project_id=job.project_id,
                stage=job.current_stage,
                percent=job.progress_percent,
                status="running",
                message=f"Started job '{job.id[:8]}' for project '{job.project_id}'.",
            )

            progress_futures: list[asyncio.Future[Any]] = []

            def _on_stage_event(payload: dict[str, Any]) -> None:
                stage_name = str(payload.get("stage") or "")
                pct = int(payload.get("percent", 0))
                st = str(payload.get("status", "running"))
                msg = str(payload.get("message", ""))

                self._event_bus.emit(
                    event_type="progress",
                    job_id=job.id,
                    project_id=job.project_id,
                    stage=stage_name,
                    percent=pct,
                    status=st,
                    message=msg,
                )
                if not loop.is_closed():
                    fut = asyncio.run_coroutine_threadsafe(
                        self._queue_db.update_progress(
                            job.id,
                            current_stage=stage_name,
                            progress_percent=pct,
                            detail=msg,
                        ),
                        loop,
                    )
                    progress_futures.append(fut)

            edition = Edition(job.edition) if job.edition else None
            force_stages_set = set(job.force_stages) if job.force_stages else None

            try:
                result = await asyncio.to_thread(
                    self._runner.run,
                    job.project_id,
                    until=job.until_stage,
                    force=job.force_run,
                    force_stages=force_stages_set,
                    edition=edition,
                    on_event=_on_stage_event,
                )

                for fut in progress_futures:
                    try:
                        await asyncio.wrap_future(fut)
                    except Exception as fut_err:
                        _ = fut_err

                if result.status == "paused":
                    await self._queue_db.mark_status(
                        job.id,
                        "paused",
                        detail=result.pause_reason or "paused_for_review",
                        current_stage=result.paused_at,
                    )
                    self._event_bus.emit(
                        event_type="job",
                        job_id=job.id,
                        project_id=job.project_id,
                        stage=result.paused_at,
                        percent=44,
                        status="paused",
                        message=result.pause_reason or "Paused at Review stage.",
                    )
                else:
                    await self._queue_db.mark_status(
                        job.id,
                        "done",
                        detail="completed",
                        current_stage="compose" if not job.until_stage else job.until_stage,
                        progress_percent=100,
                    )
                    self._event_bus.emit(
                        event_type="job",
                        job_id=job.id,
                        project_id=job.project_id,
                        stage="compose" if not job.until_stage else job.until_stage,
                        percent=100,
                        status="done",
                        message=f"Completed project '{job.project_id}'.",
                        extra={
                            "ran": result.ran,
                            "skipped": result.skipped,
                            "output_mp4": result.output_mp4,
                        },
                    )
            except Exception as exc:
                for fut in progress_futures:
                    try:
                        await asyncio.wrap_future(fut)
                    except Exception as fut_err:
                        _ = fut_err

                await self._queue_db.mark_status(
                    job.id,
                    "failed",
                    detail="failed",
                    error=str(exc),
                )
                self._event_bus.emit(
                    event_type="job",
                    job_id=job.id,
                    project_id=job.project_id,
                    stage=job.current_stage,
                    percent=job.progress_percent,
                    status="failed",
                    message=f"Job '{job.id[:8]}' failed: {exc}",
                )
            finally:
                self._active_job_ids.discard(job.id)
                self._wake_event.set()
