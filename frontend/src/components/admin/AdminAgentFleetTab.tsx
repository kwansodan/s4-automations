import React, { useEffect, useState, useCallback } from 'react';
import {
  Activity,
  AlertCircle,
  ArrowLeft,
  ArrowRight,
  BarChart3,
  Bot,
  Building2,
  Check,
  CheckCircle2,
  Copy,
  Download,
  ExternalLink,
  FileSpreadsheet,
  FileText,
  Landmark,
  Layers,
  Mail,
  MessageSquare,
  Play,
  Plus,
  Receipt,
  RefreshCw,
  Scale,
  Search,
  Server,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Upload,
  X,
} from 'lucide-react';
import {
  fetchAdminAgentFleet,
  fetchAdminAgentMessages,
  fetchAdminAgentRuns,
  fetchAdminGatewayHealth,
  provisionAdminEmailParseRoute,
  testAdminEmailRoute,
  sendAdminTestEmail,
  fetchStockAgentCatalog,
  promoteAgentToStockTemplate,
  downloadVendorMasterTemplate,
  importVendorsCsv,
  deployStockAgent,
  triggerAgentHeartbeat,
} from '../../lib/api';
import type {
  AdminAgentFleetEntry,
  AdminAgentMessageEntry,
  AdminAgentRunEntry,
  GatewayHealthData,
  StockAgentTemplate,
  DeployStockAgentPayload,
} from '../../types/admin';
import { useAutomation } from '../../context/AutomationContext';

