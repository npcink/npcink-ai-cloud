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
