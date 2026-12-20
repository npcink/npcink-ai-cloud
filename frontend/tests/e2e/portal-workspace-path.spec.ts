import { expect, type Page, type Route } from '@playwright/test';
import { test } from './helpers/critical-network-fixture';

const BASE_URL =
  process.env.NPCINK_CLOUD_FRONTEND_BASE_URL ||
  `http://127.0.0.1:${process.env.NPCINK_CLOUD_FRONTEND_PORT || '3301'}`;
const LOGIN_EMAIL = 'portal-readiness@example.com';
const LOGIN_CODE = '246810';

async function fulfillJson(route: Route, data: unknown) {
  await route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify({
      status: 'ok',
      error_code: '',
      message: 'ok',
      data,
      meta: { trace_id: 'portal-workspace-e2e', revision: 'm6' },
    }),
  });
}

async function fulfillError(route: Route, errorCode: string, status = 503, traceId = 'portal-workspace-error-trace', responseReference = '') {
  await route.fulfill({
    status,
    contentType: 'application/json',
    headers: responseReference ? { 'X-Request-ID': responseReference } : {},
    body: JSON.stringify({
      status: 'error',
      error_code: errorCode,
      message: 'internal backend detail',
      data: {},
      meta: { trace_id: traceId, revision: 'm6' },
    }),
  });
}

function buildPortalSession(
  selectedSiteId: string,
  options: { firstConnectionBonus?: boolean; singleReadySite?: boolean; siteAttentionStatus?: string; sessionExpiresAt?: string } = {}
) {
  const sites = [
    {
      site_id: 'site_attention',
      name: 'Attention Site',
      site_url: '',
      platform_kind: 'wordpress',
      status: options.siteAttentionStatus || 'active',
      capacity_scope: 'scope_1',
      capacity: {
        active_count: 2,
        active_limit: 5,
        active_remaining: 3,
        bound_count: 2,
        bound_limit: 15,
        bound_remaining: 13,
      },
      allowed_actions: ['view_sites', 'view_usage', 'view_billing', 'manage_billing', 'view_audit', 'provision_sites', 'remove_sites'],
    },
    {
      site_id: 'site_clear',
      name: 'Clear Site',
      site_url: 'https://clear.example.test',
      platform_kind: 'wordpress',
      status: options.singleReadySite ? options.siteAttentionStatus || 'active' : 'active',
      capacity_scope: 'scope_1',
      capacity: {
        active_count: 2,
        active_limit: 5,
        active_remaining: 3,
        bound_count: 2,
        bound_limit: 15,
        bound_remaining: 13,
      },
      allowed_actions: ['view_sites', 'view_usage', 'view_billing', 'manage_billing', 'view_audit', 'provision_sites', 'remove_sites'],
    },
  ].filter((site) => !options.singleReadySite || site.site_id === 'site_clear');

  const currentSite = sites.find((site) => site.site_id === selectedSiteId);
  if (!currentSite) {
    throw new Error(`Unknown Portal E2E selected site: ${selectedSiteId}`);
  }
  const freshFree = options.firstConnectionBonus && options.singleReadySite;
  const currentSubscription = {
    subscription_id: 'sub_growth',
    plan_id: 'plan_growth',
    plan_version_id: 'plan_growth_v1',
    status: 'active',
    tier_id: 'pro',
    plan_kind: 'paid',
    package_kind: 'subscription',
    package_alias: 'Growth',
    display_package_label: 'Growth',
    coverage_state: 'covered',
    current_period_start_at: '2026-04-01T00:00:00Z',
    current_period_end_at: '2026-04-30T00:00:00Z',
    scheduled_plan_id: '',
    scheduled_plan_version_id: '',
    scheduled_change_at: '',
    ...(freshFree ? {
      plan_id: 'free', plan_version_id: 'free_v1', tier_id: 'free', plan_kind: 'default_free',
      package_alias: 'Free', display_package_label: 'Free',
    } : {}),
  };

  return {
    email: 'portal-demo@example.com',
    sites,
    selected_context: {
      site: currentSite,
      allowed_actions: ['view_sites', 'view_usage', 'view_billing', 'manage_billing', 'view_audit', 'provision_sites', 'remove_sites'],
      current_subscription: currentSubscription,
    },
    auth_mode: 'jwt',
    session: {
      state: 'active',
      transport: 'cookie',
      issued_at: '2026-04-07T09:00:00Z',
      expires_at: options.sessionExpiresAt || '2026-04-07T11:00:00Z',
      revocable: true,
    },
  };
}

