import { ApiError, resolveUiErrorMessage } from './errors';
import { formatDate } from './utils';
import { readPortalRateLimitRetryAfterSeconds } from './retry-after';
import { classifyPortalWriteFailure, PortalWriteNotDispatchedError } from './portal-write-outcome';

type PortalTranslator = (
  key: string,
  params?: Record<string, string>,
  fallback?: string
) => string;

function readErrorDetail(details: unknown, key: string): string {
  if (!details || typeof details !== 'object' || Array.isArray(details)) {
    return '';
  }
  const value = (details as Record<string, unknown>)[key];
  return typeof value === 'string' ? value.trim() : '';
}

export function formatPortalErrorReference(error: unknown): string {
  if (!(error instanceof ApiError)) {
    return '';
  }
  return String(error.traceId || error.errorCode || '').trim();
}

export function formatPortalWriteErrorMessage(
  error: unknown,
  t: PortalTranslator,
  fallbackMessage: string
): string {
  const disposition = classifyPortalWriteFailure(error);
  if (error instanceof PortalWriteNotDispatchedError) {
    return error.reason === 'capacity'
      ? t('error.portal_write_not_started', undefined, 'Another change was not started. Check the changes awaiting confirmation first.')
      : t('error.portal_write_scope_changed', undefined, 'The context changed. Check the current page before starting again.');
  }
  if (disposition === 'outcome_unknown' || disposition === 'reconciliation_required') {
    return t(
      'error.portal_write_outcome_unknown',
      undefined,
      'Cloud could not confirm whether this change completed. Check the current record before trying again.'
    );
  }
  return formatPortalErrorMessage(error, t, fallbackMessage);
}

