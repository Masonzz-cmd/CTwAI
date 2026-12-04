import type { RoiBox, RoiMode } from '../types';

export interface Rect {
  x: number;
  y: number;
  w: number;
  h: number;
}

/**
 * Compute the exact rendered rectangle of a video inside an `object-contain` container.
 * Accounts for letterboxing (top/bottom bars) and pillarboxing (left/right bars)
 * so ROI drag coordinates map 1:1 to true source video pixel dimensions.
 */
export function computeVideoContentRect(
  containerWidth: number,
  containerHeight: number,
  videoWidth: number,
  videoHeight: number,
): Rect {
  if (containerWidth <= 0 || containerHeight <= 0 || videoWidth <= 0 || videoHeight <= 0) {
    return { x: 0, y: 0, w: Math.max(0, containerWidth), h: Math.max(0, containerHeight) };
  }

  const containerAspect = containerWidth / containerHeight;
  const videoAspect = videoWidth / videoHeight;

  if (videoAspect > containerAspect) {
    const renderedW = containerWidth;
    const renderedH = containerWidth / videoAspect;
    return {
      x: 0,
      y: (containerHeight - renderedH) / 2,
      w: renderedW,
      h: renderedH,
    };
  }

  const renderedH = containerHeight;
  const renderedW = containerHeight * videoAspect;
  return {
    x: (containerWidth - renderedW) / 2,
    y: 0,
    w: renderedW,
    h: renderedH,
  };
}

/**
 * Clamp and convert a display-space rectangle (relative to the overlay container)
 * into strict integer pixel coordinates on the true `videoWidth x videoHeight` frame.
 * Returns null if the resulting box is smaller than `minPixels`.
 */
export function displayRectToVideoPixels(
  displayRect: Rect,
  contentRect: Rect,
  videoWidth: number,
  videoHeight: number,
  options?: {
    mode?: RoiMode;
    label?: string;
    minPixels?: number;
  },
): RoiBox | null {
  if (contentRect.w <= 0 || contentRect.h <= 0 || videoWidth <= 0 || videoHeight <= 0) {
    return null;
  }

  const minPixels = options?.minPixels ?? 8;
  const left = Math.max(contentRect.x, Math.min(contentRect.x + contentRect.w, displayRect.x));
  const top = Math.max(contentRect.y, Math.min(contentRect.y + contentRect.h, displayRect.y));
  const right = Math.max(
    contentRect.x,
    Math.min(contentRect.x + contentRect.w, displayRect.x + displayRect.w),
  );
  const bottom = Math.max(
    contentRect.y,
    Math.min(contentRect.y + contentRect.h, displayRect.y + displayRect.h),
  );

  const clampedW = right - left;
  const clampedH = bottom - top;
  if (clampedW <= 0 || clampedH <= 0) {
    return null;
  }

  const scaleX = videoWidth / contentRect.w;
  const scaleY = videoHeight / contentRect.h;

  const pxX = Math.max(0, Math.min(videoWidth - 1, Math.round((left - contentRect.x) * scaleX)));
  const pxY = Math.max(0, Math.min(videoHeight - 1, Math.round((top - contentRect.y) * scaleY)));
  const pxRight = Math.max(pxX + 1, Math.min(videoWidth, Math.round((right - contentRect.x) * scaleX)));
  const pxBottom = Math.max(pxY + 1, Math.min(videoHeight, Math.round((bottom - contentRect.y) * scaleY)));

  const pxW = pxRight - pxX;
  const pxH = pxBottom - pxY;
  if (pxW < minPixels || pxH < minPixels) {
    return null;
  }

  const mode = options?.mode ?? 'clean';
  const defaultLabel =
    mode === 'clean' ? 'hardsub_clean' : mode === 'ocr' ? 'hardsub_ocr' : 'brand_logo';

  return {
    x: Math.trunc(pxX),
    y: Math.trunc(pxY),
    w: Math.trunc(pxW),
    h: Math.trunc(pxH),
    mode,
    label: options?.label?.trim() || defaultLabel,
    start_ms: null,
    end_ms: null,
  };
}

/**
 * Project a persisted integer-pixel RoiBox back into display container CSS pixels.
 */
export function videoPixelsToDisplayRect(
  roi: Pick<RoiBox, 'x' | 'y' | 'w' | 'h'>,
  contentRect: Rect,
  videoWidth: number,
  videoHeight: number,
): Rect {
  if (videoWidth <= 0 || videoHeight <= 0 || contentRect.w <= 0 || contentRect.h <= 0) {
    return { x: 0, y: 0, w: 0, h: 0 };
  }
  const scaleX = contentRect.w / videoWidth;
  const scaleY = contentRect.h / videoHeight;
  return {
    x: contentRect.x + roi.x * scaleX,
    y: contentRect.y + roi.y * scaleY,
    w: roi.w * scaleX,
    h: roi.h * scaleY,
  };
}

/**
 * Normalize two pointer coordinates (drag start and drag current) into a positive Rect.
 */
export function normalizeDragRect(startX: number, startY: number, endX: number, endY: number): Rect {
  const x = Math.min(startX, endX);
  const y = Math.min(startY, endY);
  return {
    x,
    y,
    w: Math.abs(endX - startX),
    h: Math.abs(endY - startY),
  };
}
