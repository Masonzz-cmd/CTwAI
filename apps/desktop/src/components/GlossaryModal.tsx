import { useEffect, useState } from 'react';
import { Plus, Save, Trash2, X } from 'lucide-react';
import { motion } from 'motion/react';
import type { GlossaryDocument } from '../types';

interface GlossaryModalProps {
  open: boolean;
  glossary: GlossaryDocument;
  onClose: () => void;
  onSave: (
    payload: Pick<GlossaryDocument, 'characters' | 'pronouns' | 'terms' | 'entries'>,
  ) => Promise<void>;
  saving: boolean;
}

interface PairRow {
  key: string;
  value: string;
}

function recordToRows(rec: Record<string, string>): PairRow[] {
  return Object.entries(rec).map(([key, value]) => ({ key, value }));
}

function rowsToRecord(rows: PairRow[]): Record<string, string> {
  const out: Record<string, string> = {};
  for (const row of rows) {
    const k = row.key.trim();
    const v = row.value.trim();
    if (k && v) {
      out[k] = v;
    }
  }
  return out;
}

export function GlossaryModal({ open, glossary, onClose, onSave, saving }: GlossaryModalProps) {
  const [characters, setCharacters] = useState<PairRow[]>([]);
  const [pronouns, setPronouns] = useState<PairRow[]>([]);
  const [terms, setTerms] = useState<PairRow[]>([]);

  useEffect(() => {
    if (open) {
      setCharacters(recordToRows(glossary.characters));
      setPronouns(recordToRows(glossary.pronouns));
      setTerms(recordToRows(glossary.terms));
    }
  }, [open, glossary]);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const handleSubmit = async () => {
    await onSave({
      characters: rowsToRecord(characters),
      pronouns: rowsToRecord(pronouns),
      terms: rowsToRecord(terms),
      entries: glossary.entries,
    });
  };

  const renderSection = (
    title: string,
    keyPlaceholder: string,
    valPlaceholder: string,
    rows: PairRow[],
    setRows: (next: PairRow[]) => void,
  ) => (
    <div className="space-y-2.5 border-b border-slate-100 pb-4 last:border-b-0 last:pb-0">
      <div className="flex items-center justify-between">
        <h3 className="text-[13px] font-semibold text-slate-800">{title}</h3>
        <button
          type="button"
          onClick={() => setRows([...rows, { key: '', value: '' }])}
          className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
        >
          <Plus className="h-3.5 w-3.5 text-blue-600" aria-hidden="true" />
          Thêm dòng
        </button>
      </div>
      {rows.length === 0 ? (
        <p className="text-xs text-slate-400">Chưa có mục nào.</p>
      ) : (
        <div className="space-y-2">
          {rows.map((row, idx) => (
            <div key={idx} className="flex items-center gap-2">
              <input
                type="text"
                value={row.key}
                placeholder={keyPlaceholder}
                aria-label={`${title} gốc ${idx + 1}`}
                onChange={(e) => {
                  const next = [...rows];
                  next[idx] = { ...row, key: e.target.value };
                  setRows(next);
                }}
                className="w-1/2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/15"
              />
              <input
                type="text"
                value={row.value}
                placeholder={valPlaceholder}
                aria-label={`${title} dịch ${idx + 1}`}
                onChange={(e) => {
                  const next = [...rows];
                  next[idx] = { ...row, value: e.target.value };
                  setRows(next);
                }}
                className="w-1/2 rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/15"
              />
              <button
                type="button"
                aria-label={`Xóa dòng ${title} ${idx + 1}`}
                onClick={() => setRows(rows.filter((_, i) => i !== idx))}
                className="rounded-lg p-1.5 text-slate-400 transition hover:bg-rose-50 hover:text-rose-600"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          ))}
        </div>
      )}
    </div>
  );

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="Chỉnh sửa Từ điển dự án"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-800/20 p-4 backdrop-blur-[3px]"
    >
      <motion.div
        initial={{ opacity: 0, scale: 0.96, y: 8 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        transition={{ type: 'spring', stiffness: 420, damping: 32 }}
        className="flex max-h-[85vh] w-full max-w-2xl flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_20px_50px_rgba(15,23,42,0.14)]"
      >
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Từ điển nhân vật &amp; thuật ngữ</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Giữ thống nhất tên nhân vật, xưng hô và thuật ngữ xuyên suốt kịch bản
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng hộp thoại từ điển"
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {renderSection(
            'Tên nhân vật',
            'Tên gốc (VD: Lâm Phong)',
            'Tên hiển thị tiếng Việt',
            characters,
            setCharacters,
          )}
          {renderSection(
            'Cách xưng hô',
            'Cặp nhân vật',
            'Xưng hô (VD: tôi / cô)',
            pronouns,
            setPronouns,
          )}
          {renderSection(
            'Thuật ngữ chuyên ngành',
            'Thuật ngữ gốc',
            'Bản dịch thống nhất',
            terms,
            setTerms,
          )}
        </div>

        <div className="flex items-center justify-end gap-2 border-t border-slate-100 bg-slate-50/70 px-5 py-3">
          <button
            type="button"
            onClick={onClose}
            className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
          >
            Hủy
          </button>
          <button
            type="button"
            onClick={handleSubmit}
            disabled={saving}
            className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-medium text-white shadow-xs transition hover:bg-blue-700 disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" aria-hidden="true" />
            {saving ? 'Đang lưu...' : 'Lưu từ điển'}
          </button>
        </div>
      </motion.div>
    </div>
  );
}
