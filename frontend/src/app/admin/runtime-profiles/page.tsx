'use client';

import Link from 'next/link';
import { useRouter, useSearchParams } from 'next/navigation';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { AdminConfigurationRow, AdminConfigurationTable } from '@/components/admin/AdminConfigurationTable';
import { AdminHelpTip } from '@/components/admin/AdminHelpTip';
import { AdminContextDrawer } from '@/components/admin/AdminContextDrawer';
import { AdminDataTableFrame } from '@/components/admin/AdminDataTableFrame';
import { AdminMutationReceipt, type AdminMutationReceiptPayload } from '@/components/admin/AdminMutationReceipt';
import { AdminWorkbenchDialog } from '@/components/admin/AdminWorkbenchDialog';
import {
  BackofficeConfigurationHeader,
  BackofficeEmptyState,
  BackofficePageStack,
} from '@/components/backoffice/BackofficeScaffold';
import { BackofficeStatusBadge } from '@/components/backoffice/BackofficeStatusBadge';
import { LoadingFallback } from '@/components/ui/LoadingFallback';
import { ConfirmModal } from '@/components/ui/Modal';
import { useToast } from '@/components/ui/Toast';
import { useAdminNavigationGuard } from '@/hooks/useAdminNavigationGuard';
import { useLocale } from '@/contexts/LocaleContext';
import { createApiClient } from '@/lib/api-client';
import { adminWriteOutcomeUnknown } from '@/lib/admin-write-outcome';
import { ApiError, resolveUiErrorMessage } from '@/lib/errors';
import { formatDate } from '@/lib/utils';

const runtimeProfilesClient = createApiClient({ idempotencyPrefix: 'runtime_profiles' });
const MAX_VISIBLE_CANDIDATES = 80;
const SUPPORTED_EXECUTION_KINDS = new Set(['text', 'vision', 'image_generation']);
const SUPERSEDED_CONNECTOR_CONTRACT_FIELD = ['connector', 'contract', 'version'].join('_');
const MEDIA_RECOGNITION_PROFILE_UNAVAILABLE_ERROR = 'service_settings.media_recognition_profile_unavailable';
const DEFAULT_TEXT_PROFILE_ID = 'cloud.text-model-source';
const TEXT_MODEL_USE_PROFILE_IDS = new Set([DEFAULT_TEXT_PROFILE_ID, 'cloud.text-runtime']);
const DEFAULT_MODEL_PROFILE_IDS = [DEFAULT_TEXT_PROFILE_ID, 'cloud.vision-runtime', 'wp-ai.image-generation'];

type CapabilityEvidence = {
  state: string;
  source: string;
  revision: string;
  checked_at: string;
  error_code: string;
};

type ImageHostRepair = {
  instance_id: string;
  connection_id: string;
  probe_id: string;
  detected_host: string;
  status: 'pending' | 'approved';
};

type RuntimeInstance = {
  instance_id: string;
  provider_id: string;
  provider_display_name: string;
  adapter_type: string;
  model_id: string;
  endpoint_variant: string;
  region: string;
  health_status: string;
  health_observation: string;
  weight: number;
  capability_tags: string[];
  model_status: string;
  model_feature: string;
  upstream_model_id: string;
  catalog_source: string;
  upstream_status: string;
  vision_evidence: CapabilityEvidence | null;
  capability_evidence: Record<string, CapabilityEvidence>;
  image_host_repair: ImageHostRepair | null;
};

type ModelDiagnostic = {
  instance_id: string;
  provider_id: string;
  provider_display_name: string;
  model_id: string;
  reason: string;
};

type ProfileRun = {
  run_id: string;
  site_id: string;
  status: 'succeeded' | 'failed' | 'canceled';
  finished_at: string;
  model_id: string;
  fallback_used: boolean;
};

type RuntimeProfile = {
  profile_id: string;
  group_id: string;
  routing_intent: string;
  label: string;
  description: string;
  execution_kind: string;
  tasks: string[];
  candidate_instance_ids: string[];
  effective_candidate_instance_ids: string[];
  blocked_candidates: ModelDiagnostic[];
  latest_run?: ProfileRun | null;
  timeout_ms: number;
  max_timeout_ms: number;
  allow_fallback: boolean;
  max_retries: number;
  note: string;
  revision: string;
  updated_at: string;
  status: string;
  availability_state: 'active' | 'paused';
  platform_kind: 'wordpress';
  connector_id: 'wordpress_ai_connector';
};

type RuntimeProfilesData = {
  contract_version: 'cloud-hosted-runtime-profiles.v1';
  surface: 'admin_hosted_runtime_profiles';
  projection_kind: 'hosted_runtime_profile_configuration';
  owner: 'cloud_runtime';
  platform_kind: 'wordpress';
  connector_id: 'wordpress_ai_connector';
  operation_contract_version: 'wordpress_operation.v1';
  available_instances: {
    text: RuntimeInstance[];
    vision: RuntimeInstance[];
    image_generation: RuntimeInstance[];
  };
  profiles: RuntimeProfile[];
  unavailable_models: ModelDiagnostic[];
  read_only_profiles: Array<{
    profile_id: 'cloud.text-runtime';
    selection_mode: 'automatic';
    candidates: Array<{
      instance_id: string;
      provider_id: string;
      provider_display_name: string;
      model_id: string;
      upstream_model_id: string;
    }>;
  }>;
  receipt?: AdminMutationReceiptPayload | null;
};

type CapabilityProbeGroup = {
  attempts: number;
  verified: number;
  failed: number;
  success_rate: number;
};

type CapabilityProbeSummary = {
  window_minutes: number;
  generated_at: string;
  totals: CapabilityProbeGroup;
  by_capability: Array<CapabilityProbeGroup & { capability: string }>;
  by_instance: Array<CapabilityProbeGroup & { instance_id: string }>;
  recent_failures: Array<{
    instance_id: string;
    capability: string;
    state: string;
    error_code: string;
    checked_at: string;
  }>;
};

type CapabilityProbeEvidence = CapabilityEvidence & {
  capability: string;
  image_host_repair: ImageHostRepair | null;
};

type MediaRecognitionPolicyForm = {
  enabled: boolean;
  timezone: string;
  window_start: string;
  window_end: string;
  daily_limit: string;
};

type MediaRecognitionPolicySetting = {
  enabled: boolean;
  status: string;
  config: Record<string, unknown>;
};

type ServiceSettingsProjection = {
  settings: {
    media_recognition_policy: MediaRecognitionPolicySetting;
    platform_preferences: MediaRecognitionPolicySetting;
  };
};

const DEFAULT_MEDIA_RECOGNITION_POLICY: MediaRecognitionPolicyForm = {
  enabled: false,
  timezone: 'Asia/Shanghai',
  window_start: '01:00',
  window_end: '06:00',
  daily_limit: '100',
};

function normalizeImageHostRepair(value: unknown): ImageHostRepair | null {
  if (!value || typeof value !== 'object' || Array.isArray(value)) return null;
  const item = value as Partial<ImageHostRepair>;
  if ((item.status !== 'pending' && item.status !== 'approved')
    || !item.instance_id || !item.connection_id || !item.probe_id || !item.detected_host
    || [item.instance_id, item.connection_id, item.probe_id, item.detected_host].some((part) => typeof part !== 'string')) return null;
  return { instance_id: item.instance_id, connection_id: item.connection_id, probe_id: item.probe_id, detected_host: item.detected_host, status: item.status };
}

function normalizeRuntimeInstance(value: unknown): RuntimeInstance {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new TypeError('Hosted runtime instance must be an object.');
  }
  const item = value as Record<string, unknown>;
  const instanceId = String(item.instance_id || '').trim();
  const providerId = String(item.provider_id || '').trim();
  const modelId = String(item.model_id || '').trim();
  if (!instanceId || !providerId || !modelId) {
    throw new TypeError('Hosted runtime instance requires instance_id, provider_id, and model_id.');
  }
  return {
    instance_id: instanceId,
    provider_id: providerId,
    provider_display_name: String(item.provider_display_name || ''),
    adapter_type: String(item.adapter_type || ''),
    model_id: modelId,
    endpoint_variant: String(item.endpoint_variant || ''),
    region: String(item.region || ''),
    health_status: String(item.health_status || ''),
    health_observation: String(item.health_observation || ''),
    weight: Number(item.weight || 0),
    capability_tags: Array.isArray(item.capability_tags) ? item.capability_tags.map(String) : [],
    model_status: String(item.model_status || ''),
    model_feature: String(item.model_feature || ''),
    upstream_model_id: String(item.upstream_model_id || item.model_id || ''),
    catalog_source: String(item.catalog_source || ''),
    upstream_status: String(item.upstream_status || 'current'),
    image_host_repair: normalizeImageHostRepair(item.image_host_repair),
    vision_evidence: item.vision_evidence && typeof item.vision_evidence === 'object'
      ? {
        state: String((item.vision_evidence as Record<string, unknown>).state || ''),
        source: String((item.vision_evidence as Record<string, unknown>).source || ''),
        revision: String((item.vision_evidence as Record<string, unknown>).revision || ''),
        checked_at: String((item.vision_evidence as Record<string, unknown>).checked_at || ''),
        error_code: String((item.vision_evidence as Record<string, unknown>).error_code || ''),
      }
      : null,
    capability_evidence: item.capability_evidence && typeof item.capability_evidence === 'object'
      ? Object.fromEntries(Object.entries(item.capability_evidence as Record<string, unknown>).flatMap(([capability, raw]) => {
        if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return [];
        const evidence = raw as Record<string, unknown>;
        return [[capability, {
          state: String(evidence.state || ''),
          source: String(evidence.source || ''),
          revision: String(evidence.revision || ''),
          checked_at: String(evidence.checked_at || ''),
          error_code: String(evidence.error_code || ''),
        }]];
      }))
      : {},
  };
}

function normalizeProfileRun(value: unknown): ProfileRun | null | undefined {
  if (value === null) return null;
  if (!value || typeof value !== 'object') return undefined;
  const item = value as Record<string, unknown>;
  if (typeof item.run_id !== 'string' || !item.run_id || typeof item.site_id !== 'string' || !item.site_id
      || typeof item.finished_at !== 'string' || !Number.isFinite(Date.parse(item.finished_at))
      || (item.status !== 'succeeded' && item.status !== 'failed' && item.status !== 'canceled')) return undefined;
  return {
    run_id: item.run_id, site_id: item.site_id, status: item.status, finished_at: item.finished_at,
    model_id: typeof item.model_id === 'string' ? item.model_id : '', fallback_used: item.fallback_used === true,
  };
}

function instanceModelMatches(instance: Pick<RuntimeInstance, 'provider_id' | 'model_id' | 'upstream_model_id'>, model: string) {
  const input = model.trim().toLowerCase();
  const stored = instance.model_id.toLowerCase();
  return stored === input || instance.upstream_model_id.toLowerCase() === input
    || stored === `${instance.provider_id.toLowerCase()}/${input}`;
}

function profileCandidatePool(data: RuntimeProfilesData, profile: RuntimeProfile) {
  const available = profile.execution_kind === 'image_generation' ? data.available_instances.image_generation
    : profile.execution_kind === 'vision' ? [...data.available_instances.vision, ...data.available_instances.text]
    : [...data.available_instances.text, ...data.available_instances.vision];
  return available.filter((instance) => profile.profile_id === 'wp-ai.image-editing' ? instance.endpoint_variant === 'image_edits'
    : profile.profile_id === 'wp-ai.image-generation' ? instance.endpoint_variant !== 'image_edits' : true);
}

function normalizeRuntimeProfile(value: unknown): RuntimeProfile {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new TypeError('Hosted runtime profile must be an object.');
  }
  const item = value as Record<string, unknown>;
  if (item.platform_kind !== 'wordpress' || item.connector_id !== 'wordpress_ai_connector') {
    throw new TypeError('Hosted runtime profile identity does not match the WordPress connector contract.');
  }
  const profileId = String(item.profile_id || '').trim();
  if (!profileId) {
    throw new TypeError('Hosted runtime profile requires a non-empty profile_id.');
  }
  if (!Array.isArray(item.tasks) || !Array.isArray(item.candidate_instance_ids)) {
    throw new TypeError(`Hosted runtime profile ${profileId} requires tasks and candidate_instance_ids arrays.`);
  }
  if (item.tasks.some((task) => typeof task !== 'string' || !task.trim())) {
    throw new TypeError(`Hosted runtime profile ${profileId} requires non-empty string task identifiers.`);
  }
  const configuredIds = item.configured_candidate_instance_ids ?? item.candidate_instance_ids;
  const validIds = (ids: unknown): ids is string[] => Array.isArray(ids) && ids.length <= 2
    && ids.every((id) => typeof id === 'string' && id.trim());
  if (!validIds(configuredIds) || !validIds(item.candidate_instance_ids)) {
    throw new TypeError(`Hosted runtime profile ${profileId} requires at most two non-empty candidate identifiers.`);
  }
  const executionKind = String(item.execution_kind || '').trim();
  if (!SUPPORTED_EXECUTION_KINDS.has(executionKind)) {
    throw new TypeError(`Hosted runtime profile ${profileId} has an unsupported execution_kind.`);
  }
  return {
    profile_id: profileId,
    group_id: String(item.group_id || item.groupId || ''),
    routing_intent: String(item.routing_intent || ''),
    label: String(item.label || ''),
    description: String(item.description || ''),
    execution_kind: executionKind,
    tasks: item.tasks.map((task) => task.trim()),
    candidate_instance_ids: configuredIds.map((id) => id.trim()),
    effective_candidate_instance_ids: item.candidate_instance_ids.map((id) => id.trim()),
    blocked_candidates: normalizeDiagnostics(item.blocked_candidates),
    latest_run: normalizeProfileRun(item.latest_run),
    timeout_ms: Number(item.timeout_ms || 0),
    max_timeout_ms: Number(item.max_timeout_ms || 0),
    allow_fallback: Boolean(item.allow_fallback),
    max_retries: Number(item.max_retries || 0),
    note: String(item.note || ''),
    revision: String(item.revision || ''),
    updated_at: String(item.updated_at || ''),
    status: String(item.status || ''),
    availability_state: item.availability_state === 'paused' ? 'paused' : 'active',
    platform_kind: 'wordpress',
    connector_id: 'wordpress_ai_connector',
  };
}

function normalizeDiagnostics(value: unknown): ModelDiagnostic[] {
  if (value === undefined) return [];
  if (!Array.isArray(value)) throw new TypeError('Expected a model diagnostic list.');
  return value.map((item) => {
    if (!item || typeof item.reason !== 'string' || (!item.model_id && !item.instance_id)) {
      throw new TypeError('Model diagnostic requires an identifier and a reason.');
    }
    return {
      instance_id: String(item.instance_id || ''),
      provider_id: String(item.provider_id || ''),
      provider_display_name: String(item.provider_display_name || ''),
      model_id: String(item.model_id || ''),
      reason: item.reason,
    };
  });
}

