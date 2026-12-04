"""Edge-TTS plugin (Personal Edition ONLY: commercial_ok=False, license_verified=False).

Relies on the unofficial Microsoft Edge speech endpoint and is therefore
permanently blocked under `AUTODUB_EDITION=commercial` by the 2-lock gate.
"""

from __future__ import annotations

import asyncio
import concurrent.futures
import uuid
from pathlib import Path
from typing import Any

from engine.contracts.plugin_base import (
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
    TTSEngine,
)
from engine.core.ffmpeg_utils import AUDIO_SR, normalize_tts_wav

PLUGIN_MANIFEST = {
    "class_name": "EdgeTTSPlugin",
    "metadata": {
        "plugin_id": "tts.edge",
        "name": "Edge-TTS Unofficial Endpoint",
        "kind": "tts",
        "version": "1.0.0",
        "code_license_spdx": "LGPL-3.0-or-later",
        "weights_license_spdx": "Proprietary-Unofficial",
        "commercial_ok": False,
        "license_verified": False,
        "required_packages": ["edge_tts"],
        "isolated_extension": None,
    },
}


def speed_to_edge_rate(speed: float) -> str:
    """Convert numeric speed multiplier (e.g. 1.15) into Edge-TTS rate ('+15%')."""
    clamped = max(0.5, min(2.0, float(speed)))
    pct = int(round((clamped - 1.0) * 100.0))
    return f"+{pct}%" if pct >= 0 else f"{pct}%"


def _run_coroutine_sync(coro: Any) -> Any:
    """Run an async coroutine safely whether or not an event loop is already active."""
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(coro)

    with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(asyncio.run, coro)
        return future.result()


class EdgeTTSPlugin(TTSEngine):
    """Unofficial Microsoft Edge TTS synthesizer restricted to Personal edition."""

    metadata = PluginMetadata.model_validate(PLUGIN_MANIFEST["metadata"])

    def healthcheck(self) -> HealthcheckResult:
        """Check whether `edge_tts` is installed via importlib.util.find_spec."""
        missing = self.find_missing_packages()
        if missing:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail="Missing optional package `edge-tts`. Install with: pip install -e .[tts-edge]",
                missing_packages=missing,
            )
        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail="edge-tts is installed (personal edition only).",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Mark plugin ready without allocating local GPU memory."""
        self._device = device
        self._loaded = True

    def unload(self) -> None:
        """Mark plugin unloaded."""
        self._loaded = False
        self._device = None

    def synthesize(
        self,
        text: str,
        output_wav: Path,
        *,
        voice_id: str | None = None,
        speed: float = 1.0,
        options: dict[str, Any] | None = None,
    ) -> Path:
        """Synthesize text via edge-tts and normalize to mono PCM16 WAV."""
        import edge_tts

        opts = options or {}
        resolved_voice = voice_id or str(opts.get("default_voice", "vi-VN-HoaiMyNeural"))
        rate_str = speed_to_edge_rate(speed)
        pitch_str = str(opts.get("pitch", "+0Hz"))
        sample_rate = int(opts.get("sample_rate", AUDIO_SR))

        output_wav.parent.mkdir(parents=True, exist_ok=True)
        tmp_mp3 = output_wav.parent / f".edge_{uuid.uuid4().hex}.mp3"

        async def _save_mp3() -> None:
            communicator = edge_tts.Communicate(
                text=text,
                voice=resolved_voice,
                rate=rate_str,
                pitch=pitch_str,
            )
            await communicator.save(str(tmp_mp3))

        try:
            _run_coroutine_sync(_save_mp3())
            normalize_tts_wav(
                tmp_mp3,
                output_wav,
                sample_rate=sample_rate,
                trim_silence=bool(opts.get("trim_silence", True)),
                loudnorm_i=float(opts.get("loudnorm_i", -16.0)),
            )
        finally:
            if tmp_mp3.exists():
                try:
                    tmp_mp3.unlink()
                except OSError as cleanup_err:
                    _ = cleanup_err

        return output_wav
