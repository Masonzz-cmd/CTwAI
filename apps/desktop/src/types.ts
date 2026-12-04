export type Edition = 'personal' | 'commercial';
export type ProfileName = 'light' | 'balanced' | 'power';
export type StageStatus = 'pending' | 'running' | 'done' | 'paused' | 'failed' | 'skipped';
export type SegmentFlag = 'ok' | 'needs_rewrite' | 'overflow' | 'manual_edited' | 'muted';
export type SyncMode =
  | 'pad'
  | 'speed'
  | 'borrow'
  | 'needs_rewrite'
  | 'overflow_unresolved'
  | 'video_slowed';
export type RoiMode = 'clean' | 'ocr' | 'logo';
export type InpaintMethod = 'boxblur' | 'delogo' | 'drawbox' | 'pixelate';
export type InpaintModeChoice =
  | 'boxblur'
  | 'drawbox'
  | 'delogo'
  | 'pixelate'
  | 'vsr_sttn'
  | 'vsr_lama';
export type QualityPreset = 'fast' | 'balanced' | 'quality';
export type JobStatus = 'queued' | 'running' | 'paused' | 'done' | 'failed' | 'cancelled';
export type PluginKind =
  | 'extractor'
  | 'translator'
  | 'tts'
  | 'vocal_splitter'
  | 'hardsub_cleaner'
  | 'renderer';

export type ExtractMode = 'asr' | 'ocr' | 'srt';
export type PipelineMode = 'translate' | 'standard' | 'recap' | 'reaction';
export type RecapPov = 'first_person' | 'third_person';
export type ModelStatus = 'installed' | 'unverified' | 'downloading' | 'ready';

export interface ProjectStudioConfig {
  extract_mode: ExtractMode;
  srt_path: string;
  pipeline_mode: PipelineMode;
  recap_pov: RecapPov;
  source_lang: string;
  target_lang: string;
  translator_engine: string;
  chrome_profile: string;
  tts_engine: string;
  tts_voice: string;
  vocal_separation_enabled: boolean;
  audio_ducking: boolean;
  original_volume: number;
  bgm_volume: number;
  dub_volume: number;
  inpaint_enabled: boolean;
  inpaint_choice: InpaintModeChoice;
  mirror: boolean;
  playback_speed: number;
  quality_preset: QualityPreset;
}

export interface RoiBox {
  x: number;
  y: number;
  w: number;
  h: number;
  label: string;
  mode: RoiMode;
  start_ms?: number | null;
  end_ms?: number | null;
}

export interface TimelineCut {
  start_ms: number;
  end_ms: number;
  action: 'cut' | 'keep';
}

export interface Segment {
  id: number;
  start_ms: number;
  end_ms: number;
  src: string;
  tgt: string;
  speaker: string;
  voice_id: string | null;
  pitch: string;
  input_hash: string | null;
  audio_path: string | null;
  actual_audio_ms: number | null;
  aligned_audio_path: string | null;
  aligned_duration_ms: number | null;
  overflow_ms: number;
  speed_ratio: number;
  applied_atempo: number;
  applied_video_pts: number;
  sync_mode: SyncMode;
  warning: string | null;
  flags: SegmentFlag[];
  locked: boolean;
}

export interface SegmentsDocument {
  schema_version: number;
  project_id: string;
  segments: Segment[];
}

export interface GlossaryEntry {
  source: string;
  target: string;
  case_sensitive: boolean;
  notes: string;
}

export interface GlossaryDocument {
  schema_version: number;
  project_id: string;
  characters: Record<string, string>;
  pronouns: Record<string, string>;
  terms: Record<string, string>;
  entries: GlossaryEntry[];
}

export interface StageState {
  stage: string;
  version: number;
  status: StageStatus;
  fingerprint: string | null;
  updated_at: string;
  error: string | null;
}

export interface MediaInfo {
  width?: number;
  height?: number;
  fps?: number;
  duration_ms?: number;
  has_audio?: boolean;
  audio_sample_rate?: number;
  [key: string]: unknown;
}

export interface PipelineState {
  schema_version: number;
  project_id: string;
  review_approved: boolean;
  stages: Record<string, StageState>;
  media_info: MediaInfo;
  artifacts: Record<string, unknown>;
}

export interface ProjectConfig {
  schema_version: number;
  project_id: string;
  name: string;
  source_video: string;
  profile: ProfileName;
  source_lang: string;
  target_lang: string;
  overrides: Record<string, unknown>;
  roi_boxes: RoiBox[];
  timeline_cuts: TimelineCut[];
  created_at: string;
  updated_at: string;
}

export interface ProjectSummary {
  project_id: string;
  name: string;
  profile: ProfileName;
  source_video: string;
  review_approved: boolean;
  updated_at: string;
}

export interface ProjectDetailResponse {
  project: ProjectConfig;
  resolved_config: Record<string, unknown>;
  state: PipelineState;
  segment_count: number;
}

export interface ProjectPipelineOptions {
  extract_mode?: ExtractMode;
  srt_path?: string | null;
  pipeline_mode?: PipelineMode;
  recap_pov?: RecapPov;
  translator_engine?: string;
  translator_provider?: string;
  chrome_profile?: string;
  tts_engine?: string;
  tts_voice?: string | null;
  vocal_separation_enabled?: boolean;
  original_volume?: number;
  bgm_volume?: number;
  dub_volume?: number;
  audio_ducking?: boolean;
}

export interface TranslatorProviderOption {
  id: string;
  engine: string;
  name: string;
  supports_failover: boolean;
  commercial_ok: boolean;
  allowed: boolean;
}

