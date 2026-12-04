import test from 'node:test';
import assert from 'node:assert/strict';
import {
  MOTION_CHAPTERS,
  MOTION_FPS,
  MOTION_TOTAL_DURATION_MS,
  MOTION_TOTAL_FRAMES,
  NARRATION_CUES,
  frameToMs,
  getActiveNarrationCue,
  getChapterForMs,
  interpolate,
  msToFrame,
  narrationToSegments,
  springProgress,
} from './narrationScript';

test('narration script contains 25-30 integer-ms Vietnamese cues spanning 0..210000ms with gaps <= 1500ms', () => {
  assert.ok(
    NARRATION_CUES.length >= 25 && NARRATION_CUES.length <= 30,
    `Expected 25-30 cues, got ${NARRATION_CUES.length}`,
  );
  assert.equal(MOTION_FPS, 30);
  assert.equal(MOTION_TOTAL_DURATION_MS, 210_000);
  assert.equal(MOTION_TOTAL_FRAMES, 6_300);

  let prevEnd = 0;
  for (let i = 0; i < NARRATION_CUES.length; i += 1) {
    const cue = NARRATION_CUES[i];
    assert.ok(Number.isInteger(cue.start_ms), `cue ${cue.id} start_ms must be integer`);
    assert.ok(Number.isInteger(cue.end_ms), `cue ${cue.id} end_ms must be integer`);
    assert.ok(cue.start_ms >= 0 && cue.end_ms <= MOTION_TOTAL_DURATION_MS);
    assert.ok(cue.end_ms > cue.start_ms, `cue ${cue.id} end_ms must exceed start_ms`);
    assert.ok(cue.text.trim().length >= 20, `cue ${cue.id} text must be substantive`);
    assert.ok(['calm', 'energetic', 'dramatic'].includes(cue.mood));

    if (i > 0) {
      const gap = cue.start_ms - prevEnd;
      assert.ok(gap >= 0, `cue ${cue.id} overlaps previous cue by ${gap}ms`);
      assert.ok(gap <= 1_500, `gap before ${cue.id} is ${gap}ms (> 1500ms limit)`);
    }
    prevEnd = cue.end_ms;
  }

  assert.ok(NARRATION_CUES[0].start_ms <= 1_000);
  assert.ok(MOTION_TOTAL_DURATION_MS - prevEnd <= 1_500);
});

test('all 5 chapters cover 0..210000ms continuously and have cues', () => {
  assert.equal(MOTION_CHAPTERS.length, 5);
  assert.equal(MOTION_CHAPTERS[0].start_ms, 0);
  assert.equal(MOTION_CHAPTERS[4].end_ms, MOTION_TOTAL_DURATION_MS);

  for (let i = 0; i < MOTION_CHAPTERS.length; i += 1) {
    const ch = MOTION_CHAPTERS[i];
    if (i > 0) {
      assert.equal(ch.start_ms, MOTION_CHAPTERS[i - 1].end_ms);
    }
    const chCues = NARRATION_CUES.filter((c) => c.chapterId === ch.id);
    assert.ok(chCues.length >= 4, `chapter ${ch.id} should have >= 4 cues`);
  }
});

test('deterministic ms <-> frame conversion matches 30fps across boundaries', () => {
  assert.equal(msToFrame(0), 0);
  assert.equal(msToFrame(1_000), 30);
  assert.equal(msToFrame(90_000), 2_700);
  assert.equal(msToFrame(210_000), 6_300);

  assert.equal(frameToMs(0), 0);
  assert.equal(frameToMs(30), 1_000);
  assert.equal(frameToMs(2_700), 90_000);
  assert.equal(frameToMs(6_300), 210_000);
});

test('active cue and chapter lookups resolve deterministically', () => {
  const cueAt90s = getActiveNarrationCue(90_000);
  assert.ok(cueAt90s);
  assert.equal(cueAt90s.chapterId, 3);
  assert.equal(getChapterForMs(90_000).id, 3);
  assert.equal(getChapterForMs(210_000).id, 5);
});

test('narrationToSegments converts all cues into valid AutoDub Segment records', () => {
  const segments = narrationToSegments();
  assert.equal(segments.length, NARRATION_CUES.length);
  for (let i = 0; i < segments.length; i += 1) {
    assert.equal(segments[i].id, i + 1);
    assert.equal(segments[i].start_ms, NARRATION_CUES[i].start_ms);
    assert.equal(segments[i].end_ms, NARRATION_CUES[i].end_ms);
    assert.equal(segments[i].tgt, NARRATION_CUES[i].text);
    assert.ok(Number.isInteger(segments[i].start_ms));
    assert.ok(Number.isInteger(segments[i].end_ms));
  }
});

test('interpolate and springProgress clamp and converge cleanly', () => {
  assert.equal(interpolate(50, 0, 100, 10, 20), 15);
  assert.equal(interpolate(-10, 0, 100, 10, 20), 10);
  assert.equal(springProgress(0), 0);
  assert.ok(springProgress(45) > 0.95);
});
