import assert from 'node:assert/strict';
import test from 'node:test';
import type { Segment } from '../types';
import {
  assToHexOpacity,
  computeSegmentDurationStatus,
  formatMs,
  hexRgbToAss,
  parseMs,
} from './assColor';
import {
  computeVideoContentRect,
  displayRectToVideoPixels,
  normalizeDragRect,
  videoPixelsToDisplayRect,
} from './geometry';
import {
  addTimelineCut,
  batchReplaceSegmentsText,
  computeKeptDurationMs,
  isTimeInCut,
  pixelToTimelineMs,
  removeTimelineCut,
  updateTimelineCutBounds,
} from './timeline';

test('hexRgbToAss matches Skill 01 &HAABBGGRR byte order and opacity', () => {
  assert.equal(hexRgbToAss('#FFFFFF', 1.0), '&H00FFFFFF');
  assert.equal(hexRgbToAss('#FF0000', 1.0), '&H000000FF');
  assert.equal(hexRgbToAss('#00FF00', 1.0), '&H0000FF00');
  assert.equal(hexRgbToAss('#0000FF', 1.0), '&H00FF0000');
  assert.equal(hexRgbToAss('#00F0FF', 0.5), '&H80FFF000');
  assert.equal(hexRgbToAss('#112233', 0.0), '&HFF332211');

  const back = assToHexOpacity('&H80FFF000');
  assert.equal(back.hex, '#00F0FF');
  assert.ok(Math.abs(back.opacity - 0.498) < 0.01);
});

test('computeVideoContentRect handles letterbox and pillarbox accurately', () => {
  const letterbox = computeVideoContentRect(800, 600, 1920, 1080);
  assert.equal(letterbox.x, 0);
  assert.equal(letterbox.w, 800);
  assert.equal(letterbox.h, 450);
  assert.equal(letterbox.y, 75);

  const pillarbox = computeVideoContentRect(800, 450, 1080, 1920);
  assert.equal(pillarbox.y, 0);
  assert.equal(pillarbox.h, 450);
  assert.ok(Math.abs(pillarbox.w - 253.125) < 0.01);
  assert.ok(Math.abs(pillarbox.x - (800 - 253.125) / 2) < 0.01);
});

test('displayRectToVideoPixels round-trips strictly to integer video pixels under letterboxing', () => {
  const content = computeVideoContentRect(640, 480, 1280, 720);
  const drag = normalizeDragRect(100, 360, 540, 400);
  const roi = displayRectToVideoPixels(drag, content, 1280, 720, { mode: 'clean' });
  assert.ok(roi !== null);
  if (!roi) {
    throw new Error('Expected non-null RoiBox');
  }
  assert.equal(roi.x, 200);
  assert.equal(roi.y, 600);
  assert.equal(roi.w, 880);
  assert.equal(roi.h, 80);
  assert.equal(Number.isInteger(roi.x), true);
  assert.equal(Number.isInteger(roi.y), true);
  assert.equal(Number.isInteger(roi.w), true);
  assert.equal(Number.isInteger(roi.h), true);

  const projected = videoPixelsToDisplayRect(roi, content, 1280, 720);
  assert.equal(projected.x, 100);
  assert.equal(projected.y, 360);
  assert.equal(projected.w, 440);
  assert.equal(projected.h, 40);
});

test('formatMs and parseMs operate strictly on integer milliseconds', () => {
  assert.equal(formatMs(0), '00:00.000');
  assert.equal(formatMs(12540), '00:12.540');
  assert.equal(formatMs(3661005), '1:01:01.005');

  assert.equal(parseMs('4500'), 4500);
  assert.equal(parseMs('00:12.540'), 12540);
  assert.equal(parseMs('1:01:01.005'), 3661005);
  assert.equal(parseMs('invalid'), null);
});

test('timeline cuts validate, merge overlaps, remove cleanly, and compute kept duration', () => {
  const first = addTimelineCut([], 2000, 4500, 15000);
  assert.equal(first.error, null);
  assert.equal(first.cuts.length, 1);

  const merged = addTimelineCut(first.cuts, 4000, 6000, 15000);
  assert.equal(merged.error, null);
  assert.equal(merged.cuts.length, 1);
  assert.deepEqual(merged.cuts[0], { start_ms: 2000, end_ms: 6000, action: 'cut' });

  const two = addTimelineCut(merged.cuts, 10000, 12000, 15000);
  assert.equal(two.cuts.length, 2);
  assert.equal(computeKeptDurationMs(15000, two.cuts), 9000);
  assert.equal(isTimeInCut(3500, two.cuts), true);
  assert.equal(isTimeInCut(7500, two.cuts), false);

  const invalid = addTimelineCut(two.cuts, 8000, 8000, 15000);
  assert.ok(invalid.error !== null);

  const afterRemove = removeTimelineCut(two.cuts, 0);
  assert.equal(afterRemove.length, 1);
  assert.equal(computeKeptDurationMs(15000, afterRemove), 13000);
});

