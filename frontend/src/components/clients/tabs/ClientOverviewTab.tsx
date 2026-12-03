import React, { useState, useEffect, useMemo, useCallback } from 'react';
import { useClient } from '../../../context/ClientContext';
import { useAutomation } from '../../../context/AutomationContext';
import { useErrors } from '../../../context/ErrorContext';
import {
  triggerClientPipeline,
  fetchClientTransactions,
  fetchAvailableClientAgents,
  activateStockAgentForClient,
  createCheckoutSession,
} from '../../../lib/api';
import { ACCOUNTING_PLATFORMS } from '../../../types/client';
import type { IngestionPipeline, PipelineRunSummary, AccountingSection, AvailableStockAgentItem } from '../../../types/client';
import { StreamExecutionResultModal } from '../../modals/StreamExecutionResultModal';
import { PipelineSetupWizardModal } from '../../modals/PipelineSetupWizardModal';
import {
  PlayCircle,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
  Layers,
  ArrowRight,
  Settings2,
  Clock,
  ExternalLink,
  BookOpen,
  ChevronDown,
  ChevronUp,
  X,
  Sparkles,
  HardDrive,
  Mail,
  Plus,
  FileSpreadsheet,
  Edit3,
  Filter,
  ShieldCheck,
  Zap,
  Cloud,
  DollarSign,
  Receipt,
  Landmark,
  TrendingUp,
  Eye,
  Check,
  ArrowUpRight,
} from 'lucide-react';

