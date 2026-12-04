import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Image as ImageIcon,
  Layers,
  Pause,
  Play,
  RotateCcw,
  RotateCw,
  Save,
  ScanText,
  X,
} from 'lucide-react';
import { motion } from 'motion/react';
import type { RoiBox, RoiMode } from '../types';
import {
  computeVideoContentRect,
  displayRectToVideoPixels,
  normalizeDragRect,
  videoPixelsToDisplayRect,
  type Rect,
} from '../utils/geometry';

export type MediaPreviewKind = 'source' | 'inpainted' | 'output';

interface VideoPlayerRoiCanvasProps {
  videoUrl: string | null;
  previewMode?: boolean;
  previewSubtitle?: string;
  mediaKind: MediaPreviewKind;
  onMediaKindChange: (kind: MediaPreviewKind) => void;
  fallbackWidth: number;
  fallbackHeight: number;
  fallbackDurationMs: number;
  currentTimeMs: number;
  onTimeUpdateMs: (ms: number) => void;
  onDurationLoadedMs: (ms: number) => void;
  onVideoDimensionsLoaded: (width: number, height: number) => void;
  seekRequest: { ms: number; seq: number } | null;
  rois: RoiBox[];
  onRoisChange: (nextRois: RoiBox[]) => void;
  onSaveRois: () => Promise<void>;
  savingRois: boolean;
  roiDirty: boolean;
}

const MODE_META: Record<
  RoiMode,
  { label: string; stroke: string; fill: string; tagBg: string; activeBtn: string }
> = {
  clean: {
    label: 'Che chữ',
    stroke: '#f43f5e',
    fill: 'rgba(244, 63, 94, 0.12)',
    tagBg: 'bg-rose-500 text-white',
    activeBtn: 'bg-rose-50 text-rose-700 border-rose-200/80',
  },
  ocr: {
    label: 'Đọc OCR',
    stroke: '#f59e0b',
    fill: 'rgba(245, 158, 11, 0.12)',
    tagBg: 'bg-amber-500 text-white',
    activeBtn: 'bg-amber-50 text-amber-700 border-amber-200/80',
  },
  logo: {
    label: 'Logo',
    stroke: '#2563eb',
    fill: 'rgba(37, 99, 235, 0.12)',
    tagBg: 'bg-blue-600 text-white',
    activeBtn: 'bg-blue-50 text-blue-700 border-blue-200/80',
  },
};

