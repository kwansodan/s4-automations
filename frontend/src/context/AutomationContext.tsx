import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import type { DashboardStats, PipelineProgress } from '../types/pipeline';
import type { SheetsReviewData } from '../types/sheets';
import type { ZohoCatalogData } from '../types/zoho';
import type { SystemConfig, LogEntry } from '../types/config';
import type { InvoicePreflightAudit, SlipPreviewItem } from '../types/client';
import type { AdminTab } from '../types/admin';
import {
  fetchHealth,
  fetchStats,
  fetchConfig,
  fetchCatalog,
  fetchPipelineStatus,
  triggerPipeline,
  triggerInvoicing,
  toggleApproval,
  updateConfig,
  stopPipeline,
} from '../lib/api';
import { useAuth } from './AuthContext';
import { parseCurrentRoute, syncUrlWithRoute, initRouteListener } from '../lib/router';

export type ActiveTab = 'dashboard' | 'sheets' | 'invoicing' | 'catalog' | 'config' | 'logs' | 'clients' | 'workspace' | 'queries' | 'portal' | 'social' | 'changelog' | 'privacy' | 'contacts' | 'landing-manager' | 'billing' | 'admin';

export type WorkspaceSubTab = 'overview' | 'ar' | 'ap' | 'bank' | 'gl' | 'fr' | 'requests' | 'pipelines' | 'agents' | 'settings' | 'billing';

interface AutomationContextType {
  activeTab: ActiveTab;
  setActiveTab: (tab: ActiveTab) => void;
  workspaceSubTab: WorkspaceSubTab;
  setWorkspaceSubTab: (sub: WorkspaceSubTab) => void;
  adminSubTab: AdminTab;
  setAdminSubTab: (sub: AdminTab) => void;
  navigateToClientSubTab: (sub: WorkspaceSubTab) => void;

  selectedMonth: string;
  setSelectedMonth: (m: string) => void;
  selectedYear: number;
  setSelectedYear: (y: number) => void;
  sheetsSubTab: 'monthly' | 'daily';
  setSheetsSubTab: (sub: 'monthly' | 'daily') => void;

  health: { status: string; service: string; mock_mode: boolean } | null;
  stats: DashboardStats | null;
  config: SystemConfig | null;
  sheetsData: SheetsReviewData | null;
  catalog: ZohoCatalogData | null;
  pipelineProgress: PipelineProgress | null;
  setPipelineProgress: (progress: PipelineProgress | null) => void;
  logs: LogEntry[];

  isLoading: boolean;
  isPipelineModalOpen: boolean;
  setIsPipelineModalOpen: (open: boolean) => void;
  isInvoiceModalOpen: boolean;
  setIsInvoiceModalOpen: (open: boolean) => void;
  invoicePreflight: InvoicePreflightAudit | null;
  setInvoicePreflight: (audit: InvoicePreflightAudit | null) => void;

  // Multi-tier Agent Co-Working & Team Room
  isTeamModalOpen: boolean;
  setIsTeamModalOpen: (open: boolean) => void;
  isDockMinimized: boolean;
  setIsDockMinimized: React.Dispatch<React.SetStateAction<boolean>>;
  isDockDismissed: boolean;
  setIsDockDismissed: React.Dispatch<React.SetStateAction<boolean>>;
  startAgentTask: (params: {
    taskName: string;
    agentName?: string;
    agentRole?: string;
    section?: 'AR' | 'AP' | 'BANK' | 'GL' | 'FR' | string;
    month?: string;
    year?: number;
    clientId?: string;
    clientName?: string;
    collaboratingAgents?: string[];
    initialStep?: string;
    totalStages?: number;
  }) => void;

  // Responsive Sidebar State
  isSidebarCollapsed: boolean;
  setIsSidebarCollapsed: (collapsed: boolean) => void;
  toggleSidebarCollapsed: () => void;

