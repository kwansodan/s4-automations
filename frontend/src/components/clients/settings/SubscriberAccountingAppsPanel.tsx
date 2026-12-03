import React, { useCallback, useEffect, useState } from 'react';
import {
  fetchOrganizationAccountingConnections,
  connectOrganizationAccountingPlatform,
  disconnectOrganizationAccountingPlatform,
  getAccountingOAuthAuthorizeUrl,
} from '../../../lib/api';
import type { AccountingConnectionEntry } from '../../../types/client';
import {
  Building2,
  CheckCircle2,
  ExternalLink,
  Key,
  Plus,
  RefreshCw,
  Trash2,
  X,
  Zap,
} from 'lucide-react';

/**
 * Subscriber-level (accounting firm) hub for connecting multiple cloud accounting apps at the
 * same time. Each Client Organization then picks which connected app it posts to.
 */

interface PlatformDef {
  id: string;
  name: string;
  icon: string;
  protocol: string;
  supportsOAuth: boolean;
  supportsToken: boolean;
  idLabel: string;
}

const PLATFORM_DEFS: PlatformDef[] = [
  { id: 'zoho_books', name: 'Zoho Books', icon: '🟢', protocol: 'REST API v3 / OAuth2', supportsOAuth: true, supportsToken: true, idLabel: 'Zoho Organization ID' },
  { id: 'quickbooks_online', name: 'QuickBooks Online', icon: '🟩', protocol: 'Intuit Accounting API / OAuth2', supportsOAuth: true, supportsToken: true, idLabel: 'Company Realm ID' },
  { id: 'xero', name: 'Xero', icon: '🔵', protocol: 'Xero Accounting API / OAuth2', supportsOAuth: true, supportsToken: true, idLabel: 'Xero Tenant ID' },
  { id: 'wave', name: 'Wave Accounting', icon: '🌊', protocol: 'Wave GraphQL API / OAuth2 or Token', supportsOAuth: true, supportsToken: true, idLabel: 'Wave Business ID' },
  { id: 'sage_business_cloud', name: 'Sage Accounting', icon: '🟦', protocol: 'Sage Accounting API v3.1 / OAuth2 or Token', supportsOAuth: true, supportsToken: true, idLabel: 'Sage Business ID' },
];

interface Props {
  organizationId: string;
  organizationName: string;
  /** Any Client Organization id under this subscriber, used to anchor 1-Click OAuth popups. */
  anchorClientId?: string;
  addLog?: (level: 'info' | 'success' | 'error' | 'warning', msg: string) => void;
}

