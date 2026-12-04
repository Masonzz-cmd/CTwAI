import React, { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Chrome,
  Cpu,
  Download,
  HardDrive,
  KeyRound,
  Loader2,
  Package,
  Plus,
  RefreshCw,
  ShieldCheck,
} from 'lucide-react';
import type {
  ChromeProfileInfo,
  HardwareReport,
  ModelCatalogItem,
  PluginListItem,
  SecretsStatusResponse,
  UpdateSecretsPayload,
} from '../types';

interface SettingsModelsViewProps {
  hardware: HardwareReport | null;
  models: ModelCatalogItem[];
  plugins: PluginListItem[];
  chromeProfiles: ChromeProfileInfo[];
  selectedChromeProfile: string;
  secretsStatus: SecretsStatusResponse | null;
  loading: boolean;
  onSelectChromeProfile: (name: string) => void;
  onSaveSecrets: (payload: UpdateSecretsPayload) => Promise<void>;
  onCreateChromeProfile: (name: string) => Promise<void>;
  onOpenChromeLogin: (profileName: string, targetName: string) => Promise<void>;
  onRefreshAll: (verifyEncoders?: boolean) => Promise<void>;
  onDownloadModel: (modelId: string) => Promise<void>;
}

function formatBytes(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 MB';
  const gb = bytes / 1_000_000_000;
  if (gb >= 1) return `${gb.toFixed(2)} GB`;
  return `${Math.max(1, Math.round(bytes / 1_000_000))} MB`;
}

