import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  Clapperboard,
  Film,
  ListChecks,
  PanelLeftOpen,
  Play,
  Plus,
  RefreshCw,
  RotateCw,
  SlidersHorizontal,
  Sparkles,
  Subtitles,
  X,
} from 'lucide-react';
import { AnimatePresence, motion } from 'motion/react';
import { BilingualEditor } from './components/BilingualEditor';
import { ConfigSidebar } from './components/ConfigSidebar';
import { CreateProjectModal } from './components/CreateProjectModal';
import { GlossaryModal } from './components/GlossaryModal';
import { MotionDemoView } from './components/MotionDemoView';
import { QueuePanel } from './components/QueuePanel';
import { SettingsModelsView } from './components/SettingsModelsView';
import { SubtitleStylePanel } from './components/SubtitleStylePanel';
import { TimelineCutsBar } from './components/TimelineCutsBar';
import { VideoPlayerRoiCanvas, type MediaPreviewKind } from './components/VideoPlayerRoiCanvas';
import {
  createPreviewAudioWavBlob,
  PREVIEW_CHROME_PROFILES,
  PREVIEW_GLOSSARY,
  PREVIEW_HARDWARE,
  PREVIEW_LOGS,
  PREVIEW_MODELS,
  PREVIEW_PLUGINS,
  PREVIEW_PROJECT_DETAIL,
  PREVIEW_PROJECT_ID,
  PREVIEW_PROJECTS,
  PREVIEW_QUEUE,
  PREVIEW_SECRETS,
  PREVIEW_SEGMENTS,
  PREVIEW_VOICES,
} from './data/previewSeed';
import { AutoDubApiClient, EventStreamClient, resolveApiBase } from './services/api';
import type {
  ChromeProfileInfo,
  ComposeSettings,
  CreateProjectPayload,
  GlossaryDocument,
  HardwareReport,
  InpaintMethod,
  InpaintModeChoice,
  ModelCatalogItem,
  PluginListItem,
  ProgressEvent,
  ProjectDetailResponse,
  ProjectStudioConfig,
  ProjectSummary,
  QueueSnapshotResponse,
  RoiBox,
  SecretsStatusResponse,
  Segment,
  TimelineCut,
  TtsVoiceItem,
  UpdateSecretsPayload,
  WsConnectionState,
} from './types';
import { computeSegmentDurationStatus } from './utils/assColor';

type NavView = 'editor' | 'motion_demo' | 'subtitle' | 'queue' | 'settings';

const PIPELINE_STAGES = [
  { id: 'ingest', label: 'Nhập video' },
  { id: 'transcribe', label: 'Tách thoại' },
  { id: 'translate', label: 'Dịch AI' },
  { id: 'review', label: 'Chờ duyệt lời' },
  { id: 'separate', label: 'Tách nền' },
  { id: 'synthesize', label: 'Giọng đọc' },
  { id: 'align', label: 'Khớp tốc độ' },
  { id: 'inpaint', label: 'Che chữ cũ' },
  { id: 'compose', label: 'Xuất video' },
] as const;

const DEFAULT_STUDIO_CONFIG: ProjectStudioConfig = {
  extract_mode: 'asr',
  srt_path: '',
  pipeline_mode: 'translate',
  recap_pov: 'third_person',
  source_lang: 'zh',
  target_lang: 'vi',
  translator_engine: 'trans.gemini_api',
  chrome_profile: 'default',
  tts_engine: 'tts.edge',
  tts_voice: 'vi-VN-HoaiMyNeural',
  vocal_separation_enabled: true,
  audio_ducking: true,
  original_volume: 0.15,
  bgm_volume: 0.45,
  dub_volume: 1.0,
  inpaint_enabled: true,
  inpaint_choice: 'boxblur',
  mirror: false,
  playback_speed: 1.0,
  quality_preset: 'balanced',
};

const DEFAULT_COMPOSE_SETTINGS: ComposeSettings = {
  burn_subtitles: true,
  font_name: 'Be Vietnam Pro',
  font_size: 46,
  primary_hex: '#FFFFFF',
  outline_hex: '#090E1A',
  back_hex: '#000000',
  neon: false,
  neon_hex: '#00F0FF',
  opacity: 1.0,
  margin_v: 44,
  mirror: false,
  playback_speed: 1.0,
  quality_preset: 'balanced',
  logo_path: '',
  inpaint_enabled: true,
  inpaint_method: 'boxblur',
  original_volume: 0.15,
  bgm_volume: 0.45,
  dub_volume: 1.0,
  audio_ducking: true,
};

function readRecord(obj: unknown, key: string): Record<string, unknown> {
  if (obj && typeof obj === 'object' && key in obj) {
    const val = (obj as Record<string, unknown>)[key];
    if (val && typeof val === 'object') {
      return val as Record<string, unknown>;
    }
  }
  return {};
}

function resolveTranslatorRequestFields(uiTranslatorEngine: string): {
  engine: string;
  provider: string | null;
  chromeTarget: 'google_ai_studio' | 'gemini' | null;
} {
  if (uiTranslatorEngine.startsWith('trans.chrome_web') || uiTranslatorEngine.startsWith('translate.chrome_web')) {
    return {
      engine: 'translate.chrome_web',
      provider: null,
      chromeTarget: uiTranslatorEngine.includes(':gemini') ? 'gemini' : 'google_ai_studio',
    };
  }
  if (uiTranslatorEngine === 'trans.freellmapi' || uiTranslatorEngine === 'translate.freellmapi') {
    return { engine: 'translate.llm_api', provider: 'freellmapi', chromeTarget: null };
  }
  if (uiTranslatorEngine === 'trans.openai_compat') {
    return { engine: 'translate.llm_api', provider: 'openai_compatible', chromeTarget: null };
  }
  return { engine: 'translate.llm_api', provider: 'gemini', chromeTarget: null };
}