export const AdminAgentFleetTab: React.FC = () => {
  const { addLog } = useAutomation();

  const [subView, setSubView] = useState<'fleet' | 'catalog' | 'runs' | 'messages' | 'gateways'>('fleet');
  const [fleet, setFleet] = useState<AdminAgentFleetEntry[]>([]);
  const [catalog, setCatalog] = useState<StockAgentTemplate[]>([]);
  const [virtualDomain, setVirtualDomain] = useState('agents.service4gh.com');
  const [runs, setRuns] = useState<AdminAgentRunEntry[]>([]);
  const [messages, setMessages] = useState<AdminAgentMessageEntry[]>([]);
  const [gatewayHealth, setGatewayHealth] = useState<GatewayHealthData | null>(null);

  // Unified Catalog filtering & promotion state
  const [catalogScope, setCatalogScope] = useState<'all' | 'stock' | 'deployed'>('all');
  const [catalogSection, setCatalogSection] = useState<string>('ALL');
  const [catalogSearch, setCatalogSearch] = useState<string>('');
  const [isPromoting, setIsPromoting] = useState<string | null>(null);
  const [stockCount, setStockCount] = useState<number>(5);
  const [deployedCount, setDeployedCount] = useState<number>(0);

  const [statusFilter, setStatusFilter] = useState('');
  const [channelFilter, setChannelFilter] = useState('');
  const [selectedRun, setSelectedRun] = useState<AdminAgentRunEntry | null>(null);

  const [isLoading, setIsLoading] = useState(true);
  const [isProvisioningEmailRoute, setIsProvisioningEmailRoute] = useState(false);
  const [testRouteEmail, setTestRouteEmail] = useState('paulux-salon-1.f-ap@agents.service4gh.com');
  const [isTestingRoute, setIsTestingRoute] = useState(false);
  const [testRouteResult, setTestRouteResult] = useState<any | null>(null);
  const [diagEmail, setDiagEmail] = useState('');
  const [isSendingDiagEmail, setIsSendingDiagEmail] = useState(false);
  const [diagEmailResult, setDiagEmailResult] = useState<any | null>(null);
  const [isTriggering, setIsTriggering] = useState(false);
  const [notice, setNotice] = useState('');
  const [error, setError] = useState('');

  // Deployment Wizard State
  const [isDeployModalOpen, setIsDeployModalOpen] = useState(false);
  const [deployStep, setDeployStep] = useState<1 | 2 | 3 | 4 | 5>(1);
  const [selectedTemplate, setSelectedTemplate] = useState<StockAgentTemplate | null>(null);
  const [deployClientId, setDeployClientId] = useState('');
  const [deployAgentName, setDeployAgentName] = useState('');
  const [deployAutonomy, setDeployAutonomy] = useState('semi_autonomous');
  const [deployChannel, setDeployChannel] = useState('EMAIL');
  const [deployCustomPrompt, setDeployCustomPrompt] = useState('');
  const [vendorCsvText, setVendorCsvText] = useState('');
  const [isImportingVendors, setIsImportingVendors] = useState(false);
  const [importedVendorCount, setImportedVendorCount] = useState(0);
  const [telegramChatId, setTelegramChatId] = useState('');
  const [telegramSpaceType, setTelegramSpaceType] = useState('INTERNAL_CONTROLLER_SPACE');
  const [isDeploying, setIsDeploying] = useState(false);
  const [deploySuccessReceipt, setDeploySuccessReceipt] = useState<any | null>(null);
  const [copiedText, setCopiedText] = useState<string | null>(null);

  // Distinct clients from fleet
  const distinctClients = Array.from(
    new Map(
      fleet
        .filter((a) => a.client_id)
        .map((a) => [a.client_id, { id: a.client_id, name: a.client_name || a.client_id }])
    ).values()
  );

  const loadAll = useCallback(async () => {
    setIsLoading(true);
    setError('');
    try {
      const [fleetRes, catalogRes, runsRes, msgRes, gwRes] = await Promise.all([
        fetchAdminAgentFleet(),
        fetchStockAgentCatalog().catch(() => ({
          total_count: 5,
          total_templates: 5,
          stock_count: 5,
          deployed_count: 0,
          templates: [],
          agents: [],
          virtual_email_domain: 'agents.service4gh.com',
        })),
        fetchAdminAgentRuns({ status_filter: statusFilter || undefined, limit: 60 }),
        fetchAdminAgentMessages({ channel: channelFilter || undefined, limit: 60 }),
        fetchAdminGatewayHealth(),
      ]);
      setFleet(fleetRes.agents || []);
      const allAgents = (catalogRes as any).agents?.length
        ? (catalogRes as any).agents
        : catalogRes.templates || [];
      setCatalog(allAgents);
      setStockCount((catalogRes as any).stock_count ?? (catalogRes.templates?.length || 5));
      setDeployedCount((catalogRes as any).deployed_count ?? 0);
      setVirtualDomain(catalogRes.virtual_email_domain || 'agents.service4gh.com');
      setRuns(runsRes.runs || []);
      setMessages(msgRes.messages || []);
      setGatewayHealth(gwRes);
    } catch (err: any) {
      setError(err.message || 'Failed loading global agent telemetry.');
    } finally {
      setIsLoading(false);
    }
  }, [statusFilter, channelFilter]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const handleTriggerHeartbeat = async (clientId?: string) => {
    setIsTriggering(true);
    setNotice('');
    try {
      const res = await triggerAgentHeartbeat({ client_id: clientId, force: Boolean(clientId) });
      const msg = `Evaluated ${res.agents_evaluated} agents across ${res.clients_checked} clients (${res.runs_executed} executed).`;
      setNotice(msg);
      addLog('success', msg);
      await loadAll();
    } catch (err: any) {
      setError(err.message || 'Heartbeat trigger failed.');
    } finally {
      setIsTriggering(false);
    }
  };

  const handleCopy = (text: string) => {
    navigator.clipboard.writeText(text);
    setCopiedText(text);
    setTimeout(() => setCopiedText(null), 2000);
  };

  const handleDownloadTemplate = async () => {
    try {
      const csv = await downloadVendorMasterTemplate(deployClientId || 'client');
      const blob = new Blob([csv], { type: 'text/csv' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `vendor_import_template_${deployClientId || 'client'}.csv`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: any) {
      setError(err.message || 'Failed downloading vendor template.');
    }
  };

  const handleImportCsv = async () => {
    if (!vendorCsvText.trim()) return;
    setIsImportingVendors(true);
    setError('');
    try {
      const res = await importVendorsCsv(deployClientId || 'anr_group', vendorCsvText);
      setImportedVendorCount(res.imported_count);
      setNotice(`Successfully imported ${res.imported_count} approved vendor records.`);
    } catch (err: any) {
      setError(err.message || 'Failed importing vendor records from CSV.');
    } finally {
      setIsImportingVendors(false);
    }
  };

  const openDeployWizard = (tmpl?: StockAgentTemplate) => {
    const t = tmpl || catalog[0] || null;
    setSelectedTemplate(t);
    setDeployStep(1);
    setDeploySuccessReceipt(null);
    setVendorCsvText('');
    setImportedVendorCount(0);
    setTelegramChatId('');
    setTelegramSpaceType('INTERNAL_CONTROLLER_SPACE');

    const firstClient = distinctClients[0];
    const initialClientId = firstClient ? firstClient.id : 'anr_group';
    const initialClientName = firstClient ? firstClient.name : 'ANR Group';
    setDeployClientId(initialClientId);
    setDeployAgentName(`${initialClientName} ${t?.short_name || 'Agent'}`);
    setDeployAutonomy(t?.default_autonomy || 'semi_autonomous');
    setDeployChannel(t?.suggested_channels[0] || 'EMAIL');
    setIsDeployModalOpen(true);
  };

  const handleExecuteDeploy = async () => {
    if (!selectedTemplate || !deployClientId) return;
    setIsDeploying(true);
    setError('');
    try {
      const payload: DeployStockAgentPayload = {
        client_id: deployClientId,
        agent_template_id: selectedTemplate.template_id,
        agent_name: deployAgentName || undefined,
        autonomy_level: deployAutonomy,
        preferred_channel: deployChannel,
        custom_prompt: deployCustomPrompt || undefined,
      };

      if (telegramChatId.trim()) {
        payload.telegram_space_bindings = [
          {
            chat_id: telegramChatId.trim(),
            space_type: telegramSpaceType,
            space_title: `${deployAgentName} Telegram Space`,
          },
        ];
      }

      const res = await deployStockAgent(payload);
      setDeploySuccessReceipt(res);
      addLog('success', `Deployed ${res.agent?.name} to client ${deployClientId}`);
      await loadAll();
    } catch (err: any) {
      setError(err.message || 'Deployment failed.');
    } finally {
      setIsDeploying(false);
    }
  };

  const handlePromoteToStock = async (agentId?: string, agentName?: string) => {
    if (!agentId) return;
    setIsPromoting(agentId);
    setError('');
    try {
      await promoteAgentToStockTemplate(agentId);
      setNotice(`Successfully promoted "${agentName || agentId}" to a Global Stock Template in the unified registry.`);
      addLog('success', `Promoted agent ${agentId} to stock template.`);
      await loadAll();
    } catch (err: any) {
      setError(err.message || 'Failed to promote agent to stock template.');
    } finally {
      setIsPromoting(null);
    }
  };

  const getTemplateIcon = (iconName: string) => {
    switch (iconName) {
      case 'Receipt':
        return Receipt;
      case 'FileSpreadsheet':
        return FileSpreadsheet;
      case 'Landmark':
        return Landmark;
      case 'Scale':
        return Scale;
      case 'BarChart3':
        return BarChart3;
      case 'Layers':
        return Layers;
      default:
        return Bot;
    }
  };

  const filteredCatalog = catalog.filter((item) => {
    if (catalogScope === 'stock' && !item.is_stock_template) return false;
    if (catalogScope === 'deployed' && item.is_stock_template) return false;

    if (catalogSection !== 'ALL') {
      const sec = (item.section || '').toUpperCase();
      if (catalogSection === 'AP' && sec !== 'AP' && sec !== 'F_AP') return false;
      if (catalogSection !== 'AP' && sec !== catalogSection) return false;
    }

    if (catalogSearch.trim()) {
      const q = catalogSearch.trim().toLowerCase();
      const matchName = (item.name || '').toLowerCase().includes(q);
      const matchShort = (item.short_name || '').toLowerCase().includes(q);
      const matchDesc = (item.description || '').toLowerCase().includes(q);
      const matchClient = (item.client_name || item.client_id || '').toLowerCase().includes(q);
      const matchBadge = (item.badge || '').toLowerCase().includes(q);
      if (!matchName && !matchShort && !matchDesc && !matchClient && !matchBadge) return false;
    }

    return true;
  });

  const runBadge = (status: string) => {
    const s = (status || '').toUpperCase();
    if (s === 'COMPLETED' || s === 'SUCCESS') {
      return 'bg-emerald-50 text-emerald-700 border-emerald-200';
    }
    if (s === 'FAILED' || s === 'ERROR') {
      return 'bg-rose-50 text-rose-700 border-rose-200';
    }
    if (s === 'RUNNING') {
      return 'bg-sky-50 text-[#0284C7] border-[#BAE6FD]';
    }
    return 'bg-slate-100 text-slate-700 border-[#E2E8F0]';
  };

  const formatVirtualEmailPreview = (cid: string, tmplId: string) => {
    const cSlug = (cid || 'client').replace(/_/g, '-').toLowerCase();
    const aSlug = (tmplId || 'agent').replace(/_/g, '-').toLowerCase();
    return `${cSlug}.${aSlug}@${virtualDomain}`;
  };

  return (
    <div className="space-y-5 animate-in fade-in duration-200">
      {/* Top Toolbar */}
      <div className="bg-white rounded-2xl border border-[#E2E8F0] p-4 sm:p-5 flex flex-col lg:flex-row lg:items-center lg:justify-between gap-4 shadow-xs">
        <div>
          <h2 className="text-base font-bold text-[#0F172A]">Global AI Agent Fleet Monitor</h2>
          <p className="text-xs text-[#64748B] mt-0.5">
            Monitor autonomous agent identities, ReAct tool traces, inbound/outbound threads, and stock agent deployments.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={() => openDeployWizard()}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer shadow-xs transition"
          >
            <Plus className="w-3.5 h-3.5" />
            + Deploy Agent to Client
          </button>
          <button
            onClick={() => handleTriggerHeartbeat()}
            disabled={isTriggering}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-[#0284C7] hover:bg-[#0369A1] text-white text-xs font-semibold cursor-pointer disabled:opacity-60 transition"
          >
            <Play className={`w-3.5 h-3.5 ${isTriggering ? 'animate-pulse' : ''}`} />
            {isTriggering ? 'Running Fleet Sweep...' : 'Trigger Heartbeat Sweep'}
          </button>
          <button
            onClick={loadAll}
            disabled={isLoading}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl bg-white hover:bg-slate-50 border border-[#E2E8F0] text-xs font-semibold text-[#0F172A] cursor-pointer transition"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isLoading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        </div>
      </div>

      {/* Sub-view Pills */}
      <div className="flex flex-wrap items-center gap-2">
        {[
          { id: 'fleet', label: `Active Deployments (${fleet.length})`, icon: Bot },
          { id: 'catalog', label: `Stock & Pipeline Catalog (${catalog.length || 5})`, icon: Sparkles },
          { id: 'runs', label: `Execution Runs (${runs.length})`, icon: Activity },
          { id: 'messages', label: `Multi-Channel Logs (${messages.length})`, icon: MessageSquare },
          { id: 'gateways', label: 'Email & WhatsApp Gateways', icon: Server },
        ].map((tab) => {
          const Icon = tab.icon;
          const active = subView === tab.id;
          return (
            <button
              key={tab.id}
              onClick={() => setSubView(tab.id as any)}
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl text-xs font-semibold border transition cursor-pointer ${
                active
                  ? 'bg-[#F0F9FF] text-[#0284C7] border-[#BAE6FD] shadow-2xs'
                  : 'bg-white text-[#64748B] border-[#E2E8F0] hover:bg-slate-50'
              }`}
            >
              <Icon className="w-3.5 h-3.5" />
              {tab.label}
            </button>
          );
        })}
      </div>

      {notice && (
        <div className="px-4 py-3 rounded-xl bg-emerald-50 border border-emerald-200 text-xs font-medium text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}
      {error && (
        <div className="px-4 py-3 rounded-xl bg-rose-50 border border-rose-200 text-xs font-medium text-rose-700 flex items-center gap-2">
          <ShieldAlert className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* SUBVIEW 1: Active Fleet Registry */}
      {subView === 'fleet' && (
        <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-xs overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead>
              <tr className="border-b border-[#E2E8F0] text-[11px] font-bold uppercase tracking-wider text-[#64748B] font-mono">
                <th className="py-2.5 pr-4">Client / Tenant</th>
                <th className="py-2.5 pr-4">Agent Persona &amp; Virtual Inbound Email</th>
                <th className="py-2.5 pr-4">Section &amp; Channels</th>
                <th className="py-2.5 pr-4">Autonomy Mode</th>
                <th className="py-2.5 pr-4">Runs (7d)</th>
                <th className="py-2.5 text-right">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0] text-xs">
              {fleet.map((agent) => (
                <tr key={`${agent.client_id}_${agent.id}`} className="hover:bg-[#F8FAFC]">
                  <td className="py-3 pr-4">
                    <div className="font-semibold text-[#0F172A]">{agent.client_name}</div>
                    <div className="text-[11px] text-[#64748B]">{agent.organization_name}</div>
                  </td>
                  <td className="py-3 pr-4">
                    <div className="font-medium text-[#0F172A]">
                      {agent.name || agent.agent_persona_name || 'Autonomous Agent'}
                    </div>
                    <div className="flex items-center gap-1.5 mt-0.5">
                      <span className="text-[11px] font-mono text-[#0284C7] bg-sky-50 px-2 py-0.5 rounded border border-[#BAE6FD]">
                        {agent.agent_email || 'No email assigned'}
                      </span>
                      {agent.agent_email && (
                        <button
                          onClick={() => handleCopy(agent.agent_email!)}
                          title="Copy dedicated email"
                          className="p-1 rounded text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
                        >
                          {copiedText === agent.agent_email ? (
                            <Check className="w-3 h-3 text-emerald-600" />
                          ) : (
                            <Copy className="w-3 h-3" />
                          )}
                        </button>
                      )}
                    </div>
                  </td>
                  <td className="py-3 pr-4">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-bold font-mono uppercase bg-slate-100 text-slate-700 border border-slate-200">
                        {agent.section || 'AR'}
                      </span>
                      <span className="text-[10px] text-slate-500 font-mono">
                        {agent.preferred_channel || 'EMAIL'}
                      </span>
                    </div>
                  </td>
                  <td className="py-3 pr-4">
                    <span className="text-[11px] font-medium text-slate-700 capitalize">
                      {(agent.autonomy_level || 'semi_autonomous').replace('_', ' ')}
                    </span>
                  </td>
                  <td className="py-3 pr-4">
                    <div className="font-mono text-[11px] text-[#0F172A]">
                      {agent.runs_7d || 0} runs
                      {Boolean(agent.failed_7d && agent.failed_7d > 0) && (
                        <span className="text-rose-600 ml-1">({agent.failed_7d} failed)</span>
                      )}
                    </div>
                    {agent.latest_run_status && (
                      <span className={`inline-block px-1.5 py-0.5 rounded text-[10px] font-bold border mt-0.5 ${runBadge(agent.latest_run_status)}`}>
                        {agent.latest_run_status}
                      </span>
                    )}
                  </td>
                  <td className="py-3 text-right">
                    <button
                      onClick={() => handleTriggerHeartbeat(agent.client_id)}
                      disabled={isTriggering}
                      className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-[11px] font-semibold cursor-pointer transition"
                    >
                      Sweep
                    </button>
                  </td>
                </tr>
              ))}
              {fleet.length === 0 && (
                <tr>
                  <td colSpan={6} className="py-8 text-center text-slate-400">
                    No active agent instances deployed yet. Open the Stock Agent Catalog to deploy.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      )}

      {/* SUBVIEW 2: Stock & Pipeline Catalog & Library */}
      {subView === 'catalog' && (
        <div className="space-y-4">
          <div className="bg-gradient-to-r from-sky-50 via-indigo-50 to-emerald-50 rounded-2xl border border-sky-100 p-5">
            <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
              <div>
                <h3 className="text-sm font-bold text-[#0F172A] flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-sky-600" />
                  Unified Accounting Agent &amp; Pipeline Registry
                </h3>
                <p className="text-xs text-[#64748B] mt-0.5">
                  Single database registry containing global stock agent templates and live client ingestion pipelines. Platform admins can deploy templates to clients or promote client pipelines into global stock templates.
                </p>
              </div>
              <div className="text-right">
                <span className="text-[11px] font-mono text-slate-500">Inbound Mailjet Domain:</span>
                <span className="block text-xs font-mono font-bold text-[#0284C7]">{virtualDomain}</span>
              </div>
            </div>
          </div>

          {/* Filtering Controls: Scope, Section, Search */}
          <div className="bg-white rounded-2xl border border-[#E2E8F0] p-4 space-y-3">
            <div className="flex flex-col md:flex-row md:items-center justify-between gap-3">
              {/* Scope Pills */}
              <div className="flex flex-wrap items-center gap-2">
                <span className="text-xs font-semibold text-[#0F172A] mr-1">Registry Scope:</span>
                <button
                  onClick={() => setCatalogScope('all')}
                  className={`px-3 py-1 rounded-lg text-xs font-mono font-medium border cursor-pointer transition ${
                    catalogScope === 'all'
                      ? 'bg-[#F0F9FF] text-[#0284C7] border-[#BAE6FD]'
                      : 'bg-white text-slate-600 border-[#E2E8F0] hover:bg-slate-50'
                  }`}
                >
                  All Agents ({catalog.length})
                </button>
                <button
                  onClick={() => setCatalogScope('stock')}
                  className={`px-3 py-1 rounded-lg text-xs font-mono font-medium border cursor-pointer transition ${
                    catalogScope === 'stock'
                      ? 'bg-[#F0F9FF] text-[#0284C7] border-[#BAE6FD]'
                      : 'bg-white text-slate-600 border-[#E2E8F0] hover:bg-slate-50'
                  }`}
                >
                  Stock Templates ({stockCount})
                </button>
                <button
                  onClick={() => setCatalogScope('deployed')}
                  className={`px-3 py-1 rounded-lg text-xs font-mono font-medium border cursor-pointer transition ${
                    catalogScope === 'deployed'
                      ? 'bg-[#F0F9FF] text-[#0284C7] border-[#BAE6FD]'
                      : 'bg-white text-slate-600 border-[#E2E8F0] hover:bg-slate-50'
                  }`}
                >
                  Client Pipelines &amp; Custom ({deployedCount})
                </button>
              </div>

              {/* Search Bar */}
              <div className="relative min-w-[240px]">
                <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  placeholder="Search agents or pipelines..."
                  value={catalogSearch}
                  onChange={(e) => setCatalogSearch(e.target.value)}
                  className="w-full pl-9 pr-3 py-1.5 bg-slate-50 border border-[#E2E8F0] rounded-xl text-xs text-[#0F172A] placeholder-slate-400 focus:outline-hidden focus:border-sky-500 transition"
                />
              </div>
            </div>

            {/* Section Pills */}
            <div className="flex flex-wrap items-center gap-1.5 pt-2 border-t border-slate-100">
              <span className="text-[11px] font-semibold text-slate-500 mr-2">Section:</span>
              {[
                { id: 'ALL', label: 'All Sections' },
                { id: 'AP', label: 'Accounts Payable' },
                { id: 'AR', label: 'Revenue & Billing' },
                { id: 'BANK', label: 'Cash & Treasury' },
                { id: 'GL', label: 'General Ledger' },
                { id: 'FR', label: 'Financial Reporting' },
              ].map((sec) => (
                <button
                  key={sec.id}
                  onClick={() => setCatalogSection(sec.id)}
                  className={`px-2.5 py-1 rounded-md text-[11px] font-medium border cursor-pointer transition ${
                    catalogSection === sec.id
                      ? 'bg-slate-900 text-white border-slate-900'
                      : 'bg-slate-50 text-slate-600 border-slate-200 hover:bg-slate-100'
                  }`}
                >
                  {sec.label}
                </button>
              ))}
            </div>
          </div>

          {/* Cards Grid */}
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {filteredCatalog.map((item) => {
              const Icon = getTemplateIcon(item.icon || 'Bot');
              const isStock = item.is_stock_template !== false;
              return (
                <div
                  key={item.id || item.template_id}
                  className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-xs flex flex-col justify-between hover:border-sky-300 hover:shadow-md transition"
                >
                  <div className="space-y-3">
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex items-center gap-2.5">
                        <div className={`p-2.5 rounded-xl border ${
                          isStock
                            ? 'bg-sky-50 border-sky-100 text-[#0284C7]'
                            : 'bg-emerald-50 border-emerald-100 text-emerald-700'
                        }`}>
                          <Icon className="w-5 h-5" />
                        </div>
                        <div>
                          <span className={`text-[10px] font-mono uppercase tracking-wider font-bold px-2 py-0.5 rounded border ${
                            isStock
                              ? 'text-[#0284C7] bg-sky-50 border-[#BAE6FD]'
                              : 'text-emerald-700 bg-emerald-50 border-emerald-200'
                          }`}>
                            {item.badge || (isStock ? 'Stock Template' : 'Client Pipeline')}
                          </span>
                          <h4 className="text-sm font-bold text-[#0F172A] mt-1">{item.short_name || item.name}</h4>
                        </div>
                      </div>
                      {isStock ? (
                        <span className="text-[11px] font-mono font-semibold text-slate-500 bg-slate-100 px-2 py-0.5 rounded">
                          {item.live_deployments_count || 0} deployed
                        </span>
                      ) : (
                        <span className="text-[10px] font-semibold text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded">
                          {item.client_name || item.client_id}
                        </span>
                      )}
                    </div>

                    <p className="text-xs text-[#64748B] leading-relaxed">
                      {item.description || item.human_instructions || 'Autonomous accounting agent pipeline.'}
                    </p>

                    {!isStock && (
                      <div className="grid grid-cols-2 gap-2 p-2.5 bg-slate-50 rounded-xl border border-slate-100 text-[11px]">
                        <div>
                          <span className="text-slate-400 block text-[10px] font-mono">Source / Ingestion</span>
                          <span className="font-semibold text-slate-700">{item.source_type || 'Email'}</span>
                        </div>
                        <div>
                          <span className="text-slate-400 block text-[10px] font-mono">Schedule</span>
                          <span className="font-semibold text-slate-700">{item.schedule || 'Daily'}</span>
                        </div>
                        <div>
                          <span className="text-slate-400 block text-[10px] font-mono">Total Runs</span>
                          <span className="font-semibold text-slate-700 font-mono">{item.total_runs_count || 0} runs</span>
                        </div>
                        <div>
                          <span className="text-slate-400 block text-[10px] font-mono">Status</span>
                          <span className="font-semibold text-emerald-600 font-mono">
                            {item.is_active !== false ? 'Active' : 'Paused'}
                          </span>
                        </div>
                      </div>
                    )}

                    {item.capabilities && item.capabilities.length > 0 && (
                      <div>
                        <h5 className="text-[10px] font-bold uppercase tracking-wider text-slate-400 font-mono mb-1.5">
                          Capabilities &amp; Tools
                        </h5>
                        <ul className="space-y-1">
                          {item.capabilities.slice(0, 4).map((cap, i) => (
                            <li key={i} className="text-[11px] text-slate-700 flex items-start gap-1.5">
                              <Check className="w-3.5 h-3.5 text-emerald-600 shrink-0 mt-0.5" />
                              <span>{cap}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )}

                    <div className="pt-2 border-t border-slate-100 flex flex-wrap gap-1.5">
                      {item.requires_vendor_master && (
                        <span className="text-[10px] font-mono bg-amber-50 text-amber-800 border border-amber-200 px-2 py-0.5 rounded flex items-center gap-1">
                          <ShieldAlert className="w-3 h-3" /> Requires Vendor Master
                        </span>
                      )}
                      {item.suggested_channels && item.suggested_channels.length > 0 && (
                        <span className="text-[10px] font-mono bg-slate-100 text-slate-700 px-2 py-0.5 rounded">
                          Channels: {item.suggested_channels.join(', ')}
                        </span>
                      )}
                      {item.agent_email && (
                        <span className="text-[10px] font-mono bg-sky-50 text-sky-700 px-2 py-0.5 rounded truncate max-w-full">
                          {item.agent_email}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="mt-5 pt-4 border-t border-slate-100">
                    {isStock ? (
                      <button
                        onClick={() => openDeployWizard(item)}
                        className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-[#0284C7] hover:bg-[#0369A1] text-white text-xs font-semibold cursor-pointer shadow-xs transition"
                      >
                        <Plus className="w-3.5 h-3.5" />
                        Deploy to Client
                      </button>
                    ) : (
                      <button
                        onClick={() => handlePromoteToStock(item.id || item.template_id, item.name)}
                        disabled={isPromoting === (item.id || item.template_id)}
                        className="w-full inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer shadow-xs transition disabled:opacity-60"
                      >
                        {isPromoting === (item.id || item.template_id) ? (
                          <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                        ) : (
                          <Sparkles className="w-3.5 h-3.5 text-amber-400" />
                        )}
                        Promote to Stock Template
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
            {filteredCatalog.length === 0 && (
              <div className="col-span-full py-12 text-center text-slate-400 bg-white rounded-2xl border border-[#E2E8F0]">
                No accounting agents or pipelines match the selected filters.
              </div>
            )}
          </div>
        </div>
      )}

      {/* SUBVIEW 3: Execution Runs */}
      {subView === 'runs' && (
        <div className="space-y-4">
          <div className="bg-white rounded-2xl border border-[#E2E8F0] p-4 flex flex-wrap items-center gap-3">
            <span className="text-xs font-semibold text-[#0F172A]">Filter Runs:</span>
            {['', 'COMPLETED', 'FAILED', 'RUNNING'].map((st) => (
              <button
                key={st}
                onClick={() => setStatusFilter(st)}
                className={`px-3 py-1 rounded-lg text-xs font-mono font-medium border cursor-pointer ${
                  statusFilter === st
                    ? 'bg-[#F0F9FF] text-[#0284C7] border-[#BAE6FD]'
                    : 'bg-white text-slate-600 border-[#E2E8F0] hover:bg-slate-50'
                }`}
              >
                {st || 'ALL'}
              </button>
            ))}
          </div>

          <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-xs overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-[#E2E8F0] text-[11px] font-bold uppercase tracking-wider text-[#64748B] font-mono">
                  <th className="py-2.5 pr-4">Client / Trigger</th>
                  <th className="py-2.5 pr-4">Goal Summary</th>
                  <th className="py-2.5 pr-4">Status</th>
                  <th className="py-2.5 pr-4">Tools Executed</th>
                  <th className="py-2.5 pr-4">Timestamp</th>
                  <th className="py-2.5 text-right">Trace</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0] text-xs">
                {runs.map((r) => (
                  <tr key={r.id} className="hover:bg-[#F8FAFC]">
                    <td className="py-3 pr-4">
                      <div className="font-semibold text-[#0F172A]">{r.client_name}</div>
                      <div className="text-[11px] font-mono text-slate-500">{r.trigger_type}</div>
                    </td>
                    <td className="py-3 pr-4 max-w-xs truncate text-[#0F172A]">
                      {r.summary || 'Autonomous workflow execution'}
                    </td>
                    <td className="py-3 pr-4">
                      <span className={`px-2 py-0.5 rounded text-[10px] font-bold font-mono border ${runBadge(r.status)}`}>
                        {r.status}
                      </span>
                    </td>
                    <td className="py-3 pr-4 font-mono text-[11px] text-[#0F172A]">
                      {(r.actions_taken || []).length} actions
                    </td>
                    <td className="py-3 pr-4 text-[11px] text-slate-500 font-mono">
                      {r.started_at ? new Date(r.started_at).toLocaleString() : 'N/A'}
                    </td>
                    <td className="py-3 text-right">
                      <button
                        onClick={() => setSelectedRun(r)}
                        className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 text-slate-700 text-[11px] font-semibold cursor-pointer transition"
                      >
                        Inspect
                      </button>
                    </td>
                  </tr>
                ))}
                {runs.length === 0 && (
                  <tr>
                    <td colSpan={6} className="py-8 text-center text-slate-400">
                      No agent runs recorded matching filter.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* SUBVIEW 4: Comms Logs */}
      {subView === 'messages' && (
        <div className="space-y-4">
          <div className="bg-white rounded-2xl border border-[#E2E8F0] p-4 flex flex-wrap items-center gap-3">
            <span className="text-xs font-semibold text-[#0F172A]">Channel Filter:</span>
            {['', 'EMAIL', 'TELEGRAM', 'WHATSAPP'].map((ch) => (
              <button
                key={ch}
                onClick={() => setChannelFilter(ch)}
                className={`px-3 py-1 rounded-lg text-xs font-mono font-medium border cursor-pointer ${
                  channelFilter === ch
                    ? 'bg-[#F0F9FF] text-[#0284C7] border-[#BAE6FD]'
                    : 'bg-white text-slate-600 border-[#E2E8F0] hover:bg-slate-50'
                }`}
              >
                {ch || 'ALL'}
              </button>
            ))}
          </div>

          <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-xs overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="border-b border-[#E2E8F0] text-[11px] font-bold uppercase tracking-wider text-[#64748B] font-mono">
                  <th className="py-2.5 pr-4">Channel &amp; Direction</th>
                  <th className="py-2.5 pr-4">Client</th>
                  <th className="py-2.5 pr-4">From / To</th>
                  <th className="py-2.5 pr-4">Subject / Preview</th>
                  <th className="py-2.5 text-right">Timestamp</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0] text-xs">
                {messages.map((m) => (
                  <tr key={m.id} className="hover:bg-[#F8FAFC]">
                    <td className="py-3 pr-4">
                      <div className="flex items-center gap-1.5">
                        <span className="px-2 py-0.5 rounded font-mono text-[10px] font-bold bg-slate-100 text-slate-700">
                          {m.channel}
                        </span>
                        <span className={`px-2 py-0.5 rounded font-mono text-[10px] font-bold ${
                          m.direction === 'INBOUND' ? 'bg-sky-50 text-sky-700' : 'bg-emerald-50 text-emerald-700'
                        }`}>
                          {m.direction}
                        </span>
                      </div>
                    </td>
                    <td className="py-3 pr-4 font-semibold text-[#0F172A]">{m.client_name}</td>
                    <td className="py-3 pr-4">
                      <div className="text-[11px] font-mono text-[#0F172A]">{m.sender_address}</div>
                      <div className="text-[10px] font-mono text-slate-400">to {m.recipient_address}</div>
                    </td>
                    <td className="py-3 pr-4 max-w-sm">
                      {m.subject && <div className="font-medium text-[#0F172A] truncate">{m.subject}</div>}
                      <div className="text-[11px] text-slate-500 truncate">{m.body_preview}</div>
                    </td>
                    <td className="py-3 text-right text-[11px] text-slate-400 font-mono">
                      {m.created_at ? new Date(m.created_at).toLocaleTimeString() : 'N/A'}
                    </td>
                  </tr>
                ))}
                {messages.length === 0 && (
                  <tr>
                    <td colSpan={5} className="py-8 text-center text-slate-400">
                      No communications recorded.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* SUBVIEW 5: Gateway Readiness */}
      {subView === 'gateways' && gatewayHealth && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-5">
          <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-[#0F172A] flex items-center gap-2">
                <Mail className="w-4 h-4 text-[#0284C7]" />
                {gatewayHealth.email_gateway.provider === 'mailjet'
                  ? 'Inbound Email Gateway (Mailjet Parse)'
                  : 'Inbound Email Gateway (Cloudflare Email Worker)'}
              </h3>
              <span
                className={`px-2 py-0.5 rounded text-[10px] font-bold font-mono border ${
                  gatewayHealth.email_gateway.status === 'READY'
                    ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                    : 'bg-amber-50 text-amber-700 border-amber-200'
                }`}
              >
                {gatewayHealth.email_gateway.status || 'UNKNOWN'}
              </span>
            </div>
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-1.5">
              <div>
                <span className="font-mono text-slate-500">Virtual Domain: </span>
                <span className="font-mono font-bold text-[#0284C7]">{virtualDomain}</span>
              </div>
              <div>
                <span className="font-mono text-slate-500">Global Webhook URL: </span>
                <span className="font-mono text-[11px] text-[#0F172A] break-all">
                  {gatewayHealth.email_gateway.webhook_url || 'https://aut.service4gh.com/api/v1/agents/webhooks/email/raw'}
                </span>
              </div>
              <div className="flex flex-wrap gap-3 pt-1">
                <span className={`font-mono text-[11px] font-semibold ${gatewayHealth.email_gateway.mx_configured ? 'text-emerald-700' : 'text-rose-700'}`}>
                  DNS MX: {gatewayHealth.email_gateway.mx_configured ? `OK (${(gatewayHealth.email_gateway.mx_records || []).join(', ')})` : 'MISSING'}
                </span>
                {gatewayHealth.email_gateway.provider === 'mailjet' ? (
                  <span className={`font-mono text-[11px] font-semibold ${gatewayHealth.email_gateway.parse_route_configured ? 'text-emerald-700' : 'text-amber-700'}`}>
                    Mailjet Parse Route: {gatewayHealth.email_gateway.parse_route_configured ? `ACTIVE (${gatewayHealth.email_gateway.parse_route_email || '*@' + virtualDomain})` : 'NOT REGISTERED'}
                  </span>
                ) : (
                  <span className={`font-mono text-[11px] font-semibold ${gatewayHealth.email_gateway.webhook_secret_configured ? 'text-emerald-700' : 'text-amber-700'}`}>
                    Webhook Secret: {gatewayHealth.email_gateway.webhook_secret_configured ? 'CONFIGURED' : 'NOT SET'}
                  </span>
                )}
              </div>
              {gatewayHealth.email_gateway.error && (
                <div className="text-[11px] text-amber-800 font-mono pt-0.5">
                  {gatewayHealth.email_gateway.error}
                </div>
              )}
            </div>
            {!gatewayHealth.email_gateway.mx_configured && (
              <div className="p-3 rounded-xl bg-amber-50 border border-amber-200 text-[11px] text-amber-900 space-y-1">
                <div className="font-bold">
                  {gatewayHealth.email_gateway.provider === 'mailjet'
                    ? 'Action Required in DNS:'
                    : 'Action Required in Cloudflare Email Routing:'}
                </div>
                <div>
                  {gatewayHealth.email_gateway.provider === 'mailjet' ? (
                    <>
                      Add an <code className="font-mono font-bold">MX</code> record for host <code className="font-mono font-bold">agents</code> pointing to{' '}
                      <code className="font-mono font-bold">{gatewayHealth.email_gateway.expected_mx || 'parse.mailjet.com'}</code> (Priority <code className="font-mono font-bold">10</code>).
                    </>
                  ) : (
                    <>
                      Enable <strong>Cloudflare Email Routing</strong> for <code className="font-mono font-bold">{virtualDomain}</code> (sets{' '}
                      <code className="font-mono font-bold">*.mx.cloudflare.net</code> MX records) and bind Catch-all to{' '}
                      <code className="font-mono font-bold">s4-agent-email-worker</code>.
                    </>
                  )}
                </div>
              </div>
            )}
            {gatewayHealth.email_gateway.provider === 'mailjet' ? (
              <div className="flex items-center justify-between gap-3">
                <p className="text-xs text-slate-600 leading-relaxed">
                  Mailjet MX records route inbound messages sent to <code>@{virtualDomain}</code> to the webhook above.
                </p>
                <button
                  type="button"
                  disabled={isProvisioningEmailRoute}
                  onClick={async () => {
                    setIsProvisioningEmailRoute(true);
                    setError('');
                    setNotice('');
                    try {
                      const res = await provisionAdminEmailParseRoute();
                      setNotice(`Mailjet Parse Route verified (${res.status}).`);
                      addLog('success', `Mailjet Parse Route verified: ${res.status}`);
                      await loadAll();
                    } catch (err: any) {
                      setError(err.message || 'Failed to provision Mailjet Parse Route');
                    } finally {
                      setIsProvisioningEmailRoute(false);
                    }
                  }}
                  className="shrink-0 px-3 py-1.5 rounded-lg bg-[#0284C7] hover:bg-[#0369A1] text-white text-xs font-semibold transition disabled:opacity-50 cursor-pointer"
                >
                  {isProvisioningEmailRoute ? 'Provisioning...' : 'Verify / Provision Parse Route'}
                </button>
              </div>
            ) : (
              <p className="text-xs text-slate-600 leading-relaxed">
                Cloudflare Email Routing delivers raw RFC-5322 emails for <code>*@{virtualDomain}</code> via <code>infra/cloudflare-email-worker.js</code> with full per-email Worker logs. Outbound replies continue via Mailjet v3.1.
              </p>
            )}

            <div className="pt-3 border-t border-slate-100 space-y-2">
              <div className="text-[11px] font-semibold text-slate-700">Test Agent Email Routing</div>
              <div className="flex items-center gap-2">
                <input
                  type="email"
                  value={testRouteEmail}
                  onChange={(e) => setTestRouteEmail(e.target.value)}
                  placeholder="client-slug.f-ap@agents.service4gh.com"
                  className="flex-1 px-2.5 py-1.5 text-xs font-mono border border-slate-200 rounded-lg focus:outline-none focus:border-[#0284C7]"
                />
                <button
                  type="button"
                  disabled={isTestingRoute}
                  onClick={async () => {
                    setIsTestingRoute(true);
                    setTestRouteResult(null);
                    try {
                      const res = await testAdminEmailRoute(testRouteEmail);
                      setTestRouteResult(res);
                    } catch (err: any) {
                      setTestRouteResult({ resolved: false, error: err.message || 'Test failed' });
                    } finally {
                      setIsTestingRoute(false);
                    }
                  }}
                  className="px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-900 text-white text-xs font-semibold transition disabled:opacity-50 cursor-pointer"
                >
                  {isTestingRoute ? 'Testing...' : 'Test Route'}
                </button>
              </div>
              {testRouteResult && (
                <div className={`p-2.5 rounded-lg text-[11px] font-mono border ${testRouteResult.resolved ? 'bg-emerald-50 border-emerald-200 text-emerald-900' : 'bg-rose-50 border-rose-200 text-rose-900'}`}>
                  {testRouteResult.resolved
                    ? `Matched client '${testRouteResult.client_name}' (${testRouteResult.client_id}) -> agent '${testRouteResult.agent_name}' (${testRouteResult.agent_id}, active=${String(testRouteResult.is_active)})`
                    : `Unroutable: ${testRouteResult.error}`}
                </div>
              )}
              {gatewayHealth.email_gateway.recent_unroutable_emails && gatewayHealth.email_gateway.recent_unroutable_emails.length > 0 && (
                <div className="p-2.5 rounded-lg bg-amber-50 border border-amber-200 text-[11px] space-y-1">
                  <div className="font-semibold text-amber-900">Recent Unroutable Inbound Emails:</div>
                  {gatewayHealth.email_gateway.recent_unroutable_emails.map((u, idx) => (
                    <div key={idx} className="font-mono text-amber-800 truncate">
                      {u.recipient} ({u.sender || 'unknown'}) - {u.reason}
                    </div>
                  ))}
                </div>
              )}
              {gatewayHealth.email_gateway.recent_inbound_emails && gatewayHealth.email_gateway.recent_inbound_emails.length > 0 && (
                <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200 text-[11px] space-y-1">
                  <div className="font-semibold text-slate-700">Recent Inbound Emails:</div>
                  {gatewayHealth.email_gateway.recent_inbound_emails.map((m, idx) => (
                    <div key={idx} className="font-mono text-slate-600 truncate">
                      {m.sender} -&gt; {m.recipient} | att={m.attachments_count} | reply={String(m.delivery_dispatched ?? 'pending')}
                    </div>
                  ))}
                </div>
              )}
              {gatewayHealth.email_gateway.all_parse_routes && gatewayHealth.email_gateway.all_parse_routes.length > 0 && (
                <div className="p-2.5 rounded-lg bg-slate-50 border border-slate-200 text-[11px] space-y-1">
                  <div className="font-semibold text-slate-700">Mailjet Parse Routes ({gatewayHealth.email_gateway.all_parse_routes.length}):</div>
                  {gatewayHealth.email_gateway.all_parse_routes.map((rt, idx) => (
                    <div key={idx} className="font-mono text-slate-600 truncate">
                      #{rt.id} {rt.email || '(no email)'} -&gt; {rt.url}
                    </div>
                  ))}
                </div>
              )}
              <div className="pt-2 space-y-1.5">
                <div className="text-[11px] font-semibold text-slate-700">Send Outbound Diagnostic Email (Mailjet v3.1)</div>
                <div className="flex items-center gap-2">
                  <input
                    type="email"
                    value={diagEmail}
                    onChange={(e) => setDiagEmail(e.target.value)}
                    placeholder="your-personal@gmail.com"
                    className="flex-1 px-2.5 py-1.5 text-xs font-mono border border-slate-200 rounded-lg focus:outline-none focus:border-[#0284C7]"
                  />
                  <button
                    type="button"
                    disabled={isSendingDiagEmail || !diagEmail.trim()}
                    onClick={async () => {
                      setIsSendingDiagEmail(true);
                      setDiagEmailResult(null);
                      try {
                        const res = await sendAdminTestEmail(diagEmail.trim());
                        setDiagEmailResult(res);
                      } catch (err: any) {
                        setDiagEmailResult({ success: false, response_text: err.message || 'Send failed' });
                      } finally {
                        setIsSendingDiagEmail(false);
                      }
                    }}
                    className="px-3 py-1.5 rounded-lg bg-emerald-700 hover:bg-emerald-800 text-white text-xs font-semibold transition disabled:opacity-50 cursor-pointer"
                  >
                    {isSendingDiagEmail ? 'Sending...' : 'Send Test'}
                  </button>
                </div>
                {diagEmailResult && (
                  <div className={`p-2 rounded-lg text-[11px] font-mono border break-all ${diagEmailResult.success ? 'bg-emerald-50 border-emerald-200 text-emerald-900' : 'bg-rose-50 border-rose-200 text-rose-900'}`}>
                    HTTP {diagEmailResult.status_code ?? 'ERR'} | from={diagEmailResult.from_email} | {diagEmailResult.response_text}
                  </div>
                )}
              </div>
            </div>
          </div>

          <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-xs space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-sm font-bold text-[#0F172A] flex items-center gap-2">
                <MessageSquare className="w-4 h-4 text-emerald-600" />
                Telegram &amp; WhatsApp Gateways
              </h3>
              <span className="px-2 py-0.5 rounded text-[10px] font-bold font-mono bg-emerald-50 text-emerald-700 border border-emerald-200">
                ACTIVE
              </span>
            </div>
            <div className="p-3 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-1">
              <div>
                <span className="font-mono text-slate-500">Telegram Bot Webhook: </span>
                <span className="font-mono text-[11px] text-[#0F172A] break-all">
                  https://aut.service4gh.com/api/v1/agents/webhooks/telegram
                </span>
              </div>
              <div>
                <span className="font-mono text-slate-500">WhatsApp Webhook: </span>
                <span className="font-mono text-[11px] text-[#0F172A] break-all">
                  https://aut.service4gh.com/api/v1/agents/webhooks/whatsapp
                </span>
              </div>
            </div>
            <p className="text-xs text-slate-600 leading-relaxed">
              Segregation of Duties is maintained via Telegram Space Bindings (<code>VENDOR_SPACE</code>, <code>CUSTOMER_SPACE</code>, <code>INTERNAL_CONTROLLER_SPACE</code>, <code>EXTERNAL_AUDITOR_SPACE</code>).
            </p>
          </div>
        </div>
      )}

      {/* 5-STAGE DEPLOYMENT WIZARD MODAL */}
      {isDeployModalOpen && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl border border-[#E2E8F0] shadow-2xl w-full max-w-2xl max-h-[90vh] flex flex-col overflow-hidden animate-in fade-in zoom-in-95 duration-150">
            {/* Modal Header */}
            <div className="px-6 py-4 border-b border-[#E2E8F0] bg-[#F8FAFC] flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-[#0F172A] flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-emerald-600" />
                  Deploy Stock Agent to Client Organization
                </h3>
                <p className="text-xs text-[#64748B]">
                  Stage {deployStep} of 5: {deployStep === 1 ? 'Target Client & Identity' : deployStep === 2 ? 'Approved Vendor Master' : deployStep === 3 ? 'Channel Routing' : deployStep === 4 ? 'Telegram Space Binding' : 'Review & Deploy'}
                </p>
              </div>
              <button
                onClick={() => setIsDeployModalOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {/* Step Progress Tracker */}
            <div className="px-6 py-2.5 bg-slate-50 border-b border-slate-200 flex items-center justify-between text-[11px] font-mono">
              {[
                { s: 1, label: 'Identity' },
                { s: 2, label: 'Vendor DB' },
                { s: 3, label: 'Channels' },
                { s: 4, label: 'Telegram' },
                { s: 5, label: 'Review' },
              ].map((stepItem) => (
                <div
                  key={stepItem.s}
                  className={`flex items-center gap-1.5 ${
                    deployStep === stepItem.s
                      ? 'text-[#0284C7] font-bold'
                      : deployStep > stepItem.s
                      ? 'text-emerald-700 font-semibold'
                      : 'text-slate-400'
                  }`}
                >
                  <span className={`w-5 h-5 rounded-full flex items-center justify-center text-[10px] ${
                    deployStep === stepItem.s
                      ? 'bg-sky-100 text-[#0284C7] border border-sky-300'
                      : deployStep > stepItem.s
                      ? 'bg-emerald-100 text-emerald-700 border border-emerald-300'
                      : 'bg-slate-200 text-slate-600'
                  }`}>
                    {deployStep > stepItem.s ? '✓' : stepItem.s}
                  </span>
                  <span>{stepItem.label}</span>
                </div>
              ))}
            </div>

            {/* Modal Body */}
            <div className="p-6 overflow-y-auto space-y-4">
              {deploySuccessReceipt ? (
                /* Success Screen */
                <div className="space-y-4 text-center py-4">
                  <div className="w-12 h-12 rounded-full bg-emerald-100 text-emerald-700 flex items-center justify-center mx-auto">
                    <Check className="w-6 h-6" />
                  </div>
                  <h4 className="text-base font-bold text-[#0F172A]">Agent Successfully Deployed!</h4>
                  <p className="text-xs text-slate-600 max-w-md mx-auto">
                    {deploySuccessReceipt.message}
                  </p>

                  <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 text-left space-y-2 max-w-lg mx-auto">
                    <div>
                      <span className="text-[11px] font-mono text-slate-500">Dedicated Virtual Email:</span>
                      <div className="flex items-center justify-between gap-2 bg-white px-3 py-1.5 rounded border border-slate-200 mt-1">
                        <span className="font-mono text-xs font-bold text-[#0284C7]">
                          {deploySuccessReceipt.virtual_email}
                        </span>
                        <button
                          onClick={() => handleCopy(deploySuccessReceipt.virtual_email)}
                          className="text-xs font-medium text-slate-600 hover:text-slate-900 cursor-pointer flex items-center gap-1"
                        >
                          <Copy className="w-3 h-3" />
                          {copiedText === deploySuccessReceipt.virtual_email ? 'Copied' : 'Copy'}
                        </button>
                      </div>
                    </div>
                    {deploySuccessReceipt.vendors_seeded > 0 && (
                      <div className="text-xs text-slate-700">
                        Seeded <strong>{deploySuccessReceipt.vendors_seeded}</strong> approved vendor records into client master.
                      </div>
                    )}
                    {deploySuccessReceipt.telegram_spaces_bound > 0 && (
                      <div className="text-xs text-slate-700">
                        Configured <strong>{deploySuccessReceipt.telegram_spaces_bound}</strong> Telegram space bindings.
                      </div>
                    )}
                  </div>

                  <button
                    onClick={() => setIsDeployModalOpen(false)}
                    className="px-5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer shadow-xs transition"
                  >
                    Done
                  </button>
                </div>
              ) : (
                <>
                  {/* STAGE 1: Target Client & Identity */}
                  {deployStep === 1 && (
                    <div className="space-y-4">
                      <div>
                        <label className="block text-xs font-semibold text-[#0F172A] mb-1">
                          1. Target Client Organization
                        </label>
                        <select
                          value={deployClientId}
                          onChange={(e) => {
                            setDeployClientId(e.target.value);
                            const found = distinctClients.find((c) => c.id === e.target.value);
                            if (found && selectedTemplate) {
                              setDeployAgentName(`${found.name} ${selectedTemplate.short_name}`);
                            }
                          }}
                          className="w-full px-3 py-2 rounded-xl border border-[#E2E8F0] text-xs font-medium text-[#0F172A] bg-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                        >
                          {distinctClients.map((c) => (
                            <option key={c.id} value={c.id}>
                              {c.name} ({c.id})
                            </option>
                          ))}
                          {distinctClients.length === 0 && (
                            <option value="anr_group">ANR Group (anr_group)</option>
                          )}
                        </select>
                      </div>

                      <div>
                        <label className="block text-xs font-semibold text-[#0F172A] mb-1">
                          2. Select Stock Agent Template
                        </label>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                          {catalog.map((t) => (
                            <div
                              key={t.template_id}
                              onClick={() => {
                                setSelectedTemplate(t);
                                const found = distinctClients.find((c) => c.id === deployClientId);
                                const cName = found ? found.name : 'ANR Group';
                                setDeployAgentName(`${cName} ${t.short_name}`);
                                setDeployAutonomy(t.default_autonomy);
                              }}
                              className={`p-3 rounded-xl border text-left cursor-pointer transition ${
                                selectedTemplate?.template_id === t.template_id
                                  ? 'bg-sky-50 border-sky-300 ring-2 ring-sky-400'
                                  : 'bg-white border-[#E2E8F0] hover:bg-slate-50'
                              }`}
                            >
                              <div className="font-bold text-xs text-[#0F172A]">{t.short_name}</div>
                              <div className="text-[11px] text-[#64748B] line-clamp-1">{t.category}</div>
                            </div>
                          ))}
                        </div>
                      </div>

                      <div>
                        <label className="block text-xs font-semibold text-[#0F172A] mb-1">
                          3. Agent Display Persona Name
                        </label>
                        <input
                          type="text"
                          value={deployAgentName}
                          onChange={(e) => setDeployAgentName(e.target.value)}
                          placeholder="e.g. ANR Group F-AP Agent"
                          className="w-full px-3 py-2 rounded-xl border border-[#E2E8F0] text-xs font-medium text-[#0F172A] bg-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                        />
                      </div>

                      <div>
                        <label className="block text-xs font-semibold text-[#0F172A] mb-1">
                          4. Autonomy Policy
                        </label>
                        <select
                          value={deployAutonomy}
                          onChange={(e) => setDeployAutonomy(e.target.value)}
                          className="w-full px-3 py-2 rounded-xl border border-[#E2E8F0] text-xs font-medium text-[#0F172A] bg-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                        >
                          <option value="copilot">Copilot (Human review required before ledger changes)</option>
                          <option value="semi_autonomous">Semi-Autonomous (Auto-approves above 92% confidence)</option>
                          <option value="fully_autonomous">Full Autopilot (Continuous autonomous posting)</option>
                        </select>
                      </div>
                    </div>
                  )}

                  {/* STAGE 2: Approved Vendor Master */}
                  {deployStep === 2 && (
                    <div className="space-y-4">
                      <div className="p-3.5 rounded-xl bg-amber-50 border border-amber-200 text-xs text-amber-900 flex items-start gap-2.5">
                        <ShieldAlert className="w-4 h-4 text-amber-700 shrink-0 mt-0.5" />
                        <div>
                          <strong className="block mb-0.5 text-amber-950">Anti-Fraud Bank Account Shield</strong>
                          Inbound invoices are validated against this approved database. If an invoice lists a bank account or MoMo number that does not match the approved vendor master, posting is immediately blocked and a security alert is dispatched.
                        </div>
                      </div>

                      <div className="flex items-center justify-between">
                        <span className="text-xs font-semibold text-[#0F172A]">
                          Approved Vendor Records Database
                        </span>
                        <button
                          onClick={handleDownloadTemplate}
                          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
                        >
                          <Download className="w-3.5 h-3.5" />
                          Download CSV Template
                        </button>
                      </div>

                      <div>
                        <label className="block text-[11px] font-mono text-slate-500 mb-1">
                          Paste CSV rows or import file (vendor_name,tin_number,bank_name,account_number,momo_number,wht_rate):
                        </label>
                        <textarea
                          rows={6}
                          value={vendorCsvText}
                          onChange={(e) => setVendorCsvText(e.target.value)}
                          placeholder={"vendor_name,tin_number,bank_name,bank_branch,account_number,account_name,momo_number,momo_network,default_wht_rate,payment_terms,contact_email,contact_phone,preferred_channel\nABC Logistics Ltd,C0012345678,Ecobank Ghana,Ridge,1441000123456,ABC Logistics Ltd,,,0.05,Net 14,billing@abclogistics.com,+233241112233,EMAIL"}
                          className="w-full p-3 rounded-xl border border-[#E2E8F0] font-mono text-[11px] text-[#0F172A] bg-slate-50 focus:bg-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                        />
                      </div>

                      <div className="flex items-center justify-between">
                        <button
                          onClick={handleImportCsv}
                          disabled={!vendorCsvText.trim() || isImportingVendors}
                          className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold cursor-pointer disabled:opacity-50"
                        >
                          <Upload className="w-3 h-3" />
                          {isImportingVendors ? 'Importing...' : 'Validate & Import CSV to Master'}
                        </button>
                        {importedVendorCount > 0 && (
                          <span className="text-xs font-bold text-emerald-700 flex items-center gap-1">
                            <Check className="w-3.5 h-3.5" /> {importedVendorCount} vendors imported
                          </span>
                        )}
                      </div>
                    </div>
                  )}

                  {/* STAGE 3: Channel Election */}
                  {deployStep === 3 && (
                    <div className="space-y-4">
                      <div>
                        <label className="block text-xs font-semibold text-[#0F172A] mb-1">
                          Party-Elected Primary Channel
                        </label>
                        <select
                          value={deployChannel}
                          onChange={(e) => setDeployChannel(e.target.value)}
                          className="w-full px-3 py-2 rounded-xl border border-[#E2E8F0] text-xs font-medium text-[#0F172A] bg-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                        >
                          <option value="EMAIL">Email (Subdomain Inbound Parse - $0.00)</option>
                          <option value="TELEGRAM">Telegram Bot (Space-Aware Channels)</option>
                          <option value="WHATSAPP">WhatsApp Cloud API (Multi-Tenant Shared/Dedicated)</option>
                        </select>
                      </div>

                      <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
                        <div>
                          <span className="text-[11px] font-mono text-slate-500 block">
                            Virtual Dedicated Email Address:
                          </span>
                          <span className="font-mono text-xs font-bold text-[#0284C7] bg-white px-2.5 py-1 rounded border border-slate-200 inline-block mt-1">
                            {formatVirtualEmailPreview(deployClientId, selectedTemplate?.template_id || 'ap')}
                          </span>
                        </div>
                        <div>
                          <span className="text-[11px] font-mono text-slate-500 block">
                            WhatsApp Routing Handle:
                          </span>
                          <span className="font-mono text-xs font-bold text-emerald-700 bg-white px-2.5 py-1 rounded border border-slate-200 inline-block mt-1">
                            @{deployClientId.toLowerCase().replace(/_/g, '-')}.{selectedTemplate?.template_id}
                          </span>
                        </div>
                      </div>

                      <div>
                        <label className="block text-xs font-semibold text-[#0F172A] mb-1">
                          Custom Instructions or Prompt Overrides (Optional)
                        </label>
                        <textarea
                          rows={3}
                          value={deployCustomPrompt}
                          onChange={(e) => setDeployCustomPrompt(e.target.value)}
                          placeholder="Specific ledger accounting policies, expense thresholds, or vendor nuances for this client..."
                          className="w-full p-2.5 rounded-xl border border-[#E2E8F0] text-xs text-[#0F172A] focus:outline-none focus:ring-2 focus:ring-sky-500"
                        />
                      </div>
                    </div>
                  )}

                  {/* STAGE 4: Telegram Space Binding */}
                  {deployStep === 4 && (
                    <div className="space-y-4">
                      <div>
                        <label className="block text-xs font-semibold text-[#0F172A] mb-1">
                          Telegram Space Type (Segregation of Duties)
                        </label>
                        <select
                          value={telegramSpaceType}
                          onChange={(e) => setTelegramSpaceType(e.target.value)}
                          className="w-full px-3 py-2 rounded-xl border border-[#E2E8F0] text-xs font-medium text-[#0F172A] bg-white focus:outline-none focus:ring-2 focus:ring-sky-500"
                        >
                          <option value="INTERNAL_CONTROLLER_SPACE">Internal Controller Space (Full Ledger / 1-Tap Approvals)</option>
                          <option value="VENDOR_SPACE">Vendor Space (Invoices, Payment Inquiries Only)</option>
                          <option value="CUSTOMER_SPACE">Customer Space (Sales Slips, Receipts Only)</option>
                          <option value="EXTERNAL_AUDITOR_SPACE">External Auditor Space (Read-Only Statements & Working Papers)</option>
                        </select>
                      </div>

                      <div>
                        <label className="block text-xs font-semibold text-[#0F172A] mb-1">
                          Telegram Group or Channel Chat ID (Optional)
                        </label>
                        <input
                          type="text"
                          value={telegramChatId}
                          onChange={(e) => setTelegramChatId(e.target.value)}
                          placeholder="e.g. -100192837482"
                          className="w-full px-3 py-2 rounded-xl border border-[#E2E8F0] text-xs font-medium text-[#0F172A] bg-white focus:outline-none focus:ring-2 focus:ring-sky-500 font-mono"
                        />
                        <p className="text-[11px] text-slate-500 mt-1">
                          Leave blank if connecting later. You can also bind any group in real-time by adding the bot and typing:
                          <code className="block bg-slate-100 p-1.5 rounded mt-1 font-mono text-[10px] text-slate-800">
                            /bind {deployClientId || 'client_id'} {telegramSpaceType}
                          </code>
                        </p>
                      </div>
                    </div>
                  )}

                  {/* STAGE 5: Review & Deploy */}
                  {deployStep === 5 && (
                    <div className="space-y-4">
                      <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 text-xs space-y-2">
                        <div className="flex justify-between border-b border-slate-200 pb-1.5">
                          <span className="text-slate-500">Client:</span>
                          <span className="font-semibold text-[#0F172A]">{deployClientId}</span>
                        </div>
                        <div className="flex justify-between border-b border-slate-200 pb-1.5">
                          <span className="text-slate-500">Agent Persona:</span>
                          <span className="font-semibold text-[#0F172A]">{deployAgentName}</span>
                        </div>
                        <div className="flex justify-between border-b border-slate-200 pb-1.5">
                          <span className="text-slate-500">Template / Section:</span>
                          <span className="font-semibold text-[#0F172A]">{selectedTemplate?.name} ({selectedTemplate?.section})</span>
                        </div>
                        <div className="flex justify-between border-b border-slate-200 pb-1.5">
                          <span className="text-slate-500">Virtual Inbound Email:</span>
                          <span className="font-mono text-[#0284C7] font-bold">
                            {formatVirtualEmailPreview(deployClientId, selectedTemplate?.template_id || 'agent')}
                          </span>
                        </div>
                        <div className="flex justify-between border-b border-slate-200 pb-1.5">
                          <span className="text-slate-500">Autonomy Policy:</span>
                          <span className="capitalize text-[#0F172A]">{deployAutonomy.replace('_', ' ')}</span>
                        </div>
                        <div className="flex justify-between">
                          <span className="text-slate-500">Primary Channel:</span>
                          <span className="font-semibold text-[#0F172A]">{deployChannel}</span>
                        </div>
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>

            {/* Modal Footer */}
            {!deploySuccessReceipt && (
              <div className="px-6 py-4 border-t border-[#E2E8F0] bg-[#F8FAFC] flex items-center justify-between">
                <div>
                  {deployStep > 1 && (
                    <button
                      onClick={() => setDeployStep((s) => (s - 1) as any)}
                      className="inline-flex items-center gap-1.5 px-3 py-2 rounded-xl border border-slate-300 bg-white hover:bg-slate-50 text-xs font-semibold text-slate-700 cursor-pointer"
                    >
                      <ArrowLeft className="w-3.5 h-3.5" />
                      Back
                    </button>
                  )}
                </div>
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => setIsDeployModalOpen(false)}
                    className="px-3.5 py-2 rounded-xl text-xs font-semibold text-slate-600 hover:text-slate-800 cursor-pointer"
                  >
                    Cancel
                  </button>
                  {deployStep < 5 ? (
                    <button
                      onClick={() => setDeployStep((s) => (s + 1) as any)}
                      className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-[#0284C7] hover:bg-[#0369A1] text-white text-xs font-semibold cursor-pointer shadow-xs transition"
                    >
                      Next Step
                      <ArrowRight className="w-3.5 h-3.5" />
                    </button>
                  ) : (
                    <button
                      onClick={handleExecuteDeploy}
                      disabled={isDeploying}
                      className="inline-flex items-center gap-1.5 px-5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold cursor-pointer shadow-xs transition disabled:opacity-50"
                    >
                      {isDeploying ? 'Deploying Agent...' : 'Confirm & Deploy Agent'}
                    </button>
                  )}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {/* ReAct Step Trace Modal */}
      {selectedRun && (
        <div className="fixed inset-0 z-50 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl border border-[#E2E8F0] shadow-xl w-full max-w-3xl max-h-[85vh] flex flex-col overflow-hidden">
            <div className="px-5 py-4 border-b border-[#E2E8F0] bg-[#F8FAFC] flex items-center justify-between">
              <div>
                <h3 className="text-sm font-bold text-[#0F172A]">
                  Execution Trace: {selectedRun.client_name} ({selectedRun.trigger_type})
                </h3>
                <p className="text-[11px] font-mono text-[#64748B]">
                  Run ID: {selectedRun.id} | Status: {selectedRun.status}
                </p>
              </div>
              <button
                onClick={() => setSelectedRun(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 cursor-pointer"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <div className="p-5 overflow-y-auto space-y-4">
              {selectedRun.summary && (
                <div className="p-3.5 rounded-xl bg-[#F0F9FF] border border-[#BAE6FD] text-xs text-[#0F172A]">
                  <strong className="block mb-1 text-[#0284C7]">Run Summary</strong>
                  {selectedRun.summary}
                </div>
              )}
              {selectedRun.error_message && (
                <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-xs text-rose-800">
                  <strong className="block mb-1">Error Detail</strong>
                  {selectedRun.error_message}
                </div>
              )}
              <div>
                <h4 className="text-xs font-bold uppercase tracking-wider text-[#64748B] font-mono mb-2">
                  Reasoning &amp; Tool Trace ({selectedRun.reasoning_trace?.length || 0})
                </h4>
                <pre className="p-4 rounded-xl bg-[#F8FAFC] border border-[#E2E8F0] text-[11px] font-mono text-[#0F172A] overflow-x-auto max-h-96">
                  {JSON.stringify(selectedRun.reasoning_trace, null, 2)}
                </pre>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
