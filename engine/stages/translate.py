"""Stage 3: Translate — 2-pass translation with strict fingerprint isolation from `tgt`.

CRITICAL SKILL 02 RULE:
  `TranslateStage.fingerprint(ctx)` MUST NOT depend on `seg.tgt`.
  Therefore, editing `seg.tgt` during human Review NEVER triggers re-translation.
  Running `TranslateStage` resets `ctx.state.review_approved = False` so Review pauses again.
"""

from __future__ import annotations

from typing import Any

from engine.contracts.plugin_base import Translator
from engine.contracts.schemas import TimelineCut
from engine.stages.base import Stage, StageContext, digest


class TranslateStage(Stage):
    """Stage 3: Translate `src` -> `tgt` (standard, recap, or reaction) via Translator plugin."""

    name = "translate"
    version = 1

    def fingerprint(self, ctx: StageContext) -> str:
        """Hash ONLY source text, timestamps, languages, config, and glossary (NEVER `tgt`)."""
        translate_cfg = ctx.config.get("translate", {})
        src_snapshot = [
            (seg.id, seg.start_ms, seg.end_ms, seg.src)
            for seg in ctx.segments_doc.segments
        ]
        glossary_snapshot = ctx.glossary.model_dump(mode="json")
        return digest(
            self.name,
            self.version,
            ctx.project.source_lang,
            ctx.project.target_lang,
            translate_cfg,
            glossary_snapshot,
            src_snapshot,
        )

    def run(self, ctx: StageContext) -> None:
        """Run optional Pass 1 glossary + Pass 2 translation/recap/reaction, then reset review."""
        translate_cfg = dict(ctx.config.get("translate", {}))
        engine_id = str(translate_cfg.get("engine", "translate.llm_api"))
        device = str(translate_cfg.get("device", "cpu"))
        two_pass = bool(translate_cfg.get("two_pass", True))
        mode = str(translate_cfg.get("mode", "standard")).strip().lower()
        mode_artifacts: dict[str, Any] = {}

        with ctx.use_plugin(engine_id, device=device) as plugin:
            if not isinstance(plugin, Translator):
                raise TypeError(f"Plugin '{engine_id}' is not a Translator adapter.")

            if two_pass and hasattr(plugin, "extract_glossary"):
                updated_glossary = plugin.extract_glossary(
                    ctx.project.project_id,
                    ctx.segments_doc.segments,
                    source_lang=ctx.project.source_lang,
                    target_lang=ctx.project.target_lang,
                    existing=ctx.glossary,
                    options=translate_cfg,
                )
                ctx.glossary = updated_glossary
                ctx.save_glossary()

            options = dict(translate_cfg)
            options["glossary_doc"] = ctx.glossary
            options["duration_ms"] = int(ctx.state.media_info.get("duration_ms", 0))
            options["mode_artifacts"] = mode_artifacts
            options["project_dir"] = str(ctx.project_dir)
            options["project_id"] = ctx.project.project_id
            translated_segments = plugin.translate(
                ctx.segments_doc.segments,
                source_lang=ctx.project.source_lang,
                target_lang=ctx.project.target_lang,
                glossary=ctx.glossary.entries,
                options=options,
            )

        ctx.segments_doc.segments = translated_segments
        ctx.save_segments()

        ctx.state.artifacts["content_mode"] = mode
        if mode == "recap":
            raw_cuts = mode_artifacts.get("timeline_cuts", [])
            parsed_cuts = [TimelineCut.model_validate(item) for item in raw_cuts]
            ctx.project = ctx.project.model_copy(update={"timeline_cuts": parsed_cuts})
            ctx.store.save_project(ctx.project)
            ctx.state.artifacts["recap_keep_ranges"] = mode_artifacts.get("keep_ranges", [])
            ctx.state.artifacts["recap_narrator_pov"] = mode_artifacts.get(
                "narrator_pov",
                translate_cfg.get("narrator_pov", "third_person"),
            )
            ctx.state.artifacts["recap_timeline_cuts_count"] = len(parsed_cuts)
        elif mode == "reaction":
            ctx.state.artifacts["reaction_inserted_count"] = int(
                mode_artifacts.get(
                    "reaction_inserted_count",
                    sum(1 for seg in translated_segments if seg.speaker == "reactor"),
                )
            )
            ctx.state.artifacts["reactor_segment_ids"] = mode_artifacts.get(
                "reactor_segment_ids",
                [seg.id for seg in translated_segments if seg.speaker == "reactor"],
            )

        ctx.state.review_approved = False
        ctx.save_state()
