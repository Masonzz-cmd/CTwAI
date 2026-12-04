"""Isolated subprocess NDJSON worker for hardsub OCR (VSE workflow + PaddleOCR).

Implements Skill 04 sections 1 & 3:
  1. Immediately duplicates FD 1 for clean NDJSON output and redirects both
     Python `sys.stdout` and OS FD 1 to `stderr` BEFORE any third-party AI
     library import so PaddleOCR / MKL / CUDA info logs never corrupt NDJSON.
  2. Accepts explicit `rois` from the Engine payload; only falls back to the
     bottom 25% of the video frame with an explicit warning when `rois` is empty.
  3. Samples video at `fps_sample=3` using `cv2.VideoCapture`.
  4. Filters duplicate frames via 200px-wide grayscale Frame Diff (MAD < 4.5).
  5. Runs `PaddleOCR(use_angle_cls=False, lang=...)` only on changed frames.
  6. Merges consecutive utterances using `rapidfuzz.fuzz.ratio > 85%`, picks
     the highest-confidence text in each merged span, and drops noise < 250ms.
  7. Exits cleanly on `{"cmd": "shutdown"}` so Windows reclaims 100% of VRAM.
"""

from __future__ import annotations

import gc
import json
import os
import sys
import traceback
from dataclasses import dataclass
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Callable, TextIO

DEFAULT_FPS_SAMPLE = 3.0
DEFAULT_MAD_THRESHOLD = 4.5
DEFAULT_SIMILARITY_THRESHOLD = 85.0
DEFAULT_MIN_DURATION_MS = 250
DEFAULT_DIFF_WIDTH = 200

_PADDLE_LANG_MAP: dict[str, str] = {
    "auto": "ch",
    "zh": "ch",
    "zh-cn": "ch",
    "zh-tw": "chinese_cht",
    "en": "en",
    "vi": "vi",
    "ja": "japan",
    "ko": "korean",
    "fr": "fr",
    "de": "german",
    "es": "es",
    "ru": "ru",
}


def setup_isolated_protocol_stdout() -> TextIO:
    """Reserve raw FD 1 for clean NDJSON and redirect library stdout to stderr.

    Must be called at process entrypoint before importing cv2/paddleocr/numpy.
    """
    protocol_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    return os.fdopen(protocol_fd, "w", encoding="utf-8", buffering=1)


def write_ndjson_frame(stream: TextIO, frame: dict[str, Any]) -> None:
    """Write a single UTF-8 NDJSON frame and flush immediately."""
    stream.write(json.dumps(frame, ensure_ascii=False) + "\n")
    stream.flush()


def map_paddle_lang(source_lang: str) -> str:
    """Map ISO language code to PaddleOCR language identifier."""
    key = source_lang.strip().lower()
    return _PADDLE_LANG_MAP.get(key, key or "ch")


def normalize_rois(
    rois: list[dict[str, Any]] | None,
    frame_width: int,
    frame_height: int,
) -> tuple[list[dict[str, int]], bool]:
    """Validate and clamp ROI boxes to video bounds.

    Falls back to bottom 25% strip ONLY when `rois` is empty, returning
    `(normalized_boxes, used_fallback)`.
    """
    if frame_width <= 0 or frame_height <= 0:
        raise ValueError(
            f"Invalid video dimensions: {frame_width}x{frame_height}"
        )

    cleaned: list[dict[str, int]] = []
    for raw in rois or []:
        if not isinstance(raw, dict):
            continue
        x = max(0, min(frame_width - 1, int(raw.get("x", 0))))
        y = max(0, min(frame_height - 1, int(raw.get("y", 0))))
        w = max(1, min(frame_width - x, int(raw.get("w", 0))))
        h = max(1, min(frame_height - y, int(raw.get("h", 0))))
        if w > 0 and h > 0:
            cleaned.append({"x": x, "y": y, "w": w, "h": h})

    if cleaned:
        return cleaned, False

    fallback_h = max(1, int(round(frame_height * 0.25)))
    fallback_y = max(0, frame_height - fallback_h)
    return [{"x": 0, "y": fallback_y, "w": frame_width, "h": fallback_h}], True


