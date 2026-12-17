type TranslateFn = (key: string, params?: Record<string, string>, fallback?: string) => string;

export function localizeTierLabel(t: TranslateFn, tierId: string, fallback?: string): string {
  switch (tierId) {
    case 'free':
      return t('admin.plan_tier_free', {}, fallback || 'Free');
    case 'pro':
      return t('admin.plan_tier_pro', {}, fallback || 'Pro');
    case 'plus':
      return t('admin.plan_tier_plus', {}, fallback || 'Plus');
    case 'agency':
      return t('admin.plan_tier_agency', {}, fallback || 'Agency');
    default:
      return fallback || tierId;
  }
}

export function localizePackageAlias(t: TranslateFn, tierId: string, fallback?: string): string {
  switch (tierId) {
    case 'free':
      return t('admin.plan_package_alias_free', {}, fallback || 'Free');
    case 'pro':
      return t('admin.plan_package_alias_pro', {}, fallback || 'Pro');
    case 'plus':
      return t('admin.plan_package_alias_plus', {}, fallback || 'Plus');
    case 'agency':
      return t('admin.plan_package_alias_agency', {}, fallback || 'Agency');
    default:
      return fallback || tierId;
  }
}

export function localizeUsageBand(t: TranslateFn, tierId: string, fallback?: string): string {
  switch (tierId) {
    case 'free':
      return t('admin.plan_usage_band_free', {}, fallback || '300 AI credits per month.');
    case 'pro':
      return t('admin.plan_usage_band_pro', {}, fallback || '10,000 AI credits and 30 Pro Nightly Inspection runs per month.');
    case 'plus':
      return t('admin.plan_usage_band_plus', {}, fallback || '3,000 AI credits per month.');
    case 'agency':
      return t('admin.plan_usage_band_agency', {}, fallback || '150,000 AI credits and 150 Pro Nightly Inspection runs per month.');
    default:
      return fallback || '';
  }
}

export function localizePositioning(t: TranslateFn, tierId: string, fallback?: string): string {
  switch (tierId) {
    case 'free':
      return t('admin.plan_positioning_free', {}, fallback || 'Conservative single-site package with a small monthly AI credit grant and separate resource boundaries.');
    case 'pro':
      return t('admin.plan_positioning_pro', {}, fallback || 'Commercial Pro package with normal hosted AI consumption controlled by monthly AI credits and separate resource boundaries.');
    case 'plus':
      return t('admin.plan_positioning_plus', {}, fallback || 'Entry paid Plus package for accounts that have outgrown Free but do not yet need full Pro monthly AI credit headroom.');
    case 'agency':
      return t('admin.plan_positioning_agency', {}, fallback || 'Commercial Agency package for custom or multi-site Cloud runtime detail with higher AI credit, batch, and resource headroom.');
    default:
      return fallback || '';
  }
}

export function localizeOperatorNote(t: TranslateFn, tierId: string, fallback?: string): string {
  switch (tierId) {
    case 'free':
      return t('admin.plan_operator_note_free', {}, fallback || 'Free limits high-cost AI consumption through monthly AI credits while keeping ordinary Cloud service usage reviewable.');
    case 'pro':
      return t('admin.plan_operator_note_pro', {}, fallback || 'Pro keeps ordinary usage broadly available while high-cost AI search, query, and generation paths spend AI credits.');
    case 'plus':
      return t('admin.plan_operator_note_plus', {}, fallback || 'Plus gives early paid accounts a controlled step up from Free while keeping Pro as the normal hosted AI package.');
    case 'agency':
      return t('admin.plan_operator_note_agency', {}, fallback || 'Agency represents custom/high-volume coverage; AI credits remain the primary high-cost consumption control.');
    default:
      return fallback || '';
  }
}