function formatCompactTime(ms: number): string {
  const safe = Math.max(0, Math.round(ms));
  const totalSec = Math.floor(safe / 1000);
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  const tenths = Math.floor((safe % 1000) / 100);
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${tenths}`;
}

const PREVIEW_RATES = [1.0, 1.25, 1.5, 0.75];

export const VideoPlayerRoiCanvas: React.FC<VideoPlayerRoiCanvasProps> = ({
  videoUrl,
  previewMode = false,
  previewSubtitle,
  mediaKind,
  onMediaKindChange,
  fallbackWidth,
  fallbackHeight,
  fallbackDurationMs,
  currentTimeMs,
  onTimeUpdateMs,
  onDurationLoadedMs,
  onVideoDimensionsLoaded,
  seekRequest,
  rois,
  onRoisChange,
  onSaveRois,
  savingRois,
  roiDirty,
}) => {
  const videoRef = useRef<HTMLVideoElement | null>(null);
  const stageRef = useRef<HTMLDivElement | null>(null);

  const [stageSize, setStageSize] = useState({ width: 0, height: 0 });
  const [videoDims, setVideoDims] = useState({ width: fallbackWidth, height: fallbackHeight });
  const [durationMs, setDurationMs] = useState(fallbackDurationMs);
  const [isPlaying, setIsPlaying] = useState(false);
  const [previewRate, setPreviewRate] = useState(1.0);
  const [videoError, setVideoError] = useState<string | null>(null);

  const [activeMode, setActiveMode] = useState<RoiMode>('clean');
  const [dragOrigin, setDragOrigin] = useState<{ x: number; y: number } | null>(null);
  const [draftRect, setDraftRect] = useState<Rect | null>(null);

  useEffect(() => {
    setVideoDims((prev) => ({
      width: fallbackWidth > 0 ? fallbackWidth : prev.width,
      height: fallbackHeight > 0 ? fallbackHeight : prev.height,
    }));
  }, [fallbackWidth, fallbackHeight]);

  useEffect(() => {
    if (fallbackDurationMs > 0) {
      setDurationMs(fallbackDurationMs);
    }
  }, [fallbackDurationMs]);

  useEffect(() => {
    setVideoError(null);
    setIsPlaying(false);
  }, [videoUrl, mediaKind]);

  useEffect(() => {
    if (videoRef.current) {
      videoRef.current.playbackRate = previewRate;
    }
  }, [previewRate]);

  // Simulated clock in UI Preview Mode
  useEffect(() => {
    if (!previewMode || videoUrl || !isPlaying) return;
    const total = Math.max(1000, durationMs || fallbackDurationMs || 45000);
    const id = window.setInterval(() => {
      onTimeUpdateMs((currentTimeMs + Math.round(100 * previewRate)) % total);
    }, 100);
    return () => window.clearInterval(id);
  }, [
    previewMode,
    videoUrl,
    isPlaying,
    currentTimeMs,
    durationMs,
    fallbackDurationMs,
    previewRate,
    onTimeUpdateMs,
  ]);

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const updateSize = () => {
      const rect = el.getBoundingClientRect();
      setStageSize({ width: rect.width, height: rect.height });
    };
    updateSize();
    if (typeof ResizeObserver !== 'undefined') {
      const observer = new ResizeObserver(updateSize);
      observer.observe(el);
      return () => observer.disconnect();
    }
    window.addEventListener('resize', updateSize);
    return () => window.removeEventListener('resize', updateSize);
  }, []);

  useEffect(() => {
    if (!seekRequest) return;
    const video = videoRef.current;
    if (video && videoUrl) {
      video.currentTime = Math.max(0, seekRequest.ms) / 1000;
    }
    onTimeUpdateMs(Math.max(0, Math.round(seekRequest.ms)));
  }, [seekRequest, videoUrl, onTimeUpdateMs]);

  const effectiveWidth = videoDims.width > 0 ? videoDims.width : 1280;
  const effectiveHeight = videoDims.height > 0 ? videoDims.height : 720;
  const effectiveDuration = Math.max(1000, durationMs || fallbackDurationMs || 45000);

  const contentRect = useMemo(
    () => computeVideoContentRect(stageSize.width, stageSize.height, effectiveWidth, effectiveHeight),
    [stageSize.width, stageSize.height, effectiveWidth, effectiveHeight],
  );

  const togglePlayback = useCallback(() => {
    if (previewMode && !videoUrl) {
      setIsPlaying((prev) => !prev);
      return;
    }
    const video = videoRef.current;
    if (!video || !videoUrl) return;
    if (video.paused) {
      void video.play().catch(() => {
        setVideoError('Không phát được tệp video từ máy cục bộ.');
      });
    } else {
      video.pause();
    }
  }, [previewMode, videoUrl]);

  const stepMs = useCallback(
    (deltaMs: number) => {
      const next = Math.max(0, Math.min(effectiveDuration, currentTimeMs + deltaMs));
      const video = videoRef.current;
      if (video && videoUrl) {
        video.currentTime = next / 1000;
      }
      onTimeUpdateMs(Math.round(next));
    },
    [currentTimeMs, effectiveDuration, onTimeUpdateMs, videoUrl],
  );

  const cyclePreviewRate = () => {
    const idx = PREVIEW_RATES.indexOf(previewRate);
    setPreviewRate(PREVIEW_RATES[(idx + 1) % PREVIEW_RATES.length]);
  };

  const getRelativePoint = (e: React.PointerEvent<HTMLDivElement>) => {
    const el = stageRef.current;
    if (!el) return { x: 0, y: 0 };
    const rect = el.getBoundingClientRect();
    return {
      x: Math.max(contentRect.x, Math.min(contentRect.x + contentRect.w, e.clientX - rect.left)),
      y: Math.max(contentRect.y, Math.min(contentRect.y + contentRect.h, e.clientY - rect.top)),
    };
  };

  const handlePointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || contentRect.w <= 0 || contentRect.h <= 0) return;
    const pt = getRelativePoint(e);
    e.currentTarget.setPointerCapture(e.pointerId);
    setDragOrigin(pt);
    setDraftRect({ x: pt.x, y: pt.y, w: 0, h: 0 });
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragOrigin) return;
    const pt = getRelativePoint(e);
    setDraftRect(normalizeDragRect(dragOrigin.x, dragOrigin.y, pt.x, pt.y));
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!dragOrigin) return;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }
    if (draftRect && draftRect.w >= 10 && draftRect.h >= 10) {
      const nextBox = displayRectToVideoPixels(draftRect, contentRect, effectiveWidth, effectiveHeight, {
        mode: activeMode,
        label: MODE_META[activeMode].label,
      });
      if (nextBox) {
        onRoisChange([...rois, nextBox]);
      }
    }
    setDragOrigin(null);
    setDraftRect(null);
  };

  const removeRoi = (index: number) => {
    onRoisChange(rois.filter((_, idx) => idx !== index));
  };

  return (
    <div className="flex h-full min-h-0 flex-1 flex-col gap-2.5 rounded-2xl border border-slate-200/80 bg-white p-3 shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
      {/* Single-row top toolbar */}
      <div className="flex shrink-0 items-center justify-between gap-2">
        {/* Left Segmented Control */}
        <div className="inline-flex items-center rounded-xl bg-[#F1F5F9] p-1">
          {(
            [
              { id: 'source', label: 'Video gốc' },
              { id: 'inpainted', label: 'Đã che chữ' },
              { id: 'output', label: 'Bản xuất' },
            ] as { id: MediaPreviewKind; label: string }[]
          ).map((tab) => {
            const active = mediaKind === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => onMediaKindChange(tab.id)}
                className={`relative whitespace-nowrap rounded-lg px-2.5 py-1 text-xs font-medium transition-colors ${
                  active ? 'text-slate-900' : 'text-slate-500 hover:text-slate-800'
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="media-kind-pill"
                    transition={{ type: 'spring', stiffness: 480, damping: 36 }}
                    className="absolute inset-0 rounded-lg bg-white shadow-xs"
                  />
                )}
                <span className="relative z-10">{tab.label}</span>
              </button>
            );
          })}
        </div>

        {/* Right Drawing Tools + Conditional Save */}
        <div className="flex items-center gap-1.5">
          {(
            [
              { id: 'clean', label: 'Che chữ', icon: Layers },
              { id: 'ocr', label: 'Đọc OCR', icon: ScanText },
              { id: 'logo', label: 'Logo', icon: ImageIcon },
            ] as const
          ).map((tool) => {
            const Icon = tool.icon;
            const active = activeMode === tool.id;
            return (
              <button
                key={tool.id}
                type="button"
                onClick={() => setActiveMode(tool.id)}
                className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl border px-2.5 py-1.5 text-xs font-medium transition ${
                  active
                    ? MODE_META[tool.id].activeBtn
                    : 'border-slate-200/80 bg-white text-slate-600 hover:bg-slate-50'
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {tool.label}
              </button>
            );
          })}

          {roiDirty && (
            <button
              type="button"
              disabled={savingRois}
              onClick={onSaveRois}
              className="inline-flex items-center gap-1 whitespace-nowrap rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-medium text-white shadow-xs transition hover:bg-blue-700 disabled:opacity-50"
            >
              <Save className="h-3.5 w-3.5" />
              {savingRois ? 'Đang lưu...' : 'Lưu vùng vẽ'}
            </button>
          )}
        </div>
      </div>

      {/* Video Stage Backdrop (#EEF2F7 pad around clean cinema viewport) */}
      <div className="flex min-h-0 flex-1 items-center justify-center rounded-2xl bg-[#EEF2F7] p-2.5">
        <div
          ref={stageRef}
          className="relative flex h-full w-full items-center justify-center overflow-hidden rounded-xl bg-[#111318] shadow-[0_6px_24px_rgba(15,23,42,0.10)]"
        >
          {videoUrl ? (
            <video
              ref={videoRef}
              key={`${videoUrl}-${mediaKind}`}
              src={videoUrl}
              playsInline
              preload="metadata"
              onLoadedMetadata={(e) => {
                const v = e.currentTarget;
                if (v.videoWidth > 0 && v.videoHeight > 0) {
                  setVideoDims({ width: v.videoWidth, height: v.videoHeight });
                  onVideoDimensionsLoaded(v.videoWidth, v.videoHeight);
                }
                if (Number.isFinite(v.duration) && v.duration > 0) {
                  const ms = Math.round(v.duration * 1000);
                  setDurationMs(ms);
                  onDurationLoadedMs(ms);
                }
              }}
              onTimeUpdate={(e) => {
                onTimeUpdateMs(Math.round(e.currentTarget.currentTime * 1000));
              }}
              onPlay={() => setIsPlaying(true)}
              onPause={() => setIsPlaying(false)}
              onError={() => {
                setVideoError(
                  mediaKind === 'source'
                    ? 'Không phát được video nguồn.'
                    : 'Bản dựng này chưa được tạo — hãy chạy Pipeline trước.',
                );
              }}
              className="h-full w-full object-contain"
            />
          ) : previewMode ? (
            <div
              style={{
                position: 'absolute',
                left: contentRect.x,
                top: contentRect.y,
                width: contentRect.w,
                height: contentRect.h,
              }}
              className="overflow-hidden rounded-lg bg-gradient-to-br from-[#181B22] via-[#13161C] to-[#1D222D]"
            >
              <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_30%_25%,rgba(59,130,246,0.14),transparent_58%),radial-gradient(circle_at_75%_75%,rgba(16,185,129,0.08),transparent_52%)]" />
              <div className="pointer-events-none flex h-full flex-col items-center justify-center px-8 text-center">
                <div className="text-xs font-medium text-slate-300">
                  Khung xem trước video
                </div>
                <p className="mt-1 text-[11px] text-slate-400">
                  Kéo chuột trực tiếp trên khung hình để khoanh vùng Che chữ, Đọc OCR hoặc Logo
                </p>
              </div>

              {previewSubtitle && (
                <div className="pointer-events-none absolute inset-x-6 bottom-5 flex justify-center">
                  <span className="max-w-[90%] rounded-lg bg-black/75 px-3.5 py-1.5 text-center text-[13.5px] font-semibold text-white shadow-md">
                    {previewSubtitle}
                  </span>
                </div>
              )}
            </div>
          ) : (
            <div className="flex flex-col items-center justify-center gap-1.5 px-6 text-center">
              <div className="text-sm font-medium text-slate-200">Chưa có video nào được mở</div>
              <p className="max-w-xs text-xs text-slate-400">
                Chọn dự án ở thanh trên cùng hoặc tạo dự án mới để xem video và khoanh vùng ROI.
              </p>
            </div>
          )}

          {videoError && (
            <div className="pointer-events-none absolute inset-x-4 top-3 flex justify-center">
              <div className="rounded-xl bg-black/80 px-3 py-1.5 text-xs text-amber-200 backdrop-blur-xs">
                {videoError}
              </div>
            </div>
          )}

          {/* Subtle Interactive ROI Overlay with inline corner delete buttons */}
          {(videoUrl || previewMode) && contentRect.w > 0 && contentRect.h > 0 && (
            <div
              onPointerDown={handlePointerDown}
              onPointerMove={handlePointerMove}
              onPointerUp={handlePointerUp}
              className="absolute inset-0 cursor-crosshair"
            >
              {rois.map((roi, idx) => {
                const display = videoPixelsToDisplayRect(
                  roi,
                  contentRect,
                  effectiveWidth,
                  effectiveHeight,
                );
                const meta = MODE_META[roi.mode];
                const tagBelow = display.y < contentRect.y + 24;
                return (
                  <div
                    key={`${roi.mode}-${roi.x}-${roi.y}-${idx}`}
                    style={{
                      left: display.x,
                      top: display.y,
                      width: display.w,
                      height: display.h,
                      borderColor: meta.stroke,
                      backgroundColor: meta.fill,
                    }}
                    className="pointer-events-none absolute rounded-sm border-[1.5px]"
                  >
                    <div
                      className={`pointer-events-auto absolute right-0 inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 text-[10.5px] font-medium shadow-xs ${
                        meta.tagBg
                      } ${tagBelow ? 'top-full mt-1' : 'bottom-full mb-1'}`}
                    >
                      <span className="whitespace-nowrap">{roi.label || meta.label}</span>
                      <button
                        type="button"
                        onPointerDown={(ev) => ev.stopPropagation()}
                        onClick={(ev) => {
                          ev.stopPropagation();
                          removeRoi(idx);
                        }}
                        title="Xóa vùng này"
                        aria-label={`Xóa vùng ${roi.label || meta.label}`}
                        className="rounded p-0.5 transition hover:bg-black/20"
                      >
                        <X className="h-2.5 w-2.5" />
                      </button>
                    </div>
                  </div>
                );
              })}

              {draftRect && draftRect.w > 1 && draftRect.h > 1 && (
                <div
                  style={{
                    left: draftRect.x,
                    top: draftRect.y,
                    width: draftRect.w,
                    height: draftRect.h,
                    borderColor: MODE_META[activeMode].stroke,
                    backgroundColor: MODE_META[activeMode].fill,
                  }}
                  className="pointer-events-none absolute rounded-sm border-[1.5px] border-dashed"
                />
              )}
            </div>
          )}
        </div>
      </div>

      {/* Clean Minimal Transport Controls (NO raw coordinate chips) */}
      <div className="flex shrink-0 items-center gap-2.5 px-1">
        <button
          type="button"
          onClick={togglePlayback}
          disabled={!videoUrl && !previewMode}
          title={isPlaying ? 'Tạm dừng' : 'Phát'}
          className="inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-full bg-[#111827] text-white shadow-xs transition hover:bg-slate-800 disabled:opacity-40"
        >
          {isPlaying ? <Pause className="h-3.5 w-3.5" /> : <Play className="ml-0.5 h-3.5 w-3.5" />}
        </button>

        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onClick={() => stepMs(-1000)}
            disabled={!videoUrl && !previewMode}
            title="Lùi 1 giây"
            className="inline-flex items-center gap-0.5 rounded-lg px-2 py-1 text-xs font-medium text-slate-600 transition hover:bg-slate-100 disabled:opacity-40"
          >
            <RotateCcw className="h-3.5 w-3.5" />
            1s
          </button>
          <button
            type="button"
            onClick={() => stepMs(1000)}
            disabled={!videoUrl && !previewMode}
            title="Tiến 1 giây"
            className="inline-flex items-center gap-0.5 rounded-lg px-2 py-1 text-xs font-medium text-slate-600 transition hover:bg-slate-100 disabled:opacity-40"
          >
            1s
            <RotateCw className="h-3.5 w-3.5" />
          </button>
        </div>

        {/* Smooth scrub slider */}
        <input
          type="range"
          min={0}
          max={effectiveDuration}
          step={100}
          disabled={!videoUrl && !previewMode}
          value={Math.min(effectiveDuration, currentTimeMs)}
          onChange={(e) => {
            const ms = Number(e.target.value);
            if (videoRef.current && videoUrl) {
              videoRef.current.currentTime = ms / 1000;
            }
            onTimeUpdateMs(ms);
          }}
          aria-label="Thanh tua video"
          className="h-1.5 min-w-0 flex-1 cursor-pointer appearance-none rounded-full bg-slate-200 accent-blue-600"
        />

        <span className="shrink-0 whitespace-nowrap font-mono text-[11.5px] tabular-nums text-slate-600">
          {formatCompactTime(currentTimeMs)}
          <span className="text-slate-400"> / {formatCompactTime(effectiveDuration)}</span>
        </span>

        <button
          type="button"
          onClick={cyclePreviewRate}
          title="Đổi tốc độ xem trước"
          className="shrink-0 rounded-lg border border-slate-200/80 bg-slate-50 px-2 py-1 font-mono text-[11px] font-medium tabular-nums text-slate-700 transition hover:bg-slate-100"
        >
          {previewRate.toFixed(previewRate % 1 === 0 ? 1 : 2)}x
        </button>
      </div>
    </div>
  );
};
