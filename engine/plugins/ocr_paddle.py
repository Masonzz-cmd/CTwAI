"""Engine Extractor adapter for the isolated `extensions/ocr_paddle` subprocess worker.

Zero heavy AI dependencies are imported in the core Engine process.
Every OCR run spawns the extension's isolated `.venv` Python via
`SubprocessWorkerBridge`, forwards ROI coordinates and progress callbacks,
and guarantees `shutdown(timeout_s=5.0)` so Windows reclaims 100% of VRAM.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from engine.contracts.plugin_base import (
    Extractor,
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
)
from engine.contracts.schemas import RoiBox, Segment
from engine.workers.subprocess_bridge import (
    SubprocessWorkerBridge,
    load_extension_manifest,
)

PLUGIN_MANIFEST = {
    "class_name": "PaddleOcrExtractor",
    "metadata": {
        "plugin_id": "ocr.paddle",
        "name": "PaddleOCR Subprocess Extension",
        "kind": "extractor",
        "version": "1.0.0",
        "code_license_spdx": "Apache-2.0",
        "weights_license_spdx": "Apache-2.0",
        "commercial_ok": True,
        "license_verified": False,
        "required_packages": [],
        "isolated_extension": "ocr_paddle",
    },
}

DEFAULT_EXTENSION_DIR = (
    Path(__file__).resolve().parents[2] / "extensions" / "ocr_paddle"
)


class PaddleOcrExtractor(Extractor):
    """Extractor delegating hardsub OCR to `extensions/ocr_paddle` isolated `.venv`."""

    metadata = PluginMetadata.model_validate(PLUGIN_MANIFEST["metadata"])

    def __init__(
        self,
        *,
        extension_dir: Path | None = None,
        allow_core_python_for_test: bool = False,
    ) -> None:
        super().__init__()
        self._extension_dir = (extension_dir or DEFAULT_EXTENSION_DIR).resolve()
        self._allow_core_python_for_test = allow_core_python_for_test
        self._bridge: SubprocessWorkerBridge | None = None
        self._last_worker_pid: int | None = None
        self._last_stats: dict[str, Any] = {}

    @property
    def extension_dir(self) -> Path:
        """Return the resolved path to the `extensions/ocr_paddle` folder."""
        return self._extension_dir

    @property
    def last_worker_pid(self) -> int | None:
        """Return the PID of the most recently launched OCR worker process."""
        return self._last_worker_pid

    @property
    def last_stats(self) -> dict[str, Any]:
        """Return frame sampling and MAD filtering stats from the last extraction."""
        return dict(self._last_stats)

    def healthcheck(self) -> HealthcheckResult:
        """Check plugin.json, worker.py, and isolated venv_python without importing Paddle."""
        try:
            manifest = load_extension_manifest(
                self._extension_dir,
                allow_core_python_for_test=self._allow_core_python_for_test,
            )
        except Exception as exc:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=f"Invalid ocr_paddle extension manifest: {exc}",
                missing_packages=[],
            )

        if not manifest.worker_script.is_file():
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=f"Missing worker script: {manifest.worker_script}",
                missing_packages=[],
            )

        if not manifest.venv_python.is_file():
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=(
                    f"Isolated venv not installed at '{manifest.venv_python}'. "
                    "Run scripts/setup_ocr_paddle_venv.ps1 first."
                ),
                missing_packages=["extensions/ocr_paddle/.venv"],
            )

        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail=f"Isolated PaddleOCR venv ready: {manifest.venv_python}",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Prepare bridge metadata on the requested compute device."""
        self._device = device
        self._loaded = True

    def unload(self) -> None:
        """Guarantee worker subprocess shutdown so Windows reclaims 100% of VRAM."""
        if self._bridge is not None:
            try:
                self._bridge.shutdown(timeout_s=5.0)
            finally:
                self._bridge = None
        self._loaded = False
        self._device = None

    def extract(
        self,
        media_path: Path,
        *,
        language: str = "auto",
        roi_boxes: list[RoiBox] | None = None,
        options: dict[str, Any] | None = None,
    ) -> list[Segment]:
        """Execute ROI-bounded OCR inside the isolated subprocess venv."""
        if not media_path.is_file():
            raise FileNotFoundError(f"OCR input video not found: {media_path}")

        opts = dict(options or {})
        on_progress: Callable[[float, str], None] | None = None
        raw_cb = opts.pop("on_progress", None)
        if callable(raw_cb):
            on_progress = raw_cb

        ext_dir_override = opts.pop("extension_dir", None)
        target_ext_dir = (
            Path(str(ext_dir_override)).resolve()
            if ext_dir_override
            else self._extension_dir
        )
        allow_core_test = bool(
            opts.pop("allow_core_python_for_test", self._allow_core_python_for_test)
        )

        serialized_rois = [
            {
                "x": int(box.x),
                "y": int(box.y),
                "w": int(box.w),
                "h": int(box.h),
                "label": box.label,
                "mode": box.mode,
            }
            for box in (roi_boxes or [])
        ]

        worker_options = {
            "fps_sample": float(opts.get("fps_sample", 3.0)),
            "mad_threshold": float(opts.get("mad_threshold", 4.5)),
            "similarity_threshold": float(opts.get("similarity_threshold", 85.0)),
            "min_duration_ms": int(opts.get("min_duration_ms", 250)),
            "language": str(language),
            "device": str(opts.get("device", self._device or "cpu")),
        }
        payload = {
            "video_path": str(media_path.resolve()),
            "language": str(language),
            "rois": serialized_rois,
            "options": worker_options,
        }

        bridge = SubprocessWorkerBridge(
            target_ext_dir,
            shutdown_timeout_s=float(opts.get("shutdown_timeout_s", 5.0)),
            allow_core_python_for_test=allow_core_test,
        )
        self._bridge = bridge
        try:
            self._last_worker_pid = bridge.start()
            result_data = bridge.run_task(payload, on_progress=on_progress)
        finally:
            bridge.shutdown(timeout_s=float(opts.get("shutdown_timeout_s", 5.0)))
            self._bridge = None

        if isinstance(result_data, dict):
            raw_utterances = result_data.get("utterances", [])
            stats = result_data.get("stats", {})
            self._last_stats = dict(stats) if isinstance(stats, dict) else {}
        elif isinstance(result_data, list):
            raw_utterances = result_data
            self._last_stats = {}
        else:
            raw_utterances = []
            self._last_stats = {}

        segments: list[Segment] = []
        next_id = 1
        for item in raw_utterances:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text", "")).strip()
            if not text:
                continue
            start_ms = max(0, int(item.get("start_ms", 0)))
            end_ms = max(start_ms + 1, int(item.get("end_ms", start_ms + 250)))
            segments.append(
                Segment(
                    id=next_id,
                    start_ms=start_ms,
                    end_ms=end_ms,
                    src=text,
                    tgt="",
                )
            )
            next_id += 1
        return segments