export const ClientOverviewTab: React.FC = () => {
  const {
    currentClient,
    activeSections,
    updatePipelineLastRun,
    refreshClients,
    savePipeline,
  } = useClient();

  const {
    addLog,
    selectedMonth,
    selectedYear,
    navigateToClientSubTab,
  } = useAutomation();

  const { reportError, syncServerIssuesNow } = useErrors();

  // Modal & UI States
  const [triggeringPipeId, setTriggeringPipeId] = useState<string | null>(null);
  const [isBatchRunning, setIsBatchRunning] = useState(false);
  const [batchProgress, setBatchProgress] = useState<{ current: number; total: number; currentName: string } | null>(null);
  const [activeRunSummary, setActiveRunSummary] = useState<PipelineRunSummary | null>(null);
  const [filterSection, setFilterSection] = useState<'ALL' | AccountingSection>('ALL');

  // Pipeline Setup Wizard Modal State
  const [isWizardOpen, setIsWizardOpen] = useState(false);
  const [editingPipeline, setEditingPipeline] = useState<IngestionPipeline | null>(null);
  const [wizardDefaultSection, setWizardDefaultSection] = useState<AccountingSection>('AR');

  // Staged Transactions Telemetry
  const [transactions, setTransactions] = useState<any[]>([]);
  const [isLoadingTx, setIsLoadingTx] = useState(false);

  const currentPlatform =
    ACCOUNTING_PLATFORMS.find((p) => p.id === currentClient.accounting_software) ||
    ACCOUNTING_PLATFORMS[0];

  // Load client staged transactions for live rollup metrics
  const loadTransactions = async () => {
    setIsLoadingTx(true);
    try {
      const data = await fetchClientTransactions(currentClient.id);
      setTransactions(Array.isArray(data) ? data : []);
    } catch (err) {
      console.warn('Could not fetch client transactions for rollup:', err);
    } finally {
      setIsLoadingTx(false);
    }
  };

  useEffect(() => {
    loadTransactions();
  }, [currentClient.id]);

  // Derived Pipeline Analytics
  const pipelines = currentClient.pipelines || [];
  const activePipelines = useMemo(
    () => pipelines.filter((p) => p.is_active !== false && p.active !== false),
    [pipelines]
  );

  const arPipelines = useMemo(
    () => pipelines.filter((p) => p.section === 'AR' || p.entity_type?.startsWith('ar_') || p.entity_type?.startsWith('pos_')),
    [pipelines]
  );

  const apPipelines = useMemo(
    () => pipelines.filter((p) => p.section === 'AP' || p.entity_type?.startsWith('ap_')),
    [pipelines]
  );

  const bankPipelines = useMemo(
    () => pipelines.filter((p) => p.section === 'BANK' || p.entity_type?.includes('statement') || p.entity_type?.includes('bank')),
    [pipelines]
  );

  const glPipelines = useMemo(
    () => pipelines.filter((p) => p.section === 'GL' || p.entity_type?.startsWith('gl_')),
    [pipelines]
  );

  const filteredPipelines = useMemo(() => {
    if (filterSection === 'ALL') return pipelines;
    return pipelines.filter((p) => {
      if (filterSection === 'AR') return p.section === 'AR' || p.entity_type?.startsWith('ar_') || p.entity_type?.startsWith('pos_');
      if (filterSection === 'AP') return p.section === 'AP' || p.entity_type?.startsWith('ap_');
      if (filterSection === 'BANK') return p.section === 'BANK' || p.entity_type?.includes('statement') || p.entity_type?.includes('bank');
      if (filterSection === 'GL') return p.section === 'GL' || p.entity_type?.startsWith('gl_');
      return p.section === filterSection;
    });
  }, [pipelines, filterSection]);

  const autoDraftCount = useMemo(
    () => activePipelines.filter((p) => p.auto_post_to_zoho || p.auto_post_draft).length,
    [activePipelines]
  );

  const failedPipelines = useMemo(
    () => pipelines.filter((p) => p.last_run_summary?.status === 'FAILED'),
    [pipelines]
  );

  const totalSourcesDiscovered = useMemo(
    () => pipelines.reduce((sum, p) => sum + (p.last_run_summary?.sources_discovered || 0), 0),
    [pipelines]
  );

  const totalItemsExtracted = useMemo(
    () => pipelines.reduce((sum, p) => sum + (p.last_run_summary?.items_extracted || 0), 0),
    [pipelines]
  );

  // Staged Ledger Metrics
  const stagedCount = transactions.length;
  const stagedAmount = useMemo(() => {
    return transactions.reduce((sum, tx) => {
      const amt = Number(tx.amount || tx.total || tx.total_amount || 0);
      return sum + (isNaN(amt) ? 0 : amt);
    }, 0);
  }, [transactions]);

  // Agent Marketplace Showcase: top 3 most subscribed agents not yet activated for this client
  const [topUnsubscribed, setTopUnsubscribed] = useState<AvailableStockAgentItem[]>([]);
  const [isLoadingShowcase, setIsLoadingShowcase] = useState(false);
  const [activatingTemplateId, setActivatingTemplateId] = useState<string | null>(null);
  const [checkoutTemplateId, setCheckoutTemplateId] = useState<string | null>(null);

  const loadShowcase = useCallback(async () => {
    if (!currentClient?.id) return;
    setIsLoadingShowcase(true);
    try {
      const res = await fetchAvailableClientAgents(currentClient.id);
      const top =
        res.top_recommended_unsubscribed && res.top_recommended_unsubscribed.length > 0
          ? res.top_recommended_unsubscribed
          : [...(res.available_agents || [])]
              .filter((a) => !a.is_active_for_client)
              .sort((a, b) => (b.subscriber_count || 0) - (a.subscriber_count || 0));
      setTopUnsubscribed(top.slice(0, 3));
    } catch (err) {
      console.warn('Could not load agent showcase:', err);
      setTopUnsubscribed([]);
    } finally {
      setIsLoadingShowcase(false);
    }
  }, [currentClient?.id]);

  useEffect(() => {
    loadShowcase();
  }, [loadShowcase]);

  const handleShowcaseActivate = async (templateId: string, templateName: string) => {
    setActivatingTemplateId(templateId);
    try {
      addLog('info', `Starting free trial of "${templateName}" for ${currentClient.name}...`);
      const res = await activateStockAgentForClient(currentClient.id, templateId);
      addLog('success', res.message || `Activated ${templateName} successfully.`);
      await refreshClients();
      await loadShowcase();
    } catch (err: any) {
      addLog('error', `Failed to activate ${templateName}: ${err.message}`);
      reportError({
        severity: 'error',
        category: 'pipeline',
        title: `Agent Activation Error: ${templateName}`,
        message: err.message,
        showToast: true,
      });
    } finally {
      setActivatingTemplateId(null);
    }
  };

  const handleShowcaseSubscribe = async (templateId: string, templateName: string) => {
    setCheckoutTemplateId(templateId);
    try {
      addLog('info', `Initializing Paystack checkout for ${templateName} (GHS 500/mo)...`);
      const res = await createCheckoutSession({
        payment_type: 'AGENT_SUBSCRIPTION',
        agent_template_id: templateId,
        client_id: currentClient.id,
        amount_ghs: 500.0,
      });
      if (res.authorization_url) {
        window.location.href = res.authorization_url;
      } else {
        alert(res.message || res.status || 'Could not initialize Paystack checkout.');
      }
    } catch (err: any) {
      addLog('error', `Checkout error: ${err.message}`);
      alert(`Checkout error: ${err.message}`);
    } finally {
      setCheckoutTemplateId(null);
    }
  };

  // Handler: Trigger an Individual Pipeline Stream
  const handleTriggerStream = async (pipelineId: string, pipelineName: string, forceReprocess: boolean = false): Promise<PipelineRunSummary | null> => {
    setTriggeringPipeId(pipelineId);
    addLog('info', `⚡ [STREAM] Triggering "${pipelineName}" (${selectedMonth} ${selectedYear})${forceReprocess ? ' [Force Reprocess]' : ''}...`);
    try {
      const result = await triggerClientPipeline(currentClient.id, pipelineId, {
        month: selectedMonth,
        year: selectedYear,
        force_reprocess: forceReprocess,
      });

      const summary: PipelineRunSummary = result.last_run_summary || {
        pipeline_id: pipelineId,
        pipeline_name: pipelineName,
        triggered_at: new Date().toISOString(),
        month: selectedMonth,
        year: selectedYear,
        status: result.status,
        summary_message: result.summary_message || result.message || 'Stream finished execution.',
        sources_discovered: result.sources_discovered || 0,
        duplicates_skipped: result.duplicates_skipped || 0,
        items_extracted: result.items_extracted || 0,
        auto_post: !!result.post_results && result.post_results.status !== 'SKIPPED',
        spreadsheet_url: result.spreadsheet_url,
        spreadsheet_id: result.spreadsheet_id,
        documents: result.documents,
        step_logs: result.step_logs,
        errors: result.errors,
        warnings: result.warnings,
      };

      // Realtime local context update
      updatePipelineLastRun(currentClient.id, pipelineId, summary);
      setActiveRunSummary(summary);

      if (result.status === 'FAILED' || (result.errors && result.errors.length > 0)) {
        const errorMsg = result.error_message || result.errors?.[0] || 'Pipeline stream execution failed';
        addLog('error', `❌ Stream "${pipelineName}" failed: ${errorMsg}`);
        reportError({
          severity: 'error',
          category: 'pipeline',
          title: `Stream Failed: ${pipelineName}`,
          message: errorMsg,
          endpoint: `/api/v1/clients/${currentClient.id}/pipelines/${pipelineId}/trigger`,
          responseData: result,
          showToast: true,
        });
        await syncServerIssuesNow();
      } else if (result.status === 'COMPLETED_DUPLICATES_SKIPPED') {
        addLog('warning', `⏭️ Stream "${pipelineName}": All ${result.sources_discovered} file(s) were previously processed and skipped as duplicates.`);
      } else if (result.status === 'WARNING' || (result.warnings && result.warnings.length > 0)) {
        addLog('warning', `⚠️ Stream "${pipelineName}" completed with warnings: ${result.warnings?.join('; ')}`);
        reportError({
          severity: 'warning',
          category: 'pipeline',
          title: `Stream Warnings: ${pipelineName}`,
          message: result.warnings?.join('; ') || 'Pipeline completed with warnings.',
          responseData: result,
          showToast: true,
        });
        await syncServerIssuesNow();
      } else {
        addLog('success', `✅ Stream "${pipelineName}": ${result.items_extracted || 0} item(s) extracted & staged.`);
      }

      // Refresh transactions after run
      await loadTransactions();
      return summary;
    } catch (err: any) {
      addLog('error', `❌ Stream "${pipelineName}" execution failed: ${err.message}`);
      reportError({
        severity: 'error',
        category: 'pipeline',
        title: `Stream Error: ${pipelineName}`,
        message: err.message,
        endpoint: `/api/v1/clients/${currentClient.id}/pipelines/${pipelineId}/trigger`,
        showToast: true,
      });
      await syncServerIssuesNow();
      return null;
    } finally {
      setTriggeringPipeId(null);
    }
  };

  // Handler: Run All Active Streams Sequentially
  const handleRunAllStreams = async () => {
    if (activePipelines.length === 0) return;
    setIsBatchRunning(true);
    addLog('info', `🚀 [BATCH] Starting sequential run across all ${activePipelines.length} active streams for ${selectedMonth} ${selectedYear}...`);

    let lastResult: PipelineRunSummary | null = null;
    let totalExtracted = 0;
    let totalErrors = 0;

    for (let i = 0; i < activePipelines.length; i++) {
      const pipe = activePipelines[i];
      setBatchProgress({
        current: i + 1,
        total: activePipelines.length,
        currentName: pipe.name,
      });

      const res = await handleTriggerStream(pipe.id, pipe.name);
      if (res) {
        lastResult = res;
        totalExtracted += res.items_extracted || 0;
        if (res.status === 'FAILED') totalErrors++;
      }
    }

    setIsBatchRunning(false);
    setBatchProgress(null);

    if (totalErrors === 0) {
      addLog('success', `🎉 [BATCH] All ${activePipelines.length} streams executed successfully! Total staged: ${totalExtracted} items.`);
    } else {
      addLog('warning', `⚠️ [BATCH] Completed with ${totalErrors} stream failure(s). Review logs for details.`);
    }

    if (lastResult) {
      setActiveRunSummary(lastResult);
    }
    await refreshClients();
    await loadTransactions();
  };

  // Handler: Wizard Submit
  const handleSavePipelineSubmit = async (pipelineData: IngestionPipeline) => {
    await savePipeline(currentClient.id, pipelineData);
    addLog('success', `✅ Saved pipeline stream: "${pipelineData.name}"`);
    setIsWizardOpen(false);
    setEditingPipeline(null);
  };

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      
      {/* 1. Master Operational Control Header */}
      <div className="bg-white rounded-2xl px-5 py-4 shadow-sm flex flex-col sm:flex-row sm:items-center justify-between gap-4 border border-[#E2E8F0]">
        <div className="flex items-center gap-3 flex-wrap">
          <div className="flex items-center gap-2 bg-slate-50 border border-[#E2E8F0] px-3 py-1.5 rounded-xl">
            <span className="w-2 h-2 rounded-full bg-[#059669] shadow-[0_0_6px_#10B981] animate-pulse" />
            <span className="text-xs font-bold text-slate-900 tracking-tight">Active Agents Monitor</span>
          </div>

          <span className="text-xs font-mono font-bold text-[#0284C7] bg-[#F0F9FF] border border-[#BAE6FD] px-3 py-1 rounded-xl">
            {selectedMonth} {selectedYear}
          </span>

          <span className="text-xs text-slate-500 hidden lg:inline">
            • Dynamic orchestration for {activePipelines.length} live agent{activePipelines.length !== 1 ? 's' : ''} &amp; {currentPlatform.name}
          </span>
        </div>

        <div className="flex items-center gap-2.5 flex-wrap shrink-0">
          <button
            onClick={handleRunAllStreams}
            disabled={isBatchRunning || activePipelines.length === 0}
            className="flex items-center gap-2 bg-[#0284C7] hover:bg-[#0EA5E9] text-white text-xs font-bold px-4 py-2 rounded-xl shadow-sm transition cursor-pointer disabled:opacity-50"
          >
            {isBatchRunning ? (
              <>
                <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                <span>Running Agents...</span>
              </>
            ) : (
              <>
                <PlayCircle className="w-4 h-4 text-white" />
                <span>Run All Active Agents</span>
              </>
            )}
          </button>
        </div>
      </div>

      {/* 2. Batch Execution Banner Indicator */}
      {batchProgress && (
        <div className="bg-gradient-to-r from-sky-950/90 via-indigo-950/90 to-slate-950/90 border border-sky-500/40 rounded-2xl p-4.5 shadow-xl animate-in fade-in duration-200">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-2.5">
            <div className="flex items-center gap-2.5">
              <span className="w-3 h-3 rounded-full bg-sky-400 animate-ping" />
              <span className="text-xs font-bold text-white uppercase tracking-wider">
                Executing Stream {batchProgress.current} of {batchProgress.total}
              </span>
              <span className="text-xs font-semibold text-sky-300">
                "{batchProgress.currentName}"
              </span>
            </div>
            <span className="text-xs font-mono font-bold text-sky-400">
              {Math.round((batchProgress.current / batchProgress.total) * 100)}% Complete
            </span>
          </div>
          <div className="w-full h-2 bg-slate-900 rounded-full overflow-hidden border border-slate-800">
            <div
              className="h-full bg-gradient-to-r from-sky-500 to-indigo-500 transition-all duration-500 rounded-full shadow-[0_0_10px_#38bdf8]"
              style={{ width: `${(batchProgress.current / batchProgress.total) * 100}%` }}
            />
          </div>
        </div>
      )}

      {/* 5. Dynamic Multi-Pipeline Operational Metrics Strip */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        
        {/* Metric 1: Configured & Active Agents */}
        <div
          onClick={() => navigateToClientSubTab('pipelines')}
          className="bg-white hover:bg-slate-50 border border-[#E2E8F0] hover:border-[#BAE6FD] rounded-2xl p-4.5 shadow-sm transition-all cursor-pointer group"
        >
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-500">Active Agents</span>
            <div className="w-8 h-8 rounded-xl bg-[#F0F9FF] border border-[#BAE6FD] flex items-center justify-center text-[#0284C7] group-hover:scale-105 transition-transform">
              <Layers className="w-4 h-4" />
            </div>
          </div>
          <div className="text-2xl font-bold text-slate-900 tracking-tight tabular-nums">
            {activePipelines.length} <span className="text-xs font-normal text-slate-500">/ {pipelines.length} total</span>
          </div>
          <div className="flex items-center gap-1.5 mt-2 flex-wrap text-[10px]">
            {arPipelines.length > 0 && (
              <span className="px-1.5 py-0.5 rounded bg-[#F0F9FF] text-[#0284C7] border border-[#BAE6FD] font-semibold">
                {arPipelines.length} AR
              </span>
            )}
            {apPipelines.length > 0 && (
              <span className="px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200 font-semibold">
                {apPipelines.length} AP
              </span>
            )}
            {bankPipelines.length > 0 && (
              <span className="px-1.5 py-0.5 rounded bg-[#ECFDF5] text-[#059669] border border-[#A7F3D0] font-semibold">
                {bankPipelines.length} Bank
              </span>
            )}
            {glPipelines.length > 0 && (
              <span className="px-1.5 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-200 font-semibold">
                {glPipelines.length} GL
              </span>
            )}
          </div>
        </div>

        {/* Metric 2: Staged Ledger Transactions & Volume */}
        <div
          onClick={() => {
            if (activeSections.hasAr) navigateToClientSubTab('ar');
            else if (activeSections.hasAp) navigateToClientSubTab('ap');
            else if (activeSections.hasBank) navigateToClientSubTab('bank');
          }}
          className="bg-white hover:bg-slate-50 border border-[#E2E8F0] hover:border-[#A7F3D0] rounded-2xl p-4.5 shadow-sm transition-all cursor-pointer group"
        >
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-500">Staged Ledger Items</span>
            <div className="w-8 h-8 rounded-xl bg-[#ECFDF5] border border-[#A7F3D0] flex items-center justify-center text-[#059669] group-hover:scale-105 transition-transform">
              <TrendingUp className="w-4 h-4" />
            </div>
          </div>
          <div className="text-2xl font-bold text-[#059669] tracking-tight tabular-nums">
            {stagedCount} <span className="text-xs font-normal text-slate-500">Transactions</span>
          </div>
          <div className="text-[11px] text-slate-500 mt-2 truncate">
            <span className="font-mono font-semibold text-slate-800 tabular-nums">
              {currentClient.currency || 'GHS'} {stagedAmount.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
            </span>{' '}
            <span>awaiting sign-off</span>
          </div>
        </div>

        {/* Metric 3: Automated Posting Readiness */}
        <div
          onClick={() => navigateToClientSubTab('pipelines')}
          className="bg-white hover:bg-slate-50 border border-[#E2E8F0] hover:border-[#BAE6FD] rounded-2xl p-4.5 shadow-sm transition-all cursor-pointer group"
        >
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-500">Auto-Draft Invoicing</span>
            <div className="w-8 h-8 rounded-xl bg-[#F0F9FF] border border-[#BAE6FD] flex items-center justify-center text-[#0284C7] group-hover:scale-105 transition-transform">
              <Zap className="w-4 h-4" />
            </div>
          </div>
          <div className="text-2xl font-bold text-slate-900 tracking-tight tabular-nums">
            {autoDraftCount} <span className="text-xs font-normal text-slate-500">/ {activePipelines.length} Agents</span>
          </div>
          <div className="text-[11px] text-slate-500 mt-2 flex items-center gap-1.5 truncate">
            <span>{currentPlatform.icon}</span>
            <span className="text-slate-800 font-semibold">{currentPlatform.name}</span>
            <span>Sync</span>
          </div>
        </div>

        {/* Metric 4: Agent Health */}
        <div
          onClick={() => navigateToClientSubTab('settings')}
          className="bg-white hover:bg-slate-50 border border-[#E2E8F0] hover:border-amber-300 rounded-2xl p-4.5 shadow-sm transition-all cursor-pointer group"
        >
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-semibold text-slate-500">Extraction Health</span>
            <div className={`w-8 h-8 rounded-xl flex items-center justify-center group-hover:scale-105 transition-transform ${
              failedPipelines.length === 0
                ? 'bg-[#ECFDF5] border border-[#A7F3D0] text-[#059669]'
                : 'bg-[#FFF1F2] border border-[#FECDD3] text-[#E11D48]'
            }`}>
              {failedPipelines.length === 0 ? <ShieldCheck className="w-4 h-4" /> : <AlertTriangle className="w-4 h-4" />}
            </div>
          </div>
          <div className={`text-2xl font-bold tracking-tight ${
            failedPipelines.length === 0 ? 'text-slate-900' : 'text-[#E11D48]'
          }`}>
            {failedPipelines.length === 0 ? 'All Healthy' : `${failedPipelines.length} Need Review`}
          </div>
          <div className="text-[11px] text-slate-500 mt-2 truncate">
            <span>{totalSourcesDiscovered} docs scanned • {totalItemsExtracted} extracted</span>
          </div>
        </div>

      </div>

      {/* 6. Agent Marketplace Showcase: Top 3 Most Subscribed Agents Not Yet Activated */}
      <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-sm space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3 pb-3 border-b border-[#E2E8F0]">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-xl bg-[#F0F9FF] border border-[#BAE6FD] flex items-center justify-center text-[#0284C7]">
              <TrendingUp className="w-4 h-4" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 tracking-tight">
                Most Subscribed Agents You Have Not Activated Yet
              </h2>
              <p className="text-xs text-slate-500">
                The top autonomous agents trusted by other accounting firms, ready to deploy for {currentClient.name} in 1 click.
              </p>
            </div>
          </div>

          <button
            onClick={() => navigateToClientSubTab('pipelines')}
            className="flex items-center gap-1.5 text-xs font-semibold text-[#0284C7] hover:bg-[#F0F9FF] px-3.5 py-2 rounded-xl border border-[#BAE6FD] transition cursor-pointer self-start sm:self-auto shadow-xs"
          >
            <Layers className="w-3.5 h-3.5" />
            <span>View All Agents &rarr;</span>
          </button>
        </div>

        {isLoadingShowcase && topUnsubscribed.length === 0 ? (
          <div className="p-8 text-center text-slate-500 flex items-center justify-center gap-2">
            <RefreshCw className="w-4 h-4 animate-spin text-[#0284C7]" />
            <span className="text-xs">Loading top agents...</span>
          </div>
        ) : topUnsubscribed.length === 0 ? (
          <div className="bg-[#ECFDF5] border border-[#A7F3D0] rounded-xl p-6 text-center space-y-2">
            <CheckCircle2 className="w-8 h-8 text-[#059669] mx-auto" />
            <h3 className="text-sm font-bold text-slate-900">Complete Autonomous Fleet Active</h3>
            <p className="text-xs text-slate-600 max-w-md mx-auto">
              {currentClient.name} already runs every popular agent in the library. Review performance and channels in the Agents tab.
            </p>
            <button
              onClick={() => navigateToClientSubTab('pipelines')}
              className="inline-flex items-center gap-1.5 bg-[#059669] hover:bg-[#047857] text-white text-xs font-semibold px-4 py-2 rounded-lg shadow-sm transition cursor-pointer"
            >
              <span>Manage All Agents</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4 pt-1">
            {topUnsubscribed.map((item, idx) => {
              const rank = item.popularity_rank || idx + 1;
              const subs = item.subscriber_count || 0;
              const SectionIcon =
                item.section === 'AR' ? Receipt : item.section === 'AP' ? DollarSign : item.section === 'BANK' ? Landmark : item.section === 'FR' ? TrendingUp : ShieldCheck;
              const isActivating = activatingTemplateId === item.template_id;
              const isCheckingOut = checkoutTemplateId === item.template_id;

              return (
                <div
                  key={item.template_id}
                  className={`rounded-xl p-4 flex flex-col justify-between transition group border ${
                    idx === 0
                      ? 'bg-[#F0F9FF] border-[#BAE6FD] hover:border-[#0284C7]'
                      : 'bg-white border-[#E2E8F0] hover:border-slate-300'
                  }`}
                >
                  <div>
                    <div className="flex items-center justify-between mb-2 gap-2">
                      <span className="text-[10px] font-bold px-2 py-0.5 rounded-full bg-[#0284C7] text-white uppercase tracking-wider">
                        #{rank} Most Subscribed
                      </span>
                      <span className="text-[10px] font-semibold text-slate-500 flex items-center gap-1">
                        <SectionIcon className="w-3.5 h-3.5 text-[#0284C7]" />
                        {item.section} Agent
                      </span>
                    </div>
                    <h3 className="text-sm font-bold text-slate-900">{item.name}</h3>
                    <p className="text-[11px] font-semibold text-[#059669] mt-0.5">
                      {subs > 0
                        ? `Trusted by ${subs} active deployment${subs === 1 ? '' : 's'}`
                        : 'New in the agent library'}
                    </p>
                    <p className="text-xs text-slate-600 mt-1.5 leading-relaxed line-clamp-3">{item.description}</p>

                    {item.capabilities && item.capabilities.length > 0 && (
                      <ul className="mt-2.5 space-y-1">
                        {item.capabilities.slice(0, 3).map((cap, cIdx) => (
                          <li key={cIdx} className="text-[11px] text-slate-600 flex items-start gap-1.5">
                            <Check className="w-3 h-3 text-[#059669] mt-0.5 shrink-0" />
                            <span>{cap}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>

                  <div className="pt-4 mt-3 border-t border-[#E2E8F0] space-y-2">
                    <button
                      onClick={() => handleShowcaseActivate(item.template_id, item.name)}
                      disabled={isActivating}
                      className="w-full flex items-center justify-center gap-1.5 bg-[#0284C7] hover:bg-[#0EA5E9] text-white text-xs font-semibold py-2 rounded-lg shadow-sm transition cursor-pointer disabled:opacity-50"
                    >
                      {isActivating ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <Zap className="w-3.5 h-3.5" />}
                      <span>{isActivating ? 'Activating...' : 'Start 14-Day Free Trial'}</span>
                    </button>
                    <button
                      onClick={() => handleShowcaseSubscribe(item.template_id, item.name)}
                      disabled={isCheckingOut}
                      className="w-full flex items-center justify-center gap-1.5 bg-white hover:bg-slate-50 text-slate-700 border border-[#E2E8F0] text-xs font-semibold py-2 rounded-lg transition cursor-pointer shadow-xs disabled:opacity-50"
                    >
                      {isCheckingOut ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <ArrowUpRight className="w-3.5 h-3.5" />}
                      <span>{isCheckingOut ? 'Redirecting to Paystack...' : 'Subscribe (GHS 500/mo)'}</span>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* 7. Connected Infrastructure & Integration Status Strip */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        
        {/* Accounting ERP Sync Status */}
        <div className="bg-white border border-[#E2E8F0] rounded-2xl p-4.5 shadow-sm">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <span className="text-base">{currentPlatform.icon}</span>
              <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                Connected Accounting Platform
              </h3>
            </div>
            <button
              onClick={() => navigateToClientSubTab('settings')}
              className="text-[11px] font-semibold text-[#0284C7] hover:underline flex items-center gap-1 cursor-pointer"
            >
              <span>Manage</span>
              <ArrowRight className="w-3 h-3" />
            </button>
          </div>

          <div className="bg-slate-50 border border-[#E2E8F0] rounded-xl p-3 flex items-center justify-between">
            <div className="min-w-0">
              <h4 className="text-xs font-bold text-slate-900 truncate">{currentPlatform.name}</h4>
              <p className="text-[11px] text-slate-500 mt-0.5">{currentPlatform.targetProtocol}</p>
              {currentClient.zohoOrg && (
                <span className="text-[10px] font-mono text-slate-500 block mt-0.5">
                  Org ID: {currentClient.zohoOrg}
                </span>
              )}
            </div>

            <span className="text-[10px] font-semibold px-2.5 py-1 rounded-full bg-[#ECFDF5] border border-[#A7F3D0] text-[#059669] shrink-0">
              Live Connected
            </span>
          </div>
        </div>

        {/* Cloud Document Storage & Mailbox Feeds */}
        <div className="bg-white border border-[#E2E8F0] rounded-2xl p-4.5 shadow-sm">
          <div className="flex items-center justify-between mb-3">
            <div className="flex items-center gap-2">
              <HardDrive className="w-4 h-4 text-[#0284C7]" />
              <h3 className="text-xs font-bold text-slate-900 uppercase tracking-wider">
                Monitored Storage &amp; Inboxes
              </h3>
            </div>
            <button
              onClick={() => navigateToClientSubTab('pipelines')}
              className="text-[11px] font-semibold text-[#0284C7] hover:underline flex items-center gap-1 cursor-pointer"
            >
              <span>Agents</span>
              <ArrowRight className="w-3 h-3" />
            </button>
          </div>

          <div className="bg-slate-50 border border-[#E2E8F0] rounded-xl p-3 flex items-center justify-between">
            <div className="min-w-0">
              <div className="flex items-center gap-2">
                <span className="text-xs font-bold text-slate-900 truncate">
                  {(currentClient.folderId || currentClient.folder_id)
                    ? 'Google Drive Ingestion Folder'
                    : 'Configured Ingestion Channels'}
                </span>
              </div>
              <p className="text-[11px] font-mono text-slate-500 truncate mt-0.5">
                {(currentClient.folderId || currentClient.folder_id)
                  ? `${(currentClient.folderId || currentClient.folder_id)!.slice(0, 24)}...`
                  : `${activePipelines.length} Active Storage Stream(s)`}
              </p>
            </div>

            {(currentClient.folderId || currentClient.folder_id) && (
              <a
                href={`https://drive.google.com/drive/folders/${currentClient.folderId || currentClient.folder_id}`}
                target="_blank"
                rel="noreferrer"
                className="text-slate-400 hover:text-[#0284C7] p-1.5 transition shrink-0"
                title="Open in Google Drive"
              >
                <ExternalLink className="w-4 h-4" />
              </a>
            )}
          </div>
        </div>

      </div>

      {/* Stream Execution Result Modal */}
      <StreamExecutionResultModal
        isOpen={!!activeRunSummary}
        onClose={() => setActiveRunSummary(null)}
        runSummary={activeRunSummary}
        onTriggerAgain={
          activeRunSummary?.pipeline_id
            ? () => handleTriggerStream(activeRunSummary.pipeline_id!, activeRunSummary.pipeline_name || 'Stream')
            : undefined
        }
      />

      {/* Pipeline Setup / Edit Wizard Modal */}
      <PipelineSetupWizardModal
        isOpen={isWizardOpen}
        onClose={() => {
          setIsWizardOpen(false);
          setEditingPipeline(null);
        }}
        onSave={handleSavePipelineSubmit}
        clientId={currentClient.id}
        clientName={currentClient.name}
        initialPipeline={editingPipeline}
        targetAccountingSoftware={currentClient.accounting_software}
        defaultSection={wizardDefaultSection}
      />

    </div>
  );
};