export const SettingsModelsView: React.FC<SettingsModelsViewProps> = ({
  hardware,
  models,
  plugins,
  chromeProfiles,
  selectedChromeProfile,
  secretsStatus,
  loading,
  onSelectChromeProfile,
  onSaveSecrets,
  onCreateChromeProfile,
  onOpenChromeLogin,
  onRefreshAll,
  onDownloadModel,
}) => {
  const [geminiKeyInput, setGeminiKeyInput] = useState('');
  const [openaiKeyInput, setOpenaiKeyInput] = useState('');
  const [openaiUrlInput, setOpenaiUrlInput] = useState('');
  const [savingSecrets, setSavingSecrets] = useState(false);

  const [newProfileName, setNewProfileName] = useState('');
  const [chromeTarget, setChromeTarget] = useState<'google_ai_studio' | 'gemini'>('google_ai_studio');
  const [creatingProfile, setCreatingProfile] = useState(false);
  const [launchingChrome, setLaunchingChrome] = useState(false);

  const [downloadingIds, setDownloadingIds] = useState<Record<string, boolean>>({});
  const [verifyingHw, setVerifyingHw] = useState(false);

  const handleSaveApiKeys = async () => {
    const payload: UpdateSecretsPayload = {};
    if (geminiKeyInput.trim()) payload.gemini_api_key = geminiKeyInput.trim();
    if (openaiKeyInput.trim()) payload.openai_api_key = openaiKeyInput.trim();
    if (openaiUrlInput.trim()) payload.openai_base_url = openaiUrlInput.trim();
    if (Object.keys(payload).length === 0) return;

    setSavingSecrets(true);
    try {
      await onSaveSecrets(payload);
      setGeminiKeyInput('');
      setOpenaiKeyInput('');
      setOpenaiUrlInput('');
    } finally {
      setSavingSecrets(false);
    }
  };

  const handleCreateProfile = async () => {
    const trimmed = newProfileName.trim();
    if (!trimmed) return;
    setCreatingProfile(true);
    try {
      await onCreateChromeProfile(trimmed);
      onSelectChromeProfile(trimmed);
      setNewProfileName('');
    } finally {
      setCreatingProfile(false);
    }
  };

  const handleOpenChrome = async () => {
    setLaunchingChrome(true);
    try {
      await onOpenChromeLogin(selectedChromeProfile || 'default', chromeTarget);
    } finally {
      setLaunchingChrome(false);
    }
  };

  const handleDownload = async (modelId: string) => {
    setDownloadingIds((prev) => ({ ...prev, [modelId]: true }));
    try {
      await onDownloadModel(modelId);
    } finally {
      setDownloadingIds((prev) => ({ ...prev, [modelId]: false }));
    }
  };

  const handleRefreshHw = async () => {
    setVerifyingHw(true);
    try {
      await onRefreshAll(true);
    } finally {
      setVerifyingHw(false);
    }
  };

  const installedCount = models.filter((m) => m.installed || m.status === 'installed').length;

  return (
    <div className="h-full min-h-0 overflow-y-auto p-4">
      <div className="mx-auto max-w-6xl space-y-4">
        {/* Page Heading */}
        <div className="flex items-center justify-between gap-3">
          <div>
            <h1 className="text-[15px] font-semibold tracking-tight text-slate-900">
              Cài đặt AI, Model &amp; Hệ thống
            </h1>
            <p className="mt-0.5 text-xs text-slate-500">
              Quản lý khóa dịch thuật, hồ sơ Chrome, kho mô hình cục bộ và giấy phép sử dụng
            </p>
          </div>
          <button
            type="button"
            disabled={loading || verifyingHw}
            onClick={handleRefreshHw}
            className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 shadow-xs transition hover:bg-slate-50 disabled:opacity-50"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading || verifyingHw ? 'animate-spin' : ''}`} />
            Quét lại hệ thống
          </button>
        </div>

        {/* Row 1: API Keys + Chrome Profile */}
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {/* Card 1: API Keys & FreeLLMAPI */}
          <section className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-blue-50 text-blue-600">
                  <KeyRound className="h-4 w-4" />
                </span>
                <div>
                  <h2 className="text-[13px] font-semibold tracking-tight text-slate-800">
                    Khóa API dịch thuật &amp; FreeLLMAPI
                  </h2>
                  <p className="text-[11.5px] text-slate-500">
                    Lưu bảo mật trên máy cục bộ, không chia sẻ ra ngoài
                  </p>
                </div>
              </div>
            </div>

            <div className="space-y-3">
              {/* Gemini Key */}
              <div>
                <div className="mb-1 flex items-center justify-between text-xs">
                  <span className="font-medium text-slate-700">Khóa Gemini API</span>
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[10.5px] font-medium ${
                      secretsStatus?.has_gemini_key
                        ? 'border-emerald-200/70 bg-emerald-50 text-emerald-700'
                        : 'border-amber-200/70 bg-amber-50 text-amber-700'
                    }`}
                  >
                    {secretsStatus?.has_gemini_key ? 'Đã cấu hình' : 'Chưa thiết lập'}
                  </span>
                </div>
                <input
                  type="password"
                  value={geminiKeyInput}
                  onChange={(e) => setGeminiKeyInput(e.target.value)}
                  placeholder="Nhập khóa Gemini mới để cập nhật..."
                  className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/15"
                />
              </div>

              {/* OpenAI / DeepSeek / Ollama / FreeLLMAPI Proxy */}
              <div className="space-y-2 border-t border-slate-100 pt-3">
                <div className="flex items-center justify-between text-xs">
                  <span className="font-medium text-slate-700">
                    OpenAI / DeepSeek / FreeLLMAPI Endpoint
                  </span>
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[10.5px] font-medium ${
                      secretsStatus?.has_openai_key || secretsStatus?.openai_base_url_set
                        ? 'border-emerald-200/70 bg-emerald-50 text-emerald-700'
                        : 'border-slate-200 bg-slate-100 text-slate-500'
                    }`}
                  >
                    {secretsStatus?.has_openai_key ? 'Đã có khóa' : 'Tùy chọn'}
                  </span>
                </div>
                <input
                  type="password"
                  value={openaiKeyInput}
                  onChange={(e) => setOpenaiKeyInput(e.target.value)}
                  placeholder="Khóa API (OpenAI / DeepSeek / Groq / FreeLLMAPI)..."
                  className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/15"
                />
                <input
                  type="text"
                  value={openaiUrlInput}
                  onChange={(e) => setOpenaiUrlInput(e.target.value)}
                  placeholder={
                    secretsStatus?.openai_base_url_set
                      ? 'Đã thiết lập địa chỉ máy chủ (nhập mới để thay đổi)'
                      : 'Địa chỉ máy chủ (VD: http://127.0.0.1:4000/v1 hoặc Ollama)'
                  }
                  className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/15"
                />
                <p className="text-[11px] leading-relaxed text-slate-500">
                  Chế độ <span className="font-medium text-slate-700">FreeLLMAPI</span> tự động xoay vòng
                  các nhà cung cấp miễn phí khi gặp giới hạn tốc độ (429) hoặc quá thời gian chờ.
                </p>
              </div>

              <button
                type="button"
                disabled={
                  savingSecrets ||
                  (!geminiKeyInput.trim() && !openaiKeyInput.trim() && !openaiUrlInput.trim())
                }
                onClick={handleSaveApiKeys}
                className="w-full rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-medium text-white shadow-xs transition hover:bg-blue-700 disabled:border disabled:border-slate-200/80 disabled:bg-slate-100 disabled:text-slate-400 disabled:shadow-none"
              >
                {savingSecrets ? 'Đang lưu khóa...' : 'Lưu khóa bảo mật'}
              </button>
            </div>
          </section>

          {/* Card 2: Chrome Persistent Profiles */}
          <section className="flex flex-col justify-between rounded-2xl border border-slate-200/80 bg-white p-4 shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
            <div className="space-y-3.5">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2">
                  <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-blue-50 text-blue-600">
                    <Chrome className="h-4 w-4" />
                  </span>
                  <div>
                    <h2 className="text-[13px] font-semibold tracking-tight text-slate-800">
                      Hồ sơ Trình duyệt Chrome
                    </h2>
                    <p className="text-[11.5px] text-slate-500">
                      Lưu phiên đăng nhập Google AI Studio / Gemini Web cho bản Cá nhân
                    </p>
                  </div>
                </div>
              </div>

              <div className="grid grid-cols-2 gap-2.5">
                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
                    Hồ sơ đang dùng
                  </label>
                  <select
                    value={selectedChromeProfile}
                    onChange={(e) => onSelectChromeProfile(e.target.value)}
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
                  >
                    {chromeProfiles.length === 0 ? (
                      <option value="default">Mặc định (default)</option>
                    ) : (
                      chromeProfiles.map((prof) => (
                        <option key={prof.name} value={prof.name}>
                          {prof.name} {prof.has_session_data ? '· Đã đăng nhập' : '· Mới'}
                        </option>
                      ))
                    )}
                  </select>
                </div>

                <div>
                  <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
                    Trang dịch mục tiêu
                  </label>
                  <select
                    value={chromeTarget}
                    onChange={(e) =>
                      setChromeTarget(e.target.value as 'google_ai_studio' | 'gemini')
                    }
                    className="w-full rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs text-slate-800 focus:border-blue-400 focus:outline-none focus:ring-2 focus:ring-blue-500/15"
                  >
                    <option value="google_ai_studio">Google AI Studio</option>
                    <option value="gemini">Gemini Web</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="mb-1 block text-[11.5px] font-medium text-slate-500">
                  Tạo hồ sơ Chrome mới
                </label>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={newProfileName}
                    onChange={(e) => setNewProfileName(e.target.value)}
                    placeholder="VD: tai_khoan_phu"
                    className="min-w-0 flex-1 rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500/15"
                  />
                  <button
                    type="button"
                    disabled={creatingProfile || !newProfileName.trim()}
                    onClick={handleCreateProfile}
                    className="inline-flex shrink-0 items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-45"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    Tạo mới
                  </button>
                </div>
              </div>
            </div>

            <button
              type="button"
              disabled={launchingChrome}
              onClick={handleOpenChrome}
              className="mt-4 inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-2 text-xs font-medium text-white shadow-xs transition hover:bg-blue-700 disabled:opacity-50"
            >
              <Chrome className="h-4 w-4" />
              {launchingChrome ? 'Đang mở cửa sổ Chrome...' : 'Mở Chrome đăng nhập'}
            </button>
          </section>
        </div>

        {/* Row 2: Local AI Models Catalog */}
        <section className="overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
          <div className="flex items-center justify-between border-b border-slate-100 px-4 py-3.5">
            <div className="flex items-center gap-2">
              <HardDrive className="h-4 w-4 text-blue-600" />
              <div>
                <h2 className="text-[13px] font-semibold tracking-tight text-slate-800">
                  Kho mô hình AI cục bộ
                </h2>
                <p className="text-[11.5px] text-slate-500">
                  Đã cài {installedCount} trên {models.length} mô hình · Tự động kiểm tra toàn vẹn tệp khi tải
                </p>
              </div>
            </div>
          </div>

          <div className="divide-y divide-slate-100">
            {models.length === 0 ? (
              <p className="px-4 py-6 text-center text-xs text-slate-400">
                Chưa có danh sách mô hình AI.
              </p>
            ) : (
              models.map((model) => {
                const isDownloading =
                  model.status === 'downloading' || Boolean(downloadingIds[model.id]);
                const isInstalled = model.installed || model.status === 'installed';
                const canDownload =
                  !isInstalled && !isDownloading && model.verified && model.allowed_in_edition;

                return (
                  <div key={model.id} className="space-y-2 px-4 py-3.5 transition hover:bg-[#F8FAFC]">
                    <div className="flex items-center justify-between gap-3">
                      <div className="min-w-0">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="text-[13px] font-semibold text-slate-900">
                            {model.id}
                          </span>
                          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10.5px] font-medium text-slate-600">
                            {formatBytes(model.size_bytes)}
                          </span>
                          <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[10.5px] font-medium text-slate-500">
                            {model.license_spdx}
                          </span>
                        </div>
                        {model.notes && (
                          <p className="mt-0.5 text-xs text-slate-500">{model.notes}</p>
                        )}
                      </div>

                      {isInstalled ? (
                        <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-emerald-200/70 bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-700">
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Đã cài đặt
                        </span>
                      ) : isDownloading ? (
                        <span className="inline-flex shrink-0 items-center gap-1.5 rounded-full border border-blue-200/70 bg-blue-50 px-2.5 py-1 font-mono text-[11px] font-medium tabular-nums text-blue-700">
                          <Loader2 className="h-3 w-3 animate-spin" />
                          {Math.round(model.progress_percent)}%
                        </span>
                      ) : (
                        <button
                          type="button"
                          disabled={!canDownload}
                          onClick={() => handleDownload(model.id)}
                          className="inline-flex shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition hover:border-blue-300 hover:bg-blue-50 hover:text-blue-700 disabled:cursor-not-allowed disabled:opacity-45"
                        >
                          <Download className="h-3.5 w-3.5" />
                          Tải về
                        </button>
                      )}
                    </div>

                    {!model.verified && !isInstalled && (
                      <div className="inline-flex items-center gap-1.5 rounded-lg border border-amber-200/70 bg-amber-50 px-2.5 py-1 text-[11px] text-amber-700">
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0" />
                        Chưa xác thực mã kiểm tra tệp — tạm khóa tải xuống để bảo đảm an toàn
                      </div>
                    )}

                    {model.error && (
                      <div className="rounded-lg bg-rose-50 px-2.5 py-1 text-xs text-rose-700">
                        {model.error}
                      </div>
                    )}

                    {(isDownloading || (model.progress_percent > 0 && !isInstalled)) && (
                      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
                        <div
                          className="h-full rounded-full bg-blue-600 transition-all duration-200"
                          style={{ width: `${Math.max(5, Math.min(100, model.progress_percent))}%` }}
                        />
                      </div>
                    )}
                  </div>
                );
              })
            )}
          </div>
        </section>

        {/* Row 3: Hardware & Edition + Plugin Compliance */}
        <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
          {/* Card 3: Hardware & Encoder */}
          <section className="rounded-2xl border border-slate-200/80 bg-white p-4 shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
            <div className="mb-3 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Cpu className="h-4 w-4 text-blue-600" />
                <h2 className="text-[13px] font-semibold tracking-tight text-slate-800">
                  Phần cứng &amp; Chế độ giấy phép
                </h2>
              </div>
              {hardware && (
                <span
                  className={`rounded-full border px-2.5 py-0.5 text-[11px] font-medium ${
                    hardware.edition === 'commercial'
                      ? 'border-emerald-200/70 bg-emerald-50 text-emerald-700'
                      : 'border-blue-200/70 bg-blue-50 text-blue-700'
                  }`}
                >
                  {hardware.edition === 'commercial' ? 'Bản Thương mại' : 'Bản Cá nhân'}
                </span>
              )}
            </div>

            {hardware ? (
              <dl className="grid grid-cols-2 gap-3 text-xs">
                <div className="rounded-xl bg-[#F8FAFC] p-3">
                  <dt className="text-[11px] text-slate-400">Card đồ họa (GPU)</dt>
                  <dd className="mt-0.5 truncate font-semibold text-slate-800">
                    {hardware.gpus[0]?.name ?? 'Chạy bằng CPU'}
                  </dd>
                </div>
                <div className="rounded-xl bg-[#F8FAFC] p-3">
                  <dt className="text-[11px] text-slate-400">VRAM / Cấu hình đề xuất</dt>
                  <dd className="mt-0.5 font-mono font-medium tabular-nums text-slate-800">
                    {hardware.max_vram_gb ? `${hardware.max_vram_gb.toFixed(1)} GB` : '—'} ·{' '}
                    {hardware.recommended_profile}
                  </dd>
                </div>
                <div className="rounded-xl bg-[#F8FAFC] p-3">
                  <dt className="text-[11px] text-slate-400">Bộ mã hóa video</dt>
                  <dd className="mt-0.5 font-mono font-medium text-emerald-700">
                    {hardware.selected_encoder ?? 'Đang phát hiện'}
                  </dd>
                </div>
                <div className="rounded-xl bg-[#F8FAFC] p-3">
                  <dt className="text-[11px] text-slate-400">Phiên bản FFmpeg</dt>
                  <dd className="mt-0.5 truncate font-mono text-slate-700">
                    {hardware.ffmpeg_version ?? 'Chưa cài đặt'}
                  </dd>
                </div>
              </dl>
            ) : (
              <p className="text-xs text-slate-400">Chưa có dữ liệu phần cứng.</p>
            )}
          </section>

          {/* Card 4: Plugin & License Registry */}
          <section className="flex flex-col overflow-hidden rounded-2xl border border-slate-200/80 bg-white shadow-[0_2px_12px_rgba(15,23,42,0.04)]">
            <div className="flex items-center gap-2 border-b border-slate-100 px-4 py-3">
              <Package className="h-4 w-4 text-blue-600" />
              <h2 className="text-[13px] font-semibold tracking-tight text-slate-800">
                Plugin &amp; Quyền sử dụng ({plugins.length})
              </h2>
            </div>

            <div className="max-h-60 divide-y divide-slate-100 overflow-y-auto">
              {plugins.map((plugin) => (
                <div
                  key={plugin.id}
                  className="flex items-center justify-between gap-2 px-4 py-2.5"
                >
                  <div className="min-w-0">
                    <div className="truncate text-xs font-medium text-slate-800">
                      {plugin.name}
                    </div>
                    <div className="mt-0.5 text-[11px] text-slate-400">
                      {plugin.license_code} ·{' '}
                      {plugin.commercial_ok ? 'Hỗ trợ Thương mại' : 'Chỉ dùng Cá nhân'}
                    </div>
                  </div>
                  <span
                    className={`inline-flex shrink-0 items-center gap-1 rounded-full border px-2 py-0.5 text-[10.5px] font-medium ${
                      plugin.allowed
                        ? 'border-emerald-200/70 bg-emerald-50 text-emerald-700'
                        : 'border-rose-200/70 bg-rose-50 text-rose-700'
                    }`}
                  >
                    <ShieldCheck className="h-3 w-3" />
                    {plugin.allowed ? 'Sẵn sàng' : 'Bị khóa'}
                  </span>
                </div>
              ))}
            </div>
          </section>
        </div>

        {/* Row 4: Open Stack Master — Informational Routing & License Gate */}
        <section
          aria-label="Open Stack Master Định tuyến công cụ và Cổng giấy phép"
          className="overflow-hidden border bg-[var(--color-surface)]"
          style={{
            borderColor: 'var(--color-border)',
            borderRadius: 'var(--radius-lg)',
            boxShadow: 'var(--shadow-card)',
          }}
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--color-border)] px-4 py-3.5">
            <div>
              <h2 className="text-[13.5px] font-semibold tracking-tight text-[var(--color-text-primary)]">
                Open Stack Master · Định tuyến công cụ &amp; Cổng giấy phép
              </h2>
              <p className="mt-0.5 text-[11.5px] text-[var(--color-text-secondary)]">
                Trích xuất từ <span className="font-mono">skills/open-stack-master/</span> &amp;{' '}
                <span className="font-mono">compliance/third_party_licenses.json</span> · Chỉ hiển thị
                thông tin tham khảo, không tự động cài đặt gói bên thứ ba.
              </p>
            </div>
            <span className="inline-flex items-center gap-1 rounded-full border border-[var(--color-warning-border)] bg-[var(--color-warning-soft)] px-2.5 py-1 text-[11px] font-semibold text-[var(--color-warning)]">
              <AlertTriangle className="h-3.5 w-3.5" />
              Thông tin tham khảo · Không phải tư vấn pháp lý
            </span>
          </div>

          <div className="overflow-x-auto">
            <table className="w-full min-w-[720px] border-collapse text-left text-[12px]">
              <thead>
                <tr className="border-b border-[var(--color-border)] bg-[var(--color-surface-subtle)] text-[11px] font-semibold text-[var(--color-text-secondary)]">
                  <th className="px-4 py-2.5">Công cụ</th>
                  <th className="px-4 py-2.5">Nhu cầu định tuyến</th>
                  <th className="px-4 py-2.5">Giấy phép &amp; Phân loại</th>
                  <th className="px-4 py-2.5">Lưu ý thương mại (license_verified = false)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--color-border)]">
                {[
                  {
                    tool: 'HyperFrames',
                    need: 'Video lập trình từ HTML/CSS, thân thiện AI agent',
                    license: 'Apache-2.0',
                    cls: 'Permissive',
                    tone: 'success',
                    note: 'Cần headless Chrome & FFmpeg; kiểm tra LICENSE gốc trước khi đóng gói thương mại.',
                  },
                  {
                    tool: 'Remotion',
                    need: 'Video lập trình bằng React component',
                    license: 'Custom Remotion License',
                    cls: 'Source-available',
                    tone: 'warning',
                    note: 'Miễn phí cá nhân / nhóm <= 3 người / phi lợi nhuận; doanh nghiệp lớn cần Company License.',
                  },
                  {
                    tool: 'GSAP',
                    need: 'Hoạt họa timeline web & motion',
                    license: 'GreenSock Standard No-Charge',
                    cls: 'Custom',
                    tone: 'warning',
                    note: 'Miễn phí đa số mục đích nhưng có điều khoản cấm công cụ dựng animation cạnh tranh Webflow.',
                  },
                  {
                    tool: 'Manim CE / three.js',
                    need: 'Giải thích toán học / Đồ họa 3D trình duyệt',
                    license: 'MIT',
                    cls: 'Permissive',
                    tone: 'success',
                    note: 'Giữ tách biệt Manim CE với ManimGL; xác minh LICENSE gốc & không sao chép nội dung 3b1b/videos.',
                  },
                  {
                    tool: 'VoiceStudio',
                    need: 'Nhân bản giọng, TTS & lồng tiếng cục bộ',
                    license: 'AGPL-3.0',
                    cls: 'Network copyleft (AGPL)',
                    tone: 'danger',
                    note: 'Chạy bản sửa đổi cho người dùng qua mạng có thể phải công khai mã nguồn; model đi kèm có giấy phép riêng & bắt buộc xin phép chủ giọng.',
                  },
                  {
                    tool: 'Cap',
                    need: 'Quay màn hình & studio dựng video',
                    license: 'AGPL-3.0 (phần lớn)',
                    cls: 'Network copyleft (AGPL)',
                    tone: 'danger',
                    note: 'Phân phối/lưu trữ bản sửa đổi như dịch vụ có thể kích hoạt nghĩa vụ AGPL; ẩn dữ liệu nhạy cảm khi ghi hình.',
                  },
                  {
                    tool: 'OpenWhisper',
                    need: 'Chuyển giọng nói thành văn bản / phụ đề',
                    license: 'Verify per repo',
                    cls: 'Verify',
                    tone: 'warning',
                    note: 'Tên trùng nhiều dự án độc lập (OpenWhispr, Knuckles92/OpenWhisper, openwhisp) — bắt buộc xác định đúng repo & tệp LICENSE.',
                  },
                ].map((row) => {
                  const badgeStyle =
                    row.tone === 'success'
                      ? 'border-[var(--color-success-border)] bg-[var(--color-success-soft)] text-[var(--color-success)]'
                      : row.tone === 'danger'
                        ? 'border-[var(--color-danger-border)] bg-[var(--color-danger-soft)] text-[var(--color-danger)]'
                        : 'border-[var(--color-warning-border)] bg-[var(--color-warning-soft)] text-[var(--color-warning)]';
                  return (
                    <tr key={row.tool} className="transition hover:bg-[var(--color-surface-subtle)]">
                      <td className="px-4 py-2.5 font-semibold text-[var(--color-text-primary)]">
                        {row.tool}
                      </td>
                      <td className="px-4 py-2.5 text-[var(--color-text-secondary)]">
                        {row.need}
                      </td>
                      <td className="px-4 py-2.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`inline-flex items-center rounded-full border px-2 py-0.5 text-[10.5px] font-semibold ${badgeStyle}`}
                          >
                            {row.cls}
                          </span>
                          <span className="font-mono text-[11px] text-[var(--color-text-secondary)]">
                            {row.license}
                          </span>
                        </div>
                      </td>
                      <td className="px-4 py-2.5 text-[11.5px] leading-relaxed text-[var(--color-text-secondary)]">
                        {row.note}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          <div className="border-t border-[var(--color-border)] bg-[var(--color-surface-subtle)] px-4 py-2.5 text-[11.5px] text-[var(--color-text-secondary)]">
            <span className="font-semibold text-[var(--color-text-primary)]">
              Quy tắc an toàn cài đặt trên Windows:
            </span>{' '}
            AutoDub Studio không tự chạy lệnh cài bên thứ ba. Nếu cần kiểm tra định dạng{' '}
            <code className="rounded bg-[var(--color-surface)] px-1.5 py-0.5 font-mono text-[11px] text-[var(--color-text-primary)]">
              DESIGN.md
            </code>{' '}
            hoặc cài skill thủ công trên máy cục bộ, hãy đọc trước mã nguồn và tự chạy lệnh tương ứng
            trong tài liệu <span className="font-mono">skills/open-stack-master/SKILL.md</span>.
          </div>
        </section>
      </div>
    </div>
  );
};
