"""Milestone M1 End-to-End Pipeline Gate Tests (Skill 06 scenarios + 40px boxblur).

Runs completely offline using `transcribe.srt`, `translate.echo`, `tts.dummy`,
and a generated 15-second 720x1280 fixture video:
  1. Pipeline pauses at `review` stage before TTS synthesis.
  2. Editing 1 line in `segments.json` + approving does NOT re-run `translate`.
  3. An intentionally overlong line triggers `needs_rewrite` with `overflow_ms > 0`.
  4. Re-running with zero edits skips 100% of stages (`ran == []`).
  5. Editing 1 line after full run generates ONLY 1 new `.wav` inside `cache/04_tts/`.
  6. Thin 40px-height ROI with `boxblur` succeeds without YUV420 chroma failure and caches by `roi_hash`.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from engine.contracts.schemas import (
    Edition,
    ProfileName,
    ProjectConfig,
    RoiBox,
    Segment,
    SegmentFlag,
    TimelineCut,
)
from engine.core.ffmpeg_utils import probe_media_info
from engine.core.hardware_probe import resolve_ffmpeg_binaries
from engine.core.pipeline_runner import PipelineRunner
from engine.plugins.renderer_ffmpeg import (
    build_compose_filtergraph,
    compute_keep_intervals,
    has_effective_timeline_cuts,
    remap_segments_for_timeline_cuts,
)
from engine.storage.project_store import ProjectStore
from tests.make_fixture_video import generate_fixture_video

_FFMPEG_AVAILABLE = resolve_ffmpeg_binaries()[0] is not None


def _write_fixture_srt(video_path: Path) -> Path:
    """Create a 3-cue sidecar UTF-8 .srt file next to the 15s fixture video."""
    srt_path = video_path.with_suffix(".srt")
    srt_content = (
        "1\n"
        "00:00:00,500 --> 00:00:03,000\n"
        "Xin chào mọi người.\n\n"
        "2\n"
        "00:00:04,000 --> 00:00:06,200\n"
        "Hôm nay kiểm thử hệ thống lồng tiếng.\n\n"
        "3\n"
        "00:00:08,000 --> 00:00:11,000\n"
        "Mọi thứ chạy ổn định trên Windows.\n"
    )
    srt_path.write_text(srt_content, encoding="utf-8")
    return srt_path


@pytest.mark.skipif(not _FFMPEG_AVAILABLE, reason="FFmpeg binary not available on PATH.")
def test_pipeline_e2e_five_scenarios_and_40px_boxblur(tmp_path: Path) -> None:
    """Verify all 5 Skill 06 E2E pipeline scenarios plus thin 40px ROI boxblur."""
    fixture_video = tmp_path / "fixture_15s.mp4"
    generate_fixture_video(
        fixture_video,
        duration_seconds=15,
        edition=Edition.PERSONAL,
    )
    srt_path = _write_fixture_srt(fixture_video)

    workspaces_root = tmp_path / "workspaces"
    store = ProjectStore(workspaces_root)
    project_id = "e2e_m1_demo"

    project_cfg = ProjectConfig(
        project_id=project_id,
        name="M1 E2E Gate",
        source_video=str(fixture_video),
        profile=ProfileName.LIGHT,
        source_lang="en",
        target_lang="vi",
        overrides={
            "asr": {
                "engine": "transcribe.srt",
                "srt_path": str(srt_path),
            },
            "translate": {
                "engine": "translate.echo",
                "two_pass": False,
            },
            "review": {
                "enabled": True,
            },
            "separate": {
                "enabled": False,
            },
            "tts": {
                "engine": "tts.dummy",
                "ms_per_char": 50,
                "min_ms": 450,
            },
            "align": {
                "max_atempo": 1.25,
                "min_gap_ms": 80,
                "max_borrow_ms": 400,
                "allow_video_slowdown": False,
                "trim_silence": True,
            },
            "inpaint": {
                "engine": "inpaint.ffmpeg",
                "method": "boxblur",
                "enabled": False,
            },
            "compose": {
                "engine": "renderer.ffmpeg",
                "burn_subtitles": True,
                "quality_preset": "fast",
                "neon": True,
            },
        },
    )
    proj_dir = store.init_workspace(project_cfg)
    runner = PipelineRunner(store)

    # ------------------------------------------------------------------
    # SCENARIO 1: Pipeline pauses cleanly at ReviewStage before TTS
    # ------------------------------------------------------------------
    res1 = runner.run(project_id, edition=Edition.PERSONAL)
    assert res1.status == "paused"
    assert res1.paused_at == "review"
    assert res1.ran == ["ingest", "transcribe", "translate"]
    assert "transcribe.srt" in res1.unloaded_plugins
    assert "translate.echo" in res1.unloaded_plugins
    assert list((proj_dir / "cache" / "04_tts").glob("*.wav")) == []

    # ------------------------------------------------------------------
    # SCENARIO 2: Edit 1 line in segments.json + approve -> Translate SKIPPED
    # ------------------------------------------------------------------
    seg_doc = store.load_segments(project_id)
    assert len(seg_doc.segments) == 3
    seg_doc.segments[0].tgt = "Chào bạn đã sửa trong bước duyệt."
    store.save_segments(seg_doc)
    runner.approve_review(project_id)

    res2 = runner.run(project_id, edition=Edition.PERSONAL)
    assert res2.status == "completed"
    assert "ingest" in res2.skipped
    assert "transcribe" in res2.skipped
    assert "translate" in res2.skipped
    assert "synthesize" in res2.ran
    assert "align" in res2.ran
    assert "compose" in res2.ran
    assert "tts.dummy" in res2.unloaded_plugins
    assert "renderer.ffmpeg" in res2.unloaded_plugins

    final_mp4 = proj_dir / "exports" / "final.mp4"
    assert final_mp4.is_file() and final_mp4.stat().st_size > 10_000
    info = probe_media_info(final_mp4)
    assert info["has_video"] is True
    assert info["has_audio"] is True
    assert info["width"] == 720
    assert info["height"] == 1280

    ass_content = (proj_dir / "exports" / "subtitles.ass").read_text(encoding="utf-8")
    assert "Chào bạn đã sửa trong bước duyệt." in ass_content

    # ------------------------------------------------------------------
    # SCENARIO 4 (checked before Scenario 3/5): Immediate re-run skips 100%
    # ------------------------------------------------------------------
    res_skip = runner.run(project_id, edition=Edition.PERSONAL)
    assert res_skip.status == "completed"
    assert res_skip.ran == []
    assert len(res_skip.skipped) == 9

    # ------------------------------------------------------------------
    # SCENARIO 5: Edit 1 sentence -> ONLY 1 new .wav created in cache/04_tts/
    # ------------------------------------------------------------------
    tts_dir = proj_dir / "cache" / "04_tts"
    before_wavs = {p.name: p.stat().st_mtime_ns for p in tts_dir.glob("*.wav")}
    assert len(before_wavs) == 3

    time.sleep(0.05)
    seg_doc = store.load_segments(project_id)
    seg_doc.segments[1].tgt = "Câu số hai vừa được chỉnh sửa ngắn gọn."
    store.save_segments(seg_doc)

    res5 = runner.run(project_id, edition=Edition.PERSONAL)
    assert res5.status == "completed"
    assert "translate" in res5.skipped
    assert "inpaint" in res5.skipped
    assert "synthesize" in res5.ran

    state_after_5 = store.load_state(project_id)
    assert len(state_after_5.artifacts["tts_synthesized_hashes"]) == 1
    assert len(state_after_5.artifacts["tts_cache_hits"]) == 2

    after_wavs = {p.name: p.stat().st_mtime_ns for p in tts_dir.glob("*.wav")}
    new_files = set(after_wavs.keys()) - set(before_wavs.keys())
    assert len(new_files) == 1
    for old_name, old_mtime in before_wavs.items():
        assert after_wavs[old_name] == old_mtime

    # ------------------------------------------------------------------
    # SCENARIO 3: Deliberately long line -> flagged `needs_rewrite` + overflow_ms > 0
    # ------------------------------------------------------------------
    seg_doc = store.load_segments(project_id)
    seg_doc.segments[1].tgt = (
        "Đây là một câu thoại cố tình viết siêu dài để chắc chắn vượt quá thời lượng "
        "khung hình hai phẩy hai giây cũng như giới hạn tăng tốc atempo và khoảng trống "
        "mượn từ câu tiếp theo nhằm kiểm tra cờ needs_rewrite."
    )
    store.save_segments(seg_doc)

    res3 = runner.run(project_id, edition=Edition.PERSONAL)
    assert res3.status == "completed"
    seg_after_3 = store.load_segments(project_id).segments[1]
    assert seg_after_3.sync_mode == "needs_rewrite"
    assert seg_after_3.overflow_ms > 0
    assert SegmentFlag.NEEDS_REWRITE in seg_after_3.flags
    assert seg_after_3.warning is not None

    # ------------------------------------------------------------------
    # SCENARIO 6: Thin 40px-height ROI boxblur succeeds (no YUV420 crash) + roi_hash cache
    # ------------------------------------------------------------------
    proj_cfg_live = store.load_project(project_id)
    proj_cfg_live.roi_boxes = [
        RoiBox(x=40, y=1040, w=640, h=40, label="thin_hardsub", mode="clean")
    ]
    proj_cfg_live.overrides["inpaint"] = {
        "engine": "inpaint.ffmpeg",
        "method": "boxblur",
        "enabled": True,
    }
    store.save_project(proj_cfg_live)

    res6 = runner.run(project_id, edition=Edition.PERSONAL)
    assert res6.status == "completed"
    assert "inpaint" in res6.ran
    assert "inpaint.ffmpeg" in res6.unloaded_plugins

    clean_files = list((proj_dir / "cache" / "05_clean").glob("*.mp4"))
    assert len(clean_files) == 1
    clean_info = probe_media_info(clean_files[0])
    assert clean_info["has_video"] is True
    assert clean_info["width"] == 720
    assert clean_info["height"] == 1280

    # Editing text afterward MUST NOT re-run InpaintStage
    seg_doc = store.load_segments(project_id)
    seg_doc.segments[0].tgt = "Câu đầu tiên đổi nhẹ sau khi inpaint."
    store.save_segments(seg_doc)

    res6_cached = runner.run(project_id, edition=Edition.PERSONAL)
    assert res6_cached.status == "completed"
    assert "inpaint" in res6_cached.skipped
    assert "translate" in res6_cached.skipped
    assert "compose" in res6_cached.ran


def test_timeline_cuts_keep_intervals_and_segment_remapping() -> None:
    """Pure unit test: compute_keep_intervals merges cuts and remaps ASS segment timestamps."""
    cuts = [
        TimelineCut(start_ms=2000, end_ms=4000, action="cut"),
        TimelineCut(start_ms=3500, end_ms=5000, action="cut"),
        TimelineCut(start_ms=8000, end_ms=9000, action="cut"),
        TimelineCut(start_ms=5000, end_ms=6000, action="keep"),
    ]
    assert has_effective_timeline_cuts(10000, cuts) is True
    keep = compute_keep_intervals(10000, cuts)
    # Cut regions merged to [2000, 5000] and [8000, 9000] -> keep [0, 2000], [5000, 8000], [9000, 10000]
    assert keep == [(0, 2000), (5000, 8000), (9000, 10000)]

    segments = [
        Segment(id=1, start_ms=500, end_ms=1500, src="A", tgt="A"),
        Segment(id=2, start_ms=2500, end_ms=4500, src="CutMe", tgt="CutMe"),
        Segment(id=3, start_ms=4500, end_ms=6000, src="Partial", tgt="Partial"),
        Segment(id=4, start_ms=9100, end_ms=9800, src="Tail", tgt="Tail"),
    ]
    remapped = remap_segments_for_timeline_cuts(segments, keep)
    assert [seg.tgt for seg in remapped] == ["A", "Partial", "Tail"]
    # Segment 1 untouched: [500, 1500]
    assert (remapped[0].start_ms, remapped[0].end_ms) == (500, 1500)
    # Segment 3 clipped to [5000, 6000] -> shifted by -3000ms -> [2000, 3000]
    assert (remapped[1].start_ms, remapped[1].end_ms) == (2000, 3000)
    # Segment 4 in [9000, 10000] -> cumulative keep before it is 2000 + 3000 = 5000ms -> [5100, 5800]
    assert (remapped[2].start_ms, remapped[2].end_ms) == (5100, 5800)


def test_compose_filtergraph_timeline_cuts_and_audio_ducking() -> None:
    """Pure unit test: verify FFmpeg trim/atrim/concat and sidechaincompress filtergraph generation."""
    cuts = [TimelineCut(start_ms=2000, end_ms=4000, action="cut")]
    graph = build_compose_filtergraph(
        use_bgm=False,
        bgm_idx=None,
        use_logo=False,
        logo_idx=None,
        logo_box=None,
        use_ass=False,
        ass_path=None,
        fonts_dir=None,
        mirror=False,
        playback_speed=1.0,
        bgm_volume=0.35,
        dub_volume=1.0,
        original_volume=0.3,
        has_source_audio=True,
        audio_ducking=True,
        timeline_cuts=cuts,
        source_duration_ms=6000,
    )
    joined = ";".join(graph.filter_parts)
    assert graph.needs_video_encode is True
    assert graph.ducking_applied is True
    assert graph.keep_intervals == ((0, 2000), (4000, 6000))
    assert "trim=start=0.000:end=2.000,setpts=PTS-STARTPTS" in joined
    assert "trim=start=4.000:end=6.000,setpts=PTS-STARTPTS" in joined
    assert "concat=n=2:v=1:a=0[vcut]" in joined
    assert "atrim=start=0.000:end=2.000,asetpts=PTS-STARTPTS" in joined
    assert "sidechaincompress=" in joined
    assert "asplit=2[adub_mix][adub_sc]" in joined


@pytest.mark.skipif(not _FFMPEG_AVAILABLE, reason="FFmpeg binary not available on PATH.")
def test_pipeline_e2e_timeline_cuts_reduces_duration_and_shifts_ass(tmp_path: Path) -> None:
    """Real FFmpeg E2E: cutting 2000ms from a 6s video trims final.mp4 duration & remaps ASS cues."""
    video_path = tmp_path / "fixture_6s.mp4"
    generate_fixture_video(video_path, duration_seconds=6, edition=Edition.PERSONAL)

    srt_path = tmp_path / "fixture_6s.srt"
    srt_path.write_text(
        "1\n00:00:00,300 --> 00:00:01,600\nĐoạn đầu giữ nguyên.\n\n"
        "2\n00:00:02,200 --> 00:00:03,700\nĐoạn giữa bị cắt bỏ.\n\n"
        "3\n00:00:04,300 --> 00:00:05,700\nĐoạn cuối dịch lùi hai giây.\n",
        encoding="utf-8",
    )

    store = ProjectStore(tmp_path / "workspaces")
    runner = PipelineRunner(store)
    project_id = "cut_and_duck_demo"
    cfg = ProjectConfig(
        project_id=project_id,
        name="Timeline Cuts & Ducking E2E",
        source_video=str(video_path),
        profile=ProfileName.LIGHT,
        source_lang="en",
        target_lang="vi",
        timeline_cuts=[TimelineCut(start_ms=2000, end_ms=4000, action="cut")],
        overrides={
            "asr": {"engine": "transcribe.srt", "srt_path": str(srt_path)},
            "translate": {"engine": "translate.echo", "two_pass": False},
            "review": {"enabled": False},
            "separate": {"enabled": False},
            "tts": {"engine": "tts.dummy", "ms_per_char": 35, "min_ms": 350},
            "inpaint": {"engine": "inpaint.ffmpeg", "enabled": False},
            "compose": {
                "engine": "renderer.ffmpeg",
                "burn_subtitles": True,
                "original_volume": 0.25,
                "audio_ducking": True,
                "quality_preset": "fast",
            },
        },
    )
    proj_dir = store.init_workspace(cfg)

    res = runner.run(project_id, edition=Edition.PERSONAL)
    assert res.status == "completed"

    final_mp4 = proj_dir / "exports" / "final.mp4"
    assert final_mp4.is_file()
    final_info = probe_media_info(final_mp4)
    # 6000ms source minus 2000ms cut -> ~4000ms output (allow +/- 450ms codec packet tolerance)
    assert 3550 <= int(final_info["duration_ms"]) <= 4450

    ass_content = (proj_dir / "exports" / "subtitles.ass").read_text(encoding="utf-8")
    assert "Đoạn đầu giữ nguyên." in ass_content
    assert "Đoạn giữa bị cắt bỏ." not in ass_content
    assert "Đoạn cuối dịch lùi hai giây." in ass_content
    # Segment 3 originally started at 0:00:04.30 -> after removing [2000, 4000] starts at 0:00:02.30
    assert "0:00:02.30,0:00:03.70" in ass_content