export function formatPortalErrorMessage(
  error: unknown,
  t: PortalTranslator,
  fallbackMessage: string
): string {
  if (error instanceof ApiError) {
    const transportStatus = error.statusCode || error.responseStatusCode || 0;
    const genericTransportError =
      error.errorCode.startsWith('proxy.')
      || [
        'client.non_json_response',
        'client.invalid_json_response',
        'client.invalid_envelope',
      ].includes(error.errorCode);
    if (genericTransportError && [502, 503, 504].includes(transportStatus)) {
      return t(
        'error.portal_service_temporarily_unavailable',
        undefined,
        'Cloud service is temporarily unavailable. Try again shortly or contact support if it continues.'
      );
    }
    switch (error.errorCode) {
      case 'service.portal_registration_closed':
        return t('portal.register.closed', undefined, 'Internal testing is in progress. Registration is limited to approved email addresses. Existing users can still sign in.');
      case 'portal.login_code_rate_limited':
      case 'portal.oauth_state_rate_limited':
      case 'portal.subscription_order_rate_limited':
      case 'portal.email_change_rate_limited': {
        const retryAfterSeconds = readPortalRateLimitRetryAfterSeconds(error);
        if (retryAfterSeconds > 0) {
          return t(
            'error.portal_rate_limited_retry',
            { seconds: String(retryAfterSeconds) },
            `Too many requests. Try again in ${retryAfterSeconds} seconds.`
          );
        }
        return t(
          'error.portal_rate_limited_unknown_wait',
          undefined,
          'Too many requests. Try again later.'
        );
      }
      case 'service.commercial_temporarily_paused':
        return t(
          'portal.billing.commercial_paused',
          undefined,
          'New purchases and trials are temporarily unavailable. Existing orders and benefits remain available.'
        );
      case 'auth.portal_login_code_invalid':
      case 'auth.portal_login_code_required':
      case 'auth.portal_email_change_code_invalid':
      case 'auth.portal_email_change_code_required':
        return t(
          'error.portal_login_code_invalid',
          undefined,
          'The verification code is invalid or expired. Request a new code and try again.'
        );
      case 'service.portal_email_change_same_email':
        return t(
          'portal.account.email_change_same_email',
          undefined,
          'This email is already your current login email.'
        );
      case 'service.portal_email_change_email_in_use':
        return t(
          'portal.account.email_change_email_in_use',
          undefined,
          'This email is already used by another Portal user.'
        );
      case 'auth.portal_session_required':
      case 'auth.portal_token_required':
        return t(
          'error.portal_sign_in_again',
          undefined,
          'Your portal session is missing or expired. Sign in again and reload this page.'
        );
      case 'auth.site_not_found':
        return t(
          'error.portal_site_not_found',
          undefined,
          'This site is not connected to your Cloud account, or the connection has been released.'
        );
      case 'auth.site_inactive':
        return t(
          'error.portal_site_inactive',
          undefined,
          'This site is connected, but Cloud service is currently inactive. Activate it in the Portal before using Cloud features.'
        );
      case 'auth.site_suspended':
        return t(
          'error.portal_site_suspended',
          undefined,
          'Cloud service for this site is suspended. Contact the platform administrator.'
        );
      case 'auth.site_not_ready':
        return t(
          'error.portal_site_not_ready',
          undefined,
          'Cloud service for this site is not ready yet. Try again shortly.'
        );
      case 'provider_connection.auth_failed':
        return t(
          'error.portal_connector_credential_invalid',
          undefined,
          'The site connection credential was rejected. Update the WordPress connector credential and try again.'
        );
      case 'provider_connection.network_error':
      case 'provider.unavailable':
      case 'service.entitlements_temporarily_unavailable':
        return t(
          'error.portal_service_temporarily_unavailable',
          undefined,
          'Cloud service is temporarily unavailable. Try again shortly or contact support if it continues.'
        );
      case 'media_recognition.media_capacity_exhausted':
        return t(
          'error.portal_media_capacity_exhausted',
          undefined,
          'Image knowledge capacity is full. Existing indexed images remain usable and refreshable. Remove unneeded index entries or change the package before adding new images.'
        );
      case 'commercial.quota_exceeded':
        return t(
          'error.portal_account_quota_exceeded',
          undefined,
          'This account has reached its current usage limit. Review account usage or upgrade the package before retrying.'
        );
      case 'auth.origin_required':
      case 'auth.origin_forbidden':
        return t(
          'error.portal_same_origin_required',
          undefined,
          'This browser request was rejected by same-origin protection. Reload the local portal page and try again.'
        );
      case 'service.portal_site_conflict':
      case 'service.site_account_binding_conflict':
        return t(
          'error.portal_site_owned_by_another_account',
          undefined,
          'This site is still connected to another account. Remove it from that Cloud account before trying to connect it here.'
        );
      case 'service.site_relink_cooldown_active': {
        const retryAfterAt = formatDate(readErrorDetail(error.details, 'retry_after_at'));
        return retryAfterAt
          ? t(
              'error.portal_site_relink_cooldown_active',
              { date: retryAfterAt },
              `This site cannot be connected to another account yet. Try again after ${retryAfterAt}. Free service and credits do not move with the site.`
            )
          : t(
              'error.portal_site_relink_cooldown_active_no_date',
              undefined,
              'This site cannot be connected to another account until its Cloud cooldown ends. Free service and credits do not move with the site.'
            );
      }
      case 'service.site_cross_account_relink_disabled':
        return t(
          'error.portal_site_cross_account_relink_disabled',
          undefined,
          'Cross-account site connections are currently unavailable. The same account may still reconnect this site.'
        );
      case 'service.site_relink_release_incomplete':
        return t(
          'error.portal_site_relink_release_incomplete',
          undefined,
          'Cloud could not confirm a complete site release. Reconnect with the previous account or contact support if the record looks wrong.'
        );
      default:
        return fallbackMessage;
    }
  }

  if (error instanceof Error) {
    return resolveUiErrorMessage(error, fallbackMessage);
  }

  return fallbackMessage;
}
