import React, { useState, useEffect, useCallback, useRef } from 'react';
import { useClient } from '../../../context/ClientContext';
import { useAutomation } from '../../../context/AutomationContext';
import {
  fetchClientConfig,
  saveClientConfig,
  getAccountingOAuthAuthorizeUrl,
  getAccountingOAuthStatus,
  disconnectAccountingOAuth,
  confirmZohoOrganization,
  fetchZohoOrganizations,
  confirmXeroTenant,
  fetchXeroTenants,
  fetchCustomerMappings,
  saveCustomerMapping,
  deleteCustomerMapping,
  autoDiscoverCustomerAliases,
  bulkSaveCustomerMappings,
  type DiscoveredAliasSuggestion,
  fetchClientCatalog,
  type CustomerMappingEntry,
  type AccountingOAuthStatusResponse,
  type ZohoOrganizationOption,
  fetchClientVendors,
  syncClientVendorsFromErp,
  upsertClientVendor,
  importClientVendorsCsv,
} from '../../../lib/api';
import { ACCOUNTING_PLATFORMS } from '../../../types/client';
import {
  Settings2,
  Cloud,
  Database,
  Sparkles,
  Key,
  Save,
  CheckCircle2,
  Users,
  Mail,
  MessageSquare,
  AlertTriangle,
  Trash2,
  ShieldCheck,
  Zap,
  ExternalLink,
  RefreshCw,
  Sliders,
  ChevronDown,
  Copy,
  Building2,
  Calendar,
  Clock,
  Download,
  Upload,
  Search,
  Edit3,
  X,
  Check,
} from 'lucide-react';
import { SubscriberAccountingAppsPanel } from '../settings/SubscriberAccountingAppsPanel';

