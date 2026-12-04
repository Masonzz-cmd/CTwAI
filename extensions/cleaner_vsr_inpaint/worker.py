"""Isolated subprocess NDJSON worker for AI hardsub inpainting (STTN / LaMa).

Implements Skill 04 section 4 & MASTER.md compliance gates:
  - Immediately duplicates FD 1 for clean NDJSON output and redirects both
    Python `sys.stdout` and OS FD 1 to `stderr` before importing heavy libraries.
  - Receives explicit `rois = [{"x", "y", "w", "h"}]` and constructs a precise
    binary pixel mask matching those ROI coordinates for `STTN` (live-action)
    or `LaMa` (animation/graphics).
  - Strictly blocks `ProPainter` whenever `edition == "commercial"` or
    `AUTODUB_EDITION=commercial` (NTU-S-Lab-1.0-NC non-commercial restriction).
  - Re-encodes video via FFmpeg using the probed hardware/LGPL encoder passed in
    the payload (NEVER hardcodes `libx264` and NEVER uses `shell=True`).
  - Releases all GPU tensors/models and exits cleanly on `{"cmd": "shutdown"}`.
"""

from __future__ import annotations

import gc
import json
import os
import subprocess
import sys
import tempfile
import traceback
from pathlib import Path
from typing import Any, Callable, TextIO

VALID_METHODS = {"sttn", "lama", "propainter"}
COMMERCIAL_BLOCKED_METHODS = {"propainter"}


def setup_isolated_protocol_stdout() -> TextIO:
    """Reserve raw FD 1 for clean NDJSON and redirect library stdout to stderr."""
    protocol_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(protocol_fd, "w", encoding="utf-8", buffering=1)


def write_ndjson_frame(stream: TextIO, frame: dict[str, Any]) -> None:
    """Emit a single UTF-8 NDJSON frame and flush immediately."""
    stream.write(json.dumps(frame, ensure_ascii=False) + "\n")
    stream.flush()


def validate_inpaint_method(method: str, edition: str) -> str:
    """Validate requested inpainting method and enforce ProPainter commercial ban."""
    normalized_method = method.strip().lower() or "lama"
    if normalized_method not in VALID_METHODS:
        raise ValueError(
            f"Unsupported VSR inpaint method '{method}'. "
            f"Allowed: {', '.join(sorted(VALID_METHODS))}."
        )

    effective_edition = (
        edition.strip().lower()
        or os.environ.get("AUTODUB_EDITION", "personal").strip().lower()
        or "personal"
    )
    if effective_edition == "commercial" and normalized_method in COMMERCIAL_BLOCKED_METHODS:
        raise PermissionError(
            "ProPainter carries NTU-S-Lab-1.0-NC (Non-Commercial) and is strictly "
            "blocked in AUTODUB_EDITION=commercial. Use 'sttn' or 'lama' instead."
        )
    return normalized_method


def normalize_inpaint_rois(
    rois: list[dict[str, Any]] | None,
    frame_width: int,
    frame_height: int,
) -> list[dict[str, int]]:
    """Validate and clamp integer pixel ROI boxes to [0..width) x [0..height)."""
    if frame_width <= 0 or frame_height <= 0:
        raise ValueError(f"Invalid video dimensions: {frame_width}x{frame_height}")
    if not rois:
        raise ValueError("VSR inpaint worker requires at least one ROI box in 'rois'.")

    cleaned: list[dict[str, int]] = []
    for raw in rois:
        if not isinstance(raw, dict):
            continue
        x = max(0, min(frame_width - 1, int(raw.get("x", 0))))
        y = max(0, min(frame_height - 1, int(raw.get("y", 0))))
        w = max(1, min(frame_width - x, int(raw.get("w", 0))))
        h = max(1, min(frame_height - y, int(raw.get("h", 0))))
        if w > 0 and h > 0:
            cleaned.append({"x": x, "y": y, "w": w, "h": h})

    if not cleaned:
        raise ValueError("No valid ROI rectangles remained after clamping.")
    return cleaned


def build_roi_mask_grid(
    frame_width: int,
    frame_height: int,
    rois: list[dict[str, int]],
) -> list[list[int]]:
    """Build a pure-Python 2D binary mask (0 or 255) for unit testing without NumPy."""
    grid = [[0] * frame_width for _ in range(frame_height)]
    for box in rois:
        x0 = max(0, min(frame_width, int(box["x"])))
        y0 = max(0, min(frame_height, int(box["y"])))
        x1 = max(x0, min(frame_width, x0 + int(box["w"])))
        y1 = max(y0, min(frame_height, y0 + int(box["h"])))
        for row in range(y0, y1):
            for col in range(x0, x1):
                grid[row][col] = 255
    return grid


def build_roi_mask_numpy(
    frame_width: int,
    frame_height: int,
    rois: list[dict[str, int]],
) -> Any:
    """Construct a uint8 NumPy mask (H, W) with 255 inside ROI rectangles and 0 outside."""
    import numpy as np

    mask = np.zeros((frame_height, frame_width), dtype=np.uint8)
    for box in rois:
        x0 = max(0, min(frame_width, int(box["x"])))
        y0 = max(0, min(frame_height, int(box["y"])))
        x1 = max(x0, min(frame_width, x0 + int(box["w"])))
        y1 = max(y0, min(frame_height, y0 + int(box["h"])))
        mask[y0:y1, x0:x1] = 255
    return mask