def compute_gray_mad(prev_gray: Any, curr_gray: Any) -> float:
    """Compute Mean Absolute Difference (MAD) between two grayscale 2D arrays.

    Works with NumPy arrays in production and nested lists/tuples in pure-Python tests.
    """
    if hasattr(prev_gray, "shape") and hasattr(curr_gray, "shape"):
        import numpy as np

        if prev_gray.shape != curr_gray.shape:
            return 255.0
        diff = np.abs(prev_gray.astype(np.float32) - curr_gray.astype(np.float32))
        return float(np.mean(diff))

    if len(prev_gray) != len(curr_gray):
        return 255.0
    total = 0.0
    count = 0
    for row_a, row_b in zip(prev_gray, curr_gray):
        if len(row_a) != len(row_b):
            return 255.0
        for px_a, px_b in zip(row_a, row_b):
            total += abs(float(px_a) - float(px_b))
            count += 1
    return (total / count) if count > 0 else 0.0


def text_similarity_ratio(text_a: str, text_b: str) -> float:
    """Compute similarity percentage (0..100) using rapidfuzz.fuzz.ratio."""
    norm_a = " ".join(text_a.strip().split())
    norm_b = " ".join(text_b.strip().split())
    if not norm_a and not norm_b:
        return 100.0
    if not norm_a or not norm_b:
        return 0.0
    try:
        from rapidfuzz import fuzz

        return float(fuzz.ratio(norm_a, norm_b))
    except ImportError:
        return float(SequenceMatcher(None, norm_a, norm_b).ratio() * 100.0)


@dataclass(frozen=True)
class FrameOcrObservation:
    """Single sampled video frame OCR reading in integer milliseconds."""

    timestamp_ms: int
    text: str
    confidence: float


def group_ocr_observations(
    observations: list[FrameOcrObservation],
    *,
    similarity_threshold: float = DEFAULT_SIMILARITY_THRESHOLD,
    min_duration_ms: int = DEFAULT_MIN_DURATION_MS,
    frame_step_ms: int = 333,
) -> list[dict[str, Any]]:
    """Merge consecutive frames with `rapidfuzz.fuzz.ratio > 85%` and drop < 250ms noise.

    For each merged utterance span, selects the text reading with the highest OCR
    confidence score as the canonical representative.
    """
    if not observations:
        return []

    ordered = sorted(observations, key=lambda obs: obs.timestamp_ms)
    step_ms = max(1, int(frame_step_ms))

    active_start_ms: int | None = None
    active_last_ms: int = 0
    active_best_text: str = ""
    active_best_conf: float = -1.0
    active_anchor_text: str = ""

    raw_spans: list[tuple[int, int, str, float]] = []

    def _flush_active() -> None:
        nonlocal active_start_ms, active_last_ms, active_best_text, active_best_conf, active_anchor_text
        if active_start_ms is not None and active_best_text.strip():
            end_ms = active_last_ms + step_ms
            if end_ms - active_start_ms >= min_duration_ms:
                raw_spans.append(
                    (
                        int(active_start_ms),
                        int(end_ms),
                        active_best_text.strip(),
                        round(float(max(0.0, active_best_conf)), 4),
                    )
                )
        active_start_ms = None
        active_last_ms = 0
        active_best_text = ""
        active_best_conf = -1.0
        active_anchor_text = ""

    for obs in ordered:
        cleaned = " ".join(obs.text.strip().split())
        if not cleaned:
            _flush_active()
            continue

        if active_start_ms is None:
            active_start_ms = int(obs.timestamp_ms)
            active_last_ms = int(obs.timestamp_ms)
            active_best_text = cleaned
            active_best_conf = float(obs.confidence)
            active_anchor_text = cleaned
            continue

        max_gap_ms = max(step_ms * 2 + 50, 500)
        sim = text_similarity_ratio(active_anchor_text, cleaned)
        if (obs.timestamp_ms - active_last_ms) <= max_gap_ms and sim > similarity_threshold:
            active_last_ms = int(obs.timestamp_ms)
            if float(obs.confidence) > active_best_conf:
                active_best_text = cleaned
                active_best_conf = float(obs.confidence)
                active_anchor_text = cleaned
        else:
            _flush_active()
            active_start_ms = int(obs.timestamp_ms)
            active_last_ms = int(obs.timestamp_ms)
            active_best_text = cleaned
            active_best_conf = float(obs.confidence)
            active_anchor_text = cleaned

    _flush_active()

    utterances: list[dict[str, Any]] = []
    for idx, (start_ms, end_ms, text, confidence) in enumerate(raw_spans, start=1):
        utterances.append(
            {
                "id": idx,
                "start_ms": start_ms,
                "end_ms": end_ms,
                "text": text,
                "confidence": confidence,
            }
        )
    return utterances