  // In-App Document and Slip Review Previewer
  activeSlipPreview: SlipPreviewItem | null;
  previewQueue: SlipPreviewItem[];
  previewIndex: number;
  openSlipPreview: (item: SlipPreviewItem, queue?: SlipPreviewItem[], index?: number) => void;
  closeSlipPreview: () => void;
  navigateSlipPreview: (direction: 'prev' | 'next') => void;
  updateActiveSlipApproval: (isApproved: boolean) => void;

  addLog: (type: 'info' | 'success' | 'warning' | 'error', message: string) => void;
  refreshAll: () => Promise<void>;
  runPipeline: (payload: Record<string, any>) => Promise<any>;
  runInvoicing: (payload: Record<string, any>) => Promise<any>;
  stopActivePipeline: (reason?: string) => Promise<void>;
  handleToggleApproval: (rowIndex: number, field: 'reviewed' | 'approved', value: boolean) => Promise<void>;
  saveSystemConfig: (newConfig: Record<string, any>) => Promise<void>;
}

const AutomationContext = createContext<AutomationContextType | undefined>(undefined);

const ALL_MONTHS = [
  'January', 'February', 'March', 'April', 'May', 'June',
  'July', 'August', 'September', 'October', 'November', 'December',
];

export const AutomationProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated, isPlatformAdmin } = useAuth();

  const [activeTab, setActiveTabState] = useState<ActiveTab>(() => parseCurrentRoute().tab);
  const [workspaceSubTab, setWorkspaceSubTabState] = useState<WorkspaceSubTab>(() => parseCurrentRoute().subTab || 'requests');
  const [adminSubTab, setAdminSubTabState] = useState<AdminTab>(() => parseCurrentRoute().adminSubTab || 'overview');
  const [selectedMonth, setSelectedMonth] = useState<string>(() => {
    const currentMonthIndex = new Date().getMonth();
    return ALL_MONTHS[currentMonthIndex] || 'January';
  });
  const [selectedYear, setSelectedYear] = useState<number>(() => new Date().getFullYear());
  const [sheetsSubTab, setSheetsSubTab] = useState<'monthly' | 'daily'>('monthly');

  const [health, setHealth] = useState<{ status: string; service: string; mock_mode: boolean } | null>(null);
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [config, setConfig] = useState<SystemConfig | null>(null);
  const [sheetsData, setSheetsData] = useState<SheetsReviewData | null>(null);
  const [catalog, setCatalog] = useState<ZohoCatalogData | null>(null);
  const [pipelineProgress, setPipelineProgress] = useState<PipelineProgress | null>(null);
  const [logs, setLogs] = useState<LogEntry[]>([
    { time: new Date().toLocaleTimeString(), type: 'info', message: 'S4 Accounting Automation Engine v2.0 (React 19) initialized.' },
  ]);

  const [isLoading, setIsLoading] = useState<boolean>(false);
  const [isPipelineModalOpen, setIsPipelineModalOpen] = useState<boolean>(false);
  const [isInvoiceModalOpen, setIsInvoiceModalOpen] = useState<boolean>(false);
  const [invoicePreflight, setInvoicePreflight] = useState<InvoicePreflightAudit | null>(null);

  // Multi-tier Co-Working Dock & Team Room States
  const [isTeamModalOpen, setIsTeamModalOpen] = useState<boolean>(false);
  const [isDockMinimized, setIsDockMinimized] = useState<boolean>(false);
  const [isDockDismissed, setIsDockDismissed] = useState<boolean>(false);

  const startAgentTask = useCallback((params: {
    taskName: string;
    agentName?: string;
    agentRole?: string;
    section?: 'AR' | 'AP' | 'BANK' | 'GL' | 'FR' | string;
    month?: string;
    year?: number;
    clientId?: string;
    clientName?: string;
    collaboratingAgents?: string[];
    initialStep?: string;
    totalStages?: number;
  }) => {
    setIsDockDismissed(false);
    setIsDockMinimized(false);
    const m = params.month || selectedMonth;
    const y = params.year || selectedYear;
    const agent = params.agentName || 'Kwame';
    const role = params.agentRole || 'Autonomous Accounting Agent';
    const sec = params.section || 'GL';

    setPipelineProgress({
      is_running: true,
      status: 'RUNNING',
      percent: 10,
      current_step: params.initialStep || `${agent} (${role}) initializing task...`,
      stage_index: 1,
      total_stages: params.totalStages || 5,
      task_name: params.taskName,
      month: m,
      year: Number(y),
      client_id: params.clientId,
      client_name: params.clientName,
      agent_id: agent.toLowerCase().replace(/\s+/g, '_'),
      agent_name: agent,
      agent_role: role,
      section: sec,
      collaborating_agents: params.collaboratingAgents || ['Kwame', 'Ama', 'Kofi', 'Akosua'],
      recent_logs: [
        `[${agent}]: Initialized ${params.taskName} for ${m} ${y}`,
      ],
      logs: [
        {
          level: 'info',
          message: `${agent}: Started ${params.taskName}`,
          time: new Date().toLocaleTimeString(),
        },
      ],
      stats: {
        slips_processed: 0,
        items_extracted: 0,
      },
    });
  }, [selectedMonth, selectedYear]);

  // Responsive Sidebar Collapse State with localStorage persistence
  const [isSidebarCollapsed, setIsSidebarCollapsed] = useState<boolean>(() => {
    try {
      return localStorage.getItem('s4_sidebar_collapsed') === 'true';
    } catch {
      return false;
    }
  });

  const toggleSidebarCollapsed = useCallback(() => {
    setIsSidebarCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem('s4_sidebar_collapsed', String(next));
      } catch {}
      return next;
    });
  }, []);

  // In-App Document and Slip Review Previewer State
  const [activeSlipPreview, setActiveSlipPreview] = useState<SlipPreviewItem | null>(null);
  const [previewQueue, setPreviewQueue] = useState<SlipPreviewItem[]>([]);
  const [previewIndex, setPreviewIndex] = useState<number>(0);

  const openSlipPreview = useCallback((item: SlipPreviewItem, queue?: SlipPreviewItem[], index?: number) => {
    setActiveSlipPreview(item);
    if (queue && queue.length > 0) {
      setPreviewQueue(queue);
      const idx = typeof index === 'number' && index >= 0 ? index : queue.findIndex((q) => q.id === item.id);
      setPreviewIndex(idx >= 0 ? idx : 0);
    } else {
      setPreviewQueue([item]);
      setPreviewIndex(0);
    }
  }, []);

  const closeSlipPreview = useCallback(() => {
    setActiveSlipPreview(null);
    setPreviewQueue([]);
    setPreviewIndex(0);
  }, []);

  const navigateSlipPreview = useCallback((direction: 'prev' | 'next') => {
    setPreviewQueue((currentQueue) => {
      if (currentQueue.length <= 1) return currentQueue;
      setPreviewIndex((currentIdx) => {
        let nextIdx = direction === 'next' ? currentIdx + 1 : currentIdx - 1;
        if (nextIdx < 0) nextIdx = currentQueue.length - 1;
        if (nextIdx >= currentQueue.length) nextIdx = 0;
        const nextItem = currentQueue[nextIdx];
        if (nextItem) {
          setActiveSlipPreview(nextItem);
        }
        return nextIdx;
      });
      return currentQueue;
    });
  }, []);

  const updateActiveSlipApproval = useCallback((isApproved: boolean) => {
    setActiveSlipPreview((prev) => prev ? { ...prev, isApproved, status: isApproved ? 'APPROVED' : 'PENDING' } : null);
    setPreviewQueue((prev) => prev.map((item, idx) => idx === previewIndex ? { ...item, isApproved, status: isApproved ? 'APPROVED' : 'PENDING' } : item));
  }, [previewIndex]);

  useEffect(() => {
    if (!activeSlipPreview) return;
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        closeSlipPreview();
      } else if (e.key === 'ArrowLeft' && (e.altKey || e.metaKey || document.activeElement?.tagName !== 'INPUT')) {
        navigateSlipPreview('prev');
      } else if (e.key === 'ArrowRight' && (e.altKey || e.metaKey || document.activeElement?.tagName !== 'INPUT')) {
        navigateSlipPreview('next');
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [activeSlipPreview, closeSlipPreview, navigateSlipPreview]);

  const setActiveTab = useCallback((tab: ActiveTab) => {
    setActiveTabState(tab);
    syncUrlWithRoute(tab, workspaceSubTab, false, adminSubTab);
  }, [workspaceSubTab, adminSubTab]);

  const setWorkspaceSubTab = useCallback((sub: WorkspaceSubTab) => {
    setWorkspaceSubTabState(sub);
    setActiveTabState('workspace');
    syncUrlWithRoute('workspace', sub);
  }, []);

  const setAdminSubTab = useCallback((sub: AdminTab) => {
    setAdminSubTabState(sub);
    setActiveTabState('admin');
    syncUrlWithRoute('admin', workspaceSubTab, false, sub);
  }, [workspaceSubTab]);

  const navigateToClientSubTab = useCallback((sub: WorkspaceSubTab) => {
    setWorkspaceSubTabState(sub);
    setActiveTabState('workspace');
    syncUrlWithRoute('workspace', sub);
  }, []);

  // Listen to browser Back/Forward (popstate)
  useEffect(() => {
    const unbind = initRouteListener((route) => {
      setActiveTabState(route.tab);
      if (route.subTab) {
        setWorkspaceSubTabState(route.subTab);
      }
      if (route.adminSubTab) {
        setAdminSubTabState(route.adminSubTab);
      }
    });
    return unbind;
  }, []);

  // Synchronize and clean initial URL on authentication or state change
  useEffect(() => {
    if (isAuthenticated && activeTab !== 'portal' && activeTab !== 'privacy') {
      syncUrlWithRoute(activeTab, workspaceSubTab, true, adminSubTab);
    }
  }, [isAuthenticated, activeTab, workspaceSubTab, adminSubTab]);

  const addLog = useCallback((type: 'info' | 'success' | 'warning' | 'error', message: string) => {
    setLogs((prev) => [
      { time: new Date().toLocaleTimeString(), type, message },
      ...prev.slice(0, 150),
    ]);
  }, []);

  const refreshAll = useCallback(async () => {
    if (!isAuthenticated) return;
    setIsLoading(true);
    try {
      const [h, s, c, sh, cat, p] = await Promise.all([
        fetchHealth().catch((err) => {
          addLog('error', `Health check failed: ${err.message}`);
          return null;
        }),
        fetchStats(selectedMonth, selectedYear).catch((err) => {
          addLog('error', `Stats fetch failed: ${err.message}`);
          return null;
        }),
        isPlatformAdmin
          ? fetchConfig().catch((err) => {
              addLog('error', `Config fetch failed: ${err.message}`);
              return { status: 'ok', config: {} };
            })
          : Promise.resolve({ status: 'ok', config: {} }),
        Promise.resolve({ daily_details: [], monthly_summary: [] }),
        fetchCatalog().catch((err) => {
          addLog('error', `Zoho catalog fetch failed: ${err.message}`);
          return { contacts_count: 0, items_count: 0, contacts: [], items: [] };
        }),
        fetchPipelineStatus().catch((err) => {
          addLog('warning', `Pipeline status check failed: ${err.message}`);
          return null;
        }),
      ]);

      setHealth(h);
      setStats(s);
      setConfig(c?.config || {});
      setSheetsData(sh);
      setCatalog(cat);
      if (p) setPipelineProgress(p);

      addLog('info', `Synced system telemetry (${h?.status || 'live'}). Data loaded for ${selectedMonth} ${selectedYear}.`);
    } catch (e: any) {
      addLog('error', `Failed refreshing automation state: ${e.message}`);
    } finally {
      setIsLoading(false);
    }
  }, [isAuthenticated, isPlatformAdmin, selectedMonth, selectedYear, addLog]);

  useEffect(() => {
    if (isAuthenticated) {
      refreshAll();
    }
  }, [isAuthenticated, refreshAll]);

  // Real-time polling when pipeline is executing
  // Real-time sequential polling when pipeline is executing (prevents request stacking)
  useEffect(() => {
    if (!isAuthenticated || !pipelineProgress?.is_running) return;

    let isMounted = true;
    let timeoutId: any = null;
    let isRequestInFlight = false;
    let idleGraceCounter = 0;

    const poll = async () => {
      if (!isMounted || isRequestInFlight) return;
      isRequestInFlight = true;

      try {
        const progress = await fetchPipelineStatus();
        if (!isMounted) return;

        // If the backend briefly returns not running right after dispatch, allow a grace period of 3 cycles
        if (!progress.is_running && progress.status !== 'COMPLETED' && progress.status !== 'ERROR') {
          idleGraceCounter += 1;
          if (idleGraceCounter < 4) {
            return;
          }
        }

        setPipelineProgress(progress);

        if (!progress.is_running) {
          if (progress.status === 'COMPLETED') {
            addLog('success', `Pipeline completed: ${progress.current_step || 'Workflow finished.'}`);
          }
          refreshAll();
          return; // Terminate polling
        }
      } catch (err) {
        console.warn('Polling notice:', err);
      } finally {
        isRequestInFlight = false;
        if (isMounted) {
          timeoutId = setTimeout(poll, 1200);
        }
      }
    };

    // Schedule initial poll
    timeoutId = setTimeout(poll, 400);

    return () => {
      isMounted = false;
      if (timeoutId) clearTimeout(timeoutId);
    };
  }, [isAuthenticated, pipelineProgress?.is_running, addLog, refreshAll]);


  const runPipeline = async (payload: Record<string, any>) => {
    addLog('info', `Dispatching OCR Ingestion Pipeline run for ${selectedMonth} ${selectedYear}...`);
    try {
      const res = await triggerPipeline({
        month: selectedMonth,
        year: selectedYear,
        ...payload,
      });
      setIsPipelineModalOpen(false);
      addLog('success', `Pipeline Dispatched: ${res.message}`);
      const initialProgress = await fetchPipelineStatus();
      setPipelineProgress(initialProgress);
      return res;
    } catch (e: any) {
      addLog('error', `Pipeline execution error: ${e.message}`);
      throw e;
    }
  };

  const runInvoicing = async (payload: Record<string, any>) => {
    addLog('info', `Dispatching Zoho Books Draft Invoice generation task for ${selectedMonth} ${selectedYear}...`);
    try {
      // Optimistically initialize pipeline progress so live progress view and polling activate immediately
      setPipelineProgress({
        is_running: true,
        status: 'PROCESSING',
        percent: 10,
        current_step: `Connecting to Zoho Books and scanning approved items for ${selectedMonth} ${selectedYear}...`,
        stage_index: 1,
        total_stages: 3,
        task_name: 'Zoho Invoice Generation',
        month: selectedMonth,
        year: Number(selectedYear),
        recent_logs: [
          `Dispatched invoice generation for ${selectedMonth} ${selectedYear}`,
        ],
        logs: [
          {
            level: 'info',
            message: `Dispatched invoice generation for ${selectedMonth} ${selectedYear}`,
            timestamp: new Date().toISOString(),
          },
        ],
        stats: {
          items_extracted: 0,
          customers_total: 0,
          customers_done: 0,
        },
      });

      const res = await triggerInvoicing({
        month: selectedMonth,
        year: selectedYear,
        ...payload,
      });
      // Do not dismiss InvoiceModal here so it stays open and switches to live execution view
      addLog('success', `Zoho Invoicing Task Dispatched: ${res.message}`);
      const initialProgress = await fetchPipelineStatus();
      if (initialProgress && (initialProgress.is_running || initialProgress.status === 'RUNNING' || initialProgress.status === 'PROCESSING')) {
        setPipelineProgress(initialProgress);
      }
      return res;
    } catch (e: any) {
      addLog('error', `Invoicing dispatch error: ${e.message}`);
      throw e;
    }
  };

  const handleToggleApproval = async (rowIndex: number, field: 'reviewed' | 'approved', value: boolean) => {
    try {
      // Optimistic UI update
      if (sheetsData) {
        const updatedSummary = sheetsData.monthly_summary.map((row) =>
          row.row_index === rowIndex ? { ...row, [field]: value } : row
        );
        setSheetsData({ ...sheetsData, monthly_summary: updatedSummary });
      }

      await toggleApproval({
        spreadsheet_id: sheetsData?.spreadsheet_id,
        row_index: rowIndex,
        field,
        value,
      });

      addLog('info', `Updated Tab 2 Row ${rowIndex}: ${field} = ${value}`);
      // Refresh stats
      const s = await fetchStats(selectedMonth, selectedYear);
      setStats(s);
    } catch (e: any) {
      addLog('error', `Toggle approval failed: ${e.message}`);
      refreshAll();
    }
  };

  const saveSystemConfig = async (newConfig: Record<string, any>) => {
    try {
      const res = await updateConfig(newConfig);
      setConfig(res.config);
      addLog('success', 'Configuration updated and persisted successfully.');
    } catch (e: any) {
      addLog('error', `Failed updating config: ${e.message}`);
    }
  };

  const stopActivePipeline = async (reason?: string) => {
    try {
      addLog('warning', 'Sending cancellation request to active pipeline...');
      const res = await stopPipeline(reason);
      if (res.state) {
        setPipelineProgress(res.state);
      } else {
        setPipelineProgress((prev) => prev ? { ...prev, is_running: false, status: 'CANCELLED' } : null);
      }
      addLog('info', res.message || 'Pipeline stopped by operator.');
      await refreshAll();
    } catch (e: any) {
      addLog('error', `Failed stopping pipeline: ${e.message}`);
    }
  };

  return (
    <AutomationContext.Provider
      value={{
        activeTab,
        setActiveTab,
        workspaceSubTab,
        setWorkspaceSubTab,
        adminSubTab,
        setAdminSubTab,
        navigateToClientSubTab,
        selectedMonth,
        setSelectedMonth,
        selectedYear,
        setSelectedYear,
        sheetsSubTab,
        setSheetsSubTab,

        health,
        stats,
        config,
        sheetsData,
        catalog,
        pipelineProgress,
        setPipelineProgress,
        logs,

        isLoading,
        isPipelineModalOpen,
        setIsPipelineModalOpen,
        isInvoiceModalOpen,
        setIsInvoiceModalOpen,
        invoicePreflight,
        setInvoicePreflight,

        isTeamModalOpen,
        setIsTeamModalOpen,
        isDockMinimized,
        setIsDockMinimized,
        isDockDismissed,
        setIsDockDismissed,
        startAgentTask,

        isSidebarCollapsed,
        setIsSidebarCollapsed,
        toggleSidebarCollapsed,

        activeSlipPreview,
        previewQueue,
        previewIndex,
        openSlipPreview,
        closeSlipPreview,
        navigateSlipPreview,
        updateActiveSlipApproval,

        addLog,
        refreshAll,
        runPipeline,
        runInvoicing,
        stopActivePipeline,
        handleToggleApproval,
        saveSystemConfig,
      }}
    >
      {children}
    </AutomationContext.Provider>
  );
};

export const useAutomation = () => {
  const context = useContext(AutomationContext);
  if (!context) {
    throw new Error('useAutomation must be used within an AutomationProvider');
  }
  return context;
};