async function installPortalMocks(
  page: Page,
  options: {
    successfulRuntimeWithoutReports?: boolean;
    knowledgeSlow?: boolean;
    localKnowledgePreview?: boolean;
    connectionGuidanceCode?: string;
    knowledgeWarning?: boolean;
    commercialEmergencyStop?: boolean;
    paymentReturnFlow?: boolean;
    paymentReturnProcessingStep?: boolean;
    paymentReturnTerminalStatus?: 'canceled' | 'refunded';
    delaySessionRefresh?: boolean;
    sessionExpiresAt?: string;
    failPaymentReturnEntitlements?: boolean;
    emptyCreditTrend?: boolean;
    withoutSelectedContext?: boolean;
    emptySites?: boolean;
    zeroEntitlements?: boolean;
    firstConnectionBonus?: boolean;
    billingReadOnly?: boolean;
    agencyPackage?: boolean;
    failInitialEntitlements?: boolean;
    accountEntitlementsErrorCode?: string;
    siteSummaryErrorCode?: string;
    siteSummaryErrorSiteId?: string;
    siteAttentionStatus?: string;
    singleReadySite?: boolean;
    sessionExpiredOnce?: boolean;
    knowledgeUsage?: { text: number; images: number; unlimitedImages?: boolean };
  } = {}
) {
  let selectedSiteId = options.singleReadySite ? 'site_clear' : 'site_attention';
  let loggedIn = !options.sessionExpiredOnce;
  let loginVerified = false;
  const canceledPaymentOrderIds = new Set<string>();
  let paymentReturnPollCount = 0;
  let paymentReturnConfirmed = false;
  let sessionRequestCount = 0;
  let paymentSessionRefreshRequestCount = 0;
  let totpStatusRequestCount = 0;
  let paymentEntitlementsRequestCount = 0;
  let accountProjectionRequestCount = 0;
  const accountProjectionRequests: string[] = [];
  let accountEntitlementsRequestCount = 0;
  let portalStateMutationRequestCount = 0;
  let initialEntitlementsFailed = false;
  let releaseSessionRefreshGate: (() => void) | null = null;
  const sessionRefreshGate = new Promise<void>((resolve) => {
    releaseSessionRefreshGate = resolve;
  });
  let releasePaymentConfirmationGate: (() => void) | null = null;
  const paymentConfirmationGate = new Promise<void>((resolve) => {
    releasePaymentConfirmationGate = resolve;
  });

  await page.context().addCookies([
    {
      name: 'npcink_portal_session_token',
      value: 'e2e-portal-session',
      url: BASE_URL,
    },
  ]);

  await page.context().route('https://pay.example.com/**', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'text/html',
      body: '<!doctype html><title>Mock Alipay checkout</title>',
    });
  });

  await page.route(/\/(?:api\/portal|portal\/v1)\/.*/, async (route) => {
    const url = new URL(route.request().url());
    const pathname = url.pathname.replace(/^\/api\/portal/, '').replace(/^\/portal\/v1/, '');
    if (
      route.request().method() !== 'GET'
      && !pathname.endsWith('/customer-journey/events')
    ) {
      portalStateMutationRequestCount += 1;
    }

    if (pathname === '/session') {
      sessionRequestCount += 1;
      if (!loggedIn) {
        await fulfillError(route, 'auth.portal_session_expired', 401);
        return;
      }
      if (paymentReturnConfirmed) {
        paymentSessionRefreshRequestCount += 1;
        if (options.delaySessionRefresh) await sessionRefreshGate;
      }
      const portalSession = buildPortalSession(selectedSiteId, options);
      if (options.billingReadOnly) portalSession.selected_context.allowed_actions = ['view_billing'];
      await fulfillJson(route, options.emptySites
        ? { ...portalSession, sites: [], selected_context: null }
        : options.withoutSelectedContext
        ? { ...portalSession, selected_context: null }
        : portalSession);
      return;
    }

    if (pathname === '/totp/status' && route.request().method() === 'GET') {
      totpStatusRequestCount += 1;
      await fulfillJson(route, { enabled: false, recovery_codes_remaining: 0 });
      return;
    }

    if (pathname === '/notifications' && route.request().method() === 'GET') {
      await fulfillJson(route, { items: [], total_count: 0, unread_count: 0, limit: 1, offset: 0, unread_only: false, fetched_at: '2026-10-23T08:00:00Z' });
      return;
    }

    if (pathname === '/logout') {
      loggedIn = false;
      await fulfillJson(route, {});
      return;
    }

    if (pathname === '/auth/code/request') {
      const body = route.request().postDataJSON() as { email?: string } | null;
      expect(body?.email).toBe(LOGIN_EMAIL);
      await fulfillJson(route, {
        email: LOGIN_EMAIL,
        delivery: 'development_code',
        expires_in_seconds: 300,
        resend_cooldown_seconds: 1,
        code: LOGIN_CODE,
      });
      return;
    }

    if (pathname === '/auth/code/verify') {
      const body = route.request().postDataJSON() as {
        email?: string;
        code?: string;
      } | null;
      expect(body?.email).toBe(LOGIN_EMAIL);
      expect(body?.code).toBe(LOGIN_CODE);
      loggedIn = true;
      loginVerified = true;
      await fulfillJson(route, buildPortalSession(selectedSiteId, options));
      return;
    }

    if (pathname === '/session/site') {
      const body = route.request().postDataJSON() as { site_id?: string } | null;
      selectedSiteId = body?.site_id || selectedSiteId;
      await fulfillJson(route, buildPortalSession(selectedSiteId, options));
      return;
    }

    if (pathname.startsWith('/account/')) {
      accountProjectionRequestCount += 1;
      accountProjectionRequests.push(`${pathname}${url.search}`);
    }

    if (pathname === '/auth/login-options') { await fulfillJson(route, { qq_available: true }); return; }

    if (pathname === '/auth/identity-providers') {
      await fulfillJson(route, {
        providers: [
          {
            provider: 'qq',
            display_name: 'QQ',
            configured: false,
            bound: false,
            binding: null,
            bind_start_path: '/portal/v1/auth/qq/start',
          },
        ],
      });
      return;
    }

    if (pathname === '/account/usage-summary') {
      await fulfillJson(route, {
        site_id: '',
        generated_at: '2026-04-07T10:00:00Z',
        windows: {
          today: {
            start_at: '2026-04-07T00:00:00Z',
            end_at: '2026-04-07T10:00:00Z',
            runs_total: 8,
            provider_calls_total: 8,
            tokens_in_total: 400,
            tokens_out_total: 1200,
            success_rate: 1.0,
            avg_latency_ms: 380,
          },
          rolling_24h: {
            start_at: '2026-04-06T10:00:00Z',
            end_at: '2026-04-07T10:00:00Z',
            runs_total: 21,
            provider_calls_total: 21,
            tokens_in_total: 1000,
            tokens_out_total: 4000,
            success_rate: 0.98,
            avg_latency_ms: 420,
          },
        },
      });
      return;
    }

    if (pathname === '/account/entitlements') {
      accountEntitlementsRequestCount += 1;
      if (paymentReturnConfirmed) paymentEntitlementsRequestCount += 1;
      if (options.accountEntitlementsErrorCode) {
        const statusByCode: Record<string, number> = {
          'commercial.quota_exceeded': 429,
          'service.entitlements_temporarily_unavailable': 503,
        };
        await fulfillError(
          route,
          options.accountEntitlementsErrorCode,
          statusByCode[options.accountEntitlementsErrorCode] || 503
        );
        return;
      }
      if (
        options.failPaymentReturnEntitlements
        && paymentReturnConfirmed
      ) {
        await fulfillError(route, 'service.entitlements_temporarily_unavailable');
        return;
      }
      if (options.failInitialEntitlements && !initialEntitlementsFailed) {
        initialEntitlementsFailed = true;
        await fulfillError(route, 'service.entitlements_temporarily_unavailable');
        return;
      }
      const paidRemaining = options.agencyPackage ? 4000 : paymentReturnConfirmed ? 10000 : 0;
      const freshFree = options.firstConnectionBonus && options.singleReadySite;
      const packageRemaining = options.zeroEntitlements ? 0 : freshFree ? 300 : 2419;
      const bonusRemaining = options.firstConnectionBonus ? 500 : 0;
      const totalRemaining = packageRemaining + bonusRemaining + paidRemaining;
      await fulfillJson(route, {
        site_id: '',
        site: {
          site_id: '',
          site_name: '',
          status: 'active',
        },
        current_subscription: options.agencyPackage ? {
          ...buildPortalSession(selectedSiteId, options).selected_context.current_subscription,
          plan_id: 'agency', tier_id: 'agency', current_period_end_at: '2099-12-30T12:00:00Z',
        } : freshFree ? buildPortalSession(selectedSiteId, options).selected_context.current_subscription : undefined,
        subscription: {
          status: 'active',
          plan_id: freshFree ? 'free' : 'plan_growth',
          plan_version_id: freshFree ? 'free_v1' : 'plan_growth_v1',
          current_period_start_at: '2026-04-01T00:00:00Z',
          current_period_end_at: '2026-04-30T00:00:00Z',
        },
        plan_version: {
          plan_id: freshFree ? 'free' : 'plan_growth',
          version_label: 'v1',
          budgets: {
            max_ai_credits_per_period: freshFree ? 300 : 3000,
            max_runs_per_period: 1000,
            max_tokens_per_period: 50000,
            max_cost_cny_per_period: 250,
          },
        },
        entitlement_snapshot: {
          requests_limit: 1000,
          tokens_limit: 50000,
          features: ['usage', 'billing'],
          entitlements: {
            portal: ['usage', 'billing'],
          },
          budgets: {
            max_ai_credits_per_period: freshFree ? 300 : 3000,
            max_cost_cny_per_period: 250,
          },
        },
        policy: {},
        period_start_at: '2026-04-01T00:00:00Z',
        period_end_at: '2026-04-30T00:00:00Z',
        usage_totals: {
          provider_calls: 21,
          tokens_total: 5000,
          cost: 18.42,
        },
        subscription_grace: {
          active: false,
          subscription_status: 'active',
        },
        budget_state: {
          ai_credits: {
            current_total: freshFree ? 0 : 581,
            limit: freshFree ? 300 : 3000,
            over_limit: false,
          },
          runs: {
            current_total: 21,
            limit: 1000,
            over_limit: false,
          },
          tokens: {
            current_total: 5000,
            limit: 50000,
            over_limit: false,
          },
          cost: {
            current_total: 18.42,
            limit: 250,
            over_limit: false,
          },
        },
        quota_summary: {
          status: options.knowledgeUsage && (
            options.knowledgeUsage.text >= 100
            || (!options.knowledgeUsage.unlimitedImages && options.knowledgeUsage.images >= 100)
          ) ? 'limited' : 'ok',
          period_start_at: '2026-04-01T00:00:00Z',
          period_end_at: '2026-04-30T00:00:00Z',
          generated_at: '2026-04-07T10:00:00Z',
          ai_credits: {
            key: 'ai_credits',
            used: freshFree ? 0 : 581,
            status: totalRemaining === 0 ? 'limited' : 'ok',
            limit: (freshFree ? 0 : 581) + totalRemaining,
            remaining: totalRemaining,
            unlimited: false,
            unit: 'credits',
            package_limit: options.agencyPackage ? 20000 : freshFree ? 300 : 3000,
            package_remaining: packageRemaining,
            bonus_remaining: bonusRemaining,
            bonus_expires_at: bonusRemaining ? '2027-03-20T12:00:00Z' : '',
            paid_remaining: paidRemaining,
            paid_grant_count: paidRemaining > 0 ? 1 : 0,
            paid_next_expires_at: paidRemaining > 0 ? '2027-04-07T10:00:00Z' : '',
            total_remaining: totalRemaining,
          },
          ai_credit_ledger_summary: {
            consumed_ai_credits: freshFree ? 0 : 612,
            granted_ai_credits: freshFree ? 500 : 0,
            adjustment_ai_credits: 0,
            refund_ai_credits: 0,
            net_ai_credit_delta: freshFree ? 500 : -612,
            net_used_ai_credits: freshFree ? 0 : 612,
            entry_count: freshFree ? 1 : 24,
          },
          resource_limits: [
            {
              key: 'active_sites',
              used: options.emptySites ? 0 : 1,
              limit: options.agencyPackage ? 12 : 1,
              remaining: options.emptySites ? 1 : 0,
              status: 'ok',
            },
            {
              key: 'bound_sites',
              used: options.emptySites ? 0 : options.singleReadySite ? 1 : 2,
              limit: options.emptySites ? 3 : 1,
              remaining: options.emptySites ? 3 : 0,
              status: options.emptySites || options.singleReadySite ? 'ok' : 'limited',
            },
            {
              key: 'vector_documents',
              used: options.knowledgeUsage?.text ?? 0,
              usage_ratio: (options.knowledgeUsage?.text ?? 0) / 100,
              limit: 100,
              remaining: Math.max(0, 100 - (options.knowledgeUsage?.text ?? 0)),
              status: (options.knowledgeUsage?.text ?? 0) >= 100 ? 'limited' : 'ok',
            },
            {
              key: 'media_images',
              used: options.knowledgeUsage?.images ?? 7,
              usage_ratio: options.knowledgeUsage?.unlimitedImages ? 0 : (options.knowledgeUsage?.images ?? 7) / 100,
              limit: options.knowledgeUsage?.unlimitedImages ? 0 : 100,
              unlimited: Boolean(options.knowledgeUsage?.unlimitedImages),
              remaining: Math.max(0, 100 - (options.knowledgeUsage?.images ?? 7)),
              status: !options.knowledgeUsage?.unlimitedImages && (options.knowledgeUsage?.images ?? 7) >= 100 ? 'limited' : 'ok',
            },
          ],
        },
        generated_at: '2026-04-07T10:00:00Z',
      });
      return;
    }

    if (
      (pathname === '/account/credit-trend' || pathname === '/account/credit-events' || pathname === '/account/credit-event-days')
      && url.searchParams.get('site_id')
      && url.searchParams.get('site_id') !== selectedSiteId
    ) {
      // Mirror the backend: commercial history is scoped to the session-selected site.
      await fulfillError(route, 'portal.site_selection_required', 409);
      return;
    }

    if (pathname === '/account/credit-trend') {
      const trendWindow = url.searchParams.get('window') || '24h';
      const trendSiteId = url.searchParams.get('site_id') || '';
      const pointCount = trendWindow === '1h' ? 12 : trendWindow === '24h' ? 24 : trendWindow === '7d' ? 7 : 30;
      const bucketSeconds = trendWindow === '1h' ? 300 : trendWindow === '24h' ? 3600 : 86400;
      const endAt = new Date('2026-04-07T10:00:00Z').getTime();
      const points = Array.from({ length: pointCount }, (_, index) => {
        const pointEnd = endAt - (pointCount - index - 1) * bucketSeconds * 1000;
        const pointStart = pointEnd - bucketSeconds * 1000;
        const aiCredits = options.emptyCreditTrend
          ? 0
          : index === pointCount - 1
            ? trendSiteId === 'site_clear' ? 4 : 18
            : index === pointCount - 2
              ? trendSiteId === 'site_clear' ? 2 : 6
              : 0;
        return {
          start_at: new Date(pointStart).toISOString(),
          end_at: new Date(pointEnd).toISOString(),
          ai_credits: aiCredits,
          entry_count: aiCredits > 0 ? 1 : 0,
        };
      });
      await fulfillJson(route, {
        contract_version: 'portal-credit-trend-v1',
        account_id: 'acct_portal',
        generated_at: '2026-04-07T10:00:00Z',
        site_id: trendSiteId,
        window: trendWindow,
        bucket_seconds: bucketSeconds,
        start_at: points[0]?.start_at || '',
        end_at: points.at(-1)?.end_at || '',
        total_ai_credits: points.reduce((total, point) => total + point.ai_credits, 0),
        entry_count: points.reduce((total, point) => total + point.entry_count, 0),
        points,
      });
      return;
    }

    if (pathname === '/account/credit-ledger') {
      await fulfillJson(route, {
        site_id: '',
        account_id: 'acct_portal',
        generated_at: '2026-04-07T10:00:00Z',
        period_start_at: '2026-04-01T00:00:00Z',
        period_end_at: '2026-04-30T00:00:00Z',
        rate_version: 'portal-e2e-v1',
        pagination: {
          limit: 12,
          offset: 0,
          total: 1,
          has_more: false,
        },
        summary: {
          total_ai_credits: 3000,
          consumed_ai_credits: 581,
          granted_ai_credits: 3000,
          net_used_ai_credits: 581,
          entry_count: 1,
        },
        items: [
          {
            ledger_entry_id: 'ledger_account_001',
            site_id: 'site_attention',
            source_type: 'runtime',
            category: 'hosted_runtime',
            category_label: 'AI usage',
            explanation: 'Runtime execution credits',
            ai_credit_delta: -18,
            consumed_ai_credits: 18,
            net_ai_credit_delta: -18,
            quantity: 21,
            unit: 'run',
            rate: 1,
            rate_unit: 'run',
            rate_version: 'portal-e2e-v1',
            created_at: '2026-04-07T09:30:00Z',
          },
        ],
      });
      return;
    }

    if (pathname === '/account/credit-events') {
      expect(url.searchParams.get('site_id')).toBe(selectedSiteId);
      await fulfillJson(route, {
        contract_version: 'portal-credit-events-v1',
        account_id: 'acct_portal',
        generated_at: '2026-04-07T10:00:00Z',
        period_start_at: '2026-04-01T00:00:00Z',
        period_end_at: '2026-04-30T00:00:00Z',
        filters: {
          window: url.searchParams.get('window') || 'period',
          site_id: url.searchParams.get('site_id') || '',
          feature: url.searchParams.get('feature') || '',
        },
        summary: { event_count: 1, consumed_ai_credits: 18 },
        pagination: { limit: 20, offset: 0, total: 1, has_more: false },
        items: [{
          event_id: 'run:run_portal_001',
          support_reference: 'run_portal_001',
          site_id: 'site_attention',
          feature_key: 'content_generation',
          feature_label: 'Content writing',
          feature_detail: 'The site used AI to draft, revise, or organize content.',
          created_at: '2026-04-07T10:00:00Z',
          net_ai_credit_delta: -18,
          consumed_ai_credits: 18,
          direction: 'consumed',
          component_count: 2,
          components: [
            { key: 'request', ai_credits: 3 },
            { key: 'model_processing', ai_credits: 15 },
          ],
        }],
      });
      return;
    }

    if (pathname === '/account/credit-event-days') {
      const dayWindow = url.searchParams.get('window') === '30d' ? 30 : 7;
      const limit = Number(url.searchParams.get('limit') || 10);
      const offset = Number(url.searchParams.get('offset') || 0);
      const total = dayWindow + 1;
      const base = Date.UTC(2026, 9, 21);
      const items = Array.from({ length: Math.max(0, Math.min(limit, total - offset)) }, (_, index) => {
        const dayIndex = offset + index;
        const start = new Date(base - dayIndex * 86400000);
        const used = dayIndex % 3 !== 2;
        return {
          day: start.toISOString().slice(0, 10),
          start_at: start.toISOString(),
          end_at: new Date(start.getTime() + 86400000).toISOString(),
          event_count: used ? 3 : 0,
          consumed_ai_credits: used ? 30 : 0,
          feature_totals: used
            ? [
                { feature_key: 'content_generation', consumed_ai_credits: 18, event_count: 1 },
                { feature_key: 'web_search', consumed_ai_credits: 8, event_count: 1 },
                { feature_key: 'site_knowledge', consumed_ai_credits: 4, event_count: 1 },
              ]
            : [],
        };
      });
      await fulfillJson(route, {
        contract_version: 'portal-credit-event-days-v1',
        generated_at: '2026-10-21T02:00:00Z',
        timezone: url.searchParams.get('tz') || 'UTC',
        filters: { window: dayWindow === 30 ? '30d' : '7d', site_id: url.searchParams.get('site_id') || '', feature: url.searchParams.get('feature') || '' },
        summary: { day_count: total, event_count: 3, consumed_ai_credits: 30, feature_totals: [{ feature_key: 'content_generation', consumed_ai_credits: 18, event_count: 1 }, { feature_key: 'web_search', consumed_ai_credits: 8, event_count: 1 }, { feature_key: 'site_knowledge', consumed_ai_credits: 4, event_count: 1 }, { feature_key: 'image_generation', consumed_ai_credits: 2, event_count: 1 }] },
        pagination: { limit, offset, total, has_more: offset + limit < total },
        items,
      });
      return;
    }

    if (pathname === '/account/credit-event-buckets') {
      await fulfillJson(route, {
        contract_version: 'portal-credit-event-buckets-v1',
        account_id: 'acct_portal',
        generated_at: '2026-04-07T10:00:00Z',
        period_start_at: '2026-04-01T00:00:00Z',
        period_end_at: '2026-04-30T00:00:00Z',
        bucket: url.searchParams.get('bucket') || '30m',
        bucket_seconds: 1800,
        timezone: 'UTC',
        filters: {
          window: url.searchParams.get('window') || '7d',
          site_id: url.searchParams.get('site_id') || '',
          feature: url.searchParams.get('feature') || '',
        },
        summary: { bucket_count: 1, consumed_ai_credits: 18 },
        pagination: { limit: 20, offset: 0, total: 1, has_more: false },
        items: [{
          bucket_id: '30m:986594',
          start_at: '2026-04-07T09:30:00Z',
          end_at: '2026-04-07T10:00:00Z',
          consumed_ai_credits: 18,
          event_count: 1,
          site_count: 1,
          top_feature_key: 'content_generation',
          feature_totals: [{ feature_key: 'content_generation', consumed_ai_credits: 18, event_count: 1 }],
        }],
      });
      return;
    }

    if (pathname === '/account/credit-orders' && route.request().method() === 'POST') {
      expect(route.request().postDataJSON()).toEqual({ ai_credits: 137, provider: 'alipay' });
      await fulfillJson(route, {
        site_id: '',
        account_id: 'acct_portal',
        order: {
          order_id: 'pay_credit_purchase_new_tab',
          account_id: 'acct_portal',
          provider: 'alipay',
          status: 'pending',
          amount: 1.37,
          currency: 'CNY',
          subject: 'Npcink AI Cloud 购买 137 AI 积分',
          checkout_url: 'https://pay.example.com/pay_credit_purchase_new_tab',
          available_actions: ['continue_payment', 'cancel'],
          purchase_kind: 'credit_purchase',
          credit_purchase: {
            ai_credits: 137,
            amount: 1.37,
            currency: 'CNY',
          },
          status_detail: { code: 'awaiting_payment_confirmation' },
          created_at: '2026-04-07T10:05:00Z',
        },
      });
      return;
    }

    const paymentOrderCancellation = pathname.match(
      /^\/account\/payment-orders\/([^/]+)\/cancellation$/
    );
    if (paymentOrderCancellation && route.request().method() === 'POST') {
      const orderId = decodeURIComponent(paymentOrderCancellation[1]);
      canceledPaymentOrderIds.add(orderId);
      await fulfillJson(route, {
        account_id: 'acct_portal',
        order: {
          order_id: orderId,
          account_id: 'acct_portal',
          provider: 'alipay',
          status: 'canceled',
          amount: 99,
          currency: 'CNY',
          subject: '购买 9,900 AI 积分',
          checkout_url: '',
          available_actions: [],
          purchase_kind: 'credit_purchase',
          status_detail: { code: 'canceled' },
          created_at: '2026-04-07T09:00:00Z',
        },
      });
      return;
    }

    const paymentOrderDetail = pathname.match(/^\/account\/payment-orders\/([^/]+)$/);
    if (paymentOrderDetail && route.request().method() === 'GET') {
      const orderId = decodeURIComponent(paymentOrderDetail[1]);
      if (options.paymentReturnFlow && orderId === 'pay_return_polling') {
        paymentReturnPollCount += 1;
        const status = paymentReturnPollCount === 1
          ? 'pending'
          : options.paymentReturnProcessingStep && paymentReturnPollCount === 2
            ? 'processing'
            : options.paymentReturnTerminalStatus || 'paid';
        if (status === 'paid' && options.delaySessionRefresh) await paymentConfirmationGate;
        paymentReturnConfirmed = status === 'paid';
        await fulfillJson(route, {
          account_id: 'acct_portal',
          order: {
            order_id: orderId,
            account_id: 'acct_portal',
            provider: 'alipay',
            status,
            amount: 0.01,
            currency: 'CNY',
            subject: 'Npcink AI Cloud 购买 9,900 AI 积分',
            checkout_url: '',
            available_actions: status === 'pending' ? ['cancel'] : [],
            purchase_kind: 'credit_purchase',
            credit_purchase: {
              ai_credits: 10000,
              amount: 0.01,
              currency: 'CNY',
            },
            status_detail: {
              code: status === 'paid' ? 'paid_and_granted' : 'awaiting_payment_confirmation',
            },
            created_at: '2026-04-07T10:00:00Z',
            paid_at: status === 'paid' ? '2026-04-07T10:01:00Z' : '',
          },
        });
        return;
      }
    }

    if (pathname === '/account/payment-orders') {
      const creditPurchaseCanceled = canceledPaymentOrderIds.has('pay_pending_visible');
      const statusGroup = new URL(route.request().url()).searchParams.get('status_group') || 'all';
      const allOrders = [
        {
          order_id: 'pay_plus_pending',
          account_id: 'acct_portal',
          provider: 'alipay',
          status: 'pending',
          amount: 15,
          currency: 'CNY',
          subject: 'Npcink AI Cloud Plus 月度套餐',
          checkout_url: 'https://pay.example.com/pay_plus_pending',
          available_actions: ['continue_payment', 'cancel'],
          purchase_kind: 'subscription_plan',
          expires_at: '2026-04-07T10:30:00Z',
          metadata: {
            subscription_order_id: 'sord_plus_pending',
            target_tier_id: 'plus',
          },
          status_detail: {
            code: 'awaiting_payment_confirmation',
          },
          created_at: '2026-04-07T10:00:00Z',
        },
        {
          order_id: 'pay_pending_visible',
          account_id: 'acct_portal',
          provider: 'alipay',
          status: creditPurchaseCanceled ? 'canceled' : 'pending',
          amount: 99,
          currency: 'CNY',
          subject: 'Npcink AI Cloud 购买 9,900 AI 积分',
          available_actions: creditPurchaseCanceled ? [] : ['cancel'],
          purchase_kind: 'credit_purchase',
          credit_purchase: {
          },
          status_detail: {
            code: creditPurchaseCanceled ? 'canceled' : 'awaiting_payment_confirmation',
          },
          created_at: '2026-04-07T09:00:00Z',
        },
        {
          order_id: 'pay_expired_visible',
          account_id: 'acct_portal',
          provider: 'alipay',
          status: 'canceled',
          amount: 349,
          currency: 'CNY',
          subject: '购买 34,900 AI 积分',
          available_actions: [],
          purchase_kind: 'credit_purchase',
          status_detail: {
            code: 'expired_unpaid',
          },
          created_at: '2026-04-06T09:00:00Z',
        },
      ];
      if (options.paymentReturnFlow) {
        const terminal = paymentReturnPollCount > (options.paymentReturnProcessingStep ? 2 : 1);
        allOrders.unshift({
          order_id: 'pay_return_polling', account_id: 'acct_portal', provider: 'alipay',
          status: terminal ? options.paymentReturnTerminalStatus || 'paid' : 'pending',
          amount: 0.01, currency: 'CNY', subject: '购买 9,900 AI 积分',
          available_actions: [], purchase_kind: 'credit_purchase',
          status_detail: { code: terminal ? options.paymentReturnTerminalStatus || 'paid_and_granted' : 'awaiting_payment_confirmation' },
          created_at: '2026-04-07T10:00:00Z',
        });
      }
      const groupedOrders = allOrders.filter((order) => {
        if (statusGroup === 'pending') return order.status === 'pending';
        if (statusGroup === 'paid') return order.status === 'paid';
        if (statusGroup === 'closed') return ['canceled', 'refunded'].includes(order.status);
        return true;
      });
      const counts = {
        all: allOrders.length,
        pending: allOrders.filter((order) => order.status === 'pending').length,
        paid: allOrders.filter((order) => order.status === 'paid').length,
        closed: allOrders.filter((order) => ['canceled', 'refunded'].includes(order.status)).length,
      };
      await fulfillJson(route, {
        site_id: '',
        account_id: 'acct_portal',
        generated_at: '2026-04-07T10:00:00Z',
        status_group: statusGroup,
        counts,
        visibility: {
          canceled_orders_visible_days: 7,
          database_records_deleted: false,
        },
        pagination: {
          limit: 10,
          offset: 0,
          total: groupedOrders.length,
          has_more: false,
        },
        items: groupedOrders,
      });
      return;
    }

    if (pathname === '/account/plan-offers') {
      if (options.commercialEmergencyStop) {
        await fulfillJson(route, {
          commercial_available: false, items: [], comparison_tiers: [],
          trial: { available: false, state: 'unavailable', allowed_tiers: [] },
        });
        return;
      }
      await fulfillJson(route, {
        account_id: 'acct_portal',
        principal_id: 'principal_portal',
        trial: { available: true, trial_days: 14, allowed_tiers: ['plus', 'pro'] },
        comparison_tiers: [
          {
            tier_id: 'free', label: 'Free', plan_id: 'free', plan_version_id: 'free_v1',
            comparison_rights: {
              monthly_points: { state: 'limited', value: 300 }, site_limit: { state: 'limited', value: 1 },
            },
            amount: null, currency: 'CNY', billing_cycle: null, purchase_mode: 'included',
          },
          {
            tier_id: 'plus', label: 'Plus', plan_id: 'plus', plan_version_id: 'plus_v1',
            comparison_rights: {
              monthly_points: { state: 'limited', value: 3000 }, site_limit: { state: 'unconfigured', value: null },
            },
            amount: 15, currency: 'CNY', billing_cycle: 'monthly', purchase_mode: 'self_serve',
          },
          {
            tier_id: 'pro', label: 'Pro', plan_id: 'pro', plan_version_id: 'pro_v1',
            comparison_rights: {
              monthly_points: { state: 'limited', value: 10000 }, site_limit: { state: 'limited', value: 5 },
            },
            amount: 29, currency: 'CNY', billing_cycle: 'monthly', purchase_mode: 'self_serve',
          },
        ],
        items: [
          {
            offer_id: 'plus_monthly_v1',
            plan_id: 'plus',
            plan_version_id: 'plus_v1',
            tier_id: 'plus',
            billing_cycle: 'monthly',
            amount: 15,
            currency: 'CNY',
            purchase_mode: 'self_serve',
            status: 'active',
            trial_enabled: true,
            trial_days: 14,
            trial_credit_limit: 3000,
            trial_requires_approval: false,
          },
          {
            offer_id: 'pro_monthly_v1',
            plan_id: 'pro',
            plan_version_id: 'pro_v1',
            tier_id: 'pro',
            billing_cycle: 'monthly',
            amount: 29,
            currency: 'CNY',
            purchase_mode: 'self_serve',
            status: 'active',
            trial_enabled: true,
            trial_days: 14,
            trial_credit_limit: 5000,
            trial_requires_approval: false,
          },
        ],
      });
      return;
    }

    if (pathname === '/support-requests') {
      await fulfillJson(route, {
        summary: {
          open: 1,
          in_progress: 0,
          resolved: 0,
          closed: 0,
        },
        pagination: {
          limit: 50,
          offset: 0,
          total: 2,
          has_more: false,
        },
        items: [
          {
            request_id: 'ticket_portal_e2e_open',
            topic: 'billing',
            status: 'open',
            title: 'Payment order status looks wrong',
            description: 'Please check the latest account payment order.',
            created_at: '2026-04-07T09:05:00Z',
            updated_at: '2026-04-07T09:05:00Z',
          },
          {
            request_id: 'ticket_portal_e2e_other_site',
            topic: 'site',
            status: 'resolved',
            site_id: 'site_not_selected',
            title: 'A different site needs review',
            description: 'This ticket belongs to another site in the account.',
            created_at: '2026-04-06T09:05:00Z',
            updated_at: '2026-04-06T10:05:00Z',
          },
        ],
      });
      return;
    }

    if (pathname === '/support-requests/ticket_portal_e2e_open') {
      await fulfillJson(route, {
        request: {
          request_id: 'ticket_portal_e2e_open',
          topic: 'billing',
          status: 'open',
          priority: 'normal',
          title: 'Payment order status looks wrong',
          description: 'Please check the latest account payment order.',
          created_at: '2026-04-07T09:05:00Z',
          updated_at: '2026-04-07T09:05:00Z',
        },
        messages: [
          {
            message_id: 'support_message_portal_e2e_open',
            request_id: 'ticket_portal_e2e_open',
            author_kind: 'customer',
            body: 'Please check the latest account payment order.',
            created_at: '2026-04-07T09:05:00Z',
          },
        ],
        attachments: [],
        feedback: null,
      });
      return;
    }

    if (pathname === '/support-requests/ticket_portal_e2e_other_site') {
      await fulfillJson(route, {
        request: {
          request_id: 'ticket_portal_e2e_other_site',
          topic: 'site',
          status: 'closed',
          priority: 'normal',
          site_id: 'site_not_selected',
          title: 'A different site needs review',
          description: 'This ticket belongs to another site in the account.',
          created_at: '2026-04-06T09:05:00Z',
          updated_at: '2026-04-06T10:05:00Z',
        },
        messages: [],
        attachments: [],
        feedback: null,
      });
      return;
    }

    if (pathname === '/account/audit-summary') {
      await fulfillJson(route, {
        generated_at: '2026-04-07T10:00:00Z',
        totals: {
          events: 12,
          succeeded: 12,
          error: 0,
        },
        groups: [
          {
            event_kind: 'portal_magic_link.consumed',
            outcome: 'success',
            count: 1,
            first_seen_at: '2026-04-07T09:00:00Z',
            last_seen_at: '2026-04-07T09:00:00Z',
          },
        ],
      });
      return;
    }

    if (pathname === '/account/audit-events') {
      const limit = Number(url.searchParams.get('limit') || 10);
      const events = Array.from({ length: 12 }, (_, index) => ({
        event_id: `audit_portal_${String(index + 1).padStart(3, '0')}`,
        event_kind: index === 0 ? 'portal_magic_link.consumed' : 'run',
        outcome: 'success',
        created_at: `2026-04-07T09:${String(index).padStart(2, '0')}:00Z`,
        trace_id: index === 0 ? 'trace_portal_e2e' : '',
      }));
      await fulfillJson(route, {
        items: events.slice(0, limit),
      });
      return;
    }

    if (
      pathname === '/sites/site_attention/vector-observability'
      || pathname === '/sites/site_clear/vector-observability'
    ) {
      const isClearSite = pathname.includes('site_clear');
      await fulfillJson(route, {
        contract_version: 'magick-vector-observability-summary-v1',
        site_id: isClearSite ? 'site_clear' : 'site_attention',
        generated_at: '2026-04-07T10:00:00Z',
        window: {
          hours: 168,
          start_at: '2026-03-31T10:00:00Z',
          end_at: '2026-04-07T10:00:00Z',
        },
        totals: {
          index_jobs_total: isClearSite ? (options.knowledgeSlow ? 99 : 3) : 0,
          index_succeeded_total: isClearSite ? (options.knowledgeSlow ? 99 : 3) : 0,
          index_failed_total: 0,
          index_success_rate: isClearSite ? 1 : 0,
          accepted_documents_total: isClearSite ? 86 : 0,
          indexed_documents_total: isClearSite ? 86 : 0,
          indexed_chunks_total: isClearSite ? 214 : 0,
          failed_documents_total: 0,
          deleted_entries_total: 0,
          avg_index_duration_ms: 0,
          p95_index_duration_ms: 0,
          last_index_job_finished_at: isClearSite ? '2026-04-07T09:30:00Z' : '',
          search_queries_total: isClearSite ? (options.knowledgeSlow ? 106 : 32) : 0,
          search_succeeded_total: isClearSite ? (options.knowledgeSlow ? 106 : 32) : 0,
          search_failed_total: 0,
          search_success_rate: isClearSite ? 1 : 0,
          no_hit_total: isClearSite ? (options.knowledgeSlow ? 13 : options.knowledgeWarning ? 16 : 3) : 0,
          no_hit_rate: isClearSite ? (options.knowledgeSlow ? 0.1226 : options.knowledgeWarning ? 0.5 : 0.09375) : 0,
          avg_search_latency_ms: 0,
          p95_search_latency_ms: options.knowledgeSlow ? 5391 : 0,
          avg_top1_score: 0,
          avg_result_score: 0,
          last_search_finished_at: isClearSite ? '2026-04-07T09:45:00Z' : '',
          active_site_count: isClearSite ? 1 : 0,
          indexed_site_count: isClearSite ? 1 : 0,
          current_document_count: isClearSite ? 86 : 0,
          current_chunk_count: isClearSite ? 214 : 0,
        },
        health: {
          status: isClearSite ? (options.knowledgeWarning || options.knowledgeSlow ? 'warning' : 'ok') : 'inactive',
          score: isClearSite ? 100 : 0,
          summary: '',
        },
        timeline: [],
        intents: [],
        index_snapshots: isClearSite
          ? [{
              site_id: 'site_clear',
              document_count: 86,
              chunk_count: 214,
              post_type_counts: { post: 80, page: 6 },
              source_type_counts: { wordpress: 86 },
              last_indexed_at: '2026-04-07T09:30:00Z',
              embedding_provider: options.localKnowledgePreview ? 'ollama-m4-embedding' : 'hidden-from-portal',
              embedding_model: 'hidden-from-portal',
              embedding_dimensions: 1024,
              vector_backend: options.localKnowledgePreview ? 'postgres_json' : 'hidden-from-portal',
              captured_at: '2026-04-07T09:30:00Z',
            }]
          : [],
        errors: [],
      });
      return;
    }

    const siteSummaryErrorPath = `/sites/${options.siteSummaryErrorSiteId || 'site_attention'}/summary`;
    if (options.siteSummaryErrorCode && pathname === siteSummaryErrorPath) {
      const statusByCode: Record<string, number> = {
        'auth.site_not_found': 404,
        'auth.site_inactive': 403,
        'auth.site_suspended': 403,
        'provider_connection.auth_failed': 502,
      };
      await fulfillError(
        route,
        options.siteSummaryErrorCode,
        statusByCode[options.siteSummaryErrorCode] || 503
      );
      return;
    }

    if (pathname === '/sites/site_attention/summary') {
      await fulfillJson(route, {
        site_id: 'site_attention',
        site: {
          site_id: 'site_attention',
          name: 'Attention Site',
          site_url: options.connectionGuidanceCode ? 'https://attention.example.test' : '',
          platform_kind: 'wordpress',
          status: 'active',
        },
        covered_by_subscription_id: 'sub_growth',
        subscription_status: 'expired',
        package_alias: 'Pro',
        coverage: {
          subscription_id: 'sub_growth',
          status: 'expired',
          plan_id: 'plan_growth',
          plan_version_id: 'plan_growth_v1',
          current_period_start_at: '2026-04-01T00:00:00Z',
          current_period_end_at: '2026-04-12T00:00:00Z',
        },
        entitlement_snapshot: {
          requests_limit: 1000,
          tokens_limit: 50000,
          features: ['usage', 'billing'],
        },
      });
      return;
    }

    if (pathname === '/sites/site_attention/monitoring-overview') {
      await fulfillJson(route, {
        contract_version: 'magick-site-monitoring-overview-v1',
        site_id: 'site_attention',
        generated_at: '2026-04-07T10:00:00Z',
        window: {
          hours: 24,
          start_at: '2026-04-06T10:00:00Z',
          end_at: '2026-04-07T10:00:00Z',
        },
        health: {
          status: 'warning',
          score: 72,
          summary: '1 monitoring area should be reviewed.',
          components_count: 3,
        },
        action_required: [
          {
            code: options.connectionGuidanceCode || 'plugin_observability.plugin_error',
            severity: options.connectionGuidanceCode === 'site_monitoring.connection_credential_missing' ? 'error' : 'warning',
            source: 'plugins',
            title: 'Plugin error detected',
            detail: 'Adapter reported wordpress.fatal_error.',
            suggested_action: 'Open plugin monitoring.',
            sort_weight: 30,
          },
        ],
        quota: {
          period_start_at: '2026-04-01T00:00:00Z',
          period_end_at: '2026-04-12T00:00:00Z',
          runs: { used: 21, limit: 1000, remaining: 979, usage_ratio: 0.021, over_limit: false },
          tokens: { used: 5000, limit: 50000, remaining: 45000, usage_ratio: 0.1, over_limit: false },
          cost: { used: 18.42, limit: 250, remaining: 231.58, usage_ratio: 0.073, over_limit: false },
          top_pressure: 'none',
          summary: 'Quota is within current limits.',
        },
        activity: {
          last_seen_at: '2026-04-07T09:00:00Z',
          plugin_events_total: options.successfulRuntimeWithoutReports ? 0 : 24,
          plugin_errors_total: options.connectionGuidanceCode ? 0 : 2,
          media_jobs_total: 4,
          media_failed_total: 0,
          vector_searches_total: 8,
          vector_no_hit_total: 1,
          runtime_runs_total: options.successfulRuntimeWithoutReports ? 15 : 21,
          runtime_success_rate: options.successfulRuntimeWithoutReports ? 1 : 0.98,
          runtime_p95_latency_ms: 520,
        },
        components: [
          {
            component: 'plugins',
            status: 'warning',
            score: 70,
            summary: 'Plugin telemetry reports recent errors.',
          },
          {
            component: 'media',
            status: 'ok',
            score: 92,
            summary: 'Media processing is healthy.',
          },
          {
            component: 'vector',
            status: 'ok',
            score: 88,
            summary: 'Site knowledge search is healthy.',
          },
        ],
      });
      return;
    }

    if (pathname === '/sites/site_attention/plugin-observability') {
      await fulfillJson(route, {
        contract_version: 'magick-plugin-observability-v1',
        site_id: 'site_attention',
        generated_at: '2026-04-07T10:00:00Z',
        window: {
          hours: 24,
          start_at: '2026-04-06T10:00:00Z',
          end_at: '2026-04-07T10:00:00Z',
        },
        totals: {
          events_total: 24,
          ok_total: 22,
          error_total: 2,
          success_rate: 0.92,
          avg_latency_ms: 410,
          last_seen_at: '2026-04-07T09:00:00Z',
        },
        health: {
          status: 'warning',
          score: 70,
          summary: 'Plugin telemetry reports recent errors.',
          reasons: ['wordpress.fatal_error'],
        },
        attention: [],
        attention_workflow: {
          active: 0,
          acknowledged: 0,
          muted: 0,
          resolved: 0,
          total: 0,
          needs_attention: 0,
        },
        digest: {
          period_label: 'Last 24h',
          window_hours: 24,
          headline: 'Plugin errors need review',
          bullets: ['Adapter reported wordpress.fatal_error.'],
          top_plugin_slug: 'magick-ai-adapter',
          top_error_code: 'wordpress.fatal_error',
        },
        plugins: [],
        timeline: [],
        errors: [],
        recent_errors: [],
      });
      return;
    }

    if (pathname === '/sites/site_clear/summary') {
      await fulfillJson(route, {
        site_id: 'site_clear',
        site: {
          site_id: 'site_clear',
          name: 'Clear Site',
          site_url: 'https://clear.example.test',
          platform_kind: 'wordpress',
          status: 'active',
        },
        covered_by_subscription_id: 'sub_growth',
        subscription_status: 'active',
        package_alias: '',
        coverage: {
          subscription_id: 'sub_growth',
          status: 'active',
          plan_id: 'plan_growth',
          plan_version_id: 'plan_growth_v1',
          current_period_start_at: '2026-04-01T00:00:00Z',
          current_period_end_at: '2026-04-30T00:00:00Z',
        },
        entitlement_snapshot: {
          requests_limit: 2000,
          tokens_limit: 100000,
          features: ['usage', 'billing', 'audit'],
        },
        customer_status: {
          status: 'degraded',
          needs_attention: true,
          issue_count: 1,
          generated_at: '2026-04-07T10:00:00Z',
        },
        generated_at: '2026-04-07T10:00:00Z',
      });
      return;
    }

    if (pathname === '/sites/site_attention/billing-snapshots') {
      await fulfillJson(route, {
        site_id: 'site_attention',
        items: [
          {
            snapshot_id: 'bill_attention_current',
            site_id: 'site_attention',
            subscription_id: 'sub_growth',
            period_start_at: '2026-04-01T00:00:00Z',
            period_end_at: '2026-04-12T00:00:00Z',
            generated_at: '2026-04-07T10:00:00Z',
            currency: 'USD',
            totals: {
              cost: 18.42,
              runs: 21,
              provider_calls: 21,
              tokens_total: 5000,
            },
          },
        ],
      });
      return;
    }

    if (pathname === '/sites/site_attention/billing-snapshots/reconciliation') {
      await fulfillJson(route, {
        site_id: 'site_attention',
        snapshot: {
          snapshot_id: 'bill_attention_current',
          generated_at: '2026-04-07T10:00:00Z',
          totals: {
            cost: 18.42,
          },
          plan_version_id: 'plan_growth_v1',
        },
        reconciliation: {
          deltas: {
            cost: 0,
          },
        },
      });
      return;
    }

    if (pathname === '/sites/site_clear/billing-snapshots') {
      await fulfillJson(route, {
        site_id: 'site_clear',
        items: [
          {
            snapshot_id: 'bill_clear_current',
            site_id: 'site_clear',
            subscription_id: 'sub_growth',
            period_start_at: '2026-04-01T00:00:00Z',
            period_end_at: '2026-04-30T00:00:00Z',
            generated_at: '2026-04-07T10:00:00Z',
            currency: 'USD',
            totals: {
              cost: 42.16,
              runs: 55,
              provider_calls: 55,
              tokens_total: 12000,
            },
          },
        ],
      });
      return;
    }

    if (pathname === '/sites/site_clear/billing-snapshots/reconciliation') {
      await fulfillJson(route, {
        site_id: 'site_clear',
        snapshot: {
          snapshot_id: 'bill_clear_current',
          generated_at: '2026-04-07T10:00:00Z',
          totals: {
            cost: 42.16,
          },
          plan_version_id: 'plan_growth_v1',
        },
        reconciliation: {
          deltas: {
            cost: 0,
          },
        },
      });
      return;
    }

    if (pathname === '/sites/site_attention/usage-summary') {
      await fulfillJson(route, {
        site_id: 'site_attention',
        timezone: 'Asia/Shanghai',
        generated_at: '2026-04-07T10:00:00Z',
        windows: {
          today: {
            start_at: '2026-04-07T00:00:00Z',
            end_at: '2026-04-07T10:00:00Z',
            runs_total: 8,
            provider_calls_total: 8,
            tokens_in_total: 400,
            tokens_out_total: 1200,
            success_rate: 1.0,
            avg_latency_ms: 380,
          },
          rolling_24h: {
            start_at: '2026-04-06T10:00:00Z',
            end_at: '2026-04-07T10:00:00Z',
            runs_total: 21,
            provider_calls_total: 21,
            tokens_in_total: 1000,
            tokens_out_total: 4000,
            success_rate: 0.98,
            avg_latency_ms: 420,
          },
        },
      });
      return;
    }

    if (pathname === '/sites/site_attention/entitlements') {
      await fulfillJson(route, {
        site_id: 'site_attention',
        site: {
          site_id: 'site_attention',
          site_name: 'Attention Site',
          status: 'provisioning',
        },
        subscription: {
          status: 'expired',
          plan_id: 'plan_growth',
          current_period_start_at: '2026-04-01T00:00:00Z',
          current_period_end_at: '2026-04-12T00:00:00Z',
        },
        plan_version: {
          plan_id: 'plan_growth',
          version_label: 'v1',
          budgets: {
            max_runs_per_period: 1000,
            max_tokens_per_period: 50000,
            max_cost_cny_per_period: 250,
          },
        },
        entitlement_snapshot: {
          requests_limit: 1000,
          tokens_limit: 50000,
          entitlements: {
            portal: ['usage', 'billing'],
          },
          budgets: {
            max_cost_cny_per_period: 250,
          },
        },
        policy: {},
        period_start_at: '2026-04-01T00:00:00Z',
        period_end_at: '2026-04-12T00:00:00Z',
        usage_totals: {
          provider_calls: 21,
          tokens_total: 5000,
          cost: 18.42,
        },
        subscription_grace: {
          active: true,
          subscription_status: 'expired',
          grace_period_days: 3,
          grace_until_at: '2026-04-15T00:00:00Z',
        },
        budget_state: {
          runs: {
            current_total: 21,
            limit: 1000,
            over_limit: false,
          },
          tokens: {
            current_total: 5000,
            limit: 50000,
            over_limit: false,
          },
          cost: {
            current_total: 18.42,
            limit: 250,
            over_limit: false,
          },
        },
        generated_at: '2026-04-07T10:00:00Z',
      });
      return;
    }

    if (pathname === '/sites/site_attention/credit-ledger') {
      await fulfillJson(route, {
        site_id: 'site_attention',
        account_id: 'acct_portal',
        generated_at: '2026-04-07T10:00:00Z',
        period_start_at: '2026-04-01T00:00:00Z',
        period_end_at: '2026-04-12T00:00:00Z',
        rate_version: 'portal-e2e-v1',
        pagination: {
          limit: 12,
          offset: 0,
          total: 1,
          has_more: false,
        },
        summary: {
          total_ai_credits: 120,
          consumed_ai_credits: 18,
          granted_ai_credits: 120,
          net_used_ai_credits: 18,
          entry_count: 1,
        },
        items: [
          {
            ledger_entry_id: 'ledger_attention_001',
            site_id: 'site_attention',
            source_type: 'runtime',
            category: 'hosted_runtime',
            category_label: 'Hosted runtime',
            explanation: 'Runtime execution credits',
            ai_credit_delta: -18,
            consumed_ai_credits: 18,
            net_ai_credit_delta: -18,
            quantity: 21,
            unit: 'run',
            rate: 1,
            rate_unit: 'run',
            rate_version: 'portal-e2e-v1',
            created_at: '2026-04-07T09:30:00Z',
          },
        ],
      });
      return;
    }

    if (pathname === '/sites/site_attention/payment-orders') {
      await fulfillJson(route, {
        site_id: 'site_attention',
        account_id: 'acct_portal',
        generated_at: '2026-04-07T10:00:00Z',
        pagination: {
          limit: 8,
          offset: 0,
          total: 0,
          has_more: false,
        },
        items: [],
      });
      return;
    }

    await route.fulfill({
      status: 404,
      contentType: 'application/json',
      body: JSON.stringify({
        status: 'error',
        error_code: 'not_found',
        message: 'not_found',
        data: {},
        meta: { trace_id: 'portal-workspace-e2e', revision: 'm6' },
      }),
    });
  });

  return {
    accountEntitlementsRequestCount: () => accountEntitlementsRequestCount,
    accountProjectionRequestCount: () => accountProjectionRequestCount,
    accountProjectionRequests: () => [...accountProjectionRequests],
    loginVerified: () => loginVerified,
    portalStateMutationRequestCount: () => portalStateMutationRequestCount,
    sessionRequestCount: () => sessionRequestCount,
    paymentSessionRefreshRequestCount: () => paymentSessionRefreshRequestCount,
    totpStatusRequestCount: () => totpStatusRequestCount,
    paymentEntitlementsRequestCount: () => paymentEntitlementsRequestCount,
    releasePaymentConfirmation: () => releasePaymentConfirmationGate?.(),
    releaseSessionRefresh: () => releaseSessionRefreshGate?.(),
  };
}

