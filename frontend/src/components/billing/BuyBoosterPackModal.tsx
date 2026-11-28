import React, { useState } from 'react';
import {
  X,
  Zap,
  CheckCircle2,
  ExternalLink,
  ShieldCheck,
  AlertCircle,
  Smartphone,
  CreditCard,
  Layers,
  ArrowRight,
} from 'lucide-react';
import { createCheckoutSession, BoosterOption } from '../../lib/api';

interface BuyBoosterPackModalProps {
  isOpen: boolean;
  onClose: () => void;
  organizationId: string;
  defaultEmail?: string;
  boosterOptions: BoosterOption[];
  onSuccess: () => void;
}

export const BuyBoosterPackModal: React.FC<BuyBoosterPackModalProps> = ({
  isOpen,
  onClose,
  organizationId,
  defaultEmail = '',
  boosterOptions,
  onSuccess,
}) => {
  const [selectedPackId, setSelectedPackId] = useState<string>(
    boosterOptions[0]?.id || 'starter_booster'
  );
  const [email, setEmail] = useState<string>(defaultEmail);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [checkoutUrl, setCheckoutUrl] = useState<string | null>(null);

  if (!isOpen) return null;

  const selectedPack =
    boosterOptions.find((p) => p.id === selectedPackId) || boosterOptions[0];

  const handleCheckout = async () => {
    if (!email || !email.includes('@')) {
      setError('Please provide a valid billing contact email address.');
      return;
    }
    setError('');
    setIsSubmitting(true);
    try {
      const res = await createCheckoutSession({
        organization_id: organizationId,
        email: email.trim(),
        payment_type: 'BOOSTER_PACK',
        booster_pack_id: selectedPack.id,
        slips_count: selectedPack.slips,
        amount_ghs: selectedPack.price_ghs,
        callback_url: window.location.href,
      });

      if (res.authorization_url) {
        if (res.is_mock) {
          // Dev / mock mode instant success
          setCheckoutUrl(res.authorization_url);
          setTimeout(() => {
            onSuccess();
          }, 1500);
        } else {
          // Live Paystack redirect / popup
          window.open(res.authorization_url, '_blank', 'noopener,noreferrer');
          onSuccess();
          onClose();
        }
      } else {
        setError('Checkout session could not be established.');
      }
    } catch (err: any) {
      setError(err.message || 'Failed initializing Paystack checkout session.');
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-xs p-4 animate-in fade-in duration-200">
      <div className="bg-white rounded-2xl max-w-lg w-full border border-[#E2E8F0] shadow-xl overflow-hidden">
        {/* Header */}
        <div className="px-6 py-5 border-b border-[#E2E8F0] flex items-center justify-between bg-gradient-to-r from-sky-50 to-indigo-50/40">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-xl bg-sky-600 text-white flex items-center justify-center shadow-xs">
              <Zap className="w-5 h-5" />
            </div>
            <div>
              <h3 className="text-base font-bold text-[#0F172A]">
                Top Up Rollover Booster Pack
              </h3>
              <p className="text-xs text-[#64748B]">
                Slips roll over indefinitely and never expire
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="text-[#94A3B8] hover:text-[#0F172A] p-1.5 rounded-lg hover:bg-white/80 transition-colors"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Content */}
        <div className="p-6 space-y-5">
          {error && (
            <div className="p-3 bg-rose-50 border border-rose-200 rounded-xl text-xs text-rose-700 flex items-center gap-2">
              <AlertCircle className="w-4 h-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {checkoutUrl && (
            <div className="p-3 bg-emerald-50 border border-emerald-200 rounded-xl text-xs text-emerald-800 flex items-center gap-2">
              <CheckCircle2 className="w-4 h-4 shrink-0 text-emerald-600" />
              <span>Mock payment simulated successfully. Updating your active quota balance.</span>
            </div>
          )}

          {/* Package Selection */}
          <div className="space-y-2.5">
            <label className="text-xs font-semibold text-[#475569] uppercase tracking-wider">
              Select Package Tier
            </label>
            <div className="grid grid-cols-1 gap-2.5">
              {boosterOptions.map((pack) => {
                const isSelected = pack.id === selectedPackId;
                return (
                  <button
                    key={pack.id}
                    type="button"
                    onClick={() => setSelectedPackId(pack.id)}
                    className={`p-3.5 rounded-xl border text-left flex items-center justify-between transition-all ${
                      isSelected
                        ? 'border-sky-600 bg-sky-50/50 shadow-xs'
                        : 'border-[#E2E8F0] hover:border-slate-300 bg-white'
                    }`}
                  >
                    <div className="flex items-center gap-3">
                      <div
                        className={`w-5 h-5 rounded-full border flex items-center justify-center ${
                          isSelected
                            ? 'border-sky-600 bg-sky-600 text-white'
                            : 'border-slate-300'
                        }`}
                      >
                        {isSelected && <div className="w-2 h-2 rounded-full bg-white" />}
                      </div>
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="text-sm font-bold text-[#0F172A]">
                            {pack.title}
                          </span>
                          <span className="text-[10px] font-semibold uppercase px-2 py-0.5 rounded-full bg-sky-100 text-sky-700 border border-sky-200">
                            {pack.badge}
                          </span>
                        </div>
                        <p className="text-xs text-[#64748B]">
                          {pack.slips.toLocaleString()} vendor bills ({pack.rate_display})
                        </p>
                      </div>
                    </div>
                    <div className="text-right">
                      <div className="text-base font-extrabold text-[#0F172A]">
                        GHS {pack.price_ghs.toLocaleString()}
                      </div>
                      <div className="text-[10px] text-emerald-600 font-medium">
                        Instant activation
                      </div>
                    </div>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Email input for Paystack receipt */}
          <div className="space-y-1.5">
            <label className="text-xs font-semibold text-[#475569]">
              Billing Contact Email
            </label>
            <input
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="finance@yourcompany.com"
              className="w-full px-3.5 py-2.5 bg-[#F8FAFC] border border-[#CBD5E1] rounded-xl text-sm text-[#0F172A] focus:outline-hidden focus:ring-2 focus:ring-sky-500/20 focus:border-sky-500 transition-all"
            />
            <p className="text-[11px] text-[#94A3B8]">
              Your official tax invoice and Paystack payment receipt will be sent here.
            </p>
          </div>

          {/* Payment Badges */}
          <div className="bg-[#F8FAFC] p-3 rounded-xl border border-[#E2E8F0] flex items-center justify-between text-xs text-[#64748B]">
            <div className="flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-emerald-600" />
              <span>Secured by Paystack (PCI-DSS Level 1)</span>
            </div>
            <div className="flex items-center gap-1.5 font-medium text-[#475569]">
              <Smartphone className="w-3.5 h-3.5" />
              <span>MTN MoMo / Card</span>
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="px-6 py-4 bg-[#F8FAFC] border-t border-[#E2E8F0] flex items-center justify-between">
          <div className="text-xs text-[#64748B]">
            Total: <span className="font-bold text-[#0F172A]">GHS {selectedPack?.price_ghs.toLocaleString()}</span>
          </div>
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 text-xs font-semibold text-[#64748B] hover:text-[#0F172A] rounded-xl hover:bg-slate-200/60 transition-colors"
            >
              Cancel
            </button>
            <button
              type="button"
              onClick={handleCheckout}
              disabled={isSubmitting}
              className="px-5 py-2 text-xs font-bold text-white bg-sky-600 hover:bg-sky-700 disabled:opacity-50 rounded-xl shadow-xs transition-all flex items-center gap-2"
            >
              {isSubmitting ? (
                <span>Connecting...</span>
              ) : (
                <>
                  <span>Pay with MoMo / Card</span>
                  <ArrowRight className="w-3.5 h-3.5" />
                </>
              )}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
