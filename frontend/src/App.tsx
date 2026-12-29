import React, { useEffect, useState } from 'react';
import {
  Activity,
  BarChart3,
  Briefcase,
  CalendarClock,
  Database,
  GraduationCap,
  LayoutDashboard,
  LogOut,
  Terminal,
  TrendingDown,
  TrendingUp,
  Users,
} from 'lucide-react';
import { api, getStoredToken, setStoredToken } from './services/api';
import type { FilterOptions, GlobalFilters, PageKey, UserInfo } from './types';
import { AuthScreen } from './pages/AuthScreen';
import { OverviewPage } from './pages/OverviewPage';
import { WorkforcePage } from './pages/WorkforcePage';
import { RecruitmentPage } from './pages/RecruitmentPage';
import { AttendancePage } from './pages/AttendancePage';
import { AttritionPage } from './pages/AttritionPage';
import { PlanningPage } from './pages/PlanningPage';
import { TrainingPage } from './pages/TrainingPage';
import { DataSourcesPage } from './pages/DataSourcesPage';
import { SqlLabPage } from './pages/SqlLabPage';

const NAV_ITEMS: { key: PageKey; label: string; icon: React.ComponentType<any> }[] = [
  { key: 'overview', label: 'Executive Overview', icon: LayoutDashboard },
  { key: 'workforce', label: 'Workforce Intelligence', icon: Users },
  { key: 'recruitment', label: 'Recruitment Analytics', icon: Briefcase },
  { key: 'attendance', label: 'Attendance Intelligence', icon: CalendarClock },
  { key: 'attrition', label: 'Attrition Intelligence', icon: TrendingDown },
  { key: 'planning', label: 'Workforce Planning', icon: TrendingUp },
  { key: 'training', label: 'Training Analytics', icon: GraduationCap },
  { key: 'sources', label: 'Data Sources', icon: Database },
  { key: 'sql-lab', label: 'Analytics & SQL Lab', icon: Terminal },
];

