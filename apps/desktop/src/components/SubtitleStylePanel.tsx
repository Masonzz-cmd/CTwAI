import React, { useMemo, useState } from 'react';
import { FolderOpen, Play, Save, Sparkles } from 'lucide-react';
import { pickNativeFile } from '../services/api';
import type { ComposeSettings } from '../types';
import { hexRgbToAss } from '../utils/assColor';

interface SubtitleStylePanelProps {
  settings: ComposeSettings;
  sampleLine: string;
  dirty: boolean;
  saving: boolean;
  exporting: boolean;
  onChange: (next: ComposeSettings) => void;
  onSaveStyle: () => Promise<void>;
  onReExport: () => Promise<void>;
}

const FONT_FAMILIES = [
  'Be Vietnam Pro',
  'Roboto',
  'Arial',
  'Noto Sans',
  'Montserrat',
  'Segoe UI',
];

export const SubtitleStylePanel: React.FC<SubtitleStylePanelProps> = ({
  settings,
  sampleLine,
  dirty,
  saving,
  exporting,
  onChange,
  onSaveStyle,
  onReExport,
}) => {
  const [customPreviewText, setCustomPreviewText] = useState('');

  const update = <K extends keyof ComposeSettings>(key: K, value: ComposeSettings[K]) => {
    onChange({ ...settings, [key]: value });
  };

  const assPrimary = useMemo(
    () => hexRgbToAss(settings.primary_hex, settings.opacity),
    [settings.primary_hex, settings.opacity],
  );
  const assOutline = useMemo(
    () => hexRgbToAss(settings.neon ? settings.neon_hex : settings.outline_hex, 1),
    [settings.neon, settings.neon_hex, settings.outline_hex],
  );
  const assBack = useMemo(() => hexRgbToAss(settings.back_hex, 0.5), [settings.back_hex]);

  const displayedSample =
    customPreviewText.trim() ||
    sampleLine ||
    'Lâm Phong, tuyến phong tỏa khu Ba chỉ còn 30 giây nữa sẽ đóng!';

  const handlePickLogo = async () => {
    const picked = await pickNativeFile('logo');
    if (picked) {
      update('logo_path', picked);
    }
  };

  return (
    <div className="h-full min-h-0 overflow-hidden p-4">
      <div className="mx-auto grid h-full min-h-0 max-w-6xl grid-cols-1 gap-4 lg:grid-cols-[1.25fr_1fr]">
        {/* Left: Live WYSIWYG Preview Card */}
        <div className="flex min-h-0 flex-col rounded-2xl border border-slate-200/80 bg-white p-4 shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
          <div className="mb-3 flex items-center justify-between">
            <div>
              <h2 className="text-[14px] font-semibold tracking-tight text-slate-900">
                Xem trước phụ đề &amp; thương hiệu
              </h2>
              <p className="mt-0.5 text-xs text-slate-500">
                Hiển thị trực quan cỡ chữ, màu viền, bóng đổ và vị trí lề đáy
              </p>
            </div>
            <span
              className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                settings.burn_subtitles
                  ? 'border-emerald-200/70 bg-emerald-50 text-emerald-700'
                  : 'border-slate-200 bg-slate-100 text-slate-500'
              }`}
            >
              {settings.burn_subtitles ? 'Đang bật phụ đề' : 'Đang tắt phụ đề'}
            </span>
          </div>

          <div className="flex min-h-0 flex-1 items-center justify-center rounded-2xl bg-[#EEF2F7] p-3">
            <div className="relative aspect-video w-full max-w-2xl overflow-hidden rounded-xl bg-[#111318] shadow-[0_8px_28px_rgba(15,23,42,0.12)]">
              <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle_at_30%_25%,rgba(59,130,246,0.16),transparent_58%),radial-gradient(circle_at_75%_75%,rgba(16,185,129,0.09),transparent_52%)]" />

              {settings.logo_path && (
                <div className="absolute right-4 top-4 rounded-lg border border-white/15 bg-white/10 px-2.5 py-1 text-[11px] font-medium text-white/85 backdrop-blur-xs">
                  Logo thương hiệu
                </div>
              )}

              {settings.burn_subtitles ? (
                <div
                  className="absolute inset-x-6 flex justify-center text-center"
                  style={{
                    bottom: `${Math.min(96, Math.max(12, Math.round(settings.margin_v * 0.52)))}px`,
                  }}
                >
                  <span
                    style={{
                      fontFamily: `"${settings.font_name}", sans-serif`,
                      fontSize: `${Math.max(14, Math.min(34, Math.round(settings.font_size * 0.5)))}px`,
                      color: settings.primary_hex,
                      opacity: settings.opacity,
                      WebkitTextStroke: `1px ${settings.neon ? settings.neon_hex : settings.outline_hex}`,
                      textShadow: settings.neon
                        ? `0 0 12px ${settings.neon_hex}, 0 0 22px ${settings.neon_hex}`
                        : `0 2px 6px ${settings.back_hex}`,
                      fontWeight: 700,
                      lineHeight: 1.3,
                    }}
                  >
                    {displayedSample}
                  </span>
                </div>
              ) : (
                <div className="flex h-full items-center justify-center text-xs text-slate-400">
                  Phụ đề đang được tắt — video xuất ra sẽ không gắn chữ trên khung hình
                </div>
              )}
            </div>
          </div>

          <div className="mt-3">
            <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
              Câu mẫu để thử xuống dòng
            </label>
            <input
              type="text"
              value={customPreviewText}
              onChange={(e) => setCustomPreviewText(e.target.value)}
              placeholder={displayedSample}
              className="w-full rounded-xl bg-[#F1F5F9] px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:bg-slate-100 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
            />
          </div>
        </div>

        {/* Right: Style Controls Card */}
        <div className="flex min-h-0 flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
          <div className="border-b border-slate-100 px-4 py-3.5">
            <h3 className="text-[13px] font-semibold tracking-tight text-slate-800">
              Kiểu chữ &amp; Nhận diện kênh
            </h3>
          </div>

          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-4">
            {/* Fluent switches */}
            <div className="space-y-2.5 rounded-xl bg-[#F8FAFC] p-3">
              <button
                type="button"
                role="switch"
                aria-checked={settings.burn_subtitles}
                onClick={() => update('burn_subtitles', !settings.burn_subtitles)}
                className="flex w-full items-center justify-between text-left"
              >
                <span className="text-xs font-medium text-slate-700">
                  Hiển thị phụ đề trực tiếp trên video
                </span>
                <span
                  className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors ${
                    settings.burn_subtitles ? 'bg-blue-600' : 'bg-slate-200'
                  }`}
                >
                  <span
                    className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow-xs transition-transform ${
                      settings.burn_subtitles ? 'translate-x-[18px]' : 'translate-x-[3px]'
                    }`}
                  />
                </span>
              </button>

              <button
                type="button"
                role="switch"
                aria-checked={settings.neon}
                onClick={() => update('neon', !settings.neon)}
                className="flex w-full items-center justify-between text-left"
              >
                <span className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-700">
                  <Sparkles className="h-3.5 w-3.5 text-blue-500" />
                  Hiệu ứng viền phát sáng
                </span>
                <span
                  className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors ${
                    settings.neon ? 'bg-blue-600' : 'bg-slate-200'
                  }`}
                >
                  <span
                    className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow-xs transition-transform ${
                      settings.neon ? 'translate-x-[18px]' : 'translate-x-[3px]'
                    }`}
                  />
                </span>
              </button>
            </div>

            {/* Font & Metrics */}
            <div className="grid grid-cols-2 gap-3">
              <div className="col-span-2">
                <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
                  Phông chữ phụ đề
                </label>
                <select
                  value={settings.font_name}
                  onChange={(e) => update('font_name', e.target.value)}
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
                >
                  {FONT_FAMILIES.map((f) => (
                    <option key={f} value={f}>
                      {f}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
                  Cỡ chữ
                </label>
                <input
                  type="number"
                  min={16}
                  max={96}
                  value={settings.font_size}
                  onChange={(e) => update('font_size', Math.max(16, Number(e.target.value) || 44))}
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 font-mono text-xs tabular-nums text-slate-900 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
                />
              </div>

              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
                  Khoảng cách lề đáy
                </label>
                <input
                  type="number"
                  min={0}
                  max={300}
                  value={settings.margin_v}
                  onChange={(e) => update('margin_v', Math.max(0, Number(e.target.value) || 0))}
                  className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 font-mono text-xs tabular-nums text-slate-900 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
                />
              </div>
            </div>

            {/* Opacity */}
            <div>
              <div className="mb-1 flex items-center justify-between text-[11.5px]">
                <span className="font-medium text-slate-500">Độ rõ chữ</span>
                <span className="font-mono text-[11px] tabular-nums text-slate-500">
                  {Math.round(settings.opacity * 100)}%
                </span>
              </div>
              <input
                type="range"
                min={0.2}
                max={1}
                step={0.05}
                value={settings.opacity}
                onChange={(e) => update('opacity', Number(e.target.value))}
                className="h-1.5 w-full cursor-pointer appearance-none rounded-full bg-slate-200 accent-blue-600"
              />
            </div>

            {/* Color Swatches */}
            <div className="grid grid-cols-3 gap-2">
              {(
                [
                  { label: 'Màu chữ', key: 'primary_hex', ass: assPrimary },
                  {
                    label: settings.neon ? 'Viền sáng' : 'Viền chữ',
                    key: settings.neon ? 'neon_hex' : 'outline_hex',
                    ass: assOutline,
                  },
                  { label: 'Bóng đổ', key: 'back_hex', ass: assBack },
                ] as const
              ).map((item) => (
                <div
                  key={item.label}
                  className="rounded-xl border border-slate-200/80 bg-[#F8FAFC] p-2.5"
                  title={`Mã ASS: ${item.ass}`}
                >
                  <div className="mb-1.5 text-[11px] font-medium text-slate-500">{item.label}</div>
                  <div className="flex items-center gap-2">
                    <input
                      type="color"
                      value={settings[item.key]}
                      onChange={(e) => update(item.key, e.target.value.toUpperCase())}
                      className="h-6 w-6 cursor-pointer rounded-md border border-slate-200 bg-white p-0.5"
                    />
                    <span className="font-mono text-[11px] text-slate-700">
                      {settings[item.key]}
                    </span>
                  </div>
                </div>
              ))}
            </div>

            {/* Logo Overlay */}
            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
                Ảnh Logo thương hiệu (PNG trong suốt)
              </label>
              <div className="flex gap-2">
                <input
                  type="text"
                  value={settings.logo_path}
                  onChange={(e) => update('logo_path', e.target.value)}
                  placeholder="Chọn tệp logo để gắn theo vùng Logo..."
                  className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 placeholder:text-slate-400 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
                />
                <button
                  type="button"
                  onClick={handlePickLogo}
                  className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
                >
                  <FolderOpen className="h-3.5 w-3.5 text-blue-600" />
                  Chọn ảnh
                </button>
              </div>
            </div>
          </div>

          {/* Sticky Footer */}
          <div className="flex shrink-0 items-center justify-between gap-2 border-t border-slate-100 bg-slate-50/70 px-4 py-3">
            <button
              type="button"
              disabled={saving}
              onClick={onSaveStyle}
              className={`inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl px-3.5 py-2 text-xs font-medium transition disabled:opacity-45 ${
                dirty
                  ? 'border border-blue-200 bg-blue-50 text-blue-700 hover:bg-blue-100'
                  : 'border border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
              }`}
            >
              <Save className="h-3.5 w-3.5" />
              {saving ? 'Đang lưu...' : 'Lưu kiểu phụ đề'}
            </button>

            <button
              type="button"
              disabled={exporting}
              onClick={onReExport}
              className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-xl bg-blue-600 px-4 py-2 text-xs font-medium text-white shadow-xs transition hover:bg-blue-700 disabled:opacity-45"
            >
              <Play className="h-3.5 w-3.5 fill-current" />
              {exporting ? 'Đang xếp hàng xuất...' : 'Áp dụng & Xuất lại'}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