export const ClientSettingsTab: React.FC = () => {
  const { currentClient, activeOrganization, deleteClient, refreshClients } = useClient();
  const { addLog, navigateToClientSubTab } = useAutomation();

  const [settingsScopeTab, setSettingsScopeTab] = useState<'client' | 'subscriber'>('client');
  const [isSavingConfig, setIsSavingConfig] = useState(false);
  const [configSaveSuccess, setConfigSaveSuccess] = useState(false);
  const [isDeletingOrg, setIsDeletingOrg] = useState(false);

  // 1-Click OAuth State
  const [oauthStatus, setOauthStatus] = useState<AccountingOAuthStatusResponse | null>(null);
  const [isLoadingOAuth, setIsLoadingOAuth] = useState(false);
  const [isConnectingOAuth, setIsConnectingOAuth] = useState(false);
  const [isSwitchingEntity, setIsSwitchingEntity] = useState(false);
  const [isRefreshingOrgs, setIsRefreshingOrgs] = useState(false);
  const [isAdvancedOAuthOpen, setIsAdvancedOAuthOpen] = useState(false);
  const [detectedRedirectUri, setDetectedRedirectUri] = useState<string>('https://autapi.service4gh.com/api/v1/oauth/zoho/callback');
  const [copiedRedirectUri, setCopiedRedirectUri] = useState(false);
  const [appClientId, setAppClientId] = useState<string>('');

  // Approved Vendor Master & Anti-Fraud State
  const [vendorsList, setVendorsList] = useState<any[]>([]);
  const [vendorSearch, setVendorSearch] = useState('');
  const [isSyncingVendors, setIsSyncingVendors] = useState(false);
  const [isImportingVendors, setIsImportingVendors] = useState(false);
  const [vendorMessage, setVendorMessage] = useState<string | null>(null);
  const [editingVendor, setEditingVendor] = useState<any | null>(null);
  const vendorCsvFileRef = useRef<HTMLInputElement>(null);

  const loadVendors = useCallback(async () => {
    if (!currentClient?.id) return;
    try {
      const res = await fetchClientVendors(currentClient.id);
      setVendorsList(res.vendors || []);
    } catch (e) {
      console.warn('Could not load vendors:', e);
    }
  }, [currentClient?.id]);

  useEffect(() => {
    loadVendors();
  }, [loadVendors]);

  const handleSyncVendors = async () => {
    if (!currentClient?.id) return;
    setIsSyncingVendors(true);
    setVendorMessage(null);
    try {
      const res = await syncClientVendorsFromErp(currentClient.id);
      await loadVendors();
      setVendorMessage(res.message || `Synced ${res.synced_count} vendors successfully.`);
    } catch (err: any) {
      setVendorMessage(`Sync error: ${err.message || 'ERP connection error'}`);
    } finally {
      setIsSyncingVendors(false);
    }
  };

  const handleImportVendorsCsv = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file || !currentClient?.id) return;
    setIsImportingVendors(true);
    setVendorMessage(null);
    try {
      const text = await file.text();
      const res = await importClientVendorsCsv(currentClient.id, text);
      await loadVendors();
      setVendorMessage(`Imported ${res.imported_count} vendors from CSV.`);
    } catch (err: any) {
      setVendorMessage(`CSV import failed: ${err.message}`);
    } finally {
      setIsImportingVendors(false);
      if (vendorCsvFileRef.current) vendorCsvFileRef.current.value = '';
    }
  };

  const handleSaveVendorBank = async () => {
    if (!editingVendor || !currentClient?.id) return;
    try {
      await upsertClientVendor(currentClient.id, {
        vendor_name: editingVendor.vendor_name,
        tin: editingVendor.tin,
        bank_name: editingVendor.bank_name,
        bank_account_number: editingVendor.bank_account_number,
        bank_branch: editingVendor.bank_branch,
        momo_number: editingVendor.momo_number,
      });
      await loadVendors();
      setEditingVendor(null);
      setVendorMessage(`Updated bank details for ${editingVendor.vendor_name}`);
    } catch (err: any) {
      alert(`Could not save vendor: ${err.message}`);
    }
  };

  const [clientConfig, setClientConfig] = useState({
    name: '',
    industry: '',
    icon: '🏢',
    status: 'dev',
    description: '',
    accounting_software: (currentClient.accounting_software || 'zoho_books') as string,
    source_type: 'google_drive',
    folder_id: '',
    source_email: '',
    zoho_org_id: '',
    zoho_contact_id: '',
    source_config: {} as any,
    custom_config: {} as any,
  });

  const activePlatform = (clientConfig.accounting_software || currentClient.accounting_software || 'zoho_books') as
    | 'zoho_books'
    | 'quickbooks_online'
    | 'xero'
    | 'wave'
    | 'sage_business_cloud';
  const platformMeta = ACCOUNTING_PLATFORMS.find((p) => p.id === activePlatform) || ACCOUNTING_PLATFORMS[0];

  const loadOAuthStatus = async () => {
    setIsLoadingOAuth(true);
    try {
      const res = await getAccountingOAuthStatus(activePlatform, currentClient.id);
      setOauthStatus(res);
    } catch (err) {
      console.warn(`Could not load ${activePlatform} OAuth status:`, err);
    } finally {
      setIsLoadingOAuth(false);
    }
  };

  const loadConfig = async () => {
    try {
      const cfg = await fetchClientConfig(currentClient.id);
      setClientConfig({
        name: cfg.name || currentClient.name,
        industry: cfg.industry || currentClient.industry,
        icon: cfg.icon || currentClient.icon || '🏢',
        status: cfg.status || currentClient.status,
        description: cfg.description || currentClient.desc || '',
        accounting_software: cfg.accounting_software || currentClient.accounting_software || 'zoho_books',
        source_type: cfg.source_type || 'google_drive',
        folder_id: cfg.folder_id || '',
        source_email: cfg.source_email || `${currentClient.id}@inbound.service4gh.com`,
        zoho_org_id: cfg.zoho_org_id || '',
        zoho_contact_id: cfg.zoho_contact_id || '',
        source_config: cfg.source_config || {},
        custom_config: cfg.custom_config || {},
      });
    } catch (err: any) {
      console.warn('Could not load client config:', err);
    }
  };

  useEffect(() => {
    loadConfig();
    loadOAuthStatus();

    // Prefetch authorize URL details to display exact redirect URI to the user
    const prefetchOAuthDetails = async () => {
      try {
        const data = await getAccountingOAuthAuthorizeUrl(activePlatform, currentClient.id);
        if (data.redirect_uri) setDetectedRedirectUri(data.redirect_uri);
        if (data.app_client_id) setAppClientId(data.app_client_id);
      } catch {
        // Silently use defaults
      }
    };
    prefetchOAuthDetails();
  }, [currentClient.id, activePlatform]);

  // Customer Mapping Registry State (First Line of Defence)
  const [customerMappings, setCustomerMappings] = useState<Record<string, CustomerMappingEntry>>({});
  const [activeContacts, setActiveContacts] = useState<Array<{ contact_id: string; contact_name: string; company_name?: string }>>([]);
  const [isLoadingMappings, setIsLoadingMappings] = useState<boolean>(false);
  const [isSavingMapping, setIsSavingMapping] = useState<boolean>(false);
  const [newAlias, setNewAlias] = useState<string>('');
  const [selectedContactId, setSelectedContactId] = useState<string>('');
  const [isManualInput, setIsManualInput] = useState<boolean>(false);
  const [manualContactName, setManualContactName] = useState<string>('');
  const [mappingFeedback, setMappingFeedback] = useState<string | null>(null);
  const [zohoDiagInfo, setZohoDiagInfo] = useState<{
    zoho_connected?: boolean;
    zoho_org_id?: string;
    zoho_org_name?: string;
    error_hint?: string | null;
  }>({});
  const [isDiscoveringAliases, setIsDiscoveringAliases] = useState<boolean>(false);
  const [discoveredAliases, setDiscoveredAliases] = useState<DiscoveredAliasSuggestion[]>([]);
  const [selectedDiscoveredAliases, setSelectedDiscoveredAliases] = useState<Record<string, boolean>>({});
  const [isBulkSavingAliases, setIsBulkSavingAliases] = useState<boolean>(false);

  const handleAutoDiscoverAliases = async () => {
    if (!currentClient?.id) return;
    setIsDiscoveringAliases(true);
    setMappingFeedback(null);
    try {
      const res = await autoDiscoverCustomerAliases(currentClient.id);
      setDiscoveredAliases(res.suggestions || []);
      const selMap: Record<string, boolean> = {};
      (res.suggestions || []).forEach((s) => {
        selMap[s.alias] = true;
      });
      setSelectedDiscoveredAliases(selMap);
      if ((res.suggestions || []).length === 0) {
        setMappingFeedback('No new driver shorthands discovered. All common abbreviations are already registered.');
      }
    } catch (err: any) {
      setMappingFeedback(`Error discovering driver shorthands: ${err.message || err}`);
    } finally {
      setIsDiscoveringAliases(false);
    }
  };

  const handleAcceptSelectedDiscovered = async () => {
    if (!currentClient?.id) return;
    const toSave = discoveredAliases.filter((s) => selectedDiscoveredAliases[s.alias]);
    if (!toSave.length) return;
    setIsBulkSavingAliases(true);
    try {
      const payload = toSave.map((s) => ({
        alias: s.alias,
        zoho_contact_id: s.zoho_contact_id,
        name: s.official_name,
        currency_code: 'GHS',
      }));
      const res = await bulkSaveCustomerMappings(currentClient.id, payload);
      setMappingFeedback(res.message);
      setDiscoveredAliases([]);
      await loadMappings();
    } catch (err: any) {
      setMappingFeedback(`Error saving discovered aliases: ${err.message || err}`);
    } finally {
      setIsBulkSavingAliases(false);
    }
  };

  const loadMappings = async () => {
    if (!currentClient?.id) return;
    setIsLoadingMappings(true);
    try {
      const res = await fetchCustomerMappings(currentClient.id);
      setCustomerMappings(res.mappings || {});
      const contacts = (res.active_contacts || []).filter(
        (c: any) => c.contact_id && !String(c.contact_id).startsWith('cnt_mock_')
      );
      setActiveContacts(contacts);
      setZohoDiagInfo({
        zoho_connected: res.zoho_connected,
        zoho_org_id: res.zoho_org_id,
        zoho_org_name: res.zoho_org_name,
        error_hint: res.error_hint,
      });
    } catch (err) {
      console.warn('Could not load customer mappings:', err);
    } finally {
      setIsLoadingMappings(false);
    }
  };

  useEffect(() => {
    loadMappings();
  }, [currentClient.id]);

  const handleAddCustomerMapping = async (e: React.FormEvent) => {
    e.preventDefault();
    const alias = newAlias.trim();
    if (!alias) return;
    const effectiveContactId = isManualInput || activeContacts.length === 0
      ? (manualContactName.trim() || alias)
      : selectedContactId;
    if (!effectiveContactId) return;

    setIsSavingMapping(true);
    setMappingFeedback(null);
    try {
      const targetContact = activeContacts.find((c) => c.contact_id === effectiveContactId);
      const contactName = targetContact?.contact_name || manualContactName.trim() || alias;
      const res = await saveCustomerMapping(currentClient.id, {
        alias: alias,
        zoho_contact_id: targetContact?.contact_id || effectiveContactId,
        name: contactName,
      });
      setCustomerMappings((prev) => ({
        ...prev,
        [res.alias]: res.mapping,
      }));
      setNewAlias('');
      setSelectedContactId('');
      setManualContactName('');
      setMappingFeedback(`Saved mapping: ${res.alias} -> ${res.mapping.name} (${res.retroactive_staged_updated} pending slips updated)`);
      await refreshClients();
      setTimeout(() => setMappingFeedback(null), 4000);
    } catch (err: any) {
      setMappingFeedback(`Failed to save mapping: ${err.message || err}`);
    } finally {
      setIsSavingMapping(false);
    }
  };

  const handleDeleteCustomerMapping = async (alias: string) => {
    try {
      await deleteCustomerMapping(currentClient.id, alias);
      setCustomerMappings((prev) => {
        const next = { ...prev };
        delete next[alias];
        return next;
      });
      await refreshClients();
    } catch (err: any) {
      console.warn('Could not delete customer mapping:', err);
    }
  };

  // Listen for popup success message across platforms
  useEffect(() => {
    const handleMessage = (event: MessageEvent) => {
      if (
        event.data?.type === 'ZOHO_OAUTH_SUCCESS' ||
        event.data?.type === 'QUICKBOOKS_OAUTH_SUCCESS' ||
        event.data?.type === 'XERO_OAUTH_SUCCESS'
      ) {
        addLog('success', `🎉 1-Click OAuth Connected: ${event.data.orgName} (${event.data.orgId})`);
        if (event.data.availableOrgs) {
          setOauthStatus((prev) =>
            prev
              ? {
                  ...prev,
                  is_connected: true,
                  org_id: event.data.orgId,
                  org_name: event.data.orgName,
                  available_orgs: event.data.availableOrgs,
                }
              : null
          );
        }
        loadOAuthStatus();
        loadConfig();
      }
    };
    window.addEventListener('message', handleMessage);
    return () => window.removeEventListener('message', handleMessage);
  }, [currentClient.id, activePlatform]);

  const handleLaunchOAuth = async () => {
    setIsConnectingOAuth(true);
    try {
      addLog('info', `[OAUTH] Requesting 1-Click ${platformMeta.name} authorization URL for ${currentClient.name}...`);
      const { authorize_url, redirect_uri } = await getAccountingOAuthAuthorizeUrl(
        activePlatform,
        currentClient.id,
        detectedRedirectUri
      );
      if (redirect_uri) setDetectedRedirectUri(redirect_uri);
      
      const width = 640;
      const height = 750;
      const left = window.screen.width / 2 - width / 2;
      const top = window.screen.height / 2 - height / 2;

      window.open(
        authorize_url,
        `${activePlatform}_oauth_window`,
        `width=${width},height=${height},top=${top},left=${left},scrollbars=yes,status=no,toolbar=no`
      );
    } catch (err: any) {
      addLog('error', `Failed to initiate ${platformMeta.name} OAuth: ${err.message}`);
      alert(`Could not launch OAuth: ${err.message}`);
    } finally {
      setIsConnectingOAuth(false);
    }
  };

  const handleDisconnectOAuth = async () => {
    if (!confirm(`Are you sure you want to disconnect ${platformMeta.name} for ${currentClient.name}?`)) {
      return;
    }
    try {
      await disconnectAccountingOAuth(activePlatform, currentClient.id);
      addLog('info', `Disconnected ${platformMeta.name} integration for ${currentClient.name}.`);
      await loadOAuthStatus();
      await loadConfig();
    } catch (err: any) {
      addLog('error', `Disconnect failed: ${err.message}`);
    }
  };

  const handleSwitchEntity = async (newOrgId: string) => {
    const selectedOrg = oauthStatus?.available_orgs?.find((o) => o.org_id === newOrgId);
    setIsSwitchingEntity(true);
    try {
      if (activePlatform === 'xero') {
        await confirmXeroTenant({
          client_id: currentClient.id,
          tenant_id: newOrgId,
          tenant_name: selectedOrg?.name,
          available_tenants: oauthStatus?.available_orgs,
        });
      } else {
        await confirmZohoOrganization({
          client_id: currentClient.id,
          org_id: newOrgId,
          org_name: selectedOrg?.name,
          available_orgs: oauthStatus?.available_orgs,
        });
      }
      addLog('success', `Switched active ${platformMeta.name} entity to "${selectedOrg?.name || newOrgId}" (ID: ${newOrgId})`);
      await loadOAuthStatus();
      await loadConfig();
    } catch (err: any) {
      addLog('error', `Failed to switch ${platformMeta.name} entity: ${err.message}`);
      alert(`Could not switch entity: ${err.message}`);
    } finally {
      setIsSwitchingEntity(false);
    }
  };

  const handleRefreshOrgs = async () => {
    setIsRefreshingOrgs(true);
    try {
      let orgs: ZohoOrganizationOption[] = [];
      if (activePlatform === 'xero') {
        const data = await fetchXeroTenants(currentClient.id);
        orgs = data.organizations || [];
      } else {
        const data = await fetchZohoOrganizations(currentClient.id);
        orgs = data.organizations || [];
      }
      if (orgs.length > 0) {
        setOauthStatus((prev) => (prev ? { ...prev, available_orgs: orgs } : null));
        addLog('info', `Discovered ${orgs.length} ${platformMeta.name} organization entities.`);
      } else {
        addLog('info', `No additional ${platformMeta.name} organizations found.`);
      }
    } catch (err: any) {
      addLog('error', `Could not fetch ${platformMeta.name} organizations: ${err.message}`);
    } finally {
      setIsRefreshingOrgs(false);
    }
  };

  const handleSaveConfig = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSavingConfig(true);
    setConfigSaveSuccess(false);

    try {
      await saveClientConfig(currentClient.id, clientConfig);
      await refreshClients();
      setConfigSaveSuccess(true);
      addLog('success', `Saved dedicated settings for ${clientConfig.name} (${currentClient.id}).`);
      setTimeout(() => setConfigSaveSuccess(false), 3500);
    } catch (err: any) {
      addLog('error', `Failed saving client configuration: ${err.message}`);
    } finally {
      setIsSavingConfig(false);
    }
  };

  const handleDeleteOrganisation = async () => {
    const pipeCount = (currentClient.pipelines || []).length;
    if (pipeCount > 0) {
      alert(`Cannot delete organisation "${currentClient.name}" because it contains ${pipeCount} active pipeline stream(s). Delete all streams first.`);
      return;
    }

    const confirmation = prompt(`⚠️ DANGER: You are about to permanently delete organisation "${currentClient.name}".\n\nTo confirm, please type "${currentClient.name}" below:`);
    if (confirmation !== currentClient.name) {
      if (confirmation !== null) alert('Confirmation name did not match. Deletion cancelled.');
      return;
    }

    setIsDeletingOrg(true);
    try {
      await deleteClient(currentClient.id);
      addLog('success', `🗑️ Deleted organisation "${currentClient.name}".`);
    } catch (err: any) {
      alert(`Deletion failed: ${err.message}`);
      addLog('error', `Failed to delete organisation: ${err.message}`);
    } finally {
      setIsDeletingOrg(false);
    }
  };

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      
      {/* Header Toolbar */}
      <div className="glass-panel rounded-2xl p-5 shadow-xl border border-slate-800 flex flex-col gap-4">
        <div className="flex flex-col md:flex-row md:items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2 flex-wrap">
              <Settings2 className="w-5 h-5 text-sky-400" />
              <h2 className="text-base font-bold text-white tracking-tight">
                Settings &amp; Accounting Integrations
              </h2>
              <span className="text-[10px] font-mono font-bold text-sky-400 bg-sky-950/80 border border-sky-500/30 px-2 py-0.5 rounded-full">
                {currentClient.name} ({currentClient.id})
              </span>
            </div>
            <p className="text-xs text-slate-400 mt-0.5">
              Manage Client Organization policies and Subscriber-level cloud accounting app connections.
            </p>
          </div>

          {configSaveSuccess && (
            <span className="text-xs text-emerald-400 font-semibold flex items-center gap-1.5 bg-emerald-950/80 border border-emerald-500/30 px-3 py-1.5 rounded-xl">
              <CheckCircle2 className="w-4 h-4" />
              Settings saved successfully
            </span>
          )}
        </div>

        {/* Top-Level Scope Tabs */}
        <div className="flex items-center gap-1.5 p-1 rounded-xl bg-slate-950/80 border border-slate-800 w-full sm:w-fit">
          <button
            type="button"
            onClick={() => setSettingsScopeTab('client')}
            className={`flex-1 sm:flex-none flex items-center justify-center gap-2 px-4 py-2 rounded-lg text-xs font-bold transition cursor-pointer ${
              settingsScopeTab === 'client'
                ? 'bg-sky-600 text-white shadow-sm'
                : 'text-slate-400 hover:text-white hover:bg-slate-800'
            }`}
          >
            <Sliders className="w-3.5 h-3.5" />
            <span>Client Organization Settings ({currentClient.name})</span>
          </button>
          <button
            type="button"
            onClick={() => setSettingsScopeTab('subscriber')}
            className={`flex-1 sm:flex-none flex items-center justify-center gap-2 px-4 py-2 rounded-lg text-xs font-bold transition cursor-pointer ${
              settingsScopeTab === 'subscriber'
                ? 'bg-emerald-600 text-white shadow-sm'
                : 'text-slate-400 hover:text-white hover:bg-slate-800'
            }`}
          >
            <Building2 className="w-3.5 h-3.5" />
            <span>Subscriber Accounting Apps ({activeOrganization?.name || 'Subscriber Organization'})</span>
          </button>
        </div>
      </div>

      {/* TAB 2: Subscriber-Level Multi-Platform Accounting Apps Hub */}
      {settingsScopeTab === 'subscriber' && (
        <SubscriberAccountingAppsPanel
          organizationId={activeOrganization?.id || currentClient.organization_id || 'service_4_limited'}
          organizationName={activeOrganization?.name || 'Subscriber Organization'}
          anchorClientId={currentClient.id}
          addLog={addLog}
        />
      )}

      {/* TAB 1: Client Organization Settings */}
      {settingsScopeTab === 'client' && (
        <>
          {/* Compact Info Banner: Ingestion Channels moved to Agent Level */}
          <div className="glass-panel rounded-xl px-4 py-3 border border-sky-500/25 bg-sky-950/20 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="flex items-center gap-2.5 text-xs text-slate-300">
              <Cloud className="w-4 h-4 text-sky-400 shrink-0" />
              <span>
                <strong className="text-white">Agent-Level Ingestion Channels:</strong> Email, Telegram, Google Drive, OneDrive, and Bank Feed ingestion channels are configured individually per active Agent.
              </span>
            </div>
            <button
              type="button"
              onClick={() => navigateToClientSubTab('pipelines')}
              className="px-3 py-1.5 rounded-lg bg-sky-600 hover:bg-sky-500 text-white text-xs font-bold transition cursor-pointer shrink-0 flex items-center gap-1.5"
            >
              <span>Configure Channels in Agents Tab</span>
              <ExternalLink className="w-3 h-3" />
            </button>
          </div>

      {/* Configuration Form */}
      <form onSubmit={handleSaveConfig} className="glass-panel rounded-2xl p-6 shadow-xl border border-slate-800 space-y-6">
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          
          {/* Card 1: Assigned Accounting Platform & Entity */}
          <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-4 space-y-4">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2 text-emerald-400 text-xs font-bold uppercase tracking-wider">
                <Database className="w-4 h-4" />
                <span>1. Assigned Accounting Platform</span>
              </div>
              {oauthStatus?.is_connected ? (
                <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-emerald-950 border border-emerald-500/40 text-emerald-300">
                  <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 animate-pulse" />
                  <span>Connected</span>
                </span>
              ) : (
                <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full text-[10px] font-bold bg-slate-900 border border-slate-700 text-slate-400">
                  <span className="w-1.5 h-1.5 rounded-full bg-slate-500" />
                  <span>Not Connected</span>
                </span>
              )}
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-slate-400 mb-1">
                Target Cloud Accounting Software for {currentClient.name}
              </label>
              <select
                value={activePlatform}
                onChange={(e) =>
                  setClientConfig({
                    ...clientConfig,
                    accounting_software: e.target.value,
                  })
                }
                className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500 cursor-pointer"
              >
                <option value="zoho_books">Zoho Books</option>
                <option value="quickbooks_online">QuickBooks Online</option>
                <option value="xero">Xero</option>
                <option value="wave">Wave Accounting</option>
                <option value="sage_business_cloud">Sage Accounting</option>
              </select>
              <button
                type="button"
                onClick={() => setSettingsScopeTab('subscriber')}
                className="mt-1.5 text-[11px] font-semibold text-emerald-400 hover:text-emerald-300 underline cursor-pointer"
              >
                + Connect another accounting app in Subscriber Accounting Apps
              </button>
            </div>

            {/* 1-Click OAuth Connection Card */}
            <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-3.5 space-y-3">
              {oauthStatus?.is_connected ? (
                <div className="space-y-3">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="text-xs font-bold text-white flex items-center gap-1.5">
                        <span>{platformMeta.icon || '🟢'}</span>
                        <span>{oauthStatus.org_name || currentClient.name}</span>
                      </p>
                      <p className="text-[10px] font-mono text-sky-400 mt-0.5">
                        ID: {oauthStatus.org_id || clientConfig.zoho_org_id || 'Auto-Detected'}
                      </p>
                      {oauthStatus.connected_at && (
                        <p className="text-[10px] text-slate-500 mt-0.5">
                          Authorized: {new Date(oauthStatus.connected_at).toLocaleDateString()}
                        </p>
                      )}
                    </div>

                    <div className="flex items-center gap-1.5">
                      <button
                        type="button"
                        onClick={handleLaunchOAuth}
                        disabled={isConnectingOAuth}
                        className="px-2.5 py-1 text-[11px] font-semibold bg-slate-800 hover:bg-slate-750 text-slate-200 rounded-lg border border-slate-700 transition cursor-pointer flex items-center gap-1"
                        title={`Re-authenticate with ${platformMeta.name}`}
                      >
                        <RefreshCw className={`w-3 h-3 ${isConnectingOAuth ? 'animate-spin' : ''}`} />
                        <span>Re-auth</span>
                      </button>
                      <button
                        type="button"
                        onClick={handleDisconnectOAuth}
                        className="px-2.5 py-1 text-[11px] font-semibold bg-rose-950/60 hover:bg-rose-900/80 text-rose-300 rounded-lg border border-rose-500/30 transition cursor-pointer"
                      >
                        Disconnect
                      </button>
                    </div>
                  </div>

                  {/* Multi-Entity Organization Switcher (Zoho Books & Xero) */}
                  {(activePlatform === 'zoho_books' || activePlatform === 'xero') && (
                    <div className="pt-2.5 border-t border-slate-800/80 space-y-1.5">
                      <div className="flex items-center justify-between text-[11px]">
                        <span className="font-semibold text-slate-300 flex items-center gap-1.5">
                          <Building2 className="w-3.5 h-3.5 text-sky-400" />
                          <span>Active {platformMeta.name} Entity:</span>
                          {(oauthStatus.available_orgs?.length || 0) > 1 && (
                            <span className="text-[10px] font-bold text-sky-400 bg-sky-950/80 border border-sky-500/30 px-1.5 py-0.2 rounded-full">
                              {oauthStatus.available_orgs?.length} entities
                            </span>
                          )}
                        </span>
                        <button
                          type="button"
                          onClick={handleRefreshOrgs}
                          disabled={isRefreshingOrgs}
                          className="text-[10px] text-slate-400 hover:text-sky-300 flex items-center gap-1 transition cursor-pointer disabled:opacity-50"
                          title={`Refresh discovered entities from ${platformMeta.name} API`}
                        >
                          <RefreshCw className={`w-2.5 h-2.5 ${isRefreshingOrgs ? 'animate-spin' : ''}`} />
                          <span>{isRefreshingOrgs ? 'Refreshing...' : 'Refresh List'}</span>
                        </button>
                      </div>

                      {oauthStatus.available_orgs && oauthStatus.available_orgs.length > 1 ? (
                        <div className="space-y-1">
                          <select
                            value={oauthStatus.org_id || clientConfig.zoho_org_id || ''}
                            onChange={(e) => handleSwitchEntity(e.target.value)}
                            disabled={isSwitchingEntity}
                            className="w-full bg-slate-950 border border-slate-700 hover:border-sky-500/50 focus:border-sky-500 rounded-lg px-2.5 py-1.5 text-xs text-white focus:outline-none transition cursor-pointer"
                          >
                            {oauthStatus.available_orgs.map((org) => (
                              <option key={org.org_id} value={org.org_id}>
                                {org.name} (ID: {org.org_id}){org.is_default ? ' ★ Default' : ''}{org.currency ? ` • ${org.currency}` : ''}
                              </option>
                            ))}
                          </select>
                          <p className="text-[10px] text-slate-400">
                            {isSwitchingEntity ? 'Switching entity...' : `Selected entity will be used for all automated chart of accounts, bills, and payment syncs in ${platformMeta.name}.`}
                          </p>
                        </div>
                      ) : (
                        <div className="flex items-center justify-between text-xs bg-slate-950/60 border border-slate-800 px-2.5 py-1.5 rounded-lg">
                          <span className="text-slate-300 font-medium">
                            {oauthStatus.org_name || currentClient.name}
                          </span>
                          <span className="text-[10px] font-mono text-emerald-400 bg-emerald-950/50 border border-emerald-500/30 px-2 py-0.5 rounded">
                            ID: {oauthStatus.org_id || clientConfig.zoho_org_id}
                          </span>
                        </div>
                      )}
                    </div>
                  )}

                  {/* QuickBooks Online note */}
                  {activePlatform === 'quickbooks_online' && (
                    <div className="pt-2 border-t border-slate-800/80 text-[11px] text-slate-400 flex items-center justify-between">
                      <div>
                        <span>Connected Company: </span>
                        <strong className="text-white">{oauthStatus.org_name || currentClient.name}</strong>
                        <span className="font-mono text-sky-400 ml-1.5">(Realm ID: {oauthStatus.org_id})</span>
                      </div>
                      <span className="text-[10px] text-slate-500 italic">
                        Intuit company chosen at consent screen
                      </span>
                    </div>
                  )}
                </div>
              ) : (
                <div className="space-y-2.5">
                  <p className="text-xs text-slate-300">
                    Connect {currentClient.name} to their {platformMeta.name} account. You can also connect multiple accounting platforms at once in Subscriber Accounting Apps.
                  </p>
                  
                  <button
                    type="button"
                    onClick={handleLaunchOAuth}
                    disabled={isConnectingOAuth}
                    className="w-full flex items-center justify-center gap-2 bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 text-white text-xs font-bold py-2.5 px-4 rounded-xl shadow-lg shadow-emerald-600/25 transition cursor-pointer disabled:opacity-50"
                  >
                    <Zap className={`w-4 h-4 text-emerald-200 ${isConnectingOAuth ? 'animate-bounce' : ''}`} />
                    <span>{isConnectingOAuth ? `Launching ${platformMeta.name} Consent...` : `Connect with ${platformMeta.name}`}</span>
                    <ExternalLink className="w-3.5 h-3.5 opacity-70" />
                  </button>

                  {activePlatform === 'zoho_books' && (
                  <div className="bg-slate-950/70 border border-slate-800 rounded-lg p-3 space-y-2 mt-2">
                    <div className="flex items-center justify-between">
                      <span className="text-[11px] font-semibold text-slate-300">Authorized Redirect URI:</span>
                      <button
                        type="button"
                        onClick={() => {
                          navigator.clipboard.writeText(detectedRedirectUri);
                          setCopiedRedirectUri(true);
                          setTimeout(() => setCopiedRedirectUri(false), 2000);
                        }}
                        className="flex items-center gap-1 text-[10px] text-sky-400 hover:text-sky-300 font-medium px-2 py-0.5 rounded bg-sky-950/50 border border-sky-800/40 hover:bg-sky-900/50 transition cursor-pointer"
                      >
                        <Copy className="w-3 h-3" />
                        <span>{copiedRedirectUri ? 'Copied!' : 'Copy URI'}</span>
                      </button>
                    </div>
                    <div className="flex items-center gap-2">
                      <input
                        type="text"
                        value={detectedRedirectUri}
                        onChange={(e) => setDetectedRedirectUri(e.target.value)}
                        className="flex-1 bg-slate-900 border border-slate-700 focus:border-sky-500 rounded px-2.5 py-1.5 font-mono text-[11px] text-emerald-400 focus:outline-none"
                        placeholder="https://autapi.service4gh.com/api/v1/oauth/zoho/callback"
                      />
                    </div>
                    <p className="text-[10px] text-slate-400 leading-relaxed">
                      Ensure this exact URL is added to <span className="text-white font-medium">Authorized Redirect URIs</span> in the <a href="https://api-console.zoho.com" target="_blank" rel="noreferrer" className="text-sky-400 underline hover:text-sky-300 font-medium">Zoho API Console</a>{appClientId ? ` (Client ID: ${appClientId})` : ''}.
                    </p>
                  </div>
                  )}
                </div>
              )}
            </div>

            {/* Collapsible Advanced Manual App Keys */}
            <div className="pt-2 border-t border-slate-800">
              <button
                type="button"
                onClick={() => setIsAdvancedOAuthOpen(!isAdvancedOAuthOpen)}
                className="flex items-center justify-between w-full text-[11px] font-bold text-slate-400 hover:text-slate-200 py-1 transition cursor-pointer"
              >
                <div className="flex items-center gap-1.5">
                  <Sliders className="w-3.5 h-3.5 text-sky-400" />
                  <span>Advanced Manual Keys (Optional Override)</span>
                </div>
                <ChevronDown className={`w-3.5 h-3.5 transition-transform ${isAdvancedOAuthOpen ? 'rotate-180' : ''}`} />
              </button>

              {isAdvancedOAuthOpen && (
                <div className="space-y-2 mt-2 pt-2 border-t border-slate-850 animate-in fade-in duration-150">
                  <p className="text-[10px] text-slate-500">
                    Use only if you wish to override the S4 master app with a custom Self-Client developer app.
                  </p>
                  <input
                    type="text"
                    placeholder="Custom OAuth Client ID"
                    value={clientConfig.custom_config?.zoho_client_id || ''}
                    onChange={(e) =>
                      setClientConfig({
                        ...clientConfig,
                        custom_config: { ...clientConfig.custom_config, zoho_client_id: e.target.value },
                      })
                    }
                    className="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-sky-500"
                  />
                  <input
                    type="password"
                    placeholder="Custom OAuth Client Secret"
                    value={clientConfig.custom_config?.zoho_client_secret || ''}
                    onChange={(e) =>
                      setClientConfig({
                        ...clientConfig,
                        custom_config: { ...clientConfig.custom_config, zoho_client_secret: e.target.value },
                      })
                    }
                    className="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-sky-500"
                  />
                  <input
                    type="password"
                    placeholder="Custom OAuth Refresh Token"
                    value={clientConfig.custom_config?.zoho_refresh_token || ''}
                    onChange={(e) =>
                      setClientConfig({
                        ...clientConfig,
                        custom_config: { ...clientConfig.custom_config, zoho_refresh_token: e.target.value },
                      })
                    }
                    className="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-sky-500"
                  />
                  <input
                    type="text"
                    placeholder="Custom Organization ID"
                    value={clientConfig.zoho_org_id || ''}
                    onChange={(e) => setClientConfig({ ...clientConfig, zoho_org_id: e.target.value })}
                    className="w-full bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-sky-500"
                  />
                </div>
              )}
            </div>
          </div>

          {/* Card 2: Client Accounting & Invoicing Policies */}
          <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-4 space-y-4">
            <div className="space-y-1">
              <div className="flex items-center justify-between gap-2 flex-wrap">
                <div className="flex items-center gap-2 text-sky-400 text-xs font-bold uppercase tracking-wider">
                  <Calendar className="w-4 h-4" />
                  <span>2. Client Accounting &amp; Invoicing Policies</span>
                </div>
              </div>
              <span className="inline-block text-[10px] font-bold px-2 py-0.5 rounded bg-sky-950 border border-sky-500/30 text-sky-300">
                Client Organization Policy | Adopted by AR, AP &amp; GL Agents
              </span>
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-slate-400 mb-1">
                Default General Ledger Account
              </label>
              <input
                type="text"
                placeholder="e.g. 60020 - Operating Expenses"
                value={clientConfig.custom_config?.default_account || ''}
                onChange={(e) =>
                  setClientConfig({
                    ...clientConfig,
                    custom_config: { ...clientConfig.custom_config, default_account: e.target.value },
                  })
                }
                className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-sky-500"
              />
              <p className="text-[10px] text-slate-500 mt-1">
                Watched and complied with by AP, AR, and GL agents when posting expenses or invoices without an explicit COA override.
              </p>
            </div>

            <div className="pt-2 border-t border-slate-800">
              <label className="flex items-start gap-2.5 cursor-pointer select-none">
                <input
                  type="checkbox"
                  checked={Boolean(clientConfig.custom_config?.include_line_item_description)}
                  onChange={(e) =>
                    setClientConfig({
                      ...clientConfig,
                      custom_config: {
                        ...clientConfig.custom_config,
                        include_line_item_description: e.target.checked,
                      },
                    })
                  }
                  className="mt-0.5 w-4 h-4 rounded border-slate-700 bg-slate-900 text-sky-500 focus:ring-sky-500 cursor-pointer"
                />
                <div>
                  <span className="text-xs font-semibold text-slate-200 block">
                    Include Line Item Descriptions on Invoices &amp; Bills
                  </span>
                  <span className="text-[11px] text-slate-400 block mt-0.5">
                    Adopted by AP, GL, and AR agents. Automatically injects operational line descriptions (pickups, deliveries, vendor item notes). When unchecked, line descriptions remain blank.
                  </span>
                </div>
              </label>
            </div>

            {/* Invoice Date and Payment Terms Rules */}
            <div className="pt-3 border-t border-slate-800 space-y-3">
              <div>
                <div className="flex items-center gap-1.5 text-xs font-bold text-slate-200">
                  <Clock className="w-3.5 h-3.5 text-sky-400" />
                  <span>Invoice Date &amp; Payment Terms Rules</span>
                </div>
                <p className="text-[11px] text-slate-400 mt-0.5">
                  Adopted by AR and AP agents for default issue dates, due date offsets, and invoice/bill terms notes.
                </p>
              </div>

              {/* Invoice Date Rule */}
              <div className="space-y-2">
                <label className="block text-[11px] font-semibold text-slate-400">
                  Default Invoice Date Rule
                </label>
                <select
                  value={
                    clientConfig.custom_config?.invoice_date_rule?.toUpperCase() === 'FIRST_DAY_FOLLOWING_MONTH'
                      ? 'FIRST_DAY_OF_NEXT_MONTH'
                      : (clientConfig.custom_config?.invoice_date_rule?.toUpperCase() || 'LAST_DAY_OF_MONTH')
                  }
                  onChange={(e) =>
                    setClientConfig({
                      ...clientConfig,
                      custom_config: {
                        ...clientConfig.custom_config,
                        invoice_date_rule: e.target.value as any,
                      },
                    })
                  }
                  className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-sky-500 cursor-pointer"
                >
                  <option value="LAST_DAY_OF_MONTH">Last day of billing month (Default, e.g. Aug 31)</option>
                  <option value="FIRST_DAY_OF_NEXT_MONTH">First day of following month (e.g. Sep 1)</option>
                  <option value="TODAY">Today (Date of invoice generation)</option>
                  <option value="FIXED_DAY">Fixed day of month (e.g. 15th)</option>
                </select>

                {(clientConfig.custom_config?.invoice_date_rule?.toUpperCase() === 'FIXED_DAY') && (
                  <div className="pl-3 border-l-2 border-sky-500/40 space-y-1">
                    <label className="block text-[10px] font-semibold text-slate-400">
                      Fixed Day of Month (1 - 31)
                    </label>
                    <input
                      type="number"
                      min={1}
                      max={31}
                      value={clientConfig.custom_config?.fixed_invoice_day ?? 1}
                      onChange={(e) =>
                        setClientConfig({
                          ...clientConfig,
                          custom_config: {
                            ...clientConfig.custom_config,
                            fixed_invoice_day: Math.min(Math.max(Number(e.target.value) || 1, 1), 31),
                          },
                        })
                      }
                      className="w-32 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-sky-500"
                    />
                  </div>
                )}
              </div>

              {/* Payment Terms / Due Date Rule */}
              <div className="space-y-2">
                <label className="block text-[11px] font-semibold text-slate-400">
                  Payment Terms / Due Date Rule
                </label>
                <select
                  value={
                    clientConfig.custom_config?.payment_terms_rule?.toUpperCase() === 'CUSTOM_OFFSET'
                      ? 'CUSTOM'
                      : (clientConfig.custom_config?.payment_terms_rule?.toUpperCase() || 'NET_14')
                  }
                  onChange={(e) =>
                    setClientConfig({
                      ...clientConfig,
                      custom_config: {
                        ...clientConfig.custom_config,
                        payment_terms_rule: e.target.value as any,
                      },
                    })
                  }
                  className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-sky-500 cursor-pointer"
                >
                  <option value="NET_0">Net 0 / Due on Receipt</option>
                  <option value="NET_7">Net 7 (7 days from invoice date)</option>
                  <option value="NET_14">Net 14 (Default, 14 days from invoice date)</option>
                  <option value="NET_30">Net 30 (30 days from invoice date)</option>
                  <option value="NET_60">Net 60 (60 days from invoice date)</option>
                  <option value="CUSTOM">Custom Day Offset</option>
                </select>

                {(clientConfig.custom_config?.payment_terms_rule?.toUpperCase() === 'CUSTOM' ||
                  clientConfig.custom_config?.payment_terms_rule?.toLowerCase() === 'custom_offset') && (
                  <div className="pl-3 border-l-2 border-sky-500/40 space-y-1">
                    <label className="block text-[10px] font-semibold text-slate-400">
                      Custom Due Days from Invoice Date
                    </label>
                    <input
                      type="number"
                      min={0}
                      max={365}
                      value={clientConfig.custom_config?.custom_due_days ?? 14}
                      onChange={(e) =>
                        setClientConfig({
                          ...clientConfig,
                          custom_config: {
                            ...clientConfig.custom_config,
                            custom_due_days: Math.max(Number(e.target.value) || 0, 0),
                          },
                        })
                      }
                      className="w-32 bg-slate-900 border border-slate-700 rounded-lg px-2.5 py-1.5 text-xs text-white font-mono focus:outline-none focus:border-sky-500"
                    />
                  </div>
                )}
              </div>

              {/* Custom Terms Note Textarea */}
              <div className="space-y-1">
                <label className="block text-[11px] font-semibold text-slate-400">
                  Custom Terms Note on Invoices
                </label>
                <textarea
                  rows={2}
                  placeholder="e.g. Payment due within 14 days of invoice date. Bank transfer to Account No: 1234567890."
                  value={clientConfig.custom_config?.custom_terms_note || ''}
                  onChange={(e) =>
                    setClientConfig({
                      ...clientConfig,
                      custom_config: {
                        ...clientConfig.custom_config,
                        custom_terms_note: e.target.value,
                      },
                    })
                  }
                  className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-sky-500"
                />
              </div>
            </div>
          </div>

          {/* Card 3: Client Extraction & Compliance Policy */}
          <div className="bg-slate-950/70 border border-slate-800 rounded-xl p-4 space-y-3">
            <div className="space-y-1">
              <div className="flex items-center gap-2 text-amber-400 text-xs font-bold uppercase tracking-wider">
                <Sparkles className="w-4 h-4" />
                <span>3. Client Extraction &amp; Compliance Policy</span>
              </div>
              <span className="inline-block text-[10px] font-bold px-2 py-0.5 rounded bg-amber-950 border border-amber-500/30 text-amber-300">
                Client Organization Policy | Adopted by All Agents
              </span>
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-slate-400 mb-1">Environment Status</label>
              <select
                value={clientConfig.status}
                onChange={(e) => setClientConfig({ ...clientConfig, status: e.target.value })}
                className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-amber-500"
              >
                <option value="live">Production Live (Auto Active)</option>
                <option value="dev">In Development / Staging</option>
                <option value="pending">Pending Client Onboarding</option>
              </select>
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-slate-400 mb-1">Discrepancy Tolerance (%)</label>
              <input
                type="number"
                step="0.5"
                value={clientConfig.custom_config?.discrepancy_tolerance_pct || 5.0}
                onChange={(e) =>
                  setClientConfig({
                    ...clientConfig,
                    custom_config: {
                      ...clientConfig.custom_config,
                      discrepancy_tolerance_pct: parseFloat(e.target.value) || 5.0,
                    },
                  })
                }
                className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-amber-500"
              />
            </div>

            <div>
              <label className="block text-[11px] font-semibold text-slate-400 mb-1">Custom Vision Prompt Notes</label>
              <textarea
                rows={3}
                placeholder="Special OCR instructions, handwritten notes rules..."
                value={clientConfig.custom_config?.prompt_notes || ''}
                onChange={(e) =>
                  setClientConfig({
                    ...clientConfig,
                    custom_config: { ...clientConfig.custom_config, prompt_notes: e.target.value },
                  })
                }
                className="w-full bg-slate-900 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-amber-500"
              />
            </div>

            {/* Deliberate Policy: Guarded Contact Auto-Provisioning */}
            <div className="pt-2 border-t border-slate-800">
              <label className="flex items-start gap-2.5 cursor-pointer">
                <input
                  type="checkbox"
                  checked={Boolean(clientConfig.custom_config?.auto_create_missing_contacts)}
                  onChange={(e) =>
                    setClientConfig({
                      ...clientConfig,
                      custom_config: {
                        ...clientConfig.custom_config,
                        auto_create_missing_contacts: e.target.checked,
                      },
                    })
                  }
                  className="mt-0.5 w-4 h-4 rounded border-slate-700 bg-slate-900 text-amber-500 focus:ring-amber-500 cursor-pointer"
                />
                <div>
                  <span className="text-xs font-semibold text-slate-200 block">
                    Auto-provision Missing Customers in {platformMeta.name} (Opt-in Policy)
                  </span>
                  <span className="text-[11px] text-slate-400 block mt-0.5">
                    When enabled, unmapped customer names on control slips will automatically spawn new customer contacts. Recommended: Keep unchecked to require explicit mapping in the Customer Registry.
                  </span>
                </div>
              </label>
            </div>
          </div>

        </div>

        {/* Form Footer */}
        <div className="flex items-center justify-end pt-4 border-t border-slate-800">
          <button
            type="submit"
            disabled={isSavingConfig}
            className="flex items-center gap-2 bg-gradient-to-r from-emerald-600 to-teal-600 hover:from-emerald-500 hover:to-teal-500 text-white text-xs font-bold px-6 py-2.5 rounded-xl shadow-lg shadow-emerald-600/30 transition cursor-pointer disabled:opacity-50"
          >
            <Save className="w-4 h-4" />
            <span>{isSavingConfig ? 'Saving Settings...' : 'Save Configuration'}</span>
          </button>
        </div>
      </form>

      {/* Customer Mapping Registry (First Line of Defence) */}
      <div className="glass-panel rounded-2xl p-6 shadow-xl border border-slate-800 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <Building2 className="w-5 h-5 text-emerald-400" />
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-base font-bold text-white tracking-tight">
                  Customer Mapping Registry (First Line of Defence)
                </h3>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-sky-950 border border-sky-500/30 text-sky-300">
                  Client Organization ({currentClient.name}) | AR Agents
                </span>
              </div>
              <p className="text-xs text-slate-400 mt-0.5">
                Scoped strictly to {currentClient.name} for Accounts Receivable (AR) agents. Map handwritten slip names, hotel abbreviations, and delivery destinations to official {platformMeta.name} Customer contacts.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={loadMappings}
            disabled={isLoadingMappings}
            className="flex items-center gap-1.5 text-xs text-slate-400 hover:text-white bg-slate-800 hover:bg-slate-700 px-3 py-1.5 rounded-lg border border-slate-700 transition cursor-pointer"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${isLoadingMappings ? 'animate-spin' : ''}`} />
            <span>Refresh Mappings</span>
          </button>
        </div>

        {mappingFeedback && (
          <div className="text-xs p-3 rounded-xl bg-slate-900 border border-emerald-500/40 text-emerald-300 flex items-center justify-between">
            <span>{mappingFeedback}</span>
            <button type="button" onClick={() => setMappingFeedback(null)} className="text-slate-400 hover:text-white">
              ✕
            </button>
          </div>
        )}

        {/* Live Zoho Connection Status Banner */}
        <div className="flex items-center justify-between text-xs px-3.5 py-2.5 rounded-xl border bg-slate-900/60 border-slate-800">
          <div className="flex items-center gap-2">
            <span className={`w-2 h-2 rounded-full ${zohoDiagInfo.zoho_connected && activeContacts.length > 0 ? 'bg-emerald-400 animate-pulse' : 'bg-amber-400'}`} />
            {zohoDiagInfo.zoho_connected ? (
              <span className="text-slate-300">
                <strong className="text-white">Live Zoho Books:</strong> Connected to {zohoDiagInfo.zoho_org_name || currentClient.name} (Org ID: <span className="font-mono text-sky-400">{zohoDiagInfo.zoho_org_id || clientConfig.zoho_org_id || '928550250'}</span>) &bull; <strong className="text-emerald-400">{activeContacts.length}</strong> official customer{activeContacts.length === 1 ? '' : 's'} loaded
              </span>
            ) : (
              <span className="text-amber-300">
                <strong>Zoho Books Status:</strong> {zohoDiagInfo.error_hint || 'Not connected to live Zoho Books. Connect in Section 2 to sync official customers.'}
              </span>
            )}
          </div>
          {!zohoDiagInfo.zoho_connected && (
            <button
              type="button"
              onClick={handleLaunchOAuth}
              className="text-[11px] font-bold text-sky-400 hover:text-sky-300 underline cursor-pointer"
            >
              Connect Zoho Books Now
            </button>
          )}
        </div>

        {/* Smart Driver Shorthand Auto-Discovery Card */}
        <div className="bg-gradient-to-r from-sky-950/40 via-indigo-950/30 to-slate-900/60 border border-sky-800/40 rounded-xl p-3.5 space-y-3">
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
            <div>
              <div className="flex items-center gap-2">
                <Sparkles className="w-4 h-4 text-sky-400" />
                <h4 className="text-xs font-bold text-white">Smart Driver Shorthand Auto-Discovery</h4>
              </div>
              <p className="text-[11px] text-slate-400 mt-0.5">
                Automatically pre-computes common driver abbreviations (e.g. "Gallery" to "Clifton homes - The Gallery", "Embassy" to "Clifton Homes - Embassy Gardens") from your active Zoho Customers.
              </p>
            </div>
            <button
              type="button"
              onClick={handleAutoDiscoverAliases}
              disabled={isDiscoveringAliases || !activeContacts.length}
              className="inline-flex items-center gap-1.5 bg-sky-600 hover:bg-sky-500 disabled:opacity-40 text-white text-xs font-bold px-3 py-1.5 rounded-lg shadow cursor-pointer shrink-0 transition"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isDiscoveringAliases ? 'animate-spin' : ''}`} />
              <span>{isDiscoveringAliases ? 'Analyzing Customers...' : 'Auto-Discover Shorthands'}</span>
            </button>
          </div>

          {/* Discovered Shorthands Preview Drawer */}
          {discoveredAliases.length > 0 && (
            <div className="bg-slate-950/80 border border-sky-900/60 rounded-xl p-3 space-y-2.5">
              <div className="flex items-center justify-between text-xs">
                <span className="font-semibold text-sky-300">
                  Found {discoveredAliases.length} Proposed Driver Shorthand{discoveredAliases.length === 1 ? '' : 's'}
                </span>
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={() => {
                      const allSelected = Object.values(selectedDiscoveredAliases).every(Boolean);
                      const next: Record<string, boolean> = {};
                      discoveredAliases.forEach((s) => {
                        next[s.alias] = !allSelected;
                      });
                      setSelectedDiscoveredAliases(next);
                    }}
                    className="text-[11px] text-slate-400 hover:text-white underline cursor-pointer"
                  >
                    Toggle All
                  </button>
                  <button
                    type="button"
                    onClick={handleAcceptSelectedDiscovered}
                    disabled={isBulkSavingAliases || !Object.values(selectedDiscoveredAliases).some(Boolean)}
                    className="bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-[11px] font-bold px-2.5 py-1 rounded-md shadow cursor-pointer transition"
                  >
                    {isBulkSavingAliases ? 'Saving...' : `Accept & Link (${Object.values(selectedDiscoveredAliases).filter(Boolean).length}) Shorthands`}
                  </button>
                </div>
              </div>

              <div className="max-h-52 overflow-y-auto space-y-1.5 pr-1">
                {discoveredAliases.map((item) => (
                  <label
                    key={item.alias}
                    className="flex items-center justify-between p-2 rounded-lg bg-slate-900/80 hover:bg-slate-900 border border-slate-800 text-xs cursor-pointer"
                  >
                    <div className="flex items-center gap-2.5">
                      <input
                        type="checkbox"
                        checked={!!selectedDiscoveredAliases[item.alias]}
                        onChange={(e) =>
                          setSelectedDiscoveredAliases((prev) => ({
                            ...prev,
                            [item.alias]: e.target.checked,
                          }))
                        }
                        className="rounded border-slate-700 bg-slate-950 text-sky-500 focus:ring-0"
                      />
                      <div>
                        <span className="font-bold text-white font-mono bg-sky-950/60 px-1.5 py-0.5 rounded border border-sky-800/40 text-[11px] mr-2">
                          "{item.alias}"
                        </span>
                        <span className="text-slate-300">&rarr; {item.official_name}</span>
                      </div>
                    </div>
                    <span className="text-[10px] text-slate-500">{item.source_rationale}</span>
                  </label>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Add New Alias Mapping Form */}
        <form onSubmit={handleAddCustomerMapping} className="bg-slate-900/80 border border-slate-800 rounded-xl p-4 space-y-3">
          <div className="flex items-center justify-between">
            <span className="text-xs font-bold text-slate-300 block">Add Customer Alias Mapping</span>
            <div className="flex items-center gap-2 text-[11px]">
              <span className="text-slate-400">
                {activeContacts.length > 0 ? (
                  <span className="text-emerald-400 font-medium">&bull; {activeContacts.length} Zoho Customer{activeContacts.length === 1 ? '' : 's'} Available</span>
                ) : (
                  <span className="text-amber-400 font-medium">No live contacts loaded</span>
                )}
              </span>
              <button
                type="button"
                onClick={() => setIsManualInput(!isManualInput)}
                className="text-emerald-400 hover:text-emerald-300 underline font-semibold cursor-pointer"
              >
                {isManualInput ? 'Select from dropdown' : 'Enter manually'}
              </button>
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-12 gap-3 items-end">
            <div className="sm:col-span-5">
              <label className="block text-[11px] font-semibold text-slate-400 mb-1">
                Slip / Property Alias Name
              </label>
              <input
                type="text"
                placeholder="e.g. Active 8 Shiashie or The Lennox"
                value={newAlias}
                onChange={(e) => setNewAlias(e.target.value)}
                className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500"
              />
            </div>
            <div className="sm:col-span-5">
              <label className="block text-[11px] font-semibold text-slate-400 mb-1">
                Official Zoho Books Customer {isManualInput ? '(Name or ID)' : ''}
              </label>
              {!isManualInput && activeContacts.length > 0 ? (
                <select
                  value={selectedContactId}
                  onChange={(e) => setSelectedContactId(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500"
                >
                  <option value="">Select official Zoho contact...</option>
                  {activeContacts.map((c) => (
                    <option key={c.contact_id} value={c.contact_id}>
                      {c.contact_name} {c.company_name ? `(${c.company_name})` : ''} - ID: {c.contact_id}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type="text"
                  placeholder="e.g. Clifton Homes - Embassy Gardens or Contact ID"
                  value={manualContactName}
                  onChange={(e) => setManualContactName(e.target.value)}
                  className="w-full bg-slate-950 border border-slate-700 rounded-lg px-3 py-2 text-xs text-white focus:outline-none focus:border-emerald-500"
                />
              )}
            </div>
            <div className="sm:col-span-2">
              <button
                type="submit"
                disabled={
                  isSavingMapping ||
                  !newAlias.trim() ||
                  (!isManualInput && activeContacts.length > 0 ? !selectedContactId : !manualContactName.trim())
                }
                className="w-full flex items-center justify-center gap-1.5 bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-bold py-2 px-3 rounded-lg shadow transition cursor-pointer disabled:opacity-50"
              >
                <Save className="w-3.5 h-3.5" />
                <span>{isSavingMapping ? 'Linking...' : 'Link'}</span>
              </button>
            </div>
          </div>
        </form>

        {/* Existing Customer Mappings Table */}
        <div className="border border-slate-800 rounded-xl overflow-hidden bg-slate-950/50">
          {Object.keys(customerMappings).length === 0 ? (
            <div className="p-6 text-center text-xs text-slate-500">
              No customer alias mappings registered yet. Add mappings above to eliminate unmatched customer warnings during invoicing.
            </div>
          ) : (
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-900/80 text-slate-400 uppercase text-[10px] tracking-wider border-b border-slate-800">
                <tr>
                  <th className="py-2.5 px-4 font-semibold">Slip / Property Alias</th>
                  <th className="py-2.5 px-4 font-semibold">Official Zoho Customer</th>
                  <th className="py-2.5 px-4 font-semibold">Zoho Contact ID</th>
                  <th className="py-2.5 px-4 font-semibold text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/60 font-mono">
                {Object.entries(customerMappings).map(([alias, map]) => (
                  <tr key={alias} className="hover:bg-slate-900/40 transition">
                    <td className="py-2.5 px-4 font-semibold text-white font-sans">{alias}</td>
                    <td className="py-2.5 px-4 text-emerald-400 font-sans">{map.name || alias}</td>
                    <td className="py-2.5 px-4 text-slate-400 text-[11px]">{map.zoho_contact_id}</td>
                    <td className="py-2.5 px-4 text-right">
                      <button
                        type="button"
                        onClick={() => handleDeleteCustomerMapping(alias)}
                        className="text-slate-500 hover:text-rose-400 transition cursor-pointer p-1"
                        title="Remove mapping"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </div>
      </div>

      {/* Approved Vendor Master & Anti-Fraud Registry (AP Anti-Fraud Shield) */}
      <div className="glass-panel rounded-2xl p-6 shadow-xl border border-slate-800 space-y-4">
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-emerald-500/20 border border-emerald-500/30 flex items-center justify-center text-emerald-400 shrink-0 mt-0.5">
              <ShieldCheck className="w-4 h-4" />
            </div>
            <div>
              <div className="flex items-center gap-2 flex-wrap">
                <h3 className="text-base font-bold text-white tracking-tight">
                  Approved Vendor Master &amp; Anti-Fraud Registry
                </h3>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-sky-950 border border-sky-500/30 text-sky-300">
                  Client Organization ({currentClient.name}) | AP Agents
                </span>
                <span className="text-[10px] font-bold px-2 py-0.5 rounded bg-emerald-950 border border-emerald-500/30 text-emerald-300">
                  AP Shield Active
                </span>
              </div>
              <p className="text-xs text-slate-400 mt-0.5 leading-relaxed">
                Scoped strictly to {currentClient.name} for Accounts Payable (AP) agents. Pulls verified vendors directly from {platformMeta.name} and protects against Business Email Compromise (BEC) payment diversion fraud.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 self-start sm:self-auto shrink-0 flex-wrap">
            <button
              onClick={handleSyncVendors}
              disabled={isSyncingVendors}
              className="px-3 py-1.5 bg-[#0284C7] hover:bg-[#0EA5E9] text-white rounded-xl text-xs font-semibold shadow-xs transition cursor-pointer flex items-center gap-1.5 disabled:opacity-50"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${isSyncingVendors ? 'animate-spin' : ''}`} />
              <span>{isSyncingVendors ? 'Syncing...' : 'Sync from Cloud ERP'}</span>
            </button>

            <a
              href={`/api/v1/clients/${currentClient.id}/vendors/template-csv`}
              download="vendor_master_template.csv"
              className="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 rounded-xl text-xs font-medium transition cursor-pointer flex items-center gap-1.5"
            >
              <Download className="w-3.5 h-3.5 text-slate-400" />
              <span>CSV Template</span>
            </a>

            <button
              onClick={() => vendorCsvFileRef.current?.click()}
              disabled={isImportingVendors}
              className="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-200 border border-slate-700 rounded-xl text-xs font-medium transition cursor-pointer flex items-center gap-1.5 disabled:opacity-50"
            >
              <Upload className="w-3.5 h-3.5 text-slate-400" />
              <span>{isImportingVendors ? 'Importing...' : 'Import CSV'}</span>
            </button>
            <input
              type="file"
              ref={vendorCsvFileRef}
              accept=".csv"
              onChange={handleImportVendorsCsv}
              className="hidden"
            />
          </div>
        </div>

        {vendorMessage && (
          <div className="p-3 rounded-xl bg-slate-900 border border-emerald-500/30 text-xs text-emerald-300 flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />
            <span>{vendorMessage}</span>
          </div>
        )}

        {/* Search & Filter */}
        <div className="flex items-center gap-3">
          <div className="relative flex-1">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              placeholder="Search vendors by name, TIN, or bank account..."
              value={vendorSearch}
              onChange={(e) => setVendorSearch(e.target.value)}
              className="w-full bg-slate-900 border border-slate-800 rounded-xl pl-9 pr-3 py-2 text-xs text-white placeholder-slate-500 focus:outline-none focus:border-emerald-500"
            />
          </div>
          <div className="text-[11px] text-slate-400 font-mono">
            {vendorsList.length} Vendor(s) | {vendorsList.filter((v: any) => v.bank_details_pending).length} Pending Bank Details
          </div>
        </div>

        {/* Vendors Table */}
        <div className="overflow-x-auto max-h-96 rounded-xl border border-slate-800">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900/80 text-slate-400 font-medium sticky top-0 border-b border-slate-800">
              <tr>
                <th className="px-4 py-2.5">Vendor Name</th>
                <th className="px-3 py-2.5">Tax TIN</th>
                <th className="px-3 py-2.5">Bank Name &amp; Account</th>
                <th className="px-3 py-2.5">MoMo Number</th>
                <th className="px-3 py-2.5">Anti-Fraud Status</th>
                <th className="px-3 py-2.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 bg-slate-950/40 text-slate-200">
              {vendorsList.filter((v: any) => {
                const q = vendorSearch.toLowerCase();
                return (
                  !q ||
                  (v.vendor_name || '').toLowerCase().includes(q) ||
                  (v.tin || '').toLowerCase().includes(q) ||
                  (v.bank_account_number || '').toLowerCase().includes(q)
                );
              }).map((vendor: any) => (
                <tr key={vendor.id || vendor.vendor_name} className="hover:bg-slate-900/50 transition">
                  <td className="px-4 py-2.5 font-medium text-white flex items-center gap-2">
                    <Building2 className="w-3.5 h-3.5 text-sky-400 shrink-0" />
                    <span>{vendor.vendor_name}</span>
                  </td>
                  <td className="px-3 py-2.5 font-mono text-[11px] text-slate-400">
                    {vendor.tin || 'Not Registered'}
                  </td>
                  <td className="px-3 py-2.5 font-mono text-[11px]">
                    {vendor.bank_account_number ? (
                      <span className="text-emerald-300">
                        {vendor.bank_name ? `${vendor.bank_name}: ` : ''}
                        {vendor.bank_account_number}
                      </span>
                    ) : (
                      <span className="text-amber-400 italic">No account recorded</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 font-mono text-[11px] text-slate-300">
                    {vendor.momo_number || '-'}
                  </td>
                  <td className="px-3 py-2.5">
                    {vendor.bank_details_pending ? (
                      <span className="px-2 py-0.5 rounded text-[10px] font-semibold bg-amber-950/70 border border-amber-500/40 text-amber-300">
                        Bank Details Pending
                      </span>
                    ) : (
                      <span className="px-2 py-0.5 rounded text-[10px] font-semibold bg-emerald-950/70 border border-emerald-500/40 text-emerald-300">
                        Verified Match
                      </span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-right">
                    <button
                      onClick={() => setEditingVendor(vendor)}
                      className="px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-sky-300 text-[11px] font-medium transition cursor-pointer flex items-center gap-1 ml-auto"
                    >
                      <Edit3 className="w-3 h-3" />
                      <span>Edit Bank</span>
                    </button>
                  </td>
                </tr>
              ))}
              {vendorsList.length === 0 && (
                <tr>
                  <td colSpan={6} className="text-center py-8 text-slate-500 text-xs">
                    No vendors found. Click &quot;Sync from Cloud ERP&quot; above to pull your active suppliers automatically.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>

        {/* Modal: Edit Vendor Bank Details */}
        {editingVendor && (
          <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-xs flex items-center justify-center p-4">
            <div className="bg-slate-900 border border-slate-700 rounded-2xl max-w-md w-full p-5 space-y-4 shadow-2xl">
              <div className="flex items-center justify-between border-b border-slate-800 pb-3">
                <div className="flex items-center gap-2">
                  <Building2 className="w-4 h-4 text-emerald-400" />
                  <h4 className="text-sm font-bold text-white">Edit Verified Bank Details</h4>
                </div>
                <button
                  onClick={() => setEditingVendor(null)}
                  className="text-slate-400 hover:text-white p-1 rounded-lg"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              <div className="space-y-3 text-xs">
                <div>
                  <label className="block text-[11px] font-medium text-slate-400 mb-1">
                    Vendor Display Name
                  </label>
                  <input
                    type="text"
                    disabled
                    value={editingVendor.vendor_name || ''}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-slate-400 font-medium"
                  />
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[11px] font-medium text-slate-300 mb-1">
                      Bank Name
                    </label>
                    <input
                      type="text"
                      placeholder="e.g. Ecobank Ghana"
                      value={editingVendor.bank_name || ''}
                      onChange={(e) => setEditingVendor({ ...editingVendor, bank_name: e.target.value })}
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-emerald-500"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-slate-300 mb-1">
                      Bank Branch
                    </label>
                    <input
                      type="text"
                      placeholder="e.g. Ring Road Branch"
                      value={editingVendor.bank_branch || ''}
                      onChange={(e) => setEditingVendor({ ...editingVendor, bank_branch: e.target.value })}
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-white focus:outline-none focus:border-emerald-500"
                    />
                  </div>
                </div>

                <div>
                  <label className="block text-[11px] font-medium text-slate-300 mb-1">
                    Bank Account Number *
                  </label>
                  <input
                    type="text"
                    placeholder="e.g. 1441001234567"
                    value={editingVendor.bank_account_number || ''}
                    onChange={(e) => setEditingVendor({ ...editingVendor, bank_account_number: e.target.value })}
                    className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-white font-mono focus:outline-none focus:border-emerald-500"
                  />
                  <span className="text-[10px] text-slate-500 mt-0.5 block">
                    Inbound bills forwarding to F-AP with differing bank accounts will be strictly blocked.
                  </span>
                </div>

                <div className="grid grid-cols-2 gap-2">
                  <div>
                    <label className="block text-[11px] font-medium text-slate-300 mb-1">
                      MoMo Number (Optional)
                    </label>
                    <input
                      type="text"
                      placeholder="e.g. 0244123456"
                      value={editingVendor.momo_number || ''}
                      onChange={(e) => setEditingVendor({ ...editingVendor, momo_number: e.target.value })}
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-white font-mono focus:outline-none focus:border-emerald-500"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-medium text-slate-300 mb-1">
                      Tax TIN
                    </label>
                    <input
                      type="text"
                      placeholder="e.g. C0001234567"
                      value={editingVendor.tin || ''}
                      onChange={(e) => setEditingVendor({ ...editingVendor, tin: e.target.value })}
                      className="w-full bg-slate-950 border border-slate-800 rounded-lg px-3 py-2 text-white font-mono focus:outline-none focus:border-emerald-500"
                    />
                  </div>
                </div>
              </div>

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-800">
                <button
                  type="button"
                  onClick={() => setEditingVendor(null)}
                  className="px-3 py-1.5 bg-slate-800 hover:bg-slate-700 text-slate-300 rounded-xl text-xs font-semibold cursor-pointer"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={handleSaveVendorBank}
                  className="px-4 py-1.5 bg-emerald-600 hover:bg-emerald-500 text-white rounded-xl text-xs font-semibold shadow-xs cursor-pointer flex items-center gap-1.5"
                >
                  <Save className="w-3.5 h-3.5" />
                  <span>Save Verified Details</span>
                </button>
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Stakeholders & Notification Routing */}
      <div className="glass-panel rounded-2xl p-6 shadow-xl border border-slate-800 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Users className="w-5 h-5 text-sky-400" />
            <h3 className="text-base font-bold text-white tracking-tight">
              Organization Stakeholders &amp; Notification Routing
            </h3>
          </div>
          <span className="text-[10px] font-mono font-bold text-slate-400 bg-slate-800 px-2.5 py-1 rounded-lg border border-slate-700">
            {(currentClient.team_members || []).length} Stakeholder(s)
          </span>
        </div>

        {(currentClient.team_members && currentClient.team_members.length > 0) ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {currentClient.team_members.map((member) => (
              <div key={member.id} className="bg-slate-950/70 border border-slate-800 rounded-xl p-4 space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-white flex items-center gap-1.5">
                    <span className="w-2 h-2 rounded-full bg-sky-400" />
                    {member.name}
                  </span>
                  <span className="text-[10px] font-mono font-bold px-2 py-0.5 rounded bg-sky-500/10 text-sky-300 border border-sky-500/30">
                    {member.role.replace('_', ' ')}
                  </span>
                </div>
                <div className="text-[11px] text-slate-400 space-y-0.5 font-mono">
                  <div className="flex items-center gap-1.5 text-slate-300">
                    <Mail className="w-3 h-3 text-slate-500" />
                    <span>{member.email}</span>
                  </div>
                  {member.phone && (
                    <div className="flex items-center gap-1.5 text-slate-400 text-[10px]">
                      <MessageSquare className="w-3 h-3 text-slate-500" />
                      <span>{member.phone}</span>
                    </div>
                  )}
                </div>
                <div className="flex flex-wrap gap-1 pt-1.5 border-t border-slate-800">
                  {member.notifications?.executive_digest && (
                    <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-emerald-950 text-emerald-300 border border-emerald-500/30">
                      📊 Executive Digest
                    </span>
                  )}
                  {member.notifications?.critical_anomalies && (
                    <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-amber-950 text-amber-300 border border-amber-500/30">
                      ⚠️ Anomaly Alerts
                    </span>
                  )}
                  {member.notifications?.staged_approvals && (
                    <span className="text-[9px] font-bold px-1.5 py-0.5 rounded bg-sky-950 text-sky-300 border border-sky-500/30">
                      ✍️ Sign-off Needed
                    </span>
                  )}
                </div>
              </div>
            ))}
          </div>
        ) : (
          <div className="bg-slate-950/40 border border-slate-800/60 rounded-xl p-4 text-xs text-slate-400">
            No specific team members mapped yet. Notifications route to default firm admin email.
          </div>
        )}
      </div>

      {/* Danger Zone: Organisation Deletion Guard */}
      <div className="bg-rose-950/20 border border-rose-500/30 rounded-2xl p-6 shadow-xl space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertTriangle className="w-5 h-5 text-rose-400" />
            <h3 className="text-base font-bold text-white tracking-tight">Organisation Danger Zone</h3>
          </div>
          <span className="text-[10px] font-mono font-bold text-rose-300 bg-rose-950 px-2.5 py-1 rounded-lg border border-rose-500/40">
            Integrity Guard
          </span>
        </div>

        <p className="text-xs text-slate-300 leading-relaxed">
          To protect accounting audit integrity, an organisation <strong>cannot be deleted</strong> as long as it has active ingestion pipelines.
        </p>

        {((currentClient.pipelines || []).length > 0) ? (
          <div className="bg-slate-950/80 border border-slate-800 rounded-xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="space-y-1">
              <span className="text-xs font-bold text-slate-200 flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-amber-400" />
                Organisation Deletion Locked
              </span>
              <p className="text-[11px] text-slate-400">
                This organization currently has <strong>{(currentClient.pipelines || []).length} active pipeline(s)</strong>. Delete pipelines in the Pipelines tab first.
              </p>
            </div>
            <button
              type="button"
              disabled
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-slate-900 border border-slate-800 text-slate-600 text-xs font-bold opacity-60 cursor-not-allowed shrink-0"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>Delete Organisation (Locked)</span>
            </button>
          </div>
        ) : (
          <div className="bg-rose-950/40 border border-rose-500/40 rounded-xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
            <div className="space-y-1">
              <span className="text-xs font-bold text-rose-300 flex items-center gap-1.5">
                <span className="w-2 h-2 rounded-full bg-rose-400 animate-pulse" />
                0 Pipelines Active (Deletion Unlocked)
              </span>
              <p className="text-[11px] text-slate-300">
                All pipelines cleared. You can now safely delete this organization.
              </p>
            </div>
            <button
              type="button"
              onClick={handleDeleteOrganisation}
              disabled={isDeletingOrg}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-xl bg-rose-600 hover:bg-rose-500 text-white text-xs font-bold transition shadow-lg shadow-rose-950/50 cursor-pointer disabled:opacity-50 shrink-0"
            >
              <Trash2 className="w-3.5 h-3.5" />
              <span>{isDeletingOrg ? 'Deleting...' : 'Delete Organisation'}</span>
            </button>
          </div>
        )}
      </div>
        </>
      )}

    </div>
  );
};