export function localizeFeatureGroup(t: TranslateFn, feature: string): string {
  switch (feature) {
    case 'Hosted runtime baseline':
      return t('admin.plan_feature_hosted_runtime_baseline', {}, feature);
    case 'Portal usage visibility':
      return t('admin.plan_feature_portal_usage_visibility', {}, feature);
    case 'Operator-managed subscription changes':
      return t('admin.plan_feature_operator_managed_subscription_changes', {}, feature);
    case 'Starter paid usage headroom':
      return t('admin.plan_feature_starter_paid_usage_headroom', {}, feature);
    case 'Hosted runtime + workflow coverage':
      return t('admin.plan_feature_hosted_runtime_workflow_coverage', {}, feature);
    case 'Automation-heavy usage':
      return t('admin.plan_feature_automation_heavy_usage', {}, feature);
    case 'Operator-led budget follow-up':
      return t('admin.plan_feature_operator_led_budget_follow_up', {}, feature);
    case 'Higher hosted concurrency':
      return t('admin.plan_feature_higher_hosted_concurrency', {}, feature);
    case 'Multi-site commercial headroom':
      return t('admin.plan_feature_multi_site_commercial_headroom', {}, feature);
    case 'Sustained workflow and automation operations':
      return t('admin.plan_feature_sustained_workflow_automation_operations', {}, feature);
    default:
      return feature;
  }
}

export function localizePlanName(t: TranslateFn, planId: string, name: string): string {
  if (planId === 'free' || name === 'Free') {
    return t('admin.plan_name_free', {}, name || 'Free');
  }
  if (name === 'Magick Cloud MVP Plan' || name === 'Npcink Cloud MVP Plan') {
    return t('admin.plan_name_magick_cloud_mvp', {}, name);
  }
  return name;
}

export function resolveAdminPackageLabel(
  t: TranslateFn,
  {
    planId,
    packageAlias,
    fallback,
  }: {
    planId?: string;
    packageAlias?: string;
    fallback?: string;
  }
): string {
  const raw = `${planId || ''} ${packageAlias || ''} ${fallback || ''}`.toLowerCase();
  if (raw.includes('agency')) {
    return localizePackageAlias(t, 'agency', fallback || packageAlias || 'Agency');
  }
  if (raw.includes('plus')) {
    return localizePackageAlias(t, 'plus', fallback || packageAlias || 'Plus');
  }
  if (raw.includes('pro')) {
    return localizePackageAlias(t, 'pro', fallback || packageAlias || 'Pro');
  }
  if (raw.includes('free')) {
    return localizePackageAlias(t, 'free', fallback || packageAlias || 'Free');
  }
  return fallback || packageAlias || planId || '';
}

export function localizePackageFitCue(
  t: TranslateFn,
  cue: { code: string; severity: string; cost_currency?: unknown }
) {
  const code = cue.code.startsWith('package_fit.') ? cue.code.slice('package_fit.'.length) : '';
  const severity = cue.severity === 'warning' || cue.severity === 'info' || cue.severity === 'ok'
    ? cue.severity
    : 'unknown';
  const budget = /^(max_(?:runs|tokens|cost_cny)_per_period)\.(too_conservative|too_wide)$/.exec(code);
  let key = 'unrecognized';
  let params: Record<string, string> = {};

  if (budget) {
    params = { dimension: t(`admin.package_fit.${budget[1]}`) };
    key = budget[2];
  } else {
    switch (code) {
      case 'shadow_cost_over_budget':
      case 'shadow_cost_headroom_high':
      case 'shadow_cost_evidence_incomplete':
        // The same cost codes can arrive from an older response with no proven CNY comparison.
        key = cue.cost_currency === 'CNY' ? code : 'cost_unit_unconfirmed';
        break;
      case 'within_band':
      case 'shadow_tokens_over_budget':
      case 'shadow_runs_over_budget':
      case 'cost_ceiling_missing':
      case 'no_published_version':
      case 'concurrency_too_wide':
        key = code;
        break;
    }
  }
  return {
    severity,
    severityLabel: t(`admin.package_fit.severity_${severity}`),
    title: t(`admin.package_fit.${key}_title`, params),
    detail: t(`admin.package_fit.${key}_detail`),
  };
}
