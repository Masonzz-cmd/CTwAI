import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ArrowRightCircle,
  CheckCircle2,
  Download,
  Loader2,
  Mic,
  Pause,
  Play,
  RotateCcw,
  Sparkles,
  Square,
  Volume2,
  VolumeX,
  Waves,
} from 'lucide-react';
import type { Segment } from '../types';
import {
  MOTION_CHAPTERS,
  MOTION_FPS,
  MOTION_TOTAL_DURATION_MS,
  MOTION_TOTAL_FRAMES,
  NARRATION_CUES,
  clamp,
  formatTimecode,
  frameToMs,
  getActiveNarrationCue,
  getChapterForMs,
  getCuesForChapter,
  getNearestNarrationCue,
  msToFrame,
  narrationToSegments,
} from '../motion/narrationScript';
import {
  readDesignPaletteFromCss,
  renderMotionFrame,
  type ScenePaletteTokens,
} from '../motion/sceneRenderer';
import {
  GEMINI_VOICES,
  MotionVoiceEngine,
  listSystemVoices,
  pickDefaultVietnameseVoiceURI,
  type SystemVoiceOption,
  type VoiceMode,
} from '../motion/voiceEngine';

const SPEED_OPTIONS = [0.75, 1.0, 1.25, 1.5, 2.0] as const;
const CANVAS_W = 1280;
const CANVAS_H = 720;

interface MotionDemoViewProps {
  onPushNarrationToEditor?: (segments: Segment[]) => void;
}