export default function App() {
  const [user, setUser] = useState<UserInfo | null>(null);
  const [checkingAuth, setCheckingAuth] = useState(true);
  const [activePage, setActivePage] = useState<PageKey>('overview');
  const [filters, setFilters] = useState<GlobalFilters>({});
  const [options, setOptions] = useState<FilterOptions>({
    departments: [],
    locations: [],
    job_roles: [],
    employment_types: [],
    employee_statuses: [],
    recruitment_sources: [],
  });

  useEffect(() => {
    if (!getStoredToken()) {
      setCheckingAuth(false);
      return;
    }
    api
      .me()
      .then((u) => setUser(u))
      .catch(() => setStoredToken(null))
      .finally(() => setCheckingAuth(false));
  }, []);

  useEffect(() => {
    if (!user) return;
    api.getFilters().then(setOptions).catch(() => {});
  }, [user, activePage]);

  function handleLogout() {
    setStoredToken(null);
    setUser(null);
    setFilters({});
    setActivePage('overview');
  }

  if (checkingAuth) {
    return (
      <div className="min-h-screen flex items-center justify-center bg-slate-50 text-sm text-slate-500">
        Initializing TalentIQ...
      </div>
    );
  }

  if (!user) {
    return <AuthScreen onAuthenticated={setUser} />;
  }

  const showGlobalFilters = !['sources', 'sql-lab'].includes(activePage);

  return (
    <div className="min-h-screen flex bg-slate-50">
      {/* Sidebar */}
      <aside className="w-64 bg-slate-900 text-slate-200 flex flex-col shrink-0">
        <div className="px-5 py-5 border-b border-slate-800 flex items-center gap-2.5">
          <div className="w-9 h-9 rounded-lg bg-indigo-600 flex items-center justify-center text-white">
            <BarChart3 className="w-5 h-5" />
          </div>
          <div>
            <div className="text-base font-bold text-white leading-tight">TalentIQ</div>
            <div className="text-[11px] text-slate-400 truncate max-w-[155px]">
              {user.organization_name}
            </div>
          </div>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-1 overflow-y-auto">
          {NAV_ITEMS.map(({ key, label, icon: Icon }) => {
            const active = activePage === key;
            return (
              <button
                key={key}
                onClick={() => setActivePage(key)}
                className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-sm font-medium transition ${
                  active
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'text-slate-300 hover:bg-slate-800 hover:text-white'
                }`}
              >
                <Icon className="w-4 h-4 shrink-0" />
                <span className="truncate">{label}</span>
              </button>
            );
          })}
        </nav>

        <div className="p-4 border-t border-slate-800 text-xs">
          <div className="flex items-center gap-1.5 text-emerald-400 mb-2">
            <Activity className="w-3.5 h-3.5" />
            <span>Role: {user.role}</span>
          </div>
          <div className="text-slate-300 truncate font-medium">{user.full_name}</div>
          <div className="text-slate-500 truncate text-[11px] mb-3">{user.email}</div>
          <button
            onClick={handleLogout}
            className="w-full flex items-center justify-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 transition"
          >
            <LogOut className="w-3.5 h-3.5" /> Sign Out
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <main className="flex-1 min-w-0 flex flex-col">
        {showGlobalFilters && (
          <header className="bg-white border-b border-slate-200 px-6 py-3 flex flex-wrap items-center gap-2.5">
            <input
              type="date"
              value={filters.start_date || ''}
              onChange={(e) => setFilters({ ...filters, start_date: e.target.value || undefined })}
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
              aria-label="Start date"
            />
            <input
              type="date"
              value={filters.end_date || ''}
              onChange={(e) => setFilters({ ...filters, end_date: e.target.value || undefined })}
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
              aria-label="End date"
            />
            <select
              value={filters.department_id || ''}
              onChange={(e) => setFilters({ ...filters, department_id: e.target.value || undefined })}
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
            >
              <option value="">All Departments</option>
              {options.departments.map((d) => (
                <option key={d.id} value={d.id}>{d.name}</option>
              ))}
            </select>
            <select
              value={filters.location_id || ''}
              onChange={(e) => setFilters({ ...filters, location_id: e.target.value || undefined })}
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
            >
              <option value="">All Locations</option>
              {options.locations.map((l) => (
                <option key={l.id} value={l.id}>{l.name}</option>
              ))}
            </select>
            <select
              value={filters.job_role || ''}
              onChange={(e) => setFilters({ ...filters, job_role: e.target.value || undefined })}
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
            >
              <option value="">All Job Roles</option>
              {options.job_roles.map((r) => (
                <option key={r} value={r}>{r}</option>
              ))}
            </select>
            <select
              value={filters.employment_type || ''}
              onChange={(e) => setFilters({ ...filters, employment_type: e.target.value || undefined })}
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
            >
              <option value="">All Emp Types</option>
              {options.employment_types.map((t) => (
                <option key={t} value={t}>{t}</option>
              ))}
            </select>
            <select
              value={filters.employee_status || ''}
              onChange={(e) => setFilters({ ...filters, employee_status: e.target.value || undefined })}
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
            >
              <option value="">All Statuses</option>
              {options.employee_statuses.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
            <select
              value={filters.recruitment_source || ''}
              onChange={(e) => setFilters({ ...filters, recruitment_source: e.target.value || undefined })}
              className="rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs"
            >
              <option value="">All Sources</option>
              {options.recruitment_sources.map((s) => (
                <option key={s} value={s}>{s}</option>
              ))}
            </select>
            {Object.values(filters).some(Boolean) && (
              <button
                onClick={() => setFilters({})}
                className="text-xs text-indigo-600 hover:underline px-2"
              >
                Reset
              </button>
            )}
          </header>
        )}

        <div className="p-6 flex-1 overflow-y-auto">
          {activePage === 'overview' && <OverviewPage filters={filters} onNavigate={setActivePage} />}
          {activePage === 'workforce' && <WorkforcePage filters={filters} onNavigate={setActivePage} />}
          {activePage === 'recruitment' && <RecruitmentPage filters={filters} onNavigate={setActivePage} />}
          {activePage === 'attendance' && <AttendancePage filters={filters} onNavigate={setActivePage} />}
          {activePage === 'attrition' && <AttritionPage filters={filters} />}
          {activePage === 'planning' && <PlanningPage filters={filters} onNavigate={setActivePage} />}
          {activePage === 'training' && <TrainingPage filters={filters} onNavigate={setActivePage} />}
          {activePage === 'sources' && <DataSourcesPage />}
          {activePage === 'sql-lab' && <SqlLabPage />}
        </div>
      </main>
    </div>
  );
}
