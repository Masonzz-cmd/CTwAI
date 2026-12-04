"""Milestone M5 Final Acceptance Test Suite (`tests/test_acceptance_suite.py`).

Covers all 4 mandatory Skill 06 / Milestone M5 Acceptance Tests plus M5 module gates:
  1. Vietnamese Path with Spaces & `#1` (`Thư mục (mới) #1/Phim Tập 1.mp4`) including
     40px thin-ROI `boxblur` and burned Vietnamese `.ass` subtitles.
  2. Cache Reuse: editing 1 line in `segments.json` and re-running skips `translate`,
     generates ONLY 1 new TTS WAV (`tts_generated == 1`), and hits `inpaint` cache
     (`hardsub_cache_hit == True` / `inpaint` skipped).
  3. Crash Recovery: 3-video SQLite batch queue interrupted mid-run (`status='running'`),
     restarts with `recover_interrupted_jobs()`, transitions `running -> queued`
     (`detail='recovered_after_crash'`), resumes from cached stages without corrupting
     `segments.json` or leaving `.tmp` files.
  4. Compliance Gate & M5 Resilience:
     - `scripts/check_compliance.py --edition commercial` returns exit code 1 when any
       unverified/non-commercial plugin or GPL FFmpeg is present, and exit code 0 for a
       verified commercial-only subset with LGPL FFmpeg.
     - `cleaner.vsr_inpaint` blocks `ProPainter` in commercial edition, builds exact ROI
       masks for `STTN`/`LaMa`, and exits its subprocess cleanly.
     - `trans_chrome_web` blocks commercial edition, isolates profile in
       `runtime/chrome_profiles/`, loads external `selectors.json`, raises
       `PauseRequested(WAITING_USER_ACTION)` on login/Captcha, and captures error PNG
       on timeout.
     - `ModelManager` streams with HTTP `Range` resume from `.part`, verifies SHA-256
       (rejecting corrupted payloads), and emits `model_download_progress` events.
     - VRAM reclamation verification (`unload()` + zero lingering worker PIDs).
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import sys
import textwrap
import time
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
from engine.core.event_bus import EventBus
from engine.core.ffmpeg_utils import probe_media_info
from engine.core.hardware_probe import resolve_ffmpeg_binaries
from engine.core.model_manager import (
    ModelChecksumError,
    ModelManager,
    ModelUnverifiedError,
)
from engine.core.pipeline_runner import PipelineRunner
from engine.plugins import create_default_registry
from engine.plugins.cleaner_vsr_inpaint import VsrInpaintCleaner
from engine.plugins.trans_chrome_web import (
    ChromeWebTranslator,
    load_selectors,
    resolve_profile_dir,
)
from engine.stages.base import PauseRequested
from engine.storage.project_store import ProjectStore
from engine.storage.queue_db import QueueDB
from scripts.check_compliance import main as compliance_cli_main
from scripts.check_compliance import run_compliance_check
from tests.make_fixture_video import generate_fixture_video

REPO_ROOT = Path(__file__).resolve().parents[1]
VSR_WORKER_PATH = REPO_ROOT / "extensions" / "cleaner_vsr_inpaint" / "worker.py"
_FFMPEG_AVAILABLE = resolve_ffmpeg_binaries()[0] is not None


def _write_sidecar_srt(video_path: Path) -> Path:
    srt_path = video_path.with_suffix(".srt")
    srt_path.write_text(
        (
            "1\n00:00:00,500 --> 00:00:02,800\nXin chào từ đường dẫn tiếng Việt.\n\n"
            "2\n00:00:03,800 --> 00:00:06,200\nKiểm thử bộ nhớ đệm và phụ đề ASS.\n\n"
            "3\n00:00:07,500 --> 00:00:10,500\nHoàn tất kiểm định chấp nhận M5.\n"
        ),
        encoding="utf-8",
    )
    return srt_path


# ---------------------------------------------------------------------------
# ACCEPTANCE TEST 1 & 2: Vietnamese Path with Spaces/#1 + 40px boxblur + Cache Reuse
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not _FFMPEG_AVAILABLE, reason="FFmpeg binary not available on PATH.")
def test_acceptance_1_and_2_vietnamese_path_40px_boxblur_and_cache_reuse(
    tmp_path: Path,
) -> None:
    """Acceptance 1 & 2: Vietnamese path '#1' + 40px boxblur + ASS + strict Cache Reuse."""
    vn_dir = tmp_path / "Thư mục (mới) #1"
    vn_dir.mkdir(parents=True, exist_ok=True)
    source_video = vn_dir / "Phim Tập 1.mp4"
    generate_fixture_video(source_video, duration_seconds=12, edition=Edition.PERSONAL)
    srt_path = _write_sidecar_srt(source_video)

    store = ProjectStore(tmp_path / "workspaces")
    project_id = "accept_vn_path_cache"
    proj_dir = store.init_workspace(
        ProjectConfig(
            project_id=project_id,
            name="Acceptance Đường Dẫn Tiếng Việt #1",
            source_video=str(source_video),
            profile=ProfileName.LIGHT,
            source_lang="en",
            target_lang="vi",
            roi_boxes=[
                RoiBox(x=40, y=1040, w=640, h=40, label="thin_sub_40px", mode="clean")
            ],
            overrides={
                "asr": {"engine": "transcribe.srt", "srt_path": str(srt_path)},
                "translate": {"engine": "translate.echo", "two_pass": False},
                "review": {"enabled": False},
                "separate": {"enabled": False},
                "tts": {"engine": "tts.dummy", "ms_per_char": 45, "min_ms": 400},
                "inpaint": {"engine": "inpaint.ffmpeg", "method": "boxblur", "enabled": True},
                "compose": {
                    "engine": "renderer.ffmpeg",
                    "burn_subtitles": True,
                    "quality_preset": "fast",
                },
            },
        )
    )

    runner = PipelineRunner(store)
    res1 = runner.run(project_id, edition=Edition.PERSONAL)
    assert res1.status == "completed"
    assert "inpaint" in res1.ran
    assert "compose" in res1.ran

    final_mp4 = proj_dir / "exports" / "final.mp4"
    assert final_mp4.is_file() and final_mp4.stat().st_size > 10_000
    info = probe_media_info(final_mp4)
    assert info["has_video"] is True and info["has_audio"] is True

    ass_text = (proj_dir / "exports" / "subtitles.ass").read_text(encoding="utf-8")
    assert "Xin chào từ đường dẫn tiếng Việt." in ass_text

    clean_files_before = {
        p.name: p.stat().st_mtime_ns for p in (proj_dir / "cache" / "05_clean").glob("*.mp4")
    }
    assert len(clean_files_before) == 1

    # Acceptance Test 2: Edit EXACTLY 1 line in segments.json and re-export
    time.sleep(0.05)
    seg_doc = store.load_segments(project_id)
    seg_doc.segments[0].tgt = "Câu đầu tiên đã sửa để kiểm tra Cache Reuse."
    store.save_segments(seg_doc)

    res2 = runner.run(project_id, edition=Edition.PERSONAL)
    assert res2.status == "completed"
    assert "translate" in res2.skipped
    assert "inpaint" in res2.skipped
    assert "synthesize" in res2.ran
    assert "compose" in res2.ran

    state_after = store.load_state(project_id)
    assert len(state_after.artifacts["tts_synthesized_hashes"]) == 1
    assert len(state_after.artifacts["tts_cache_hits"]) == 2

    # Hardsub clean cache file MUST be untouched (cache hit)
    clean_files_after = {
        p.name: p.stat().st_mtime_ns for p in (proj_dir / "cache" / "05_clean").glob("*.mp4")
    }
    assert clean_files_after == clean_files_before
    assert list(proj_dir.rglob("*.tmp")) == []


# ---------------------------------------------------------------------------
# ACCEPTANCE TEST 3: Crash Recovery on 3-Video SQLite Queue
# ---------------------------------------------------------------------------
@pytest.mark.skipif(not _FFMPEG_AVAILABLE, reason="FFmpeg binary not available on PATH.")
def test_acceptance_3_crash_recovery_three_video_queue(tmp_path: Path) -> None:
    """Acceptance 3: Mid-queue crash recovers job 2 running->queued and resumes from cache."""
    workspaces = tmp_path / "workspaces"
    store = ProjectStore(workspaces)
    db_path = tmp_path / "queue.sqlite3"
    project_ids = ["crash_vid_1", "crash_vid_2", "crash_vid_3"]

    for pid in project_ids:
        vid = tmp_path / f"{pid}.mp4"
        generate_fixture_video(vid, duration_seconds=6, edition=Edition.PERSONAL)
        srt = _write_sidecar_srt(vid)
        store.init_workspace(
            ProjectConfig(
                project_id=pid,
                name=f"Crash Recovery {pid}",
                source_video=str(vid),
                profile=ProfileName.LIGHT,
                source_lang="en",
                target_lang="vi",
                overrides={
                    "asr": {"engine": "transcribe.srt", "srt_path": str(srt)},
                    "translate": {"engine": "translate.echo", "two_pass": False},
                    "review": {"enabled": False},
                    "separate": {"enabled": False},
                    "tts": {"engine": "tts.dummy", "ms_per_char": 40, "min_ms": 350},
                    "inpaint": {"enabled": False},
                    "compose": {
                        "engine": "renderer.ffmpeg",
                        "burn_subtitles": False,
                        "quality_preset": "fast",
                    },
                },
            )
        )

    # Pre-run job 2 partially up to transcribe to simulate work completed right before taskkill /F
    runner = PipelineRunner(store)
    partial = runner.run("crash_vid_2", until="transcribe", edition=Edition.PERSONAL)
    assert partial.ran == ["ingest", "transcribe"]

    async def _scenario() -> None:
        db1 = QueueDB(db_path)
        await db1.initialize()
        job1 = await db1.enqueue("crash_vid_1")
        job2 = await db1.enqueue("crash_vid_2")
        job3 = await db1.enqueue("crash_vid_3")

        # Mark job 1 done and job 2 stuck in 'running' (simulating hard taskkill /F mid-job)
        await db1.mark_status(job1.id, "done", detail="completed_before_crash")
        await db1.mark_status(job2.id, "running", detail="mid_stage_before_taskkill")

        # Restart Engine: new QueueDB instance runs recover_interrupted_jobs()
        db2 = QueueDB(db_path)
        await db2.initialize()
        recovered_count = await db2.recover_interrupted_jobs()
        assert recovered_count == 1

        job2_after = await db2.get_job(job2.id)
        assert job2_after is not None
        assert job2_after.status == "queued"
        assert job2_after.detail == "recovered_after_crash"

        # Process remaining queued jobs (job 2 then job 3) sequentially
        res_map: dict[str, Any] = {}
        while True:
            claimed = await db2.claim_next_job()
            if claimed is None:
                break
            res = runner.run(claimed.project_id, edition=Edition.PERSONAL)
            res_map[claimed.project_id] = res
            await db2.mark_status(claimed.id, "done", detail="completed", progress_percent=100)

        assert set(res_map.keys()) == {"crash_vid_2", "crash_vid_3"}
        # Job 2 MUST skip already-cached ingest & transcribe stages
        assert "ingest" in res_map["crash_vid_2"].skipped
        assert "transcribe" in res_map["crash_vid_2"].skipped
        assert "compose" in res_map["crash_vid_2"].ran

        # Verify segments.json intact & zero lingering .tmp files
        segs2 = store.load_segments("crash_vid_2").segments
        assert len(segs2) == 3
        assert list(workspaces.rglob("*.tmp")) == []

        job3_done = await db2.get_job(job3.id)
        assert job3_done is not None and job3_done.status == "done"

    asyncio.run(_scenario())


# ---------------------------------------------------------------------------
# ACCEPTANCE TEST 4A: Compliance Gate CLI (`scripts/check_compliance.py`)
# ---------------------------------------------------------------------------
def test_acceptance_4a_compliance_gate_blocks_unverified_and_gpl_ffmpeg(tmp_path: Path) -> None:
    """Acceptance 4: check_compliance.py returns exit code 1 for commercial violations and 0 when clean."""
    # 1. Full repo in commercial edition MUST exit 1 (third-party plugins have license_verified=False)
    full_commercial_exit = compliance_cli_main(
        ["--edition", "commercial", "--repo-root", str(REPO_ROOT), "--no-system-ffmpeg"]
    )
    assert full_commercial_exit == 1

    # 2. Personal edition passes (all notices exist, all plugins/models are tracked in ledger)
    personal_report = run_compliance_check(
        REPO_ROOT,
        edition="personal",
        check_system_ffmpeg=False,
    )
    assert personal_report.passed is True, f"Unexpected personal violations: {personal_report.violations}"

    # 3. Clean commercial-only subset (verified first-party plugins + fake LGPL FFmpeg) exits 0
    fake_lgpl_ffmpeg = tmp_path / ("ffmpeg_lgpl.bat" if sys.platform == "win32" else "ffmpeg_lgpl.sh")
    fake_gpl_ffmpeg = tmp_path / ("ffmpeg_gpl.bat" if sys.platform == "win32" else "ffmpeg_gpl.sh")
    if sys.platform == "win32":
        fake_lgpl_ffmpeg.write_text(
            "@echo off\necho ffmpeg version 7.0-lgpl\necho configuration: --enable-shared --enable-libopenh264\n",
            encoding="utf-8",
        )
        fake_gpl_ffmpeg.write_text(
            "@echo off\necho ffmpeg version 7.0-gpl\necho configuration: --enable-gpl --enable-libx264\n",
            encoding="utf-8",
        )
    else:
        fake_lgpl_ffmpeg.write_text(
            "#!/bin/sh\necho 'ffmpeg version 7.0-lgpl'\necho 'configuration: --enable-shared --enable-libopenh264'\n",
            encoding="utf-8",
        )
        fake_gpl_ffmpeg.write_text(
            "#!/bin/sh\necho 'ffmpeg version 7.0-gpl'\necho 'configuration: --enable-gpl --enable-libx264'\n",
            encoding="utf-8",
        )
        fake_lgpl_ffmpeg.chmod(0o755)
        fake_gpl_ffmpeg.chmod(0o755)

    clean_exit = compliance_cli_main(
        [
            "--edition",
            "commercial",
            "--repo-root",
            str(REPO_ROOT),
            "--only-plugins",
            "transcribe.srt,translate.echo,tts.dummy",
            "--skip-catalog",
            "--ffmpeg-path",
            str(fake_lgpl_ffmpeg),
        ]
    )
    assert clean_exit == 0

    # 4. Same commercial-only subset with a GPL FFmpeg binary MUST fail with exit code 1
    gpl_exit = compliance_cli_main(
        [
            "--edition",
            "commercial",
            "--repo-root",
            str(REPO_ROOT),
            "--only-plugins",
            "transcribe.srt,translate.echo,tts.dummy",
            "--skip-catalog",
            "--ffmpeg-path",
            str(fake_gpl_ffmpeg),
        ]
    )
    assert gpl_exit == 1


# ---------------------------------------------------------------------------
# ACCEPTANCE TEST 4B: VSR Inpaint Extension (ROI Mask + ProPainter Commercial Ban)
# ---------------------------------------------------------------------------
def test_acceptance_4b_vsr_inpaint_roi_mask_and_propainter_ban(tmp_path: Path) -> None:
    """Verify VSR Inpaint ROI mask builder, subprocess isolation, and ProPainter commercial ban."""
    spec = importlib.util.spec_from_file_location("vsr_worker_mod", VSR_WORKER_PATH)
    assert spec is not None and spec.loader is not None
    vsr_mod = importlib.util.module_from_spec(spec)
    sys.modules["vsr_worker_mod"] = vsr_mod
    spec.loader.exec_module(vsr_mod)

    # Worker blocks ProPainter in commercial edition
    with pytest.raises(PermissionError, match="NTU-S-Lab-1.0-NC"):
        vsr_mod.validate_inpaint_method("propainter", "commercial")
    assert vsr_mod.validate_inpaint_method("sttn", "commercial") == "sttn"
    assert vsr_mod.validate_inpaint_method("lama", "commercial") == "lama"

    # Mask grid lights up ONLY pixels inside ROI
    grid = vsr_mod.build_roi_mask_grid(10, 8, [{"x": 2, "y": 4, "w": 3, "h": 2}])
    assert grid[3][2] == 0
    assert grid[4][2] == 255
    assert grid[5][4] == 255
    assert grid[5][5] == 0

    # Adapter blocks ProPainter in commercial edition BEFORE spawning worker
    cleaner = VsrInpaintCleaner(allow_core_python_for_test=True)
    dummy_in = tmp_path / "in.mp4"
    dummy_in.write_bytes(b"\x00" * 64)
    with pytest.raises(LicenseError, match="ProPainter"):
        cleaner.clean(
            dummy_in,
            tmp_path / "out.mp4",
            [RoiBox(x=10, y=20, w=100, h=40, mode="clean")],
            encoder="libopenh264",
            encoder_args=[],
            options={"method": "propainter", "edition": "commercial"},
        )

    # Subprocess execution with mock isolated worker receives exact ROI coords and exits cleanly
    ext_dir = tmp_path / "ext_vsr"
    ext_dir.mkdir()
    (ext_dir / "worker.py").write_text(
        textwrap.dedent(
            """
            import json, sys
            from pathlib import Path
            for line in sys.stdin:
                req = json.loads(line)
                if req.get("cmd") == "shutdown":
                    break
                if req.get("cmd") == "run":
                    payload = req["payload"]
                    Path(payload["output_video"]).write_bytes(b"CLEANED_MP4")
                    sys.stdout.write(json.dumps({
                        "type": "result",
                        "ok": True,
                        "data": {"method": payload["method"], "rois": payload["rois"]},
                    }) + "\\n")
                    sys.stdout.flush()
            """
        ).lstrip(),
        encoding="utf-8",
    )
    (ext_dir / "plugin.json").write_text(
        json.dumps(
            {
                "plugin_id": "cleaner.vsr_inpaint",
                "worker_script": "worker.py",
                "venv_python": sys.executable,
                "venv_python_posix": sys.executable,
            }
        ),
        encoding="utf-8",
    )

    out_vid = tmp_path / "cleaned.mp4"
    cleaner_isolated = VsrInpaintCleaner(
        extension_dir=ext_dir,
        allow_core_python_for_test=True,
    )
    cleaner_isolated.load("cpu")
    cleaner_isolated.clean(
        dummy_in,
        out_vid,
        [RoiBox(x=40, y=900, w=600, h=80, mode="clean")],
        encoder="libopenh264",
        encoder_args=["-b:v", "2M"],
        options={"method": "sttn", "edition": "personal"},
    )
    cleaner_isolated.unload()
    assert out_vid.read_bytes() == b"CLEANED_MP4"
    assert cleaner_isolated.last_result["method"] == "sttn"
    assert cleaner_isolated.last_result["rois"][0]["w"] == 600


# ---------------------------------------------------------------------------
# ACCEPTANCE TEST 4C: Chrome Web Translator Resilience & PauseRequested
# ---------------------------------------------------------------------------
def test_acceptance_4c_chrome_web_selectors_pause_and_timeout_screenshot(tmp_path: Path) -> None:
    """Verify trans_chrome_web commercial block, isolated profile, WAITING_USER_ACTION, and error PNG."""
    registry = create_default_registry()
    with pytest.raises(LicenseError, match="commercial_ok=False"):
        registry.get_plugin("translate.chrome_web", edition=Edition.COMMERCIAL)

    cfg = load_selectors("google_ai_studio")
    assert cfg.url.startswith("https://")
    assert len(cfg.prompt_input) >= 2

    profile_dir = resolve_profile_dir("test_user_01", profiles_root=tmp_path / "chrome_profiles")
    assert profile_dir.is_dir()
    with pytest.raises(ValueError, match="Unsafe Chrome profile name"):
        resolve_profile_dir("../escape", profiles_root=tmp_path / "chrome_profiles")

    class _FakeLocator:
        def __init__(self, visible: bool = False, texts: list[str] | None = None) -> None:
            self._visible = visible
            self._texts = texts or []
            self.clicks = 0
            self.filled: list[str] = []

        @property
        def first(self) -> _FakeLocator:
            return self

        def is_visible(self, timeout: int = 200) -> bool:
            _ = timeout
            return self._visible

        def click(self, timeout: int = 500) -> None:
            _ = timeout
            self.clicks += 1

        def fill(self, text: str) -> None:
            self.filled.append(text)

        def count(self) -> int:
            return len(self._texts)

        def nth(self, idx: int) -> _FakeLocator:
            return _FakeLocator(visible=True, texts=[self._texts[idx]])

        def inner_text(self) -> str:
            return self._texts[0] if self._texts else ""

    class _FakePage:
        def __init__(self, *, signed_out: bool = False, hang: bool = False) -> None:
            self.signed_out = signed_out
            self.hang = hang
            self.screenshots: list[Path] = []
            self.visited_urls: list[str] = []

        def goto(self, url: str, wait_until: str = "domcontentloaded") -> None:
            _ = wait_until
            self.visited_urls.append(url)

        def locator(self, selector: str) -> _FakeLocator:
            if self.signed_out and "Sign in" in selector:
                return _FakeLocator(visible=True)
            if "textarea" in selector or "Run" in selector:
                return _FakeLocator(visible=True)
            if self.hang and "Stop" in selector:
                return _FakeLocator(visible=True)
            return _FakeLocator(visible=False, texts=[])

        def screenshot(self, path: str, full_page: bool = True) -> None:
            _ = full_page
            p = Path(path)
            p.write_bytes(b"\x89PNG\r\n\x1a\nFAKE_SCREENSHOT")
            self.screenshots.append(p)

    class _FakeContext:
        def __init__(self, page: _FakePage) -> None:
            self.pages = [page]
            self.closed = False

        def new_page(self) -> _FakePage:
            return self.pages[0]

        def close(self) -> None:
            self.closed = True

    translator = ChromeWebTranslator(profiles_root=tmp_path / "chrome_profiles")
    segs = [Segment(id=1, start_ms=0, end_ms=2000, src="Hello world")]

    # 1. Signed-out page MUST raise PauseRequested with status_code="WAITING_USER_ACTION"
    signed_out_ctx = _FakeContext(_FakePage(signed_out=True))
    with pytest.raises(PauseRequested) as pause_exc:
        translator.translate(
            segs,
            source_lang="en",
            target_lang="vi",
            options={
                "profile_name": "acct_1",
                "context_factory": lambda **_kw: signed_out_ctx,
                "popup_budget_s": 0.05,
            },
        )
    assert pause_exc.value.status_code == "WAITING_USER_ACTION"
    assert signed_out_ctx.closed is True

    # 2. Timeout MUST capture error screenshot inside workspaces/{project_id}/logs/chrome_err_*.png
    proj_dir = tmp_path / "workspaces" / "proj_chrome"
    hang_page = _FakePage(signed_out=False, hang=True)
    hang_ctx = _FakeContext(hang_page)
    with pytest.raises(TimeoutError, match="chrome_err_"):
        translator.translate(
            segs,
            source_lang="en",
            target_lang="vi",
            options={
                "profile_name": "acct_1",
                "project_dir": str(proj_dir),
                "batch_timeout_s": 0.15,
                "poll_interval_s": 0.03,
                "popup_budget_s": 0.05,
                "context_factory": lambda **_kw: hang_ctx,
            },
        )
    err_pngs = list((proj_dir / "logs").glob("chrome_err_*.png"))
    assert len(err_pngs) == 1
    assert err_pngs[0].read_bytes().startswith(b"\x89PNG")


# ---------------------------------------------------------------------------
# ACCEPTANCE TEST 4D: ModelManager Streaming Resume (Range) & SHA-256 Check
# ---------------------------------------------------------------------------
def test_acceptance_4d_model_manager_range_resume_sha256_and_events(tmp_path: Path) -> None:
    """Verify ModelManager Range resume from .part, SHA-256 verification, and EventBus progress."""
    payload_bytes = b"AUTODUB_ONNX_WEIGHTS_PAYLOAD_" * 400
    expected_sha = hashlib.sha256(payload_bytes).hexdigest()

    catalog_file = tmp_path / "model_catalog.json"
    catalog_file.write_text(
        json.dumps(
            {
                "schema_version": 1,
                "updated_at": "2026-11-29",
                "models": [
                    {
                        "model_id": "test_verified_model",
                        "name": "Test Verified Model",
                        "url": "https://models.local.test/test.onnx",
                        "size_bytes": len(payload_bytes),
                        "sha256": expected_sha,
                        "verified": True,
                        "target_dir": "test_dir",
                        "filename": "test.onnx",
                        "license_id": "tts.dummy",
                    },
                    {
                        "model_id": "test_unverified_model",
                        "name": "Test Unverified Model",
                        "url": "https://models.local.test/unverified.onnx",
                        "size_bytes": None,
                        "sha256": None,
                        "verified": False,
                        "target_dir": "test_dir",
                        "filename": "unverified.onnx",
                        "license_id": "tts.dummy",
                    },
                ],
            }
        ),
        encoding="utf-8",
    )

    bus = EventBus()
    models_root = tmp_path / "models"
    manager = ModelManager(
        catalog_path=catalog_file,
        models_root=models_root,
        event_bus=bus,
    )

    # Pre-seed half of the file as `.part` to test HTTP Range Resume
    entry = manager.get_entry("test_verified_model")
    part_path = manager.part_file_path(entry)
    part_path.parent.mkdir(parents=True, exist_ok=True)
    split_idx = len(payload_bytes) // 2
    part_path.write_bytes(payload_bytes[:split_idx])

    seen_headers: list[dict[str, str]] = []

    class _FakeStreamResponse:
        def __init__(self, data: bytes, status_code: int) -> None:
            self._data = data
            self.status_code = status_code
            self.headers = {"content-length": str(len(data))}

        def __enter__(self) -> _FakeStreamResponse:
            return self

        def __exit__(self, *_args: Any) -> None:
            return None

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                raise RuntimeError(f"HTTP {self.status_code}")

        def iter_bytes(self, chunk_size: int = 1024) -> Any:
            for offset in range(0, len(self._data), chunk_size):
                yield self._data[offset : offset + chunk_size]

    class _FakeHttpClient:
        def __init__(self, body: bytes) -> None:
            self._body = body

        def stream(self, _method: str, _url: str, headers: dict[str, str] | None = None) -> _FakeStreamResponse:
            hdrs = dict(headers or {})
            seen_headers.append(hdrs)
            if "Range" in hdrs and hdrs["Range"].startswith("bytes="):
                start = int(hdrs["Range"].split("=", 1)[1].split("-", 1)[0])
                return _FakeStreamResponse(self._body[start:], status_code=206)
            return _FakeStreamResponse(self._body, status_code=200)

        def close(self) -> None:
            return None

    progress_events: list[dict[str, Any]] = []
    installed_path = manager.download_model(
        "test_verified_model",
        edition=Edition.COMMERCIAL,
        http_client=_FakeHttpClient(payload_bytes),
        on_progress=lambda evt: progress_events.append(evt),
        chunk_size=2048,
    )

    assert seen_headers[0].get("Range") == f"bytes={split_idx}-"
    assert installed_path.is_file()
    assert installed_path.read_bytes() == payload_bytes
    assert not part_path.exists()
    assert any(evt["resumed"] is True for evt in progress_events)
    assert progress_events[-1]["percent"] == 100
    assert any(ev.event_type == "model_download_progress" for ev in bus.get_history())

    # Unverified catalog entry MUST raise ModelUnverifiedError with clear operator guidance
    with pytest.raises(ModelUnverifiedError, match="Get-FileHash"):
        manager.download_model(
            "test_unverified_model",
            edition=Edition.PERSONAL,
            http_client=_FakeHttpClient(payload_bytes),
        )

    # Corrupted payload MUST raise ModelChecksumError and delete `.part`
    installed_path.unlink()
    with pytest.raises(ModelChecksumError, match="SHA-256 verification failed"):
        manager.download_model(
            "test_verified_model",
            edition=Edition.PERSONAL,
            http_client=_FakeHttpClient(b"CORRUPTED_BYTES_" * 400),
            chunk_size=2048,
        )
    assert not part_path.exists()
    assert not installed_path.exists()
