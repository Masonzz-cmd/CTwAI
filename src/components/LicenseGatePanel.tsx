import { useMemo, useState } from 'react';
import { COMPLIANCE_ENTRIES, COMPLIANCE_POLICY } from '../data/m0Files';
import {
  evaluateLicenseGate,
  type Edition,
} from '../utils/m0Logic';

export function LicenseGatePanel() {
  const [edition, setEdition] = useState<Edition>('commercial');
  const [categoryFilter, setCategoryFilter] = useState<string>('all');
  const [searchQuery, setSearchQuery] = useState<string>('');

  // Custom 2-lock interactive tester state
  const [testPluginId, setTestPluginId] = useState<string>('custom.third_party_asr');
  const [testCommercialOk, setTestCommercialOk] = useState<boolean>(true);
  const [testLicenseVerified, setTestLicenseVerified] = useState<boolean>(false);
  const [testInLedger, setTestInLedger] = useState<boolean>(true);

  const categories = useMemo(() => {
    const unique = Array.from(new Set(COMPLIANCE_ENTRIES.map((e) => e.category))).sort();
    return ['all', ...unique];
  }, []);

  const evaluatedEntries = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return COMPLIANCE_ENTRIES.filter((entry) => {
      if (categoryFilter !== 'all' && entry.category !== categoryFilter) {
        return false;
      }
      if (!q) {
        return true;
      }
      return (
        entry.plugin_id.toLowerCase().includes(q) ||
        entry.name.toLowerCase().includes(q) ||
        entry.code_license_spdx.toLowerCase().includes(q) ||
        entry.weights_license_spdx.toLowerCase().includes(q)
      );
    }).map((entry) => ({
      entry,
      decision: evaluateLicenseGate(
        {
          plugin_id: entry.plugin_id,
          commercial_ok: entry.commercial_ok,
          license_verified: entry.license_verified,
          in_ledger: true,
        },
        edition,
      ),
    }));
  }, [categoryFilter, edition, searchQuery]);

  const allowedCount = evaluatedEntries.filter((item) => item.decision.allowed).length;
  const blockedCount = evaluatedEntries.length - allowedCount;

  const customEvaluation = evaluateLicenseGate(
    {
      plugin_id: testPluginId.trim() || 'unnamed.plugin',
      commercial_ok: testCommercialOk,
      license_verified: testLicenseVerified,
      in_ledger: testInLedger,
    },
    edition,
  );

  return (
    <div className="space-y-8">
      <section className="flex flex-col gap-4 border-b border-slate-200 pb-6 lg:flex-row lg:items-end lg:justify-between">
        <div className="max-w-2xl space-y-1.5">
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            2-Lock Edition Gate &amp; Compliance Ledger
          </h1>
          <p className="text-sm text-slate-600">{COMPLIANCE_POLICY}</p>
        </div>

        <div className="flex items-center gap-1 rounded-lg bg-slate-200/70 p-1 shrink-0" role="group" aria-label="Select AutoDub Edition">
          <button
            type="button"
            onClick={() => setEdition('personal')}
            aria-pressed={edition === 'personal'}
            className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap shrink-0 ${
              edition === 'personal'
                ? 'bg-white text-slate-900 shadow-xs'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            AUTODUB_EDITION=personal
          </button>
          <button
            type="button"
            onClick={() => setEdition('commercial')}
            aria-pressed={edition === 'commercial'}
            className={`rounded-md px-3.5 py-1.5 text-xs font-semibold transition-colors whitespace-nowrap shrink-0 ${
              edition === 'commercial'
                ? 'bg-blue-700 text-white shadow-xs'
                : 'text-slate-600 hover:text-slate-900'
            }`}
          >
            AUTODUB_EDITION=commercial
          </button>
        </div>
      </section>

      <section className="rounded-lg border border-slate-200 bg-white p-5">
        <div className="flex flex-col gap-4 lg:flex-row lg:items-center lg:justify-between">
          <div>
            <h2 className="text-sm font-semibold text-slate-900">
              Interactive 2-Lock Gate Evaluator
            </h2>
            <p className="mt-0.5 text-xs text-slate-500">
              Toggle the two locks and ledger membership to verify PluginRegistry.evaluate_gate() behavior under{' '}
              <span className="font-mono font-medium text-slate-800">{edition}</span>.
            </p>
          </div>
          <div className="text-right">
            <p
              data-testid="custom-gate-verdict"
              className={`text-sm font-semibold ${
                customEvaluation.allowed ? 'text-emerald-700' : 'text-red-700'
              }`}
            >
              {customEvaluation.statusLabel}
            </p>
            <p className="text-xs text-slate-600">{customEvaluation.reason}</p>
          </div>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-4 border-t border-slate-100 pt-4 sm:grid-cols-2 lg:grid-cols-4">
          <label className="block space-y-1">
            <span className="text-xs font-medium text-slate-700">Plugin ID</span>
            <input
              type="text"
              value={testPluginId}
              onChange={(e) => setTestPluginId(e.target.value)}
              className="w-full rounded-md border border-slate-300 bg-white px-3 py-1.5 font-mono text-xs text-slate-900 focus:border-blue-600 focus:outline-none"
            />
          </label>

          <label className="flex items-center gap-2.5 self-end rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-800 cursor-pointer">
            <input
              type="checkbox"
              checked={testCommercialOk}
              onChange={(e) => setTestCommercialOk(e.target.checked)}
              className="h-4 w-4 accent-blue-700"
            />
            Lock 1: commercial_ok
          </label>

          <label className="flex items-center gap-2.5 self-end rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-800 cursor-pointer">
            <input
              type="checkbox"
              checked={testLicenseVerified}
              onChange={(e) => setTestLicenseVerified(e.target.checked)}
              className="h-4 w-4 accent-blue-700"
            />
            Lock 2: license_verified
          </label>

          <label className="flex items-center gap-2.5 self-end rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-xs font-medium text-slate-800 cursor-pointer">
            <input
              type="checkbox"
              checked={testInLedger}
              onChange={(e) => setTestInLedger(e.target.checked)}
              className="h-4 w-4 accent-blue-700"
            />
            Listed in third_party_licenses.json
          </label>
        </div>
      </section>

      <section className="space-y-3">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div className="flex flex-wrap items-center gap-3">
            <label className="sr-only" htmlFor="license-search">
              Search compliance entries
            </label>
            <input
              id="license-search"
              type="search"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Filter by plugin ID or SPDX license..."
              className="w-64 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
            />

            <label className="sr-only" htmlFor="license-category">
              Filter by category
            </label>
            <select
              id="license-category"
              value={categoryFilter}
              onChange={(e) => setCategoryFilter(e.target.value)}
              className="rounded-md border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-800 focus:border-blue-600 focus:outline-none"
            >
              {categories.map((cat) => (
                <option key={cat} value={cat}>
                  {cat === 'all' ? 'All Categories' : cat}
                </option>
              ))}
            </select>
          </div>

          <p className="font-mono text-xs tabular-nums text-slate-600" data-testid="ledger-counts">
            Showing {evaluatedEntries.length} · Allowed: {allowedCount} · Blocked: {blockedCount}
          </p>
        </div>

        <div className="overflow-x-auto rounded-lg border border-slate-200 bg-white">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-slate-200 bg-slate-50 font-medium text-slate-600">
                <th className="px-4 py-3">Plugin ID</th>
                <th className="px-4 py-3">Category</th>
                <th className="px-4 py-3">Code SPDX</th>
                <th className="px-4 py-3">Weights SPDX</th>
                <th className="px-4 py-3">commercial_ok</th>
                <th className="px-4 py-3">license_verified</th>
                <th className="px-4 py-3 text-right">Gate Result ({edition})</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {evaluatedEntries.length === 0 ? (
                <tr>
                  <td colSpan={7} className="px-4 py-8 text-center text-sm text-slate-500">
                    No compliance entries match your current filter.
                  </td>
                </tr>
              ) : (
                evaluatedEntries.map(({ entry, decision }) => (
                  <tr key={entry.plugin_id} className="hover:bg-slate-50/80">
                    <td className="px-4 py-3">
                      <p className="font-mono font-medium text-slate-900">{entry.plugin_id}</p>
                      <p className="mt-0.5 text-slate-500">{entry.name}</p>
                      {entry.warning && (
                        <p className="mt-1 text-[11px] leading-snug text-amber-800">
                          {entry.warning}
                        </p>
                      )}
                    </td>
                    <td className="px-4 py-3 font-mono text-slate-600">{entry.category}</td>
                    <td className="px-4 py-3 font-mono text-slate-700">
                      {entry.code_license_spdx}
                    </td>
                    <td className="px-4 py-3 font-mono text-slate-700">
                      {entry.weights_license_spdx}
                    </td>
                    <td className="px-4 py-3 font-mono">
                      <span className={entry.commercial_ok ? 'text-emerald-700' : 'text-red-700'}>
                        {String(entry.commercial_ok)}
                      </span>
                    </td>
                    <td className="px-4 py-3 font-mono">
                      <span
                        className={entry.license_verified ? 'text-emerald-700' : 'text-amber-700'}
                      >
                        {String(entry.license_verified)}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-right font-medium whitespace-nowrap">
                      <span className={decision.allowed ? 'text-emerald-700' : 'text-red-700'}>
                        {decision.statusLabel}
                      </span>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
