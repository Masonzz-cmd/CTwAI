"""Milestone M4 Verification Gate — Offline Execution, Subprocess Isolation & VRAM Reclamation.

Validates every Milestone M4 requirement completely offline (with network sockets blocked):
  1. `SubprocessWorkerBridge` refuses core `sys.executable`, streams NDJSON `progress` /
     `result` / `error`, isolates noisy stdout to stderr, shuts down cleanly within 5s,
     and terminates hung workers after timeout.
  2. `extensions/ocr_paddle/worker.py`: mandatory ROI clamping + bottom-25% fallback warning,
     200px grayscale Frame Diff MAD (< 4.5 skips duplicate frames), `rapidfuzz.fuzz.ratio > 85%`
     merging with highest-confidence selection, and < 250ms noise filtering.
  3. `PaddleOcrExtractor`: spawns isolated subprocess, passes ROI payload, and guarantees
     worker PID exits after extraction / `unload()`.
  4. `AudioSeparatorVocalSplitter`: ONNX provider priority (`CUDAExecutionProvider` ->
     `DmlExecutionProvider` -> `CPUExecutionProvider`), case-insensitive `(vocals)` /
     `(instrumental)` matching + diagnostic error listing files, and clean `unload()`.
  5. `SupertonicOnnxTTS` & `VieNeu03bTTS`: language validation, offline WAV generation,
     strict 2-lock compliance blocking (`AUTODUB_EDITION=commercial` blocks `tts.vieneu_03b`
     with `commercial_ok=False` CC-BY-NC-4.0 warning and blocks unverified M4 plugins).
  6. `LlmApiTranslator` + `PipelineRunner`:
     - Recap mode: 15-30s scene blocks, `first_person` / `third_person` POV, automatic
       `timeline_cuts` persisted in `project.json`.
     - Reaction mode: inserts `speaker="reactor"` (`speaker_id="reactor"`) comments into
       `gap_ms > 2000` slots with dedicated reactor voice mapping.
  7. End-to-end offline pipeline + VRAM reclamation verification after each stage.
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import shutil
import socket
import sys
import textwrap
import time
import wave
from pathlib import Path
from typing import Any

import pytest

from engine.contracts.plugin_registry import LicenseError
from engine.contracts.schemas import (
    Edition,
    ProfileName,
    ProjectConfig,
    RoiBox,
    Segment,
)
from engine.core.hardware_probe import resolve_ffmpeg_binaries
from engine.core.pipeline_runner import PipelineRunner
from engine.plugins import create_default_registry
from engine.plugins.ocr_paddle import PaddleOcrExtractor
from engine.plugins.trans_llm_api import (
    LlmApiTranslator,
    compute_timeline_cuts_from_keep_ranges,
    find_reaction_gaps,
    group_segments_into_scene_blocks,
)
from engine.plugins.tts_supertonic_onnx import SupertonicOnnxTTS
from engine.plugins.tts_vieneu import CC_BY_NC_WARNING, VieNeu03bTTS
from engine.plugins.vocal_audio_separator import (
    AudioSeparatorVocalSplitter,
    identify_separated_stems,
    select_onnx_providers,
)
from engine.storage.project_store import ProjectStore
from engine.workers.subprocess_bridge import (
    SubprocessWorkerBridge,
    WorkerExecutionError,
    WorkerProtocolError,
    load_extension_manifest,
    query_nvidia_vram_used_mb,
)
from tests.make_fixture_video import generate_fixture_video

REPO_ROOT = Path(__file__).resolve().parents[1]
OCR_WORKER_PATH = REPO_ROOT / "extensions" / "ocr_paddle" / "worker.py"
_FFMPEG_AVAILABLE = resolve_ffmpeg_binaries()[0] is not None


def _load_ocr_worker_module() -> Any:
    """Import extensions/ocr_paddle/worker.py dynamically for pure helper testing."""
    spec = importlib.util.spec_from_file_location("ocr_paddle_worker_mod", OCR_WORKER_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["ocr_paddle_worker_mod"] = module
    spec.loader.exec_module(module)
    return module


def _is_pid_alive(pid: int) -> bool:
    """Return True if process PID is still running on Windows or POSIX."""
    if pid <= 0:
        return False
    if sys.platform == "win32":
        import ctypes

        SYNCHRONIZE = 0x00100000
        handle = ctypes.windll.kernel32.OpenProcess(SYNCHRONIZE, False, int(pid))
        if not handle:
            return False
        try:
            WAIT_TIMEOUT = 0x00000102
            res = ctypes.windll.kernel32.WaitForSingleObject(handle, 0)
            return res == WAIT_TIMEOUT
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _write_fake_extension(
    ext_dir: Path,
    *,
    worker_code: str,
    venv_python_str: str | None = None,
    plugin_id: str = "ocr.paddle",
) -> Path:
    """Create a temporary isolated extension folder with plugin.json and worker.py."""
    ext_dir.mkdir(parents=True, exist_ok=True)
    worker_file = ext_dir / "worker.py"
    worker_file.write_text(textwrap.dedent(worker_code).lstrip(), encoding="utf-8")

    py_str = venv_python_str or sys.executable
    manifest = {
        "plugin_id": plugin_id,
        "name": "Test Isolated Worker",
        "version": "1.0.0",
        "worker_script": "worker.py",
        "venv_python": py_str,
        "venv_python_posix": py_str,
        "shutdown_timeout_s": 1.0,
    }
    (ext_dir / "plugin.json").write_text(
        json.dumps(manifest, indent=2),
        encoding="utf-8",
    )
    return ext_dir


def test_subprocess_bridge_rejects_core_sys_executable(tmp_path: Path) -> None:
    """SubprocessWorkerBridge MUST forbid pointing venv_python at core sys.executable."""
    ext_dir = _write_fake_extension(
        tmp_path / "bad_ext",
        worker_code="import sys\nsys.exit(0)\n",
        venv_python_str=sys.executable,
    )
    with pytest.raises(WorkerProtocolError, match="MUST NOT point to the core Engine"):
        load_extension_manifest(ext_dir, allow_core_python_for_test=False)


def test_subprocess_bridge_ndjson_progress_result_error_and_shutdown(tmp_path: Path) -> None:
    """Verify NDJSON progress/result/error, stdout noise redirection, and clean shutdown."""
    worker_code = """
    import json
    import os
    import sys

    proto_fd = os.dup(1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr
    proto_out = os.fdopen(proto_fd, "w", encoding="utf-8", buffering=1)

    def emit(obj):
        proto_out.write(json.dumps(obj, ensure_ascii=False) + "\\n")
        proto_out.flush()

    for line in sys.stdin:
        req = json.loads(line)
        cmd = req.get("cmd")
        if cmd == "shutdown":
            print("Worker shutting down cleanly")
            break
        if cmd == "run":
            print("INFO: Noisy third-party library log printed to stdout!")
            payload = req.get("payload", {})
            if payload.get("trigger_error"):
                emit({
                    "type": "error",
                    "code": "OOM_VRAM",
                    "message": "Simulated CUDA out of memory",
                    "traceback": "Traceback: simulated OOM",
                })
                continue
            emit({"type": "progress", "percent": 50.0, "message": "Đang xử lý 50%"})
            emit({
                "type": "result",
                "ok": True,
                "data": {"echo_rois": payload.get("rois", []), "pid": os.getpid()},
            })
    """
    ext_dir = _write_fake_extension(tmp_path / "good_ext", worker_code=worker_code)
    progress_events: list[tuple[float, str]] = []

    bridge = SubprocessWorkerBridge(
        ext_dir,
        shutdown_timeout_s=2.0,
        allow_core_python_for_test=True,
    )
    try:
        pid = bridge.start()
        assert bridge.is_running is True
        data = bridge.run_task(
            {"rois": [{"x": 10, "y": 500, "w": 300, "h": 80}]},
            on_progress=lambda pct, msg: progress_events.append((pct, msg)),
        )
        assert data["echo_rois"] == [{"x": 10, "y": 500, "w": 300, "h": 80}]
        assert data["pid"] == pid
        assert progress_events == [(50.0, "Đang xử lý 50%")]

        with pytest.raises(WorkerExecutionError) as exc_info:
            bridge.run_task({"trigger_error": True})
        assert exc_info.value.code == "OOM_VRAM"
        assert "Noisy third-party library log" in bridge.get_stderr_tail()
    finally:
        exit_code = bridge.shutdown(timeout_s=2.0)

    assert exit_code == 0
    assert bridge.is_running is False
    time.sleep(0.05)
    assert _is_pid_alive(pid) is False


def test_subprocess_bridge_terminates_hung_worker_after_timeout(tmp_path: Path) -> None:
    """If a worker ignores shutdown beyond timeout, bridge MUST terminate() it."""
    worker_code = """
    import json
    import sys
    import time

    for line in sys.stdin:
        req = json.loads(line)
        if req.get("cmd") == "shutdown":
            time.sleep(30.0)
            break
    """
    ext_dir = _write_fake_extension(tmp_path / "hung_ext", worker_code=worker_code)
    bridge = SubprocessWorkerBridge(
        ext_dir,
        shutdown_timeout_s=0.3,
        allow_core_python_for_test=True,
    )
    pid = bridge.start()
    assert bridge.is_running is True
    start_ts = time.monotonic()
    bridge.shutdown(timeout_s=0.3)
    elapsed = time.monotonic() - start_ts

    assert elapsed < 4.0
    assert bridge.is_running is False
    time.sleep(0.05)
    assert _is_pid_alive(pid) is False


def test_ocr_paddle_worker_roi_mad_and_rapidfuzz_grouping() -> None:
    """Validate ROI fallback, MAD < 4.5 frame diff, >85% grouping, confidence pick, and <250ms drop."""
    worker_mod = _load_ocr_worker_module()

    # 1. Explicit ROI clamping vs bottom-25% fallback
    explicit_rois, used_fb = worker_mod.normalize_rois(
        [{"x": 40, "y": 1000, "w": 640, "h": 120}],
        720,
        1280,
    )
    assert used_fb is False
    assert explicit_rois == [{"x": 40, "y": 1000, "w": 640, "h": 120}]

    fallback_rois, used_fb_empty = worker_mod.normalize_rois([], 720, 1280)
    assert used_fb_empty is True
    assert fallback_rois == [{"x": 0, "y": 960, "w": 720, "h": 320}]

    # 2. Frame Diff MAD (< 4.5 skipped vs >= 4.5 processed)
    frame_a = [[100, 100, 100], [100, 100, 100]]
    frame_near = [[102, 101, 100], [102, 101, 101]]
    frame_changed = [[100, 220, 220], [220, 100, 220]]
    assert worker_mod.compute_gray_mad(frame_a, frame_near) < 4.5
    assert worker_mod.compute_gray_mad(frame_a, frame_changed) >= 4.5

    # 3. rapidfuzz grouping (> 85% merged, best confidence kept, < 250ms dropped)
    Obs = worker_mod.FrameOcrObservation
    observations = [
        # Valid span 1: 3 frames with slight typo, middle frame has highest confidence (0.98)
        Obs(timestamp_ms=1000, text="Xin chào thế giới!", confidence=0.88),
        Obs(timestamp_ms=1333, text="Xin chào thế giới", confidence=0.98),
        Obs(timestamp_ms=1666, text="Xin chào thế giới.", confidence=0.91),
        # Empty break
        Obs(timestamp_ms=2000, text="", confidence=0.0),
        # Single-frame flash < 250ms (frame_step_ms=150) -> MUST be filtered out as noise
        Obs(timestamp_ms=2500, text="Nhiễu thoáng qua", confidence=0.70),
        Obs(timestamp_ms=2650, text="", confidence=0.0),
        # Valid span 2
        Obs(timestamp_ms=3000, text="Cảnh hành động tiếp theo", confidence=0.92),
        Obs(timestamp_ms=3333, text="Cảnh hành động tiếp theo", confidence=0.95),
    ]
    utterances = worker_mod.group_ocr_observations(
        observations,
        similarity_threshold=85.0,
        min_duration_ms=250,
        frame_step_ms=150,
    )
    assert len(utterances) == 2
    assert utterances[0]["text"] == "Xin chào thế giới"
    assert utterances[0]["confidence"] == pytest.approx(0.98)
    assert utterances[0]["start_ms"] == 1000
    assert utterances[0]["end_ms"] == 1816
    assert utterances[1]["text"] == "Cảnh hành động tiếp theo"
    assert utterances[1]["start_ms"] == 3000


def test_paddle_ocr_extractor_adapter_sends_rois_and_releases_process(tmp_path: Path) -> None:
    """PaddleOcrExtractor passes ROI coordinates to worker and shuts down PID cleanly."""
    worker_code = """
    import json
    import sys

    for line in sys.stdin:
        req = json.loads(line)
        if req.get("cmd") == "shutdown":
            break
        if req.get("cmd") == "run":
            payload = req["payload"]
            rois = payload.get("rois", [])
            sys.stdout.write(json.dumps({
                "type": "result",
                "ok": True,
                "data": {
                    "utterances": [
                        {
                            "id": 1,
                            "start_ms": 500,
                            "end_ms": 2600,
                            "text": f"OCR ROI={rois[0]['x']},{rois[0]['y']},{rois[0]['w']},{rois[0]['h']}",
                            "confidence": 0.96,
                        }
                    ],
                    "stats": {"sampled_frames": 10, "skipped_by_mad": 7},
                },
            }) + "\\n")
            sys.stdout.flush()
    """
    ext_dir = _write_fake_extension(tmp_path / "ocr_paddle", worker_code=worker_code)
    dummy_video = tmp_path / "clip.mp4"
    dummy_video.write_bytes(b"\x00" * 64)

    extractor = PaddleOcrExtractor(
        extension_dir=ext_dir,
        allow_core_python_for_test=True,
    )
    assert extractor.healthcheck().ok is True
    extractor.load("cpu")
    segments = extractor.extract(
        dummy_video,
        language="zh",
        roi_boxes=[RoiBox(x=50, y=980, w=620, h=140, label="sub", mode="ocr")],
    )
    worker_pid = extractor.last_worker_pid
    extractor.unload()

    assert len(segments) == 1
    assert segments[0].src == "OCR ROI=50,980,620,140"
    assert segments[0].start_ms == 500 and segments[0].end_ms == 2600
    assert extractor.last_stats["skipped_by_mad"] == 7
    assert worker_pid is not None
    time.sleep(0.05)
    assert _is_pid_alive(worker_pid) is False


def test_vocal_audio_separator_provider_priority_stem_matching_and_unload(tmp_path: Path) -> None:
    """Verify CUDA -> DirectML -> CPU priority, stem discovery, error listing, and unload()."""
    assert select_onnx_providers(
        "cuda",
        available_providers=["CPUExecutionProvider", "DmlExecutionProvider", "CUDAExecutionProvider"],
    ) == ["CUDAExecutionProvider", "DmlExecutionProvider", "CPUExecutionProvider"]

    assert select_onnx_providers(
        "auto",
        available_providers=["CPUExecutionProvider", "DmlExecutionProvider"],
    ) == ["DmlExecutionProvider", "CPUExecutionProvider"]

    assert select_onnx_providers(
        "cpu",
        available_providers=["CUDAExecutionProvider", "CPUExecutionProvider"],
    ) == ["CPUExecutionProvider"]

    v_file = tmp_path / "audio_(Vocals)_UVR.wav"
    i_file = tmp_path / "audio_(Instrumental)_UVR.wav"
    v_file.write_bytes(b"RIFF")
    i_file.write_bytes(b"RIFF")
    vocals, bgm = identify_separated_stems([i_file, v_file])
    assert vocals == v_file and bgm == i_file

    bad_file = tmp_path / "mystery_output.wav"
    bad_file.write_bytes(b"RIFF")
    with pytest.raises(RuntimeError, match="mystery_output.wav"):
        identify_separated_stems([bad_file])

    input_audio = tmp_path / "input.wav"
    input_audio.write_bytes(b"RIFF")
    out_dir = tmp_path / "stems"

    class _FakeSeparator:
        def __init__(self, output_dir: Path) -> None:
            self._out = output_dir
            self.model_instance = object()

        def separate(self, _src: str) -> list[str]:
            voc = self._out / "clip_(Vocals).wav"
            ins = self._out / "clip_(Instrumental).wav"
            voc.write_bytes(b"RIFF" + b"\x00" * 64)
            ins.write_bytes(b"RIFF" + b"\x00" * 64)
            return [voc.name, ins.name]

    splitter = AudioSeparatorVocalSplitter()
    splitter.load("cpu")
    res_voc, res_bgm = splitter.separate(
        input_audio,
        out_dir,
        options={"separator_factory": lambda **kw: _FakeSeparator(kw["output_dir"])},
    )
    assert res_voc.is_file() and res_bgm.is_file()
    splitter.unload()
    assert splitter.is_loaded is False
    assert splitter.active_providers == []


def test_tts_supertonic_and_vieneu_compliance_and_language_check(tmp_path: Path) -> None:
    """Verify Supertonic/VieNeu language checks, offline WAV output, and 2-lock commercial gate."""
    registry = create_default_registry()

    # Commercial edition MUST block VieNeu-TTS 0.3B (commercial_ok=False) and unverified M4 plugins
    with pytest.raises(LicenseError, match="commercial_ok=False"):
        registry.get_plugin("tts.vieneu_03b", edition=Edition.COMMERCIAL)

    for unverified_id in ("ocr.paddle", "vocal.audio_separator", "tts.supertonic_onnx"):
        with pytest.raises(LicenseError, match="license_verified=False"):
            registry.get_plugin(unverified_id, edition=Edition.COMMERCIAL)

    # Personal edition permits instantiating and testing VieNeu metadata & CC-BY-NC warning
    assert VieNeu03bTTS.metadata.commercial_ok is False
    assert VieNeu03bTTS.metadata.license_verified is False
    assert VieNeu03bTTS.metadata.weights_license_spdx == "CC-BY-NC-4.0"
    assert "CC-BY-NC-4.0" in CC_BY_NC_WARNING

    supertonic = SupertonicOnnxTTS(model_dir=tmp_path / "supertonic_models")
    supertonic.load("cpu")
    with pytest.raises(ValueError, match="not supported"):
        supertonic.synthesize(
            "Hello",
            tmp_path / "bad_lang.wav",
            options={"language": "xx", "onnx_runner": lambda **_kw: [0.0] * 100},
        )

    def _offline_wave(**kw: Any) -> list[float]:
        sr = int(kw["sample_rate"])
        n = sr // 2
        return [0.3 * math.sin(2.0 * math.pi * 440.0 * i / sr) for i in range(n)]

    out_wav = supertonic.synthesize(
        "Xin chào từ Supertonic ONNX chạy ngoại tuyến.",
        tmp_path / "supertonic.wav",
        options={"language": "vi", "sample_rate": 24000, "onnx_runner": _offline_wave},
    )
    assert out_wav.is_file() and out_wav.stat().st_size > 1000
    with wave.open(str(out_wav), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getframerate() == 24000
    supertonic.unload()
    assert supertonic.is_loaded is False

    vieneu = VieNeu03bTTS(model_dir=tmp_path / "vieneu_models")
    vieneu.load("cpu")
    with pytest.raises(ValueError, match="not supported"):
        vieneu.synthesize(
            "Bonjour",
            tmp_path / "bad_vieneu.wav",
            options={"language": "fr", "vieneu_runner": _offline_wave},
        )
    v_wav = vieneu.synthesize(
        "Kiểm thử VieNeu bản cá nhân.",
        tmp_path / "vieneu.wav",
        options={"language": "vi", "sample_rate": 24000, "vieneu_runner": _offline_wave},
    )
    assert v_wav.is_file() and v_wav.stat().st_size > 1000
    vieneu.unload()
    assert vieneu.is_loaded is False


def test_recap_and_reaction_modes_in_translator_and_pipeline_runner(tmp_path: Path) -> None:
    """Verify Recap (15-30s scene blocks, POV, timeline_cuts) and Reaction (>2000ms reactor)."""
    # 1. Pure helper tests for Recap scene blocks (15-30s) and timeline_cuts
    long_segments = [
        Segment(id=1, start_ms=0, end_ms=9000, src="Opening scene in the city."),
        Segment(id=2, start_ms=9500, end_ms=19000, src="Hero finds a mysterious map."),
        Segment(id=3, start_ms=21500, end_ms=34000, src="Villain ambushes the train."),
        Segment(id=4, start_ms=34500, end_ms=44000, src="Hero escapes across the bridge."),
        Segment(id=5, start_ms=47000, end_ms=60000, src="Final showdown at midnight."),
    ]
    blocks = group_segments_into_scene_blocks(
        long_segments,
        min_block_ms=15000,
        max_block_ms=30000,
    )
    assert len(blocks) == 3
    assert blocks[0]["start_ms"] == 0 and blocks[0]["end_ms"] == 19000
    assert blocks[1]["start_ms"] == 21500 and blocks[1]["end_ms"] == 44000
    assert blocks[2]["start_ms"] == 47000 and blocks[2]["end_ms"] == 60000

    cuts = compute_timeline_cuts_from_keep_ranges(
        [(0, 19000), (47000, 60000)],
        total_duration_ms=65000,
    )
    assert [(c.start_ms, c.end_ms, c.action) for c in cuts] == [
        (19000, 47000, "cut"),
        (60000, 65000, "cut"),
    ]

    # 2. Pure helper test for Reaction gap detection (> 2000ms strictly)
    dialog_segs = [
        Segment(id=1, start_ms=500, end_ms=2500, src="Line one"),
        Segment(id=2, start_ms=3900, end_ms=5500, src="Line two"),  # gap 1400ms (<= 2000 -> skip)
        Segment(id=3, start_ms=8500, end_ms=10500, src="Line three"),  # gap 3000ms (> 2000 -> match)
    ]
    gaps = find_reaction_gaps(dialog_segs, total_duration_ms=14000, min_gap_ms=2000)
    assert len(gaps) == 2
    assert gaps[0]["gap_start_ms"] == 5500 and gaps[0]["gap_end_ms"] == 8500
    assert gaps[1]["gap_start_ms"] == 10500 and gaps[1]["gap_end_ms"] == 14000

    # 3. Direct LlmApiTranslator Recap (first_person) + Reaction test
    translator = LlmApiTranslator()
    translator.load("cpu")

    seen_prompts: list[tuple[str, str]] = []

    def _recap_llm(sys_p: str, usr_p: str) -> str:
        seen_prompts.append((sys_p, usr_p))
        req = json.loads(usr_p)
        assert req["narrator_pov"] == "first_person"
        b0 = req["scene_blocks"][0]
        b2 = req["scene_blocks"][-1]
        return json.dumps(
            {
                "items": [
                    {
                        "block_id": b0["block_id"],
                        "source_start_ms": b0["start_ms"],
                        "source_end_ms": b0["end_ms"],
                        "text": "Tôi tình cờ nhặt được tấm bản đồ bí ẩn giữa thành phố.",
                        "keep": True,
                    },
                    {
                        "block_id": req["scene_blocks"][1]["block_id"],
                        "source_start_ms": req["scene_blocks"][1]["start_ms"],
                        "source_end_ms": req["scene_blocks"][1]["end_ms"],
                        "text": "",
                        "keep": False,
                    },
                    {
                        "block_id": b2["block_id"],
                        "source_start_ms": b2["start_ms"],
                        "source_end_ms": b2["end_ms"],
                        "text": "Cuối cùng tôi đối mặt kẻ thù lúc nửa đêm.",
                        "keep": True,
                    },
                ]
            },
            ensure_ascii=False,
        )

    recap_artifacts: dict[str, Any] = {}
    recap_segs, recap_cuts = translator.generate_recap(
        long_segments,
        source_lang="en",
        target_lang="vi",
        options={
            "call_llm": _recap_llm,
            "narrator_pov": "first_person",
            "target_duration_ratio": 0.45,
            "duration_ms": 65000,
            "mode_artifacts": recap_artifacts,
        },
    )
    assert len(recap_segs) == 2
    assert all(seg.speaker == "narrator" for seg in recap_segs)
    assert "FIRST-PERSON" in seen_prompts[0][0]
    assert [(c.start_ms, c.end_ms) for c in recap_cuts] == [(19000, 47000), (60000, 65000)]

    def _reaction_llm(_sys_p: str, usr_p: str) -> str:
        req = json.loads(usr_p)
        if req.get("mode") == "reaction":
            return json.dumps(
                {
                    "items": [
                        {
                            "gap_id": req["candidate_gaps"][0]["gap_id"],
                            "text": "Pha này căng thẳng thật sự luôn anh em ạ!",
                            "insert": True,
                        }
                    ]
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "items": [
                    {"id": it["id"], "text": f"[VI] {it['text']}", "keep": True}
                    for it in req["translate_items"]
                ]
            },
            ensure_ascii=False,
        )

    react_segs = translator.translate(
        dialog_segs,
        source_lang="en",
        target_lang="vi",
        options={
            "mode": "reaction",
            "call_llm": _reaction_llm,
            "duration_ms": 14000,
            "reaction_min_gap_ms": 2000,
            "reactor_voice_id": "vi-reactor-voice",
        },
    )
    reactors = [seg for seg in react_segs if seg.speaker_id == "reactor"]
    assert len(reactors) == 1
    assert reactors[0].speaker == "reactor"
    assert reactors[0].voice_id == "vi-reactor-voice"
    assert 5500 < reactors[0].start_ms < reactors[0].end_ms < 8500
    translator.unload()


def test_pipeline_runner_recap_persists_timeline_cuts_and_skips_after_review(
    tmp_path: Path,
) -> None:
    """PipelineRunner in Recap mode writes timeline_cuts to project.json and pauses cleanly at review."""
    fake_video = tmp_path / "movie.mp4"
    fake_video.write_bytes(b"\x00" * 128)
    sidecar_srt = fake_video.with_suffix(".srt")
    sidecar_srt.write_text(
        (
            "1\n00:00:00,000 --> 00:00:09,000\nHero wakes up in the lab.\n\n"
            "2\n00:00:09,500 --> 00:00:18,000\nHe discovers the secret vault.\n\n"
            "3\n00:00:20,000 --> 00:00:35,000\nFiller hallway walking sequence.\n\n"
            "4\n00:00:38,000 --> 00:00:54,000\nFinal escape from the tower.\n"
        ),
        encoding="utf-8",
    )

    def _recap_llm(_sys_p: str, usr_p: str) -> str:
        req = json.loads(usr_p)
        blocks = req["scene_blocks"]
        assert req["narrator_pov"] == "third_person"
        return json.dumps(
            {
                "items": [
                    {
                        "block_id": blocks[0]["block_id"],
                        "source_start_ms": blocks[0]["start_ms"],
                        "source_end_ms": blocks[0]["end_ms"],
                        "text": "Anh ta tỉnh dậy trong phòng thí nghiệm và phát hiện căn hầm bí mật.",
                        "keep": True,
                    },
                    {
                        "block_id": blocks[1]["block_id"],
                        "source_start_ms": blocks[1]["start_ms"],
                        "source_end_ms": blocks[1]["end_ms"],
                        "text": "",
                        "keep": False,
                    },
                    {
                        "block_id": blocks[2]["block_id"],
                        "source_start_ms": blocks[2]["start_ms"],
                        "source_end_ms": blocks[2]["end_ms"],
                        "text": "Cuối cùng anh ta thoát khỏi tòa tháp ngay trước giờ nổ.",
                        "keep": True,
                    },
                ]
            },
            ensure_ascii=False,
        )

    store = ProjectStore(tmp_path / "workspaces")
    project_id = "recap_runner_check"
    store.init_workspace(
        ProjectConfig(
            project_id=project_id,
            name="Recap Runner Test",
            source_video=str(fake_video),
            profile=ProfileName.LIGHT,
            source_lang="en",
            target_lang="vi",
            overrides={
                "asr": {"engine": "transcribe.srt", "srt_path": str(sidecar_srt)},
                "translate": {
                    "engine": "translate.llm_api",
                    "two_pass": False,
                    "call_llm": _recap_llm,
                },
                "review": {"enabled": True},
            },
        )
    )
    # Seed ingest state so this pure-logic test runs even without FFmpeg
    state = store.load_state(project_id)
    state.media_info = {"duration_ms": 60000, "width": 1280, "height": 720, "fps": 30.0}
    state.artifacts["video_path"] = str(fake_video)
    state.artifacts["source_sha256"] = "recap_test_sha256"
    store.save_state(state)

    from engine.stages import ReviewStage, TranscribeStage, TranslateStage

    runner = PipelineRunner(
        store,
        stages=[TranscribeStage(), TranslateStage(), ReviewStage()],
    )
    res_paused = runner.run(
        project_id,
        edition=Edition.PERSONAL,
        content_mode="recap",
        narrator_pov="third_person",
        target_duration_ratio=0.5,
    )
    assert res_paused.status == "paused"
    assert res_paused.paused_at == "review"
    assert res_paused.content_mode == "recap"
    assert res_paused.timeline_cuts_count == 2

    saved_project = store.load_project(project_id)
    assert [(c.start_ms, c.end_ms, c.action) for c in saved_project.timeline_cuts] == [
        (18000, 38000, "cut"),
        (54000, 60000, "cut"),
    ]
    saved_segs = store.load_segments(project_id).segments
    assert len(saved_segs) == 2
    assert all(seg.speaker == "narrator" for seg in saved_segs)

    # Human edits 1 recap line during review & approves -> translate MUST be skipped
    saved_segs[0].tgt = "Anh ta bất ngờ tỉnh dậy và tìm ra căn hầm ẩn."
    seg_doc = store.load_segments(project_id)
    seg_doc.segments = saved_segs
    store.save_segments(seg_doc)
    runner.approve_review(project_id)

    res_done = runner.run(
        project_id,
        edition=Edition.PERSONAL,
        content_mode="recap",
        narrator_pov="third_person",
        target_duration_ratio=0.5,
    )
    assert res_done.status == "completed"
    assert "translate" in res_done.skipped
    assert "review" in res_done.ran


@pytest.mark.skipif(not _FFMPEG_AVAILABLE, reason="FFmpeg binary not available on PATH.")
def test_gate_m4_offline_pipeline_recap_reaction_and_vram_reclamation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Gate M4 E2E: run 100% offline (network blocked) with OCR + Vocal Split + Supertonic + VRAM check."""
    # Block all outbound network sockets to prove true offline execution
    def _blocked_network(*_args: Any, **_kwargs: Any) -> Any:
        raise OSError("Network access is disabled in Gate M4 offline verification.")

    monkeypatch.setattr(socket, "create_connection", _blocked_network)

    fixture_video = tmp_path / "offline_15s.mp4"
    generate_fixture_video(fixture_video, duration_seconds=15, edition=Edition.PERSONAL)

    # Create isolated test OCR worker script (emulates extensions/ocr_paddle/.venv)
    ocr_worker_code = """
    import json
    import sys

    for line in sys.stdin:
        req = json.loads(line)
        if req.get("cmd") == "shutdown":
            break
        if req.get("cmd") == "run":
            sys.stdout.write(json.dumps({
                "type": "result",
                "ok": True,
                "data": {
                    "utterances": [
                        {"id": 1, "start_ms": 500, "end_ms": 2500, "text": "Scene one opening line.", "confidence": 0.95},
                        {"id": 2, "start_ms": 5500, "end_ms": 7500, "text": "Scene two action beat.", "confidence": 0.94},
                        {"id": 3, "start_ms": 11000, "end_ms": 13500, "text": "Scene three ending.", "confidence": 0.96},
                    ],
                    "stats": {"sampled_frames": 45, "skipped_by_mad": 30},
                },
            }) + "\\n")
            sys.stdout.flush()
    """
    fake_ocr_dir = _write_fake_extension(tmp_path / "ext_ocr_paddle", worker_code=ocr_worker_code)

    # Track simulated VRAM allocation/deallocation alongside optional real nvidia-smi sampling
    baseline_vram = query_nvidia_vram_used_mb()
    simulated_vram = {"used_mb": 0}

    def _fake_separator_factory(**kw: Any) -> Any:
        simulated_vram["used_mb"] += 1200

        class _OfflineSep:
            def __init__(self, out_dir: Path) -> None:
                self._out = out_dir

            def separate(self, src: str) -> list[str]:
                voc = self._out / "track_(Vocals).wav"
                bgm = self._out / "track_(Instrumental).wav"
                shutil.copyfile(src, voc)
                shutil.copyfile(src, bgm)
                return [voc.name, bgm.name]

        return _OfflineSep(kw["output_dir"])

    def _offline_supertonic_runner(**kw: Any) -> list[float]:
        sr = int(kw["sample_rate"])
        n = int(sr * 0.8)
        return [0.25 * math.sin(2.0 * math.pi * 380.0 * i / sr) for i in range(n)]

    def _offline_reaction_llm(_sys_p: str, usr_p: str) -> str:
        req = json.loads(usr_p)
        if req.get("mode") == "reaction":
            return json.dumps(
                {
                    "items": [
                        {
                            "gap_id": req["candidate_gaps"][0]["gap_id"],
                            "text": "Đoạn này hay quá luôn!",
                            "insert": True,
                        }
                    ]
                },
                ensure_ascii=False,
            )
        return json.dumps(
            {
                "items": [
                    {"id": it["id"], "text": f"Bản dịch: {it['text']}", "keep": True}
                    for it in req["translate_items"]
                ]
            },
            ensure_ascii=False,
        )

    # Register custom offline-ready instances of M4 plugins without requiring external wheels
    registry = create_default_registry()
    ocr_plugin = PaddleOcrExtractor(
        extension_dir=fake_ocr_dir,
        allow_core_python_for_test=True,
    )
    vocal_plugin = AudioSeparatorVocalSplitter()
    orig_vocal_unload = vocal_plugin.unload

    def _tracked_vocal_unload() -> None:
        orig_vocal_unload()
        simulated_vram["used_mb"] = 0

    vocal_plugin.unload = _tracked_vocal_unload  # type: ignore[method-assign]
    supertonic_plugin = SupertonicOnnxTTS(model_dir=tmp_path / "models_supertonic")

    registry.register_lazy(ocr_plugin.metadata, factory=lambda: ocr_plugin)
    registry.register_lazy(vocal_plugin.metadata, factory=lambda: vocal_plugin)
    registry.register_lazy(supertonic_plugin.metadata, factory=lambda: supertonic_plugin)

    store = ProjectStore(tmp_path / "workspaces")
    project_id = "gate_m4_offline"
    store.init_workspace(
        ProjectConfig(
            project_id=project_id,
            name="Gate M4 Offline Reaction & VRAM",
            source_video=str(fixture_video),
            profile=ProfileName.LIGHT,
            source_lang="en",
            target_lang="vi",
            roi_boxes=[RoiBox(x=40, y=1000, w=640, h=140, label="ocr_box", mode="ocr")],
            overrides={
                "asr": {"engine": "ocr.paddle", "fps_sample": 3.0},
                "translate": {
                    "engine": "translate.llm_api",
                    "mode": "reaction",
                    "two_pass": False,
                    "reaction_min_gap_ms": 2000,
                    "call_llm": _offline_reaction_llm,
                },
                "review": {"enabled": False},
                "separate": {
                    "enabled": True,
                    "engine": "vocal.audio_separator",
                    "device": "cpu",
                    "separator_factory": _fake_separator_factory,
                },
                "tts": {
                    "engine": "tts.supertonic_onnx",
                    "device": "cpu",
                    "speaker_voices": {"reactor": "reactor_vn_01"},
                    "onnx_runner": _offline_supertonic_runner,
                },
                "compose": {
                    "engine": "renderer.ffmpeg",
                    "burn_subtitles": True,
                    "quality_preset": "fast",
                },
            },
        )
    )

    runner = PipelineRunner(store, registry=registry)
    res = runner.run(project_id, edition=Edition.PERSONAL, sample_vram=True)

    assert res.status == "completed"
    assert res.content_mode == "reaction"
    assert res.reactor_segment_count == 1
    assert "ocr.paddle" in res.unloaded_plugins
    assert "vocal.audio_separator" in res.unloaded_plugins
    assert "tts.supertonic_onnx" in res.unloaded_plugins
    assert simulated_vram["used_mb"] == 0
    assert ocr_plugin.last_worker_pid is not None
    time.sleep(0.05)
    assert _is_pid_alive(ocr_plugin.last_worker_pid) is False
    assert vocal_plugin.is_loaded is False
    assert supertonic_plugin.is_loaded is False

    # Verify Reactor segment persisted with dedicated voice_id and output MP4 exists
    segs = store.load_segments(project_id).segments
    reactor_segs = [s for s in segs if s.speaker_id == "reactor"]
    assert len(reactor_segs) == 1
    assert reactor_segs[0].voice_id == "reactor_vn_01"
    assert res.output_mp4 is not None and Path(res.output_mp4).is_file()

    # If running on an NVIDIA GPU machine, verify VRAM returned within 150 MiB of baseline
    if baseline_vram is not None and res.vram_after_stage_mb.get("compose") is not None:
        final_vram = res.vram_after_stage_mb["compose"]
        assert final_vram is not None
        assert abs(final_vram - baseline_vram) <= 150
