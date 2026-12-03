/**
 * Npcink AI Cloud Portal API Client
 *
 * 对接后端 Portal API (/portal/v1/*)
 * 支持邮箱验证码认证、Session 管理与 Portal 工作区能力
 */

import { ApiClient, type ApiEnvelope, type ApiMethod } from './api-client';
import { getPortalApiBaseUrl } from './env';
import { ApiError } from './errors';
import { generateIdempotencyKey } from './idempotency';
import {
  classifyPortalWriteFailure,
  PortalWriteNotDispatchedError,
  PortalWriteOutcomeError,
} from './portal-write-outcome';
import {
  buildPortalSecondFactorSubmission,
  PORTAL_SECOND_FACTOR_STATUS_PATH,
  PORTAL_SECOND_FACTOR_VERIFY_PATH,
  type PortalAuthResult,
  type PortalSecondFactorRequired,
  type PortalSecondFactorSubmission,
} from './portal-auth-wire';

// ============================================
// 类型定义
// ============================================

export const PORTAL_NOTIFICATIONS_UPDATED = 'portal-notifications-updated';

export function publishPortalNotificationCount(unreadCount: number | null): void {
  window.dispatchEvent(new CustomEvent(PORTAL_NOTIFICATIONS_UPDATED, { detail: unreadCount }));
}

export interface PortalNotification {
  notification_id: string;
  account_id: string;
  event_type: string;
  title: string;
  body: string | null;
  link_href: string | null;
  is_read: boolean;
  created_at: string;
  read_at: string | null;
}

export interface PortalNotificationInbox {
  items: PortalNotification[];
  total_count: number;
  unread_count: number;
  limit: number;
  offset: number;
  unread_only: boolean;
  fetched_at: string;
}

export interface PortalOwnSession {
  session_id: string;
  is_current: boolean;
  created_at: string;
  expires_at: string;
  auth_method: 'email_code' | 'registration' | 'qq';
  client_hint: string | null;
}

export interface PortalOwnSessionPage {
  items: PortalOwnSession[];
  pagination: { limit: number; offset: number; total: number };
}

function sessionProjectionError(): ApiError {
  return new ApiError({ statusCode: 502, errorCode: 'client.invalid_session_projection', message: 'Session management unavailable' });
}

function isSessionTimestamp(value: unknown): value is string {
  return typeof value === 'string' && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?Z$/.test(value)
    && Number.isFinite(Date.parse(value));
}

function parseOwnSessionPage(raw: unknown, limit: number, offset: number): PortalOwnSessionPage {
  if (!raw || typeof raw !== 'object') throw sessionProjectionError();
  const page = raw as PortalOwnSessionPage;
  const pagination = page.pagination;
  if (!pagination || pagination.limit !== limit || pagination.offset !== offset
    || !Number.isSafeInteger(pagination.total) || pagination.total < 0
    || !Array.isArray(page.items) || page.items.length > limit
    || page.items.length !== Math.min(limit, Math.max(0, pagination.total - offset))) throw sessionProjectionError();
  const ids = new Set<string>();
  const items = page.items.map((item) => {
    if (!item || typeof item.session_id !== 'string' || !item.session_id.trim() || item.session_id.length > 64
      || ids.has(item.session_id) || typeof item.is_current !== 'boolean'
      || !['email_code', 'registration', 'qq'].includes(item.auth_method)
      || !isSessionTimestamp(item.created_at)
      || !isSessionTimestamp(item.expires_at)
      || Date.parse(item.expires_at) <= Date.parse(item.created_at)
      || !(item.client_hint === null || (typeof item.client_hint === 'string'
        && item.client_hint.trim().length > 0 && item.client_hint.length <= 120))) throw sessionProjectionError();
    ids.add(item.session_id);
    // Return only the public projection, never arbitrary response fields.
    return { session_id: item.session_id, is_current: item.is_current, created_at: item.created_at,
      expires_at: item.expires_at, auth_method: item.auth_method, client_hint: item.client_hint };
  });
  if (items.filter((item) => item.is_current).length > 1) throw sessionProjectionError();
  return { items, pagination: { limit, offset, total: pagination.total } };
}

export interface PortalSession {
  email: string;
  sites: Site[];
  selected_context: PortalSelectedContext | null;
  auth_mode: string;
  session: {
    state: 'active';
    transport: string;
    issued_at: string;
    expires_at: string;
    revocable: boolean;
  };
}

export type PortalAuthenticationResult = PortalAuthResult<PortalSession>;
export type { PortalSecondFactorRequired, PortalSecondFactorSubmission } from './portal-auth-wire';

export interface PortalSelectedContext {
  site: Site;
  allowed_actions: string[];
  current_subscription: PortalCurrentSubscription | null;
}

export interface PortalCurrentSubscription {
  subscription_id: string;
  plan_id: string;
  plan_version_id: string;
  status: string;
  tier_id: string;
  plan_kind: string;
  package_kind: string;
  package_alias: string;
  display_package_label: string;
  coverage_state: string;
  current_period_start_at: string;
  current_period_end_at: string;
  scheduled_plan_id: string;
  scheduled_plan_version_id: string;
  scheduled_change_at: string;
}

export interface Site {
  site_id: string;
  name: string;
  site_url: string;
  platform_kind: string;
  status: string;
  allowed_actions?: string[];
  capacity_scope?: string;
  capacity?: PortalSiteCapacity;
  ownership_released_at?: string;
  relink_cooldown_until?: string;
}

export interface PortalCustomerJourneyEvent {
  event_id: string;
  anonymous_session_id: string;
  surface: 'portal';
  journey: 'login' | 'site_connect' | 'support';
  step: 'started' | 'succeeded' | 'failed' | 'abandoned' | 'retried' | 'closed';
  occurred_at: string;
  browser_family?: 'chromium' | 'firefox' | 'safari' | 'other';
  viewport_class?: 'desktop' | 'mobile';
  duration_ms?: number;
  error_category?: 'auth' | 'network' | 'validation' | 'storage' | 'security' | 'unknown';
  error_code?: string;
}

export interface PortalCustomerJourneyIngestResult {
  contract_version: 'customer_journey_event.v1';
  accepted_count: number;
  stored_count: number;
  duplicate_count: number;
  content_storage: 'omitted_metadata_only';
  received_at: string;
}

export interface PortalSiteCapacity {
  active_count: number;
  active_limit: number;
  active_remaining: number;
  bound_count: number;
  bound_limit: number;
  bound_remaining: number;
}

export interface PortalSiteLifecycleResult {
  site: Site;
  capacity: PortalSiteCapacity;
  transition: {
    previous_status: string;
    deactivated_site_ids: string[];
  };
}

export interface PortalSiteProfileResult {
  site: Site;
}

export interface PortalSiteDetail extends Site {
  created_at: string;
}

export interface PortalSiteRelinkPolicy {
  enabled: boolean;
  cooldown_days: number;
  same_account_reconnect_allowed: boolean;
}

export interface PortalSiteRemovalResult {
  site: Site;
  revoked_key_ids: string[];
  relink_policy: PortalSiteRelinkPolicy & {
    relink_available_at: string;
  };
}

export interface PortalLoginCodeRequest {
  email: string;
  locale?: 'en' | 'zh-CN';
}

export interface PortalVerificationCodeResponse {
  email: string;
  delivery: 'email' | 'development_code';
  expires_in_seconds: number;
  resend_cooldown_seconds: number;
  code: string;
}

export interface PortalLoginCodeVerifyRequest {
  email: string;
  code: string;
  remember_me?: boolean;
}

export interface PortalEmailChangeCodeRequest {
  new_email: string;
  locale?: 'en' | 'zh-CN';
}

export interface PortalEmailChangeVerifyRequest {
  new_email: string;
  code: string;
}

export interface PortalEmailChangeCodeResponse {
  old_email: string;
  new_email: string;
  delivery: 'email' | 'development_code';
  expires_in_seconds: number;
  code: string;
}

export interface PortalEmailChangeResult extends PortalSession {
  old_email: string;
  new_email: string;
}

export interface PortalRegistrationCodeRequest {
  email: string;
  locale?: 'en' | 'zh-CN';
}

export interface PortalRegistrationCodeResponse extends PortalVerificationCodeResponse {
  site?: {
    site_id: string;
    site_name: string;
    site_url: string;
    platform_kind: 'wordpress';
  };
}

export interface PortalRegistrationVerifyRequest {
  email: string;
  code: string;
}

export interface PortalIdentityProviderBinding {
  binding_id: string;
  provider: string;
  status: string;
  has_unionid: boolean;
  display_name?: string;
  last_login_at: string;
}

export interface PortalIdentityProviderStatus {
  provider: string;
  display_name: string;
  configured: boolean;
  bound: boolean;
  binding?: PortalIdentityProviderBinding | null;
  bind_start_path?: string;
}

export interface PortalIdentityProvidersResponse {
  providers: PortalIdentityProviderStatus[];
}

export interface PortalQqStartResponse {
  provider: 'qq';
  authorization_url: string;
  state: string;
  expires_in_seconds: number;
  return_to: string;
  intent?: 'login' | 'bind';
}

export interface CreateAddonConnectionRequest {
  account_id: string;
  site_name?: string;
  site_url: string;
  return_url: string;
  state: string;
  activate?: boolean;
  replace_site_ids?: string[];
}

export interface AddonActivationPreview {
  site_id: string;
  site_status: string;
  required_release_count: number;
  replacement_sites: Array<{ site_id: string; name: string; site_url: string }>;
}

export interface PortalAddonConnectionAccount {
  account_id: string;
  name: string;
  site_count: number;
  /** True only for the account that owns the session's selected site. Absent on older APIs. */
  is_current?: boolean;
}

export interface PortalAddonConnectionAccountsPayload {
  items: PortalAddonConnectionAccount[];
}

export interface AddonConnectionResult {
  site_id: string;
  site_url: string;
  platform_kind: 'wordpress';
  site_created: boolean;
  activation_state: 'pending_exchange';
  redirect_url: string;
  return_url: string;
  expires_at: string;
  expires_in_seconds: number;
}

