import React, { useState, useEffect } from 'react';
import { useClient } from '../../context/ClientContext';
import { useAutomation } from '../../context/AutomationContext';
import { fetchAccountingCatalog, getAccountingOAuthAuthorizeUrl } from '../../lib/api';
import type {
  IngestionPipeline,
  AccountingSoftware,
  OrganizationTeamMember,
  AccountingSection,
  AccountingEntityType,
} from '../../types/client';
import { ACCOUNTING_PLATFORMS } from '../../types/client';
import {
  X,
  Check,
  CheckCircle2,
  ChevronRight,
  ChevronLeft,
  Building2,
  Sparkles,
  Cloud,
  Folder,
  Mail,
  Zap,
  ShieldCheck,
  AlertTriangle,
  Sliders,
  Layers,
  ArrowRight,
  RefreshCw,
  Info,
  Users,
  DollarSign,
  Plus,
  Trash2,
  PlayCircle,
  Clock,
  MessageSquare,
  RotateCcw,
  Key,
} from 'lucide-react';

export const ClientSetupWizardModal: React.FC = () => {
  const { isWizardOpen, setIsWizardOpen, createClientFromWizard, wizardDraft, saveWizardDraft, clearWizardDraft } = useClient();
  const { setActiveTab, addLog } = useAutomation();

  const [currentStep, setCurrentStep] = useState<number>(1);

  // Step 1: Organization Profile State
  const [name, setName] = useState<string>('');
  const [icon, setIcon] = useState<string>('🏢');
  const [currency, setCurrency] = useState<string>('GHS');
  const [projectedVolume, setProjectedVolume] = useState<string>('1,200+ Docs / mo');
  const [description, setDescription] = useState<string>('');

  // Step 2: Target Accounting Platform State
  const [accountingSoftware, setAccountingSoftware] = useState<AccountingSoftware>('zoho_books');
  const [zohoOrgId, setZohoOrgId] = useState<string>('');
  const [zohoRefreshToken, setZohoRefreshToken] = useState<string>('');
  const [zohoOrgName, setZohoOrgName] = useState<string>('');
  const [defaultIncomeAccount, setDefaultIncomeAccount] = useState<string>('4000 - Commercial Sales Revenue');
  const [taxRateVat, setTaxRateVat] = useState<string>('Standard Ghana GRA (15% VAT + 2.5% NHIL + 2.5% GETFund + 1% COVID)');

  // Step 2 API Dynamic Discovery State
  const [isFetchingData, setIsFetchingData] = useState<boolean>(false);
  const [syncedContacts, setSyncedContacts] = useState<any[] | null>(null);
  const [syncedItemsCount, setSyncedItemsCount] = useState<number | null>(null);

  // Step 3: Global AI Guardrails State
  const [aiEngine, setAiEngine] = useState<string>('gemini_flash_vision');
  const [varianceTolerance, setVarianceTolerance] = useState<number>(5.0);
  const [confidenceThreshold, setConfidenceThreshold] = useState<number>(80);
  const [enableSheetsSync, setEnableSheetsSync] = useState<boolean>(true);
  const [notificationEmail, setNotificationEmail] = useState<string>('cdanso@service4gh.com');

  // Step 3 Stakeholder Team Members State
  const [teamMembers, setTeamMembers] = useState<OrganizationTeamMember[]>([
    {
      id: 'tm_cfo_01',
      name: 'Chief Financial Officer',
      email: 'cfo@clientorg.com',
      phone: '+233 24 000 0000',
      role: 'CFO',
      notifications: { executive_digest: true, critical_anomalies: true, staged_approvals: false, channel: 'both' },
    },
  ]);
  const [newMemberName, setNewMemberName] = useState<string>('');
  const [newMemberEmail, setNewMemberEmail] = useState<string>('');
  const [newMemberPhone, setNewMemberPhone] = useState<string>('');
  const [newMemberRole, setNewMemberRole] = useState<OrganizationTeamMember['role']>('Financial_Controller');

  // Initial Pipelines State (defaults to empty: unpurchased agents will not appear)
  const [configuredPipelines, setConfiguredPipelines] = useState<IngestionPipeline[]>([]);

  // Loading & Submission State
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);

  // Initialize or resume draft
  useEffect(() => {
    if (wizardDraft) {
      if (wizardDraft.name !== undefined) setName(wizardDraft.name);
      if (wizardDraft.icon !== undefined) setIcon(wizardDraft.icon);
      if (wizardDraft.currency !== undefined) setCurrency(wizardDraft.currency);
      if (wizardDraft.projectedVolume !== undefined) setProjectedVolume(wizardDraft.projectedVolume);
      if (wizardDraft.description !== undefined) setDescription(wizardDraft.description);
      if (wizardDraft.accountingSoftware !== undefined) setAccountingSoftware(wizardDraft.accountingSoftware);
      if (wizardDraft.zohoOrgId !== undefined) setZohoOrgId(wizardDraft.zohoOrgId);
      if (wizardDraft.defaultIncomeAccount !== undefined) setDefaultIncomeAccount(wizardDraft.defaultIncomeAccount);
      if (wizardDraft.taxRateVat !== undefined) setTaxRateVat(wizardDraft.taxRateVat);
      if (wizardDraft.configuredPipelines !== undefined) setConfiguredPipelines(wizardDraft.configuredPipelines);
      if (wizardDraft.teamMembers !== undefined) setTeamMembers(wizardDraft.teamMembers);
      if (wizardDraft.aiEngine !== undefined) setAiEngine(wizardDraft.aiEngine);
      if (wizardDraft.varianceTolerance !== undefined) setVarianceTolerance(wizardDraft.varianceTolerance);
      if (wizardDraft.confidenceThreshold !== undefined) setConfidenceThreshold(wizardDraft.confidenceThreshold);
      if (wizardDraft.enableSheetsSync !== undefined) setEnableSheetsSync(wizardDraft.enableSheetsSync);
      if (wizardDraft.notificationEmail !== undefined) setNotificationEmail(wizardDraft.notificationEmail);
      if (wizardDraft.currentStep !== undefined) setCurrentStep(Math.min(wizardDraft.currentStep, 3));
    }
  }, [wizardDraft]);

  // Auto-persist draft changes to localStorage
  const syncDraft = (overrideStep?: number) => {
    saveWizardDraft({
      name,
      icon,
      currency,
      projectedVolume,
      description,
      accountingSoftware,
      zohoOrgId,
      defaultIncomeAccount,
      taxRateVat,
      configuredPipelines,
      teamMembers,
      aiEngine,
      varianceTolerance,
      confidenceThreshold,
      enableSheetsSync,
      notificationEmail,
      currentStep: overrideStep ?? currentStep,
    });
  };

  const handleResetDraft = () => {
    if (confirm('Are you sure you want to discard your draft and start fresh?')) {
      clearWizardDraft();
      setName('');
      setIcon('🏢');
      setCurrency('GHS');
      setProjectedVolume('1,200+ Docs / mo');
      setDescription('');
      setAccountingSoftware('zoho_books');
      setZohoOrgId('');
      setConfiguredPipelines([]);
      setCurrentStep(1);
    }
  };

  const handleFetchAccountingData = async () => {
    setIsFetchingData(true);
    try {
      const data = await fetchAccountingCatalog(accountingSoftware, zohoOrgId || undefined);
      if (data && data.contacts) {
        setSyncedContacts(data.contacts);
        setSyncedItemsCount(data.items_count || data.items?.length || 0);
        addLog('success', `[${data.platform_name || 'ACCOUNTING API'}] Synced ${data.contacts_count || (data.contacts && data.contacts.length) || 0} customer contacts & ${data.items_count || 0} catalog items.`);
      }
    } catch (err: any) {
      addLog('warning', `Could not fetch live accounting contacts: ${err.message}`);
    } finally {
      setIsFetchingData(false);
    }
  };

  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      if (
        (event.data?.type === 'ZOHO_OAUTH_SUCCESS' ||
          event.data?.type === 'QUICKBOOKS_OAUTH_SUCCESS' ||
          event.data?.type === 'XERO_OAUTH_SUCCESS') &&
        event.data.orgId
      ) {
        setZohoOrgId(event.data.orgId);
        if (event.data.refreshToken) setZohoRefreshToken(event.data.refreshToken);
        if (event.data.orgName) setZohoOrgName(event.data.orgName);
        addLog('success', `🎉 1-Click Connected to ${event.data.orgName} (${event.data.orgId})`);
        handleFetchAccountingData();
      }
    };
    window.addEventListener('message', handleMessage);
    return () => window.removeEventListener('message', handleMessage);
  }, [accountingSoftware]);

  const handleWizardLaunchOAuth = async () => {
    try {
      const clientSlug = (name.trim() || 'new_client').toLowerCase().replace(/[^a-z0-9]+/g, '_');
      const { authorize_url } = await getAccountingOAuthAuthorizeUrl(accountingSoftware, clientSlug);
      const width = 640;
      const height = 750;
      const left = window.screen.width / 2 - width / 2;
      const top = window.screen.height / 2 - height / 2;
      window.open(authorize_url, `${accountingSoftware}_oauth_window`, `width=${width},height=${height},top=${top},left=${left}`);
    } catch (err: any) {
      alert(`Could not launch OAuth: ${err.message}`);
    }
  };

  const handleStepJump = (stepNum: number) => {
    syncDraft(stepNum);
    setCurrentStep(stepNum);
  };

  const handleNextStep = () => {
    const nextStep = Math.min(currentStep + 1, 3);
    syncDraft(nextStep);
    setCurrentStep(nextStep);
  };

  const handlePrevStep = () => {
    const prevStep = Math.max(currentStep - 1, 1);
    syncDraft(prevStep);
    setCurrentStep(prevStep);
  };

  const handleLaunchClient = async () => {
    if (!name.trim()) return;
    setIsSubmitting(true);
    try {
      const currentPlatform = ACCOUNTING_PLATFORMS.find((p) => p.id === accountingSoftware);
      const blueprints = [
        { title: 'Source Ingestion', desc: 'Modular multi-pipeline streams', status: 'active' },
        { title: 'AI Extraction', desc: 'Custom vision models for document extraction', status: 'in_progress' },
        { title: 'Accounting Posting Engine', desc: 'Sync approved transactions into accounting platform', status: 'queued' },
      ];

      await createClientFromWizard({
        name: name.trim(),
        industry: 'Financial & Professional Services',
        icon: icon || '🏢',
        status: 'dev',
        status_text: 'In Development',
        description: description.trim() || 'Client organization workspace',
        accounting_software: accountingSoftware,
        source_type: 'google_drive',
        source_email: `${name.toLowerCase().replace(/[^a-z0-9]+/g, '_')}@inbound.service4gh.com`,
        zoho_org_id: zohoOrgId,
        currency,
        projectedMonthlyVolume: projectedVolume,
        blueprints,
        pipelines: [],
        agents: [],
        team_members: teamMembers,
        active_integrations: [
          'Gemini Vision',
          currentPlatform?.name || 'Accounting Platform',
          'Inngest',
        ],
        custom_config: {
          currency,
          volume: projectedVolume,
          variance_tolerance: varianceTolerance,
          confidence_threshold: confidenceThreshold,
          enable_sheets_sync: enableSheetsSync,
          notification_email: notificationEmail,
          default_income_account: defaultIncomeAccount,
          tax_rate_vat: taxRateVat,
          zoho_refresh_token: zohoRefreshToken || undefined,
          zoho_org_name: zohoOrgName || undefined,
          zoho_auth_type: zohoRefreshToken ? '1-click-oauth' : undefined,
        },
      });

      addLog('success', `Client organization "${name}" registered successfully!`);
      clearWizardDraft();
      setIsWizardOpen(false);
      setActiveTab('workspace');
    } catch (err: any) {
      addLog('error', `Failed to create client: ${err.message}`);
    } finally {
      setIsSubmitting(false);
    }
  };

  if (!isWizardOpen) return null;

  const stepsList = [
    { num: 1, title: 'Organization Profile', icon: Building2 },
    { num: 2, title: 'Target Accounting System', icon: Sliders },
    { num: 3, title: 'AI & Review Guardrails', icon: Sparkles },
  ];

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center p-4 sm:p-6 bg-slate-900/40 backdrop-blur-xs animate-in fade-in duration-200">
      <div className="bg-white border border-[#E2E8F0] rounded-2xl w-full max-w-4xl shadow-2xl flex flex-col max-h-[90vh] overflow-hidden text-[#0F172A]">
        
        {/* Header */}
        <div className="px-6 py-4 bg-[#F8FAFC] border-b border-[#E2E8F0] flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-gradient-to-tr from-[#0284C7] to-[#0EA5E9] flex items-center justify-center text-white shadow-xs">
              <Building2 className="w-5 h-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h2 className="text-base font-bold text-[#0F172A] tracking-tight">
                  New Client Organization Onboarding
                </h2>
                <span className="text-[10px] bg-[#F0F9FF] border border-[#BAE6FD] text-[#0284C7] font-mono px-2 py-0.5 rounded-full font-bold">
                  Step {currentStep} of 3
                </span>
              </div>
              <p className="text-xs text-[#64748B]">
                Register a new client entity, target accounting software credentials, and firm-wide AI quality guardrails.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {wizardDraft && (
              <button
                type="button"
                onClick={handleResetDraft}
                className="text-[11px] bg-slate-100 hover:bg-slate-200 text-slate-600 hover:text-red-600 px-2.5 py-1 rounded-lg border border-[#E2E8F0] transition cursor-pointer"
                title="Discard draft and start fresh"
              >
                Reset Draft
              </button>
            )}
            <button
              onClick={() => {
                syncDraft();
                setIsWizardOpen(false);
              }}
              className="p-2 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 transition cursor-pointer"
            >
              <X className="w-5 h-5" />
            </button>
          </div>
        </div>

        {/* Multi-Step Progress Tracker Bar */}
        <div className="px-6 py-3 bg-[#F8FAFC] border-b border-[#E2E8F0]">
          <div className="grid grid-cols-4 gap-2">
            {stepsList.map((s) => {
              const StepIcon = s.icon;
              const isPast = currentStep > s.num;
              const isCurrent = currentStep === s.num;

              return (
                <button
                  key={s.num}
                  type="button"
                  onClick={() => handleStepJump(s.num)}
                  className={`flex items-center gap-2 py-2 px-3 rounded-xl text-left transition-all cursor-pointer ${
                    isCurrent
                      ? 'bg-[#F0F9FF] border border-[#0284C7] text-[#0284C7] shadow-xs'
                      : isPast
                      ? 'bg-[#ECFDF5] border border-[#A7F3D0] text-emerald-700 hover:bg-[#D1FAE5]'
                      : 'bg-white border border-[#E2E8F0] text-slate-400 hover:bg-slate-50'
                  }`}
                >
                  <div
                    className={`w-6 h-6 rounded-lg flex items-center justify-center text-xs font-bold shrink-0 ${
                      isCurrent
                        ? 'bg-[#0284C7] text-white'
                        : isPast
                        ? 'bg-emerald-100 text-emerald-700'
                        : 'bg-slate-100 text-slate-400'
                    }`}
                  >
                    {isPast ? '✓' : s.num}
                  </div>
                  <span className="text-[11px] font-semibold truncate hidden sm:inline">
                    {s.title}
                  </span>
                </button>
              );
            })}
          </div>
        </div>

        {/* Wizard Step Body */}
        <div className="flex-1 p-6 overflow-y-auto custom-scrollbar space-y-6">

          {/* STEP 1: Organization Profile & Core Settings */}
          {currentStep === 1 && (
            <div className="space-y-6 animate-in fade-in">
              <div>
                <h3 className="text-sm font-bold text-white flex items-center gap-2">
                  <Building2 className="w-4 h-4 text-sky-400" />
                  <span>Client Organization Profile &amp; Reporting Currency</span>
                </h3>
                <p className="text-xs text-slate-400 mt-0.5">
                  Enter the primary organization identity and operational currency. Individual ingestion streams will be organized under this client entity.
                </p>
              </div>

              <div className="space-y-4">
                <div>
                  <label className="text-xs font-semibold text-slate-300 block mb-1.5">
                    Client Organization Name <span className="text-red-400">*</span>
                  </label>
                  <input
                    type="text"
                    placeholder="e.g. Apex Logistics Ltd, ANR Commercial Laundry, Polaris Advisory"
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
                    required
                  />
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                  <div>
                    <label className="text-xs font-semibold text-slate-300 block mb-1.5">
                      Base Accounting Currency
                    </label>
                    <select
                      value={currency}
                      onChange={(e) => setCurrency(e.target.value)}
                      className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2.5 text-xs text-white focus:outline-none focus:border-sky-500 cursor-pointer"
                    >
                      <option value="GHS">GHS (₵ - Ghana Cedi)</option>
                      <option value="USD">USD ($ - US Dollar)</option>
                      <option value="EUR">EUR (€ - Euro)</option>
                      <option value="GBP">GBP (£ - British Pound)</option>
                    </select>
                  </div>

                  <div>
                    <label className="text-xs font-semibold text-slate-300 block mb-1.5">
                      Client Icon
                    </label>
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        value={icon}
                        onChange={(e) => setIcon(e.target.value)}
                        className="w-14 text-center bg-slate-950 border border-slate-800 rounded-xl px-2 py-2.5 text-lg text-white focus:outline-none focus:border-sky-500"
                      />
                      <div className="flex gap-1">
                        {['🛍️', '🏢', '🧺', '⚡', '🚛', '🏥', '📦', '🏗️'].map((emoji) => (
                          <button
                            key={emoji}
                            type="button"
                            onClick={() => setIcon(emoji)}
                            className="w-8 h-8 rounded-lg bg-slate-800 hover:bg-slate-700 text-sm flex items-center justify-center cursor-pointer"
                          >
                            {emoji}
                          </button>
                        ))}
                      </div>
                    </div>
                  </div>
                </div>

                <div>
                  <label className="text-xs font-semibold text-slate-300 block mb-1.5">
                    Estimated Monthly Document Volume
                  </label>
                  <input
                    type="text"
                    placeholder="e.g. 1,000+ Invoices & Slips / mo"
                    value={projectedVolume}
                    onChange={(e) => setProjectedVolume(e.target.value)}
                    className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
                  />
                </div>

                <div>
                  <label className="text-xs font-semibold text-slate-300 block mb-1.5">
                    Client Summary &amp; Scope Description
                  </label>
                  <textarea
                    rows={2}
                    placeholder="Brief description of client business operations and automation scope..."
                    value={description}
                    onChange={(e) => setDescription(e.target.value)}
                    className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
                  />
                </div>
              </div>
            </div>
          )}

          {/* STEP 2: Target Accounting Platform */}
          {currentStep === 2 && (
            <div className="space-y-6 animate-in fade-in">
              <div>
                <h3 className="text-sm font-bold text-white flex items-center gap-2">
                  <Sliders className="w-4 h-4 text-sky-400" />
                  <span>Target Accounting Platform Integration (West Africa)</span>
                </h3>
                <p className="text-xs text-slate-400 mt-0.5">
                  Select the core accounting platform your client operates. <strong>Zoho Books</strong>, <strong>QuickBooks Online</strong>, and <strong>Xero</strong> are production-ready with live API synchronization. Connectors for other top West African ERP and accounting suites are in active development.
                </p>
              </div>

              {/* 10 Platforms Grid */}
              <div className="space-y-2">
                <label className="text-xs font-semibold text-slate-300 block">
                  Select Target Accounting Software ({ACCOUNTING_PLATFORMS.length} Supported Platforms)
                </label>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 max-h-72 overflow-y-auto custom-scrollbar p-1">
                  {ACCOUNTING_PLATFORMS.map((platform) => {
                    const isSelected = accountingSoftware === platform.id;
                    const isLive = platform.status === 'live';

                    return (
                      <button
                        key={platform.id}
                        type="button"
                        onClick={() => setAccountingSoftware(platform.id)}
                        className={`p-3 rounded-xl border text-left transition cursor-pointer flex flex-col justify-between space-y-2 relative ${
                          isSelected
                            ? 'bg-sky-950/60 border-sky-500 shadow-lg shadow-sky-500/10'
                            : 'bg-slate-950/70 border-slate-800 hover:border-slate-700'
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <span className="text-base">{platform.icon}</span>
                            <span className="text-xs font-bold text-white leading-tight">{platform.name}</span>
                          </div>
                          <span
                            className={`text-[9px] font-mono font-bold px-1.5 py-0.5 rounded border uppercase shrink-0 ${
                              isLive
                                ? 'bg-emerald-500/20 text-emerald-300 border-emerald-500/40 shadow-[0_0_8px_#34d39944]'
                                : 'bg-amber-500/15 text-amber-300 border-amber-500/30'
                            }`}
                          >
                            {isLive ? 'Live' : 'In Progress'}
                          </span>
                        </div>

                        <p className="text-[10px] text-slate-400 line-clamp-2 leading-relaxed">
                          {platform.description}
                        </p>

                        <div className="pt-1.5 border-t border-slate-800/80 flex items-center justify-between text-[9px] text-slate-500 font-mono">
                          <span className="truncate">{platform.regionalPopularity}</span>
                          <span className="shrink-0 ml-1 text-slate-400">{platform.targetProtocol}</span>
                        </div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* LIVE PLATFORMS: ZOHO BOOKS, QUICKBOOKS ONLINE, XERO */}
              {['zoho_books', 'quickbooks_online', 'xero'].includes(accountingSoftware) ? (
                <div className="space-y-4 pt-3 border-t border-slate-800 animate-in fade-in">
                  {(() => {
                    const sel = ACCOUNTING_PLATFORMS.find((p) => p.id === accountingSoftware);
                    const orgLabel =
                      accountingSoftware === 'zoho_books'
                        ? "Client's Zoho Books Organization ID"
                        : accountingSoftware === 'quickbooks_online'
                        ? "QuickBooks Company ID / Realm ID"
                        : "Xero Tenant ID / Organization Shortcode";

                    const orgPlaceholder =
                      accountingSoftware === 'zoho_books'
                        ? "e.g. 928550250 (from Settings > Organization Profile)"
                        : accountingSoftware === 'quickbooks_online'
                        ? "e.g. 9341452891048201 (from Company Info)"
                        : "e.g. xero_tenant_accra_01 (from Connected Apps)";

                    const orgHelp =
                      accountingSoftware === 'zoho_books'
                        ? "Obtain from the client's Zoho Books profile under Settings > Organization Profile."
                        : accountingSoftware === 'quickbooks_online'
                        ? "Obtain from QuickBooks Settings > Account and Settings > Company > Company ID."
                        : "Obtain from Xero Settings > Connected Apps / Tenant ID.";

                    return (
                      <>
                        {['zoho_books', 'quickbooks_online', 'xero'].includes(accountingSoftware) && (
                          <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-3.5 space-y-2">
                            <div className="flex items-center justify-between">
                              <span className="text-xs font-bold text-white flex items-center gap-1.5">
                                <Zap className="w-3.5 h-3.5 text-emerald-400" />
                                <span>{sel?.name} Multi-Tenant Authorization</span>
                              </span>
                              {zohoOrgId ? (
                                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-emerald-950 border border-emerald-500/40 text-emerald-300">
                                  <span>🟢 Authorized (ID: {zohoOrgId})</span>
                                </span>
                              ) : (
                                <span className="text-[10px] text-slate-500 font-mono">Recommended</span>
                              )}
                            </div>
                            <p className="text-[11px] text-slate-400">
                              Authorize S4 Automations directly with {sel?.name}. No developer app setup or manual API credential configuration required.
                            </p>
                            <button
                              type="button"
                              onClick={handleWizardLaunchOAuth}
                              className="w-full flex items-center justify-center gap-2 bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 text-white text-xs font-bold py-2 px-3.5 rounded-lg shadow transition cursor-pointer"
                            >
                              <Zap className="w-3.5 h-3.5" />
                              <span>{zohoOrgId ? `Re-authorize with ${sel?.name}` : `Connect with ${sel?.name}`}</span>
                            </button>
                          </div>
                        )}

                        <div>
                          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-1.5">
                            <label className="text-xs font-semibold text-slate-300">
                              {orgLabel}
                            </label>
                            <button
                              type="button"
                              onClick={handleFetchAccountingData}
                              disabled={isFetchingData}
                              className="inline-flex items-center gap-1.5 text-xs font-bold text-sky-400 hover:text-sky-300 bg-sky-950/80 hover:bg-sky-900 border border-sky-500/40 px-3 py-1.5 rounded-lg transition cursor-pointer disabled:opacity-50"
                            >
                              <Users className={`w-3.5 h-3.5 ${isFetchingData ? 'animate-spin' : ''}`} />
                              <span>{isFetchingData ? 'Connecting API...' : `Fetch Contacts & Items via ${sel?.name || 'Accounting API'}`}</span>
                            </button>
                          </div>
                          <input
                            type="text"
                            placeholder={orgPlaceholder}
                            value={zohoOrgId}
                            onChange={(e) => setZohoOrgId(e.target.value)}
                            className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-sky-500 font-mono"
                          />
                          <span className="text-[10px] text-slate-400 mt-1 block">
                            {orgHelp}
                          </span>
                        </div>

                        {/* Discovered Customers & SKUs Live Card */}
                        {syncedContacts && syncedContacts.length > 0 && (
                          <div className="bg-gradient-to-r from-emerald-950/40 via-slate-950 to-sky-950/40 border border-emerald-500/40 rounded-xl p-4 space-y-3 animate-in fade-in">
                            <div className="flex items-center justify-between">
                              <div className="flex items-center gap-2">
                                <Users className="w-4 h-4 text-emerald-400" />
                                <span className="text-xs font-bold text-white">
                                  Discovered Contacts in this {sel?.name} Account ({syncedContacts.length} Contacts)
                                </span>
                              </div>
                              <span className="text-[10px] font-mono font-bold text-emerald-300 bg-emerald-950 px-2 py-0.5 rounded border border-emerald-500/30">
                                {syncedItemsCount || 10} SKUs Synced
                              </span>
                            </div>

                            <div className="flex flex-wrap gap-1.5 max-h-32 overflow-y-auto custom-scrollbar">
                              {syncedContacts.map((contact, idx) => (
                                <span
                                  key={contact.contact_id || idx}
                                  className="inline-flex items-center gap-1.5 bg-slate-900 border border-slate-700/80 text-slate-200 text-xs px-2.5 py-1 rounded-lg"
                                >
                                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
                                  <span className="font-semibold">{contact.contact_name || contact.company_name}</span>
                                  <span className="text-[10px] text-slate-400 font-mono">({contact.contact_id})</span>
                                </span>
                              ))}
                            </div>
                          </div>
                        )}

                        <div>
                          <label className="text-xs font-semibold text-slate-300 block mb-1">
                            Standard Ghana GRA VAT &amp; Levy Rule
                          </label>
                          <input
                            type="text"
                            value={taxRateVat}
                            onChange={(e) => setTaxRateVat(e.target.value)}
                            className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2 text-xs text-white font-mono"
                          />
                        </div>
                      </>
                    );
                  })()}
                </div>
              ) : (
                /* IN-PROGRESS CONNECTOR PREVIEW */
                <div className="space-y-4 pt-3 border-t border-slate-800 animate-in fade-in">
                  {(() => {
                    const sel = ACCOUNTING_PLATFORMS.find((p) => p.id === accountingSoftware);
                    if (!sel) return null;
                    return (
                      <div className="bg-amber-950/30 border border-amber-500/40 rounded-2xl p-5 space-y-3">
                        <h4 className="text-sm font-bold text-white flex items-center gap-2">
                          <span>{sel.icon}</span>
                          <span>{sel.name} Integration Connector</span>
                          <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-amber-500/20 text-amber-300 border border-amber-500/40">
                            In Progress
                          </span>
                        </h4>
                        <p className="text-xs text-slate-300 leading-relaxed bg-slate-950/60 border border-slate-800/80 p-3 rounded-xl">
                          ℹ️ Direct posting connectors for <strong>{sel.name}</strong> ({sel.targetProtocol}) are currently in active development. During this phase, all document extractions and contract validations will run normally, and approved transactions will be safely staged in the <strong>Review Ledger</strong> ready for automated dispatch.
                        </p>
                        <div>
                          <label className="text-xs font-semibold text-slate-300 block mb-1">
                            {sel.name} Sandbox / Organization / Tenant ID
                          </label>
                          <input
                            type="text"
                            placeholder={`e.g. ${sel.id}_sandbox_001`}
                            value={zohoOrgId}
                            onChange={(e) => setZohoOrgId(e.target.value)}
                            className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3 py-2 text-xs text-white font-mono placeholder-slate-600 focus:outline-none focus:border-amber-500"
                          />
                        </div>
                      </div>
                    );
                  })()}
                </div>
              )}
            </div>
          )}

          {/* STEP 3: Global AI Guardrails & Review Settings */}
          {currentStep === 3 && (
            <div className="space-y-6 animate-in fade-in">
              <div>
                <h3 className="text-sm font-bold text-white flex items-center gap-2">
                  <Sparkles className="w-4 h-4 text-sky-400" />
                  <span>Global AI Guardrails &amp; Quality Thresholds</span>
                </h3>
                <p className="text-xs text-slate-400 mt-0.5">
                  Set firm-wide discrepancy thresholds and automated email alert destinations for quarantine anomalies.
                </p>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-4 space-y-2">
                  <label className="text-xs font-semibold text-slate-300 block">
                    Math Variance Discrepancy Tolerance (%)
                  </label>
                  <input
                    type="number"
                    min="0"
                    max="20"
                    step="0.5"
                    value={varianceTolerance}
                    onChange={(e) => setVarianceTolerance(parseFloat(e.target.value) || 0)}
                    className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
                  />
                  <p className="text-[10px] text-slate-500">
                    If subtotal line-item math differs from header total by more than this percentage, the transaction is automatically quarantined to <code>PENDING_VALIDATION_ERROR</code>.
                  </p>
                </div>

                <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-4 space-y-2">
                  <label className="text-xs font-semibold text-slate-300 block">
                    AI OCR Confidence Threshold (%)
                  </label>
                  <input
                    type="number"
                    min="50"
                    max="100"
                    value={confidenceThreshold}
                    onChange={(e) => setConfidenceThreshold(parseInt(e.target.value) || 80)}
                    className="w-full bg-slate-900 border border-slate-700 rounded-xl px-3 py-2 text-xs text-white"
                  />
                  <p className="text-[10px] text-slate-500">
                    Extractions scoring below this confidence require mandatory accountant visual confirmation.
                  </p>
                </div>
              </div>

              {/* Stakeholder Team Members & CFO Notification Routing */}
              <div className="space-y-4 pt-3 border-t border-slate-800">
                <div className="flex items-center justify-between">
                  <div>
                    <label className="text-xs font-bold text-white flex items-center gap-2">
                      <Users className="w-4 h-4 text-sky-400" />
                      <span>CFO &amp; Organisation Stakeholder Routing ({teamMembers.length} Members)</span>
                    </label>
                    <p className="text-[10px] text-slate-400 mt-0.5">
                      Configure organization contacts to receive executive financial digests, discrepancy alerts, or staged review requests.
                    </p>
                  </div>
                </div>

                {/* Team Members List */}
                <div className="space-y-2">
                  {teamMembers.map((member) => (
                    <div
                      key={member.id}
                      className="bg-slate-950 border border-slate-800 rounded-xl p-3 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5"
                    >
                      <div className="space-y-1">
                        <div className="flex items-center gap-2 flex-wrap">
                          <span className="text-xs font-bold text-white">{member.name}</span>
                          <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-sky-950 text-sky-300 border border-sky-500/30">
                            {member.role.replace('_', ' ')}
                          </span>
                          <span className="text-[10px] text-slate-400 font-mono">{member.email}</span>
                          {member.phone && (
                            <span className="text-[10px] text-slate-500 font-mono">({member.phone})</span>
                          )}
                        </div>
                        <div className="flex flex-wrap gap-1">
                          <button
                            type="button"
                            onClick={() => {
                              setTeamMembers(teamMembers.map(m => m.id === member.id ? { ...m, notifications: { ...m.notifications, executive_digest: !m.notifications.executive_digest } } : m));
                            }}
                            className={`text-[9px] font-bold px-2 py-0.5 rounded border transition cursor-pointer ${
                              member.notifications.executive_digest
                                ? 'bg-emerald-950 text-emerald-300 border-emerald-500/40'
                                : 'bg-slate-900 text-slate-500 border-slate-800'
                            }`}
                          >
                            📊 Executive Digest {member.notifications.executive_digest ? '✓' : '✗'}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setTeamMembers(teamMembers.map(m => m.id === member.id ? { ...m, notifications: { ...m.notifications, critical_anomalies: !m.notifications.critical_anomalies } } : m));
                            }}
                            className={`text-[9px] font-bold px-2 py-0.5 rounded border transition cursor-pointer ${
                              member.notifications.critical_anomalies
                                ? 'bg-amber-950 text-amber-300 border-amber-500/40'
                                : 'bg-slate-900 text-slate-500 border-slate-800'
                            }`}
                          >
                            ⚠️ Anomaly Alerts {member.notifications.critical_anomalies ? '✓' : '✗'}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setTeamMembers(teamMembers.map(m => m.id === member.id ? { ...m, notifications: { ...m.notifications, staged_approvals: !m.notifications.staged_approvals } } : m));
                            }}
                            className={`text-[9px] font-bold px-2 py-0.5 rounded border transition cursor-pointer ${
                              member.notifications.staged_approvals
                                ? 'bg-sky-950 text-sky-300 border-sky-500/40'
                                : 'bg-slate-900 text-slate-500 border-slate-800'
                            }`}
                          >
                            ✍️ Sign-off Needed {member.notifications.staged_approvals ? '✓' : '✗'}
                          </button>
                        </div>
                      </div>

                      <button
                        type="button"
                        onClick={() => setTeamMembers(teamMembers.filter(m => m.id !== member.id))}
                        className="p-1.5 rounded-lg text-slate-500 hover:text-red-400 hover:bg-slate-900 transition self-end sm:self-center cursor-pointer"
                        title="Remove member"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  ))}
                </div>

                {/* Add Member Form */}
                <div className="bg-slate-950/60 border border-slate-800/80 rounded-xl p-3 space-y-2.5">
                  <span className="text-[11px] font-bold text-slate-300 block">Add Stakeholder / Team Member</span>
                  <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-4 gap-2">
                    <input
                      type="text"
                      placeholder="Name (e.g. Kwame Mensah)"
                      value={newMemberName}
                      onChange={(e) => setNewMemberName(e.target.value)}
                      className="bg-slate-900 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
                    />
                    <input
                      type="email"
                      placeholder="Email (e.g. cfo@client.com)"
                      value={newMemberEmail}
                      onChange={(e) => setNewMemberEmail(e.target.value)}
                      className="bg-slate-900 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
                    />
                    <input
                      type="tel"
                      placeholder="WhatsApp (optional)"
                      value={newMemberPhone}
                      onChange={(e) => setNewMemberPhone(e.target.value)}
                      className="bg-slate-900 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
                    />
                    <select
                      value={newMemberRole}
                      onChange={(e) => setNewMemberRole(e.target.value as any)}
                      className="bg-slate-900 border border-slate-800 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none focus:border-sky-500 cursor-pointer"
                    >
                      <option value="CFO">CFO / Finance Director</option>
                      <option value="Financial_Controller">Financial Controller</option>
                      <option value="Operations_Lead">Operations Lead</option>
                      <option value="External_Auditor">External Auditor</option>
                      <option value="Accounts_Payable_Clerk">AP Clerk</option>
                    </select>
                  </div>
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={() => {
                        if (!newMemberName.trim() || !newMemberEmail.trim()) return;
                        setTeamMembers([
                          ...teamMembers,
                          {
                            id: `tm_${Date.now()}`,
                            name: newMemberName.trim(),
                            email: newMemberEmail.trim(),
                            phone: newMemberPhone.trim() || undefined,
                            role: newMemberRole,
                            notifications: {
                              executive_digest: newMemberRole === 'CFO' || newMemberRole === 'Financial_Controller',
                              critical_anomalies: true,
                              staged_approvals: false,
                              channel: newMemberPhone.trim() ? 'both' : 'email',
                            },
                          },
                        ]);
                        setNewMemberName('');
                        setNewMemberEmail('');
                        setNewMemberPhone('');
                      }}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-sky-500/20 hover:bg-sky-500/30 text-sky-300 hover:text-white border border-sky-500/40 text-xs font-bold transition cursor-pointer"
                    >
                      <Plus className="w-3.5 h-3.5" />
                      <span>Add Stakeholder</span>
                    </button>
                  </div>
                </div>
              </div>

              <div className="space-y-3 pt-2 border-t border-slate-800">
                <div>
                  <label className="text-xs font-semibold text-slate-300 block mb-1">
                    CPA Primary Quarantine Alert Email (Mailjet Notifications)
                  </label>
                  <input
                    type="email"
                    value={notificationEmail}
                    onChange={(e) => setNotificationEmail(e.target.value)}
                    placeholder="accounting@yourfirm.com"
                    className="w-full bg-slate-950 border border-slate-800 rounded-xl px-3.5 py-2.5 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
                  />
                  <span className="text-[10px] text-slate-500 mt-1 block">
                    Immediate HTML diagnostic alerts with root-cause violation details are dispatched here when documents fail contract checks.
                  </span>
                </div>

                <label className="flex items-center gap-3 bg-slate-950 border border-slate-800 rounded-xl p-3.5 cursor-pointer hover:border-slate-700 transition">
                  <input
                    type="checkbox"
                    checked={enableSheetsSync}
                    onChange={(e) => setEnableSheetsSync(e.target.checked)}
                    className="rounded border-slate-700 text-sky-600 focus:ring-sky-500"
                  />
                  <div className="text-xs">
                    <span className="font-bold text-white">Enable Real-Time Google Sheets Review Mirroring</span>
                    <span className="text-slate-400 block text-[11px]">Syncs approved extractions into client workbook tabs for CPA spreadsheet verification.</span>
                  </div>
                </label>
              </div>
            </div>
          )}

        </div>

        {/* Footer Navigation Actions */}
        <div className="px-6 py-4 bg-[#F8FAFC] border-t border-[#E2E8F0] flex items-center justify-between">
          <div>
            {currentStep > 1 && (
              <button
                type="button"
                onClick={handlePrevStep}
                className="flex items-center gap-1 text-xs font-semibold text-slate-700 hover:text-[#0F172A] px-3.5 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 border border-[#E2E8F0] transition cursor-pointer"
              >
                <ChevronLeft className="w-3.5 h-3.5" />
                <span>Back</span>
              </button>
            )}
          </div>

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => {
                syncDraft();
                setIsWizardOpen(false);
              }}
              className="text-xs font-semibold text-slate-500 hover:text-[#0F172A] px-3.5 py-2 rounded-xl transition cursor-pointer"
            >
              Save Draft &amp; Exit
            </button>

            {currentStep < 3 ? (
              <button
                type="button"
                onClick={handleNextStep}
                disabled={currentStep === 1 && !name.trim()}
                className="flex items-center gap-1.5 bg-[#0284C7] hover:bg-[#0EA5E9] disabled:opacity-50 text-white font-bold text-xs px-4 py-2 rounded-xl shadow-xs transition cursor-pointer"
              >
                <span>Continue</span>
                <ChevronRight className="w-3.5 h-3.5" />
              </button>
            ) : (
              <button
                type="button"
                onClick={handleLaunchClient}
                disabled={isSubmitting || !name.trim()}
                className="flex items-center gap-1.5 bg-[#059669] hover:bg-[#047857] disabled:opacity-50 text-white font-bold text-xs px-5 py-2.5 rounded-xl shadow-xs transition cursor-pointer"
              >
                {isSubmitting ? <RefreshCw className="w-4 h-4 animate-spin" /> : <CheckCircle2 className="w-4 h-4" />}
                <span>Create Client Organization</span>
              </button>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
