import { ArrowRight } from 'lucide-react';
import {
  COMPLIANCE_ENTRIES,
  M0_SOURCE_FILES,
  MILESTONES,
  PIPELINE_STAGES,
} from '../data/m0Files';

export type ActiveTab =
  | 'overview'
  | 'license-gate'
  | 'profiles'
  | 'sources'
  | 'windows-gate';

interface OverviewPanelProps {
  onNavigate: (tab: ActiveTab) => void;
}

export function OverviewPanel({ onNavigate }: OverviewPanelProps) {
  const commercialReadyCount = COMPLIANCE_ENTRIES.filter(
    (entry) => entry.commercial_ok && entry.license_verified,
  ).length;
  const blockedInCommercialCount = COMPLIANCE_ENTRIES.length - commercialReadyCount;

  return (
    <div className="space-y-8">
      <section className="flex flex-col gap-4 border-b border-slate-200 pb-6 lg:flex-row lg:items-end lg:justify-between">
        <div className="max-w-2xl space-y-2">
          <p className="text-xs font-medium text-slate-500">
            Milestone M0 · Core Foundation &amp; Compliance Gate
          </p>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 sm:text-3xl [text-wrap:balance]">
            AutoDub Studio Engine Architecture
          </h1>
          <p className="text-sm leading-relaxed text-slate-600">
            Zero-heavy-dependency Python 3.11+ core with Pydantic v2 integer-millisecond contracts,
            atomic UTF-8 workspace storage, hardware encoder probing, and a 2-lock commercial license
            gate.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3 shrink-0">
          <button
            type="button"
            onClick={() => onNavigate('license-gate')}
            className="inline-flex items-center gap-2 rounded-lg bg-blue-700 px-4 py-2 text-sm font-medium text-white transition-colors hover:bg-blue-800 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-700 whitespace-nowrap shrink-0"
          >
            Test 2-Lock Gate
            <ArrowRight className="h-4 w-4" aria-hidden="true" />
          </button>
          <button
            type="button"
            onClick={() => onNavigate('sources')}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition-colors hover:bg-slate-50 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-blue-700 whitespace-nowrap shrink-0"
          >
            Browse M0 Files
          </button>
        </div>
      </section>

      <section aria-label="Milestone M0 Inventory Summary" className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <div className="rounded-lg border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">M0 Deliverables</p>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-900">
            {M0_SOURCE_FILES.length} files
          </p>
          <p className="mt-1 text-xs text-slate-600">
            Zero TODOs · Zero heavy AI packages
          </p>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">Hardware Profiles</p>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-slate-900">
            3 tiers
          </p>
          <p className="mt-1 text-xs text-slate-600">
            light (&lt;6GB) · balanced (6–12GB) · power (≥12GB)
          </p>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">Commercial-Ready Entries</p>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-emerald-700">
            {commercialReadyCount} / {COMPLIANCE_ENTRIES.length}
          </p>
          <p className="mt-1 text-xs text-slate-600">
            commercial_ok &amp;&amp; license_verified
          </p>
        </div>

        <div className="rounded-lg border border-slate-200 bg-white p-5">
          <p className="text-xs font-medium text-slate-500">Blocked in Commercial</p>
          <p className="mt-2 font-mono text-2xl font-semibold tabular-nums text-amber-700">
            {blockedInCommercialCount} entries
          </p>
          <p className="mt-1 text-xs text-slate-600">
            Unverified third-party or non-commercial
          </p>
        </div>
      </section>

      <section className="grid grid-cols-1 gap-8 xl:grid-cols-12">
        <div className="xl:col-span-7">
          <div className="mb-3 flex items-baseline justify-between">
            <h2 className="text-base font-semibold text-slate-900">
              9-Stage Cached Pipeline Blueprint
            </h2>
            <span className="text-xs text-slate-500">
              Single source of truth: segments.json &amp; state.json
            </span>
          </div>
          <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
            <table className="w-full border-collapse text-left text-sm">
              <thead>
                <tr className="border-b border-slate-200 bg-slate-50 text-xs font-medium text-slate-600">
                  <th className="w-16 px-4 py-2.5 font-mono">Stage</th>
                  <th className="w-36 px-4 py-2.5">Name</th>
                  <th className="px-4 py-2.5">Responsibility</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {PIPELINE_STAGES.map((stage) => (
                  <tr key={stage.index} className="hover:bg-slate-50/70">
                    <td className="px-4 py-2.5 font-mono text-xs tabular-nums text-slate-500">
                      0{stage.index}
                    </td>
                    <td className="px-4 py-2.5 font-medium text-slate-900">
                      {stage.name}
                    </td>
                    <td className="px-4 py-2.5 text-slate-600">
                      {stage.role}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="xl:col-span-5">
          <div className="mb-3 flex items-baseline justify-between">
            <h2 className="text-base font-semibold text-slate-900">
              Vertical Slice Roadmap
            </h2>
            <span className="text-xs text-slate-500">
              1 milestone per verification gate
            </span>
          </div>
          <div className="divide-y divide-slate-200 rounded-lg border border-slate-200 bg-white">
            {MILESTONES.map((milestone) => {
              const isCurrent = milestone.id === 'M0';
              return (
                <div key={milestone.id} className="p-4">
                  <div className="flex items-baseline justify-between gap-3">
                    <p className="text-sm font-semibold text-slate-900">
                      <span className="mr-2 font-mono text-xs text-slate-500">
                        {milestone.id}
                      </span>
                      {milestone.title}
                    </p>
                    <span
                      className={`text-xs font-medium whitespace-nowrap shrink-0 ${
                        isCurrent ? 'text-blue-700' : 'text-slate-500'
                      }`}
                    >
                      {milestone.status}
                    </span>
                  </div>
                  <p className="mt-1 text-xs leading-relaxed text-slate-600">
                    {milestone.gate}
                  </p>
                </div>
              );
            })}
          </div>
        </div>
      </section>
    </div>
  );
}
