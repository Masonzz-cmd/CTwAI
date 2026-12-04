import {
  MOTION_CHAPTERS,
  type MotionChapter,
  type NarrationCue,
} from './narrationScript';

export type VoiceMode = 'browser' | 'gemini_ai';

export interface GeminiVoiceOption {
  id: 'Kore' | 'Puck' | 'Charon' | 'Fenrir' | 'Zephyr';
  label: string;
  description: string;
}

export const GEMINI_VOICES: GeminiVoiceOption[] = [
  { id: 'Kore', label: 'Kore · Thuyết minh chuẩn', description: 'Giọng trong trẻo, mạch lạc cho tài liệu khoa học' },
  { id: 'Charon', label: 'Charon · Trầm ấm tài liệu', description: 'Giọng nam trầm sâu, hợp cảnh đại dương & di cư' },
  { id: 'Puck', label: 'Puck · Sôi nổi tự nhiên', description: 'Nhịp điệu năng động, hợp cảnh tốc độ & hành động' },
  { id: 'Zephyr', label: 'Zephyr · Dịu nhẹ cân bằng', description: 'Êm ái, dễ nghe cho thuyết minh dài' },
  { id: 'Fenrir', label: 'Fenrir · Hùng tráng', description: 'Mạnh mẽ, nhấn nhá giàu kịch tính' },
];

export interface SystemVoiceOption {
  voiceURI: string;
  name: string;
  lang: string;
  isVietnamese: boolean;
}

interface CachedAudioRecord {
  cacheKey: string;
  cueId: string;
  voiceName: string;
  mimeType: string;
  audioBytes: ArrayBuffer;
  createdAt: number;
}

const DB_NAME = 'autodub_motion_voice_cache_v1';
const STORE_NAME = 'tts_clips';

function fnv1aHex(input: string): string {
  let hash = 0x811c9dc5;
  for (let i = 0; i < input.length; i += 1) {
    hash ^= input.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, '0');
}

export async function computeVoiceCacheKey(
  cueId: string,
  text: string,
  voiceName: string,
): Promise<string> {
  const payload = `${cueId}|${text.trim()}|${voiceName}`;
  if (typeof crypto !== 'undefined' && crypto.subtle) {
    const encoded = new TextEncoder().encode(payload);
    const digest = await crypto.subtle.digest('SHA-256', encoded);
    return Array.from(new Uint8Array(digest))
      .map((b) => b.toString(16).padStart(2, '0'))
      .join('');
  }
  return `fnv_${fnv1aHex(payload)}_${cueId}_${voiceName}`;
}

