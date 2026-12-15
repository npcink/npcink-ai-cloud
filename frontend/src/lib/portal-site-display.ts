import type { Site } from '@/lib/portal-client';

type SiteLike = Pick<Site, 'site_id' | 'name' | 'site_url'> & {
  status?: string;
  platform_kind?: string;
};

function normalizeString(value: unknown): string {
  return typeof value === 'string' ? value.trim() : '';
}

export function getPortalSiteUrl(site: SiteLike | null | undefined): string {
  if (!site) {
    return '';
  }

  return normalizeString(site.site_url);
}


export function getPortalSiteUrlDisplay(site: SiteLike | null | undefined, maxLen = 40): string {
  const siteUrl = getPortalSiteUrl(site);
  if (!siteUrl) {
    return '';
  }

  let display = siteUrl.trim();
  try {
    const normalized = display.includes('://') ? display : `https://${display}`;
    const url = new URL(normalized);
    const host = url.host;
    const path = url.pathname.replace(/\/+$/, '');
    display = path && path !== '/' ? `${host}${path}` : host;
    if (url.search) {
      display += url.search;
    }
  } catch {
    display = display.replace(/^https?:\/\//i, '').replace(/\/+$/, '');
  }

  if (display.length <= maxLen) {
    return display;
  }
  const keep = Math.max(12, maxLen - 1);
  return `${display.slice(0, keep)}…`;
}

export function getPortalSiteDisplayName(site: SiteLike | null | undefined): string {
  if (!site) {
    return '';
  }

  const siteName = normalizeString(site.name);
  if (siteName) {
    return siteName;
  }

  const siteUrl = getPortalSiteUrl(site);
  if (siteUrl) {
    return siteUrl;
  }

  return normalizeString(site.site_id);
}

export function getPortalSiteSecondaryLabel(site: SiteLike | null | undefined): string {
  if (!site) {
    return '';
  }

  const siteUrl = getPortalSiteUrl(site);
  if (siteUrl) {
    return siteUrl;
  }

  return normalizeString(site.site_id);
}

export function getVisiblePortalSites<T extends SiteLike>(sites: readonly T[] | null | undefined): T[] {
  return (sites || []).filter((site) => normalizeString(site.status).toLowerCase() !== 'archived');
}

export function portalSiteNeedsAttention(site: SiteLike | null | undefined): boolean {
  if (!site) {
    return true;
  }

  const status = normalizeString(site.status).toLowerCase();
  // An intentionally inactive binding is not a service incident. Its row
  // still says Inactive and retains the explicit activation/swap action.
  return (status !== 'active' && status !== 'inactive') || !getPortalSiteUrl(site);
}

/** Navigation only: no Cloud credentials or connection state leave the Portal. */
export function getPortalWordPressAdminUrl(site: SiteLike | null | undefined): string {
  if (site?.platform_kind !== 'wordpress') return '';
  try {
    const url = new URL(getPortalSiteUrl(site));
    if (!['http:', 'https:'].includes(url.protocol) || !url.hostname || url.username || url.password) {
      return '';
    }
    url.pathname = `${url.pathname.replace(/\/+$/, '')}/wp-admin/`;
    url.search = '';
    url.hash = '';
    return url.href;
  } catch {
    return '';
  }
}

export function siteConnectionLabel(
  site: Pick<Site, 'status'>,
  t: (key: string, params?: Record<string, string>, fallback?: string) => string,
): string {
  if (site.status === 'active') {
    return t('portal.sites.table_ready', {}, 'Connected');
  }
  if (site.status === 'inactive') {
    return t('portal.site_status_inactive', {}, 'Inactive');
  }
  if (site.status === 'provisioning') {
    return t('portal.site_status_provisioning', {}, 'Provisioning');
  }
  if (site.status === 'suspended') {
    return t('portal.site_status_suspended', {}, 'Suspended');
  }
  return t('portal.site_status_unknown', {}, 'Unknown');
}
