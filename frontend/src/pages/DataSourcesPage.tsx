import React, { useEffect, useState } from 'react';
import { KeyRound, RefreshCw, CheckCircle2, XCircle, Globe } from 'lucide-react';
import { api } from '../services/api';
import { ErrorBanner, LoadingState, ProvenanceBadge } from '../components/Shared';

export function DataSourcesPage() {
  const [sources, setSources] = useState<any>(null);
  const [benchmarks, setBenchmarks] = useState<any>(null);
  const [apiKeys, setApiKeys] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');

  // Zoho form
  const [zRegion, setZRegion] = useState('in');
  const [zClientId, setZClientId] = useState('');
  const [zClientSecret, setZClientSecret] = useState('');
  const [zCode, setZCode] = useState('');
  const [zAuthUrl, setZAuthUrl] = useState('');

  // Greenhouse form
  const [ghClientId, setGhClientId] = useState('');
  const [ghClientSecret, setGhClientSecret] = useState('');

  // API key form
  const [newKeyName, setNewKeyName] = useState('');
  const [revealedKey, setRevealedKey] = useState('');

  const load = async () => {
    setLoading(true);
    setError('');
    try {
      const [s, b] = await Promise.all([api.getDataSources(), api.getBenchmarks()]);
      setSources(s);
      setBenchmarks(b);
      try {
        const k = await api.getApiKeys();
        setApiKeys(k);
      } catch {
        setApiKeys([]);
      }
    } catch (e: any) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
  }, []);

  const flash = (msg: string) => {
    setNotice(msg);
    setTimeout(() => setNotice(''), 6000);
  };

  async function submitZoho(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    try {
      const res = await api.configureZoho({
        region: zRegion,
        client_id: zClientId,
        client_secret: zClientSecret,
        sync_interval_minutes: 60,
      });
      setZAuthUrl(res.authorization_url);
      flash('Zoho credentials encrypted & stored. Open the authorization URL to complete OAuth.');
      load();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function submitZohoCode() {
    setError('');
    try {
      await api.exchangeZohoCode(zCode);
      setZCode('');
      flash('Zoho People OAuth connected successfully.');
      load();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function triggerZohoSync() {
    setError('');
    try {
      await api.syncZoho(30);
      flash('Zoho People synchronization completed.');
      load();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function submitGreenhouse(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    try {
      await api.configureGreenhouse({
        client_id: ghClientId,
        client_secret: ghClientSecret,
        base_url: 'https://harvest.greenhouse.io/v3',
        sync_interval_minutes: 60,
      });
      flash('Greenhouse Harvest API v3 connected via OAuth 2.0 Client Credentials.');
      load();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function triggerGhSync() {
    setError('');
    try {
      await api.syncGreenhouse();
      flash('Greenhouse Harvest v3 synchronization completed.');
      load();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function createCollectorKey(e: React.FormEvent) {
    e.preventDefault();
    setError('');
    try {
      const res = await api.createApiKey(newKeyName);
      setRevealedKey(res.api_key);
      setNewKeyName('');
      load();
    } catch (err: any) {
      setError(err.message);
    }
  }

  async function refreshBls() {
    setError('');
    try {
      const res = await api.refreshBls();
      flash(`BLS JOLTS refreshed: ${res.inserted} inserted, ${res.updated} updated.`);
      load();
    } catch (err: any) {
      setError(err.message);
    }
  }

  if (loading) return <LoadingState />;

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <div>
          <h2 className="text-xl font-bold text-slate-900">Data Sources & Synchronization</h2>
          <p className="text-xs text-slate-500">
            Integrations use scheduled periodic API polling aligned with provider rate limits — not second-by-second streaming.
          </p>
        </div>
        <button onClick={load} className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 bg-white text-xs font-medium hover:bg-slate-50">
          <RefreshCw className="w-3.5 h-3.5" /> Refresh Status
        </button>
      </div>

      {error && <ErrorBanner message={error} />}
      {notice && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800">
          {notice}
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {sources?.providers?.map((p: any) => (
          <div key={p.provider} className="card p-5 space-y-4">
            <div className="flex items-start justify-between">
              <div>
                <h3 className="text-base font-semibold text-slate-900">{p.display_name}</h3>
                <p className="text-xs text-slate-500">{p.api_version}</p>
              </div>
              <span
                className={`inline-flex items-center gap-1 px-2.5 py-0.5 rounded-full text-xs font-medium ${
                  p.status === 'connected'
                    ? 'bg-emerald-50 text-emerald-700'
                    : p.status === 'error'
                    ? 'bg-rose-50 text-rose-700'
                    : 'bg-slate-100 text-slate-600'
                }`}
              >
                {p.status === 'connected' ? <CheckCircle2 className="w-3 h-3" /> : <XCircle className="w-3 h-3" />}
                {p.status}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-2 text-xs bg-slate-50 rounded-lg p-3">
              <div><span className="text-slate-500">Last Sync:</span> <div className="font-medium">{p.last_successful_sync_at ? new Date(p.last_successful_sync_at).toLocaleString() : 'Never'}</div></div>
              <div><span className="text-slate-500">Records Imported:</span> <div className="font-medium">{p.total_records_synced}</div></div>
              <div className="col-span-2"><span className="text-slate-500">Scopes:</span> <div className="font-mono text-[10px] break-all">{(p.scopes || []).join(', ')}</div></div>
              {p.last_error && <div className="col-span-2 text-rose-700">Error: {p.last_error}</div>}
            </div>

            {p.provider === 'zoho_people' && (
              <div className="space-y-3 border-t border-slate-100 pt-3">
                <form onSubmit={submitZoho} className="grid grid-cols-1 gap-2">
                  <div className="grid grid-cols-3 gap-2">
                    <select value={zRegion} onChange={(e) => setZRegion(e.target.value)} className="rounded border border-slate-300 px-2 py-1.5 text-xs">
                      <option value="in">Region: IN</option>
                      <option value="com">Region: US</option>
                      <option value="eu">Region: EU</option>
                      <option value="com.au">Region: AU</option>
                      <option value="jp">Region: JP</option>
                    </select>
                    <input required value={zClientId} onChange={(e) => setZClientId(e.target.value)} placeholder="Zoho Client ID" className="col-span-2 rounded border border-slate-300 px-2 py-1.5 text-xs" />
                  </div>
                  <input required type="password" value={zClientSecret} onChange={(e) => setZClientSecret(e.target.value)} placeholder="Zoho Client Secret" className="rounded border border-slate-300 px-2 py-1.5 text-xs" />
                  <div className="flex gap-2">
                    <button type="submit" className="px-3 py-1.5 rounded bg-indigo-600 text-white text-xs font-medium hover:bg-indigo-700">Save & Generate OAuth URL</button>
                    <button type="button" onClick={triggerZohoSync} className="px-3 py-1.5 rounded border border-slate-300 text-xs font-medium hover:bg-slate-50">Sync Now</button>
                  </div>
                </form>
                {zAuthUrl && (
                  <div className="text-[11px] bg-indigo-50 p-2 rounded break-all">
                    <a href={zAuthUrl} target="_blank" rel="noreferrer" className="text-indigo-700 underline font-medium">Open Zoho OAuth Authorization</a>
                  </div>
                )}
                <div className="flex gap-2">
                  <input value={zCode} onChange={(e) => setZCode(e.target.value)} placeholder="Paste OAuth grant code" className="flex-1 rounded border border-slate-300 px-2 py-1.5 text-xs" />
                  <button type="button" onClick={submitZohoCode} className="px-3 py-1.5 rounded bg-emerald-600 text-white text-xs font-medium">Exchange Code</button>
                </div>
              </div>
            )}

            {p.provider === 'greenhouse_v3' && (
              <form onSubmit={submitGreenhouse} className="space-y-2 border-t border-slate-100 pt-3">
                <input required value={ghClientId} onChange={(e) => setGhClientId(e.target.value)} placeholder="Harvest v3 OAuth Client ID" className="w-full rounded border border-slate-300 px-2 py-1.5 text-xs" />
                <input required type="password" value={ghClientSecret} onChange={(e) => setGhClientSecret(e.target.value)} placeholder="Harvest v3 OAuth Client Secret" className="w-full rounded border border-slate-300 px-2 py-1.5 text-xs" />
                <div className="flex gap-2">
                  <button type="submit" className="px-3 py-1.5 rounded bg-indigo-600 text-white text-xs font-medium hover:bg-indigo-700">Verify & Connect v3</button>
                  <button type="button" onClick={triggerGhSync} className="px-3 py-1.5 rounded border border-slate-300 text-xs font-medium hover:bg-slate-50">Sync Now</button>
                </div>
              </form>
            )}
          </div>
        ))}
      </div>

      {/* Custom Event Collector */}
      <div className="card p-5 space-y-3">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <KeyRound className="w-4 h-4 text-indigo-600" />
            <h3 className="text-sm font-semibold text-slate-900">
              Custom HR Event Collector (<code className="text-xs bg-slate-100 px-1.5 py-0.5 rounded">POST /api/v1/workforce/events</code>)
            </h3>
          </div>
        </div>
        <form onSubmit={createCollectorKey} className="flex gap-2 max-w-md">
          <input required value={newKeyName} onChange={(e) => setNewKeyName(e.target.value)} placeholder="Key label (e.g. Internal HRIS)" className="flex-1 rounded border border-slate-300 px-3 py-1.5 text-xs" />
          <button type="submit" className="px-3 py-1.5 rounded bg-indigo-600 text-white text-xs font-medium">Generate API Key</button>
        </form>
        {revealedKey && (
          <div className="rounded bg-amber-50 border border-amber-200 p-3 text-xs">
            <strong>Copy now (shown once):</strong> <code className="ml-2 font-mono">{revealedKey}</code>
          </div>
        )}
        {apiKeys.length > 0 && (
          <div className="text-xs text-slate-600">
            Active keys: {apiKeys.map((k) => `${k.name} (${k.key_prefix}...)`).join(' · ')}
          </div>
        )}
      </div>

      {/* Public Labour Market Benchmarks */}
      <div className="card p-5 space-y-3">
        <div className="flex items-center justify-between flex-wrap gap-2">
          <div className="flex items-center gap-2">
            <Globe className="w-4 h-4 text-sky-600" />
            <h3 className="text-sm font-semibold text-slate-900">Public Labour-Market Benchmarks (BLS & MoSPI/PLFS)</h3>
          </div>
          <div className="flex items-center gap-2">
            <ProvenanceBadge kind="national_stats" />
            <button onClick={refreshBls} className="px-3 py-1.5 rounded border border-slate-300 text-xs font-medium hover:bg-slate-50">
              Fetch BLS JOLTS
            </button>
          </div>
        </div>
        <p className="text-xs text-slate-500">{benchmarks?.disclaimer}</p>
        {benchmarks?.india_mospi_plfs_catalog?.map((item: any) => (
          <div key={item.publication} className="rounded-lg bg-slate-50 border border-slate-200 p-3 text-xs">
            <strong>{item.agency}:</strong> {item.publication} ({item.cadence}) —{' '}
            <a href={item.official_url} target="_blank" rel="noreferrer" className="text-indigo-600 underline">
              {item.official_url}
            </a>
          </div>
        ))}
        {benchmarks?.stored_bls_observations?.length > 0 && (
          <div className="overflow-x-auto max-h-56">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-left uppercase text-slate-500">
                  <th className="py-1.5 pr-3">Series</th>
                  <th className="py-1.5 pr-3">Period</th>
                  <th className="py-1.5">Value (%)</th>
                </tr>
              </thead>
              <tbody>
                {benchmarks.stored_bls_observations.slice(0, 16).map((row: any, idx: number) => (
                  <tr key={idx} className="border-b border-slate-100">
                    <td className="py-1.5 pr-3">{row.series_label}</td>
                    <td className="py-1.5 pr-3">{row.period_label}</td>
                    <td className="py-1.5 tabular-nums font-medium">{row.value}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Sync History */}
      <div className="card p-5">
        <h3 className="text-sm font-semibold text-slate-900 mb-3">Synchronization History</h3>
        {!sources?.sync_history?.length ? (
          <p className="text-xs text-slate-500">No synchronization jobs executed yet.</p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-xs">
              <thead>
                <tr className="border-b border-slate-200 text-left uppercase text-slate-500">
                  <th className="py-2 pr-3">Started</th>
                  <th className="py-2 pr-3">Provider</th>
                  <th className="py-2 pr-3">Entity</th>
                  <th className="py-2 pr-3">Status</th>
                  <th className="py-2 pr-3">Fetched</th>
                  <th className="py-2 pr-3">Inserted</th>
                  <th className="py-2">Error</th>
                </tr>
              </thead>
              <tbody>
                {sources.sync_history.map((log: any) => (
                  <tr key={log.id} className="border-b border-slate-100">
                    <td className="py-2 pr-3">{new Date(log.started_at).toLocaleString()}</td>
                    <td className="py-2 pr-3 font-medium">{log.provider}</td>
                    <td className="py-2 pr-3">{log.entity_type}</td>
                    <td className="py-2 pr-3 capitalize">{log.status}</td>
                    <td className="py-2 pr-3 tabular-nums">{log.records_fetched}</td>
                    <td className="py-2 pr-3 tabular-nums">{log.records_inserted}</td>
                    <td className="py-2 text-rose-600">{log.error_message || '—'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