test('single active site is selected automatically and shows the bonus on home', async ({ page }, info) => {
  await page.setViewportSize({ width: 1024, height: 800 });
  const selections: string[] = [];
  page.on('request', request => {
    if (request.url().endsWith('/session/site')) selections.push(request.postDataJSON().site_id);
  });
  await installPortalMocks(page, { singleReadySite: true, withoutSelectedContext: true, firstConnectionBonus: true });
  await page.goto('/portal');
  const bonus = page.getByRole('link', { name: /含首次连接赠分|first connection credits/i });
  await expect(bonus).toContainText('800');
  await expect(bonus).toContainText('500');
  await expect(bonus).toContainText('2027');
  expect(selections).toEqual(['site_clear']);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: info.outputPath('home-bonus.png') });
  await bonus.click();
  await expect(page.locator('[data-portal-billing="open-credit-sources"]')).toContainText('500');
});

test('read-only billing cannot start a credit purchase even by deep link', async ({ page }) => {
  const calls = await installPortalMocks(page, { billingReadOnly: true, zeroEntitlements: true });
  await page.goto('/portal');
  await expect(page.locator('[data-portal-home="attention-focus"] a[href="/portal/billing#usage"]')).toBeVisible();
  await page.goto('/portal/billing?action=credits');
  const dialog = page.getByRole('dialog');
  await expect(dialog.getByRole('alert')).toContainText(/billing access|账单管理权限/);
  await expect(dialog.getByRole('textbox')).toBeDisabled();
  await expect(dialog.getByRole('button', { name: /Continue to payment|确认支付/i })).toBeDisabled();
  await expect(page.locator('a[href="/portal/billing?action=credits"]')).toHaveCount(0);
  expect(calls.portalStateMutationRequestCount()).toBe(0);
});

test('first connection bonus is distinct from paid credits', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1024, height: 800 });
  await installPortalMocks(page, { firstConnectionBonus: true });
  await page.goto('/portal/billing');
  const quota = page.locator('[data-portal-billing="open-credit-sources"]');
  await expect(quota).toContainText(/First connection bonus|首次连接赠分/);
  await expect(quota).toContainText('500');
  await expect(quota).toContainText(/2027/);
  expect(await quota.evaluate(el => el.scrollWidth <= el.clientWidth)).toBe(true);
  await page.screenshot({path: testInfo.outputPath('bonus-quota.png')});
  await quota.click();
  const dialog = page.getByRole('dialog');
  await expect(dialog).toContainText(/2027/);
  await expect(dialog).toContainText(/Package credits are used first|先用套餐积分/);
  await page.screenshot({path: testInfo.outputPath('connection-bonus.png')});
});

test('self-service credit quantity is priced in fen without choosing a product', async ({ page }, testInfo) => {
  await installPortalMocks(page);
  await page.goto('/portal/billing');
  await page.getByRole('link', { name: /Buy credits|购买 AI 积分/i }).click();
  const dialog = page.getByRole('dialog', { name: /Buy credits|购买 AI 积分/i });
  const input = dialog.getByRole('textbox');
  const pay = dialog.getByRole('button', { name: /Continue to payment|确认支付/i });
  await expect(dialog.getByRole('radio')).toHaveCount(0);
  for (const invalid of ['0', '1.2', '-3', '150001', '1e3']) {
    await input.fill(invalid);
    await expect(pay).toBeDisabled();
  }
  await input.fill('137');
  await expect(dialog.getByText('¥1.37')).toBeVisible();
  await expect(pay).toBeEnabled();
  await page.screenshot({path: testInfo.outputPath('purchase.png')});
  const order = page.waitForRequest(request => request.url().endsWith('/account/credit-orders'));
  await pay.click();
  expect((await order).postDataJSON()).toEqual({ ai_credits: 137, provider: 'alipay' });
});

test('commercial emergency stop blocks package dialogs and preserves account history, then recovers', async ({ page }, testInfo) => {
  const options = { commercialEmergencyStop: true };
  const state = await installPortalMocks(page, options);
  await page.goto('/portal/billing?action=upgrade');
  const packageDialog = page.getByRole('dialog', { name: /Choose a package|选择套餐/i });
  await expect(packageDialog.getByText(/New purchases and trials are temporarily unavailable|购买和新试用暂时不可用/)).toBeVisible();
  await expect(packageDialog.getByRole('radio', { name: /Pro/i })).toHaveCount(0);
  await expect(packageDialog.getByRole('button', { name: /Trial eligibility|试用资格/i })).toBeDisabled();
  await page.screenshot({ path: testInfo.outputPath('commercial-paused.png'), fullPage: true });

  await page.goto('/portal/billing?action=credits');
  const creditDialog = page.getByRole('dialog', { name: /Buy credits|购买 AI 积分/i });
  await expect(creditDialog.getByRole('radio')).toHaveCount(0);
  await expect(creditDialog.getByText(/New purchases and trials are temporarily unavailable|购买和新试用暂时不可用/)).toBeVisible();
  await expect(creditDialog.getByRole('button', { name: /Continue to payment|确认支付/i })).toBeDisabled();
  await page.goto('/portal/account');
  await expect(page.locator('[data-portal-billing="payment-orders-table"]')).toBeVisible();
  await expect(page.getByRole('button', { name: /Trial eligibility|试用资格/i })).toHaveCount(0);
  expect(state.portalStateMutationRequestCount()).toBe(0);

  options.commercialEmergencyStop = false;
  await page.goto('/portal/billing?action=upgrade');
  await expect(packageDialog.getByRole('radio', { name: /Pro/i })).toBeEnabled();
  await packageDialog.getByRole('button', { name: /Trial eligibility|试用资格/i }).click();
  const trialDialog = page.getByRole('dialog', { name: /Trial eligibility|试用资格/i });
  await expect(trialDialog.getByRole('button', { name: /Start 14-day Pro trial|开始 14 天 Pro 试用/i })).toBeEnabled();
  await page.screenshot({ path: testInfo.outputPath('commercial-restored.png'), fullPage: true });
  await page.goto('/portal/billing?action=credits');
  await creditDialog.getByRole('textbox').fill('137');
  await expect(creditDialog.getByText('¥1.37')).toBeVisible();
  await expect(creditDialog.getByRole('button', { name: /Continue to payment|确认支付/i })).toBeEnabled();
  expect(state.portalStateMutationRequestCount()).toBe(0);
});

