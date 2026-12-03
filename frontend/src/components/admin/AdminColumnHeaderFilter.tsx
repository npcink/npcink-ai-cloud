'use client';

import {
  autoUpdate,
  flip,
  FloatingFocusManager,
  FloatingPortal,
  offset,
  shift,
  useClick,
  useDismiss,
  useFloating,
  useInteractions,
  useRole,
} from '@floating-ui/react';
import { useEffect, useId, useState } from 'react';
import { AdminIcon } from '@/components/admin/AdminIcon';
import { useLocale } from '@/contexts/LocaleContext';
import { cn } from '@/lib/utils';

export type AdminColumnHeaderFilterOption<T extends string> = {
  value: T;
  label: string;
};

export function AdminColumnHeaderFilter<T extends string>({
  label,
  value,
  options,
  onChange,
  className,
  dataUi,
  defaultValue,
  mode = 'options',
  showLabel = true,
}: {
  label: string;
  value: T;
  options?: Array<AdminColumnHeaderFilterOption<T>>;
  onChange: (value: T) => void;
  className?: string;
  dataUi?: string;
  defaultValue?: T;
  mode?: 'options' | 'date';
  showLabel?: boolean;
}) {
  const { t } = useLocale();
  const [open, setOpen] = useState(false);
  const resolvedDefault = (defaultValue ?? (mode === 'date' ? ('' as T) : options?.[0]?.value)) as T;
  const [draft, setDraft] = useState<T>(value);
  const active = value !== resolvedDefault;
  const selectedLabel = mode === 'date'
    ? (value || t('common.all', {}, 'All'))
    : (options?.find((option) => option.value === value)?.label ?? value);
  const groupId = useId();

  useEffect(() => {
    if (open) {
      setDraft(value);
    }
  }, [open, value]);

  const {
    refs: { setReference, setFloating },
    floatingStyles,
    context,
  } = useFloating({
    open,
    onOpenChange: setOpen,
    placement: 'bottom-start',
    strategy: 'fixed',
    whileElementsMounted: autoUpdate,
    middleware: [offset(6), flip({ padding: 8 }), shift({ padding: 8 })],
  });
  const click = useClick(context);
  const dismiss = useDismiss(context);
  const role = useRole(context, { role: 'dialog' });
  const { getReferenceProps, getFloatingProps } = useInteractions([click, dismiss, role]);

  const triggerLabel = active
    ? t(
        'admin.column_header_filter.trigger_active',
        { column: label, value: selectedLabel },
        '{{column}} filter: {{value}}'
      )
    : t('admin.column_header_filter.trigger', { column: label }, '{{column}} filter');

  function confirm(next: T) {
    onChange(next);
    setOpen(false);
  }

  return (
    <div className={cn('flex min-w-0 items-center gap-1', className)} data-ui={dataUi}>
      {showLabel ? (
        <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">{label}</span>
      ) : null}
      <button
        ref={setReference}
        type="button"
        className={cn(
          'inline-flex h-6 w-6 items-center justify-center rounded-md text-slate-400 transition hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200',
          active && 'bg-blue-50 text-blue-700 dark:bg-blue-950/40 dark:text-blue-300'
        )}
        data-ui={dataUi ? `${dataUi}-trigger` : undefined}
        data-active={active ? 'true' : 'false'}
        aria-label={triggerLabel}
        aria-haspopup="dialog"
        aria-expanded={open}
        {...getReferenceProps()}
      >
        <AdminIcon name="filter" size={16} filled={active} />
      </button>
      {open ? (
        <FloatingPortal>
          <FloatingFocusManager context={context} modal={false}>
            <div
              ref={setFloating}
              style={floatingStyles}
              data-ui={dataUi ? `${dataUi}-panel` : undefined}
              className="z-[100] w-52 rounded-md border border-slate-200 bg-white p-2 shadow-lg dark:border-slate-800 dark:bg-slate-950"
              {...getFloatingProps()}
            >
              {mode === 'date' ? (
                <label className="block px-1 text-sm text-slate-700 dark:text-slate-200">
                  <span className="sr-only">{label}</span>
                  <input
                    type="date"
                    className="input w-full"
                    value={draft}
                    onChange={(event) => setDraft(event.target.value as T)}
                    data-ui={dataUi ? `${dataUi}-date` : undefined}
                  />
                </label>
              ) : (
                <div role="radiogroup" aria-label={label} className="space-y-0.5">
                  {(options ?? []).map((option) => {
                    const optionId = `${groupId}-${option.value || 'all'}`;
                    return (
                      <label
                        key={option.value || 'all'}
                        htmlFor={optionId}
                        className="flex min-h-8 cursor-pointer items-center gap-2 rounded px-2 text-sm text-slate-700 hover:bg-slate-50 dark:text-slate-200 dark:hover:bg-slate-900"
                      >
                        <input
                          id={optionId}
                          type="radio"
                          name={groupId}
                          value={option.value}
                          checked={draft === option.value}
                          onChange={() => setDraft(option.value)}
                          className="h-3.5 w-3.5 accent-blue-700"
                        />
                        {option.label}
                      </label>
                    );
                  })}
                </div>
              )}
              <div className="mt-2 flex items-center justify-end gap-2 border-t border-slate-200 pt-2 dark:border-slate-800">
                <button type="button" className="btn btn-ghost btn-sm" onClick={() => confirm(resolvedDefault)}>
                  {t('common.reset', {}, 'Reset')}
                </button>
                <button type="button" className="btn btn-primary btn-sm" onClick={() => confirm(draft)}>
                  {t('admin.column_header_filter.confirm', {}, 'OK')}
                </button>
              </div>
            </div>
          </FloatingFocusManager>
        </FloatingPortal>
      ) : null}
    </div>
  );
}