function openCacheDb(): Promise<IDBDatabase | null> {
  if (typeof indexedDB === 'undefined') return Promise.resolve(null);
  return new Promise((resolve) => {
    try {
      const req = indexedDB.open(DB_NAME, 1);
      req.onupgradeneeded = () => {
        const db = req.result;
        if (!db.objectStoreNames.contains(STORE_NAME)) {
          db.createObjectStore(STORE_NAME, { keyPath: 'cacheKey' });
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

async function readCachedClip(cacheKey: string): Promise<CachedAudioRecord | null> {
  const db = await openCacheDb();
  if (!db) return null;
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(STORE_NAME, 'readonly');
      const store = tx.objectStore(STORE_NAME);
      const req = store.get(cacheKey);
      req.onsuccess = () => resolve((req.result as CachedAudioRecord | undefined) ?? null);
      req.onerror = () => resolve(null);
    } catch {
      resolve(null);
    }
  });
}

async function writeCachedClip(record: CachedAudioRecord): Promise<void> {
  const db = await openCacheDb();
  if (!db) return;
  return new Promise((resolve) => {
    try {
      const tx = db.transaction(STORE_NAME, 'readwrite');
      const store = tx.objectStore(STORE_NAME);
      store.put(record);
      tx.oncomplete = () => resolve();
      tx.onerror = () => resolve();
    } catch {
      resolve();
    }
  });
}

function base64ToArrayBuffer(base64: string): ArrayBuffer {
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes.buffer;
}

function hasRiffWavHeader(buffer: ArrayBuffer): boolean {
  if (buffer.byteLength < 12) return false;
  const view = new Uint8Array(buffer, 0, 4);
  return view[0] === 0x52 && view[1] === 0x49 && view[2] === 0x46 && view[3] === 0x46; // "RIFF"
}

function decodeRawPcm16ToAudioBuffer(
  ctx: AudioContext,
  pcmBuffer: ArrayBuffer,
  sampleRate = 24_000,
): AudioBuffer {
  const sampleCount = Math.floor(pcmBuffer.byteLength / 2);
  const audioBuffer = ctx.createBuffer(1, Math.max(1, sampleCount), sampleRate);
  const channelData = audioBuffer.getChannelData(0);
  const view = new DataView(pcmBuffer);
  for (let i = 0; i < sampleCount; i += 1) {
    channelData[i] = view.getInt16(i * 2, true) / 32768;
  }
  return audioBuffer;
}

export async function decodeGeminiAudioBytes(
  ctx: AudioContext,
  audioBytes: ArrayBuffer,
  sampleRate = 24_000,
): Promise<AudioBuffer> {
  const copy = audioBytes.slice(0);
  if (hasRiffWavHeader(copy)) {
    return ctx.decodeAudioData(copy);
  }
  try {
    return await ctx.decodeAudioData(copy.slice(0));
  } catch {
    return decodeRawPcm16ToAudioBuffer(ctx, copy, sampleRate);
  }
}

export function listSystemVoices(): SystemVoiceOption[] {
  if (typeof window === 'undefined' || !('speechSynthesis' in window)) return [];
  const raw = window.speechSynthesis.getVoices();
  const mapped: SystemVoiceOption[] = raw.map((v) => ({
    voiceURI: v.voiceURI,
    name: v.name,
    lang: v.lang,
    isVietnamese: v.lang.toLowerCase().startsWith('vi'),
  }));
  // Sort Vietnamese voices first
  return mapped.sort((a, b) => {
    if (a.isVietnamese !== b.isVietnamese) return a.isVietnamese ? -1 : 1;
    return a.name.localeCompare(b.name);
  });
}

export function pickDefaultVietnameseVoiceURI(voices: SystemVoiceOption[]): string {
  const vi = voices.find((v) => v.isVietnamese);
  return vi?.voiceURI ?? voices[0]?.voiceURI ?? '';
}

export interface GeminiServerStatus {
  configured: boolean;
  model: string;
}

export class MotionVoiceEngine {
  private audioCtx: AudioContext | null = null;
  private masterGain: GainNode | null = null;
  private voiceGain: GainNode | null = null;
  private ambientGain: GainNode | null = null;
  private analyser: AnalyserNode | null = null;
  private exportDest: MediaStreamAudioDestinationNode | null = null;

  // Ambient synthesis nodes
  private ambientRunning = false;
  private ambientFilter: BiquadFilterNode | null = null;
  private ambientOscA: OscillatorNode | null = null;
  private ambientOscB: OscillatorNode | null = null;
  private ambientLfo: OscillatorNode | null = null;
  private ambientNoiseNode: AudioBufferSourceNode | null = null;
  private currentBiome: MotionChapter['biome'] = 'savanna';

  // Playback state
  private activeSource: AudioBufferSourceNode | null = null;
  private memoryBuffers = new Map<string, AudioBuffer>();
  private cachedCueIds = new Set<string>();
  private voiceVolume = 0.9;
  private ambientVolume = 0.35;
  private enabled = true;
  private isSpeaking = false;
  private lastSpokenCueId: string | null = null;
  private speechSynthSpeaking = false;
  private sessionGeminiKey = '';

  private ensureAudioGraph(): AudioContext | null {
    if (typeof window === 'undefined') return null;
    if (!this.audioCtx) {
      const Ctx = window.AudioContext || (window as unknown as { webkitAudioContext: typeof AudioContext }).webkitAudioContext;
      if (!Ctx) return null;
      this.audioCtx = new Ctx();
      this.masterGain = this.audioCtx.createGain();
      this.voiceGain = this.audioCtx.createGain();
      this.ambientGain = this.audioCtx.createGain();
      this.analyser = this.audioCtx.createAnalyser();
      this.analyser.fftSize = 128;
      this.analyser.smoothingTimeConstant = 0.72;

      this.voiceGain.gain.value = this.enabled ? this.voiceVolume : 0;
      this.ambientGain.gain.value = this.ambientVolume;

      this.voiceGain.connect(this.masterGain);
      this.ambientGain.connect(this.masterGain);
      this.masterGain.connect(this.analyser);
      this.analyser.connect(this.audioCtx.destination);

      if (typeof this.audioCtx.createMediaStreamDestination === 'function') {
        this.exportDest = this.audioCtx.createMediaStreamDestination();
        this.masterGain.connect(this.exportDest);
      }
    }

    if (this.audioCtx.state === 'suspended') {
      void this.audioCtx.resume().catch(() => undefined);
    }
    return this.audioCtx;
  }

  public setSessionGeminiKey(key: string): void {
    this.sessionGeminiKey = key.trim();
  }

  public getExportAudioStream(): MediaStream | null {
    this.ensureAudioGraph();
    return this.exportDest?.stream ?? null;
  }

  public setVoiceEnabled(enabled: boolean): void {
    this.enabled = enabled;
    if (!enabled) {
      this.stopNarration();
    }
    if (this.voiceGain && this.audioCtx) {
      this.voiceGain.gain.setTargetAtTime(
        enabled ? this.voiceVolume : 0,
        this.audioCtx.currentTime,
        0.04,
      );
    }
  }

  public setVolumes(voiceVol: number, ambientVol: number): void {
    this.voiceVolume = Math.max(0, Math.min(1, voiceVol));
    this.ambientVolume = Math.max(0, Math.min(1, ambientVol));
    if (this.audioCtx && this.voiceGain && this.ambientGain) {
      const now = this.audioCtx.currentTime;
      this.voiceGain.gain.setTargetAtTime(this.enabled ? this.voiceVolume : 0, now, 0.04);
      const effectiveAmbient = this.isSpeaking ? this.ambientVolume * 0.25 : this.ambientVolume;
      this.ambientGain.gain.setTargetAtTime(effectiveAmbient, now, 0.08);
    }
  }

  private applyAmbientDucking(speaking: boolean): void {
    this.isSpeaking = speaking;
    if (!this.audioCtx || !this.ambientGain) return;
    const target = speaking ? this.ambientVolume * 0.25 : this.ambientVolume;
    this.ambientGain.gain.setTargetAtTime(target, this.audioCtx.currentTime, 0.12);
  }

  public startAmbient(biome: MotionChapter['biome']): void {
    const ctx = this.ensureAudioGraph();
    if (!ctx || !this.ambientGain) return;

    if (!this.ambientRunning) {
      // Create soft filtered brown/pink noise loop for wind / ocean / canopy breeze
      const noiseLen = ctx.sampleRate * 4;
      const noiseBuffer = ctx.createBuffer(1, noiseLen, ctx.sampleRate);
      const data = noiseBuffer.getChannelData(0);
      let lastOut = 0;
      for (let i = 0; i < noiseLen; i += 1) {
        const white = Math.random() * 2 - 1;
        lastOut = (lastOut + 0.028 * white) / 1.028;
        data[i] = lastOut * 2.2;
      }

      const noiseSrc = ctx.createBufferSource();
      noiseSrc.buffer = noiseBuffer;
      noiseSrc.loop = true;

      const filter = ctx.createBiquadFilter();
      filter.type = 'lowpass';
      filter.frequency.value = 420;
      filter.Q.value = 0.8;

      const noiseGain = ctx.createGain();
      noiseGain.gain.value = 0.22;

      noiseSrc.connect(filter);
      filter.connect(noiseGain);
      noiseGain.connect(this.ambientGain);
      noiseSrc.start();

      // Gentle warm harmonic drone pad (2 oscillators + slow LFO)
      const oscA = ctx.createOscillator();
      const oscB = ctx.createOscillator();
      oscA.type = 'sine';
      oscB.type = 'triangle';
      const padGain = ctx.createGain();
      padGain.gain.value = 0.065;

      const padFilter = ctx.createBiquadFilter();
      padFilter.type = 'lowpass';
      padFilter.frequency.value = 520;

      const lfo = ctx.createOscillator();
      const lfoGain = ctx.createGain();
      lfo.frequency.value = 0.16;
      lfoGain.gain.value = 120;
      lfo.connect(lfoGain);
      lfoGain.connect(padFilter.frequency);

      oscA.connect(padFilter);
      oscB.connect(padFilter);
      padFilter.connect(padGain);
      padGain.connect(this.ambientGain);

      oscA.start();
      oscB.start();
      lfo.start();

      this.ambientNoiseNode = noiseSrc;
      this.ambientFilter = filter;
      this.ambientOscA = oscA;
      this.ambientOscB = oscB;
      this.ambientLfo = lfo;
      this.ambientRunning = true;
    }

    this.updateAmbientBiome(biome, true);
    this.applyAmbientDucking(this.isSpeaking);
  }

  public updateAmbientBiome(biome: MotionChapter['biome'], force = false): void {
    if (!force && this.currentBiome === biome) return;
    this.currentBiome = biome;
    if (!this.audioCtx || !this.ambientRunning) return;
    const now = this.audioCtx.currentTime;

    const presets: Record<
      MotionChapter['biome'],
      { freqA: number; freqB: number; filterHz: number; lfoHz: number }
    > = {
      savanna: { freqA: 146.83, freqB: 220.0, filterHz: 460, lfoHz: 0.14 }, // D3 + A3 warm open fifth
      cheetah: { freqA: 164.81, freqB: 246.94, filterHz: 620, lfoHz: 0.85 }, // E3 + B3 rhythmic pulse
      rainforest: { freqA: 196.0, freqB: 293.66, filterHz: 780, lfoHz: 0.35 }, // G3 + D4 airy canopy
      ocean: { freqA: 98.0, freqB: 146.83, filterHz: 260, lfoHz: 0.1 }, // G2 + D3 deep ocean swell
      migration: { freqA: 130.81, freqB: 196.0, filterHz: 520, lfoHz: 0.18 }, // C3 + G3 expansive horizon
    };

    const p = presets[biome] ?? presets.savanna;
    this.ambientOscA?.frequency.setTargetAtTime(p.freqA, now, 0.35);
    this.ambientOscB?.frequency.setTargetAtTime(p.freqB, now, 0.35);
    this.ambientFilter?.frequency.setTargetAtTime(p.filterHz, now, 0.35);
    this.ambientLfo?.frequency.setTargetAtTime(p.lfoHz, now, 0.35);
  }

  public stopAmbient(): void {
    if (!this.ambientRunning) return;
    try {
      this.ambientNoiseNode?.stop();
      this.ambientOscA?.stop();
      this.ambientOscB?.stop();
      this.ambientLfo?.stop();
    } catch {
      // already stopped
    }
    this.ambientNoiseNode = null;
    this.ambientOscA = null;
    this.ambientOscB = null;
    this.ambientLfo = null;
    this.ambientFilter = null;
    this.ambientRunning = false;
  }

  public stopNarration(): void {
    this.lastSpokenCueId = null;
    this.speechSynthSpeaking = false;
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
    }
    if (this.activeSource) {
      try {
        this.activeSource.onended = null;
        this.activeSource.stop();
      } catch {
        // ignore
      }
      this.activeSource = null;
    }
    this.applyAmbientDucking(false);
  }

  public async checkGeminiStatus(): Promise<GeminiServerStatus> {
    try {
      const res = await fetch('/api/tts/gemini/status');
      if (!res.ok) {
        return { configured: false, model: 'gemini-3.8-flash-lite-tts' };
      }
      return (await res.json()) as GeminiServerStatus;
    } catch {
      return { configured: false, model: 'gemini-3.8-flash-lite-tts' };
    }
  }

  public async hydrateCacheIndex(cues: NarrationCue[], voiceName: string): Promise<Set<string>> {
    const found = new Set<string>();
    for (const cue of cues) {
      const key = await computeVoiceCacheKey(cue.id, cue.text, voiceName);
      if (this.memoryBuffers.has(key)) {
        found.add(cue.id);
        continue;
      }
      const rec = await readCachedClip(key);
      if (rec && rec.audioBytes.byteLength > 0) {
        found.add(cue.id);
      }
    }
    this.cachedCueIds = found;
    return new Set(found);
  }

  public getCachedCueIds(): Set<string> {
    return new Set(this.cachedCueIds);
  }

  public async fetchOrLoadGeminiClip(
    cue: NarrationCue,
    voiceName: string,
    abortSignal?: AbortSignal,
  ): Promise<AudioBuffer> {
    const ctx = this.ensureAudioGraph();
    if (!ctx) {
      throw new Error('Trình duyệt không hỗ trợ Web Audio API.');
    }

    const cacheKey = await computeVoiceCacheKey(cue.id, cue.text, voiceName);
    const inMem = this.memoryBuffers.get(cacheKey);
    if (inMem) {
      this.cachedCueIds.add(cue.id);
      return inMem;
    }

    const cached = await readCachedClip(cacheKey);
    if (cached && cached.audioBytes.byteLength > 0) {
      const decoded = await decodeGeminiAudioBytes(ctx, cached.audioBytes, 24_000);
      this.memoryBuffers.set(cacheKey, decoded);
      this.cachedCueIds.add(cue.id);
      return decoded;
    }

    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
    };
    if (this.sessionGeminiKey) {
      headers['X-Gemini-Session-Key'] = this.sessionGeminiKey;
    }

    const res = await fetch('/api/tts/gemini', {
      method: 'POST',
      headers,
      signal: abortSignal,
      body: JSON.stringify({
        text: cue.text,
        voiceName,
        mood: cue.mood,
      }),
    });

    const data = (await res.json().catch(() => ({}))) as {
      audioBase64?: string;
      mimeType?: string;
      sampleRate?: number;
      error?: string;
    };

    if (!res.ok || !data.audioBase64) {
      throw new Error(
        data.error || `Không thể tạo giọng AI (HTTP ${res.status}).`,
      );
    }

    const rawBytes = base64ToArrayBuffer(data.audioBase64);
    const decoded = await decodeGeminiAudioBytes(ctx, rawBytes, data.sampleRate ?? 24_000);

    await writeCachedClip({
      cacheKey,
      cueId: cue.id,
      voiceName,
      mimeType: data.mimeType || 'audio/wav',
      audioBytes: rawBytes,
      createdAt: Date.now(),
    });

    this.memoryBuffers.set(cacheKey, decoded);
    this.cachedCueIds.add(cue.id);
    return decoded;
  }

  public async generateAllAiVoices(
    cues: NarrationCue[],
    voiceName: string,
    onProgress: (completed: number, total: number, cueId: string) => void,
    abortSignal?: AbortSignal,
  ): Promise<Set<string>> {
    let done = 0;
    for (const cue of cues) {
      if (abortSignal?.aborted) break;
      await this.fetchOrLoadGeminiClip(cue, voiceName, abortSignal);
      done += 1;
      onProgress(done, cues.length, cue.id);
    }
    return new Set(this.cachedCueIds);
  }

  public speakCueBrowser(
    cue: NarrationCue,
    voiceURI: string,
    playbackRate: number,
  ): void {
    if (!this.enabled) return;
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;

    window.speechSynthesis.cancel();
    const utterance = new SpeechSynthesisUtterance(cue.text);
    utterance.lang = 'vi-VN';
    utterance.rate = Math.max(0.6, Math.min(2.0, playbackRate));
    utterance.volume = this.voiceVolume;
    utterance.pitch = cue.mood === 'dramatic' ? 0.94 : cue.mood === 'energetic' ? 1.05 : 1.0;

    const voices = window.speechSynthesis.getVoices();
    const chosen =
      voices.find((v) => v.voiceURI === voiceURI) ??
      voices.find((v) => v.lang.toLowerCase().startsWith('vi'));
    if (chosen) {
      utterance.voice = chosen;
    }

    utterance.onstart = () => {
      this.speechSynthSpeaking = true;
      this.applyAmbientDucking(true);
    };
    utterance.onend = () => {
      this.speechSynthSpeaking = false;
      this.applyAmbientDucking(false);
    };
    utterance.onerror = () => {
      this.speechSynthSpeaking = false;
      this.applyAmbientDucking(false);
    };

    this.lastSpokenCueId = cue.id;
    this.speechSynthSpeaking = true;
    this.applyAmbientDucking(true);
    window.speechSynthesis.speak(utterance);
  }

  public async playCueGeminiAi(
    cue: NarrationCue,
    voiceName: string,
    playbackRate: number,
    offsetSec = 0,
    allowNetworkFetch = true,
  ): Promise<boolean> {
    if (!this.enabled) return false;
    const ctx = this.ensureAudioGraph();
    if (!ctx || !this.voiceGain) return false;

    const cacheKey = await computeVoiceCacheKey(cue.id, cue.text, voiceName);
    let buffer = this.memoryBuffers.get(cacheKey);
    if (!buffer) {
      const cached = await readCachedClip(cacheKey);
      if (cached && cached.audioBytes.byteLength > 0) {
        buffer = await decodeGeminiAudioBytes(ctx, cached.audioBytes, 24_000);
        this.memoryBuffers.set(cacheKey, buffer);
        this.cachedCueIds.add(cue.id);
      } else if (allowNetworkFetch) {
        buffer = await this.fetchOrLoadGeminiClip(cue, voiceName);
      } else {
        return false;
      }
    }

    if (this.activeSource) {
      try {
        this.activeSource.onended = null;
        this.activeSource.stop();
      } catch {
        // ignore
      }
      this.activeSource = null;
    }

    const src = ctx.createBufferSource();
    src.buffer = buffer;
    src.playbackRate.value = Math.max(0.75, Math.min(2.0, playbackRate));
    src.connect(this.voiceGain);

    const safeOffset = Math.max(0, Math.min(offsetSec, Math.max(0, buffer.duration - 0.05)));
    this.lastSpokenCueId = cue.id;
    this.activeSource = src;
    this.applyAmbientDucking(true);

    src.onended = () => {
      if (this.activeSource === src) {
        this.activeSource = null;
        this.applyAmbientDucking(false);
      }
    };

    src.start(0, safeOffset);
    return true;
  }

  /**
   * Synchronize audio narration on every playhead step or seek (< 300 ms latency).
   */
  public syncToPlayhead(params: {
    playing: boolean;
    currentMs: number;
    activeCue: NarrationCue | null;
    mode: VoiceMode;
    browserVoiceURI: string;
    geminiVoiceName: string;
    playbackRate: number;
    forceRestart?: boolean;
  }): void {
    const {
      playing,
      currentMs,
      activeCue,
      mode,
      browserVoiceURI,
      geminiVoiceName,
      playbackRate,
      forceRestart = false,
    } = params;

    const chapter =
      MOTION_CHAPTERS.find((c) => currentMs >= c.start_ms && currentMs < c.end_ms) ??
      MOTION_CHAPTERS[MOTION_CHAPTERS.length - 1];

    if (playing) {
      this.startAmbient(chapter.biome);
    } else {
      this.stopNarration();
      this.stopAmbient();
      return;
    }

    if (!this.enabled || !activeCue) {
      if (!activeCue && this.lastSpokenCueId !== null) {
        this.lastSpokenCueId = null;
      }
      return;
    }

    if (!forceRestart && this.lastSpokenCueId === activeCue.id) {
      return;
    }

    if (mode === 'browser') {
      this.speakCueBrowser(activeCue, browserVoiceURI, playbackRate);
    } else {
      const offsetSec = Math.max(0, (currentMs - activeCue.start_ms) / 1000);
      this.lastSpokenCueId = activeCue.id;
      void this.playCueGeminiAi(activeCue, geminiVoiceName, playbackRate, offsetSec, false)
        .then((playedAi) => {
          // If AI clip is not cached yet during continuous play, fallback immediately to browser speech so audio never goes silent
          if (!playedAi && this.enabled && this.lastSpokenCueId === activeCue.id) {
            this.speakCueBrowser(activeCue, browserVoiceURI, playbackRate);
          }
        })
        .catch(() => {
          if (this.enabled) {
            this.speakCueBrowser(activeCue, browserVoiceURI, playbackRate);
          }
        });
    }
  }

  /**
   * Returns 10 real-time normalized amplitude bars [0..1] for the waveform visualizer.
   */
  public sampleWaveformBars(barCount = 10, nowMs = performance.now()): number[] {
    const bars: number[] = [];
    if (this.analyser && this.audioCtx && this.audioCtx.state === 'running') {
      const freq = new Uint8Array(this.analyser.frequencyBinCount);
      this.analyser.getByteFrequencyData(freq);
      const step = Math.max(1, Math.floor(freq.length / barCount));
      let hasEnergy = false;
      for (let i = 0; i < barCount; i += 1) {
        const val = freq[Math.min(freq.length - 1, i * step)] / 255;
        if (val > 0.04) hasEnergy = true;
        bars.push(val);
      }
      if (hasEnergy) {
        return bars;
      }
    }

    // SpeechSynthesis outputs outside Web Audio AnalyserNode; reflect live speaking cadence cleanly
    if (this.speechSynthSpeaking && this.enabled) {
      const t = nowMs / 120;
      return Array.from({ length: barCount }, (_, i) => {
        const wave = 0.32 + 0.52 * Math.abs(Math.sin(t + i * 0.65) * Math.cos(t * 0.7 - i * 0.3));
        return Math.min(1, wave * Math.max(0.3, this.voiceVolume));
      });
    }

    return Array.from({ length: barCount }, () => 0.08);
  }

  public isCurrentlySpeaking(): boolean {
    return this.isSpeaking || this.speechSynthSpeaking;
  }

  public dispose(): void {
    this.stopNarration();
    this.stopAmbient();
    if (this.audioCtx) {
      void this.audioCtx.close().catch(() => undefined);
      this.audioCtx = null;
    }
  }
}
