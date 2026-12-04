import React, { useMemo, useState } from 'react';
import {
  Activity,
  Pause,
  Play,
  Plus,
  RefreshCw,
  Trash2,
} from 'lucide-react';
import { motion } from 'motion/react';
import type { ProgressEvent, QueueSnapshotResponse } from '../types';

interface QueuePanelProps {
  selectedProjectId: string | null;
  queue: QueueSnapshotResponse | null;
  logs: ProgressEvent[];
  busy: boolean;
  onRefreshQueue: () => Promise<void>;
  onEnqueueCurrent: () => Promise<void>;
  onStartQueue: () => Promise<void>;
  onPauseQueue: () => Promise<void>;
  onDeleteJob: (jobId: string) => Promise<void>;
  onClearLogs: () => void;
}

type LogLevelFilter = 'all' | 'progress' | 'warning' | 'error';

function classifyLog(ev: ProgressEvent): 'progress' | 'warning' | 'error' {
  const s = `${ev.status} ${ev.event_type}`.toLowerCase();
  if (s.includes('fail') || s.includes('error')) return 'error';
  if (s.includes('warn') || s.includes('pause') || s.includes('waiting')) return 'warning';
  return 'progress';
}

const JOB_STATUS_BADGE: Record<string, { label: string; className: string }> = {
  done: {
    label: 'Hoàn tất',
    className: 'bg-emerald-50 text-emerald-700 border-emerald-200/70',
  },
  running: {
    label: 'Đang xử lý',
    className: 'bg-blue-50 text-blue-700 border-blue-200/70',
  },
  queued: {
    label: 'Đang chờ',
    className: 'bg-slate-100 text-slate-600 border-slate-200/80',
  },
  paused: {
    label: 'Tạm dừng',
    className: 'bg-amber-50 text-amber-700 border-amber-200/70',
  },
  failed: {
    label: 'Gặp lỗi',
    className: 'bg-rose-50 text-rose-700 border-rose-200/70',
  },
  cancelled: {
    label: 'Đã hủy',
    className: 'bg-slate-100 text-slate-500 border-slate-200/80',
  },
};

const STAGE_LABEL: Record<string, string> = {
  ingest: 'Nhập video',
  transcribe: 'Tách thoại',
  translate: 'Dịch AI',
  review: 'Chờ duyệt lời',
  separate: 'Tách nhạc nền',
  synthesize: 'Tạo giọng đọc',
  align: 'Khớp thời lượng',
  inpaint: 'Che phụ đề cũ',
  compose: 'Xuất thành phẩm',
};

