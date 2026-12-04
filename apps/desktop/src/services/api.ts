import type {
  ChromeLoginResponse,
  ChromeProfileInfo,
  ChromeProfilesResponse,
  ComposeSettings,
  CreateProjectPayload,
  Edition,
  GlossaryDocument,
  HardwareReport,
  JobRecord,
  ModelDownloadResponse,
  ModelsResponse,
  PluginKind,
  PluginsResponse,
  ProgressEvent,
  ProjectDetailResponse,
  ProjectSummary,
  QueueSnapshotResponse,
  SecretsStatusResponse,
  Segment,
  SegmentsDocument,
  TranslatorProvidersResponse,
  TtsPreviewPayload,
  TtsVoicesResponse,
  UpdateConfigPayload,
  UpdateSecretsPayload,
  WsConnectionState,
} from '../types';

export function resolveApiBase(): string {
  if (typeof window === 'undefined') {
    return 'http://127.0.0.1:8765';
  }
  const params = new URLSearchParams(window.location.search);
  const queryApi = params.get('api');
  if (queryApi && /^https?:\/\/(127\.0\.0\.1|localhost)(:\d+)?$/i.test(queryApi.trim())) {
    return queryApi.trim().replace(/\/+$/, '');
  }
  if (window.__AUTODUB_API_BASE__) {
    return window.__AUTODUB_API_BASE__.replace(/\/+$/, '');
  }
  const envBase = (import.meta as unknown as { env?: Record<string, string | undefined> }).env
    ?.VITE_API_BASE;
  if (envBase) {
    return envBase.replace(/\/+$/, '');
  }
  // Same-origin when served directly by FastAPI via desktop_launcher.py or Vite dev proxy
  return window.location.origin;
}

export function buildWsUrl(apiBase: string): string {
  const normalized = apiBase.replace(/\/+$/, '');
  if (normalized.startsWith('https://')) {
    return `${normalized.replace(/^https:\/\//, 'wss://')}/ws/events?replay=true`;
  }
  return `${normalized.replace(/^http:\/\//, 'ws://')}/ws/events?replay=true`;
}

export class ApiError extends Error {
  readonly status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
  }
}

async function parseErrorDetail(response: Response): Promise<string> {
  let detail = `HTTP ${response.status}`;
  try {
    const payload = (await response.json()) as { detail?: string };
    if (payload.detail) {
      detail = payload.detail;
    }
  } catch {
    // Non-JSON error body
  }
  return detail;
}

