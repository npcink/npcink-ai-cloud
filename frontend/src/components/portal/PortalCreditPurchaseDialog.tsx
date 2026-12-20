'use client';

import Link from 'next/link';
import { useState } from 'react';
import { Modal } from '@/components/ui/Modal';

interface Props {
  t: (key: string, params?: Record<string, string>, fallback?: string) => string;
  isOpen: boolean;
  available: boolean;
  pending: boolean;
  error: string | null;
  onClose: () => void;
  onConfirm: (quantity: number) => void;
}

export function PortalCreditPurchaseDialog({ t, isOpen, available, pending, error, onClose, onConfirm }: Props) {
  const [input, setInput] = useState('');
  const quantity = Number(input);
  const valid = /^[1-9]\d{0,5}$/.test(input) && quantity <= 150000;
  const canPay = valid && available && !pending;
  return (
    <Modal isOpen={isOpen} onClose={() => { if (!pending) onClose(); }} size="md"
      title={t('portal.usage.credit_purchase_buy_action')} closeLabel={t('common.close')}
      description={t('portal.credits.terms')}>
      <form className="space-y-5" onSubmit={(event) => {
        event.preventDefault();
        if (canPay) onConfirm(quantity);
      }}>
        <div>
          <label className="block text-sm font-medium" htmlFor="credit-quantity">{t('portal.credits.quantity')}</label>
          <input id="credit-quantity" inputMode="numeric" autoComplete="off" required
            className="mt-2 w-full rounded-xl border border-slate-300 bg-transparent px-4 py-3 text-xl tabular-nums focus:ring-2 focus:ring-blue-500 dark:border-slate-600"
            disabled={pending || !available} value={input} onChange={(event) => setInput(event.target.value)}
            aria-invalid={Boolean(input) && !valid} aria-describedby="credit-range" />
          <p id="credit-range" className={`mt-2 text-sm ${input && !valid ? 'text-red-600 dark:text-red-400' : 'text-slate-500 dark:text-slate-400'}`}>{t('portal.credits.range')}</p>
        </div>
        <p className="text-sm leading-6 text-slate-600 dark:text-slate-300">{t('portal.credits.example')}</p>
        <div className="flex items-center justify-between border-t border-slate-200 pt-4 dark:border-slate-700">
          <span>{t('portal.credits.total')}</span>
          <output htmlFor="credit-quantity" className="text-2xl font-semibold tabular-nums">{valid ? `¥${(quantity / 100).toFixed(2)}` : '—'}</output>
        </div>
        {error && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>}
        <button type="submit" disabled={!canPay} className="w-full rounded-xl bg-blue-600 px-4 py-3 font-medium text-white hover:bg-blue-700 disabled:opacity-50">
          {pending ? t('common.loading') : t('portal.credits.pay')}
        </button>
        <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-xs leading-5 text-slate-600 dark:border-slate-800 dark:bg-slate-950 dark:text-slate-300">
          <p>
            {t(
              'portal.billing.purchase_readiness_notice',
              {},
              'Credits are added only after payment confirmation.'
            )}
          </p>
          <p className="mt-2 flex flex-wrap gap-x-3 gap-y-1">
            <Link href="/terms" className="font-semibold text-[#0066cc] hover:underline dark:text-[#2997ff]">
              {t('auth.terms_link', {}, 'Terms')}
            </Link>
            <Link href="/privacy" className="font-semibold text-[#0066cc] hover:underline dark:text-[#2997ff]">
              {t('auth.privacy_link', {}, 'Privacy')}
            </Link>
            <Link href="/portal/support?new=1&topic=billing" className="font-semibold text-[#0066cc] hover:underline dark:text-[#2997ff]">
              {t('portal.nav_support_requests', {}, 'Tickets')}
            </Link>
          </p>
        </div>
      </form>
    </Modal>
  );
}
