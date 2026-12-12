import { cn } from '@/lib/utils';

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      className={cn('bg-gray-200 dark:bg-gray-700 rounded animate-pulse', className)}
      style={{ height: '1em' }}
    />
  );
}