async function requestJson<T>(apiBase: string, path: string, init?: RequestInit): Promise<T> {
  const url = `${apiBase.replace(/\/+$/, '')}${path}`;
  const response = await fetch(url, {
    ...init,
    headers: {
      Accept: 'application/json',
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    throw new ApiError(response.status, await parseErrorDetail(response));
  }

  return (await response.json()) as T;
}

async function requestBlob(apiBase: string, path: string, init?: RequestInit): Promise<Blob> {
  const url = `${apiBase.replace(/\/+$/, '')}${path}`;
  const response = await fetch(url, {
    ...init,
    headers: {
      Accept: 'audio/wav, application/octet-stream',
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...(init?.headers ?? {}),
    },
  });

  if (!response.ok) {
    throw new ApiError(response.status, await parseErrorDetail(response));
  }

  return await response.blob();
}

export class AutoDubApiClient {
  readonly apiBase: string;

  constructor(apiBase?: string) {
    this.apiBase = (apiBase ?? resolveApiBase()).replace(/\/+$/, '');
  }

  getMediaUrl(projectId: string, kind: string, cacheBust?: number): string {
    const encodedId = encodeURIComponent(projectId);
    const encodedKind = encodeURIComponent(kind);
    const suffix = cacheBust ? `?v=${cacheBust}` : '';
    return `${this.apiBase}/api/media/${encodedId}/${encodedKind}${suffix}`;
  }

  async getHardware(verifyEncoders = false): Promise<HardwareReport> {
    return requestJson<HardwareReport>(
      this.apiBase,
      `/api/hardware?verify_encoders=${verifyEncoders ? 'true' : 'false'}`,
    );
  }

  async listPlugins(params?: {
    kind?: PluginKind;
    edition?: Edition;
    includeBlocked?: boolean;
  }): Promise<PluginsResponse> {
    const query = new URLSearchParams();
    if (params?.kind) query.set('kind', params.kind);
    if (params?.edition) query.set('edition', params.edition);
    if (params?.includeBlocked !== undefined) {
      query.set('all', params.includeBlocked ? 'true' : 'false');
    }
    const qs = query.toString();
    return requestJson<PluginsResponse>(this.apiBase, `/api/plugins${qs ? `?${qs}` : ''}`);
  }

  async listTranslatorProviders(edition?: Edition): Promise<TranslatorProvidersResponse> {
    const qs = edition ? `?edition=${encodeURIComponent(edition)}` : '';
    return requestJson<TranslatorProvidersResponse>(
      this.apiBase,
      `/api/translators/providers${qs}`,
    );
  }

  // --- TTS Voices & Live Preview ---

  async listTtsVoices(params?: {
    plugin_id?: string;
    lang?: string;
  }): Promise<TtsVoicesResponse> {
    const query = new URLSearchParams();
    if (params?.plugin_id) query.set('plugin_id', params.plugin_id);
    if (params?.lang) query.set('lang', params.lang);
    const qs = query.toString();
    return requestJson<TtsVoicesResponse>(
      this.apiBase,
      `/api/tts/voices${qs ? `?${qs}` : ''}`,
    );
  }

  async previewTts(payload: TtsPreviewPayload): Promise<Blob> {
    return requestBlob(this.apiBase, '/api/tts/preview', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  // --- Model Manager ---

  async listModels(edition?: Edition): Promise<ModelsResponse> {
    const qs = edition ? `?edition=${encodeURIComponent(edition)}` : '';
    return requestJson<ModelsResponse>(this.apiBase, `/api/models${qs}`);
  }

  async downloadModel(
    modelId: string,
    payload?: { edition?: Edition; force?: boolean },
  ): Promise<ModelDownloadResponse> {
    return requestJson<ModelDownloadResponse>(
      this.apiBase,
      `/api/models/${encodeURIComponent(modelId)}/download`,
      {
        method: 'POST',
        body: JSON.stringify({
          edition: payload?.edition ?? null,
          force: payload?.force ?? false,
        }),
      },
    );
  }

  // --- Chrome Persistent Profiles ---

  async listChromeProfiles(): Promise<ChromeProfilesResponse> {
    return requestJson<ChromeProfilesResponse>(this.apiBase, '/api/chrome/profiles');
  }

  async createChromeProfile(name: string): Promise<ChromeProfileInfo> {
    return requestJson<ChromeProfileInfo>(this.apiBase, '/api/chrome/profiles', {
      method: 'POST',
      body: JSON.stringify({ name }),
    });
  }

  async loginChromeProfile(
    name: string,
    payload?: { target_name?: string; target_url?: string | null; edition?: Edition },
  ): Promise<ChromeLoginResponse> {
    return requestJson<ChromeLoginResponse>(
      this.apiBase,
      `/api/chrome/profiles/${encodeURIComponent(name)}/login`,
      {
        method: 'POST',
        body: JSON.stringify({
          target_name: payload?.target_name ?? 'google_ai_studio',
          target_url: payload?.target_url ?? null,
          edition: payload?.edition ?? null,
        }),
      },
    );
  }

  // --- Local Secrets Settings ---

  async getSecretsStatus(): Promise<SecretsStatusResponse> {
    return requestJson<SecretsStatusResponse>(this.apiBase, '/api/settings/secrets');
  }

  async updateSecrets(payload: UpdateSecretsPayload): Promise<SecretsStatusResponse> {
    return requestJson<SecretsStatusResponse>(this.apiBase, '/api/settings/secrets', {
      method: 'PUT',
      body: JSON.stringify(payload),
    });
  }

  // --- Projects, Segments, Glossary & Config ---

  async listProjects(): Promise<{ projects: ProjectSummary[] }> {
    return requestJson<{ projects: ProjectSummary[] }>(this.apiBase, '/api/projects');
  }

  async createProject(payload: CreateProjectPayload): Promise<ProjectDetailResponse> {
    return requestJson<ProjectDetailResponse>(this.apiBase, '/api/projects', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async getProject(projectId: string): Promise<ProjectDetailResponse> {
    return requestJson<ProjectDetailResponse>(
      this.apiBase,
      `/api/projects/${encodeURIComponent(projectId)}`,
    );
  }

  async getSegments(projectId: string): Promise<SegmentsDocument> {
    return requestJson<SegmentsDocument>(
      this.apiBase,
      `/api/projects/${encodeURIComponent(projectId)}/segments`,
    );
  }

  async saveSegments(projectId: string, segments: Segment[]): Promise<SegmentsDocument> {
    return requestJson<SegmentsDocument>(
      this.apiBase,
      `/api/projects/${encodeURIComponent(projectId)}/segments`,
      {
        method: 'PUT',
        body: JSON.stringify({ segments }),
      },
    );
  }

  async getGlossary(projectId: string): Promise<GlossaryDocument> {
    return requestJson<GlossaryDocument>(
      this.apiBase,
      `/api/projects/${encodeURIComponent(projectId)}/glossary`,
    );
  }

  async saveGlossary(
    projectId: string,
    glossary: Pick<GlossaryDocument, 'characters' | 'pronouns' | 'terms' | 'entries'>,
  ): Promise<GlossaryDocument> {
    return requestJson<GlossaryDocument>(
      this.apiBase,
      `/api/projects/${encodeURIComponent(projectId)}/glossary`,
      {
        method: 'PUT',
        body: JSON.stringify(glossary),
      },
    );
  }

  async updateConfig(
    projectId: string,
    payload: UpdateConfigPayload,
  ): Promise<{ project: ProjectDetailResponse['project']; resolved_config: Record<string, unknown> }> {
    return requestJson(
      this.apiBase,
      `/api/projects/${encodeURIComponent(projectId)}/config`,
      {
        method: 'PUT',
        body: JSON.stringify(payload),
      },
    );
  }

  async approveProject(
    projectId: string,
    payload?: { enqueue?: boolean; edition?: Edition; priority?: number },
  ): Promise<{ project_id: string; review_approved: boolean; job: JobRecord | null }> {
    return requestJson(
      this.apiBase,
      `/api/projects/${encodeURIComponent(projectId)}/approve`,
      {
        method: 'POST',
        body: JSON.stringify({
          enqueue: payload?.enqueue ?? true,
          edition: payload?.edition ?? null,
          priority: payload?.priority ?? 0,
        }),
      },
    );
  }

  async reExportProject(
    projectId: string,
    settings?: Partial<ComposeSettings> & { priority?: number; edition?: Edition },
  ): Promise<{ project_id: string; job: JobRecord }> {
    const body: Record<string, unknown> = {
      priority: settings?.priority ?? 10,
    };
    if (settings?.burn_subtitles !== undefined) body.burn_subtitles = settings.burn_subtitles;
    if (settings?.neon !== undefined) body.neon = settings.neon;
    if (settings?.neon_hex !== undefined) body.neon_hex = settings.neon_hex;
    if (settings?.font_name !== undefined) body.font_name = settings.font_name;
    if (settings?.font_size !== undefined) body.font_size = settings.font_size;
    if (settings?.primary_hex !== undefined) body.primary_hex = settings.primary_hex;
    if (settings?.outline_hex !== undefined) body.outline_hex = settings.outline_hex;
    if (settings?.back_hex !== undefined) body.back_hex = settings.back_hex;
    if (settings?.opacity !== undefined) body.opacity = settings.opacity;
    if (settings?.margin_v !== undefined) body.margin_v = settings.margin_v;
    if (settings?.mirror !== undefined) body.mirror = settings.mirror;
    if (settings?.playback_speed !== undefined) body.playback_speed = settings.playback_speed;
    if (settings?.logo_path !== undefined) body.logo_path = settings.logo_path || null;
    if (settings?.quality_preset !== undefined) body.quality_preset = settings.quality_preset;
    if (settings?.original_volume !== undefined) body.original_volume = settings.original_volume;
    if (settings?.bgm_volume !== undefined) body.bgm_volume = settings.bgm_volume;
    if (settings?.dub_volume !== undefined) body.dub_volume = settings.dub_volume;
    if (settings?.audio_ducking !== undefined) body.audio_ducking = settings.audio_ducking;
    if (settings?.edition !== undefined) body.edition = settings.edition;

    return requestJson(
      this.apiBase,
      `/api/projects/${encodeURIComponent(projectId)}/re-export`,
      {
        method: 'POST',
        body: JSON.stringify(body),
      },
    );
  }

  async listQueue(): Promise<QueueSnapshotResponse> {
    return requestJson<QueueSnapshotResponse>(this.apiBase, '/api/queue');
  }

  async enqueueJob(payload: {
    project_id: string;
    priority?: number;
    until_stage?: string | null;
    force_run?: boolean;
    force_stages?: string[];
    edition?: Edition | null;
  }): Promise<JobRecord> {
    return requestJson<JobRecord>(this.apiBase, '/api/queue', {
      method: 'POST',
      body: JSON.stringify(payload),
    });
  }

  async startQueue(): Promise<{
    worker_running: boolean;
    worker_paused: boolean;
    recovered_jobs: number;
  }> {
    return requestJson(this.apiBase, '/api/queue/start', { method: 'POST' });
  }

  async pauseQueue(): Promise<{ worker_running: boolean; worker_paused: boolean }> {
    return requestJson(this.apiBase, '/api/queue/pause', { method: 'POST' });
  }

  async deleteJob(jobId: string): Promise<{ job_id: string; outcome: string }> {
    return requestJson(this.apiBase, `/api/queue/${encodeURIComponent(jobId)}`, {
      method: 'DELETE',
    });
  }
}

export interface EventStreamCallbacks {
  onEvent: (event: ProgressEvent) => void;
  onStatusChange: (status: WsConnectionState) => void;
}

/**
 * Auto-reconnecting WebSocket client for `/ws/events` with exponential backoff and ping keepalive.
 */
export class EventStreamClient {
  private readonly wsUrl: string;
  private readonly callbacks: EventStreamCallbacks;
  private socket: WebSocket | null = null;
  private closedByUser = false;
  private reconnectAttempt = 0;
  private reconnectTimer: number | null = null;
  private pingTimer: number | null = null;

  constructor(apiBase: string, callbacks: EventStreamCallbacks) {
    this.wsUrl = buildWsUrl(apiBase);
    this.callbacks = callbacks;
  }

  connect(): void {
    this.closedByUser = false;
    this.openSocket();
  }

  disconnect(): void {
    this.closedByUser = true;
    this.clearTimers();
    if (this.socket) {
      this.socket.close();
      this.socket = null;
    }
  }

  private clearTimers(): void {
    if (this.reconnectTimer !== null) {
      window.clearTimeout(this.reconnectTimer);
      this.reconnectTimer = null;
    }
    if (this.pingTimer !== null) {
      window.clearInterval(this.pingTimer);
      this.pingTimer = null;
    }
  }

  private openSocket(): void {
    if (this.closedByUser || typeof WebSocket === 'undefined') {
      return;
    }
    this.callbacks.onStatusChange(this.reconnectAttempt === 0 ? 'connecting' : 'reconnecting');

    try {
      const ws = new WebSocket(this.wsUrl);
      this.socket = ws;

      ws.onopen = () => {
        this.reconnectAttempt = 0;
        this.callbacks.onStatusChange('connected');
        this.pingTimer = window.setInterval(() => {
          if (ws.readyState === WebSocket.OPEN) {
            ws.send('ping');
          }
        }, 15000);
      };

      ws.onmessage = (msg) => {
        try {
          const parsed = JSON.parse(String(msg.data)) as ProgressEvent;
          if (parsed.status === 'pong') {
            return;
          }
          this.callbacks.onEvent(parsed);
        } catch {
          // Ignore malformed non-JSON frame
        }
      };

      ws.onerror = () => {
        ws.close();
      };

      ws.onclose = () => {
        this.clearTimers();
        this.socket = null;
        if (!this.closedByUser) {
          this.scheduleReconnect();
        }
      };
    } catch {
      this.scheduleReconnect();
    }
  }

  private scheduleReconnect(): void {
    this.reconnectAttempt += 1;
    this.callbacks.onStatusChange('reconnecting');
    const delayMs = Math.min(10000, 1000 * 2 ** Math.min(4, this.reconnectAttempt - 1));
    this.reconnectTimer = window.setTimeout(() => {
      this.openSocket();
    }, delayMs);
  }
}

export async function pickNativeFile(kind: 'video' | 'logo' | 'srt'): Promise<string | null> {
  const api = typeof window !== 'undefined' ? window.pywebview?.api : undefined;
  if (!api) {
    return null;
  }
  try {
    if (kind === 'video' && api.pick_video_file) {
      return await api.pick_video_file();
    }
    if (kind === 'logo' && api.pick_logo_file) {
      return await api.pick_logo_file();
    }
    if (kind === 'srt' && api.pick_srt_file) {
      return await api.pick_srt_file();
    }
  } catch {
    return null;
  }
  return null;
}
