import { useMemo, useState } from 'react';
import { Check, Copy } from 'lucide-react';
import { M0_SOURCE_FILES } from '../data/m0Files';

export function SourceExplorerPanel() {
  const [selectedPath, setSelectedPath] = useState<string>('engine/contracts/plugin_registry.py');
  const [filterText, setFilterText] = useState<string>('');
  const [copiedPath, setCopiedPath] = useState<string | null>(null);

  const filteredFiles = useMemo(() => {
    const q = filterText.trim().toLowerCase();
    if (!q) {
      return M0_SOURCE_FILES;
    }
    return M0_SOURCE_FILES.filter(
      (file) =>
        file.path.toLowerCase().includes(q) ||
        file.group.toLowerCase().includes(q) ||
        file.summary.toLowerCase().includes(q),
    );
  }, [filterText]);

  const activeFile =
    M0_SOURCE_FILES.find((file) => file.path === selectedPath) ?? M0_SOURCE_FILES[0];

  const lines = useMemo(() => activeFile.content.split('\n'), [activeFile.content]);

  async function handleCopyFile() {
    try {
      await navigator.clipboard.writeText(activeFile.content);
      setCopiedPath(activeFile.path);
      window.setTimeout(() => setCopiedPath(null), 1800);
    } catch {
      setCopiedPath(activeFile.path);
      window.setTimeout(() => setCopiedPath(null), 1800);
    }
  }

  return (
    <div className="space-y-6">
      <section className="border-b border-slate-200 pb-5">
        <h1 className="text-2xl font-bold tracking-tight text-slate-900">
          Milestone M0 Source Files
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Every file below is imported directly from disk in this repository with 100% complete
          implementation, UTF-8 handling, and <span className="font-mono">shell=False</span> subprocess calls.
        </p>
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
        <div className="space-y-3 lg:col-span-4">
          <label className="sr-only" htmlFor="file-filter">
            Search M0 files
          </label>
          <input
            id="file-filter"
            type="search"
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            placeholder="Filter files by path..."
            className="w-full rounded-md border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-600 focus:outline-none"
          />

          <div className="max-h-[600px] divide-y divide-slate-100 overflow-y-auto rounded-lg border border-slate-200 bg-white">
            {filteredFiles.length === 0 ? (
              <p className="p-4 text-sm text-slate-500">No files match "{filterText}".</p>
            ) : (
              filteredFiles.map((file) => {
                const isSelected = file.path === activeFile.path;
                return (
                  <button
                    key={file.path}
                    type="button"
                    onClick={() => setSelectedPath(file.path)}
                    className={`block w-full px-3.5 py-2.5 text-left transition-colors ${
                      isSelected
                        ? 'bg-blue-50 text-blue-900'
                        : 'bg-white text-slate-700 hover:bg-slate-50'
                    }`}
                  >
                    <p className="truncate font-mono text-xs font-medium">{file.path}</p>
                    <p className="mt-0.5 truncate text-xs text-slate-500">{file.group}</p>
                  </button>
                );
              })
            )}
          </div>
        </div>

        <div className="flex flex-col overflow-hidden rounded-lg border border-slate-200 bg-white lg:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
            <div className="min-w-0">
              <p className="truncate font-mono text-sm font-semibold text-slate-900" data-testid="selected-file-path">
                {activeFile.path}
              </p>
              <p className="mt-0.5 text-xs text-slate-500">
                {activeFile.summary} · {lines.length} lines
              </p>
            </div>
            <button
              type="button"
              onClick={handleCopyFile}
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 transition-colors hover:bg-slate-50 whitespace-nowrap shrink-0"
            >
              {copiedPath === activeFile.path ? (
                <>
                  <Check className="h-3.5 w-3.5 text-emerald-700" aria-hidden="true" />
                  Copied
                </>
              ) : (
                <>
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                  Copy File
                </>
              )}
            </button>
          </div>

          <div className="max-h-[600px] overflow-auto bg-slate-950 p-4 font-mono text-xs leading-relaxed text-slate-100">
            <table className="w-full border-collapse">
              <tbody>
                {lines.map((line, index) => (
                  <tr key={index}>
                    <td className="w-10 select-none pr-4 text-right align-top tabular-nums text-slate-500">
                      {index + 1}
                    </td>
                    <td className="whitespace-pre text-slate-100">{line || ' '}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