export interface PortalAccountEntitlements {
  current_subscription?: PortalCurrentSubscription | null;
  period_start_at: string;
  period_end_at: string;
  usage_totals: {
    runs?: number;
    requests?: number;
    provider_calls?: number;
    tokens?: number;
    tokens_total?: number;
    cost?: number;
  };
  subscription_grace: {
    active?: boolean;
    subscription_status?: string;
    grace_period_days?: number;
    grace_until_at?: string;
    runtime_policy_overrides?: Record<string, unknown>;
  };
  budget_state: Record<
    string,
    {
      current_total?: number;
      limit?: number;
      grace_requests?: number;
      used_grace_requests?: number;
      remaining_grace_requests?: number;
      downgrade_policy?: Record<string, unknown>;
      over_limit?: boolean;
    }
  >;
  quota_summary?: {
    status?: string;
    generated_at?: string;
    period_start_at?: string;
    period_end_at?: string;
    ai_credits?: {
      key?: string;
      used?: number;
      limit?: number;
      remaining?: number;
      unlimited?: boolean;
      usage_ratio?: number;
      status?: string;
      unit?: string;
      estimated?: boolean;
      rate_version?: string;
      source?: string;
      package_limit?: number;
      package_remaining?: number;
      paid_remaining?: number;
      paid_grant_count?: number;
      paid_next_expires_at?: string;
      total_remaining?: number;
    };
    ai_credit_ledger_summary?: {
      consumed_ai_credits?: number;
      granted_ai_credits?: number;
      adjustment_ai_credits?: number;
      refund_ai_credits?: number;
      net_ai_credit_delta?: number;
      net_used_ai_credits?: number;
      entry_count?: number;
    };
    ai_credit_policy?: {
      rate_version?: string;
      period_policy?: string;
      renewal_policy?: string;
      topup_policy?: string;
      paid_ai_credit_policy?: string;
    };
    resource_limits?: Array<{
      key?: string;
      used?: number;
      limit?: number;
      remaining?: number;
      unlimited?: boolean;
      usage_ratio?: number;
      status?: string;
      unit?: string;
    }>;
    breakdown?: Array<{
      key?: string;
      label?: string;
      quantity?: number;
      unit?: string;
      ai_credits?: number;
    }>;
  };
  generated_at: string;
}

export interface PortalSitePlanVersion {
  plan_version_id: string;
  plan_id: string;
  version_label: string;
  status: string;
  currency: string;
  entitlements: Record<string, unknown>;
  budgets: Record<string, unknown>;
}

export interface PortalSiteEntitlementSnapshot {
  subscription_id: string;
  plan_version_id: string;
  status: string;
  entitlements: Record<string, unknown>;
  budgets: Record<string, unknown>;
  site_limit: number;
  generated_at: string;
}

export interface PortalSiteEntitlements extends PortalAccountEntitlements {
  site_id: string;
  site: PortalSiteDetail;
  subscription: PortalCurrentSubscription | null;
  plan_version: PortalSitePlanVersion | null;
  entitlement_snapshot: PortalSiteEntitlementSnapshot | null;
  policy: {
    subscription: {
      grace_period_days: number;
    };
  };
}

export type Entitlements = PortalAccountEntitlements;

export interface PortalSiteSummaryRecord {
  site_id: string;
  site: PortalSiteDetail;
  covered_by_subscription_id?: string;
  subscription_status?: string;
  package_alias?: string;
  coverage?: {
    subscription_id?: string;
    status?: string;
    plan_id?: string;
    plan_version_id?: string;
    package_alias?: string;
    current_period_start?: string;
    current_period_end?: string;
    current_period_start_at?: string;
    current_period_end_at?: string;
  };
  entitlement_snapshot?: PortalSiteEntitlementSnapshot | null;
  customer_status?: {
    status: string;
    needs_attention: boolean;
    issue_count: number;
    generated_at?: string;
  };
  generated_at?: string;
}

export interface PortalUsageWindow {
  start_at: string;
  end_at: string;
  runs_total: number;
  provider_calls_total: number;
  tokens_in_total: number;
  tokens_out_total: number;
  cost_total: number;
  success_rate: number;
  avg_latency_ms: number;
}

export interface PortalUsageSummaryPayload {
  site_id: string;
  site_ids?: string[];
  timezone?: string;
  generated_at?: string;
  windows?: {
    today?: PortalUsageWindow;
    rolling_24h?: PortalUsageWindow;
  };
}

export type PortalSiteKnowledgeUsageSourceType = 'text' | 'media' | 'video' | 'pdf';

/** Counts of documents/images; reserved video records and PDF files (not seconds/pages). */
export type PortalSiteKnowledgeUsageMeteringUnit = 'document' | 'image' | 'video' | 'pdf';

export interface PortalSiteKnowledgeUsageItem {
  site_id: string;
  site_name: string;
  status: string;
  /** Usage in the response's metering_unit. */
  used: number;
  last_indexed_at: string;
  /** Text-bucket compatibility alias of used. */
  indexed_document_count?: number;
}

export interface PortalSiteKnowledgeUsageRow {
  site_id: string;
  site_name: string;
  status: string;
  used: number;
  indexed_document_count: number;
  last_indexed_at: string;
}

export interface PortalSiteKnowledgeUsagePayload {
  generated_at: string;
  source_type: PortalSiteKnowledgeUsageSourceType;
  metering_unit: PortalSiteKnowledgeUsageMeteringUnit;
  total_used: number;
  items: PortalSiteKnowledgeUsageItem[];
}

/** Text-bucket response including the legacy breakdown fields. */
export interface PortalAccountSiteKnowledgeUsagePayload
  extends PortalSiteKnowledgeUsagePayload {
  source_type: 'text';
  metering_unit: 'document';
  sites: PortalSiteKnowledgeUsageRow[];
  total_indexed_document_count: number;
  indexed_document_limit: number;
}

export interface PortalPluginObservabilityTotals {
  events_total: number;
  ok_total: number;
  error_total: number;
  success_rate: number;
  avg_latency_ms: number;
  last_seen_at: string;
}

export interface PortalPluginObservabilityEventKind {
  event_kind: string;
  events_total: number;
  error_total: number;
  success_rate: number;
  avg_latency_ms: number;
  last_seen_at: string;
}

export interface PortalPluginObservabilityPlugin {
  plugin_slug: string;
  events_total: number;
  ok_total: number;
  error_total: number;
  success_rate: number;
  avg_latency_ms: number;
  last_seen_at: string;
  event_kinds: PortalPluginObservabilityEventKind[];
}

export interface PortalPluginObservabilityError {
  plugin_slug: string;
  event_kind: string;
  error_code: string;
  count: number;
  last_seen_at: string;
}

export interface PortalPluginObservabilityRecentError {
  plugin_slug: string;
  event_kind: string;
  error_code: string;
  status: string;
  ability_id: string;
  proposal_id: string;
  route: string;
  received_at: string;
}

export interface PortalPluginObservabilityTimelinePoint {
  bucket_start_at: string;
  bucket_end_at: string;
  bucket_hours: number;
  events_total: number;
  ok_total: number;
  error_total: number;
  success_rate: number;
  avg_latency_ms: number;
}

export interface PortalPluginObservabilityHealth {
  status: string;
  score: number;
  summary: string;
  reasons: string[];
}

export interface PortalPluginObservabilityAttentionItem {
  attention_key: string;
  severity: string;
  code: string;
  title: string;
  detail: string;
  suggested_action: string;
  workflow_status?: string;
  state?: {
    muted_until?: string;
    operator_note?: string;
    updated_at?: string;
  };
  site_id?: string;
  plugin_slug?: string;
  event_kind?: string;
  error_code?: string;
}

export interface PortalPluginObservabilityAttentionWorkflow {
  active: number;
  acknowledged: number;
  muted: number;
  resolved: number;
  total: number;
  needs_attention: number;
}

export interface PortalPluginObservabilityDigest {
  period_label: string;
  window_hours: number;
  headline: string;
  bullets: string[];
  top_plugin_slug: string;
  top_error_code: string;
}

export interface PortalMonitoringOverviewQuotaMetric {
  used: number;
  limit: number;
  remaining: number;
  usage_ratio: number;
  over_limit: boolean;
}

export interface PortalMonitoringOverviewAction {
  code: string;
  severity: 'warning' | 'error';
  source: string;
  title: string;
  detail: string;
  suggested_action: string;
  sort_weight?: number;
}

export interface PortalMonitoringOverviewComponent {
  component: string;
  status: 'ok' | 'warning' | 'error' | 'inactive';
  score: number;
  summary: string;
}

export interface PortalMonitoringOverviewSummary {
  contract_version: string;
  site_id: string;
  generated_at: string;
  window: {
    hours: number;
    start_at: string;
    end_at: string;
  };
  health: {
    status: 'ok' | 'warning' | 'error' | 'inactive';
    score: number;
    summary: string;
    components_count: number;
  };
  action_required: PortalMonitoringOverviewAction[];
  quota: {
    period_start_at: string;
    period_end_at: string;
    runs: PortalMonitoringOverviewQuotaMetric;
    tokens: PortalMonitoringOverviewQuotaMetric;
    cost: PortalMonitoringOverviewQuotaMetric;
    top_pressure: 'runs' | 'tokens' | 'cost' | 'none';
    summary: string;
  };
  activity: {
    last_seen_at: string;
    plugin_events_total: number;
    plugin_errors_total: number;
    media_jobs_total: number;
    media_failed_total: number;
    vector_searches_total: number;
    vector_no_hit_total: number;
    runtime_runs_total: number;
    runtime_success_rate: number;
    runtime_p95_latency_ms: number;
  };
  components: PortalMonitoringOverviewComponent[];
}

export interface PortalDiagnosticAdvisorEvidence {
  kind: string;
  ref: string;
  label: string;
}

export interface PortalDiagnosticAdvisorAction {
  action: string;
  requires_operator: boolean;
}

export interface PortalDiagnosticAdvisorSafety {
  write_posture: string;
  direct_wordpress_write: boolean;
  operator_review_required: boolean;
  automatic_repair_allowed: boolean;
  raw_payload_exposed: boolean;
}

export interface PortalDiagnosticEvidenceWindow {
  hours: number;
  start_at: string;
  end_at: string;
}

export interface PortalDiagnosticStatusDetail {
  workflow_status: string;
  status_source: string;
  allowed_statuses: string[];
  muted_until: string;
  operator_note: string;
  updated_at: string;
}

export interface PortalDiagnosticWorkflowSummary {
  new: number;
  acknowledged: number;
  muted: number;
  resolved: number;
  total: number;
  needs_attention: number;
  allowed_statuses: string[];
}

export interface PortalDiagnosticItem {
  diagnostic_key: string;
  code: string;
  severity: 'warning' | 'error' | 'info' | string;
  source: string;
  title: string;
  evidence_summary: string;
  likely_cause: string;
  next_step: string;
  recommended_action_id: string;
  workflow_status: 'new' | 'acknowledged' | 'muted' | 'resolved' | string;
  status_detail: PortalDiagnosticStatusDetail;
  evidence_window: PortalDiagnosticEvidenceWindow;
  last_updated_at: string;
  operator_review_required: boolean;
  direct_wordpress_write: boolean;
}

export interface PortalDiagnosticAdvisorSummary {
  advisor_version: string;
  scope: 'site_diagnostics' | string;
  status: string;
  severity: string;
  headline: string;
  summary: string;
  evidence: PortalDiagnosticAdvisorEvidence[];
  recommended_actions: PortalDiagnosticAdvisorAction[];
  confidence: string;
  filters: {
    site_id?: string;
    window_hours?: number;
    [key: string]: unknown;
  };
  signals: Array<Record<string, unknown>>;
  diagnostic_items: PortalDiagnosticItem[];
  diagnostic_workflow?: PortalDiagnosticWorkflowSummary;
  evidence_window?: PortalDiagnosticEvidenceWindow;
  safety: PortalDiagnosticAdvisorSafety;
  generated_at: string;
  site_id?: string;
}

