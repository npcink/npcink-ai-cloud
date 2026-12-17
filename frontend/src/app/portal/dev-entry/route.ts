import { NextRequest, NextResponse } from 'next/server';
import { appendForwardHeaders, buildBackendUrl, buildForwardedRequestHeaders } from '@/app/api/admin/_shared';
import { resolveExternalOrigin } from '@/lib/dev-entry-origin';
import { getDevPortalEmail, isMiniDevEntryEnabledForHost } from '@/lib/env';
import { parsePortalSecondFactorRequired } from '@/lib/portal-auth-wire';

type LoginCodeResponse = {
  data?: {
    code?: string;
  };
  error_code?: string;
};

type VerifyResponse = {
  data?: unknown;
  error_code?: string;
};

function buildDeniedRedirect(request: NextRequest, errorCode: string): NextResponse {
  const response = NextResponse.redirect(
    new URL(`/portal/login?error=${encodeURIComponent(errorCode)}`, resolveExternalOrigin(request)),
    303
  );
  response.headers.set('Cache-Control', 'no-store');
  return response;
}

function resolveRedirectPath(request: NextRequest): string {
  const requestedRedirect = String(request.nextUrl.searchParams.get('redirect') || '').trim();
  if (!requestedRedirect.startsWith('/portal')) {
    return '/portal';
  }
  return requestedRedirect;
}

export async function GET(request: NextRequest) {
  // The preview proxy preserves the external request host in Host.
  if (!isMiniDevEntryEnabledForHost(request.headers.get('host'))) {
    return buildDeniedRedirect(request, 'auth.dev_entry_disabled');
  }

  const email = getDevPortalEmail();
  const resolvedOrigin = resolveExternalOrigin(request);
  const resolvedOriginUrl = new URL(resolvedOrigin);
  const requestHeaders = buildForwardedRequestHeaders(request, {
    Accept: 'application/json',
    'Content-Type': 'application/json',
    'X-Npcink-Debug-Portal-Link': '1',
    Host: resolvedOriginUrl.host,
    'X-Forwarded-Host': resolvedOriginUrl.host,
    'X-Forwarded-Proto': resolvedOriginUrl.protocol.replace(/:$/, ''),
    Origin: resolvedOrigin,
    Referer: `${resolvedOrigin}/`,
  });

  let codeResponse: Response;
  try {
    codeResponse = await fetch(buildBackendUrl('/portal/v1/auth/code/request'), {
      method: 'POST',
      headers: requestHeaders,
      body: JSON.stringify({ email }),
      cache: 'no-store',
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(12_000)]),
    });
  } catch {
    return buildDeniedRedirect(request, 'auth.dev_portal_unreachable');
  }

  const codePayload = (await codeResponse.json().catch(() => ({}))) as LoginCodeResponse;
  const code = String(codePayload?.data?.code || '').trim();
  if (!codeResponse.ok || !code) {
    return buildDeniedRedirect(
      request,
      String(codePayload?.error_code || 'auth.dev_portal_code_unavailable')
    );
  }

  let verifyResponse: Response;
  try {
    verifyResponse = await fetch(buildBackendUrl('/portal/v1/auth/code/verify'), {
      method: 'POST',
      headers: buildForwardedRequestHeaders(request, {
        Accept: 'application/json',
        'Content-Type': 'application/json',
        Host: resolvedOriginUrl.host,
        'X-Forwarded-Host': resolvedOriginUrl.host,
        'X-Forwarded-Proto': resolvedOriginUrl.protocol.replace(/:$/, ''),
        Origin: resolvedOrigin,
        Referer: `${resolvedOrigin}/`,
      }),
      body: JSON.stringify({ email, code }),
      cache: 'no-store',
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(12_000)]),
    });
  } catch {
    return buildDeniedRedirect(request, 'auth.dev_portal_verify_unreachable');
  }

  const verifyPayload = (await verifyResponse.json().catch(() => ({}))) as VerifyResponse;
  if (!verifyResponse.ok) {
    return buildDeniedRedirect(request, 'auth.dev_portal_verify_failed');
  }

  const challenge = parsePortalSecondFactorRequired(verifyPayload.data);
  const requestedRedirect = resolveRedirectPath(request);
  const redirectPath = challenge
    ? `/portal/challenge?redirect=${encodeURIComponent(requestedRedirect)}`
    : requestedRedirect;
  const redirectUrl = new URL(redirectPath, resolveExternalOrigin(request));
  const nextResponse = NextResponse.redirect(redirectUrl, 303);
  appendForwardHeaders(verifyResponse, nextResponse);
  nextResponse.headers.set('location', redirectUrl.toString());
  nextResponse.headers.set('Cache-Control', 'no-store');
  return nextResponse;
}
