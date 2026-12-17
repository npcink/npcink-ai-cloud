import { NextRequest, NextResponse } from 'next/server';
import { appendForwardHeaders, buildBackendUrl, buildForwardedRequestHeaders } from '@/app/api/admin/_shared';
import { resolveExternalOrigin } from '@/lib/dev-entry-origin';
import { isMiniDevEntryEnabledForHost } from '@/lib/env';
import { getDevAdminKey } from '@/lib/server-env';

function buildDeniedRedirect(request: NextRequest, errorCode: string): NextResponse {
  const resolvedOrigin = resolveExternalOrigin(request);
  const response = NextResponse.redirect(
    new URL(`/admin/login?error=${encodeURIComponent(errorCode)}`, resolvedOrigin),
    303
  );
  response.headers.set('Cache-Control', 'no-store');
  return response;
}

function resolveRedirectPath(request: NextRequest): string {
  const requestedRedirect = String(request.nextUrl.searchParams.get('redirect') || '').trim();
  if (
    requestedRedirect !== '/admin' &&
    !requestedRedirect.startsWith('/admin/') &&
    !requestedRedirect.startsWith('/admin?') &&
    !requestedRedirect.startsWith('/admin#')
  ) {
    return '/admin';
  }
  return requestedRedirect;
}

export async function GET(request: NextRequest) {
  // The preview proxy preserves the external request host in Host.
  if (!isMiniDevEntryEnabledForHost(request.headers.get('host'))) {
    return buildDeniedRedirect(request, 'auth.dev_entry_disabled');
  }

  const resolvedOrigin = resolveExternalOrigin(request);
  const resolvedOriginUrl = new URL(resolvedOrigin);
  let response: Response;
  try {
    response = await fetch(buildBackendUrl('/admin/auth/login'), {
      method: 'POST',
      headers: buildForwardedRequestHeaders(request, {
        Accept: 'text/html,application/json',
        'Content-Type': 'application/json',
        Host: resolvedOriginUrl.host,
        'X-Forwarded-Host': resolvedOriginUrl.host,
        'X-Forwarded-Proto': resolvedOriginUrl.protocol.replace(/:$/, ''),
        Origin: resolvedOrigin,
        Referer: `${resolvedOrigin}/`,
      }),
      body: JSON.stringify({
        admin_key: getDevAdminKey(),
        redirect: resolveRedirectPath(request),
      }),
      redirect: 'manual',
      cache: 'no-store',
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(12_000)]),
    });
  } catch {
    return buildDeniedRedirect(request, 'auth.dev_entry_unreachable');
  }

  const redirectUrl = new URL(resolveRedirectPath(request), resolvedOrigin);
  const nextResponse = NextResponse.redirect(redirectUrl, 303);
  appendForwardHeaders(response, nextResponse);
  nextResponse.headers.set('location', redirectUrl.toString());
  nextResponse.headers.set('Cache-Control', 'no-store');
  return nextResponse;
}
