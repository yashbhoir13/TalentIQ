import React, { useEffect, useState } from 'react';
import {
  Area,
  ComposedChart,
  CartesianGrid,
  Legend,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '../services/api';
import type { GlobalFilters, PageKey } from '../types';
import { EmptyDataState, ErrorBanner, LoadingState, ProvenanceBadge } from '../components/Shared';

export function PlanningPage({
  filters,
  onNavigate,
}: {
  filters: GlobalFilters;
  onNavigate: (p: PageKey) => void;
}) {
  const [metric, setMetric] = useState<'headcount' | 'attrition_count' | 'hiring_demand' | 'workforce_cost'>('headcount');
  const [horizon, setHorizon] = useState(6);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    setLoading(true);
    setError('');
    api
      .getForecast(metric, horizon, filters.department_id)
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [metric, horizon, filters.department_id]);

  const combinedChart = [
    ...(data?.history || []).map((h: any) => ({
      period: h.period,
      actual: h.actual_value ?? h.value,
      forecast: null,
      range: null,
    })),
    ...(data?.forecasts || []).map((f: any) => ({
      period: `${f.period} (F)`,
      actual: null,
      forecast: f.predicted_value,
      lower: f.lower_bound,
      upper: f.upper_bound,
    })),
  ];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-3">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Workforce Planning & Forecasting</h2>
          <p className="text-xs text-slate-500">
            Compares Moving Average, Exponential Smoothing, Linear Regression, and ARIMA with backtesting.
          </p>
        </div>
        <ProvenanceBadge kind="forecast" />
      </div>

      <div className="card p-4 flex flex-wrap items-center gap-4">
        <div>
          <label className="block text-[11px] font-medium text-slate-500 mb-1">Forecast Metric</label>
          <select
            value={metric}
            onChange={(e) => setMetric(e.target.value as any)}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          >
            <option value="headcount">Future Headcount</option>
            <option value="hiring_demand">Hiring Demand</option>
            <option value="attrition_count">Attrition Trend</option>
            <option value="workforce_cost">Workforce Cost (Authorized Only)</option>
          </select>
        </div>
        <div>
          <label className="block text-[11px] font-medium text-slate-500 mb-1">Horizon (Months)</label>
          <select
            value={horizon}
            onChange={(e) => setHorizon(Number(e.target.value))}
            className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm"
          >
            <option value={3}>3 Months</option>
            <option value={6}>6 Months</option>
            <option value={12}>12 Months</option>
          </select>
        </div>
      </div>

      {loading && <LoadingState />}
      {error && <ErrorBanner message={error} />}

      {!loading && !error && !data?.has_sufficient_history && (
        <EmptyDataState
          title="Insufficient historical periods for forecasting"
          description={data?.message || 'At least 6 monthly periods of real employee history are required for backtested forecasts.'}
          onNavigateSources={onNavigate}
        />
      )}

      {!loading && !error && data?.has_sufficient_history && (
        <>
          <div className="card p-4 text-xs text-slate-600 grid grid-cols-1 md:grid-cols-3 gap-3">
            <div><strong className="text-slate-800">Selected Model:</strong> {data.selected_model}</div>
            <div><strong className="text-slate-800">Actual Data Cutoff:</strong> {data.data_cutoff_date}</div>
            <div><strong className="text-slate-800">Forecast Horizon:</strong> {horizon} months (90% interval)</div>
          </div>

          <div className="card p-5">
            <h3 className="text-sm font-semibold text-slate-900 mb-4">Actual History vs Statistical Forecast (F)</h3>
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={combinedChart}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="period" tick={{ fontSize: 10 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend />
                  <Line type="monotone" dataKey="actual" name="Actual" stroke="#0f172a" strokeWidth={2.5} dot={{ r: 3 }} />
                  <Line type="monotone" dataKey="forecast" name="Forecast (Not Actual)" stroke="#4f46e5" strokeDasharray="6 4" strokeWidth={2.5} />
                  <Area type="monotone" dataKey="upper" name="Upper 90% Bound" stroke="none" fill="#c7d2fe" fillOpacity={0.35} />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="card p-5">
            <h3 className="text-sm font-semibold text-slate-900 mb-3">Backtest Model Comparison</h3>
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-left uppercase text-slate-500">
                  <th className="py-2 pr-4">Model</th>
                  <th className="py-2 pr-4">MAE</th>
                  <th className="py-2 pr-4">RMSE</th>
                  <th className="py-2">Status</th>
                </tr>
              </thead>
              <tbody>
                {data.model_comparison.map((m: any) => (
                  <tr key={m.model_name} className="border-b border-slate-100">
                    <td className="py-2 pr-4 font-semibold text-slate-800">{m.model_name}</td>
                    <td className="py-2 pr-4 tabular-nums">{m.mae ?? '—'}</td>
                    <td className="py-2 pr-4 tabular-nums">{m.rmse ?? '—'}</td>
                    <td className="py-2 text-slate-600">{m.status}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="mt-3 text-xs text-slate-500">{data.assumptions}</p>
          </div>
        </>
      )}
    </div>
  );
}
