import type { ReactNode } from 'react';
import { cn } from '@/lib/utils';

export const ADMIN_ICON_VIEWBOX = '0 0 24 24';
export const ADMIN_ICON_STROKE_WIDTH = 1.75;
export type AdminIconName = 'refresh' | 'close' | 'more' | 'search' | 'filter' | 'eye' | 'eyeOff';
export type AdminIconSize = 16 | 20;

const PATHS: Record<AdminIconName, ReactNode> = {
  refresh: (
    <>
      <path d="M4.5 4.75v5.25H9.75" />
      <path d="M6.05 9.2A7.25 7.25 0 1 1 5.7 15.4" />
    </>
  ),
  close: (
    <path d="M6 6 18 18M18 6 6 18" />
  ),
  more: (
    <>
      <circle cx="6" cy="12" r="1.15" fill="currentColor" stroke="none" />
      <circle cx="12" cy="12" r="1.15" fill="currentColor" stroke="none" />
      <circle cx="18" cy="12" r="1.15" fill="currentColor" stroke="none" />
    </>
  ),
  search: (
    <path d="m20.5 20.5-4.15-4.15M17.25 10.75a6.5 6.5 0 1 1-13 0 6.5 6.5 0 0 1 13 0Z" />
  ),
  filter: (
    <path d="M4.75 5.5h14.5L14 12.25v5.1L10 19.5v-7.25Z" />
  ),
  eye: (
    <>
      <path d="M2.75 12S5.9 6.5 12 6.5 21.25 12 21.25 12 18.1 17.5 12 17.5 2.75 12 2.75 12Z" />
      <circle cx="12" cy="12" r="2.6" />
    </>
  ),
  eyeOff: (
    <>
      <path d="m4 4 16 16" />
      <path d="M10.05 6.05A9.7 9.7 0 0 1 12 5.75c5.5 0 8.9 5.25 8.9 5.25a14.2 14.2 0 0 1-2.5 3.05" />
      <path d="M6.55 6.95A13.8 13.8 0 0 0 3.1 11S6.5 16.25 12 16.25a8.7 8.7 0 0 0 3.75-.8" />
      <path d="M9.85 9.95a2.6 2.6 0 0 0 3.2 3.2" />
    </>
  ),
};

export function AdminIcon({
  name,
  size = 16,
  className,
  filled = false,
}: {
  name: AdminIconName;
  size?: AdminIconSize;
  className?: string;
  filled?: boolean;
}) {
  return (
    <svg
      viewBox={ADMIN_ICON_VIEWBOX}
      fill={filled ? 'currentColor' : 'none'}
      stroke="currentColor"
      strokeWidth={ADMIN_ICON_STROKE_WIDTH}
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      className={cn(
        'shrink-0',
        size === 20 ? 'h-5 w-5' : 'h-4 w-4',
        className
      )}
      style={{
        width: size === 20 ? 'var(--admin-icon-size-md)' : 'var(--admin-icon-size-sm)',
        height: size === 20 ? 'var(--admin-icon-size-md)' : 'var(--admin-icon-size-sm)',
      }}
    >
      {PATHS[name]}
    </svg>
  );
}

export function AdminRefreshButton({
  label,
  loadingLabel,
  loading = false,
  disabled,
  onClick,
  className,
}: {
  label: string;
  loadingLabel?: string;
  loading?: boolean;
  disabled?: boolean;
  onClick?: () => void;
  className?: string;
}) {
  const accessibleName = loading && loadingLabel ? loadingLabel : label;
  return (
    <button
      type="button"
      data-ui="admin-refresh-action"
      className={cn('btn btn-secondary admin-icon-btn', className)}
      onClick={onClick}
      disabled={disabled || loading}
      aria-label={accessibleName}
      title={accessibleName}
      aria-busy={loading || undefined}
    >
      <AdminIcon name="refresh" size={20} className={loading ? 'animate-spin' : undefined} />
    </button>
  );
}
