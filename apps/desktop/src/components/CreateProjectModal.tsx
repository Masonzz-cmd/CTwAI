import React, { useEffect, useState } from 'react';
import { FolderOpen, Plus, X } from 'lucide-react';
import { motion } from 'motion/react';
import { pickNativeFile } from '../services/api';
import type {
  CreateProjectPayload,
  ExtractMode,
  PipelineMode,
  ProfileName,
  RecapPov,
} from '../types';

interface CreateProjectModalProps {
  open: boolean;
  creating: boolean;
  onClose: () => void;
  onCreate: (payload: CreateProjectPayload) => Promise<void>;
}

const LANGUAGES = [
  { code: 'zh', label: 'Tiếng Trung' },
  { code: 'en', label: 'Tiếng Anh' },
  { code: 'ja', label: 'Tiếng Nhật' },
  { code: 'ko', label: 'Tiếng Hàn' },
  { code: 'vi', label: 'Tiếng Việt' },
  { code: 'auto', label: 'Tự nhận diện' },
];

const TARGET_LANGUAGES = [
  { code: 'vi', label: 'Tiếng Việt' },
  { code: 'en', label: 'Tiếng Anh' },
  { code: 'zh', label: 'Tiếng Trung' },
  { code: 'ja', label: 'Tiếng Nhật' },
  { code: 'ko', label: 'Tiếng Hàn' },
];

function slugifyProjectId(input: string): string {
  const base = input
    .replace(/\.[^.]+$/, '')
    .normalize('NFD')
    .replace(/[\u0300-\u036f]/g, '')
    .toLowerCase()
    .replace(/[^a-z0-9_-]+/g, '_')
    .replace(/^_+|_+$/g, '')
    .slice(0, 40);
  return base || `proj_${Date.now().toString().slice(-5)}`;
}

