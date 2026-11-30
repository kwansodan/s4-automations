import React, { useState } from 'react';
import { useAutomation } from '../../context/AutomationContext';
import { useClient } from '../../context/ClientContext';
import { useErrors } from '../../context/ErrorContext';
import { PlayCircle, X, AlertCircle, Terminal, Loader2 } from 'lucide-react';
import { ApiError } from '../../lib/api';

export const PipelineModal: React.FC = () => {
  const {
    isPipelineModalOpen,
    setIsPipelineModalOpen,
    selectedMonth,
    selectedYear,
    runPipeline,
    catalog,
  } = useAutomation();
  const { clients } = useClient();
  const { openDebugDrawer } = useErrors();

  // Dynamically derive available clients from configured client organizations & Zoho Contacts
  const availableClients = React.useMemo(() => {
    const clientsMap = new Map<string, { slug: string; name: string }>();

    // 1. Configured Client Organizations
    if (clients && clients.length > 0) {
      for (const c of clients) {
        if (c.id && !clientsMap.has(c.id)) {
          clientsMap.set(c.id, { slug: c.id, name: c.name });
        }
      }
    }

    // 2. Zoho Contacts
    if (catalog?.contacts && catalog.contacts.length > 0) {
      for (const c of catalog.contacts) {
        const name = c.company_name || c.contact_name;
        const slug = (c.contact_name || name).toLowerCase().replace(/[\s-]+/g, '_').replace(/[^\w]/g, '');
        if (name && !clientsMap.has(slug)) {
          clientsMap.set(slug, { slug, name });
        }
      }
    }

    return Array.from(clientsMap.values());
  }, [clients, catalog]);

  const [selectedSlugs, setSelectedSlugs] = useState<string[]>([]);
  const [month, setMonth] = useState(selectedMonth);
  const [year, setYear] = useState(selectedYear);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [modalError, setModalError] = useState<{
    message: string;
    status?: number;
    traceback?: string;
    troubleshootingHint?: string;
  } | null>(null);

  // Initialize selectedSlugs whenever availableClients updates
  React.useEffect(() => {
    if (availableClients.length > 0) {
      setSelectedSlugs(availableClients.map((c) => c.slug));
    } else {
      setSelectedSlugs([]);
    }
  }, [availableClients]);

  if (!isPipelineModalOpen) return null;

  const toggleSlug = (slug: string) => {
    if (selectedSlugs.includes(slug)) {
      setSelectedSlugs(selectedSlugs.filter((s) => s !== slug));
    } else {
      setSelectedSlugs([...selectedSlugs, slug]);
    }
  };

  const handleClose = () => {
    if (isSubmitting) return;
    setModalError(null);
    setIsPipelineModalOpen(false);
  };

  const handleExecute = async (e: React.FormEvent) => {
    e.preventDefault();
    setModalError(null);
    setIsSubmitting(true);
    try {
      const isAllSelected =
        availableClients.length === 0 || selectedSlugs.length === availableClients.length;
      await runPipeline({
        month,
        year,
        client_slugs: isAllSelected ? null : selectedSlugs,
      });
      // runPipeline closes modal on success

    } catch (err: any) {
      if (err instanceof ApiError) {
        setModalError({
          message: err.message,
          status: err.status,
          traceback: err.traceback,
          troubleshootingHint: err.troubleshootingHint,
        });
      } else {
        setModalError({
          message: err?.message || 'An unexpected error occurred while dispatching the OCR pipeline.',
        });
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 bg-slate-900/40 backdrop-blur-xs flex items-center justify-center p-4 z-50 animate-in fade-in">
      <div className="w-full max-w-lg bg-white border border-[#E2E8F0] rounded-2xl p-6 shadow-2xl animate-in zoom-in-95 max-h-[90vh] overflow-y-auto custom-scrollbar text-[#0F172A]">
        
        {/* Header */}
        <div className="flex items-center justify-between pb-3 border-b border-[#E2E8F0] mb-4">
          <div className="flex items-center gap-2">
            <PlayCircle className="w-5 h-5 text-[#0284C7]" />
            <h2 className="text-base font-bold text-[#0F172A]">Trigger Vision OCR Daily Ingestion</h2>
          </div>
          <button
            onClick={handleClose}
            disabled={isSubmitting}
            className="text-slate-400 hover:text-slate-700 p-1 rounded cursor-pointer transition disabled:opacity-50"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Modal Inline Error Banner */}
        {modalError && (
          <div className="mb-4 bg-[#FFF1F2] border border-[#FECDD3] rounded-xl p-3.5 space-y-2 animate-in fade-in text-rose-950">
            <div className="flex items-start gap-2.5">
              <AlertCircle className="w-4 h-4 text-rose-600 shrink-0 mt-0.5" />
              <div className="flex-1 min-w-0">
                <div className="flex items-center gap-2">
                  <span className="text-xs font-bold text-rose-900">Pipeline Dispatch Failed</span>
                  {modalError.status && (
                    <span className="text-[10px] bg-rose-100 text-rose-800 font-mono px-1.5 py-0.5 rounded border border-rose-300">
                      HTTP {modalError.status}
                    </span>
                  )}
                </div>
                <p className="text-xs text-rose-800 mt-1">{modalError.message}</p>
                {modalError.troubleshootingHint && (
                  <p className="text-[11px] text-rose-700 font-mono mt-1">
                    💡 Hint: {modalError.troubleshootingHint}
                  </p>
                )}
              </div>
            </div>

            {modalError.traceback && (
              <details className="text-[10px] font-mono text-rose-900 bg-white p-2 rounded border border-rose-200">
                <summary className="cursor-pointer text-rose-700 hover:text-rose-900 font-semibold select-none">
                  View Server Traceback
                </summary>
                <pre className="mt-1.5 whitespace-pre-wrap overflow-x-auto max-h-36 custom-scrollbar text-rose-800">
                  {modalError.traceback}
                </pre>
              </details>
            )}

            <div className="flex justify-end pt-1">
              <button
                type="button"
                onClick={() => openDebugDrawer('errors')}
                className="flex items-center gap-1 text-[11px] text-[#0284C7] hover:underline font-medium cursor-pointer"
              >
                <Terminal className="w-3 h-3" />
                <span>Open in Debug Inspector</span>
              </button>
            </div>
          </div>
        )}

        <form onSubmit={handleExecute} className="space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Target Billing Month</label>
              <input
                type="text"
                value={month}
                onChange={(e) => setMonth(e.target.value)}
                disabled={isSubmitting}
                className="w-full bg-white border border-[#CBD5E1] rounded-lg px-3 py-2 text-xs text-[#0F172A] focus:outline-none focus:border-[#0284C7] focus:ring-1 focus:ring-[#0284C7] disabled:opacity-50"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Target Year</label>
              <input
                type="number"
                value={year}
                onChange={(e) => setYear(Number(e.target.value))}
                disabled={isSubmitting}
                className="w-full bg-white border border-[#CBD5E1] rounded-lg px-3 py-2 text-xs text-[#0F172A] focus:outline-none focus:border-[#0284C7] focus:ring-1 focus:ring-[#0284C7] disabled:opacity-50"
              />
            </div>
          </div>

          <div>
            <div className="flex items-center justify-between mb-1.5">
              <label className="text-xs font-semibold text-slate-700">Filter Hotels / Clients</label>
              {availableClients.length > 0 && (
                <button
                  type="button"
                  onClick={() =>
                    setSelectedSlugs(
                      selectedSlugs.length === availableClients.length
                        ? []
                        : availableClients.map((h) => h.slug)
                    )
                  }
                  disabled={isSubmitting}
                  className="text-[11px] text-[#0284C7] hover:underline cursor-pointer disabled:opacity-50 font-medium"
                >
                  {selectedSlugs.length === availableClients.length ? 'Deselect All' : 'Select All'}
                </button>
              )}
            </div>
            {availableClients.length > 0 ? (
              <div className="space-y-1.5 max-h-44 overflow-y-auto bg-[#F8FAFC] p-2.5 rounded-xl border border-[#E2E8F0] custom-scrollbar">
                {availableClients.map((hotel) => {
                  const checked = selectedSlugs.includes(hotel.slug);
                  return (
                    <label
                      key={hotel.slug}
                      className="flex items-center justify-between p-2 rounded-lg hover:bg-white border border-transparent hover:border-[#E2E8F0] cursor-pointer transition"
                    >
                      <div className="flex items-center gap-2">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleSlug(hotel.slug)}
                          disabled={isSubmitting}
                          className="w-4 h-4 rounded border-[#CBD5E1] text-[#0284C7] accent-[#0284C7] focus:ring-[#0284C7]"
                        />
                        <span className="text-xs font-medium text-[#0F172A]">{hotel.name}</span>
                      </div>
                      <span className="text-[10px] font-mono text-slate-500">{hotel.slug}</span>
                    </label>
                  );
                })}
              </div>
            ) : (
              <div className="p-3 bg-[#F8FAFC] rounded-xl border border-[#E2E8F0] text-xs text-slate-600 flex items-center gap-2.5">
                <span className="text-base">📁</span>
                <span>
                  <strong>All Google Drive Client Folders:</strong> Automatic discovery mode. The pipeline will scan every client folder located in Google Drive for {month} {year}.
                </span>
              </div>
            )}
          </div>

          <div className="bg-[#F0F9FF] border border-[#BAE6FD] rounded-xl p-3 text-[11px] text-[#0284C7]">
            💡 The pipeline will scan Google Drive for handwritten slips, execute Gemini 3.6 Flash structured JSON extraction, and append new line-items to Google Sheets Tab 1 & Tab 2.
          </div>

          <div className="flex justify-end gap-2 pt-3 border-t border-[#E2E8F0]">
            <button
              type="button"
              onClick={handleClose}
              disabled={isSubmitting}
              className="px-3 py-1.5 text-xs text-slate-600 hover:text-[#0F172A] hover:bg-slate-100 rounded-lg border border-[#E2E8F0] transition cursor-pointer disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={selectedSlugs.length === 0 || isSubmitting}
              className="flex items-center gap-1.5 px-4 py-2 text-xs font-bold bg-[#0284C7] hover:bg-[#0EA5E9] text-white rounded-lg transition shadow-xs cursor-pointer disabled:opacity-50"
            >
              {isSubmitting ? (
                <>
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  <span>Starting Pipeline...</span>
                </>
              ) : (
                <>
                  <PlayCircle className="w-3.5 h-3.5" />
                  <span>Start OCR Ingestion</span>
                </>
              )}
            </button>
          </div>
        </form>

      </div>
    </div>
  );
};