test('pixelToTimelineMs and updateTimelineCutBounds clamp and merge interactive drag edits', () => {
  assert.equal(pixelToTimelineMs(250, 100, 600, 60000), 15000);
  assert.equal(pixelToTimelineMs(50, 100, 600, 60000), 0);
  assert.equal(pixelToTimelineMs(900, 100, 600, 60000), 60000);

  const initial = [
    { start_ms: 2000, end_ms: 5000, action: 'cut' as const },
    { start_ms: 9000, end_ms: 12000, action: 'cut' as const },
  ];

  // Live drag enforces minimum duration without collapsing
  const dragged = updateTimelineCutBounds(initial, 0, 4950, 5000, 20000, { minLengthMs: 250 });
  assert.equal(dragged[0].end_ms - dragged[0].start_ms, 250);

  // Committing an overlapping handle drag merges adjacent cuts cleanly
  const merged = updateTimelineCutBounds(initial, 0, 2000, 10000, 20000, {
    mergeOnCommit: true,
  });
  assert.equal(merged.length, 1);
  assert.deepEqual(merged[0], { start_ms: 2000, end_ms: 12000, action: 'cut' });
});

test('batchReplaceSegmentsText replaces across unlocked rows and marks manual_edited', () => {
  const mkSeg = (id: number, tgt: string, locked = false): Segment => ({
    id,
    start_ms: id * 1000,
    end_ms: (id + 1) * 1000,
    src: 'src',
    tgt,
    speaker: 'SPEAKER_00',
    voice_id: null,
    pitch: '+0Hz',
    input_hash: null,
    audio_path: null,
    actual_audio_ms: null,
    aligned_audio_path: null,
    aligned_duration_ms: null,
    overflow_ms: 0,
    speed_ratio: 1,
    applied_atempo: 1,
    applied_video_pts: 1,
    sync_mode: 'pad',
    warning: null,
    flags: [],
    locked,
  });

  const input = [
    mkSeg(1, 'Lâm Phong nhìn vào Lâm Phong khác trong gương.'),
    mkSeg(2, 'lâm phong đang chạy trốn.'),
    mkSeg(3, 'Lâm Phong đã bị khóa.', true),
  ];

  const insensitive = batchReplaceSegmentsText(input, 'Lâm Phong', 'Trần Hạo', false);
  assert.equal(insensitive.replacedOccurrences, 3);
  assert.equal(insensitive.modifiedRows, 2);
  assert.equal(insensitive.segments[0].tgt, 'Trần Hạo nhìn vào Trần Hạo khác trong gương.');
  assert.equal(insensitive.segments[1].tgt, 'Trần Hạo đang chạy trốn.');
  assert.equal(insensitive.segments[2].tgt, 'Lâm Phong đã bị khóa.');
  assert.ok(insensitive.segments[0].flags.includes('manual_edited'));

  const sensitive = batchReplaceSegmentsText(input, 'Lâm Phong', 'Trần Hạo', true);
  assert.equal(sensitive.replacedOccurrences, 2);
  assert.equal(sensitive.modifiedRows, 1);
});

test('computeSegmentDurationStatus distinguishes ok, needs_rewrite, and overflow_unresolved', () => {
  const baseSeg: Segment = {
    id: 1,
    start_ms: 0,
    end_ms: 2500,
    src: 'Hello world',
    tgt: 'Xin chào',
    speaker: 'SPEAKER_00',
    voice_id: null,
    pitch: '+0Hz',
    input_hash: null,
    audio_path: null,
    actual_audio_ms: 2100,
    aligned_audio_path: null,
    aligned_duration_ms: 2100,
    overflow_ms: 0,
    speed_ratio: 1.0,
    applied_atempo: 1.0,
    applied_video_pts: 1.0,
    sync_mode: 'pad',
    warning: null,
    flags: [],
    locked: false,
  };

  assert.equal(computeSegmentDurationStatus(baseSeg), 'ok');
  assert.equal(computeSegmentDurationStatus({ ...baseSeg, sync_mode: 'speed' }), 'ok');
  assert.equal(computeSegmentDurationStatus({ ...baseSeg, sync_mode: 'borrow' }), 'ok');
  assert.equal(computeSegmentDurationStatus({ ...baseSeg, sync_mode: 'video_slowed' }), 'ok');

  assert.equal(
    computeSegmentDurationStatus({
      ...baseSeg,
      sync_mode: 'needs_rewrite',
      flags: ['needs_rewrite'],
      overflow_ms: 0,
    }),
    'needs_rewrite',
  );

  assert.equal(
    computeSegmentDurationStatus({
      ...baseSeg,
      sync_mode: 'overflow_unresolved',
      flags: ['needs_rewrite', 'overflow'],
      overflow_ms: 480,
      warning: 'overflow_unresolved (+480ms)',
    }),
    'overflow_unresolved',
  );
});