export interface PortalPluginObservabilitySummary {
  contract_version: string;
  site_id: string;
  generated_at: string;
  window: {
    hours: number;
    start_at: string;
    end_at: string;
  };
  totals: PortalPluginObservabilityTotals;
  health: PortalPluginObservabilityHealth;
  attention: PortalPluginObservabilityAttentionItem[];
  attention_workflow?: PortalPluginObservabilityAttentionWorkflow;
  digest?: PortalPluginObservabilityDigest;
  plugins: PortalPluginObservabilityPlugin[];
  timeline: PortalPluginObservabilityTimelinePoint[];
  errors: PortalPluginObservabilityError[];
  recent_errors: PortalPluginObservabilityRecentError[];
}

export interface PortalMediaObservabilityTotals {
  jobs_total: number;
  succeeded_total: number;
  failed_total: number;
  success_rate: number;
  avg_processing_duration_ms: number;
  p95_processing_duration_ms: number;
  avg_queue_wait_ms: number;
  source_bytes_total: number;
  output_bytes_total: number;
  bytes_saved_total: number;
  compression_ratio: number;
  delivery_started_count: number;
  delivery_stream_completed_count: number;
  delivery_acknowledged_count: number;
  stream_completion_rate: number;
  acknowledgement_rate: number;
  last_finished_at: string;
  active_site_count: number;
  active_account_count: number;
  watermark_job_count: number;
  active_artifact_count: number;
  active_artifact_bytes: number;
}

export interface PortalMediaObservabilityHealth {
  status: string;
  score: number;
  summary: string;
}

export interface PortalMediaObservabilityTimelinePoint {
  bucket_start_at: string;
  jobs_total: number;
  failed_total: number;
  bytes_saved_total: number;
}

export interface PortalMediaObservabilityFormat {
  target_format: string;
  jobs_total: number;
  succeeded_total: number;
  failed_total: number;
  success_rate: number;
  source_bytes_total: number;
  output_bytes_total: number;
  bytes_saved_total: number;
  compression_ratio: number;
  avg_processing_duration_ms: number;
}

export interface PortalMediaObservabilityError {
  error_code: string;
  count: number;
  last_seen_at: string;
}

export interface PortalMediaObservabilityRecentFailure {
  run_id: string;
  site_id: string;
  target_format: string;
  error_code: string;
  source_bytes: number;
  queue_wait_ms: number;
  processing_duration_ms: number;
  finished_at: string;
}

export interface PortalWorkflowMetadata {
  workflow_id: string;
  workflow_version: string;
  title: string;
  summary: string;
  ability_name: string;
  contract: string;
  owner: string;
  handoff_owner: string;
  execution_pattern: string;
  storage_mode: string;
  badges: Array<{ label: string; status: string }>;
  steps: string[];
  stop_conditions: string[];
  direct_wordpress_write: boolean;
  requires_operator_review: boolean;
  fail_closed_behavior: string;
}

export interface PortalMediaObservabilitySummary {
  contract_version: string;
  site_id: string;
  generated_at: string;
  window: {
    hours: number;
    start_at: string;
    end_at: string;
  };
  totals: PortalMediaObservabilityTotals;
  health: PortalMediaObservabilityHealth;
  timeline: PortalMediaObservabilityTimelinePoint[];
  formats: PortalMediaObservabilityFormat[];
  errors: PortalMediaObservabilityError[];
  recent_failures: PortalMediaObservabilityRecentFailure[];
  workflow_metadata: PortalWorkflowMetadata;
}

export interface PortalVectorObservabilityTotals {
  index_jobs_total: number;
  index_succeeded_total: number;
  index_failed_total: number;
  index_success_rate: number;
  accepted_documents_total: number;
  indexed_documents_total: number;
  indexed_chunks_total: number;
  failed_documents_total: number;
  deleted_entries_total: number;
  avg_index_duration_ms: number;
  p95_index_duration_ms: number;
  last_index_job_finished_at: string;
  search_queries_total: number;
  search_succeeded_total: number;
  search_failed_total: number;
  search_success_rate: number;
  no_hit_total: number;
  no_hit_rate: number;
  avg_search_latency_ms: number;
  p95_search_latency_ms: number;
  avg_top1_score: number;
  avg_result_score: number;
  last_search_finished_at: string;
  active_site_count: number;
  indexed_site_count: number;
  current_document_count: number;
  current_chunk_count: number;
}

export interface PortalVectorObservabilityHealth {
  status: string;
  score: number;
  summary: string;
}

export interface PortalVectorObservabilityTimelinePoint {
  bucket_start_at: string;
  index_jobs_total: number;
  indexed_chunks_total: number;
  search_queries_total: number;
  no_hit_total: number;
  failed_total: number;
}

export interface PortalVectorObservabilityIntent {
  intent: string;
  queries_total: number;
  no_hit_total: number;
  no_hit_rate: number;
  avg_top1_score: number;
  avg_latency_ms: number;
}

export interface PortalVectorObservabilitySnapshot {
  site_id: string;
  document_count: number;
  chunk_count: number;
  post_type_counts: Record<string, number>;
  source_type_counts: Record<string, number>;
  last_indexed_at: string;
  embedding_provider: string;
  embedding_model: string;
  embedding_dimensions: number;
  vector_backend: string;
  captured_at: string;
}

export interface PortalVectorObservabilityError {
  error_code: string;
  count: number;
  last_seen_at: string;
}

export interface PortalVectorObservabilitySummary {
  contract_version: string;
  site_id: string;
  generated_at: string;
  window: {
    hours: number;
    start_at: string;
    end_at: string;
  };
  totals: PortalVectorObservabilityTotals;
  health: PortalVectorObservabilityHealth;
  timeline: PortalVectorObservabilityTimelinePoint[];
  intents: PortalVectorObservabilityIntent[];
  index_snapshots: PortalVectorObservabilitySnapshot[];
  errors: PortalVectorObservabilityError[];
}

export interface PortalAIInsightDisclosure {
  version: string;
  content_origin: string;
  generated_by_ai: boolean;
  ai_assisted: boolean;
  visible_label_required: boolean;
  visible_label: string;
  brand_label: string;
  visible_notice: string;
  review_status: string;
  reviewed_at: string;
  source_generation_mode: string;
}

export interface PortalAIInsightGeneration {
  mode: string;
  error_code: string;
  cache_status: string;
  cache_hit: boolean;
  cache_generated_at: string;
  cache_expires_at: string;
}

export interface PortalAIInsightAgentHandoff {
  agent_id: string;
  agent_version: string;
  agent_role: string;
  handoff_type: string;
  handoff_owner: string;
  requires_operator_review: boolean;
  direct_wordpress_write: boolean;
  execution_pattern: string;
  storage_mode: string;
  allowed_actions: string[];
  stop_conditions: string[];
  forbidden_actions: string[];
  fail_closed_behavior: string;
}

export interface PortalAIInsightAnalysis {
  summary_version: string;
  scope: string;
  status: string;
  severity: string;
  headline: string;
  operator_summary: string;
  operator_next_step: string;
  safety_note: string;
  generated_at: string;
  generation: PortalAIInsightGeneration;
  ai_disclosure: PortalAIInsightDisclosure;
  agent_handoff: PortalAIInsightAgentHandoff;
  agent_metadata_projection: PortalAIInsightAgentHandoff;
}

export interface PortalAIInsightHistoryItem {
  site_id: string;
  scope: string;
  status: string;
  severity: string;
  headline: string;
  operator_summary: string;
  operator_next_step: string;
  generated_at: string;
  fresh_until: string;
  is_stale: boolean;
  generation: PortalAIInsightGeneration;
  ai_disclosure: PortalAIInsightDisclosure;
  agent_handoff: PortalAIInsightAgentHandoff;
  agent_metadata_projection: PortalAIInsightAgentHandoff;
}

export interface PortalAIInsightSafety {
  manual_trigger_required: boolean;
  prompt_saved: boolean;
  raw_payload_saved: boolean;
  wordpress_write_allowed: boolean;
  provider_visible: boolean;
  model_visible: boolean;
  token_usage_visible: boolean;
  cost_visible: boolean;
  cache_key_visible: boolean;
  customer_article_generation_allowed: boolean;
}

export interface PortalAIInsightResponse {
  portal_ai_insight_version: string;
  site_id: string;
  analysis: PortalAIInsightAnalysis;
  safety: PortalAIInsightSafety;
}

export interface PortalAIInsightHistoryResponse {
  portal_ai_insight_version: string;
  site_id: string;
  items: PortalAIInsightHistoryItem[];
  safety: PortalAIInsightSafety;
}

export interface PortalAuditEvent {
  event_id: string | number;
  event_kind: string;
  outcome: string;
  created_at: string;
  trace_id?: string;
}

export interface PortalAuditSummary {
  site_id?: string;
  generated_at?: string;
  totals?: {
    events?: number;
    succeeded?: number;
    error?: number;
  };
  groups?: Array<{
    event_kind: string;
    outcome: string;
    count: number;
    first_seen_at?: string;
    last_seen_at?: string;
  }>;
}

export interface PortalAuditEventList {
  site_id?: string;
  items: PortalAuditEvent[];
}

export interface PortalBillingSnapshot {
  snapshot_id: string;
  site_id?: string;
  subscription_id?: string;
  plan_version_id?: string;
  currency?: string;
  period_start_at: string;
  period_end_at: string;
  totals?: {
    runs: number;
    provider_calls: number;
    tokens_in?: number;
    tokens_out?: number;
    tokens_total?: number;
    cost: number;
  };
  breakdown?: Record<string, unknown>;
  generated_at: string;
}

export interface PortalBillingReconciliation {
  site_id?: string;
  ledger_totals?: {
    cost?: number;
    provider_calls?: number;
    runs?: number;
    tokens_total?: number;
  };
  snapshot?: PortalBillingSnapshot | null;
  reconciliation?: {
    in_sync?: boolean;
    deltas?: {
      cost?: number;
      provider_calls?: number;
      runs?: number;
      tokens_total?: number;
    };
  };
}

function normalizePortalSiteEntitlementSnapshot(
  raw: unknown
): PortalSiteEntitlementSnapshot | null {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return null;
  const snapshot = raw as Record<string, unknown>;
  const entitlements = snapshot.entitlements;
  const budgets = snapshot.budgets;
  return {
    subscription_id: String(snapshot.subscription_id || ''),
    plan_version_id: String(snapshot.plan_version_id || ''),
    status: String(snapshot.status || ''),
    entitlements:
      entitlements && typeof entitlements === 'object' && !Array.isArray(entitlements)
        ? (entitlements as Record<string, unknown>)
        : {},
    budgets:
      budgets && typeof budgets === 'object' && !Array.isArray(budgets)
        ? (budgets as Record<string, unknown>)
        : {},
    site_limit: Number(snapshot.site_limit || 0),
    generated_at: String(snapshot.generated_at || ''),
  };
}

