"""Thread-safe async EventBus streaming pipeline progress to FastAPI WebSockets.

Bridges synchronous background worker threads (`asyncio.to_thread`) into FastAPI's
asyncio event loop via `loop.call_soon_threadsafe()` without ever blocking the loop
or dropping the server under slow WebSocket consumers.
"""

from __future__ import annotations

import asyncio
import threading
from collections import deque
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from engine.contracts.schemas import utc_now_iso


class ProgressEvent(BaseModel):
    """Structured real-time progress payload streamed over WS /ws/events."""

    model_config = ConfigDict(extra="forbid")

    event_type: str = Field(default="progress", min_length=1)
    job_id: str | None = None
    project_id: str | None = None
    stage: str | None = None
    percent: int = Field(default=0, ge=0, le=100)
    status: str = Field(default="info", min_length=1)
    message: str = Field(default="")
    timestamp: str = Field(default_factory=utc_now_iso)
    extra: dict[str, Any] = Field(default_factory=dict)


class EventBus:
    """In-process pub/sub hub connecting background worker threads to WebSocket clients."""

    def __init__(self, *, history_size: int = 100) -> None:
        self._lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._subscribers: set[asyncio.Queue[ProgressEvent | None]] = set()
        self._history: deque[ProgressEvent] = deque(maxlen=max(1, history_size))

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        """Bind the active FastAPI asyncio event loop for thread-safe delivery."""
        with self._lock:
            self._loop = loop

    def unbind_loop(self) -> None:
        """Clear bound event loop during graceful shutdown."""
        with self._lock:
            self._loop = None

    def close(self) -> None:
        """Push a None shutdown sentinel to all active WebSocket subscribers."""
        with self._lock:
            subscribers = list(self._subscribers)
        for queue in subscribers:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    continue
            try:
                queue.put_nowait(None)
            except asyncio.QueueFull:
                continue

    def get_history(self) -> list[ProgressEvent]:
        """Return a snapshot of recent events in chronological order."""
        with self._lock:
            return list(self._history)

    def register(self, *, max_queue_size: int = 256) -> asyncio.Queue[ProgressEvent | None]:
        """Register a new subscriber queue bound to the current event loop."""
        queue: asyncio.Queue[ProgressEvent | None] = asyncio.Queue(maxsize=max(1, max_queue_size))
        with self._lock:
            self._subscribers.add(queue)
        return queue

    def unregister(self, queue: asyncio.Queue[ProgressEvent | None]) -> None:
        """Remove a subscriber queue on WebSocket disconnect."""
        with self._lock:
            self._subscribers.discard(queue)

    @property
    def subscriber_count(self) -> int:
        """Return the number of currently active subscribers."""
        with self._lock:
            return len(self._subscribers)

    def _dispatch_nowait(self, event: ProgressEvent) -> None:
        """Fan out event to all subscriber queues on the event-loop thread."""
        with self._lock:
            subscribers = list(self._subscribers)
        for queue in subscribers:
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    continue
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                continue

    async def publish_async(self, event: ProgressEvent) -> None:
        """Publish an event from an async coroutine without blocking."""
        with self._lock:
            self._history.append(event)
        self._dispatch_nowait(event)

    def publish_threadsafe(self, event: ProgressEvent) -> None:
        """Publish an event safely from any worker thread or from the event loop thread."""
        with self._lock:
            self._history.append(event)
            loop = self._loop

        if loop is None or loop.is_closed():
            return

        try:
            running_loop = asyncio.get_running_loop()
        except RuntimeError:
            running_loop = None

        if running_loop is loop:
            self._dispatch_nowait(event)
        else:
            try:
                loop.call_soon_threadsafe(self._dispatch_nowait, event)
            except RuntimeError as exc:
                _ = exc

    def emit(
        self,
        *,
        stage: str | None = None,
        percent: int = 0,
        message: str = "",
        job_id: str | None = None,
        project_id: str | None = None,
        status: str = "running",
        event_type: str = "progress",
        extra: dict[str, Any] | None = None,
    ) -> ProgressEvent:
        """Construct a validated ProgressEvent and dispatch it thread-safely."""
        clamped_pct = max(0, min(100, int(percent)))
        event = ProgressEvent(
            event_type=event_type,
            job_id=job_id,
            project_id=project_id,
            stage=stage,
            percent=clamped_pct,
            status=status,
            message=message,
            extra=extra or {},
        )
        self.publish_threadsafe(event)
        return event
