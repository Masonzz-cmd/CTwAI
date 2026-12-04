import React, { useMemo } from 'react';
import {
  ArrowRight,
  FolderOpen,
  PanelLeftClose,
  Save,
  Square,
  Volume2,
} from 'lucide-react';
import { motion } from 'motion/react';
import { pickNativeFile } from '../services/api';
import type {
  ExtractMode,
  InpaintModeChoice,
  PipelineMode,
  ProjectStudioConfig,
  RecapPov,
  TtsVoiceItem,
} from '../types';

interface ConfigSidebarProps {
  config: ProjectStudioConfig;
  dirty: boolean;
  saving: boolean;
  disabled: boolean;
  voices: TtsVoiceItem[];
  voicesLoading: boolean;
  previewingVoice: boolean;
  onChange: (next: ProjectStudioConfig) => void;
  onSaveConfig: () => Promise<void>;
  onPreviewVoice: () => Promise<void>;
  onStopPreviewVoice: () => void;
  onOpenAiSettings: () => void;
  onCollapse: () => void;
}

const SOURCE_LANGS = [
  { code: 'zh', label: 'Tiếng Trung' },
  { code: 'en', label: 'Tiếng Anh' },
  { code: 'ja', label: 'Tiếng Nhật' },
  { code: 'ko', label: 'Tiếng Hàn' },
  { code: 'vi', label: 'Tiếng Việt' },
  { code: 'auto', label: 'Tự nhận diện' },
];

const TARGET_LANGS = [
  { code: 'vi', label: 'Tiếng Việt' },
  { code: 'en', label: 'Tiếng Anh' },
  { code: 'zh', label: 'Tiếng Trung' },
  { code: 'ja', label: 'Tiếng Nhật' },
  { code: 'ko', label: 'Tiếng Hàn' },
];

const TRANSLATOR_OPTIONS = [
  { id: 'trans.gemini_api', label: 'Gemini API' },
  { id: 'trans.openai_compat', label: 'OpenAI / DeepSeek' },
  { id: 'trans.freellmapi', label: 'FreeLLMAPI (Miễn phí)' },
  { id: 'trans.chrome_web:google_ai_studio', label: 'Chrome · AI Studio' },
  { id: 'trans.chrome_web:gemini', label: 'Chrome · Gemini Web' },
];

const TTS_ENGINE_OPTIONS = [
  { id: 'tts.edge', label: 'Edge Neural (Miễn phí)' },
  { id: 'tts.supertonic_onnx', label: 'Supertonic (Cục bộ)' },
  { id: 'tts.vieneu_03b', label: 'VieNeu (Tiếng Việt)' },
  { id: 'tts.dummy', label: 'Âm thử nhanh' },
];

const HARD_SUB_OPTIONS: { id: 'off' | InpaintModeChoice; label: string }[] = [
  { id: 'off', label: 'Không che chữ cũ' },
  { id: 'boxblur', label: 'Làm mờ mịn' },
  { id: 'drawbox', label: 'Trám màu nền' },
  { id: 'delogo', label: 'Đắp nền thông minh' },
  { id: 'pixelate', label: 'Khảm pixel' },
  { id: 'vsr_sttn', label: 'Xoá nền AI (STTN)' },
  { id: 'vsr_lama', label: 'Xoá nền AI (LaMa)' },
];

const PLAYBACK_SPEEDS = [0.85, 1.0, 1.15, 1.25, 1.5];

interface FluentSwitchProps {
  checked: boolean;
  disabled?: boolean;
  onChange: (checked: boolean) => void;
  label: string;
}

const FluentSwitch: React.FC<FluentSwitchProps> = ({ checked, disabled, onChange, label }) => (
  <button
    type="button"
    role="switch"
    aria-checked={checked}
    disabled={disabled}
    onClick={() => onChange(!checked)}
    className="flex w-full items-center justify-between py-0.5 text-left disabled:opacity-50"
  >
    <span className="text-[12.5px] font-medium text-slate-700">{label}</span>
    <span
      className={`relative inline-flex h-5 w-9 shrink-0 items-center rounded-full transition-colors ${
        checked ? 'bg-blue-600' : 'bg-slate-200'
      }`}
    >
      <span
        className={`inline-block h-3.5 w-3.5 transform rounded-full bg-white shadow-xs transition-transform ${
          checked ? 'translate-x-[18px]' : 'translate-x-[3px]'
        }`}
      />
    </span>
  </button>
);