def _extract_text_from_paddle_result(raw_result: Any) -> tuple[str, float]:
    """Parse PaddleOCR output list into joined text and average confidence."""
    if not raw_result:
        return "", 0.0

    texts: list[str] = []
    confs: list[float] = []

    blocks = raw_result if isinstance(raw_result, list) else [raw_result]
    for block in blocks:
        if not block:
            continue
        lines = block if isinstance(block, list) else [block]
        for entry in lines:
            if (
                isinstance(entry, (list, tuple))
                and len(entry) >= 2
                and isinstance(entry[1], (list, tuple))
                and len(entry[1]) >= 2
            ):
                txt = str(entry[1][0]).strip()
                try:
                    conf = float(entry[1][1])
                except (TypeError, ValueError):
                    conf = 0.0
                if txt:
                    texts.append(txt)
                    confs.append(conf)

    if not texts:
        return "", 0.0
    avg_conf = sum(confs) / len(confs) if confs else 0.0
    return " ".join(texts), avg_conf


def _resize_gray_for_diff(crop_bgr: Any, *, target_width: int = DEFAULT_DIFF_WIDTH) -> Any:
    """Convert BGR ROI crop to grayscale resized to 200px width for MAD frame diff."""
    import cv2

    gray = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    orig_h, orig_w = gray.shape[:2]
    if orig_w <= 0 or orig_h <= 0:
        return gray
    if orig_w == target_width:
        return gray
    scaled_h = max(1, int(round((orig_h * target_width) / orig_w)))
    return cv2.resize(gray, (target_width, scaled_h), interpolation=cv2.INTER_AREA)


class _PaddleWorkerRuntime:
    """Stateful worker runtime releasing PaddleOCR handles cleanly on shutdown."""

    def __init__(self) -> None:
        self._ocr: Any = None
        self._ocr_key: tuple[str, bool] | None = None

    def _get_ocr(self, *, paddle_lang: str, use_gpu: bool) -> Any:
        key = (paddle_lang, use_gpu)
        if self._ocr is None or self._ocr_key != key:
            self.release()
            from paddleocr import PaddleOCR

            self._ocr = PaddleOCR(
                use_angle_cls=False,
                lang=paddle_lang,
                use_gpu=use_gpu,
                show_log=False,
            )
            self._ocr_key = key
        return self._ocr

    def release(self) -> None:
        """Drop PaddleOCR instance and run GC to free CPU/GPU buffers."""
        self._ocr = None
        self._ocr_key = None
        gc.collect()

    def run_ocr_task(
        self,
        payload: dict[str, Any],
        *,
        emit_progress: Callable[[float, str], None],
    ) -> dict[str, Any]:
        """Run ROI-cropped, frame-diff-filtered PaddleOCR over a video file."""
        import cv2

        video_path_raw = str(payload.get("video_path", "")).strip()
        if not video_path_raw:
            raise ValueError("Payload missing required 'video_path'.")
        video_path = Path(video_path_raw)
        if not video_path.is_file():
            raise FileNotFoundError(f"Video file not found: {video_path}")

        options = payload.get("options")
        opts = options if isinstance(options, dict) else {}

        fps_sample = max(0.5, float(opts.get("fps_sample", DEFAULT_FPS_SAMPLE)))
        mad_threshold = max(0.0, float(opts.get("mad_threshold", DEFAULT_MAD_THRESHOLD)))
        sim_threshold = float(opts.get("similarity_threshold", DEFAULT_SIMILARITY_THRESHOLD))
        min_duration_ms = max(50, int(opts.get("min_duration_ms", DEFAULT_MIN_DURATION_MS)))
        source_lang = str(opts.get("language", payload.get("language", "auto")))
        paddle_lang = map_paddle_lang(source_lang)
        device = str(opts.get("device", "cpu")).strip().lower()
        use_gpu = device.startswith("cuda") or device == "gpu"

        cap = cv2.VideoCapture(str(video_path))
        if not cap.isOpened():
            raise RuntimeError(f"OpenCV failed to open video: {video_path}")

        try:
            src_fps = float(cap.get(cv2.CAP_PROP_FPS) or 25.0)
            if src_fps <= 0.0:
                src_fps = 25.0
            total_frames = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
            frame_width = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH) or 0)
            frame_height = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT) or 0)

            raw_rois = payload.get("rois")
            rois, used_fallback = normalize_rois(
                raw_rois if isinstance(raw_rois, list) else None,
                frame_width,
                frame_height,
            )
            if used_fallback:
                emit_progress(
                    1.0,
                    "Cảnh báo: Không có ROI OCR — fallback tạm về 25% đáy khung hình.",
                )

            frame_interval = max(1, int(round(src_fps / fps_sample)))
            frame_step_ms = max(1, int(round((frame_interval / src_fps) * 1000.0)))

            ocr_engine = self._get_ocr(paddle_lang=paddle_lang, use_gpu=use_gpu)

            prev_grays: list[Any] = [None] * len(rois)
            prev_texts: list[tuple[str, float]] = [("", 0.0)] * len(rois)
            observations: list[FrameOcrObservation] = []

            frame_idx = 0
            sampled_count = 0
            ocr_invocations = 0
            skipped_by_mad = 0
            last_reported_pct = -5.0

            while True:
                ok, frame = cap.read()
                if not ok:
                    break

                if frame_idx % frame_interval == 0:
                    sampled_count += 1
                    timestamp_ms = int(round((frame_idx / src_fps) * 1000.0))

                    frame_texts: list[str] = []
                    frame_confs: list[float] = []

                    for roi_idx, box in enumerate(rois):
                        crop = frame[
                            box["y"] : box["y"] + box["h"],
                            box["x"] : box["x"] + box["w"],
                        ]
                        gray_200 = _resize_gray_for_diff(crop, target_width=DEFAULT_DIFF_WIDTH)

                        if prev_grays[roi_idx] is not None:
                            mad = compute_gray_mad(prev_grays[roi_idx], gray_200)
                        else:
                            mad = 255.0

                        if mad < mad_threshold:
                            skipped_by_mad += 1
                            txt, conf = prev_texts[roi_idx]
                        else:
                            prev_grays[roi_idx] = gray_200
                            ocr_invocations += 1
                            raw_ocr = ocr_engine.ocr(crop, cls=False)
                            txt, conf = _extract_text_from_paddle_result(raw_ocr)
                            prev_texts[roi_idx] = (txt, conf)

                        if txt:
                            frame_texts.append(txt)
                            frame_confs.append(conf)

                    joined_text = " ".join(frame_texts).strip()
                    mean_conf = (
                        sum(frame_confs) / len(frame_confs) if frame_confs else 0.0
                    )
                    observations.append(
                        FrameOcrObservation(
                            timestamp_ms=timestamp_ms,
                            text=joined_text,
                            confidence=mean_conf,
                        )
                    )

                    if total_frames > 0:
                        pct = min(99.0, (frame_idx / total_frames) * 100.0)
                        if pct - last_reported_pct >= 5.0:
                            last_reported_pct = pct
                            emit_progress(
                                round(pct, 1),
                                f"Đang OCR khung hình {frame_idx}/{total_frames}",
                            )

                frame_idx += 1

            utterances = group_ocr_observations(
                observations,
                similarity_threshold=sim_threshold,
                min_duration_ms=min_duration_ms,
                frame_step_ms=frame_step_ms,
            )
            emit_progress(100.0, f"Hoàn tất OCR ({len(utterances)} câu).")
            return {
                "utterances": utterances,
                "used_fallback_roi": used_fallback,
                "rois": rois,
                "stats": {
                    "total_frames": frame_idx,
                    "sampled_frames": sampled_count,
                    "ocr_invocations": ocr_invocations,
                    "skipped_by_mad": skipped_by_mad,
                    "fps_sample": fps_sample,
                    "mad_threshold": mad_threshold,
                },
            }
        finally:
            cap.release()