function normalizePortalSiteSummaryRecord(raw: unknown): PortalSiteSummaryRecord {
  const record = (raw || {}) as Record<string, unknown>;
  const nestedCoverage = ((record.coverage || {}) as Record<string, unknown>);
  const nestedCustomerStatus = ((record.customer_status || {}) as Record<string, unknown>);
  const nestedSite = ((record.site || {}) as Record<string, unknown>);

  return {
    site_id: String(record.site_id || ''),
    site: {
      site_id: String(nestedSite.site_id || record.site_id || ''),
      name: String(nestedSite.name || nestedSite.site_id || record.site_id || ''),
      site_url: String(nestedSite.site_url || ''),
      platform_kind: String(nestedSite.platform_kind || ''),
      status: String(nestedSite.status || 'unknown'),
      ownership_released_at: String(nestedSite.ownership_released_at || ''),
      relink_cooldown_until: String(nestedSite.relink_cooldown_until || ''),
      created_at: String(nestedSite.created_at || ''),
    },
    package_alias:
      String(record.package_alias || '') ||
      String(nestedCoverage.package_alias || ''),
    covered_by_subscription_id: String(record.covered_by_subscription_id || nestedCoverage.subscription_id || ''),
    subscription_status: String(record.subscription_status || nestedCoverage.status || ''),
    coverage: {
      subscription_id: String(record.covered_by_subscription_id || nestedCoverage.subscription_id || ''),
      status: String(record.subscription_status || nestedCoverage.status || ''),
      plan_id: String(nestedCoverage.plan_id || ''),
      plan_version_id: String(nestedCoverage.plan_version_id || ''),
      package_alias:
        String(nestedCoverage.package_alias || '') ||
        String(record.package_alias || ''),
      current_period_start: String(nestedCoverage.current_period_start || ''),
      current_period_end: String(nestedCoverage.current_period_end || ''),
      current_period_start_at: String(nestedCoverage.current_period_start_at || ''),
      current_period_end_at: String(nestedCoverage.current_period_end_at || ''),
    },
    entitlement_snapshot: normalizePortalSiteEntitlementSnapshot(record.entitlement_snapshot),
    customer_status:
      Object.keys(nestedCustomerStatus).length > 0
        ? {
            status: String(nestedCustomerStatus.status || 'inactive'),
            needs_attention: Boolean(nestedCustomerStatus.needs_attention),
            issue_count: Number(nestedCustomerStatus.issue_count || 0),
            generated_at: String(nestedCustomerStatus.generated_at || ''),
          }
        : undefined,
    generated_at: String(record.generated_at || ''),
  };
}

export interface PortalUsageBundle {
  usage: PortalUsageSummaryPayload;
  entitlements: PortalAccountEntitlements;
}

export interface PortalCommercialBundle {
  entitlements: PortalAccountEntitlements;
  creditPacks: PortalCreditPackCatalogPayload;
  planOffers: PortalPlanOfferListPayload;
}

export interface PortalCreditLedgerEntry {
  ledger_entry_id: string;
  site_id?: string;
  event_type?: string;
  source_type: string;
  category?: string;
  category_label?: string;
  feature_key?: string;
  feature_label?: string;
  feature_detail?: string;
  direction?: string;
  explanation?: string;
  source_id?: string;
  run_id?: string;
  ai_credit_delta: number;
  consumed_ai_credits: number;
  granted_ai_credits?: number;
  net_ai_credit_delta?: number;
  quantity: number;
  unit: string;
  rate?: number;
  rate_unit?: string;
  rate_version?: string;
  created_at?: string;
}

export interface PortalCreditPack {
  pack_id: string;
  label: string;
  ai_credits: number;
  amount: number;
  currency: string;
  validity_days: number;
  recommended_for_tiers?: string[];
  active?: boolean;
  period_policy?: string;
  grant_event_type?: string;
  catalog_version?: string;
}

export interface PortalCreditPackCatalogPayload {
  commercial_available?: boolean;
  site_id?: string;
  catalog_version?: string;
  period_policy?: string;
  expiry_policy?: string;
  default_validity_days?: number;
  grant_event_type?: string;
  items: PortalCreditPack[];
}

export interface PortalPaymentOrder {
  order_id: string;
  site_id?: string;
  subscription_id?: string;
  target_subscription_id?: string;
  target_tier_id?: string;
  plan_id?: string;
  plan_version_id?: string;
  provider: string;
  status: string;
  amount: number;
  currency: string;
  subject: string;
  checkout_url?: string;
  available_actions?: Array<'continue_payment' | 'cancel'>;
  expires_at?: string;
  purchase_kind?: string;
  status_detail?: {
    code?: string;
    label?: string;
    detail?: string;
    next_action?: string;
    simulated_payment?: boolean;
  };
  credit_pack?: PortalCreditPack;
  created_at?: string;
  paid_at?: string;
  canceled_at?: string;
  refund_window_end_at?: string;
  refunded_at?: string;
  updated_at?: string;
}

export interface PortalCreditPackOrderPayload {
  site_id?: string;
  order: PortalPaymentOrder;
}

export type PortalPaymentOrderStatusGroup = 'all' | 'pending' | 'paid' | 'closed';

export interface PortalPlanOffer {
  offer_id: string;
  plan_id: string;
  plan_version_id: string;
  tier_id: 'plus' | 'pro' | 'agency';
  billing_cycle: 'monthly';
  amount: number;
  currency: 'CNY';
  purchase_mode: 'self_serve' | 'quote';
  status: string;
  trial_enabled: boolean;
  trial_days: number;
  trial_ai_credit_limit: number;
  trial_requires_approval: boolean;
  valid_from_at?: string;
  valid_until_at?: string;
}

export interface PortalPlanComparisonTier {
  tier_id: 'free' | 'plus' | 'pro';
  label: string;
  plan_id: string;
  plan_version_id: string;
  comparison_rights: Record<PortalPlanComparisonRightKey, PortalPlanComparisonRight>;
  amount?: number | null;
  currency: 'CNY';
  billing_cycle?: 'monthly' | null;
  purchase_mode: 'included' | 'self_serve';
}

export type PortalPlanComparisonRightKey =
  | 'monthly_points'
  | 'site_limit'
  | 'knowledge_article_limit'
  | 'concurrency_limit'
  | 'batch_item_limit';

export interface PortalPlanComparisonRight {
  state: 'limited' | 'unlimited' | 'not_included' | 'unconfigured';
  value: number | null;
}

export interface PortalPlanOfferListPayload {
  commercial_available?: boolean;
  items: PortalPlanOffer[];
  comparison_tiers?: PortalPlanComparisonTier[];
  trial?: {
    available?: boolean;
    status?: string;
    state?: 'eligible' | 'active' | 'used' | 'blocked' | 'unavailable';
    reason_code?:
      | 'trial_available'
      | 'trial_active'
      | 'trial_already_used'
      | 'paid_plan_active'
      | 'trial_not_offered';
    allowed_tiers?: Array<'plus' | 'pro'>;
    tier_id?: string;
    highest_tier_id?: string;
    trial_days?: number;
    ai_credit_limit?: number;
    trial_started_at?: string;
    trial_ends_at?: string;
  };
}

export interface PortalPlanTrialPayload {
  subscription: PortalCurrentSubscription;
  entitlement_snapshot: PortalSiteEntitlementSnapshot | null;
  trial?: {
    available?: boolean;
    status?: string;
    tier_id?: string;
    trial_days?: number;
    ai_credit_limit?: number;
    trial_started_at?: string;
    trial_ends_at?: string;
    monthly_price_cny?: number;
  };
  session?: PortalSession;
}

export interface PortalSubscriptionOrder {
  subscription_order_id: string;
  offer_id: string;
  payment_order_id: string;
  source_subscription_id?: string;
  target_plan_id: string;
  target_plan_version_id: string;
  order_kind: 'purchase' | 'upgrade' | 'renewal' | 'downgrade';
  status: string;
  list_amount: number;
  ai_credit_amount: number;
  payable_amount: number;
  currency: 'CNY';
  effective_at?: string;
  period_start_at?: string;
  period_end_at?: string;
}

export interface PortalSubscriptionOrderPayload {
  order: PortalPaymentOrder;
  subscription_order: PortalSubscriptionOrder;
}

export interface PortalPaymentOrderListPayload {
  site_id?: string;
  generated_at?: string;
  status_group?: PortalPaymentOrderStatusGroup;
  counts?: Record<PortalPaymentOrderStatusGroup, number>;
  visibility?: {
    canceled_orders_visible_days?: number;
    database_records_deleted?: boolean;
  };
  pagination?: {
    limit?: number;
    offset?: number;
    total?: number;
    has_more?: boolean;
  };
  items: PortalPaymentOrder[];
}

export type PortalSupportRequestStatus = 'open' | 'in_progress' | 'resolved' | 'closed';

export interface PortalSupportRequest {
  request_id: string;
  site_id?: string;
  topic: string;
  title: string;
  description: string;
  status: PortalSupportRequestStatus;
  priority: string;
  source_path?: string;
  context?: Record<string, unknown>;
  created_at?: string;
  updated_at?: string;
  resolved_at?: string;
  closed_at?: string;
}

export interface PortalSupportRequestMessage {
  message_id: string;
  request_id: string;
  author_kind: 'customer' | 'operator' | 'system' | string;
  body: string;
  created_at?: string;
}

export interface PortalSupportRequestAttachment {
  attachment_id: string;
  request_id: string;
  message_id?: string;
  uploader_kind: 'customer' | 'operator' | string;
  filename: string;
  content_type: string;
  byte_size: number;
  content_base64?: string;
  created_at?: string;
}

export interface PortalSupportRequestFeedback {
  feedback_id: string;
  request_id: string;
  resolved: boolean;
  rating: number;
  comment?: string;
  created_at?: string;
  updated_at?: string;
}

export interface PortalSupportRequestListPayload {
  items: PortalSupportRequest[];
  pagination?: {
    limit?: number;
    offset?: number;
    total?: number;
    has_more?: boolean;
  };
  summary?: {
    open?: number;
    in_progress?: number;
  };
}

export interface PortalSupportRequestDetailPayload {
  request: PortalSupportRequest;
  messages: PortalSupportRequestMessage[];
  attachments?: PortalSupportRequestAttachment[];
  feedback?: PortalSupportRequestFeedback | null;
}

export interface CreatePortalSupportRequestPayload {
  topic: string;
  title: string;
  description: string;
  site_id?: string;
  source_path?: string;
  context?: Record<string, unknown>;
}

export interface CreatePortalSupportRequestMessagePayload {
  body: string;
  attachment_ids?: string[];
}

