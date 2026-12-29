import React, { useEffect, useState } from 'react';
import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { AlertTriangle, PlayCircle } from 'lucide-react';
import { api } from '../services/api';
import type { GlobalFilters } from '../types';
import { ErrorBanner, KpiCard, LoadingState, ProvenanceBadge } from '../components/Shared';

export function AttritionPage({ filters }: { filters: GlobalFilters }) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [training, setTraining] = useState(false);
  const [error, setError] = useState('');
  const [datasetPath, setDatasetPath] = useState('');

  const load = () => {
    setLoading(true);
    setError('');
    api
      .getAttrition(filters)
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    load();
  }, [filters]);

  async function handleTrain() {
    setTraining(true);
    setError('');
    try {
      await api.trainAttrition(datasetPath || undefined);
      load();
    } catch (e: any) {
      setError(e.message);
    } finally {
      setTraining(false);
    }
  }

  if (loading) return <LoadingState />;

  const org = data?.organization_historical_attrition;
  const ml = data?.public_benchmark_ml;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h2 className="text-xl font-bold text-slate-900">Attrition Intelligence</h2>
        <div className="flex gap-2 flex-wrap">
          <ProvenanceBadge kind="org" />
          <ProvenanceBadge kind="public_ml" />
        </div>
      </div>

      {error && <ErrorBanner message={error} />}

      <div className="rounded-lg bg-amber-50 border border-amber-200 px-4 py-3 text-xs text-amber-900 flex items-start gap-2">
        <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5 text-amber-600" />
        <span>
          <strong>Governance & Separation Notice:</strong> Organization exit records and the historical public IBM HR ML benchmark are strictly separated. Model outputs are probabilistic organizational risk indicators — never confirmed future resignations, and must NOT be used to rank, penalize, hire, or terminate individuals.
        </span>
      </div>

      <section className="space-y-3">
        <h3 className="text-sm font-semibold text-slate-800">1. Organization Historical Exits</h3>
        <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
          <KpiCard label="Recorded Exits" value={org?.has_data ? org.exits : 0} accent="rose" />
          <KpiCard
            label="Attrition Rate"
            value={org?.attrition_rate_pct !== null && org?.attrition_rate_pct !== undefined ? `${org.attrition_rate_pct}%` : '—'}
            accent="rose"
          />
          <KpiCard label="Voluntary Exits" value={org?.voluntary_exits ?? 0} accent="amber" />
          <KpiCard label="Involuntary Exits" value={org?.involuntary_exits ?? 0} accent="slate" />
        </div>
      </section>

      <section className="space-y-4">
        <div className="flex items-center justify-between flex-wrap gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-800">
              2. Attrition ML Benchmark (Historical Public Dataset)
            </h3>
            <p className="text-xs text-slate-500">
              Protected attributes (Age, Gender, MaritalStatus) are explicitly excluded.
            </p>
          </div>
          <div className="flex items-center gap-2">
            <input
              value={datasetPath}
              onChange={(e) => setDatasetPath(e.target.value)}
              placeholder="Optional local IBM CSV path"
              className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs w-56"
            />
            <button
              onClick={handleTrain}
              disabled={training}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-indigo-600 text-white text-xs font-medium hover:bg-indigo-700 disabled:opacity-60"
            >
              <PlayCircle className="w-3.5 h-3.5" />
              {training ? 'Training...' : 'Run Benchmark Training'}
            </button>
          </div>
        </div>

        {!ml?.has_model ? (
          <div className="card p-6 text-sm text-slate-600">
            <p>{ml?.message}</p>
            <p className="mt-2 text-xs text-slate-500">
              Documented public source: <code className="bg-slate-100 px-1 py-0.5 rounded">{ml?.dataset_url}</code>
            </p>
          </div>
        ) : (
          <>
            <div className="card p-4 text-xs text-slate-600 grid grid-cols-1 md:grid-cols-4 gap-3">
              <div><span className="font-semibold text-slate-800">Model Version:</span> {ml.model_version.version_tag}</div>
              <div><span className="font-semibold text-slate-800">Selected Algorithm:</span> {ml.model_version.algorithm}</div>
              <div><span className="font-semibold text-slate-800">Training Rows:</span> {ml.model_version.training_rows}</div>
              <div><span className="font-semibold text-slate-800">Trained At:</span> {new Date(ml.model_version.trained_at).toLocaleString()}</div>
            </div>

            <div className="card p-5">
              <h4 className="text-sm font-semibold text-slate-900 mb-3">Algorithm Evaluation Comparison</h4>
              <div className="overflow-x-auto">
                <table className="w-full text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-left uppercase text-slate-500">
                      <th className="py-2 pr-4">Algorithm</th>
                      <th className="py-2 pr-4">Precision</th>
                      <th className="py-2 pr-4">Recall</th>
                      <th className="py-2 pr-4">F1</th>
                      <th className="py-2 pr-4">ROC-AUC</th>
                      <th className="py-2 pr-4">PR-AUC</th>
                      <th className="py-2 pr-4">Brier</th>
                      <th className="py-2">Confusion (TN/FP/FN/TP)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {ml.evaluations.map((ev: any) => (
                      <tr key={ev.algorithm} className="border-b border-slate-100">
                        <td className="py-2 pr-4 font-semibold text-slate-800">{ev.algorithm}</td>
                        <td className="py-2 pr-4 tabular-nums">{ev.precision}</td>
                        <td className="py-2 pr-4 tabular-nums">{ev.recall}</td>
                        <td className="py-2 pr-4 tabular-nums">{ev.f1_score}</td>
                        <td className="py-2 pr-4 tabular-nums">{ev.roc_auc}</td>
                        <td className="py-2 pr-4 tabular-nums font-semibold text-indigo-700">{ev.pr_auc}</td>
                        <td className="py-2 pr-4 tabular-nums">{ev.brier_score}</td>
                        <td className="py-2 tabular-nums text-slate-600">
                          {ev.confusion_matrix.tn} / {ev.confusion_matrix.fp} / {ev.confusion_matrix.fn} / {ev.confusion_matrix.tp}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>

            <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
              <div className="card p-5">
                <h4 className="text-sm font-semibold text-slate-900 mb-4">Top Contributing Factors (Best Model)</h4>
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={ml.evaluations[0]?.feature_importances || []} layout="vertical">
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis type="number" tick={{ fontSize: 10 }} />
                      <YAxis dataKey="feature" type="category" width={150} tick={{ fontSize: 10 }} />
                      <Tooltip />
                      <Bar dataKey="importance" fill="#4f46e5" radius={[0, 4, 4, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>

              <div className="card p-5">
                <h4 className="text-sm font-semibold text-slate-900 mb-4">Aggregate Risk by Tenure Band</h4>
                <div className="h-64">
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={ml.aggregate_risk_indicators?.tenure_band || []}>
                      <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                      <XAxis dataKey="group_key" tick={{ fontSize: 11 }} />
                      <YAxis domain={[0, 1]} tick={{ fontSize: 11 }} />
                      <Tooltip />
                      <Bar dataKey="estimated_risk_score" name="Avg Risk Score" fill="#f59e0b" radius={[6, 6, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
              </div>
            </div>

            <div className="card p-4 text-xs text-slate-600 leading-relaxed">
              <strong className="text-slate-800">Limitations & Assumptions:</strong> {ml.model_version.limitations}
            </div>
          </>
        )}
      </section>
    </div>
  );
}
