import { useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { WINDOWS_GATE_COMMANDS } from '../data/m0Files';

const COMMAND_BLOCKS: { id: keyof typeof WINDOWS_GATE_COMMANDS; title: string; detail: string }[] = [
  {
    id: 'setup',
    title: '01. Install Zero-Heavy Core Dependencies',
    detail: 'Creates an isolated Python 3.11+ virtual environment with Pydantic v2 and pytest.',
  },
  {
    id: 'verifyGate',
    title: '02. Run Automated Verification Gate M0',
    detail: 'Executes all contract, atomic storage, hardware probe, and 2-lock edition tests.',
  },
  {
    id: 'probeHardware',
    title: '03. Inspect Detected FFmpeg, GPU VRAM & Encoder',
    detail: 'Outputs JSON report showing active FFmpeg path, GPL status, VRAM, and recommended profile.',
  },
  {
    id: 'generateFixture',
    title: '04. Generate 15-Second Synthetic Fixture Video',
    detail: 'Creates tests/fixtures/sample_15s.mp4 using the dynamically probed H.264 encoder.',
  },
  {
    id: 'commercialGateCheck',
    title: '05. Verify Commercial Mode Encoder Exclusion',
    detail: 'Confirms AUTODUB_EDITION=commercial never selects GPL libx264.',
  },
];

export function VerificationGatePanel() {
  const [copiedId, setCopiedId] = useState<string | null>(null);

  async function copyText(id: string, text: string) {
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      // Fallback visual confirmation in restricted iframe clipboard contexts
    }
    setCopiedId(id);
    window.setTimeout(() => setCopiedId(null), 1800);
  }

  return (
    <div className="space-y-8">
      <section className="border-b border-slate-200 pb-6">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Windows 10/11 PowerShell Verification Gate (M0)
        </h1>
        <p className="mt-1.5 max-w-2xl text-sm text-slate-600">
          Run these PowerShell commands inside the <span className="font-mono">autodub-studio</span>{' '}
          directory on Windows 10/11 64-bit before advancing to Milestone M1.
        </p>
      </section>

      <section className="space-y-4">
        {COMMAND_BLOCKS.map((block) => {
          const code = WINDOWS_GATE_COMMANDS[block.id];
          return (
            <div key={block.id} className="overflow-hidden rounded-lg border border-slate-200 bg-white">
              <div className="flex items-center justify-between gap-4 border-b border-slate-200 px-4 py-3">
                <div>
                  <h2 className="text-sm font-semibold text-slate-900">{block.title}</h2>
                  <p className="text-xs text-slate-500">{block.detail}</p>
                </div>
                <button
                  type="button"
                  onClick={() => copyText(block.id, code)}
                  className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 whitespace-nowrap shrink-0"
                >
                  {copiedId === block.id ? (
                    <>
                      <Check className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
                      Copied
                    </>
                  ) : (
                    <>
                      <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                      Copy
                    </>
                  )}
                </button>
              </div>
              <pre className="overflow-x-auto bg-slate-950 p-4 font-mono text-xs leading-relaxed text-slate-100">
                {code}
              </pre>
            </div>
          );
        })}
      </section>

      <section className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-lg border border-slate-200 bg-white p-5">
          <h2 className="text-sm font-semibold text-emerald-800">PASS Criteria (Ready for M1)</h2>
          <ul className="mt-3 space-y-2 text-sm text-slate-700">
            <li>• pytest reports 100% passed (9 passed, 0 failed, 0 skipped).</li>
            <li>• Hardware probe returns non-null ffmpeg_path, ffprobe_path, and selected_encoder.</li>
            <li>• Commercial edition raises LicenseError on license_verified=False and excludes libx264.</li>
            <li>• tests/fixtures/sample_15s.mp4 exists (720x1280) with video and audio streams verified by ffprobe.</li>
          </ul>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5">
          <h2 className="text-sm font-semibold text-red-800">FAIL Signals &amp; Remediation</h2>
          <ul className="mt-3 space-y-2 text-sm text-slate-700">
            <li>• ffmpeg_path is null: Place ffmpeg.exe and ffprobe.exe in runtime/bin/ or add FFmpeg to Windows PATH.</li>
            <li>• commercial selected_encoder is null: Install an LGPL FFmpeg build with libopenh264 or updated GPU drivers (NVENC/QSV/AMF).</li>
            <li>• PowerShell blocks Activate.ps1: Run Set-ExecutionPolicy -Scope CurrentUser RemoteSigned once.</li>
          </ul>
        </div>
      </section>
    </div>
  );
}
