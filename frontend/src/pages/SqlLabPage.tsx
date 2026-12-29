import React, { useEffect, useState } from 'react';
import { Download, Play, Terminal } from 'lucide-react';
import { api } from '../services/api';
import { ErrorBanner } from '../components/Shared';

export function SqlLabPage() {
  const [views, setViews] = useState<string[]>([]);
  const [examples, setExamples] = useState<{ title: string; sql: string }[]>([]);
  const [sql, setSql] = useState('');
  const [result, setResult] = useState<any>(null);
  const [error, setError] = useState('');
  const [running, setRunning] = useState(false);

  useEffect(() => {
    api
      .getSqlViews()
      .then((res) => {
        setViews(res.approved_views || []);
        setExamples(res.example_queries || []);
        if (res.example_queries?.length) {
          setSql(res.example_queries[0].sql);
        }
      })
      .catch((e) => setError(e.message));
  }, []);

  async function runQuery() {
    setRunning(true);
    setError('');
    setResult(null);
    try {
      const res = await api.runSql(sql);
      setResult(res);
    } catch (e: any) {
      setError(e.message);
    } finally {
      setRunning(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Analytics & Read-Only SQL Lab</h2>
          <p className="text-xs text-slate-500">
            Queries are restricted to approved anonymized reporting views and scoped automatically to your organization.
          </p>
        </div>
      </div>

      {error && <ErrorBanner message={error} />}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <div className="lg:col-span-2 space-y-4">
          <div className="card p-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-xs font-semibold text-slate-700 flex items-center gap-1.5">
                <Terminal className="w-3.5 h-3.5" /> Read-Only SQL Editor
              </span>
              <button
                onClick={runQuery}
                disabled={running}
                className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-60"
              >
                <Play className="w-3 h-3" /> {running ? 'Running...' : 'Run Query'}
              </button>
            </div>
            <textarea
              value={sql}
              onChange={(e) => setSql(e.target.value)}
              rows={7}
              className="w-full rounded-lg border border-slate-300 bg-slate-950 text-emerald-300 font-mono text-xs p-3 focus:outline-none focus:ring-2 focus:ring-indigo-500"
            />
          </div>

          {result && (
            <div className="card p-4">
              <div className="flex items-center justify-between mb-3 text-xs text-slate-600">
                <span>Returned <strong>{result.row_count}</strong> row(s)</span>
                <span>Views: {result.views_accessed.join(', ')}</span>
              </div>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-left uppercase text-slate-500">
                      {result.columns.map((c: string) => (
                        <th key={c} className="py-2 pr-4">{c}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {result.rows.map((r: any, i: number) => (
                      <tr key={i} className="border-b border-slate-100">
                        {result.columns.map((c: string) => (
                          <td key={c} className="py-2 pr-4 tabular-nums">{r[c] ?? '—'}</td>
                        ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>

        <div className="space-y-4">
          <div className="card p-4 space-y-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">Example Questions</h3>
            {examples.map((ex) => (
              <button
                key={ex.title}
                onClick={() => setSql(ex.sql)}
                className="w-full text-left rounded-lg border border-slate-200 p-2.5 text-xs hover:bg-indigo-50 hover:border-indigo-200 transition"
              >
                <div className="font-medium text-slate-800">{ex.title}</div>
              </button>
            ))}
          </div>

          <div className="card p-4 space-y-2">
            <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500">
              Approved Views & Power BI Export
            </h3>
            {views.map((v) => (
              <div key={v} className="flex items-center justify-between text-xs py-1 border-b border-slate-100 last:border-0">
                <code className="text-slate-700">{v}</code>
                <button
                  onClick={() => api.downloadCsvExport(v).catch((e) => setError(e.message))}
                  className="text-indigo-600 hover:text-indigo-800 flex items-center gap-1"
                  title="Export CSV for Power BI"
                >
                  <Download className="w-3 h-3" /> CSV
                </button>
              </div>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}