test('portal workspace interaction path: account overview to site detail and service pages', async ({
  page,
}, testInfo) => {
  await installPortalMocks(page);

  await page.goto('/portal');

  const portalPrimaryNav = page.locator('[data-ui="portal-primary-nav"]');
  // Usage merged into Package (site usage lives in the 站点用量 dialog): 4 primary links.
  await expect(portalPrimaryNav.locator('> a')).toHaveCount(4);
  await expect(portalPrimaryNav.getByRole('link', { name: /^Service$|^服务$|^服務$/i })).toBeVisible();
  await expect(portalPrimaryNav.getByRole('link', { name: /^Package$|^套餐$|^Plan & credits$|^套餐与积分$/i })).toBeVisible();
  await expect(portalPrimaryNav.getByRole('link', { name: /^Usage$|^用量$/i })).toHaveCount(0);
  await expect(portalPrimaryNav.getByRole('link', { name: /^Tickets$|^工单$|^工單$/i })).toBeVisible();
  await expect(portalPrimaryNav.getByRole('link', { name: /^Account$|^账号$|^帳號$/i })).toBeVisible();
  await expect(portalPrimaryNav.getByRole('link', { name: /^Billing$|^账单$|^帳單$/i })).toHaveCount(0);
  await expect(portalPrimaryNav.getByRole('link', { name: /^Monitoring$|^监控$|^監控$/i })).toHaveCount(0);
  await expect(portalPrimaryNav.getByRole('link', { name: /^AI Insights$|^AI 分析$/i })).toHaveCount(0);
  await expect(portalPrimaryNav.getByRole('link', { name: /^Keys$|^密钥$|^金鑰$/i })).toHaveCount(0);
  await expect(portalPrimaryNav.getByRole('link', { name: /^Audit$|^审计$|^稽核$/i })).toHaveCount(0);
  await expect(portalPrimaryNav.getByRole('link', { name: /^Settings$|^设置$|^設定$/i })).toHaveCount(0);
  await expect(page.getByRole('heading', { level: 1, name: /^(Service|服务|服務|My service|我的服务|Account service|账号服务)$/i })).toBeVisible();
  await expect(page.getByText(/Current package|当前套餐|目前方案/i).first()).toBeVisible();
  await expect(page.getByText(/2,419|2419/i).first()).toBeVisible();
  const operationOverview = page.locator('[data-portal-home="operation-overview"]');
  // Capacity alerts live on My Sites card top (not floating in operation overview).
  await expect(operationOverview.getByText(/^Bound sites needs attention$|^绑定站点需处理$/i)).toHaveCount(0);
  await expect(
    page
      .locator('[data-portal-home="operation-overview"]')
      .getByText(/^(Tickets|工单|工單)$/i)
  ).toHaveCount(0);
  await expect(page.getByRole('heading', { level: 2, name: /^My sites$|^我的站点$/i })).toBeVisible();
  const sitesWorkspace = page.locator('[data-portal-home="sites-workspace"]');
  await expect(
    sitesWorkspace.getByText(/Multiple capacities need attention|多个容量需要处理|Bound sites needs attention|绑定站点需处理/i).first()
  ).toBeVisible();
  await expect(
    sitesWorkspace.getByText(/Bound sites usage is 2 of 1|绑定站点已使用 2 \/ 1|活动站点容量已使用/i).first()
  ).toBeVisible();
  await expect(sitesWorkspace.locator('[data-portal-sites="view-plan"]').first()).toBeVisible();
  await expect(sitesWorkspace.getByText(/2 enabled sites · Plan limit 5|已启用 2 个站点 · 套餐上限 5 个/i)).toHaveCount(0);
  await expect(sitesWorkspace.getByText(/2 bound sites · Binding limit 15|已绑定 2 个站点 · 最多可绑定 15 个/i)).toHaveCount(0);
  await expect(sitesWorkspace.getByPlaceholder(/Search site name or URL|搜索站点名称或网址/i)).toHaveCount(0);
  await page.goto('/portal?q=Attention');
  const activeSiteSearch = sitesWorkspace.getByPlaceholder(/Search site name or URL|搜索站点名称或网址/i);
  await expect(activeSiteSearch).toBeVisible();
  await expect(activeSiteSearch).toHaveValue('Attention');
  await activeSiteSearch.fill('');
  await expect(page).not.toHaveURL(/(?:\?|&)q=/);
  await expect(sitesWorkspace.getByRole('columnheader', { name: /Context|当前上下文/i })).toHaveCount(0);
  await expect(sitesWorkspace.getByRole('button', { name: /Select site|选择站点/i })).toHaveCount(0);
  await expect(
    sitesWorkspace.locator('[data-portal-sites="desktop-table"]').getByText(/^Connected$|^已接入$/i)
  ).toHaveCount(2);
  const selectedSiteRow = sitesWorkspace.getByRole('row', { name: /Attention Site/i });
  await selectedSiteRow.getByRole('button', { name: /More actions|更多操作|Other actions|其他操作/i }).click();
  await expect(selectedSiteRow.getByRole('button', { name: /Deactivate|停用/i })).toBeVisible();
  await expect(selectedSiteRow.getByRole('button', { name: /Remove site|移除站点/i })).toBeVisible();
  await page.keyboard.press('Escape');
  const unselectedSiteRow = sitesWorkspace.getByRole('row', { name: /Clear Site/i });
  await unselectedSiteRow.getByRole('button', { name: /More actions|更多操作|Other actions|其他操作/i }).click();
  await expect(unselectedSiteRow.getByRole('button', { name: /Remove site|移除站点/i })).toBeVisible();
  await testInfo.attach('p4-e03-portal-service-home', {
    body: await page.screenshot({ fullPage: true }),
    contentType: 'image/png',
  });

  await expect(
    sitesWorkspace.locator('[data-portal-sites="desktop-table"] a[data-portal-sites="site-name"][href="/portal/sites/site_attention#service-status"]')
  ).toBeVisible();
  await page.goto('/portal/sites/site_attention');
  await expect(page).toHaveURL(/\/portal\/sites\/site_attention$/);
  await expect(page.getByRole('heading', { level: 1, name: /attention site/i })).toBeVisible();
  await testInfo.attach('p4-e03-portal-site-health', {
    body: await page.screenshot({ fullPage: true }),
    contentType: 'image/png',
  });

  // Usage merged into Package: site usage (trend + AI credit records) lives in the 站点用量 dialog.
  await page.goto('/portal/usage');
  await expect(page).toHaveURL(/\/portal\/billing(\?[^#]*)?#usage$/);
  await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_attention"]').click();
  const usageDialog = page.locator('[role="dialog"]:has([data-portal-billing="site-usage-dialog"])');
  await expect(usageDialog.getByRole('tab', { name: /^Trend$|^趋势$/i })).toHaveAttribute('aria-selected', 'true');
  await expect(usageDialog.locator('[data-portal-usage="site-dialog-range"]').getByRole('radio', { checked: true })).toHaveText(/24h|24 小时/i);
  await expect(usageDialog.locator('[data-portal-usage="trend-bucket"]').first()).toBeVisible();
  await testInfo.attach('p4-e03-portal-usage', {
    body: await page.screenshot({ fullPage: true }),
    contentType: 'image/png',
  });
  await usageDialog.getByRole('tab', { name: /AI credit records|AI 积分记录/i }).click();
  await usageDialog.getByRole('button', { name: /Content writing|内容生成/i }).first().click();
  await expect(usageDialog.getByText(/AI credit breakdown|AI 积分构成/i)).toBeVisible();
  await expect(usageDialog.locator('[data-portal-usage="event-detail-support-ref"]')).toContainText('run_portal_001');
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');

  await page.goto('/portal/billing');
  await expect(page.getByRole('heading', { level: 1, name: /Package|套餐/i })).toBeVisible();
  await testInfo.attach('p4-e03-portal-package-entitlement', {
    body: await page.screenshot({ fullPage: true }),
    contentType: 'image/png',
  });
  await expect(page.getByRole('link', { name: /Submit ticket|提交工单|提交工單/i })).toHaveCount(0);
  // The default fixture is genuinely over its bound-site allowance (2 / 1).
  await page.getByRole('link', { name: /^Upgrade package$|^升级套餐$/i }).click();
  await expect(page).toHaveURL(/\/portal\/billing\?action=upgrade/);
  const packageDialog = page.getByRole('dialog', { name: /Choose a package|选择套餐/i });
  await expect(packageDialog).toBeVisible();
  const packageConfirmButton = packageDialog.getByRole('button', { name: /^Confirm and continue$|^确认并继续$/i });
  await expect(packageConfirmButton).toBeInViewport();
  await expect(packageConfirmButton).toBeDisabled();
  await expect(packageDialog.getByRole('heading', { name: /Compare package rights|套餐权益对比/i })).toBeVisible();
  await expect(packageDialog.locator('[data-comparison-state="unconfigured"]')).toContainText(/To confirm|待确认/i);
  await expect(packageDialog.getByText(/published package does not currently define|已发布套餐尚未定义/i)).toBeVisible();
  await expect(packageDialog.getByRole('radio', { name: /Plus/i })).toBeDisabled();
  await expect(packageDialog.getByRole('radio', { name: /Pro/i })).toBeEnabled();
  await expect(packageDialog.getByText(/¥29\.00/)).toBeVisible();
  await expect(packageDialog.getByText(/¥208\.80/)).toHaveCount(0);
  await packageDialog.getByRole('radio', { name: /Pro/i }).click();
  await expect(packageDialog.getByRole('radio', { name: /Pro/i })).toHaveAttribute('aria-checked', 'true');
  await expect(packageDialog.locator('[data-portal-package="confirm"]')).toBeEnabled();
  await page.keyboard.press('Escape');
  await expect(page).toHaveURL(/\/portal\/billing(?:\?[^#]*)?$/);
  await page.goto('/portal/account');
  await expect(page.getByRole('button', { name: /^Upgrade package$|^升级套餐$/i })).toHaveCount(0);
  await expect(page.getByText(/^Payment orders$|^支付订单$/i)).toBeVisible();
  await expect(page.locator('[data-portal-billing="payment-orders-table"]')).toBeVisible();
  await page.getByRole('tab', { name: /Pending|待支付/i }).click();
  await expect(page.getByRole('tab', { name: /Pending|待支付/i })).toHaveAttribute('aria-selected', 'true');
  await expect(page.getByRole('link', { name: /Continue payment|继续支付/i })).toBeVisible();
  await expect(page.getByText(/Complete payment before|前完成支付/i).first()).toBeVisible();
  await page.goto('/portal/billing?action=credits');
  const creditDialog = page.getByRole('dialog', { name: /Buy credits|购买 AI 积分/i });
  await expect(creditDialog.getByText(/365 days|365 天/i).first()).toBeVisible();
  await creditDialog.getByRole('textbox').fill('137');
  await expect(creditDialog.getByText('¥1.37')).toBeVisible();
  const paymentPopupPromise = page.waitForEvent('popup');
  await creditDialog.getByRole('button', { name: /Continue to payment|确认支付/i }).click();
  const paymentPopup = await paymentPopupPromise;
  await paymentPopup.waitForURL('https://pay.example.com/pay_credit_purchase_new_tab');
  await expect(page.getByText(/Alipay opened in a new tab|支付宝已在新标签页打开/i)).toBeVisible();
  await paymentPopup.close();
  await page.goto('/portal/account');
  await page.getByRole('tab', { name: /Pending|待支付/i }).click();
  const creditPurchaseOrder = page.locator('[data-payment-order-id="pay_pending_visible"]');
  await expect(creditPurchaseOrder.getByText(/购买 9,900/i)).toBeVisible();
  await expect(creditPurchaseOrder.getByText(/Waiting for payment confirmation|等待支付确认/i)).toHaveCount(1);
  await creditPurchaseOrder.getByRole('button', { name: /Cancel|取消订单/i }).click();
  await creditPurchaseOrder.getByRole('button', { name: /Confirm cancel|确认取消/i }).click();
  await expect(page.locator('[data-payment-order-id="pay_pending_visible"]')).toHaveCount(0);
  await page.getByRole('tab', { name: /Closed|已关闭/i }).click();
  await expect(page.locator('[data-payment-order-id="pay_pending_visible"]')).toContainText(/Canceled|已取消/i);
  await expect(
    page.locator('[data-portal-billing="payment-orders-table"]').getByText(/购买 34,900/i)
  ).toBeVisible();
});

for (const scenario of [
  { name: 'normal', text: 20, images: 7, unlimitedImages: false, locale: 'zh' },
  { name: 'normal English', text: 20, images: 7, unlimitedImages: false, locale: 'en' },
  { name: 'image full English', text: 20, images: 100, unlimitedImages: false, locale: 'en' },
  { name: 'image full', text: 20, images: 100, unlimitedImages: false },
  { name: 'text full', text: 100, images: 7, unlimitedImages: false },
  { name: 'text and image overage', text: 105, images: 105, unlimitedImages: false },
  { name: 'image overage', text: 20, images: 105, unlimitedImages: false },
  { name: 'unlimited images', text: 20, images: 105, unlimitedImages: true },
]) {
  test(`knowledge capacity separates retained resources: ${scenario.name}`, async ({ page }, testInfo) => {
    await page.setViewportSize({ width: 1440, height: 1050 });
    await page.addInitScript(() => window.localStorage.setItem('locale', 'zh-CN'));
    // Exercise the supported language switch after hydration, separately from stored-locale boot.
    await installPortalMocks(page, { emptySites: true, knowledgeUsage: scenario });
    const consoleErrors: string[] = [];
    const failedRequests: string[] = [];
    page.on('pageerror', (error) => consoleErrors.push(error.message));
    page.on('requestfailed', (request) => {
      const cancelledPrefetch = request.failure()?.errorText === 'net::ERR_ABORTED'
        && request.headers()['next-router-prefetch'] === '1';
      // Next.js cancels speculative RSC prefetches; retain every real request failure.
      if (!cancelledPrefetch) failedRequests.push(`${request.method()} ${request.url()} ${request.failure()?.errorText}`);
    });
    await page.goto('/portal/billing');
    if (scenario.locale === 'en') {
      await page.getByRole('button', { name: /^Language$|^语言$/i }).click();
      await page.getByRole('option', { name: /English/i }).click();
    }
    // Quiet billing (#1168): knowledge tiles live in the shared quota group, not a separate
    // "Knowledge capacity" card. Assert the resource tiles and status copy that remain.
    const group = page.locator('[data-portal-entitlement-group="quota"]');
    await expect(group).toBeVisible();
    const text = group.locator('[data-portal-quota-resource="vector_documents"]');
    const images = group.locator('[data-portal-quota-resource="media_images"]');
    await expect(text).toContainText(/Text knowledge capacity|文字知识库容量/i);
    await expect(images).toContainText(/Image knowledge capacity|图片知识库容量/i);
    // Detail copy lives in the ⓘ hint / overflow guidance, not as a dedicated group heading.
    await expect(page.locator('[data-portal-billing="entitlements-help"]')).toBeVisible();
    if (scenario.unlimitedImages) {
      await expect(images).toContainText(/Unlimited|无限制/i);
      await expect(images.getByText(/^Full$|^已满$|^Over limit$|^已超限$/i)).toHaveCount(0);
    } else if (scenario.images >= 100) {
      // Quiet billing suppresses Full/Over-limit tile badges when the package attention
      // surface is already active; the filled bar + account status line carry the signal.
      await expect(images.locator('[style]')).toHaveAttribute('style', /width: 100%/);
      await expect(page.getByText(/Image knowledge usage is|图片知识库已使用/i)).toBeVisible();
    }
    if (scenario.text >= 100) {
      await expect(text.locator('[style]')).toHaveAttribute('style', /width: 100%/);
      await expect(page.getByText(/Text knowledge usage is|文字知识库已使用/i)).toBeVisible();
    }
    if (scenario.name === 'text and image overage') {
      await expect(page.getByText(/文字知识库已使用 105 \/ 100/)).toBeVisible();
      await expect(page.getByText(/图片知识库已使用 105 \/ 100/)).toBeVisible();
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    const screenshotPath = testInfo.outputPath('knowledge-capacity.png');
    await group.screenshot({ path: screenshotPath });
    await testInfo.attach(`knowledge-capacity-${scenario.name}`, { path: screenshotPath, contentType: 'image/png' });
    expect(consoleErrors).toEqual([]);
    expect(failedRequests).toEqual([]);
    if (scenario.name === 'text and image overage') {
      await page.goto('/portal');
      // Home attention copy now stacks both capacities in one paragraph (no disclosure click).
      await expect(page.getByText(/文字知识库已使用 105 \/ 100/)).toBeVisible();
      await expect(page.getByText(/图片知识库已使用 105 \/ 100/)).toBeVisible();
      expect(consoleErrors).toEqual([]);
    }
  });
}

test('Alipay return polls from pending to paid and shows reconciled credit details', async ({
  page,
}, testInfo) => {
  const calls = await installPortalMocks(page, {
    paymentReturnFlow: true,
    paymentReturnProcessingStep: true,
    delaySessionRefresh: true,
    sessionExpiresAt: new Date(Date.now() + 60 * 60 * 1000).toISOString(),
  });

  await page.goto(
    '/portal/account?payment_return=alipay&out_trade_no=pay_return_polling&trade_status=TRADE_SUCCESS#payment-orders'
  );

  const notice = page.locator('[data-ui="payment-return-notice"]');
  const totp = page.locator('[data-totp-settings]');
  const enableTotp = totp.getByRole('button', { name: /Enable authenticator|启用验证器/i });
  // Finish independent security reads before making the paid result observable.
  await expect(enableTotp).toBeVisible();
  await expect.poll(calls.totpStatusRequestCount).toBe(1);
  await page.evaluate(() => window.dispatchEvent(new Event('focus')));
  await expect.poll(calls.totpStatusRequestCount).toBe(2);
  await expect(enableTotp).toBeVisible();
  const sessionReadsBeforePayment = calls.sessionRequestCount();
  expect(calls.paymentSessionRefreshRequestCount()).toBe(0);
  expect(calls.paymentEntitlementsRequestCount()).toBe(0);
  calls.releasePaymentConfirmation();
  await expect(notice.getByText(/^(Payment confirmed|支付已确认)$/i)).toBeVisible({ timeout: 15_000 });
  await expect.poll(calls.paymentSessionRefreshRequestCount).toBe(1);
  expect(calls.sessionRequestCount()).toBe(sessionReadsBeforePayment + 1);
  await expect(page.getByRole('heading', { level: 1, name: /Account|账号|帳號/i })).toBeVisible();
  await expect(page).toHaveURL('/portal/account#payment-orders');
  await expect(page.locator('#payment-orders [data-ui="payment-return-notice"]')).toBeVisible();
  await expect(page.locator('[data-portal-billing="payment-orders-table"]')).toBeVisible();
  await expect(page.getByRole('button', { name: /^Upgrade package$|^升级套餐$/i })).toHaveCount(0);
  expect(calls.portalStateMutationRequestCount()).toBe(0);
  await expect(notice.locator('[data-payment-return-metric="total-available"]')).not.toContainText('12,419');
  calls.releaseSessionRefresh();
  await expect(notice.locator('[data-payment-return-metric="credited"]')).toContainText('10,000');
  await expect(notice.locator('[data-payment-return-metric="total-available"]')).toContainText('12,419');
  const expiryMetric = notice.locator('[data-payment-return-metric="next-expiry"]');
  const expiryAt = new Date('2027-04-07T10:00:00Z');
  const expiryFormatOptions: Intl.DateTimeFormatOptions = {
    year: 'numeric',
    month: 'numeric',
    day: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  };
  const expectedChineseExpiry = new Intl.DateTimeFormat('zh-CN', expiryFormatOptions).format(expiryAt);
  const expectedEnglishExpiry = new Intl.DateTimeFormat('en-US', expiryFormatOptions).format(expiryAt);
  await expect(expiryMetric).toContainText(expectedChineseExpiry);
  await page.getByRole('button', { name: /Language|语言/i }).click();
  await page.getByRole('option', { name: 'English' }).click();
  await expect(expiryMetric).toContainText(expectedEnglishExpiry);
  const continuePayment = page.getByRole('link', { name: /^Continue payment$/i });
  const actionBounds = await continuePayment.boundingBox();
  expect(actionBounds?.height).toBeLessThan(60);
  await page.getByRole('tab', { name: /^Paid 1$/i }).click();
  await expect(page.locator('[data-payment-order-id="pay_return_polling"]')).toContainText('Paid');

  await expect(page).toHaveURL('/portal/account#payment-orders');
  expect(calls.paymentSessionRefreshRequestCount()).toBe(1);
  expect(calls.sessionRequestCount()).toBe(sessionReadsBeforePayment + 1);
  expect(calls.paymentEntitlementsRequestCount()).toBe(1);
  expect(calls.portalStateMutationRequestCount()).toBe(0);
  await testInfo.attach('payment-return-read-evidence', {
    contentType: 'application/json',
    body: JSON.stringify({
      sessionReadsBeforePayment,
      totpStatusReads: calls.totpStatusRequestCount(),
      paymentSessionRefreshes: calls.paymentSessionRefreshRequestCount(),
      totalSessionReads: calls.sessionRequestCount(),
      paymentEntitlementsReads: calls.paymentEntitlementsRequestCount(),
      stateMutations: calls.portalStateMutationRequestCount(),
    }, null, 2),
  });
});

test('confirmed Alipay return can retry when account totals fail to refresh', async ({
  page,
}) => {
  const options = { paymentReturnFlow: true, failPaymentReturnEntitlements: true };
  await installPortalMocks(page, options);

  await page.goto(
    '/portal/account?payment_return=alipay&out_trade_no=pay_return_polling'
  );

  const notice = page.locator('[data-ui="payment-return-notice"]');
  await expect(notice.getByText(/^(Payment confirmed|支付已确认)$/i)).toBeVisible({ timeout: 10_000 });
  await expect(page).toHaveURL('/portal/account#payment-orders');
  await expect(notice.locator('[data-payment-return-metric="credited"]')).toContainText('10,000');
  await expect(notice.locator('[data-payment-return-metric="total-available"]')).toContainText(
    /Not available|暂无数据|不适用/i
  );
  await expect(
    notice.getByText(/some account totals could not be refreshed|部分账户汇总暂时无法刷新/i)
  ).toBeVisible();
  // Keep the read-only account totals unavailable until manual retry.
  options.failPaymentReturnEntitlements = false;
  await notice.getByRole('button', { name: /Retry|重试/i }).click();
  await expect(notice.locator('[data-payment-return-metric="total-available"]')).toContainText(
    '12,419'
  );
  await expect(notice.locator('[data-payment-return-metric="next-expiry"]')).toContainText('2027');
  await expect(
    notice.getByText(/some account totals could not be refreshed|部分账户汇总暂时无法刷新/i)
  ).toHaveCount(0);
  await expect(notice.getByRole('button', { name: /Retry|重试/i })).toHaveCount(0);
});

test('closed Alipay return stays in account orders without claiming payment success', async ({ page }) => {
  const calls = await installPortalMocks(page, {
    paymentReturnFlow: true,
    paymentReturnTerminalStatus: 'canceled',
  });
  await page.goto('/portal/account?payment_return=alipay&out_trade_no=pay_return_polling&trade_status=TRADE_SUCCESS#payment-orders');
  const notice = page.locator('[data-ui="payment-return-notice"]');
  await expect(notice.getByText(/^(Payment was not completed|支付未完成)$/i)).toBeVisible();
  await expect(page).toHaveURL('/portal/account#payment-orders');
  await expect(notice.locator('[data-payment-return-metric="credited"]')).toHaveCount(0);
  await expect(page.locator('[data-portal-billing="payment-orders-table"]')).toBeVisible();
  expect(calls.portalStateMutationRequestCount()).toBe(0);
});

for (const entry of [
  '/portal/billing?payment_return=alipay&out_trade_no=pay_return_polling&trade_status=TRADE_SUCCESS',
  '/portal/billing#payment-orders',
]) {
  test(`legacy payment entry redirects to account orders: ${entry}`, async ({ page }) => {
    const calls = await installPortalMocks(page, { paymentReturnFlow: true });
    await page.goto(entry);
    await expect(page.getByRole('heading', { level: 1, name: /Account|账号|帳號/i })).toBeVisible();
    await expect(page.locator('[data-portal-billing="payment-orders-table"]')).toBeVisible();
    if (entry.includes('payment_return')) {
      const notice = page.locator('[data-ui="payment-return-notice"]');
      // A browser success claim must not skip canonical pending status.
      await expect(notice.getByText(/^(Payment confirmation is pending|正在等待支付确认)$/i)).toBeVisible();
      await expect(notice.getByText(/^(Payment confirmed|支付已确认)$/i)).toBeVisible();
    } else {
      await expect(page.locator('[data-ui="payment-return-notice"]')).toHaveCount(0);
    }
    await expect(page).toHaveURL('/portal/account#payment-orders');
    expect(calls.portalStateMutationRequestCount()).toBe(0);
  });
}

test('portal account page hides internal identifiers and duplicate summary metrics', async ({ page }) => {
  await installPortalMocks(page);

  await page.goto('/portal/account');
  await expect(page.getByRole('heading', { level: 1, name: /Account|账号|帳號/i })).toBeVisible();
  await expect(page.locator('[data-portal-account="contact-info"]')).toHaveCount(1);
  await expect(page.locator('[data-portal-account="support-details"]')).toHaveCount(0);
  await expect(page.getByText(/portal-demo@example\.com/i)).toHaveCount(1);
  await expect(page.getByText(/Other sign-in methods|其他登录方式/i)).toBeVisible();
  await expect(page.getByText(/Primary login method|主要登录方式/i)).toHaveCount(0);
  await page.getByRole('button', { name: /Change email|修改邮箱/i }).click();
  await expect(page.locator('[data-portal-account="email-change-dialog"]')).toBeVisible();
  await page.keyboard.press('Escape');
  await expect(page.getByText(/prn_8d95fab64fa7487bb31cd81c3adac4a8/i)).toHaveCount(0);
  await expect(page.getByText(/acct_portal/i)).not.toBeVisible();
});

test('portal breadcrumbs appear only on secondary pages', async ({ page }) => {
  await installPortalMocks(page);

  await page.goto('/portal/billing');
  await expect(page.getByRole('heading', { level: 1, name: /^Package$|^套餐$/i })).toBeVisible();
  await expect(page.locator('[data-portal-breadcrumb]')).toHaveCount(0);

  await page.goto('/portal/support');
  await expect(page.getByRole('heading', { level: 1, name: /Tickets|工单|工單/i })).toBeVisible();
  await expect(page.locator('[data-portal-breadcrumb]')).toHaveCount(0);

  await page.goto('/portal/account');
  await expect(page.getByRole('heading', { level: 1, name: /Account|账号|帳號/i })).toBeVisible();
  await expect(page.locator('[data-portal-breadcrumb]')).toHaveCount(0);

  await page.goto('/portal/audit');
  const auditCrumb = page.locator('[data-portal-breadcrumb]');
  await expect(auditCrumb).toHaveCount(1);
  await expect(auditCrumb).toContainText(/Account|账号|帳號/i);
  await expect(auditCrumb).toContainText(/Recent activity|最近活动|最近活動/i);
  await expect(auditCrumb).not.toContainText(/^Service$|^服务$|^服務$/i);
  await expect(auditCrumb.getByRole('link', { name: /Service|服务|服務/i })).toHaveCount(0);

  await page.goto('/portal/sites/site_attention');
  await expect(page.locator('[data-portal-breadcrumb]')).toHaveCount(1);
  await expect(page.locator('[data-portal-breadcrumb]')).toContainText(/My sites|我的站点|我的站點/i);

  await page.goto('/portal/support/ticket_portal_e2e_open');
  const ticketCrumb = page.locator('[data-portal-breadcrumb]');
  await expect(ticketCrumb).toHaveCount(1);
  await expect(ticketCrumb).toContainText(/Tickets|工单|工單/i);
  await expect(ticketCrumb.getByRole('link', { name: /Service|服务|服務/i })).toHaveCount(0);
});

test('portal audit stays a bounded support deep link', async ({ page }) => {
  await installPortalMocks(page);
  const requestedLimits: number[] = [];
  await page.route('**/api/portal/account/audit-events**', async (route) => {
    requestedLimits.push(Number(new URL(route.request().url()).searchParams.get('limit')));
    await route.fallback();
  });

  await page.goto('/portal/audit');
  await expect(page.locator('[data-portal-account-deeplink="audit"]')).toHaveCount(1);
  await expect(page.getByRole('heading', { level: 1, name: /Recent activity|最近活动|最近活動/i })).toBeVisible();
  // The audit scope copy moved into the quiet header info hint (#1198).
  const auditScopeHint = page
    .locator('[data-portal-workspace-header="audit"] [data-portal-info-hint="trigger"]')
    .first();
  await expect(auditScopeHint).toHaveAttribute(
    'aria-label',
    /activity for All sites|查看 全部站点 最近的操作/i
  );
  await auditScopeHint.hover();
  await expect(page.locator('[data-portal-info-hint="panel"]')).toContainText(
    /activity for All sites|查看 全部站点 最近的操作/i
  );
  const auditTable = page.locator('[data-portal-audit="records-table"]');
  const pagination = page.locator('[data-portal-audit="records-pagination"]');
  await expect(auditTable).toBeVisible();
  await expect(auditTable.locator('tbody tr')).toHaveCount(10);
  await expect(pagination.getByRole('button', { name: /Previous|上一页/i })).toBeDisabled();
  await pagination.getByRole('button', { name: /Next|下一页/i }).click();
  await expect(auditTable.locator('tbody tr')).toHaveCount(2);
  await expect(pagination.getByRole('button', { name: /Next|下一页/i })).toBeDisabled();
  await pagination.getByRole('button', { name: /Previous|上一页/i }).click();
  await expect(auditTable.locator('tbody tr')).toHaveCount(10);
  await auditTable.getByText(/Support information|支持信息|支援資訊/i).first().click();
  await expect(auditTable.getByText('trace_portal_e2e')).toBeVisible();
  expect(requestedLimits).toEqual([200]);
});

test('portal site record focuses on address, status, and support actions', async ({ page }) => {
  await installPortalMocks(page);

  await page.goto('/portal/sites/site_attention');
  await expect(page.getByRole('heading', { level: 1, name: /Attention Site/i })).toBeVisible();
  // Quiet status: Connected badge is suppressed for normal/active and when attention is active.
  await expect(page.getByText(/^Connected$|^已接入$/i)).toHaveCount(0);
  await expect(page.getByText(/Site URL not configured|未配置站点地址/i).first()).toBeVisible();
  await expect(page.getByRole('heading', { level: 2, name: /Service status|服务状态/i })).toBeVisible();
  await expect(page.getByRole('link', { name: /Submit ticket|提交工单/i })).toHaveCount(1);
  await expect(page.getByText(/Current package|当前套餐|目前方案/i)).toHaveCount(0);
  await expect(page.getByText(/^Pro$/)).toHaveCount(0);
  await expect(page.getByRole('link', { name: /Preferences|个人偏好|偏好設定/i })).toHaveCount(0);
  await expect(page.getByRole('link', { name: /Audit|审计|稽核/i })).toHaveCount(0);

  await page.goto('/portal/sites/site_clear');
  await expect(page.getByRole('heading', { level: 1, name: /Clear Site/i })).toBeVisible();
  // Quiet site URL display strips the scheme (host-only).
  await expect(page.getByText('clear.example.test').first()).toBeVisible();
  await expect(page.getByText(/^Growth$/)).toHaveCount(0);
  await expect(page.getByText(/^plan_growth$/)).toHaveCount(0);
  const siteKnowledgePanel = page.locator('[data-portal-site="site-knowledge"]');
  await expect(siteKnowledgePanel.getByRole('heading', { name: /AI content knowledge|AI 内容知识|Site knowledge|站点知识/i })).toBeVisible();
  await expect(siteKnowledgePanel.getByText(/^86$/)).toBeVisible();
  await expect(siteKnowledgePanel.getByText(/32 searches|32 次搜索/i)).toBeVisible();
  // No-answer detail is quiet: lives in the ⓘ hint aria-label, not body copy.
  await expect(
    siteKnowledgePanel.locator('[aria-label*="could not find related content"], [aria-label*="次未找到相关内容"]')
  ).toHaveCount(1);
  await expect(siteKnowledgePanel.getByText(/P95|top1|embedding|vector backend|向量库|分块/i)).toHaveCount(0);
});

test('portal site rename dialog closes without saving and restores keyboard focus', async ({ page }, testInfo) => {
  const calls = await installPortalMocks(page);
  await page.goto('/portal/sites/site_clear');
  const trigger = page.getByRole('button', { name: /Rename site|修改站点名称/i });
  const dialog = page.getByRole('dialog', { name: /Rename site|修改站点名称/i });
  const input = dialog.getByRole('textbox');

  for (const action of ['cancel', 'escape', 'close'] as const) {
    await trigger.focus();
    await trigger.press('Enter');
    await expect(input).toBeFocused();
    await input.fill('Unsaved rename');
    if (action === 'escape') {
      await input.press('Escape');
    } else {
      await dialog.getByRole('button', {
        name: action === 'cancel' ? /^Cancel$|^取消$/i : /^Close$|^关闭$/i,
      }).click();
    }
    await expect(dialog).toHaveCount(0);
    await expect(trigger).toBeFocused();
    await expect(page.getByRole('heading', { level: 1, name: 'Clear Site' })).toBeVisible();
  }
  expect(calls.portalStateMutationRequestCount()).toBe(0);
  await page.screenshot({ path: testInfo.outputPath('rename-closed-focus-return.png') });
});

test('portal support owns customer feedback and status expectations', async ({ page }, testInfo) => {
  await installPortalMocks(page);

  await page.goto('/portal/support');
  await expect(page.getByRole('heading', { level: 1, name: /Tickets|工单|工單/i })).toBeVisible();
  const ticketsTable = page.locator('[data-portal-support="tickets-table"]');
  await expect(ticketsTable).toBeVisible();
  await expect(page.locator('[data-portal-support="list-toolbar"]')).toHaveCount(0);
  await expect(page.locator('[data-portal-support="header-actions"]')).toBeVisible();
  await expect(page.getByText(/^Account scope$|^账户范围$/i)).toHaveCount(0);
  await expect(page.getByText(/^Filter by status$|^按状态筛选$/i)).toHaveCount(0);
  await expect(page.locator('[data-portal-support="status-rules"]')).toHaveCount(0);
  const guide = page.locator('[data-portal-support="ticket-guide"][data-portal-info-hint="trigger"]');
  await expect(guide).toBeVisible();
  await expect(page.getByRole('tooltip')).toHaveCount(0);
  await guide.focus();
  const guidePanel = page.getByRole('tooltip');
  await expect(guidePanel).toContainText(/Open waits for triage|待处理等待分拣/i);
  await expect(guidePanel).toContainText(/resolved accepts close evaluation|已解决可提交关闭评价/i);
  await expect(guidePanel).toContainText(/closed issues can be reopened by reply|已关闭可通过回复重新打开/i);
  await page.keyboard.press('Escape');
  await expect(guidePanel).toHaveCount(0);
  await expect(ticketsTable.getByText(/Payment order status looks wrong|支付订单状态看起来不对/i)).toBeVisible();
  await expect(ticketsTable.getByRole('cell', { name: /^Another site$|^其他站点$/i })).toBeVisible();
  const openTicket = ticketsTable.getByRole('row').filter({ hasText: 'Payment order status looks wrong' });
  const resolvedTicket = ticketsTable.getByRole('row').filter({ hasText: 'A different site needs review' });
  await expect(openTicket.getByText(/^Open$|^待处理$/i)).toBeVisible();
  await expect(resolvedTicket.getByText(/^Resolved$|^已解决$/i)).toBeVisible();
  const titleLink = openTicket.getByRole('link', { name: 'Payment order status looks wrong' });
  await expect(titleLink).toHaveAttribute('href', '/portal/support/ticket_portal_e2e_open');
  await expect(resolvedTicket.getByRole('link', { name: 'A different site needs review' })).toHaveAttribute('href', '/portal/support/ticket_portal_e2e_other_site');
  await expect(openTicket.getByRole('link')).toHaveCount(1);
  const submitTicket = page.getByRole('button', { name: /Submit ticket|提交工单|提交工單/i });
  await expect(submitTicket).toHaveAttribute('data-portal-support', 'submit-ticket');
  await submitTicket.click();
  await expect(page.locator('[data-portal-support="new-ticket-dialog"]')).toBeVisible();
  await page.keyboard.press('Escape');
  await titleLink.focus();
  await expect(titleLink).toBeFocused();
  await page.screenshot({ path: testInfo.outputPath('focused-ticket-title.png') });
  await page.keyboard.press('Enter');
  await expect(page).toHaveURL('/portal/support/ticket_portal_e2e_open');
});

test('portal AI credit trend shows an explicit empty state instead of a blank chart', async ({ page }) => {
  await installPortalMocks(page, { emptyCreditTrend: true });

  // Usage merged into the package page: the trend lives in the 站点用量 dialog of the site list.
  await page.goto('/portal/billing#usage');
  await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_clear"]').click();
  const dialog = page.locator('[role="dialog"]:has([data-portal-billing="site-usage-dialog"])');
  const trendPanel = dialog.locator('[data-portal-usage="primary-trend"]');
  await expect(trendPanel.getByText(/No AI credit usage in this range|该时间范围内暂无 AI 积分使用/i)).toBeVisible();
  await expect(trendPanel.getByRole('img')).toHaveCount(0);
  await expect(trendPanel.locator('[data-portal-usage="trend-bucket"]')).toHaveCount(0);
});

test('account projections remain available without a selected site context', async ({ page }) => {
  const calls = await installPortalMocks(page, { withoutSelectedContext: true });

  await page.goto('/portal');
  const overview = page.locator('[data-portal-home="operation-overview"]');
  await expect(overview.getByText(/Current package|当前套餐/i).first()).toBeVisible();
  await expect(overview.getByText(/^Available AI credits$|^可用 AI 积分$/i).first()).toBeVisible();
  await expect(overview.getByText(/Choose a current site before|请先选择当前站点/i)).toHaveCount(0);
  await expect(overview.getByText(/No site selected|未选择站点/i)).toHaveCount(0);
  await expect(overview.getByText(/^Loading\.\.\.$|^加载中\.\.\.$/i)).toHaveCount(0);
  await expect(overview.getByText(/^Uncovered$|^未覆盖$/i)).toHaveCount(0);
  await expect(overview.getByText(/^Available$|^可用$/i)).toHaveCount(0);

  await page.goto('/portal/billing');
  await expect(page.getByRole('heading', { level: 1, name: /^Package$|^套餐$|^Plan & credits$|^套餐与积分$/i })).toBeVisible();
  // /portal/usage is a deep-link shim into the package page's usage section.
  await page.goto('/portal/usage');
  await expect(page).toHaveURL(/\/portal\/billing(\?[^#]*)?#usage$/);
  await expect(page.getByRole('heading', { level: 1, name: /^Package$|^套餐$|^Plan & credits$|^套餐与积分$/i })).toBeVisible();
  await page.goto('/portal/audit');
  await expect(page.getByRole('heading', { level: 1, name: /Recent activity|最近活动/i })).toBeVisible();

  expect(calls.accountProjectionRequestCount()).toBeGreaterThan(0);
});

test('account-level support stays available without a selected site context', async ({ page }) => {
  const calls = await installPortalMocks(page, { withoutSelectedContext: true });

  await page.goto('/portal/support');
  await expect(page.getByRole('combobox', { name: /Current site|当前站点|目前站點/i })).toHaveCount(0);
  await expect(
    page.locator('[data-portal-support="tickets-table"]').getByText(/Payment order status looks wrong|支付订单状态看起来不对/i)
  ).toBeVisible();

  await page.goto('/portal/support/ticket_portal_e2e_open');
  await expect(page.getByRole('heading', { level: 1, name: /Payment order status looks wrong/i })).toBeVisible();
  await expect(page.getByText(/Please check the latest account payment order\./i).first()).toBeVisible();

  expect(calls.accountProjectionRequestCount()).toBe(0);
});

test('a same-page support prefill keeps the loaded ticket list', async ({ page }) => {
  const calls = await installPortalMocks(page, { withoutSelectedContext: true });
  await page.goto('/portal/support');
  const ticket = page.locator('[data-portal-support="tickets-table"]')
    .getByText(/Payment order status looks wrong|支付订单状态看起来不对/i);
  await expect(ticket).toBeVisible();

  const prefillPath = '/portal/support?new=1&topic=site&site=site_clear&title=Support+prefill&description=Fixture+details&view=all#main-content';
  const openPrefill = () => page.evaluate((path) => window.history.pushState(null, '', path), prefillPath);
  await openPrefill();
  const dialog = page.getByRole('dialog', { name: /Submit ticket|提交工单/i });
  const title = dialog.getByRole('textbox', { name: /Title|标题/i });
  await expect(title).toHaveValue('Support prefill');
  await title.fill('Edited in this tab');
  await dialog.getByRole('button', { name: /Cancel|取消/i }).click();
  await expect(ticket).toBeVisible();
  await expect(page).toHaveURL(/\/portal\/support\?view=all#main-content$/);

  await page.locator('[data-portal-support="submit-ticket"]').click();
  await expect(title).toHaveValue('Edited in this tab');
  await page.keyboard.press('Escape');
  await expect(dialog).toBeHidden();

  await openPrefill();
  await expect(title).toHaveValue('Support prefill');
  await dialog.getByRole('button', { name: /^Close$|^关闭$/i }).click();
  await expect(page).toHaveURL(/\/portal\/support\?view=all#main-content$/);

  await page.reload();
  await expect(ticket).toBeVisible();
  await expect(dialog).toBeHidden();

  await page.goto(prefillPath);
  await expect(title).toHaveValue('Support prefill');
  await expect(dialog.getByRole('combobox', { name: /Related site|关联站点/i })).toHaveValue('site_clear');
  expect(calls.portalStateMutationRequestCount()).toBe(0);
});

test('closed ticket makes the reopen-on-reply behavior explicit', async ({ page }) => {
  await installPortalMocks(page);

  await page.goto('/portal/support/ticket_portal_e2e_other_site');
  await expect(page.locator('[data-portal-support="reply-reopen-notice"]')).toContainText(
    /Replying will reopen this support request|回复将重新打开此支持请求/i
  );
  await expect(page.getByRole('button', { name: /Reply and reopen|回复并重新打开/i })).toBeVisible();
});

test('single unavailable site keeps support explicitly account-scoped without a fake site selector', async ({ page }) => {
  await installPortalMocks(page, {
    withoutSelectedContext: true,
    singleReadySite: true,
    siteAttentionStatus: 'inactive',
  });

  await page.goto('/portal/support');
  // Standing「账户范围」label removed; account scope is implicit (no site selector).
  await expect(page.locator('#portal-support-site-selector')).toHaveCount(0);
  await expect(page.getByText(/^Select a site$|^选择站点$/i)).toHaveCount(0);
  await expect(page.locator('[data-portal-support="status-filters"]')).toBeVisible();
});

test('[readiness:new_account_no_site] a new account gets a WordPress connection path instead of a dead end', async ({ page }) => {
  await installPortalMocks(page, { emptySites: true });

  await page.goto('/portal');
  // Quiet home dropped data-portal-home-state and the in-portal connection wizard;
  // empty accounts get the WordPress addon connect-guide instead of a dead end.
  await expect(page.locator('[data-portal-home-state="setup"]')).toHaveCount(0);
  await expect(page.locator('[data-portal-connection-flow]')).toHaveCount(0);
  const connectGuide = page.locator('[data-portal-sites="connect-guide"]');
  await expect(connectGuide).toHaveCount(1);
  await expect(connectGuide).toContainText(/Connect a site first|请先连接站点/i);
  await expect(connectGuide).toContainText(/npcink-cloud-addon/i);
  await expect(page.locator('[data-portal-home="setup-checklist"]')).toHaveCount(0);
  await expect(page.getByText(/Not connected|尚未接入/i).first()).toBeVisible();
  await expect(page.getByRole('button', { name: /Select site|选择站点/i })).toHaveCount(0);
  await expect(page.getByText(/^Bound sites needs attention$|^绑定站点需处理$/i)).toHaveCount(0);

  await page.goto('/portal/support?new=1&topic=account');
  const dialog = page.getByRole('dialog', { name: /Submit ticket|提交工单/i });
  await expect(dialog.getByRole('combobox', { name: /Related site|关联站点/i })).toHaveValue('');
  await expect(dialog.getByRole('combobox', { name: /Related site|关联站点/i }).locator('option')).toHaveCount(1);
});

test('[readiness:single_site_ready] one ready site shows healthy account and site context', async ({ page }) => {
  await installPortalMocks(page, { singleReadySite: true });

  await page.goto('/portal');
  await expect(page.getByText(/1 connected|已接入 1 个/i)).toBeVisible();
  // Quiet home dropped data-portal-home-state; ready site still shows Connected inline on My sites.
  await expect(page.locator('[data-portal-home-state="daily"]')).toHaveCount(0);
  await expect(page.getByText(/^Connected$|^已接入$/i).first()).toBeVisible();
  await expect(page.locator('[data-portal-home="current-focus"]')).toHaveCount(0);
  // WP admin lives in the site-row overflow menu (not a home-level dashboard CTA).
  await page.locator('[data-portal-sites="desktop-actions"] button[aria-label]').click();
  const wordpress = page.getByRole('link', { name: /Open WordPress admin|打开 WordPress 后台/i });
  await expect(wordpress).toHaveAttribute('href', 'https://clear.example.test/wp-admin/');
  await expect(wordpress).toHaveAttribute('target', '_blank');
  await expect(wordpress).toHaveAttribute('rel', 'noopener noreferrer');
  await page.goto('/portal/sites/site_clear');
  await expect(page.getByRole('heading', { level: 1, name: 'Clear Site' })).toBeVisible();
  // Quiet status badge suppresses Connected for normal/active on the site record.
  await expect(page.getByText(/^Connected$|^已接入$/i)).toHaveCount(0);
  await expect(page.getByText('clear.example.test').first()).toBeVisible();
});

// [readiness:multi_site_context_switch]
test('[readiness:multi_site_account_context] multi-site home keeps account service independent from site switching', async ({ page }) => {
  await installPortalMocks(page);

  await page.goto('/portal');
  await expect(page.getByRole('heading', { level: 2, name: /^My sites$|^我的站点$/i })).toBeVisible();
  await expect(page.getByRole('combobox', {
    name: /Current management site|当前管理站点/i,
  })).toHaveCount(0);
  await expect(page.getByPlaceholder(/Search site name or URL|搜索站点名称或网址/i)).toHaveCount(0);
  await expect(page.getByText(/Switching changes the account scope|切换后，账号服务、套餐、用量和工单/i)).toHaveCount(0);

  await expect(page.getByText(/^Growth$/).first()).toBeVisible();
  await expect(page.getByText(/^2,419$|^2,419 点$/i).first()).toBeVisible();
  await expect(page.getByRole('row', { name: /Attention Site/i })).toBeVisible();
  await expect(page.getByRole('row', { name: /Clear Site/i })).toBeVisible();
});

test('site filter scopes usage evidence without changing account package data', async ({ page }) => {
  const calls = await installPortalMocks(page);

  // Quiet billing: Package page holds account balance; site usage is a per-site dialog.
  await page.goto('/portal/billing');
  await expect(page.getByRole('heading', { level: 1, name: /^Package$|^套餐$/i })).toBeVisible();
  await expect(page.locator('[data-portal-quota-resource="ai_credits"]')).toContainText(/2,419/);

  await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_attention"]').click();
  const dialog = page.locator('[role="dialog"]:has([data-portal-billing="site-usage-dialog"])');
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText(/24 AI credits used|该时间范围共使用 24 AI 积分/i)).toBeVisible();
  await dialog.getByRole('button', { name: /^Close$|^关闭$/i }).click();
  await expect(dialog).toHaveCount(0);

  await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_clear"]').click();
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText(/6 AI credits used|该时间范围共使用 6 AI 积分/i)).toBeVisible();
  expect(calls.accountProjectionRequests().some((request) => request.startsWith('/account/usage-summary'))).toBe(false);
  await expect.poll(() => calls.accountProjectionRequests()).toContain(
    '/account/credit-trend?window=24h&site_id=site_clear'
  );
  const entitlementRequests = calls.accountProjectionRequests().filter((request) => (
    request.startsWith('/account/entitlements')
  ));
  expect(entitlementRequests.length).toBeGreaterThan(0);
  expect(entitlementRequests.every((request) => request === '/account/entitlements')).toBe(true);

  await dialog.getByRole('tab', { name: /AI credit records|AI 积分记录/i }).click();
  await expect.poll(() => calls.accountProjectionRequests().some((request) => (
    request.startsWith('/account/credit-events?')
    && request.includes('site_id=site_clear')
  ))).toBe(true);
  await expect(page.locator('[data-portal-quota-resource="ai_credits"]')).toContainText(/2,419/);
});

test('[readiness:session_expired_recovery] expired session restores the requested site-filtered view', async ({ page }) => {
  const calls = await installPortalMocks(page, { sessionExpiredOnce: true });

  await page.goto('/portal/usage?view=records&site=site_clear');
  await expect(page).toHaveURL(/\/portal\/login\?redirect=/);
  expect(new URL(page.url()).searchParams.get('redirect')).toBe(
    '/portal/usage?view=records&site=site_clear'
  );

  await page.getByLabel(/Email Address|邮箱地址/i).fill(LOGIN_EMAIL);
  await page.getByRole('button', { name: /Send verification code|发送验证码/i }).click();
  await page.getByLabel(/Verification code|验证码/i).fill(LOGIN_CODE);
  await page.getByRole('button', { name: /Verify and continue|验证并继续/i }).click();

  // Usage shim lands on Package with the requested site/view query preserved.
  await expect(page).toHaveURL(/\/portal\/billing/);
  const restoredUrl = new URL(page.url());
  expect(restoredUrl.pathname).toBe('/portal/billing');
  expect(restoredUrl.searchParams.get('view')).toBe('records');
  expect(restoredUrl.searchParams.get('site')).toBe('site_clear');
  await expect(page.getByRole('heading', { level: 1, name: /^Package$|^套餐$/i })).toBeVisible();
  await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_clear"]').click();
  const dialog = page.locator('[role="dialog"]:has([data-portal-billing="site-usage-dialog"])');
  await expect(dialog).toBeVisible();
  await dialog.getByRole('tab', { name: /AI credit records|AI 积分记录/i }).click();
  await expect(dialog.getByRole('tab', { name: /AI credit records|AI 积分记录/i })).toHaveAttribute('aria-selected', 'true');
  expect(calls.loginVerified()).toBe(true);
});

test('portal home renders a real zero entitlement balance', async ({ page }) => {
  await installPortalMocks(page, { zeroEntitlements: true });
  await page.goto('/portal');

  const remainingMetric = page.getByText(/^Available AI credits$|^可用 AI 积分$/i).first().locator('../..');
  await expect(remainingMetric.getByText(/^0$/)).toBeVisible();
  await expect(remainingMetric.getByRole('button', { name: /Retry|重试/i })).toHaveCount(0);
});

test('[readiness:service_temporarily_unavailable] retry is bounded, support-aware, and mutation-free', async ({ page }) => {
  const calls = await installPortalMocks(page, { failInitialEntitlements: true });
  await page.goto('/portal');
  // Quiet home: entitlements retry is the metric action (Refetch), not a home-state badge.
  const retryButton = page.getByRole('button', { name: /Unavailable.*Refetch|暂不可用.*重新获取/i });
  await expect(retryButton).toBeVisible();
  await expect(page.locator('[data-portal-home-state="attention"]')).toHaveCount(0);
  await expect(page.getByText(/Sites connected|网站已连接/i)).toHaveCount(0);
  await expect(page.getByText(/internal backend detail/i)).toHaveCount(0);
  await expect(page.getByRole('link', { name: /Contact support|联系支持/i })).toHaveAttribute(
    'href',
    '/portal/support?new=1&topic=account'
  );
  await expect.poll(calls.accountEntitlementsRequestCount).toBe(1);
  expect(calls.portalStateMutationRequestCount()).toBe(0);
  await retryButton.click();
  await expect(page.getByText(/^2,419$/).first()).toBeVisible();
  await expect.poll(calls.accountEntitlementsRequestCount).toBe(2);
  expect(calls.portalStateMutationRequestCount()).toBe(0);
});

test('portal fault recovery keeps localized copy and hides backend details', async ({ page }) => {
  await page.addInitScript(() => {
    window.localStorage.setItem('locale', 'zh-CN');
  });
  await installPortalMocks(page, { failInitialEntitlements: true });

  await page.goto('/portal');
  await expect(page.getByText(/套餐用量暂不可用/i)).toBeVisible();
  const retryButton = page.getByRole('button', { name: /暂不可用.*重新获取/i });
  await expect(retryButton).toBeVisible();
  await expect(
    page.getByText(/internal backend detail|service\.entitlements_temporarily_unavailable/i)
  ).toHaveCount(0);
  await retryButton.click();
  await expect(page.getByText(/^2,419$/).first()).toBeVisible();
});

test('[readiness:quota_attention_account_scope] quota failure stays account-scoped', async ({ page }) => {
  const calls = await installPortalMocks(page, {
    accountEntitlementsErrorCode: 'commercial.quota_exceeded',
  });

  await page.goto('/portal');

  const attention = page.locator('[data-portal-home="attention-focus"]');
  await expect(attention.getByText(/AI credits need attention|AI 积分需要处理/i)).toBeVisible();
  // Detail copy lives in the ⓘ aria-label (hidden until hover).
  await expect(
    attention.locator('[aria-label*="account has reached its current usage limit"], [aria-label*="账户已达到使用额度上限"]')
  ).toHaveCount(1);
  await expect(page.getByRole('link', { name: /Review account usage|查看账户用量/i })).toHaveAttribute(
    'href',
    '/portal/billing#usage'
  );
  await expect(page.getByText(/internal backend detail|commercial\.quota_exceeded/i)).toHaveCount(0);
  await expect.poll(calls.accountEntitlementsRequestCount).toBe(1);
  expect(calls.accountProjectionRequests()).toContain('/account/entitlements');
  expect(calls.portalStateMutationRequestCount()).toBe(0);
});

test.describe('portal first-user fault journeys', () => {
  const faultCases = [
    {
      scenarioId: 'inactive_site_recovery',
      readinessNode: '[readiness:inactive_site_recovery]',
      errorCode: 'auth.site_inactive',
      expectedCopy: /currently inactive|当前未激活/i,
      expectedAction: /Review site activation|检查站点激活/i,
      expectedHref: '/portal#sites',
      siteId: 'site_attention',
      siteStatus: 'inactive',
      preservesOwnedSiteEvidence: true,
    },
    {
      scenarioId: 'suspended_site_read_only',
      readinessNode: '[readiness:suspended_site_read_only]',
      errorCode: 'auth.site_suspended',
      expectedCopy: /is suspended|已暂停/i,
      expectedAction: /Contact support|联系支持/i,
      expectedHref: '/portal/support?new=1&topic=site&site=site_attention',
      siteId: 'site_attention',
      siteStatus: 'suspended',
      preservesOwnedSiteEvidence: true,
    },
    {
      scenarioId: 'cross_account_site_denial',
      readinessNode: '[readiness:cross_account_site_denial]',
      errorCode: 'auth.site_not_found',
      expectedCopy: /not connected to your Cloud account|未连接到当前 Cloud 账户/i,
      expectedAction: /Choose a connected site|选择已连接站点/i,
      expectedHref: '/portal#sites',
      siteId: 'foreign_site_reference',
      siteStatus: 'active',
      preservesOwnedSiteEvidence: false,
    },
    {
      scenarioId: 'invalid_connector_credential',
      readinessNode: '[readiness:invalid_connector_credential]',
      errorCode: 'provider_connection.auth_failed',
      expectedCopy: /connection credential was rejected|连接凭据被拒绝/i,
      expectedAction: /Review connection steps|查看连接步骤/i,
      expectedHref: '/portal#sites',
      siteId: 'site_attention',
      siteStatus: 'active',
      preservesOwnedSiteEvidence: true,
    },
  ] as const;

  for (const faultCase of faultCases) {
    test(`${faultCase.readinessNode} ${faultCase.errorCode} has its own safe recovery`, async ({ page }) => {
      await installPortalMocks(page, {
        siteSummaryErrorCode: faultCase.errorCode,
        siteSummaryErrorSiteId: faultCase.siteId,
        siteAttentionStatus: faultCase.siteStatus,
      });

      await page.goto(`/portal/sites/${faultCase.siteId}`);

      await expect(page.getByText(faultCase.expectedCopy).last()).toBeVisible();
      await expect(page.getByRole('link', { name: faultCase.expectedAction })).toHaveAttribute(
        'href',
        faultCase.expectedHref
      );
      // Quiet error shell: primary recovery is the deep-link; retry reloads the page.
      await expect(page.getByRole('button', { name: /Reload page|重新加载页面/i })).toBeVisible();
      await expect(
        page.getByText(new RegExp(`internal backend detail|${faultCase.errorCode.replaceAll('.', '\\.')}`, 'i'))
      ).toHaveCount(0);
      await expect(page.getByRole('button', { name: /Remove site|移除站点/i })).toHaveCount(0);
      if (faultCase.preservesOwnedSiteEvidence) {
        await expect(page.getByRole('heading', { level: 1, name: 'Attention Site' })).toBeVisible();
      } else {
        await expect(page.getByText(/foreign_site_reference|foreign account|其他账户站点/i)).toHaveCount(0);
        await expect(page.getByRole('heading', { level: 1, name: 'Attention Site' })).toHaveCount(0);
      }
    });
  }
});

test('portal PC tables stay readable across supported desktop widths, themes, and locales', async ({ page }, testInfo) => {
  await installPortalMocks(page);

  const variants = [
    { width: 1280, locale: 'en-US', theme: 'light' },
    { width: 1280, locale: 'zh-CN', theme: 'dark' },
    { width: 1440, locale: 'en-US', theme: 'dark' },
    { width: 1440, locale: 'zh-CN', theme: 'light' },
    { width: 1920, locale: 'en-US', theme: 'light' },
    { width: 1920, locale: 'zh-CN', theme: 'dark' },
  ] as const;

  const expectNoPageOverflow = async () => {
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth
    );
    expect(overflow).toBeLessThanOrEqual(1);
  };

  for (const variant of variants) {
    await page.setViewportSize({ width: variant.width, height: 1200 });
    await page.goto('/portal');
    await page.evaluate(({ locale, theme }) => {
      window.localStorage.setItem('locale', locale);
      window.localStorage.setItem('theme', theme);
    }, variant);
    await page.reload();

    await expect(page.getByRole('heading', { level: 1, name: /^(Service|服务|服務|My service|我的服务|Account service|账号服务)$/i })).toBeVisible();
    await expect(page.locator('[data-portal-sites="desktop-table"]')).toBeVisible();
    expect(await page.locator('html').evaluate((element) => element.classList.contains('dark'))).toBe(
      variant.theme === 'dark'
    );
    await expectNoPageOverflow();
    await page.screenshot({ path: testInfo.outputPath(`${variant.width}-${variant.locale}-${variant.theme}-home.png`), fullPage: true, animations: 'disabled' });

    // Usage merged into Package: records live in the per-site 站点用量 dialog.
    await page.goto('/portal/billing');
    await expect(page.getByRole('heading', { level: 1, name: /^Package$|^套餐$/i })).toBeVisible();
    await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_clear"]').click();
    const usageDialog = page.locator('[role="dialog"]:has([data-portal-billing="site-usage-dialog"])');
    await expect(usageDialog).toBeVisible();
    await usageDialog.getByRole('tab', { name: /AI credit records|AI 积分记录/i }).click();
    await expect(usageDialog.locator('[data-portal-usage="records-table"]')).toBeVisible();
    await expectNoPageOverflow();
    await page.screenshot({ path: testInfo.outputPath(`${variant.width}-${variant.locale}-${variant.theme}-site-usage.png`), fullPage: true, animations: 'disabled' });
    await usageDialog.getByRole('button', { name: /^Close$|^关闭$/i }).click();
    await expect(usageDialog).toHaveCount(0);

    await page.goto('/portal/audit');
    await expect(page.locator('[data-portal-audit="records-table"]')).toBeVisible();
    await expectNoPageOverflow();
    await page.screenshot({ path: testInfo.outputPath(`${variant.width}-${variant.locale}-${variant.theme}-audit.png`), fullPage: true, animations: 'disabled' });

    await page.goto('/portal/support');
    await expect(page.locator('[data-portal-support="tickets-table"]')).toBeVisible();
    await expectNoPageOverflow();
    await page.screenshot({ path: testInfo.outputPath(`${variant.width}-${variant.locale}-${variant.theme}-support.png`), fullPage: true, animations: 'disabled' });

    await page.goto('/portal/billing');
    await page.getByRole('link', { name: /^Upgrade package$|^升级套餐$/i }).click();
    await expect(page).toHaveURL(/\/portal\/billing\?action=upgrade$/);
    const packageDialog = page.getByRole('dialog', { name: /Choose a package|选择套餐/i });
    await expect(packageDialog).toBeVisible();
    await expect(packageDialog.locator('[data-portal-billing="package-comparison-table"]')).toBeVisible();
    await expectNoPageOverflow();
    await page.screenshot({ path: testInfo.outputPath(`${variant.width}-${variant.locale}-${variant.theme}-package-comparison.png`), fullPage: true, animations: 'disabled' });
    await page.keyboard.press('Escape');
    await expect(packageDialog).toHaveCount(0);

    await page.locator('[data-ui="portal-primary-nav"] a[href="/portal/account"]').click();
    await expect(page).toHaveURL(/\/portal\/account$/);
    await expect(page.locator('[data-portal-billing="payment-orders-table"]')).toBeVisible();
    await expect(page.getByRole('button', { name: /^Upgrade package$|^升级套餐$/i })).toHaveCount(0);
    await expect(page.getByRole('link', { name: /^Manage package$|^管理套餐$/i })).toHaveCount(0);
    await expectNoPageOverflow();
    await page.screenshot({ path: testInfo.outputPath(`${variant.width}-${variant.locale}-${variant.theme}-account.png`), fullPage: true, animations: 'disabled' });
  }
});

for (const navigation of [
  { name: 'desktop', width: 1440, selector: '[data-ui="portal-primary-nav"]' },
  { name: 'tablet', width: 900, selector: '[data-ui="portal-tablet-nav"]' },
  { name: 'mobile', width: 390, selector: '#portal-mobile-nav' },
]) {
  test(`portal recent activity retains account navigation ownership on ${navigation.name}`, async ({ page }) => {
    await installPortalMocks(page);
    await page.setViewportSize({ width: navigation.width, height: 900 });
    await page.goto('/portal/audit');
    await expect(page.getByRole('heading', { level: 1, name: /Recent activity|最近活动/i })).toBeVisible();
    if (navigation.name === 'mobile') {
      await page.locator('button[aria-controls="portal-mobile-nav"]').click();
    }
    const nav = page.locator(navigation.selector);
    await expect(nav).toBeVisible();
    // Audit is reached from Account; primary nav marks Account as current (not page).
    await expect(nav.locator('a[aria-current="true"]')).toHaveAttribute('href', '/portal/account');
    await expect(nav.locator('a[aria-current="page"]')).toHaveCount(0);

    // Usage merged into Package; Package owns the page current state.
    await page.goto('/portal/billing');
    await expect(page.getByRole('heading', { level: 1, name: /^Package$|^套餐$/i })).toBeVisible();
    if (navigation.name === 'mobile') {
      await page.locator('button[aria-controls="portal-mobile-nav"]').click();
    }
    await expect(nav.locator('a[aria-current="page"]')).toHaveCount(1);
    await expect(nav.locator('a[aria-current="page"]')).toHaveAttribute('href', '/portal/billing');
    await nav.locator('a[href="/portal/account"]').click();
    await expect(page).toHaveURL(/\/portal\/account$/);
    if (navigation.name === 'mobile') {
      await page.locator('button[aria-controls="portal-mobile-nav"]').click();
    }
    await expect(nav.locator('a[aria-current="page"]')).toHaveAttribute('href', '/portal/account');
  });

}

test('portal purchase and support tasks stay usable on a 390px viewport', async ({ page }) => {
  await installPortalMocks(page);
  await page.setViewportSize({ width: 390, height: 844 });

  await page.goto('/portal');
  await expect(page.getByRole('heading', { level: 1, name: /^(Service|服务|服務|My service|我的服务|Account service|账号服务)$/i })).toBeVisible();
  await expect(page.getByText(/Current package|当前套餐|目前方案/i).first()).toBeVisible();

  await page.goto('/portal/billing');
  await expect(page.getByRole('heading', { level: 1, name: /^Package$|^套餐$/i })).toBeVisible();
  await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_clear"]').click();
  const usageDialog = page.locator('[role="dialog"]:has([data-portal-billing="site-usage-dialog"])');
  await expect(usageDialog).toBeVisible();
  await usageDialog.getByRole('tab', { name: /AI credit records|AI 积分记录/i }).click();
  await expect(usageDialog.getByRole('tab', { name: /AI credit records|AI 积分记录/i })).toHaveAttribute('aria-selected', 'true');
  await usageDialog.getByRole('button', { name: /^Close$|^关闭$/i }).click();

  await page.getByRole('link', { name: /^Upgrade package$|^升级套餐$/i }).click();
  await expect(page).toHaveURL(/\/portal\/billing\?action=upgrade$/);
  const packageDialog = page.getByRole('dialog', { name: /Choose a package|选择套餐/i });
  await expect(packageDialog.getByRole('link', { name: /Terms|服务条款/i })).toBeVisible();
  await expect(packageDialog.getByRole('link', { name: /Privacy|隐私政策/i })).toBeVisible();
  await expect(packageDialog.getByRole('link', { name: /^Tickets$|^工单$|Help & support|帮助与客服/i })).toHaveCount(0);
  await expect(packageDialog).toBeInViewport();
  await page.keyboard.press('Escape');
  await expect(packageDialog).toHaveCount(0);

  await page.locator('button[aria-controls="portal-mobile-nav"]').click();
  await page.locator('#portal-mobile-nav a[href="/portal/account"]').click();
  await expect(page).toHaveURL(/\/portal\/account$/);
  await expect(page.getByRole('region', { name: /Payment orders|支付订单/i })).toBeVisible();
  await expect(page.getByRole('button', { name: /^Upgrade package$|^升级套餐$/i })).toHaveCount(0);
  await expect(page.getByRole('link', { name: /^Manage package$|^管理套餐$/i })).toHaveCount(0);

  await page.goto('/portal/support');
  await expect(
    page.locator('[data-portal-support="ticket-cards"]').getByText(/^Another site$|^其他站点$/i)
  ).toBeVisible();
  await page.getByLabel(/Submit ticket|提交工单|提交工單/i).click();
  await expect(page.locator('[data-portal-support="new-ticket-dialog"]')).toBeInViewport();

  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
});

test('portal read failures retain context and retry without showing empty results', async ({ page }) => {
  await installPortalMocks(page);
  let failRecords = true;
  await page.route('**/api/portal/account/credit-events?**', async (route) => {
    if (failRecords) await fulfillError(route, 'proxy.portal_backend_timeout', 504);
    else await route.fallback();
  });
  // Usage records live in the Package site-usage dialog.
  await page.goto('/portal/billing');
  await expect(page.getByRole('heading', { level: 1, name: /^Package$|^套餐$/i })).toBeVisible();
  await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_clear"]').click();
  const usageDialog = page.locator('[role="dialog"]:has([data-portal-billing="site-usage-dialog"])');
  await expect(usageDialog).toBeVisible();
  await usageDialog.getByRole('tab', { name: /AI credit records|AI 积分记录/i }).click();
  await expect(usageDialog.getByRole('button', { name: /Retry|重试/i })).toBeVisible();
  await expect(usageDialog.getByText(/0 service events|共 0 次服务|暂无服务记录/i)).toHaveCount(0);
  failRecords = false;
  await usageDialog.getByRole('button', { name: /Retry|重试/i }).click();
  await expect(usageDialog.locator('[data-portal-usage="records-table"]')).toBeVisible();
  await usageDialog.getByRole('button', { name: /^Close$|^关闭$/i }).click();

  await page.route('**/api/portal/account/audit-summary**', (route) => fulfillError(route, 'proxy.portal_backend_timeout', 504));
  await page.goto('/portal/audit?site=unavailable_site');
  await expect(page.getByRole('heading', { level: 1, name: /Recent activity|最近活动/i })).toBeVisible();
  await expect(page.getByRole('combobox', { name: /Site filter|站点筛选/i })).toHaveValue('unavailable_site');
  await page.getByRole('combobox', { name: /Site filter|站点筛选/i }).selectOption('');
  await expect(page.getByRole('combobox', { name: /Site filter|站点筛选/i })).toHaveValue('');
  await page.route('**/api/portal/support-requests?**', (route) => fulfillError(route, 'proxy.portal_backend_timeout', 504));
  await page.goto('/portal/support');
  await expect(page.getByRole('button', { name: /Retry|重试/i })).toBeVisible();
  await expect(page.getByRole('heading', { name: /No tickets yet|暂无工单/i })).toHaveCount(0);
});

for (const endpoint of ['audit-summary', 'audit-events'] as const) {
  for (const theme of ['light', 'dark'] as const) {
    test(`portal activity ${endpoint} failure keeps evidence and recovers in ${theme}`, async ({ page }, testInfo) => {
      await installPortalMocks(page);
      await page.emulateMedia({ colorScheme: theme });
      await page.addInitScript((value) => window.localStorage.setItem('theme', value), theme);
      let failed = true;
      const reference = `portal-read-${endpoint}-${theme}-${'a'.repeat(128)}`;
      await page.route(`**/api/portal/account/${endpoint}**`, async (route) => {
        if (failed) await fulfillError(route, 'proxy.portal_backend_timeout', 504, theme === 'dark' ? '' : 'different-backend-trace', reference);
        else await route.fallback();
      });
      const failedResponse = page.waitForResponse((response) =>
        response.url().includes(`/account/${endpoint}`) && response.status() === 504
      );
      await page.goto('/portal/audit?site=site_attention');
      const response = await failedResponse;
      await testInfo.attach('activity-read-failure-fixture.json', {
        contentType: 'application/json',
        body: Buffer.from(JSON.stringify({
          evidence_kind: 'injected_fixture',
          url: response.url(),
          status: response.status(),
          response_reference: response.headers()['x-request-id'] || '',
          response: await response.json(),
        }, null, 2)),
      });
      const filter = page.getByRole('combobox', { name: /Site filter|站点筛选/i });
      await expect(filter).toHaveValue('site_attention');
      await expect(page.getByRole('button', { name: /Retry|重试/i })).toBeVisible();
      await expect(page.locator('[data-portal-audit="records-table"]')).not.toBeVisible();
      await expect(page.getByText(/No activity in this view|当前视图里还没有活动/i)).toHaveCount(0);
      await expect(page.getByText(/internal backend detail|proxy.portal_backend_timeout/i)).toHaveCount(0);
      const support = page.locator('[data-portal-error="support-reference"]');
      await expect(support).not.toHaveAttribute('open', '');
      await support.locator('summary').focus();
      await page.keyboard.press('Enter');
      await expect(support.getByText(reference, { exact: true })).toBeVisible();
      await expect(support.getByText('different-backend-trace', { exact: true })).toHaveCount(0);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
      failed = false;
      await page.getByRole('button', { name: /Retry|重试/i }).click();
      await expect(page.locator('[data-portal-audit="records-table"] tbody tr')).toHaveCount(10);
      await expect(filter).toHaveValue('site_attention');
      await expect(support).toHaveCount(0);
      const pagination = page.locator('[data-portal-audit="records-pagination"]');
      await pagination.getByRole('button', { name: /Next|下一页/i }).click();
      await expect(page.locator('[data-portal-audit="records-table"] tbody tr')).toHaveCount(2);
      await expect(pagination.getByRole('button', { name: /Next|下一页/i })).toBeDisabled();
      await filter.selectOption('');
      await expect(page).toHaveURL(/\/portal\/audit$/);
      await expect(page.locator('[data-portal-audit="records-table"] tbody tr')).toHaveCount(10);
      await expect(pagination.getByRole('button', { name: /Previous|上一页/i })).toBeDisabled();
      // Account menu chrome removed; Account is a primary-nav destination.
      await page.locator('[data-ui="portal-primary-nav"] a[href="/portal/account"]').click();
      await expect(page).toHaveURL(/\/portal\/account$/);
    });
  }
}

test('portal activity refresh failure retries the same bounded fetch', async ({ page }) => {
  await installPortalMocks(page);
  let failed = false;
  const requestedLimits: number[] = [];
  await page.route('**/api/portal/account/audit-events**', async (route) => {
    const limit = Number(new URL(route.request().url()).searchParams.get('limit'));
    requestedLimits.push(limit);
    if (failed) await fulfillError(route, 'proxy.portal_backend_timeout', 504, 'activity-refresh-failure');
    else await route.fallback();
  });
  await page.goto('/portal/audit?site=site_attention');
  const rows = page.locator('[data-portal-audit="records-table"] tbody tr');
  await expect(rows).toHaveCount(10);
  failed = true;
  await page.getByRole('button', { name: /Refresh|刷新/i }).click();
  await expect(page.getByRole('button', { name: /Retry|重试/i })).toBeVisible();
  await expect(page.locator('[data-portal-audit="records-table"]')).not.toBeVisible();
  await expect(page.locator('[data-portal-header-metrics="title-end"]')).toHaveCount(0);
  await expect(page.getByRole('combobox', { name: /Site filter|站点筛选/i })).toHaveValue('site_attention');
  await expect(page.getByText(/No activity in this view|当前视图里还没有活动/i)).toHaveCount(0);
  const support = page.locator('[data-portal-error="support-reference"]');
  await support.locator('summary').click();
  await expect(support.getByText('activity-refresh-failure', { exact: true })).toBeVisible();
  failed = false;
  await page.getByRole('button', { name: /Retry|重试/i }).click();
  await expect(rows).toHaveCount(10);
  await expect(page.locator('[data-portal-audit="records-table"]')).toBeVisible();
  await expect(page.getByRole('combobox', { name: /Site filter|站点筛选/i })).toHaveValue('site_attention');
  await expect(page).toHaveURL(/\/portal\/audit\?site=site_attention$/);
  expect(requestedLimits).toEqual([200, 200, 200]);
  await expect(support).toHaveCount(0);
});

test('portal activity ignores a late failure after switching site filters', async ({ page }) => {
  await installPortalMocks(page);
  let releaseFailure!: () => void;
  const pendingFailure = new Promise<void>((resolve) => { releaseFailure = resolve; });
  let markRequested!: () => void;
  const requested = new Promise<void>((resolve) => { markRequested = resolve; });
  await page.route('**/api/portal/account/audit-summary**', async (route) => {
    if (new URL(route.request().url()).searchParams.get('site_id') === 'site_attention') {
      markRequested();
      await pendingFailure;
      await fulfillError(route, 'proxy.portal_backend_timeout', 504, 'obsolete-site-failure');
    } else await route.fallback();
  });
  await page.goto('/portal/audit?site=site_attention');
  await requested;
  await page.getByRole('combobox', { name: /Site filter|站点筛选/i }).selectOption('site_clear');
  await expect(page.locator('[data-portal-audit="records-table"] tbody tr')).toHaveCount(10);
  const lateResponse = page.waitForResponse((response) => response.status() === 504 && response.url().includes('/account/audit-summary'));
  releaseFailure();
  await lateResponse;
  await expect(page.getByRole('combobox', { name: /Site filter|站点筛选/i })).toHaveValue('site_clear');
  await expect(page.locator('[data-portal-audit="records-table"] tbody tr')).toHaveCount(10);
  await expect(page.locator('[data-portal-error="support-reference"]')).toHaveCount(0);
  await expect(page.getByRole('button', { name: /Retry|重试/i })).toHaveCount(0);
});

test('portal activity without a response identifier recovers without inventing one', async ({ page }) => {
  await installPortalMocks(page);
  let failed = true;
  await page.route('**/api/portal/account/audit-events**', async (route) => {
    if (failed) await route.fulfill({ status: 502, contentType: 'text/html', body: '<h1>private upstream detail</h1>' });
    else await route.fallback();
  });
  await page.goto('/portal/audit');
  await expect(page.getByRole('button', { name: /Retry|重试/i })).toBeVisible();
  await expect(page.locator('[data-portal-error="support-reference"]')).toHaveCount(0);
  await expect(page.getByText(/private upstream detail|client.non_json_response/i)).toHaveCount(0);
  failed = false;
  await page.getByRole('button', { name: /Retry|重试/i }).click();
  await expect(page.locator('[data-portal-audit="records-table"] tbody tr')).toHaveCount(10);
});

test('identity provider failures have a retry state', async ({ page }) => {
  await installPortalMocks(page);
  let failed = true;
  await page.route('**/api/portal/auth/identity-providers', async (route) => {
    if (failed) await fulfillError(route, 'proxy.portal_backend_timeout', 504);
    else await route.fallback();
  });
  await page.goto('/portal/account');
  await expect(page.getByRole('button', { name: /Retry|重试/i })).toBeVisible();
  await expect(page.getByText(/not available in the current environment|当前环境暂不可用/i)).toHaveCount(0);
  failed = false;
  await page.getByRole('button', { name: /Retry|重试/i }).click();
  await expect(page.getByText(/Other sign-in methods|其他登录方式/i)).toBeVisible();
  await expect(page.getByRole('button', { name: /Retry|重试/i })).toHaveCount(0);
});

for (const scenario of ['deactivate', 'remove', 'remove-from-detail'] as const) {
  test(`confirmed site ${scenario} keeps success when session refresh fails`, async ({ page }, testInfo) => {
    await installPortalMocks(page);
    let mutationCount = 0;
    let refreshCount = 0;
    const nextStatus = scenario === 'deactivate' ? 'inactive' : 'archived';
    await page.route(/\/(?:api\/portal|portal\/v1)\/session$/, async (route) => {
      if (!mutationCount) { await route.fallback(); return; }
      refreshCount += 1;
      if (refreshCount === 1) {
        await fulfillError(route, 'service.temporarily_unavailable');
        return;
      }
      const session = buildPortalSession('site_clear');
      session.sites[0].status = nextStatus;
      await fulfillJson(route, session);
    });
    await page.route(/\/(?:api\/portal|portal\/v1)\/sites\/site_attention\/(?:lifecycle|remove)$/, async (route) => {
      mutationCount += 1;
      await fulfillJson(route, {
        site: { ...buildPortalSession('site_attention').sites[0], status: nextStatus },
        relink_policy: { relink_available_at: '2026-11-07T00:00:00Z' },
      });
    });
    await page.goto(scenario === 'remove-from-detail' ? '/portal/sites/site_attention' : '/portal');
    const actionScope = scenario === 'remove-from-detail'
      ? page
      : page.locator('[data-portal-sites="desktop-table"]').getByRole('row').filter({ hasText: 'Attention Site' });
    await actionScope.getByRole('button', { name: /More actions|更多操作|Other actions|其他操作/i }).click();
    const actionName = scenario === 'deactivate' ? /^(Deactivate|停用)$/i : /^(Remove site|移除站点)$/i;
    await actionScope.getByRole('button', { name: actionName }).click();
    const dialog = page.getByRole('dialog');
    await expect(dialog).toContainText('Attention Site');
    if (scenario === 'deactivate') {
      await expect(dialog).toContainText(/Site whose Cloud service will stop|准备停用 Cloud 服务的站点/);
    } else {
      await expect(dialog.getByRole('heading', { name: /^(Site|站点)$/ })).toBeVisible();
      await expect(dialog.getByRole('heading', { name: /After removal|移除后会发生/ })).toBeVisible();
      await expect(dialog.getByRole('listitem')).toHaveCount(5);
      await expect(dialog).toContainText(/Free service and credits|Free 服务和额度/);
    }
    if (scenario !== 'remove-from-detail') {
      await page.keyboard.press('Escape');
      await expect(dialog).toHaveCount(0);
      await expect(actionScope.getByRole('button', { name: /More actions|更多操作|Other actions|其他操作/i })).toBeFocused();
      await actionScope.getByRole('button', { name: /More actions|更多操作|Other actions|其他操作/i }).click();
      await actionScope.getByRole('button', { name: actionName }).click();
    }
    await testInfo.attach(`site-${scenario}-confirmation`, {
      body: await page.screenshot({ path: testInfo.outputPath(`site-${scenario}-confirmation.png`) }),
      contentType: 'image/png',
    });
    await page.getByRole('dialog').getByRole('button', { name: actionName }).click();
    await expect(page.getByRole('dialog')).toHaveCount(0);
    await expect(page.getByText(/operation completed, but|操作已完成，但站点列表/i)).toBeVisible();
    expect(mutationCount).toBe(1);
    const retry = page.getByRole('button', { name: /^(Refresh site list|刷新站点列表)$/i });
    await retry.click();
    await expect(retry).toHaveCount(0);
    expect(mutationCount).toBe(1);
    expect(refreshCount).toBe(2);
    const siteRow = page.locator('[data-portal-sites="desktop-table"]').getByRole('row').filter({ hasText: 'Attention Site' });
    if (nextStatus === 'archived') {
      await expect(siteRow).toHaveCount(0);
    } else {
      // Quiet home: inactive primary CTA is Activate (not legacy Continue connection).
      await expect(siteRow.getByRole('button', { name: /^(Activate|激活)$/i })).toBeEnabled();
    }
  });
}


test('usage balance and records do not wait for the unused runtime summary', async ({ page }) => {
  const calls = await installPortalMocks(page);
  let unusedSummaryRequests = 0;
  await page.route(/\/(?:api\/portal|portal\/v1)\/account\/usage-summary(?:\?|$)/, async (route) => {
    unusedSummaryRequests += 1;
    await fulfillError(route, 'proxy.portal_backend_timeout', 504);
  });
  await page.goto('/portal/billing');
  await expect(page.locator('[data-portal-quota-resource="ai_credits"]')).toContainText(/2,419/);
  await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_clear"]').click();
  const dialog = page.locator('[role="dialog"]:has([data-portal-billing="site-usage-dialog"])');
  await expect(dialog).toBeVisible();
  await dialog.getByRole('tab', { name: /AI credit records|AI 积分记录/i }).click();
  // Default 24h window lists event rows (not day-grouped).
  const records = dialog.locator('[data-portal-usage="records-table"]');
  await expect(records).toBeVisible();
  await expect.poll(() => records.locator('[data-portal-usage="records-row"]').count()).toBeGreaterThan(0);
  expect(unusedSummaryRequests).toBe(0);
  expect(calls.accountProjectionRequests().some((request) => request.startsWith('/account/usage-summary'))).toBe(false);
});

for (const theme of ['light', 'dark'] as const) {
  for (const scenario of [
    { state: 'setup', options: { emptySites: true } },
    { state: 'daily', options: { singleReadySite: true } },
    { state: 'attention', options: { singleReadySite: true, failInitialEntitlements: true } },
  ] as const) {
    test(`portal simple home: ${scenario.state} in ${theme}`, async ({ page }, testInfo) => {
      await page.addInitScript(({ theme }) => {
        localStorage.setItem('locale', 'zh-CN');
        localStorage.setItem('theme', theme);
      }, { theme });
      const pageErrors: string[] = [];
      page.on('pageerror', (error) => pageErrors.push(error.message));
      await installPortalMocks(page, scenario.options);
      await page.goto('/portal');
      // Quiet home dropped data-portal-home-state; assert scenario signals instead.
      await expect(page.locator(`[data-portal-home-state="${scenario.state}"]`)).toHaveCount(0);
      if (scenario.state === 'setup') {
        await expect(page.locator('[data-portal-sites="connect-guide"]')).toBeVisible();
        await expect(page.getByText(/Not connected|尚未接入/i).first()).toBeVisible();
      } else if (scenario.state === 'daily') {
        await expect(page.getByText(/1 connected|已接入 1 个/i)).toBeVisible();
      } else {
        await expect(page.locator('[data-portal-home="attention-focus"]')).toBeVisible();
      }
      await expect(page.getByRole('button', { name: /Unavailable.*Refetch|暂不可用.*重新获取/i })).toHaveCount(scenario.state === 'attention' ? 1 : 0);
      if (scenario.state !== 'attention') await expect(page.getByText(/^2,419$/).first()).toBeVisible();
      await expect(page.getByRole('heading', { level: 1 })).toHaveCount(1);
      expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(1);
      await testInfo.attach(`portal-home-${scenario.state}-${theme}`, {
        body: await page.screenshot({ path: testInfo.outputPath(`portal-home-${scenario.state}-${theme}.png`), fullPage: true }),
        contentType: 'image/png',
      });
      expect(pageErrors).toEqual([]);
    });
  }
}

test('portal simple home keeps WordPress and account settings reachable on mobile', async ({ page }) => {
  await installPortalMocks(page, { singleReadySite: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto('/portal');
  // WP admin is in the mobile site-row overflow (Usage nav item removed; 4 primary links).
  await page.locator('[data-portal-sites="mobile-actions"] button[aria-label]').click();
  await expect(page.getByRole('link', { name: /Open WordPress admin|打开 WordPress 后台/i })).toHaveAttribute(
    'href',
    'https://clear.example.test/wp-admin/'
  );
  await page.keyboard.press('Escape');
  await page.getByRole('button', { name: /Open menu|打开菜单/i }).click();
  const nav = page.locator('#portal-mobile-nav');
  await expect(nav.getByRole('link')).toHaveCount(4);
  await nav.getByRole('link', { name: /^Account$|^账号$/i }).click();
  await expect(page).toHaveURL(/\/portal\/account$/);
  await expect(nav).not.toBeVisible();
});

test('site usage Modal switches the session site before loading trend and records', async ({ page }) => {
  await installPortalMocks(page);
  const selectRequests: string[] = [];
  page.on('request', (request) => {
    if (request.method() === 'POST' && /\/session\/site$/.test(new URL(request.url()).pathname)) {
      selectRequests.push(request.postData() || '');
    }
  });

  await page.goto('/portal/billing');
  await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_clear"]').click();
  const dialog = page.locator('[role="dialog"]:has([data-portal-billing="site-usage-dialog"])');
  await expect(dialog).toBeVisible();
  for (const label of [/1 小时|1 hour/, /24 小时|24 hours/, /7 天|7 days/, /30 天|30 days/]) {
    await dialog.locator('[data-portal-usage="site-dialog-range"]').getByRole('radio', { name: label }).click();
    await expect(dialog.locator('[data-portal-usage="primary-trend"] [role="img"]')).toBeVisible();
  }
  await expect(dialog.getByText(/加载数据失败|Failed to load/i)).toHaveCount(0);
  expect(selectRequests.some((body) => body.includes('site_clear'))).toBe(true);

  await dialog.getByRole('tab', { name: /AI 积分记录|AI credit records/ }).click();
  // 30d groups records by day; each day row is a scoped credit-events request too.
  await expect(dialog.locator('[data-portal-usage="records-day-row"]').first()).toBeVisible();
  await dialog.locator('[data-portal-usage="site-dialog-range"]').getByRole('radio', { name: /24 小时|24h/ }).click();
  await expect(dialog.getByText(/加载数据失败|Failed to load/i)).toHaveCount(0);
  await expect(dialog.getByRole('button', { name: /查看详情|View details/ }).first()).toBeVisible();
});

test('site usage day drill-down back restores the exact day-table scroll position', async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 640 });
  await installPortalMocks(page);
  await page.goto('/portal/billing');
  await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_clear"]').click();
  const dialog = page.locator('[role="dialog"]:has([data-portal-billing="site-usage-dialog"])');
  const scroller = dialog.locator('div.overflow-y-auto').first();
  await dialog.locator('[data-portal-usage="site-dialog-range"]').getByRole('radio', { name: '30 天' }).click();
  await dialog.getByRole('tab', { name: /AI 积分记录/ }).click();
  await expect(dialog.locator('[data-portal-usage="records-day-row"]').first()).toBeVisible();
  for (const pageIndex of [0, 1]) {
    if (pageIndex === 1) {
      await dialog.getByRole('button', { name: /下一页/ }).click();
      await expect(dialog.locator('[data-portal-usage="records-pagination"] p')).toContainText('11');
    }
    const maxScroll = await scroller.evaluate((el) => el.scrollHeight - el.clientHeight);
    for (const fraction of [0, 0.4, 1]) {
      const target = Math.round(maxScroll * fraction);
      await scroller.evaluate((el, top) => { el.scrollTop = top; }, target);
      const before = await scroller.evaluate((el) => el.scrollTop);
      const row = dialog.locator('[data-portal-usage="records-day-row"]').filter({ hasNot: page.locator('text=/^0$/') });
      // Click a day that is already fully in view so the click itself does not auto-scroll.
      const visibleIndex = await scroller.evaluate((el) => {
        const box = el.getBoundingClientRect();
        const footer = el.querySelector('[data-portal-usage="records-pagination"]')?.getBoundingClientRect();
        const bottom = footer ? Math.min(box.bottom, footer.top) : box.bottom;
        return Array.from(el.querySelectorAll('[data-portal-usage="records-day-row"] button')).findIndex((button) => {
          const rect = button.getBoundingClientRect();
          return rect.top >= box.top + 140 && rect.bottom <= bottom;
        });
      });
      expect(visibleIndex).toBeGreaterThanOrEqual(0);
      await dialog.locator('[data-portal-usage="records-day-row"] button').nth(visibleIndex).click();
      await expect(dialog.locator('[data-portal-usage="records-day-breadcrumb"]')).toBeVisible();
      await dialog.locator('[data-portal-usage="records-day-breadcrumb"] button').click();
      await expect(dialog.locator('[data-portal-usage="records-day-row"]').first()).toBeVisible();
      await page.waitForTimeout(300);
      const after = await scroller.evaluate((el) => el.scrollTop);
      console.log(`SCROLL page=${pageIndex} target=${target} before=${before} after=${after}`);
      expect(Math.abs(after - before)).toBeLessThanOrEqual(1);
    }
  }
});

test.describe('site usage bounded day records', () => {
  test.use({ timezoneId: 'America/New_York' });
  test('site usage server pagination preserves full 25-hour summary through wait, retry and return', async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 800 });
    await installPortalMocks(page);
    await page.clock.setFixedTime(new Date('2026-11-03T12:00:00Z'));
    const start = '2026-11-01T04:00:00Z';
    const end = '2026-11-02T05:00:00Z';
    const offsets: number[] = [];
    let release: () => void = () => {};
    const gate = new Promise<void>((resolve) => { release = resolve; });
    let failOnce = true;
    await page.route(/\/(?:api\/portal|portal\/v1)\/account\/credit-(?:events|event-buckets|event-days)(?:\?|$)/, async (route) => {
      const url = new URL(route.request().url());
      if (url.pathname.endsWith('/credit-event-days')) {
        await fulfillJson(route, {
          items: [{ day: '2026-11-01', start_at: start, end_at: end, event_count: 2001,
            consumed_ai_credits: 2007, feature_totals: [] }],
          pagination: { total: 1, has_more: false }, summary: { feature_totals: [] },
        });
      } else if (url.pathname.endsWith('/credit-event-buckets')) {
        expect(url.searchParams.get('start_at')).toBe(start);
        expect(url.searchParams.get('end_at')).toBe(end);
        await fulfillJson(route, {
          generated_at: '2026-11-03T12:00:00Z', pagination: { has_more: false },
          items: [{ start_at: '2026-11-01T05:00:00Z', consumed_ai_credits: 2000, event_count: 2000 },
            { start_at: '2026-11-02T04:00:00Z', consumed_ai_credits: 7, event_count: 1 }],
        });
      } else if (url.searchParams.has('start_at')) {
        await gate;
        if (failOnce) {
          failOnce = false;
          await fulfillError(route, 'service.entitlements_temporarily_unavailable');
          return;
        }
        const offset = Number(url.searchParams.get('offset') || 0);
        expect(url.searchParams.get('limit')).toBe('20');
        offsets.push(offset);
        await fulfillJson(route, {
          items: Array.from({ length: Math.min(20, 2001 - offset) }, (_, index) => ({
            event_id: `day-${offset + index}`, support_reference: `day-${offset + index}`,
            created_at: '2026-11-01T05:30:00Z', feature_key: 'content_generation',
            feature_label: `Call ${offset + index}`, consumed_ai_credits: 1,
            component_count: 1, components: [],
          })),
          summary: { event_count: 2001, consumed_ai_credits: 2007 },
          pagination: { total: 2001, has_more: offset + 20 < 2001 },
        });
      } else await route.fallback();
    });
    await page.goto('/portal/billing');
    await page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_clear"]').click();
    const dialog = page.locator('[role="dialog"]:has([data-portal-billing="site-usage-dialog"])');
    await dialog.locator('[data-portal-usage="site-dialog-range"]').getByRole('radio', { name: '30 天' }).click();
    await dialog.getByRole('tab', { name: /AI 积分记录/ }).click();
    await dialog.locator('[data-portal-usage="records-day-row"] button').click();
    const drill = dialog.locator('[data-portal-usage="records-day-drill"]');
    await expect(drill.getByText(/加载中|Loading/).first()).toBeVisible();
    release();
    await expect(drill.getByRole('button', { name: /重试|Retry/ })).toBeVisible();
    await drill.getByRole('button', { name: /重试|Retry/ }).click();
    await expect(drill.locator('[data-portal-usage="records-row"]')).toHaveCount(20);
    await expect(drill.locator('[data-trend-points="25"]')).toBeVisible();
    await expect(dialog.locator('[data-portal-usage="site-dialog-summary-text"]')).toContainText('2,007');
    await expect(drill.locator('[data-portal-usage="trend-bucket"]').last()).toHaveAttribute('data-credits', '7');
    await expect(drill.locator('[data-portal-usage="trend-bucket"]').nth(1)).toHaveAttribute('aria-label', /GMT-4/);
    await expect(drill.locator('[data-portal-usage="trend-bucket"]').nth(2)).toHaveAttribute('aria-label', /GMT-5/);
    await dialog.getByRole('button', { name: /下一页/ }).click();
    await expect(dialog.locator('[data-portal-usage="records-pagination"] p')).toContainText('21');
    expect(offsets).toEqual([0, 20]);
    await expect(dialog.locator('[data-portal-usage="site-dialog-summary-text"]')).toContainText('2,007');
    await page.screenshot({ path: 'test-results/site-day-pagination-1280.png' });
    await dialog.locator('[data-portal-usage="records-day-breadcrumb"] button').click();
    await expect(dialog.locator('[data-portal-usage="records-day-row"]')).toHaveCount(1);
  });
});

for (const scenario of [
  { code: 'plugin_observability.reporting_stale', title: '站点连接上报已过时', next: '确认 Cloud Addon 已启用且已连接', wordpress: true, locale: 'zh-CN' },
  { code: 'plugin_observability.latency_high', title: 'Recent connection responses were slow', next: 'Historical slow records may remain', wordpress: false, locale: 'en-US' },
  { code: 'site_monitoring.connection_credential_missing', title: 'No active site connection credential', next: 'reconnect there', wordpress: true, locale: 'en-US' },
  { code: 'future.unknown_connection_issue', title: 'Site connection needs attention', next: 'exact cause is not identified', wordpress: false, locale: 'en-US' },
]) {
  test(`site warning gives a concrete next step: ${scenario.code}`, async ({ page }, testInfo) => {
    await page.addInitScript((locale) => window.localStorage.setItem('locale', locale), scenario.locale);
    await installPortalMocks(page, { connectionGuidanceCode: scenario.code });
    const writes: string[] = [];
    await page.goto('/portal/sites/site_attention');
    const attention = page.locator('[data-portal-site="attention-focus"]');
    await expect(attention).toContainText(scenario.title);
    await expect(page.locator('[data-portal-site="service-status-evidence"]')).toHaveCount(0);
    await expect(attention.locator('[data-portal-site="attention-detail"]')).toContainText(scenario.next);
    await expect(attention.getByRole('link', { name: /Contact support|联系支持/ })).toHaveAttribute('href', '/portal/support?new=1&topic=site&site=site_attention');
    if (scenario.wordpress) {
      await expect(attention.locator('[data-portal-site="attention-cta"]')).toHaveAttribute('href', 'https://attention.example.test/wp-admin/');
    }
    page.on('request', (request) => {
      if (request.url().includes('/api/portal/') && request.method() !== 'GET') writes.push(request.method());
    });
    await attention.getByRole('button', { name: /Recheck service|重新检查服务/ }).click();
    await expect(attention.locator('[data-portal-site="recheck-notice"]')).toContainText(/does not repair|不会修复连接/);
    expect(writes).toEqual([]);
    await page.screenshot({ path: testInfo.outputPath('site-guidance-1440.png'), fullPage: true });
    await page.setViewportSize({ width: 1056, height: 1050 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath('site-guidance-1056.png'), fullPage: true });
    await attention.getByRole('link', { name: /Contact support|联系支持/ }).click();
    await expect(page).toHaveURL(/portal\/support\?new=1&topic=site&site=site_attention/);
  });
}

test('knowledge warning shows the reason, scope and next step', async ({ page }, testInfo) => {
  await page.addInitScript(() => window.localStorage.setItem('locale', 'zh-CN'));
  await installPortalMocks(page, { knowledgeWarning: true });
  await page.goto('/portal/sites/site_clear');
  const guidance = page.locator('[data-portal-site="knowledge-guidance"]');
  await expect(guidance).toContainText('最近 7 天');
  await expect(guidance).toContainText('32 次检索中有 16 次未找到相关内容');
  await expect(guidance).toContainText('核对下方');
  await expect(guidance).toContainText('不会重新同步内容');
  await expect(guidance.getByRole('link')).toHaveAttribute('href', '/portal/support?new=1&topic=site&site=site_clear');
  await page.screenshot({ path: testInfo.outputPath('knowledge-guidance.png'), fullPage: true });
});


test('successful AI requests keep a reporting gap neutral without a duplicate status row', async ({ page }, testInfo) => {
  await page.addInitScript(() => window.localStorage.setItem('locale', 'zh-CN'));
  await installPortalMocks(page, { connectionGuidanceCode: 'plugin_observability.inactive', successfulRuntimeWithoutReports: true });
  await page.goto('/portal/sites/site_attention');
  const service = page.locator('[data-portal-site="service-status"]');
  await expect(service.locator('[data-portal-site="attention-focus"]')).toHaveCount(0);
  await expect(service.locator('[data-portal-site="service-status-evidence"]')).toHaveCount(0);
  await expect(service.locator('[data-portal-site="monitoring-gap-note"]')).toContainText('15 次 AI 请求均成功');
  await expect(service).toContainText('无需仅为此重连');
  await expect(service).toContainText('暂未收到站点连接报告');
  await expect(service).not.toContainText('见上方说明');
  await page.screenshot({ path: testInfo.outputPath('reporting-gap.png'), fullPage: true });
});

test('slow knowledge searches explain latency without telling customers to reconnect or resync', async ({ page }, testInfo) => {
  await page.addInitScript(() => window.localStorage.setItem('locale', 'zh-CN'));
  await installPortalMocks(page, { knowledgeSlow: true });
  await page.goto('/portal/sites/site_clear');
  const knowledge = page.locator('[data-portal-site="site-knowledge"]');
  await expect(knowledge).toContainText('检索较慢');
  const guidance = knowledge.locator('[data-portal-site="knowledge-guidance"]');
  await expect(guidance).toContainText('5.4 秒');
  await expect(guidance).toContainText('106 次检索、99 次更新');
  await expect(guidance).toContainText('均未记录到失败');
  await expect(guidance).toContainText('可以继续使用');
  await expect(guidance).toContainText('最近一次检索');
  await expect(guidance).toContainText('不能据此判断当前响应速度');
  await expect(guidance).toContainText('无需仅为这条慢响应提醒重连站点或重新同步内容');
  await page.screenshot({ path: testInfo.outputPath('slow-knowledge.png'), fullPage: true });
});

test('local knowledge latency guidance follows the explicit development environment', async ({ page }, testInfo) => {
  await page.addInitScript(() => window.localStorage.setItem('locale', 'zh-CN'));
  await installPortalMocks(page, { knowledgeSlow: true, localKnowledgePreview: true });
  await page.goto('/portal/sites/site_clear');
  const knowledge = page.locator('[data-portal-site="site-knowledge"]');
  const guidance = knowledge.locator('[data-portal-site="knowledge-guidance"]');
  await expect(guidance).toContainText('5.4 秒');
  await expect(guidance).toContainText('最近一次检索');
  if (process.env.NEXT_PUBLIC_ENV === 'development') {
    await expect(knowledge).toContainText('开发检索较慢');
    await expect(guidance).toContainText('耗时不代表上线后的正式向量服务性能');
    await expect(guidance).toContainText('慢响应由开发侧处理');
    await expect(guidance).not.toContainText('请联系支持');
  } else {
    await expect(guidance).not.toContainText('本地开发');
    await expect(guidance).toContainText('请联系支持');
  }
  for (const width of [1440, 1056]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(guidance).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`local-search-${width}.png`), fullPage: true });
  }
});

// Lifecycle, monitoring activity and failed reads are separate facts.
async function installSiteDetailStateMocks(page: Page, options: {
  status?: string; missingAddress?: boolean; credentialMissing?: boolean; failMonitoring?: boolean;
  holdSummary?: Promise<void>; withoutOwnedSnapshot?: boolean;
} = {}) {
  await installPortalMocks(page, { singleReadySite: true });
  await page.addInitScript(() => {
    sessionStorage.setItem('npcink.portal.journey.sent.v1:site_clear:login:succeeded', '1');
  });
  const errors: string[] = [];
  const writes: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await page.route('**/*', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (url.origin !== new URL(BASE_URL).origin || request.method() !== 'GET') {
      writes.push(`${request.method()} ${url.pathname}`);
      await route.abort('blockedbyclient');
    } else await route.fallback();
  });
  const fixtureSite = {
    ...buildPortalSession('site_clear', { singleReadySite: true }).sites[0],
    status: options.status ?? 'inactive',
    site_url: options.missingAddress ? '' : 'https://clear.example.test',
  };
  await page.route(/\/(?:api\/portal|portal\/v1)\/session$/, async (route) => {
    const session = buildPortalSession('site_clear', { singleReadySite: true });
    session.sites = options.withoutOwnedSnapshot ? [] : [fixtureSite];
    await fulfillJson(route, session);
  });
  await page.route(/\/(?:api\/portal|portal\/v1)\/sites\/site_clear\/summary$/, async (route) => {
    if (options.holdSummary) await options.holdSummary;
    await fulfillJson(route, { site_id: 'site_clear', site: fixtureSite });
  });
  await page.route(/\/(?:api\/portal|portal\/v1)\/sites\/site_clear\/monitoring-overview\?/, async (route) => {
    if (options.failMonitoring) return fulfillError(route, 'service.temporarily_unavailable');
    const metric = { used: 0, limit: 1000, remaining: 1000, usage_ratio: 0, over_limit: false };
    await fulfillJson(route, {
      contract_version: 'magick-site-monitoring-overview-v1', site_id: 'site_clear',
      generated_at: '2026-11-10T08:00:00Z',
      window: { hours: 24, start_at: '2026-11-09T08:00:00Z', end_at: '2026-11-10T08:00:00Z' },
      health: { status: 'inactive', score: 0, summary: 'No activity', components_count: 0 },
      action_required: options.credentialMissing ? [{
        code: 'site_monitoring.connection_credential_missing', source: 'connection', severity: 'error',
        title: 'Missing credential', detail: '', suggested_action: '', sort_weight: 1,
      }] : [],
      quota: { period_start_at: '', period_end_at: '', runs: metric, tokens: metric, cost: metric, top_pressure: 'none', summary: '' },
      activity: { last_seen_at: '', plugin_events_total: 0, plugin_errors_total: 0, media_jobs_total: 0,
        media_failed_total: 0, vector_searches_total: 0, vector_no_hit_total: 0,
        runtime_runs_total: 0, runtime_success_rate: 0, runtime_p95_latency_ms: 0 },
      components: [],
    });
  });
  return { verify: () => { expect(writes).toEqual([]); expect(errors).toEqual([]); } };
}

for (const variant of [
  { locale: 'zh-CN', theme: 'light', width: 1440 },
  { locale: 'en', theme: 'dark', width: 1056 },
]) {
  test(`site detail state: inactive and no observations stay neutral ${variant.locale}`, async ({ page }, testInfo) => {
    await page.addInitScript(({ locale, theme }) => {
      localStorage.setItem('locale', locale); localStorage.setItem('theme', theme);
    }, variant);
    const state = await installSiteDetailStateMocks(page);
    await page.setViewportSize({ width: variant.width, height: 1050 });
    await page.goto('/portal/sites/site_clear');
    const note = page.locator('[data-portal-site="inactive-service-note"]');
    await expect(note).toContainText(variant.locale === 'en' ? 'binding and WordPress content are preserved' : '绑定和 WordPress 内容保留');
    await expect(note.getByRole('link', { name: /^(Activate|激活)$/ })).toHaveAttribute('href', '/portal#sites');
    await expect(page.locator('[data-portal-site="attention-focus"]')).toHaveCount(0);
    const service = page.locator('[data-portal-site="service-status"]');
    await expect(service).toContainText(variant.locale === 'en' ? 'No recent site connection activity.' : '近期没有站点连接活动。');
    await expect(service).not.toContainText(variant.locale === 'en' ? 'Inactive' : '未激活');
    await expect(service.locator('[data-ui="portal-status-badge"]')).not.toHaveClass(/amber|rose/);
    await expect(page.locator('[data-portal-site="context-summary"]')).toContainText(variant.locale === 'en' ? 'No records' : '暂无记录');
    await expect(page.locator('[data-portal-site="context-summary"]')).not.toContainText('2026');
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`inactive-neutral-${variant.locale}.png`) });
    await note.getByRole('link').click();
    await expect(page).toHaveURL(/\/portal#sites$/);
    await expect(page.getByRole('row').filter({ hasText: 'Clear Site' }).getByRole('button', { name: /^(Activate|激活)$/ })).toBeEnabled();
    state.verify();
  });
}

