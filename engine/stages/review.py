"""Stage 4: Review — Human-in-the-Loop checkpoint pausing before expensive TTS synthesis."""

from __future__ import annotations

from engine.stages.base import PauseRequested, Stage, StageContext, digest


class ReviewStage(Stage):
    """Stage 4: Pause execution via PauseRequested until user approves translated script."""

    name = "review"
    version = 1

    def fingerprint(self, ctx: StageContext) -> str:
        """Hash review config, approval flag, and current target text snapshot."""
        review_cfg = ctx.config.get("review", {})
        tgt_snapshot = [
            (seg.id, seg.start_ms, seg.end_ms, seg.tgt, seg.locked)
            for seg in ctx.segments_doc.segments
        ]
        return digest(
            self.name,
            self.version,
            review_cfg,
            ctx.state.review_approved,
            tgt_snapshot,
        )

    def run(self, ctx: StageContext) -> None:
        """Raise PauseRequested if review is enabled and not yet approved."""
        review_cfg = ctx.config.get("review", {})
        enabled = bool(review_cfg.get("enabled", True))
        if enabled and not ctx.state.review_approved:
            raise PauseRequested(
                f"Project '{ctx.project.project_id}' paused at Review stage. "
                "Edit segments.json if desired, then run `approve` and resume `run`."
            )
