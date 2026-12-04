import lightProfile from '../../engine/profiles/light.json';
import balancedProfile from '../../engine/profiles/balanced.json';
import powerProfile from '../../engine/profiles/power.json';
import complianceLedger from '../../compliance/third_party_licenses.json';

import pyprojectRaw from '../../pyproject.toml?raw';
import requirementsRaw from '../../requirements-core.txt?raw';
import engineInitRaw from '../../engine/__init__.py?raw';
import coreInitRaw from '../../engine/core/__init__.py?raw';
import contractsInitRaw from '../../engine/contracts/__init__.py?raw';
import storageInitRaw from '../../engine/storage/__init__.py?raw';
import lightRaw from '../../engine/profiles/light.json?raw';
import balancedRaw from '../../engine/profiles/balanced.json?raw';
import powerRaw from '../../engine/profiles/power.json?raw';
import configRaw from '../../engine/core/config.py?raw';
import hardwareProbeRaw from '../../engine/core/hardware_probe.py?raw';
import schemasRaw from '../../engine/contracts/schemas.py?raw';
import pluginBaseRaw from '../../engine/contracts/plugin_base.py?raw';
import pluginRegistryRaw from '../../engine/contracts/plugin_registry.py?raw';
import projectStoreRaw from '../../engine/storage/project_store.py?raw';
import complianceRaw from '../../compliance/third_party_licenses.json?raw';
import makeFixtureRaw from '../../tests/make_fixture_video.py?raw';
import testM0Raw from '../../tests/test_m0_contracts.py?raw';

import type { LicenseLedgerEntry, ProfileName } from '../utils/m0Logic';

export interface M0SourceFile {
  path: string;
  group: string;
  language: 'python' | 'json' | 'toml' | 'text';
  summary: string;
  content: string;
}

export const PROFILES_BY_NAME: Record<ProfileName, Record<string, unknown>> = {
  light: lightProfile as Record<string, unknown>,
  balanced: balancedProfile as Record<string, unknown>,
  power: powerProfile as Record<string, unknown>,
};

export const COMPLIANCE_ENTRIES: LicenseLedgerEntry[] =
  complianceLedger.entries as LicenseLedgerEntry[];

export const COMPLIANCE_POLICY = complianceLedger.policy;

export const M0_SOURCE_FILES: M0SourceFile[] = [
  {
    path: 'pyproject.toml',
    group: 'Root & Packaging',
    language: 'toml',
    summary: 'Python 3.11+ package metadata, zero-heavy core dependencies, and pytest configuration.',
    content: pyprojectRaw,
  },
  {
    path: 'requirements-core.txt',
    group: 'Root & Packaging',
    language: 'text',
    summary: 'Minimal core requirements without PyTorch, CUDA, or PaddlePaddle.',
    content: requirementsRaw,
  },
  {
    path: 'engine/contracts/schemas.py',
    group: 'Contracts & Registry',
    language: 'python',
    summary: 'Pydantic v2 schemas enforcing strict integer millisecond timestamps and compliance models.',
    content: schemasRaw,
  },
  {
    path: 'engine/contracts/plugin_base.py',
    group: 'Contracts & Registry',
    language: 'python',
    summary: 'Abstract PluginBase contract with healthcheck(), load(device), unload(), and find_spec() checks.',
    content: pluginBaseRaw,
  },
  {
    path: 'engine/contracts/plugin_registry.py',
    group: 'Contracts & Registry',
    language: 'python',
    summary: 'Lazy AST plugin discovery and 2-lock commercial edition gate backed by third_party_licenses.json.',
    content: pluginRegistryRaw,
  },
  {
    path: 'engine/core/config.py',
    group: 'Core & Hardware',
    language: 'python',
    summary: 'Immutable deep_merge(), VRAM profile recommendation, and AUTODUB_EDITION parsing.',
    content: configRaw,
  },
  {
    path: 'engine/core/hardware_probe.py',
    group: 'Core & Hardware',
    language: 'python',
    summary: 'Windows-safe FFmpeg/ffprobe discovery, GPL detection, 1-frame encoder verification, and quality flags.',
    content: hardwareProbeRaw,
  },
  {
    path: 'engine/storage/project_store.py',
    group: 'Storage',
    language: 'python',
    summary: 'Atomic UTF-8 JSON persistence via same-directory .tmp + os.replace() with Windows lock retry.',
    content: projectStoreRaw,
  },
  {
    path: 'engine/profiles/light.json',
    group: 'Hardware Profiles',
    language: 'json',
    summary: 'Profile for GPUs under 6 GB VRAM or CPU-only systems.',
    content: lightRaw,
  },
  {
    path: 'engine/profiles/balanced.json',
    group: 'Hardware Profiles',
    language: 'json',
    summary: 'Profile for mid-range GPUs with 6 GB to 12 GB VRAM.',
    content: balancedRaw,
  },
  {
    path: 'engine/profiles/power.json',
    group: 'Hardware Profiles',
    language: 'json',
    summary: 'Profile for workstation GPUs with 12 GB VRAM or more.',
    content: powerRaw,
  },
  {
    path: 'compliance/third_party_licenses.json',
    group: 'Compliance',
    language: 'json',
    summary: 'Master license ledger separating code_license_spdx, weights_license_spdx, commercial_ok, and license_verified.',
    content: complianceRaw,
  },
  {
    path: 'tests/make_fixture_video.py',
    group: 'Tests & Gate M0',
    language: 'python',
    summary: 'Synthetic 1280x720 MP4 fixture generator using dynamically probed FFmpeg encoders.',
    content: makeFixtureRaw,
  },
  {
    path: 'tests/test_m0_contracts.py',
    group: 'Tests & Gate M0',
    language: 'python',
    summary: 'Automated pytest Verification Gate M0 suite covering all M0 invariants.',
    content: testM0Raw,
  },
  {
    path: 'engine/__init__.py',
    group: 'Package Initializers',
    language: 'python',
    summary: 'Top-level engine package version export.',
    content: engineInitRaw,
  },
  {
    path: 'engine/core/__init__.py',
    group: 'Package Initializers',
    language: 'python',
    summary: 'Core config and hardware probe exports.',
    content: coreInitRaw,
  },
  {
    path: 'engine/contracts/__init__.py',
    group: 'Package Initializers',
    language: 'python',
    summary: 'Data contract, plugin base, and registry exports.',
    content: contractsInitRaw,
  },
  {
    path: 'engine/storage/__init__.py',
    group: 'Package Initializers',
    language: 'python',
    summary: 'Atomic ProjectStore exports.',
    content: storageInitRaw,
  },
];