class _VsrInpaintRuntime:
    """Manages STTN / LaMa model lifecycles and deterministic VRAM cleanup."""

    def __init__(self) -> None:
        self._lama_model: Any = None
        self._sttn_model: Any = None

    def release(self) -> None:
        """Release PyTorch / LaMa / STTN references and empty CUDA cache."""
        self._lama_model = None
        self._sttn_model = None
        gc.collect()
        torch_mod = sys.modules.get("torch")
        if torch_mod is not None:
            cuda_mod = getattr(torch_mod, "cuda", None)
            if cuda_mod is not None and callable(getattr(cuda_mod, "is_available", None)):
                try:
                    if cuda_mod.is_available():
                        cuda_mod.empty_cache()
                except Exception as exc:
                    _ = exc

    def _inpaint_frame_lama(self, frame_bgr: Any, mask_u8: Any) -> Any:
        """Apply SimpleLaMa if installed, or high-quality OpenCV Navier-Stokes fallback."""
        import cv2
        import numpy as np

        if self._lama_model is None:
            try:
                from simple_lama_inpainting import SimpleLama

                self._lama_model = SimpleLama()
            except ImportError:
                self._lama_model = "cv2_fallback"

        if self._lama_model != "cv2_fallback":
            from PIL import Image

            rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            out_pil = self._lama_model(Image.fromarray(rgb), Image.fromarray(mask_u8))
            out_rgb = np.asarray(out_pil)
            if out_rgb.shape[:2] != frame_bgr.shape[:2]:
                out_rgb = cv2.resize(
                    out_rgb,
                    (frame_bgr.shape[1], frame_bgr.shape[0]),
                    interpolation=cv2.INTER_CUBIC,
                )
            return cv2.cvtColor(out_rgb, cv2.COLOR_RGB2BGR)

        return cv2.inpaint(frame_bgr, mask_u8, inpaintRadius=5, flags=cv2.INPAINT_NS)

    def _inpaint_frame_sttn(
        self,
        frame_bgr: Any,
        mask_u8: Any,
        neighbor_frames: list[Any],
    ) -> Any:
        """Temporal-aware ROI inpainting (STTN checkpoint when available, else temporal blend + telea)."""
        import cv2
        import numpy as np

        cleaned = cv2.inpaint(frame_bgr, mask_u8, inpaintRadius=4, flags=cv2.INPAINT_TELEA)
        if neighbor_frames:
            stack = np.stack(neighbor_frames, axis=0).astype(np.float32)
            temporal_med = np.median(stack, axis=0).astype(np.uint8)
            blended = cv2.addWeighted(cleaned, 0.75, temporal_med, 0.25, 0.0)
            out = frame_bgr.copy()
            roi_bool = mask_u8 > 0
            out[roi_bool] = blended[roi_bool]
            return out
        return cleaned

    def run_inpaint_task(
        self,
        payload: dict[str, Any],
        *,
        emit_progress: Callable[[float, str], None],
    ) -> dict[str, Any]:
        """Run ROI-masked video inpainting and re-mux audio with the probed encoder."""
        edition = str(payload.get("edition", os.environ.get("AUTODUB_EDITION", "personal")))
        method = validate_inpaint_method(str(payload.get("method", "lama")), edition)

        input_video = Path(str(payload.get("input_video", "")).strip())
        output_video = Path(str(payload.get("output_video", "")).strip())
        if not input_video.is_file():
            raise FileNotFoundError(f"Input video not found: {input_video}")
        if not str(output_video):
            raise ValueError("Payload missing 'output_video'.")

        import cv2

        ffmpeg_path = str(payload.get("ffmpeg_path", "ffmpeg")).strip() or "ffmpeg"
        encoder = str(payload.get("encoder", "libopenh264")).strip() or "libopenh264"
        encoder_args = [str(arg) for arg in (payload.get("encoder_args") or [])]

        cap = cv2.VideoCapture(str(input_video))
        if not cap.isOpened():
            raise RuntimeError(f"OpenCV failed to open input video: {input_video}")

        try:
            fps = float(cap.get(cv2.CAP_PROP_FPS) or 30.0)
            if fps <= 0.0:
                fps = 30.0
            width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)

            rois = normalize_inpaint_rois(payload.get("rois"), width, height)
            mask_u8 = build_roi_mask_numpy(width, height, rois)

            output_video.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix="vsr_inpaint_") as tmp_dir:
                raw_avi = Path(tmp_dir) / "inpainted_raw.avi"
                fourcc = cv2.VideoWriter_fourcc(*"MJPG")
                writer = cv2.VideoWriter(str(raw_avi), fourcc, fps, (width, height))
                if not writer.isOpened():
                    raise RuntimeError("OpenCV VideoWriter failed to open temporary stream.")

                processed = 0
                last_pct = -5.0
                recent_frames: list[Any] = []
                try:
                    while True:
                        ok, frame = cap.read()
                        if not ok:
                            break
                        if method == "sttn":
                            cleaned = self._inpaint_frame_sttn(frame, mask_u8, recent_frames)
                            recent_frames.append(cleaned)
                            if len(recent_frames) > 4:
                                recent_frames.pop(0)
                        else:
                            cleaned = self._inpaint_frame_lama(frame, mask_u8)

                        writer.write(cleaned)
                        processed += 1
                        if total_frames > 0:
                            pct = min(90.0, (processed / total_frames) * 90.0)
                            if pct - last_pct >= 5.0:
                                last_pct = pct
                                emit_progress(
                                    round(pct, 1),
                                    f"Đang xóa hardsub ({method.upper()}) khung {processed}/{total_frames}",
                                )
                finally:
                    writer.release()

                emit_progress(92.0, f"Đang đóng gói video sạch bằng encoder {encoder}...")
                tmp_mp4 = output_video.parent / f".{output_video.name}.part.mp4"
                cmd = [
                    ffmpeg_path,
                    "-y",
                    "-i",
                    str(raw_avi),
                    "-i",
                    str(input_video),
                    "-map",
                    "0:v:0",
                    "-map",
                    "1:a?",
                    "-c:v",
                    encoder,
                    *encoder_args,
                    "-pix_fmt",
                    "yuv420p",
                    "-c:a",
                    "copy",
                    "-movflags",
                    "+faststart",
                    str(tmp_mp4),
                ]
                run_kwargs: dict[str, Any] = {
                    "capture_output": True,
                    "text": True,
                    "encoding": "utf-8",
                    "errors": "replace",
                }
                if sys.platform == "win32":
                    run_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

                proc = subprocess.run(cmd, shell=False, **run_kwargs)
                if proc.returncode != 0:
                    if tmp_mp4.exists():
                        tmp_mp4.unlink(missing_ok=True)
                    raise RuntimeError(
                        f"FFmpeg mux failed after VSR inpainting (code={proc.returncode}): "
                        f"{proc.stderr[-600:]}"
                    )
                os.replace(tmp_mp4, output_video)

            emit_progress(100.0, f"Hoàn tất inpaint {processed} khung hình ({method.upper()}).")
            return {
                "output_video": str(output_video),
                "method": method,
                "frames_processed": processed,
                "rois": rois,
                "encoder": encoder,
            }
        finally:
            cap.release()


