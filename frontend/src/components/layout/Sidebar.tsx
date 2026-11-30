import React, { useState } from 'react';
import { useAuth } from '../../context/AuthContext';
import { useClient } from '../../context/ClientContext';
import { useAutomation, ActiveTab, WorkspaceSubTab } from '../../context/AutomationContext';
import {
  LayoutDashboard,
  Receipt,
  DollarSign,
  Landmark,
  ShieldCheck,
  Layers,
  Settings2,
  Package,
  SlidersHorizontal,
  Terminal,
  Zap,
  ChevronLeft,
  ChevronRight,
  LogOut,
  ChevronDown,
  Check,
  Share2,
  BookOpen,
  Users,
  Globe,
  CreditCard,
  Sparkles,
  HelpCircle,
  Scale,
  BarChart3,
} from 'lucide-react';

interface SidebarProps {
  isMobileOpen: boolean;
  setIsMobileOpen: (open: boolean) => void;
}

export const Sidebar: React.FC<SidebarProps> = ({ isMobileOpen, setIsMobileOpen }) => {
  const { user, logout, switchOrganization, isPlatformAdmin, isOrgAdmin } = useAuth();
  const {
    currentClient,
    isIndividualBusiness,
    isAccountingFirm,
    activeOrganization,
    activeSections,
  } = useClient();
  const {
    activeTab,
    setActiveTab,
    workspaceSubTab,
    setWorkspaceSubTab,
    isSidebarCollapsed: isCollapsed,
    toggleSidebarCollapsed,
    pipelineProgress,
  } = useAutomation();

  const [isOrgDropdownOpen, setIsOrgDropdownOpen] = useState(false);

  const handleNav = (tab: ActiveTab, sub?: WorkspaceSubTab) => {
    if (tab === 'workspace' && sub) {
      setWorkspaceSubTab(sub);
    } else {
      setActiveTab(tab);
      if (sub) {
        setWorkspaceSubTab(sub);
      }
    }
    setIsMobileOpen(false);
  };

  const isSectionActive = (sub?: string) => {
    if (!pipelineProgress?.is_running || !sub) return false;
    const sec = (pipelineProgress.section || '').toLowerCase();
    const task = (pipelineProgress.task_name || '').toLowerCase();
    if (sub === 'gl') return sec === 'gl' || task.includes('gl') || task.includes('close');
    if (sub === 'fr') return sec === 'fr' || task.includes('report') || task.includes('statement');
    if (sub === 'ar') return sec === 'ar' || task.includes('invoice') || task.includes('ocr');
    if (sub === 'ap') return sec === 'ap' || task.includes('bill');
    if (sub === 'bank') return sec === 'bank' || task.includes('bank');
    if (sub === 'pipelines') return true;
    return false;
  };

  // Tier 1: Client Daily Bookkeeping Workspace
  const clientWorkspaceNavItems = React.useMemo(() => {
    const items: Array<{
      sub: WorkspaceSubTab;
      label: string;
      icon: React.ComponentType<{ className?: string }>;
      badge?: string;
    }> = [
      { sub: 'overview', label: 'Overview', icon: LayoutDashboard },
    ];

    if (activeSections.hasAr) {
      items.push({ sub: 'ar', label: isIndividualBusiness ? 'Invoices & Slips' : 'Accounts Receivable', icon: Receipt });
    }
    if (activeSections.hasAp) {
      items.push({ sub: 'ap', label: 'Accounts Payable', icon: DollarSign });
    }
    
    // Unified Bank & Reconciliations (Active only when a BANK pipeline stream is configured)
    if (activeSections.hasBank) {
      items.push({
        sub: 'bank',
        label: 'Bank & Reconciliations',
        icon: Landmark,
      });
    }

    // Unified Information Requests Control Center (Available for every client across AR, AP, Bank, and General)
    items.push({
      sub: 'requests',
      label: 'Information Requests',
      icon: HelpCircle,
    });

    // GL Accountant: General Ledger Review, Adjustments & Working Papers (Active only when GL agent is configured)
    if (activeSections.hasGl) {
      items.push({
        sub: 'gl',
        label: 'GL & Closing',
        icon: Scale,
      });
    }

    // Financial Reporting: Multi-Statement Packs & Disclosures (Active only when FR agent is configured)
    if (activeSections.hasFr) {
      items.push({
        sub: 'fr',
        label: 'Financial Reports',
        icon: BarChart3,
      });
    }

    return items;
  }, [activeSections, isIndividualBusiness]);

  // Tier 2: Operations, Automations & Master Data
  const operationsNavItems: Array<{
    tab?: ActiveTab;
    sub?: WorkspaceSubTab;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
    badge?: string;
  }> = [
    { sub: 'pipelines', label: 'Agents', icon: Layers, badge: `${currentClient?.agents?.length || currentClient?.pipelines?.length || 0}` },
    { tab: 'catalog', label: 'Item Catalog', icon: Package },
    { tab: 'contacts', label: 'Contacts', icon: Users },
  ];

  // Tier 3: Settings & Platform Administration
  const settingsNavItems: Array<{
    tab?: ActiveTab;
    sub?: WorkspaceSubTab;
    label: string;
    icon: React.ComponentType<{ className?: string }>;
    badge?: string;
  }> = [
    { sub: 'billing', label: 'Subscription & Quota', icon: CreditCard },
    { sub: 'settings', label: isIndividualBusiness ? 'Company Settings' : 'Client Settings', icon: Settings2 },
    ...(isPlatformAdmin && user?.email?.toLowerCase() !== 's4bookkeeping@service4gh.com'
      ? [
          { tab: 'admin' as ActiveTab, label: 'Platform Admin', icon: ShieldCheck, badge: 'Console' },
        ]
      : []),
  ];

  return (
    <>
      {/* Mobile Backdrop */}
      {isMobileOpen && (
        <div
          onClick={() => setIsMobileOpen(false)}
          className="fixed inset-0 z-40 bg-slate-950/80 backdrop-blur-sm lg:hidden"
        />
      )}

      {/* Sidebar Container */}
      <aside
        className={`fixed top-0 left-0 bottom-0 z-50 flex flex-col bg-white border-r border-[#E2E8F0] transition-all duration-300 shadow-[1px_0_3px_0_rgba(15,23,42,0.02)] ${
          isCollapsed ? 'w-20' : 'w-64'
        } ${
          isMobileOpen ? 'translate-x-0' : '-translate-x-full lg:translate-x-0'
        }`}
      >
        {/* Top: App Brand & Organization Context Switcher */}
        <div className="h-16 flex items-center justify-between px-3.5 border-b border-[#E2E8F0] shrink-0 relative">
          <div
            onClick={() => handleNav('workspace', 'overview')}
            className="flex items-center gap-2.5 cursor-pointer group overflow-hidden min-w-0"
          >
            <div className={`w-9 h-9 rounded-xl flex items-center justify-center text-white shadow-sm shrink-0 group-hover:scale-105 transition-transform ${
              isIndividualBusiness
                ? 'bg-gradient-to-tr from-[#0284C7] to-[#0EA5E9] shadow-[#0284C7]/20'
                : 'bg-gradient-to-tr from-[#0284C7] to-[#38BDF8] shadow-[#0284C7]/25'
            }`}>
              {isIndividualBusiness ? (
                <span className="text-base">{activeOrganization?.icon || '🧺'}</span>
              ) : (
                <Zap className="w-4 h-4 text-white" />
              )}
            </div>
            {!isCollapsed && (
              <div className="min-w-0">
                <span className="text-xs font-bold text-slate-900 tracking-tight block truncate group-hover:text-[#0284C7] transition-colors">
                  S4 Automations
                </span>
                <span className="text-[10px] font-mono block truncate text-slate-500">
                  Accounting Platform
                </span>
              </div>
            )}
          </div>

          {/* Desktop Collapse Toggle */}
          <button
            onClick={toggleSidebarCollapsed}
            className="hidden lg:flex p-1 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100 border border-transparent transition cursor-pointer"
            title={isCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {isCollapsed ? <ChevronRight className="w-4 h-4" /> : <ChevronLeft className="w-4 h-4" />}
          </button>
        </div>

        {/* Dual-Mode Organization Switcher Badge */}
        {!isCollapsed && user?.organizations && user.organizations.length > 1 && (
          <div className="px-3 pt-2.5 relative">
            <button
              onClick={() => setIsOrgDropdownOpen(!isOrgDropdownOpen)}
              className="w-full text-left flex items-center justify-between p-2 rounded-xl bg-slate-50 hover:bg-slate-100 border border-[#E2E8F0] hover:border-sky-300 transition cursor-pointer group"
            >
              <div className="flex items-center gap-2 min-w-0">
                <span className="text-sm shrink-0">{activeOrganization?.icon || (isIndividualBusiness ? '🧺' : '🏛️')}</span>
                <div className="min-w-0">
                  <span className="text-[11px] font-bold text-slate-900 block truncate group-hover:text-[#0284C7]">
                    {activeOrganization?.name || 'Switch Workspace'}
                  </span>
                  <span className="text-[9px] text-slate-500 font-mono block truncate">
                    {activeOrganization?.org_type === 'INDIVIDUAL_BUSINESS' ? 'Direct Business' : 'Accounting Practice'}
                  </span>
                </div>
              </div>
              <ChevronDown className={`w-3 h-3 text-slate-400 group-hover:text-slate-600 transition-transform ${isOrgDropdownOpen ? 'rotate-180' : ''}`} />
            </button>

            {isOrgDropdownOpen && (
              <div className="absolute left-3 right-3 top-full mt-1 bg-white border border-[#E2E8F0] rounded-xl p-1.5 shadow-xl z-50 animate-in fade-in">
                <span className="text-[9px] font-bold text-slate-400 uppercase tracking-wider px-2 py-1 block font-mono">
                  Switch Organization
                </span>
                {user.organizations.map((org) => {
                  const isCurrent = (activeOrganization?.id || 's4_advisory') === org.id;
                  return (
                    <button
                      key={org.id}
                      onClick={async () => {
                        await switchOrganization(org.id);
                        setIsOrgDropdownOpen(false);
                      }}
                      className={`w-full text-left flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-lg text-xs transition cursor-pointer ${
                        isCurrent ? 'bg-[#F0F9FF] text-[#0284C7] font-bold border border-[#BAE6FD]' : 'text-slate-700 hover:bg-slate-50 hover:text-slate-900'
                      }`}
                    >
                      <div className="flex items-center gap-2 min-w-0">
                        <span className="text-sm shrink-0">{org.icon || (org.org_type === 'INDIVIDUAL_BUSINESS' ? '🧺' : '🏛️')}</span>
                        <div className="min-w-0">
                          <span className="truncate block font-semibold text-[11px]">{org.name}</span>
                          <span className={`text-[8px] font-mono block ${isCurrent ? 'text-[#0284C7]' : 'text-slate-400'}`}>
                            {org.org_type === 'INDIVIDUAL_BUSINESS' ? 'Direct Business' : 'Accounting Practice'}
                          </span>
                        </div>
                      </div>
                      {isCurrent && <Check className="w-3.5 h-3.5 shrink-0 text-[#0284C7]" />}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        )}

        {/* Navigation Links Scrollable Area */}
        <div className="flex-1 overflow-y-auto custom-scrollbar py-4 px-3 space-y-6">
          
          {/* TIER 1: CLIENT WORKSPACE */}
          <div className="space-y-1">
            {!isCollapsed && (
              <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 px-3 block mb-1.5 font-mono">
                {isIndividualBusiness ? 'Company Books' : 'Client Books'}
              </span>
            )}

            {clientWorkspaceNavItems.map((item) => {
              const Icon = item.icon;
              const isActive = activeTab === 'workspace' && workspaceSubTab === item.sub;

              const isWorking = isSectionActive(item.sub);

              return (
                <button
                  key={item.sub}
                  onClick={() => handleNav('workspace', item.sub)}
                  title={isCollapsed ? `${item.label}${isWorking ? ' (Agent Active)' : ''}` : undefined}
                  className={`w-full flex items-center gap-3 px-3 py-2 rounded-xl text-xs font-semibold transition-all cursor-pointer relative ${
                    isActive
                      ? 'bg-[#F0F9FF] text-[#0284C7] border border-[#BAE6FD] font-bold shadow-xs'
                      : 'text-slate-600 hover:text-slate-900 hover:bg-slate-50 border border-transparent'
                  }`}
                >
                  <div className="relative shrink-0">
                    <Icon className={`w-4 h-4 ${isActive ? 'text-[#0284C7]' : 'text-slate-400'}`} />
                    {isWorking && (
                      <span className="absolute -top-1 -right-1 flex h-2 w-2">
                        <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75"></span>
                        <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500"></span>
                      </span>
                    )}
                  </div>
                  {!isCollapsed && (
                    <div className="flex items-center justify-between flex-1 min-w-0">
                      <span className="truncate">{item.label}</span>
                      <div className="flex items-center gap-1.5 shrink-0">
                        {isWorking && (
                          <span className="flex items-center gap-1 text-[9px] font-mono text-emerald-600 bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 rounded-full">
                            <span className="w-1.5 h-1.5 rounded-full bg-emerald-500 animate-pulse"></span>
                            Active
                          </span>
                        )}
                        {item.badge && (
                          <span className={`text-[10px] font-mono font-bold px-1.5 py-0.5 rounded ${
                            isActive ? 'bg-[#0284C7] text-white' : 'bg-[#F0F9FF] text-[#0284C7] border border-[#BAE6FD]'
                          }`}>
                            {item.badge}
                          </span>
                        )}
                      </div>
                    </div>
                  )}
                </button>
              );
            })}
          </div>

          {/* TIER 2: AUTOMATION & MASTER DATA */}
          <div className="space-y-1">
            {!isCollapsed && (
              <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 px-3 block mb-1.5 font-mono">
                Automations &amp; Setup
              </span>
            )}

            {operationsNavItems.map((item) => {
              const Icon = item.icon;
              const isActive = item.sub
                ? activeTab === 'workspace' && workspaceSubTab === item.sub
                : activeTab === item.tab;

              return (
                <button
                  key={item.label}
                  onClick={() => (item.sub ? handleNav('workspace', item.sub) : handleNav(item.tab!))}
                  title={isCollapsed ? item.label : undefined}
                  className={`w-full flex items-center gap-3 px-3 py-2 rounded-xl text-xs font-semibold transition-all cursor-pointer ${
                    isActive
                      ? 'bg-[#F0F9FF] text-[#0284C7] border border-[#BAE6FD] font-bold shadow-xs'
                      : 'text-slate-600 hover:text-slate-900 hover:bg-slate-50 border border-transparent'
                  }`}
                >
                  <Icon className={`w-4 h-4 shrink-0 ${isActive ? 'text-[#0284C7]' : 'text-slate-400'}`} />
                  {!isCollapsed && (
                    <div className="flex items-center justify-between flex-1 min-w-0">
                      <span className="truncate">{item.label}</span>
                      {item.badge && (
                        <span className={`text-[10px] font-mono font-bold px-1.5 py-0.5 rounded ${
                          isActive ? 'bg-[#0284C7] text-white' : 'bg-[#F0F9FF] text-[#0284C7] border border-[#BAE6FD]'
                        }`}>
                          {item.badge}
                        </span>
                      )}
                    </div>
                  )}
                </button>
              );
            })}
          </div>

          {/* TIER 3: SETTINGS & PLATFORM */}
          <div className="space-y-1">
            {!isCollapsed && (
              <span className="text-[10px] font-bold uppercase tracking-wider text-slate-400 px-3 block mb-1.5 font-mono">
                {isPlatformAdmin && user?.email?.toLowerCase() !== 's4bookkeeping@service4gh.com'
                  ? 'Settings & Platform'
                  : 'Settings & Subscription'}
              </span>
            )}

            {settingsNavItems.map((item) => {
              const Icon = item.icon;
              const isActive = item.sub
                ? activeTab === 'workspace' && workspaceSubTab === item.sub
                : activeTab === item.tab;

              return (
                <button
                  key={item.label}
                  onClick={() => (item.sub ? handleNav('workspace', item.sub) : handleNav(item.tab!))}
                  title={isCollapsed ? item.label : undefined}
                  className={`w-full flex items-center gap-3 px-3 py-2 rounded-xl text-xs font-semibold transition-all cursor-pointer ${
                    isActive
                      ? 'bg-[#F0F9FF] text-[#0284C7] border border-[#BAE6FD] font-bold shadow-xs'
                      : 'text-slate-600 hover:text-slate-900 hover:bg-slate-50 border border-transparent'
                  }`}
                >
                  <Icon className={`w-4 h-4 shrink-0 ${isActive ? 'text-[#0284C7]' : 'text-slate-400'}`} />
                  {!isCollapsed && (
                    <div className="flex items-center justify-between flex-1 min-w-0">
                      <span className="truncate">{item.label}</span>
                      {item.badge && (
                        <span className={`text-[10px] font-mono font-bold px-1.5 py-0.5 rounded ${
                          isActive ? 'bg-[#0284C7] text-white' : 'bg-slate-100 text-slate-600 border border-slate-200'
                        }`}>
                          {item.badge}
                        </span>
                      )}
                    </div>
                  )}
                </button>
              );
            })}
          </div>
        </div>

        {/* Bottom User & Health Footer */}
        <div className="p-3 border-t border-[#E2E8F0] shrink-0 space-y-2 bg-white">

          {/* User Profile / Logout */}
          <div className="flex items-center justify-between gap-2 p-1.5">
            <div className="flex items-center gap-2 min-w-0">
              <span className="w-8 h-8 rounded-xl bg-slate-100 border border-slate-200 flex items-center justify-center text-xs text-[#0284C7] font-bold shrink-0">
                {user?.email?.[0]?.toUpperCase() || 'S'}
              </span>
              {!isCollapsed && (
                <div className="min-w-0">
                  <span className="text-xs font-semibold text-slate-900 block truncate">
                    {user?.email?.split('@')[0] || 'User'}
                  </span>
                  <span className="text-[10px] text-[#059669] font-mono block truncate">
                    {isPlatformAdmin && user?.email?.toLowerCase() !== 's4bookkeeping@service4gh.com'
                      ? 'Platform Super-Admin'
                      : user?.email?.toLowerCase() === 's4bookkeeping@service4gh.com' || user?.role?.toLowerCase() === 'admin' || isOrgAdmin
                      ? 'Organization Admin'
                      : user?.role === 'bookkeeper'
                      ? 'Staff Bookkeeper'
                      : 'Auditor'}
                  </span>
                </div>
              )}
            </div>

            <button
              onClick={() => logout()}
              title="Sign Out"
              className="p-1.5 rounded-lg text-slate-400 hover:text-[#E11D48] hover:bg-[#FFF1F2] transition cursor-pointer"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>

      </aside>
    </>
  );
};
