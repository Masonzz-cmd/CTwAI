"""Milestone M2 Verification Gate Tests: SQLite Queue, Crash Recovery, EventBus & FastAPI.

Covers:
  1. Sequential batch execution of 3 jobs (`parallel_jobs = 1`) verifying strict
     non-overlapping order and real-time EventBus progress events.
  2. Simulated crash recovery: marks a job stuck in `status='running'` after partial
     stage completion (`ingest`..`translate`), re-initializes QueueDB + QueueWorker,
     verifies `recover_interrupted_jobs()` resets it to `queued` (`recovered_after_crash`)
     and resumes from the interrupted stage WITHOUT losing earlier cached stages.
  3. Full FastAPI REST API + HTTP Range `206 Partial Content` + `WS /ws/events` via TestClient.
"""

from __future__ import annotations

import asyncio
import time
from pathlib import Path

import aiosqlite
import pytest
from fastapi.testclient import TestClient

from engine.contracts.schemas import Edition, ProfileName, ProjectConfig
from engine.core.event_bus import EventBus
from engine.core.hardware_probe import resolve_ffmpeg_binaries
from engine.core.pipeline_runner import PipelineRunner
from engine.main import create_app
from engine.storage.project_store import ProjectStore
from engine.storage.queue_db import QueueDB, QueueWorker
from tests.make_fixture_video import generate_fixture_video

_FFMPEG_AVAILABLE = resolve_ffmpeg_binaries()[0] is not None


def _write_sidecar_srt(video_path: Path) -> Path:
    srt_path = video_path.with_suffix(".srt")
    srt_path.write_text(
        "1\n00:00:00,400 --> 00:00:02,000\nXin chào kiểm thử hàng chờ.\n\n"
        "2\n00:00:02,500 --> 00:00:04,500\nXác nhận chạy tuần tự an toàn.\n",
        encoding="utf-8",
    )
    return srt_path


def _init_mock_project(
    store: ProjectStore,
    project_id: str,
    video_path: Path,
    srt_path: Path,
    *,
    review_enabled: bool = False,
) -> Path:
    cfg = ProjectConfig(
        project_id=project_id,
        name=f"Queue Test {project_id}",
        source_video=str(video_path),
        profile=ProfileName.LIGHT,
        source_lang="en",
        target_lang="vi",
        overrides={
            "asr": {"engine": "transcribe.srt", "srt_path": str(srt_path)},
            "translate": {"engine": "translate.echo", "two_pass": False},
            "review": {"enabled": review_enabled},
            "separate": {"enabled": False},
            "tts": {"engine": "tts.dummy", "ms_per_char": 40, "min_ms": 400},
            "inpaint": {"engine": "inpaint.ffmpeg", "method": "boxblur", "enabled": False},
            "compose": {
                "engine": "renderer.ffmpeg",
                "burn_subtitles": False,
                "quality_preset": "fast",
            },
        },
    )
    return store.init_workspace(cfg)