def serve_forever(protocol_out: TextIO, stdin_stream: TextIO) -> int:
    """Run the NDJSON request/response loop until `shutdown` or EOF."""
    runtime = _PaddleWorkerRuntime()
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
                        "message": f"Unsupported worker command '{cmd}'.",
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
                        "message": "Command 'run' requires an object 'payload'.",
                        "traceback": "",
                    },
                )
                continue

            def _emit_progress(pct: float, message: str) -> None:
                write_ndjson_frame(
                    protocol_out,
                    {
                        "type": "progress",
                        "percent": float(pct),
                        "message": str(message),
                    },
                )

            try:
                data = runtime.run_ocr_task(payload, emit_progress=_emit_progress)
                write_ndjson_frame(
                    protocol_out,
                    {
                        "type": "result",
                        "ok": True,
                        "data": data,
                    },
                )
            except MemoryError as exc:
                runtime.release()
                write_ndjson_frame(
                    protocol_out,
                    {
                        "type": "error",
                        "code": "OOM_VRAM",
                        "message": str(exc),
                        "traceback": traceback.format_exc(),
                    },
                )
            except Exception as exc:
                err_code = (
                    "OOM_VRAM"
                    if "out of memory" in str(exc).lower()
                    else "OCR_RUNTIME_ERROR"
                )
                write_ndjson_frame(
                    protocol_out,
                    {
                        "type": "error",
                        "code": err_code,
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