export const QueuePanel: React.FC<QueuePanelProps> = ({
  selectedProjectId,
  queue,
  logs,
  busy,
  onRefreshQueue,
  onEnqueueCurrent,
  onStartQueue,
  onPauseQueue,
  onDeleteJob,
  onClearLogs,
}) => {
  const [logFilter, setLogFilter] = useState<LogLevelFilter>('all');

  const filteredLogs = useMemo(() => {
    if (logFilter === 'all') return logs;
    return logs.filter((ev) => classifyLog(ev) === logFilter);
  }, [logs, logFilter]);

  const jobs = queue?.jobs ?? [];

  return (
    <div className="h-full min-h-0 overflow-hidden p-4">
      <div className="mx-auto grid h-full min-h-0 max-w-6xl grid-cols-1 gap-4 lg:grid-cols-[1.15fr_1fr]">
        {/* Left Card: Batch Queue Table */}
        <div className="flex min-h-0 flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
          <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3.5">
            <div>
              <h2 className="text-[14px] font-semibold tracking-tight text-slate-900">
                Hàng chờ xử lý ({jobs.length})
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                {queue?.worker_paused
                  ? 'Tiến trình đang tạm dừng'
                  : queue?.worker_running
                    ? 'Đang tự động xử lý tuần tự từng dự án'
                    : 'Sẵn sàng nhận tác vụ mới'}
              </p>
            </div>

            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={busy || !selectedProjectId}
                onClick={onEnqueueCurrent}
                className="inline-flex items-center gap-1 whitespace-nowrap rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-medium text-white shadow-xs transition hover:bg-blue-700 disabled:opacity-45"
              >
                <Plus className="h-3.5 w-3.5" />
                Nạp dự án
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={onStartQueue}
                className="inline-flex items-center gap-1 whitespace-nowrap rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-45"
              >
                <Play className="h-3.5 w-3.5 text-emerald-600" />
                Chạy
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={onPauseQueue}
                className="inline-flex items-center gap-1 whitespace-nowrap rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-45"
              >
                <Pause className="h-3.5 w-3.5 text-amber-600" />
                Tạm dừng
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={onRefreshQueue}
                title="Làm mới hàng chờ"
                className="rounded-xl border border-slate-200 bg-white p-1.5 text-slate-500 transition hover:bg-slate-50 hover:text-slate-800"
              >
                <RefreshCw className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>

          <div className="min-h-0 flex-1 divide-y divide-slate-100 overflow-y-auto">
            {jobs.length === 0 ? (
              <div className="flex h-52 flex-col items-center justify-center px-6 text-center">
                <p className="text-sm font-medium text-slate-700">Hàng chờ đang trống</p>
                <p className="mt-1 text-xs text-slate-400">
                  Nhấn “Nạp dự án” hoặc “Chạy Pipeline” trên thanh công cụ để bắt đầu xử lý.
                </p>
              </div>
            ) : (
              jobs.map((job) => {
                const badge = JOB_STATUS_BADGE[job.status] ?? JOB_STATUS_BADGE.queued;
                const stageLabel = job.current_stage
                  ? STAGE_LABEL[job.current_stage] ?? job.current_stage
                  : 'Đang chuẩn bị';
                return (
                  <div key={job.id} className="space-y-2.5 px-4 py-3.5 transition hover:bg-[#F8FAFC]">
                    <div className="flex items-start justify-between gap-2">
                      <div className="min-w-0">
                        <div className="flex items-center gap-2">
                          <span className="truncate text-[13.5px] font-semibold text-slate-900">
                            {job.project_id}
                          </span>
                          <span
                            className={`rounded-full border px-2 py-0.5 text-[10.5px] font-medium ${badge.className}`}
                          >
                            {badge.label}
                          </span>
                        </div>
                        <div className="mt-0.5 text-xs text-slate-500">
                          Giai đoạn: <span className="font-medium text-slate-700">{stageLabel}</span>
                        </div>
                      </div>

                      <div className="flex shrink-0 items-center gap-2">
                        <span className="font-mono text-xs font-medium tabular-nums text-slate-600">
                          {Math.round(job.progress_percent)}%
                        </span>
                        <button
                          type="button"
                          onClick={() => onDeleteJob(job.id)}
                          title="Xóa tác vụ khỏi hàng chờ"
                          className="rounded-lg p-1.5 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    </div>

                    <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                      <div
                        className={`h-full rounded-full transition-all duration-300 ${
                          job.status === 'failed'
                            ? 'bg-rose-500'
                            : job.status === 'done'
                              ? 'bg-emerald-500'
                              : job.status === 'paused'
                                ? 'bg-amber-400'
                                : 'bg-blue-600'
                        }`}
                        style={{ width: `${Math.max(4, Math.min(100, job.progress_percent))}%` }}
                      />
                    </div>

                    {job.detail && <p className="text-xs text-slate-500">{job.detail}</p>}
                    {job.error && (
                      <p className="rounded-lg bg-rose-50 px-2.5 py-1.5 text-xs text-rose-700">
                        {job.error}
                      </p>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </div>

        {/* Right Card: Clean Light Activity Feed */}
        <div className="flex min-h-0 flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-slate-100 px-4 py-3.5">
            <div className="flex items-center gap-2">
              <Activity className="h-4 w-4 text-blue-600" />
              <h2 className="text-[14px] font-semibold tracking-tight text-slate-900">
                Nhật ký hoạt động
              </h2>
            </div>

            <div className="flex items-center gap-1.5">
              <div className="inline-flex items-center rounded-xl bg-[#F1F5F9] p-1">
                {(
                  [
                    { id: 'all', label: 'Tất cả' },
                    { id: 'progress', label: 'Tiến độ' },
                    { id: 'warning', label: 'Cảnh báo' },
                    { id: 'error', label: 'Lỗi' },
                  ] as { id: LogLevelFilter; label: string }[]
                ).map((lvl) => {
                  const active = logFilter === lvl.id;
                  return (
                    <button
                      key={lvl.id}
                      type="button"
                      onClick={() => setLogFilter(lvl.id)}
                      className={`relative whitespace-nowrap rounded-lg px-2 py-1 text-[11px] font-medium transition-colors ${
                        active ? 'text-slate-900' : 'text-slate-500 hover:text-slate-800'
                      }`}
                    >
                      {active && (
                        <motion.span
                          layoutId="queue-log-filter-pill"
                          transition={{ type: 'spring', stiffness: 480, damping: 36 }}
                          className="absolute inset-0 rounded-lg bg-white shadow-xs"
                        />
                      )}
                      <span className="relative z-10">{lvl.label}</span>
                    </button>
                  );
                })}
              </div>
              {logs.length > 0 && (
                <button
                  type="button"
                  onClick={onClearLogs}
                  className="ml-1 text-[11px] font-medium text-slate-400 transition hover:text-slate-700"
                >
                  Xóa
                </button>
              )}
            </div>
          </div>

          <div className="min-h-0 flex-1 divide-y divide-slate-100 overflow-y-auto">
            {filteredLogs.length === 0 ? (
              <div className="flex h-48 items-center justify-center px-6 text-center text-xs text-slate-400">
                Chưa có nhật ký sự kiện nào phù hợp bộ lọc.
              </div>
            ) : (
              filteredLogs.map((ev, idx) => {
                const level = classifyLog(ev);
                const pillStyle =
                  level === 'error'
                    ? 'bg-rose-50 text-rose-700 border-rose-200/70'
                    : level === 'warning'
                      ? 'bg-amber-50 text-amber-700 border-amber-200/70'
                      : 'bg-slate-100 text-slate-600 border-slate-200/80';
                const timeStr = ev.timestamp ? ev.timestamp.slice(11, 19) : '--:--:--';
                const stageText = ev.stage ? STAGE_LABEL[ev.stage] ?? ev.stage : 'Hệ thống';

                return (
                  <div key={`${ev.timestamp}-${idx}`} className="flex items-start gap-3 px-4 py-3">
                    <span className="mt-0.5 shrink-0 font-mono text-[11px] tabular-nums text-slate-400">
                      {timeStr}
                    </span>
                    <div className="min-w-0 flex-1 space-y-1">
                      <span
                        className={`inline-block rounded-full border px-2 py-0.5 text-[10.5px] font-medium ${pillStyle}`}
                      >
                        {stageText}
                      </span>
                      <p className="text-xs leading-relaxed text-slate-700">{ev.message}</p>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
