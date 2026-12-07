import type { ReactNode } from 'react';

type AdminDataTableFrameProps = {
  title: ReactNode;
  resultLabel?: string;
  dataUi: string;
  children: ReactNode;
  bodyClassName?: string;
  footer?: ReactNode;
  headerActions?: ReactNode;
  density?: 'standard' | 'compact';
  headerVisibility?: 'visible' | 'sr-only';
  placement?: 'stack' | 'adjacent';
  framed?: boolean;
  headerPack?: 'between' | 'start';
};

export function AdminDataTableFrame({
  title,
  resultLabel,
  dataUi,
  children,
  bodyClassName = 'overflow-x-auto',
  footer,
  headerActions,
  density = 'standard',
  headerVisibility = 'visible',
  placement = 'stack',
  framed = true,
  headerPack = 'between',
}: AdminDataTableFrameProps) {
  return (
    <section
      data-ui={dataUi}
      data-density={density}
      data-framed={framed ? 'true' : 'false'}
      className={`overflow-hidden ${
        framed ? 'border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-950' : ''
      } ${
        density === 'compact'
          ? `admin-compact-surface ${placement === 'adjacent' || !framed ? '' : 'mt-2'}`
          : framed
            ? 'mt-4 rounded-xl'
            : ''
      }`}
    >
      {headerVisibility === 'sr-only' ? (
        <div className="sr-only">
          <h2>{title}</h2>
          {resultLabel ? <p>{resultLabel}</p> : null}
        </div>
      ) : (
        <div className={`flex ${
          density === 'compact'
            ? `${placement === 'adjacent' ? 'min-h-[var(--admin-compact-row-height)]' : 'min-h-9'} items-center ${headerPack === 'start' ? 'justify-start flex-wrap' : 'justify-between'} gap-2 bg-white px-3 py-1.5 dark:bg-slate-950`
            : headerActions
              ? `flex-col gap-3 bg-slate-50/80 px-4 py-3 dark:bg-slate-900/40 xl:flex-row xl:items-center ${headerPack === 'start' ? 'xl:justify-start xl:flex-wrap' : 'xl:justify-between'}`
              : `items-center ${headerPack === 'start' ? 'justify-start flex-wrap' : 'justify-between'} gap-3 bg-slate-50/80 px-4 py-3 dark:bg-slate-900/40`
        }`}>
          <div className={density === 'compact' ? 'flex min-w-0 items-baseline gap-3' : undefined}>
            <h2 className="shrink-0 text-sm font-semibold text-slate-950 dark:text-white">{title}</h2>
            {resultLabel ? (
              <p className={`${density === 'compact' ? 'truncate' : 'mt-0.5'} text-xs text-slate-500 dark:text-slate-400`}>{resultLabel}</p>
            ) : null}
          </div>
          {headerActions ? <div className="min-w-0">{headerActions}</div> : null}
        </div>
      )}
      <div className={bodyClassName}>{children}</div>
      {footer}
    </section>
  );
}
