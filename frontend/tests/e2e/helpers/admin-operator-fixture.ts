import { buildRuntimeTelemetryFixture } from './runtime-telemetry-fixture';
import { buildAuditMetadata } from '../../fixtures/admin-audit-metadata';
import { subscriptionFixture, subscriptionQueueFixture } from '../../fixtures/admin-subscriptions';
import { canonicalTier } from '../../fixtures/admin-plan-parameters';
import { ledgerSummaryFixture } from '../../fixtures/admin-account-evidence';
import type { Page, Route } from '@playwright/test';

type AccountFixtureItem = {
  account: {
    account_id: string;
    name: string;
    status: string;
    created_at: string;
    metadata?: Record<string, unknown>;
  };
  member_count: number;
  site_count: number;
  active_subscription_count: number;
  top_plan_id: string;
  package_alias: string;
  plan_kind: string;
  display_package_label: string;
  package_kind: string;
  coverage_state: string;
  primary_subscription_id: string;
  coverage_follow_up_required: boolean;
  nearest_expiry_at: string;
};

export const BASE_URL =
  process.env.NPCINK_CLOUD_FRONTEND_BASE_URL ||
  `http://127.0.0.1:${process.env.NPCINK_CLOUD_FRONTEND_PORT || '3301'}`;
export const LONG_ACCOUNT_ID = 'acct_mvp_enterprise_primary';
export const LONG_PROVIDER_ID = 'mini-vllm-demo-execution-primary';
export const LONG_PLAN_ID = 'pro';
export const LONG_PLAN_VERSION_ID = 'pro_v1';
export const FREE_PLAN_ID = 'free';
export const FREE_PLAN_VERSION_ID = 'free_v1';

export function buildAdminApiEnvelope(data: unknown) {
  return {
    status: 'ok',
    error_code: '',
    message: 'ok',
    data,
    meta: {
      trace_id: 'trace-e2e-admin',
      revision: 'e2e-admin-v1',
    },
  };
}

export function buildAdminApiErrorEnvelope(
  message: string,
  errorCode = 'admin.e2e_request_failed',
  data: unknown = {}
) {
  return {
    status: 'error',
    error_code: errorCode,
    message,
    data,
    meta: {
      trace_id: 'trace-e2e-admin-error',
      revision: 'e2e-admin-v1',
    },
  };
}

async function fulfillJson(route: Route, data: unknown) {
  // Keep synthetic plan fixtures aligned with fields always emitted by the
  // real serializer. Fault-injection routes bypass this normal-fixture helper.
  const pathname = new URL(route.request().url()).pathname;
  if (pathname === '/api/admin/plans' || /^\/api\/admin\/plans\/[^/]+$/.test(pathname)) {
    type Fixture = { tier_templates?: Record<string, unknown>[]; tier_summary?: Record<string, unknown>;
      plan?: Record<string, unknown>; latest_version?: Record<string, unknown>; sales_offer?: unknown; items?: Fixture[] };
    const value = data as Fixture;
    const normalizeSummary = (raw: Record<string, unknown>) => {
      const actual = canonicalTier(String(raw.tier_id));
      const summary = { ...actual, ...raw };
      const shell = (raw.canonical_shell || {}) as Record<string, Record<string, unknown>>;
      summary.budgets_template = { ...actual.budgets_template, ...(raw.budgets_template as object) };
      summary.concurrency_template = { ...actual.concurrency_template, ...(raw.concurrency_template as object) };
      summary.policy_baseline = { ...actual.policy_baseline, ...(raw.policy_baseline as object) };
      summary.canonical_shell = {
        entitlements: { ...actual.canonical_shell.entitlements, ...shell.entitlements },
        budgets: { ...summary.budgets_template, ...shell.budgets },
        concurrency: { ...summary.concurrency_template, ...shell.concurrency },
        policy: { ...actual.canonical_shell.policy, ...shell.policy },
        metadata: { ...actual.canonical_shell.metadata, ...shell.metadata },
      };
      return summary;
    };
    value.tier_templates = value.tier_templates?.map(normalizeSummary);
    for (const item of value.items || [value]) {
      if (!item.plan) continue;
      if (item.tier_summary) item.tier_summary = normalizeSummary(item.tier_summary);
      if (item.latest_version) {
        const version = item.latest_version;
        version.plan_id ??= item.plan.plan_id;
        version.budgets = { max_ai_credits_per_period: item.tier_summary?.monthly_included_points ?? 0,
          max_runs_per_period: 0, max_tokens_per_period: 0, max_cost_cny_per_period: 0, ...(version.budgets as object) };
        version.concurrency = { max_active_runs: 0, ...(version.concurrency as object) };
        const policy = (version.policy || {}) as Record<string, unknown>;
        version.policy = { ...policy, subscription: { grace_period_days: 0, ...(policy.subscription as object) } };
        version.metadata ??= {};
      }
    }
    if (!value.items) value.sales_offer ??= null;
  }
  await route.fulfill({
    status: 200,
    contentType: 'application/json',
    body: JSON.stringify(buildAdminApiEnvelope(data)),
  });
}