for (const issue of ['credential', 'address', 'failed-read'] as const) {
  test(`site detail state: inactive preserves specific ${issue} recovery`, async ({ page }, testInfo) => {
    await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
    const state = await installSiteDetailStateMocks(page, {
      credentialMissing: issue === 'credential', missingAddress: issue === 'address', failMonitoring: issue === 'failed-read',
    });
    await page.goto('/portal/sites/site_clear');
    await expect(page.locator('[data-portal-site="inactive-service-note"]')).toBeVisible();
    const attention = page.locator('[data-portal-site="attention-focus"]');
    if (issue === 'credential') {
      await expect(attention).toContainText('站点缺少有效连接凭据');
      await expect(attention.locator('[data-portal-site="attention-cta"]')).toHaveAttribute('href', 'https://clear.example.test/wp-admin/');
      await expect(attention.getByRole('link', { name: '激活', exact: true })).toHaveCount(0);
    } else if (issue === 'address') {
      await expect(attention).toContainText('未配置站点地址');
      await expect(attention.locator('[data-portal-site="attention-cta"]')).toHaveAttribute('href', '/portal/support?new=1&topic=site&site=site_clear');
    } else {
      await expect(page.locator('[data-portal-site="service-status"]')).toContainText('无法加载这个站点记录的服务状态');
      await expect(page.locator('[data-portal-site="recheck"]')).toBeVisible();
    }
    await page.screenshot({ path: testInfo.outputPath(`inactive-${issue}.png`) });
    state.verify();
  });
}

