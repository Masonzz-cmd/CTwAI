"""Stage 2: Transcribe — extract timed dialogue segments via ASR, OCR, or SRT plugin."""

from __future__ import annotations

from pathlib import Path

from engine.contracts.plugin_base import Extractor
from engine.stages.base import Stage, StageContext, digest


class TranscribeStage(Stage):
    """Stage 2: Produce ordered integer-millisecond segments in segments.json."""

    name = "transcribe"
    version = 1

    def fingerprint(self, ctx: StageContext) -> str:
        """Hash source video SHA-256, source_lang, ASR config, and OCR ROIs."""
        asr_cfg = ctx.config.get("asr", {})
        ocr_rois = [
            roi.model_dump(mode="json")
            for roi in ctx.project.roi_boxes
            if roi.mode == "ocr"
        ]
        return digest(
            self.name,
            self.version,
            ctx.state.artifacts.get("source_sha256"),
            ctx.project.source_lang,
            asr_cfg,
            ocr_rois,
        )

    def run(self, ctx: StageContext) -> None:
        """Invoke configured Extractor plugin, save segments.json, and unload plugin."""
        asr_cfg = dict(ctx.config.get("asr", {}))
        engine_id = str(asr_cfg.get("engine", "asr.faster_whisper"))
        device = str(asr_cfg.get("device", "cpu"))
        ocr_rois = [roi for roi in ctx.project.roi_boxes if roi.mode == "ocr"]

        audio_wav_raw = ctx.state.artifacts.get("audio_wav")
        video_path_raw = ctx.state.artifacts.get("video_path")
        if engine_id.startswith("ocr."):
            media_path = Path(str(video_path_raw or ctx.resolve_source_video()))
        elif engine_id == "transcribe.srt":
            media_path = Path(str(video_path_raw or ctx.resolve_source_video()))
        else:
            media_path = Path(str(audio_wav_raw or video_path_raw or ctx.resolve_source_video()))

        options = dict(asr_cfg)
        options.setdefault("duration_ms", int(ctx.state.media_info.get("duration_ms", 0)))

        with ctx.use_plugin(engine_id, device=device) as plugin:
            if not isinstance(plugin, Extractor):
                raise TypeError(f"Plugin '{engine_id}' is not an Extractor adapter.")
            segments = plugin.extract(
                media_path,
                language=ctx.project.source_lang,
                roi_boxes=ocr_rois or None,
                options=options,
            )

        ctx.segments_doc.segments = segments
        ctx.save_segments()
