import React, { useMemo, useState } from 'react';
import {
  BookOpen,
  Check,
  Play,
  Replace,
  Save,
  Search,
} from 'lucide-react';
import { motion } from 'motion/react';
import type { Segment } from '../types';
import { computeSegmentDurationStatus } from '../utils/assColor';
import { batchReplaceSegmentsText } from '../utils/timeline';

interface BilingualEditorProps {
  segments: Segment[];
  currentTimeMs: number;
  dirty: boolean;
  saving: boolean;
  approving: boolean;
  reviewApproved: boolean;
  onSegmentsChange: (nextSegments: Segment[]) => void;
  onSaveSegments: () => Promise<void>;
  onApproveAndContinue: () => Promise<void>;
  onOpenGlossary: () => void;
  onSeekMs: (ms: number) => void;
}

type SegmentFilter = 'all' | 'needs_rewrite' | 'overflow_unresolved' | 'edited';

function formatScriptTime(ms: number): string {
  const safe = Math.max(0, Math.round(ms));
  const totalSec = Math.floor(safe / 1000);
  const mins = Math.floor(totalSec / 60);
  const secs = totalSec % 60;
  const tenths = Math.floor((safe % 1000) / 100);
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}.${tenths}`;
}

export const BilingualEditor: React.FC<BilingualEditorProps> = ({
  segments,
  currentTimeMs,
  dirty,
  saving,
  approving,
  reviewApproved,
  onSegmentsChange,
  onSaveSegments,
  onApproveAndContinue,
  onOpenGlossary,
  onSeekMs,
}) => {
  const [filter, setFilter] = useState<SegmentFilter>('all');
  const [searchText, setSearchText] = useState('');
  const [showReplace, setShowReplace] = useState(false);
  const [findQuery, setFindQuery] = useState('');
  const [replaceQuery, setReplaceQuery] = useState('');
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [replaceFeedback, setReplaceFeedback] = useState<string | null>(null);

  const stats = useMemo(() => {
    let rewrite = 0;
    let overflow = 0;
    for (const seg of segments) {
      const status = computeSegmentDurationStatus(seg);
      if (status === 'needs_rewrite') rewrite += 1;
      else if (status === 'overflow_unresolved') overflow += 1;
    }
    return { total: segments.length, rewrite, overflow };
  }, [segments]);

  const filteredSegments = useMemo(() => {
    const q = searchText.trim().toLowerCase();
    return segments.filter((seg) => {
      const status = computeSegmentDurationStatus(seg);
      if (filter === 'needs_rewrite' && status !== 'needs_rewrite') return false;
      if (filter === 'overflow_unresolved' && status !== 'overflow_unresolved') return false;
      if (filter === 'edited' && !seg.flags.includes('manual_edited')) return false;
      if (q) {
        return (
          seg.src.toLowerCase().includes(q) ||
          seg.tgt.toLowerCase().includes(q) ||
          String(seg.id).includes(q)
        );
      }
      return true;
    });
  }, [segments, filter, searchText]);

  const handleTextChange = (segmentId: number, nextTgt: string) => {
    onSegmentsChange(
      segments.map((seg) => {
        if (seg.id !== segmentId) return seg;
        const nextFlags = seg.flags.includes('manual_edited')
          ? seg.flags
          : [...seg.flags, 'manual_edited' as const];
        return { ...seg, tgt: nextTgt, flags: nextFlags };
      }),
    );
  };

  const handleBatchReplace = () => {
    if (!findQuery) return;
    const result = batchReplaceSegmentsText(segments, findQuery, replaceQuery, caseSensitive);
    if (result.replacedOccurrences > 0) {
      onSegmentsChange(result.segments);
      setReplaceFeedback(
        `Đã thay ${result.replacedOccurrences} vị trí trên ${result.modifiedRows} câu thoại.`,
      );
    } else {
      setReplaceFeedback(`Không tìm thấy "${findQuery}" trong bản dịch.`);
    }
  };

  const issuesSummary = [
    `${stats.total} câu`,
    stats.rewrite > 0 ? `${stats.rewrite} cần rút gọn` : null,
    stats.overflow > 0 ? `${stats.overflow} tràn giờ` : null,
  ]
    .filter(Boolean)
    .join(' · ');

  return (
    <aside className="flex h-full w-[410px] shrink-0 flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
      {/* Header */}
      <div className="shrink-0 space-y-2.5 border-b border-slate-100 px-4 pb-3 pt-3.5">
        <div className="space-y-1">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-[13px] font-semibold tracking-tight text-[#1E293B]">
              Kịch bản &amp; Duyệt lời
            </h2>

            <div className="flex shrink-0 items-center gap-1">
              <button
                type="button"
                onClick={() => {
                  setShowReplace((v) => !v);
                  setReplaceFeedback(null);
                }}
                title="Tìm & Thay thế hàng loạt"
                className={`inline-flex items-center gap-1 rounded-xl px-2 py-1 text-xs font-medium transition ${
                  showReplace
                    ? 'bg-blue-50 text-blue-600'
                    : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                <Replace className="h-3.5 w-3.5" />
                Tìm &amp; Thay
              </button>
              <button
                type="button"
                onClick={onOpenGlossary}
                title="Từ điển nhân vật & thuật ngữ"
                className="inline-flex items-center gap-1 rounded-xl px-2 py-1 text-xs font-medium text-slate-600 transition hover:bg-slate-100"
              >
                <BookOpen className="h-3.5 w-3.5" />
                Từ điển
              </button>
            </div>
          </div>
          <p className="truncate text-[11.5px] text-slate-400">{issuesSummary}</p>
        </div>

        {/* Borderless Search Input */}
        <div className="relative">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder="Tìm nhanh câu thoại gốc hoặc bản dịch..."
            className="w-full rounded-xl bg-[#F1F5F9] py-2 pl-8 pr-3 text-xs text-slate-900 placeholder:text-slate-400 focus:bg-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
          />
        </div>

        {/* Light Sliding Segmented Filter Control */}
        <div className="grid grid-cols-4 rounded-xl bg-[#F1F5F9] p-1">
          {(
            [
              { id: 'all', label: 'Tất cả' },
              { id: 'needs_rewrite', label: 'Cần rút gọn' },
              { id: 'overflow_unresolved', label: 'Tràn giờ' },
              { id: 'edited', label: 'Đã sửa' },
            ] as { id: SegmentFilter; label: string }[]
          ).map((pill) => {
            const active = filter === pill.id;
            return (
              <button
                key={pill.id}
                type="button"
                onClick={() => setFilter(pill.id)}
                className={`relative whitespace-nowrap rounded-lg py-1 text-[11.5px] font-medium transition-colors ${
                  active ? 'text-slate-900' : 'text-slate-500 hover:text-slate-800'
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="script-filter-pill"
                    transition={{ type: 'spring', stiffness: 480, damping: 36 }}
                    className="absolute inset-0 rounded-lg bg-white shadow-xs"
                  />
                )}
                <span className="relative z-10">{pill.label}</span>
              </button>
            );
          })}
        </div>

        {/* Collapsible Find & Replace Bar */}
        {showReplace && (
          <div className="space-y-2 rounded-xl border border-slate-200/80 bg-[#F8FAFC] p-2.5">
            <div className="grid grid-cols-2 gap-1.5">
              <input
                type="text"
                value={findQuery}
                onChange={(e) => setFindQuery(e.target.value)}
                placeholder="Từ cần tìm..."
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:outline-none"
              />
              <input
                type="text"
                value={replaceQuery}
                onChange={(e) => setReplaceQuery(e.target.value)}
                placeholder="Thay thế bằng..."
                className="rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:outline-none"
              />
            </div>
            <div className="flex items-center justify-between gap-2">
              <label className="flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-500">
                <input
                  type="checkbox"
                  checked={caseSensitive}
                  onChange={(e) => setCaseSensitive(e.target.checked)}
                  className="h-3.5 w-3.5 rounded accent-blue-600"
                />
                Phân biệt Hoa/thường
              </label>
              <button
                type="button"
                disabled={!findQuery}
                onClick={handleBatchReplace}
                className="whitespace-nowrap rounded-lg bg-blue-600 px-3 py-1 text-[11.5px] font-medium text-white transition hover:bg-blue-700 disabled:opacity-45"
              >
                Thay thế tất cả
              </button>
            </div>
            {replaceFeedback && <p className="text-[11px] text-blue-600">{replaceFeedback}</p>}
          </div>
        )}
      </div>

      {/* Descript-style Clean Script List (NO heavy boxes) */}
      <div className="min-h-0 flex-1 divide-y divide-slate-100 overflow-y-auto">
        {filteredSegments.length === 0 ? (
          <div className="flex h-44 items-center justify-center px-6 text-center text-xs text-slate-400">
            {segments.length === 0
              ? 'Chưa có câu thoại nào trong kịch bản.'
              : 'Không có câu thoại nào khớp bộ lọc hiện tại.'}
          </div>
        ) : (
          filteredSegments.map((seg) => {
            const status = computeSegmentDurationStatus(seg);
            const isActive = currentTimeMs >= seg.start_ms && currentTimeMs <= seg.end_ms;

            return (
              <div
                key={seg.id}
                className={`relative px-4 py-3.5 transition-colors ${
                  isActive ? 'bg-blue-50/55' : 'hover:bg-[#F8FAFC]'
                }`}
              >
                {/* Line 1: Index + compact timecode + pastel status badge */}
                <div className="mb-1.5 flex items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span
                      className={`font-mono text-[11px] font-semibold tabular-nums ${
                        isActive ? 'text-blue-600' : 'text-slate-400'
                      }`}
                    >
                      #{seg.id}
                    </span>
                    <button
                      type="button"
                      onClick={() => onSeekMs(seg.start_ms)}
                      className="font-mono text-[11px] tabular-nums text-[#94A3B8] transition hover:text-blue-600"
                      title="Nhảy đến mốc thời gian này"
                    >
                      {formatScriptTime(seg.start_ms)} – {formatScriptTime(seg.end_ms)}
                    </button>
                  </div>

                  {status === 'overflow_unresolved' ? (
                    <span className="rounded-full border border-rose-200/70 bg-rose-50 px-2 py-0.5 text-[10.5px] font-medium text-rose-700">
                      Tràn +{(seg.overflow_ms / 1000).toFixed(1)}s
                    </span>
                  ) : status === 'needs_rewrite' ? (
                    <span className="rounded-full border border-amber-200/70 bg-amber-50 px-2 py-0.5 text-[10.5px] font-medium text-amber-700">
                      Cần rút gọn
                    </span>
                  ) : (
                    <span className="rounded-full border border-emerald-200/70 bg-emerald-50 px-2 py-0.5 text-[10.5px] font-medium text-emerald-700">
                      Khớp
                    </span>
                  )}
                </div>

                {/* Line 2: Subtle source sentence */}
                <p className="mb-1 text-[12px] leading-relaxed text-[#64748B]">{seg.src}</p>

                {/* Line 3: Borderless Descript-style Vietnamese textarea */}
                <textarea
                  rows={Math.max(2, Math.ceil(seg.tgt.length / 46))}
                  value={seg.tgt}
                  disabled={seg.locked}
                  onChange={(e) => handleTextChange(seg.id, e.target.value)}
                  className="-mx-2 w-[calc(100%+16px)] resize-none rounded-xl border border-transparent bg-transparent px-2 py-1 text-[14px] font-normal leading-relaxed text-[#0F172A] transition focus:border-blue-400 focus:bg-[#F8FAFC] focus:outline-none focus:ring-2 focus:ring-blue-500/20"
                />
              </div>
            );
          })
        )}
      </div>

      {/* Sticky Bottom Footer */}
      <div className="flex shrink-0 items-center justify-between gap-2 rounded-b-2xl border-t border-slate-100 bg-slate-50/60 px-4 py-3">
        {dirty ? (
          <button
            type="button"
            disabled={saving || segments.length === 0}
            onClick={onSaveSegments}
            className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-45"
          >
            <Save className="h-3.5 w-3.5 text-blue-600" />
            {saving ? 'Đang lưu...' : 'Lưu chỉnh sửa'}
          </button>
        ) : (
          <span className="inline-flex items-center gap-1 text-xs text-slate-400">
            <Check className="h-3.5 w-3.5 text-emerald-500" />
            Đã đồng bộ kịch bản
          </span>
        )}

        <button
          type="button"
          disabled={approving || segments.length === 0}
          onClick={onApproveAndContinue}
          className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl bg-emerald-600 px-4 py-2 text-xs font-medium text-white shadow-xs transition hover:bg-emerald-700 disabled:opacity-45"
        >
          <Play className="h-3.5 w-3.5 fill-current" />
          {approving
            ? 'Đang gửi duyệt...'
            : reviewApproved
              ? 'Đã duyệt · Tiếp tục'
              : 'Duyệt & Tiếp tục'}
        </button>
      </div>
    </aside>
  );
};
