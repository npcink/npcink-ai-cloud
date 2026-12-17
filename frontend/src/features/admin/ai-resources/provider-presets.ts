import type { SupplierConnection } from './types';

export type ProviderExternalLinkItem = {
  key: 'website' | 'status' | 'docs';
  labelKey: string;
  fallback: string;
  href: string;
};

// Presentation only. The directory owns availability, order, transport and address.
export function referenceProviderLabel(id: string): string {
  switch (id) {
    case 'deepseek': return 'DeepSeek';
    case 'qwen': return 'Qwen';
    case 'siliconflow': return 'SiliconFlow';
    case 'ollama': return 'Ollama';
    default: return id;
  }
}

export function externalUrlValue(value: unknown): string {
  if (typeof value !== 'string') return '';
  const trimmed = value.trim();
  if (!trimmed) return '';
  try {
    const url = new URL(trimmed);
    return url.protocol === 'https:' || url.protocol === 'http:' ? url.toString() : '';
  } catch {
    return '';
  }
}

export function providerExternalLinkItems(values: {
  websiteUrl?: unknown;
  statusUrl?: unknown;
  docsUrl?: unknown;
}): ProviderExternalLinkItem[] {
  return [
    { key: 'website' as const, labelKey: 'provider_link_website', fallback: 'Website', href: externalUrlValue(values.websiteUrl) },
    { key: 'status' as const, labelKey: 'provider_link_status', fallback: 'Status', href: externalUrlValue(values.statusUrl) },
    { key: 'docs' as const, labelKey: 'provider_link_docs', fallback: 'Docs', href: externalUrlValue(values.docsUrl) },
  ].filter((item) => item.href);
}

export function providerReferenceLinksForConnection(connection: SupplierConnection): {
  websiteUrl?: unknown;
  statusUrl?: unknown;
  docsUrl?: unknown;
} {
  return {
    websiteUrl: connection.metadata?.website_url,
    statusUrl: connection.metadata?.status_url,
    docsUrl: connection.metadata?.docs_url,
  };
}

export function connectionExternalLinkItems(connection: SupplierConnection): ProviderExternalLinkItem[] {
  return providerExternalLinkItems(providerReferenceLinksForConnection(connection));
}
