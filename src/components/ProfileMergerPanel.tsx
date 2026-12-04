import { useMemo, useState } from 'react';
import { PROFILES_BY_NAME } from '../data/m0Files';
import {
  deepMerge,
  recommendProfile,
  validateSegmentMs,
  type ProfileName,
} from '../utils/m0Logic';

const DEFAULT_OVERRIDE_JSON = `{
  "translate": {
    "engine": "translate.echo"
  },
  "tts": {
    "engine": "tts.dummy"
  },
  "review": {
    "enabled": true
  },
  "compose": {
    "burn_subtitles": true
  }
}`;

export function ProfileMergerPanel() {
  const [vramGb, setVramGb] = useState<number>(8);
  const [manualProfile, setManualProfile] = useState<ProfileName | 'auto'>('auto');
  const [overrideText, setOverrideText] = useState<string>(DEFAULT_OVERRIDE_JSON);

  // Integer millisecond schema validator demo
  const [startMsInput, setStartMsInput] = useState<string>('1200');
  const [endMsInput, setEndMsInput] = useState<string>('4850');

  const recommended = recommendProfile(vramGb);
  const activeProfileName: ProfileName =
    manualProfile === 'auto' ? recommended : manualProfile;
  const baseProfile = PROFILES_BY_NAME[activeProfileName];

  const mergeState = useMemo(() => {
    try {
      const parsed: unknown = JSON.parse(overrideText);
      if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
        return {
          error: 'Overrides must be a JSON object (dictionary).',
          merged: baseProfile,
        };
      }
      return {
        error: null,
        merged: deepMerge(baseProfile, parsed as Record<string, unknown>),
      };
    } catch (err) {
      return {
        error: err instanceof Error ? err.message : 'Invalid JSON syntax.',
        merged: baseProfile,
      };
    }
  }, [baseProfile, overrideText]);

  const msValidation = useMemo(() => {
    const startVal = Number(startMsInput);
    const endVal = Number(endMsInput);
    return validateSegmentMs(
      startMsInput.trim() === '' ? NaN : startVal,
      endMsInput.trim() === '' ? NaN : endVal,
    );
  }, [endMsInput, startMsInput]);

  return (
    <div className="space-y-8">
      <section className="border-b border-slate-200 pb-6">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Hardware Profiles &amp; deep_merge Simulator
        </h1>
        <p className="mt-1.5 max-w-2xl text-sm text-slate-600">
          Inspect how <span className="font-mono text-slate-800">engine/core/config.py</span> selects
          a baseline profile from GPU VRAM and applies project overrides via non-mutating{' '}
          <span className="font-mono text-slate-800">deep_merge(profile, project.overrides)</span>.
        </p>
      </section>

      <section className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="space-y-5 rounded-lg border border-slate-200 bg-white p-5 lg:col-span-5">
          <div className="space-y-2">
            <div className="flex items-baseline justify-between">
              <label htmlFor="vram-slider" className="text-sm font-semibold text-slate-900">
                Simulated GPU VRAM
              </label>
              <span className="font-mono text-sm font-semibold tabular-nums text-blue-700" data-testid="vram-readout">
                {vramGb} GB → {recommended}
              </span>
            </div>
            <input
              id="vram-slider"
              type="range"
              min={0}
              max={24}
              step={1}
              value={vramGb}
              onChange={(e) => setVramGb(Number(e.target.value))}
              className="w-full accent-blue-700"
            />
            <div className="flex justify-between font-mono text-xs text-slate-500">
              <span>0 GB (light)</span>
              <span>6 GB (balanced)</span>
              <span>12 GB (power)</span>
              <span>24 GB</span>
            </div>
          </div>

          <div className="space-y-2 border-t border-slate-100 pt-4">
            <span className="block text-xs font-medium text-slate-700">Profile Selection Mode</span>
            <div className="flex flex-wrap gap-1.5" role="group" aria-label="Profile selection">
              {(['auto', 'light', 'balanced', 'power'] as const).map((option) => (
                <button
                  key={option}
                  type="button"
                  onClick={() => setManualProfile(option)}
                  aria-pressed={manualProfile === option}
                  className={`rounded-md border px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap shrink-0 ${
                    manualProfile === option
                      ? 'border-blue-700 bg-blue-700 text-white'
                      : 'border-slate-300 bg-white text-slate-700 hover:bg-slate-50'
                  }`}
                >
                  {option === 'auto' ? `Auto (${recommended})` : option}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-2 border-t border-slate-100 pt-4">
            <div className="flex items-center justify-between">
              <label htmlFor="overrides-editor" className="text-xs font-semibold text-slate-800">
                project.overrides (JSON)
              </label>
              <button
                type="button"
                onClick={() => setOverrideText(DEFAULT_OVERRIDE_JSON)}
                className="text-xs font-medium text-blue-700 hover:underline"
              >
                Reset
              </button>
            </div>
            <textarea
              id="overrides-editor"
              rows={12}
              value={overrideText}
              onChange={(e) => setOverrideText(e.target.value)}
              spellCheck={false}
              className="w-full rounded-md border border-slate-300 bg-slate-50 p-3 font-mono text-xs leading-relaxed text-slate-900 focus:border-blue-600 focus:bg-white focus:outline-none"
            />
            {mergeState.error && (
              <p role="alert" className="text-xs font-medium text-red-700">
                JSON error: {mergeState.error}
              </p>
            )}
          </div>
        </div>

        <div className="flex flex-col rounded-lg border border-slate-200 bg-white lg:col-span-7">
          <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3">
            <h2 className="text-sm font-semibold text-slate-900">
              Resolved Config: engine/profiles/{activeProfileName}.json + overrides
            </h2>
            <span className="font-mono text-xs text-slate-500">immutable deep_merge</span>
          </div>
          <pre
            data-testid="merged-config-output"
            className="max-h-[500px] flex-1 overflow-auto rounded-b-lg bg-slate-950 p-5 font-mono text-xs leading-relaxed text-slate-100"
          >
            {JSON.stringify(mergeState.merged, null, 2)}
          </pre>
        </div>
      </section>

      <section className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex flex-col gap-4 md:flex-row md:items-end md:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              Strict Integer Millisecond Contract Tester
            </h2>
            <p className="mt-0.5 text-xs text-slate-600">
              Pydantic v2 <span className="font-mono">MsTimestamp</span> rejects float seconds (e.g.{' '}
              <span className="font-mono">1.5</span>) and inverted intervals (<span className="font-mono">end_ms &lt;= start_ms</span>).
            </p>
          </div>
          <div className="flex flex-wrap items-end gap-3">
            <label className="space-y-1">
              <span className="block text-xs font-medium text-slate-700">start_ms</span>
              <input
                type="text"
                value={startMsInput}
                onChange={(e) => setStartMsInput(e.target.value)}
                className="w-28 rounded-md border border-slate-300 px-2.5 py-1.5 font-mono text-xs tabular-nums text-slate-900"
              />
            </label>
            <label className="space-y-1">
              <span className="block text-xs font-medium text-slate-700">end_ms</span>
              <input
                type="text"
                value={endMsInput}
                onChange={(e) => setEndMsInput(e.target.value)}
                className="w-28 rounded-md border border-slate-300 px-2.5 py-1.5 font-mono text-xs tabular-nums text-slate-900"
              />
            </label>
            <div className="pb-1.5 text-xs font-medium">
              {msValidation.valid ? (
                <span className="font-mono text-emerald-700">
                  Valid · duration_ms = {msValidation.durationMs} ms
                </span>
              ) : (
                <span className="text-red-700">Rejected · {msValidation.error}</span>
              )}
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
