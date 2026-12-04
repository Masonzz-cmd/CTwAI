import React, { useMemo, useRef, useState } from 'react';
import { Plus, Save, Scissors, X } from 'lucide-react';
import type { TimelineCut } from '../types';
import {
  addTimelineCut,
  computeKeptDurationMs,
  isTimeInCut,
  pixelToTimelineMs,
  removeTimelineCut,
  updateTimelineCutBounds,
} from '../utils/timeline';

interface TimelineCutsBarProps {
  durationMs: number;
  currentTimeMs: number;
  cuts: TimelineCut[];
  dirty: boolean;
  saving: boolean;
  onCutsChange: (nextCuts: TimelineCut[]) => void;
  onSaveCuts: () => Promise<void>;
  onSeekMs: (ms: number) => void;
}

type DragSession =
  | {
      kind: 'create';
      originX: number;
      originMs: number;
      currentMs: number;
      moved: boolean;
    }
  | {
      kind: 'resize-left' | 'resize-right';
      cutIndex: number;
      currentMs: number;
    };

function formatShortTime(ms: number): string {
  const safe = Math.max(0, Math.round(ms));
  const totalSec = Math.floor(safe / 1000);
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  const tenths = Math.floor((safe % 1000) / 100);
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${tenths}`;
}

export const TimelineCutsBar: React.FC<TimelineCutsBarProps> = ({
  durationMs,
  currentTimeMs,
  cuts,
  dirty,
  saving,
  onCutsChange,
  onSaveCuts,
  onSeekMs,
}) => {
  const trackRef = useRef<HTMLDivElement | null>(null);
  const [inMs, setInMs] = useState<number>(0);
  const [outMs, setOutMs] = useState<number>(3000);
  const [error, setError] = useState<string | null>(null);
  const [drag, setDrag] = useState<DragSession | null>(null);

  const safeDuration = Math.max(durationMs, 1000);
  const keptDurationMs = useMemo(
    () => computeKeptDurationMs(durationMs, cuts),
    [durationMs, cuts],
  );
  const insideCut = isTimeInCut(currentTimeMs, cuts);
  const playheadPct = Math.max(0, Math.min(100, (currentTimeMs / safeDuration) * 100));

  const handleTrackPointerDown = (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || !trackRef.current) return;
    const rect = trackRef.current.getBoundingClientRect();
    const ms = pixelToTimelineMs(e.clientX, rect.left, rect.width, safeDuration);
    e.currentTarget.setPointerCapture(e.pointerId);
    setDrag({
      kind: 'create',
      originX: e.clientX,
      originMs: ms,
      currentMs: ms,
      moved: false,
    });
  };

  const handleHandlePointerDown = (
    e: React.PointerEvent<HTMLDivElement>,
    cutIndex: number,
    edge: 'resize-left' | 'resize-right',
  ) => {
    e.stopPropagation();
    if (e.button !== 0 || !trackRef.current) return;
    const rect = trackRef.current.getBoundingClientRect();
    const ms = pixelToTimelineMs(e.clientX, rect.left, rect.width, safeDuration);
    e.currentTarget.setPointerCapture(e.pointerId);
    setDrag({ kind: edge, cutIndex, currentMs: ms });
  };

  const handleTrackPointerMove = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!drag || !trackRef.current) return;
    const rect = trackRef.current.getBoundingClientRect();
    const ms = pixelToTimelineMs(e.clientX, rect.left, rect.width, safeDuration);

    if (drag.kind === 'create') {
      const moved = drag.moved || Math.abs(e.clientX - drag.originX) > 6;
      setDrag({ ...drag, currentMs: ms, moved });
      if (moved) {
        setInMs(Math.min(drag.originMs, ms));
        setOutMs(Math.max(drag.originMs, ms));
      }
      return;
    }

    const target = cuts[drag.cutIndex];
    if (!target) return;
    setDrag({ ...drag, currentMs: ms });
    const nextStart =
      drag.kind === 'resize-left' ? Math.min(ms, target.end_ms - 200) : target.start_ms;
    const nextEnd =
      drag.kind === 'resize-right' ? Math.max(ms, target.start_ms + 200) : target.end_ms;
    const updated = updateTimelineCutBounds(cuts, drag.cutIndex, nextStart, nextEnd, safeDuration, {
      minLengthMs: 200,
      mergeOnCommit: false,
    });
    onCutsChange(updated);
  };

  const handleTrackPointerUp = (e: React.PointerEvent<HTMLDivElement>) => {
    if (!drag) return;
    if (e.currentTarget.hasPointerCapture(e.pointerId)) {
      e.currentTarget.releasePointerCapture(e.pointerId);
    }

    if (drag.kind === 'create') {
      if (!drag.moved) {
        onSeekMs(drag.originMs);
      } else {
        const start = Math.min(drag.originMs, drag.currentMs);
        const end = Math.max(drag.originMs, drag.currentMs);
        if (end - start >= 200) {
          const result = addTimelineCut(cuts, start, end, durationMs > 0 ? durationMs : undefined);
          if (result.error) {
            setError(result.error);
          } else {
            setError(null);
            onCutsChange(result.cuts);
          }
        }
      }
    } else {
      const target = cuts[drag.cutIndex];
      if (target) {
        const merged = updateTimelineCutBounds(
          cuts,
          drag.cutIndex,
          target.start_ms,
          target.end_ms,
          safeDuration,
          { minLengthMs: 200, mergeOnCommit: true },
        );
        onCutsChange(merged);
      }
    }
    setDrag(null);
  };

  const handleCutMarkedRange = () => {
    const start = Math.min(inMs, outMs);
    const end = Math.max(inMs, outMs);
    const result = addTimelineCut(cuts, start, end, durationMs > 0 ? durationMs : undefined);
    if (result.error) {
      setError('Vui lòng chọn điểm đầu và điểm cuối hợp lệ.');
      return;
    }
    setError(null);
    onCutsChange(result.cuts);
  };

  const draftBand =
    drag?.kind === 'create' && drag.moved
      ? {
          leftPct: (Math.min(drag.originMs, drag.currentMs) / safeDuration) * 100,
          widthPct: (Math.abs(drag.currentMs - drag.originMs) / safeDuration) * 100,
        }
      : null;

  return (
    <div className="shrink-0 rounded-2xl border border-slate-200/80 bg-white px-4 py-3 shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
      {/* Header row */}
      <div className="mb-2 flex items-center justify-between gap-2">
        <div className="flex min-w-0 items-center gap-2.5">
          <span className="inline-flex items-center gap-1.5 text-[13px] font-semibold tracking-tight text-slate-800">
            <Scissors className="h-3.5 w-3.5 text-rose-500" />
            Cắt đoạn video
          </span>
          <span className="truncate font-mono text-[11px] tabular-nums text-slate-400">
            Còn {formatShortTime(keptDurationMs)} / {formatShortTime(durationMs)}
          </span>
          {insideCut && (
            <span className="rounded-full border border-rose-200/70 bg-rose-50 px-2 py-0.5 text-[10.5px] font-medium text-rose-700">
              Đang trong đoạn cắt
            </span>
          )}
        </div>

        {dirty && (
          <button
            type="button"
            disabled={saving}
            onClick={onSaveCuts}
            className="inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded-xl bg-blue-600 px-3 py-1 text-xs font-medium text-white shadow-xs transition hover:bg-blue-700 disabled:opacity-50"
          >
            <Save className="h-3 w-3" />
            {saving ? 'Đang lưu...' : 'Lưu đoạn cắt'}
          </button>
        )}
      </div>

      {/* Clean 36px Light Timeline Track */}
      <div
        ref={trackRef}
        onPointerDown={handleTrackPointerDown}
        onPointerMove={handleTrackPointerMove}
        onPointerUp={handleTrackPointerUp}
        title="Kéo chuột trên thanh để cắt đoạn hoặc kéo 2 mép hồng để điều chỉnh"
        className="relative h-9 w-full cursor-crosshair select-none overflow-hidden rounded-lg bg-[#F1F5F9]"
      >
        {[0.25, 0.5, 0.75].map((ratio) => (
          <div
            key={ratio}
            style={{ left: `${ratio * 100}%` }}
            className="pointer-events-none absolute top-0 bottom-0 border-l border-slate-200/80"
          />
        ))}

        {/* Cut bands with smooth draggable handles */}
        {cuts.map((cut, idx) => {
          const leftPct = Math.max(0, Math.min(100, (cut.start_ms / safeDuration) * 100));
          const widthPct = Math.max(0.8, ((cut.end_ms - cut.start_ms) / safeDuration) * 100);
          return (
            <div
              key={`${cut.start_ms}-${cut.end_ms}-${idx}`}
              style={{ left: `${leftPct}%`, width: `${widthPct}%` }}
              className="group absolute inset-y-0 border-x-2 border-rose-500 bg-rose-500/20"
              title={`Đoạn cắt: ${formatShortTime(cut.start_ms)} – ${formatShortTime(cut.end_ms)}`}
            >
              <div
                onPointerDown={(e) => handleHandlePointerDown(e, idx, 'resize-left')}
                onPointerMove={handleTrackPointerMove}
                onPointerUp={handleTrackPointerUp}
                className="absolute -left-1.5 inset-y-0 z-20 w-3 cursor-ew-resize"
                title="Kéo để chỉnh điểm đầu"
              />
              <div
                onPointerDown={(e) => handleHandlePointerDown(e, idx, 'resize-right')}
                onPointerMove={handleTrackPointerMove}
                onPointerUp={handleTrackPointerUp}
                className="absolute -right-1.5 inset-y-0 z-20 w-3 cursor-ew-resize"
                title="Kéo để chỉnh điểm cuối"
              />
            </div>
          );
        })}

        {draftBand && (
          <div
            style={{ left: `${draftBand.leftPct}%`, width: `${draftBand.widthPct}%` }}
            className="pointer-events-none absolute inset-y-0 border-x-2 border-dashed border-blue-500 bg-blue-500/15"
          />
        )}

        {/* Playhead needle */}
        <div
          style={{ left: `${playheadPct}%` }}
          className="pointer-events-none absolute top-0 bottom-0 z-30 w-0.5 bg-blue-600"
        >
          <div className="h-2 w-2 -translate-x-[3px] rounded-full bg-blue-600 shadow-xs" />
        </div>
      </div>

      {/* Minimal Bottom Control Bar */}
      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2">
        <div className="flex shrink-0 items-center gap-1.5">
          <button
            type="button"
            onClick={() => setInMs(currentTimeMs)}
            className="whitespace-nowrap rounded-xl border border-slate-200/80 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
          >
            Điểm đầu{' '}
            <span className="ml-0.5 font-mono text-[11px] tabular-nums text-slate-400">
              {formatShortTime(inMs)}
            </span>
          </button>

          <button
            type="button"
            onClick={() => setOutMs(currentTimeMs)}
            className="whitespace-nowrap rounded-xl border border-slate-200/80 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
          >
            Điểm cuối{' '}
            <span className="ml-0.5 font-mono text-[11px] tabular-nums text-slate-400">
              {formatShortTime(outMs)}
            </span>
          </button>

          <button
            type="button"
            onClick={handleCutMarkedRange}
            className="inline-flex items-center gap-1 whitespace-nowrap rounded-xl border border-rose-200/80 bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-700 transition hover:bg-rose-100"
          >
            <Plus className="h-3.5 w-3.5" />
            Cắt đoạn
          </button>
        </div>

        {/* Removable Cut Pills */}
        <div className="flex min-w-0 flex-wrap items-center gap-1.5">
          {cuts.map((cut, idx) => (
            <div
              key={`pill-${cut.start_ms}-${idx}`}
              className="inline-flex shrink-0 items-center gap-1 rounded-full border border-rose-200/70 bg-rose-50 px-2.5 py-0.5 font-mono text-[11px] tabular-nums text-rose-700"
            >
              <button
                type="button"
                onClick={() => onSeekMs(cut.start_ms)}
                className="hover:underline"
              >
                {formatShortTime(cut.start_ms)} – {formatShortTime(cut.end_ms)}
              </button>
              <button
                type="button"
                onClick={() => onCutsChange(removeTimelineCut(cuts, idx))}
                aria-label={`Xóa đoạn cắt ${idx + 1}`}
                className="rounded-full p-0.5 transition hover:bg-rose-200/60"
              >
                <X className="h-3 w-3" />
              </button>
            </div>
          ))}
        </div>
      </div>

      {error && <p className="mt-1.5 text-[11px] text-rose-600">{error}</p>}
    </div>
  );
};