for (const status of ['unknown', 'suspended']) {
  test(`site detail state: ${status} has the same label across lists`, async ({ page }, testInfo) => {
    await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
    const state = await installSiteDetailStateMocks(page, { status });
    const label = status === 'unknown' ? '未知' : '已暂停';
    await page.goto('/portal');
    const row = page.getByRole('row').filter({ hasText: 'Clear Site' });
    await expect(row).toContainText(label);
    if (status === 'unknown') await expect(row).not.toContainText('已暂停');
    await page.screenshot({ path: testInfo.outputPath(`site-list-${status}.png`) });
    await page.goto('/portal/billing');
    const item = page.locator('[data-portal-billing="site-usage-item"][data-site-id="site_clear"]');
    await expect(item).toContainText(label);
    await page.screenshot({ path: testInfo.outputPath(`billing-list-${status}.png`) });
    await page.goto('/portal/sites/site_clear');
    await expect(page.getByText(label, { exact: true })).toBeVisible();
    await expect(page.locator('[data-portal-site="inactive-service-note"]')).toHaveCount(0);
    await page.screenshot({ path: testInfo.outputPath(`site-record-${status}.png`) });
    state.verify();
  });
}

test('site detail state: an absent status does not become inactive', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
  const state = await installSiteDetailStateMocks(page, { status: '' });
  await page.goto('/portal/sites/site_clear');
  await expect(page.getByRole('heading', { name: 'Clear Site', exact: true })).toBeVisible();
  await expect(page.locator('[data-portal-site="attention-focus"]')).toBeVisible();
  await expect(page.getByText('未知', { exact: true })).toBeVisible();
  await expect(page.locator('[data-portal-site="inactive-service-note"]')).toHaveCount(0);
  await expect(page.getByText('已暂停', { exact: true })).toHaveCount(0);
  state.verify();
});

