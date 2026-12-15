import { describe, expect, it } from 'vitest';
import { acceptEconomicsMonth } from '@/features/admin/economics/allocation';

describe('acceptEconomicsMonth', () => {
  it('rejects a response that omits month', () => {
    const source = { families: {}, generated_at: '2026-12-16T00:00:00Z' };
    expect(acceptEconomicsMonth(source, '2026-10')).toBeNull();
  });

  it('accepts an explicitly matching month', () => {
    const source = { month: '2026-10', generated_at: '2026-12-16T00:00:00Z' };
    expect(acceptEconomicsMonth(source, '2026-10')).toBe(source);
  });

  it('rejects an explicitly mismatched month without changing the requested source', () => {
    const source = { month: '2026-12', generated_at: '2026-12-16T00:00:00Z' };
    expect(acceptEconomicsMonth(source, '2026-10')).toBeNull();
  });
});
