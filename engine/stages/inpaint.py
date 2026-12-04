"""Stage 8: Inpaint — Hardsub cleaning with per-ROI `roi_hash` video cache.

Implements Skill 02 section 1:
  - `roi_hash` hashes `{media_sha, cuts, plugin, method, rois}` -> 16-char hex.
  - Cache file: `cache/05_clean/{roi_hash}.mp4`.
  - Editing dialogue text NEVER invalidates `InpaintStage`!
  - Uses probed hardware/LGPL encoder from `HardwareReport` (never hardcodes `libx264`).
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from engine.contracts.plugin_base import HardsubCleaner
from engine.contracts.schemas import RoiBox
from engine.core.hardware_probe import get_encoder_quality_args
from engine.stages.base import Stage, StageContext, digest


def compute_roi_hash(
    *,
    media_sha: str,
    timeline_cuts: list[dict],
    plugin_id: str,
    method: str,
    clean_rois: list[RoiBox],
) -> str:
    """Compute the 16-char SHA-256 cache key for hardsub cleaning output."""
    payload = {
        "media_sha": media_sha,
        "cuts": timeline_cuts,
        "plugin": plugin_id,
        "method": method,
        "rois": [roi.model_dump(mode="json") for roi in clean_rois],
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:16]


class InpaintStage(Stage):
    """Stage 8: Clean hardcoded subtitle ROIs with roi_hash caching."""

    name = "inpaint"
    version = 1

    @staticmethod
    def _clean_rois(ctx: StageContext) -> list[RoiBox]:
        return [roi for roi in ctx.project.roi_boxes if roi.mode == "clean"]

    def _compute_hash(self, ctx: StageContext) -> str:
        inpaint_cfg = ctx.config.get("inpaint", {})
        return compute_roi_hash(
            media_sha=str(ctx.state.artifacts.get("source_sha256", "")),
            timeline_cuts=[cut.model_dump(mode="json") for cut in ctx.project.timeline_cuts],
            plugin_id=str(inpaint_cfg.get("engine", "inpaint.ffmpeg")),
            method=str(inpaint_cfg.get("method", "boxblur")),
            clean_rois=self._clean_rois(ctx),
        )

    def fingerprint(self, ctx: StageContext) -> str:
        """Hash inpaint configuration and roi_hash (completely independent of text/TTS)."""
        inpaint_cfg = ctx.config.get("inpaint", {})
        return digest(self.name, self.version, inpaint_cfg, self._compute_hash(ctx))

    def run(self, ctx: StageContext) -> None:
        """Pass through source video when disabled/no ROIs, or reuse/render cache/05_clean/{roi_hash}.mp4."""
        inpaint_cfg = dict(ctx.config.get("inpaint", {}))
        enabled = bool(inpaint_cfg.get("enabled", False))
        clean_rois = self._clean_rois(ctx)
        source_video = Path(
            str(ctx.state.artifacts.get("video_path") or ctx.resolve_source_video())
        )

        if not enabled or not clean_rois:
            ctx.state.artifacts["clean_video"] = str(source_video)
            ctx.state.artifacts["clean_roi_hash"] = None
            ctx.save_state()
            return

        roi_hash = self._compute_hash(ctx)
        cache_dir = ctx.project_dir / "cache" / "05_clean"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cached_mp4 = cache_dir / f"{roi_hash}.mp4"

        if cached_mp4.is_file() and cached_mp4.stat().st_size > 1024:
            ctx.state.artifacts["clean_video"] = str(cached_mp4)
            ctx.state.artifacts["clean_roi_hash"] = roi_hash
            ctx.state.artifacts["inpaint_cache_hit"] = True
            ctx.save_state()
            return

        hw = ctx.get_hardware()
        if not hw.selected_encoder:
            raise RuntimeError(
                "No working H.264 encoder detected by hardware_probe for InpaintStage."
            )
        quality_preset = str(ctx.config.get("compose", {}).get("quality_preset", "balanced"))
        if quality_preset not in {"fast", "balanced", "quality"}:
            quality_preset = "balanced"
        encoder_args = get_encoder_quality_args(hw.selected_encoder, quality=quality_preset)

        engine_id = str(inpaint_cfg.get("engine", "inpaint.ffmpeg"))
        device = str(inpaint_cfg.get("device", "cpu"))
        inpaint_cfg["edition"] = ctx.edition.value

        with ctx.use_plugin(engine_id, device=device) as plugin:
            if not isinstance(plugin, HardsubCleaner):
                raise TypeError(f"Plugin '{engine_id}' is not a HardsubCleaner adapter.")
            plugin.clean(
                source_video,
                cached_mp4,
                clean_rois,
                encoder=hw.selected_encoder,
                encoder_args=encoder_args,
                options=inpaint_cfg,
            )

        ctx.state.artifacts["clean_video"] = str(cached_mp4)
        ctx.state.artifacts["clean_roi_hash"] = roi_hash
        ctx.state.artifacts["inpaint_cache_hit"] = False
        ctx.save_state()