function extractStudioConfig(detail: ProjectDetailResponse): ProjectStudioConfig {
  const cfg = detail.resolved_config ?? {};
  const extract = readRecord(cfg, 'extract');
  const translate = readRecord(cfg, 'translate');
  const tts = readRecord(cfg, 'tts');
  const vocal = readRecord(cfg, 'vocal');
  const inpaint = readRecord(cfg, 'inpaint');
  const compose = readRecord(cfg, 'compose');

  const rawEngine = String(translate.engine ?? 'trans.gemini_api');
  const rawProvider = String(translate.provider ?? '').toLowerCase();

  let translatorEngine = 'trans.gemini_api';
  if (rawEngine === 'trans.chrome_web' || rawEngine === 'translate.chrome_web') {
    const chromeTarget = String(translate.chrome_target ?? 'google_ai_studio');
    translatorEngine =
      chromeTarget === 'gemini'
        ? 'trans.chrome_web:gemini'
        : 'trans.chrome_web:google_ai_studio';
  } else if (rawEngine === 'trans.freellmapi' || rawEngine === 'translate.freellmapi' || rawProvider === 'freellmapi') {
    translatorEngine = 'trans.freellmapi';
  } else if (
    rawEngine === 'trans.openai_compat' ||
    rawProvider === 'openai_compatible' ||
    rawProvider === 'openai'
  ) {
    translatorEngine = 'trans.openai_compat';
  } else {
    translatorEngine = 'trans.gemini_api';
  }

  let inpaintChoice: InpaintModeChoice = 'boxblur';
  if (String(inpaint.engine ?? '') === 'cleaner.vsr_inpaint') {
    inpaintChoice = String(inpaint.model ?? 'sttn') === 'lama' ? 'vsr_lama' : 'vsr_sttn';
  } else {
    const m = String(inpaint.method ?? 'boxblur');
    if (m === 'drawbox' || m === 'delogo' || m === 'pixelate' || m === 'boxblur') {
      inpaintChoice = m;
    }
  }

  return {
    extract_mode: (extract.mode as ProjectStudioConfig['extract_mode']) ?? 'asr',
    srt_path: String(extract.srt_path ?? ''),
    pipeline_mode: (translate.mode as ProjectStudioConfig['pipeline_mode']) ?? 'translate',
    recap_pov: (translate.recap_pov as ProjectStudioConfig['recap_pov']) ?? 'third_person',
    source_lang: detail.project.source_lang || 'zh',
    target_lang: detail.project.target_lang || 'vi',
    translator_engine: translatorEngine,
    chrome_profile: String(translate.chrome_profile ?? 'default'),
    tts_engine: String(tts.engine ?? 'tts.edge'),
    tts_voice: String(tts.voice ?? ''),
    vocal_separation_enabled: Boolean(vocal.enabled ?? true),
    audio_ducking: Boolean(compose.audio_ducking ?? true),
    original_volume: Number(compose.original_volume ?? 0.15),
    bgm_volume: Number(compose.bgm_volume ?? 0.45),
    dub_volume: Number(compose.dub_volume ?? 1.0),
    inpaint_enabled: Boolean(inpaint.enabled ?? true),
    inpaint_choice: inpaintChoice,
    mirror: Boolean(compose.mirror ?? false),
    playback_speed: Number(compose.playback_speed ?? 1.0),
    quality_preset: (compose.quality_preset as ComposeSettings['quality_preset']) ?? 'balanced',
  };
}

function extractComposeSettings(detail: ProjectDetailResponse): ComposeSettings {
  const cfg = detail.resolved_config ?? {};
  const compose = readRecord(cfg, 'compose');
  const inpaint = readRecord(cfg, 'inpaint');
  const methodRaw = String(inpaint.method ?? 'boxblur');
  const inpaintMethod: InpaintMethod =
    methodRaw === 'delogo' || methodRaw === 'drawbox' || methodRaw === 'pixelate'
      ? methodRaw
      : 'boxblur';

  return {
    burn_subtitles: Boolean(compose.burn_subtitles ?? true),
    font_name: String(compose.font_name ?? 'Be Vietnam Pro'),
    font_size: Number(compose.font_size ?? 46),
    primary_hex: String(compose.primary_hex ?? '#FFFFFF'),
    outline_hex: String(compose.outline_hex ?? '#090E1A'),
    back_hex: String(compose.back_hex ?? '#000000'),
    neon: Boolean(compose.neon ?? false),
    neon_hex: String(compose.neon_hex ?? '#00F0FF'),
    opacity: Number(compose.opacity ?? 1.0),
    margin_v: Number(compose.margin_v ?? 44),
    mirror: Boolean(compose.mirror ?? false),
    playback_speed: Number(compose.playback_speed ?? 1.0),
    quality_preset: (compose.quality_preset as ComposeSettings['quality_preset']) ?? 'balanced',
    logo_path: String(compose.logo_path ?? ''),
    inpaint_enabled: Boolean(inpaint.enabled ?? true),
    inpaint_method: inpaintMethod,
    original_volume: Number(compose.original_volume ?? 0.15),
    bgm_volume: Number(compose.bgm_volume ?? 0.45),
    dub_volume: Number(compose.dub_volume ?? 1.0),
    audio_ducking: Boolean(compose.audio_ducking ?? true),
  };
}