@pytest.mark.skipif(not _FFMPEG_AVAILABLE, reason="FFmpeg binary not available on PATH.")
def test_queue_runs_three_jobs_sequentially(tmp_path: Path) -> None:
    """Verify 3 queued jobs run strictly sequentially (`parallel_jobs = 1`) and emit progress."""
    video = tmp_path / "fixture_5s.mp4"
    generate_fixture_video(video, duration_seconds=5, edition=Edition.PERSONAL)
    srt = _write_sidecar_srt(video)

    store = ProjectStore(tmp_path / "workspaces")
    for idx in (1, 2, 3):
        _init_mock_project(store, f"batch_job_{idx}", video, srt, review_enabled=False)

    async def _run_batch() -> None:
        db = QueueDB(tmp_path / "workspaces" / "queue.sqlite3")
        event_bus = EventBus(history_size=300)
        event_bus.bind_loop(asyncio.get_running_loop())
        runner = PipelineRunner(store)
        worker = QueueWorker(db, runner, event_bus, parallel_jobs=1, poll_interval_s=0.05)

        await db.initialize()
        job1 = await db.enqueue("batch_job_1", edition=Edition.PERSONAL)
        await asyncio.sleep(0.01)
        job2 = await db.enqueue("batch_job_2", edition=Edition.PERSONAL)
        await asyncio.sleep(0.01)
        job3 = await db.enqueue("batch_job_3", edition=Edition.PERSONAL)

        await worker.start()
        await worker.wait_until_idle(timeout_s=90.0)
        await worker.shutdown()

        done1 = await db.get_job(job1.id)
        done2 = await db.get_job(job2.id)
        done3 = await db.get_job(job3.id)

        assert done1 is not None and done1.status == "done" and done1.progress_percent == 100
        assert done2 is not None and done2.status == "done" and done2.progress_percent == 100
        assert done3 is not None and done3.status == "done" and done3.progress_percent == 100

        # Confirm strictly sequential execution (no overlap between consecutive jobs)
        assert done1.started_at is not None and done1.finished_at is not None
        assert done2.started_at is not None and done2.finished_at is not None
        assert done3.started_at is not None and done3.finished_at is not None
        assert done1.finished_at <= done2.started_at
        assert done2.finished_at <= done3.started_at

        for idx in (1, 2, 3):
            out_mp4 = store.project_dir(f"batch_job_{idx}") / "exports" / "final.mp4"
            assert out_mp4.is_file() and out_mp4.stat().st_size > 5_000

        history = event_bus.get_history()
        assert any(ev.job_id == job1.id and ev.stage == "compose" and ev.status == "done" for ev in history)
        assert any(ev.job_id == job3.id and ev.percent == 100 for ev in history)

    asyncio.run(_run_batch())


@pytest.mark.skipif(not _FFMPEG_AVAILABLE, reason="FFmpeg binary not available on PATH.")
def test_crash_recovery_resumes_without_losing_stage_cache(tmp_path: Path) -> None:
    """Simulate abrupt crash mid-job (`status='running'`), restart Queue, and verify cache reuse."""
    video = tmp_path / "crash_fixture_5s.mp4"
    generate_fixture_video(video, duration_seconds=5, edition=Edition.PERSONAL)
    srt = _write_sidecar_srt(video)

    store = ProjectStore(tmp_path / "workspaces")
    _init_mock_project(store, "crash_proj", video, srt, review_enabled=False)

    # Pre-complete stages 1..3 (ingest, transcribe, translate) before simulated crash
    pre_runner = PipelineRunner(store)
    partial_res = pre_runner.run("crash_proj", until="translate", edition=Edition.PERSONAL)
    assert partial_res.ran == ["ingest", "transcribe", "translate"]

    state_before_crash = store.load_state("crash_proj")
    ingest_updated_before = state_before_crash.stages["ingest"].updated_at
    translate_updated_before = state_before_crash.stages["translate"].updated_at

    db_path = tmp_path / "workspaces" / "queue.sqlite3"

    async def _simulate_crash_and_recover() -> None:
        # Step 1: Enqueue job and force it into `running` in SQLite (simulating taskkill /F)
        db_before = QueueDB(db_path)
        await db_before.initialize()
        stuck_job = await db_before.enqueue("crash_proj", edition=Edition.PERSONAL)
        async with aiosqlite.connect(str(db_path)) as conn:
            await conn.execute(
                "UPDATE jobs SET status = 'running', current_stage = 'synthesize', progress_percent = 55 WHERE id = ?",
                (stuck_job.id,),
            )
            await conn.commit()

        # Step 2: Simulate fresh Engine restart with a brand-new QueueDB + QueueWorker
        db_after = QueueDB(db_path)
        await db_after.initialize()
        recovered_count = await db_after.recover_interrupted_jobs()
        assert recovered_count == 1

        recovered_row = await db_after.get_job(stuck_job.id)
        assert recovered_row is not None
        assert recovered_row.status == "queued"
        assert recovered_row.detail == "recovered_after_crash"

        # Step 3: Start worker -> job resumes from remaining stages and skips cached stages 1..3
        event_bus = EventBus(history_size=200)
        event_bus.bind_loop(asyncio.get_running_loop())
        worker = QueueWorker(db_after, PipelineRunner(store), event_bus, parallel_jobs=1, poll_interval_s=0.05)
        await worker.start()
        await worker.wait_until_idle(timeout_s=60.0)
        await worker.shutdown()

        final_row = await db_after.get_job(stuck_job.id)
        assert final_row is not None
        assert final_row.status == "done"
        assert final_row.progress_percent == 100

        # Confirm stages 1..3 were skipped from cache (timestamps untouched & skipped events emitted)
        state_after = store.load_state("crash_proj")
        assert state_after.stages["ingest"].updated_at == ingest_updated_before
        assert state_after.stages["translate"].updated_at == translate_updated_before

        skipped_events = [
            ev.stage
            for ev in event_bus.get_history()
            if ev.job_id == stuck_job.id and ev.status == "skipped"
        ]
        assert "ingest" in skipped_events
        assert "transcribe" in skipped_events
        assert "translate" in skipped_events

        out_mp4 = store.project_dir("crash_proj") / "exports" / "final.mp4"
        assert out_mp4.is_file() and out_mp4.stat().st_size > 5_000

    asyncio.run(_simulate_crash_and_recover())


