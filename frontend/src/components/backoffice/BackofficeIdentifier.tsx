'use client';

import { useState } from 'react';
import { AdminHelpTip } from '@/components/admin/AdminHelpTip';
import { useLocale } from '@/contexts/LocaleContext';
import { cn } from '@/lib/utils';

function shortenIdentifier(value: string, leading = 12, trailing = 6): string {
  if (value.length <= leading + trailing + 3) {
    return value;
  }

  return `${value.slice(0, leading)}...${value.slice(-trailing)}`;
}

type BackofficeIdentifierProps = {
  value: string;
  className?: string;
  full?: boolean;
  reveal?: 'visible' | 'hint';
  label?: string;
};

export function BackofficeIdentifier({
  value,
  className,
  full = false,
  reveal = 'visible',
  label,
}: BackofficeIdentifierProps) {
  const { t } = useLocale();
  const [copied, setCopied] = useState(false);
  const detail = label ? `${label}: ${value}` : value;

  async function copyIdentifier() {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }

  if (reveal === 'hint') {
    return (
      <span data-ui="backoffice-identifier-hint" className={cn('inline-flex items-center', className)}>
        <AdminHelpTip label={detail}>
          <span className="block break-all font-mono text-slate-700 dark:text-slate-200">{detail}</span>
          <button
            type="button"
            className="mt-2 text-xs font-medium text-blue-700 hover:underline dark:text-blue-300"
            onClick={() => { void copyIdentifier(); }}
          >
            {copied
              ? t('common.copied', {}, 'Copied')
              : t('common.copy', {}, 'Copy')}
          </button>
        </AdminHelpTip>
      </span>
    );
  }

  return (
    <span
      className={cn(
        'font-mono text-sm text-slate-600 dark:text-slate-400',
        !full && 'truncate',
        className
      )}
      title={value}
    >
      {full ? value : shortenIdentifier(value)}
    </span>
  );
}