test('site detail state: waiting for summary does not invent a deactivated site', async ({ page }) => {
  let release!: () => void;
  const holdSummary = new Promise<void>((resolve) => { release = resolve; });
  const state = await installSiteDetailStateMocks(page, { holdSummary, withoutOwnedSnapshot: true });
  await page.goto('/portal/sites/site_clear');
  await expect(page.locator('[data-portal-page-state="loading"]')).toBeVisible();
  await expect(page.locator('[data-portal-site="inactive-service-note"]')).toHaveCount(0);
  release();
  await expect(page.getByRole('heading', { name: 'Clear Site', exact: true })).toBeVisible();
  state.verify();
});

type KnowledgeStateScenario = 'search-errors' | 'first-update-failed' | 'empty-search-errors'
  | 'missing-update-time' | 'partial-update' | 'unknown-health' | 'no-recent-activity';

async function installKnowledgeStateMocks(page: Page, scenario: KnowledgeStateScenario) {
  const state = await installSiteDetailStateMocks(page, { status: 'active' });
  const empty = scenario === 'first-update-failed' || scenario === 'empty-search-errors';
  const noUpdates = scenario === 'empty-search-errors' || scenario === 'no-recent-activity';
  const failedUpdates = scenario === 'first-update-failed' || scenario === 'missing-update-time' ? 3
    : scenario === 'partial-update' ? 1 : 0;
  const failedSearches = scenario === 'search-errors' ? 20 : scenario === 'empty-search-errors' ? 5 : 0;
  const queries = scenario === 'no-recent-activity' || scenario === 'first-update-failed' ? 0
    : scenario === 'empty-search-errors' ? 5 : scenario === 'search-errors' ? 64 : 32;
  await page.route(/\/(?:api\/portal|portal\/v1)\/sites\/site_clear\/vector-observability\?/, (route) => fulfillJson(route, {
    contract_version: 'magick-vector-observability-summary-v1', site_id: 'site_clear',
    generated_at: '2026-11-10T08:00:00Z',
    window: { hours: 168, start_at: '2026-11-03T08:00:00Z', end_at: '2026-11-10T08:00:00Z' },
    totals: {
      index_jobs_total: noUpdates ? 0 : 3, index_succeeded_total: noUpdates ? 0 : 3 - failedUpdates,
      index_failed_total: failedUpdates, current_document_count: empty ? 0 : 86,
      last_index_job_finished_at: noUpdates ? '' : '2026-11-09T10:00:00Z',
      search_queries_total: queries, search_succeeded_total: queries - failedSearches,
      search_failed_total: failedSearches, no_hit_total: scenario === 'search-errors' ? 32 : 0,
      no_hit_rate: scenario === 'search-errors' ? 0.5 : 0, p95_search_latency_ms: 0,
    },
    health: { status: scenario === 'search-errors' ? 'error'
      : scenario === 'unknown-health' ? '' : scenario === 'no-recent-activity' ? 'inactive' : 'warning',
    score: scenario === 'search-errors' ? 50 : 75, summary: '' },
    index_snapshots: empty ? [] : [{
      site_id: 'site_clear', document_count: 86,
      last_indexed_at: scenario === 'missing-update-time' ? '' : '2026-04-07T09:30:00Z',
    }], timeline: [], intents: [], errors: [],
  }));
  return state;
}