@pytest.mark.skipif(not _FFMPEG_AVAILABLE, reason="FFmpeg binary not available on PATH.")
def test_fastapi_rest_range_and_websocket(tmp_path: Path) -> None:
    """Test all M2 FastAPI REST endpoints, HTTP 206 Range streaming, and WS /ws/events."""
    video = tmp_path / "api_fixture_5s.mp4"
    generate_fixture_video(video, duration_seconds=5, edition=Edition.PERSONAL)
    srt = _write_sidecar_srt(video)

    app = create_app(
        workspaces_root=tmp_path / "workspaces",
        db_path=tmp_path / "workspaces" / "queue.sqlite3",
        auto_start_worker=True,
        parallel_jobs=1,
    )

    with TestClient(app) as client:
        # 1. Hardware & Plugins
        hw_resp = client.get("/api/hardware", params={"verify_encoders": "false"})
        assert hw_resp.status_code == 200
        assert "recommended_profile" in hw_resp.json()

        pl_resp = client.get("/api/plugins", params={"all": "true"})
        assert pl_resp.status_code == 200
        plugin_ids = {p["plugin_id"] for p in pl_resp.json()["plugins"]}
        assert {"transcribe.srt", "translate.echo", "tts.dummy", "renderer.ffmpeg"} <= plugin_ids

        # 2. Create & Get Project
        create_resp = client.post(
            "/api/projects",
            json={
                "project_id": "api_demo",
                "name": "API Demo Project",
                "source_video": str(video),
                "profile": "light",
                "source_lang": "en",
                "target_lang": "vi",
                "overrides": {
                    "asr": {"engine": "transcribe.srt", "srt_path": str(srt)},
                    "translate": {"engine": "translate.echo", "two_pass": False},
                    "review": {"enabled": True},
                    "separate": {"enabled": False},
                    "tts": {"engine": "tts.dummy"},
                    "inpaint": {"engine": "inpaint.ffmpeg", "enabled": False},
                    "compose": {"engine": "renderer.ffmpeg", "burn_subtitles": False, "quality_preset": "fast"},
                },
            },
        )
        assert create_resp.status_code == 201
        assert create_resp.json()["project"]["project_id"] == "api_demo"

        get_resp = client.get("/api/projects/api_demo")
        assert get_resp.status_code == 200
        assert get_resp.json()["project"]["name"] == "API Demo Project"

        # 3. PUT / GET Segments, Glossary, and Config
        seg_put = client.put(
            "/api/projects/api_demo/segments",
            json={
                "segments": [
                    {"id": 1, "start_ms": 500, "end_ms": 2200, "src": "Hello API", "tgt": "Xin chào API"}
                ]
            },
        )
        assert seg_put.status_code == 200
        assert client.get("/api/projects/api_demo/segments").json()["segments"][0]["tgt"] == "Xin chào API"

        gl_put = client.put(
            "/api/projects/api_demo/glossary",
            json={
                "characters": {"Lin": "Lâm"},
                "pronouns": {"A->B": "ta / ngươi"},
                "terms": {"API": "giao diện lập trình"},
                "entries": [{"source": "AutoDub", "target": "AutoDub Studio"}],
            },
        )
        assert gl_put.status_code == 200
        assert client.get("/api/projects/api_demo/glossary").json()["characters"]["Lin"] == "Lâm"

        cfg_put = client.put(
            "/api/projects/api_demo/config",
            json={"overrides": {"review": {"enabled": False}}},
        )
        assert cfg_put.status_code == 200
        assert cfg_put.json()["resolved_config"]["review"]["enabled"] is False

        # 4. HTTP Range 206 Partial Content on /api/media/{project_id}/source
        range_resp = client.get(
            "/api/media/api_demo/source",
            headers={"Range": "bytes=0-1023"},
        )
        assert range_resp.status_code == 206
        assert range_resp.headers.get("accept-ranges") == "bytes"
        assert range_resp.headers.get("content-range", "").startswith("bytes 0-1023/")
        assert len(range_resp.content) == 1024

        bad_range = client.get(
            "/api/media/api_demo/source",
            headers={"Range": "bytes=999999999-"},
        )
        assert bad_range.status_code == 416

        # Path traversal / invalid kind rejection
        assert client.get("/api/media/api_demo/..%2Fproject.json").status_code == 400

        # 5. Pause Queue, Enqueue, Delete, Start, Approve, and Re-Export
        assert client.post("/api/queue/pause").json()["worker_paused"] is True

        q_add = client.post(
            "/api/queue",
            json={"project_id": "api_demo", "edition": "personal"},
        )
        assert q_add.status_code == 201
        job_id = q_add.json()["id"]

        q_del = client.delete(f"/api/queue/{job_id}")
        assert q_del.status_code == 200
        assert q_del.json()["outcome"] == "deleted"

        assert client.post("/api/queue/start").json()["worker_paused"] is False

        approve_resp = client.post(
            "/api/projects/api_demo/approve",
            json={"enqueue": True, "edition": "personal"},
        )
        assert approve_resp.status_code == 200
        assert approve_resp.json()["review_approved"] is True
        active_job_id = approve_resp.json()["job"]["id"]

        # Poll /api/queue until job completes
        deadline = time.time() + 45.0
        final_status = "queued"
        while time.time() < deadline:
            jobs = client.get("/api/queue").json()["jobs"]
            match = next((j for j in jobs if j["id"] == active_job_id), None)
            if match and match["status"] in {"done", "failed", "paused"}:
                final_status = match["status"]
                break
            time.sleep(0.1)
        assert final_status == "done"

        # Stream exported final.mp4 via HTTP 206 Range
        final_range = client.get(
            "/api/media/api_demo/final",
            headers={"Range": "bytes=0-511"},
        )
        assert final_range.status_code == 206
        assert len(final_range.content) == 512

        # Trigger re-export and wait for completion
        re_resp = client.post(
            "/api/projects/api_demo/re-export",
            json={"burn_subtitles": False, "edition": "personal"},
        )
        assert re_resp.status_code == 200
        re_job_id = re_resp.json()["job"]["id"]
        assert re_resp.json()["job"]["force_stages"] == ["compose"]

        re_deadline = time.time() + 45.0
        re_status = "queued"
        while time.time() < re_deadline:
            jobs = client.get("/api/queue").json()["jobs"]
            match = next((j for j in jobs if j["id"] == re_job_id), None)
            if match and match["status"] in {"done", "failed", "paused"}:
                re_status = match["status"]
                break
            time.sleep(0.1)
        assert re_status == "done"

        # 6. WebSocket /ws/events live stream check
        with client.websocket_connect("/ws/events") as ws:
            hello = ws.receive_json()
            assert hello["status"] == "connected"
            ws.send_text("ping")
            pong = ws.receive_json()
            assert pong["status"] == "pong"

            app.state.event_bus.emit(
                event_type="progress",
                job_id="ws_test_job",
                project_id="api_demo",
                stage="align",
                percent=77,
                status="running",
                message="Live WS progress check",
            )
            pushed = ws.receive_json()
            assert pushed["job_id"] == "ws_test_job"
            assert pushed["stage"] == "align"
            assert pushed["percent"] == 77