export const PIPELINE_STAGES = [
  { index: 1, name: 'Ingest', role: 'Probe media streams, normalize metadata, initialize workspace' },
  { index: 2, name: 'Transcribe', role: 'Extract timed dialogue via ASR, isolated OCR, or SRT import' },
  { index: 3, name: 'Translate', role: 'Two-pass JSON translation with Glossary (API, Local, Recap, Reaction)' },
  { index: 4, name: 'Review', role: 'Mandatory pause checkpoint (PauseRequested) before TTS cost' },
  { index: 5, name: 'Separate', role: 'Split dialogue vocals from background music and SFX' },
  { index: 6, name: 'Synthesize', role: 'Segment-hashed hybrid TTS cached in cache/04_tts/{input_hash}.wav' },
  { index: 7, name: 'Align', role: 'Pure plan_fit timing calculation, silence trim, and loudness match' },
  { index: 8, name: 'Inpaint', role: 'ROI-hashed hardsub cleaning cached in cache/05_clean/{roi_hash}.mp4' },
  { index: 9, name: 'Compose', role: 'Mix audio stems, burn .ass subtitles, and hardware-encode final MP4' },
];

export const MILESTONES = [
  {
    id: 'M0',
    title: 'Core Foundation, Profiles, Contracts & Legal Gate',
    status: 'Current Deliverable',
    gate: 'pytest tests/test_m0_contracts.py passes 100%, FFmpeg/encoder detected, commercial gate blocks unverified plugins.',
  },
  {
    id: 'M1',
    title: '9-Stage Pipeline & End-to-End CLI',
    status: 'Queued (After Gate M0)',
    gate: 'pytest tests/test_align.py tests/test_pipeline_e2e.py passes with echo/dummy plugins + CLI run on 15s fixture.',
  },
  {
    id: 'M2',
    title: 'FastAPI Server, SQLite Batch Queue & WebSocket',
    status: 'Queued',
    gate: 'pytest tests/test_queue.py passes + taskkill /F crash recovery resumes interrupted stage.',
  },
  {
    id: 'M3',
    title: 'Desktop UI (React + Vite + pywebview)',
    status: 'Queued',
    gate: 'ROI canvas drawing, bilingual segment editing, and partial re-export verified on Windows.',
  },
  {
    id: 'M4',
    title: 'Offline Extensions & Recap / Reaction Modes',
    status: 'Queued',
    gate: 'Offline run with Supertonic TTS, ONNX vocal split, isolated PaddleOCR .venv, and VRAM unload.',
  },
  {
    id: 'M5',
    title: 'Optional Plugins & Release Compliance Packager',
    status: 'Queued',
    gate: 'Full regression suite + scripts/check_compliance.py blocks non-commercial, unverified, and GPL binaries.',
  },
];

export const WINDOWS_GATE_COMMANDS = {
  setup: `# 1. Create and activate Python 3.11+ virtual environment (PowerShell)
py -3.11 -m venv .venv
.\\.venv\\Scripts\\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements-core.txt`,
  verifyGate: `# 2. Run Verification Gate M0 (Personal + Commercial checks)
pytest tests/test_m0_contracts.py`,
  probeHardware: `# 3. Inspect detected FFmpeg, GPU VRAM, and recommended profile
python -c "from engine.core.hardware_probe import probe_hardware; print(probe_hardware().model_dump_json(indent=2))"`,
  generateFixture: `# 4. Generate 15-second deterministic test video fixture
python -m tests.make_fixture_video --output tests/fixtures/sample_15s.mp4 --duration 15`,
  commercialGateCheck: `# 5. Verify commercial edition blocks unverified plugins
$env:AUTODUB_EDITION="commercial"
python -c "from engine.core.hardware_probe import probe_hardware; r = probe_hardware(); print('Edition:', r.edition.value, '| Selected encoder:', r.selected_encoder, '| FFmpeg GPL:', r.ffmpeg_is_gpl)"
Remove-Item Env:AUTODUB_EDITION`,
};
