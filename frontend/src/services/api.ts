import type { GlobalFilters } from '../types';

const TOKEN_KEY = 'talentiq_access_token';

export function getStoredToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

export function setStoredToken(token: string | null): void {
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);
}

function buildQuery(filters?: Record<string, string | number | undefined>): string {
  if (!filters) return '';
  const params = new URLSearchParams();
  Object.entries(filters).forEach(([k, v]) => {
    if (v !== undefined && v !== null && String(v).trim() !== '') {
      params.set(k, String(v));
    }
  });
  const s = params.toString();
  return s ? `?${s}` : '';
}

export async function apiRequest<T = any>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const token = getStoredToken();
  const headers: Record<string, string> = {
    'Content-Type': 'application/json',
    ...((options.headers as Record<string, string>) || {}),
  };
  if (token) {
    headers['Authorization'] = `Bearer ${token}`;
  }

  const res = await fetch(`/api/v1${path}`, { ...options, headers });
  if (!res.ok) {
    let detail = `Request failed (${res.status})`;
    try {
      const err = await res.json();
      detail = err.detail || detail;
    } catch {
      // ignore non-json error
    }
    throw new Error(detail);
  }
  return res.json() as Promise<T>;
}

export const api = {
  register: (body: {
    organization_name: string;
    organization_slug: string;
    country_code: string;
    admin_full_name: string;
    admin_email: string;
    admin_password: string;
  }) => apiRequest('/auth/register', { method: 'POST', body: JSON.stringify(body) }),

  login: (body: { email: string; password: string; organization_slug?: string }) =>
    apiRequest('/auth/login', { method: 'POST', body: JSON.stringify(body) }),

  me: () => apiRequest('/auth/me'),

  getApiKeys: () => apiRequest('/auth/api-keys'),
  createApiKey: (name: string) =>
    apiRequest('/auth/api-keys', { method: 'POST', body: JSON.stringify({ name }) }),

  getFilters: () => apiRequest('/analytics/filters'),
  getOverview: (f: GlobalFilters) =>
    apiRequest(`/analytics/overview${buildQuery(f as Record<string, string>)}`),
  getRecruitment: (f: GlobalFilters) =>
    apiRequest(`/analytics/recruitment${buildQuery(f as Record<string, string>)}`),
  getAttendance: (f: GlobalFilters) =>
    apiRequest(`/analytics/attendance${buildQuery(f as Record<string, string>)}`),
  getTraining: (f: GlobalFilters) =>
    apiRequest(`/analytics/training${buildQuery(f as Record<string, string>)}`),
  getAttrition: (f: GlobalFilters) =>
    apiRequest(`/analytics/attrition${buildQuery(f as Record<string, string>)}`),
  trainAttrition: (dataset_path?: string) =>
    apiRequest('/analytics/attrition/train', {
      method: 'POST',
      body: JSON.stringify({ dataset_path: dataset_path || undefined }),
    }),
  getForecast: (metric_name: string, horizon_months: number, department_id?: string) =>
    apiRequest(
      `/analytics/forecast${buildQuery({ metric_name, horizon_months, department_id })}`
    ),
  getSqlViews: () => apiRequest('/analytics/sql-lab/views'),
  runSql: (sql: string) =>
    apiRequest('/analytics/sql-lab', { method: 'POST', body: JSON.stringify({ sql }) }),

  getDataSources: () => apiRequest('/integrations/sources'),
  configureZoho: (body: {
    region: string;
    client_id: string;
    client_secret: string;
    sync_interval_minutes: number;
  }) =>
    apiRequest('/integrations/zoho/configure', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  exchangeZohoCode: (code: string) =>
    apiRequest('/integrations/zoho/exchange-code', {
      method: 'POST',
      body: JSON.stringify({ code }),
    }),
  syncZoho: (lookback_days = 30) =>
    apiRequest(`/integrations/zoho/sync?lookback_days=${lookback_days}`, { method: 'POST' }),

  configureGreenhouse: (body: {
    client_id: string;
    client_secret: string;
    base_url: string;
    sync_interval_minutes: number;
  }) =>
    apiRequest('/integrations/greenhouse/configure', {
      method: 'POST',
      body: JSON.stringify(body),
    }),
  syncGreenhouse: () => apiRequest('/integrations/greenhouse/sync', { method: 'POST' }),

  getBenchmarks: () => apiRequest('/integrations/benchmarks'),
  refreshBls: (start_year?: number, end_year?: number, api_key?: string) =>
    apiRequest('/integrations/benchmarks/bls/refresh', {
      method: 'POST',
      body: JSON.stringify({ start_year, end_year, api_key: api_key || undefined }),
    }),

  downloadCsvExport: async (viewName: string) => {
    const token = getStoredToken();
    const res = await fetch(`/api/v1/analytics/export/${viewName}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!res.ok) throw new Error(`Export failed (${res.status})`);
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${viewName}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  },
};
