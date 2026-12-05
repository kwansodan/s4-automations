import React, { useState, useEffect, useRef } from 'react';
import {
  Sparkles,
  ArrowRight,
  CheckCircle2,
  Sliders,
  FileText,
  Building2,
  ShieldCheck,
  Zap,
  Clock,
  DollarSign,
  Layers,
  ExternalLink,
  MessageSquare,
  Play,
  Upload,
  RefreshCw,
  X,
  ChevronRight,
  TrendingUp,
  UserCheck,
  ChevronDown,
  HelpCircle,
  Award,
  Check,
  PhoneCall,
  Bell,
  Copy,
  FileCheck,
} from 'lucide-react';
import {
  capturePublicLead,
  fetchLandingPageConfig,
  LandingPageConfig,
  DEFAULT_LANDING_CONFIG,
  runPublicSandboxOcrApi,
  SandboxOcrResult,
  instantPilotSignupApi,
  InstantPilotResponse,
} from '../../lib/api';
import { useAuth } from '../../context/AuthContext';

interface LandingPageProps {
  onGoToLogin: () => void;
  onOpenPortal?: () => void;
  onOpenPrivacy?: () => void;
  initialConfig?: LandingPageConfig;
}

export const LandingPage: React.FC<LandingPageProps> = ({
  onGoToLogin,
  onOpenPortal,
  onOpenPrivacy,
  initialConfig,
}) => {
  // Live Config State (Defaults to Static Production Config for 0ms Zero-CLS Render)
  const [cfg, setCfg] = useState<LandingPageConfig>(initialConfig || DEFAULT_LANDING_CONFIG);

  useEffect(() => {
    if (initialConfig) {
      setCfg(initialConfig);
    }
  }, [initialConfig]);

  useEffect(() => {
    // Background optimistic hydration
    let isMounted = true;
    fetchLandingPageConfig().then((liveConfig) => {
      if (isMounted && liveConfig) {
        setCfg(liveConfig);
      }
    });
    return () => {
      isMounted = false;
    };
  }, []);

  // Demo Booking Modal State
  // Demo Booking Modal State
  const [isLeadModalOpen, setIsLeadModalOpen] = useState(false);
  const [modalTargetTier, setModalTargetTier] = useState<string>('');
  const [interestedAgent, setInterestedAgent] = useState<string>('f-ap');
  const [isSubmittingLead, setIsSubmittingLead] = useState(false);
  const [leadSuccessMessage, setLeadSuccessMessage] = useState('');

  // Lead Form Fields
  const [leadName, setLeadName] = useState('');
  const [leadEmail, setLeadEmail] = useState('');
  const [leadCompany, setLeadCompany] = useState('');
  const [leadPhone, setLeadPhone] = useState('');
  const [isFirm, setIsFirm] = useState(true);
  const [clientCount, setClientCount] = useState('6-20');
  const [targetErp, setTargetErp] = useState('zoho_books');
  const [headache, setHeadache] = useState('Handwritten receipts and paper control slips');

  const { login } = useAuth();

  // ROI Calculator States
  const [clientVolume, setClientVolume] = useState(cfg.roi_default_clients || 12);
  const [monthlyInvoicesPerClient, setMonthlyInvoicesPerClient] = useState(cfg.roi_default_slips || 180);

  // Live OCR Sandbox States
  const [sandboxSample, setSandboxSample] = useState<'cement' | 'fuel' | 'logistics' | 'custom'>('cement');
  const [isSimulatingOcr, setIsSimulatingOcr] = useState(false);
  const [ocrResult, setOcrResult] = useState<SandboxOcrResult | null>(null);
  const [ocrError, setOcrError] = useState<string | null>(null);
  const [uploadedFileName, setUploadedFileName] = useState<string | null>(null);
  const [uploadedPreviewUrl, setUploadedPreviewUrl] = useState<string | null>(null);
  const [isDragOver, setIsDragOver] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Pilot Provisioning State
  const [pilotProvisioned, setPilotProvisioned] = useState<InstantPilotResponse | null>(null);
  const [hasCopiedEmail, setHasCopiedEmail] = useState(false);

  // FAQ Accordion State
  const [openFaqIndex, setOpenFaqIndex] = useState<number | null>(0);

  // Initial Sandbox Load
  useEffect(() => {
    runPublicSandboxOcrApi('cement')
      .then((res) => setOcrResult(res))
      .catch(() => {});
  }, []);

  // ROI Calculations
  const hourlyRate = cfg.roi_hourly_rate_ghs || 75;
  const totalMonthlyDocs = clientVolume * monthlyInvoicesPerClient;
  const manualHoursSpent = Math.round((totalMonthlyDocs * 3.5) / 60);
  const hoursSaved = Math.round(manualHoursSpent * 0.86);
  const estimatedSavingsGhs = hoursSaved * hourlyRate;

  const handleLeadSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSubmittingLead(true);
    setLeadSuccessMessage('');
    try {
      const res = await instantPilotSignupApi({
        full_name: leadName.trim(),
        email: leadEmail.trim(),
        company_name: leadCompany.trim() || undefined,
        phone_or_whatsapp: leadPhone.trim() || undefined,
        accounting_firm: isFirm,
        primary_accounting_software: targetErp,
        client_count_estimate: clientCount,
        industry: isFirm ? 'Chartered Accounting Practice' : 'Commercial Enterprise',
        interested_agent: interestedAgent,
      });
      if (res.success && res.access_token) {
        setPilotProvisioned(res);
        login(res.access_token, res.user);
        setLeadSuccessMessage(res.message);
      }
    } catch (err: any) {
      try {
        const fallbackRes = await capturePublicLead({
          full_name: leadName.trim(),
          email: leadEmail.trim(),
          company_name: leadCompany.trim() || undefined,
          phone_or_whatsapp: leadPhone.trim() || undefined,
          accounting_firm: isFirm,
          client_count_estimate: clientCount,
          primary_accounting_software: targetErp,
          interested_agent: interestedAgent,
          biggest_headache: modalTargetTier ? `Interested in ${modalTargetTier} tier.` : undefined,
        });
        setLeadSuccessMessage(fallbackRes.message);
      } catch (fallbackErr: any) {
        alert(`Pilot setup notice: ${err.message || fallbackErr.message}`);
      }
    } finally {
      setIsSubmittingLead(false);
    }
  };

  const handleRunOcrDemo = async (sampleType: 'cement' | 'fuel' | 'logistics') => {
    setSandboxSample(sampleType);
    setUploadedFileName(null);
    if (uploadedPreviewUrl) {
      URL.revokeObjectURL(uploadedPreviewUrl);
      setUploadedPreviewUrl(null);
    }
    setOcrError(null);
    setIsSimulatingOcr(true);
    try {
      const res = await runPublicSandboxOcrApi(sampleType);
      setOcrResult(res);
    } catch (err: any) {
      setOcrError(err.message || 'Could not load sample invoice.');
    } finally {
      setIsSimulatingOcr(false);
    }
  };

  const processSandboxFile = async (file: File) => {
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) {
      setOcrError('File is too large. Maximum supported size for the live demo is 10 MB.');
      return;
    }
    setSandboxSample('custom');
    setUploadedFileName(file.name);
    setOcrError(null);
    if (uploadedPreviewUrl) {
      URL.revokeObjectURL(uploadedPreviewUrl);
      setUploadedPreviewUrl(null);
    }
    if (file.type.startsWith('image/')) {
      setUploadedPreviewUrl(URL.createObjectURL(file));
    }
    setIsSimulatingOcr(true);
    try {
      const res = await runPublicSandboxOcrApi(file);
      setOcrResult(res);
    } catch (err: any) {
      setOcrError(err.message || 'Could not extract fields from this document. Please upload a clear PDF, PNG, or JPG invoice.');
    } finally {
      setIsSimulatingOcr(false);
    }
  };

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (file) {
      await processSandboxFile(file);
    }
    e.target.value = '';
  };

  const openLeadModalWithTier = (tierTitle?: string, agentId?: string) => {
    setModalTargetTier(tierTitle || '');
    if (agentId) {
      setInterestedAgent(agentId);
    }
    setIsLeadModalOpen(true);
  };

  const cleanWhatsappNumber = (cfg.whatsapp_number || '233200000000').replace(/[^0-9]/g, '');
  const whatsappUrl = `https://wa.me/${cleanWhatsappNumber}?text=${encodeURIComponent(
    cfg.whatsapp_message || "Hi S4 Team, I'd like to test 3 sample receipts/invoices from my firm for automation."
  )}`;

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-[#0F172A] font-sans selection:bg-[#0EA5E9]/20 selection:text-[#0284C7]">
      
      {/* 0. Optional Global Announcement Banner */}
      {cfg.show_announcement && cfg.announcement_enabled && cfg.announcement_text && (
        <div className="bg-[#F0F9FF] border-b border-[#BAE6FD] px-4 py-2 text-center text-xs font-medium text-[#0284C7] flex items-center justify-center gap-2">
          {cfg.announcement_badge && (
            <span className="px-2 py-0.5 rounded-full bg-white text-[#0284C7] border border-[#BAE6FD] text-[10px] font-bold uppercase tracking-wider shadow-xs">
              {cfg.announcement_badge}
            </span>
          )}
          <span className="text-[#0F172A]">{cfg.announcement_text}</span>
          {cfg.announcement_link && (
            <a
              href={cfg.announcement_link}
              className="text-[#0284C7] hover:text-[#0369A1] underline font-bold flex items-center gap-0.5 ml-1"
            >
              <span>Learn more</span>
              <ChevronRight className="w-3.5 h-3.5" />
            </a>
          )}
        </div>
      )}

      {/* 1. Header Navigation */}
      <header className="sticky top-0 z-40 bg-white/90 backdrop-blur-md border-b border-[#E2E8F0] shadow-xs">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
          <div className="flex items-center gap-3">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-tr from-[#0284C7] to-[#38BDF8] flex items-center justify-center text-white shadow-xs">
              <Sparkles className="w-5 h-5 text-white" />
            </div>
            <div>
              <span className="text-base font-bold tracking-tight text-[#0F172A] flex items-center gap-1.5">
                S4 Automations
                <span className="text-[10px] font-mono font-bold px-1.5 py-0.5 bg-[#F0F9FF] text-[#0284C7] border border-[#BAE6FD] rounded">
                  AI OCR
                </span>
              </span>
            </div>
          </div>

          <nav className="hidden lg:flex items-center gap-6 text-xs font-semibold text-[#64748B]">
            {cfg.show_how_it_works && (
              <a href="#how-it-works" className="hover:text-[#0F172A] transition">
                How It Works
              </a>
            )}
            {cfg.show_ocr_sandbox && (
              <a href="#ocr-sandbox" className="hover:text-[#0F172A] transition">
                Live OCR Demo
              </a>
            )}
            {cfg.show_roi_calculator && (
              <a href="#roi-calculator" className="hover:text-[#0F172A] transition">
                ROI Calculator
              </a>
            )}
            {cfg.show_pricing && (
              <a href="#pricing" className="hover:text-[#0F172A] transition">
                Pricing &amp; Pilots
              </a>
            )}
            {cfg.show_faq && (
              <a href="#faq" className="hover:text-[#0F172A] transition">
                FAQ
              </a>
            )}
          </nav>

          <div className="flex items-center gap-2.5 sm:gap-3">
            {cfg.show_client_portal_link && onOpenPortal && (
              <button
                onClick={onOpenPortal}
                className="hidden sm:inline-block text-xs font-semibold text-[#64748B] hover:text-[#0F172A] px-2 py-1.5 rounded-xl transition cursor-pointer"
              >
                Client Portal
              </button>
            )}
            <button
              onClick={onGoToLogin}
              className="text-xs font-semibold text-slate-700 hover:bg-slate-100 px-3 py-1.5 rounded-xl transition cursor-pointer"
            >
              Sign In
            </button>
            <button
              onClick={() => openLeadModalWithTier('Free F-AP Pilot', 'f-ap')}
              className="px-3.5 sm:px-4 py-2 bg-[#0284C7] hover:bg-[#0EA5E9] text-white rounded-xl text-xs font-semibold shadow-xs transition cursor-pointer flex items-center gap-1.5"
            >
              <span>Start 14-Day Free Pilot</span>
              <ArrowRight className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      </header>

      {/* 2. Hero Section */}
      {cfg.show_hero && (
        <section className="relative overflow-hidden pt-16 pb-20 lg:pt-24 lg:pb-28 border-b border-[#E2E8F0] bg-white">
          <div className="relative max-w-5xl mx-auto px-4 sm:px-6 text-center space-y-6">
            {cfg.hero_badge && (
              <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-full bg-[#F0F9FF] border border-[#BAE6FD] text-[11px] font-semibold text-[#0284C7] shadow-xs animate-in fade-in">
                <Sparkles className="w-3.5 h-3.5 text-[#0284C7]" />
                <span>{cfg.hero_badge}</span>
              </div>
            )}

            <h1 className="text-3xl sm:text-5xl lg:text-6xl font-bold text-[#0F172A] tracking-tight leading-[1.15]">
              {cfg.hero_headline}
            </h1>

            <p className="text-sm sm:text-base text-[#64748B] max-w-3xl mx-auto leading-relaxed font-normal">
              {cfg.hero_subheadline}
            </p>

            <div className="pt-2 flex flex-col sm:flex-row items-center justify-center gap-3 sm:gap-4">
              <button
                onClick={() => openLeadModalWithTier(cfg.hero_primary_cta_text || 'Start 14-Day Free F-AP Pilot')}
                className="w-full sm:w-auto px-6 py-3.5 bg-[#0284C7] hover:bg-[#0EA5E9] text-white rounded-xl text-xs sm:text-sm font-semibold shadow-xs transition cursor-pointer flex items-center justify-center gap-2"
              >
                <span>{cfg.hero_primary_cta_text || 'Start 14-Day Free F-AP Pilot'}</span>
                <ArrowRight className="w-4 h-4" />
              </button>

              <a
                href={whatsappUrl}
                target="_blank"
                rel="noreferrer"
                className="w-full sm:w-auto px-5 py-3.5 bg-white hover:bg-slate-50 text-slate-800 border border-[#E2E8F0] rounded-xl text-xs sm:text-sm font-semibold transition cursor-pointer flex items-center justify-center gap-2 shadow-xs"
              >
                <MessageSquare className="w-4 h-4 text-[#059669]" />
                <span>Test F-AP Agent on Telegram (10-Min Setup)</span>
              </a>
            </div>

            {/* Highlights Strip */}
            {cfg.hero_highlights && cfg.hero_highlights.length > 0 && (
              <div className="pt-8 flex flex-wrap items-center justify-center gap-6 sm:gap-10 text-xs text-slate-500 font-medium">
                {cfg.hero_highlights.map((highlight, idx) => (
                  <div key={idx} className="flex items-center gap-2">
                    <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
                    <span>{highlight}</span>
                  </div>
                ))}
              </div>
            )}

            {/* Trust & Regulatory Tax Badges Strip */}
            <div className="pt-6 border-t border-slate-100 flex flex-wrap items-center justify-center gap-3 sm:gap-4 text-xs font-semibold text-slate-700">
              <div className="flex items-center gap-1.5 bg-slate-50 border border-slate-200 px-3 py-1.5 rounded-full shadow-xs">
                <ShieldCheck className="w-4 h-4 text-[#0284C7]" />
                <span>GRA Statutory e-VAT Certified (VAT 15%, NHIL 2.5%, GETFund 2.5%, COVID-19 1%, WHT)</span>
              </div>
              <div className="flex items-center gap-1.5 bg-slate-50 border border-slate-200 px-3 py-1.5 rounded-full shadow-xs">
                <Zap className="w-4 h-4 text-emerald-600" />
                <span>Zero-Hallucination Human-in-the-Loop Safeguard</span>
              </div>
              <div className="flex items-center gap-1.5 bg-slate-50 border border-slate-200 px-3 py-1.5 rounded-full shadow-xs">
                <Building2 className="w-4 h-4 text-purple-600" />
                <span>Bank-Grade TLS 1.3 &amp; Bring-Your-Own-Storage (Google Drive / OneDrive)</span>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* 3. How It Works in 3 Simple Steps (Competitive Moat: Outcome-based) */}
      {cfg.show_how_it_works && (
        <section id="how-it-works" className="py-20 border-b border-[#E2E8F0] bg-white">
          <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 space-y-12">
            <div className="text-center max-w-2xl mx-auto space-y-2">
              <span className="text-xs font-bold text-[#0284C7] uppercase tracking-wider">
                Frictionless Onboarding
              </span>
              <h2 className="text-2xl sm:text-3xl font-bold text-[#0F172A]">
                How It Works in 3 Simple Steps
              </h2>
              <p className="text-xs sm:text-sm text-[#64748B] leading-relaxed">
                Zero system migration. Zero staff learning curve. Keep your existing folders and accounting setup.
              </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-8 relative">
              {/* Step 1 */}
              <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 space-y-4 relative shadow-xs hover:border-[#BAE6FD] transition">
                <div className="w-10 h-10 rounded-xl bg-[#F0F9FF] text-[#0284C7] border border-[#BAE6FD] flex items-center justify-center font-bold text-sm">
                  1
                </div>
                <h3 className="text-base font-bold text-[#0F172A]">Drop, Email, or Snap</h3>
                <p className="text-xs text-[#64748B] leading-relaxed">
                  Drop paper scans into your existing Google Drive, forward supplier bills by email, or snap receipts directly with your phone. S4 connects via Bring-Your-Own-Storage.
                </p>
                <div className="pt-2 text-[11px] text-[#0284C7] font-medium flex items-center gap-1.5">
                  <Check className="w-3.5 h-3.5 text-[#0284C7]" />
                  <span>Supports PDF, JPG, PNG, and Telegram photos</span>
                </div>
              </div>

              {/* Step 2 */}
              <div className="bg-white border border-[#0284C7]/40 rounded-2xl p-6 space-y-4 relative shadow-md shadow-[#0284C7]/5">
                <div className="w-10 h-10 rounded-xl bg-[#F0F9FF] text-[#0284C7] border border-[#BAE6FD] flex items-center justify-center font-bold text-sm">
                  2
                </div>
                <h3 className="text-base font-bold text-[#0F172A]">Review &amp; Reconcile</h3>
                <p className="text-xs text-[#64748B] leading-relaxed">
                  The S4 Neural Ingestion Engine reads handwriting, calculates configurable VAT and withholding taxes, and flags discrepancies. Verify totals in a familiar Google Sheet or web inbox.
                </p>
                <div className="pt-2 text-[11px] text-[#059669] font-medium flex items-center gap-1.5">
                  <Check className="w-3.5 h-3.5 text-[#059669]" />
                  <span>100% human-in-the-loop CPA oversight</span>
                </div>
              </div>

              {/* Step 3 */}
              <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 space-y-4 relative shadow-xs hover:border-[#A7F3D0] transition">
                <div className="w-10 h-10 rounded-xl bg-[#ECFDF5] text-[#059669] border border-[#A7F3D0] flex items-center justify-center font-bold text-sm">
                  3
                </div>
                <h3 className="text-base font-bold text-[#0F172A]">1-Click Accounting Sync</h3>
                <p className="text-xs text-[#64748B] leading-relaxed">
                  Click 'Create Draft Invoices' to push verified line items directly into Zoho Books, QuickBooks, or Xero. Our idempotent engine guarantees zero duplicate ledger records.
                </p>
                <div className="pt-2 text-[11px] text-[#059669] font-medium flex items-center gap-1.5">
                  <Check className="w-3.5 h-3.5 text-[#059669]" />
                  <span>Posts to exact General Ledger accounts</span>
                </div>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* 4. Interactive Live OCR Sandbox Section */}
      {cfg.show_ocr_sandbox && (
        <section id="ocr-sandbox" className="py-20 border-b border-[#E2E8F0] bg-[#F8FAFC]">
          <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 space-y-8">
            <div className="text-center max-w-2xl mx-auto space-y-2">
              <span className="text-xs font-bold text-[#0284C7] uppercase tracking-wider">
                Live Interactive Sandbox
              </span>
              <h2 className="text-2xl sm:text-3xl font-bold text-[#0F172A]">
                Test AI Vision on Real Business Vendor Bills
              </h2>
              <p className="text-xs sm:text-sm text-[#64748B] leading-relaxed">
                Choose a messy sample below or drop your company's own physical bill to see live 5-second extraction, tax breakdown, and 3-way matching.
              </p>
            </div>

            {/* Hidden File Input */}
            <input
              type="file"
              ref={fileInputRef}
              onChange={handleFileUpload}
              accept="image/*,application/pdf"
              className="hidden"
            />

            {/* Sample Switcher Tabs & Upload Trigger */}
            <div className="flex flex-wrap justify-center gap-2">
              {[
                { id: 'cement', label: 'Commercial Supply Invoice' },
                { id: 'fuel', label: 'Cloud & SaaS Infrastructure Bill' },
                { id: 'logistics', label: 'Global Freight & Logistics Bill' },
              ].map((s) => (
                <button
                  key={s.id}
                  onClick={() => handleRunOcrDemo(s.id as any)}
                  className={`px-4 py-2 rounded-xl text-xs font-semibold transition cursor-pointer border ${
                    sandboxSample === s.id
                      ? 'bg-[#F0F9FF] text-[#0284C7] border-[#BAE6FD] shadow-xs'
                      : 'bg-white border-[#E2E8F0] text-slate-600 hover:text-[#0F172A]'
                  }`}
                >
                  {s.label}
                </button>
              ))}

              {/* Upload Custom Bill Dropzone Button */}
              <button
                onClick={() => fileInputRef.current?.click()}
                className={`px-4 py-2 rounded-xl text-xs font-bold transition cursor-pointer border flex items-center gap-1.5 ${
                  sandboxSample === 'custom'
                    ? 'bg-[#ECFDF5] text-[#059669] border-[#A7F3D0] shadow-xs'
                    : 'bg-white border-[#A7F3D0] text-[#059669] hover:bg-[#ECFDF5]'
                }`}
              >
                <Upload className="w-3.5 h-3.5 text-[#059669]" />
                <span>{uploadedFileName ? `File: ${uploadedFileName.slice(0, 18)}...` : 'Drop or Upload Your Own Bill / Receipt'}</span>
              </button>
            </div>

            {ocrError && (
              <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-center justify-between gap-3">
                <span><strong>Extraction Notice:</strong> {ocrError}</span>
                <button
                  type="button"
                  onClick={() => setOcrError(null)}
                  className="text-rose-500 hover:text-rose-800 font-bold cursor-pointer"
                >
                  Dismiss
                </button>
              </div>
            )}

            {/* Sandbox Comparison View */}
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setIsDragOver(true);
              }}
              onDragLeave={() => setIsDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragOver(false);
                const dropped = e.dataTransfer.files?.[0];
                if (dropped) processSandboxFile(dropped);
              }}
              className={`grid grid-cols-1 lg:grid-cols-12 gap-6 bg-white border rounded-2xl p-6 shadow-sm relative transition ${
                isDragOver ? 'border-[#0284C7] ring-2 ring-[#0284C7]/20' : 'border-[#E2E8F0]'
              }`}
            >
              
              {/* Left: Document Mock / Status (5 cols) */}
              <div className="lg:col-span-5 bg-[#F8FAFC] border border-[#E2E8F0] rounded-xl p-4 flex flex-col justify-between space-y-4">
                <div className="flex items-center justify-between border-b border-[#E2E8F0] pb-2">
                  <span className="text-[11px] font-mono text-[#64748B] uppercase tracking-wider">
                    {sandboxSample === 'custom' ? 'Uploaded Document' : 'Sample Source Bill'}
                  </span>
                  <span className="text-[10px] bg-amber-50 text-amber-800 border border-amber-200 px-2 py-0.5 rounded font-mono font-medium">
                    {sandboxSample === 'custom' ? 'Live Upload' : 'Interactive Sample'}
                  </span>
                </div>

                {isSimulatingOcr ? (
                  <div className="py-12 flex flex-col items-center justify-center space-y-3 text-center">
                    <RefreshCw className="w-8 h-8 text-[#0284C7] animate-spin" />
                    <p className="text-xs font-semibold text-[#0F172A]">Scanning with AI Vision Engine...</p>
                    <p className="text-[11px] text-[#64748B]">Extracting line items, tax ID, and tax breakdown</p>
                  </div>
                ) : (
                  <div className="p-4 bg-white rounded-lg border border-[#E2E8F0] font-mono text-[11px] text-[#0F172A] space-y-2.5 shadow-2xs">
                    {uploadedPreviewUrl && (
                      <div className="mb-2 rounded-md overflow-hidden border border-[#E2E8F0] max-h-36 flex items-center justify-center bg-slate-50">
                        <img src={uploadedPreviewUrl} alt={uploadedFileName || 'Uploaded invoice'} className="max-h-36 object-contain" />
                      </div>
                    )}
                    <div className="text-xs font-bold text-[#0F172A] border-b border-[#E2E8F0] pb-1.5 flex items-center justify-between">
                      <span>{ocrResult?.vendor_name || 'Loading Vendor Bill...'}</span>
                      <span className="text-[10px] font-mono text-[#64748B]">{ocrResult?.currency || 'USD'}</span>
                    </div>
                    <p className="text-[#64748B]">
                      Bill #: <strong className="text-[#0F172A]">{ocrResult?.bill_number || 'INV-2026'}</strong> | Date: <strong className="text-[#0F172A]">{ocrResult?.bill_date || '2026-11-28'}</strong>
                    </p>
                    <p className="text-[#64748B]">
                      Tax ID: <strong className="text-[#0284C7]">{ocrResult?.vendor_tin || 'Not Listed'}</strong>
                    </p>
                    
                    <div className="pt-2 border-t border-[#E2E8F0] space-y-1 text-[#0F172A]">
                      <p className="text-[10px] font-bold uppercase tracking-wider text-[#64748B]">Detected Line Items:</p>
                      {(ocrResult?.line_items || []).slice(0, 3).map((item, idx) => (
                        <p key={idx} className="truncate">
                          - {item.item_description}: {item.quantity} @ {item.unit_rate.toFixed(2)}
                        </p>
                      ))}
                    </div>

                    <div className="text-[10px] text-amber-700 pt-2 italic">
                      {sandboxSample === 'custom'
                        ? `Extracted live from ${uploadedFileName || 'uploaded document'}`
                        : '[Drag and drop any PDF or image invoice here to test live AI extraction]'}
                    </div>
                  </div>
                )}

                <div className="text-[11px] text-[#64748B] flex items-center justify-between pt-2 border-t border-[#E2E8F0]">
                  <span>Confidence: <strong className="text-[#059669] font-mono">{ocrResult?.confidence_score || 99.2}%</strong></span>
                  <span>Engine: <strong className="text-[#0284C7]">AI Vision Engine ({ocrResult?.processing_seconds || 3.9}s)</strong></span>
                </div>
              </div>

              {/* Right: Extracted Structured Ledger & Taxes (7 cols) */}
              <div className="lg:col-span-7 flex flex-col justify-between space-y-4">
                <div className="flex items-center justify-between border-b border-[#E2E8F0] pb-2">
                  <div className="flex items-center gap-2">
                    <CheckCircle2 className="w-4 h-4 text-[#059669]" />
                    <span className="text-xs font-bold text-[#0F172A]">Extracted Accounting Ledger &amp; Taxes</span>
                  </div>
                  <span className="text-[10px] bg-[#ECFDF5] text-[#059669] border border-[#A7F3D0] px-2 py-0.5 rounded font-mono font-medium">
                    Ready for ERP Subledger Sync
                  </span>
                </div>

                {/* Line Items Table */}
                <div className="overflow-x-auto border border-[#E2E8F0] rounded-xl">
                  <table className="w-full text-left text-[11px]">
                    <thead className="bg-[#F8FAFC] text-[#64748B] font-bold border-b border-[#E2E8F0]">
                      <tr>
                        <th className="py-2.5 px-3">Item / Description</th>
                        <th className="py-2.5 px-2 text-right">Qty</th>
                        <th className="py-2.5 px-2 text-right">Rate</th>
                        <th className="py-2.5 px-3 text-right">Total ({ocrResult?.currency || 'USD'})</th>
                        <th className="py-2.5 px-2 text-center">Audit</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-[#F1F5F9] text-[#0F172A] bg-white">
                      {(ocrResult?.line_items || []).map((item, idx) => (
                        <tr key={idx} className="hover:bg-[#F8FAFC]">
                          <td className="py-2 px-3 font-medium text-[#0F172A]">{item.item_description}</td>
                          <td className="py-2 px-2 text-right font-mono text-slate-600">{item.quantity}</td>
                          <td className="py-2 px-2 text-right font-mono text-slate-600">{item.unit_rate.toFixed(2)}</td>
                          <td className="py-2 px-3 text-right font-mono font-bold text-[#0F172A]">{item.line_total.toFixed(2)}</td>
                          <td className="py-2 px-2 text-center text-[#059669] text-[10px] font-mono">{item.audit_status}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>

                {/* Subtotal & Tax Breakdown Card */}
                {ocrResult && (
                  <div className="p-3.5 bg-[#F8FAFC] rounded-xl border border-[#E2E8F0] grid grid-cols-2 gap-3 text-xs">
                    <div>
                      <div className="text-[10px] text-[#64748B] uppercase font-mono font-bold mb-1">Tax &amp; Levy Breakdown:</div>
                      <div className="space-y-0.5 text-[11px] text-slate-700 font-mono">
                        {Object.entries(ocrResult.tax_breakdown || {}).map(([taxName, amt]) => (
                          <div key={taxName} className="flex justify-between">
                            <span>{taxName}:</span>
                            <span className="font-semibold text-[#0F172A]">{ocrResult.currency || 'USD'} {Number(amt).toFixed(2)}</span>
                          </div>
                        ))}
                      </div>
                    </div>
                    <div className="flex flex-col justify-end text-right space-y-1">
                      <div className="text-xs text-[#64748B]">
                        Subtotal: <strong className="text-[#0F172A] font-mono">{ocrResult.currency || 'USD'} {ocrResult.subtotal_ghs.toFixed(2)}</strong>
                      </div>
                      <div className="text-xs text-[#64748B]">
                        Total Taxes: <strong className="text-[#0284C7] font-mono">{ocrResult.currency || 'USD'} {ocrResult.total_tax_ghs.toFixed(2)}</strong>
                      </div>
                      <div className="text-sm font-bold text-[#059669] pt-1 border-t border-[#E2E8F0]">
                        Total Amount: <span className="font-mono">{ocrResult.currency || 'USD'} {ocrResult.total_amount_ghs.toFixed(2)}</span>
                      </div>
                      {ocrResult.wht_applicable && (
                        <div className="text-[11px] text-amber-700 font-medium">
                          WHT Deducted: {ocrResult.currency || 'USD'} {ocrResult.wht_amount_ghs.toFixed(2)} (Net: {ocrResult.currency || 'USD'} {ocrResult.net_payable_ghs.toFixed(2)})
                        </div>
                      )}
                    </div>
                  </div>
                )}

                {/* Conversion Action Footer */}
                <div className="pt-3 border-t border-[#E2E8F0] flex flex-col sm:flex-row items-center justify-between gap-3">
                  <span className="text-xs text-[#64748B] text-center sm:text-left">
                    {ocrResult?.conversion_callout || 'Draft invoice prepared for Zoho Books, QuickBooks, Xero, Wave, or Sage.'}
                  </span>
                  <button
                    onClick={() => openLeadModalWithTier('Free OCR Pilot')}
                    className="w-full sm:w-auto px-4 py-2 bg-[#0284C7] hover:bg-[#0EA5E9] text-white rounded-xl text-xs font-semibold transition cursor-pointer flex items-center justify-center gap-1.5 shadow-xs"
                  >
                    <span>Start 14-Day Free Pilot</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* 5. ROI & Hours-Saved Calculator */}
      {cfg.show_roi_calculator && (
        <section id="roi-calculator" className="py-20 border-b border-[#E2E8F0] bg-white">
          <div className="max-w-5xl mx-auto px-4 sm:px-6 lg:px-8 space-y-8">
            <div className="text-center max-w-2xl mx-auto space-y-2">
              <span className="text-xs font-bold text-[#059669] uppercase tracking-wider">
                Measurable Return on Investment
              </span>
              <h2 className="text-2xl sm:text-3xl font-bold text-[#0F172A]">
                Calculate How Many Hours S4 Reclaims for Your Firm
              </h2>
              <p className="text-xs sm:text-sm text-[#64748B]">
                Manual document entry consumes up to 60% of junior bookkeepers' billable hours. See your monthly savings:
              </p>
            </div>

            <div className="bg-[#F8FAFC] border border-[#E2E8F0] rounded-2xl p-6 sm:p-8 grid grid-cols-1 lg:grid-cols-12 gap-8 items-center shadow-xs">
              {/* Left: Sliders */}
              <div className="lg:col-span-7 space-y-6">
                <div>
                  <div className="flex items-center justify-between text-xs font-bold text-[#0F172A] mb-2">
                    <span>Number of Business Clients or Entities Managed:</span>
                    <span className="text-sm font-mono text-[#0284C7] bg-[#F0F9FF] px-2.5 py-0.5 rounded border border-[#BAE6FD]">
                      {clientVolume} Entities
                    </span>
                  </div>
                  <input
                    type="range"
                    min="1"
                    max="40"
                    value={clientVolume}
                    onChange={(e) => setClientVolume(Number(e.target.value))}
                    className="w-full h-2 bg-slate-200 rounded-lg appearance-none cursor-pointer accent-[#0284C7]"
                  />
                  <div className="flex justify-between text-[10px] text-slate-500 mt-1 font-mono">
                    <span>1 client</span>
                    <span>20 clients</span>
                    <span>40 clients</span>
                  </div>
                </div>

                <div>
                  <div className="flex items-center justify-between text-xs font-bold text-[#0F172A] mb-2">
                    <span>Average Monthly Receipts / Control Slips per Client:</span>
                    <span className="text-sm font-mono text-[#0284C7] bg-[#F0F9FF] px-2.5 py-0.5 rounded border border-[#BAE6FD]">
                      {monthlyInvoicesPerClient} Slips
                    </span>
                  </div>
                  <input
                    type="range"
                    min="30"
                    max="600"
                    step="10"
                    value={monthlyInvoicesPerClient}
                    onChange={(e) => setMonthlyInvoicesPerClient(Number(e.target.value))}
                    className="w-full h-2 bg-slate-200 rounded-lg appearance-none cursor-pointer accent-[#0284C7]"
                  />
                  <div className="flex justify-between text-[10px] text-slate-500 mt-1 font-mono">
                    <span>30 slips</span>
                    <span>300 slips</span>
                    <span>600 slips</span>
                  </div>
                </div>

                <div className="p-3.5 bg-white rounded-xl border border-[#E2E8F0] text-xs text-[#0F172A] flex items-center gap-3 shadow-xs">
                  <Clock className="w-5 h-5 text-[#0284C7] shrink-0" />
                  <p className="text-[11px] leading-relaxed text-[#64748B]">
                    Your team currently handles approximately <strong className="text-[#0F172A]">{totalMonthlyDocs.toLocaleString()} documents</strong> each month, spending roughly <strong className="text-[#0F172A]">{manualHoursSpent} hours</strong> on repetitive typing.
                  </p>
                </div>
              </div>

              {/* Right: Savings Card */}
              <div className="lg:col-span-5 bg-white p-6 rounded-2xl border border-[#BAE6FD] text-center space-y-4 shadow-sm">
                <span className="text-[11px] font-bold text-[#0284C7] uppercase tracking-wider block">
                  Estimated Monthly Savings
                </span>

                <div className="space-y-1">
                  <div className="text-4xl sm:text-5xl font-black text-[#0F172A] tracking-tight">
                    {hoursSaved} <span className="text-2xl text-[#0284C7] font-bold">Hours</span>
                  </div>
                  <p className="text-xs text-[#64748B]">saved every single month</p>
                </div>

                <div className="pt-2 border-t border-[#E2E8F0]">
                  <p className="text-xs font-semibold text-[#059669]">
                    ≈ GHS {estimatedSavingsGhs.toLocaleString()} Saved / Month
                  </p>
                  <p className="text-[10px] text-slate-500 mt-0.5">
                    Calculated at conservative GHS {hourlyRate}/hr bookkeeping cost
                  </p>
                </div>

                <button
                  onClick={() => openLeadModalWithTier('ROI Savings Pilot')}
                  className="w-full py-3 bg-[#0284C7] hover:bg-[#0EA5E9] text-white rounded-xl text-xs font-bold shadow-xs transition cursor-pointer"
                >
                  Claim These Savings for Your Firm
                </button>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* 6. ERP Integrations Strip */}
      {cfg.show_integrations && (
        <section id="integrations" className="py-16 border-b border-[#E2E8F0] bg-[#F8FAFC]">
          <div className="max-w-6xl mx-auto px-4 text-center space-y-6">
            <p className="text-xs font-bold text-[#64748B] uppercase tracking-wider">
              Connected Directly to Leading Accounting &amp; Treasury Platforms
            </p>

            <div className="flex flex-wrap items-center justify-center gap-4 sm:gap-6">
              <div className="px-5 py-3 rounded-xl bg-white border border-[#E2E8F0] flex items-center gap-2 shadow-xs">
                <span className="text-sm font-bold text-[#0F172A]">Zoho Books</span>
                <span className="text-[10px] text-[#059669] font-mono bg-[#ECFDF5] border border-[#A7F3D0] px-1.5 py-0.5 rounded">
                  1-Click OAuth
                </span>
              </div>
              <div className="px-5 py-3 rounded-xl bg-white border border-[#E2E8F0] flex items-center gap-2 shadow-xs">
                <span className="text-sm font-bold text-[#0F172A]">QuickBooks Online</span>
                <span className="text-[10px] text-[#0284C7] font-mono bg-[#F0F9FF] border border-[#BAE6FD] px-1.5 py-0.5 rounded">
                  OAuth2 Ready
                </span>
              </div>
              <div className="px-5 py-3 rounded-xl bg-white border border-[#E2E8F0] flex items-center gap-2 shadow-xs">
                <span className="text-sm font-bold text-[#0F172A]">Xero</span>
                <span className="text-[10px] text-sky-700 font-mono bg-sky-50 border border-sky-200 px-1.5 py-0.5 rounded">
                  Live
                </span>
              </div>
              <div className="px-5 py-3 rounded-xl bg-white border border-[#E2E8F0] flex items-center gap-2 shadow-xs">
                <span className="text-sm font-bold text-[#0F172A]">Google Drive BYOS</span>
                <span className="text-[10px] text-amber-800 font-mono bg-amber-50 border border-amber-200 px-1.5 py-0.5 rounded">
                  Compliant
                </span>
              </div>
              <div className="px-5 py-3 rounded-xl bg-white border border-[#E2E8F0] flex items-center gap-2 shadow-xs">
                <span className="text-sm font-bold text-[#0F172A]">MTN &amp; Telecel MoMo</span>
                <span className="text-[10px] text-emerald-800 font-mono bg-emerald-50 border border-emerald-200 px-1.5 py-0.5 rounded">
                  Direct Ingest
                </span>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* 7. Anonymized Industry Results & Social Proof (Competitive Moat Safeguarded) */}
      {cfg.show_social_proof && (
        <section className="py-20 border-b border-[#E2E8F0] bg-[#F8FAFC]">
          <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 space-y-12">
            <div className="text-center max-w-2xl mx-auto space-y-2">
              <span className="text-xs font-bold text-[#0284C7] uppercase tracking-wider">
                Proven Track Record
              </span>
              <h2 className="text-2xl sm:text-3xl font-bold text-[#0F172A]">
                Trusted by Top Accounting Practices &amp; High-Volume Businesses
              </h2>
              <p className="text-xs sm:text-sm text-[#64748B] leading-relaxed">
                Real operational benchmarks across hospitality, retail, and accounting advisory firms worldwide.
              </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
              <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 space-y-4 shadow-xs">
                <div className="flex items-center gap-2 text-[#0284C7]">
                  <Award className="w-5 h-5" />
                  <span className="text-xs font-bold uppercase tracking-wider">Hospitality &amp; Hotel Linen</span>
                </div>
                <h3 className="text-sm font-bold text-[#0F172A] leading-snug">
                  "4 Days of Linen Reconciliation Cut to 15 Minutes"
                </h3>
                <p className="text-xs text-[#64748B] leading-relaxed">
                  A multi-property hospitality group processing over 800 monthly multi-item laundry control chits eliminated manual keying and discrepancy arguments with suppliers.
                </p>
                <div className="pt-2 border-t border-[#E2E8F0] flex items-center justify-between text-[11px] text-slate-500 font-mono">
                  <span>Reconciliation: 100%</span>
                  <span>Discrepancy: Tracked</span>
                </div>
              </div>

              <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 space-y-4 shadow-xs">
                <div className="flex items-center gap-2 text-[#0284C7]">
                  <Building2 className="w-5 h-5" />
                  <span className="text-xs font-bold uppercase tracking-wider">Audit &amp; CPA Practice</span>
                </div>
                <h3 className="text-sm font-bold text-[#0F172A] leading-snug">
                  "28 Client Entities Automated Without Adding Staff"
                </h3>
                <p className="text-xs text-[#64748B] leading-relaxed">
                  An accounting advisory firm automated vendor bill processing, receipts, and client clarification emails for their entire client portfolio on Zoho Books.
                </p>
                <div className="pt-2 border-t border-[#E2E8F0] flex items-center justify-between text-[11px] text-slate-500 font-mono">
                  <span>Client Portfolio: 28</span>
                  <span>Ledger Duplicates: 0</span>
                </div>
              </div>

              <div className="bg-white border border-[#E2E8F0] rounded-2xl p-6 space-y-4 shadow-xs">
                <div className="flex items-center gap-2 text-[#059669]">
                  <TrendingUp className="w-5 h-5" />
                  <span className="text-xs font-bold uppercase tracking-wider">Multi-Branch Retail &amp; MoMo</span>
                </div>
                <h3 className="text-sm font-bold text-[#0F172A] leading-snug">
                  "GHS 1.4M in Monthly Cash &amp; MoMo Reconciled"
                </h3>
                <p className="text-xs text-[#64748B] leading-relaxed">
                  Direct ingestion of mobile money statements matched suspense disbursements directly against petty cash receipts with automatic statutory VAT calculation.
                </p>
                <div className="pt-2 border-t border-[#E2E8F0] flex items-center justify-between text-[11px] text-slate-500 font-mono">
                  <span>Accuracy: 99.4%</span>
                  <span>Posting: 1-Click</span>
                </div>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* 8. Pricing & Pilot Packages (Toggable) */}
      {cfg.show_pricing && (
        <section id="pricing" className="py-20 border-b border-[#E2E8F0] bg-white">
          <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 space-y-12">
            <div className="text-center max-w-2xl mx-auto space-y-2">
              <span className="text-xs font-bold text-[#059669] uppercase tracking-wider">
                Transparent Value Tiers
              </span>
              <h2 className="text-2xl sm:text-3xl font-bold text-[#0F172A]">
                Simple, High-ROI Plans Built for Your Scale
              </h2>
              <p className="text-xs sm:text-sm text-[#64748B] leading-relaxed">
                Start with a zero-risk 14-day free pilot. Scale seamlessly as your client volume grows.
              </p>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-3 gap-8">
              {(cfg.pricing_tiers || []).map((tier) => (
                <div
                  key={tier.id}
                  className={`rounded-2xl p-6 flex flex-col justify-between space-y-6 relative transition ${
                    tier.is_popular
                      ? 'bg-[#F0F9FF]/40 border-2 border-[#0284C7] shadow-md ring-2 ring-[#0284C7]/10'
                      : 'bg-white border border-[#E2E8F0] hover:border-slate-300 shadow-xs'
                  }`}
                >
                  {tier.badge && (
                    <div className="absolute -top-3 left-6">
                      <span className="px-2.5 py-0.5 rounded-full text-[10px] font-bold uppercase tracking-wider bg-[#0284C7] text-white shadow-xs">
                        {tier.badge}
                      </span>
                    </div>
                  )}

                  <div className="space-y-3">
                    <h3 className="text-base font-bold text-[#0F172A]">{tier.title}</h3>
                    <p className="text-xs text-[#64748B] leading-relaxed min-h-[36px]">
                      {tier.subtitle}
                    </p>

                    <div className="pt-2">
                      <div className="text-2xl font-black text-[#0F172A]">{tier.price_display}</div>
                      <div className="text-[11px] text-[#64748B] font-mono">{tier.period}</div>
                    </div>

                    <div className="pt-4 border-t border-[#E2E8F0] space-y-2.5">
                      {tier.features.map((feat, fIdx) => (
                        <div key={fIdx} className="flex items-start gap-2 text-xs text-slate-700">
                          <Check className="w-3.5 h-3.5 text-[#059669] shrink-0 mt-0.5" />
                          <span>{feat}</span>
                        </div>
                      ))}
                    </div>
                  </div>

                  <button
                    onClick={() => {
                      if (tier.cta_action === 'whatsapp') {
                        window.open(whatsappUrl, '_blank');
                      } else {
                        openLeadModalWithTier(tier.title, tier.id);
                      }
                    }}
                    className={`w-full py-2.5 rounded-xl text-xs font-bold transition cursor-pointer flex items-center justify-center gap-1.5 ${
                      tier.is_popular
                        ? 'bg-[#0284C7] hover:bg-[#0EA5E9] text-white shadow-xs'
                        : 'bg-white hover:bg-slate-50 text-[#0F172A] border border-[#CBD5E1]'
                    }`}
                  >
                    <span>{tier.cta_text}</span>
                    <ArrowRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              ))}
            </div>
          </div>
        </section>
      )}

      {/* 9. Objection-Buster FAQ Section (Toggable) */}
      {cfg.show_faq && (
        <section id="faq" className="py-20 border-b border-[#E2E8F0] bg-[#F8FAFC]">
          <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 space-y-8">
            <div className="text-center max-w-2xl mx-auto space-y-2">
              <span className="text-xs font-bold text-[#0284C7] uppercase tracking-wider">
                Frequently Asked Questions
              </span>
              <h2 className="text-2xl sm:text-3xl font-bold text-[#0F172A]">
                Everything You Need to Know Before Getting Started
              </h2>
            </div>

            <div className="space-y-3">
              {(cfg.faq_items || []).map((faq, idx) => {
                const isOpen = openFaqIndex === idx;
                return (
                  <div
                    key={idx}
                    className="bg-white border border-[#E2E8F0] rounded-xl overflow-hidden shadow-xs transition"
                  >
                    <button
                      type="button"
                      onClick={() => setOpenFaqIndex(isOpen ? null : idx)}
                      className="w-full text-left px-5 py-4 flex items-center justify-between gap-4 cursor-pointer text-xs sm:text-sm font-bold text-[#0F172A] hover:text-[#0284C7] transition"
                    >
                      <span className="flex items-center gap-2">
                        <HelpCircle className="w-4 h-4 text-[#0284C7] shrink-0" />
                        <span>{faq.question}</span>
                      </span>
                      <ChevronDown
                        className={`w-4 h-4 text-slate-400 transition-transform ${isOpen ? 'rotate-180 text-[#0284C7]' : ''}`}
                      />
                    </button>
                    {isOpen && (
                      <div className="px-5 pb-4 pt-1 text-xs text-[#64748B] leading-relaxed border-t border-[#F1F5F9]">
                        {faq.answer}
                      </div>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </section>
      )}

      {/* 10. Call To Action Footer Banner */}
      {cfg.show_cta_banner && (
        <section className="py-20 bg-gradient-to-tr from-[#0284C7] to-[#0EA5E9] text-center border-b border-[#E2E8F0] text-white shadow-lg shadow-[#0284C7]/20">
          <div className="max-w-3xl mx-auto px-4 space-y-6">
            <h2 className="text-2xl sm:text-4xl font-bold text-white tracking-tight">
              Ready to Eliminate Manual Ingestion This Week?
            </h2>
            <p className="text-xs sm:text-sm text-sky-100 leading-relaxed">
              Join forward-thinking accounting firms and businesses eliminating manual data entry. We'll run a sample batch of your documents for free.
            </p>
            <div className="pt-2 flex flex-col sm:flex-row items-center justify-center gap-3">
              <button
                onClick={() => openLeadModalWithTier('Free Automation Walkthrough')}
                className="px-6 py-3 bg-white hover:bg-slate-50 text-[#0284C7] rounded-xl text-xs sm:text-sm font-bold shadow-sm transition cursor-pointer"
              >
                Book Your Free Automation Walkthrough
              </button>
              <a
                href="mailto:support@service4gh.com"
                className="px-5 py-3 bg-[#0369A1] hover:bg-[#075985] text-white border border-sky-300/40 rounded-xl text-xs sm:text-sm font-semibold transition flex items-center gap-2"
              >
                <MessageSquare className="w-3.5 h-3.5" />
                <span>Contact Support (support@service4gh.com)</span>
              </a>
            </div>
          </div>
        </section>
      )}

      {/* 11. Footer */}
      <footer className="py-8 bg-white border-t border-[#E2E8F0] text-[#64748B] text-xs">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-4 text-center sm:text-left">
          <p>© 2026 S4 Automations. S4 Automations is a service run by Service 4 Limited Company. All rights reserved. Bank-Grade Security &amp; TLS 1.3 Certified.</p>
          <div className="flex flex-wrap items-center justify-center gap-4 text-slate-500 text-xs font-medium">
            <a
              href="/privacy.html"
              onClick={(e) => {
                if (onOpenPrivacy) {
                  e.preventDefault();
                  onOpenPrivacy();
                }
              }}
              className="hover:text-[#0284C7] transition"
            >
              Privacy Policy
            </a>
            {cfg.show_ocr_sandbox && (
              <>
                <span>•</span>
                <a href="#ocr-sandbox" className="hover:text-[#0F172A] transition">
                  Live OCR Sandbox
                </a>
              </>
            )}
            {cfg.show_roi_calculator && (
              <>
                <span>•</span>
                <a href="#roi-calculator" className="hover:text-[#0F172A] transition">
                  ROI Calculator
                </a>
              </>
            )}
            {cfg.show_client_portal_link && onOpenPortal && (
              <>
                <span>•</span>
                <button
                  onClick={onOpenPortal}
                  className="hover:text-[#0284C7] transition cursor-pointer"
                >
                  Client Portal
                </button>
              </>
            )}
          </div>
        </div>
      </footer>

      {/* 12. Instant 14-Day Free Pilot Provisioning Modal */}
      {isLeadModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center p-4 bg-slate-900/40 backdrop-blur-xs animate-in fade-in">
          <div className="bg-white border border-[#E2E8F0] rounded-2xl w-full max-w-lg shadow-2xl overflow-hidden p-6 space-y-4 text-[#0F172A]">
            <div className="flex items-center justify-between pb-3 border-b border-[#E2E8F0]">
              <div className="flex items-center gap-2">
                <Zap className="w-5 h-5 text-[#0284C7]" />
                <h3 className="text-base font-bold text-[#0F172A]">
                  {pilotProvisioned
                    ? 'Pilot Active & Provisioned'
                    : modalTargetTier
                    ? `Start 14-Day Free Pilot: ${modalTargetTier}`
                    : 'Start 14-Day Free Pilot (Instant Access)'}
                </h3>
              </div>
              <button
                onClick={() => {
                  setIsLeadModalOpen(false);
                  setPilotProvisioned(null);
                  setLeadSuccessMessage('');
                }}
                className="text-slate-400 hover:text-slate-700 cursor-pointer transition"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {pilotProvisioned ? (
              <div className="py-4 space-y-4 text-center animate-in zoom-in-95">
                <div className="w-14 h-14 mx-auto rounded-full bg-emerald-50 border border-emerald-200 flex items-center justify-center">
                  <CheckCircle2 className="w-8 h-8 text-emerald-600" />
                </div>
                <div>
                  <h4 className="text-lg font-bold text-[#0F172A]">Your Autonomous AP Pilot is Live!</h4>
                  <p className="text-xs text-slate-600 max-w-sm mx-auto mt-1 leading-relaxed">
                    We provisioned <strong>{pilotProvisioned.organization.name}</strong> with <strong>50 complimentary vendor bills</strong> valid for 14 days.
                  </p>
                </div>

                {/* Assigned Dedicated Inbound Email Card */}
                <div className="p-3.5 bg-white rounded-xl border border-[#BAE6FD] text-left space-y-1.5 shadow-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-[10px] font-mono uppercase text-[#0284C7] font-bold">
                      Your Dedicated Inbound AP Email:
                    </span>
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard.writeText(pilotProvisioned.inbound_email);
                        setHasCopiedEmail(true);
                        setTimeout(() => setHasCopiedEmail(false), 2000);
                      }}
                      className="inline-flex items-center gap-1 text-[11px] text-slate-600 hover:text-slate-900 bg-slate-100 hover:bg-slate-200 border border-slate-200 px-2 py-0.5 rounded cursor-pointer transition"
                    >
                      <Copy className="w-3 h-3 text-[#0284C7]" />
                      <span>{hasCopiedEmail ? 'Copied!' : 'Copy'}</span>
                    </button>
                  </div>
                  <p className="font-mono text-sm font-bold text-[#0284C7] break-all">
                    {pilotProvisioned.inbound_email}
                  </p>
                  <p className="text-[11px] text-slate-500">
                    Forward any vendor bill or paper receipt to this email to trigger automatic AI extraction and 3-way matching.
                  </p>
                </div>

                <div className="pt-2">
                  <button
                    onClick={() => {
                      setIsLeadModalOpen(false);
                      setPilotProvisioned(null);
                    }}
                    className="w-full py-3 bg-[#0284C7] hover:bg-[#0EA5E9] text-white rounded-xl text-xs sm:text-sm font-bold shadow-md shadow-[#0284C7]/20 transition cursor-pointer flex items-center justify-center gap-2"
                  >
                    <span>Launch Your Live Workspace</span>
                    <ArrowRight className="w-4 h-4" />
                  </button>
                </div>
              </div>
            ) : (
              <form onSubmit={handleLeadSubmit} className="space-y-3.5">
                <div>
                  <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                    Your Full Name *
                  </label>
                  <input
                    type="text"
                    required
                    value={leadName}
                    onChange={(e) => setLeadName(e.target.value)}
                    placeholder="e.g. Kwesi Boateng"
                    className="w-full bg-white border border-[#CBD5E1] rounded-xl px-3 py-2 text-xs text-[#0F172A] placeholder-slate-400 focus:outline-none focus:border-[#0284C7] focus:ring-1 focus:ring-[#0284C7]"
                  />
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                      Work Email *
                    </label>
                    <input
                      type="email"
                      required
                      value={leadEmail}
                      onChange={(e) => setLeadEmail(e.target.value)}
                      placeholder="k.boateng@company.com"
                      className="w-full bg-white border border-[#CBD5E1] rounded-xl px-3 py-2 text-xs text-[#0F172A] placeholder-slate-400 focus:outline-none focus:border-[#0284C7] focus:ring-1 focus:ring-[#0284C7]"
                    />
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                      Phone / Telegram *
                    </label>
                    <input
                      type="text"
                      required
                      value={leadPhone}
                      onChange={(e) => setLeadPhone(e.target.value)}
                      placeholder="+233 24 000 0000"
                      className="w-full bg-white border border-[#CBD5E1] rounded-xl px-3 py-2 text-xs text-[#0F172A] placeholder-slate-400 focus:outline-none focus:border-[#0284C7] focus:ring-1 focus:ring-[#0284C7]"
                    />
                  </div>
                </div>

                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                      Target AI Agent
                    </label>
                    <select
                      value={interestedAgent}
                      onChange={(e) => setInterestedAgent(e.target.value)}
                      className="w-full bg-white border border-[#CBD5E1] rounded-xl px-2.5 py-2 text-xs text-[#0F172A] focus:outline-none focus:border-[#0284C7] focus:ring-1 focus:ring-[#0284C7]"
                    >
                      <option value="f-ap">F-AP: Accounts Payable Agent (GHS 500/mo)</option>
                      <option value="ar">AR: Accounts Receivable Agent (GHS 500/mo)</option>
                      <option value="fleet">All 4 Autonomous Agents Fleet (GHS 1,500/mo)</option>
                    </select>
                  </div>
                  <div>
                    <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                      Target Accounting ERP
                    </label>
                    <select
                      value={targetErp}
                      onChange={(e) => setTargetErp(e.target.value)}
                      className="w-full bg-white border border-[#CBD5E1] rounded-xl px-2.5 py-2 text-xs text-[#0F172A] focus:outline-none focus:border-[#0284C7] focus:ring-1 focus:ring-[#0284C7]"
                    >
                      <option value="zoho_books">Zoho Books</option>
                      <option value="quickbooks_online">QuickBooks Online</option>
                      <option value="xero">Xero</option>
                      <option value="odoo">Odoo</option>
                      <option value="sage_or_other">Sage / Other</option>
                    </select>
                  </div>
                </div>

                <div>
                  <label className="block text-[11px] font-semibold text-slate-700 mb-1">
                    Company / Firm Name <span className="text-slate-400 font-normal">(Optional)</span>
                  </label>
                  <input
                    type="text"
                    value={leadCompany}
                    onChange={(e) => setLeadCompany(e.target.value)}
                    placeholder="e.g. Boateng &amp; Co. Advisory"
                    className="w-full bg-white border border-[#CBD5E1] rounded-xl px-3 py-2 text-xs text-[#0F172A] placeholder-slate-400 focus:outline-none focus:border-[#0284C7] focus:ring-1 focus:ring-[#0284C7]"
                  />
                </div>

                <div className="pt-1">
                  <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={isFirm}
                      onChange={(e) => setIsFirm(e.target.checked)}
                      className="rounded border-[#CBD5E1] text-[#0284C7] accent-[#0284C7] focus:ring-0"
                    />
                    <span>We are an Accounting / Bookkeeping / Audit Firm</span>
                  </label>
                </div>

                <button
                  type="submit"
                  disabled={isSubmittingLead}
                  className="w-full py-2.5 bg-[#0284C7] hover:bg-[#0EA5E9] text-white rounded-xl text-xs font-bold shadow-sm transition cursor-pointer disabled:opacity-50 flex items-center justify-center gap-1.5"
                >
                  <Zap className="w-4 h-4 text-white" />
                  <span>{isSubmittingLead ? 'Provisioning Pilot...' : 'Start 14-Day Free Pilot Now'}</span>
                </button>
              </form>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