export interface CreatePortalSupportRequestAttachmentPayload {
  filename: string;
  content_type: string;
  content_base64: string;
  message_id?: string;
}

export interface SubmitPortalSupportRequestFeedbackPayload {
  resolved: boolean;
  rating: number;
  comment?: string;
}

export interface PortalCreditLedgerPayload {
  site_id?: string;
  generated_at?: string;
  period_start_at?: string;
  period_end_at?: string;
  rate_version?: string;
  pagination?: {
    limit?: number;
    offset?: number;
    total?: number;
    has_more?: boolean;
  };
  summary?: {
    total_ai_credits?: number;
    consumed_ai_credits?: number;
    granted_ai_credits?: number;
    adjustment_ai_credits?: number;
    refund_ai_credits?: number;
    net_ai_credit_delta?: number;
    net_used_ai_credits?: number;
    entry_count?: number;
    category_totals?: Record<
      string,
      {
        label?: string;
        net_ai_credit_delta?: number;
      }
    >;
    breakdown?: Array<{
      key?: string;
      label?: string;
      quantity?: number;
      unit?: string;
      ai_credits?: number;
    }>;
  };
  ai_credit_usage_detail?: {
    surface?: string;
    default_visibility?: string;
    local_addon_policy?: string;
    generated_at?: string;
    period?: {
      start_at?: string;
      end_at?: string;
    };
    summary?: {
      used?: number;
      limit?: number;
      remaining?: number | null;
      status?: string;
      unit?: string;
      rate_version?: string;
    };
    breakdown?: Array<{
      key?: string;
      label?: string;
      quantity?: number;
      unit?: string;
      rate?: number;
      rate_unit?: string;
      ai_credits?: number;
      capability_group?: string;
    }>;
    recent_items?: PortalCreditLedgerEntry[];
    copy?: {
      title?: string;
      summary?: string;
      addon_summary?: string;
    };
    legend?: Array<{ category?: string; label?: string }>;
    portal_paths?: {
      credit_usage?: string;
      credit_ledger?: string;
    };
  };
  items: PortalCreditLedgerEntry[];
}

export type PortalCreditTrendWindow = '1h' | '24h' | '7d' | '30d';

export interface PortalCreditTrendPoint {
  start_at: string;
  end_at: string;
  ai_credits: number;
  entry_count: number;
}

export interface PortalCreditTrendPayload {
  contract_version: 'portal-credit-trend-v1';
  generated_at: string;
  site_id: string;
  window: PortalCreditTrendWindow;
  bucket_seconds: number;
  start_at: string;
  end_at: string;
  total_ai_credits: number;
  entry_count: number;
  points: PortalCreditTrendPoint[];
}

export type PortalCreditEventWindow = '24h' | '7d' | '30d' | 'period';
export type PortalCreditEventFeature =
  | ''
  | 'content_generation'
  | 'topic_research'
  | 'web_search'
  | 'site_knowledge'
  | 'image_assistance'
  | 'audio_generation';

export interface PortalCreditEvent {
  event_id: string;
  support_reference: string;
  site_id: string;
  feature_key: string;
  feature_label: string;
  feature_detail: string;
  created_at: string;
  net_ai_credit_delta: number;
  consumed_ai_credits: number;
  direction: 'consumed' | 'added';
  component_count: number;
  components: Array<{ key: string; ai_credits: number }>;
}

export interface PortalCreditEventsPayload {
  contract_version: 'portal-credit-events-v1';
  generated_at: string;
  period_start_at: string;
  period_end_at: string;
  filters: { window: PortalCreditEventWindow; site_id: string; feature: string };
  summary: { event_count: number; consumed_ai_credits: number };
  pagination: { limit: number; offset: number; total: number; has_more: boolean };
  items: PortalCreditEvent[];
}

export type PortalCreditEventBucketSize = '10m' | '30m' | '60m';
export interface PortalCreditEventBucket {
  bucket_id: string;
  start_at: string;
  end_at: string;
  consumed_ai_credits: number;
  event_count: number;
  site_count: number;
  top_feature_key: string;
  feature_totals: Array<{ feature_key: string; consumed_ai_credits: number; event_count: number }>;
}
export interface PortalCreditEventBucketsPayload {
  contract_version: 'portal-credit-event-buckets-v1';
  generated_at: string;
  period_start_at: string;
  period_end_at: string;
  bucket: PortalCreditEventBucketSize;
  bucket_seconds: number;
  timezone: string;
  filters: { window: PortalCreditEventWindow; site_id: string; feature: string };
  summary: { bucket_count: number; consumed_ai_credits: number };
  pagination: { limit: number; offset: number; total: number; has_more: boolean };
  items: PortalCreditEventBucket[];
}

export type PortalCreditEventDayWindow = '7d' | '30d';
export interface PortalCreditEventDay {
  /** Local calendar day (YYYY-MM-DD) in the requested timezone. */
  day: string;
  start_at: string;
  end_at: string;
  event_count: number;
  consumed_ai_credits: number;
  feature_totals: Array<{ feature_key: string; consumed_ai_credits: number; event_count: number }>;
}
export interface PortalCreditEventDaysPayload {
  contract_version: 'portal-credit-event-days-v1';
  generated_at: string;
  timezone: string;
  filters: { window: PortalCreditEventDayWindow; site_id: string; feature: string };
  summary: {
    day_count: number;
    event_count: number;
    consumed_ai_credits: number;
    /** Window-level service split (sorted by AI credits) used to pick day-table service columns. */
    feature_totals: Array<{ feature_key: string; consumed_ai_credits: number; event_count: number }>;
  };
  pagination: { limit: number; offset: number; total: number; has_more: boolean };
  items: PortalCreditEventDay[];
}

export interface PortalAuditBundle {
  summary: PortalAuditSummary;
  events: PortalAuditEvent[];
}

export interface PortalSiteDiagnostics {
  site_id: string;
  generated_at: string;
  site_status?: string;
  site_url: string;
  platform_kind: 'wordpress';
  active_key_count?: number;
  latest_key_used_at?: string;
  latest_auth_failure_at?: string;
  subscription_status?: string;
  package_label?: string;
  checks?: Array<{
    key: string;
    status: 'ok' | 'warning' | 'error' | 'inactive' | 'pending' | string;
    title: string;
    detail: string;
    action?: string;
  }>;
}

export type PortalEnvelope<T> = ApiEnvelope<T>;
const MAX_PENDING_WRITE_INTENTS = 64;
interface PendingWriteIntent {
  key: string;
  pendingAttempts: number;
  everUnconfirmed: boolean;
  reconciliationRequired: boolean;
}

function fallbackWriteIntentDigest(value: string): string {
  let first = 0x811c9dc5;
  let second = 0x9e3779b9;
  for (let index = 0; index < value.length; index += 1) {
    const code = value.charCodeAt(index);
    first = Math.imul(first ^ code, 0x01000193);
    second = Math.imul(second ^ code, 0x85ebca6b);
  }
  return `${value.length.toString(16)}-${(first >>> 0).toString(16).padStart(8, '0')}${(second >>> 0).toString(16).padStart(8, '0')}`;
}

// ============================================
// Portal API Client
// ============================================

export class PortalClient {
  private apiClient?: ApiClient;
  private readonly pendingWriteKeys = new Map<string, PendingWriteIntent>();
  private writeAuthEpoch = 0;
  private writeContextVersion = 0;
  private writeContextSite: string | null = null;

  constructor(private readonly baseUrl?: string) {}

  // Local identity boundary only; this does not undo or adjudicate a write.
  resetWriteIntentScope(): void {
    this.writeAuthEpoch += 1;
    this.writeContextVersion += 1;
    this.writeContextSite = null;
    this.pendingWriteKeys.clear();
  }

  setWriteIntentContext(siteId: string | null): void {
    if (this.writeContextSite === siteId) return;
    this.writeContextSite = siteId;
    this.writeContextVersion += 1;
  }

