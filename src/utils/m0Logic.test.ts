import test from 'node:test';
import assert from 'node:assert/strict';
import {
  deepMerge,
  evaluateLicenseGate,
  recommendProfile,
  validateSegmentMs,
} from './m0Logic';

test('deepMerge recursively merges overrides without mutating base', () => {
  const base = {
    name: 'light',
    asr: { model_size: 'base', device: 'cpu', vad_filter: true },
    compose: { burn_subtitles: true },
  };
  const merged = deepMerge(base, {
    asr: { model_size: 'small' },
    compose: { burn_subtitles: false },
  });

  assert.equal((merged.asr as Record<string, unknown>).model_size, 'small');
  assert.equal((merged.asr as Record<string, unknown>).device, 'cpu');
  assert.equal((merged.compose as Record<string, unknown>).burn_subtitles, false);
  // Original base object remains untouched
  assert.equal(base.asr.model_size, 'base');
  assert.equal(base.compose.burn_subtitles, true);
});

test('recommendProfile maps VRAM tiers per MASTER.md thresholds', () => {
  assert.equal(recommendProfile(null), 'light');
  assert.equal(recommendProfile(0), 'light');
  assert.equal(recommendProfile(5.9), 'light');
  assert.equal(recommendProfile(6), 'balanced');
  assert.equal(recommendProfile(11.9), 'balanced');
  assert.equal(recommendProfile(12), 'power');
  assert.equal(recommendProfile(24), 'power');
});

test('evaluateLicenseGate enforces 2-lock rule in commercial edition', () => {
  assert.equal(
    evaluateLicenseGate(
      { plugin_id: 'translate.echo', commercial_ok: true, license_verified: true, in_ledger: true },
      'commercial',
    ).allowed,
    true,
  );

  const unverified = evaluateLicenseGate(
    { plugin_id: 'asr.faster_whisper', commercial_ok: true, license_verified: false, in_ledger: true },
    'commercial',
  );
  assert.equal(unverified.allowed, false);
  assert.equal(unverified.statusLabel, 'Blocked (Unverified)');

  const nonCommercial = evaluateLicenseGate(
    { plugin_id: 'tts.edge', commercial_ok: false, license_verified: false, in_ledger: true },
    'commercial',
  );
  assert.equal(nonCommercial.allowed, false);
  assert.equal(nonCommercial.statusLabel, 'Blocked (Non-Commercial)');

  const unlisted = evaluateLicenseGate(
    { plugin_id: 'tts.mystery', commercial_ok: true, license_verified: true, in_ledger: false },
    'commercial',
  );
  assert.equal(unlisted.allowed, false);
  assert.equal(unlisted.statusLabel, 'Blocked (Unlisted)');

  assert.equal(
    evaluateLicenseGate(
      { plugin_id: 'tts.edge', commercial_ok: false, license_verified: false, in_ledger: true },
      'personal',
    ).allowed,
    true,
  );
});

test('validateSegmentMs rejects float seconds and inverted ranges', () => {
  assert.deepEqual(validateSegmentMs(1000, 3500), {
    valid: true,
    durationMs: 2500,
    error: null,
  });
  assert.equal(validateSegmentMs(1.5, 3000).valid, false);
  assert.equal(validateSegmentMs(4000, 4000).valid, false);
  assert.equal(validateSegmentMs(-10, 500).valid, false);
});
