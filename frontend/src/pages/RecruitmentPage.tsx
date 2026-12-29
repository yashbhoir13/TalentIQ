import React, { useEffect, useState } from 'react';
import {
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
import { EmptyDataState, ErrorBanner, KpiCard, LoadingState, ProvenanceBadge } from '../components/Shared';

export function RecruitmentPage({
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
      .getRecruitment(filters)
      .then(setData)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false));
  }, [filters]);

  if (loading) return <LoadingState />;
  if (error) return <ErrorBanner message={error} />;
  if (!data?.has_data) {
    return (
      <EmptyDataState
        title="No Greenhouse Harvest v3 recruitment data synced"
        description="Configure Greenhouse Harvest API v3 (OAuth 2.0 Client Credentials) in Data Sources to analyze open positions, funnel conversion, time to hire, and source performance."
        onNavigateSources={onNavigate}
      />
    );
  }

  const k = data.kpis;
  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h2 className="text-xl font-bold text-slate-900">Recruitment Analytics</h2>
        <ProvenanceBadge kind="org" />
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <KpiCard label="Open Positions" value={k.open_positions} />
        <KpiCard label="Applications Received" value={k.total_applications} />
        <KpiCard label="Hiring Conversion" value={k.conversion_rate_pct !== null ? `${k.conversion_rate_pct}%` : '—'} accent="emerald" />
        <KpiCard label="Avg Time to Hire" value={k.avg_time_to_hire_days !== null ? `${k.avg_time_to_hire_days} d` : '—'} accent="amber" />
        <KpiCard label="Interviews Scheduled" value={k.interviews_scheduled} />
        <KpiCard label="Offers Issued" value={k.offers_issued} />
        <KpiCard label="Offer Acceptance Rate" value={k.offer_acceptance_rate_pct !== null ? `${k.offer_acceptance_rate_pct}%` : '—'} accent="emerald" />
        <KpiCard label="Rejected / Withdrawn" value={`${k.rejected} / ${k.withdrawn}`} accent="rose" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        <div className="card p-5">
          <h3 className="text-sm font-semibold text-slate-900 mb-4">
            Hiring Funnel (Application → Screening → Interview → Offer → Hired)
          </h3>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.funnel}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="stage" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Bar dataKey="count" name="Candidates" fill="#4f46e5" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>

        <div className="card p-5">
          <h3 className="text-sm font-semibold text-slate-900 mb-4">Recruitment Source Comparison</h3>
          <div className="h-64">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={data.by_source}>
                <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                <XAxis dataKey="source" tick={{ fontSize: 11 }} />
                <YAxis tick={{ fontSize: 11 }} />
                <Tooltip />
                <Legend />
                <Bar dataKey="applications" name="Applications" fill="#94a3b8" radius={[4, 4, 0, 0]} />
                <Bar dataKey="hires" name="Hires" fill="#10b981" radius={[4, 4, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </div>
      </div>

      <div className="card p-5">
        <h3 className="text-sm font-semibold text-slate-900 mb-3">Job-Level Recruitment Performance</h3>
        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b border-slate-200 text-left text-xs uppercase text-slate-500">
                <th className="py-2 pr-4">Job Title</th>
                <th className="py-2 pr-4">Department</th>
                <th className="py-2 pr-4">Status</th>
                <th className="py-2 pr-4">Applications</th>
                <th className="py-2">Hires</th>
              </tr>
            </thead>
            <tbody>
              {data.by_job.map((j: any) => (
                <tr key={j.job_id} className="border-b border-slate-100">
                  <td className="py-2 pr-4 font-medium text-slate-800">{j.title}</td>
                  <td className="py-2 pr-4 text-slate-600">{j.department}</td>
                  <td className="py-2 pr-4 capitalize text-slate-600">{j.status}</td>
                  <td className="py-2 pr-4 tabular-nums">{j.applications}</td>
                  <td className="py-2 tabular-nums text-emerald-700 font-medium">{j.hires}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
