"""Engine HardsubCleaner adapter for the isolated `extensions/cleaner_vsr_inpaint` worker.

Runs STTN / LaMa inside an isolated `.venv` via `SubprocessWorkerBridge`,
passes exact integer pixel ROI coordinates for mask generation, and strictly
blocks `ProPainter` (NTU-S-Lab-1.0-NC) whenever `AUTODUB_EDITION=commercial`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from engine.contracts.plugin_base import (
    HardsubCleaner,
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
)
from engine.contracts.plugin_registry import LicenseError
from engine.contracts.schemas import Edition, RoiBox
from engine.core.config import get_edition
from engine.core.hardware_probe import resolve_ffmpeg_binaries
from engine.workers.subprocess_bridge import (
    SubprocessWorkerBridge,
    load_extension_manifest,
)

PLUGIN_MANIFEST = {
    "class_name": "VsrInpaintCleaner",
    "metadata": {
        "plugin_id": "cleaner.vsr_inpaint",
        "name": "VSR Inpaint Extension (STTN / LaMa)",
        "kind": "hardsub_cleaner",
        "version": "1.0.0",
        "code_license_spdx": "Apache-2.0",
        "weights_license_spdx": "Apache-2.0",
        "commercial_ok": True,
        "license_verified": False,
        "required_packages": [],
        "isolated_extension": "cleaner_vsr_inpaint",
    },
}

DEFAULT_EXTENSION_DIR = (
    Path(__file__).resolve().parents[2] / "extensions" / "cleaner_vsr_inpaint"
)


class VsrInpaintCleaner(HardsubCleaner):
    """HardsubCleaner delegating ROI-masked STTN/LaMa inpainting to an isolated `.venv`."""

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
        self._last_result: dict[str, Any] = {}

    @property
    def last_worker_pid(self) -> int | None:
        """Return PID of the most recently launched VSR inpaint subprocess."""
        return self._last_worker_pid

    @property
    def last_result(self) -> dict[str, Any]:
        """Return metadata returned by the most recent inpainting run."""
        return dict(self._last_result)

    def healthcheck(self) -> HealthcheckResult:
        """Check plugin.json, worker.py, and isolated venv_python without importing torch."""
        try:
            manifest = load_extension_manifest(
                self._extension_dir,
                allow_core_python_for_test=self._allow_core_python_for_test,
            )
        except Exception as exc:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=f"Invalid cleaner_vsr_inpaint manifest: {exc}",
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
                    "Create extensions/cleaner_vsr_inpaint/.venv first."
                ),
                missing_packages=["extensions/cleaner_vsr_inpaint/.venv"],
            )

        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail=f"Isolated VSR Inpaint venv ready: {manifest.venv_python}",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Store requested compute device for isolated worker dispatch."""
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

    @staticmethod
    def _enforce_method_compliance(method: str, edition_raw: str | None) -> str:
        """Reject ProPainter unconditionally in commercial edition."""
        normalized_method = method.strip().lower() or "lama"
        if normalized_method not in {"sttn", "lama", "propainter"}:
            raise ValueError(
                f"Unsupported VSR inpaint method '{method}'. Expected 'sttn', 'lama', or 'propainter'."
            )
        active_edition = (
            Edition(edition_raw.strip().lower())
            if edition_raw
            else get_edition()
        )
        if active_edition is Edition.COMMERCIAL and normalized_method == "propainter":
            raise LicenseError(
                "Blocked in commercial edition: 'ProPainter' carries NTU-S-Lab-1.0-NC "
                "(Non-Commercial). Use 'sttn' or 'lama' instead."
            )
        return normalized_method

    def clean(
        self,
        input_video: Path,
        output_video: Path,
        roi_boxes: list[RoiBox],
        *,
        encoder: str,
        encoder_args: list[str],
        options: dict[str, Any] | None = None,
    ) -> Path:
        """Run ROI-masked AI hardsub removal in the isolated subprocess venv."""
        if not input_video.is_file():
            raise FileNotFoundError(f"Input video not found: {input_video}")
        if not roi_boxes:
            raise ValueError("VsrInpaintCleaner.clean() requires at least one RoiBox.")

        opts = dict(options or {})
        edition_raw = opts.get("edition")
        method = self._enforce_method_compliance(
            str(opts.get("method", "lama")),
            str(edition_raw) if edition_raw is not None else None,
        )
        effective_edition = (
            str(edition_raw).strip().lower()
            if edition_raw is not None
            else get_edition().value
        )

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

        ffmpeg_bin = str(opts.get("ffmpeg_path") or resolve_ffmpeg_binaries()[0] or "ffmpeg")
        serialized_rois = [
            {
                "x": int(box.x),
                "y": int(box.y),
                "w": int(box.w),
                "h": int(box.h),
                "label": box.label,
                "mode": box.mode,
            }
            for box in roi_boxes
        ]

        payload = {
            "input_video": str(input_video.resolve()),
            "output_video": str(output_video.resolve()),
            "rois": serialized_rois,
            "method": method,
            "edition": effective_edition,
            "device": str(opts.get("device", self._device or "cpu")),
            "encoder": encoder,
            "encoder_args": list(encoder_args),
            "ffmpeg_path": ffmpeg_bin,
        }

        timeout_s = float(opts.get("shutdown_timeout_s", 5.0))
        bridge = SubprocessWorkerBridge(
            target_ext_dir,
            shutdown_timeout_s=timeout_s,
            allow_core_python_for_test=allow_core_test,
        )
        self._bridge = bridge
        try:
            self._last_worker_pid = bridge.start()
            result_data = bridge.run_task(payload, on_progress=on_progress)
            self._last_result = result_data if isinstance(result_data, dict) else {}
        finally:
            bridge.shutdown(timeout_s=timeout_s)
            self._bridge = None

        return output_video