def test_desktop_extended_rest_apis_and_security_controls(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify TTS voices/preview, models, Chrome profiles, secrets masking, and extended config."""
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("AUTODUB_LLM_BASE_URL", raising=False)

    dummy_video = tmp_path / "sample.mp4"
    dummy_video.write_bytes(b"\x00\x00\x00\x18ftypmp42\x00\x00\x00\x00mp42isom")

    env_local = tmp_path / "runtime" / ".env.local"
    chrome_root = tmp_path / "runtime" / "chrome_profiles"
    models_root = tmp_path / "runtime" / "models"

    app = create_app(
        workspaces_root=tmp_path / "workspaces",
        db_path=tmp_path / "workspaces" / "queue.sqlite3",
        auto_start_worker=False,
        env_local_path=env_local,
        chrome_profiles_root=chrome_root,
        models_root=models_root,
    )

    with TestClient(app) as client:
        # 1. GET /api/tts/voices (supports plugin_id, alias tts.vieneu, and lang filter)
        voices_edge = client.get("/api/tts/voices", params={"plugin_id": "tts.edge", "lang": "vi"})
        assert voices_edge.status_code == 200
        assert len(voices_edge.json()["voices"]) >= 2

        voices_vieneu = client.get("/api/tts/voices", params={"plugin_id": "tts.vieneu"})
        assert voices_vieneu.status_code == 200
        assert voices_vieneu.json()["plugin_id"] == "tts.vieneu_03b"
        assert len(voices_vieneu.json()["voices"]) >= 1

        # 2. POST /api/tts/preview with tts.dummy returns valid RIFF WAV bytes & blocks personal in commercial
        preview = client.post(
            "/api/tts/preview",
            json={
                "plugin_id": "tts.dummy",
                "voice_id": "dummy_vi_default",
                "text": "Xin chào kiểm thử giọng nói.",
                "speed": 1.1,
            },
        )
        assert preview.status_code == 200
        assert preview.headers["content-type"].startswith("audio/wav")
        assert preview.content[:4] == b"RIFF"

        blocked_preview = client.post(
            "/api/tts/preview",
            json={
                "plugin_id": "tts.edge",
                "text": "Blocked in commercial",
                "edition": "commercial",
            },
        )
        assert blocked_preview.status_code == 403

        # 3. GET /api/models & POST /api/models/{id}/download safety checks
        models_resp = client.get("/api/models")
        assert models_resp.status_code == 200
        models = models_resp.json()["models"]
        assert len(models) >= 1
        assert all(m["status"] in {"installed", "unverified", "downloading", "ready"} for m in models)

        assert client.post("/api/models/nonexistent_model/download").status_code == 404
        unverified_model = next((m for m in models if m["status"] == "unverified"), None)
        if unverified_model is not None:
            assert (
                client.post(f"/api/models/{unverified_model['id']}/download").status_code
                == 400
            )

        # 4. GET/POST /api/chrome/profiles & traversal rejection + commercial login block
        assert client.get("/api/chrome/profiles").json()["profiles"] == []
        created_prof = client.post("/api/chrome/profiles", json={"name": "work_acc_01"})
        assert created_prof.status_code == 201
        assert created_prof.json()["name"] == "work_acc_01"
        assert (chrome_root / "work_acc_01").is_dir()

        assert client.post("/api/chrome/profiles", json={"name": "../escape"}).status_code == 400
        assert (
            client.post(
                "/api/chrome/profiles/work_acc_01/login",
                json={"edition": "commercial"},
            ).status_code
            == 403
        )

        # 5. GET/PUT /api/settings/secrets (strictly booleans, NEVER returns raw keys)
        sec_initial = client.get("/api/settings/secrets").json()
        assert sec_initial == {
            "has_gemini_key": False,
            "has_openai_key": False,
            "openai_base_url_set": False,
        }

        sec_put = client.put(
            "/api/settings/secrets",
            json={
                "gemini_api_key": "AIzaSyTestSecretValue12345",
                "openai_base_url": "http://127.0.0.1:11434/v1",
            },
        )
        assert sec_put.status_code == 200
        assert sec_put.json() == {
            "has_gemini_key": True,
            "has_openai_key": False,
            "openai_base_url_set": True,
        }
        assert "AIzaSyTestSecretValue12345" not in sec_put.text
        assert env_local.is_file()

        # Newline injection rejected
        assert (
            client.put(
                "/api/settings/secrets",
                json={"gemini_api_key": "bad\nOPENAI_API_KEY=injected"},
            ).status_code
            == 400
        )

        # 6. Extended POST /api/projects & PUT /api/projects/{id}/config structured mapping
        create_resp = client.post(
            "/api/projects",
            json={
                "project_id": "extended_cfg_demo",
                "source_video": str(dummy_video),
                "profile": "light",
                "extract_mode": "ocr",
                "pipeline_mode": "recap",
                "recap_pov": "first_person",
                "translator_engine": "translate.chrome_web",
                "chrome_profile": "work_acc_01",
                "tts_engine": "tts.vieneu",
                "tts_voice": "vieneu_vi_female_north",
                "vocal_separation_enabled": True,
                "original_volume": 0.25,
                "bgm_volume": 0.4,
                "dub_volume": 1.1,
                "audio_ducking": True,
            },
        )
        assert create_resp.status_code == 201
        resolved = create_resp.json()["resolved_config"]
        assert resolved["asr"]["engine"] == "ocr.paddle"
        assert resolved["translate"]["mode"] == "recap"
        assert resolved["translate"]["narrator_pov"] == "first_person"
        assert resolved["translate"]["engine"] == "translate.chrome_web"
        assert resolved["translate"]["profile_name"] == "work_acc_01"
        assert resolved["tts"]["engine"] == "tts.vieneu_03b"
        assert resolved["tts"]["default_voice"] == "vieneu_vi_female_north"
        assert resolved["separate"]["enabled"] is True
        assert resolved["compose"]["original_volume"] == pytest.approx(0.25)
        assert resolved["compose"]["bgm_volume"] == pytest.approx(0.4)
        assert resolved["compose"]["dub_volume"] == pytest.approx(1.1)
        assert resolved["compose"]["audio_ducking"] is True

        upd_resp = client.put(
            "/api/projects/extended_cfg_demo/config",
            json={
                "extract_mode": "srt",
                "srt_path": str(tmp_path / "custom.srt"),
                "pipeline_mode": "reaction",
                "vocal_separation_enabled": False,
                "original_volume": 0.15,
            },
        )
        assert upd_resp.status_code == 200
        upd_resolved = upd_resp.json()["resolved_config"]
        assert upd_resolved["asr"]["engine"] == "transcribe.srt"
        assert upd_resolved["asr"]["srt_path"] == str(tmp_path / "custom.srt")
        assert upd_resolved["translate"]["mode"] == "reaction"
        assert upd_resolved["separate"]["enabled"] is False
        assert upd_resolved["compose"]["original_volume"] == pytest.approx(0.15)