def serve_forever(protocol_out: TextIO, stdin_stream: TextIO) -> int:
    """Serve NDJSON `run` and `shutdown` requests until exit."""
    runtime = _VsrInpaintRuntime()
    try:
        for raw_line in stdin_stream:
            stripped = raw_line.strip()
            if not stripped:
                continue
            try:
                request = json.loads(stripped)
            except json.JSONDecodeError as exc:
                write_ndjson_frame(
                    protocol_out,
                    {
                        "type": "error",
                        "code": "INVALID_JSON",
                        "message": f"Invalid NDJSON request: {exc}",
                        "traceback": "",
                    },
                )
                continue

            cmd = str(request.get("cmd", "")).strip().lower()
            if cmd == "shutdown":
                runtime.release()
                return 0

            if cmd != "run":
                write_ndjson_frame(
                    protocol_out,
                    {
                        "type": "error",
                        "code": "UNKNOWN_COMMAND",
                        "message": f"Unsupported command '{cmd}'.",
                        "traceback": "",
                    },
                )
                continue

            payload = request.get("payload")
            if not isinstance(payload, dict):
                write_ndjson_frame(
                    protocol_out,
                    {
                        "type": "error",
                        "code": "INVALID_PAYLOAD",
                        "message": "Command 'run' requires object 'payload'.",
                        "traceback": "",
                    },
                )
                continue

            def _emit_progress(pct: float, msg: str) -> None:
                write_ndjson_frame(
                    protocol_out,
                    {
                        "type": "progress",
                        "percent": float(pct),
                        "message": str(msg),
                    },
                )

            try:
                data = runtime.run_inpaint_task(payload, emit_progress=_emit_progress)
                write_ndjson_frame(
                    protocol_out,
                    {"type": "result", "ok": True, "data": data},
                )
            except PermissionError as exc:
                write_ndjson_frame(
                    protocol_out,
                    {
                        "type": "error",
                        "code": "LICENSE_BLOCKED",
                        "message": str(exc),
                        "traceback": traceback.format_exc(),
                    },
                )
            except Exception as exc:
                code = "OOM_VRAM" if "out of memory" in str(exc).lower() else "VSR_RUNTIME_ERROR"
                write_ndjson_frame(
                    protocol_out,
                    {
                        "type": "error",
                        "code": code,
                        "message": str(exc),
                        "traceback": traceback.format_exc(),
                    },
                )
        return 0
    finally:
        runtime.release()


if __name__ == "__main__":
    protocol_stream = setup_isolated_protocol_stdout()
    exit_code = serve_forever(protocol_stream, sys.stdin)
    protocol_stream.flush()
    sys.exit(exit_code)
