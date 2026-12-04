import type { Segment } from '../types';

export type SegmentDurationStatus = 'ok' | 'needs_rewrite' | 'overflow_unresolved';

/**
 * Convert CSS RGB `#RRGGBB` + UI opacity (1.0 = fully opaque, 0.0 = fully transparent)
 * to ASS subtitle color `&HAABBGGRR` (Alpha-Blue-Green-Red, where AA=00 is opaque and FF is transparent).
 * Matches `engine/plugins/renderer_ffmpeg.py::hex_rgb_to_ass` and Skill 01 section 5.
 */
export function hexRgbToAss(hexRgb: string, opacity = 1.0): string {
  const cleaned = hexRgb.trim().replace(/^#/, '');
  if (!/^[0-9a-fA-F]{6}$/.test(cleaned)) {
    throw new Error(`Invalid 6-digit RGB hex color: "${hexRgb}"`);
  }
  const r = cleaned.slice(0, 2).toUpperCase();
  const g = cleaned.slice(2, 4).toUpperCase();
  const b = cleaned.slice(4, 6).toUpperCase();
  const clampedOpacity = Math.max(0, Math.min(1, Number.isFinite(opacity) ? opacity : 1));
  const alphaByte = Math.round((1 - clampedOpacity) * 255);
  const aa = alphaByte.toString(16).toUpperCase().padStart(2, '0');
  return `&H${aa}${b}${g}${r}`;
}

/**
 * Parse an ASS `&HAABBGGRR` string back into CSS `#RRGGBB` and UI opacity `[0..1]`.
 */
export function assToHexOpacity(assColor: string): { hex: string; opacity: number } {
  const match = /^&H([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})([0-9a-fA-F]{2})$/.exec(
    assColor.trim(),
  );
  if (!match) {
    throw new Error(`Invalid ASS &HAABBGGRR color: "${assColor}"`);
  }
  const [, aa, bb, gg, rr] = match;
  const alphaByte = parseInt(aa, 16);
  const opacity = Number((1 - alphaByte / 255).toFixed(3));
  return {
    hex: `#${rr.toUpperCase()}${gg.toUpperCase()}${bb.toUpperCase()}`,
    opacity,
  };
}

/**
 * Format strict integer milliseconds into `MM:SS.mmm` (or `H:MM:SS.mmm` for >= 1 hour).
 */
export function formatMs(ms: number): string {
  const safeMs = Math.max(0, Math.trunc(Number.isFinite(ms) ? ms : 0));
  const millis = safeMs % 1000;
  const totalSeconds = Math.floor(safeMs / 1000);
  const seconds = totalSeconds % 60;
  const totalMinutes = Math.floor(totalSeconds / 60);
  const minutes = totalMinutes % 60;
  const hours = Math.floor(totalMinutes / 60);

  const mm = String(minutes).padStart(2, '0');
  const ss = String(seconds).padStart(2, '0');
  const mmm = String(millis).padStart(3, '0');
  if (hours > 0) {
    return `${hours}:${mm}:${ss}.${mmm}`;
  }
  return `${mm}:${ss}.${mmm}`;
}

/**
 * Parse either an integer millisecond string (`"1250"`) or `MM:SS.mmm` / `HH:MM:SS.mmm` into integer ms.
 * Returns null if invalid.
 */
export function parseMs(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed) {
    return null;
  }
  if (/^\d+$/.test(trimmed)) {
    return parseInt(trimmed, 10);
  }
  const timeMatch = /^(?:(\d+):)?(\d{1,2}):(\d{1,2})(?:\.(\d{1,3}))?$/.exec(trimmed);
  if (!timeMatch) {
    return null;
  }
  const hours = timeMatch[1] ? parseInt(timeMatch[1], 10) : 0;
  const minutes = parseInt(timeMatch[2], 10);
  const seconds = parseInt(timeMatch[3], 10);
  const msPart = timeMatch[4] ? parseInt(timeMatch[4].padEnd(3, '0'), 10) : 0;
  if (minutes >= 60 || seconds >= 60) {
    return null;
  }
  return ((hours * 60 + minutes) * 60 + seconds) * 1000 + msPart;
}

/**
 * Classify a segment's duration-alignment state for visual review highlighting:
 * - `overflow_unresolved` (Red): `sync_mode === 'overflow_unresolved'`, `overflow` flag, or `overflow_ms > 0`.
 * - `needs_rewrite` (Amber): `sync_mode === 'needs_rewrite'`, `needs_rewrite` flag,
 *   or actual audio > 1.25x slot duration.
 * - `ok` (Nominal): aligned cleanly (`pad` | `speed` | `borrow` | `video_slowed`).
 */
export function computeSegmentDurationStatus(segment: Segment): SegmentDurationStatus {
  const hasOverflowFlag = segment.flags.includes('overflow');
  const hasRewriteFlag =
    segment.flags.includes('needs_rewrite') || segment.sync_mode === 'needs_rewrite';

  if (
    segment.sync_mode === 'overflow_unresolved' ||
    segment.overflow_ms > 0 ||
    hasOverflowFlag
  ) {
    return 'overflow_unresolved';
  }
  if (hasRewriteFlag) {
    return 'needs_rewrite';
  }

  const slotMs = Math.max(1, segment.end_ms - segment.start_ms);
  if (segment.actual_audio_ms !== null && segment.actual_audio_ms > Math.round(slotMs * 1.25)) {
    return 'needs_rewrite';
  }
  return 'ok';
}