export interface TranslatorProvidersResponse {
  edition: Edition;
  providers: TranslatorProviderOption[];
}

export interface CreateProjectPayload extends ProjectPipelineOptions {
  project_id: string;
  name?: string;
  source_video: string;
  profile?: ProfileName;
  source_lang?: string;
  target_lang?: string;
  overrides?: Record<string, unknown>;
  roi_boxes?: RoiBox[];
  timeline_cuts?: TimelineCut[];
}

export interface UpdateConfigPayload extends ProjectPipelineOptions {
  name?: string;
  profile?: ProfileName;
  source_lang?: string;
  target_lang?: string;
  overrides?: Record<string, unknown>;
  merge_overrides?: boolean;
  roi_boxes?: RoiBox[];
  timeline_cuts?: TimelineCut[];
}

export interface ComposeSettings {
  burn_subtitles: boolean;
  font_name: string;
  font_size: number;
  primary_hex: string;
  outline_hex: string;
  back_hex: string;
  neon: boolean;
  neon_hex: string;
  opacity: number;
  margin_v: number;
  mirror: boolean;
  playback_speed: number;
  quality_preset: QualityPreset;
  logo_path: string;
  inpaint_enabled: boolean;
  inpaint_method: InpaintMethod;
  original_volume?: number;
  bgm_volume?: number;
  dub_volume?: number;
  audio_ducking?: boolean;
}

export interface JobRecord {
  id: string;
  project_id: string;
  status: JobStatus;
  priority: number;
  until_stage: string | null;
  force_run: boolean;
  force_stages: string[];
  edition: Edition | null;
  current_stage: string | null;
  progress_percent: number;
  detail: string;
  error: string | null;
  created_at: string;
  updated_at: string;
  started_at: string | null;
  finished_at: string | null;
}

export interface QueueSnapshotResponse {
  parallel_jobs: number;
  worker_running: boolean;
  worker_paused: boolean;
  active_job_ids: string[];
  jobs: JobRecord[];
}

export interface EncoderProbeResult {
  name: string;
  kind: 'hardware' | 'software';
  gpl_only: boolean;
  listed_by_ffmpeg: boolean;
  verified_working: boolean;
}

export interface HardwareReport {
  platform: string;
  edition: Edition;
  ffmpeg_path: string | null;
  ffprobe_path: string | null;
  ffmpeg_version: string | null;
  ffmpeg_is_gpl: boolean;
  gpus: { name: string; vendor: string; vram_mb: number | null }[];
  max_vram_gb: number | null;
  recommended_profile: ProfileName;
  encoders: EncoderProbeResult[];
  selected_encoder: string | null;
  selected_encoder_args: string[];
}

export interface PluginListItem {
  id: string;
  name: string;
  version: string;
  kind: PluginKind;
  license_code: string;
  license_weights: string;
  commercial_ok: boolean;
  license_verified: boolean;
  requires_packages: string[];
  isolated_venv: string | null;
  description: string;
  allowed: boolean;
  reason: string;
  missing_packages: string[];
}

export interface PluginsResponse {
  edition: Edition;
  plugins: PluginListItem[];
}

export interface TtsVoiceItem {
  id: string;
  name: string;
  lang: string;
  gender: string;
  plugin_id: string;
}

export interface TtsVoicesResponse {
  plugin_id: string | null;
  lang: string | null;
  voices: TtsVoiceItem[];
}

export interface TtsPreviewPayload {
  plugin_id: string;
  voice_id?: string | null;
  text: string;
  speed?: number;
  language?: string;
  edition?: Edition;
}

export interface ModelCatalogItem {
  id: string;
  plugin_id: string;
  filename: string;
  url: string;
  sha256: string;
  size_bytes: number;
  license_spdx: string;
  commercial_ok: boolean;
  verified: boolean;
  allowed_in_edition: boolean;
  installed: boolean;
  local_path: string;
  notes: string;
  status: ModelStatus;
  progress_percent: number;
  error: string | null;
}

export interface ModelsResponse {
  edition: Edition;
  models: ModelCatalogItem[];
}

export interface ModelDownloadResponse {
  model_id: string;
  status: ModelStatus;
  message: string;
  local_path?: string;
}

export interface ChromeProfileInfo {
  name: string;
  path: string;
  has_session_data: boolean;
  updated_at: string;
  created?: boolean;
}

export interface ChromeProfilesResponse {
  profiles_root: string;
  profiles: ChromeProfileInfo[];
}

export interface ChromeLoginResponse {
  profile: string;
  path?: string;
  status: 'launched' | 'already_open';
  message: string;
}

export interface SecretsStatusResponse {
  has_gemini_key: boolean;
  has_openai_key: boolean;
  openai_base_url_set: boolean;
}

export interface UpdateSecretsPayload {
  gemini_api_key?: string | null;
  openai_api_key?: string | null;
  openai_base_url?: string | null;
}

export interface ProgressEvent {
  event_type: string;
  job_id: string | null;
  project_id: string | null;
  stage: string | null;
  percent: number;
  status: string;
  message: string;
  timestamp: string;
  extra: Record<string, unknown>;
}

export type WsConnectionState = 'connecting' | 'connected' | 'reconnecting' | 'disconnected';

export interface PyWebViewApi {
  get_api_base?: () => Promise<string>;
  pick_video_file?: () => Promise<string | null>;
  pick_logo_file?: () => Promise<string | null>;
  pick_srt_file?: () => Promise<string | null>;
}

declare global {
  interface Window {
    __AUTODUB_API_BASE__?: string;
    pywebview?: {
      api?: PyWebViewApi;
    };
  }
}