function normalizeRuntimeProfilesData(value: unknown): RuntimeProfilesData {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new TypeError('Hosted runtime profile response is not an object.');
  }
  const data = value as Record<string, unknown>;
  if (SUPERSEDED_CONNECTOR_CONTRACT_FIELD in data) {
    throw new TypeError('Hosted runtime profile contract contains superseded connector contract identity.');
  }
  const expectedIdentity: Record<string, string> = {
    contract_version: 'cloud-hosted-runtime-profiles.v1',
    surface: 'admin_hosted_runtime_profiles',
    projection_kind: 'hosted_runtime_profile_configuration',
    owner: 'cloud_runtime',
    platform_kind: 'wordpress',
    connector_id: 'wordpress_ai_connector',
    operation_contract_version: 'wordpress_operation.v1',
  };
  for (const [field, expected] of Object.entries(expectedIdentity)) {
    if (data[field] !== expected) {
      throw new TypeError(`Hosted runtime profile contract identity mismatch: ${field}.`);
    }
  }
  if (!data.available_instances || typeof data.available_instances !== 'object' || Array.isArray(data.available_instances)) {
    throw new TypeError('Hosted runtime profile contract requires available_instances object.');
  }
  const available = data.available_instances as Record<string, unknown>;
  const requiredInstanceKinds = ['text', 'vision', 'image_generation'] as const;
  for (const kind of requiredInstanceKinds) {
    if (!Array.isArray(available[kind])) {
      throw new TypeError(`Hosted runtime profile contract requires available_instances.${kind} array.`);
    }
  }
  if (!Array.isArray(data.profiles)) {
    throw new TypeError('Hosted runtime profile contract requires profiles array.');
  }
  const profiles = data.profiles.map(normalizeRuntimeProfile);
  const profileIds = new Set<string>();
  for (const profile of profiles) {
    if (profileIds.has(profile.profile_id)) {
      throw new TypeError(`Hosted runtime profile_id is duplicated: ${profile.profile_id}.`);
    }
    profileIds.add(profile.profile_id);
  }
  const textModel = profiles.find((profile) => profile.profile_id === DEFAULT_TEXT_PROFILE_ID);
  for (const profile of profiles.filter(isTextModelUseDetail)) {
    if (!textModel) continue;
    const effective = profile.effective_candidate_instance_ids;
    const expected = textModel.effective_candidate_instance_ids;
    if (profile.candidate_instance_ids.join('\0') !== textModel.candidate_instance_ids.join('\0')
      || effective.join('\0') !== expected.join('\0')) {
      throw new TypeError('Text model usage does not match the configured text model.');
    }
  }
  const list = (key: typeof requiredInstanceKinds[number]) => (
    available[key] as unknown[]
  ).map(normalizeRuntimeInstance);
  return {
    contract_version: 'cloud-hosted-runtime-profiles.v1',
    surface: 'admin_hosted_runtime_profiles',
    projection_kind: 'hosted_runtime_profile_configuration',
    owner: 'cloud_runtime',
    platform_kind: 'wordpress',
    connector_id: 'wordpress_ai_connector',
    operation_contract_version: 'wordpress_operation.v1',
    available_instances: {
      text: list('text'),
      vision: list('vision'),
      image_generation: list('image_generation'),
    },
    profiles,
    unavailable_models: normalizeDiagnostics(data.unavailable_models),
    read_only_profiles: normalizeReadOnlyProfiles(data.read_only_profiles),
    receipt: data.receipt && typeof data.receipt === 'object'
      ? data.receipt as AdminMutationReceiptPayload
      : null,
  };
}

function normalizeReadOnlyProfiles(value: unknown): RuntimeProfilesData['read_only_profiles'] {
  if (value === undefined) return [];
  if (!Array.isArray(value)) throw new TypeError('Read-only runtime profiles must be an array.');
  return value.map((raw) => {
    if (!raw || raw.profile_id !== 'cloud.text-runtime' || raw.selection_mode !== 'automatic' || !Array.isArray(raw.candidates)) {
      throw new TypeError('Read-only runtime profile must describe the automatic cloud.text-runtime route.');
    }
    return {
      profile_id: 'cloud.text-runtime',
      selection_mode: 'automatic',
      candidates: raw.candidates.map((candidate: Record<string, unknown> | null) => {
        if (!candidate || !candidate.instance_id || !candidate.provider_id || !candidate.model_id) {
          throw new TypeError('Read-only candidate requires recorded routing identity.');
        }
        return {
          instance_id: String(candidate.instance_id),
          provider_id: String(candidate.provider_id),
          provider_display_name: String(candidate.provider_display_name || ''),
          model_id: String(candidate.model_id),
          upstream_model_id: String(candidate.upstream_model_id || candidate.model_id),
        };
      }),
    };
  });
}

function normalizeCapabilityProbeSummary(value: unknown): CapabilityProbeSummary {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new TypeError('Capability probe summary response is not an object.');
  }
  const data = value as Record<string, unknown>;
  if (!Number.isFinite(data.window_minutes) || Number(data.window_minutes) <= 0
    || !data.totals || typeof data.totals !== 'object'
    || !Array.isArray(data.by_capability) || !Array.isArray(data.by_instance) || !Array.isArray(data.recent_failures)) {
    throw new TypeError('Capability probe summary response is invalid.');
  }
  const normalizeGroup = (raw: unknown): CapabilityProbeGroup => {
    const item = raw && typeof raw === 'object' && !Array.isArray(raw)
      ? raw as Record<string, unknown>
      : Object.create(null) as Record<string, unknown>;
    if (['attempts', 'verified', 'failed'].some((key) => !Number.isInteger(item[key]) || Number(item[key]) < 0)
      || !Number.isFinite(item.success_rate) || Number(item.success_rate) < 0 || Number(item.success_rate) > 1) {
      throw new TypeError('Capability probe counts are invalid.');
    }
    return {
      attempts: Number(item.attempts || 0),
      verified: Number(item.verified || 0),
      failed: Number(item.failed || 0),
      success_rate: Number(item.success_rate || 0),
    };
  };
  const normalizeList = (raw: unknown, key: 'capability' | 'instance_id') => (
    Array.isArray(raw) ? raw.flatMap((entry) => {
      if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return [];
      const item = entry as Record<string, unknown>;
      const name = String(item[key] || '').trim();
      return name ? [{ [key]: name, ...normalizeGroup(item) }] : [];
    }) : []
  );
  const failures = Array.isArray(data.recent_failures) ? data.recent_failures.flatMap((entry) => {
    if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return [];
    const item = entry as Record<string, unknown>;
    return [{
      instance_id: String(item.instance_id || ''),
      capability: String(item.capability || ''),
      state: String(item.state || ''),
      error_code: String(item.error_code || ''),
      checked_at: String(item.checked_at || ''),
    }];
  }) : [];
  return {
    window_minutes: Number(data.window_minutes || 0),
    generated_at: String(data.generated_at || ''),
    totals: normalizeGroup(data.totals),
    by_capability: normalizeList(data.by_capability, 'capability') as CapabilityProbeSummary['by_capability'],
    by_instance: normalizeList(data.by_instance, 'instance_id') as CapabilityProbeSummary['by_instance'],
    recent_failures: failures,
  };
}

function profileSnapshot(profiles: RuntimeProfile[]): string {
  return JSON.stringify(profiles.map((profile) => ({
    profile_id: profile.profile_id,
    candidate_instance_ids: profile.candidate_instance_ids,
    timeout_ms: profile.timeout_ms,
    allow_fallback: profile.allow_fallback,
    max_retries: profile.max_retries,
    note: profile.note,
  })));
}

function normalizeMediaRecognitionPolicy(
  value: unknown,
  platformPreferences: unknown
): MediaRecognitionPolicyForm {
  const setting = value && typeof value === 'object' && !Array.isArray(value)
    ? value as Record<string, unknown>
    : Object.create(null) as Record<string, unknown>;
  const config = setting.config && typeof setting.config === 'object' && !Array.isArray(setting.config)
    ? setting.config as Record<string, unknown>
    : Object.create(null) as Record<string, unknown>;
  const preferences = platformPreferences && typeof platformPreferences === 'object' && !Array.isArray(platformPreferences)
    ? platformPreferences as Record<string, unknown>
    : Object.create(null) as Record<string, unknown>;
  const preferenceConfig = preferences.config && typeof preferences.config === 'object' && !Array.isArray(preferences.config)
    ? preferences.config as Record<string, unknown>
    : Object.create(null) as Record<string, unknown>;
  if (typeof setting.enabled !== 'boolean'
    || !/^([01]\d|2[0-3]):[0-5]\d$/.test(String(config.window_start || ''))
    || !/^([01]\d|2[0-3]):[0-5]\d$/.test(String(config.window_end || ''))
    || !Number.isInteger(config.daily_limit) || Number(config.daily_limit) < 1 || Number(config.daily_limit) > 10000
    || typeof preferenceConfig.timezone !== 'string' || !preferenceConfig.timezone.trim()) {
    throw new TypeError('Media recognition policy response is invalid.');
  }
  return {
    enabled: Boolean(setting.enabled),
    timezone: String(preferenceConfig.timezone || DEFAULT_MEDIA_RECOGNITION_POLICY.timezone),
    window_start: String(config.window_start || DEFAULT_MEDIA_RECOGNITION_POLICY.window_start),
    window_end: String(config.window_end || DEFAULT_MEDIA_RECOGNITION_POLICY.window_end),
    daily_limit: String(config.daily_limit || DEFAULT_MEDIA_RECOGNITION_POLICY.daily_limit),
  };
}

function mediaRecognitionPolicySnapshot(policy: MediaRecognitionPolicyForm): string {
  return JSON.stringify(policy);
}

function mediaRecognitionSwitchClassName(checked: boolean): string {
  return `relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition focus:outline-none focus:ring-2 focus:ring-blue-200 disabled:cursor-not-allowed disabled:opacity-60 dark:focus:ring-blue-950 ${checked
    ? 'border-blue-600 bg-blue-600'
    : 'border-slate-300 bg-slate-200 dark:border-slate-700 dark:bg-slate-800'}`;
}

function profileTone(profile: RuntimeProfile, instances: Map<string, RuntimeInstance>): 'success' | 'warning' | 'error' {
  if (profile.blocked_candidates.length) return 'error';
  const primary = instances.get(profile.candidate_instance_ids[0] || '');
  if (!primary) return profile.candidate_instance_ids.length ? 'error' : 'warning';
  if (profile.candidate_instance_ids.some((instanceId) => {
    const instance = instances.get(instanceId);
    return instance && !instanceMatchesExecutionKind(instance, profile.execution_kind);
  })) return 'error';
  const tones = profile.candidate_instance_ids.map((id) => {
    const instance = instances.get(id);
    return instance ? instanceTone(instance, requiredProbe(profile)) : 'error';
  });
  if (tones.includes('error')) return 'error';
  if (tones.includes('warning')) return 'warning';
  return 'success';
}

function instanceTone(instance: RuntimeInstance, probe = ''): 'success' | 'warning' | 'error' {
  const modelStatus = instance.model_status.trim().toLowerCase();
  const healthStatus = instance.health_status.trim().toLowerCase();
  if (modelStatus !== 'available' || healthStatus === 'unhealthy') return 'error';
  if (probe) {
    const evidence = capabilityEvidence(instance, probe);
    if (evidence?.state === 'verified') return 'success';
    return evidence?.error_code ? 'error' : 'warning';
  }
  if (healthStatus !== 'healthy' || instance.health_observation === 'no_recent_calls') return 'warning';
  return 'success';
}

function profileLabelKey(profile: RuntimeProfile): string {
  const keys: Record<string, string> = {
    'cloud.text-model-source': 'profile_default_text',
    'cloud.text-runtime': 'profile_text_runtime',
    'cloud.vision-runtime': 'profile_vision_understanding',
    'wp-ai.image-generation': 'profile_default_image',
    'wp-ai.image-editing': 'profile_image_editing',
  };
  return keys[profile.profile_id] || '';
}

function instanceMatchesExecutionKind(instance: RuntimeInstance, executionKind: string): boolean {
  const feature = instance.model_feature === 'text_generation' ? 'text' : instance.model_feature;
  return feature === executionKind || (['text', 'vision'].includes(executionKind) && ['text', 'vision'].includes(feature));
}

function isTextModelUse(profile: Pick<RuntimeProfile, 'profile_id'>): boolean {
  return TEXT_MODEL_USE_PROFILE_IDS.has(profile.profile_id);
}

function isTextModelUseDetail(profile: Pick<RuntimeProfile, 'profile_id'>): boolean {
  return isTextModelUse(profile) && profile.profile_id !== DEFAULT_TEXT_PROFILE_ID;
}

function isTechnicalProfile(profile: RuntimeProfile): boolean {
  return isTextModelUseDetail(profile) || profile.profile_id === 'wp-ai.image-editing';
}

function requiredProbe(profile: RuntimeProfile): string {
  if (profile.profile_id === 'cloud.vision-runtime') return 'vision';
  if (isTextModelUse(profile)) return 'text';
  return ['vision', 'image_generation'].includes(profile.execution_kind) ? profile.execution_kind : '';
}

function requiresCapabilityVerification(profile: RuntimeProfile): boolean {
  return Boolean(requiredProbe(profile));
}

function capabilityEvidence(instance: RuntimeInstance, capability: string) {
  return instance.capability_evidence[capability]
    || (capability === 'vision' ? instance.vision_evidence : null);
}

function normalizeCapabilityProbeEvidence(value: unknown): CapabilityProbeEvidence {
  if (!value || typeof value !== 'object' || Array.isArray(value)) {
    throw new TypeError('Capability probe evidence response is not an object.');
  }
  const item = value as Record<string, unknown>;
  const capability = String(item.capability || '').trim();
  const state = String(item.state || '').trim();
  if (!capability || !state) {
    throw new TypeError('Capability probe evidence requires capability and state.');
  }
  return {
    capability,
    state,
    source: String(item.source || ''),
    revision: String(item.revision || ''),
    checked_at: String(item.checked_at || ''),
    error_code: String(item.error_code || ''),
    image_host_repair: normalizeImageHostRepair(item.image_host_repair),
  };
}

function capabilityProbeEvidenceFromError(cause: unknown): CapabilityProbeEvidence | null {
  if (!(cause instanceof ApiError)) return null;
  try {
    return normalizeCapabilityProbeEvidence(cause.details);
  } catch {
    return null;
  }
}