export const CreateProjectModal: React.FC<CreateProjectModalProps> = ({
  open,
  creating,
  onClose,
  onCreate,
}) => {
  const [projectId, setProjectId] = useState('');
  const [name, setName] = useState('');
  const [sourceVideo, setSourceVideo] = useState('');
  const [srtPath, setSrtPath] = useState('');
  const [profile, setProfile] = useState<ProfileName>('balanced');
  const [sourceLang, setSourceLang] = useState('zh');
  const [targetLang, setTargetLang] = useState('vi');
  const [extractMode, setExtractMode] = useState<ExtractMode>('asr');
  const [pipelineMode, setPipelineMode] = useState<PipelineMode>('translate');
  const [recapPov, setRecapPov] = useState<RecapPov>('third_person');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [open, onClose]);

  if (!open) return null;

  const handleBrowseVideo = async () => {
    const picked = await pickNativeFile('video');
    if (picked) {
      setSourceVideo(picked);
      const filename = picked.split(/[\\/]/).pop() ?? '';
      if (!projectId.trim() && filename) {
        setProjectId(slugifyProjectId(filename));
      }
      if (!name.trim() && filename) {
        setName(filename.replace(/\.[^.]+$/, ''));
      }
    }
  };

  const handleBrowseSrt = async () => {
    const picked = await pickNativeFile('srt');
    if (picked) setSrtPath(picked);
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    const cleanId = projectId.trim() || slugifyProjectId(name || sourceVideo || 'du_an');
    if (!/^[a-zA-Z0-9_-]{2,64}$/.test(cleanId)) {
      setError('Mã thư mục dự án chỉ gồm chữ không dấu, số, gạch dưới hoặc gạch ngang.');
      return;
    }
    if (!sourceVideo.trim()) {
      setError('Vui lòng chọn hoặc nhập đường dẫn tệp video nguồn.');
      return;
    }
    if (extractMode === 'srt' && !srtPath.trim()) {
      setError('Vui lòng chọn tệp phụ đề SRT khi dùng chế độ nhập sẵn.');
      return;
    }

    try {
      await onCreate({
        project_id: cleanId,
        name: name.trim() || cleanId,
        source_video: sourceVideo.trim(),
        profile,
        source_lang: sourceLang,
        target_lang: targetLang,
        extract_mode: extractMode,
        srt_path: extractMode === 'srt' ? srtPath.trim() : null,
        pipeline_mode: pipelineMode,
        recap_pov: recapPov,
      });
      setProjectId('');
      setName('');
      setSourceVideo('');
      setSrtPath('');
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Không thể tạo dự án mới.');
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-800/20 p-4 backdrop-blur-[3px]"
      role="dialog"
      aria-modal="true"
      aria-label="Tạo dự án mới"
    >
      <motion.div
        initial={{ opacity: 0, scale: 0.96, y: 8 }}
        animate={{ opacity: 1, scale: 1, y: 0 }}
        transition={{ type: 'spring', stiffness: 420, damping: 32 }}
        className="w-full max-w-lg overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_20px_50px_rgba(15,23,42,0.14)]"
      >
        <div className="flex items-center justify-between border-b border-slate-100 px-5 py-4">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">Tạo dự án mới</h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Chọn video nguồn và cài đặt dịch lồng tiếng ban đầu
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Đóng"
            className="rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="space-y-4 p-5">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-700">
              Tệp video nguồn <span className="text-rose-500">*</span>
            </label>
            <div className="flex gap-2">
              <input
                type="text"
                value={sourceVideo}
                onChange={(e) => setSourceVideo(e.target.value)}
                placeholder="D:\Videos\tap_01_1080p.mp4"
                className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/15"
              />
              <button
                type="button"
                onClick={handleBrowseVideo}
                className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
              >
                <FolderOpen className="h-3.5 w-3.5 text-blue-600" />
                Chọn Video
              </button>
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Tên dự án</label>
              <input
                type="text"
                value={name}
                onChange={(e) => {
                  const val = e.target.value;
                  setName(val);
                  if (!projectId) setProjectId(slugifyProjectId(val));
                }}
                placeholder="VD: Cyber Courier Tập 05"
                className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/15"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Mã thư mục</label>
              <input
                type="text"
                value={projectId}
                onChange={(e) => setProjectId(e.target.value)}
                placeholder="cyber_courier_ep05"
                className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/15"
              />
            </div>
          </div>

          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Nguồn lời thoại</label>
              <select
                value={extractMode}
                onChange={(e) => setExtractMode(e.target.value as ExtractMode)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-400 focus:outline-none"
              >
                <option value="asr">Nghe giọng nói tự động</option>
                <option value="ocr">Đọc phụ đề cứng trên hình</option>
                <option value="srt">Nhập sẵn tệp SRT</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">
                Phong cách biên tập
              </label>
              <select
                value={pipelineMode}
                onChange={(e) => setPipelineMode(e.target.value as PipelineMode)}
                className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-400 focus:outline-none"
              >
                <option value="translate">Dịch &amp; Lồng tiếng chuẩn</option>
                <option value="recap">Tóm tắt phim (Recap)</option>
                <option value="reaction">Bình luận (Reaction)</option>
              </select>
            </div>
          </div>

          {extractMode === 'srt' && (
            <div className="flex gap-2">
              <input
                type="text"
                value={srtPath}
                onChange={(e) => setSrtPath(e.target.value)}
                placeholder="Đường dẫn tệp .srt..."
                className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 focus:border-blue-400 focus:bg-white focus:outline-none"
              />
              <button
                type="button"
                onClick={handleBrowseSrt}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <FolderOpen className="h-3.5 w-3.5 text-amber-500" />
                Chọn SRT
              </button>
            </div>
          )}

          {pipelineMode === 'recap' && (
            <div className="grid grid-cols-2 gap-2">
              {(
                [
                  { id: 'third_person', label: 'Ngôi thứ ba (Dẫn chuyện)' },
                  { id: 'first_person', label: 'Ngôi thứ nhất (Nhập vai)' },
                ] as const
              ).map((opt) => (
                <button
                  key={opt.id}
                  type="button"
                  onClick={() => setRecapPov(opt.id)}
                  className={`rounded-xl border px-3 py-2 text-left text-xs font-medium transition ${
                    recapPov === opt.id
                      ? 'border-blue-500 bg-blue-50 text-blue-700'
                      : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50'
                  }`}
                >
                  {opt.label}
                </button>
              ))}
            </div>
          )}

          <div className="grid grid-cols-3 gap-2.5">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Ngôn ngữ gốc</label>
              <select
                value={sourceLang}
                onChange={(e) => setSourceLang(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-800 focus:border-blue-400 focus:outline-none"
              >
                {LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Dịch sang</label>
              <select
                value={targetLang}
                onChange={(e) => setTargetLang(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-800 focus:border-blue-400 focus:outline-none"
              >
                {TARGET_LANGUAGES.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-700">Cấu hình máy</label>
              <select
                value={profile}
                onChange={(e) => setProfile(e.target.value as ProfileName)}
                className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-2 text-xs text-slate-800 focus:border-blue-400 focus:outline-none"
              >
                <option value="light">Nhẹ (CPU / 4GB)</option>
                <option value="balanced">Cân bằng (6–8GB)</option>
                <option value="power">Mạnh (12GB+)</option>
              </select>
            </div>
          </div>

          {error && (
            <p className="rounded-xl border border-rose-200/80 bg-rose-50 px-3 py-2 text-xs text-rose-700">
              {error}
            </p>
          )}

          <div className="flex items-center justify-end gap-2 border-t border-slate-100 pt-3.5">
            <button
              type="button"
              onClick={onClose}
              className="rounded-xl border border-slate-200 bg-white px-4 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
            >
              Hủy
            </button>
            <button
              type="submit"
              disabled={creating}
              className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl bg-blue-600 px-4 py-2 text-xs font-medium text-white shadow-xs transition hover:bg-blue-700 disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
              {creating ? 'Đang khởi tạo...' : 'Tạo dự án'}
            </button>
          </div>
        </form>
      </motion.div>
    </div>
  );
};