for (const scenario of ['search-errors', 'first-update-failed', 'empty-search-errors', 'missing-update-time'] as const) {
  test(`knowledge state: ${scenario} preserves the actual fault`, async ({ page }, testInfo) => {
    await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
    const state = await installKnowledgeStateMocks(page, scenario);
    await page.goto('/portal/sites/site_clear');
    const knowledge = page.locator('[data-portal-site="site-knowledge"]');
    const guidance = knowledge.locator('[data-portal-site="knowledge-guidance"]');
    await expect(guidance).toBeVisible();
    await expect(guidance.getByRole('link', { name: '联系支持处理' })).toHaveAttribute('href', '/portal/support?new=1&topic=site&site=site_clear');
    if (scenario === 'search-errors' || scenario === 'empty-search-errors') {
      await expect(knowledge.getByText('检索失败', { exact: true })).toBeVisible();
      await expect(guidance).toContainText(scenario === 'search-errors' ? '20 次检索失败' : '5 次检索失败');
      await expect(knowledge.getByText('知识库可用', { exact: true })).toHaveCount(0);
      if (scenario === 'empty-search-errors') await expect(guidance).toContainText('暂无已收录页面');
    } else {
      await expect(knowledge.getByText('更新失败', { exact: true })).toBeVisible();
      await expect(guidance).toContainText('3 次知识更新失败');
    }
    if (scenario === 'missing-update-time') {
      const metric = knowledge.locator('[data-portal-site="knowledge-last-updated-help"]').locator('xpath=../..');
      await expect(metric).not.toContainText('2026/11/9');
      await expect(metric).toContainText('待确认');
      await expect(guidance).toContainText('最近一次更新尝试');
      await expect(guidance).toContainText('不代表内容已成功更新');
      await expect(guidance).toContainText('已收录的 86 个页面保留');
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath(`${scenario}.png`) });
    state.verify();
  });
}

test('knowledge state: partial updates keep the existing quiet explanation and keyboard help', async ({ page }, testInfo) => {
  await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
  const state = await installKnowledgeStateMocks(page, 'partial-update');
  await page.goto('/portal/sites/site_clear');
  const knowledge = page.locator('[data-portal-site="site-knowledge"]');
  await expect(knowledge.getByText('知识库可用', { exact: true })).toBeVisible();
  await expect(knowledge.locator('[data-portal-site="knowledge-guidance"]')).toHaveCount(0);
  const hint = knowledge.locator('[data-portal-site="knowledge-last-updated-help"]');
  await hint.focus();
  const tooltip = page.getByRole('tooltip');
  await expect(tooltip).toContainText('1 次更新未成功');
  await expect(tooltip).toContainText('最近一次更新尝试');
  await page.screenshot({ path: testInfo.outputPath('partial-update-keyboard-help.png') });
  await page.keyboard.press('Escape');
  await expect(tooltip).toHaveCount(0);
  state.verify();
});

for (const scenario of ['unknown-health', 'no-recent-activity'] as const) {
  test(`knowledge state: ${scenario} does not invent healthy searches or a fault`, async ({ page }, testInfo) => {
    await page.addInitScript(() => localStorage.setItem('locale', 'zh-CN'));
    const state = await installKnowledgeStateMocks(page, scenario);
    await page.goto('/portal/sites/site_clear');
    const knowledge = page.locator('[data-portal-site="site-knowledge"]');
    await expect(knowledge.getByText(scenario === 'unknown-health' ? '待确认' : '知识库可用', { exact: true })).toBeVisible();
    await expect(knowledge.locator('[data-portal-site="knowledge-guidance"]')).toHaveCount(0);
    await expect(knowledge.locator('[data-ui="portal-status-badge"]')).not.toHaveClass(/amber|rose/);
    if (scenario === 'unknown-health') await expect(knowledge.locator('[data-portal-site="knowledge-refresh"]')).toBeVisible();
    await page.screenshot({ path: testInfo.outputPath(`${scenario}.png`) });
    state.verify();
  });
}

test('knowledge state: English search failure stays readable on a narrow dark PC window', async ({ page }, testInfo) => {
  await page.addInitScript(() => { localStorage.setItem('locale', 'en'); localStorage.setItem('theme', 'dark'); });
  const state = await installKnowledgeStateMocks(page, 'search-errors');
  await page.setViewportSize({ width: 1056, height: 900 });
  await page.goto('/portal/sites/site_clear');
  const knowledge = page.locator('[data-portal-site="site-knowledge"]');
  await expect(knowledge.getByText('Searches failed', { exact: true })).toBeVisible();
  const guidance = knowledge.locator('[data-portal-site="knowledge-guidance"]');
  await expect(guidance).toContainText('20 search(es) failed');
  await expect(guidance).toContainText('86 indexed pages are retained');
  await expect(guidance.getByRole('link', { name: 'Contact support' })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(true);
  await page.screenshot({ path: testInfo.outputPath('search-errors-en-dark-1056.png') });
  state.verify();
});


test('PC walk follow-up: Agency sees real limits, next period, and no order on selection', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const mocks = await installPortalMocks(page, { agencyPackage: true });
  await page.goto('/portal/billing?action=upgrade&plan=pro');
  const dialog = page.getByRole('dialog');
  const current = dialog.locator('[data-portal-package="current-agency"]');
  await expect(current).toContainText('Agency');
  await expect(current).toContainText('20,000');
  await expect(current).toContainText('12');
  await expect(current).not.toContainText('6,419');
  await expect(dialog.locator('[data-portal-package-select="free"]')).toHaveText(/下期降档|Downgrade next period/i);
  await expect(dialog.locator('[data-portal-package="agency-limit-changes"]')).toContainText('20,000 → 10,000');
  await expect(dialog).toContainText('2099');
  await dialog.getByRole('radio', { name: /Free/i }).click();
  const changes = dialog.locator('[data-portal-package="agency-limit-changes"]');
  await expect(changes).toContainText('20,000 → 300');
  await expect(changes).toContainText('12 → 1');
  const confirm = dialog.getByRole('button', { name: /当前周期结束后切换到 Free|Switch to Free at period end/i });
  await expect(confirm).toBeEnabled();
  expect(mocks.portalStateMutationRequestCount()).toBe(0);
  await page.screenshot({ path: testInfo.outputPath('agency-options-1440.png'), animations: 'disabled' });
  await confirm.scrollIntoViewIfNeeded();
  await page.screenshot({ path: testInfo.outputPath('agency-downgrade-1440.png'), animations: 'disabled' });
});

test('PC walk follow-up: visible usage entry opens single-site details on narrow dark PC', async ({ page }, testInfo) => {
  await page.setViewportSize({ width: 1056, height: 900 });
  await page.addInitScript(() => { localStorage.setItem('theme', 'dark'); localStorage.setItem('locale', 'en'); });
  await installPortalMocks(page, { singleReadySite: true });
  await page.goto('/portal/billing');
  await page.getByRole('button', { name: 'View period usage' }).click();
  const site = page.getByRole('button', { name: /Clear Site.*View details/i });
  await expect(site).toHaveAttribute('aria-haspopup', 'dialog');
  await expect(site).toBeInViewport();
  await page.screenshot({ path: testInfo.outputPath('usage-details-1056-dark.png') });
  await site.focus();
  await page.keyboard.press('Enter');
  await expect(page.locator('[role="dialog"] [data-portal-billing="site-usage-dialog"]')).toBeVisible();
});

test('PC walk follow-up: notification read failure clears stale count but true zero is announced', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('locale', 'en'));
  const mocks = await installPortalMocks(page);
  let rejectInbox = true;
  await page.route(/\/(?:api\/portal|portal\/v1)\/notifications\?/, async route => {
    if (new URL(route.request().url()).searchParams.get('limit') === '1') {
      await fulfillJson(route, { unread_count: 2 });
    } else if (rejectInbox) {
      await fulfillError(route, 'auth.origin_forbidden', 403);
    } else {
      await route.fallback();
    }
  });
  await page.goto('/portal/account');
  const bell = page.locator('[data-portal-nav="notifications"]');
  await expect(bell).toHaveAccessibleName('Notifications, 2 unread');
  await bell.click();
  await expect(page.locator('[data-portal-page-state="error"]')).toContainText('use the full entry link');
  await expect(bell).toHaveAccessibleName('Notifications');
  await expect(bell.locator('[data-portal-notification-badge]')).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Mark all read' })).toBeDisabled();
  rejectInbox = false;
  await page.getByRole('button', { name: 'Retry' }).click();
  await expect(bell).toHaveAccessibleName('Notifications, 0 unread');
  expect(mocks.portalStateMutationRequestCount()).toBe(0);
});

test('PC walk follow-up: order history distinguishes site selection, retry, and verified empty', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('locale', 'en'));
  await installPortalMocks(page, { withoutSelectedContext: true });
  let state: 'site-required' | 'unavailable' | 'empty' = 'site-required';
  await page.route(/\/(?:api\/portal|portal\/v1)\/account\/payment-orders\?/, async route => {
    if (state === 'site-required') await fulfillError(route, 'portal.site_selection_required', 409);
    else if (state === 'unavailable') await fulfillError(route, 'service.entitlements_temporarily_unavailable');
    else await fulfillJson(route, { items: [], counts: { all: 0, pending: 0, paid: 0, closed: 0 }, pagination: { total: 0 } });
  });
  await page.goto('/portal/account');
  const error = page.locator('[data-portal-account="payment-orders-error"]');
  const empty = page.locator('[data-portal-account="payment-orders-empty"]');
  await expect(error).toContainText('Select a site context');
  await expect(error.getByRole('link', { name: 'Open Service' })).toHaveAttribute('href', '/portal');
  await expect(empty).toHaveCount(0);
  state = 'unavailable';
  await error.getByRole('button', { name: 'Retry' }).click();
  await expect(error).toBeVisible();
  await expect(error.getByRole('link')).toHaveCount(0);
  await expect(empty).toHaveCount(0);
  state = 'empty';
  await error.getByRole('button', { name: 'Retry' }).click();
  await expect(empty).toContainText('No payment orders for this account yet.');
});

test('PC walk follow-up: email change blocks known unavailability but permits transient retry', async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem('locale', 'en'));
  await installPortalMocks(page);
  let calls = 0;
  await page.route(/\/(?:api\/portal|portal\/v1)\/account\/email-change\/request$/, async route => {
    calls += 1;
    await fulfillError(route, calls === 1 ? 'portal.email_not_configured' : 'portal.email_delivery_failed', calls === 1 ? 503 : 502);
  });
  await page.goto('/portal/account');
  const trigger = page.getByRole('button', { name: 'Change email' });
  await trigger.click();
  const dialog = page.getByRole('dialog');
  await dialog.getByLabel('New email').fill('only-mock@example.test');
  const send = dialog.getByRole('button', { name: 'Send verification code', exact: true });
  await send.click();
  await expect(dialog.getByRole('alert')).toContainText('Your current sign-in methods are unchanged.');
  await expect(send).toBeDisabled();
  expect(calls).toBe(1);
  await page.keyboard.press('Escape');
  await trigger.click();
  await expect(dialog.getByRole('alert')).toHaveCount(0);
  await send.click();
  await expect(dialog.getByRole('alert')).toBeVisible();
  await expect(send).toBeEnabled();
  expect(calls).toBe(2);
});
