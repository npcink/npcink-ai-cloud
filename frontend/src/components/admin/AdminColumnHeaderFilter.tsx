'use client';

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
}: {
  label: string;
  value: T;
  options: Array<AdminColumnHeaderFilterOption<T>>;
  onChange: (value: T) => void;
  className?: string;
  dataUi?: string;
}) {
  return (
    <div className={cn('flex min-w-0 flex-col items-stretch gap-1', className)} data-ui={dataUi}>
      <span className="text-xs font-semibold text-slate-500 dark:text-slate-400">{label}</span>
      <select
        className="input h-7 w-full min-w-0 px-1.5 py-0 text-xs"
        aria-label={label}
        value={value}
        onChange={(event) => onChange(event.target.value as T)}
      >
        {options.map((option) => (
          <option key={option.value || 'all'} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}