export const SubscriberAccountingAppsPanel: React.FC<Props> = ({
  organizationId,
  organizationName,
  anchorClientId,
  addLog,
}) => {
  const [connections, setConnections] = useState<AccountingConnectionEntry[]>([]);
  const [isLoading, setIsLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [addingPlatform, setAddingPlatform] = useState<string | null>(null);
  const [form, setForm] = useState({ business_id: '', business_name: '', access_token: '', refresh_token: '' });
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [busyPlatform, setBusyPlatform] = useState<string | null>(null);
  const [showAddPanel, setShowAddPanel] = useState(false);

  const log = (level: 'info' | 'success' | 'error' | 'warning', msg: string) => addLog?.(level, msg);

  const load = useCallback(async () => {
    if (!organizationId) return;
    setIsLoading(true);
    setLoadError(null);
    try {
      const res = await fetchOrganizationAccountingConnections(organizationId);
      setConnections(res.connections || []);
    } catch (err: any) {
      setLoadError(err.message || 'Could not load accounting app connections.');
    } finally {
      setIsLoading(false);
    }
  }, [organizationId]);

  useEffect(() => {
    load();
  }, [load]);

  // Refresh after any OAuth popup reports success
  useEffect(() => {
    const onMessage = (event: MessageEvent) => {
      const t = String(event.data?.type || '');
      if (t.endsWith('_OAUTH_SUCCESS')) load();
    };
    window.addEventListener('message', onMessage);
    return () => window.removeEventListener('message', onMessage);
  }, [load]);

  const byId = (id: string) => connections.find((c) => c.platform === id);
  const connected = PLATFORM_DEFS.filter((p) => byId(p.id)?.is_connected);
  const unconnected = PLATFORM_DEFS.filter((p) => !byId(p.id)?.is_connected);

  const handleOAuth = async (p: PlatformDef) => {
    if (!anchorClientId) {
      alert('Create or select a Client Organization first to launch 1-Click OAuth.');
      return;
    }
    setBusyPlatform(p.id);
    try {
      const { authorize_url } = await getAccountingOAuthAuthorizeUrl(p.id, anchorClientId);
      const width = 640;
      const height = 750;
      const left = window.screen.width / 2 - width / 2;
      const top = window.screen.height / 2 - height / 2;
      window.open(
        authorize_url,
        `${p.id}_oauth_window`,
        `width=${width},height=${height},top=${top},left=${left},scrollbars=yes,status=no,toolbar=no`
      );
      log('info', `Launched ${p.name} 1-Click OAuth for ${organizationName}.`);
    } catch (err: any) {
      log('error', `Could not launch ${p.name} OAuth: ${err.message}`);
      alert(`${p.name} OAuth is not available: ${err.message}. You can connect with an API access token instead.`);
    } finally {
      setBusyPlatform(null);
    }
  };

  const handleTokenConnect = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!addingPlatform) return;
    const p = PLATFORM_DEFS.find((d) => d.id === addingPlatform);
    if (!form.business_id.trim()) {
      alert(`${p?.idLabel || 'Business ID'} is required.`);
      return;
    }
    setIsSubmitting(true);
    try {
      const res = await connectOrganizationAccountingPlatform(organizationId, addingPlatform, {
        business_id: form.business_id.trim(),
        business_name: form.business_name.trim() || undefined,
        access_token: form.access_token.trim() || undefined,
        refresh_token: form.refresh_token.trim() || undefined,
      });
      log('success', res.message || `Connected ${p?.name} to ${organizationName}.`);
      setAddingPlatform(null);
      setShowAddPanel(false);
      setForm({ business_id: '', business_name: '', access_token: '', refresh_token: '' });
      await load();
    } catch (err: any) {
      log('error', `Could not connect ${p?.name}: ${err.message}`);
      alert(`Could not connect ${p?.name}: ${err.message}`);
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleDisconnect = async (p: PlatformDef) => {
    if (!confirm(`Disconnect ${p.name} from ${organizationName}? Client Organizations assigned to ${p.name} will stop posting until reconnected.`)) return;
    setBusyPlatform(p.id);
    try {
      await disconnectOrganizationAccountingPlatform(organizationId, p.id);
      log('info', `Disconnected ${p.name} from ${organizationName}.`);
      await load();
    } catch (err: any) {
      log('error', `Disconnect failed: ${err.message}`);
    } finally {
      setBusyPlatform(null);
    }
  };

  const activeDef = PLATFORM_DEFS.find((d) => d.id === addingPlatform);

  return (
    <div className="space-y-5">
      <div className="glass-panel rounded-2xl p-5 border border-slate-800 flex flex-col md:flex-row md:items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2 flex-wrap">
            <Building2 className="w-5 h-5 text-emerald-400" />
            <h3 className="text-base font-bold text-white tracking-tight">Subscriber Accounting Apps</h3>
            <span className="text-[10px] font-bold text-emerald-300 bg-emerald-950/80 border border-emerald-500/30 px-2 py-0.5 rounded-full">
              {organizationName}
            </span>
            <span className="text-[10px] font-bold text-sky-300 bg-sky-950/80 border border-sky-500/30 px-2 py-0.5 rounded-full">
              {connected.length} of {PLATFORM_DEFS.length} connected
            </span>
          </div>
          <p className="text-xs text-slate-400 mt-1 max-w-2xl">
            Connect every cloud accounting app your Client Organizations use. Each Client Organization then selects its own
            assigned platform under Client Organization Settings.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={load}
            disabled={isLoading}
            className="px-3 py-2 text-xs font-semibold bg-slate-800 hover:bg-slate-700 text-slate-200 rounded-xl border border-slate-700 transition cursor-pointer flex items-center gap-1.5 disabled:opacity-50"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? 'animate-spin' : ''}`} />
            <span>Refresh</span>
          </button>
          <button
            type="button"
            onClick={() => setShowAddPanel((v) => !v)}
            disabled={unconnected.length === 0}
            className="px-3.5 py-2 text-xs font-bold bg-emerald-600 hover:bg-emerald-500 text-white rounded-xl shadow-lg shadow-emerald-600/20 transition cursor-pointer flex items-center gap-1.5 disabled:opacity-50"
          >
            <Plus className="w-3.5 h-3.5" />
            <span>Add Accounting App Connection</span>
          </button>
        </div>
      </div>

      {loadError && (
        <div className="p-3 rounded-xl bg-rose-950/60 border border-rose-500/30 text-rose-300 text-xs">{loadError}</div>
      )}

      {/* Add Accounting App panel */}
      {showAddPanel && unconnected.length > 0 && (
        <div className="glass-panel rounded-2xl p-5 border border-emerald-500/30 space-y-4 animate-in fade-in duration-150">
          <div className="flex items-center justify-between">
            <h4 className="text-sm font-bold text-white">Add Another Accounting App</h4>
            <button
              type="button"
              onClick={() => {
                setShowAddPanel(false);
                setAddingPlatform(null);
              }}
              className="text-slate-400 hover:text-white p-1 rounded cursor-pointer"
            >
              <X className="w-4 h-4" />
            </button>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-3">
            {unconnected.map((p) => (
              <div
                key={p.id}
                className={`rounded-xl p-4 border transition space-y-3 ${
                  addingPlatform === p.id ? 'border-emerald-500/60 bg-emerald-950/20' : 'border-slate-800 bg-slate-950/60'
                }`}
              >
                <div>
                  <p className="text-sm font-bold text-white flex items-center gap-2">
                    <span>{p.icon}</span>
                    <span>{p.name}</span>
                  </p>
                  <p className="text-[10px] text-slate-500 mt-0.5">{p.protocol}</p>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  {p.supportsOAuth && (
                    <button
                      type="button"
                      onClick={() => handleOAuth(p)}
                      disabled={busyPlatform === p.id}
                      className="flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-bold transition cursor-pointer disabled:opacity-50"
                    >
                      <Zap className="w-3 h-3" />
                      <span>1-Click OAuth</span>
                      <ExternalLink className="w-3 h-3 opacity-70" />
                    </button>
                  )}
                  {p.supportsToken && (
                    <button
                      type="button"
                      onClick={() => setAddingPlatform(addingPlatform === p.id ? null : p.id)}
                      className="flex items-center justify-center gap-1 py-1.5 px-2 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 text-[11px] font-semibold transition cursor-pointer"
                    >
                      <Key className="w-3 h-3" />
                      <span>API Token</span>
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>

          {activeDef && (
            <form onSubmit={handleTokenConnect} className="bg-slate-950/70 border border-slate-800 rounded-xl p-4 space-y-3">
              <p className="text-xs font-bold text-white">
                Connect {activeDef.name} with API credentials
              </p>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold text-slate-400 mb-1">{activeDef.idLabel} *</label>
                  <input
                    type="text"
                    value={form.business_id}
                    onChange={(e) => setForm({ ...form, business_id: e.target.value })}
                    className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white font-mono focus:outline-none focus:border-emerald-500"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-slate-400 mb-1">Business / Company Name</label>
                  <input
                    type="text"
                    value={form.business_name}
                    onChange={(e) => setForm({ ...form, business_name: e.target.value })}
                    className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-slate-400 mb-1">API Access Token</label>
                  <input
                    type="password"
                    value={form.access_token}
                    onChange={(e) => setForm({ ...form, access_token: e.target.value })}
                    className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white font-mono focus:outline-none focus:border-emerald-500"
                  />
                </div>
                <div>
                  <label className="block text-[11px] font-semibold text-slate-400 mb-1">Refresh Token (optional)</label>
                  <input
                    type="password"
                    value={form.refresh_token}
                    onChange={(e) => setForm({ ...form, refresh_token: e.target.value })}
                    className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white font-mono focus:outline-none focus:border-emerald-500"
                  />
                </div>
              </div>
              <div className="flex justify-end">
                <button
                  type="submit"
                  disabled={isSubmitting}
                  className="flex items-center gap-1.5 bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold px-4 py-2 rounded-xl transition cursor-pointer disabled:opacity-50"
                >
                  {isSubmitting ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
                  <span>{isSubmitting ? 'Connecting...' : `Connect ${activeDef.name}`}</span>
                </button>
              </div>
            </form>
          )}
        </div>
      )}

      {/* All platforms grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {PLATFORM_DEFS.map((p) => {
          const c = byId(p.id);
          const isConnected = Boolean(c?.is_connected);
          return (
            <div
              key={p.id}
              className={`glass-panel rounded-2xl p-4 border space-y-3 ${
                isConnected ? 'border-emerald-500/30' : 'border-slate-800'
              }`}
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="text-sm font-bold text-white flex items-center gap-2">
                    <span>{p.icon}</span>
                    <span>{p.name}</span>
                  </p>
                  <p className="text-[10px] text-slate-500 mt-0.5">{p.protocol}</p>
                </div>
                {isConnected ? (
                  <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-950 border border-emerald-500/40 text-emerald-300">
                    <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                    Connected
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1.5 px-2 py-0.5 rounded-full text-[10px] font-bold bg-slate-900 border border-slate-700 text-slate-400">
                    <span className="w-1.5 h-1.5 rounded-full bg-slate-500" />
                    Not Connected
                  </span>
                )}
              </div>

              {isConnected ? (
                <div className="space-y-1.5 text-[11px]">
                  <div className="flex justify-between gap-2">
                    <span className="text-slate-500">Business</span>
                    <span className="text-slate-200 font-medium truncate">{c?.business_name || '-'}</span>
                  </div>
                  <div className="flex justify-between gap-2">
                    <span className="text-slate-500">{p.idLabel}</span>
                    <span className="text-sky-300 font-mono truncate">{c?.business_id || 'Auto-Detected'}</span>
                  </div>
                  <div className="flex justify-between gap-2">
                    <span className="text-slate-500">Linked Client Organizations</span>
                    <span className="text-slate-200 font-bold">{c?.linked_clients_count ?? 0}</span>
                  </div>
                  {c?.connected_at && (
                    <div className="flex justify-between gap-2">
                      <span className="text-slate-500">Authorized</span>
                      <span className="text-slate-300">{new Date(c.connected_at).toLocaleDateString()}</span>
                    </div>
                  )}
                  <div className="grid grid-cols-2 gap-2 pt-2">
                    <button
                      type="button"
                      onClick={() => handleOAuth(p)}
                      disabled={busyPlatform === p.id}
                      className="flex items-center justify-center gap-1 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 text-[11px] font-semibold transition cursor-pointer disabled:opacity-50"
                    >
                      <RefreshCw className={`w-3 h-3 ${busyPlatform === p.id ? 'animate-spin' : ''}`} />
                      <span>Re-auth</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDisconnect(p)}
                      disabled={busyPlatform === p.id}
                      className="flex items-center justify-center gap-1 py-1.5 rounded-lg bg-rose-950/60 hover:bg-rose-900/80 text-rose-300 border border-rose-500/30 text-[11px] font-semibold transition cursor-pointer disabled:opacity-50"
                    >
                      <Trash2 className="w-3 h-3" />
                      <span>Disconnect</span>
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    setShowAddPanel(true);
                    setAddingPlatform(null);
                  }}
                  className="w-full flex items-center justify-center gap-1.5 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-slate-300 border border-dashed border-slate-700 text-[11px] font-semibold transition cursor-pointer"
                >
                  <Plus className="w-3 h-3" />
                  <span>Connect {p.name}</span>
                </button>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
};
