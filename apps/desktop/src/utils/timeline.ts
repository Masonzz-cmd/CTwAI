import type { Segment, TimelineCut } from '../types';

/**
 * Sort and merge overlapping/adjacent intervals of the same action.
 */
export function normalizeAndMergeTimelineCuts(cuts: TimelineCut[]): TimelineCut[] {
  const sorted = cuts
    .map((item) => ({
      start_ms: Math.max(0, Math.trunc(item.start_ms)),
      end_ms: Math.max(0, Math.trunc(item.end_ms)),
      action: item.action,
    }))
    .filter((item) => item.end_ms > item.start_ms)
    .sort((a, b) => a.start_ms - b.start_ms || a.end_ms - b.end_ms);

  const merged: TimelineCut[] = [];
  for (const cut of sorted) {
    const prev = merged[merged.length - 1];
    if (prev && prev.action === cut.action && cut.start_ms <= prev.end_ms) {
      prev.end_ms = Math.max(prev.end_ms, cut.end_ms);
    } else {
      merged.push(cut);
    }
  }
  return merged;
}

/**
 * Validate and insert a non-destructive timeline cut interval `[startMs, endMs]`.
 * Guarantees strict integer ms, `0 <= start_ms < end_ms <= maxDurationMs`, sorted ascending,
 * and merges overlapping intervals of the same action to avoid redundant filter splits.
 */
export function addTimelineCut(
  existingCuts: TimelineCut[],
  startMs: number,
  endMs: number,
  maxDurationMs?: number,
  action: 'cut' | 'keep' = 'cut',
): { cuts: TimelineCut[]; error: string | null } {
  const start = Math.trunc(startMs);
  const end = Math.trunc(endMs);

  if (!Number.isFinite(startMs) || !Number.isFinite(endMs) || start < 0 || end <= start) {
    return {
      cuts: existingCuts,
      error: 'Khoảng cắt không hợp lệ: end_ms phải lớn hơn start_ms và >= 0.',
    };
  }

  const boundedEnd =
    maxDurationMs && maxDurationMs > 0 ? Math.min(end, Math.trunc(maxDurationMs)) : end;
  if (boundedEnd <= start) {
    return {
      cuts: existingCuts,
      error: 'Khoảng cắt vượt quá độ dài video.',
    };
  }

  const merged = normalizeAndMergeTimelineCuts([
    ...existingCuts.map((item) => ({ ...item })),
    { start_ms: start, end_ms: boundedEnd, action },
  ]);

  return { cuts: merged, error: null };
}

/**
 * Map a pointer clientX position on the timeline track to clamped integer milliseconds.
 */
export function pixelToTimelineMs(
  clientX: number,
  rectLeft: number,
  rectWidth: number,
  totalDurationMs: number,
): number {
  if (rectWidth <= 0 || totalDurationMs <= 0) {
    return 0;
  }
  const ratio = Math.max(0, Math.min(1, (clientX - rectLeft) / rectWidth));
  return Math.round(ratio * totalDurationMs);
}

/**
 * Update a single timeline cut's start/end bounds during interactive handle dragging.
 * Enforces minimum cut duration (`minLengthMs`), clamps within `[0, maxDurationMs]`,
 * and optionally merges overlaps when dragging completes (`mergeOnCommit`).
 */
export function updateTimelineCutBounds(
  existingCuts: TimelineCut[],
  index: number,
  nextStartMs: number,
  nextEndMs: number,
  maxDurationMs: number,
  options?: { minLengthMs?: number; mergeOnCommit?: boolean },
): TimelineCut[] {
  if (index < 0 || index >= existingCuts.length) {
    return existingCuts;
  }
  const safeMax = Math.max(0, Math.trunc(maxDurationMs));
  const minLen = Math.max(100, Math.trunc(options?.minLengthMs ?? 200));

  let start = Math.max(0, Math.trunc(nextStartMs));
  let end = Math.max(0, Math.trunc(nextEndMs));
  if (safeMax > 0) {
    start = Math.min(start, Math.max(0, safeMax - minLen));
    end = Math.min(end, safeMax);
  }
  if (end - start < minLen) {
    end = safeMax > 0 ? Math.min(safeMax, start + minLen) : start + minLen;
    if (end - start < minLen) {
      start = Math.max(0, end - minLen);
    }
  }

  const updated = existingCuts.map((cut, idx) =>
    idx === index ? { ...cut, start_ms: start, end_ms: end } : { ...cut },
  );
  return options?.mergeOnCommit ? normalizeAndMergeTimelineCuts(updated) : updated;
}

/**
 * Remove a timeline cut by index without mutating the original array.
 */
export function removeTimelineCut(existingCuts: TimelineCut[], index: number): TimelineCut[] {
  return existingCuts.filter((_, idx) => idx !== index);
}

/**
 * Compute remaining kept duration in integer milliseconds after subtracting all `cut` ranges.
 */
export function computeKeptDurationMs(totalDurationMs: number, cuts: TimelineCut[]): number {
  const safeTotal = Math.max(0, Math.trunc(totalDurationMs));
  const cutRanges = cuts
    .filter((c) => c.action === 'cut')
    .map((c) => ({
      start: Math.max(0, Math.min(safeTotal, Math.trunc(c.start_ms))),
      end: Math.max(0, Math.min(safeTotal, Math.trunc(c.end_ms))),
    }))
    .filter((c) => c.end > c.start)
    .sort((a, b) => a.start - b.start);

  let removedMs = 0;
  let cursor = 0;
  for (const range of cutRanges) {
    const effectiveStart = Math.max(range.start, cursor);
    if (range.end > effectiveStart) {
      removedMs += range.end - effectiveStart;
      cursor = range.end;
    }
  }
  return Math.max(0, safeTotal - removedMs);
}

/**
 * Return true if the integer millisecond playhead currently sits inside a cut interval.
 */
export function isTimeInCut(currentMs: number, cuts: TimelineCut[]): boolean {
  const ms = Math.trunc(currentMs);
  return cuts.some((cut) => cut.action === 'cut' && ms >= cut.start_ms && ms < cut.end_ms);
}

/**
 * Batch Find & Replace across translated segment text (`tgt`), marking changed rows as `manual_edited`.
 */
export function batchReplaceSegmentsText(
  segments: Segment[],
  findText: string,
  replaceText: string,
  caseSensitive = false,
): { segments: Segment[]; replacedOccurrences: number; modifiedRows: number } {
  if (!findText) {
    return { segments, replacedOccurrences: 0, modifiedRows: 0 };
  }

  const escaped = findText.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const matcher = new RegExp(escaped, caseSensitive ? 'g' : 'gi');

  let replacedOccurrences = 0;
  let modifiedRows = 0;

  const nextSegments = segments.map((seg) => {
    if (seg.locked || !seg.tgt) {
      return seg;
    }
    const matches = seg.tgt.match(matcher);
    if (!matches || matches.length === 0) {
      return seg;
    }
    replacedOccurrences += matches.length;
    modifiedRows += 1;
    const nextTgt = seg.tgt.replace(matcher, () => replaceText);
    const nextFlags = seg.flags.includes('manual_edited')
      ? seg.flags
      : [...seg.flags, 'manual_edited' as const];
    return {
      ...seg,
      tgt: nextTgt,
      flags: nextFlags,
    };
  });

  return { segments: nextSegments, replacedOccurrences, modifiedRows };
}