export function App() {
  const [apiBase, setApiBase] = useState<string>(() => resolveApiBase());
  const client = useMemo(() => new AutoDubApiClient(apiBase), [apiBase]);

  // Connectivity & seamless UI Preview Mode
  const [engineOffline, setEngineOffline] = useState(false);
  const [previewMode, setPreviewMode] = useState<boolean>(() => {
    if (typeof window === 'undefined') return false;
    return new URLSearchParams(window.location.search).get('preview') === '1';
  });
  const [wsStatus, setWsStatus] = useState<WsConnectionState>('disconnected');

  // Layout chrome
  const [activeView, setActiveView] = useState<NavView>('editor');
  const [sidebarOpen, setSidebarOpen] = useState(true);
  const [createModalOpen, setCreateModalOpen] = useState(false);
  const [glossaryOpen, setGlossaryOpen] = useState(false);
  const [toast, setToast] = useState<{ kind: 'info' | 'error'; text: string } | null>(null);

  // Core workspace data
  const [projects, setProjects] = useState<ProjectSummary[]>([]);
  const [selectedProjectId, setSelectedProjectId] = useState<string | null>(null);
  const [projectDetail, setProjectDetail] = useState<ProjectDetailResponse | null>(null);
  const [studioConfig, setStudioConfig] = useState<ProjectStudioConfig>(DEFAULT_STUDIO_CONFIG);
  const [studioConfigDirty, setStudioConfigDirty] = useState(false);
  const [composeSettings, setComposeSettings] = useState<ComposeSettings>(DEFAULT_COMPOSE_SETTINGS);
  const [composeDirty, setComposeDirty] = useState(false);

  const [segments, setSegments] = useState<Segment[]>([]);
  const [segmentsDirty, setSegmentsDirty] = useState(false);
  const [glossary, setGlossary] = useState<GlossaryDocument>({
    schema_version: 1,
    project_id: '',
    characters: {},
    pronouns: {},
    terms: {},
    entries: [],
  });

  const [rois, setRois] = useState<RoiBox[]>([]);
  const [roiDirty, setRoiDirty] = useState(false);
  const [cuts, setCuts] = useState<TimelineCut[]>([]);
  const [cutsDirty, setCutsDirty] = useState(false);

  // Video & Timeline state
  const [mediaKind, setMediaKind] = useState<MediaPreviewKind>('source');
  const [mediaCacheBust, setMediaCacheBust] = useState<number>(1);
  const [currentTimeMs, setCurrentTimeMs] = useState(0);
  const [durationMs, setDurationMs] = useState(0);
  const [videoDims, setVideoDims] = useState({ width: 1280, height: 720 });
  const [seekRequest, setSeekRequest] = useState<{ ms: number; seq: number } | null>(null);

  // Engine subsystems
  const [hardware, setHardware] = useState<HardwareReport | null>(null);
  const [models, setModels] = useState<ModelCatalogItem[]>([]);
  const [plugins, setPlugins] = useState<PluginListItem[]>([]);
  const [voices, setVoices] = useState<TtsVoiceItem[]>([]);
  const [voicesLoading, setVoicesLoading] = useState(false);
  const [chromeProfiles, setChromeProfiles] = useState<ChromeProfileInfo[]>([]);
  const [secretsStatus, setSecretsStatus] = useState<SecretsStatusResponse | null>(null);
  const [queue, setQueue] = useState<QueueSnapshotResponse | null>(null);
  const [logs, setLogs] = useState<ProgressEvent[]>([]);

  // Busy flags
  const [savingConfig, setSavingConfig] = useState(false);
  const [savingRois, setSavingRois] = useState(false);
  const [savingCuts, setSavingCuts] = useState(false);
  const [savingSegments, setSavingSegments] = useState(false);
  const [savingGlossary, setSavingGlossary] = useState(false);
  const [approving, setApproving] = useState(false);
  const [creatingProject, setCreatingProject] = useState(false);
  const [queueBusy, setQueueBusy] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [refreshingSystem, setRefreshingSystem] = useState(false);

  // Voice preview audio element
  const previewAudioRef = useRef<HTMLAudioElement | null>(null);
  const previewAudioUrlRef = useRef<string | null>(null);
  const [previewingVoice, setPreviewingVoice] = useState(false);
  const hasBootstrappedRef = useRef(false);

  const showToast = useCallback((text: string, kind: 'info' | 'error' = 'info') => {
    setToast({ text, kind });
  }, []);

  useEffect(() => {
    if (!toast) return;
    const t = window.setTimeout(() => setToast(null), 3400);
    return () => window.clearTimeout(t);
  }, [toast]);

  // Resolve pywebview dynamic FastAPI port if launched inside Windows desktop wrapper
  useEffect(() => {
    let active = true;
    const api = window.pywebview?.api;
    if (api?.get_api_base) {
      void api.get_api_base().then((base) => {
        if (active && base) {
          setApiBase(base.replace(/\/+$/, ''));
        }
      });
    }
    return () => {
      active = false;
    };
  }, []);

  // Load Preview Seed cleanly when FastAPI Engine is unreachable or ?preview=1
  const enterPreviewMode = useCallback(() => {
    setPreviewMode(true);
    setEngineOffline(true);
    setWsStatus('disconnected');
    setProjects(PREVIEW_PROJECTS);
    setSelectedProjectId(PREVIEW_PROJECT_ID);
    setProjectDetail(PREVIEW_PROJECT_DETAIL);
    setStudioConfig(extractStudioConfig(PREVIEW_PROJECT_DETAIL));
    setStudioConfigDirty(false);
    setComposeSettings(extractComposeSettings(PREVIEW_PROJECT_DETAIL));
    setComposeDirty(false);
    setSegments(PREVIEW_SEGMENTS);
    setSegmentsDirty(false);
    setGlossary(PREVIEW_GLOSSARY);
    setRois(PREVIEW_PROJECT_DETAIL.project.roi_boxes);
    setRoiDirty(false);
    setCuts(PREVIEW_PROJECT_DETAIL.project.timeline_cuts);
    setCutsDirty(false);
    setDurationMs(PREVIEW_PROJECT_DETAIL.state.media_info.duration_ms ?? 45000);
    setVideoDims({
      width: PREVIEW_PROJECT_DETAIL.state.media_info.width ?? 1280,
      height: PREVIEW_PROJECT_DETAIL.state.media_info.height ?? 720,
    });
    setCurrentTimeMs(1400);
    setHardware(PREVIEW_HARDWARE);
    setModels(PREVIEW_MODELS);
    setPlugins(PREVIEW_PLUGINS);
    setVoices(PREVIEW_VOICES);
    setChromeProfiles(PREVIEW_CHROME_PROFILES);
    setSecretsStatus(PREVIEW_SECRETS);
    setQueue(PREVIEW_QUEUE);
    setLogs(PREVIEW_LOGS);
  }, []);

  // Load selected project details from real FastAPI Engine
  const loadProject = useCallback(
    async (projectId: string, forceLive = false) => {
      if (previewMode && !forceLive) return;
      try {
        const [detail, segDoc, glossDoc] = await Promise.all([
          client.getProject(projectId),
          client.getSegments(projectId).catch(() => ({
            schema_version: 1,
            project_id: projectId,
            segments: [],
          })),
          client.getGlossary(projectId).catch(() => ({
            schema_version: 1,
            project_id: projectId,
            characters: {},
            pronouns: {},
            terms: {},
            entries: [],
          })),
        ]);

        setProjectDetail(detail);
        setStudioConfig(extractStudioConfig(detail));
        setStudioConfigDirty(false);
        setComposeSettings(extractComposeSettings(detail));
        setComposeDirty(false);
        setSegments(segDoc.segments ?? []);
        setSegmentsDirty(false);
        setGlossary(glossDoc);
        setRois(detail.project.roi_boxes ?? []);
        setRoiDirty(false);
        setCuts(detail.project.timeline_cuts ?? []);
        setCutsDirty(false);
        setDurationMs(Number(detail.state.media_info?.duration_ms ?? 0));
        setVideoDims({
          width: Number(detail.state.media_info?.width ?? 1280),
          height: Number(detail.state.media_info?.height ?? 720),
        });
        setMediaCacheBust(Date.now());
      } catch (err) {
        showToast(
          err instanceof Error ? err.message : 'Không thể nạp chi tiết dự án.',
          'error',
        );
      }
    },
    [client, previewMode, showToast],
  );

  // Bootstrap real FastAPI Engine state; auto-fallback cleanly into Preview Mode when unreachable
  const bootstrapEngine = useCallback(
    async (verifyEncoders = false, userTriggered = false) => {
      setRefreshingSystem(true);
      setVoicesLoading(true);
      try {
        const projRes = await client.listProjects();
        const [hwRes, queueRes, modelsRes, pluginsRes, voicesRes, profilesRes, secRes] =
          await Promise.all([
            client.getHardware(verifyEncoders).catch(() => null),
            client.listQueue().catch(() => null),
            client.listModels().catch(() => ({ edition: 'personal' as const, models: [] })),
            client
              .listPlugins({ includeBlocked: true })
              .catch(() => ({ edition: 'personal' as const, plugins: [] })),
            client.listTtsVoices().catch(() => ({ plugin_id: null, lang: null, voices: [] })),
            client.listChromeProfiles().catch(() => ({ profiles_root: '', profiles: [] })),
            client.getSecretsStatus().catch(() => null),
          ]);

        setPreviewMode(false);
        setEngineOffline(false);
        setProjects(projRes.projects ?? []);
        setHardware(hwRes);
        setQueue(queueRes);
        setModels(modelsRes.models ?? []);
        setPlugins(pluginsRes.plugins ?? []);
        setVoices(voicesRes.voices ?? []);
        setChromeProfiles(profilesRes.profiles ?? []);
        setSecretsStatus(secRes);

        const nextId =
          selectedProjectId && projRes.projects.some((p) => p.project_id === selectedProjectId)
            ? selectedProjectId
            : projRes.projects[0]?.project_id ?? null;

        setSelectedProjectId(nextId);
        if (nextId) {
          await loadProject(nextId, true);
        }
        if (userTriggered) {
          showToast('Đã kết nối thành công tới AutoDub Engine cục bộ.');
        }
      } catch {
        enterPreviewMode();
        if (userTriggered) {
          showToast('Chưa thấy Engine cục bộ — tiếp tục làm việc ở Chế độ Xem trước.');
        }
      } finally {
        setRefreshingSystem(false);
        setVoicesLoading(false);
      }
    },
    [client, enterPreviewMode, loadProject, selectedProjectId, showToast],
  );

  // Run initial bootstrap once on mount
  useEffect(() => {
    if (hasBootstrappedRef.current) return;
    hasBootstrappedRef.current = true;
    if (previewMode) {
      enterPreviewMode();
    } else {
      void bootstrapEngine(false, false);
    }
  }, [previewMode, enterPreviewMode, bootstrapEngine]);

  // WebSocket event stream (only when connected to real FastAPI Engine)
  useEffect(() => {
    if (previewMode || engineOffline) {
      setWsStatus('disconnected');
      return;
    }
    const stream = new EventStreamClient(apiBase, {
      onStatusChange: (status) => setWsStatus(status),
      onEvent: (event) => {
        setLogs((prev) => [...prev.slice(-199), event]);

        if (event.event_type === 'model_download' && event.extra?.model_id) {
          const mid = String(event.extra.model_id);
          setModels((prev) =>
            prev.map((m) =>
              m.id === mid
                ? {
                    ...m,
                    status:
                      event.status === 'done'
                        ? 'installed'
                        : event.status === 'failed'
                          ? 'ready'
                          : 'downloading',
                    installed: event.status === 'done' ? true : m.installed,
                    progress_percent: event.percent,
                    error: event.status === 'failed' ? event.message : null,
                  }
                : m,
            ),
          );
        }

        if (
          event.project_id &&
          event.project_id === selectedProjectId &&
          (event.event_type === 'stage_done' ||
            event.event_type === 'job_done' ||
            event.event_type === 'waiting_review')
        ) {
          void loadProject(event.project_id, true);
          void client.listQueue().then(setQueue).catch(() => undefined);
        } else if (event.job_id) {
          void client.listQueue().then(setQueue).catch(() => undefined);
        }
      },
    });
    stream.connect();
    return () => stream.disconnect();
  }, [apiBase, client, engineOffline, loadProject, previewMode, selectedProjectId]);

  // Clean up audio object URL on unmount
  useEffect(() => {
    return () => {
      if (previewAudioRef.current) {
        previewAudioRef.current.pause();
      }
      if (previewAudioUrlRef.current) {
        URL.revokeObjectURL(previewAudioUrlRef.current);
      }
    };
  }, []);

  // Handlers
  const handleSelectProject = async (projectId: string) => {
    setSelectedProjectId(projectId);
    if (previewMode) return;
    await loadProject(projectId);
  };

  const handleCreateProject = async (payload: CreateProjectPayload) => {
    setCreatingProject(true);
    try {
      if (previewMode) {
        const now = new Date().toISOString();
        const createdSummary: ProjectSummary = {
          project_id: payload.project_id,
          name: payload.name || payload.project_id,
          profile: payload.profile ?? 'balanced',
          source_video: payload.source_video,
          review_approved: false,
          updated_at: now,
        };
        setProjects((prev) => [
          createdSummary,
          ...prev.filter((p) => p.project_id !== payload.project_id),
        ]);
        setSelectedProjectId(payload.project_id);
        setStudioConfig((prev) => ({
          ...prev,
          source_lang: payload.source_lang ?? prev.source_lang,
          target_lang: payload.target_lang ?? prev.target_lang,
          extract_mode: payload.extract_mode ?? prev.extract_mode,
          srt_path: payload.srt_path ?? '',
          pipeline_mode: payload.pipeline_mode ?? prev.pipeline_mode,
          recap_pov: payload.recap_pov ?? prev.recap_pov,
        }));
        showToast(`Đã tạo dự án "${createdSummary.name}".`);
        return;
      }

      const detail = await client.createProject(payload);
      const list = await client.listProjects();
      setProjects(list.projects ?? []);
      setSelectedProjectId(detail.project.project_id);
      setProjectDetail(detail);
      setStudioConfig(extractStudioConfig(detail));
      setComposeSettings(extractComposeSettings(detail));
      setSegments([]);
      setRois(detail.project.roi_boxes ?? []);
      setCuts(detail.project.timeline_cuts ?? []);
      showToast(`Đã tạo dự án "${detail.project.name}".`);
    } finally {
      setCreatingProject(false);
    }
  };

  const buildOverridesFromConfig = (cfg: ProjectStudioConfig, sub: ComposeSettings) => {
    const resolvedTrans = resolveTranslatorRequestFields(cfg.translator_engine);
    const isVsr = cfg.inpaint_choice === 'vsr_sttn' || cfg.inpaint_choice === 'vsr_lama';
    return {
      extract: {
        mode: cfg.extract_mode,
        srt_path: cfg.extract_mode === 'srt' ? cfg.srt_path || null : null,
      },
      translate: {
        engine: resolvedTrans.engine,
        ...(resolvedTrans.provider ? { provider: resolvedTrans.provider } : {}),
        ...(resolvedTrans.chromeTarget ? { chrome_target: resolvedTrans.chromeTarget } : {}),
        chrome_profile: cfg.chrome_profile,
        mode: cfg.pipeline_mode,
        recap_pov: cfg.recap_pov,
      },
      tts: {
        engine: cfg.tts_engine,
        voice: cfg.tts_voice || null,
      },
      vocal: {
        enabled: cfg.vocal_separation_enabled,
      },
      inpaint: {
        enabled: cfg.inpaint_enabled,
        engine: isVsr ? 'cleaner.vsr_inpaint' : 'inpaint.ffmpeg',
        method: isVsr ? 'boxblur' : cfg.inpaint_choice,
        model: cfg.inpaint_choice === 'vsr_lama' ? 'lama' : 'sttn',
      },
      compose: {
        ...sub,
        mirror: cfg.mirror,
        playback_speed: cfg.playback_speed,
        quality_preset: cfg.quality_preset,
        original_volume: cfg.original_volume,
        bgm_volume: cfg.bgm_volume,
        dub_volume: cfg.dub_volume,
        audio_ducking: cfg.audio_ducking,
      },
    };
  };

  const handleSaveStudioConfig = async () => {
    if (!selectedProjectId) return;
    setSavingConfig(true);
    try {
      if (previewMode) {
        setStudioConfigDirty(false);
        setComposeDirty(false);
        showToast('Đã lưu cấu hình dự án.');
        return;
      }

      const resolvedTrans = resolveTranslatorRequestFields(studioConfig.translator_engine);
      await client.updateConfig(selectedProjectId, {
        source_lang: studioConfig.source_lang,
        target_lang: studioConfig.target_lang,
        extract_mode: studioConfig.extract_mode,
        srt_path: studioConfig.extract_mode === 'srt' ? studioConfig.srt_path || null : null,
        pipeline_mode: studioConfig.pipeline_mode,
        recap_pov: studioConfig.recap_pov,
        translator_engine: resolvedTrans.engine,
        translator_provider: resolvedTrans.provider ?? undefined,
        chrome_profile: studioConfig.chrome_profile,
        tts_engine: studioConfig.tts_engine,
        tts_voice: studioConfig.tts_voice || null,
        vocal_separation_enabled: studioConfig.vocal_separation_enabled,
        original_volume: studioConfig.original_volume,
        bgm_volume: studioConfig.bgm_volume,
        dub_volume: studioConfig.dub_volume,
        audio_ducking: studioConfig.audio_ducking,
        overrides: buildOverridesFromConfig(studioConfig, composeSettings),
        merge_overrides: true,
      });
      setStudioConfigDirty(false);
      setComposeDirty(false);
      showToast('Đã lưu cấu hình dự án.');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Lỗi khi lưu cấu hình.', 'error');
    } finally {
      setSavingConfig(false);
    }
  };

  const handleStopPreviewVoice = useCallback(() => {
    if (previewAudioRef.current) {
      previewAudioRef.current.pause();
      previewAudioRef.current.currentTime = 0;
    }
    setPreviewingVoice(false);
  }, []);

  const handlePreviewVoice = async () => {
    handleStopPreviewVoice();
    setPreviewingVoice(true);
    try {
      const sampleText =
        segments[0]?.tgt?.slice(0, 120) ||
        'Xin chào, đây là giọng đọc thử của AutoDub Studio.';
      const blob = previewMode
        ? createPreviewAudioWavBlob(studioConfig.tts_voice || studioConfig.tts_engine)
        : await client.previewTts({
            plugin_id: studioConfig.tts_engine,
            voice_id: studioConfig.tts_voice || null,
            text: sampleText,
            language: studioConfig.target_lang,
          });

      if (previewAudioUrlRef.current) {
        URL.revokeObjectURL(previewAudioUrlRef.current);
      }
      const url = URL.createObjectURL(blob);
      previewAudioUrlRef.current = url;
      const audio = new Audio(url);
      previewAudioRef.current = audio;
      audio.onended = () => setPreviewingVoice(false);
      audio.onerror = () => setPreviewingVoice(false);
      await audio.play();
    } catch (err) {
      setPreviewingVoice(false);
      showToast(err instanceof Error ? err.message : 'Không thể phát thử giọng đọc.', 'error');
    }
  };

  const handleSaveSecrets = async (payload: UpdateSecretsPayload) => {
    if (previewMode) {
      setSecretsStatus((prev) => ({
        has_gemini_key: Boolean(payload.gemini_api_key) || Boolean(prev?.has_gemini_key),
        has_openai_key: Boolean(payload.openai_api_key) || Boolean(prev?.has_openai_key),
        openai_base_url_set: Boolean(payload.openai_base_url) || Boolean(prev?.openai_base_url_set),
      }));
      showToast('Đã lưu cấu hình khóa AI.');
      return;
    }
    const next = await client.updateSecrets(payload);
    setSecretsStatus(next);
    showToast('Đã lưu khóa bảo mật trên máy cục bộ.');
  };

  const handleCreateChromeProfile = async (name: string) => {
    if (previewMode) {
      const created: ChromeProfileInfo = {
        name,
        path: `runtime\\chrome_profiles\\${name}`,
        has_session_data: false,
        updated_at: new Date().toISOString(),
      };
      setChromeProfiles((prev) => [...prev, created]);
      showToast(`Đã tạo hồ sơ Chrome "${name}".`);
      return;
    }
    const created = await client.createChromeProfile(name);
    setChromeProfiles((prev) => [...prev.filter((p) => p.name !== created.name), created]);
    showToast(`Đã tạo hồ sơ Chrome "${created.name}".`);
  };

  const handleOpenChromeLogin = async (profileName: string, targetName: string) => {
    if (previewMode) {
      showToast(`Đã gửi yêu cầu mở trình duyệt đăng nhập cho hồ sơ "${profileName}".`);
      return;
    }
    try {
      const res = await client.loginChromeProfile(profileName, { target_name: targetName });
      showToast(res.message || `Đã mở Chrome đăng nhập cho hồ sơ "${profileName}".`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Không mở được trình duyệt Chrome.', 'error');
    }
  };

  const handleSaveRois = async () => {
    if (!selectedProjectId) return;
    setSavingRois(true);
    try {
      if (previewMode) {
        setRoiDirty(false);
        showToast(`Đã lưu ${rois.length} vùng chọn trên video.`);
        return;
      }
      await client.updateConfig(selectedProjectId, { roi_boxes: rois });
      setRoiDirty(false);
      showToast(`Đã lưu ${rois.length} vùng chọn trên video.`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Không thể lưu vùng chọn.', 'error');
    } finally {
      setSavingRois(false);
    }
  };

  const handleSaveCuts = async () => {
    if (!selectedProjectId) return;
    setSavingCuts(true);
    try {
      if (previewMode) {
        setCutsDirty(false);
        showToast(`Đã lưu ${cuts.length} đoạn cắt bỏ.`);
        return;
      }
      await client.updateConfig(selectedProjectId, { timeline_cuts: cuts });
      setCutsDirty(false);
      showToast(`Đã lưu ${cuts.length} đoạn cắt bỏ.`);
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Không thể lưu đoạn cắt.', 'error');
    } finally {
      setSavingCuts(false);
    }
  };

  const handleSaveSegments = async () => {
    if (!selectedProjectId) return;
    setSavingSegments(true);
    try {
      if (previewMode) {
        setSegmentsDirty(false);
        showToast(`Đã lưu ${segments.length} câu thoại.`);
        return;
      }
      const res = await client.saveSegments(selectedProjectId, segments);
      setSegments(res.segments ?? segments);
      setSegmentsDirty(false);
      showToast('Đã lưu thay đổi kịch bản.');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Không thể lưu kịch bản.', 'error');
    } finally {
      setSavingSegments(false);
    }
  };

  const handleApproveAndContinue = async () => {
    if (!selectedProjectId) return;
    setApproving(true);
    try {
      if (previewMode) {
        setSegmentsDirty(false);
        setProjectDetail((prev) =>
          prev
            ? {
                ...prev,
                state: {
                  ...prev.state,
                  review_approved: true,
                  stages: {
                    ...prev.state.stages,
                    review: { ...prev.state.stages.review, status: 'done' },
                    separate: { ...prev.state.stages.separate, status: 'running' },
                  },
                },
              }
            : prev,
        );
        setLogs((prev) => [
          ...prev,
          {
            event_type: 'stage_done',
            job_id: 'job_demo_01',
            project_id: selectedProjectId,
            stage: 'review',
            percent: 50,
            status: 'done',
            message: 'Đã duyệt kịch bản — tiếp tục tách nhạc nền, tạo giọng đọc và xuất video.',
            timestamp: new Date().toISOString(),
            extra: {},
          },
        ]);
        showToast('Đã duyệt kịch bản và tiếp tục quy trình.');
        return;
      }

      if (segmentsDirty) {
        await client.saveSegments(selectedProjectId, segments);
        setSegmentsDirty(false);
      }
      await client.approveProject(selectedProjectId, { enqueue: true });
      await client.startQueue();
      await loadProject(selectedProjectId);
      const q = await client.listQueue();
      setQueue(q);
      showToast('Đã duyệt kịch bản — đang tiếp tục tạo giọng đọc và xuất video.');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Không thể duyệt dự án.', 'error');
    } finally {
      setApproving(false);
    }
  };

  const handleSaveGlossary = async (
    payload: Pick<GlossaryDocument, 'characters' | 'pronouns' | 'terms' | 'entries'>,
  ) => {
    if (!selectedProjectId) return;
    setSavingGlossary(true);
    try {
      if (previewMode) {
        setGlossary((prev) => ({ ...prev, ...payload }));
        setGlossaryOpen(false);
        showToast('Đã cập nhật từ điển dự án.');
        return;
      }
      const saved = await client.saveGlossary(selectedProjectId, payload);
      setGlossary(saved);
      setGlossaryOpen(false);
      showToast('Đã lưu từ điển dự án.');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Không thể lưu từ điển.', 'error');
    } finally {
      setSavingGlossary(false);
    }
  };

  const handleRunPipeline = async () => {
    if (!selectedProjectId) return;
    setQueueBusy(true);
    try {
      if (previewMode) {
        setActiveView('queue');
        setLogs((prev) => [
          ...prev,
          {
            event_type: 'job_started',
            job_id: 'job_demo_01',
            project_id: selectedProjectId,
            stage: 'ingest',
            percent: 12,
            status: 'running',
            message: 'Đã đưa dự án vào hàng chờ và bắt đầu chạy quy trình lồng tiếng.',
            timestamp: new Date().toISOString(),
            extra: {},
          },
        ]);
        showToast('Đã bắt đầu chạy Pipeline.');
        return;
      }
      if (studioConfigDirty || composeDirty) {
        await handleSaveStudioConfig();
      }
      await client.enqueueJob({ project_id: selectedProjectId });
      await client.startQueue();
      setQueue(await client.listQueue());
      showToast('Đã đưa dự án vào hàng chờ và bắt đầu xử lý.');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Không thể khởi chạy pipeline.', 'error');
    } finally {
      setQueueBusy(false);
    }
  };

  const handleReExport = async () => {
    if (!selectedProjectId) return;
    setExporting(true);
    try {
      if (previewMode) {
        setActiveView('queue');
        setComposeDirty(false);
        showToast('Đã đưa lệnh xuất lại bản dựng vào hàng chờ.');
        return;
      }
      await client.reExportProject(selectedProjectId, {
        ...composeSettings,
        mirror: studioConfig.mirror,
        playback_speed: studioConfig.playback_speed,
        quality_preset: studioConfig.quality_preset,
        original_volume: studioConfig.original_volume,
        bgm_volume: studioConfig.bgm_volume,
        dub_volume: studioConfig.dub_volume,
        audio_ducking: studioConfig.audio_ducking,
      });
      await client.startQueue();
      setQueue(await client.listQueue());
      setComposeDirty(false);
      showToast('Đã đưa lệnh xuất lại vào hàng chờ ưu tiên.');
    } catch (err) {
      showToast(err instanceof Error ? err.message : 'Không thể gửi lệnh xuất lại.', 'error');
    } finally {
      setExporting(false);
    }
  };

  const handleDownloadModel = async (modelId: string) => {
    if (previewMode) {
      setModels((prev) =>
        prev.map((m) =>
          m.id === modelId ? { ...m, status: 'downloading', progress_percent: 24 } : m,
        ),
      );
      window.setTimeout(() => {
        setModels((prev) =>
          prev.map((m) =>
            m.id === modelId ? { ...m, status: 'downloading', progress_percent: 68 } : m,
          ),
        );
      }, 400);
      window.setTimeout(() => {
        setModels((prev) =>
          prev.map((m) =>
            m.id === modelId
              ? { ...m, status: 'installed', installed: true, progress_percent: 100 }
              : m,
          ),
        );
        showToast(`Đã tải xong model "${modelId}".`);
      }, 900);
      return;
    }

    try {
      const res = await client.downloadModel(modelId);
      showToast(res.message || `Đang tải model ${modelId}...`);
      const next = await client.listModels();
      setModels(next.models ?? []);
    } catch (err) {
      showToast(err instanceof Error ? err.message : `Lỗi tải model ${modelId}.`, 'error');
    }
  };

  // Derived UI summaries
  const stageProgress = useMemo(() => {
    const stagesMap = projectDetail?.state?.stages ?? {};
    let doneCount = 0;
    let activeStepIndex = 0;
    let currentLabel = 'Sẵn sàng';
    let tone: 'idle' | 'running' | 'paused' | 'done' | 'failed' = 'idle';

    for (let idx = 0; idx < PIPELINE_STAGES.length; idx += 1) {
      const st = PIPELINE_STAGES[idx];
      const status = stagesMap[st.id]?.status ?? 'pending';
      if (status === 'done' || status === 'skipped') {
        doneCount += 1;
      } else if (status === 'running') {
        activeStepIndex = idx + 1;
        currentLabel = st.label;
        tone = 'running';
      } else if (status === 'paused' && tone !== 'running') {
        activeStepIndex = idx + 1;
        currentLabel = st.label;
        tone = 'paused';
      } else if (status === 'failed') {
        activeStepIndex = idx + 1;
        currentLabel = `Lỗi · ${st.label}`;
        tone = 'failed';
      }
    }

    if (doneCount === PIPELINE_STAGES.length) {
      activeStepIndex = PIPELINE_STAGES.length;
      currentLabel = 'Hoàn tất';
      tone = 'done';
    } else if (activeStepIndex === 0) {
      activeStepIndex = Math.min(PIPELINE_STAGES.length, doneCount + 1);
    }

    const percent = Math.round((doneCount / PIPELINE_STAGES.length) * 100);
    return { doneCount, activeStepIndex, total: PIPELINE_STAGES.length, currentLabel, percent, tone };
  }, [projectDetail]);

  const warningCount = useMemo(
    () => segments.filter((s) => computeSegmentDurationStatus(s) !== 'ok').length,
    [segments],
  );

  const activeSubtitleLine = useMemo(() => {
    const found = segments.find(
      (s) => currentTimeMs >= s.start_ms && currentTimeMs <= s.end_ms,
    );
    return found?.tgt ?? segments[0]?.tgt ?? '';
  }, [segments, currentTimeMs]);

  const videoUrl =
    !previewMode && selectedProjectId && !engineOffline
      ? client.getMediaUrl(selectedProjectId, mediaKind, mediaCacheBust)
      : null;

  const handleSeekMs = useCallback((ms: number) => {
    setSeekRequest((prev) => ({ ms, seq: (prev?.seq ?? 0) + 1 }));
    setCurrentTimeMs(Math.max(0, Math.round(ms)));
  }, []);

  const navItems: {
    id: NavView;
    label: string;
    icon: typeof Clapperboard;
    badge?: number;
  }[] = [
    {
      id: 'editor',
      label: 'Biên tập',
      icon: Clapperboard,
      badge: warningCount > 0 ? warningCount : undefined,
    },
    {
      id: 'motion_demo',
      label: 'Motion Demo 3:30',
      icon: Sparkles,
    },
    {
      id: 'subtitle',
      label: 'Phụ đề & Thương hiệu',
      icon: Subtitles,
    },
    {
      id: 'queue',
      label: 'Hàng chờ & Nhật ký',
      icon: ListChecks,
      badge:
        queue?.jobs.filter((j) => j.status === 'running' || j.status === 'paused').length ||
        undefined,
    },
    {
      id: 'settings',
      label: 'AI, FreeLLM & Model',
      icon: SlidersHorizontal,
    },
  ];

  const statusDotClass =
    stageProgress.tone === 'done'
      ? 'bg-emerald-500'
      : stageProgress.tone === 'running'
        ? 'bg-blue-600'
        : stageProgress.tone === 'paused'
          ? 'bg-amber-500'
          : stageProgress.tone === 'failed'
            ? 'bg-rose-500'
            : 'bg-slate-300';

  return (
    <div className="flex h-screen w-screen overflow-hidden text-[#0F172A]">
      {/* Fixed 64px Left Navigation Rail (w-16) with Spring Sliding Indicator */}
      <nav
        aria-label="Điều hướng chính"
        className="flex w-16 shrink-0 flex-col items-center border-r border-slate-200/80 bg-white/95 py-3.5 backdrop-blur-sm"
      >
        <motion.div
          whileHover={{ scale: 1.04 }}
          whileTap={{ scale: 0.96 }}
          title="AutoDub Studio"
          className="mb-5 flex h-10 w-10 items-center justify-center rounded-2xl bg-[#2563EB] text-white shadow-[0_4px_12px_rgba(37,99,235,0.26)]"
        >
          <Film className="h-[19px] w-[19px]" />
        </motion.div>

        <div className="flex flex-1 flex-col items-center gap-2">
          {navItems.map((item) => {
            const Icon = item.icon;
            const active = activeView === item.id;
            return (
              <motion.button
                key={item.id}
                type="button"
                whileTap={{ scale: 0.94 }}
                aria-label={item.label}
                aria-current={active ? 'page' : undefined}
                title={item.label}
                onClick={() => setActiveView(item.id)}
                className={`relative flex h-11 w-11 items-center justify-center rounded-xl transition-colors ${
                  active
                    ? 'text-[#2563EB]'
                    : 'text-slate-500 hover:bg-slate-100/80 hover:text-slate-800'
                }`}
              >
                {active && (
                  <motion.span
                    layoutId="nav-active-pill"
                    transition={{ type: 'spring', stiffness: 460, damping: 34 }}
                    className="absolute inset-0 rounded-xl bg-blue-50 ring-1 ring-blue-200/70"
                  />
                )}
                <Icon className="relative z-10 h-[18px] w-[18px]" />
                {item.badge !== undefined && item.badge > 0 && (
                  <span className="absolute right-2 top-2 z-10 h-2 w-2 rounded-full bg-amber-500 ring-2 ring-white" />
                )}
              </motion.button>
            );
          })}
        </div>
      </nav>

      {/* Main Content Shell */}
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        {/* Compact Frosted-Glass Light Header (Fluent 2 Mica) */}
        <header className="flex h-[54px] shrink-0 items-center justify-between gap-3 border-b border-slate-200/80 bg-white/85 px-4 backdrop-blur-md">
          {/* Left: Sidebar expand (when collapsed) + Project selector + New project */}
          <div className="flex min-w-0 items-center gap-2.5">
            {activeView === 'editor' && !sidebarOpen && (
              <button
                type="button"
                aria-label="Mở bảng cấu hình"
                title="Mở bảng cấu hình"
                onClick={() => setSidebarOpen(true)}
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl border border-slate-200/80 bg-white text-slate-600 transition hover:bg-slate-50 hover:text-slate-900"
              >
                <PanelLeftOpen className="h-4 w-4" />
              </button>
            )}

            <select
              aria-label="Chọn dự án"
              value={selectedProjectId ?? ''}
              onChange={(e) => {
                if (e.target.value) void handleSelectProject(e.target.value);
              }}
              className="h-8 max-w-[215px] truncate rounded-xl border border-slate-200/80 bg-[#F8FAFC] px-3 text-[13px] font-medium text-[#0F172A] transition hover:border-slate-300 focus:border-blue-500 focus:bg-white focus:outline-none xl:max-w-[260px]"
            >
              {projects.length === 0 ? (
                <option value="">Chưa có dự án</option>
              ) : (
                projects.map((p) => (
                  <option key={p.project_id} value={p.project_id}>
                    {p.name || p.project_id}
                  </option>
                ))
              )}
            </select>

            <motion.button
              type="button"
              whileTap={{ scale: 0.97 }}
              onClick={() => setCreateModalOpen(true)}
              className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-slate-200/80 bg-white px-3 text-[12px] font-medium text-slate-700 transition hover:bg-slate-50 hover:text-slate-900"
            >
              <Plus className="h-3.5 w-3.5 text-[#2563EB]" />
              Dự án mới
            </motion.button>
          </div>

          {/* Center: Single Slim Pipeline Progress Bar */}
          <div className="hidden min-w-0 items-center gap-2.5 lg:flex">
            <div className="h-1.5 w-28 overflow-hidden rounded-full bg-slate-200/70 xl:w-36">
              <div
                className={`h-full rounded-full transition-all duration-300 ${
                  stageProgress.tone === 'done'
                    ? 'bg-emerald-500'
                    : stageProgress.tone === 'failed'
                      ? 'bg-rose-500'
                      : 'bg-[#2563EB]'
                }`}
                style={{ width: `${Math.max(8, stageProgress.percent)}%` }}
              />
            </div>
            <div className="flex items-center gap-1.5 whitespace-nowrap text-[12px] text-slate-600">
              <span className={`h-2 w-2 rounded-full ${statusDotClass}`} />
              <span className="font-mono text-[11px] font-medium tabular-nums text-slate-500">
                Bước {stageProgress.activeStepIndex}/{stageProgress.total}
              </span>
              <span className="text-slate-300">·</span>
              <span className="font-medium text-slate-700">{stageProgress.currentLabel}</span>
            </div>
          </div>

          {/* Right: Compact Studio Preview Pill + Re-Export + Run Pipeline */}
          <div className="flex shrink-0 items-center gap-2">
            {previewMode ? (
              <motion.button
                type="button"
                whileTap={{ scale: 0.97 }}
                onClick={() => void bootstrapEngine(false, true)}
                disabled={refreshingSystem}
                title="Đang mở sẵn dữ liệu mẫu — bấm để thử kết nối lại Engine cục bộ"
                className="hidden items-center gap-1.5 whitespace-nowrap rounded-full border border-amber-200/80 bg-amber-50/90 px-2.5 py-1 text-[11px] font-medium text-amber-700 transition hover:bg-amber-100/80 disabled:opacity-60 sm:inline-flex"
              >
                <span className="h-1.5 w-1.5 rounded-full bg-amber-500" />
                Xem trước Studio
                <RefreshCw className={`h-3 w-3 ${refreshingSystem ? 'animate-spin' : ''}`} />
              </motion.button>
            ) : (
              <div className="hidden items-center gap-1.5 whitespace-nowrap rounded-full border border-emerald-200/70 bg-emerald-50 px-2.5 py-1 text-[11px] font-medium text-emerald-700 sm:inline-flex">
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    wsStatus === 'connected' ? 'bg-emerald-500' : 'bg-amber-500'
                  }`}
                />
                Engine sẵn sàng
              </div>
            )}

            <motion.button
              type="button"
              whileTap={{ scale: 0.97 }}
              disabled={!selectedProjectId || exporting}
              onClick={handleReExport}
              className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl border border-slate-200/80 bg-white px-3 text-[12px] font-medium text-slate-700 transition hover:bg-slate-50 hover:text-slate-900 disabled:opacity-45"
            >
              <RotateCw className={`h-3.5 w-3.5 ${exporting ? 'animate-spin' : ''}`} />
              Xuất lại
            </motion.button>

            <motion.button
              type="button"
              whileTap={{ scale: 0.97 }}
              disabled={!selectedProjectId || queueBusy}
              onClick={handleRunPipeline}
              className="inline-flex h-8 shrink-0 items-center gap-1.5 whitespace-nowrap rounded-xl bg-[#2563EB] px-3.5 text-[12px] font-semibold text-white shadow-[0_2px_8px_rgba(37,99,235,0.24)] transition hover:bg-[#1D4ED8] disabled:opacity-45"
            >
              <Play className="h-3.5 w-3.5 fill-current" />
              Chạy Pipeline
            </motion.button>
          </div>
        </header>

        {/* Active View Surface with Smooth Spring Transition */}
        <main className="min-h-0 flex-1 overflow-hidden p-3.5">
          <AnimatePresence mode="wait" initial={false}>
            {activeView === 'editor' && (
              <motion.div
                key="editor"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className="flex h-full min-h-0 gap-3.5"
              >
                {/* Left Collapsible Config Card */}
                {sidebarOpen && (
                  <ConfigSidebar
                    config={studioConfig}
                    dirty={studioConfigDirty}
                    saving={savingConfig}
                    disabled={!selectedProjectId}
                    voices={voices}
                    voicesLoading={voicesLoading}
                    previewingVoice={previewingVoice}
                    onChange={(next) => {
                      setStudioConfig(next);
                      setStudioConfigDirty(true);
                    }}
                    onSaveConfig={handleSaveStudioConfig}
                    onPreviewVoice={handlePreviewVoice}
                    onStopPreviewVoice={handleStopPreviewVoice}
                    onOpenAiSettings={() => setActiveView('settings')}
                    onCollapse={() => setSidebarOpen(false)}
                  />
                )}

                {/* Center Video Stage + Interactive Timeline */}
                <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-3.5">
                  <div className="flex min-h-0 flex-1 flex-col">
                    <VideoPlayerRoiCanvas
                      videoUrl={videoUrl}
                      previewMode={previewMode}
                      previewSubtitle={activeSubtitleLine}
                      mediaKind={mediaKind}
                      onMediaKindChange={(kind) => {
                        setMediaKind(kind);
                        setMediaCacheBust(Date.now());
                      }}
                      fallbackWidth={videoDims.width}
                      fallbackHeight={videoDims.height}
                      fallbackDurationMs={durationMs}
                      currentTimeMs={currentTimeMs}
                      onTimeUpdateMs={setCurrentTimeMs}
                      onDurationLoadedMs={setDurationMs}
                      onVideoDimensionsLoaded={(w, h) => setVideoDims({ width: w, height: h })}
                      seekRequest={seekRequest}
                      rois={rois}
                      onRoisChange={(next) => {
                        setRois(next);
                        setRoiDirty(true);
                      }}
                      onSaveRois={handleSaveRois}
                      savingRois={savingRois}
                      roiDirty={roiDirty}
                    />
                  </div>

                  <div className="shrink-0">
                    <TimelineCutsBar
                      durationMs={durationMs}
                      currentTimeMs={currentTimeMs}
                      cuts={cuts}
                      dirty={cutsDirty}
                      saving={savingCuts}
                      onCutsChange={(next) => {
                        setCuts(next);
                        setCutsDirty(true);
                      }}
                      onSaveCuts={handleSaveCuts}
                      onSeekMs={handleSeekMs}
                    />
                  </div>
                </div>

                {/* Right Descript-Style Bilingual Script Card */}
                <BilingualEditor
                  segments={segments}
                  currentTimeMs={currentTimeMs}
                  dirty={segmentsDirty}
                  saving={savingSegments}
                  approving={approving}
                  reviewApproved={Boolean(projectDetail?.state?.review_approved)}
                  onSegmentsChange={(next) => {
                    setSegments(next);
                    setSegmentsDirty(true);
                  }}
                  onSaveSegments={handleSaveSegments}
                  onApproveAndContinue={handleApproveAndContinue}
                  onOpenGlossary={() => setGlossaryOpen(true)}
                  onSeekMs={handleSeekMs}
                />
              </motion.div>
            )}

            {activeView === 'motion_demo' && (
              <motion.div
                key="motion_demo"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className="h-full min-h-0"
              >
                <MotionDemoView
                  onPushNarrationToEditor={(nextSegments) => {
                    setSegments(nextSegments);
                    setSegmentsDirty(true);
                    setDurationMs(210_000);
                    setCurrentTimeMs(nextSegments[0]?.start_ms ?? 400);
                    setActiveView('editor');
                    showToast(
                      `Đã đẩy ${nextSegments.length} câu thuyết minh Motion Demo 03:30 sang trình Biên tập AutoDub.`,
                    );
                  }}
                />
              </motion.div>
            )}

            {activeView === 'subtitle' && (
              <motion.div
                key="subtitle"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className="h-full min-h-0"
              >
                <SubtitleStylePanel
                  settings={composeSettings}
                  sampleLine={activeSubtitleLine}
                  dirty={composeDirty}
                  saving={savingConfig}
                  exporting={exporting}
                  onChange={(next) => {
                    setComposeSettings(next);
                    setComposeDirty(true);
                  }}
                  onSaveStyle={handleSaveStudioConfig}
                  onReExport={handleReExport}
                />
              </motion.div>
            )}

            {activeView === 'queue' && (
              <motion.div
                key="queue"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className="h-full min-h-0"
              >
                <QueuePanel
                  selectedProjectId={selectedProjectId}
                  queue={queue}
                  logs={logs}
                  busy={queueBusy}
                  onRefreshQueue={async () => {
                    if (previewMode) return;
                    setQueue(await client.listQueue());
                  }}
                  onEnqueueCurrent={handleRunPipeline}
                  onStartQueue={async () => {
                    if (previewMode) {
                      setQueue((prev) => (prev ? { ...prev, worker_paused: false } : prev));
                      showToast('Đã tiếp tục chạy hàng chờ.');
                      return;
                    }
                    await client.startQueue();
                    setQueue(await client.listQueue());
                  }}
                  onPauseQueue={async () => {
                    if (previewMode) {
                      setQueue((prev) => (prev ? { ...prev, worker_paused: true } : prev));
                      showToast('Đã tạm dừng hàng chờ.');
                      return;
                    }
                    await client.pauseQueue();
                    setQueue(await client.listQueue());
                  }}
                  onDeleteJob={async (jobId) => {
                    if (previewMode) {
                      setQueue((prev) =>
                        prev ? { ...prev, jobs: prev.jobs.filter((j) => j.id !== jobId) } : prev,
                      );
                      return;
                    }
                    await client.deleteJob(jobId);
                    setQueue(await client.listQueue());
                  }}
                  onClearLogs={() => setLogs([])}
                />
              </motion.div>
            )}

            {activeView === 'settings' && (
              <motion.div
                key="settings"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, y: -4 }}
                transition={{ duration: 0.16, ease: [0.16, 1, 0.3, 1] }}
                className="h-full min-h-0"
              >
                <SettingsModelsView
                  hardware={hardware}
                  models={models}
                  plugins={plugins}
                  chromeProfiles={chromeProfiles}
                  selectedChromeProfile={studioConfig.chrome_profile}
                  secretsStatus={secretsStatus}
                  loading={refreshingSystem}
                  onSelectChromeProfile={(name) => {
                    setStudioConfig((prev) => ({ ...prev, chrome_profile: name }));
                    setStudioConfigDirty(true);
                  }}
                  onSaveSecrets={handleSaveSecrets}
                  onCreateChromeProfile={handleCreateChromeProfile}
                  onOpenChromeLogin={handleOpenChromeLogin}
                  onRefreshAll={async (verify) => {
                    if (previewMode) {
                      await bootstrapEngine(Boolean(verify), true);
                      return;
                    }
                    await bootstrapEngine(Boolean(verify), false);
                  }}
                  onDownloadModel={handleDownloadModel}
                />
              </motion.div>
            )}
          </AnimatePresence>
        </main>
      </div>

      {/* Light Studio Modals */}
      <CreateProjectModal
        open={createModalOpen}
        creating={creatingProject}
        onClose={() => setCreateModalOpen(false)}
        onCreate={handleCreateProject}
      />

      <GlossaryModal
        open={glossaryOpen}
        glossary={glossary}
        onClose={() => setGlossaryOpen(false)}
        onSave={handleSaveGlossary}
        saving={savingGlossary}
      />

      {/* Floating Light Toast Notification */}
      {toast && (
        <div
          role="status"
          className={`fixed bottom-4 right-4 z-50 flex items-center gap-2.5 rounded-2xl border px-4 py-2.5 text-[13px] font-medium shadow-[0_8px_24px_rgba(15,23,42,0.12)] ${
            toast.kind === 'error'
              ? 'border-rose-200 bg-rose-50 text-rose-700'
              : 'border-slate-200/90 bg-white text-[#0F172A]'
          }`}
        >
          <span>{toast.text}</span>
          <button
            type="button"
            aria-label="Đóng thông báo"
            onClick={() => setToast(null)}
            className="rounded-lg p-0.5 text-slate-400 transition hover:bg-slate-100 hover:text-slate-700"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      )}
    </div>
  );
}

export default App;
