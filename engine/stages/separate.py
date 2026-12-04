"""Stage 5: Separate — Optional vocal/BGM stem separation via VocalSplitter plugin."""

from __future__ import annotations

from pathlib import Path

from engine.contracts.plugin_base import VocalSplitter
from engine.stages.base import Stage, StageContext, digest


class SeparateStage(Stage):
    """Stage 5: Separate vocals and BGM when enabled, or pass through cleanly when disabled."""

    name = "separate"
    version = 1

    def fingerprint(self, ctx: StageContext) -> str:
        """Hash source audio SHA-256 and separation config."""
        separate_cfg = ctx.config.get("separate", {})
        return digest(
            self.name,
            self.version,
            ctx.state.artifacts.get("source_sha256"),
            separate_cfg,
        )

    def run(self, ctx: StageContext) -> None:
        """Run VocalSplitter plugin if enabled; otherwise clear BGM artifact cleanly."""
        separate_cfg = dict(ctx.config.get("separate", {}))
        enabled = bool(separate_cfg.get("enabled", False))
        if not enabled:
            ctx.state.artifacts["vocals_wav"] = None
            ctx.state.artifacts["bgm_wav"] = None
            ctx.save_state()
            return

        audio_wav_raw = ctx.state.artifacts.get("audio_wav")
        if not audio_wav_raw:
            raise FileNotFoundError("Ingest audio_wav artifact missing before SeparateStage.")
        input_audio = Path(str(audio_wav_raw))
        output_dir = ctx.project_dir / "cache" / "03_separate"
        output_dir.mkdir(parents=True, exist_ok=True)

        engine_id = str(separate_cfg.get("engine", "vocal.audio_separator"))
        device = str(separate_cfg.get("device", "cpu"))

        with ctx.use_plugin(engine_id, device=device) as plugin:
            if not isinstance(plugin, VocalSplitter):
                raise TypeError(f"Plugin '{engine_id}' is not a VocalSplitter adapter.")
            vocals_wav, bgm_wav = plugin.separate(
                input_audio,
                output_dir,
                options=separate_cfg,
            )

        ctx.state.artifacts["vocals_wav"] = str(vocals_wav)
        ctx.state.artifacts["bgm_wav"] = str(bgm_wav)
        ctx.save_state()