  private async writeIntentSignature(
    method: ApiMethod,
    path: string,
    body: unknown,
    contextSite: string | null
  ): Promise<string> {
    const serializedIntent = JSON.stringify([contextSite, method, path, body === undefined ? '' : JSON.stringify(body)]);
    if (!globalThis.crypto?.subtle) {
      return fallbackWriteIntentDigest(serializedIntent);
    }
    const digest = await globalThis.crypto.subtle.digest(
      'SHA-256',
      new TextEncoder().encode(serializedIntent)
    );
    return Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, '0')).join('');
  }

  /**
   * 通用请求方法
   */
  private async request<T>(
    method: ApiMethod,
    path: string,
    body?: unknown,
    options: { idempotencyKey?: string } = {}
  ): Promise<PortalEnvelope<T>> {
    this.apiClient ??= new ApiClient({
      baseUrl: this.baseUrl || getPortalApiBaseUrl(),
      idempotencyPrefix: 'portal_write',
    });
    const isWrite = method !== 'GET' && method !== 'HEAD';
    const epoch = this.writeAuthEpoch;
    const contextVersion = this.writeContextVersion;
    const writeIntent = isWrite && options.idempotencyKey === undefined
      ? await this.writeIntentSignature(method, path, body, this.writeContextSite) : '';
    if (writeIntent && (epoch !== this.writeAuthEpoch || contextVersion !== this.writeContextVersion)) {
      throw new PortalWriteNotDispatchedError('scope_changed');
    }
    let entry = writeIntent ? this.pendingWriteKeys.get(writeIntent) : undefined;
    if (writeIntent && !entry) {
      if (this.pendingWriteKeys.size >= MAX_PENDING_WRITE_INTENTS) {
        throw new PortalWriteNotDispatchedError('capacity');
      }
      entry = { key: generateIdempotencyKey('portal_write'), pendingAttempts: 0, everUnconfirmed: false, reconciliationRequired: false };
      this.pendingWriteKeys.set(writeIntent, entry);
    }
    const idempotencyKey = isWrite
      ? options.idempotencyKey ?? entry?.key
      : undefined;
    if (entry) entry.pendingAttempts += 1;
    const ownsEntry = () => Boolean(entry && epoch === this.writeAuthEpoch && this.pendingWriteKeys.get(writeIntent) === entry);

    try {
      const response = await this.apiClient.request<T>(path, {
        method,
        ...(body === undefined ? {} : { body }),
        ...(idempotencyKey !== undefined ? { idempotencyKey } : {}),
      });
      if (ownsEntry()) {
        this.pendingWriteKeys.delete(writeIntent);
      }
      return response;
    } catch (error) {
      if (ownsEntry() && entry) {
        const failure = classifyPortalWriteFailure(error);
        if (failure === 'outcome_unknown' || failure === 'reconciliation_required') entry.everUnconfirmed = true;
        if (failure === 'reconciliation_required') entry.reconciliationRequired = true;
        if (failure === 'rejected_current_attempt' && entry.everUnconfirmed && error instanceof ApiError) {
          throw new PortalWriteOutcomeError(error, entry.reconciliationRequired ? 'reconciliation_required' : 'outcome_unknown');
        }
      }
      throw error;
    } finally {
      if (entry) {
        entry.pendingAttempts -= 1;
        if (ownsEntry() && entry.pendingAttempts === 0 && !entry.everUnconfirmed) {
          this.pendingWriteKeys.delete(writeIntent);
        }
      }
    }
  }

  // ========================================
  // 邮箱验证码认证
  // ========================================

  /**
   * 请求邮箱验证码
   * POST /portal/v1/auth/code/request
   */
  async requestLoginCode(
    payload: PortalLoginCodeRequest
  ): Promise<PortalEnvelope<PortalVerificationCodeResponse>> {
    return this.request('POST', '/auth/code/request', payload);
  }

  /**
   * 验证邮箱验证码
   * POST /portal/v1/auth/code/verify
   */
  async verifyLoginCode(payload: PortalLoginCodeVerifyRequest): Promise<PortalEnvelope<PortalAuthenticationResult>> {
    return this.request('POST', '/auth/code/verify', payload);
  }

  async getNotifications(limit = 20, offset = 0): Promise<PortalEnvelope<PortalNotificationInbox>> {
    return this.request('GET', `/notifications?limit=${limit}&offset=${offset}`);
  }

  async markNotificationRead(notificationId: string): Promise<PortalEnvelope<{
    notification_id: string; marked_read_count: number; unread_count: number;
  }>> {
    return this.request('POST', `/notifications/${encodeURIComponent(notificationId)}/read`);
  }

  async markAllNotificationsRead(): Promise<PortalEnvelope<{
    marked_read_count: number; unread_count: number;
  }>> {
    return this.request('POST', '/notifications/read-all');
  }

  private async dataExportRequest(operation: 'code' | 'confirm', body: unknown): Promise<Response> {
    let response: Response;
    try {
      response = await fetch(`${this.baseUrl || getPortalApiBaseUrl()}/account/data-export/${operation}`, {
        method: 'POST', credentials: 'include', cache: 'no-store',
        headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
        signal: AbortSignal.timeout(12_000),
      });
    } catch {
      throw new ApiError({ statusCode: 0, errorCode: 'portal.data_export_network', message: 'Personal data copy unavailable' });
    }
    if (!response.ok) {
      // Allow only the known domain code through; never attach the body, server
      // message, or parser error to this private flow's ApiError.
      let errorCode = 'portal.data_export_failed';
      if (response.status === 503 && response.headers.get('content-type')?.includes('application/json')) {
        const body = await response.json().catch(() => null);
        if (body?.error_code === 'portal.data_export_unavailable') {
          errorCode = 'portal.data_export_unavailable';
        }
      }
      throw new ApiError({ statusCode: response.status, errorCode, message: 'Personal data copy unavailable' });
    }
    return response;
  }

  async requestDataExportCode(locale: string): Promise<{ challenge_id: string; expires_in_seconds: number }> {
    const response = await this.dataExportRequest('code', { locale });
    const result = await response.json();
    if (typeof result?.data?.challenge_id !== 'string') throw new Error('Personal data copy unavailable');
    return result.data;
  }

  async downloadPersonalData(challenge_id: string, code: string): Promise<Blob> {
    const response = await this.dataExportRequest('confirm', { challenge_id, code });
    const body = await response.text();
    if (new TextEncoder().encode(body).length > 2 * 1024 * 1024) throw new Error('Personal data copy unavailable');
    const result = JSON.parse(body);
    if (result?.schema !== 'cloud-principal-copy.v1' || !result.data) throw new Error('Personal data copy unavailable');
    return new Blob([body], { type: 'application/json' });
  }

  async requestAccountDeletionCode(locale: string): Promise<PortalEnvelope<{
    email: string; delivery: string; expires_in_seconds: number;
  }>> {
    return this.request('POST', '/account/deletion/request', { locale });
  }

  async confirmAccountDeletion(code: string): Promise<PortalEnvelope<{
    account_deletion: {
      closed_accounts: number; revoked_memberships: number;
      released_site_bindings: number; revoked_api_keys: number;
    };
  }>> {
    return this.request('POST', '/account/deletion/confirm', { code });
  }

  async requestEmailChangeCode(payload: PortalEmailChangeCodeRequest): Promise<PortalEnvelope<PortalEmailChangeCodeResponse>> {
    return this.request('POST', '/account/email-change/request', payload);
  }

  async verifyEmailChangeCode(payload: PortalEmailChangeVerifyRequest): Promise<PortalEnvelope<PortalEmailChangeResult>> {
    return this.request('POST', '/account/email-change/verify', payload);
  }

  /**
   * 请求注册验证码
   * POST /portal/v1/register/code/request
   */
  async requestRegistrationCode(
    payload: PortalRegistrationCodeRequest
  ): Promise<PortalEnvelope<PortalRegistrationCodeResponse>> {
    return this.request('POST', '/register/code/request', payload);
  }

  /**
   * 验证注册验证码并创建账号及 Free 权益；站点与凭据由可信 WordPress Addon 连接建立
   * POST /portal/v1/register/verify
   */
  async verifyRegistration(payload: PortalRegistrationVerifyRequest): Promise<PortalEnvelope<PortalAuthenticationResult>> {
    return this.request('POST', '/register/verify', payload);
  }

  /**
   * Complete a restricted login challenge. The challenge credential is sent
   * by the browser's HttpOnly cookie; it is never accepted as a body field.
   * The endpoint/field mapping is intentionally isolated until B03 freezes it.
   */
  async verifySecondFactor(
    payload: PortalSecondFactorSubmission
  ): Promise<PortalEnvelope<PortalAuthenticationResult>> {
    return this.request(
      'POST',
      PORTAL_SECOND_FACTOR_VERIFY_PATH,
      buildPortalSecondFactorSubmission(payload),
    );
  }

  /**
   * Recover the active challenge projection from the HttpOnly cookie after a
   * full document navigation. The status endpoint never returns a credential.
   * GET /portal/v1/totp/challenge/status
   */
  async getSecondFactorStatus(): Promise<PortalEnvelope<unknown>> {
    return this.request('GET', PORTAL_SECOND_FACTOR_STATUS_PATH, undefined);
  }

  /**
   * 获取公开登录方式可用性
   * GET /portal/v1/auth/login-options
   */
  async getLoginOptions(): Promise<PortalEnvelope<{ qq_available: boolean }>> {
    return this.request<{ qq_available: boolean }>('GET', '/auth/login-options', undefined);
  }

  /** 获取当前账号的第三方登录绑定状态，GET /portal/v1/auth/identity-providers */
  async getIdentityProviders(): Promise<PortalEnvelope<PortalIdentityProvidersResponse>> {
    return this.request('GET', '/auth/identity-providers', undefined);
  }

  /**
   * 发起 QQ 绑定授权
   * GET /portal/v1/auth/qq/start?intent=bind
   */
  async startQqBind(returnTo = '/portal/account'): Promise<PortalEnvelope<PortalQqStartResponse>> {
    const params = new URLSearchParams({ intent: 'bind', return_to: returnTo });
    return this.request('GET', `/auth/qq/start?${params.toString()}`, undefined);
  }

  /**
   * 发起 QQ 登录或首次注册
   * GET /portal/v1/auth/qq/start?intent=login
   */
  async startQqLogin(returnTo = '/portal'): Promise<PortalEnvelope<PortalQqStartResponse>> {
    const params = new URLSearchParams({ intent: 'login', return_to: returnTo });
    return this.request('GET', `/auth/qq/start?${params.toString()}`, undefined);
  }

  /**
   * 解绑 QQ 快捷登录
   * POST /portal/v1/auth/qq/unbind
   */
  async unbindQqLogin(): Promise<PortalEnvelope<{ provider: string; revoked: number }>> {
    return this.request('POST', '/auth/qq/unbind', { provider: 'qq' });
  }

  // ========================================
  // Session 管理
  // ========================================

  /**
   * 获取当前 Session
   * GET /portal/v1/session
   */
  async getSession(): Promise<PortalEnvelope<PortalSession>> {
    return this.request('GET', '/session', undefined);
  }

  /**
   * 选择站点
   * POST /portal/v1/session/site
   */
  async selectSite(siteId: string): Promise<PortalEnvelope<PortalSession>> {
    return this.request('POST', '/session/site', { site_id: siteId });
  }

  /**
   * 登出
   * POST /portal/v1/logout
   */
  async logout(): Promise<PortalEnvelope<Record<string, never>>> {
    return this.request('POST', '/logout');
  }

  /**
   * 吊销 Session
   * POST /portal/v1/session/revoke
   */
  async revokeSession(): Promise<PortalEnvelope<Record<string, never>>> {
    return this.request('POST', '/session/revoke');
  }

  async listOwnSessions(limit = 10, offset = 0): Promise<PortalEnvelope<PortalOwnSessionPage>> {
    if (!Number.isSafeInteger(limit) || limit < 1 || limit > 50
      || !Number.isSafeInteger(offset) || offset < 0) throw new RangeError('Invalid session pagination');
    const response = await this.request<unknown>('GET', `/sessions?limit=${limit}&offset=${offset}`);
    return { ...response, data: parseOwnSessionPage(response.data, limit, offset) };
  }

  private async revokeOwnSessionTarget(path: string, idempotencyKey: string): Promise<PortalEnvelope<{ revoked_count: number }>> {
    const response = await this.request<{ revoked_count: number }>('POST', path, undefined, { idempotencyKey });
    if (!response.data || !Number.isSafeInteger(response.data.revoked_count) || response.data.revoked_count < 0) throw sessionProjectionError();
    return { ...response, data: { revoked_count: response.data.revoked_count } };
  }

  async revokeOwnSession(sessionId: string, idempotencyKey: string): Promise<PortalEnvelope<{ revoked_count: number }>> {
    if (!sessionId.trim() || sessionId.length > 64) throw new RangeError('Invalid session identifier');
    return this.revokeOwnSessionTarget(`/sessions/${encodeURIComponent(sessionId)}/revoke`, idempotencyKey);
  }

  async revokeOtherSessions(idempotencyKey: string): Promise<PortalEnvelope<{ revoked_count: number }>> {
    return this.revokeOwnSessionTarget('/sessions/revoke-others', idempotencyKey);
  }

  // ========================================
  // 站点管理
  // ========================================

  async listAddonConnectionAccounts(): Promise<PortalEnvelope<PortalAddonConnectionAccountsPayload>> {
    return this.request('GET', '/addon-connection-accounts', undefined);
  }

  async getSiteRelinkPolicy(): Promise<PortalEnvelope<PortalSiteRelinkPolicy>> {
    return this.request('GET', '/site-relink-policy', undefined);
  }

  async previewAddonConnection(payload: CreateAddonConnectionRequest): Promise<PortalEnvelope<AddonActivationPreview>> {
    const response = await this.request<AddonActivationPreview>('POST', '/addon-connections/preview', payload);
    const data = response.data;
    if (!data || typeof data.site_id !== 'string' || typeof data.site_status !== 'string'
      || !Number.isSafeInteger(data.required_release_count) || data.required_release_count < 0
      || !Array.isArray(data.replacement_sites) || !data.replacement_sites.every(site => site
        && typeof site.site_id === 'string' && typeof site.name === 'string' && typeof site.site_url === 'string')) {
      throw new Error('Invalid activation preview');
    }
    return response;
  }

  async createAddonConnection(payload: CreateAddonConnectionRequest): Promise<PortalEnvelope<AddonConnectionResult>> {
    return this.request('POST', '/addon-connections', payload);
  }

  async recordCustomerJourney(
    siteId: string,
    events: PortalCustomerJourneyEvent[]
  ): Promise<PortalEnvelope<PortalCustomerJourneyIngestResult>> {
    return this.request('POST', `/sites/${siteId}/customer-journey/events`, {
      contract_version: 'customer_journey_event.v1',
      events,
    });
  }

  async removeSite(siteId: string): Promise<PortalEnvelope<PortalSiteRemovalResult>> {
    return this.request('POST', `/sites/${siteId}/remove`, {});
  }

  async updateSiteLifecycle(
    siteId: string,
    status: 'active' | 'inactive',
    replaceSiteIds: string[] = []
  ): Promise<PortalEnvelope<PortalSiteLifecycleResult>> {
    return this.request('PATCH', `/sites/${siteId}/lifecycle`, {
      status,
      replace_site_ids: replaceSiteIds,
    });
  }

  async updateSiteName(
    siteId: string,
    name: string
  ): Promise<PortalEnvelope<PortalSiteProfileResult>> {
    return this.request('PATCH', `/sites/${siteId}/profile`, { name });
  }

  /**
   * 获取站点摘要
   * GET /portal/v1/sites/{siteId}/summary
   */
  async getSiteSummary(siteId: string): Promise<PortalEnvelope<PortalSiteSummaryRecord>> {
    const response = await this.request<PortalSiteSummaryRecord>('GET', `/sites/${siteId}/summary`, undefined);
    return {
      ...response,
      data: normalizePortalSiteSummaryRecord(response.data),
    };
  }

  /**
   * 获取使用情况摘要
   * GET /portal/v1/sites/{siteId}/usage-summary
   */
  async getUsageSummary(siteId: string): Promise<PortalEnvelope<PortalUsageSummaryPayload>> {
    return this.request('GET', `/sites/${siteId}/usage-summary`, undefined);
  }

  async getMonitoringOverview(
    siteId: string,
    options?: {
      windowHours?: number;
    }
  ): Promise<PortalEnvelope<PortalMonitoringOverviewSummary>> {
    const params = new URLSearchParams();
    params.set('window_hours', String(options?.windowHours || 24));
    return this.request(
      'GET',
      `/sites/${siteId}/monitoring-overview?${params.toString()}`,
      undefined
    );
  }

  async getDiagnosticAdvisor(
    siteId: string,
    options?: {
      windowHours?: number;
    }
  ): Promise<PortalEnvelope<PortalDiagnosticAdvisorSummary>> {
    const params = new URLSearchParams();
    params.set('window_hours', String(options?.windowHours || 24));
    return this.request(
      'GET',
      `/sites/${siteId}/diagnostic-advisor?${params.toString()}`,
      undefined
    );
  }

  async getPluginObservability(
    siteId: string,
    options?: {
      windowHours?: number;
      pluginSlug?: string;
    }
  ): Promise<PortalEnvelope<PortalPluginObservabilitySummary>> {
    const params = new URLSearchParams();
    params.set('window_hours', String(options?.windowHours || 24));
    if (options?.pluginSlug) {
      params.set('plugin_slug', options.pluginSlug);
    }
    return this.request(
      'GET',
      `/sites/${siteId}/plugin-observability?${params.toString()}`,
      undefined
    );
  }

  async getMediaObservability(
    siteId: string,
    options?: {
      windowHours?: number;
      targetFormat?: string;
    }
  ): Promise<PortalEnvelope<PortalMediaObservabilitySummary>> {
    const params = new URLSearchParams();
    params.set('window_hours', String(options?.windowHours || 24));
    if (options?.targetFormat) {
      params.set('target_format', options.targetFormat);
    }
    return this.request(
      'GET',
      `/sites/${siteId}/media-observability?${params.toString()}`,
      undefined
    );
  }

  async getVectorObservability(
    siteId: string,
    options?: {
      windowHours?: number;
    }
  ): Promise<PortalEnvelope<PortalVectorObservabilitySummary>> {
    const params = new URLSearchParams();
    params.set('window_hours', String(options?.windowHours || 24));
    return this.request(
      'GET',
      `/sites/${siteId}/vector-observability?${params.toString()}`,
      undefined
    );
  }

  async listAIInsightHistory(
    siteId: string,
    options?: {
      limit?: number;
    }
  ): Promise<PortalEnvelope<PortalAIInsightHistoryResponse>> {
    const params = new URLSearchParams();
    params.set('limit', String(options?.limit || 10));
    return this.request(
      'GET',
      `/sites/${siteId}/ai-insights/history?${params.toString()}`,
      undefined
    );
  }

  async analyzeAIInsight(
    siteId: string,
    options?: {
      forceRefresh?: boolean;
    }
  ): Promise<PortalEnvelope<PortalAIInsightResponse>> {
    return this.request(
      'POST',
      `/sites/${siteId}/ai-insights/analyze`,
      { force_refresh: Boolean(options?.forceRefresh) }
    );
  }

  /**
   * 获取权益信息
   * GET /portal/v1/sites/{siteId}/entitlements
   */
  async getEntitlements(siteId: string): Promise<PortalEnvelope<PortalSiteEntitlements>> {
    return this.request('GET', `/sites/${siteId}/entitlements`, undefined);
  }

  async getAccountEntitlements(): Promise<PortalEnvelope<PortalAccountEntitlements>> {
    return this.request('GET', '/account/entitlements', undefined);
  }

  /**
   * 获取本期 AI 积分账本明细
   * GET /portal/v1/sites/{siteId}/credit-ledger
   */
  async getCreditLedger(
    siteId: string,
    options?: { limit?: number; offset?: number }
  ): Promise<PortalEnvelope<PortalCreditLedgerPayload>> {
    const params = new URLSearchParams();
    if (options?.limit) params.set('limit', String(options.limit));
    if (options?.offset) params.set('offset', String(options.offset));

    const query = params.toString() ? `?${params.toString()}` : '';
    return this.request('GET', `/sites/${siteId}/credit-ledger${query}`, undefined);
  }

  async getAccountCreditLedger(
    options?: {
      limit?: number;
      offset?: number;
      siteId?: string;
      /** Comma-joined server filter: grant, adjustment, refund, consume */
      eventTypes?: string[];
    }
  ): Promise<PortalEnvelope<PortalCreditLedgerPayload>> {
    const params = new URLSearchParams();
    if (options?.limit) params.set('limit', String(options.limit));
    if (options?.offset) params.set('offset', String(options.offset));
    if (options?.siteId) params.set('site_id', options.siteId);
    if (options?.eventTypes && options.eventTypes.length > 0) {
      params.set('event_types', options.eventTypes.join(','));
    }

    const query = params.toString() ? `?${params.toString()}` : '';
    return this.request('GET', `/account/credit-ledger${query}`, undefined);
  }

  async getAccountCreditTrend(
    options: { window: PortalCreditTrendWindow; siteId?: string }
  ): Promise<PortalEnvelope<PortalCreditTrendPayload>> {
    const params = new URLSearchParams({ window: options.window });
    if (options.siteId) params.set('site_id', options.siteId);
    return this.request('GET', `/account/credit-trend?${params.toString()}`, undefined);
  }

  async getAccountCreditEvents(options: {
    window: PortalCreditEventWindow;
    siteId?: string;
    feature?: PortalCreditEventFeature;
    limit?: number;
    offset?: number;
    startAt?: string;
    endAt?: string;
  }): Promise<PortalEnvelope<PortalCreditEventsPayload>> {
    const params = new URLSearchParams({ window: options.window });
    if (options.siteId) params.set('site_id', options.siteId);
    if (options.feature) params.set('feature', options.feature);
    if (options.limit) params.set('limit', String(options.limit));
    if (options.offset) params.set('offset', String(options.offset));
    if (options.startAt) params.set('start_at', options.startAt);
    if (options.endAt) params.set('end_at', options.endAt);
    return this.request('GET', `/account/credit-events?${params.toString()}`, undefined);
  }

  async getAccountCreditEventBuckets(options: {
    bucket: PortalCreditEventBucketSize;
    window: PortalCreditEventWindow;
    siteId?: string;
    feature?: PortalCreditEventFeature;
    limit?: number;
    offset?: number;
    startAt?: string;
    endAt?: string;
  }): Promise<PortalEnvelope<PortalCreditEventBucketsPayload>> {
    const params = new URLSearchParams({ bucket: options.bucket, window: options.window });
    if (options.siteId) params.set('site_id', options.siteId);
    if (options.feature) params.set('feature', options.feature);
    if (options.limit) params.set('limit', String(options.limit));
    if (options.offset) params.set('offset', String(options.offset));
    if (options.startAt) params.set('start_at', options.startAt);
    if (options.endAt) params.set('end_at', options.endAt);
    return this.request('GET', `/account/credit-event-buckets?${params.toString()}`, undefined);
  }

  async getAccountCreditEventDays(options: {
    window: PortalCreditEventDayWindow;
    timezone: string;
    siteId?: string;
    feature?: PortalCreditEventFeature;
    limit?: number;
    offset?: number;
  }): Promise<PortalEnvelope<PortalCreditEventDaysPayload>> {
    const params = new URLSearchParams({ window: options.window, tz: options.timezone });
    if (options.siteId) params.set('site_id', options.siteId);
    if (options.feature) params.set('feature', options.feature);
    if (options.limit) params.set('limit', String(options.limit));
    if (options.offset) params.set('offset', String(options.offset));
    return this.request('GET', `/account/credit-event-days?${params.toString()}`, undefined);
  }

  async listCreditPacks(siteId: string): Promise<PortalEnvelope<PortalCreditPackCatalogPayload>> {
    return this.request('GET', `/sites/${siteId}/credit-packs`, undefined);
  }

  async listAccountCreditPacks(): Promise<PortalEnvelope<PortalCreditPackCatalogPayload>> {
    return this.request('GET', '/account/credit-packs', undefined);
  }

  async listPaymentOrders(
    siteId: string,
    options?: { statusGroup?: PortalPaymentOrderStatusGroup; limit?: number; offset?: number }
  ): Promise<PortalEnvelope<PortalPaymentOrderListPayload>> {
    const params = new URLSearchParams();
    if (options?.statusGroup) params.set('status_group', options.statusGroup);
    if (options?.limit) params.set('limit', String(options.limit));
    if (options?.offset) params.set('offset', String(options.offset));

    const query = params.toString() ? `?${params.toString()}` : '';
    return this.request('GET', `/sites/${siteId}/payment-orders${query}`, undefined);
  }

  async listAccountPaymentOrders(
    options?: { statusGroup?: PortalPaymentOrderStatusGroup; limit?: number; offset?: number }
  ): Promise<PortalEnvelope<PortalPaymentOrderListPayload>> {
    const params = new URLSearchParams();
    if (options?.statusGroup) params.set('status_group', options.statusGroup);
    if (options?.limit) params.set('limit', String(options.limit));
    if (options?.offset) params.set('offset', String(options.offset));

    const query = params.toString() ? `?${params.toString()}` : '';
    return this.request('GET', `/account/payment-orders${query}`, undefined);
  }

  async getAccountPaymentOrder(
    orderId: string
  ): Promise<PortalEnvelope<{ order: PortalPaymentOrder }>> {
    return this.request(
      'GET',
      `/account/payment-orders/${encodeURIComponent(orderId)}`,
      undefined
    );
  }

  async cancelAccountPaymentOrder(
    orderId: string
  ): Promise<PortalEnvelope<{ order: PortalPaymentOrder }>> {
    return this.request(
      'POST',
      `/account/payment-orders/${encodeURIComponent(orderId)}/cancellation`,
      {}
    );
  }

  async listSupportRequests(
    options?: { status?: string; limit?: number; offset?: number }
  ): Promise<PortalEnvelope<PortalSupportRequestListPayload>> {
    const params = new URLSearchParams();
    if (options?.status) params.set('status', options.status);
    if (options?.limit) params.set('limit', String(options.limit));
    if (options?.offset) params.set('offset', String(options.offset));

    const query = params.toString() ? `?${params.toString()}` : '';
    return this.request('GET', `/support-requests${query}`, undefined);
  }

  async createSupportRequest(
    payload: CreatePortalSupportRequestPayload
  ): Promise<PortalEnvelope<{ request: PortalSupportRequest }>> {
    return this.request('POST', '/support-requests', payload);
  }

  async getSupportRequest(requestId: string): Promise<PortalEnvelope<PortalSupportRequestDetailPayload>> {
    return this.request('GET', `/support-requests/${requestId}`, undefined);
  }

  async createSupportRequestMessage(
    requestId: string,
    payload: CreatePortalSupportRequestMessagePayload
  ): Promise<PortalEnvelope<{
    request: PortalSupportRequest;
    message: PortalSupportRequestMessage;
    attachments?: PortalSupportRequestAttachment[];
  }>> {
    return this.request('POST', `/support-requests/${requestId}/messages`, payload);
  }

  async createSupportRequestAttachment(
    requestId: string,
    payload: CreatePortalSupportRequestAttachmentPayload
  ): Promise<PortalEnvelope<{ request: PortalSupportRequest; attachment: PortalSupportRequestAttachment }>> {
    return this.request('POST', `/support-requests/${requestId}/attachments`, payload);
  }

  async getSupportRequestAttachment(
    requestId: string,
    attachmentId: string
  ): Promise<PortalEnvelope<{ attachment: PortalSupportRequestAttachment }>> {
    return this.request(
      'GET',
      `/support-requests/${requestId}/attachments/${attachmentId}`,
      undefined
    );
  }

  async deleteSupportRequestAttachment(
    requestId: string,
    attachmentId: string
  ): Promise<PortalEnvelope<{ request: PortalSupportRequest; attachment: PortalSupportRequestAttachment }>> {
    return this.request(
      'DELETE',
      `/support-requests/${requestId}/attachments/${attachmentId}`,
      undefined
    );
  }

  async submitSupportRequestFeedback(
    requestId: string,
    payload: SubmitPortalSupportRequestFeedbackPayload
  ): Promise<PortalEnvelope<{ request: PortalSupportRequest; feedback: PortalSupportRequestFeedback }>> {
    return this.request('POST', `/support-requests/${requestId}/feedback`, payload);
  }

  async createCreditPackOrder(
    siteId: string,
    packId: string,
    provider = 'alipay'
  ): Promise<PortalEnvelope<PortalCreditPackOrderPayload>> {
    return this.request(
      'POST',
      `/sites/${siteId}/credit-pack-orders`,
      { pack_id: packId, provider }
    );
  }

  async createAccountCreditPackOrder(
    packId: string,
    provider = 'alipay'
  ): Promise<PortalEnvelope<PortalCreditPackOrderPayload>> {
    return this.request(
      'POST',
      '/account/credit-pack-orders',
      { pack_id: packId, provider }
    );
  }

  async listAccountPlanOffers(): Promise<PortalEnvelope<PortalPlanOfferListPayload>> {
    return this.request('GET', '/account/plan-offers', undefined);
  }

  async startPlanTrial(tierId: 'plus' | 'pro'): Promise<PortalEnvelope<PortalPlanTrialPayload>> {
    return this.request('POST', '/account/plan-trials', { tier_id: tierId });
  }

  async createSubscriptionOrder(
    offerId: string,
    provider = 'alipay'
  ): Promise<PortalEnvelope<PortalSubscriptionOrderPayload>> {
    return this.request(
      'POST',
      '/account/subscription-orders',
      { offer_id: offerId, provider }
    );
  }

  async cancelSubscriptionOrder(
    subscriptionOrderId: string
  ): Promise<PortalEnvelope<PortalSubscriptionOrderPayload>> {
    return this.request(
      'DELETE',
      `/account/subscription-orders/${encodeURIComponent(subscriptionOrderId)}`,
      undefined
    );
  }

  async scheduleFreeDowngrade(): Promise<PortalEnvelope<{
    scheduled_tier_id: 'free';
    scheduled_change_at: string;
  }>> {
    return this.request('POST', '/account/free-downgrade', {});
  }

  /**
   * 获取审计摘要
   * GET /portal/v1/sites/{siteId}/audit-summary
   */
  async getAuditSummary(siteId: string): Promise<PortalEnvelope<PortalAuditSummary>> {
    return this.request('GET', `/sites/${siteId}/audit-summary`, undefined);
  }

  async getAccountAuditSummary(siteId?: string): Promise<PortalEnvelope<PortalAuditSummary>> {
    const query = siteId ? `?site_id=${encodeURIComponent(siteId)}` : '';
    return this.request('GET', `/account/audit-summary${query}`, undefined);
  }

  /**
   * 获取审计事件列表
   * GET /portal/v1/sites/{siteId}/audit-events
   */
  async listAuditEvents(
    siteId: string,
    options?: {
      eventKind?: string;
      outcome?: string;
      limit?: number;
    }
  ): Promise<PortalEnvelope<PortalAuditEventList>> {
    const params = new URLSearchParams();
    if (options?.eventKind) params.set('event_kind', options.eventKind);
    if (options?.outcome) params.set('outcome', options.outcome);
    if (options?.limit) params.set('limit', String(options.limit));

    const query = params.toString() ? `?${params.toString()}` : '';
    return this.request('GET', `/sites/${siteId}/audit-events${query}`, undefined);
  }

  async listAccountAuditEvents(
    options?: {
      eventKind?: string;
      outcome?: string;
      limit?: number;
      siteId?: string;
    }
  ): Promise<PortalEnvelope<PortalAuditEventList>> {
    const params = new URLSearchParams();
    if (options?.eventKind) params.set('event_kind', options.eventKind);
    if (options?.outcome) params.set('outcome', options.outcome);
    if (options?.limit) params.set('limit', String(options.limit));
    if (options?.siteId) params.set('site_id', options.siteId);

    const query = params.toString() ? `?${params.toString()}` : '';
    return this.request('GET', `/account/audit-events${query}`, undefined);
  }

  /**
   * 获取账单快照列表
   * GET /portal/v1/sites/{siteId}/billing-snapshots
   */
  async listBillingSnapshots(siteId: string): Promise<PortalEnvelope<{
    site_id?: string;
    items: PortalBillingSnapshot[];
  }>> {
    return this.request('GET', `/sites/${siteId}/billing-snapshots`, undefined);
  }

  /**
   * 获取账单对账信息
   * GET /portal/v1/sites/{siteId}/billing-snapshots/reconciliation
   */
  async getBillingReconciliation(siteId: string): Promise<PortalEnvelope<PortalBillingReconciliation>> {
    return this.request('GET', `/sites/${siteId}/billing-snapshots/reconciliation`, undefined);
  }

  async getAccountUsageSummary(siteId?: string): Promise<PortalEnvelope<PortalUsageSummaryPayload>> {
    const query = siteId ? `?site_id=${encodeURIComponent(siteId)}` : '';
    return this.request('GET', `/account/usage-summary${query}`, undefined);
  }

  async getAccountSiteKnowledgeUsage(): Promise<PortalEnvelope<PortalAccountSiteKnowledgeUsagePayload>> {
    return this.request('GET', '/account/site-knowledge-usage', undefined);
  }

  async getAccountSiteKnowledgeUsageByType(
    sourceType: PortalSiteKnowledgeUsageSourceType
  ): Promise<PortalEnvelope<PortalSiteKnowledgeUsagePayload>> {
    const query = sourceType === 'text' ? '' : `?source_type=${encodeURIComponent(sourceType)}`;
    return this.request('GET', `/account/site-knowledge-usage${query}`, undefined);
  }

  async getUsageBundle(options?: { siteId?: string }): Promise<PortalUsageBundle> {
    const [usageResponse, entitlementsResponse] = await Promise.all([
      this.getAccountUsageSummary(options?.siteId),
      this.getAccountEntitlements(),
    ]);
    return {
      usage: usageResponse.data,
      entitlements: entitlementsResponse.data,
    };
  }

  async getAccountCommercialBundle(): Promise<PortalCommercialBundle> {
    const [entitlementsResponse, creditPacksResponse, planOffersResponse] = await Promise.all([
      this.getAccountEntitlements(),
      this.listAccountCreditPacks(),
      this.listAccountPlanOffers(),
    ]);
    return {
      entitlements: entitlementsResponse.data,
      creditPacks: creditPacksResponse.data,
      planOffers: planOffersResponse.data,
    };
  }

  async getAuditBundle(
    options?: {
      eventKind?: string;
      outcome?: string;
      limit?: number;
      siteId?: string;
    }
  ): Promise<PortalAuditBundle> {
    const [summaryResponse, eventsResponse] = await Promise.all([
      this.getAccountAuditSummary(options?.siteId),
      this.listAccountAuditEvents(options),
    ]);
    return {
      summary: summaryResponse.data,
      events: eventsResponse.data.items || [],
    };
  }

  async getSiteDiagnostics(siteId: string): Promise<PortalEnvelope<PortalSiteDiagnostics>> {
    return this.request('GET', `/sites/${siteId}/diagnostics`, undefined);
  }

}

// ============================================
// 单例实例
// ============================================

export const portalClient = new PortalClient();

export default PortalClient;