export default function RuntimeProfilesPage() {
  const { t, locale } = useLocale();
  const zh = locale.startsWith('zh');
  const toast = useToast();
  const router = useRouter();
  const searchParams = useSearchParams();
  const linkedProvider = searchParams.get('provider') || '';
  const linkedModel = searchParams.get('model') || '';
  const copy = useCallback(
    (key: string, fallback: string, params?: Record<string, string>) => t(`admin.runtime_profiles.${key}`, params, fallback),
    [t]
  );
  const copyRef = useRef(copy);
  useEffect(() => { copyRef.current = copy; }, [copy]);
  const profileName = useCallback((profile: RuntimeProfile) => {
    const key = profileLabelKey(profile);
    return key ? copy(key, profile.label || profile.profile_id) : (profile.label || profile.routing_intent || profile.profile_id);
  }, [copy]);
  const [data, setData] = useState<RuntimeProfilesData | null>(null);
  const drafts = data?.profiles || [];
  const [editingProfile, setEditingProfile] = useState<RuntimeProfile | null>(null);
  const [activeProfileId, setActiveProfileId] = useState('');
  const [showCompatibility, setShowCompatibility] = useState(false);
  const [advancedValidationAttempted, setAdvancedValidationAttempted] = useState(false);
  const [mediaEditingField, setMediaEditingField] = useState('');
  const [advancedEditingField, setAdvancedEditingField] = useState('');
  const [profileAdvancedOpen, setProfileAdvancedOpen] = useState(false);
  const advancedTriggerRef = useRef<HTMLButtonElement>(null);
  const advancedTimeoutRef = useRef<HTMLInputElement>(null);
  const advancedBackRef = useRef<HTMLButtonElement>(null);
  const [providerFilter, setProviderFilter] = useState('');
  const [modelSearch, setModelSearch] = useState('');
  const modelSearchRef = useRef<HTMLInputElement>(null);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const operationRef = useRef(false);
  const profilesReadActive = useRef(false);
  const profilesRecoveryRef = useRef(false);
  const [profileRecovery, setProfileRecovery] = useState<'' | 'pending' | 'recovered'>('');
  const [probingVision, setProbingVision] = useState(false);
  const [probingInstanceId, setProbingInstanceId] = useState('');
  const [probeError, setProbeError] = useState('');
  const [error, setError] = useState('');
  const [receipt, setReceipt] = useState<AdminMutationReceiptPayload | null>(null);
  const [probeSummary, setProbeSummary] = useState<CapabilityProbeSummary | null>(null);
  const [probeSummaryError, setProbeSummaryError] = useState('');
  const [pendingNavigationHref, setPendingNavigationHref] = useState('');
  const [mediaRecognitionForm, setMediaRecognitionForm] = useState<MediaRecognitionPolicyForm>(DEFAULT_MEDIA_RECOGNITION_POLICY);
  const [mediaRecognitionBaseline, setMediaRecognitionBaseline] = useState(mediaRecognitionPolicySnapshot(DEFAULT_MEDIA_RECOGNITION_POLICY));
  const [mediaRecognitionLoading, setMediaRecognitionLoading] = useState(true);
  const [mediaRecognitionLoaded, setMediaRecognitionLoaded] = useState(false);
  const policyReadActive = useRef(false);
  const policyRecoveryRef = useRef(false);
  const [policyRecovery, setPolicyRecovery] = useState<'' | 'pending' | 'recovered'>('');
  const [mediaRecognitionSaving, setMediaRecognitionSaving] = useState(false);
  const [mediaRecognitionError, setMediaRecognitionError] = useState('');
  const [mediaRecognitionErrorCode, setMediaRecognitionErrorCode] = useState('');
  const [mediaRecognitionExpanded, setMediaRecognitionExpanded] = useState(false);
  const [referenceView, setReferenceView] = useState<'' | 'probes' | 'contract'>('');

  const applyData = useCallback((next: RuntimeProfilesData) => {
    setData(next);
    const requestedProfileId = typeof window === 'undefined'
      ? ''
      : new URLSearchParams(window.location.search).get('profile') || '';
    setActiveProfileId((current) => {
      if (next.profiles.some((profile) => profile.profile_id === requestedProfileId)) return requestedProfileId;
      if (next.profiles.some((profile) => profile.profile_id === current)) return current;
      return next.profiles[0]?.profile_id || '';
    });
    setReceipt(next.receipt || null);
  }, []);

  const loadProfiles = useCallback(async () => {
    if (profilesReadActive.current) return;
    profilesReadActive.current = true;
    const copy = copyRef.current;
    setLoading(true);
    setError('');
    if (!profilesRecoveryRef.current) {
      setData(null);
      setActiveProfileId('');
      setEditingProfile(null);
    }
    try {
      const response = await runtimeProfilesClient.request<RuntimeProfilesData>('/api/admin/runtime-profiles');
      applyData(normalizeRuntimeProfilesData(response.data));
      if (profilesRecoveryRef.current) setProfileRecovery('recovered');
      profilesRecoveryRef.current = false;
    } catch (cause) {
      setError(resolveUiErrorMessage(cause, copy('error_load', 'Failed to load hosted runtime profiles.')));
    } finally {
      profilesReadActive.current = false;
      setLoading(false);
    }
  }, [applyData, setEditingProfile]);

  useEffect(() => {
    void loadProfiles();
  }, [loadProfiles]);

  const applyMediaRecognitionPolicy = useCallback((value: unknown, platformPreferences: unknown, preserveDraft = false) => {
    const next = normalizeMediaRecognitionPolicy(value, platformPreferences);
    if (!preserveDraft) setMediaRecognitionForm(next);
    setMediaRecognitionBaseline(mediaRecognitionPolicySnapshot(next));
  }, [setMediaRecognitionForm]);

  const loadMediaRecognitionPolicy = useCallback(async (options?: { recoverWrite?: boolean; preserveDraft?: boolean }) => {
    if (policyReadActive.current || (operationRef.current && !options?.recoverWrite)) return;
    policyReadActive.current = true;
    const copy = copyRef.current;
    setMediaRecognitionLoading(true);
    setMediaRecognitionError('');
    try {
      const response = await runtimeProfilesClient.request<ServiceSettingsProjection>('/api/admin/service-settings');
      applyMediaRecognitionPolicy(
        response.data.settings.media_recognition_policy,
        response.data.settings.platform_preferences,
        policyRecoveryRef.current || options?.preserveDraft
      );
      setMediaRecognitionLoaded(true);
      setMediaRecognitionErrorCode('');
      if (policyRecoveryRef.current) setPolicyRecovery('recovered');
      policyRecoveryRef.current = false;
    } catch (cause) {
      if (!policyRecoveryRef.current) setMediaRecognitionLoaded(false);
      setMediaRecognitionError(resolveUiErrorMessage(cause, copy('media_recognition_load_error', 'Failed to load the media recognition policy.')));
    } finally {
      policyReadActive.current = false;
      setMediaRecognitionLoading(false);
    }
  }, [applyMediaRecognitionPolicy]);

  useEffect(() => {
    void loadMediaRecognitionPolicy();
  }, [loadMediaRecognitionPolicy]);

  const loadProbeSummary = useCallback(async () => {
    const copy = copyRef.current;
    setProbeSummaryError('');
    try {
      const response = await runtimeProfilesClient.request<CapabilityProbeSummary>(
        '/api/admin/runtime-profiles/capability-probes/summary?window_minutes=10080&limit=5'
      );
      setProbeSummary(normalizeCapabilityProbeSummary(response.data));
    } catch (cause) {
      setProbeSummaryError(resolveUiErrorMessage(cause, copy('probe_summary_load_error', 'Capability verification history is unavailable.')));
    }
  }, []);

  useEffect(() => {
    void loadProbeSummary();
  }, [loadProbeSummary]);

  const allInstances = useMemo(() => {
    if (!data) return [];
    const seen = new Set<string>();
    return Object.values(data.available_instances).flat().filter((instance) => {
      if (seen.has(instance.instance_id)) return false;
      seen.add(instance.instance_id);
      return true;
    });
  }, [data]);
  const instancesById = useMemo(
    () => new Map(allInstances.map((instance) => [instance.instance_id, instance])),
    [allInstances]
  );
  const savedEditingProfile = data?.profiles.find((profile) => profile.profile_id === editingProfile?.profile_id);
  const readOnlyEditingProfile = Boolean(editingProfile && isTechnicalProfile(editingProfile));
  const editingProbe = editingProfile ? requiredProbe(editingProfile) : '';
  const profileDirty = Boolean(editingProfile && profileSnapshot([editingProfile]) !== profileSnapshot(savedEditingProfile ? [savedEditingProfile] : []));
  const advancedSettingsDirty = Boolean(editingProfile && savedEditingProfile && (
    editingProfile.timeout_ms !== savedEditingProfile.timeout_ms
    || editingProfile.allow_fallback !== savedEditingProfile.allow_fallback
    || editingProfile.max_retries !== savedEditingProfile.max_retries
  ));
  const advancedTimeoutMax = (editingProfile?.max_timeout_ms || 120000) / 1000;
  const advancedValidationField = !editingProfile ? ''
    : !Number.isInteger(editingProfile.timeout_ms / 1000) || editingProfile.timeout_ms < 1000 || editingProfile.timeout_ms > advancedTimeoutMax * 1000
      ? 'timeout' : !Number.isInteger(editingProfile.max_retries) || editingProfile.max_retries < 0 || editingProfile.max_retries > 1 ? 'retries' : '';
  const advancedValidationError = advancedValidationField === 'timeout'
    ? copy('advanced_timeout_invalid', 'Enter a whole number of seconds from 1 to {{max}}.', { max: String(advancedTimeoutMax) })
    : advancedValidationField === 'retries' ? copy('advanced_retries_invalid', 'Enter 0 or 1 retry.') : '';
  const mediaRecognitionDirty = mediaRecognitionPolicySnapshot(mediaRecognitionForm) !== mediaRecognitionBaseline;
  const dirty = profileDirty || mediaRecognitionDirty;
  const defaultProfiles = DEFAULT_MODEL_PROFILE_IDS.flatMap((id) => drafts.filter((profile) => profile.profile_id === id));
  const compatibilityProfiles = drafts.filter((profile) => !DEFAULT_MODEL_PROFILE_IDS.includes(profile.profile_id));
  const hasDefaultModelGroups = defaultProfiles.length === DEFAULT_MODEL_PROFILE_IDS.length;
  const visibleProfiles = hasDefaultModelGroups && !showCompatibility ? defaultProfiles : drafts;
  // Header totals include collapsed uses; only the directory changes on expand.
  const activeProfiles = drafts.filter((profile) => profile.availability_state !== 'paused');
  const configuredCount = activeProfiles.filter((profile) => profile.candidate_instance_ids.length > 0 && profileTone(profile, instancesById) !== 'error').length;
  const unconfiguredCount = activeProfiles.filter((profile) => !profile.candidate_instance_ids.length).length;
  const pausedCount = drafts.length - activeProfiles.length;
  const attentionCount = activeProfiles.filter((profile) => profile.candidate_instance_ids.length > 0 && profileTone(profile, instancesById) === 'error').length;
  const showFallbackColumn = visibleProfiles.some((profile) => profile.candidate_instance_ids.length > 1);
  const mediaRecognitionProfile = data?.profiles.find((profile) => profile.profile_id === 'cloud.vision-runtime') || null;
  const mediaRecognitionPrimary = mediaRecognitionProfile
    ? instancesById.get(mediaRecognitionProfile.effective_candidate_instance_ids[0] || '')
    : undefined;
  const mediaRecognitionModelReady = Boolean(
    mediaRecognitionProfile
      && mediaRecognitionProfile.availability_state === 'active'
      && mediaRecognitionPrimary
      && instanceTone(mediaRecognitionPrimary, requiredProbe(mediaRecognitionProfile)) === 'success'
  );
  const mediaRecognitionFallback = mediaRecognitionProfile
    ? instancesById.get(mediaRecognitionProfile.effective_candidate_instance_ids[1] || '')
    : undefined;
  const mediaRecognitionDailyLimit = Number(mediaRecognitionForm.daily_limit);
  const clockPattern = /^([01]\d|2[0-3]):[0-5]\d$/;
  const mediaValidationField = !clockPattern.test(mediaRecognitionForm.window_start) ? 'window_start'
    : !clockPattern.test(mediaRecognitionForm.window_end) ? 'window_end'
      : mediaRecognitionForm.window_start === mediaRecognitionForm.window_end ? (mediaEditingField === 'window_start' ? 'window_start' : 'window_end')
      : !Number.isInteger(mediaRecognitionDailyLimit) || mediaRecognitionDailyLimit < 1 || mediaRecognitionDailyLimit > 10000 ? 'daily_limit' : '';
  const mediaRecognitionValidationError = mediaRecognitionForm.enabled && !mediaRecognitionModelReady
    ? copy('media_recognition_profile_required', 'Verify models in Vision understanding before enabling background recognition.')
    : !clockPattern.test(mediaRecognitionForm.window_start)
      ? copy('media_recognition_start_required', 'Enter a start time in HH:mm format.')
      : !clockPattern.test(mediaRecognitionForm.window_end)
        ? copy('media_recognition_end_required', 'Enter an end time in HH:mm format.')
    : mediaRecognitionForm.window_start === mediaRecognitionForm.window_end
      ? copy('media_recognition_window_invalid', 'Choose different start and end times.')
      : !Number.isInteger(mediaRecognitionDailyLimit) || mediaRecognitionDailyLimit < 1 || mediaRecognitionDailyLimit > 10000
        ? copy('media_recognition_daily_limit_invalid', 'Enter a daily limit from 1 to 10000.')
        : '';
  const savedMediaRecognitionPolicy = useMemo(() => {
    try {
      return JSON.parse(mediaRecognitionBaseline) as MediaRecognitionPolicyForm;
    } catch {
      return DEFAULT_MEDIA_RECOGNITION_POLICY;
    }
  }, [mediaRecognitionBaseline]);
  const mediaRecognitionBlocked = savedMediaRecognitionPolicy.enabled && !mediaRecognitionModelReady;
  const mediaRecognitionNeedsVerification = mediaRecognitionBlocked
    || mediaRecognitionErrorCode === MEDIA_RECOGNITION_PROFILE_UNAVAILABLE_ERROR;
  const mediaRecognitionStatusLabel = !mediaRecognitionLoaded || policyRecovery === 'pending'
    ? copy('status_unknown', 'Unknown')
    : mediaRecognitionNeedsVerification
    ? copy('media_recognition_needs_verification', 'Needs verification')
    : mediaRecognitionDirty
      ? copy('media_recognition_unsaved', 'Unsaved')
      : savedMediaRecognitionPolicy.enabled
        ? copy('media_recognition_enabled', 'Enabled')
        : copy('media_recognition_disabled', 'Disabled');
  const mediaRecognitionStatusTone = !mediaRecognitionLoaded || policyRecovery === 'pending'
    ? 'warning'
    : mediaRecognitionNeedsVerification
    ? 'warning'
    : mediaRecognitionDirty
      ? 'warning'
      : savedMediaRecognitionPolicy.enabled
        ? 'success'
        : 'disabled';

  const { confirmNavigation, cancelNavigation } = useAdminNavigationGuard(
    dirty, setPendingNavigationHref, (href) => router.push(href),
  );

  useEffect(() => {
    const requested = searchParams.get('profile');
    if (requested && data?.profiles.some((profile) => profile.profile_id === requested)) {
      setActiveProfileId(requested);
      if (!DEFAULT_MODEL_PROFILE_IDS.includes(requested)) setShowCompatibility(true);
    }
  }, [searchParams, data]);

  function openProfile(profile: RuntimeProfile) {
    if (operationRef.current) return;
    if (!DEFAULT_MODEL_PROFILE_IDS.includes(profile.profile_id)) setShowCompatibility(true);
    selectProfile(profile.profile_id);
    setProviderFilter(linkedProvider);
    setModelSearch(linkedModel);
    setProbeError('');
    setProfileAdvancedOpen(false);
    setAdvancedEditingField('');
    setAdvancedValidationAttempted(false);
    setEditingProfile({ ...profile, candidate_instance_ids: [...profile.candidate_instance_ids] });
  }

  function openAdvancedSettings() {
    setProfileAdvancedOpen(true);
    window.requestAnimationFrame(() => {
      const timeout = advancedTimeoutRef.current;
      if (timeout && !timeout.matches(':disabled')) timeout.focus();
      else advancedBackRef.current?.focus();
    });
  }

  function returnToCandidateChain() {
    setAdvancedEditingField('');
    setProfileAdvancedOpen(false);
    window.requestAnimationFrame(() => advancedTriggerRef.current?.focus());
  }


  const candidatePool = useMemo(() => {
    if (!editingProfile || !data || isTechnicalProfile(editingProfile)) return [];
    const available = profileCandidatePool(data, editingProfile);
    const selectedIds = editingProfile.candidate_instance_ids;
    const availableById = new Map(available.map((instance) => [instance.instance_id, instance]));
    const selected = selectedIds.map((id) => availableById.get(id)).filter((item): item is RuntimeInstance => Boolean(item));
    return [...selected, ...available.filter((item) => !selectedIds.includes(item.instance_id))];
  }, [data, editingProfile]);
  const exactModelFilter = Boolean(linkedModel && modelSearch.trim() === linkedModel && providerFilter === linkedProvider);
  const linkedUses = useMemo(() => data && linkedModel ? data.profiles.filter((profile) => !isTextModelUseDetail(profile) && profileCandidatePool(data, profile)
    .some((instance) => (!linkedProvider || instance.provider_id === linkedProvider) && instanceModelMatches(instance, linkedModel))) : [], [data, linkedModel, linkedProvider]);
  const linkedActiveUses = linkedUses.filter((profile) => !isTechnicalProfile(profile) && profile.availability_state !== 'paused');
  const linkedBlock = data?.unavailable_models.find((item) => linkedModel
    && (!linkedProvider || item.provider_id === linkedProvider)
    && instanceModelMatches({ ...item, upstream_model_id: item.model_id }, linkedModel));
  const candidates = useMemo(() => {
    const query = modelSearch.trim().toLowerCase();
    return candidatePool.filter((instance) => {
      if (providerFilter && instance.provider_id !== providerFilter) return false;
      if (!query) return true;
      if (exactModelFilter) return instanceModelMatches(instance, query);
      return [
        instance.upstream_model_id,
        instance.provider_display_name,
        instance.provider_id,
        instance.model_id,
        instance.instance_id,
        instance.region,
        ...instance.capability_tags,
      ].join(' ').toLowerCase().includes(query);
    });
  }, [candidatePool, exactModelFilter, modelSearch, providerFilter]);
  const { unavailableModels, hasMatchingSelectedBlock } = useMemo(() => {
    if (!editingProfile || !data) return { unavailableModels: [], hasMatchingSelectedBlock: false };
    const query = modelSearch.trim().toLowerCase();
    const selectableIds = new Set(candidatePool.map((instance) => instance.instance_id));
    const selectedBlocks = editingProfile.blocked_candidates.filter((item) => editingProfile.candidate_instance_ids.includes(item.instance_id));
    const selectedBlockIds = new Set(selectedBlocks.map((item) => item.instance_id));
    const matchesFilters = (item: ModelDiagnostic) => (!providerFilter || item.provider_id === providerFilter)
      && (!query || (exactModelFilter
        ? instanceModelMatches({ ...item, upstream_model_id: item.model_id }, query)
          || allInstances.some((instance) => instance.instance_id === item.instance_id && instanceModelMatches(instance, query))
        : [item.provider_id, item.provider_display_name, item.model_id, item.instance_id].join(' ').toLowerCase().includes(query)));
    const hasScopedEligible = candidatePool.some((instance) => instance.provider_id === providerFilter);
    const incompatible = (query || (providerFilter && !hasScopedEligible)) ? allInstances.flatMap((instance): ModelDiagnostic[] => (
      selectableIds.has(instance.instance_id) ? [] : [{
        instance_id: instance.instance_id,
        provider_id: instance.provider_id,
        provider_display_name: instance.provider_display_name,
        model_id: instance.upstream_model_id,
        reason: 'incompatible_use',
      }]
    )) : [];
    return {
      unavailableModels: [...data.unavailable_models, ...incompatible].filter((item) => !selectedBlockIds.has(item.instance_id) && matchesFilters(item)),
      hasMatchingSelectedBlock: selectedBlocks.some(matchesFilters),
    };
  }, [allInstances, candidatePool, data, editingProfile, exactModelFilter, modelSearch, providerFilter]);

  // Retained provider selections stay recoverable without crowding the current catalog.
  // Selecting one promotes it into the main list; eligibility and probe rules are unchanged.
  const candidateGroups = useMemo(() => {
    const current: RuntimeInstance[] = [];
    const other: RuntimeInstance[] = [];
    candidates.forEach((instance) => {
      const selected = editingProfile?.candidate_instance_ids.includes(instance.instance_id);
      const needsAttention = instance.upstream_status === 'missing_from_latest_catalog'
        || instanceTone(instance, editingProbe === 'text' ? '' : editingProbe) === 'error';
      (selected || !needsAttention ? current : other).push(instance);
    });
    return [
      { key: 'current', candidates: current.slice(0, MAX_VISIBLE_CANDIDATES), total: current.length },
      { key: 'other', candidates: other.slice(0, MAX_VISIBLE_CANDIDATES), total: other.length },
    ];
  }, [candidates, editingProfile, editingProbe]);
  const hasSelectableCandidate = candidates.some((instance) => (
    instance.image_host_repair?.instance_id === instance.instance_id
    || instanceTone(instance, editingProbe === 'text' ? '' : editingProbe) !== 'error'
  ));
  const visibleCandidateIds = new Set(candidateGroups[0].candidates.map((instance) => instance.instance_id));
  const selectedCandidateNotes = editingProfile ? ([0, 1] as const).filter((index) => {
    const id = editingProfile.candidate_instance_ids[index];
    return id && (!visibleCandidateIds.has(id) || editingProfile.blocked_candidates.some((item) => item.instance_id === id));
  }) : [];
  const showUnavailableModels = unavailableModels.length > 0 && (Boolean(modelSearch.trim()) || !hasSelectableCandidate);
  const providers = useMemo(() => {
    const values = new Map<string, string>();
    candidatePool.forEach((instance) => values.set(
      instance.provider_id,
      instance.provider_display_name || instance.provider_id
    ));
    data?.unavailable_models.forEach((item) => {
      if (item.provider_id && !values.has(item.provider_id)) values.set(item.provider_id, item.provider_display_name || item.provider_id);
    });
    return [...values.entries()].sort((left, right) => left[1].localeCompare(right[1]));
  }, [candidatePool, data]);

  function updateProfile(profileId: string, patch: Partial<RuntimeProfile>) {
    setEditingProfile((current) => current?.profile_id === profileId ? { ...current, ...patch } : current);
  }

  function selectProfile(profileId: string) {
    setActiveProfileId(profileId);
    const params = new URLSearchParams(window.location.search);
    params.set('profile', profileId);
    const href = `${window.location.pathname}?${params.toString()}${window.location.hash}`;
    if (href === `${window.location.pathname}${window.location.search}${window.location.hash}`) return;
    // Selection is client-only state. A server navigation here can finish after
    // a later supplier navigation and return the operator to this page.
    window.history.replaceState(null, '', href);
  }

  function setCandidate(profileId: string, position: 0 | 1, instanceId: string) {
    const profile = editingProfile?.profile_id === profileId ? editingProfile : null;
    if (!profile) return;
    const next = [...profile.candidate_instance_ids];
    next[position] = instanceId;
    updateProfile(profileId, {
      candidate_instance_ids: next.filter(Boolean).filter((value, index, values) => values.indexOf(value) === index),
      ...(position === 1 ? { allow_fallback: true } : {}),
    });
  }

  function clearCandidate(profileId: string, position: 0 | 1) {
    const profile = editingProfile?.profile_id === profileId ? editingProfile : null;
    if (!profile) return;
    updateProfile(profileId, {
      candidate_instance_ids: position === 0
        ? []
        : profile.candidate_instance_ids.slice(0, 1),
    });
  }

  function applyCapabilityEvidence(instanceId: string, evidence: CapabilityProbeEvidence) {
    setData((current) => {
      if (!current || !evidence.capability) return current;
      const update = (instances: RuntimeInstance[]) => instances.map((instance) => instance.instance_id === instanceId
        ? {
          ...instance,
          vision_evidence: evidence.capability === 'vision' ? evidence : instance.vision_evidence,
          image_host_repair: evidence.capability === 'image_generation'
            ? evidence.image_host_repair : instance.image_host_repair,
          capability_evidence: {
            ...instance.capability_evidence,
            [evidence.capability]: evidence,
          },
        }
        : instance);
      return {
        ...current,
        available_instances: {
          text: update(current.available_instances.text),
          vision: update(current.available_instances.vision),
          image_generation: update(current.available_instances.image_generation),
        },
      };
    });
  }

  function probeFailureMessage(cause: unknown, instance: RuntimeInstance): string {
    const details = cause instanceof ApiError && cause.details && typeof cause.details === 'object' && !Array.isArray(cause.details)
      ? cause.details as Record<string, unknown>
      : Object.create(null) as Record<string, unknown>;
    const errorCode = String(details.error_code || (cause instanceof ApiError ? cause.errorCode : '')).trim();
    if ([
      'proxy.admin_capability_probe_timeout',
      'proxy.admin_post_unreachable',
      'client.request_timeout',
      'client.network_error',
    ].includes(errorCode)) {
      return copy('probe_result_unconfirmed', '{{model}}: the verification response timed out or was interrupted ({{code}}). The result is unconfirmed; the backend may still finish. Read the latest verification status before starting another potentially billable probe.', {
        model: instance.model_id,
        code: errorCode,
      });
    }
    if (errorCode.startsWith('provider.budget_')) {
      return copy('probe_failed_budget', '{{model}}: verification was blocked by the Provider budget ({{code}}). Check the budget configuration and remaining limit; this does not establish model capability.', {
        model: instance.model_id,
        code: errorCode,
      });
    }
    if (errorCode === 'provider.access_denied') {
      return copy('probe_failed_access_denied', '{{model}} 验证失败：供应商拒绝访问（{{code}}）。请检查 API 密钥、模型权限、额度或网关策略。', {
        model: instance.model_id,
        code: errorCode,
      });
    }
    if (errorCode) {
      return copy('probe_failed_detail', '{{model}} 验证失败（{{code}}）。请检查 Provider 配置后重试。', {
        model: instance.model_id,
        code: errorCode,
      });
    }
    return resolveUiErrorMessage(cause, copy('probe_failed', '能力验证未通过，请检查 Provider 或稍后重试。'));
  }

  async function requestCapabilityProbe(instance: RuntimeInstance, capability: string, timeoutMs: number) {
    return runtimeProfilesClient.request<CapabilityProbeEvidence>('/api/admin/runtime-profiles/capability-probe', {
      method: 'POST',
      body: {
        capability,
        instance_id: instance.instance_id,
        timeout_ms: timeoutMs,
      },
      timeoutMs: timeoutMs + 5000,
    });
  }

  async function saveProfiles() {
    if (profileAdvancedOpen) { returnToCandidateChain(); return; }
    if (!editingProfile || operationRef.current || loading || profileRecovery === 'pending') return;
    if (advancedValidationError) { setAdvancedValidationAttempted(true); openAdvancedSettings(); return; }
    if (!profileDirty) { setEditingProfile(null); return; }
    const profile = editingProfile;
    if (isTechnicalProfile(profile)) return;
    const checkedSlots = profile.execution_kind === 'text' && !editingProbe
      ? profile.candidate_instance_ids.filter((id, index) => savedEditingProfile?.candidate_instance_ids[index] !== id)
      : profile.candidate_instance_ids;
    if (checkedSlots.some((id) => {
      const instance = instancesById.get(id);
      return !instance || !instanceMatchesExecutionKind(instance, profile.execution_kind);
    })) {
      setProbeError(copy('incompatible_candidate', '{{profile}} requires compatible {{kind}} models.', { profile: profileName(profile), kind: profile.execution_kind }));
      return;
    }
    if (editingProbe && checkedSlots.some((id) => {
      const instance = instancesById.get(id);
      return !instance || capabilityEvidence(instance, editingProbe)?.state !== 'verified';
    })) {
      setProbeError(copy('explicit_verification_required', 'Use Verify capability for the selected models before saving. Saving does not start a capability probe.'));
      return;
    }
    operationRef.current = true;
    setSaving(true);
    setProbeError('');
    setProfileRecovery('');
    try {
      const response = await runtimeProfilesClient.request<RuntimeProfilesData>('/api/admin/runtime-profiles', {
        method: 'PATCH',
        body: {
          contract_version: 'cloud-hosted-runtime-profiles.v1', platform_kind: 'wordpress',
          connector_id: 'wordpress_ai_connector', operation_contract_version: 'wordpress_operation.v1',
          profiles: [{
            profile_id: profile.profile_id, candidate_instance_ids: profile.candidate_instance_ids,
            timeout_ms: profile.timeout_ms, allow_fallback: profile.allow_fallback,
            max_retries: profile.max_retries, note: profile.note,
          }],
        },
      });
      applyData(normalizeRuntimeProfilesData(response.data));
      setEditingProfile(null);
      if (!response.data.receipt) toast.success(copy('message_saved', 'Usage configuration saved.'), t('common.success'));
    } catch (cause) {
      if (adminWriteOutcomeUnknown(cause)) {
        profilesRecoveryRef.current = true;
        setProfileRecovery('pending');
        await loadProfiles();
      } else {
        setProbeError(resolveUiErrorMessage(cause, copy('error_save', 'Failed to save usage configuration.')));
      }
    } finally { operationRef.current = false; setSaving(false); }
  }

  async function saveMediaRecognitionPolicy() {
    if (!mediaRecognitionLoaded || mediaRecognitionLoading || policyRecovery === 'pending' || !mediaRecognitionDirty || operationRef.current || mediaRecognitionValidationError) return;
    operationRef.current = true;
    setMediaRecognitionSaving(true);
    setMediaRecognitionError('');
    setPolicyRecovery('');
    try {
      const response = await runtimeProfilesClient.request<MediaRecognitionPolicySetting>(
        '/api/admin/service-settings/media-recognition-policy',
        {
          method: 'PATCH',
          body: {
            enabled: mediaRecognitionForm.enabled,
            window_start: mediaRecognitionForm.window_start,
            window_end: mediaRecognitionForm.window_end,
            daily_limit: mediaRecognitionDailyLimit,
          },
        }
      );
      applyMediaRecognitionPolicy(response.data, {
        config: { timezone: mediaRecognitionForm.timezone },
      });
      setMediaRecognitionErrorCode('');
      setMediaRecognitionExpanded(false);
      toast.success(copy('media_recognition_saved', 'Media recognition policy saved.'), t('common.success'));
    } catch (cause) {
      if (adminWriteOutcomeUnknown(cause)) {
        policyRecoveryRef.current = true;
        setPolicyRecovery('pending');
        await loadMediaRecognitionPolicy({ recoverWrite: true });
        return;
      }
      const errorCode = cause instanceof ApiError ? cause.errorCode : '';
      setMediaRecognitionErrorCode(errorCode);
      setMediaRecognitionError(
        errorCode === MEDIA_RECOGNITION_PROFILE_UNAVAILABLE_ERROR
          ? copy('media_recognition_profile_unavailable_error', 'Background recognition requires vision verification. Check the selected models in Vision understanding.')
          : resolveUiErrorMessage(cause, copy('media_recognition_save_error', 'Failed to save the media recognition policy.'))
      );
    } finally {
      operationRef.current = false;
      setMediaRecognitionSaving(false);
    }
  }

  async function verifyInstance(instance: RuntimeInstance, capability: string, timeoutMs: number) {
    if (operationRef.current) return;
    operationRef.current = true;
    setProbingInstanceId(instance.instance_id);
    setProbingVision(capability === 'vision');
    setProbeError('');
    try {
      const response = await requestCapabilityProbe(instance, capability, timeoutMs);
      const evidence = normalizeCapabilityProbeEvidence(response.data);
      if (evidence.capability !== capability) throw new TypeError('Unexpected probe capability.');
      applyCapabilityEvidence(instance.instance_id, evidence);
      if (capability === 'vision' && evidence.state === 'verified'
        && mediaRecognitionProfile?.candidate_instance_ids.includes(instance.instance_id)) {
        // Only the server can restore a previously blocked effective slot. Keep the editor draft.
        try {
          const latest = await runtimeProfilesClient.request<RuntimeProfilesData>('/api/admin/runtime-profiles');
          setData(normalizeRuntimeProfilesData(latest.data));
        } catch {
          setProbeError(copy('vision_read_failed', 'Vision verified. Reload to confirm which models are available.'));
        }
      }
      await loadProbeSummary();
    } catch (cause) {
      const failedEvidence = capabilityProbeEvidenceFromError(cause);
      if (failedEvidence?.capability === capability) {
        applyCapabilityEvidence(instance.instance_id, failedEvidence);
      }
      if (failedEvidence?.error_code !== 'runtime_profiles.image_host_approval_required'
        || failedEvidence.image_host_repair?.status !== 'pending') {
        setProbeError(probeFailureMessage(cause, instance));
      }
      await loadProbeSummary();
    } finally {
      operationRef.current = false;
      setProbingInstanceId('');
      setProbingVision(false);
    }
  }

  async function approveImageHost(instance: RuntimeInstance) {
    const repair = instance.image_host_repair;
    if (!repair || repair.status !== 'pending' || repair.instance_id !== instance.instance_id || operationRef.current) return;
    operationRef.current = true;
    setProbingInstanceId(instance.instance_id);
    setProbeError('');
    try {
      await runtimeProfilesClient.request(`/api/admin/provider-connections/${encodeURIComponent(repair.connection_id)}/approve-image-host`, {
        method: 'POST',
        body: { evidence_probe_id: repair.probe_id },
      });
      const evidence = capabilityEvidence(instance, 'image_generation');
      applyCapabilityEvidence(instance.instance_id, {
        source: evidence?.source ?? '', revision: evidence?.revision ?? '', checked_at: evidence?.checked_at ?? '',
        state: 'unverified', error_code: '', capability: 'image_generation', image_host_repair: { ...repair, status: 'approved' },
      });
    } catch (cause) {
      try {
        const response = await runtimeProfilesClient.request<RuntimeProfilesData>('/api/admin/runtime-profiles');
        applyData(normalizeRuntimeProfilesData(response.data));
      } catch {
        setProbeError(copy('image_host_approval_failed', 'Could not confirm the approval. Reload the runtime configuration before retrying.'));
        return;
      }
      setProbeError(resolveUiErrorMessage(cause, copy('image_host_approval_failed', 'Could not confirm the approval. Reload the runtime configuration before retrying.')));
    } finally {
      operationRef.current = false;
      setProbingInstanceId('');
    }
  }

  function instanceLabel(instance: RuntimeInstance | undefined): string {
    if (!instance) return copy('model_unassigned', 'Not assigned');
    return `${instance.provider_display_name || instance.provider_id} · ${instance.upstream_model_id}`;
  }

  function diagnosticMessage(reason: string) {
    switch (reason) {
      case 'unhealthy':
        return copy('model_block_unhealthy', 'Skipped at runtime by the current health check.');
      case 'not_enabled_for_execution':
        return copy('model_block_not_enabled', 'Not enabled for execution. Check the connection and enabled models.');
      case 'catalog_unavailable':
        return copy('model_block_catalog_unavailable', 'Unavailable or retired in the catalog. Check the supplier or select a replacement.');
      case 'incompatible_use':
        return copy('model_block_incompatible', 'This model or endpoint does not support this use. Select a compatible model.');
      case 'capability_unverified':
        return copy('text_model_evidence_missing', 'Current verification is missing. Verify the model for this use.');
      case 'not_in_runtime_catalog':
        return copy('model_block_not_synced', 'No synced runtime instance. Check the enabled models and catalog sync.');
      default:
        return copy('candidate_status_unconfirmed', 'Status unconfirmed');
    }
  }

  function supplierHref(providerId = '', modelId = '') {
    if (!providerId) return '/admin/ai-resources';
    const params = new URLSearchParams({ q: providerId });
    if (modelId) { params.set('supplier', providerId); params.set('model', modelId); }
    return `/admin/ai-resources?${params}`;
  }

  function diagnosticAction(item: ModelDiagnostic, inDialog: boolean) {
    if (item.reason === 'capability_unverified') return null;
    if (item.reason === 'incompatible_use') {
      // The directory already has a Configure action on the same usage row.
      return inDialog ? <button type="button" className="font-semibold underline" onClick={() => {
        setModelSearch('');
        setProviderFilter('');
        modelSearchRef.current?.focus();
      }}>{copy('show_compatible_models', 'Show compatible models')}</button> : null;
    }
    const unhealthy = item.reason === 'unhealthy';
    return <Link className="font-semibold underline" target="_blank" rel="noopener" href={unhealthy
      ? `/admin/ai-resources?${new URLSearchParams({ evidence_provider: item.provider_id, evidence_model: item.model_id })}#provider-model-health`
      : supplierHref(item.provider_id, item.model_id)}>
      {unhealthy ? copy('model_runtime_diagnostics', 'Runtime diagnostics') : copy('manage_suppliers', 'Manage suppliers')}
      <span className="sr-only"> {copy('opens_new_tab', '(opens in a new tab)')}</span>
    </Link>;
  }

  function renderUnavailableModels() {
    return <section data-ui="runtime-profile-excluded-models" className="mb-3 border-b border-slate-200 pb-2 dark:border-slate-800">
      <h4 className="py-1 text-sm font-medium">{copy('excluded_models', 'Models excluded from selection')}</h4>
      <ul className="divide-y divide-slate-200 text-xs dark:divide-slate-800">
        {unavailableModels.slice(0, MAX_VISIBLE_CANDIDATES).map((item) => <li key={`${item.provider_id}:${item.instance_id || item.model_id}`} className="break-words py-2">
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
            <span className="font-semibold">{[item.provider_display_name, item.model_id || item.instance_id].filter(Boolean).join(' · ')}</span>
            <BackofficeStatusBadge label={copy('model_not_selectable', 'Not selectable')} status="error" />
          </div>
          <p className="mt-1">{diagnosticMessage(item.reason)} {' '}{diagnosticAction(item, true)}</p>
        </li>)}
      </ul>
      {unavailableModels.length > MAX_VISIBLE_CANDIDATES ? <p className="py-2 text-xs text-slate-500">{copy('candidate_limit', 'Showing {{count}} of {{total}} models. Narrow the search to see others.', { count: String(MAX_VISIBLE_CANDIDATES), total: String(unavailableModels.length) })}</p> : null}
    </section>;
  }

  function modelHealthUnconfirmed(instance?: RuntimeInstance) {
    return instance?.health_status === 'unknown' || instance?.health_observation === 'no_recent_calls';
  }

  function modelHealthHint(instance?: RuntimeInstance) {
    if (instance?.health_status === 'degraded') return copy('model_health_degraded', 'Degraded health · selectable');
    if (modelHealthUnconfirmed(instance)) {
      return copy('model_health_unconfirmed', 'Health unconfirmed · selectable');
    }
    return '';
  }

  function recentCallsHref(instance: RuntimeInstance) {
    // ProviderCallRecord stores the catalog model ID, not the upstream display name.
    const query = new URLSearchParams({ evidence_provider: instance.provider_id, evidence_model: instance.model_id });
    return `/admin/ai-resources?${query}#provider-model-health`;
  }

  function usageRunEvidence(profile: RuntimeProfile) {
    const run = profile.latest_run;
    if (run === undefined || profile.availability_state === 'paused' || !profile.candidate_instance_ids.length) return null;
    if (!run) return <span data-ui="profile-recent-run" className="mt-1 block text-xs text-slate-500">{copy('usage_run_not_observed', 'No completed run since save (last 14 days)')}</span>;
    const status = run.status === 'succeeded' ? copy('usage_run_succeeded', 'Last run succeeded')
      : run.status === 'failed' ? copy('usage_run_failed', 'Last run failed') : copy('usage_run_canceled', 'Last run canceled');
    return <div className="mt-1 break-words text-xs text-slate-500" data-ui="profile-recent-run">
      <Link target="_blank" rel="noopener" prefetch={false} className="font-medium text-blue-700 underline dark:text-blue-300" href={`/admin/troubleshooting?${new URLSearchParams({ window: '336', site: run.site_id, run_id: run.run_id })}`}>{status}<span className="sr-only"> {copy('opens_new_tab', '(opens in a new tab)')}</span></Link>
      <span className="block">{formatDate(run.finished_at)}</span>
      {run.model_id ? <span className="block">{run.model_id}{run.fallback_used ? ` · ${copy('usage_run_fallback', 'Fallback used')}` : ''}</span> : null}
    </div>;
  }

  function configuredModel(profile: RuntimeProfile, index: 0 | 1, inDialog = false) {
    const id = profile.candidate_instance_ids[index];
    if (!id) return index === 1 ? copy('fallback_unconfigured', 'No fallback configured') : instanceLabel(undefined);
    const instance = instancesById.get(id);
    const block = profile.blocked_candidates.find((item) => item.instance_id === id);
    const label = instance ? instanceLabel(instance)
      : [block?.provider_display_name, block?.model_id || id].filter(Boolean).join(' · ');
    const probe = requiredProbe(profile);
    const evidence = instance && probe ? capabilityEvidence(instance, probe) : null;
    const needsVision = probe === 'vision' && instance && evidence?.state !== 'verified';
    const verified = evidence?.state === 'verified' && block?.reason !== 'capability_unverified';
    const capability = probe === 'vision' ? (zh ? '视觉' : 'Vision') : probe === 'text' ? (zh ? '文本' : 'Text') : (zh ? '生图' : 'Image generation');
    const healthHint = profile.execution_kind === 'text' ? modelHealthHint(instance) : '';
    return <>
      <span className="break-words">{label}</span>
      {!inDialog && probe ? (
        <span className="mt-1 block text-xs text-slate-600 dark:text-slate-300">
          {capability} · {!instance ? copy('status_unknown', 'Unknown') : verified ? copy('probe_summary_verified', 'Verified') : evidence?.error_code || evidence?.state === 'failed'
            ? copy('candidate_status_failed', 'Verification failed') : copy('candidate_status_pending', 'Needs verification')}
        </span>
      ) : null}
      {needsVision && (!block || block.reason === 'capability_unverified') ? (
        <span className="mt-1 block text-xs text-amber-800 dark:text-amber-300">{copy('vision_pending', 'Vision verification required')}</span>
      ) : block ? <span data-ui="runtime-profile-model-block" className="mt-1 block text-xs text-amber-800 dark:text-amber-300">
        <strong>{copy('model_not_selectable', 'Not selectable')}</strong>{' · '}
        {diagnosticMessage(block.reason)} {' '}{diagnosticAction(block, inDialog)}
      </span> : (healthHint || instance?.upstream_status === 'missing_from_latest_catalog') ? (
        <span className="mt-1 block text-xs text-amber-800 dark:text-amber-300">
          {[
            instance?.upstream_status === 'missing_from_latest_catalog' ? copy('catalog_unconfirmed', 'Catalog unconfirmed') : '',
            healthHint,
          ].filter(Boolean).join(' · ')}
        </span>
      ) : null}
    </>;
  }

  function taskLabel(task: string): string {
    const labels: Record<string, string> = {
      content_summary: copy('task_content_summary', 'Summarize content'),
      content_rewrite: copy('task_content_rewrite', 'Rewrite content'),
      article_review: copy('task_article_review', 'Review article'),
      smart_ask: copy('task_smart_ask', 'Smart Ask'),
      text_generation: copy('task_text_generation', 'Generate text'),
      workspace_readonly: copy('task_workspace_readonly', 'AI Workspace (read-only)'),
      editorial_notes: copy('task_editorial_notes', 'Suggest editorial improvements'),
      alt_text_suggest: copy('task_alt_text_suggest', 'Suggest image alternative text'),
      image_generation: copy('task_image_generation', 'Generate an image'),
      image_editing: copy('task_image_editing', 'Edit an image with a reference'),
    };
    return Object.hasOwn(labels, task) ? labels[task] : copy('task_unknown', 'Unrecognized task: {{task}}', { task });
  }

  const mediaRecognitionFeedback = <>
          {policyRecovery ? <div role="status" data-ui="media-recognition-write-recovery" className="mt-3 text-sm text-amber-800 dark:text-amber-200">
            <p>{policyRecovery === 'pending' ? copy('write_unknown', 'The save result is unknown. Your draft is retained; saving is paused until the latest state can be read. Recovery only reads.') : copy('write_recovered', 'Latest state read. Your draft is retained for comparison; recovery did not submit another save.')}</p>
            {policyRecovery === 'pending' ? <button type="button" className="btn btn-secondary btn-sm mt-2" disabled={mediaRecognitionLoading || mediaRecognitionSaving || saving} onClick={() => void loadMediaRecognitionPolicy()}>{copy('recover_read', 'Read latest state')}</button> : null}
          </div> : null}
          {mediaRecognitionError ? (
            <div role="alert" className="mt-3 flex flex-wrap items-center justify-between gap-3 text-sm text-rose-700 dark:text-rose-300">
              <span>{mediaRecognitionError}</span>
              <div className="flex flex-wrap items-center gap-2">
                {mediaRecognitionErrorCode === MEDIA_RECOGNITION_PROFILE_UNAVAILABLE_ERROR ? (
                  <Link className="font-semibold text-blue-700 hover:underline dark:text-blue-300" href="/admin/runtime-profiles?profile=cloud.vision-runtime" onClick={(event) => { const profile = drafts.find((item) => item.profile_id === 'cloud.vision-runtime'); if (profile) { event.preventDefault(); setMediaRecognitionExpanded(false); openProfile(profile); } }}>
                    {copy('media_recognition_configure_profile', 'Configure and verify model')}
                  </Link>
                ) : null}
                <button type="button" className="btn btn-secondary btn-sm" disabled={mediaRecognitionLoading || mediaRecognitionSaving || saving || Boolean(probingInstanceId)} onClick={() => void loadMediaRecognitionPolicy({ preserveDraft: mediaRecognitionLoaded })}>
                  {t('common.retry')}
                </button>
              </div>
            </div>
          ) : null}

    {mediaRecognitionBlocked && !mediaRecognitionDirty && !mediaRecognitionError && !mediaRecognitionExpanded ? <p role="alert" className="mt-2 text-sm text-amber-800 dark:text-amber-200">{copy('media_recognition_profile_required', 'Verify models in Vision understanding before enabling background recognition.')}</p> : null}
          {mediaRecognitionValidationError && mediaRecognitionDirty && (!mediaRecognitionExpanded || (mediaRecognitionForm.enabled && !mediaRecognitionModelReady) || mediaEditingField !== mediaValidationField) ? (
            <p className="mt-3 text-sm text-rose-700 dark:text-rose-300" role="alert">
              {mediaRecognitionValidationError}
            </p>
          ) : null}
  </>;

  if (loading && !data) {
    return <LoadingFallback />;
  }

  return (
    <BackofficePageStack className="space-y-3" data-page-model="configuration">
      <BackofficeConfigurationHeader
        title={`${copy('title', 'Runtime Profiles')}${data ? ` · ${drafts.length}` : ''}`}
        description={copy('description', 'Configure the Cloud-hosted candidate chain for WordPress connector tasks. This is runtime routing metadata, not local ability or workflow truth.') + ' ' + copy('boundary_notice', 'The local plugin still owns abilities, workflows, prompts, profile adoption, approvals, audit, and final WordPress writes.')}
        secondaryAction={(
          <div className="flex flex-col items-end gap-1 self-start">
            <div className="flex flex-wrap items-center justify-end gap-2">
              <Link href="/admin/ai-resources" className="btn btn-secondary">
                {copy('action_open_suppliers', 'Model suppliers')}
              </Link>
              {data ? <button type="button" className="btn btn-ghost btn-sm" onClick={() => setReferenceView('contract')}>{copy('action_technical_info', 'Technical information')}</button> : null}
            </div>
            {data ? (
              <div data-ui="media-recognition-policy" className="min-w-0">
                <div className="flex min-w-0 flex-col items-end gap-y-0.5">
                  <div className="flex min-w-0 flex-wrap items-center justify-end gap-x-3 gap-y-1 text-[length:var(--admin-font-body)]">
                    <div className="flex shrink-0 items-center gap-1.5 text-slate-800 dark:text-slate-200">
                      <span className="font-semibold">{copy('media_recognition_title', 'Site media recognition')}</span>
                      <span aria-hidden="true" className="text-slate-400 dark:text-slate-500">·</span>
                      <BackofficeStatusBadge label={mediaRecognitionStatusLabel} status={mediaRecognitionStatusTone} />
                    </div>
                    <button type="button" className="shrink-0 font-medium text-blue-700 hover:underline dark:text-blue-300" disabled={saving || mediaRecognitionSaving || Boolean(probingInstanceId)} onClick={() => setMediaRecognitionExpanded(true)}>{copy('action_configure', 'Configure')}</button>
                  </div>
                  <dl className="min-w-0 text-right text-[length:var(--admin-font-meta)] leading-[var(--admin-font-meta-leading)] text-slate-500 dark:text-slate-400">
                    <div>
                      <dt className="sr-only">{copy('media_recognition_window_short', 'Window')}</dt>
                      <dt className="sr-only">{copy('media_recognition_daily_limit_short', 'Daily limit')}</dt>
                      <dd>
                        {mediaRecognitionLoaded
                          ? `${savedMediaRecognitionPolicy.window_start}-${savedMediaRecognitionPolicy.window_end} ${savedMediaRecognitionPolicy.timezone} · ${copy('media_recognition_daily_limit_summary', '{{count}} images/day', { count: savedMediaRecognitionPolicy.daily_limit })}`
                          : '—'}
                      </dd>
                    </div>
                  </dl>
                </div>
                {mediaRecognitionDirty ? <p role="status" className="mt-1 text-right text-[length:var(--admin-font-meta)] leading-[var(--admin-font-meta-leading)] text-amber-800 dark:text-amber-200">{copy('media_recognition_draft_summary', 'Saved settings shown. Your unsaved draft is retained in Configure.')}</p> : null}
                {!mediaRecognitionExpanded ? mediaRecognitionFeedback : null}
              </div>
            ) : null}
          </div>
        )}
        summaryItems={[
          ...(configuredCount > 0 ? [{ label: copy('summary_configured', 'Configured'), value: String(configuredCount) }] : []),
          ...(unconfiguredCount > 0 ? [{ label: copy('summary_unconfigured', 'Unconfigured'), value: String(unconfiguredCount) }] : []),
          ...(pausedCount > 0 ? [{ label: copy('summary_paused', 'Paused'), value: String(pausedCount) }] : []),
          ...(attentionCount > 0 ? [{ label: copy('summary_configuration_error', 'Configuration error'), value: String(attentionCount) }] : []),
        ]}
      />

      {profileRecovery ? (
        <div role="status" data-ui="runtime-profile-write-recovery" className="border-l-2 border-amber-300 px-3 py-2 text-sm text-amber-800 dark:text-amber-200">
          <p>{profileRecovery === 'pending'
            ? copy('write_unknown', 'The save result is unknown. Your draft is retained; saving is paused until the latest state can be read. Recovery only reads.')
            : copy('write_recovered', 'Latest state read. Your draft is retained for comparison; recovery did not submit another save.')}</p>
          {profileRecovery === 'pending' ? <button type="button" className="btn btn-secondary btn-sm mt-2" disabled={loading || saving} onClick={() => void loadProfiles()}>{copy('recover_read', 'Read latest state')}</button> : null}
        </div>
      ) : null}

      {error ? (
        <div role="alert" className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/25 dark:text-rose-200">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <span>{error}</span>
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => void loadProfiles()}>
              {t('common.retry')}
            </button>
          </div>
        </div>
      ) : null}
      {data ? <AdminMutationReceipt receipt={receipt} title={copy('receipt_title', 'Latest profile change')} /> : null}

      {data ? (
        <div className="min-w-0">
        {linkedModel ? <div data-ui="runtime-linked-model" className="mb-2 flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-slate-200 px-3 py-2 text-sm dark:border-slate-800">
          <strong className="break-all">{linkedProvider ? `${linkedProvider} · ` : ''}{linkedModel}</strong>
          {linkedActiveUses.length ? <><span>{copy('linked_model_available_uses', 'Candidate for:')}</span>{linkedActiveUses.map((profile) => <button key={profile.profile_id} type="button" className="text-blue-700 underline dark:text-blue-300" disabled={saving || mediaRecognitionSaving || Boolean(probingInstanceId)} onClick={() => openProfile(profile)}>{profileName(profile)}</button>)}</> : linkedBlock ? <span>{diagnosticMessage(linkedBlock.reason)} {' '}{diagnosticAction(linkedBlock, false)}</span> : linkedUses.length ? <span>{copy('linked_model_paused_uses', 'Matching uses are paused: {{uses}}.', { uses: linkedUses.map(profileName).join(', ') })}</span> : <span>{copy('linked_model_no_active_use', 'Not available for an active use. Open a use to see the reason.')}</span>}
        </div> : null}
        <AdminDataTableFrame
          title={hasDefaultModelGroups && !showCompatibility
            ? `${zh ? '默认模型' : 'Default models'} · ${defaultProfiles.length}`
            : `${copy('directory_title', 'Hosted profile directory')} · ${visibleProfiles.length}`}
          dataUi="runtime-profile-table"
          headerActions={<div className="flex flex-wrap items-center justify-end gap-2">
            {hasDefaultModelGroups && compatibilityProfiles.length ? <button type="button" className="btn btn-ghost btn-sm" aria-expanded={showCompatibility} aria-controls="runtime-profile-rows" onClick={() => setShowCompatibility(!showCompatibility)}>{showCompatibility ? copy('hide_compatibility_profiles', 'Hide compatibility uses') : copy('compatibility_profiles', 'Show compatibility uses')} · {compatibilityProfiles.length}</button> : null}
            {probeSummaryError ? <span className="text-xs text-rose-700 dark:text-rose-300">{copy('probe_summary_unavailable', 'History unavailable')}</span> : probeSummary?.totals.failed ? <span className="text-xs text-rose-700 dark:text-rose-300">{copy('probe_summary_window', 'Last {{days}} days', { days: String(Math.max(1, Math.round(probeSummary.window_minutes / 1440))) })} · {copy('probe_summary_failed_count', '{{count}} failed verifications', { count: String(probeSummary.totals.failed) })}</span> : null}
            <button type="button" className="btn btn-ghost btn-sm" onClick={() => setReferenceView('probes')}>{copy('action_verification_records', 'Verification records')}</button>
          </div>}
          density="compact"
        >
          {drafts.length === 0 ? <BackofficeEmptyState
            title={copy('empty_title', 'No hosted runtime profiles')}
            description={copy('empty_description', 'The WordPress connector has not projected any Cloud-hosted task profiles.')}
          /> : (
          <table className="w-full table-fixed text-left text-sm">
            <colgroup>
              <col className={showFallbackColumn ? 'w-[24%]' : 'w-[31%]'} />
              <col className={showFallbackColumn ? 'w-[28%]' : 'w-[35%]'} />
              {showFallbackColumn ? <col className="w-[24%]" /> : null}
              <col className={showFallbackColumn ? 'w-[14%]' : 'w-[20%]'} />
              <col className={showFallbackColumn ? 'w-[10%]' : 'w-[14%]'} />
            </colgroup>
            <thead className="border-b border-slate-200 text-xs text-slate-500 dark:border-slate-800">
              <tr><th className="px-3 py-2">{copy('column_profile', 'Usage')}</th><th className="px-3 py-2">{copy('primary_model', 'Primary model')}</th>{showFallbackColumn ? <th className="px-3 py-2">{copy('fallback_model', 'Fallback model')}</th> : null}<th className="px-3 py-2">{t('common.status')}</th><th className="px-3 py-2 text-right">{copy('column_action', 'Action')}</th></tr>
            </thead>
            <tbody id="runtime-profile-rows" className="divide-y divide-slate-200 dark:divide-slate-800">
              {visibleProfiles.map((profile) => {
                const tone = profileTone(profile, instancesById);
                const paused = profile.availability_state === 'paused';
                return <tr key={profile.profile_id} data-profile-id={profile.profile_id} data-selected={profile.profile_id === activeProfileId ? 'true' : 'false'}>
                  <th className="px-3 py-3 text-left align-top" scope="row">
                    <span className="block font-semibold">{profileName(profile)}</span>
                    <span className="mt-1 block text-xs font-normal text-slate-500">{copy(`${profileLabelKey(profile)}_tasks`, profile.description)}</span>
                    {isTextModelUseDetail(profile) ? <span className="mt-1 block text-xs font-medium">{copy('text_model_usage', 'Uses the Text model')}</span> : null}
                  </th>
                  <td className="break-words px-3 py-3 align-top">{configuredModel(profile, 0)}</td>
                  {showFallbackColumn ? <td className="break-words px-3 py-3 align-top">{profile.candidate_instance_ids[1] ? configuredModel(profile, 1) : instanceLabel(undefined)}</td> : null}
                  <td className="px-3 py-3 align-top"><span className="inline-flex items-center gap-1"><BackofficeStatusBadge status={paused ? 'disabled' : tone} label={paused ? copy('status_paused', 'Paused') : !profile.candidate_instance_ids.length ? copy('summary_unconfigured', 'Unconfigured') : tone === 'error' ? copy('summary_configuration_error', 'Configuration error') : copy('status_configured', 'Usage configured')} /></span>{usageRunEvidence(profile)}</td>
                  <td className="px-3 py-3 text-right align-top"><button type="button" className="btn btn-secondary btn-sm whitespace-nowrap" disabled={saving || mediaRecognitionSaving || Boolean(probingInstanceId)} onClick={() => openProfile(profile)}>{isTechnicalProfile(profile) ? copy('text_model_view_usage', 'View usage') : copy('action_configure', 'Configure')}</button></td>
                </tr>;
              })}
            </tbody>
          </table>
          )}
        </AdminDataTableFrame>
        </div>
      ) : null}

      <AdminContextDrawer
        open={Boolean(referenceView)}
        title={referenceView === 'probes' ? copy('probe_summary_title', 'Capability verification history') : copy('contract_details', 'Hosted runtime contract details')}
        titleId="runtime-reference-title"
        closeLabel={t('common.close')}
        onClose={() => setReferenceView('')}
      >
        {referenceView === 'probes' ? <div data-ui="runtime-probe-history">
          {probeSummaryError ? (
            <div><p className="text-sm text-rose-700 dark:text-rose-300">{probeSummaryError}</p><button type="button" className="btn btn-secondary btn-sm mt-2" onClick={() => void loadProbeSummary()}>{t('common.retry')}</button></div>
          ) : probeSummary ? (
            <div className="space-y-3 text-sm">
              <div className="flex flex-wrap items-center gap-x-5 gap-y-1 text-slate-600 dark:text-slate-300">
                <span>{copy('probe_summary_window', 'Last {{days}} days', { days: String(Math.max(1, Math.round(probeSummary.window_minutes / 1440))) })}</span>
                <span>{copy('probe_summary_attempts', '{{count}} attempts', { count: String(probeSummary.totals.attempts) })}</span>
                <span>{probeSummary.totals.attempts ? copy('probe_summary_success_rate', '{{rate}}% verified', { rate: String(Math.round(probeSummary.totals.success_rate * 100)) }) : copy('probe_summary_rate_unknown', 'Verification rate: —')}</span>
              </div>
              {probeSummary.totals.attempts === 0 ? (
                <p className="text-slate-500 dark:text-slate-400">{copy('probe_summary_empty', 'No capability probes have been recorded yet. Verify a selected candidate to start collecting evidence.')}</p>
              ) : (
                <>
                  <table data-ui="probe-summary-comparison" className="w-auto text-left text-xs [&_th:not(:first-child)]:text-right [&_td]:text-right">
                    <thead className="border-b border-slate-200 text-slate-500 dark:border-slate-800 dark:text-slate-400">
                      <tr>
                        <th className="py-1.5 pr-3" scope="col">{copy('probe_summary_capability', 'Capability')}</th>
                        <th className="py-1.5 pr-3" scope="col">{copy('probe_summary_attempts_column', 'Attempts')}</th>
                        <th className="py-1.5 pr-3" scope="col">{copy('probe_summary_verified', 'Verified')}</th>
                        <th className="py-1.5" scope="col">{copy('probe_summary_failed', 'Failed')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                      {probeSummary.by_capability.map((item) => (
                        <tr key={item.capability}>
                          <th className="py-1.5 pr-3 font-medium text-slate-800 dark:text-slate-200" scope="row">{item.capability}</th>
                          <td className="py-1.5 pr-3 tabular-nums">{item.attempts}</td>
                          <td className="py-1.5 pr-3 tabular-nums">{item.verified}</td>
                          <td className="py-1.5 tabular-nums">{item.failed}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                  {probeSummary.recent_failures.length ? (
                    <p className="text-xs text-rose-700 dark:text-rose-300">
                      {copy('probe_summary_recent_failure', 'Latest failure: {{capability}} / {{code}}', {
                        capability: probeSummary.recent_failures[0].capability,
                        code: probeSummary.recent_failures[0].error_code || probeSummary.recent_failures[0].state,
                      })}
                    </p>
                  ) : null}
                </>
              )}
            </div>
          ) : (
            <p className="text-sm text-slate-500 dark:text-slate-400">{copy('probe_summary_loading', 'Loading capability verification history...')}</p>
          )}
        </div> : null}
        {referenceView === 'contract' && data ? <dl className="grid gap-4 text-sm">
          <div><dt className="text-xs text-slate-500 dark:text-slate-400">{copy('contract_version', 'Contract version')}</dt><dd className="mt-1 break-all font-mono text-xs">{data.contract_version}</dd></div>
          <div><dt className="text-xs text-slate-500 dark:text-slate-400">{copy('connector', 'Connector')}</dt><dd className="mt-1 break-all font-mono text-xs">{data.connector_id}</dd></div>
          <div><dt className="text-xs text-slate-500 dark:text-slate-400">{copy('operation_contract', 'Operation contract')}</dt><dd className="mt-1 break-all font-mono text-xs">{data.operation_contract_version}</dd></div>
          <div><dt className="text-xs text-slate-500 dark:text-slate-400">{copy('surface', 'Surface')}</dt><dd className="mt-1 break-all font-mono text-xs">{data.surface}</dd></div>
        </dl> : null}
      </AdminContextDrawer>

      <AdminWorkbenchDialog
        open={mediaRecognitionExpanded}
        title={copy('media_recognition_title', 'Site media recognition')}
        titleId="media-recognition-dialog-title"
        headerAccessory={<BackofficeStatusBadge label={mediaRecognitionStatusLabel} status={mediaRecognitionStatusTone} />}
        saving={mediaRecognitionSaving || saving || Boolean(probingInstanceId)}
        closeLabel={t('common.close')}
        cancelLabel={t('common.close')}
        saveLabel={copy('media_recognition_save', 'Save recognition policy')}
        savingLabel={copy('media_recognition_saving', 'Saving...')}
        footerNotice={copy('media_recognition_draft_notice', 'Closing retains your draft on this page. Save applies this policy immediately.')}
        footerActions={<div className="flex flex-wrap gap-2">
          <button type="button" className="btn btn-secondary btn-sm" disabled={mediaRecognitionSaving || saving || Boolean(probingInstanceId)} onClick={() => setMediaRecognitionExpanded(false)}>{t('common.close')}</button>
          <button type="submit" className="btn btn-primary btn-sm" disabled={!mediaRecognitionLoaded || policyRecovery === 'pending' || mediaRecognitionLoading || mediaRecognitionSaving || saving || Boolean(probingInstanceId) || !mediaRecognitionDirty || Boolean(mediaRecognitionValidationError)}>{mediaRecognitionSaving ? copy('media_recognition_saving', 'Saving...') : copy('media_recognition_save', 'Save recognition policy')}</button>
        </div>}
        density="compact"
        onClose={() => setMediaRecognitionExpanded(false)}
        onSubmit={() => void saveMediaRecognitionPolicy()}
      >
          <p className="text-sm text-slate-600 dark:text-slate-300">{copy('media_recognition_description', 'Background recognition uses the vision configuration. Set the schedule and daily limit here.')}</p>
          {mediaRecognitionFeedback}
          <div className="mt-3">
          {mediaRecognitionLoaded ? (
          <fieldset className="min-w-0" disabled={!mediaRecognitionLoaded || policyRecovery === 'pending' || mediaRecognitionLoading || mediaRecognitionSaving || saving || Boolean(probingInstanceId)}>
            <AdminConfigurationTable
              ariaLabel={copy('media_recognition_table_label', 'Site media recognition policy')}
              itemHeading={copy('configuration_item_heading', 'Setting')}
              valueHeading={copy('configuration_value_heading', 'Current value')}
              detailHeading={copy('configuration_detail_heading', 'Action / note')}
              density="compact"
            >
              <AdminConfigurationRow
                rowId="media-recognition-model"
                label={copy('media_recognition_model', 'Recognition model')}
                value={mediaRecognitionLoading
                  ? t('common.loading')
                  : mediaRecognitionPrimary
                    ? <div className="space-y-1">
                        <div className="font-medium">{instanceLabel(mediaRecognitionPrimary)}</div>
                        <div className="text-xs text-slate-500 dark:text-slate-400">
                          {mediaRecognitionFallback
                            ? copy('media_recognition_fallback_named', 'Fallback: {{model}}', { model: instanceLabel(mediaRecognitionFallback) })
                            : copy('media_recognition_no_fallback', 'No fallback model')}
                        </div>
                      </div>
                    : copy('model_unassigned', 'Not assigned')}
                detail={<div className="flex flex-wrap items-center gap-2">
                  <span>{copy('media_recognition_model_inherited', 'Uses the Vision understanding configuration.')}</span>
                  <Link className="font-semibold text-blue-700 hover:underline dark:text-blue-300" href="/admin/runtime-profiles?profile=cloud.vision-runtime" onClick={(event) => { const profile = drafts.find((item) => item.profile_id === 'cloud.vision-runtime'); if (profile) { event.preventDefault(); setMediaRecognitionExpanded(false); openProfile(profile); } }}>
                    {copy('media_recognition_configure_profile', 'Configure and verify model')}
                  </Link>
                </div>}
              />
              <AdminConfigurationRow
                rowId="media-recognition-enabled"
                label={copy('media_recognition_background', 'Background recognition')}
                value={mediaRecognitionForm.enabled
                  ? copy('media_recognition_enabled', 'Enabled')
                  : copy('media_recognition_disabled', 'Disabled')}
                detail={<div className="flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    role="switch"
                    aria-label={copy('media_recognition_toggle', 'Enable background media recognition')}
                    aria-checked={mediaRecognitionForm.enabled}
                    className={mediaRecognitionSwitchClassName(mediaRecognitionForm.enabled)}
                    disabled={mediaRecognitionLoading || (!mediaRecognitionForm.enabled && !mediaRecognitionModelReady)}
                    onClick={() => setMediaRecognitionForm((current) => ({ ...current, enabled: !current.enabled }))}
                  >
                    <span className={`inline-block h-5 w-5 rounded-full bg-white shadow-sm transition ${mediaRecognitionForm.enabled ? 'translate-x-5' : 'translate-x-0.5'}`} />
                  </button>
                  {!mediaRecognitionModelReady ? (
                    <span className="text-amber-700 dark:text-amber-300">
                      {copy('media_recognition_profile_required', 'Verify models in Vision understanding before enabling background recognition.')}
                    </span>
                  ) : null}
                </div>}
              />
              <AdminConfigurationRow
                rowId="media-recognition-window"
                label={copy('media_recognition_window', 'Background execution window')}
                value={<div className="grid max-w-sm grid-cols-2 gap-2">
                  <input
                    aria-label={copy('media_recognition_window_start', 'Window start')}
                    className="input w-full"
                    type="time"
                    onFocus={() => setMediaEditingField('window_start')}
                    onBlur={() => setMediaEditingField('')}
                    value={mediaRecognitionForm.window_start}
                    onChange={(event) => setMediaRecognitionForm((current) => ({ ...current, window_start: event.target.value }))}
                  />
                  <input
                    aria-label={copy('media_recognition_window_end', 'Window end')}
                    className="input w-full"
                    type="time"
                    onFocus={() => setMediaEditingField('window_end')}
                    onBlur={() => setMediaEditingField('')}
                    value={mediaRecognitionForm.window_end}
                    onChange={(event) => setMediaRecognitionForm((current) => ({ ...current, window_end: event.target.value }))}
                  />
                </div>}
                detail={copy('media_recognition_window_note', 'Interactive recognition is not delayed by this window.')}
              />
              <AdminConfigurationRow
                rowId="media-recognition-daily-limit"
                label={copy('media_recognition_daily_limit', 'Daily image limit')}
                value={<input
                  aria-label={copy('media_recognition_daily_limit', 'Daily image limit')}
                  className="input w-40"
                  type="number"
                  min={1}
                  max={10000}
                  step={1}
                  onFocus={() => setMediaEditingField('daily_limit')}
                  onBlur={() => setMediaEditingField('')}
                  value={mediaRecognitionForm.daily_limit}
                  onChange={(event) => setMediaRecognitionForm((current) => ({ ...current, daily_limit: event.target.value }))}
                />}
                detail={copy('media_recognition_daily_limit_note', 'New background work is deferred after this daily limit; queued images are not dropped.')}
              />
              <AdminConfigurationRow
                rowId="media-recognition-timezone"
                label={copy('media_recognition_timezone', 'Platform timezone')}
                value={<span className="font-mono text-xs">{mediaRecognitionForm.timezone}</span>}
                detail={<div className="flex flex-wrap items-center gap-2">
                  <span>{copy('media_recognition_timezone_note', 'The execution window is interpreted in this platform timezone.')}</span>
                  <Link className="font-semibold text-blue-700 hover:underline dark:text-blue-300" href="/admin/service-settings?tab=system">
                    {copy('media_recognition_change_timezone', 'Change system timezone')}
                  </Link>
                </div>}
              />
            </AdminConfigurationTable>
          </fieldset>
          ) : null}
          </div>
      </AdminWorkbenchDialog>

      <AdminWorkbenchDialog
        open={Boolean(editingProfile)}
        title={profileAdvancedOpen ? copy('advanced_settings', 'Advanced settings') : readOnlyEditingProfile ? copy('text_model_view_usage', 'View usage') : copy('dialog_title', 'Configure candidate chain')}
        titleId="runtime-profile-dialog-title"
        headerAccessory={editingProfile ? (
          <>
            <span className="text-xs text-slate-500 dark:text-slate-400">{profileName(editingProfile)}</span>
            {!profileAdvancedOpen && !readOnlyEditingProfile ? <button ref={advancedTriggerRef} data-ui="runtime-profile-advanced-trigger" type="button" className="text-xs font-semibold text-blue-700 hover:underline disabled:opacity-50 dark:text-blue-300" disabled={saving || loading || Boolean(probingInstanceId)} onClick={openAdvancedSettings}>
              {copy('advanced_settings', 'Advanced settings')}{advancedSettingsDirty ? <span className="ml-1 text-amber-800 dark:text-amber-200">· {copy('advanced_unsaved', 'Unsaved')}</span> : null}
            </button> : null}
          </>
        ) : null}
        saving={saving || Boolean(probingInstanceId)}
        closeLabel={t('common.close')}
        cancelLabel={t('common.cancel')}
        saveLabel={copy('action_save_usage', 'Save usage')}
        savingLabel={probingInstanceId ? copy('verifying', '验证中...') : copy('action_saving', 'Saving...')}
        footerNotice={readOnlyEditingProfile ? '' : profileAdvancedOpen ? copy('advanced_draft_notice', 'Changes stay in this usage draft. Return to the candidate chain, then Save usage to apply.') : copy('dialog_save_notice', 'Save applies this usage immediately. Cancel discards changes.')}
        footerActions={readOnlyEditingProfile ? (
          <button type="button" className="btn btn-secondary btn-sm" disabled={saving} onClick={() => setEditingProfile(null)}>{t('common.close')}</button>
        ) : profileAdvancedOpen ? <button ref={advancedBackRef} type="submit" className="btn btn-secondary btn-sm" disabled={saving}>{copy('action_back_to_candidates', 'Back to candidate chain')}</button> : profileRecovery === 'pending' ? (
          <button type="button" className="btn btn-secondary btn-sm" disabled={loading || saving} onClick={() => void loadProfiles()}>{copy('recover_read', 'Read latest state')}</button>
        ) : undefined}
        density="compact"
        width={profileAdvancedOpen || readOnlyEditingProfile ? 'compact' : 'wide'}
        contentMode={profileAdvancedOpen || readOnlyEditingProfile ? 'scroll' : 'contained'}
        onClose={() => { if (profileAdvancedOpen) { returnToCandidateChain(); return; } setEditingProfile(null); setProbeError(''); }}
        onSubmit={() => void saveProfiles()}
      >
        {profileRecovery ? <p role="status" className="shrink-0 text-sm text-amber-800 dark:text-amber-200">{profileRecovery === 'pending' ? copy('write_unknown', 'The save result is unknown. Your draft is retained; saving is paused until the latest state can be read. Recovery only reads.') : copy('write_recovered', 'Latest state read. Your draft is retained for comparison; recovery did not submit another save.')}</p> : null}
        {advancedValidationError && (advancedValidationAttempted || advancedEditingField !== advancedValidationField) ? <p role="alert" className="text-sm text-rose-700 dark:text-rose-300">{advancedValidationError}</p> : null}
        {probeError ? (
          <div
            role="alert"
            data-ui="runtime-profile-probe-error"
            className="shrink-0 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-800 dark:border-rose-900 dark:bg-rose-950/25 dark:text-rose-200"
          >
            {probeError}
          </div>
        ) : null}
        {editingProfile ? (
          <fieldset disabled={saving || loading || profileRecovery === 'pending' || Boolean(probingInstanceId)} className="flex min-h-0 min-w-0 flex-1 flex-col gap-2.5">
            {profileAdvancedOpen ? (
              <AdminConfigurationTable ariaLabel={copy('advanced_settings', 'Advanced settings')} itemHeading={copy('configuration_item_heading', 'Setting')} valueHeading={copy('configuration_value_heading', 'Current value')} detailHeading={copy('configuration_detail_heading', 'Action / note')} density="compact">
              <AdminConfigurationRow
                rowId="runtime-timeout"
                label={copy('timeout', 'Timeout')}
                value={(
                  <input
                    ref={advancedTimeoutRef}
                    id="runtime-profile-timeout"
                    onFocus={() => setAdvancedEditingField('timeout')}
                    onBlur={() => setAdvancedEditingField('')}
                    type="number"
                    min={1}
                    max={(editingProfile.max_timeout_ms || 120000) / 1000}
                    step={1}
                    value={editingProfile.timeout_ms / 1000}
                    onChange={(event) => { setAdvancedValidationAttempted(false); updateProfile(editingProfile.profile_id, { timeout_ms: Number(event.target.value) * 1000 }); }}
                    className="input w-36"
                    aria-label={copy('timeout', 'Timeout')}
                  />
                )}
                detail={copy('timeout_seconds_note', 'Seconds; maximum {{max}}.', {
                  max: String((editingProfile.max_timeout_ms || 120000) / 1000),
                })}
              />
              <AdminConfigurationRow
                rowId="runtime-fallback-policy"
                label={copy('allow_fallback', 'Allow fallback')}
                value={(
                  <label className="inline-flex cursor-pointer items-center gap-2">
                    <input
                      type="checkbox"
                      checked={editingProfile.allow_fallback}
                      onChange={(event) => updateProfile(editingProfile.profile_id, { allow_fallback: event.target.checked })}
                    />
                    {!editingProfile.candidate_instance_ids[1] ? copy('fallback_unconfigured', 'No fallback configured') : editingProfile.allow_fallback ? copy('enabled', 'Enabled') : copy('disabled', 'Disabled')}
                  </label>
                )}
                detail={copy('fallback_policy_note', 'Uses the selected fallback only when the primary route fails.')}
              />
              <AdminConfigurationRow
                rowId="runtime-retries"
                label={copy('retries', 'Retries')}
                value={(
                  <input
                    id="runtime-profile-retries"
                    onFocus={() => setAdvancedEditingField('retries')}
                    onBlur={() => setAdvancedEditingField('')}
                    type="number"
                    min={0}
                    max={1}
                    value={editingProfile.max_retries}
                    onChange={(event) => { setAdvancedValidationAttempted(false); updateProfile(editingProfile.profile_id, { max_retries: Number(event.target.value) }); }}
                    className="input w-24"
                    aria-label={copy('retries', 'Retries')}
                  />
                )}
                detail={copy('retry_note', 'Bounded to 0 or 1 retry.')}
              />
              </AdminConfigurationTable>
            ) : null}
            <div className={profileAdvancedOpen ? 'hidden' : 'contents'}>
            <div data-ui="runtime-profile-tasks" className="shrink-0 text-xs text-slate-500">
              {editingProfile.availability_state === 'paused' ? <p className="mb-1 font-semibold">{copy('usage_paused_runtime', 'Paused · runtime calls are disabled; saved models are retained.')}</p> : null}
              <p className="font-medium">{copy('task_list', 'Applicable tasks')}: {editingProfile.tasks.map(taskLabel).join(' · ') || '—'}</p>
              <p className="mt-1">{copy('column_updated', 'Updated')}: {formatDate(editingProfile.updated_at) || '—'}</p>
            </div>
            {readOnlyEditingProfile ? (
              <section data-ui="runtime-profile-text-model-usage" className="space-y-2 border-t border-slate-200 pt-2 text-sm dark:border-slate-800">
                {isTextModelUseDetail(editingProfile) ? <p className="font-medium">{copy('text_model_usage', 'Uses the Text model')}</p> : null}
                <dl className="space-y-1">
                  <div><dt className="inline font-semibold">{copy('primary_model', 'Primary model')}</dt>{': '}<dd className="inline">{configuredModel(editingProfile, 0)}</dd></div>
                  {editingProfile.candidate_instance_ids[1] ? <div><dt className="inline font-semibold">{copy('fallback_model', 'Fallback model')}</dt>{': '}<dd className="inline">{configuredModel(editingProfile, 1)}</dd></div> : null}
                </dl>
              </section>
            ) : <>
            <section className="flex min-h-0 flex-1 flex-col gap-2.5 pt-1">
              <div data-ui="runtime-profile-model-toolbar" className="flex shrink-0 flex-wrap items-center justify-between gap-x-3 gap-y-2">
                <div className="flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1">
                  <h3 className="text-sm font-semibold text-slate-950 dark:text-white">
                    {copy('candidate_table_title', 'Candidate models')}
                  </h3>
                  <AdminHelpTip label={copy('candidate_help', 'How to choose models')}>{copy('candidate_table_description', 'Choose one primary model and, when needed, one fallback model.')}</AdminHelpTip>
                  {editingProfile.candidate_instance_ids[0] ? (
                    <button type="button" className="text-xs font-semibold text-blue-700 hover:underline dark:text-blue-300" onClick={() => clearCandidate(editingProfile.profile_id, 0)}>
                      {copy('action_clear_primary', 'Clear candidate chain')}
                    </button>
                  ) : null}
                  {editingProfile.candidate_instance_ids[1] ? (
                    <button type="button" className="text-xs font-semibold text-blue-700 hover:underline dark:text-blue-300" onClick={() => clearCandidate(editingProfile.profile_id, 1)}>
                      {copy('action_clear_fallback', 'Clear fallback')}
                    </button>
                  ) : null}
                </div>
                <div className="flex max-w-full flex-wrap items-center gap-2">
                  <select
                    className="input w-40"
                    value={providerFilter}
                    onChange={(event) => setProviderFilter(event.target.value)}
                    aria-label={copy('provider_filter', 'Supplier')}
                  >
                    <option value="">{copy('provider_all', 'All suppliers')}</option>
                    {providers.map(([providerId, label]) => <option key={providerId} value={providerId}>{label}</option>)}
                  </select>
                  <input
                    className="input w-64"
                    type="search"
                    ref={modelSearchRef}
                    value={modelSearch}
                    onChange={(event) => setModelSearch(event.target.value)}
                    placeholder={copy('model_search_placeholder', 'Search supplier or model ID')}
                    aria-label={copy('model_search', 'Search models')}
                  />
                </div>
              </div>
              {selectedCandidateNotes.length ? (
                <ul data-ui="runtime-profile-selected-notes" className="shrink-0 space-y-2 border-l-2 border-slate-200 pl-3 text-xs dark:border-slate-700">
                  {selectedCandidateNotes.map((index) => {
                    const id = editingProfile.candidate_instance_ids[index];
                    const filtered = !visibleCandidateIds.has(id) && candidatePool.some((instance) => instance.instance_id === id);
                    return <li key={index} className="break-words">
                      <strong>{index === 0 ? copy('primary_model', 'Primary model') : copy('fallback_model', 'Fallback model')}</strong>{': '}
                      {configuredModel(editingProfile, index, true)}
                      {filtered ? <span className="ml-2 text-slate-500 dark:text-slate-400">{copy('selected_model_filtered', 'Hidden by current filters')}</span> : null}
                    </li>;
                  })}
                </ul>
              ) : null}
              {requiresCapabilityVerification(editingProfile) ? (
                <p data-ui="capability-verification-notice" className="shrink-0 text-xs text-slate-500 dark:text-slate-400">
                  {editingProbe === 'text' || editingProbe === 'vision'
                    ? copy('text_model_probe_notice', 'Text verification checks plain text and JSON only, not images. Vision checks two shapes separately. Each verification sends up to 2 live requests per model and may incur charges. Saving runs no tests.')
                    : copy('verification_cost_notice', 'Verification sends a real test request to this supplier and may incur a charge. Verify selected models before saving; saving does not start a test.')}
                </p>
              ) : null}

              {candidates.length || showUnavailableModels ? (
                <div data-ui="runtime-profile-candidate-table" className="min-h-0 flex-1 overflow-auto overscroll-contain [scrollbar-gutter:stable]">
                  {showUnavailableModels ? renderUnavailableModels() : null}
                  {candidateGroups.map((group) => {
                    const table = (
                  <table className="w-full min-w-[760px] table-auto text-left text-sm">
                    <colgroup>
                      <col className="w-[18%]" />
                      <col className={editingProfile.profile_id === 'wp-ai.image-generation' ? 'w-[32%]' : 'w-[36%]'} />
                      <col className={editingProfile.profile_id === 'wp-ai.image-generation' ? 'w-[18%]' : 'w-[14%]'} />
                      <col className="w-[10%]" />
                      <col className="w-[10%]" />
                      <col className="w-[12%]" />
                    </colgroup>
                    <thead className="sticky top-0 z-10 border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-500 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
                      <tr>
                        <th className="px-3 py-1.5" scope="col">{copy('column_supplier', 'Supplier')}</th>
                        <th className="px-3 py-1.5" scope="col">{copy('column_model', 'Model')}</th>
                        <th className="px-3 py-1.5" scope="col">{t('common.status')}</th>
                        <th className="whitespace-nowrap px-3 py-1.5 text-center" scope="col">{copy('selected_primary', 'Primary')}</th>
                        <th className="whitespace-nowrap px-3 py-1.5 text-center" scope="col">{copy('selected_fallback', 'Fallback')}</th>
                        <th className="min-w-24 whitespace-nowrap px-3 py-1.5 text-center" scope="col">{t('common.actions')}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100 dark:divide-slate-800/70">
                      {group.candidates.map((instance) => {
                        const primary = editingProfile.candidate_instance_ids[0] === instance.instance_id;
                        const fallback = editingProfile.candidate_instance_ids[1] === instance.instance_id;
                        const evidence = capabilityEvidence(instance, editingProbe);
                        const showVision = editingProbe === 'vision' && editingProfile.availability_state === 'active' && (primary || fallback) && mediaRecognitionProfile?.availability_state === 'active';
                        const vision = showVision ? capabilityEvidence(instance, 'vision') : null;
                        const imageRepair = instance.image_host_repair?.instance_id === instance.instance_id ? instance.image_host_repair : null;
                        const verificationFailed = requiresCapabilityVerification(editingProfile)
                          && evidence?.state !== 'verified'
                          && Boolean(evidence?.error_code);
                        const tone = imageRepair ? 'warning' : verificationFailed ? 'error' : instanceTone(instance, editingProbe);
                        const selectionBlocked = editingProbe === 'text' || editingProbe === 'vision' ? instanceTone(instance) === 'error' : tone === 'error';
                        const showRecentCalls = editingProfile.execution_kind === 'text'
                          && tone === 'warning'
                          && (instance.health_status === 'degraded' || modelHealthUnconfirmed(instance));
                        return (
                          <tr key={instance.instance_id} data-instance-id={instance.instance_id} className="bg-white dark:bg-slate-950">
                            <td className="px-3 py-2 align-middle">
                              <span className="whitespace-nowrap font-medium text-slate-900 dark:text-white">
                                {instance.provider_display_name || instance.provider_id}
                              </span>
                              {instance.region ? (
                                <span className="ml-2 whitespace-nowrap text-xs text-slate-500 dark:text-slate-400">
                                  {instance.region}
                                </span>
                              ) : null}
                            </td>
                            <th className="px-3 py-2 align-middle" scope="row" title={`${instance.model_id} · ${instance.instance_id}`}>
                              <span className="block break-words font-semibold text-slate-950 dark:text-white">{instance.upstream_model_id}</span>
                              {instance.upstream_status === 'missing_from_latest_catalog' ? (
                                <span className="mt-0.5 block text-xs font-normal text-amber-700 dark:text-amber-300">
                                  {copy('candidate_upstream_missing', 'Enabled; catalog unconfirmed. The latest account catalog did not return this model.')}
                                </span>
                              ) : null}
                            </th>
                            <td className="px-3 py-2 align-middle">
                              <BackofficeStatusBadge
                                label={imageRepair?.status === 'pending'
                                  ? copy('image_host_pending', 'Host approval required')
                                  : imageRepair?.status === 'approved'
                                    ? copy('image_host_retest', 'Host approved · Verify again')
                                    : verificationFailed
                                  ? copy('candidate_status_failed', 'Verification failed')
                                  : tone === 'success'
                                    ? editingProbe === 'text' ? copy('text_verified', 'Text verified')
                                      : requiresCapabilityVerification(editingProfile) ? copy('candidate_status_verified', 'Capability verified') : instance.upstream_status === 'missing_from_latest_catalog' ? copy('catalog_unconfirmed', 'Catalog unconfirmed') : copy('candidate_status_configured', 'Configured')
                                    : tone === 'error'
                                      ? copy('candidate_status_unavailable', 'Unavailable')
                                      : requiresCapabilityVerification(editingProfile)
                                        ? copy('candidate_status_pending', 'Needs verification')
                                        : modelHealthHint(instance) || (instance.upstream_status === 'missing_from_latest_catalog'
                                          ? copy('catalog_unconfirmed', 'Catalog unconfirmed')
                                          : copy('candidate_status_unconfirmed', 'Status unconfirmed'))}
                                status={tone === 'success'
                                  && !requiresCapabilityVerification(editingProfile)
                                  && instance.upstream_status === 'missing_from_latest_catalog'
                                  ? 'warning'
                                  : tone}
                              />
                              {imageRepair ? <p className="mt-1 break-words text-xs text-slate-500 dark:text-slate-400">{imageRepair.detected_host}</p> : null}
                            </td>
                            <td className="min-w-24 whitespace-nowrap px-3 py-2 text-center align-middle">
                              <input
                                type="radio"
                                name={`runtime-primary-${editingProfile.profile_id}`}
                                checked={primary}
                                disabled={selectionBlocked}
                                onChange={() => setCandidate(editingProfile.profile_id, 0, instance.instance_id)}
                                aria-label={copy('select_primary_named', 'Use {{name}} as primary', { name: instance.upstream_model_id })}
                              />
                            </td>
                            <td className="px-3 py-2 text-center align-middle">
                              <input
                                type="radio"
                                name={`runtime-fallback-${editingProfile.profile_id}`}
                                checked={fallback}
                                disabled={selectionBlocked || primary || !editingProfile.candidate_instance_ids[0]}
                                onChange={() => setCandidate(editingProfile.profile_id, 1, instance.instance_id)}
                                aria-label={copy('select_fallback_named', 'Use {{name}} as fallback', { name: instance.upstream_model_id })}
                              />
                            </td>
                            <td className="px-3 py-2 text-center align-middle">
                              {imageRepair?.status === 'pending' ? (
                                <button type="button" className="btn btn-secondary btn-sm whitespace-nowrap" disabled={Boolean(probingInstanceId)} onClick={() => void approveImageHost(instance)}>
                                  {copy('image_host_approve', 'Approve this exact host')}
                                </button>
                              ) : !(editingProfile.profile_id === 'wp-ai.image-editing' && editingProfile.availability_state === 'paused')
                                && !showVision && requiresCapabilityVerification(editingProfile)
                                && (imageRepair || capabilityEvidence(instance, editingProbe)?.state !== 'verified') ? (
                                <button
                                  type="button"
                                  className="btn btn-secondary btn-sm min-w-16 whitespace-nowrap"
                                  disabled={Boolean(probingInstanceId) || ((editingProbe === 'text' || editingProbe === 'vision' || editingProfile.profile_id === 'wp-ai.image-generation') && !primary && !fallback)}
                                  onClick={() => void verifyInstance(instance, editingProbe, editingProbe === 'text' ? 120_000 : editingProfile.timeout_ms)}
                                >
                                  {probingInstanceId === instance.instance_id && !probingVision ? copy('verifying', '验证中...') : copy(`verify_${editingProfile.profile_id === 'wp-ai.image-editing' ? 'image_editing' : editingProbe}`, 'Verify capability')}
                                </button>
                              ) : showRecentCalls ? (
                                <Link className="whitespace-nowrap text-xs font-semibold text-blue-700 underline dark:text-blue-300" target="_blank" rel="noopener" prefetch={false} href={recentCallsHref(instance)}>
                                  {copy('view_recent_model_calls', 'View recent calls')}
                                  <span className="sr-only"> · {instanceLabel(instance)} {copy('opens_new_tab', '(opens in a new tab)')}</span>
                                </Link>
                              ) : !showVision && evidence?.state === 'verified' ? (
                                <span className="whitespace-nowrap text-xs text-emerald-600">{copy('verified', '已验证')}</span>
                              ) : null}
                              {showVision ? <div className="mt-1 first:mt-0">
                                {vision?.state === 'verified' ? (
                                  <span className="text-xs text-emerald-700 dark:text-emerald-300">{copy('vision_verified', 'Vision verified')}</span>
                                ) : <>
                                  {vision?.error_code ? <p className="text-xs text-amber-800 dark:text-amber-300">{copy('vision_failed', 'Vision verification failed')}</p> : null}
                                  <button type="button" className="btn btn-secondary btn-sm whitespace-nowrap"
                                    disabled={Boolean(probingInstanceId) || selectionBlocked}
                                    onClick={() => void verifyInstance(instance, 'vision', 120_000)}>
                                    {probingVision && probingInstanceId === instance.instance_id ? copy('verifying', '验证中...') : copy('verify_vision', 'Verify vision capability')}
                                  </button>
                                </>}
                              </div> : null}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                    );
                    const limitNotice = group.total > MAX_VISIBLE_CANDIDATES ? <p className="py-2 text-xs text-slate-500">{copy('candidate_limit', 'Showing {{count}} of {{total}} models. Narrow the search to see others.', { count: String(MAX_VISIBLE_CANDIDATES), total: String(group.total) })}</p> : null;
                    return group.key === 'other' ? group.total > 0 ? (
                      <details key={`${editingProfile.profile_id}-other`} data-ui="runtime-profile-other-candidates" className="mt-3 border-t border-slate-200 pt-2 dark:border-slate-800">
                        <summary className="cursor-pointer py-1 text-sm font-medium">{copy('other_candidates', 'Unconfirmed or unavailable models · {{count}}', { count: String(group.total) })}</summary>
                        <p className="py-2 text-xs text-slate-500">{copy('other_candidates_help', 'Unselected models needing attention. Check the account catalog in Model suppliers.')} <Link className="font-semibold underline" href="/admin/ai-resources">{copy('manage_suppliers', 'Manage suppliers')}</Link></p>
                        {table}{limitNotice}
                      </details>
                    ) : null : (
                      <div key="current" data-ui="runtime-profile-current-candidates">
                        {group.total ? table : candidates.length ? <p className="py-3 text-sm text-slate-500">{copy('current_candidates_empty', 'No current catalog models match. Check the retained models below or fetch the supplier catalog.')}</p> : null}
                        {limitNotice}
                      </div>
                    );
                  })}

                </div>
              ) : !hasMatchingSelectedBlock ? (
                <div>
                  <BackofficeEmptyState title={copy('models_empty_title', 'No matching models')} description={modelSearch.trim()
                    ? copy('model_search_unsynced', 'No matching candidate or exclusion record. Check whether the supplier lists this model, whether it is enabled, and whether catalog sync completed.')
                    : copy('models_empty_description', 'Enable a compatible model in Model suppliers or clear the current filters.')} />
                  <Link className="text-xs font-semibold underline" target="_blank" rel="noopener" href={supplierHref(providerFilter)}>
                    {copy('manage_suppliers', 'Manage suppliers')}
                    <span className="sr-only"> {copy('opens_new_tab', '(opens in a new tab)')}</span>
                  </Link>
                </div>
              ) : null}
            </section>
            </>}
            </div>
          </fieldset>
        ) : null}
      </AdminWorkbenchDialog>

      <ConfirmModal
        isOpen={Boolean(pendingNavigationHref)}
        title={copy('unsaved_leave_title', 'Leave with unsaved changes?')}
        message={copy('unsaved_leave_desc', 'Leaving this page will discard the hosted runtime profile draft. Saved profiles are not affected.')}
        confirmLabel={copy('discard_and_leave', 'Discard and leave')}
        cancelLabel={t('common.cancel')}
        variant="danger"
        onClose={cancelNavigation}
        onConfirm={() => {
          const href = pendingNavigationHref;
          setMediaRecognitionForm(JSON.parse(mediaRecognitionBaseline) as MediaRecognitionPolicyForm);
          setEditingProfile(null);
          setProviderFilter('');
          setModelSearch('');
          setPendingNavigationHref('');
          confirmNavigation(href);
        }}
      />
    </BackofficePageStack>
  );
}