export async function installAdminMocks(
  page: Page,
  options: {
    auditEvents?: number;
    auditFailureController?: { enabled: boolean };
    quotaNeedsAttention?: boolean;
    accountSites?: unknown;
    accountSitesController?: { value: unknown };
    subscriptionPeriod?: { status: string; current_period_end_at: string };
    quotaPayload?: unknown;
    quotaPayloadController?: { value: unknown };
    ledgerPayload?: unknown;
    ledgerPayloadController?: { value: unknown };
    sitePayloadController?: { value: unknown };
    allowedEmptyAdminRequests?: readonly string[];
    unhandledAdminRequests?: string[];
  } = {}
) {
  const auditEvents = options.auditEvents ?? 4;
  const quotaNeedsAttention = options.quotaNeedsAttention ?? false;
  const accountSites = options.accountSites;
  const accountSitesController = options.accountSitesController;
  const quotaPayload = options.quotaPayload;
  const quotaPayloadController = options.quotaPayloadController;
  const ledgerPayload = options.ledgerPayload;
  const ledgerPayloadController = options.ledgerPayloadController;
  const sitePayloadController = options.sitePayloadController;
  let primaryAccountSubscription = {
    subscription_id: 'sub_mvp',
    status: 'past_due',
    plan_id: 'pro',
    plan_version_id: 'pro_v1',
    plan_kind: 'tier_paid',
    package_alias: 'Pro',
    package_kind: 'tier_package',
    coverage_state: 'uncovered',
    display_package_label: 'Pro',
    current_period_start: '2026-04-01T00:00:00Z',
    current_period_end: '2026-04-12T00:00:00Z',
    ...options.subscriptionPeriod,
  };
  let primaryAccountCoverageFollowUp = true;
  let primaryIdentityDisabled = false;
  const secondaryIdentities = new Map([
    ['acct_free_primary', 'free-owner@example.com'],
    ['acct_uncovered', 'uncovered-owner@example.com'],
  ]);
  let accountItems: AccountFixtureItem[] = [
    {
      account: {
        account_id: LONG_ACCOUNT_ID,
        name: 'MVP Account',
        status: 'active',
        metadata: {
          operator_display_name: 'Npcink AI Demo',
          operator_note: 'Pilot customer. Confirm package before public release.',
        },
        created_at: '2026-02-01T00:00:00Z',
      },
      member_count: 1,
      site_count: 1,
      active_subscription_count: 1,
      top_plan_id: 'pro',
      package_alias: 'Pro',
      plan_kind: 'tier_paid',
      display_package_label: 'Pro',
      package_kind: 'tier_package',
      coverage_state: 'uncovered',
      primary_subscription_id: 'sub_mvp',
      coverage_follow_up_required: true,
      nearest_expiry_at: '2026-04-12T00:00:00Z',
    },
    {
      account: {
        account_id: 'acct_free_primary',
        name: 'Free Account',
        status: 'active',
        created_at: '2026-03-01T00:00:00Z',
      },
      member_count: 1,
      site_count: 1,
      active_subscription_count: 1,
      top_plan_id: FREE_PLAN_ID,
      package_alias: 'Free',
      plan_kind: 'default_free',
      display_package_label: 'Free',
      package_kind: 'formal_free',
      coverage_state: 'covered',
      primary_subscription_id: 'sub_free_primary',
      coverage_follow_up_required: false,
      nearest_expiry_at: '2026-05-01T00:00:00Z',
    },
    {
      account: {
        account_id: 'acct_uncovered',
        name: 'Uncovered Account',
        status: 'active',
        created_at: '2026-03-05T00:00:00Z',
      },
      member_count: 1,
      site_count: 1,
      active_subscription_count: 0,
      top_plan_id: '',
      package_alias: '',
      plan_kind: '',
      display_package_label: 'Uncovered',
      package_kind: 'uncovered',
      coverage_state: 'uncovered',
      primary_subscription_id: '',
      coverage_follow_up_required: true,
      nearest_expiry_at: '',
    },
  ];
  await page.context().addCookies([
    {
      name: 'npcink_admin_session_token',
      value: 'e2e-admin-session',
      url: BASE_URL,
    },
  ]);

  await page.route('**/admin/session', async (route) => {
    await fulfillJson(route, {
      principal_id: 'platform:operator-e2e',
      identity_type: 'platform_admin',
      role: 'platform_admin',
      capabilities: { can_manage_accounts: true },
    });
  });

  await page.route('**/api/admin/**', async (route) => {
    const url = new URL(route.request().url());
    const { pathname, searchParams } = url;

    if (pathname === '/api/admin/customer-notifications' && route.request().method() === 'GET') {
      await fulfillJson(route, { items: [], total_count: 0, limit: 20, offset: Number(searchParams.get('offset') || 0) });
      return;
    }

    if (pathname === `/api/admin/accounts/${LONG_ACCOUNT_ID}/subscription` && route.request().method() === 'POST') {
      const payload = route.request().postDataJSON() as Record<string, unknown>;
      const nextPlanId = String(payload.plan_id || primaryAccountSubscription.plan_id);
      const nextPackageAlias = nextPlanId === FREE_PLAN_ID ? 'Free' : 'Pro';
      const nextPlanKind = nextPlanId === FREE_PLAN_ID ? 'default_free' : 'tier_paid';
      const nextPackageKind = nextPlanId === FREE_PLAN_ID ? 'formal_free' : 'tier_package';
      primaryAccountSubscription = {
        ...primaryAccountSubscription,
        subscription_id: String(payload.subscription_id || primaryAccountSubscription.subscription_id),
        plan_id: nextPlanId,
        plan_version_id: String(payload.plan_version_id || primaryAccountSubscription.plan_version_id),
        status: String(payload.status || 'active'),
        plan_kind: nextPlanKind,
        package_alias: nextPackageAlias,
        package_kind: nextPackageKind,
        coverage_state: 'covered',
        display_package_label: nextPackageAlias,
        current_period_start: String(payload.current_period_start_at || primaryAccountSubscription.current_period_start),
        current_period_end: String(payload.current_period_end_at || primaryAccountSubscription.current_period_end),
      };
      primaryAccountCoverageFollowUp = false;
      accountItems = accountItems.map((item) =>
        item.account.account_id === LONG_ACCOUNT_ID
          ? {
              ...item,
              top_plan_id: primaryAccountSubscription.plan_id,
              package_alias: primaryAccountSubscription.package_alias,
              plan_kind: primaryAccountSubscription.plan_kind,
              display_package_label: primaryAccountSubscription.display_package_label,
              package_kind: primaryAccountSubscription.package_kind,
              coverage_state: 'covered',
              primary_subscription_id: primaryAccountSubscription.subscription_id,
              coverage_follow_up_required: false,
            }
          : item
      );
      await fulfillJson(route, {
        account_id: LONG_ACCOUNT_ID,
        subscription_id: primaryAccountSubscription.subscription_id,
        plan_id: primaryAccountSubscription.plan_id,
        plan_version_id: primaryAccountSubscription.plan_version_id,
        status: primaryAccountSubscription.status,
        receipt: {
          event_kind: 'account.subscription.change',
          scope_kind: 'account',
          scope_id: LONG_ACCOUNT_ID,
          outcome: 'succeeded',
          effective_summary: `Customer package changed to ${nextPackageAlias}.`,
        },
      });
      return;
    }

    if (
      pathname === `/api/admin/accounts/${LONG_ACCOUNT_ID}/credit-ledger/adjustments` &&
      route.request().method() === 'POST'
    ) {
      const payload = route.request().postDataJSON() as Record<string, unknown>;
      await fulfillJson(route, {
        account_id: LONG_ACCOUNT_ID,
        entry: {
          event_type: String(payload.event_type || 'grant'),
          ledger_entry_id: 'cle_adjustment_fixture',
          account_id: LONG_ACCOUNT_ID,
          source_type: 'operator_credit_adjustment',
          source_id: `account_credit_adjustment:${LONG_ACCOUNT_ID}:${route.request().headers()['idempotency-key']}`,
          ai_credit_delta: Number(payload.ai_credit_delta || 0),
          metadata: { reason: String(payload.reason || ''), note: String(payload.note || '') },
        },
        receipt: {
          event_kind: 'account.credit.adjustment',
          scope_kind: 'account',
          scope_id: LONG_ACCOUNT_ID,
          outcome: 'succeeded',
          effective_summary: `Credit adjustment ${Number(payload.credit_delta || 0)} recorded.`,
        },
      });
      return;
    }

    if (pathname === '/api/admin/subscriptions/sub_mvp/topup' && route.request().method() === 'POST') {
      const payload = route.request().postDataJSON() as Record<string, unknown>;
      await fulfillJson(route, {
        subscription: primaryAccountSubscription,
        topup: {
          topup_id: 'topup_e2e_small',
          pack_id: 'pack_small',
          runs_increment: Number(payload.runs_increment || 0),
          tokens_increment: Number(payload.tokens_increment || 0),
          cost_cny_increment: Number(payload.cost_cny_increment || 0),
          reason: String(payload.reason || ''),
        },
        topup_summary: {
          current_period_count: 1,
          current_period_totals: {
            runs: Number(payload.runs_increment || 0),
            tokens: Number(payload.tokens_increment || 0),
            cost_cny: Number(payload.cost_cny_increment || 0),
          },
        },
      });
      return;
    }

    if (pathname === `/api/admin/accounts/${LONG_ACCOUNT_ID}/subscription/suspend`) {
      primaryAccountSubscription = {
        ...primaryAccountSubscription,
        status: 'suspended',
        coverage_state: 'uncovered',
      };
      primaryAccountCoverageFollowUp = true;
      await fulfillJson(route, {
        account_id: LONG_ACCOUNT_ID,
        subscription_id: primaryAccountSubscription.subscription_id,
        status: 'suspended',
      });
      return;
    }

    if (pathname === `/api/admin/accounts/${LONG_ACCOUNT_ID}/subscription/cancel`) {
      primaryAccountSubscription = {
        ...primaryAccountSubscription,
        status: 'canceled',
        coverage_state: 'uncovered',
      };
      primaryAccountCoverageFollowUp = true;
      await fulfillJson(route, {
        account_id: LONG_ACCOUNT_ID,
        subscription_id: primaryAccountSubscription.subscription_id,
        status: 'canceled',
      });
      return;
    }

    if (pathname === '/api/admin/audit-events/summary') {
      await fulfillJson(route, {
        generated_at: '2026-04-08T10:00:00Z',
        totals: {
          events: auditEvents,
          succeeded: auditEvents > 0 ? 3 : 0,
          error: auditEvents > 0 ? 1 : 0,
        },
        groups: auditEvents > 0 ? [
          {
            event_kind: searchParams.get('site_id') ? 'subscription.bind' : 'provider_connection.sync',
            outcome: 'succeeded',
            count: 2,
            first_seen_at: '2026-04-08T08:30:00Z',
            last_seen_at: '2026-04-08T09:45:00Z',
          },
          {
            event_kind: 'provider_connection.sync',
            outcome: 'error',
            count: 1,
            first_seen_at: '2026-04-08T07:15:00Z',
            last_seen_at: '2026-04-08T07:15:00Z',
          },
        ] : [],
      });
      return;
    }

    if (pathname === '/api/admin/audit-events') {
      if (options.auditFailureController?.enabled) {
        await route.fulfill({
          status: 503,
          contentType: 'application/json',
          body: JSON.stringify(buildAdminApiErrorEnvelope('initial audit evidence failure')),
        });
        return;
      }
      const auditItems = [
        {
          key_id: '', plan_id: '', plan_version_id: '',
          event_id: 101,
          account_id: LONG_ACCOUNT_ID,
          site_id: 'site_mvp',
          subscription_id: 'sub_mvp',
          scope_kind: 'subscription',
          scope_id: 'sub_mvp',
          event_kind: 'subscription.bind',
          outcome: 'succeeded',
          actor_kind: 'platform_admin',
          actor_ref: 'operator',
          method: 'POST',
          path: '/internal/service/admin/subscriptions/sub_mvp/bind',
          trace_id: 'trace-audit-101',
          idempotency_key: 'audit-bind-101',
          created_at: '2026-04-08T09:45:00Z',
        },
        {
          key_id: '', plan_id: '', plan_version_id: '',
          event_id: 102,
          account_id: LONG_ACCOUNT_ID,
          site_id: 'site_mvp',
          subscription_id: 'sub_mvp',
          scope_kind: 'subscription',
          scope_id: 'sub_mvp',
          event_kind: 'subscription.billing_snapshot.rebuild',
          outcome: 'error',
          actor_kind: 'system',
          actor_ref: '',
          method: 'POST',
          path: '/internal/service/admin/subscriptions/sub_mvp/billing-snapshots/rebuild',
          trace_id: 'trace-audit-102',
          idempotency_key: 'audit-rebuild-102',
          created_at: '2026-04-08T07:15:00Z',
        },
      ];
      const eventId = Number(searchParams.get('event_id') || 0);
      const idempotencyKey = searchParams.get('idempotency_key') || '';
      const actorRef = searchParams.get('actor_ref') || '';
      const createdFrom = searchParams.get('created_from') || '';
      const createdTo = searchParams.get('created_to') || '';
      const filteredItems = auditItems.filter((item) => (
        (!eventId || item.event_id === eventId)
        && (!idempotencyKey || item.idempotency_key === idempotencyKey)
        && (!actorRef || item.actor_ref === actorRef)
        && (!createdFrom || item.created_at >= createdFrom)
        && (!createdTo || item.created_at <= createdTo)
      ));
      const limit = Number(searchParams.get('limit') || 50);
      const offset = Number(searchParams.get('offset') || 0);
      const items = filteredItems.slice(offset, offset + limit);
      const nextOffset = offset + items.length;
      const lastOffset = filteredItems.length > 0
        ? Math.floor((filteredItems.length - 1) / limit) * limit
        : 0;
      await fulfillJson(route, {
        ...buildAuditMetadata(searchParams),
        total: filteredItems.length,
        items,
        generated_at: '2026-04-08T10:00:00Z',
        diagnostics: {
          returned_count: items.length,
          query_duration_ms: 4.25,
        },
        pagination: {
          limit,
          offset,
          total: filteredItems.length,
          has_more: nextOffset < filteredItems.length,
          next_offset: nextOffset < filteredItems.length ? nextOffset : null,
          last_offset: lastOffset,
          is_out_of_range: offset > 0 && offset >= filteredItems.length,
        },
      });
      return;
    }

    if (pathname === '/api/admin/economics/usage-by-family' || pathname === '/api/admin/economics/revenue') {
      const month = searchParams.get('month') || '';
      await fulfillJson(route, pathname.endsWith('/usage-by-family')
        ? { month, families: {} }
        : { month, net_revenue_cny: 0, active_paid_accounts: 0, trialing_accounts: 0, subscription_revenue_cny: 0, credit_pack_revenue_cny: 0, refunds_cny: 0, account_counts_scope: 'current_snapshot' });
      return;
    }

    if (pathname === '/api/admin/overview') {
      await fulfillJson(route, {
        generated_at: '2026-04-06T10:00:00Z',
        counts: {
          accounts_total: 1,
          memberships_active: 3,
          sites_total: 1,
          sites_active: 1,
          subscriptions_total: 1,
          subscriptions_active: 1,
          site_keys_active: 1,
        },
        expiring_subscriptions: {
          within_7_days: 1,
          within_30_days: 1,
          items: [
            {
              subscription: {
                subscription_id: 'sub_mvp',
                status: 'past_due',
                current_period_end_at: '2026-04-12T00:00:00Z',
              },
              account: { account_id: LONG_ACCOUNT_ID },
              site: { site_id: 'site_mvp' },
              expiry: { current_period_end_at: '2026-04-12T00:00:00Z', days_until_end: 6 },
            },
          ],
        },
        attention_subscriptions: [
          {
            subscription: { subscription_id: 'sub_mvp', status: 'past_due' },
            account: { account_id: LONG_ACCOUNT_ID },
            site: { site_id: 'site_mvp' },
            reason: 'Billing follow-up is active.',
          },
        ],
        runtime_diagnostics: {
          queue: { queued_runs: 2, running_runs: 1 },
          callback: { failed: 0, pending: 1 },
          guard: { recent_events: 1 },
        },
        operational_readiness: {
          status: 'error',
          ok: false,
          generated_at: '2026-04-06T10:00:00Z',
          checks_total: 12,
          checks_failed: 2,
          failed_checks: ['worker.runtime_queue.fresh', 'cadence.provider_health_scan.fresh'],
          failure_scopes: ['workers', 'cadence'],
          href: '/admin/troubleshooting',
        },
        operator_projection: {
          revision: 'admin-overview-operator-projection-v1',
          status: 'error',
          conclusion_code: 'operational_readiness_blocked',
          conclusion_args: {
            checks_failed: 2,
            failure_scopes: ['workers', 'cadence'],
          },
          readiness: {
            status: 'blocked',
            checks_failed: 2,
            failure_scopes: ['workers', 'cadence'],
            href: '/admin/troubleshooting',
          },
          primary_action: {
            kind: 'readiness',
            href: '/admin/troubleshooting',
          },
          follow_up_focus: 'runtime',
          watch_items: [
            {
              code: 'operational_readiness_blocked',
              scope: 'runtime.operational_readiness',
              severity: 'action_needed',
              value: 2,
              detail_code: 'operational_readiness_blocked',
              detail_args: { failure_scopes: ['workers', 'cadence'] },
            },
            {
              code: 'runtime_telemetry',
              scope: 'runtime.telemetry_coverage',
              severity: 'warn',
              value: 1,
              detail_code: 'runtime_telemetry',
              detail_args: { alert_code: 'hosted_model.provider_call_gap' },
            },
          ],
        },
        runtime_operator_explanations: [
          {
            state: 'policy_gated',
            explain_text: 'Recent guard events suggest a policy or throttle gate is already affecting runtime behavior.',
            next_step_kind: 'subscription',
            next_step_ref: 'sub_mvp',
          },
        ],
        recent_usage: {
          window_days: 7,
          totals: { runs: 21, provider_calls: 21, tokens_total: 32000, cost: 18.42 },
        },
        runtime_telemetry: {
          generated_at: '2026-04-08T10:00:00Z',
          filters: { site_id: '', recent_minutes: 1440, limit: 10 },
          totals: {
            runs: 6,
            provider_calls: 5,
            usage_meter_events: 6,
            provider_call_run_coverage_rate: 0.8333,
            metered_run_coverage_rate: 1,
          },
          alert_summary: {
            status: 'warning',
            summary: 'Runtime telemetry has coverage gaps to review before traffic expands.',
            next_action: 'inspect_provider_call_recording_for_hosted_profiles',
            href: '/admin/troubleshooting',
            alert_count: 1,
            alerts: [
              {
                code: 'hosted_model.provider_call_gap',
                severity: 'warning',
                title: 'Provider call coverage gap',
                summary: 'Some runtime runs do not have matching provider call telemetry.',
                count: 1,
                capabilities: ['knowledge'],
                suggested_action: 'inspect_provider_call_recording_for_hosted_profiles',
                href: '/admin/troubleshooting',
              },
            ],
            daily_digest: {
              runs: 6,
              provider_calls: 5,
              meter_events: 6,
              metered_run_coverage_rate: 1,
              provider_call_run_coverage_rate: 0.8333,
              unmetered_run_count: 0,
              runs_without_provider_call_count: 1,
            },
            boundary: {
              surface: 'internal_admin_summary',
              cloud_role: 'hosted_runtime_detail',
              local_control_plane: 'wordpress_plugin',
              direct_wordpress_write: false,
              contains_prompt_or_result_payloads: false,
            },
          },
          boundary: {
            surface: 'internal_operator_diagnostics',
            cloud_role: 'hosted_runtime_detail',
            local_control_plane: 'wordpress_plugin',
            direct_wordpress_write: false,
            contains_prompt_or_result_payloads: false,
          },
        },
        plan_distribution: [{ plan_id: 'pro', count: 1 }],
        recent_audit_summary: { items: [] },
      });
      return;
    }

    if (pathname === '/api/admin/commercial-shadow-pricing/summary') {
      await fulfillJson(route, {
        window: { start_at: '2026-03-01T00:00:00Z', end_at: '2026-03-31T00:00:00Z', window_days: 30 },
        totals: {
          runs: 21,
          provider_calls: 21,
          tokens_total: 32000,
          provider_cost: 18.42,
          shadow_revenue: 29.99,
          margin_delta: 11.57,
        },
        top_abilities: [],
        top_families: [],
        attention_items: [],
      });
      return;
    }

    if (pathname === '/api/admin/editor-assist-quality') {
      await fulfillJson(route, {
        contract_version: 'editor_assist_quality.v2',
        generated_at: '2026-04-08T10:00:00Z',
        filters: {
          task_key: searchParams.get('task_key') || '',
          window_hours: Number(searchParams.get('window_hours') || 24),
        },
        totals: {
          session_total: 65,
          resolved_session_total: 60,
          pending_session_total: 5,
          repeated_session_total: 18,
          exact_saved_session_total: 27,
          unmatched_saved_session_total: 21,
          expired_without_save_session_total: 12,
          repeat_session_rate: 0.2769,
          exact_saved_rate: 0.45,
          unmatched_saved_rate: 0.35,
          expired_without_save_rate: 0.2,
          sample_stage: 'observation',
        },
        trend: [
          [2, 8, 8, 2, 4], [3, 9, 9, 2, 4], [4, 10, 10, 3, 4],
          [5, 7, 7, 2, 3], [6, 11, 11, 3, 5], [7, 10, 10, 3, 5], [8, 10, 5, 3, 2],
        ].map(([day, total, resolved, repeated, exact]) => ({
          label: `2026-04-${String(day).padStart(2, '0')}`,
          start_at: `2026-04-${String(day).padStart(2, '0')}T00:00:00Z`,
          end_at: `2026-04-${String(day + 1).padStart(2, '0')}T00:00:00Z`,
          session_total: total, resolved_session_total: resolved,
          pending_session_total: total - resolved,
          repeated_session_total: repeated, exact_saved_session_total: exact,
          repeat_session_rate: repeated / total, exact_saved_rate: exact / resolved,
        })),
        issue_candidates: [
          {
            code: 'editor_assist.repeat_pressure',
            task_key: 'content_summary',
            sample_size: 65,
            observed_rate: 0.2769,
            confidence: 'medium',
            persistence: 'sustained',
            actionable: false,
            next_action: 'review_quality_trend',
          },
        ],
        read_only: true,
      });
      return;
    }

    if (pathname === '/api/admin/runtime-telemetry/runs') {
      await fulfillJson(route, { items: [], sampled: false, truncated: false });
      return;
    }

    if (pathname === '/api/admin/runtime-telemetry') {
      await fulfillJson(route, buildRuntimeTelemetryFixture({
        generated_at: '2026-04-08T10:00:00Z',
        usage_statistics: {
          runs: 6,
          succeeded: 6,
          failed: 0,
          success_rate: 1,
          avg_latency_ms: 616,
          latency_samples: 6,
          timeline: [
            { day: '2026-04-07', runs: 2, succeeded: 2, failed: 0, success_rate: 1, avg_latency_ms: 640, latency_samples: 2 },
            { day: '2026-04-08', runs: 4, succeeded: 4, failed: 0, success_rate: 1, avg_latency_ms: 604, latency_samples: 4 },
          ],
        },
        filters: {
          site_id: searchParams.get('site_id') || '',
          recent_minutes: Number(searchParams.get('recent_minutes') || 1440),
          limit: Number(searchParams.get('limit') || 25),
        },
        totals: {
          runs: 6,
          provider_calls: 5,
          usage_meter_events: 6,
          provider_call_run_coverage_rate: 0.8333,
          metered_run_coverage_rate: 1,
        },
        capability_groups: [
          {
            group_kind: 'ability_family',
            group_id: 'text',
            runs_total: 4,
            succeeded: 4,
            failed: 0,
            queued: 0,
            running: 0,
            canceled: 0,
            provider_calls: 4,
            provider_errors: 0,
            tokens_in: 3200,
            tokens_out: 1400,
            tokens_total: 4600,
            cost: 0.021,
            meter_events: 4,
            meter_totals: { runs: 4, tokens: 4600, cost: 0.021 },
            avg_latency_ms: 820,
            provider_error_rate: 0,
            provider_call_run_coverage_rate: 1,
            metered_run_coverage_rate: 1,
            profile_ids: ['free-gpt55-general'],
            execution_kinds: ['provider_hosted'],
            provider_ids: ['newapi'],
            model_ids: ['gpt-5.5'],
            data_classifications: ['text'],
          },
          {
            group_kind: 'ability_family',
            group_id: 'knowledge',
            runs_total: 2,
            succeeded: 2,
            failed: 0,
            queued: 0,
            running: 0,
            canceled: 0,
            provider_calls: 1,
            provider_errors: 0,
            tokens_in: 0,
            tokens_out: 0,
            tokens_total: 0,
            cost: 0.004,
            meter_events: 2,
            meter_totals: { runs: 2, embeddings: 1, cost: 0.004 },
            avg_latency_ms: 210,
            provider_error_rate: 0,
            provider_call_run_coverage_rate: 0.5,
            metered_run_coverage_rate: 1,
            profile_ids: ['site-knowledge-embedding'],
            execution_kinds: ['provider_hosted'],
            provider_ids: ['newapi'],
            model_ids: ['text-embedding-gpt-5.5'],
            data_classifications: ['vector'],
          },
        ],
        profile_groups: [
          {
            group_kind: 'profile',
            group_id: 'free-gpt55-general',
            runs_total: 4,
            succeeded: 4,
            failed: 0,
            queued: 0,
            running: 0,
            canceled: 0,
            provider_calls: 4,
            provider_errors: 0,
            tokens_in: 3200,
            tokens_out: 1400,
            tokens_total: 4600,
            cost: 0.021,
            meter_events: 4,
            meter_totals: { runs: 4, tokens: 4600, cost: 0.021 },
            avg_latency_ms: 820,
            provider_error_rate: 0,
            provider_call_run_coverage_rate: 1,
            metered_run_coverage_rate: 1,
            profile_ids: ['free-gpt55-general'],
            execution_kinds: ['provider_hosted'],
            provider_ids: ['newapi'],
            model_ids: ['gpt-5.5'],
            data_classifications: ['text'],
          },
        ],
        execution_kind_groups: [],
        provider_model_groups: [
          {
            group_kind: 'provider_model',
            group_id: 'newapi:gpt-5.5',
            runs_total: 4,
            succeeded: 4,
            failed: 0,
            queued: 0,
            running: 0,
            canceled: 0,
            provider_calls: 4,
            provider_errors: 0,
            tokens_in: 3200,
            tokens_out: 1400,
            tokens_total: 4600,
            cost: 0.021,
            meter_events: 4,
            meter_totals: { runs: 4, tokens: 4600, cost: 0.021 },
            avg_latency_ms: 820,
            provider_error_rate: 0,
            provider_call_run_coverage_rate: 1,
            metered_run_coverage_rate: 1,
            profile_ids: ['free-gpt55-general'],
            execution_kinds: ['provider_hosted'],
            provider_ids: ['newapi'],
            model_ids: ['gpt-5.5'],
            data_classifications: ['text'],
          },
        ],
        governance_gaps: {
          unmetered_capabilities: [],
          missing_provider_call_capabilities: ['knowledge'],
          unmetered_run_count: 0,
          runs_without_provider_call_count: 1,
          review_guidance: 'Inspect capabilities below full metering coverage before enabling new runtime providers at higher traffic.',
        },
        alert_summary: {
          status: 'warning',
          summary: 'Runtime telemetry has coverage gaps to review before traffic expands.',
          next_action: 'inspect_provider_call_recording_for_hosted_profiles',
          href: '/admin/troubleshooting',
          alert_count: 1,
          alerts: [
            {
              code: 'hosted_model.provider_call_gap',
              severity: 'warning',
              title: 'Provider call coverage gap',
              summary: 'Some runtime runs do not have matching provider call telemetry.',
              count: 1,
              capabilities: ['knowledge'],
              suggested_action: 'inspect_provider_call_recording_for_hosted_profiles',
              daily_counts: [
                { day: '2026-04-07', count: 0 },
                { day: '2026-04-08', count: 1 },
              ],
              href: '/admin/troubleshooting',
            },
          ],
          daily_digest: {
            runs: 6,
            provider_calls: 5,
            meter_events: 6,
            metered_run_coverage_rate: 1,
            provider_call_run_coverage_rate: 0.8333,
            unmetered_run_count: 0,
            runs_without_provider_call_count: 1,
          },
          boundary: {
            surface: 'internal_admin_summary',
            cloud_role: 'hosted_runtime_detail',
            local_control_plane: 'wordpress_plugin',
            direct_wordpress_write: false,
            contains_prompt_or_result_payloads: false,
          },
        },
        boundary: {
          surface: 'internal_admin',
          cloud_role: 'hosted_runtime_detail',
          local_control_plane: 'wordpress_plugin',
          direct_wordpress_write: false,
          contains_prompt_or_result_payloads: false,
        },
      }, searchParams));
      return;
    }

    if (pathname === '/api/admin/coverage-work-queue') {
      const items = accountItems.map((item) => {
        const isPrimary = item.account.account_id === LONG_ACCOUNT_ID;
        const hasSubscription = Boolean(item.primary_subscription_id);
        const isUncovered = !hasSubscription && item.coverage_state === 'uncovered' && item.site_count > 0;
        const reasonCode = isUncovered
          ? 'missing_package_coverage'
          : isPrimary
            ? 'subscription_lifecycle_risk'
            : 'service_coverage_aligned';
        const severity = isUncovered || isPrimary ? 'error' : 'ok';
        const subscriptionId = item.primary_subscription_id || '';
        return {
          account: item.account,
          primary_subscription: subscriptionId
            ? {
                subscription_id: subscriptionId,
                status: isPrimary ? primaryAccountSubscription.status : 'active',
                current_period_end_at: item.nearest_expiry_at || '2026-05-01T00:00:00Z',
              }
            : null,
          package: {
            display_package_label: item.display_package_label,
            package_kind: item.package_kind,
            coverage_state: item.coverage_state,
          },
          severity,
          priority: severity === 'error' ? 0 : 90,
          reason_code: reasonCode,
          reason_label:
            reasonCode === 'missing_package_coverage'
              ? 'Customer has sites but no active package coverage.'
              : reasonCode === 'subscription_lifecycle_risk'
                ? 'Subscription status can block service continuity.'
                : 'Package, subscription, site, key, and billing evidence are aligned.',
          recommended_action:
            reasonCode === 'missing_package_coverage'
              ? 'change_customer_package'
              : reasonCode === 'subscription_lifecycle_risk'
                ? 'repair_subscription_lifecycle'
                : 'inspect_when_needed',
          action_label:
            reasonCode === 'missing_package_coverage'
              ? 'Open package actions'
              : reasonCode === 'subscription_lifecycle_risk'
                ? 'Inspect subscription'
                : 'Open customer',
          action_href:
            reasonCode === 'subscription_lifecycle_risk' && subscriptionId
              ? `/admin/subscriptions/${subscriptionId}`
              : `/admin/accounts/${item.account.account_id}${isUncovered ? '#coverage-actions' : ''}`,
          evidence: {
            site_count: item.site_count,
            active_site_count: item.site_count,
            active_key_site_count: isUncovered ? 0 : item.site_count,
            missing_key_site_count: isUncovered ? item.site_count : 0,
            subscription_status: isPrimary ? primaryAccountSubscription.status : subscriptionId ? 'active' : 'missing',
            current_period_end_at: item.nearest_expiry_at || null,
            days_until_end: isPrimary ? 6 : null,
            billing_snapshot_status: {
              status: isUncovered ? 'missing' : 'fresh',
              summary: isUncovered
                ? 'Current-period billing snapshots are still missing for at least one covered site.'
                : 'Current-period billing snapshots are fresh for every covered site.',
              fresh_site_count: isUncovered ? 0 : item.site_count,
              stale_site_count: 0,
              missing_site_count: isUncovered ? item.site_count : 0,
            },
          },
        };
      });
      const status = url.searchParams.get('status') || 'all';
      const reason = url.searchParams.get('reason') || '';
      const queryTerms = (url.searchParams.get('q') || '').trim().toLowerCase().split(/\s+/).filter(Boolean);
      const sort = url.searchParams.get('sort') || 'priority';
      const offset = Math.max(0, Number.parseInt(url.searchParams.get('offset') || '0', 10) || 0);
      const limit = Math.min(
        500,
        Math.max(1, Number.parseInt(url.searchParams.get('limit') || '100', 10) || 100)
      );
      const filteredItems = items.filter((item) => {
        if (status === 'needs_action' && item.severity !== 'error' && item.severity !== 'warning') return false;
        if (!['all', 'needs_action'].includes(status) && item.severity !== status) return false;
        if (reason && item.reason_code !== reason) return false;
        const searchable = [
          item.account.account_id,
          item.account.name,
          item.primary_subscription?.subscription_id,
          item.primary_subscription?.status,
          item.package.display_package_label,
          item.package.package_kind,
          item.reason_code,
          item.reason_label,
        ].join(' ').toLowerCase();
        return queryTerms.every((term) => searchable.includes(term));
      });
      filteredItems.sort((left, right) => {
        if (sort === 'customer') {
          return left.account.name.localeCompare(right.account.name) ||
            left.account.account_id.localeCompare(right.account.account_id);
        }
        if (sort === 'expiry') {
          const leftDays = left.evidence.days_until_end ?? Number.MAX_SAFE_INTEGER;
          const rightDays = right.evidence.days_until_end ?? Number.MAX_SAFE_INTEGER;
          return leftDays - rightDays || left.priority - right.priority ||
            left.account.name.localeCompare(right.account.name);
        }
        return left.priority - right.priority || left.account.name.localeCompare(right.account.name);
      });
      const visibleItems = filteredItems.slice(offset, offset + limit);
      await fulfillJson(route, {
        generated_at: '2026-04-06T10:00:00Z',
        filters: { q: queryTerms.join(' '), status, reason, sort, offset, limit },
        summary: {
          total: items.length,
          visible: visibleItems.length,
          needs_action: items.filter((item) => item.severity === 'error' || item.severity === 'warning').length,
          error: items.filter((item) => item.severity === 'error').length,
          warning: items.filter((item) => item.severity === 'warning').length,
          ok: items.filter((item) => item.severity === 'ok').length,
          inactive: 0,
          reason_counts: items.reduce<Record<string, number>>((counts, item) => {
            counts[item.reason_code] = (counts[item.reason_code] || 0) + 1;
            return counts;
          }, {}),
        },
        total: filteredItems.length,
        hidden_internal_total: 0,
        pagination: {
          offset,
          limit,
          total: filteredItems.length,
          has_more: offset + visibleItems.length < filteredItems.length,
        },
        items: visibleItems,
      });
      return;
    }

    if (pathname === '/api/admin/subscriptions') {
      await fulfillJson(route, subscriptionQueueFixture({
        total: 1,
        items: [
          {
            subscription: {
              subscription_id: 'sub_mvp',
              account_id: LONG_ACCOUNT_ID,
              status: 'past_due',
              plan_id: 'pro',
              plan_version_id: 'pro_v1',
              current_period_start_at: '2026-04-01T00:00:00Z',
              current_period_end_at: '2026-04-12T00:00:00Z',
            },
            account: { account_id: LONG_ACCOUNT_ID, name: 'MVP Account' },
            covered_sites: [{ site_id: 'site_mvp', name: 'MVP Site' }],
            coverage: { site_count: 1, package_alias: 'Pro' },
            latest_billing_snapshots: [{ snapshot_id: 'snap_mvp', totals: { cost: 18.42 } }],
            billing_snapshot_status: {
              status: 'fresh',
              summary: 'Current-period billing snapshots are fresh for every covered site.',
              fresh_site_count: 1,
              stale_site_count: 0,
              missing_site_count: 0,
            },
          },
        ],
      }, new URL(route.request().url()).searchParams));
      return;
    }

    if (pathname === '/api/admin/subscriptions/sub_mvp') {
      await fulfillJson(route, subscriptionFixture({
        subscription: {
          subscription_id: 'sub_mvp',
          account_id: LONG_ACCOUNT_ID,
          status: 'past_due',
          plan_id: 'pro',
          plan_version_id: 'pro_v1',
          current_period_start_at: '2026-04-01T00:00:00Z',
          current_period_end_at: '2026-04-12T00:00:00Z',
        },
        account: { account_id: LONG_ACCOUNT_ID, name: 'MVP Account', status: 'active' },
        covered_sites: [{ site_id: 'site_mvp', name: 'MVP Site', status: 'active' }],
        plan: { plan_id: 'pro', display_name: 'Pro' },
        plan_version: { plan_version_id: 'pro_v1' },
        commercial_policy: { subscription: { grace_period_days: 3 } },
        budget_headroom: {
          base_budget: { runs: 1000, tokens: 500000, cost: 250 },
          current_period_topup_delta: { runs: 35000, tokens: 7000000, cost: 349 },
          effective_budget: { runs: 36000, tokens: 7500000, cost: 599 },
        },
        budget_state: {
          runs: { current_total: 21, limit: 36000 },
          tokens: { current_total: 32000, limit: 7500000 },
          cost: { current_total: 18.42, limit: 599 },
        },
        billing_snapshot_status: {
          status: 'fresh',
          summary: 'Current-period billing snapshots are fresh for every covered site.',
          site_count: 1,
          fresh_site_count: 1,
          stale_site_count: 0,
          missing_site_count: 0,
          next_action: null,
        },
        subscription_grace: { subscription_status: 'past_due', active: true, grace_until_at: '2026-04-15T00:00:00Z' },
        usage_totals: {
          runs: 21,
          tokens: 32000,
          cost_cny: 18.42,
          cost_cny_snapshot_missing_count: 2,
        },
        related_surfaces: {
          site_href: '/admin/sites/site_mvp',
          account_href: `/admin/accounts/${LONG_ACCOUNT_ID}`,
          audit_href: `/api/admin/audit-events?site_id=site_mvp&account_id=${LONG_ACCOUNT_ID}&limit=20`,
        },
        commercial_follow_up: {
          lifecycle_posture: 'Read current status and grace posture first.',
          snapshot_reconciliation_summary: 'Use site detail and filtered audit evidence to confirm whether snapshot posture and impact are aligned.',
          next_operator_follow_up: 'Open site detail for runtime and entitlement impact.',
        },
        topup_summary: {
          count: 2,
          current_period_count: 1,
          latest: {
            applied_at: '2026-04-08T09:30:00Z',
            pack_id: 'pack_medium',
            pack_label: 'Medium pack',
            points_label: '35,000 points equivalent',
            reason: 'workflow_spike_buffer',
          },
          current_period_totals: {
            runs: 35000,
            tokens: 7000000,
            cost: 349,
          },
        },
      }));
      return;
    }

    if (pathname === '/api/admin/subscriptions/sub_mvp/billing-snapshots/rebuild' && route.request().method() === 'POST') {
      await fulfillJson(route, {
        subscription: {
          subscription_id: 'sub_mvp',
          account_id: LONG_ACCOUNT_ID,
          status: 'past_due',
          plan_id: 'pro',
          plan_version_id: 'pro_v1',
          current_period_start_at: '2026-04-01T00:00:00Z',
          current_period_end_at: '2026-04-12T00:00:00Z',
        },
        billing_snapshot_refresh: {
          status: 'refreshed',
          summary: 'Current-period billing snapshots were rebuilt for every covered site.',
          site_count: 1,
          snapshots: [
            {
              snapshot_id: 'snap_mvp_rebuilt',
              site_id: 'site_mvp',
              subscription_id: 'sub_mvp',
              totals: { cost: 18.42 },
            },
          ],
        },
        billing_snapshot_status: {
          status: 'fresh',
          summary: 'Current-period billing snapshots are fresh for every covered site.',
          site_count: 1,
          fresh_site_count: 1,
          stale_site_count: 0,
          missing_site_count: 0,
          next_action: null,
        },
        receipt: {
          event_kind: 'subscription.billing_snapshot.rebuild',
          scope_kind: 'subscription',
          scope_id: 'sub_mvp',
          outcome: 'succeeded',
          effective_summary: 'Billing snapshots for subscription sub_mvp were rebuilt from usage records.',
          audit_filters: {
            event_kind: 'subscription.billing_snapshot.rebuild',
            outcome: 'succeeded',
          },
        },
      });
      return;
    }

    if (pathname === '/api/admin/sites') {
      await fulfillJson(route, {
        total: 1,
        items: [
          {
            site: {
              site_id: 'site_mvp',
              account_id: LONG_ACCOUNT_ID,
              name: 'MVP Site',
              status: 'active',
              created_at: '2026-02-01T00:00:00Z',
            },
            site_keys: [{ site_key_id: 'key_1', status: 'active' }],
            memberships: [
              { member_ref: 'user:admin@example.com', identity_type: 'user', role: 'user', status: 'active' },
            ],
            subscription: {
              subscription_id: 'sub_mvp',
              status: 'past_due',
              plan_id: 'pro',
              current_period_start_at: '2026-04-01T00:00:00Z',
              current_period_end_at: '2026-04-12T00:00:00Z',
            },
            usage_meter: {
              totals: { runs: 21, tokens_total: 32000, cost: 18.42 },
            },
            runtime_diagnostics: {
              queue: { queued_runs: 1, running_runs: 1 },
              callback: { failed: 0, pending: 1 },
            },
          },
        ],
      });
      return;
    }

    if (pathname === '/api/admin/sites/site_mvp') {
      if (sitePayloadController) {
        await fulfillJson(route, sitePayloadController.value);
        return;
      }
      await fulfillJson(route, {
        site: {
          site_id: 'site_mvp',
          account_id: LONG_ACCOUNT_ID,
          name: 'MVP Site',
          status: 'active',
          created_at: '2026-02-01T00:00:00Z',
        },
        memberships: [{ member_ref: 'user:admin@example.com', identity_type: 'user', role: 'user', status: 'active' }],
        subscription: {
          subscription_id: 'sub_mvp',
          status: 'past_due',
          plan_id: 'pro',
          plan_version_id: 'pro_v1',
          current_period_start_at: '2026-04-01T00:00:00Z',
          current_period_end_at: '2026-04-12T00:00:00Z',
        },
        usage_meter: {
          totals: { runs: 21, tokens_total: 32000, cost: 18.42 },
        },
        billing_reconciliation: { site_id: 'site_mvp', in_sync: true, delta_cost: 0 },
        runtime_diagnostics: { queue: { queued_runs: 1, running_runs: 1 }, callback: { failed: 0, pending: 1 } },
        runtime_operator_explanations: [
          {
            state: 'queued',
            explain_text: 'Queued or backlogged runs are accumulating.',
            next_step_kind: 'site',
            next_step_ref: 'site_mvp',
          },
        ],
        related_surfaces: {
          account_href: `/admin/accounts/${LONG_ACCOUNT_ID}`,
          subscription_href: '/admin/subscriptions/sub_mvp',
          audit_href: '/api/admin/audit-events?site_id=site_mvp&limit=20',
        },
        commercial_follow_up: {
          entitlement_summary: 'Use the linked plan and version snapshot as the current commercial entitlement boundary for this site.',
          budget_headroom_summary: 'Budget headroom should be read before widening runtime troubleshooting.',
          runtime_gating_summary: 'Confirm whether subscription state or downgrade policy is constraining this site.',
          next_operator_follow_up: 'Open the current customer subscription when commercial coverage is the blocker.',
        },
        site_keys: [{ site_key_id: 'key_1', status: 'active' }],
      });
      return;
    }

    if (pathname === '/api/admin/support-requests' && route.request().method() === 'GET') {
      await fulfillJson(route, {
        items: [],
        pagination: { total: 0, limit: 10, offset: 0, has_more: false },
        summary: {
          open: 0,
          in_progress: 0,
          critical: 0,
          warning: 0,
          monitor: 0,
          stable: 0,
          waiting_for_operator: 0,
          waiting_for_customer: 0,
          overdue: 0,
        },
      });
      return;
    }

    if (pathname === `/api/admin/accounts/${LONG_ACCOUNT_ID}/operator-profile` && route.request().method() === 'PATCH') {
      const fields = route.request().postDataJSON() as Record<string, string>;
      const item = accountItems.find(item => item.account.account_id === LONG_ACCOUNT_ID)!;
      const metadata = { ...item.account.metadata };
      for (const key of ['operator_display_name', 'operator_note']) {
        if (fields[key]) metadata[key] = fields[key].trim();
        else delete metadata[key];
      }
      item.account.metadata = metadata;
      await fulfillJson(route, item.account);
      return;
    }

    if (pathname === '/api/admin/accounts') {
      if (route.request().method() === 'POST') {
        const payload = route.request().postDataJSON() as Record<string, unknown>;
        const accountId = String(payload.account_id || 'acct_new_customer_free');
        const name = String(payload.name || 'New Customer');
        const metadata = (payload.metadata || {}) as Record<string, unknown>;
        const bindDefaultFree = Boolean(payload.bind_default_free);
        const nextAccountItem = {
            account: {
              account_id: accountId,
              name,
              status: String(payload.status || 'active'),
              metadata,
              created_at: '2026-04-10T00:00:00Z',
            },
            member_count: 0,
            site_count: 0,
            active_subscription_count: bindDefaultFree ? 1 : 0,
            top_plan_id: bindDefaultFree ? FREE_PLAN_ID : '',
            package_alias: bindDefaultFree ? 'Free' : '',
            plan_kind: bindDefaultFree ? 'default_free' : '',
            display_package_label: bindDefaultFree ? 'Free' : 'Uncovered',
            package_kind: bindDefaultFree ? 'formal_free' : 'uncovered',
            coverage_state: bindDefaultFree ? 'covered' : 'uncovered',
            primary_subscription_id: bindDefaultFree ? `sub_${accountId}_free` : '',
            coverage_follow_up_required: false,
            nearest_expiry_at: '',
          };
        accountItems = accountItems.some((item) => item.account.account_id === accountId)
          ? accountItems.map((item) =>
              item.account.account_id === accountId
                ? {
                    ...item,
                    account: {
                      ...item.account,
                      name,
                      status: String(payload.status || item.account.status || 'active'),
                      metadata,
                    },
                  }
                : item
            )
          : [nextAccountItem, ...accountItems];
        await fulfillJson(route, {
          account_id: accountId,
          name,
          status: 'active', metadata,
          creation_operation_id: route.request().headers()['idempotency-key'],
          creation_receipt: { operation_id: route.request().headers()['idempotency-key'], account_id: accountId, audit_event_id: 1 },
          primary_identity: { principal_id: 'principal_created', email: String(payload.primary_email || '').toLowerCase(), status: 'active' },
          membership: { membership_id: 'membership_created', role: 'owner', status: 'active' },
          current_subscription: bindDefaultFree
            ? {
                subscription_id: `sub_${accountId}_free`,
                plan_id: FREE_PLAN_ID,
                plan_version_id: FREE_PLAN_VERSION_ID,
                package_alias: 'Free',
                status: 'active',
              }
            : null,
        });
        return;
      }
      const coverageState = url.searchParams.get('coverage_state');
      const packageKind = url.searchParams.get('package_kind');
      const topPlanId = url.searchParams.get('top_plan_id');
      const filteredItems = accountItems.filter((item) => {
        if (coverageState && item.coverage_state !== coverageState) {
          return false;
        }
        if (packageKind && item.package_kind !== packageKind) {
          return false;
        }
        if (topPlanId && item.top_plan_id !== topPlanId) {
          return false;
        }
        return true;
      });
      await fulfillJson(route, {
        total: filteredItems.length,
        items: filteredItems.map(item => ({
          ...item,
          account: { ...item.account, metadata: item.account.metadata || {} },
          identity_relationship_state: secondaryIdentities.has(item.account.account_id) ? 'healthy' : 'missing',
        })),
      });
      return;
    }

    if (pathname === '/api/admin/members') {
      await fulfillJson(route, {
        summary: {
          total: 3,
          members_needing_coverage_follow_up: 2,
          never_logged_in_members: 1,
          disabled_mapped_members: 1,
        },
        items: [
          {
            member_ref: 'user:admin@example.com',
            email: 'admin@example.com',
            identity_type: 'user',
            status: 'active',
            invite_state: 'accepted',
            role: 'user',
            account_count: 1,
            accessible_site_count: 1,
            sites_needing_follow_up_count: 1,
            last_login_at: '2026-04-07T00:00:00Z',
            has_coverage_follow_up: true,
            never_logged_in: false,
            disabled_mapped: false,
            primary_account_id: LONG_ACCOUNT_ID,
            primary_follow_up_site_id: 'site_mvp',
            single_covered_subscription_id: '',
            accounts: [
              {
                account_id: LONG_ACCOUNT_ID,
                account_name: 'MVP Account',
                site_count: 1,
                covered_site_count: 0,
                sites_needing_follow_up_count: 1,
                highlight_site_id: 'site_mvp',
                highlight_subscription_id: 'sub_mvp',
              },
            ],
          },
          {
            member_ref: 'user:pending@example.com',
            email: 'pending@example.com',
            identity_type: 'user',
            status: 'pending_invite',
            invite_state: 'pending',
            role: 'user',
            account_count: 1,
            accessible_site_count: 1,
            sites_needing_follow_up_count: 1,
            last_login_at: '',
            has_coverage_follow_up: true,
            never_logged_in: true,
            disabled_mapped: true,
            primary_account_id: LONG_ACCOUNT_ID,
            primary_follow_up_site_id: 'site_mvp',
            single_covered_subscription_id: '',
            accounts: [
              {
                account_id: LONG_ACCOUNT_ID,
                account_name: 'MVP Account',
                site_count: 1,
                covered_site_count: 0,
                sites_needing_follow_up_count: 1,
                highlight_site_id: 'site_mvp',
                highlight_subscription_id: '',
              },
            ],
          },
          {
            member_ref: 'user:covered@example.com',
            email: 'covered@example.com',
            identity_type: 'user',
            status: 'active',
            invite_state: 'accepted',
            role: 'user',
            account_count: 1,
            accessible_site_count: 1,
            sites_needing_follow_up_count: 0,
            last_login_at: '2026-04-08T00:00:00Z',
            has_coverage_follow_up: false,
            never_logged_in: false,
            disabled_mapped: false,
            primary_account_id: 'acct_growth',
            primary_follow_up_site_id: '',
            single_covered_subscription_id: 'sub_growth',
            accounts: [
              {
                account_id: 'acct_growth',
                account_name: 'Growth Account',
                site_count: 1,
                covered_site_count: 1,
                sites_needing_follow_up_count: 0,
                highlight_site_id: '',
                highlight_subscription_id: 'sub_growth',
              },
            ],
          },
        ],
      });
      return;
    }

    if (pathname === `/api/admin/accounts/${LONG_ACCOUNT_ID}`) {
      const primaryAccount = accountItems.find((item) => item.account.account_id === LONG_ACCOUNT_ID)?.account;
      await fulfillJson(route, {
        account: {
          account_id: LONG_ACCOUNT_ID,
          name: primaryAccount?.name || 'MVP Account',
          status: primaryAccount?.status || 'active',
          metadata: primaryAccount?.metadata || {},
          created_at: primaryAccount?.created_at || '2026-02-01T00:00:00Z',
        },
        primary_identity: {
          principal_id: 'prn_mvp_owner',
          email: 'admin@example.com',
          status: primaryIdentityDisabled ? 'disabled' : 'active',
          session_version: primaryIdentityDisabled ? 2 : 1,
          last_login_at: '2026-04-08T00:00:00Z',
          created_at: '2026-02-01T00:00:00Z',
          membership_id: 'aum_mvp_owner',
          membership_role: 'owner',
          membership_status: 'active',
          qq_bound: false,
          qq_binding_count: 0,
        },
        identity_relationship_state: 'healthy',
        memberships: [{ member_ref: 'user:admin@example.com', identity_type: 'user', role: 'user', status: 'active' }],
        sites: accountSitesController ? accountSitesController.value : (accountSites === undefined
          ? [{ site_id: 'site_mvp', account_id: LONG_ACCOUNT_ID, name: 'MVP Site', status: 'active' }]
          : accountSites),
        subscriptions: [primaryAccountSubscription],
        trial_readiness: {
          status: primaryAccountCoverageFollowUp ? 'action_required' : 'ready',
          next_action: primaryAccountCoverageFollowUp ? 'apply_package_coverage' : 'invite_trial_site',
          next_action_label: primaryAccountCoverageFollowUp ? 'Apply package coverage' : 'Invite trial site',
          blocking_codes: primaryAccountCoverageFollowUp ? ['package_coverage'] : [],
          summary: {
            site_count: 1,
            active_site_count: 1,
            active_key_site_count: 1,
            sites_without_active_key: [],
            member_count: 1,
            active_member_count: 1,
            active_or_pending_member_count: 1,
            subscription_status: primaryAccountSubscription.status,
            display_package_label: primaryAccountSubscription.display_package_label,
            package_kind: primaryAccountSubscription.package_kind,
            coverage_state: primaryAccountCoverageFollowUp ? 'uncovered' : 'covered',
          },
          checks: [
            { code: 'account_active', label: 'Customer active', ok: true, detail: 'Customer record is active.' },
            { code: 'site_attached', label: 'Site attached', ok: true, detail: '1 site(s) attached.' },
            { code: 'sites_active', label: 'Sites active', ok: true, detail: 'Every attached site is active.' },
            { code: 'active_api_key', label: 'Cloud API key', ok: true, detail: 'Every attached site has an active Cloud API key.' },
            {
              code: 'package_coverage',
              label: 'Package coverage',
              ok: !primaryAccountCoverageFollowUp,
              detail: primaryAccountCoverageFollowUp
                ? 'Apply Free, Pro, or Agency coverage before inviting this customer.'
                : 'Pro coverage is ready.',
            },
            { code: 'portal_admin', label: 'Portal user', ok: true, detail: '1 active or invited portal user(s).' },
          ],
        },
      });
      return;
    }

    if (pathname === `/api/admin/accounts/${LONG_ACCOUNT_ID}/quota-summary`) {
      if (quotaPayloadController || quotaPayload !== undefined) {
        await fulfillJson(route, quotaPayloadController ? quotaPayloadController.value : quotaPayload);
        return;
      }
      await fulfillJson(route, {
        account_id: LONG_ACCOUNT_ID,
        status: 'ok',
        generated_at: '2026-04-08T10:00:00Z',
        ai_credits: {
          key: 'ai_credits',
          used: quotaNeedsAttention ? 1900 : 250,
          limit: 2000,
          remaining: quotaNeedsAttention ? 100 : 1750,
          usage_ratio: quotaNeedsAttention ? 0.95 : 0.125,
          unlimited: false,
          status: quotaNeedsAttention ? 'near_limit' : 'ok',
          unit: 'ai_credits',
          estimated: false,
          source: 'ledger',
        },
        ai_credit_ledger_summary: {
          ...ledgerSummaryFixture(),
          consumed_ai_credits: 250,
          granted_ai_credits: 0,
          net_used_ai_credits: 250,
        },
        resource_limits: [],
        internal_limits: [],
        breakdown: [],
        totals: {},
      });
      return;
    }

    if (pathname === `/api/admin/accounts/${LONG_ACCOUNT_ID}/payment-orders`) {
      await fulfillJson(route, {
        account_id: LONG_ACCOUNT_ID, items: [],
        pagination: { limit: 5, offset: 0, total: 0 },
      });
      return;
    }

    if (pathname === `/api/admin/accounts/${LONG_ACCOUNT_ID}/credit-ledger`) {
      if (ledgerPayloadController || ledgerPayload !== undefined) {
        await fulfillJson(route, ledgerPayloadController ? ledgerPayloadController.value : ledgerPayload);
        return;
      }
      await fulfillJson(route, {
        account_id: LONG_ACCOUNT_ID,
        generated_at: '2026-04-08T10:00:00Z',
        rate_version: 'ai-credit-ledger-v1',
        pagination: {
          limit: 12,
          offset: 0,
          total: 0,
          has_more: false,
        },
        summary: {
          ...ledgerSummaryFixture(),
          total_ai_credits: 250,
          consumed_ai_credits: 250,
          granted_ai_credits: 0,
          net_used_ai_credits: 250,
          entry_count: 0,
          breakdown: [],
        },
        items: [],
      });
      return;
    }

    if (pathname === `/api/admin/accounts/${LONG_ACCOUNT_ID}/member-plan-coverage`) {
      await fulfillJson(route, {
        account: {
          account_id: LONG_ACCOUNT_ID,
          name: 'MVP Account',
          status: 'active',
        },
        summary: {
          member_count: 1,
          covered_member_count: primaryAccountCoverageFollowUp ? 0 : 1,
          sites_needing_follow_up_count: primaryAccountCoverageFollowUp ? 1 : 0,
        },
        members: [
          {
            member_ref: 'user:admin@example.com',
            email: 'admin@example.com',
            identity_type: 'user',
            role: 'user',
            status: 'active',
            covered_site_count: primaryAccountCoverageFollowUp ? 0 : 1,
            sites_needing_follow_up_count: primaryAccountCoverageFollowUp ? 1 : 0,
            accessible_sites: [
              {
                site_id: 'site_mvp',
                site_name: 'MVP Site',
                site_status: 'active',
                plan_id: primaryAccountSubscription.plan_id,
                plan_version_id: primaryAccountSubscription.plan_version_id,
                package_alias: primaryAccountSubscription.package_alias,
                display_package_label: primaryAccountSubscription.display_package_label,
                package_kind: primaryAccountSubscription.package_kind,
                coverage_state: primaryAccountCoverageFollowUp ? 'uncovered' : 'covered',
                covered: !primaryAccountCoverageFollowUp,
                coverage: {
                  covered_by_subscription_id: 'sub_mvp',
                  status: primaryAccountSubscription.status,
                },
              },
            ],
          },
        ],
      });
      return;
    }

    if (pathname === '/api/admin/plans') {
      await fulfillJson(route, {
        tier_templates: [
          {
            tier_id: 'free',
            label: 'Free',
            package_alias: 'Free',
            usage_band: 'Low-volume single-site hosted usage.',
            positioning: 'Baseline package for conservative hosted runs, lighter workflow usage, and operator-managed growth.',
            monthly_included_points: 500,
            site_limit: 1,
            budgets_template: {
              max_runs_per_period: 500,
              max_tokens_per_period: 200000,
              max_cost_cny_per_period: 5,
            },
            concurrency_template: { max_active_runs: 1 },
            max_batch_items: 0,
            automation_enabled: true,
            api_enabled: true,
            openclaw_enabled: true,
            package_operator_note: 'Core capabilities stay available across packages. Free remains the most conservative on points, concurrency, batch headroom, and over-limit handling.',
            policy_baseline: { grace_period_days: 0 },
            canonical_shell: {
              entitlements: {
                ability_families: ['*'],
                channels: ['*'],
                execution_kinds: ['*'],
                execution_tiers: ['cloud'],
                data_classifications: ['*'],
              },
              budgets: {
                max_runs_per_period: 500,
                max_tokens_per_period: 200000,
                max_cost_cny_per_period: 5,
              },
              concurrency: { max_active_runs: 1 },
              policy: { subscription: { grace_period_days: 0 } },
              metadata: {
                tier_id: 'free',
                package_alias: 'Free',
                monthly_included_points: 500,
                site_limit: 1,
                max_batch_items: 0,
                automation_enabled: true,
                api_enabled: true,
                openclaw_enabled: true,
              },
            },
            feature_groups: ['shared_core_surface'],
          },
          {
            tier_id: 'plus',
            label: 'Plus',
            package_alias: 'Plus',
            usage_band: 'Entry paid usage above Free.',
            positioning: 'Entry paid package for small sites that need more hosted headroom.',
            monthly_included_points: 3000,
            site_limit: 3,
            budgets_template: {
              max_runs_per_period: 3000,
              max_tokens_per_period: 600000,
              max_cost_cny_per_period: 15,
            },
            concurrency_template: { max_active_runs: 2 },
            max_batch_items: 15,
            automation_enabled: true,
            api_enabled: true,
            openclaw_enabled: true,
            package_operator_note: 'Plus is the self-serve entry paid package.',
            policy_baseline: { grace_period_days: 3 },
            canonical_shell: {
              entitlements: {
                ability_families: ['*'],
                channels: ['*'],
                execution_kinds: ['*'],
                execution_tiers: ['cloud'],
                data_classifications: ['*'],
              },
              budgets: {
                max_runs_per_period: 3000,
                max_tokens_per_period: 600000,
                max_cost_cny_per_period: 15,
              },
              concurrency: { max_active_runs: 2 },
              policy: { subscription: { grace_period_days: 3 } },
              metadata: {
                tier_id: 'plus',
                package_alias: 'Plus',
                monthly_included_points: 3000,
                site_limit: 3,
                max_batch_items: 15,
                automation_enabled: true,
                api_enabled: true,
                openclaw_enabled: true,
              },
            },
            feature_groups: ['shared_core_surface'],
          },
          {
            tier_id: 'pro',
            label: 'Pro',
            package_alias: 'Pro',
            usage_band: 'Mid-band workflow usage with shared core access.',
            positioning: 'Stable operator-managed package for recurring hosted work with higher headroom.',
            monthly_included_points: 10000,
            site_limit: 5,
            budgets_template: {
              max_runs_per_period: 10000,
              max_tokens_per_period: 2000000,
              max_cost_cny_per_period: 99,
            },
            concurrency_template: { max_active_runs: 2 },
            max_batch_items: 10,
            automation_enabled: true,
            api_enabled: true,
            openclaw_enabled: true,
            package_operator_note: 'Package differences come from points, concurrency, batch limits, and operator headroom.',
            policy_baseline: { grace_period_days: 3, downgrade_policy: 'review_before_downgrade' },
            canonical_shell: {
              entitlements: {
                ability_families: ['*'],
                channels: ['*'],
                execution_kinds: ['*'],
                execution_tiers: ['cloud'],
                data_classifications: ['*'],
              },
              budgets: {
                max_runs_per_period: 10000,
                max_tokens_per_period: 2000000,
                max_cost_cny_per_period: 99,
              },
              concurrency: { max_active_runs: 2 },
              policy: { subscription: { grace_period_days: 3, downgrade_policy: 'review_before_downgrade' } },
              metadata: {
                tier_id: 'pro',
                package_alias: 'Pro',
                monthly_included_points: 10000,
                site_limit: 5,
                max_batch_items: 10,
                automation_enabled: true,
                api_enabled: true,
                openclaw_enabled: true,
              },
            },
            feature_groups: ['shared_core_surface'],
          },
          {
            tier_id: 'agency',
            label: 'Agency',
            package_alias: 'Agency',
            usage_band: 'High-volume multi-site and sustained workflow usage.',
            positioning: 'High-headroom package for multi-site operators, continuous automation, and materially higher hosted workload.',
            monthly_included_points: 50000,
            site_limit: 25,
            budgets_template: {
              max_runs_per_period: 50000,
              max_tokens_per_period: 10000000,
              max_cost_cny_per_period: 499,
            },
            concurrency_template: { max_active_runs: 6 },
            max_batch_items: 100,
            automation_enabled: true,
            api_enabled: true,
            openclaw_enabled: true,
            package_operator_note: 'Core capabilities stay available across packages. Agency provides the highest points budget, concurrency, batch headroom, and policy headroom.',
            policy_baseline: { grace_period_days: 7 },
            canonical_shell: {
              entitlements: {
                ability_families: ['*'],
                channels: ['*'],
                execution_kinds: ['*'],
                execution_tiers: ['cloud'],
                data_classifications: ['*'],
              },
              budgets: {
                max_runs_per_period: 50000,
                max_tokens_per_period: 10000000,
                max_cost_cny_per_period: 499,
              },
              concurrency: { max_active_runs: 6 },
              policy: { subscription: { grace_period_days: 7 } },
              metadata: {
                tier_id: 'agency',
                package_alias: 'Agency',
                monthly_included_points: 50000,
                site_limit: 25,
                max_batch_items: 100,
                automation_enabled: true,
                api_enabled: true,
                openclaw_enabled: true,
              },
            },
            feature_groups: ['shared_core_surface'],
          },
        ],
        items: [
          {
            plan: {
              plan_id: FREE_PLAN_ID,
              name: 'Free',
              status: 'active',
              description: 'Formal production free package.',
              metadata: { source: 'production_default_free_shell_v1', tier_id: 'free', plan_kind: 'default_free' },
              created_at: '2026-04-01T00:00:00Z',
              updated_at: '2026-04-05T00:00:00Z',
            },
            versions: [
              {
                plan_version_id: FREE_PLAN_VERSION_ID,
                version_label: 'Free v1',
                status: 'published',
                currency: 'CNY',
                budgets: {
                  max_ai_credits_per_period: 300,
                  max_runs_per_period: 500,
                  max_tokens_per_period: 200000,
                  max_cost_cny_per_period: 5,
                },
                concurrency: { max_active_runs: 1 },
                metadata: { monthly_included_points: 300, site_limit: 3, max_batch_items: 5 },
                created_at: '2026-04-05T00:00:00Z',
              },
            ],
            latest_version: {
              plan_version_id: FREE_PLAN_VERSION_ID,
              version_label: 'Free v1',
              status: 'published',
              currency: 'CNY',
              budgets: {
                max_ai_credits_per_period: 300,
                max_runs_per_period: 500,
                max_tokens_per_period: 200000,
                max_cost_cny_per_period: 5,
              },
              concurrency: { max_active_runs: 1 },
              metadata: { monthly_included_points: 300, site_limit: 3, max_batch_items: 5 },
              created_at: '2026-04-05T00:00:00Z',
            },
            tier_summary: {
              tier_id: 'free',
              label: 'Free',
              package_alias: 'Free',
              usage_band: 'Low-volume single-site hosted usage.',
              positioning: 'Baseline package for conservative hosted runs, lighter workflow usage, and operator-managed growth.',
              monthly_included_points: 500,
              site_limit: 1,
              budgets_template: {
                max_runs_per_period: 500,
                max_tokens_per_period: 200000,
                max_cost_cny_per_period: 5,
              },
              concurrency_template: { max_active_runs: 1 },
              max_batch_items: 0,
              automation_enabled: true,
              api_enabled: true,
              openclaw_enabled: true,
              package_operator_note: 'Core capabilities stay available across packages. Free remains the most conservative on points, concurrency, batch headroom, and over-limit handling.',
              policy_baseline: { grace_period_days: 0 },
              feature_groups: ['shared_core_surface'],
            },
            published_version_count: 1,
            subscription_counts: { total: 3, active: 3 },
          },
          {
            plan: {
              plan_id: LONG_PLAN_ID,
              name: 'Pro',
              status: 'active',
              description: 'Package metadata for the operator-managed basic tier.',
              metadata: { source: 'canonical_package_shell_v1', tier_id: 'pro' },
              created_at: '2026-04-01T00:00:00Z',
              updated_at: '2026-04-05T00:00:00Z',
            },
            versions: [
              {
                plan_version_id: LONG_PLAN_VERSION_ID,
                version_label: 'Pro v1',
                status: 'published',
                currency: 'CNY',
                budgets: {
                  max_runs_per_period: 10000,
                  max_tokens_per_period: 2000000,
                  max_cost_cny_per_period: 99,
                },
                concurrency: { max_active_runs: 2 },
                created_at: '2026-04-05T00:00:00Z',
              },
            ],
            latest_version: {
              plan_version_id: LONG_PLAN_VERSION_ID,
              version_label: 'Pro v1',
              status: 'published',
              currency: 'CNY',
              budgets: {
                max_runs_per_period: 10000,
                max_tokens_per_period: 2000000,
                max_cost_cny_per_period: 99,
              },
              concurrency: { max_active_runs: 2 },
              created_at: '2026-04-05T00:00:00Z',
            },
            tier_summary: {
              tier_id: 'pro',
              label: 'Pro',
              package_alias: 'Pro',
              usage_band: 'Mid-band workflow usage with shared core access.',
              positioning: 'Stable operator-managed package for recurring hosted work with higher headroom.',
              monthly_included_points: 10000,
              site_limit: 5,
              budgets_template: {
                max_runs_per_period: 10000,
                max_tokens_per_period: 2000000,
                max_cost_cny_per_period: 99,
              },
              concurrency_template: { max_active_runs: 2 },
              max_batch_items: 10,
              automation_enabled: true,
              api_enabled: true,
              openclaw_enabled: true,
              package_operator_note: 'Package differences come from points, concurrency, batch limits, and operator headroom.',
              policy_baseline: { grace_period_days: 3, downgrade_policy: 'review_before_downgrade' },
              feature_groups: ['shared_core_surface'],
            },
            published_version_count: 1,
            subscription_counts: { total: 1, active: 1 },
          },
        ],
        total: 1,
      });
      return;
    }

    if (pathname === `/api/admin/plans/${LONG_PLAN_ID}`) {
      await fulfillJson(route, {
        revision: `plan-v1:${'a'.repeat(64)}`,
        plan: {
          plan_id: LONG_PLAN_ID,
          name: 'Pro',
          status: 'active',
          description: 'Package metadata for the operator-managed basic tier.',
          created_at: '2026-04-01T00:00:00Z',
          updated_at: '2026-04-05T00:00:00Z',
        },
        versions: [
          {
            plan_version_id: LONG_PLAN_VERSION_ID,
            version_label: 'Pro v1',
            status: 'published',
            currency: 'CNY',
            entitlements: { hosted: true },
            budgets: {
              max_runs_per_period: 10000,
              max_tokens_per_period: 2000000,
              max_cost_cny_per_period: 99,
            },
            concurrency: { max_active_runs: 2 },
            policy: { grace_period_days: 3 },
            metadata: { source: 'canonical_package_shell_v1', site_limit: 5 },
            created_at: '2026-04-05T00:00:00Z',
          },
        ],
        latest_version: {
          plan_version_id: LONG_PLAN_VERSION_ID,
          version_label: 'Pro v1',
          status: 'published',
          currency: 'CNY',
          entitlements: { hosted: true },
          budgets: {
            max_runs_per_period: 10000,
            max_tokens_per_period: 2000000,
            max_cost_cny_per_period: 99,
          },
          concurrency: { max_active_runs: 2 },
          policy: { grace_period_days: 3 },
          metadata: { source: 'canonical_package_shell_v1', site_limit: 5 },
          created_at: '2026-04-05T00:00:00Z',
        },
        tier_summary: {
          tier_id: 'pro',
          label: 'Pro',
          package_alias: 'Pro',
          usage_band: 'Mid-band workflow usage with shared core access.',
          positioning: 'Stable operator-managed package for recurring hosted work with higher headroom.',
          monthly_included_points: 10000,
          site_limit: 5,
          budgets_template: {
            max_runs_per_period: 10000,
            max_tokens_per_period: 2000000,
            max_cost_cny_per_period: 99,
          },
          concurrency_template: { max_active_runs: 2 },
          max_batch_items: 10,
          automation_enabled: true,
          api_enabled: true,
          openclaw_enabled: true,
          package_operator_note: 'Package differences come from points, concurrency, batch limits, and operator headroom.',
          policy_baseline: { grace_period_days: 3, downgrade_policy: 'review_before_downgrade' },
          feature_groups: ['shared_core_surface'],
        },
        package_fit_cues: [
          {
            code: 'stable',
            severity: 'ok',
            title: 'Package fit is stable',
            detail: 'Current subscriptions fit the package boundary.',
          },
        ],
        subscriptions: [
          {
            subscription: {
              subscription_id: 'sub_mvp',
              site_id: 'site_mvp',
              account_id: LONG_ACCOUNT_ID,
              status: 'past_due',
              plan_version_id: LONG_PLAN_VERSION_ID,
              current_period_end_at: '2026-04-12T00:00:00Z',
            },
            site: { site_id: 'site_mvp', name: 'MVP Site' },
            account: { account_id: LONG_ACCOUNT_ID, name: 'MVP Account' },
          },
        ],
      });
      return;
    }

    if (pathname === `/api/admin/plans/${FREE_PLAN_ID}`) {
      await fulfillJson(route, {
        revision: `plan-v1:${'b'.repeat(64)}`,
        plan: {
          plan_id: FREE_PLAN_ID,
          name: 'Free',
          status: 'active',
          description: 'Formal production free package.',
          metadata: { source: 'production_default_free_shell_v1', tier_id: 'free', plan_kind: 'default_free' },
          created_at: '2026-04-01T00:00:00Z',
          updated_at: '2026-04-05T00:00:00Z',
        },
        versions: [
          {
            plan_version_id: FREE_PLAN_VERSION_ID,
            version_label: 'Free v1',
            status: 'published',
            currency: 'CNY',
            entitlements: { hosted: true },
            budgets: {
              max_runs_per_period: 500,
              max_tokens_per_period: 200000,
              max_cost_cny_per_period: 5,
            },
            concurrency: { max_active_runs: 1 },
            policy: { grace_period_days: 0 },
            metadata: { source: 'production_default_free_shell_v1', monthly_included_points: 300, site_limit: 3, max_batch_items: 5 },
            created_at: '2026-04-05T00:00:00Z',
          },
        ],
        latest_version: {
          plan_version_id: FREE_PLAN_VERSION_ID,
          version_label: 'Free v1',
          status: 'published',
          currency: 'CNY',
          entitlements: { hosted: true },
          budgets: {
            max_runs_per_period: 500,
            max_tokens_per_period: 200000,
            max_cost_cny_per_period: 5,
          },
          concurrency: { max_active_runs: 1 },
          policy: { grace_period_days: 0 },
          metadata: { source: 'production_default_free_shell_v1', monthly_included_points: 300, site_limit: 3, max_batch_items: 5 },
          created_at: '2026-04-05T00:00:00Z',
        },
        tier_summary: {
          tier_id: 'free',
          label: 'Free',
          package_alias: 'Free',
          usage_band: 'Low-volume single-site hosted usage.',
          positioning: 'Baseline package for conservative hosted runs, lighter workflow usage, and operator-managed growth.',
          monthly_included_points: 500,
          site_limit: 1,
          budgets_template: {
            max_runs_per_period: 500,
            max_tokens_per_period: 200000,
            max_cost_cny_per_period: 5,
          },
          concurrency_template: { max_active_runs: 1 },
          max_batch_items: 0,
          automation_enabled: true,
          api_enabled: true,
          openclaw_enabled: true,
          package_operator_note: 'Free remains the most conservative on points, concurrency, batch headroom, and over-limit handling.',
          policy_baseline: { grace_period_days: 0 },
          feature_groups: ['shared_core_surface'],
        },
        package_fit_cues: [],
        subscriptions: [],
      });
      return;
    }

    if (pathname === `/api/admin/plans/${LONG_PLAN_ID}` && route.request().method() === 'PATCH') {
      await fulfillJson(route, {
        plan_version_id: LONG_PLAN_VERSION_ID,
        version_label: 'Pro v2',
        status: 'published',
        currency: 'CNY',
        created_at: '2026-04-08T00:00:00Z',
        receipt: {
          event_kind: 'plan_version.publish',
          scope_kind: 'plan_version',
          scope_id: LONG_PLAN_VERSION_ID,
          outcome: 'succeeded',
          effective_summary: 'Plan version is now published.',
        },
      });
      return;
    }

    if (pathname === '/api/admin/service-settings' && route.request().method() === 'GET') {
      await fulfillJson(route, { settings: {
        platform_preferences: { setting_id: 'platform_preferences', enabled: true, status: 'ready', config: { timezone: 'Asia/Shanghai' } },
        media_recognition_policy: { setting_id: 'media_recognition_policy', enabled: false, status: 'disabled', config: { window_start: '01:00', window_end: '06:00', daily_limit: 100 } },
      } });
      return;
    }
    if (pathname === '/api/admin/runtime-profiles/capability-probes/summary' && route.request().method() === 'GET') {
      await fulfillJson(route, { window_minutes: 10080, generated_at: '2026-10-07T06:00:00Z', totals: { attempts: 0, verified: 0, failed: 0, success_rate: 0 }, by_capability: [], by_instance: [], recent_failures: [] });
      return;
    }
    if (pathname === '/api/admin/plugin-observability/history' && route.request().method() === 'GET') {
      await fulfillJson(route, { items: [], page: 1, pages: 1, total: 0,
        totals: { events: 0, succeeded: 0, failed: 0 },
        snapshot: { at: '2026-10-07T06:00:00Z', id: 0 } });
      return;
    }
    if (pathname === '/api/admin/plugin-observability' && route.request().method() === 'GET') {
      await fulfillJson(route, {
        generated_at: '2026-10-07T06:00:00Z',
        window: { hours: Number(searchParams.get('window_hours') || 24), start_at: new Date(Date.parse('2026-10-07T06:00:00Z') - Number(searchParams.get('window_hours') || 24) * 3600000).toISOString(), end_at: '2026-10-07T06:00:00Z' },
        totals: { events_total: 0, ok_total: 0, error_total: 0, success_rate: 0, avg_latency_ms: 0, active_site_count: 0, active_plugin_count: 0 },
        health: { status: 'inactive', score: 0, summary: 'No plugin events in this window.', reasons: [] },
        attention: [], timeline: [], sites: [], plugins: [], errors: [], recent_events: [],
      });
      return;
    }
    if (pathname === '/api/admin/ai-resources' && route.request().method() === 'GET') {
      await fulfillJson(route, { surface: 'admin_ai_resources', connections: [], provider_model_health: { default_window_id: 'last_24h', windows: [{ window_id: 'last_24h', label: 'Last 24h', rows: [] }] }, capabilities: [], capability_matrix: [], runtime_resolution: [], feature_model_usage: [], runtime_profiles: [], boundary: { direct_wordpress_write: false, final_writes: 'excluded', secret_exposure: 'masked', not_a_control_plane: true } });
      return;
    }
    if (pathname === '/api/admin/model-references/sync' && route.request().method() === 'POST') {
      await fulfillJson(route, { surface: 'admin_model_reference_sync', source_id: 'models.dev', source_url: 'https://models.dev/api.json', synced_at: '2026-10-07T06:00:00Z', provider_count: 0, model_count: 0, price_unit: 'usd_per_1m_tokens', billing_truth: false, boundary: { owner: 'cloud_hosted_metadata', reference_only: true, billing_truth: false, routing_truth: false, direct_wordpress_write: false, not_a_control_plane: true } });
      return;
    }
    if (pathname === '/api/admin/model-references' && route.request().method() === 'GET') {
      await fulfillJson(route, { items: [], total: 0, source_summary: [] });
      return;
    }
    if (pathname === '/api/admin/portal-users/prn_mvp_owner/audit' && route.request().method() === 'GET') {
      const items = [
        ...(primaryIdentityDisabled ? [{ event_id: 2, event_kind: 'portal_user.disable', outcome: 'success', created_at: '2026-04-08T01:00:00Z' }] : []),
        { event_id: 1, event_kind: 'portal_user.register', outcome: 'success', created_at: '2026-04-08T00:00:00Z' },
      ];
      await fulfillJson(route, {
        summary: { events: items.length, registration_events: 1, disable_events: primaryIdentityDisabled ? 1 : 0, failed: 0 },
        items,
      });
      return;
    }
    if (pathname === '/api/admin/portal-users/prn_mvp_owner/disable' && route.request().method() === 'POST') {
      primaryIdentityDisabled = true;
      await fulfillJson(route, { receipt: { event_kind: 'portal_user.disable', scope_kind: 'principal', scope_id: 'prn_mvp_owner', outcome: 'succeeded', effective_summary: 'Customer login disabled and sessions revoked.' } });
      return;
    }

    if (route.request().method() === 'GET' && /^\/api\/admin\/accounts\/[^/]+$/.test(pathname)) {
      const knownAccount = accountItems.find(item => item.account.account_id === pathname.split('/').at(-1));
      if (knownAccount) {
        const accountId = knownAccount.account.account_id;
        const email = secondaryIdentities.get(accountId);
        const identity = email ? {
          principal_id: `prn_${accountId}`, email, status: 'active', session_version: 1,
          membership_id: `aum_${accountId}`, membership_role: 'owner', membership_status: 'active',
          qq_bound: false, qq_binding_count: 0,
        } : null;
        await fulfillJson(route, {
          account: { ...knownAccount.account, metadata: knownAccount.account.metadata || {} }, primary_identity: identity,
          identity_relationship_state: identity ? 'healthy' : 'missing',
          memberships: identity ? [{ member_ref: `user:${email}`, identity_type: 'user', role: 'user', status: 'active' }] : [],
          sites: [], subscriptions: [],
          trial_readiness: { status: 'action_required', next_action: 'apply_package_coverage', blocking_codes: ['package_coverage'] },
        });
        return;
      }
    }

    const requestKey = `${route.request().method()} ${pathname}${url.search}`;
    if (options.allowedEmptyAdminRequests?.includes(requestKey)) {
      await fulfillJson(route, {});
      return;
    }

    options.unhandledAdminRequests?.push(requestKey);
    await route.fulfill({
      status: 501,
      contentType: 'application/json',
      body: JSON.stringify(buildAdminApiErrorEnvelope('Unhandled Admin acceptance request', 'admin.e2e_unhandled_request')),
    });
    if (!options.unhandledAdminRequests) throw new Error(`Unhandled Admin fixture request: ${requestKey}`);
  });
}
