import { describe, expect, it, vi } from 'vitest';
import {
  accountSiteRuntimeKeys,
  fetchAccountSiteRuntime,
  normalizeAccountSiteIds,
  normalizeSiteRuntimeData,
  type SiteRuntimeRequest,
} from '@/features/admin/accounts/account-site-runtime';

describe('account site runtime query identity', () => {
  it('normalizes duplicate, blank, and reordered site identifiers', () => {
    expect(
      normalizeAccountSiteIds([
        ' site_beta ',
        '',
        'site_alpha',
        'site_beta',
      ])
    ).toEqual(['site_alpha', 'site_beta']);
    expect(
      accountSiteRuntimeKeys.detail('acct_primary', [
        'site_beta',
        'site_alpha',
      ])
    ).toEqual(
      accountSiteRuntimeKeys.detail('acct_primary', [
        'site_alpha',
        'site_beta',
      ])
    );
    expect(
      accountSiteRuntimeKeys.detail('acct_other', ['site_alpha'])
    ).not.toEqual(
      accountSiteRuntimeKeys.detail('acct_primary', ['site_alpha'])
    );
  });
});

describe('account site runtime request lifecycle', () => {
  it('normalizes successful Cloud runtime evidence without changing its owner', () => {
    expect(
      normalizeSiteRuntimeData({
        runtime_summary: {
          total_runs: 12,
          failed_runs: 3,
          last_run_at: '2026-07-29T09:00:00Z',
        },
        usage_summary: {
          cost_estimate: 12.5,
          tokens_total: 2000,
        },
        commercial_policy: {
          site_id: 'site_alpha',
          usage_totals: {
            cost_cny: 15.5, cost_cny_known_count: 1, cost_cny_unknown_count: 1, cost_cny_snapshot_missing_count: 1,
            tokens_total: 2500,
            provider_calls: 8,
          },
          budget_state: {
            cost: { current_total: 18.5 },
          },
          entitlement_snapshot: { site_limit: 3 },
        },
        site_keys: [{ status: 'active' }, { status: 'revoked' }],
        subscription: { status: 'active' },
        coverage: {
          coverage_state: 'covered',
          display_package_label: 'Pro',
        },
      }, 'site_alpha', 'acct_primary')
    ).toMatchObject({
      totalRuns: 12,
      failedRuns: 3,
      costCny: { amount: 15.5, status: 'partial', known_count: 1, unknown_count: 1, legacy_missing_snapshot_count: 1 },
      tokensTotal: 2000,
      providerCalls: 8,
      siteLimit: 3,
      activeKeyCount: 1,
      subscriptionStatus: 'active',
      coverageState: 'covered',
      packageLabel: 'Pro',
    });
  });

  it.each([
    { policySite: 'other' }, { outerSite: { site_id: 'other' } }, { outerSite: { account_id: 'foreign' } },
    { policySite: undefined }, { invalidCoverage: true },
  ])('does not fall back to a budget or estimate for bad site evidence: %j', (testCase) => {
    const policySite = 'policySite' in testCase ? testCase.policySite : 'site_alpha';
    const runtime = normalizeSiteRuntimeData({ site: 'outerSite' in testCase ? testCase.outerSite : undefined, usage_summary: { cost_estimate: 55 },
      commercial_policy: { site_id: policySite, budget_state: { cost: { current_total: 99 } },
        usage_totals: { cost_cny: 0, cost_cny_known_count: 0, cost_cny_unknown_count: 1,
          cost_cny_snapshot_missing_count: 'invalidCoverage' in testCase ? 2 : 1 } } }, 'site_alpha', 'acct_primary');
    expect(runtime.costCny).toBeNull();
    expect(runtime.budgetState.cost.current_total).toBe(99);
  });

  it('accepts sparse effective periods but refuses explicit subscription or UTC contradictions', () => {
    const start = '2026-12-01T00:00:00.123451Z';
    const subscription = { subscription_id: 'sub_a', current_period_start_at: start, current_period_end_at: null };
    const commercial_policy = { site_id: 'site_alpha', subscription: { subscription_id: 'sub_a' },
      period_start_at: '2026-11-30T19:00:00.123451-05:00', period_end_at: '2027-01-01T00:00:00Z',
      usage_totals: { cost_cny: 1e-9, cost_cny_known_count: 1, cost_cny_unknown_count: 0, cost_cny_snapshot_missing_count: 0 } };
    const parse = (data: Parameters<typeof normalizeSiteRuntimeData>[0]) => normalizeSiteRuntimeData(data, 'site_alpha', 'acct_primary').costCny;
    expect(parse({ commercial_policy })).toMatchObject({ amount: 1e-9 });
    expect(parse({ commercial_policy, subscription })).toMatchObject({ amount: 1e-9 });
    expect(parse({ subscription, commercial_policy: { ...commercial_policy, subscription: { subscription_id: 'sub_old' } } })).toBeNull();
    expect(parse({ subscription, commercial_policy: { ...commercial_policy, subscription: null } })).toBeNull();
    expect(parse({ subscription: null, commercial_policy })).toBeNull();
    expect(parse({ subscription, commercial_policy: { ...commercial_policy, period_start_at: '2026-12-01T00:00:00.123452Z' } })).toBeNull();
    expect(parse({ subscription, commercial_policy: { ...commercial_policy, period_end_at: 'malformed' } })).toBeNull();
  });

  it('keeps successful sites and identifies failed sites without fabricating zero-value health', async () => {
    const controller = new AbortController();
    const request: SiteRuntimeRequest = vi.fn(async (siteId, signal) => {
      expect(signal).toBe(controller.signal);
      if (siteId === 'site_failed') {
        throw new Error('site unavailable');
      }
      return {
        runtime_summary: { total_runs: 5, failed_runs: 1 },
      };
    });

    const result = await fetchAccountSiteRuntime(
      'acct_primary', ['site_ready', 'site_failed'],
      controller.signal,
      request
    );

    expect(result.failedSiteIds).toEqual(['site_failed']);
    expect(result.items.site_ready).toMatchObject({
      totalRuns: 5,
      failedRuns: 1,
    });
    expect(result.items).not.toHaveProperty('site_failed');
  });

  it('rejects a completely unavailable scope so the page can show retry instead of Healthy', async () => {
    const controller = new AbortController();
    const request: SiteRuntimeRequest = vi.fn(async () => {
      throw new Error('runtime evidence unavailable');
    });

    await expect(
      fetchAccountSiteRuntime(
        'acct_primary', ['site_alpha', 'site_beta'],
        controller.signal,
        request
      )
    ).rejects.toThrow('runtime evidence unavailable');
  });

  it('does not commit partial results after cancellation', async () => {
    const controller = new AbortController();
    const request: SiteRuntimeRequest = vi.fn(async (siteId) => {
      if (siteId === 'site_beta') {
        controller.abort(new Error('obsolete account scope'));
      }
      return { runtime_summary: { total_runs: 1, failed_runs: 0 } };
    });

    await expect(
      fetchAccountSiteRuntime(
        'acct_primary', ['site_alpha', 'site_beta'],
        controller.signal,
        request
      )
    ).rejects.toThrow('obsolete account scope');
  });
});
