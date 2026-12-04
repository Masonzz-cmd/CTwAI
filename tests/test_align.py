"""Milestone M1 unit tests for sync_calculator, FFmpeg filter helpers, ASS styling, and LLM recovery."""

from __future__ import annotations

import array
import json
import wave
from pathlib import Path

import pytest

from engine.contracts.schemas import Segment
from engine.core.ffmpeg_utils import (
    AUDIO_SR,
    build_atempo_chain,
    escape_ffmpeg_filter_path,
)
from engine.core.sync_calculator import (
    SyncPolicy,
    TrackPlacement,
    assemble_track,
    plan_fit,
)
from engine.plugins.cleaner_ffmpeg import clamp_delogo_box, compute_boxblur_radius
from engine.plugins.renderer_ffmpeg import generate_ass_subtitles, hex_rgb_to_ass
from engine.plugins.trans_llm_api import LlmApiTranslator, translate_batch_with_recovery


def _write_constant_wav(path: Path, duration_ms: int, value: int = 10000, sr: int = AUDIO_SR) -> Path:
    """Create a deterministic constant-amplitude mono PCM16 WAV for track assembly tests."""
    num_samples = int(duration_ms * sr // 1000)
    buf = array.array("h", [value]) * num_samples
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(buf.tobytes())
    return path


def test_plan_fit_mode1_pad() -> None:
    plan = plan_fit(
        segment_id=1,
        start_ms=1000,
        end_ms=3000,
        tts_ms=1750,
        next_start_ms=3500,
        policy=SyncPolicy(max_atempo=1.25),
    )
    assert plan.mode == "pad"
    assert plan.applied_atempo == 1.0
    assert plan.applied_video_pts == 1.0
    assert plan.overflow_ms == 0
    assert plan.fade_out_ms == 0


def test_plan_fit_mode2_speed() -> None:
    plan = plan_fit(
        segment_id=2,
        start_ms=1000,
        end_ms=3000,
        tts_ms=2400,
        next_start_ms=3100,
        policy=SyncPolicy(max_atempo=1.25),
    )
    assert plan.mode == "speed"
    assert plan.applied_atempo == pytest.approx(1.2, abs=1e-4)
    assert plan.overflow_ms == 0
    assert plan.limit_ms == 2000


def test_plan_fit_mode3_borrow() -> None:
    # Slot=2000ms, next_start=3800ms -> gap=720ms (after 80ms min_gap) -> borrow=600ms -> avail=2600ms
    # tts=3000ms -> 3000/2000=1.5 > 1.25, but 3000/2600=1.1538 <= 1.25
    plan = plan_fit(
        segment_id=3,
        start_ms=1000,
        end_ms=3000,
        tts_ms=3000,
        next_start_ms=3800,
        policy=SyncPolicy(max_atempo=1.25, min_gap_ms=80, max_borrow_ms=600),
    )
    assert plan.mode == "borrow"
    assert plan.avail_ms == 2600
    assert plan.applied_atempo <= 1.25
    assert plan.overflow_ms == 0


def test_plan_fit_mode4_needs_rewrite_and_video_slowed() -> None:
    # Slot=2000ms, next_start=3080ms -> gap=0 -> avail=2000ms. tts=3200ms -> stretched=2560ms -> overflow=560ms.
    rewrite_plan = plan_fit(
        segment_id=4,
        start_ms=1000,
        end_ms=3000,
        tts_ms=3200,
        next_start_ms=3080,
        policy=SyncPolicy(max_atempo=1.25, allow_video_slowdown=False, fade_out_ms=40),
    )
    assert rewrite_plan.mode == "needs_rewrite"
    assert rewrite_plan.overflow_ms == 560
    assert rewrite_plan.applied_atempo == 1.25
    assert rewrite_plan.fade_out_ms == 40
    assert rewrite_plan.warning is not None

    slow_plan = plan_fit(
        segment_id=4,
        start_ms=1000,
        end_ms=3000,
        tts_ms=3200,
        next_start_ms=3080,
        policy=SyncPolicy(max_atempo=1.25, allow_video_slowdown=True, max_video_slowdown=1.35),
    )
    assert slow_plan.mode == "video_slowed"
    assert slow_plan.applied_video_pts == pytest.approx(1.28, abs=1e-4)
    assert slow_plan.overflow_ms == 0

    unresolved_plan = plan_fit(
        segment_id=4,
        start_ms=1000,
        end_ms=3000,
        tts_ms=3200,
        next_start_ms=3080,
        policy=SyncPolicy(max_atempo=1.25, allow_video_slowdown=False, fade_out_ms=40),
        rewrite_attempted=True,
    )
    assert unresolved_plan.mode == "overflow_unresolved"
    assert unresolved_plan.overflow_ms == 560
    assert unresolved_plan.fade_out_ms == 40


def test_build_atempo_chain_and_validation() -> None:
    assert build_atempo_chain(1.25) == "atempo=1.25"
    assert build_atempo_chain(2.4) == "atempo=2,atempo=1.2"
    assert build_atempo_chain(0.3) == "atempo=0.5,atempo=0.6"
    with pytest.raises(ValueError):
        build_atempo_chain(0.0)


def test_escape_ffmpeg_filter_path_and_ass_helpers(tmp_path: Path) -> None:
    special = tmp_path / "project's sub" / "demo.ass"
    special.parent.mkdir(parents=True, exist_ok=True)
    special.write_text("", encoding="utf-8")
    escaped = escape_ffmpeg_filter_path(special)
    assert "\\'" in escaped
    assert escaped.endswith("/project\\'s sub/demo.ass")

    win_special = r"C:\Users\Test\Thư mục (mới) #1\sub.ass"
    escaped_win = escape_ffmpeg_filter_path(win_special)
    assert escaped_win == r"C\:/Users/Test/Thư mục \(mới\) \#1/sub.ass"
    assert "C\\:/" in escaped_win
    assert "\\(mới\\)" in escaped_win
    assert "\\#1" in escaped_win

    assert hex_rgb_to_ass("#00F0FF") == "&H00FFF000"
    assert hex_rgb_to_ass("#FF0000", alpha=128) == "&H800000FF"

    assert compute_boxblur_radius(640, 40) == 9
    assert compute_boxblur_radius(640, 20) == 4
    assert compute_boxblur_radius(10, 4) == 1
    assert clamp_delogo_box(0, 0, 720, 1280, 720, 1280) == (1, 1, 718, 1278)

    ass_out = tmp_path / "neon.ass"
    generate_ass_subtitles(
        [Segment(id=1, start_ms=500, end_ms=2500, src="Hi", tgt="Xin chào Việt Nam")],
        ass_out,
        video_width=720,
        video_height=1280,
        neon=True,
        neon_hex="#00F0FF",
    )
    ass_text = ass_out.read_text(encoding="utf-8")
    assert "PlayResX: 720" in ass_text
    assert "PlayResY: 1280" in ass_text
    assert "\\blur6\\3c&H00FFF000&" in ass_text
    assert "Xin chào Việt Nam" in ass_text


def test_assemble_track_offset_and_40ms_fadeout(tmp_path: Path) -> None:
    clip_a = _write_constant_wav(tmp_path / "a.wav", duration_ms=500, value=12000)
    out_wav = tmp_path / "dub_track.wav"

    # Limit 500ms clip to 200ms -> must truncate at 200ms and apply 40ms fade-out
    assemble_track(
        [TrackPlacement(wav_path=clip_a, start_ms=100, limit_ms=200, fade_out_ms=40)],
        out_wav,
        total_duration_ms=500,
        sample_rate=AUDIO_SR,
    )

    with wave.open(str(out_wav), "rb") as wf:
        assert wf.getnchannels() == 1
        assert wf.getsampwidth() == 2
        assert wf.getframerate() == AUDIO_SR
        samples = array.array("h")
        samples.frombytes(wf.readframes(wf.getnframes()))

    # Before 100ms offset -> silence
    start_idx = int(100 * AUDIO_SR // 1000)
    end_idx = int(300 * AUDIO_SR // 1000)
    assert samples[start_idx - 10] == 0
    # Inside body before fade -> constant 12000
    assert samples[start_idx + 100] == 12000
    # Inside 40ms fade tail -> monotonically decreasing to 0 at cut point
    assert 0 < samples[end_idx - int(20 * AUDIO_SR // 1000)] < 12000
    assert samples[end_idx - 1] == 0
    # After cut point -> silence
    assert samples[end_idx + 10] == 0


def test_llm_translator_retry_and_binary_split() -> None:
    calls: list[list[str]] = []

    def fake_llm(_system_prompt: str, user_prompt: str) -> str:
        req = json.loads(user_prompt)
        items = req["translate_items"]
        ids = [it["id"] for it in items]
        calls.append(ids)

        # Always break 4-item batch to force retry x2 then binary split into 2+2
        if len(ids) >= 4:
            return json.dumps({"items": [{"id": ids[0], "text": "broken", "keep": True}]})

        # Succeed cleanly on 2-item sub-batches
        return json.dumps(
            {
                "items": [
                    {"id": it["id"], "text": f"VI:{it['text']}", "keep": True}
                    for it in items
                ]
            }
        )

    batch_items = [
        {"id": f"seg_{i:04d}", "text": f"Line {i}", "slot_duration_ms": 2000}
        for i in range(1, 5)
    ]
    res = translate_batch_with_recovery(
        batch_items=batch_items,
        context_before=[],
        context_after=[],
        source_lang="en",
        target_lang="vi",
        glossary_payload={},
        mode="standard",
        call_llm=fake_llm,
        max_retries=2,
    )
    assert [r["id"] for r in res] == ["seg_0001", "seg_0002", "seg_0003", "seg_0004"]
    assert all(r["text"].startswith("VI:Line") for r in res)
    # 3 attempts on 4-item batch + 1 attempt on left half + 1 attempt on right half = 5 calls
    assert len(calls) == 5

    # Verify Pass 1 glossary extraction + Pass 2 full LlmApiTranslator integration
    translator = LlmApiTranslator()
    segments = [
        Segment(id=1, start_ms=0, end_ms=2000, src="Lin Fan enters the hall."),
        Segment(id=2, start_ms=2200, end_ms=4200, src="Welcome back, Senior Brother!"),
    ]

    def pass1_fake(_sys: str, _usr: str) -> str:
        return json.dumps(
            {
                "characters": {"Lin Fan": "Lâm Phàm"},
                "pronouns": {"Junior->Senior": "đệ / sư huynh"},
                "terms": {"hall": "đại điện"},
            }
        )

    glossary_doc = translator.extract_glossary(
        "demo",
        segments,
        source_lang="en",
        target_lang="vi",
        options={"call_llm": pass1_fake},
    )
    assert glossary_doc.characters["Lin Fan"] == "Lâm Phàm"
    assert glossary_doc.terms["hall"] == "đại điện"
