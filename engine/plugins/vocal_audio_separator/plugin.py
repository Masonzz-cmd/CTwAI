"""ONNX vocal/instrumental separation plugin backed by `audio-separator`.

Implements Skill 04 section 4:
  - Uses `UVR-MDX-NET-Inst_HQ_3.onnx` by default.
  - Selects ONNX Runtime execution providers in priority order:
      CUDAExecutionProvider -> DmlExecutionProvider -> CPUExecutionProvider
    (respecting explicit `device="cpu"`).
  - Identifies separated stems flexibly via case-insensitive tags
    (`(vocals)` / `(instrumental)` / `accompaniment` / `no_vocals`) and raises
    a clear diagnostic error listing all generated files if unmatched.
  - Strictly releases model handles, triggers `gc.collect()`, and empties
    CUDA cache inside `unload()` so zero VRAM lingers after Stage 5.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any

from engine.contracts.plugin_base import (
    HealthcheckResult,
    PluginKind,
    PluginMetadata,
    VocalSplitter,
)
from engine.workers.subprocess_bridge import release_process_vram

DEFAULT_MODEL_NAME = "UVR-MDX-NET-Inst_HQ_3.onnx"

ONNX_PROVIDER_PRIORITY: tuple[str, ...] = (
    "CUDAExecutionProvider",
    "DmlExecutionProvider",
    "CPUExecutionProvider",
)

PLUGIN_MANIFEST = {
    "class_name": "AudioSeparatorVocalSplitter",
    "metadata": {
        "plugin_id": "vocal.audio_separator",
        "name": "Audio Separator (ONNX Vocal Split)",
        "kind": "vocal_splitter",
        "version": "1.0.0",
        "code_license_spdx": "MIT",
        "weights_license_spdx": "MIT",
        "commercial_ok": True,
        "license_verified": False,
        "required_packages": ["audio_separator", "onnxruntime"],
        "isolated_extension": None,
    },
}


def select_onnx_providers(
    device: str = "auto",
    available_providers: list[str] | None = None,
) -> list[str]:
    """Select ONNX Runtime providers in strict CUDA -> DirectML -> CPU priority."""
    normalized_device = device.strip().lower()
    if normalized_device == "cpu":
        return ["CPUExecutionProvider"]

    if available_providers is None:
        if importlib.util.find_spec("onnxruntime") is not None:
            import onnxruntime as ort

            available_providers = list(ort.get_available_providers())
        else:
            available_providers = []

    available_set = set(available_providers)
    if normalized_device in {"dml", "directml"}:
        preferred_order = ("DmlExecutionProvider", "CPUExecutionProvider")
    else:
        preferred_order = ONNX_PROVIDER_PRIORITY

    selected = [prov for prov in preferred_order if prov in available_set]
    if "CPUExecutionProvider" not in selected:
        selected.append("CPUExecutionProvider")
    return selected


def identify_separated_stems(generated_files: list[Path]) -> tuple[Path, Path]:
    """Match vocals and instrumental stems case-insensitively or raise with full list."""
    vocals_path: Path | None = None
    inst_path: Path | None = None

    for candidate in generated_files:
        lower_name = candidate.name.lower()
        if "(vocals)" in lower_name or "_vocals" in lower_name or "vocals" in lower_name:
            if "no_vocals" not in lower_name and "non_vocals" not in lower_name:
                vocals_path = vocals_path or candidate
                continue
        if (
            "(instrumental)" in lower_name
            or "instrumental" in lower_name
            or "accompaniment" in lower_name
            or "no_vocals" in lower_name
            or "non_vocals" in lower_name
            or "(bgm)" in lower_name
        ):
            inst_path = inst_path or candidate

    if vocals_path is None or inst_path is None:
        file_list = [p.name for p in generated_files]
        raise RuntimeError(
            "AudioSeparator did not produce recognizable '(vocals)' and '(instrumental)' "
            f"stems. Generated files: {file_list}"
        )
    return vocals_path, inst_path


class AudioSeparatorVocalSplitter(VocalSplitter):
    """In-process ONNX vocal/BGM splitter with strict provider selection and unload()."""

    metadata = PluginMetadata.model_validate(PLUGIN_MANIFEST["metadata"])

    def __init__(self) -> None:
        super().__init__()
        self._separator: Any = None
        self._active_providers: list[str] = []
        self._loaded_model_name: str | None = None

    @property
    def active_providers(self) -> list[str]:
        """Return the ONNX Runtime execution providers selected during load()."""
        return list(self._active_providers)

    def healthcheck(self) -> HealthcheckResult:
        """Verify audio_separator and onnxruntime availability via find_spec."""
        missing = self.find_missing_packages()
        if missing:
            return HealthcheckResult(
                ok=False,
                plugin_id=self.metadata.plugin_id,
                detail=(
                    f"Missing packages ({', '.join(missing)}). "
                    "Install via: pip install -e .[vocal,tts-onnx]"
                ),
                missing_packages=missing,
            )
        providers = select_onnx_providers("auto")
        return HealthcheckResult(
            ok=True,
            plugin_id=self.metadata.plugin_id,
            detail=f"audio-separator ready (ONNX providers: {', '.join(providers)}).",
            missing_packages=[],
        )

    def load(self, device: str = "cpu") -> None:
        """Configure active ONNX Runtime providers without leaking static handles."""
        self._device = device
        self._active_providers = select_onnx_providers(device)
        self._loaded = True

    def unload(self) -> None:
        """Release Separator instance, ONNX sessions, and GPU VRAM completely."""
        separator = self._separator
        self._separator = None
        self._loaded_model_name = None
        self._active_providers = []
        if separator is not None:
            model_inst = getattr(separator, "model_instance", None)
            if model_inst is not None:
                for attr in ("model_run", "ort_session", "session", "model"):
                    if hasattr(model_inst, attr):
                        try:
                            setattr(model_inst, attr, None)
                        except Exception as exc:
                            _ = exc
            if hasattr(separator, "model_instance"):
                try:
                    separator.model_instance = None
                except Exception as exc:
                    _ = exc
            del separator
        self._loaded = False
        self._device = None
        release_process_vram()

    def separate(
        self,
        input_audio: Path,
        output_dir: Path,
        *,
        options: dict[str, Any] | None = None,
    ) -> tuple[Path, Path]:
        """Separate vocals and instrumental stems using UVR-MDX-NET-Inst_HQ_3.onnx."""
        if not input_audio.is_file():
            raise FileNotFoundError(f"Input audio not found for separation: {input_audio}")

        opts = dict(options or {})
        output_dir.mkdir(parents=True, exist_ok=True)
        model_name = str(opts.get("model_name", DEFAULT_MODEL_NAME)).strip() or DEFAULT_MODEL_NAME
        model_dir_raw = opts.get("model_dir")
        if model_dir_raw:
            model_dir = Path(str(model_dir_raw))
        else:
            model_dir = Path(__file__).resolve().parents[3] / "runtime" / "models" / "audio_separator"
        model_dir.mkdir(parents=True, exist_ok=True)

        providers = select_onnx_providers(
            str(opts.get("device", self._device or "auto"))
        )
        self._active_providers = providers

        separator_factory = opts.get("separator_factory")
        if callable(separator_factory):
            separator = separator_factory(
                output_dir=output_dir,
                model_dir=model_dir,
                model_name=model_name,
                providers=providers,
            )
            self._separator = separator
            raw_outputs = separator.separate(str(input_audio))
        else:
            from audio_separator.separator import Separator

            use_autocast = "CUDAExecutionProvider" in providers
            separator = Separator(
                output_dir=str(output_dir),
                output_format="WAV",
                model_file_dir=str(model_dir),
                use_autocast=use_autocast,
            )
            self._separator = separator
            separator.load_model(model_filename=model_name)
            self._loaded_model_name = model_name
            raw_outputs = separator.separate(str(input_audio))

        generated_paths: list[Path] = []
        for item in raw_outputs or []:
            candidate = Path(str(item))
            if not candidate.is_absolute():
                candidate = output_dir / candidate
            generated_paths.append(candidate)

        return identify_separated_stems(generated_paths)