export const ConfigSidebar: React.FC<ConfigSidebarProps> = ({
  config,
  dirty,
  saving,
  disabled,
  voices,
  voicesLoading,
  previewingVoice,
  onChange,
  onSaveConfig,
  onPreviewVoice,
  onStopPreviewVoice,
  onOpenAiSettings,
  onCollapse,
}) => {
  const update = <K extends keyof ProjectStudioConfig>(key: K, value: ProjectStudioConfig[K]) => {
    onChange({ ...config, [key]: value });
  };

  const filteredVoices = useMemo(() => {
    const byEngine = voices.filter((v) => v.plugin_id === config.tts_engine);
    const byLang = byEngine.filter((v) =>
      v.lang.toLowerCase().startsWith(config.target_lang.toLowerCase()),
    );
    return byLang.length > 0 ? byLang : byEngine;
  }, [voices, config.tts_engine, config.target_lang]);

  const handleBrowseSrt = async () => {
    const picked = await pickNativeFile('srt');
    if (picked) {
      update('srt_path', picked);
    }
  };

  const hardsubValue: 'off' | InpaintModeChoice = config.inpaint_enabled
    ? config.inpaint_choice
    : 'off';

  return (
    <aside className="flex h-full w-[280px] shrink-0 flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
      {/* Card Header */}
      <div className="flex shrink-0 items-center justify-between border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <h2 className="text-[13px] font-semibold tracking-tight text-slate-800">
            Thiết lập nhanh
          </h2>
          {!dirty && (
            <span className="text-[11px] font-medium text-slate-400">Đã lưu</span>
          )}
        </div>
        <button
          type="button"
          onClick={onCollapse}
          title="Thu gọn bảng thiết lập"
          className="rounded-lg p-1 text-slate-400 transition hover:bg-slate-100 hover:text-slate-600"
        >
          <PanelLeftClose className="h-4 w-4" />
        </button>
      </div>

      {/* Spacious 3-Section Body */}
      <div className="min-h-0 flex-1 space-y-5 overflow-y-auto p-4">
        {/* 1. Nguồn & Kịch bản */}
        <section className="space-y-3">
          <h3 className="text-[13px] font-semibold tracking-tight text-slate-800">
            Nguồn &amp; Kịch bản
          </h3>

          {/* Nguồn thoại Segmented Control */}
          <div>
            <label className="mb-1.5 block text-[11.5px] font-medium text-slate-500">
              Nguồn lời thoại
            </label>
            <div className="grid grid-cols-3 rounded-xl bg-[#F1F5F9] p-1">
              {(
                [
                  { id: 'asr', label: 'Nghe giọng' },
                  { id: 'ocr', label: 'Đọc chữ' },
                  { id: 'srt', label: 'File SRT' },
                ] as { id: ExtractMode; label: string }[]
              ).map((item) => {
                const active = config.extract_mode === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    disabled={disabled}
                    onClick={() => update('extract_mode', item.id)}
                    className={`relative rounded-lg py-1.5 text-[11.5px] font-medium transition-colors ${
                      active ? 'text-slate-900' : 'text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    {active && (
                      <motion.span
                        layoutId="extract-mode-pill"
                        transition={{ type: 'spring', stiffness: 480, damping: 36 }}
                        className="absolute inset-0 rounded-lg bg-white shadow-xs"
                      />
                    )}
                    <span className="relative z-10">{item.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {config.extract_mode === 'srt' && (
            <div className="flex gap-1.5">
              <input
                type="text"
                disabled={disabled}
                value={config.srt_path}
                onChange={(e) => update('srt_path', e.target.value)}
                placeholder="Chọn đường dẫn tệp phụ đề..."
                className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/15"
              />
              <button
                type="button"
                disabled={disabled}
                onClick={handleBrowseSrt}
                title="Chọn tệp SRT"
                className="rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-slate-600 transition hover:bg-slate-50"
              >
                <FolderOpen className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          {/* Chế độ Pipeline Segmented Control */}
          <div>
            <label className="mb-1.5 block text-[11.5px] font-medium text-slate-500">
              Phong cách biên tập
            </label>
            <div className="grid grid-cols-3 rounded-xl bg-[#F1F5F9] p-1">
              {(
                [
                  { id: 'translate', label: 'Lồng tiếng' },
                  { id: 'recap', label: 'Recap' },
                  { id: 'reaction', label: 'Reaction' },
                ] as { id: PipelineMode; label: string }[]
              ).map((item) => {
                const active =
                  config.pipeline_mode === item.id ||
                  (item.id === 'translate' && config.pipeline_mode === 'standard');
                return (
                  <button
                    key={item.id}
                    type="button"
                    disabled={disabled}
                    onClick={() => update('pipeline_mode', item.id)}
                    className={`relative rounded-lg py-1.5 text-[11.5px] font-medium transition-colors ${
                      active ? 'text-slate-900' : 'text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    {active && (
                      <motion.span
                        layoutId="pipeline-mode-pill"
                        transition={{ type: 'spring', stiffness: 480, damping: 36 }}
                        className="absolute inset-0 rounded-lg bg-white shadow-xs"
                      />
                    )}
                    <span className="relative z-10">{item.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {config.pipeline_mode === 'recap' && (
            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
                Ngôi kể chuyện
              </label>
              <select
                disabled={disabled}
                value={config.recap_pov}
                onChange={(e) => update('recap_pov', e.target.value as RecapPov)}
                className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
              >
                <option value="third_person">Ngôi thứ ba (Dẫn chuyện)</option>
                <option value="first_person">Ngôi thứ nhất (Nhập vai)</option>
              </select>
            </div>
          )}

          {/* Ngôn ngữ Nguồn -> Đích */}
          <div className="grid grid-cols-2 gap-2">
            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
                Ngôn ngữ gốc
              </label>
              <select
                disabled={disabled}
                value={config.source_lang}
                onChange={(e) => update('source_lang', e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
              >
                {SOURCE_LANGS.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.label}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
                Dịch sang
              </label>
              <select
                disabled={disabled}
                value={config.target_lang}
                onChange={(e) => update('target_lang', e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
              >
                {TARGET_LANGS.map((l) => (
                  <option key={l.code} value={l.code}>
                    {l.label}
                  </option>
                ))}
              </select>
            </div>
          </div>

          {/* Bộ dịch nhanh + link sang Cài đặt AI */}
          <div>
            <div className="mb-1 flex items-center justify-between">
              <label className="text-[11.5px] font-medium text-slate-500">Bộ dịch AI</label>
              <button
                type="button"
                onClick={onOpenAiSettings}
                className="inline-flex items-center gap-0.5 text-[11px] font-medium text-blue-600 transition hover:text-blue-700"
              >
                Cấu hình khóa / Chrome
                <ArrowRight className="h-3 w-3" />
              </button>
            </div>
            <select
              disabled={disabled}
              value={config.translator_engine}
              onChange={(e) => update('translator_engine', e.target.value)}
              className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
            >
              {TRANSLATOR_OPTIONS.map((opt) => (
                <option key={opt.id} value={opt.id}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </section>

        <div className="h-px bg-slate-100" />

        {/* 2. Giọng đọc & Âm thanh */}
        <section className="space-y-3">
          <h3 className="text-[13px] font-semibold tracking-tight text-slate-800">
            Giọng đọc &amp; Âm thanh
          </h3>

          <div>
            <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
              Bộ tổng hợp giọng
            </label>
            <select
              disabled={disabled}
              value={config.tts_engine}
              onChange={(e) => {
                const nextEngine = e.target.value;
                const matching = voices.filter((v) => v.plugin_id === nextEngine);
                const langMatch = matching.find((v) =>
                  v.lang.toLowerCase().startsWith(config.target_lang.toLowerCase()),
                );
                onChange({
                  ...config,
                  tts_engine: nextEngine,
                  tts_voice: langMatch?.id ?? matching[0]?.id ?? '',
                });
              }}
              className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
            >
              {TTS_ENGINE_OPTIONS.map((opt) => (
                <option key={opt.id} value={opt.id}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
              Giọng đọc
            </label>
            <div className="flex items-center gap-1.5">
              <select
                disabled={disabled || voicesLoading}
                value={config.tts_voice}
                onChange={(e) => update('tts_voice', e.target.value)}
                className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
              >
                {filteredVoices.length === 0 ? (
                  <option value="">Giọng mặc định</option>
                ) : (
                  filteredVoices.map((voice) => (
                    <option key={voice.id} value={voice.id}>
                      {voice.name}
                    </option>
                  ))
                )}
              </select>
              <button
                type="button"
                disabled={disabled}
                onClick={previewingVoice ? onStopPreviewVoice : onPreviewVoice}
                title={previewingVoice ? 'Dừng nghe thử' : 'Nghe thử giọng đọc'}
                className={`inline-flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border transition ${
                  previewingVoice
                    ? 'border-amber-200 bg-amber-50 text-amber-700'
                    : 'border-slate-200 bg-white text-slate-600 hover:bg-slate-50 hover:text-blue-600'
                }`}
              >
                {previewingVoice ? (
                  <Square className="h-3.5 w-3.5 fill-current" />
                ) : (
                  <Volume2 className="h-4 w-4" />
                )}
              </button>
            </div>
          </div>

          <div className="space-y-2 pt-0.5">
            <FluentSwitch
              label="Tách nhạc nền giữ nguyên BGM"
              checked={config.vocal_separation_enabled}
              disabled={disabled}
              onChange={(val) => update('vocal_separation_enabled', val)}
            />
            <FluentSwitch
              label="Tự hạ nhạc nền khi có lời thoại"
              checked={config.audio_ducking}
              disabled={disabled}
              onChange={(val) => update('audio_ducking', val)}
            />
          </div>

          <div className="space-y-2.5 pt-1">
            {(
              [
                { label: 'Tiếng gốc', key: 'original_volume', max: 1.5 },
                { label: 'Nhạc nền', key: 'bgm_volume', max: 1.5 },
                { label: 'Giọng đọc', key: 'dub_volume', max: 2.0 },
              ] as const
            ).map((slider) => (
              <div key={slider.key}>
                <div className="mb-1 flex items-center justify-between text-[11.5px]">
                  <span className="text-slate-600">{slider.label}</span>
                  <span className="font-mono text-[11px] tabular-nums text-slate-400">
                    {Math.round(config[slider.key] * 100)}%
                  </span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={slider.max}
                  step={0.05}
                  disabled={disabled}
                  value={config[slider.key]}
                  onChange={(e) => update(slider.key, Number(e.target.value))}
                  className="h-1 w-full cursor-pointer appearance-none rounded-full bg-slate-200 accent-blue-600"
                />
              </div>
            ))}
          </div>
        </section>

        <div className="h-px bg-slate-100" />

        {/* 3. Hình ảnh & Che chữ cũ */}
        <section className="space-y-3">
          <h3 className="text-[13px] font-semibold tracking-tight text-slate-800">
            Hình ảnh &amp; Che chữ cũ
          </h3>

          <div>
            <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
              Kiểu xử lý phụ đề cứng
            </label>
            <select
              disabled={disabled}
              value={hardsubValue}
              onChange={(e) => {
                const v = e.target.value as 'off' | InpaintModeChoice;
                if (v === 'off') {
                  onChange({ ...config, inpaint_enabled: false });
                } else {
                  onChange({ ...config, inpaint_enabled: true, inpaint_choice: v });
                }
              }}
              className="w-full rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs text-slate-800 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
            >
              {HARD_SUB_OPTIONS.map((opt) => (
                <option key={opt.id} value={opt.id}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>

          <FluentSwitch
            label="Lật gương khung hình"
            checked={config.mirror}
            disabled={disabled}
            onChange={(val) => update('mirror', val)}
          />

          <div>
            <label className="mb-1.5 block text-[11.5px] font-medium text-slate-500">
              Tốc độ xuất video
            </label>
            <div className="grid grid-cols-5 gap-1 rounded-xl bg-[#F1F5F9] p-1">
              {PLAYBACK_SPEEDS.map((spd) => {
                const active = Math.abs(config.playback_speed - spd) < 0.01;
                return (
                  <button
                    key={spd}
                    type="button"
                    disabled={disabled}
                    onClick={() => update('playback_speed', spd)}
                    className={`rounded-lg py-1 font-mono text-[11px] font-medium tabular-nums transition ${
                      active
                        ? 'bg-white text-slate-900 shadow-xs'
                        : 'text-slate-500 hover:text-slate-800'
                    }`}
                  >
                    {spd}x
                  </button>
                );
              })}
            </div>
          </div>
        </section>
      </div>

      {/* Progressive Save Bar — ONLY appears when user has unsaved changes */}
      {dirty && (
        <div className="shrink-0 border-t border-slate-100 bg-slate-50/80 px-4 py-2.5">
          <button
            type="button"
            disabled={disabled || saving}
            onClick={onSaveConfig}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-blue-600 px-3 py-2 text-xs font-medium text-white shadow-xs transition hover:bg-blue-700 disabled:opacity-50"
          >
            <Save className="h-3.5 w-3.5" />
            {saving ? 'Đang lưu thiết lập...' : 'Lưu thay đổi'}
          </button>
        </div>
      )}
    </aside>
  );
};
