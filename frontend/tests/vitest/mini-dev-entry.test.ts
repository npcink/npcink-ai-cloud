import { NextRequest } from 'next/server';
import { resolveExternalOrigin } from '@/lib/dev-entry-origin';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { isMiniDevEntryEnabledForHost } from '@/lib/env';

afterEach(() => vi.unstubAllEnvs());

describe('mini-dev entry host gate', () => {
  it('allows the tunnel but requires an explicit allowlist entry for an external host', () => {
    vi.stubEnv('NEXT_PUBLIC_ENV', 'development');
    vi.stubEnv('NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST', '127.0.0.1,localhost');
    expect(isMiniDevEntryEnabledForHost('127.0.0.1:18010')).toBe(true);
    expect(isMiniDevEntryEnabledForHost('preview.example.test')).toBe(false);
    expect(isMiniDevEntryEnabledForHost(null)).toBe(false);

    vi.stubEnv('NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST', '127.0.0.1,localhost,preview.example.test');
    expect(isMiniDevEntryEnabledForHost('preview.example.test')).toBe(true);
  });

  it.each(['production', 'staging'])('denies even an allowed host in %s', (environment) => {
    vi.stubEnv('NEXT_PUBLIC_ENV', environment);
    vi.stubEnv('NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST', '127.0.0.1,localhost');
    expect(isMiniDevEntryEnabledForHost('localhost')).toBe(false);
  });
});


describe('shared development redirect origin', () => {
  it('keeps origin preference separate from permission to use the incoming host', () => {
    vi.stubEnv('NEXT_PUBLIC_ENV', 'test');
    vi.stubEnv('NEXT_PUBLIC_MINI_DEV_HOST_ALLOWLIST', '127.0.0.1,localhost,0.0.0.0');
    const request = new NextRequest('http://localhost:3000/?origin=http://localhost:4010', {
      headers: {
        host: 'external.example.test', origin: 'http://localhost:4020',
        referer: 'http://localhost:4030/path', 'x-forwarded-host': '127.0.0.1:4040',
      },
    });
    expect(isMiniDevEntryEnabledForHost(request.headers.get('host'))).toBe(false);
    expect(resolveExternalOrigin(request)).toBe('http://localhost:4010');
    request.nextUrl.searchParams.set('origin', 'http://0.0.0.0:4010');
    expect(resolveExternalOrigin(request)).toBe('http://localhost:4020');
    request.headers.set('origin', 'https://external.example.test');
    expect(resolveExternalOrigin(request)).toBe('http://localhost:4030');
    request.headers.set('referer', 'invalid');
    expect(resolveExternalOrigin(request)).toBe('http://127.0.0.1:4040');
    request.headers.delete('x-forwarded-host');
    expect(resolveExternalOrigin(request)).toBe('http://localhost:3000');
  });
});
