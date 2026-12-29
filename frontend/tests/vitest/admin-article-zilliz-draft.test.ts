import { afterEach, expect, it, vi } from 'vitest';
import { NextRequest } from 'next/server';

vi.mock('@/lib/env', () => ({ getApiBaseUrl: () => 'http://api:8000' }));
vi.mock('@/lib/server-env', () => ({ getInternalAuthToken: () => 'test-internal-token' }));
import { PUT } from '@/app/api/admin/[...path]/route';

afterEach(() => vi.unstubAllGlobals());

it.each([['vector-store', false], ['vector-store', true], ['delivery', false], ['delivery', true]] as const)(
  'forwards %s only with catalog management: %s', async (endpoint, allowed) => {
  const path = ['site-knowledge-vector-profile', endpoint];
  const body = JSON.stringify(endpoint === 'delivery' ? { kind: 'article', enabled: false } : {mode: 'article_draft', endpoint: 'https://test.zillizcloud.com', token: 'mock-only'});
  const backend = vi.fn(async (url: string, init: RequestInit) => {
    if (url.endsWith('/admin/session')) return Response.json({ status: 'ok', data: {
      principal_id: 'admin', identity_type: 'platform_admin', role: 'platform_admin',
      auth_mode: 'session', capabilities: { can_manage_catalog: allowed },
    } });
    expect(url).toBe(`http://api:8000/internal/admin/v1/${path.join('/')}`);
    expect(init.body).toBe(body);
    return Response.json({ status: 'ok', data: { article_draft: { token_configured: true } } });
  });
  vi.stubGlobal('fetch', backend);
  const request = new NextRequest(`https://cloud.test/api/admin/${path.join('/')}`, {
    method: 'PUT', headers: { cookie: 'npcink_admin_session_token=test', 'content-type': 'application/json' }, body,
  });
  const result = await PUT(request, { params: Promise.resolve({ path }) });
  expect(result.status).toBe(allowed ? 200 : 403);
  expect(backend).toHaveBeenCalledTimes(allowed ? 2 : 1);
  expect(await result.text()).not.toContain('mock-only');
});