export const MotionDemoView: React.FC<MotionDemoViewProps> = ({
  onPushNarrationToEditor,
}) => {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const voiceEngineRef = useRef<MotionVoiceEngine | null>(null);
  const paletteRef = useRef<ScenePaletteTokens>(readDesignPaletteFromCss());

  // Timeline state (deterministic integer ms & 30fps frame)
  const [playing, setPlaying] = useState(false);
  const [timeMs, setTimeMs] = useState(1_200);
  const [playbackRate, setPlaybackRate] = useState<number>(1.0);
  const [reducedMotion, setReducedMotion] = useState<boolean>(() => {
    if (typeof window === 'undefined' || !window.matchMedia) return false;
    return window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  });

  // Voice & Audio controls
  const [voiceEnabled, setVoiceEnabled] = useState(true);
  const [voiceMode, setVoiceMode] = useState<VoiceMode>('browser');
  const [systemVoices, setSystemVoices] = useState<SystemVoiceOption[]>([]);
  const [selectedSystemVoice, setSelectedSystemVoice] = useState<string>('');
  const [selectedGeminiVoice, setSelectedGeminiVoice] =
    useState<typeof GEMINI_VOICES[number]['id']>('Kore');
  const [voiceVolume, setVoiceVolume] = useState(90);
  const [ambientVolume, setAmbientVolume] = useState(35);
  const [waveBars, setWaveBars] = useState<number[]>(() => Array.from({ length: 10 }, () => 0.1));

  // Gemini AI TTS generation & cache state
  const [geminiConfigured, setGeminiConfigured] = useState<boolean | null>(null);
  const [cachedCueIds, setCachedCueIds] = useState<Set<string>>(() => new Set());
  const [batchGenerating, setBatchGenerating] = useState(false);
  const [batchProgress, setBatchProgress] = useState<{ done: number; total: number }>({
    done: 0,
    total: NARRATION_CUES.length,
  });
  const [previewingCue, setPreviewingCue] = useState(false);
  const [voiceNotice, setVoiceNotice] = useState<{ kind: 'info' | 'error'; text: string } | null>(
    null,
  );
  const batchAbortRef = useRef<AbortController | null>(null);

  // Real .webm canvas + audio export state
  const [exportingWebm, setExportingWebm] = useState(false);
  const [exportElapsedSec, setExportElapsedSec] = useState(0);
  const recorderRef = useRef<MediaRecorder | null>(null);
  const exportChunksRef = useRef<Blob[]>([]);
  const exportTimerRef = useRef<number | null>(null);

  // Refs synced for animation loop without tearing down RAF
  const timeMsRef = useRef(timeMs);
  timeMsRef.current = timeMs;
  const playingRef = useRef(playing);
  playingRef.current = playing;
  const playbackRateRef = useRef(playbackRate);
  playbackRateRef.current = playbackRate;
  const voiceModeRef = useRef(voiceMode);
  voiceModeRef.current = voiceMode;
  const selectedSystemVoiceRef = useRef(selectedSystemVoice);
  selectedSystemVoiceRef.current = selectedSystemVoice;
  const selectedGeminiVoiceRef = useRef(selectedGeminiVoice);
  selectedGeminiVoiceRef.current = selectedGeminiVoice;
  const reducedMotionRef = useRef(reducedMotion);
  reducedMotionRef.current = reducedMotion;

  const currentFrame = useMemo(() => msToFrame(timeMs), [timeMs]);
  const activeChapter = useMemo(() => getChapterForMs(timeMs), [timeMs]);
  const activeCue = useMemo(() => getActiveNarrationCue(timeMs), [timeMs]);
  const displayCue = useMemo(() => activeCue ?? getNearestNarrationCue(timeMs), [activeCue, timeMs]);

  // Initialize MotionVoiceEngine once
  useEffect(() => {
    const engine = new MotionVoiceEngine();
    voiceEngineRef.current = engine;
    paletteRef.current = readDesignPaletteFromCss();

    void engine.checkGeminiStatus().then((st) => {
      setGeminiConfigured(st.configured);
    });

    const loadVoices = () => {
      const list = listSystemVoices();
      setSystemVoices(list);
      setSelectedSystemVoice((prev) => prev || pickDefaultVietnameseVoiceURI(list));
    };
    loadVoices();
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.addEventListener?.('voiceschanged', loadVoices);
    }

    const mq =
      typeof window !== 'undefined' && window.matchMedia
        ? window.matchMedia('(prefers-reduced-motion: reduce)')
        : null;
    const onMqChange = (e: MediaQueryListEvent) => setReducedMotion(e.matches);
    mq?.addEventListener?.('change', onMqChange);

    return () => {
      batchAbortRef.current?.abort();
      if (exportTimerRef.current) window.clearInterval(exportTimerRef.current);
      if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
        window.speechSynthesis.removeEventListener?.('voiceschanged', loadVoices);
      }
      mq?.removeEventListener?.('change', onMqChange);
      engine.dispose();
      voiceEngineRef.current = null;
    };
  }, []);

  // Hydrate IndexedDB cache markers whenever Gemini voice changes
  useEffect(() => {
    const engine = voiceEngineRef.current;
    if (!engine) return;
    void engine.hydrateCacheIndex(NARRATION_CUES, selectedGeminiVoice).then((ids) => {
      setCachedCueIds(ids);
    });
  }, [selectedGeminiVoice]);

  // Sync voice enable & volumes into Web Audio graph
  useEffect(() => {
    const engine = voiceEngineRef.current;
    if (!engine) return;
    engine.setVoiceEnabled(voiceEnabled);
  }, [voiceEnabled]);

  useEffect(() => {
    const engine = voiceEngineRef.current;
    if (!engine) return;
    engine.setVolumes(voiceVolume / 100, ambientVolume / 100);
  }, [voiceVolume, ambientVolume]);

  // Draw deterministic frame onto 1280x720 canvas
  const drawFrameNow = useCallback((frame: number) => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext('2d');
    if (!ctx) return;

    const ms = frameToMs(frame);
    const cue = getActiveNarrationCue(ms);
    const engine = voiceEngineRef.current;
    const bars = engine ? engine.sampleWaveformBars(10) : [];
    const peak = bars.length ? Math.max(...bars) : 0;

    renderMotionFrame(ctx, {
      frame,
      width: CANVAS_W,
      height: CANVAS_H,
      activeCue: cue,
      palette: paletteRef.current,
      reducedMotion: reducedMotionRef.current,
      speakingLevel: peak,
    });
  }, []);

  // Redraw immediately whenever timeMs or reducedMotion changes while paused
  useEffect(() => {
    drawFrameNow(msToFrame(timeMs));
  }, [timeMs, reducedMotion, drawFrameNow]);

  // Stop WebM recorder helper
  const finishWebmExport = useCallback(() => {
    if (exportTimerRef.current) {
      window.clearInterval(exportTimerRef.current);
      exportTimerRef.current = null;
    }
    const rec = recorderRef.current;
    if (rec && rec.state !== 'inactive') {
      rec.stop();
    }
  }, []);

  // Main 30fps playback + narration synchronization loop
  useEffect(() => {
    const engine = voiceEngineRef.current;
    if (!playing) {
      engine?.syncToPlayhead({
        playing: false,
        currentMs: timeMsRef.current,
        activeCue: getActiveNarrationCue(timeMsRef.current),
        mode: voiceModeRef.current,
        browserVoiceURI: selectedSystemVoiceRef.current,
        geminiVoiceName: selectedGeminiVoiceRef.current,
        playbackRate: playbackRateRef.current,
      });
      setWaveBars(Array.from({ length: 10 }, () => 0.08));
      return;
    }

    let rafId = 0;
    let lastPerf = performance.now();
    let lastUiSync = 0;
    let internalMs = timeMsRef.current;

    // Immediately trigger ambient + current cue when pressing Play
    engine?.syncToPlayhead({
      playing: true,
      currentMs: internalMs,
      activeCue: getActiveNarrationCue(internalMs),
      mode: voiceModeRef.current,
      browserVoiceURI: selectedSystemVoiceRef.current,
      geminiVoiceName: selectedGeminiVoiceRef.current,
      playbackRate: playbackRateRef.current,
      forceRestart: true,
    });

    const tick = (now: number) => {
      if (!playingRef.current) return;
      const dt = Math.min(100, Math.max(0, now - lastPerf));
      lastPerf = now;
      internalMs = clamp(
        internalMs + dt * playbackRateRef.current,
        0,
        MOTION_TOTAL_DURATION_MS,
      );
      timeMsRef.current = internalMs;

      const frame = msToFrame(internalMs);
      drawFrameNow(frame);

      engine?.syncToPlayhead({
        playing: true,
        currentMs: internalMs,
        activeCue: getActiveNarrationCue(internalMs),
        mode: voiceModeRef.current,
        browserVoiceURI: selectedSystemVoiceRef.current,
        geminiVoiceName: selectedGeminiVoiceRef.current,
        playbackRate: playbackRateRef.current,
      });

      if (now - lastUiSync >= 66) {
        lastUiSync = now;
        setTimeMs(Math.round(internalMs));
        if (engine) {
          setWaveBars(engine.sampleWaveformBars(10, now));
        }
      }

      if (internalMs >= MOTION_TOTAL_DURATION_MS) {
        setTimeMs(MOTION_TOTAL_DURATION_MS);
        setPlaying(false);
        if (recorderRef.current && recorderRef.current.state !== 'inactive') {
          finishWebmExport();
        }
        return;
      }

      rafId = window.requestAnimationFrame(tick);
    };

    rafId = window.requestAnimationFrame(tick);
    return () => {
      window.cancelAnimationFrame(rafId);
    };
  }, [playing, drawFrameNow, finishWebmExport]);

  // Deterministic seek with instant (<300ms) narration resync
  const handleSeekMs = useCallback((nextMs: number) => {
    const safeMs = clamp(Math.round(nextMs), 0, MOTION_TOTAL_DURATION_MS);
    timeMsRef.current = safeMs;
    setTimeMs(safeMs);
    const engine = voiceEngineRef.current;
    if (!engine) return;
    engine.stopNarration();
    if (playingRef.current) {
      engine.syncToPlayhead({
        playing: true,
        currentMs: safeMs,
        activeCue: getActiveNarrationCue(safeMs),
        mode: voiceModeRef.current,
        browserVoiceURI: selectedSystemVoiceRef.current,
        geminiVoiceName: selectedGeminiVoiceRef.current,
        playbackRate: playbackRateRef.current,
        forceRestart: true,
      });
    }
  }, []);

  const handleTogglePlay = () => {
    if (!playing && timeMs >= MOTION_TOTAL_DURATION_MS - 100) {
      handleSeekMs(0);
    }
    setPlaying((p) => !p);
  };

  const handleChangeSpeed = (rate: number) => {
    setPlaybackRate(rate);
    playbackRateRef.current = rate;
    if (playingRef.current && voiceEngineRef.current) {
      voiceEngineRef.current.syncToPlayhead({
        playing: true,
        currentMs: timeMsRef.current,
        activeCue: getActiveNarrationCue(timeMsRef.current),
        mode: voiceModeRef.current,
        browserVoiceURI: selectedSystemVoiceRef.current,
        geminiVoiceName: selectedGeminiVoiceRef.current,
        playbackRate: rate,
        forceRestart: true,
      });
    }
  };

  const handleSwitchVoiceMode = (mode: VoiceMode) => {
    setVoiceMode(mode);
    voiceModeRef.current = mode;
    setVoiceNotice(null);
    if (playingRef.current && voiceEngineRef.current) {
      voiceEngineRef.current.stopNarration();
      voiceEngineRef.current.syncToPlayhead({
        playing: true,
        currentMs: timeMsRef.current,
        activeCue: getActiveNarrationCue(timeMsRef.current),
        mode,
        browserVoiceURI: selectedSystemVoiceRef.current,
        geminiVoiceName: selectedGeminiVoiceRef.current,
        playbackRate: playbackRateRef.current,
        forceRestart: true,
      });
    }
  };

  const handlePreviewCurrentCue = async () => {
    const engine = voiceEngineRef.current;
    if (!engine) return;
    setVoiceNotice(null);
    setPreviewingCue(true);
    try {
      if (voiceMode === 'browser') {
        engine.setVoiceEnabled(true);
        setVoiceEnabled(true);
        engine.speakCueBrowser(displayCue, selectedSystemVoice, playbackRate);
      } else {
        engine.setVoiceEnabled(true);
        setVoiceEnabled(true);
        await engine.playCueGeminiAi(displayCue, selectedGeminiVoice, playbackRate, 0, true);
        setCachedCueIds(engine.getCachedCueIds());
        setVoiceNotice({
          kind: 'info',
          text: `Đã tạo và phát câu ${displayCue.id} bằng Gemini AI TTS (${selectedGeminiVoice}).`,
        });
      }
    } catch (err) {
      setVoiceNotice({
        kind: 'error',
        text:
          err instanceof Error
            ? err.message
            : 'Không thể tạo giọng AI. Bạn có thể chuyển sang Giọng máy để nghe ngay.',
      });
    } finally {
      setPreviewingCue(false);
    }
  };

  const handleGenerateAllAiVoices = async () => {
    const engine = voiceEngineRef.current;
    if (!engine) return;
    if (batchGenerating) {
      batchAbortRef.current?.abort();
      setBatchGenerating(false);
      return;
    }

    const controller = new AbortController();
    batchAbortRef.current = controller;
    setBatchGenerating(true);
    setVoiceNotice(null);
    setBatchProgress({ done: 0, total: NARRATION_CUES.length });

    try {
      const cached = await engine.generateAllAiVoices(
        NARRATION_CUES,
        selectedGeminiVoice,
        (done, total) => {
          setBatchProgress({ done, total });
          setCachedCueIds(engine.getCachedCueIds());
        },
        controller.signal,
      );
      setCachedCueIds(cached);
      if (!controller.signal.aborted) {
        setVoiceMode('gemini_ai');
        setVoiceNotice({
          kind: 'info',
          text: `Đã tạo và lưu cache IndexedDB đầy đủ ${cached.size}/${NARRATION_CUES.length} câu giọng AI (${selectedGeminiVoice}). Sẵn sàng phát & xuất video .webm có tiếng!`,
        });
      }
    } catch (err) {
      setVoiceNotice({
        kind: 'error',
        text:
          err instanceof Error
            ? err.message
            : 'Quá trình tạo giọng AI bị gián đoạn. Kiểm tra biến môi trường GEMINI_API_KEY trên máy chủ.',
      });
    } finally {
      setBatchGenerating(false);
      batchAbortRef.current = null;
    }
  };

  const handleToggleExportWebm = () => {
    if (exportingWebm) {
      finishWebmExport();
      return;
    }

    const canvas = canvasRef.current;
    const engine = voiceEngineRef.current;
    if (!canvas || !engine || typeof MediaRecorder === 'undefined') {
      setVoiceNotice({
        kind: 'error',
        text: 'Trình duyệt hiện tại chưa hỗ trợ MediaRecorder để xuất tệp .webm.',
      });
      return;
    }

    try {
      const videoStream = canvas.captureStream(MOTION_FPS);
      const audioStream = engine.getExportAudioStream();
      const tracks: MediaStreamTrack[] = [...videoStream.getVideoTracks()];
      if (audioStream) {
        tracks.push(...audioStream.getAudioTracks());
      }
      const combined = new MediaStream(tracks);

      const mimeCandidates = [
        'video/webm;codecs=vp9,opus',
        'video/webm;codecs=vp8,opus',
        'video/webm',
      ];
      const mimeType =
        mimeCandidates.find((m) => MediaRecorder.isTypeSupported(m)) ?? 'video/webm';

      const recorder = new MediaRecorder(combined, {
        mimeType,
        videoBitsPerSecond: 4_500_000,
      });

      exportChunksRef.current = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) {
          exportChunksRef.current.push(ev.data);
        }
      };
      recorder.onstop = () => {
        setExportingWebm(false);
        setExportElapsedSec(0);
        const blob = new Blob(exportChunksRef.current, { type: mimeType });
        if (blob.size > 0) {
          const url = URL.createObjectURL(blob);
          const a = document.createElement('a');
          a.href = url;
          a.download = `autodub-motion-demo-03m30s.webm`;
          document.body.appendChild(a);
          a.click();
          document.body.removeChild(a);
          window.setTimeout(() => URL.revokeObjectURL(url), 4000);
          setVoiceNotice({
            kind: 'info',
            text: `Đã xuất xong video mẫu có âm thanh (${(blob.size / (1024 * 1024)).toFixed(2)} MB · .webm).`,
          });
        }
      };

      recorderRef.current = recorder;
      setExportingWebm(true);
      setExportElapsedSec(0);
      setVoiceNotice({
        kind: 'info',
        text:
          voiceMode === 'gemini_ai' && cachedCueIds.size > 0
            ? 'Đang ghi hình Canvas 30fps kèm giọng AI Gemini & nhạc nền... Bấm "Dừng & Tải .webm" bất cứ lúc nào.'
            : 'Đang ghi hình Canvas 30fps kèm nhạc nền Web Audio (tạo Giọng AI để gộp cả lời thoại vào tệp .webm).',
      });

      recorder.start(500);
      if (!playingRef.current) {
        setPlaying(true);
      }
      exportTimerRef.current = window.setInterval(() => {
        setExportElapsedSec((sec) => sec + 1);
      }, 1000);
    } catch (err) {
      setExportingWebm(false);
      setVoiceNotice({
        kind: 'error',
        text: err instanceof Error ? err.message : 'Không thể bắt đầu ghi xuất .webm.',
      });
    }
  };

  const handlePushToEditor = () => {
    const segs = narrationToSegments(NARRATION_CUES);
    onPushNarrationToEditor?.(segs);
  };

  return (
    <div className="flex h-full min-h-0 flex-col gap-3.5 overflow-y-auto xl:flex-row xl:overflow-hidden">
      {/* Left/Center Main Stage + Transport + Narration Controls */}
      <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-3 overflow-y-auto xl:pr-1">
        {/* Full-Bleed 16:9 Stage Card — ZERO white side margins, shrink-0 prevents transport clipping */}
        <section
          className="shrink-0 overflow-hidden border bg-[var(--color-surface)]"
          style={{
            borderColor: 'var(--color-border)',
            borderRadius: 'var(--radius-lg)',
            boxShadow: 'var(--shadow-card)',
          }}
        >
          {/* Edge-to-edge 16:9 Canvas Wrapper */}
          <div className="relative aspect-video w-full overflow-hidden bg-[#0F172A]">
            <canvas
              ref={canvasRef}
              width={CANVAS_W}
              height={CANVAS_H}
              data-testid="motion-demo-canvas"
              data-frame={currentFrame}
              data-chapter={activeChapter.id}
              data-cue={activeCue?.id ?? 'gap'}
              className="block h-full w-full"
            />
          </div>

          {/* Slim Transport & Timeline Scrubber */}
          <div
            className="space-y-2.5 border-t px-4 py-3"
            style={{
              borderColor: 'var(--color-border)',
              backgroundColor: 'var(--color-surface)',
            }}
          >
            {/* Interactive Chapter-Segmented Scrubber */}
            <div className="flex items-center gap-3">
              <span className="w-11 shrink-0 font-mono text-[12px] font-semibold tabular-nums text-[var(--color-text-primary)]">
                {formatTimecode(timeMs)}
              </span>

              <div className="relative flex flex-1 items-center">
                {/* Chapter seam markers */}
                <div className="pointer-events-none absolute inset-x-0 top-1/2 flex h-1.5 -translate-y-1/2 overflow-hidden rounded-full bg-[var(--color-surface-stage)]">
                  <div
                    className="h-full rounded-full bg-[var(--color-accent)] transition-[width] duration-75"
                    style={{ width: `${(timeMs / MOTION_TOTAL_DURATION_MS) * 100}%` }}
                  />
                </div>
                {MOTION_CHAPTERS.slice(1).map((ch) => (
                  <span
                    key={ch.id}
                    aria-hidden="true"
                    className="pointer-events-none absolute top-1/2 h-3 w-[1.5px] -translate-y-1/2 bg-white/90"
                    style={{ left: `${(ch.start_ms / MOTION_TOTAL_DURATION_MS) * 100}%` }}
                  />
                ))}
                <input
                  type="range"
                  aria-label="Thanh tua thời gian Motion Demo 03:30"
                  min={0}
                  max={MOTION_TOTAL_DURATION_MS}
                  step={100}
                  value={timeMs}
                  onChange={(e) => handleSeekMs(Number(e.target.value))}
                  className="relative z-10 h-5 w-full cursor-pointer appearance-none bg-transparent accent-[var(--color-accent)]"
                />
              </div>

              <span className="shrink-0 font-mono text-[11.5px] tabular-nums text-[var(--color-text-secondary)]">
                03:30 · F{currentFrame}/{MOTION_TOTAL_FRAMES}
              </span>
            </div>

            {/* Playback + Speed + Export & Editor Bridge */}
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={handleTogglePlay}
                  aria-label={playing ? 'Tạm dừng video mẫu' : 'Phát video mẫu'}
                  className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] bg-[var(--color-accent)] px-3.5 text-[12.5px] font-semibold text-white transition hover:bg-[var(--color-accent-hover)]"
                  style={{ boxShadow: 'var(--shadow-accent)' }}
                >
                  {playing ? <Pause className="h-3.5 w-3.5" /> : <Play className="h-3.5 w-3.5 fill-current" />}
                  {playing ? 'Tạm dừng' : 'Phát 03:30'}
                </button>

                <button
                  type="button"
                  onClick={() => handleSeekMs(0)}
                  aria-label="Phát lại từ 00:00"
                  title="Về đầu 00:00"
                  className="inline-flex h-9 w-9 items-center justify-center rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-text-muted)] transition hover:bg-[var(--color-surface-subtle)] hover:text-[var(--color-text-primary)]"
                >
                  <RotateCcw className="h-3.5 w-3.5" />
                </button>

                {/* Playback Rate Segmented Control */}
                <div
                  role="group"
                  aria-label="Tốc độ phát"
                  className="inline-flex items-center rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface-subtle)] p-0.5"
                >
                  {SPEED_OPTIONS.map((rate) => {
                    const active = playbackRate === rate;
                    return (
                      <button
                        key={rate}
                        type="button"
                        onClick={() => handleChangeSpeed(rate)}
                        className={`rounded-[var(--radius-sm)] px-2 py-1 font-mono text-[11px] font-medium tabular-nums transition ${
                          active
                            ? 'bg-[var(--color-surface)] text-[var(--color-accent)] shadow-xs'
                            : 'text-[var(--color-text-secondary)] hover:text-[var(--color-text-primary)]'
                        }`}
                      >
                        {rate}x
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={handleToggleExportWebm}
                  className={`inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border px-3 text-[12px] font-medium transition ${
                    exportingWebm
                      ? 'border-[var(--color-danger-border)] bg-[var(--color-danger-soft)] text-[var(--color-danger)]'
                      : 'border-[var(--color-border)] bg-[var(--color-surface)] text-[var(--color-text-primary)] hover:bg-[var(--color-surface-subtle)]'
                  }`}
                >
                  {exportingWebm ? (
                    <>
                      <Square className="h-3.5 w-3.5 fill-current" />
                      Dừng &amp; Tải .webm ({exportElapsedSec}s)
                    </>
                  ) : (
                    <>
                      <Download className="h-3.5 w-3.5 text-[var(--color-accent)]" />
                      Xuất video mẫu có tiếng (.webm)
                    </>
                  )}
                </button>

                {onPushNarrationToEditor && (
                  <button
                    type="button"
                    onClick={handlePushToEditor}
                    className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--color-accent-border)] bg-[var(--color-accent-soft)] px-3 text-[12px] font-semibold text-[var(--color-accent)] transition hover:bg-blue-100/70"
                  >
                    <ArrowRightCircle className="h-3.5 w-3.5" />
                    Đẩy sang trình Biên tập AutoDub
                  </button>
                )}
              </div>
            </div>
          </div>
        </section>

        {/* Synced Vietnamese Narration & Audio Mixer Card */}
        <section
          className="shrink-0 border bg-[var(--color-surface)] p-3.5"
          style={{
            borderColor: 'var(--color-border)',
            borderRadius: 'var(--radius-lg)',
            boxShadow: 'var(--shadow-card)',
          }}
        >
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--color-border)] pb-3">
            <div className="flex items-center gap-2.5">
              <button
                type="button"
                onClick={() => setVoiceEnabled((v) => !v)}
                aria-pressed={voiceEnabled}
                aria-label={voiceEnabled ? 'Tắt giọng đọc thuyết minh' : 'Bật giọng đọc thuyết minh'}
                className={`inline-flex h-8 items-center gap-1.5 rounded-[var(--radius-md)] border px-3 text-[12px] font-semibold transition ${
                  voiceEnabled
                    ? 'border-[var(--color-success-border)] bg-[var(--color-success-soft)] text-[var(--color-success)]'
                    : 'border-[var(--color-border)] bg-[var(--color-surface-subtle)] text-[var(--color-text-secondary)]'
                }`}
              >
                {voiceEnabled ? <Volume2 className="h-3.5 w-3.5" /> : <VolumeX className="h-3.5 w-3.5" />}
                {voiceEnabled ? 'Giọng đọc đang bật' : 'Giọng đọc đang tắt'}
              </button>

              {/* Mode Switch: Browser SpeechSynthesis vs Gemini AI TTS */}
              <div
                role="tablist"
                aria-label="Chế độ giọng đọc thuyết minh"
                className="inline-flex rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface-subtle)] p-0.5"
              >
                <button
                  type="button"
                  role="tab"
                  aria-selected={voiceMode === 'browser'}
                  onClick={() => handleSwitchVoiceMode('browser')}
                  className={`rounded-[var(--radius-sm)] px-2.5 py-1 text-[11.5px] font-semibold transition ${
                    voiceMode === 'browser'
                      ? 'bg-[var(--color-surface)] text-[var(--color-accent)] shadow-xs'
                      : 'text-[var(--color-text-secondary)] hover:text-[var(--color-text-primary)]'
                  }`}
                >
                  Giọng máy (Test nhanh)
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={voiceMode === 'gemini_ai'}
                  onClick={() => handleSwitchVoiceMode('gemini_ai')}
                  className={`inline-flex items-center gap-1 rounded-[var(--radius-sm)] px-2.5 py-1 text-[11.5px] font-semibold transition ${
                    voiceMode === 'gemini_ai'
                      ? 'bg-[var(--color-surface)] text-[var(--color-accent)] shadow-xs'
                      : 'text-[var(--color-text-secondary)] hover:text-[var(--color-text-primary)]'
                  }`}
                >
                  <Sparkles className="h-3 w-3" />
                  Giọng AI (Gemini TTS)
                </button>
              </div>
            </div>

            {/* Real-time 10-bar Waveform Indicator */}
            <div className="flex items-center gap-2">
              <div
                aria-label="Biểu đồ sóng âm giọng đọc"
                className="flex h-6 items-end gap-[3px] rounded-[var(--radius-sm)] bg-[var(--color-surface-subtle)] px-2 py-1"
              >
                {waveBars.map((level, idx) => (
                  <span
                    key={idx}
                    className="w-[3px] rounded-full bg-[var(--color-accent)] transition-[height] duration-75"
                    style={{ height: `${Math.max(3, Math.round(level * 16))}px` }}
                  />
                ))}
              </div>
              <span className="text-[11px] font-medium text-[var(--color-text-secondary)]">
                Ducking tự động 25%
              </span>
            </div>
          </div>

          {/* Voice Selector + Dual Volume Sliders + AI Actions */}
          <div className="mt-3 grid grid-cols-1 gap-3 lg:grid-cols-12">
            {/* Voice Selector */}
            <div className="lg:col-span-4">
              <label
                htmlFor="motion-voice-select"
                className="mb-1 block text-[11.5px] font-medium text-[var(--color-text-secondary)]"
              >
                {voiceMode === 'browser' ? 'Giọng hệ thống (ưu tiên tiếng Việt)' : 'Giọng Gemini AI TTS'}
              </label>
              {voiceMode === 'browser' ? (
                <select
                  id="motion-voice-select"
                  value={selectedSystemVoice}
                  onChange={(e) => setSelectedSystemVoice(e.target.value)}
                  className="h-9 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface-subtle)] px-2.5 text-[12px] text-[var(--color-text-primary)] focus:border-[var(--color-accent)] focus:bg-[var(--color-surface)] focus:outline-none"
                >
                  {systemVoices.length === 0 ? (
                    <option value="">Giọng tiếng Việt mặc định (vi-VN)</option>
                  ) : (
                    systemVoices.map((v) => (
                      <option key={v.voiceURI} value={v.voiceURI}>
                        {v.isVietnamese ? '★ ' : ''}
                        {v.name} ({v.lang})
                      </option>
                    ))
                  )}
                </select>
              ) : (
                <select
                  id="motion-voice-select"
                  value={selectedGeminiVoice}
                  onChange={(e) =>
                    setSelectedGeminiVoice(e.target.value as typeof GEMINI_VOICES[number]['id'])
                  }
                  className="h-9 w-full rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface-subtle)] px-2.5 text-[12px] text-[var(--color-text-primary)] focus:border-[var(--color-accent)] focus:bg-[var(--color-surface)] focus:outline-none"
                >
                  {GEMINI_VOICES.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.label}
                    </option>
                  ))}
                </select>
              )}
            </div>

            {/* Volume Sliders */}
            <div className="grid grid-cols-2 gap-3 lg:col-span-4">
              <div>
                <div className="mb-1 flex items-center justify-between text-[11.5px]">
                  <label htmlFor="motion-voice-vol" className="font-medium text-[var(--color-text-secondary)]">
                    Giọng đọc
                  </label>
                  <span className="font-mono text-[11px] font-semibold tabular-nums text-[var(--color-text-primary)]">
                    {voiceVolume}%
                  </span>
                </div>
                <input
                  id="motion-voice-vol"
                  type="range"
                  min={0}
                  max={100}
                  value={voiceVolume}
                  onChange={(e) => setVoiceVolume(Number(e.target.value))}
                  className="h-2 w-full cursor-pointer accent-[var(--color-accent)]"
                />
              </div>

              <div>
                <div className="mb-1 flex items-center justify-between text-[11.5px]">
                  <label htmlFor="motion-ambient-vol" className="font-medium text-[var(--color-text-secondary)]">
                    Nhạc nền
                  </label>
                  <span className="font-mono text-[11px] font-semibold tabular-nums text-[var(--color-text-primary)]">
                    {ambientVolume}%
                  </span>
                </div>
                <input
                  id="motion-ambient-vol"
                  type="range"
                  min={0}
                  max={100}
                  value={ambientVolume}
                  onChange={(e) => setAmbientVolume(Number(e.target.value))}
                  className="h-2 w-full cursor-pointer accent-[var(--color-accent)]"
                />
              </div>
            </div>

            {/* Action Buttons: Preview Current Cue & Batch Generate Gemini AI Voices */}
            <div className="flex flex-wrap items-end gap-2 lg:col-span-4 lg:justify-end">
              <button
                type="button"
                disabled={previewingCue || batchGenerating}
                onClick={() => void handlePreviewCurrentCue()}
                className="inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] border border-[var(--color-border)] bg-[var(--color-surface)] px-3 text-[12px] font-medium text-[var(--color-text-primary)] transition hover:bg-[var(--color-surface-subtle)] disabled:opacity-50"
              >
                {previewingCue ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin text-[var(--color-accent)]" />
                ) : (
                  <Mic className="h-3.5 w-3.5 text-[var(--color-accent)]" />
                )}
                Nghe thử câu hiện tại
              </button>

              <button
                type="button"
                onClick={() => void handleGenerateAllAiVoices()}
                className={`inline-flex h-9 items-center gap-1.5 rounded-[var(--radius-md)] px-3 text-[12px] font-semibold transition ${
                  batchGenerating
                    ? 'border border-[var(--color-warning-border)] bg-[var(--color-warning-soft)] text-[var(--color-warning)]'
                    : 'bg-[var(--color-accent)] text-white hover:bg-[var(--color-accent-hover)]'
                }`}
              >
                {batchGenerating ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    Dừng ({batchProgress.done}/{batchProgress.total})
                  </>
                ) : (
                  <>
                    <Sparkles className="h-3.5 w-3.5" />
                    Tạo giọng AI cho toàn bộ 03:30
                  </>
                )}
              </button>
            </div>
          </div>

          {/* Batch Progress Bar */}
          {batchGenerating && (
            <div className="mt-3 space-y-1">
              <div className="flex items-center justify-between text-[11.5px] text-[var(--color-text-secondary)]">
                <span>Đang tổng hợp giọng Gemini AI &amp; lưu IndexedDB...</span>
                <span className="font-mono font-semibold tabular-nums text-[var(--color-accent)]">
                  {batchProgress.done}/{batchProgress.total} câu
                </span>
              </div>
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-[var(--color-surface-stage)]">
                <div
                  className="h-full rounded-full bg-[var(--color-accent)] transition-all duration-200"
                  style={{
                    width: `${Math.max(4, Math.round((batchProgress.done / batchProgress.total) * 100))}%`,
                  }}
                />
              </div>
            </div>
          )}

          {/* Live Synced Current Narration Text Strip */}
          <div
            className="mt-3 flex flex-col gap-1.5 rounded-[var(--radius-md)] border px-3.5 py-2.5 sm:flex-row sm:items-center sm:justify-between"
            style={{
              borderColor: 'var(--color-border)',
              backgroundColor: 'var(--color-surface-subtle)',
            }}
          >
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2 text-[11px] font-medium text-[var(--color-text-secondary)]">
                <span className="inline-flex items-center gap-1 font-mono font-semibold tabular-nums text-[var(--color-accent)]">
                  <Waves className="h-3 w-3" />
                  {displayCue.id}
                </span>
                <span className="font-mono tabular-nums">
                  {formatTimecode(displayCue.start_ms)} → {formatTimecode(displayCue.end_ms)}
                </span>
                <span>·</span>
                <span>
                  Cache AI: {cachedCueIds.size}/{NARRATION_CUES.length} câu
                </span>
                {geminiConfigured === false && (
                  <span className="text-[var(--color-warning)]">
                    · Chưa đặt GEMINI_API_KEY trên máy chủ (đang sẵn sàng Giọng máy)
                  </span>
                )}
              </div>
              <p
                data-testid="motion-current-narration"
                className="mt-1 text-[13px] font-medium leading-relaxed text-[var(--color-text-primary)]"
              >
                {displayCue.text}
              </p>
            </div>
          </div>

          {voiceNotice && (
            <div
              role="status"
              className={`mt-2.5 rounded-[var(--radius-md)] border px-3 py-2 text-[12px] font-medium ${
                voiceNotice.kind === 'error'
                  ? 'border-[var(--color-danger-border)] bg-[var(--color-danger-soft)] text-[var(--color-danger)]'
                  : 'border-[var(--color-accent-border)] bg-[var(--color-accent-soft)] text-[var(--color-accent)]'
              }`}
            >
              {voiceNotice.text}
            </div>
          )}
        </section>
      </div>

      {/* Right Streamlined 5-Chapter Sidebar */}
      <aside
        aria-label="Danh sách 5 chương Motion Demo"
        className="flex w-full shrink-0 flex-col overflow-hidden border bg-[var(--color-surface)] xl:w-[356px]"
        style={{
          borderColor: 'var(--color-border)',
          borderRadius: 'var(--radius-lg)',
          boxShadow: 'var(--shadow-card)',
        }}
      >
        <div className="border-b border-[var(--color-border)] px-4 py-3">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-[13.5px] font-semibold tracking-tight text-[var(--color-text-primary)]">
              Kịch bản 5 chương · 03:30
            </h2>
            <span className="font-mono text-[11px] font-semibold tabular-nums text-[var(--color-text-secondary)]">
              {NARRATION_CUES.length} câu
            </span>
          </div>
          <p className="mt-0.5 text-[11.5px] text-[var(--color-text-secondary)]">
            Bấm từng chương để nhảy mốc tức thì, đồng bộ lời thoại &amp; hoạt họa 30 fps
          </p>
        </div>

        <div className="flex-1 space-y-2 overflow-y-auto p-3">
          {MOTION_CHAPTERS.map((ch) => {
            const isActive = activeChapter.id === ch.id;
            const chDur = ch.end_ms - ch.start_ms;
            const chProgress = isActive
              ? clamp(((timeMs - ch.start_ms) / chDur) * 100, 0, 100)
              : timeMs >= ch.end_ms
                ? 100
                : 0;
            const chCues = getCuesForChapter(ch.id);
            const cachedInChapter = chCues.filter((c) => cachedCueIds.has(c.id)).length;
            const allAiReady = cachedInChapter === chCues.length && chCues.length > 0;

            return (
              <button
                key={ch.id}
                type="button"
                onClick={() => handleSeekMs(ch.start_ms + 1_200)}
                aria-current={isActive ? 'true' : undefined}
                className={`w-full rounded-[var(--radius-md)] border p-3 text-left transition ${
                  isActive
                    ? 'border-[var(--color-accent-border)] bg-[var(--color-accent-soft)]/70'
                    : 'border-[var(--color-border)] bg-[var(--color-surface)] hover:bg-[var(--color-surface-subtle)]'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono text-[11px] font-semibold tabular-nums text-[var(--color-accent)]">
                        {formatTimecode(ch.start_ms)}–{formatTimecode(ch.end_ms)}
                      </span>
                    </div>
                    <div className="mt-0.5 text-[13px] font-semibold text-[var(--color-text-primary)]">
                      {ch.title}
                    </div>
                  </div>

                  {/* Per-chapter Voice Readiness Badge */}
                  {allAiReady ? (
                    <span className="inline-flex shrink-0 items-center gap-1 rounded-full border border-[var(--color-success-border)] bg-[var(--color-success-soft)] px-2 py-0.5 text-[10.5px] font-semibold text-[var(--color-success)]">
                      <CheckCircle2 className="h-3 w-3" />
                      Đã tạo giọng AI
                    </span>
                  ) : cachedInChapter > 0 ? (
                    <span className="inline-flex shrink-0 items-center rounded-full border border-[var(--color-accent-border)] bg-[var(--color-accent-soft)] px-2 py-0.5 font-mono text-[10.5px] font-semibold tabular-nums text-[var(--color-accent)]">
                      AI {cachedInChapter}/{chCues.length}
                    </span>
                  ) : (
                    <span className="inline-flex shrink-0 items-center rounded-full border border-[var(--color-border)] bg-[var(--color-surface-subtle)] px-2 py-0.5 text-[10.5px] font-medium text-[var(--color-text-secondary)]">
                      Giọng máy
                    </span>
                  )}
                </div>

                <p className="mt-1 line-clamp-2 text-[11.5px] leading-relaxed text-[var(--color-text-secondary)]">
                  {ch.subtitle}
                </p>

                {/* Live Chapter Progress Bar */}
                <div className="mt-2.5 flex items-center justify-between gap-2">
                  <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-[var(--color-surface-stage)]">
                    <div
                      className="h-full rounded-full bg-[var(--color-accent)] transition-[width] duration-150"
                      style={{ width: `${Math.round(chProgress)}%` }}
                    />
                  </div>
                  <span className="font-mono text-[10.5px] font-medium tabular-nums text-[var(--color-text-secondary)]">
                    {ch.metricValue}
                  </span>
                </div>
              </button>
            );
          })}
        </div>
      </aside>
    </div>
  );
};
