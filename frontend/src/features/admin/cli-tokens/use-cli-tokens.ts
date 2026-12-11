'use client';

import { useCallback, useEffect, useState } from 'react';
import { createApiClient } from '@/lib/api-client';
import { ApiError } from '@/lib/errors';
import {
  type AdminCliToken,
  type IssuedAdminCliToken,
  readAdminCliTokens,
  readIssuedAdminCliToken,
} from './contracts';

const adminCliTokensClient = createApiClient({
  cache: 'no-store',
  idempotencyPrefix: 'admin_cli_tokens',
});

const CREDENTIAL_ENDPOINT = '/api/admin/cli-tokens';

function errorCodeOf(error: unknown): string {
  return error instanceof ApiError ? error.errorCode : 'admin.cli_tokens.error_generic';
}

export function useCliTokens() {
  const [tokens, setTokens] = useState<AdminCliToken[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [errorCode, setErrorCode] = useState('');
  const [issued, setIssued] = useState<IssuedAdminCliToken | null>(null);

  const load = useCallback(async (signal?: AbortSignal) => {
    setLoading(true);
    setErrorCode('');
    try {
      const response = await adminCliTokensClient.request<unknown>(CREDENTIAL_ENDPOINT, {
        cache: 'no-store',
        signal,
      });
      setTokens(readAdminCliTokens(response.data));
    } catch (error) {
      if (signal?.aborted) return;
      setErrorCode(errorCodeOf(error));
    } finally {
      if (!signal?.aborted) setLoading(false);
    }
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const issue = useCallback(async (label: string): Promise<boolean> => {
    setBusy(true);
    setErrorCode('');
    try {
      const response = await adminCliTokensClient.request<unknown>(CREDENTIAL_ENDPOINT, {
        method: 'POST',
        body: { label },
        cache: 'no-store',
      });
      setIssued(readIssuedAdminCliToken(response.data));
      await load();
      return true;
    } catch (error) {
      setErrorCode(errorCodeOf(error));
      return false;
    } finally {
      setBusy(false);
    }
  }, [load]);

  const revoke = useCallback(async (tokenId: string): Promise<boolean> => {
    setBusy(true);
    setErrorCode('');
    try {
      await adminCliTokensClient.request<unknown>(
        `${CREDENTIAL_ENDPOINT}/${encodeURIComponent(tokenId)}/revoke`,
        { method: 'POST', body: {}, cache: 'no-store' }
      );
      await load();
      return true;
    } catch (error) {
      setErrorCode(errorCodeOf(error));
      return false;
    } finally {
      setBusy(false);
    }
  }, [load]);

  const clearIssued = useCallback(() => setIssued(null), []);

  return { tokens, loading, busy, errorCode, issued, clearIssued, reload: load, issue, revoke };
}
