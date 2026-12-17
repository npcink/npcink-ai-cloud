import type { NextRequest } from 'next/server';
import { getPublicBaseUrl, isMiniDevHost, isMiniDevRequestHost } from '@/lib/env';

function usableHost(hostname: string): boolean {
  const host = hostname.trim().toLowerCase();
  return isMiniDevHost(host) && host !== '0.0.0.0';
}

function allowedOrigin(value: string | null): string | null {
  if (!value) return null;
  try {
    const url = new URL(value);
    return usableHost(url.hostname) ? url.origin : null;
  } catch {
    return null;
  }
}

// Redirect origin only. Both login routes must independently gate the incoming Host.
export function resolveExternalOrigin(request: NextRequest): string {
  const publicBaseUrl = getPublicBaseUrl();
  const explicit = allowedOrigin(request.nextUrl.searchParams.get('origin'))
    || allowedOrigin(request.headers.get('origin'))
    || allowedOrigin(request.headers.get('referer'));
  if (explicit) return explicit;

  const proto = request.headers.get('x-forwarded-proto') || request.nextUrl.protocol.replace(/:$/, '') || 'http';
  for (const header of ['x-forwarded-host', 'host']) {
    const value = String(request.headers.get(header) || '').trim().toLowerCase();
    if (!value || !isMiniDevRequestHost(value)) continue;
    const firstHost = value.split(',')[0]?.trim() || '';
    if (usableHost(firstHost.split(':')[0]?.trim() || '')) return `${proto}://${firstHost}`;
  }

  try {
    if (usableHost(request.nextUrl.hostname)) return request.nextUrl.origin;
  } catch {
    // Fall back to the configured public URL.
  }
  return allowedOrigin(publicBaseUrl) ?? publicBaseUrl;
}
