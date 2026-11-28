import React, { useEffect, useState, useCallback } from 'react';
import {
  CreditCard,
  Zap,
  CheckCircle2,
  Clock,
  AlertTriangle,
  RefreshCw,
  TrendingUp,
  ShieldCheck,
  Smartphone,
  ExternalLink,
  Layers,
  ArrowUpRight,
  FileText,
  DollarSign,
  Plus,
} from 'lucide-react';
import {
  fetchClientBillingStatus,
  fetchCustomerPayments,
  ClientBillingStatusResponse,
  CustomerPayment,
} from '../../lib/api';
import { BuyBoosterPackModal } from './BuyBoosterPackModal';

interface CustomerBillingTabProps {
  clientId: string;
  organizationId?: string;
}

export const CustomerBillingTab: React.FC<CustomerBillingTabProps> = ({
  clientId,
  organizationId = 's4_advisory',
}) => {
  const [data, setData] = useState<ClientBillingStatusResponse | null>(null);
  const [payments, setPayments] = useState<CustomerPayment[]>([]);
  const [isLoading, setIsLoading] = useState(true);
  const [error, setError] = useState('');
  const [isBoosterOpen, setIsBoosterOpen] = useState(false);

  const loadBillingData = useCallback(async () => {
    setIsLoading(true);
    setError('');
    try {
      const res = await fetchClientBillingStatus(clientId);
      setData(res);

      const targetOrg = res.quota?.organization_id || organizationId;
      const payRes = await fetchCustomerPayments(targetOrg);
      setPayments(payRes.payments || []);
    } catch (err: any) {
      setError(err.message || 'Failed loading subscription and billing status.');
    } finally {
      setIsLoading(false);
    }
  }, [clientId, organizationId]);

  useEffect(() => {
    loadBillingData();
  }, [loadBillingData]);

  if (isLoading) {
    return (
      <div className="py-16 text-center text-[#64748B] flex flex-col items-center justify-center space-y-3">
        <RefreshCw className="w-6 h-6 animate-spin text-sky-600" />
        <p className="text-sm">Loading billing and quota status...</p>
      </div>
    );
  }

  if (error || !data) {
    return (
      <div className="p-6 bg-rose-50 border border-rose-200 rounded-2xl text-rose-700 space-y-3">
        <div className="flex items-center gap-2 font-bold">
          <AlertTriangle className="w-5 h-5" />
          <span>Billing Service Unavailable</span>
        </div>
        <p className="text-xs">{error || 'Could not retrieve billing status.'}</p>
        <button
          onClick={loadBillingData}
          className="px-3.5 py-1.5 bg-rose-600 text-white text-xs font-bold rounded-xl"
        >
          Retry
        </button>
      </div>
    );
  }

  const { quota, booster_options, available_plans } = data;
  const isTrial = quota.subscription_status === 'TRIALING';
  const isPastDue = quota.subscription_status === 'PAST_DUE';
  const isOverQuota = quota.is_over_quota;

  const usagePercent = Math.min(100, quota.usage_percentage);
  const progressColor =
    usagePercent > 90
      ? 'bg-rose-500'
      : usagePercent > 70
      ? 'bg-amber-500'
      : 'bg-emerald-500';

  return (
    <div className="space-y-6 animate-in fade-in duration-200">
      {/* Top Banner Alert if Warning or Over Quota */}
      {isOverQuota ? (
        <div className="p-4 bg-rose-50 border border-rose-200 rounded-2xl flex items-center justify-between text-rose-800">
          <div className="flex items-center gap-3">
            <AlertTriangle className="w-5 h-5 text-rose-600 shrink-0" />
            <div>
              <div className="text-xs font-bold uppercase tracking-wide">
                Monthly Allowance & Boosters Exhausted
              </div>
              <p className="text-xs text-rose-700">
                Inbound bill processing is paused. Add a rollover booster pack to resume automated 3-way matching.
              </p>
            </div>
          </div>
          <button
            onClick={() => setIsBoosterOpen(true)}
            className="px-4 py-2 bg-rose-600 hover:bg-rose-700 text-white text-xs font-bold rounded-xl shadow-xs shrink-0 transition-colors"
          >
            Top Up Now
          </button>
        </div>
      ) : quota.warning_needed ? (
        <div className="p-4 bg-amber-50 border border-amber-200 rounded-2xl flex items-center justify-between text-amber-900">
          <div className="flex items-center gap-3">
            <AlertTriangle className="w-5 h-5 text-amber-600 shrink-0" />
            <div>
              <div className="text-xs font-bold uppercase tracking-wide">
                Approaching Monthly Quota Limit (80%+)
              </div>
              <p className="text-xs text-amber-800">
                You have used {quota.monthly_processed} of your {quota.monthly_allowance} monthly bill allowance.
              </p>
            </div>
          </div>
          <button
            onClick={() => setIsBoosterOpen(true)}
            className="px-4 py-2 bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold rounded-xl shadow-xs shrink-0 transition-colors"
          >
            Add Booster Slips
          </button>
        </div>
      ) : null}

      {/* Main Grid: Plan Summary + Metering Progress */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
        {/* Active Plan Card */}
        <div className="bg-white p-5 rounded-2xl border border-[#E2E8F0] shadow-xs flex flex-col justify-between space-y-4">
          <div>
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-[#64748B] uppercase tracking-wider">
                Current Subscription
              </span>
              <span
                className={`text-[10px] font-bold uppercase px-2 py-0.5 rounded-full ${
                  quota.subscription_status === 'ACTIVE'
                    ? 'bg-emerald-100 text-emerald-800 border border-emerald-200'
                    : quota.subscription_status === 'TRIALING'
                    ? 'bg-sky-100 text-sky-800 border border-sky-200'
                    : 'bg-rose-100 text-rose-800 border border-rose-200'
                }`}
              >
                {quota.subscription_status}
              </span>
            </div>
            <div className="text-2xl font-extrabold text-[#0F172A] mt-2 capitalize">
              {quota.plan_tier} AP Plan
            </div>
            <p className="text-xs text-[#64748B] mt-1">
              Autonomous F-AP agent enabled with OCR extraction & 3-way matching.
            </p>
          </div>

          <div className="pt-3 border-t border-[#E2E8F0] flex items-center justify-between text-xs">
            <span className="text-[#64748B]">Renewal / Expiry Date:</span>
            <span className="font-semibold text-[#0F172A]">
              {quota.renewal_date || 'Ongoing monthly'}
            </span>
          </div>
        </div>

        {/* Live Quota Metering Card */}
        <div className="bg-white p-5 rounded-2xl border border-[#E2E8F0] shadow-xs md:col-span-2 flex flex-col justify-between space-y-4">
          <div>
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold text-[#64748B] uppercase tracking-wider">
                Monthly Document Metering
              </span>
              <span className="text-xs font-semibold text-[#0F172A]">
                {quota.monthly_processed} / {quota.monthly_allowance} processed ({usagePercent}%)
              </span>
            </div>

            {/* Progress Bar */}
            <div className="w-full h-3 bg-slate-100 rounded-full overflow-hidden mt-2.5">
              <div
                className={`h-full ${progressColor} transition-all duration-500 rounded-full`}
                style={{ width: `${usagePercent}%` }}
              />
            </div>

            <div className="grid grid-cols-3 gap-3 mt-4 pt-3 border-t border-[#E2E8F0]">
              <div className="bg-[#F8FAFC] p-2.5 rounded-xl border border-[#E2E8F0] text-center">
                <div className="text-[10px] text-[#64748B] uppercase font-semibold">
                  Included Allowance
                </div>
                <div className="text-base font-bold text-[#0F172A]">
                  {quota.monthly_allowance} bills
                </div>
              </div>

              <div className="bg-emerald-50/50 p-2.5 rounded-xl border border-emerald-100 text-center">
                <div className="text-[10px] text-emerald-700 uppercase font-semibold flex items-center justify-center gap-1">
                  <span>Rollover Boosters</span>
                  <Zap className="w-3 h-3 text-emerald-600" />
                </div>
                <div className="text-base font-extrabold text-emerald-800">
                  +{quota.topup_balance} slips
                </div>
              </div>

              <div className="bg-sky-50/50 p-2.5 rounded-xl border border-sky-100 text-center">
                <div className="text-[10px] text-sky-700 uppercase font-semibold">
                  Total Remaining
                </div>
                <div className="text-base font-extrabold text-sky-800">
                  {quota.total_remaining} bills
                </div>
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between pt-1">
            <span className="text-[11px] text-[#94A3B8]">
              Booster slips never expire and roll over indefinitely across billing cycles.
            </span>
            <button
              onClick={() => setIsBoosterOpen(true)}
              className="px-4 py-2 bg-sky-600 hover:bg-sky-700 text-white text-xs font-bold rounded-xl shadow-xs flex items-center gap-1.5 transition-all"
            >
              <Zap className="w-3.5 h-3.5" />
              <span>Buy Booster Pack</span>
            </button>
          </div>
        </div>
      </div>

      {/* Available Plans Comparison */}
      <div className="space-y-3">
        <h4 className="text-xs font-bold text-[#475569] uppercase tracking-wider">
          Available Subscription Tiers
        </h4>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {available_plans.map((p) => {
            const isCurrent = (quota.plan_tier || '').toLowerCase() === p.id.toLowerCase();
            return (
              <div
                key={p.id}
                className={`p-4 rounded-2xl border transition-all ${
                  isCurrent
                    ? 'border-sky-500 bg-sky-50/30 shadow-xs'
                    : 'border-[#E2E8F0] bg-white hover:border-slate-300'
                }`}
              >
                <div className="flex items-center justify-between">
                  <span className="text-sm font-bold text-[#0F172A]">{p.name}</span>
                  {isCurrent && (
                    <span className="text-[10px] font-bold text-sky-700 bg-sky-100 px-2 py-0.5 rounded-full border border-sky-200">
                      Active Plan
                    </span>
                  )}
                </div>
                <div className="text-xl font-extrabold text-[#0F172A] mt-2">
                  GHS {p.price_ghs.toLocaleString()}
                  <span className="text-xs font-normal text-[#64748B]"> / month</span>
                </div>
                <p className="text-xs text-[#64748B] mt-1.5 min-h-[32px]">
                  {p.description}
                </p>
                <div className="mt-3 pt-3 border-t border-[#E2E8F0] text-xs font-semibold text-[#475569] flex items-center gap-1">
                  <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" />
                  <span>Up to {p.allowance} vendor bills included</span>
                </div>
              </div>
            );
          })}
        </div>
      </div>

      {/* Payment History Ledger */}
      <div className="bg-white rounded-2xl border border-[#E2E8F0] p-5 shadow-xs space-y-3">
        <div className="flex items-center justify-between">
          <div>
            <h4 className="text-sm font-bold text-[#0F172A]">Payment & Tax Receipts</h4>
            <p className="text-xs text-[#64748B]">
              Historical subscription renewals, MoMo payments, and booster pack transactions
            </p>
          </div>
          <span className="text-xs font-semibold text-[#64748B]">
            {payments.length} record(s)
          </span>
        </div>

        {payments.length === 0 ? (
          <div className="py-8 text-center text-xs text-[#94A3B8] border border-dashed border-[#E2E8F0] rounded-xl">
            No historical payments recorded for this organization yet.
          </div>
        ) : (
          <div className="divide-y divide-[#E2E8F0] border border-[#E2E8F0] rounded-xl overflow-hidden text-xs">
            {payments.slice(0, 5).map((pmt) => (
              <div
                key={pmt.id}
                className="p-3 bg-white flex items-center justify-between hover:bg-slate-50 transition-colors"
              >
                <div className="flex items-center gap-3">
                  <div className="w-8 h-8 rounded-lg bg-emerald-50 text-emerald-700 flex items-center justify-center font-bold">
                    <FileText className="w-4 h-4" />
                  </div>
                  <div>
                    <div className="font-bold text-[#0F172A]">
                      {pmt.invoice_number}
                    </div>
                    <div className="text-[11px] text-[#64748B]">
                      {pmt.period_covered} via {pmt.payment_channel}
                    </div>
                  </div>
                </div>

                <div className="text-right">
                  <div className="font-bold text-[#0F172A]">
                    {pmt.currency} {pmt.amount.toLocaleString()}
                  </div>
                  <span className="text-[10px] font-semibold text-emerald-700 uppercase bg-emerald-100 px-1.5 py-0.5 rounded-sm">
                    {pmt.payment_status}
                  </span>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Booster Top-Up Modal */}
      <BuyBoosterPackModal
        isOpen={isBoosterOpen}
        onClose={() => setIsBoosterOpen(false)}
        organizationId={quota.organization_id}
        boosterOptions={booster_options}
        onSuccess={() => {
          setIsBoosterOpen(false);
          loadBillingData();
        }}
      />
    </div>
  );
};
