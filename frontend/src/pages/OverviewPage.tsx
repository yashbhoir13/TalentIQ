import React, { useEffect, useState } from 'react';
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  Legend,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { api } from '../services/api';
import type { GlobalFilters, PageKey } from '../types';
import {
  EmptyDataState,
  ErrorBanner,
  KpiCard,
  LoadingState,
  ProvenanceBadge,
} from '../components/Shared';

export function OverviewPage({
  filters,
  onNavigate,
}: {
  filters: GlobalFilters;
  onNavigate: (p: PageKey) => void;
}) {
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');

  useEffect(() => {
    setLoading(true);
    setError('');
    api
      .getOverview(filters)
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [filters]);

  if (loading) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (!data?.has_data) {
    return (
      <EmptyDataState
        title="No authorized workforce records synced yet"
        description="Connect Zoho People HRIS or send validated HR lifecycle events to POST /api/v1/workforce/events to populate Executive Overview KPIs."
        onNavigateSources={onNavigate}
      />
    );
  }

  const k = data.kpis;
  const f = data.formulas || {};

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Executive Overview</h2>
          <p className="text-xs text-slate-500">
            Period: {data.period.start_date} to {data.period.end_date}
          </p>
        </div>
        <ProvenanceBadge kind="org" />
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard label="Total Headcount" value={k.total_headcount} formula={f.total_headcount?.formula} />
        <KpiCard
          label="Active Employees"
          value={k.active_employees}
          accent="emerald"
          formula={f.active_employees?.formula}
        />
        <KpiCard
          label="Net Headcount Change"
          value={k.net_headcount_change >= 0 ? `+${k.net_headcount_change}` : k.net_headcount_change}
          subtext={`${k.new_joiners} joined · ${k.exits} exited`}
          formula={f.net_headcount_change?.formula}
        />
        <KpiCard
          label="Attrition Rate"
          value={k.attrition_rate_pct !== null ? `${k.attrition_rate_pct}%` : '—'}
          subtext={`Vol: ${k.voluntary_exits} · Invol: ${k.involuntary_exits}`}
          accent="rose"
          formula={`${f.attrition_rate_pct?.formula} | Denominator: ${f.attrition_rate_pct?.denominator}`}
        />
        <KpiCard
          label="Attendance Rate"
          value={k.attendance_rate_pct !== null ? `${k.attendance_rate_pct}%` : '—'}
          subtext={`Absence: ${k.absence_rate_pct ?? '—'}%`}
          accent="emerald"
          formula={f.attendance_rate_pct?.formula}
        />
        <KpiCard
          label="Avg Tenure"
          value={k.average_tenure_months !== null ? `${k.average_tenure_months} mo` : '—'}
          formula={f.average_tenure_months?.formula}
        />
        <KpiCard
          label="Time to Hire"
          value={k.time_to_hire_days !== null ? `${k.time_to_hire_days} d` : '—'}
          subtext={`Offer accept: ${k.offer_acceptance_rate_pct ?? '—'}%`}
          accent="amber"
          formula={f.time_to_hire_days?.formula}
        />
        <KpiCard
          label="Workforce Cost"
          value={k.workforce_cost !== null ? `$${Number(k.workforce_cost).toLocaleString()}` : 'Restricted'}
          subtext={k.workforce_cost_note}
          accent="slate"
          formula={f.workforce_cost?.formula}
        />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="card p-5">
          <h3 className="text-sm font-semibold text-slate-900 mb-4">Headcount Growth Trend</h3>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <AreaChart data={data.monthly_trend}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="period" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend />
                <Area type="monotone" dataKey="headcount" name="Headcount" stroke="#4f46e5" fill="#e0e7ff" strokeWidth={2} />
              </AreaChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="card p-5">
          <h3 className="text-sm font-semibold text-slate-900 mb-4">Department Comparison</h3>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.distributions.by_department}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="count" name="Employees" fill="#4f46e5" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="card p-5">
        <h3 className="text-sm font-semibold text-slate-900 mb-3">Metric Formulas & Denominators</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          {Object.entries(f).map(([key, meta]: [string, any]) => (
            <div key={key} className="rounded-lg bg-slate-50 border border-slate-200 p-3">
              <div className="font-semibold text-slate-800">{key}</div>
              <div className="text-slate-600 mt-0.5">{meta.formula}</div>
              <div className="text-slate-500 mt-0.5">Denominator: {meta.denominator}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
