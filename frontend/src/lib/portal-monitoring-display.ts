import type {
  PortalMonitoringOverviewAction,
  PortalMonitoringOverviewSummary,
} from '@/lib/portal-client';

type TranslateFn = (key: string, params?: Record<string, string>, fallback?: string) => string;

export type PortalMonitoringIssueCategory = 'connection' | 'quota' | 'knowledge' | 'service';
export type PortalServiceOperationStatus = 'active' | 'warning' | 'error' | 'inactive';

export function getPortalMonitoringIssueCategory(
  item: PortalMonitoringOverviewAction
): PortalMonitoringIssueCategory {
  const raw = `${item.source || ''} ${item.code || ''} ${item.title || ''}`.toLowerCase();
  if (raw.includes('quota') || raw.includes('usage')) return 'quota';
  if (raw.includes('vector') || raw.includes('knowledge') || raw.includes('site_search')) {
    return 'knowledge';
  }
  if (
    raw.includes('connection')
    || raw.includes('api_key')
    || raw.includes('activity')
  ) return 'connection';
  return 'service';
}

// Translate known evidence codes; never infer a live outage from a historical warning.
const CUSTOMER_ISSUE_GUIDANCE: Record<string, { kind: string; title: string; detail: string; wordpress?: boolean }> = {
  'site_monitoring.connection_credential_missing': {
    kind: 'credential', title: 'No active site connection credential', wordpress: true,
    detail: 'Cloud has no active connection credential for this site; Cloud requests may fail. Open WordPress admin, check the Cloud Addon connection and reconnect there. Then return here and recheck the status. If reconnecting fails, submit a ticket.',
  },
  'site_monitoring.api_key_expiring': {
    kind: 'expiry', title: 'Site connection credential expires soon', wordpress: true,
    detail: 'An active connection credential expires within 7 days. Open WordPress admin and check the Cloud Addon connection before expiry. If it offers no renewal or reconnect option, contact support; refreshing this page does not renew the credential.',
  },
  'site_monitoring.api_key_stale': {
    kind: 'unused', title: 'Site connection has not been used recently', wordpress: true,
    detail: 'The site credential has not been used for more than 7 days. This alone does not prove a disconnection. If this site is still in use, open WordPress admin and check the Cloud Addon connection, then recheck here. If it should be reporting but is not, submit a ticket.',
  },
  'site_monitoring.no_activity': {
    kind: 'no_activity', title: 'No Cloud activity recorded for this site', wordpress: true,
    detail: 'The site has a connection credential, but Cloud has not recorded activity. Open WordPress admin and check the Cloud Addon connection. Return here to recheck; if a connected site still does not report activity, submit a ticket.',
  },
  'site_monitoring.runtime_success_rate': {
    kind: 'runtime', title: 'Service success rate needs attention',
    detail: 'Some AI requests failed in the monitoring period. Historical failures do not confirm a current outage. If your WordPress task still fails, submit a ticket with the task and time. Recheck only reads the latest records; it does not retry AI requests.',
  },
  'site_monitoring.media_failures': {
    kind: 'media', title: 'Media processing failures were recorded',
    detail: 'Media processing failures were recorded in the monitoring period. New media processing is paused. If an existing result is affected, contact support with the item and time; rechecking does not restart processing.',
  },
};

export function isPortalWordPressConnectionAction(item: PortalMonitoringOverviewAction | null): boolean {
  return Boolean(item && CUSTOMER_ISSUE_GUIDANCE[item.code]?.wordpress);
}

export function getPortalCustomerIssueTitle(
  item: PortalMonitoringOverviewAction,
  t: TranslateFn
): string {
  const guidance = CUSTOMER_ISSUE_GUIDANCE[item.code];
  if (guidance) return t(`portal.monitoring.guidance_${guidance.kind}_title`, {}, guidance.title);
  const category = getPortalMonitoringIssueCategory(item);
  const raw = `${item.title || ''} ${item.code || ''}`.toLowerCase();
  if (category === 'connection') {
    return t('portal.monitoring.customer_issue_connection_activity', {}, 'Site connection needs attention');
  }
  if (category === 'quota') {
    return t('portal.monitoring.quota_pressure', {}, 'Usage pressure');
  }
  if (category === 'knowledge') {
    return t('portal.vector_obs.status_attention', {}, 'Knowledge status needs confirmation');
  }
  if (raw.includes('runtime') || raw.includes('success')) {
    return t('portal.monitoring.customer_issue_service_success', {}, 'Service success rate needs attention');
  }
  return t('portal.monitoring.customer_issue_general', {}, 'Service item needs attention');
}

export function getPortalCustomerIssueDetail(
  item: PortalMonitoringOverviewAction,
  t: TranslateFn
): string {
  const guidance = CUSTOMER_ISSUE_GUIDANCE[item.code];
  if (guidance) return t(`portal.monitoring.guidance_${guidance.kind}_detail`, {}, guidance.detail);
  const category = getPortalMonitoringIssueCategory(item);
  if (category === 'quota') {
    return t(
      'portal.monitoring.quota_evidence_attention',
      {},
      'Usage is near or over the current package limit.'
    );
  }
  return t(
    'portal.monitoring.customer_issue_detail',
    {},
    'The exact cause is not identified here. Recheck to read the latest records. If the warning remains or an operation fails, submit a ticket with the site name, operation and time.'
  );
}

export function hasPortalQuotaPressure(
  overview: PortalMonitoringOverviewSummary
): boolean {
  const pressureKey = overview.quota.top_pressure;
  if (pressureKey === 'none') return false;
  const metric = overview.quota[pressureKey];
  return metric.over_limit || metric.usage_ratio >= 0.9;
}

export function isPortalActionableServiceIssue(
  item: PortalMonitoringOverviewAction,
): boolean {
  return getPortalMonitoringIssueCategory(item) !== 'knowledge';
}

export function getPortalServiceOperationStatus(
  overview: PortalMonitoringOverviewSummary
): PortalServiceOperationStatus {
  if (overview.health.status === 'inactive') return 'inactive';

  // Quiet default: only actionable service/connection items drive customer status.
  // Soft component scores (e.g. runtime latency) without action_required stay silent.
  const serviceActions = overview.action_required.filter(
    (item) => getPortalMonitoringIssueCategory(item) !== 'quota' && isPortalActionableServiceIssue(item)
  );
  if (serviceActions.some((item) => item.severity === 'error')) return 'error';
  if (serviceActions.length > 0) return 'warning';
  return 'active';
}

export function hasPortalServiceAttention(
  overview: PortalMonitoringOverviewSummary
): boolean {
  return getPortalServiceOperationStatus(overview) !== 'active'
    || hasPortalQuotaPressure(overview);
}
