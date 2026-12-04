"""Stage 1: Ingest — probe source media, hash input video, and extract base PCM16 audio."""

from __future__ import annotations

import wave
from pathlib import Path

from engine.core.ffmpeg_utils import AUDIO_SR, extract_audio_wav, probe_media_info
from engine.stages.base import Stage, StageContext, digest, file_sha256


def _write_silent_wav(output_wav: Path, duration_ms: int, sample_rate: int = AUDIO_SR) -> Path:
    """Generate a silent mono PCM16 WAV when a source video contains no audio stream."""
    output_wav.parent.mkdir(parents=True, exist_ok=True)
    num_samples = max(1, int(max(100, duration_ms) * sample_rate // 1000))
    with wave.open(str(output_wav), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(b"\x00\x00" * num_samples)
    return output_wav


class IngestStage(Stage):
    """Stage 1: Validate input media, record media_info, and extract mono WAV."""

    name = "ingest"
    version = 1

    def fingerprint(self, ctx: StageContext) -> str:
        """Hash stage version, source video identity/content, and timeline cuts."""
        source_path = ctx.resolve_source_video()
        stat_sig: dict[str, int | str] = {"path": str(source_path)}
        if source_path.is_file():
            st = source_path.stat()
            stat_sig["size"] = st.st_size
            stat_sig["mtime_ns"] = st.st_mtime_ns
        cuts = [cut.model_dump(mode="json") for cut in ctx.project.timeline_cuts]
        return digest(self.name, self.version, stat_sig, cuts)

    def run(self, ctx: StageContext) -> None:
        """Probe source media, compute SHA-256, and extract cache/01_ingest/source_audio.wav."""
        source_path = ctx.resolve_source_video()
        if not source_path.is_file():
            raise FileNotFoundError(f"Source video not found: {source_path}")

        source_sha = file_sha256(source_path)
        media_info = probe_media_info(source_path)

        audio_wav = ctx.project_dir / "cache" / "01_ingest" / "source_audio.wav"
        if media_info.get("has_audio", False):
            extract_audio_wav(source_path, audio_wav, sample_rate=AUDIO_SR)
        else:
            _write_silent_wav(
                audio_wav,
                duration_ms=int(media_info.get("duration_ms", 1000)),
                sample_rate=AUDIO_SR,
            )

        ctx.state.media_info = media_info
        ctx.state.artifacts["source_sha256"] = source_sha
        ctx.state.artifacts["video_path"] = str(source_path)
        ctx.state.artifacts["audio_wav"] = str(audio_wav)
        ctx.save_state()
