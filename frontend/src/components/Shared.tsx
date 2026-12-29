import React from 'react';
import { AlertCircle, Database, Info, ShieldCheck } from 'lucide-react';
import type { PageKey } from '../types';

export function KpiCard({
  label,
  value,
  subtext,
  formula,
  accent = 'indigo',
}: {
  label: string;
  value: string | number | null | undefined;
  subtext?: string;
  formula?: string;
  accent?: 'indigo' | 'emerald' | 'amber' | 'rose' | 'slate';
}) {
  const accentBar: Record<string, string> = {
    indigo: 'bg-indigo-600',
    emerald: 'bg-emerald-600',
    amber: 'bg-amber-500',
    rose: 'bg-rose-600',
    slate: 'bg-slate-400',
  };
  const displayValue = value === null || value === undefined ? '—' : value;
  return (
    <div className="card p-4 relative overflow-hidden">
      <div className={`absolute top-0 left-0 right-0 h-1 ${accentBar[accent]}`} />
      <div className="flex items-start justify-between gap-2">
        <span className="text-xs font-medium uppercase tracking-wider text-slate-500">
          {label}
        </span>
        {formula && (
          <span title={formula} className="text-slate-400 hover:text-indigo-600 cursor-help">
            <Info className="w-3.5 h-3.5" />
          </span>
        )}
      </div>
      <div className="mt-2 text-2xl font-semibold text-slate-900 tabular-nums">
        {displayValue}
      </div>
      {subtext && <p className="mt-1 text-xs text-slate-500">{subtext}</p>}
    </div>
  );
}

export function ProvenanceBadge({
  kind,
}: {
  kind: 'org' | 'public_ml' | 'national_stats' | 'forecast';
}) {
  const map = {
    org: {
      label: 'Authorized Organization Data',
      cls: 'bg-emerald-50 text-emerald-700 border-emerald-200',
    },
    public_ml: {
      label: 'Historical Public Benchmark (IBM HR)',
      cls: 'bg-amber-50 text-amber-800 border-amber-200',
    },
    national_stats: {
      label: 'Official Aggregate Labour Stats (Periodic)',
      cls: 'bg-sky-50 text-sky-700 border-sky-200',
    },
    forecast: {
      label: 'Statistical Forecast (Not Actual Counts)',
      cls: 'bg-indigo-50 text-indigo-700 border-indigo-200',
    },
  };
  const item = map[kind];
  return (
    <span
      className={`inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-xs font-medium border ${item.cls}`}
    >
      <ShieldCheck className="w-3 h-3" />
      {item.label}
    </span>
  );
}

export function EmptyDataState({
  title,
  description,
  onNavigateSources,
}: {
  title: string;
  description: string;
  onNavigateSources?: (page: PageKey) => void;
}) {
  return (
    <div className="card p-10 text-center max-w-2xl mx-auto">
      <div className="mx-auto w-12 h-12 rounded-full bg-slate-100 flex items-center justify-center text-slate-500">
        <Database className="w-6 h-6" />
      </div>
      <h3 className="mt-4 text-base font-semibold text-slate-900">{title}</h3>
      <p className="mt-2 text-sm text-slate-600 leading-relaxed">{description}</p>
      <p className="mt-3 text-xs text-slate-500 flex items-center justify-center gap-1.5">
        <AlertCircle className="w-3.5 h-3.5 text-amber-500" />
        TalentIQ never substitutes fabricated employee or hiring records when a data source is unconnected.
      </p>
      {onNavigateSources && (
        <button
          onClick={() => onNavigateSources('sources')}
          className="mt-5 inline-flex items-center px-4 py-2 rounded-lg bg-indigo-600 text-white text-sm font-medium hover:bg-indigo-700 transition"
        >
          Configure Data Sources
        </button>
      )}
    </div>
  );
}

export function ErrorBanner({ message }: { message: string }) {
  return (
    <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-700 flex items-center gap-2">
      <AlertCircle className="w-4 h-4 shrink-0" />
      <span>{message}</span>
    </div>
  );
}

export function LoadingState() {
  return (
    <div className="card p-12 text-center text-sm text-slate-500">
      Loading authorized records...
    </div>
  );
}
