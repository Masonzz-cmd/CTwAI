"""9-Stage PipelineRunner with post-run fingerprinting, PauseRequested, and guaranteed unload.

Implements Skill 02 section 5:
  - Runs stages 1..9 in deterministic order with optional `until` and `force`/`force_stages`.
  - Skips any stage whose saved `StageStatus.DONE`, `version`, and `fingerprint` match.
  - Recomputes `stage.fingerprint(ctx)` AFTER `stage.run(ctx)` completes before saving `state.json`
    so subsequent runs skip 100% of unchanged stages (`ran == []`).
  - Handles `PauseRequested` cleanly at ReviewStage.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Literal, Sequence

from engine.contracts.plugin_registry import PluginRegistry
from engine.contracts.schemas import (
    Edition,
    PipelineState,
    StageState,
    StageStatus,
    utc_now_iso,
)
from engine.core.config import deep_merge, get_edition, resolve_project_config
from engine.plugins import create_default_registry
from engine.stages import ALL_STAGES, STAGE_NAMES
from engine.stages.base import PauseRequested, Stage, StageContext
from engine.storage.project_store import ProjectStore
from engine.workers.subprocess_bridge import query_nvidia_vram_used_mb

StageEventCallback = Callable[[dict[str, Any]], None]


@dataclass
class RunResult:
    """Structured summary returned by `PipelineRunner.run()`."""

    project_id: str
    status: Literal["completed", "paused"]
    ran: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    paused_at: str | None = None
    pause_reason: str | None = None
    pause_status_code: str | None = None
    output_mp4: str | None = None
    unloaded_plugins: list[str] = field(default_factory=list)
    content_mode: str = "standard"
    timeline_cuts_count: int = 0
    reactor_segment_count: int = 0
    vram_after_stage_mb: dict[str, int | None] = field(default_factory=dict)


class PipelineRunner:
    """Orchestrates the 9-stage AutoDub Studio pipeline over a ProjectStore workspace."""

    def __init__(
        self,
        store: ProjectStore,
        *,
        registry: PluginRegistry | None = None,
        stages: Sequence[Stage] | None = None,
    ) -> None:
        self._store = store
        self._registry = registry or create_default_registry()
        self._stages: tuple[Stage, ...] = tuple(stages) if stages is not None else ALL_STAGES

    @property
    def store(self) -> ProjectStore:
        """Return the underlying ProjectStore."""
        return self._store

    @property
    def registry(self) -> PluginRegistry:
        """Return the PluginRegistry used to acquire plugins."""
        return self._registry

    @property
    def stages(self) -> tuple[Stage, ...]:
        """Return the ordered tuple of stages executed by this runner."""
        return self._stages

    def approve_review(self, project_id: str) -> PipelineState:
        """Mark `review_approved = True` in state.json atomically."""
        state = self._store.load_state(project_id)
        state.review_approved = True
        self._store.save_state(state)
        return state

    @staticmethod
    def _notify(
        on_event: StageEventCallback | None,
        *,
        stage: str,
        percent: int,
        status: str,
        message: str,
    ) -> None:
        if on_event is not None:
            on_event(
                {
                    "stage": stage,
                    "percent": max(0, min(100, int(percent))),
                    "status": status,
                    "message": message,
                }
            )

    def run(
        self,
        project_id: str,
        *,
        until: str | None = None,
        force: bool = False,
        force_stages: set[str] | None = None,
        edition: Edition | None = None,
        on_event: StageEventCallback | None = None,
        runtime_overrides: dict[str, Any] | None = None,
        content_mode: Literal["standard", "recap", "reaction"] | None = None,
        narrator_pov: Literal["first_person", "third_person"] | None = None,
        target_duration_ratio: float | None = None,
        reaction_min_gap_ms: int | None = None,
        sample_vram: bool = False,
    ) -> RunResult:
        """Execute stages sequentially up to `until` (or all 9 stages if omitted)."""
        valid_names = {stage.name for stage in self._stages}
        if until is not None and until not in valid_names:
            raise ValueError(
                f"Unknown stage '{until}'. Valid stages: {', '.join(STAGE_NAMES)}"
            )

        active_edition = edition if edition is not None else get_edition()
        project = self._store.load_project(project_id)
        segments_doc = self._store.load_segments(project_id)
        state = self._store.load_state(project_id)
        glossary = self._store.load_glossary(project_id)

        merged_overrides = dict(project.overrides)
        if runtime_overrides:
            merged_overrides = deep_merge(merged_overrides, runtime_overrides)

        mode_patch: dict[str, Any] = {}
        if content_mode is not None:
            mode_patch["mode"] = content_mode
        if narrator_pov is not None:
            mode_patch["narrator_pov"] = narrator_pov
        if target_duration_ratio is not None:
            mode_patch["target_duration_ratio"] = float(target_duration_ratio)
        if reaction_min_gap_ms is not None:
            mode_patch["reaction_min_gap_ms"] = int(reaction_min_gap_ms)
        if mode_patch:
            merged_overrides = deep_merge(merged_overrides, {"translate": mode_patch})

        resolved_config = resolve_project_config(project.profile, merged_overrides)
        active_content_mode = str(
            resolved_config.get("translate", {}).get("mode", "standard")
        ).strip().lower()

        ctx = StageContext(
            project_dir=self._store.project_dir(project_id),
            store=self._store,
            project=project,
            config=resolved_config,
            segments_doc=segments_doc,
            state=state,
            glossary=glossary,
            registry=self._registry,
            edition=active_edition,
        )

        ran: list[str] = []
        skipped: list[str] = []
        vram_after_stage_mb: dict[str, int | None] = {}
        forced_set = force_stages or set()
        total_stages = max(1, len(self._stages))

        for stage_index, stage in enumerate(self._stages):
            start_pct = int((stage_index * 100) // total_stages)
            done_pct = int(((stage_index + 1) * 100) // total_stages)
            pre_fp = stage.fingerprint(ctx)
            prev_state = ctx.state.stages.get(stage.name)
            should_force = force or (stage.name in forced_set)

            is_cache_hit = (
                not should_force
                and prev_state is not None
                and prev_state.status is StageStatus.DONE
                and prev_state.version == stage.version
                and prev_state.fingerprint == pre_fp
            )

            if is_cache_hit:
                skipped.append(stage.name)
                self._notify(
                    on_event,
                    stage=stage.name,
                    percent=done_pct,
                    status="skipped",
                    message=f"Skipped cached stage '{stage.name}'.",
                )
            else:
                ctx.state.stages[stage.name] = StageState(
                    stage=stage.name,
                    version=stage.version,
                    status=StageStatus.RUNNING,
                    fingerprint=pre_fp,
                    updated_at=utc_now_iso(),
                    error=None,
                )
                ctx.save_state()
                self._notify(
                    on_event,
                    stage=stage.name,
                    percent=start_pct,
                    status="running",
                    message=f"Running stage '{stage.name}'...",
                )

                try:
                    stage.run(ctx)
                except PauseRequested as pause_exc:
                    ctx.state.stages[stage.name] = StageState(
                        stage=stage.name,
                        version=stage.version,
                        status=StageStatus.PAUSED,
                        fingerprint=stage.fingerprint(ctx),
                        updated_at=utc_now_iso(),
                        error=pause_exc.reason,
                    )
                    ctx.save_state()
                    self._notify(
                        on_event,
                        stage=stage.name,
                        percent=start_pct,
                        status="paused",
                        message=pause_exc.reason,
                    )
                    return RunResult(
                        project_id=project_id,
                        status="paused",
                        ran=ran,
                        skipped=skipped,
                        paused_at=stage.name,
                        pause_reason=pause_exc.reason,
                        pause_status_code=pause_exc.status_code,
                        output_mp4=ctx.state.artifacts.get("output_mp4"),
                        unloaded_plugins=list(ctx.unloaded_plugins),
                        content_mode=active_content_mode,
                        timeline_cuts_count=len(ctx.project.timeline_cuts),
                        reactor_segment_count=sum(
                            1 for seg in ctx.segments_doc.segments if seg.speaker == "reactor"
                        ),
                        vram_after_stage_mb=vram_after_stage_mb,
                    )
                except Exception as exc:
                    ctx.state.stages[stage.name] = StageState(
                        stage=stage.name,
                        version=stage.version,
                        status=StageStatus.FAILED,
                        fingerprint=pre_fp,
                        updated_at=utc_now_iso(),
                        error=str(exc),
                    )
                    ctx.save_state()
                    self._notify(
                        on_event,
                        stage=stage.name,
                        percent=start_pct,
                        status="failed",
                        message=f"Stage '{stage.name}' failed: {exc}",
                    )
                    raise

                if sample_vram:
                    vram_after_stage_mb[stage.name] = query_nvidia_vram_used_mb()

                # Critical Skill 02 rule: recompute fingerprint AFTER stage.run(ctx) completes.
                post_fp = stage.fingerprint(ctx)
                ctx.state.stages[stage.name] = StageState(
                    stage=stage.name,
                    version=stage.version,
                    status=StageStatus.DONE,
                    fingerprint=post_fp,
                    updated_at=utc_now_iso(),
                    error=None,
                )
                ctx.save_state()
                ran.append(stage.name)
                self._notify(
                    on_event,
                    stage=stage.name,
                    percent=done_pct,
                    status="done",
                    message=f"Completed stage '{stage.name}'.",
                )

            if until == stage.name:
                break

        return RunResult(
            project_id=project_id,
            status="completed",
            ran=ran,
            skipped=skipped,
            paused_at=None,
            pause_reason=None,
            output_mp4=ctx.state.artifacts.get("output_mp4"),
            unloaded_plugins=list(ctx.unloaded_plugins),
            content_mode=active_content_mode,
            timeline_cuts_count=len(ctx.project.timeline_cuts),
            reactor_segment_count=sum(
                1 for seg in ctx.segments_doc.segments if seg.speaker == "reactor"
            ),
            vram_after_stage_mb=vram_after_stage_mb,
        )
