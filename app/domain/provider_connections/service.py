from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from io import BytesIO
from typing import Any, Literal, cast
from urllib.parse import urlsplit
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from app.adapters.providers.base import (
    ProviderExecutionError,
    ProviderExecutionRequest,
    ProviderMediaCandidate,
)
from app.adapters.providers.openai import (
    ALLOWED_PROVIDER_IMAGE_RESPONSE_FORMATS,
    MAX_MODEL_METADATA_OVERRIDES,
    normalize_model_metadata_overrides,
    normalize_provider_image_output_hosts,
)
from app.adapters.providers.registry import (
    _RUNTIME_CONFIG_CONNECTION_KINDS,
    build_provider_adapter_from_connection,
    execution_connections_by_provider,
)
from app.adapters.repositories.catalog_repository import CatalogRepository
from app.core.config import Settings
from app.core.db import get_session
from app.core.error_taxonomy import PROVIDER_BUDGET_DISPATCH_REPLAYED
from app.core.models import (
    CatalogInstance,
    CatalogModel,
    ProviderConnection,
    RoutingBinding,
    RoutingProfile,
    RunRecord,
)
from app.core.runtime_config import production_runtime_enabled
from app.core.secrets import decrypt_provider_connection_secret, encrypt_provider_connection_secret
from app.domain.catalog.configured_candidates import merge_configured_catalog_candidates
from app.domain.catalog.pricing import IMAGE_PRICE_CNY, TEXT_PRICE_CNY, TEXT_PRICE_FIELDS
from app.domain.catalog.service import CatalogPublishConflict, CatalogService
from app.domain.commercial.currency import source_query_price
from app.domain.image_generation.materialization import (
    ImageGenerationArtifactMaterializationError,
    clean_provider_image,
)
from app.domain.image_generation.provider_fetch import (
    PROVIDER_IMAGE_DEFAULT_MAX_BYTES,
    ProviderImageFetchError,
    fetch_provider_image_url,
)
from app.domain.model_capabilities.contracts import model_supports_execution_kind
from app.domain.model_capabilities.probes import execute_image_probe
from app.domain.provider_connections import zhipu_account
from app.domain.provider_connections.admission import (
    connection_allowed,
    saved_connection_allowed,
    valid_rerank_config,
)
from app.domain.provider_connections.cost_evidence import (
    has_connection_cost_evidence,
    native_quote_overrides,
)
from app.domain.provider_connections.model_allowlist import (
    PROJECTED_ID_LIMIT,
    connection_model_ids,
    hosted_candidate_catalog_block,
    normalize_projected_ids,
    provider_model_allowlist_from_connections,
)
from app.domain.provider_connections.model_identity import (
    RETIRED_VECTOR_CONNECTION_IDS,
    catalog_model_namespace,
    connection_runtime_provider_id,
    resolve_catalog_model_id,
)
from app.domain.provider_connections.projection import (
    public_config,
    public_image_evidence,
    sanitize_config,
)
from app.domain.routing.errors import RoutingError
from app.domain.routing.service import RoutingService
from app.domain.runtime.availability import paused_runtime_feature
from app.domain.runtime.provider_budget import IMAGE_PROBE_PROMPT, ProviderBudgetService
from app.domain.runtime.provider_budget_policy import CONNECTION_SPEND_BUDGET
from app.domain.site_knowledge.vector_profile_contract import (
    SITE_KNOWLEDGE_VECTOR_VERIFICATION_CONFIG_KEYS,
)
from app.domain.web_search.contracts import WEB_SEARCH_ABILITY, WEB_SEARCH_CONTRACT, ZHIHU_SOURCES
from app.domain.web_search.service import (
    SEARCH_ORIGINS,
    WebSearchService,
    deepseek_account,
    search_price,
)
from app.domain.wordpress_ai_connector.routing_profiles import (
    TEXT_MODEL_CONSUMER_PROFILE_IDS,
    WP_AI_CONNECTOR_PROFILE_SPECS,
    WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID,
    wordpress_ai_profile_supports_endpoint,
)

_IDENTIFIER_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{1,63}$")
_ALLOWED_SOURCE_ROLES = frozenset({"execution_source", "runtime_metadata", "diagnostic_source"})
_SERVER_OWNED_PROVIDER_METADATA_KEYS = frozenset({"image_delivery_probe", "image_delivery_repair"})
_SECRET_CONFIG_KEY_PARTS = (
    "secret",
    "credential",
    "token",
    "password",
    "api_key",
    "apikey",
)
_PUBLIC_PROVIDER_TEST_ERROR_CODES = {
    "provider.budget_exceeded": "provider.budget_exceeded",
    "provider.budget_configuration_missing": "provider.budget_configuration_missing",
    PROVIDER_BUDGET_DISPATCH_REPLAYED: PROVIDER_BUDGET_DISPATCH_REPLAYED,
    "provider.auth_invalid": "provider.auth_invalid",
    "provider.error": "provider.error",
    "provider.invalid_response": "provider.invalid_response",
    "provider.network_error": "provider.network_error",
    "provider.output_contract_invalid": "provider.output_contract_invalid",
    "provider.rate_limited": "provider.rate_limited",
    "provider.response_too_large": "provider.response_too_large",
    "provider.timeout": "provider.timeout",
    "provider.unavailable": "provider.unavailable",
    "web_search.unsupported_source": "web_search.unsupported_source",
    "web_search.source_unavailable": "web_search.source_unavailable",
    "provider.quota_exhausted": "provider.quota_exhausted",
}


class ProviderConnectionAdminError(ValueError):
    def __init__(
        self, error_code: str, message: str, *, status_code: int = 400,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code
        self.details = details


@dataclass(slots=True)
class ProviderConnectionAdminService:
    database_url: str
    settings: Settings

    def list_connections(self) -> dict[str, Any]:
        with get_session(self.database_url) as session:
            rows = list(
                session.scalars(
                    select(ProviderConnection).order_by(
                        ProviderConnection.enabled.desc(),
                        ProviderConnection.provider_type.asc(),
                        ProviderConnection.connection_id.asc(),
                    )
                )
            )
            # Resolve stored bindings once; do not infer usage from advertised profiles.
            instances = {
                item.instance_id: item for item in session.scalars(select(CatalogInstance))
            }
            allowlist = provider_model_allowlist_from_connections(
                row for row in rows if row.enabled
            )
            models = {item.model_id: item for item in session.scalars(select(CatalogModel))}
            synced: dict[str, set[str]] = {}
            configurable: dict[str, set[str]] = {}
            active_specs = [
                spec for spec in WP_AI_CONNECTOR_PROFILE_SPECS
                if not paused_runtime_feature(
                    ability_name="", profile_id=spec.profile_id, execution_kind=spec.execution_kind,
                )
            ]
            for instance in instances.values():
                synced.setdefault(instance.provider_id, set()).add(instance.model_id)
                model = models.get(instance.model_id)
                blocked = hosted_candidate_catalog_block(instance, model, allowlist)
                if model and not blocked and any(
                    model_supports_execution_kind(model.feature, spec.execution_kind)
                    and wordpress_ai_profile_supports_endpoint(
                        spec.profile_id, instance.endpoint_variant,
                    )
                    for spec in active_specs
                ):
                    configurable.setdefault(instance.provider_id, set()).add(instance.model_id)
            usages: dict[str, list[dict[str, str]]] = {}
            for binding in session.scalars(select(RoutingBinding).where(
                RoutingBinding.profile_id.not_in(TEXT_MODEL_CONSUMER_PROFILE_IDS)
            )):
                for position, instance_id in enumerate(binding.candidate_instance_ids or []):
                    bound_instance = instances.get(instance_id)
                    if bound_instance is not None:
                        usages.setdefault(bound_instance.provider_id, []).append({
                            "model_id": bound_instance.model_id,
                            "profile_id": binding.profile_id,
                            "role": "primary" if position == 0 else "fallback",
                        })
        runtime_projection = self._runtime_effective_projection(rows)
        connections = [
            self._serialize(
                row,
                runtime_projection=runtime_projection.get(row.connection_id),
            )
            for row in rows
        ]
        for connection in connections:
            provider_id = str(connection["provider_id"])
            connection["model_usage_references"] = usages.get(provider_id, [])
            if str(connection["kind"]).lower() not in _RUNTIME_CONFIG_CONNECTION_KINDS:
                selected = allowlist.allowed_model_ids_by_provider.get(provider_id, set())
                sync_failed = (
                    connection["last_error_code"] == "provider_connection.catalog_sync_failed"
                )
                connection["catalog_handoff"] = {
                    "state": (
                        "disabled" if not connection["enabled"] else
                        "unsupported" if connection["status"] == "unsupported" else
                        "connection_required" if not connection["configured"] else
                        "failed" if sync_failed else
                        "pending" if (not connection["last_sync_at"]
                                      or selected - synced.get(provider_id, set())) else
                        "synced"
                    ),
                    "configurable_model_count": len(configurable.get(provider_id, set()) & selected)
                    if connection["status"] == "ready" else 0,
                }
        connections.sort(
            key=lambda item: (
                not bool(item.get("enabled")),
                str(item.get("provider_type") or ""),
                str(item.get("provider_id") or ""),
                str(item.get("connection_id") or ""),
            )
        )
        return {
            "surface": "admin_provider_connections",
            **({"managed_agent_endpoint": zhipu_account.ORIGIN}
               if self.settings.environment == "development" and not production_runtime_enabled()
               else {}),
            "connections": connections,
            "boundary": _boundary(),
        }

    def save_connection(
        self,
        payload: dict[str, Any],
        *,
        connection_id: str | None = None,
        operation: Literal["create", "update", "upsert"] = "upsert",
    ) -> dict[str, Any]:
        normalized = self._normalize_payload(payload, connection_id=connection_id)
        now = datetime.now(UTC)
        with get_session(self.database_url) as session:
            row = session.get(ProviderConnection, normalized["connection_id"], with_for_update=True)
            if operation == "create" and row is not None:
                raise ProviderConnectionAdminError(
                    "provider_connection.already_exists",
                    "a connection with this ID already exists; edit it or use a different ID",
                    status_code=409,
                )
            if operation == "update" and row is None:
                raise ProviderConnectionAdminError(
                    "provider_connection.not_found",
                    "provider connection was not found",
                    status_code=404,
                )
            _preserve_connection_cost_fields(row, payload, normalized)
            config = normalized["config_json"]
            retired = _retired_search_id(row)
            kind = config["kind"].lower()
            search = "web_search_provider" in (kind, normalized["provider_type"])
            if retired or (search and normalized["provider_id"] not in SEARCH_ORIGINS):
                if (
                    retired != normalized["provider_id"] or normalized["enabled"]
                    or normalized["credential"] or kind != normalized["provider_type"]
                    or kind != "web_search_provider"
                ):
                    raise _retired_search_error()
            model_connection = kind not in _RUNTIME_CONFIG_CONNECTION_KINDS
            editable = self._check_admission(normalized, row, saving=True)
            guarded_identity = model_connection and normalized["enabled"]
            if guarded_identity:
                _reject_duplicate_model_provider(session, normalized)
            # Admin writes must prove new selections and rotations against the account directory.
            # Internal upsert is retained for existing bootstrap/import compatibility.
            if operation != "upsert" and model_connection and editable:
                selected = connection_model_ids(config, normalized["metadata_json"])
                config["model_ids"] = selected
                normalized["metadata_json"]["model_ids"] = selected
                self._validate_account_model_additions(normalized, row)
            if guarded_identity and session.get_bind().dialect.name == "postgresql":
                # Recheck under the same identity lock as controlled tariff publication.
                CatalogRepository(session).lock_provider_model_identity(normalized["provider_id"])
                _reject_duplicate_model_provider(session, normalized)
            if operation == "update" and row is not None:
                self._guard_last_runtime_candidate(
                    session, row, normalized,
                    confirmed_profile_ids=set(payload.get("confirm_interrupted_profile_ids") or []),
                )
            credential = normalized["credential"]
            if row is None:
                row = ProviderConnection(
                    connection_id=normalized["connection_id"],
                    provider_type=normalized["provider_type"],
                    display_name=normalized["display_name"],
                    enabled=normalized["enabled"],
                    base_url=normalized["base_url"],
                    config_json=normalized["config_json"],
                    secret_ciphertext=None,
                    status="missing_secret",
                    source_role=normalized["source_role"],
                    metadata_json=normalized["metadata_json"],
                    last_tested_at=None,
                    last_sync_at=None,
                    last_error_code=None,
                    last_error_message=None,
                    created_at=now,
                    updated_at=now,
                )
                session.add(row)
            elif not editable:
                # Historical connections can exit without registering their obsolete kinds.
                row.enabled = False
                row.updated_at = now
                config = _dict(row.config_json)
            else:
                existing_metadata = dict(_dict(row.metadata_json))
                verification_inputs_changed = (
                    row.provider_type != normalized["provider_type"]
                    or bool(row.enabled) != normalized["enabled"]
                    or (row.base_url or "") != normalized["base_url"]
                    or _dict(row.config_json) != normalized["config_json"]
                    or row.source_role != normalized["source_role"]
                    or credential is not None
                )
                # A successful directory read cannot publish a changed model declaration.
                if model_connection and any(
                    (_dict(row.config_json).get(key) or None) != (config.get(key) or None)
                    for key in ("model_ids", "model_metadata_overrides")
                ):
                    row.last_sync_at = None
                row.provider_type = normalized["provider_type"]
                row.display_name = normalized["display_name"]
                row.enabled = normalized["enabled"]
                row.base_url = normalized["base_url"]
                row.config_json = normalized["config_json"]
                row.source_role = normalized["source_role"]
                next_metadata = dict(normalized["metadata_json"])
                if not verification_inputs_changed:
                    for key in _SERVER_OWNED_PROVIDER_METADATA_KEYS:
                        if key in existing_metadata:
                            next_metadata[key] = existing_metadata[key]
                row.metadata_json = next_metadata
                row.updated_at = now
                if verification_inputs_changed:
                    row.last_tested_at = None
                    row.last_error_code = None
                    row.last_error_message = None

            if normalized["provider_id"] == "deepseek" and credential is not None:
                # A previous search probe did not test the replacement account key.
                for dependent in session.scalars(select(ProviderConnection).where(
                    ProviderConnection.provider_type == "web_search_provider",
                )):
                    if _dict(dependent.config_json).get("provider_id") == "deepseek_search":
                        dependent.last_tested_at = None
                        dependent.last_error_code = dependent.last_error_message = None
            if search and normalized["provider_id"] == "deepseek_search":
                # Search holds prices, never a second credential (including pre-cutover rows).
                credential = ""
            if credential is not None:
                try:
                    row.secret_ciphertext = (
                        encrypt_provider_connection_secret(credential, settings=self.settings)
                        if credential
                        else None
                    )
                except RuntimeError as error:
                    raise ProviderConnectionAdminError(
                        "provider_connection.credential_storage_unavailable",
                        "provider credential storage is unavailable",
                        status_code=503,
                    ) from error

            configured, credential_error = _credential_readiness(
                self.settings,
                row,
                config=config,
            )
            row.status = _connection_status(
                enabled=row.enabled,
                configured=configured,
                credential_error=credential_error,
            )
            # Flush before competing-connection queries can autoflush. The primary
            # key also protects creates that race after the existence check.
            try:
                session.flush()
            except IntegrityError as error:
                session.rollback()
                if operation == "create" and session.get(
                    ProviderConnection, normalized["connection_id"]
                ) is not None:
                    raise ProviderConnectionAdminError(
                        "provider_connection.already_exists",
                        "a connection with this ID already exists",
                        status_code=409,
                    ) from error
                raise
            if row.enabled and configured:
                _disable_competing_runtime_connections(
                    session,
                    selected=row,
                    selected_config=normalized["config_json"],
                    selected_provider_id=normalized["provider_id"],
                )
            session.commit()
            session.refresh(row)
            return self._serialize(row)

    def get_delete_preflight(self, connection_id: str) -> dict[str, Any]:
        normalized_id = _normalize_identifier(connection_id, field="connection_id")
        with get_session(self.database_url) as session:
            row = session.get(ProviderConnection, normalized_id)
            if row is None:
                raise ProviderConnectionAdminError(
                    "provider_connection.not_found",
                    "provider connection was not found",
                    status_code=404,
                )
            connection = self._serialize(row)
            target_profiles = set(normalize_projected_ids(connection.get("runtime_profile_ids")))
            alternative_connections: list[dict[str, Any]] = []
            covered_profiles: set[str] = set()
            for candidate_row in session.scalars(
                select(ProviderConnection).where(ProviderConnection.connection_id != normalized_id)
            ):
                candidate = self._serialize(candidate_row)
                candidate_profiles = set(
                    normalize_projected_ids(candidate.get("runtime_profile_ids"))
                )
                shared_profiles = sorted(target_profiles & candidate_profiles)
                if (
                    not shared_profiles
                    or not bool(candidate.get("enabled"))
                    or str(candidate.get("configuration_status") or "") != "ready"
                ):
                    continue
                covered_profiles.update(shared_profiles)
                alternative_connections.append(
                    {
                        "connection_id": str(candidate.get("connection_id") or ""),
                        "display_name": str(candidate.get("display_name") or ""),
                        "shared_runtime_profile_ids": shared_profiles,
                    }
                )

        uncovered_profiles = sorted(target_profiles - covered_profiles)
        model_ids = normalize_projected_ids(connection.get("model_ids"))
        capability_ids = normalize_projected_ids(connection.get("capability_ids"))
        enabled = bool(connection.get("enabled"))
        if enabled and uncovered_profiles:
            risk_level = "high"
        elif enabled or target_profiles or model_ids:
            risk_level = "warning"
        else:
            risk_level = "low"
        return {
            "surface": "admin_provider_connection_delete_preflight",
            "connection": {
                "connection_id": str(connection.get("connection_id") or ""),
                "provider_id": str(connection.get("provider_id") or ""),
                "display_name": str(connection.get("display_name") or ""),
                "enabled": enabled,
                "configuration_status": str(connection.get("configuration_status") or ""),
            },
            "expected_updated_at": str(connection.get("updated_at") or ""),
            "impact": {
                "risk_level": risk_level,
                "runtime_profile_ids": sorted(target_profiles),
                "uncovered_runtime_profile_ids": uncovered_profiles,
                "capability_ids": capability_ids,
                "model_count": len(model_ids),
                "alternative_connections": alternative_connections,
            },
            "requires_confirmation": True,
            "boundary": _boundary(),
        }

    def delete_connection(
        self,
        connection_id: str,
        *,
        expected_updated_at: datetime,
    ) -> dict[str, Any]:
        normalized_id = _normalize_identifier(connection_id, field="connection_id")
        with get_session(self.database_url) as session:
            row = session.get(ProviderConnection, normalized_id, with_for_update=True)
            if row is None:
                raise ProviderConnectionAdminError(
                    "provider_connection.not_found",
                    "provider connection was not found",
                    status_code=404,
                )
            if _iso(row.updated_at) != _iso(expected_updated_at):
                raise ProviderConnectionAdminError(
                    "provider_connection.delete_conflict",
                    "provider connection changed after deletion preflight",
                    status_code=409,
                )
            if has_connection_cost_evidence(row.config_json, row.metadata_json):
                raise ProviderConnectionAdminError(
                    "provider_connection.cost_evidence_protected",
                    "a connection with saved budget or pricing evidence cannot be deleted here",
                    status_code=409,
                )
            serialized = self._serialize(row)
            timestamp_lower_bound = row.updated_at - timedelta(microseconds=1)
            timestamp_upper_bound = row.updated_at + timedelta(microseconds=1)
            deleted = cast(
                CursorResult[Any],
                session.execute(
                    delete(ProviderConnection)
                    .where(
                        ProviderConnection.connection_id == normalized_id,
                        ProviderConnection.updated_at >= timestamp_lower_bound,
                        ProviderConnection.updated_at <= timestamp_upper_bound,
                    )
                    .execution_options(synchronize_session=False)
                ),
            )
            if deleted.rowcount != 1:
                raise ProviderConnectionAdminError(
                    "provider_connection.delete_conflict",
                    "provider connection changed after deletion preflight",
                    status_code=409,
                )
            session.commit()
        return {"deleted": True, "connection": serialized}

    def approve_detected_image_output_host(
        self,
        connection_id: str,
        *,
        evidence_run_id: str = "",
        evidence_probe_id: str = "",
    ) -> dict[str, Any]:
        normalized_id = _normalize_identifier(connection_id, field="connection_id")
        normalized_run_id = _string(evidence_run_id)
        normalized_probe_id = _string(evidence_probe_id)
        if (
            bool(normalized_run_id) == bool(normalized_probe_id)
            or max(len(normalized_run_id), len(normalized_probe_id)) > 191
        ):
            raise ProviderConnectionAdminError(
                "provider_connection.image_host_evidence_invalid",
                "exactly one image host evidence identifier is required",
            )
        now = datetime.now(UTC)
        with get_session(self.database_url) as session:
            row = session.get(ProviderConnection, normalized_id)
            if row is None:
                raise ProviderConnectionAdminError(
                    "provider_connection.not_found",
                    "provider connection was not found",
                    status_code=404,
                )
            metadata = dict(_dict(row.metadata_json))
            evidence = _dict(metadata.get("image_delivery_repair"))
            evidence_kind = _string(evidence.get("evidence_kind")) or "runtime_run"
            evidence_identifier_matches = (
                evidence_kind == "admin_probe"
                and _string(evidence.get("probe_id")) == normalized_probe_id
            ) or (
                evidence_kind == "runtime_run"
                and _string(evidence.get("run_id")) == normalized_run_id
            )
            if (
                evidence.get("status") != "pending"
                or _string(evidence.get("reason_code")) != "host_not_allowlisted"
                or not evidence_identifier_matches
            ):
                raise ProviderConnectionAdminError(
                    "provider_connection.image_host_evidence_stale",
                    "image host approval evidence is missing or no longer current",
                    status_code=409,
                )
            config = dict(_dict(row.config_json))
            provider_id = _string(config.get("provider_id") or row.connection_id)
            if _string(evidence.get("provider_id")) != provider_id:
                raise ProviderConnectionAdminError(
                    "provider_connection.image_host_evidence_mismatch",
                    "image host approval evidence does not match this provider connection",
                    status_code=409,
                )
            if evidence_kind == "runtime_run":
                run = session.get(RunRecord, normalized_run_id)
                if (
                    run is None
                    or _string(run.status) != "failed"
                    or _string(run.execution_kind) != "image_generation"
                    or _string(run.error_code) != "image_generation.artifact_materialization_failed"
                    or _string(run.selected_provider_id) != provider_id
                ):
                    raise ProviderConnectionAdminError(
                        "provider_connection.image_host_evidence_mismatch",
                        "image host approval evidence does not match this provider connection",
                        status_code=409,
                    )
            elif evidence_kind != "admin_probe":
                raise ProviderConnectionAdminError(
                    "provider_connection.image_host_evidence_invalid",
                    "image host approval evidence kind is invalid",
                    status_code=409,
                )
            try:
                approved_host = normalize_provider_image_output_hosts(
                    [_string(evidence.get("detected_host"))]
                )[0]
            except (IndexError, ValueError) as error:
                raise ProviderConnectionAdminError(
                    "provider_connection.image_host_evidence_invalid",
                    "detected image host is invalid",
                    status_code=409,
                ) from error

            raw_existing_hosts = config.get("image_output_hosts")
            existing_hosts_input = (
                [item for item in raw_existing_hosts if isinstance(item, str)]
                if isinstance(raw_existing_hosts, list)
                else []
            )
            existing_hosts = list(normalize_provider_image_output_hosts(existing_hosts_input))
            if approved_host not in existing_hosts:
                existing_hosts.append(approved_host)
            # Runtime configuration verifies the saved format, not a format changed by approval.
            if not evidence.get("instance_id"):
                config["image_response_format"] = "url"
            config["image_output_hosts"] = existing_hosts
            capability_ids = _effective_capability_ids(config, row.provider_type)
            config["capability_ids"] = capability_ids
            row.config_json = config
            metadata["image_delivery_repair"] = {
                **evidence,
                "status": "approved",
                "approved_at": now.isoformat(),
            }
            probe = _dict(metadata.get("image_delivery_probe"))
            if evidence_kind == "admin_probe" and _string(probe.get("probe_id")) == (
                normalized_probe_id
            ):
                metadata["image_delivery_probe"] = {
                    **probe,
                    "status": "host_approved",
                    "host_approved_at": now.isoformat(),
                }
            row.metadata_json = metadata
            row.last_tested_at = None
            row.last_error_code = None
            row.last_error_message = None
            row.updated_at = now
            session.commit()
            session.refresh(row)
            return {
                "approved_image_output_host": approved_host,
                "evidence_run_id": normalized_run_id,
                "evidence_probe_id": normalized_probe_id,
                "connection": self._serialize(row),
            }

    def test_image_delivery(self, connection_id: str) -> dict[str, Any]:
        normalized_id = _normalize_identifier(connection_id, field="connection_id")
        probe_id = f"image-probe-{uuid4().hex}"
        with get_session(self.database_url) as session:
            row = session.get(ProviderConnection, normalized_id)
            if row is None:
                raise ProviderConnectionAdminError(
                    "provider_connection.not_found",
                    "provider connection was not found",
                    status_code=404,
                )
            serialized = self._serialize(row)
            if not bool(row.enabled):
                raise ProviderConnectionAdminError(
                    "provider_connection.disabled",
                    "provider connection must be enabled before testing image delivery",
                    status_code=409,
                )
            if not bool(serialized.get("configured")):
                raise ProviderConnectionAdminError(
                    "provider_connection.missing_secret",
                    "provider credential is required before testing image delivery",
                    status_code=409,
                )
            if "image_generation" not in serialized.get("capability_ids", []):
                raise ProviderConnectionAdminError(
                    "provider_connection.image_generation_not_enabled",
                    "image generation must be enabled before testing image delivery",
                    status_code=409,
                )

            verification_inputs = _image_delivery_probe_verification_inputs(row)
            model, instance = _select_image_delivery_probe_target(session, row)
            adapter = build_provider_adapter_from_connection(self.settings, row)
            if adapter is None:
                raise ProviderConnectionAdminError(
                    "provider_connection.unsupported_provider_kind",
                    "provider kind is not supported by the runtime adapter registry",
                )
            provider_id = _string(serialized.get("provider_id"))
            request = ProviderExecutionRequest(
                run_id=probe_id,
                site_id="admin_provider_connection_probe",
                ability_name="admin.provider_image_delivery_probe",
                profile_id="admin.image_delivery_probe",
                execution_kind="image_generation",
                model_id=model.model_id,
                instance_id=instance.instance_id,
                endpoint_variant=instance.endpoint_variant,
                trace_id=probe_id,
                input_payload={"prompt": IMAGE_PROBE_PROMPT, "n": 1},
                policy={"allow_fallback": False},
                timeout_ms=_image_delivery_probe_timeout_ms(adapter),
            )

        probe_error: (
            ProviderExecutionError
            | ImageGenerationArtifactMaterializationError
            | ProviderImageFetchError
            | None
        ) = None
        try:
            execution_result, cost_cny = execute_image_probe(self.database_url, adapter, request)
            probe_result = _inspect_image_delivery_probe_candidate(
                execution_result.media_candidates
            )
        except (
            ProviderExecutionError,
            ImageGenerationArtifactMaterializationError,
            ProviderImageFetchError,
        ) as error:
            probe_error = error

        with get_session(self.database_url) as session:
            row = session.get(ProviderConnection, normalized_id, with_for_update=True)
            if row is not None and verification_inputs != _image_delivery_probe_verification_inputs(
                row
            ):
                row = None
            if probe_error is not None:
                if row is not None:
                    now = datetime.now(UTC)
                    metadata = dict(_dict(row.metadata_json))
                    metadata["image_delivery_probe"] = {
                        "probe_id": probe_id,
                        "status": "failed",
                        "provider_id": provider_id,
                        "model_id": request.model_id,
                        "tested_at": now.isoformat(),
                    }
                    row.metadata_json = metadata
                    row.updated_at = now
                    session.commit()
                if isinstance(probe_error, ProviderExecutionError):
                    raise ProviderConnectionAdminError(
                        _map_test_error_code(probe_error),
                        "provider image delivery probe failed",
                        status_code=502,
                    ) from probe_error
                reason_code = _string(getattr(probe_error, "reason_code", ""))
                raise ProviderConnectionAdminError(
                    "provider_connection.image_delivery_probe_failed",
                    (
                        f"provider image delivery validation failed: {reason_code}"
                        if reason_code
                        else "provider image delivery validation failed"
                    ),
                    status_code=502,
                ) from probe_error
            if row is None:
                raise ProviderConnectionAdminError(
                    "provider_connection.image_delivery_probe_stale",
                    (
                        "provider connection changed while image delivery was being tested; "
                        "run the test again"
                    ),
                    status_code=409,
                )
            now = datetime.now(UTC)
            metadata = dict(_dict(row.metadata_json))
            probe_evidence = {
                "probe_id": probe_id,
                "status": probe_result["status"],
                "provider_id": provider_id,
                "model_id": request.model_id,
                "delivery_format": probe_result["delivery_format"],
                "detected_host": probe_result.get("detected_host", ""),
                "tested_at": now.isoformat(),
            }
            metadata["image_delivery_probe"] = probe_evidence
            if probe_result["status"] == "approval_required":
                metadata["image_delivery_repair"] = {
                    "status": "pending",
                    "reason_code": "host_not_allowlisted",
                    "detected_host": probe_result["detected_host"],
                    "evidence_kind": "admin_probe",
                    "probe_id": probe_id,
                    "provider_id": provider_id,
                    "model_id": request.model_id,
                    "observed_at": now.isoformat(),
                }
            else:
                metadata.pop("image_delivery_repair", None)
            row.metadata_json = metadata
            row.updated_at = now
            session.commit()
            session.refresh(row)

            return {
                **probe_evidence,
                "connection_id": row.connection_id,
                "ok": probe_result["status"] == "ready",
                "host_approved": bool(probe_result.get("host_approved")),
                "content_type": probe_result.get("content_type", ""),
                "width": probe_result.get("width", 0),
                "height": probe_result.get("height", 0),
                "latency_ms": int(execution_result.latency_ms),
                "cost_cny": cost_cny,
                "provider_call_billable": True,
                "message": (
                    "provider image host approval is required"
                    if probe_result["status"] == "approval_required"
                    else "provider image delivery probe passed"
                ),
                "connection": self._serialize(row),
            }

    def test_connection(self, connection_id: str, *, sync_catalog: bool = False) -> dict[str, Any]:
        normalized_id = _normalize_identifier(connection_id, field="connection_id")
        now = datetime.now(UTC)
        with get_session(self.database_url) as session:
            row = session.get(ProviderConnection, normalized_id)
            if row is None:
                raise ProviderConnectionAdminError(
                    "provider_connection.not_found",
                    "provider connection was not found",
                    status_code=404,
                )

            if _retired_search_id(row):
                raise _retired_search_error()
            if not saved_connection_allowed(self.settings.environment, row):
                raise _unsupported_connection()
            serialized = self._serialize(row)
            result = self._build_test_result(row, serialized, now=now, sync_catalog=sync_catalog)
            row.last_tested_at = now
            if result["status"] == "ready":
                row.status = "ready"
                if sync_catalog or result["stage"] != "catalog_fetch":
                    row.last_sync_at = now
                row.last_error_code = None
                row.last_error_message = None
            else:
                row.status = str(result["status"])
                row.last_error_code = str(result["error_code"] or "")
                row.last_error_message = str(result["message"] or "")
            session.commit()
            session.refresh(row)
            result["connection"] = self._serialize(row)
            return result

    def _guard_last_runtime_candidate(
        self, session: Session, existing: ProviderConnection, draft: dict[str, Any],
        *, confirmed_profile_ids: set[str],
    ) -> None:
        """Guard removals from saved hosted chains, not transient supplier health."""
        if not existing.enabled:
            return
        before = provider_model_allowlist_from_connections([existing])
        if not any(before.allowed_model_ids_by_provider.values()):
            return
        proposed = ProviderConnection(
            connection_id=existing.connection_id, enabled=draft["enabled"],
            config_json=draft["config_json"], metadata_json=draft["metadata_json"],
            source_role=draft["source_role"],
            secret_ciphertext=(existing.secret_ciphertext if draft["credential"] is None
                               else draft["credential"]),
        )
        after = provider_model_allowlist_from_connections([proposed] if proposed.enabled else [])
        removed = {
            (provider_id, model_id)
            for provider_id, ids in before.allowed_model_ids_by_provider.items()
            for model_id in ids
            if not after.allows(provider_id=provider_id, model_id=model_id)
        }
        if not removed:
            return
        removed_instances = {
            instance.instance_id for instance in session.scalars(select(CatalogInstance).where(
                CatalogInstance.provider_id.in_({provider_id for provider_id, _ in removed})
            )) if (instance.provider_id, instance.model_id) in removed
        }
        if not removed_instances:
            return
        bindings = [binding for binding in session.scalars(select(RoutingBinding).where(
            RoutingBinding.profile_id.in_(
                set(WP_AI_CONNECTOR_PROFILE_SPECS_BY_ID) - TEXT_MODEL_CONSUMER_PROFILE_IDS
            )
        )) if removed_instances.intersection(binding.candidate_instance_ids or [])]
        if not bindings:
            return
        other_connections = list(session.scalars(select(ProviderConnection).where(
            ProviderConnection.enabled.is_(True),
            ProviderConnection.connection_id != existing.connection_id,
        )))
        proposed_allowlist = provider_model_allowlist_from_connections([
            *other_connections, *([proposed] if proposed.enabled else []),
        ])
        routing = RoutingService(self.database_url)
        interrupted: set[str] = set()
        for binding in bindings:
            profile = session.get(RoutingProfile, binding.profile_id)
            if profile is None or paused_runtime_feature(
                ability_name="", execution_kind=profile.execution_kind,
                profile_id=profile.profile_id,
            ):
                continue
            try:
                resolution = routing.resolve(
                    profile_id=profile.profile_id, execution_kind=profile.execution_kind,
                )
            except RoutingError:
                continue  # An already non-routable profile is not newly interrupted.
            routes = [candidate for candidate in resolution.candidates
                      if wordpress_ai_profile_supports_endpoint(
                          profile.profile_id, candidate.endpoint_variant,
                      )]
            if not routes or any(proposed_allowlist.allows(
                provider_id=candidate.provider_id, model_id=candidate.model_id,
            ) for candidate in routes):
                continue
            # A draft can also re-enable another already-synced slot in the same save.
            try:
                proposed_resolution = routing.resolve(
                    profile_id=profile.profile_id, execution_kind=profile.execution_kind,
                    proposed_allowlist=proposed_allowlist,
                )
            except RoutingError:
                interrupted.add(profile.profile_id)
            else:
                if not any(wordpress_ai_profile_supports_endpoint(
                    profile.profile_id, candidate.endpoint_variant,
                ) for candidate in proposed_resolution.candidates):
                    interrupted.add(profile.profile_id)
        if interrupted and confirmed_profile_ids != interrupted:
            raise ProviderConnectionAdminError(
                "provider_connection.last_runtime_candidate",
                "Saving would leave active usages without an executable model.",
                status_code=409, details={"interrupted_profile_ids": sorted(interrupted)},
            )

    def _validate_account_model_additions(
        self,
        normalized: dict[str, Any],
        existing: ProviderConnection | None,
    ) -> None:
        config = normalized["config_json"]
        selected = connection_model_ids(config, normalized["metadata_json"])
        if not selected:
            return
        previous = (
            connection_model_ids(_dict(existing.config_json), _dict(existing.metadata_json))
            if existing is not None else []
        )
        credential = normalized["credential"]
        previous_config = _dict(existing.config_json) if existing is not None else {}
        credential_changed = existing is not None and (
            bool(credential and not self._is_saved_credential(existing, credential))
            or (
                bool(previous_config.get("secretless")) != bool(config.get("secretless"))
                # Clearing credentials without a replacement is not switching accounts.
                and bool(config.get("secretless") or credential or (
                    credential is None and existing.secret_ciphertext
                ))
            )
        )
        namespace = catalog_model_namespace(
            normalized["provider_id"], config, normalized["provider_type"],
        )
        if existing is not None and (
            credential_changed
            or existing.base_url != normalized["base_url"]
            or _string(previous_config.get("provider_id") or existing.connection_id)
            != normalized["provider_id"]
            or _string(previous_config.get("kind") or existing.provider_type).lower()
            != config.get("kind", "").lower()
            or catalog_model_namespace(
                normalized["provider_id"], previous_config, existing.provider_type,
            ) != namespace
        ):
            previous = []
        previous_keys = {resolve_catalog_model_id(model_id, namespace) for model_id in previous}
        added = [
            model_id for model_id in selected
            if resolve_catalog_model_id(model_id, namespace) not in previous_keys
        ]
        if not added:
            return
        # Do not trust client-supplied preview metadata or configured candidate seeds.
        preview = self._preview_normalized_catalog(
            normalized, saved_ciphertext=_string(existing.secret_ciphertext) if existing else "",
        )
        returned_keys = {
            resolve_catalog_model_id(model["model_id"], namespace) for model in preview["models"]
            if not model["is_deprecated"] and model["status"] == "available"
        }
        missing = [
            model_id for model_id in added
            if resolve_catalog_model_id(model_id, namespace) not in returned_keys
        ]
        if missing:
            raise ProviderConnectionAdminError(
                "provider_connection.rotation_models_unavailable" if credential_changed
                else "provider_connection.account_model_required",
                "selected models must be available in the current account directory; "
                "fetch account models and select again",
                details={"missing_model_ids": missing[:5], "missing_model_count": len(missing)},
            )

    def _is_saved_credential(self, existing: ProviderConnection, credential: str) -> bool:
        if not existing.secret_ciphertext:
            return False
        try:
            return decrypt_provider_connection_secret(
                existing.secret_ciphertext, settings=self.settings,
            ) == credential
        except RuntimeError:
            return False

    def _check_admission(
        self, draft: dict[str, Any], row: ProviderConnection | None, *, saving: bool = False,
    ) -> bool:
        kind = draft["config_json"]["kind"].lower()
        # Storage only. Never admit this credential to catalog previews or model adapters.
        if (
            zhipu_account.KIND in (kind, draft["provider_type"])
            or (row is not None and row.provider_type == zhipu_account.KIND)
        ):
            if (
                saving and self.settings.environment in {"test", "development"}
                and not production_runtime_enabled()
                and (row is None or zhipu_account.stored_account(row))
                and not draft["metadata_json"]
                and zhipu_account.account_shape(
                    draft["connection_id"], draft["provider_type"], draft["base_url"],
                    draft["source_role"], draft["config_json"],
                )
            ):
                return True
            raise _unsupported_connection()
        if row is not None:
            config = _dict(row.config_json)
            same_provider = (
                connection_runtime_provider_id(row.connection_id, config) == draft["provider_id"]
                and _string(config.get("kind") or row.provider_type).lower() == kind
            )
            same_url = _string(row.base_url) == draft["base_url"]
            if not saved_connection_allowed(self.settings.environment, row):
                if (
                    saving and same_provider and same_url
                    and not draft["enabled"] and not draft["credential"]
                ):
                    return False  # Historical row: disable/clear only, never fetch a catalog.
                raise _unsupported_connection()
            if not same_provider and row.secret_ciphertext and draft["credential"] is None:
                raise _unsupported_connection()
        # Legacy model rows may only reach the disable/clear return above.
        if draft["provider_id"] == zhipu_account.ACCOUNT:
            raise _unsupported_connection()
        if draft["enabled"] and (
            "audio_generation" in draft["config_json"]["capability_ids"]
            or any(
                key.startswith("audio.") or key == "wp-ai.audio-generation"
                for key in draft["config_json"]["runtime_profile_ids"]
            )
        ):
            raise _unsupported_connection()
        if not valid_rerank_config(
            draft["provider_type"], draft["source_role"], draft["config_json"]
        ):
            raise _unsupported_connection()
        if not connection_allowed(
            self.settings.environment, draft["provider_id"], kind, draft["base_url"],
        ):
            raise _unsupported_connection()
        return True

    def preview_catalog(self, payload: dict[str, Any]) -> dict[str, Any]:
        if native_quote_overrides(_dict(payload.get("config"))):
            raise _unsupported_price_unit()
        normalized = self._normalize_payload(payload, connection_id=None)
        saved_ciphertext = ""
        with get_session(self.database_url) as session:
            existing = session.get(ProviderConnection, normalized["connection_id"])
            self._check_admission(normalized, existing)
            if existing is not None:
                saved_ciphertext = _string(existing.secret_ciphertext)
        return self._preview_normalized_catalog(normalized, saved_ciphertext=saved_ciphertext)

    def _preview_normalized_catalog(
        self, normalized: dict[str, Any], *, saved_ciphertext: str,
    ) -> dict[str, Any]:
        secret_ciphertext = ""
        if normalized["credential"]:
            secret_ciphertext = encrypt_provider_connection_secret(
                str(normalized["credential"]),
                settings=self.settings,
            )
        elif normalized["credential"] is None and not normalized["config_json"].get("secretless"):
            secret_ciphertext = saved_ciphertext
        if secret_ciphertext and not normalized["credential"]:
            try:
                decrypt_provider_connection_secret(secret_ciphertext, settings=self.settings)
            except RuntimeError as error:
                raise ProviderConnectionAdminError(
                    "provider_connection.saved_credential_unreadable",
                    (
                        "saved provider credential cannot be decrypted; "
                        "enter the API key again and save"
                    ),
                ) from error
        if not secret_ciphertext and not bool(normalized["config_json"].get("secretless")):
            raise ProviderConnectionAdminError(
                "provider_connection.preview_credential_required",
                "provider credential is required to fetch upstream models",
            )
        row = ProviderConnection(
            connection_id=normalized["connection_id"],
            provider_type=normalized["provider_type"],
            display_name=normalized["display_name"],
            enabled=True,
            base_url=normalized["base_url"],
            config_json=normalized["config_json"],
            secret_ciphertext=secret_ciphertext or None,
            status="ready",
            source_role=normalized["source_role"],
            metadata_json=normalized["metadata_json"],
            last_tested_at=None,
            last_sync_at=None,
            last_error_code=None,
            last_error_message=None,
        )
        adapter = build_provider_adapter_from_connection(self.settings, row)
        if adapter is None:
            raise ProviderConnectionAdminError(
                "provider_connection.unsupported_provider_kind",
                "provider kind is not supported by the runtime adapter registry",
            )
        try:
            snapshot = adapter.fetch_catalog()
        except Exception as error:
            raise ProviderConnectionAdminError(
                _map_test_error_code(error),
                "provider connection catalog preview failed",
                status_code=502,
            ) from error

        preview_models = [
            _catalog_preview_model(model) for model in list(snapshot.models or [])
            if _dict(model.raw_json).get("catalog_source") not in {
                "sample", "configured_selection", "tei_config",
            }
        ]
        model_ids = [model["model_id"] for model in preview_models if model["model_id"]]
        return {
            "surface": "admin_provider_connection_catalog_preview",
            "model_namespace_prefix": str(getattr(adapter, "model_namespace_prefix", "") or ""),
            "provider_id": str(snapshot.provider_id or normalized["provider_id"]),
            "display_name": str(snapshot.display_name or normalized["display_name"]),
            "adapter_type": str(snapshot.adapter_type or ""),
            "model_count": len(model_ids),
            "model_ids": model_ids,
            "models": preview_models,
            "truncated": False,
            "credential_value_exposure": "none",
            "boundary": _boundary(),
        }

    def _build_test_result(
        self,
        row: ProviderConnection,
        serialized: dict[str, Any],
        *,
        now: datetime,
        sync_catalog: bool,
    ) -> dict[str, Any]:
        if not bool(row.enabled):
            return _test_result(
                connection=serialized,
                status="disabled",
                stage="preflight",
                error_code="provider_connection.disabled",
                message="provider connection is disabled",
                now=now,
            )
        if not bool(serialized.get("configured")):
            return _test_result(
                connection=serialized,
                status="missing_secret",
                stage="preflight",
                error_code="provider_connection.missing_secret",
                message="provider credential is missing",
                now=now,
            )

        if str(serialized.get("kind") or "").strip().lower() == "web_search_provider":
            return self._build_web_search_test_result(row, serialized, now=now)

        if str(serialized.get("kind") or "").strip().lower() in _RUNTIME_CONFIG_CONNECTION_KINDS:
            return _test_result(
                connection=serialized,
                status="ready",
                stage="config_preflight",
                error_code="",
                message="provider runtime configuration is present",
                now=now,
            )

        adapter = build_provider_adapter_from_connection(self.settings, row)
        if adapter is None:
            return _test_result(
                connection=serialized,
                status="unsupported_provider_kind",
                stage="adapter_build",
                error_code="provider_connection.unsupported_provider_kind",
                message="provider kind is not supported by the runtime adapter registry",
                now=now,
            )

        try:
            snapshot = adapter.fetch_catalog()
        except Exception as error:  # provider adapters raise driver-specific exceptions.
            error_code = _map_test_error_code(error)
            return _test_result(
                connection=serialized,
                status=error_code.rsplit(".", 1)[-1],
                stage="catalog_fetch",
                error_code=error_code,
                message="provider catalog request failed",
                now=now,
            )

        upstream_models = snapshot.models
        if not upstream_models:
            return _test_result(
                connection=serialized,
                status="catalog_empty",
                stage="catalog_fetch",
                error_code="provider_connection.catalog_empty",
                message="provider catalog returned no usable models",
                now=now,
            )

        provider_id = connection_runtime_provider_id(row.connection_id, _dict(row.config_json))
        if not provider_id or snapshot.provider_id != provider_id:
            raise ProviderConnectionAdminError(
                "catalog.snapshot_identity_conflict",
                "catalog snapshot does not match the selected provider",
                status_code=409,
            )
        sync: dict[str, Any] = {"status": "not_requested"}
        try:
            if sync_catalog:
                snapshot = merge_configured_catalog_candidates(row, snapshot, adapter=adapter)
                result = CatalogService(
                    self.database_url, providers={}, settings=self.settings,
                ).store_provider_snapshot(
                    snapshot, notes=f"connection={row.connection_id}",
                    expected_provider_id=provider_id,
                )
                sync = {
                    "status": "synced", "revision": result["revision"],
                    "provider_id": provider_id, "model_count": len(snapshot.models),
                }
        except CatalogPublishConflict as error:
            raise ProviderConnectionAdminError(
                error.error_code, str(error), status_code=409,
            ) from error
        except Exception:
            return _test_result(
                connection=serialized,
                status="catalog_sync_failed",
                stage="catalog_sync",
                error_code="provider_connection.catalog_sync_failed",
                message="provider catalog sync failed",
                now=now,
            )

        models = snapshot.models
        return _test_result(
            connection=serialized,
            status="ready",
            stage="catalog_fetch",
            error_code="",
            message="provider connection is ready",
            now=now,
            catalog={
                "provider_id": str(snapshot.provider_id or ""),
                "display_name": str(snapshot.display_name or ""),
                "adapter_type": str(snapshot.adapter_type or ""),
                "model_count": len(models),
                "upstream_model_count": len(upstream_models),
                "sample_model_ids": [str(model.model_id) for model in models[:5]],
                "sync": sync,
            },
        )

    def _build_web_search_test_result(
        self,
        row: ProviderConnection,
        serialized: dict[str, Any],
        *,
        now: datetime,
    ) -> dict[str, Any]:
        provider_id = str(serialized.get("provider_id") or "").strip().lower()
        input_payload = {
            "contract_version": WEB_SEARCH_CONTRACT,
            "query": "WordPress AI provider connection smoke test",
            "intent": "general_research",
            "max_results": 1,
            "provider": provider_id,
            "write_posture": "suggestion_only",
            "direct_wordpress_write": False,
        }
        if provider_id == "zhihu":
            input_payload.update(intent="zhihu_research", source_type="zhihu_search")
        try:
            with get_session(self.database_url) as session:
                test_run = RunRecord(
                    run_id=f"provider-connection-test-{row.connection_id}-{uuid4().hex}",
                    site_id="admin_provider_connection_test",
                    ability_name=WEB_SEARCH_ABILITY,
                    profile_id="admin.web_search_probe",
                    execution_kind="web_search",
                    policy_json={"provider": provider_id},
                )
                try:
                    result = WebSearchService(self.settings).execute(
                        probe_connection_id=row.connection_id,
                        site_id="admin_provider_connection_test",
                        ability_name=WEB_SEARCH_ABILITY,
                        contract_version=WEB_SEARCH_CONTRACT,
                        input_payload=input_payload,
                        run_id=test_run.run_id,
                        budget_guard=ProviderBudgetService(),
                        budget_session=session,
                        budget_run=test_run,
                    )
                except Exception:
                    session.commit()
                    raise
                session.commit()
        except Exception as error:
            error_code = _map_test_error_code(error)
            return _test_result(
                connection=serialized,
                status=error_code.rsplit(".", 1)[-1],
                stage="web_search_probe",
                error_code=error_code,
                message="web search provider probe failed",
                now=now,
            )

        result_json = result.result_json
        results = result_json.get("results")
        result_count = int(
            result_json.get("result_count") or (len(results) if isinstance(results, list) else 0)
        )
        return _test_result(
            connection=serialized,
            status="ready",
            stage="web_search_probe",
            error_code="",
            message=f"web search provider returned {result_count} source candidates",
            now=now,
            probe={
                "provider_id": str(result.usage.provider_id or provider_id),
                "result_count": result_count,
                "latency_ms": int(result.usage.latency_ms),
                "write_posture": str(result_json.get("write_posture") or "suggestion_only"),
                "direct_wordpress_write": bool(result_json.get("direct_wordpress_write")),
            },
        )

    def _normalize_payload(
        self,
        payload: dict[str, Any],
        *,
        connection_id: str | None,
    ) -> dict[str, Any]:
        raw_connection_id = connection_id or _string(payload.get("connection_id"))
        raw_provider_id = _string(payload.get("provider_id"))
        provider_type = _string(
            payload.get("provider_type") or payload.get("kind") or raw_provider_id
        )
        if not raw_connection_id and raw_provider_id:
            raw_connection_id = raw_provider_id
        normalized_connection_id = _normalize_identifier(raw_connection_id, field="connection_id")
        if normalized_connection_id in RETIRED_VECTOR_CONNECTION_IDS:
            raise ProviderConnectionAdminError(
                "provider_connection.connection_id_invalid", "Retired connection identity"
            )
        normalized_provider_id = _normalize_identifier(
            raw_provider_id or normalized_connection_id,
            field="provider_id",
        )
        normalized_provider_type = _normalize_identifier(provider_type, field="provider_type")
        display_name = _string(payload.get("display_name")) or normalized_provider_id
        if len(display_name) > 191:
            raise ProviderConnectionAdminError(
                "provider_connection.display_name_invalid",
                "display_name must be 191 characters or less",
            )
        source_role = _string(payload.get("source_role") or "execution_source")
        if source_role not in _ALLOWED_SOURCE_ROLES:
            raise ProviderConnectionAdminError(
                "provider_connection.source_role_invalid",
                "source_role must be execution_source, runtime_metadata, or diagnostic_source",
            )
        base_url = _string(payload.get("base_url"))
        if len(base_url) > 500:
            raise ProviderConnectionAdminError(
                "provider_connection.base_url_invalid",
                "base_url must be 500 characters or less",
            )
        config = _dict(payload.get("config"))
        config = sanitize_config(config, _SECRET_CONFIG_KEY_PARTS)
        config = _normalize_image_delivery_config(config)
        for key in SITE_KNOWLEDGE_VECTOR_VERIFICATION_CONFIG_KEYS:
            config.pop(key, None)
        capability_ids = normalize_projected_ids(payload.get("capability_ids"))
        runtime_profile_ids = normalize_projected_ids(payload.get("runtime_profile_ids"))
        metadata = sanitize_config(_dict(payload.get("metadata")), _SECRET_CONFIG_KEY_PARTS)
        for key in _SERVER_OWNED_PROVIDER_METADATA_KEYS:
            metadata.pop(key, None)
        metadata.pop("note", None)
        metadata.pop("operator_note", None)
        metadata.pop("priority", None)
        # This boolean is deliberately absent from the credential-redacted public
        # config. Editing/previewing a saved local connection must retain it.
        raw_config = _dict(payload.get("config"))
        overrides = _dict(raw_config.get("model_metadata_overrides"))
        normalized_overrides = normalize_model_metadata_overrides(
            config.get("model_metadata_overrides"),
        )
        for model_id, override in overrides.items():
            if not isinstance(override, dict):
                continue
            if (
                ("unit" in override or "price_unit" in override or "currency" in override)
                and any(key in override for key in TEXT_PRICE_FIELDS)
            ):
                raise _unsupported_price_unit()
            validated = normalized_overrides.get(_string(model_id), {})
            if "endpoint_variant" in override and "endpoint_variant" not in validated:
                raise ProviderConnectionAdminError(
                    "provider_connection.endpoint_variant_invalid",
                    "model endpoint requires a supported protocol, source and revision",
                )
            if "image_capabilities" not in override:
                continue
            choices = override["image_capabilities"]
            if (
                len(overrides) > MAX_MODEL_METADATA_OVERRIDES
                or not isinstance(model_id, str) or not model_id.strip() or len(model_id) > 191
                or not isinstance(choices, dict)
                or set(choices) != {"image_generation", "image_editing"}
                or any(not isinstance(enabled, bool) for enabled in choices.values())
            ):
                raise ProviderConnectionAdminError(
                    "provider_connection.image_capabilities_invalid",
                    "image capabilities require bounded model ids and two boolean flags "
                    "(maximum 100 model overrides)",
                )
        explicit_secretless = payload.get("secretless")
        secretless = (
            bool(raw_config.get("secretless"))
            if explicit_secretless is None else bool(explicit_secretless)
        )
        if payload.get("secretless") is None and "secretless" not in raw_config:
            with get_session(self.database_url) as session:
                existing = session.get(ProviderConnection, normalized_connection_id)
                if existing is not None:
                    existing_config = _dict(existing.config_json)
                    same_provider = (
                        _string(existing_config.get("provider_id") or existing.connection_id)
                        == normalized_provider_id
                        and existing.provider_type == normalized_provider_type
                    )
                    if same_provider:
                        secretless = bool(existing_config.get("secretless"))
        resolved_kind = _string(payload.get("kind") or normalized_provider_type)
        if (
            resolved_kind.lower() == "web_search_provider"
            and normalized_provider_id in SEARCH_ORIGINS
        ):
            if normalized_provider_id == "zhihu":
                rates = raw_config.get("query_prices_cny", {})
                invalid = (
                    not isinstance(rates, dict)
                    or "query_price_cny" in raw_config
                    or "page_price_cny" in raw_config
                    or any(
                        search_price(raw_config, "zhihu", name, base_url) is None for name in rates
                    )
                )
            else:
                invalid = "query_prices_cny" in raw_config or any(
                    field in raw_config
                    and search_price(raw_config, normalized_provider_id, source, base_url) is None
                    for field, source in (
                        ("query_price_cny", "deepseek_search"),
                        ("page_price_cny", "deepseek_fetch"),
                    )
                )
            if (
                invalid
                or {
                    "cost",
                    "cost_per_query",
                    "price_per_query_usd",
                    "cost_per_page",
                    "price_per_page_usd",
                }
                & raw_config.keys()
            ):
                raise ProviderConnectionAdminError(
                    "provider_connection.invalid_query_price",
                    "Invalid query or page CNY quote",
                    status_code=400,
                )
        if resolved_kind.lower() == "image_source_provider" and (
            {"cost", "cost_per_query", "price_per_query_usd"} & raw_config.keys()
            or (
                "query_price_cny" in raw_config
                and source_query_price(raw_config, normalized_provider_id, base_url) is None
            )
        ):
            raise ProviderConnectionAdminError(
                "provider_connection.invalid_query_price",
                "Expected a nonnegative CNY/query price for this provider and base URL",
                status_code=400,
            )
        config_json = {
            **config,
            "provider_id": normalized_provider_id,
            "kind": resolved_kind,
            "capability_ids": capability_ids,
            "runtime_profile_ids": runtime_profile_ids,
            "secretless": secretless,
        }
        credential = payload.get("credential")
        if credential is None:
            credential = payload.get("secret")
        # None keeps the saved credential; the exact empty string explicitly
        # clears it. Reject a blank replacement before any row or competing
        # runtime source is mutated.
        normalized_credential = None if credential is None else str(credential).strip()
        if credential is not None and str(credential) != "" and not normalized_credential:
            raise ProviderConnectionAdminError(
                "provider_connection.credential_blank",
                "credential must not contain only whitespace",
            )
        if normalized_provider_id == "deepseek_search" and (
            resolved_kind != "web_search_provider" or normalized_provider_type != resolved_kind
            or normalized_credential or secretless
            or base_url.rstrip("/") != SEARCH_ORIGINS[normalized_provider_id]
        ):
            raise ProviderConnectionAdminError(
                "provider_connection.shared_credential_required",
                "Search and Fetch use the official DeepSeek model connection, not a second key.",
            )
        return {
            "connection_id": normalized_connection_id,
            "provider_id": normalized_provider_id,
            "provider_type": normalized_provider_type,
            "display_name": display_name,
            "enabled": bool(payload.get("enabled", True)),
            "base_url": base_url,
            "source_role": source_role,
            "config_json": config_json,
            "metadata_json": metadata,
            "credential": normalized_credential,
        }

    def _serialize(
        self,
        row: ProviderConnection,
        *,
        runtime_projection: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        config = _dict(row.config_json)
        kind = _string(config.get("kind") or row.provider_type)
        capability_ids = _effective_capability_ids(config, kind)
        runtime_profile_ids = normalize_projected_ids(config.get("runtime_profile_ids"))
        metadata = dict(_dict(row.metadata_json))
        image_delivery_repair = public_image_evidence(
            metadata,
            "image_delivery_repair",
            (
                "status",
                "reason_code",
                "detected_host",
                "evidence_kind",
                "probe_id",
                "run_id",
                "observed_at",
                "approved_at",
            ),
        )
        repair_instance_id = _string(
            _dict(metadata.get("image_delivery_repair")).get("instance_id")
        )
        if image_delivery_repair and repair_instance_id:
            image_delivery_repair["instance_id"] = repair_instance_id
        image_delivery_probe = public_image_evidence(
            metadata,
            "image_delivery_probe",
            (
                "probe_id",
                "status",
                "provider_id",
                "model_id",
                "delivery_format",
                "detected_host",
                "tested_at",
                "host_approved_at",
            ),
        )
        metadata.pop("image_delivery_repair", None)
        metadata.pop("image_delivery_probe", None)
        metadata.pop("note", None)
        metadata.pop("operator_note", None)
        metadata.pop("priority", None)
        model_ids = connection_model_ids(config, metadata, max_length=PROJECTED_ID_LIMIT)
        provider_id = _string(config.get("provider_id") or row.connection_id)
        if runtime_projection and "credential_readiness" in runtime_projection:
            configured, credential_error = runtime_projection["credential_readiness"]
        else:
            configured, credential_error = _credential_readiness(self.settings, row, config=config)
        status = _connection_status(
            enabled=bool(row.enabled),
            configured=configured,
            credential_error=credential_error,
        )
        if row.enabled and not saved_connection_allowed(self.settings.environment, row):
            status = "unsupported"
        verification_status = _verification_status(
            last_tested_at=row.last_tested_at,
            last_error_code=row.last_error_code or "",
        )
        attention_reasons = _connection_attention_reasons(
            configuration_status=status,
            verification_status=verification_status,
            capability_ids=capability_ids,
            config=config,
            image_delivery_probe=image_delivery_probe,
        )
        return {
            "connection_id": row.connection_id,
            "provider_id": provider_id,
            "provider_type": row.provider_type,
            "display_name": row.display_name,
            "kind": kind,
            "enabled": bool(row.enabled),
            "configured": configured,
            "status": status,
            "configuration_status": status,
            "verification_status": verification_status,
            "attention_required": bool(attention_reasons),
            "attention_reasons": attention_reasons,
            "source_role": row.source_role,
            "base_url": row.base_url or "",
            "capability_ids": capability_ids,
            "runtime_profile_ids": runtime_profile_ids,
            "model_ids": model_ids,
            "model_namespace_prefix": catalog_model_namespace(provider_id, config, kind),
            "secrets": {
                "credential": {
                    "configured": configured,
                    "display": _credential_display(configured, credential_error),
                }
            },
            "config": public_config(config, _SECRET_CONFIG_KEY_PARTS),
            "metadata": metadata,
            "image_delivery_probe": image_delivery_probe,
            "image_delivery_repair": image_delivery_repair,
            "last_tested_at": _iso(row.last_tested_at),
            "last_sync_at": _iso(row.last_sync_at),
            "last_error_code": row.last_error_code or "",
            "last_error_message": row.last_error_message or "",
            "updated_at": _iso(row.updated_at),
            "runtime_effective": bool((runtime_projection or {}).get("effective")),
            "runtime_effective_reason": _string(
                (runtime_projection or {}).get("reason") or "not_selected"
            ),
            "runtime_selection_slot": _string((runtime_projection or {}).get("slot")),
            **({"priced_search_sources": (runtime_projection or {}).get("priced_sources", [])}
               if kind == "web_search_provider" and runtime_projection is not None else {}),
            "detail_href": (
                "/admin/external-services?category=agent"
                if kind == zhipu_account.KIND else "/admin/ai-resources"
            ),
            "managed_by": "cloud_provider_connections",
            "boundary": _boundary(),
        }

    def _runtime_effective_projection(
        self,
        rows: list[ProviderConnection],
    ) -> dict[str, dict[str, Any]]:
        """Expose the same effective-runtime choice used by the runtime bridge.

        This is deliberately a read-only projection. It does not change which
        connection runs, and it keeps the admin surface from inventing a second
        provider-priority source of truth.
        """

        projection: dict[str, dict[str, Any]] = {}
        search_rows = execution_connections_by_provider(
            row for row in rows if row.provider_type == "web_search_provider"
        )
        image_mode: str | None = None
        supported_image_ids = {"unsplash", "pixabay", "pexels"}
        for row in sorted(rows, key=lambda item: item.connection_id):
            config = _dict(row.config_json)
            kind = _string(config.get("kind") or row.provider_type).lower()
            provider_id = _string(config.get("provider_id") or row.connection_id).lower()
            slot = _runtime_selection_slot(kind=kind, provider_id=provider_id)
            item: dict[str, Any] = {"effective": False, "reason": "not_selected", "slot": slot}
            if kind == "web_search_provider" and provider_id in SEARCH_ORIGINS:
                sources = (
                    ZHIHU_SOURCES.values()
                    if provider_id == "zhihu"
                    else (provider_id, "deepseek_fetch")
                )
                item["priced_sources"] = [
                    source
                    for source in sources
                    if search_price(config, provider_id, source, row.base_url) is not None
                ]
            projection[row.connection_id] = item

            configured, credential_error = _credential_readiness(
                self.settings, row, config=config, rows=rows,
            )
            item["credential_readiness"] = configured, credential_error
            if not row.enabled:
                item["reason"] = "disabled"
                continue
            if not saved_connection_allowed(self.settings.environment, row):
                item["reason"] = "unsupported"
                continue
            if not configured:
                item["reason"] = credential_error or "unavailable"
                continue

            if kind == "rerank_provider":
                item["reason"] = "price_missing"
                continue
            if kind == "web_search_provider":
                if provider_id in SEARCH_ORIGINS:
                    if search_rows.get(provider_id) != [row]:
                        item["reason"] = "unavailable"
                    elif item["priced_sources"]:
                        item.update(effective=True, reason="primary")
                    else:
                        item["reason"] = "price_missing"
                else:
                    item["reason"] = "unsupported"
                continue

            if kind == "image_source_provider":
                if provider_id in supported_image_ids:
                    # Match the first configured image connection in runtime_settings.
                    if image_mode is None:
                        image_mode = _string(config.get("provider_mode") or "auto").lower()
                    allowed = image_mode in {"auto", provider_id}
                    item.update(
                        effective=allowed, reason="selectable" if allowed else "restricted",
                        slot="image_source",
                    )
                else:
                    item["reason"] = "unsupported"
                continue

            item["reason"] = "unsupported"

        return projection


def _image_delivery_probe_verification_inputs(row: ProviderConnection) -> dict[str, Any]:
    return {
        "created_at": row.created_at,
        "provider_type": _string(row.provider_type),
        "enabled": bool(row.enabled),
        "base_url": _string(row.base_url),
        "config": dict(_dict(row.config_json)),
        "source_role": _string(row.source_role),
        "secret_ciphertext": _string(row.secret_ciphertext),
    }


def runtime_image_host_repair(row: ProviderConnection) -> dict[str, str] | None:
    evidence = _dict(_dict(row.metadata_json).get("image_delivery_repair"))
    provider_id = _string(_dict(row.config_json).get("provider_id") or row.connection_id)
    if (
        evidence.get("evidence_kind") != "admin_probe"
        or evidence.get("reason_code") != "host_not_allowlisted"
        or evidence.get("status") not in ("pending", "approved")
        or not all(evidence.get(key) for key in ("instance_id", "probe_id", "detected_host"))
        or evidence.get("provider_id") != provider_id
    ):
        return None
    return {
        "connection_id": row.connection_id,
        **{
            key: _string(evidence[key])
            for key in ("instance_id", "status", "probe_id", "detected_host")
        },
    }


def record_runtime_image_probe(
    row: ProviderConnection,
    *,
    instance_id: str,
    provider_id: str,
    model_id: str,
    probe_id: str,
    detected_host: str,
    verified: bool,
    now: datetime,
) -> dict[str, str] | None:
    metadata = dict(_dict(row.metadata_json))
    if detected_host:
        metadata["image_delivery_repair"] = {
            "status": "pending",
            "reason_code": "host_not_allowlisted",
            "evidence_kind": "admin_probe",
            "detected_host": detected_host,
            "probe_id": probe_id,
            "instance_id": instance_id,
            "provider_id": provider_id,
            "model_id": model_id,
            "observed_at": now.isoformat(),
        }
    elif verified:
        repair = runtime_image_host_repair(row)
        if repair and repair["instance_id"] == instance_id:
            metadata.pop("image_delivery_repair")
    row.metadata_json = metadata
    repair = runtime_image_host_repair(row)
    return repair if repair and repair["instance_id"] == instance_id else None


def _select_image_delivery_probe_target(
    session: Any,
    row: ProviderConnection,
) -> tuple[CatalogModel, CatalogInstance]:
    config = _dict(row.config_json)
    selected_model_ids = connection_model_ids(
        config, _dict(row.metadata_json), max_length=PROJECTED_ID_LIMIT
    )
    if not selected_model_ids:
        raise ProviderConnectionAdminError(
            "provider_connection.image_probe_model_required",
            "enable and save at least one image-generation model before testing delivery",
            status_code=409,
        )
    provider_id = _string(config.get("provider_id") or row.connection_id)
    namespace_prefix = catalog_model_namespace(provider_id, config, row.provider_type)
    rows = session.execute(
        select(CatalogModel, CatalogInstance)
        .join(CatalogInstance, CatalogInstance.model_id == CatalogModel.model_id)
        .where(
            CatalogModel.provider_id == provider_id,
            CatalogModel.feature == "image_generation",
            CatalogModel.status != "unavailable",
            CatalogModel.is_deprecated.is_(False),
            CatalogInstance.endpoint_variant == "image_generations",
            CatalogInstance.health_status != "unhealthy",
        )
    ).all()
    targets_by_key: dict[str, list[tuple[CatalogModel, CatalogInstance]]] = {}
    for model, instance in rows:
        key = resolve_catalog_model_id(model.model_id, namespace_prefix)
        targets_by_key.setdefault(key, []).append((model, instance))
    for selected_model_id in selected_model_ids:
        key = resolve_catalog_model_id(selected_model_id, namespace_prefix)
        candidates = targets_by_key.get(key, [])
        if candidates:
            candidates.sort(
                key=lambda item: (
                    not bool(item[1].is_default),
                    -int(item[1].weight),
                    item[1].instance_id,
                )
            )
            return candidates[0]
    raise ProviderConnectionAdminError(
        "provider_connection.image_probe_model_required",
        "the saved model selection contains no verified image-generation model",
        status_code=409,
    )


def _image_delivery_probe_timeout_ms(adapter: Any) -> int:
    try:
        timeout_seconds = float(getattr(adapter, "timeout_seconds", 30.0))
    except (TypeError, ValueError):
        timeout_seconds = 30.0
    return max(1_000, min(120_000, int(timeout_seconds * 1_000)))


def _inspect_image_delivery_probe_candidate(
    media_candidates: tuple[ProviderMediaCandidate, ...],
) -> dict[str, Any]:
    if len(media_candidates) != 1:
        raise ImageGenerationArtifactMaterializationError(
            "image delivery probe must return exactly one candidate"
        )
    candidate = media_candidates[0]
    if candidate.content_bytes is not None:
        cleaned = clean_provider_image(
            BytesIO(candidate.content_bytes),
            declared_mime_types=tuple(value for value in (candidate.claimed_mime_type,) if value),
            max_output_bytes=PROVIDER_IMAGE_DEFAULT_MAX_BYTES,
        )
        try:
            return {
                "status": "ready",
                "delivery_format": "base64",
                "host_approved": True,
                "content_type": cleaned.content_type,
                "width": cleaned.width,
                "height": cleaned.height,
            }
        finally:
            cleaned.stream.close()

    source_url = _string(candidate.source_url)
    hostname = _normalized_probe_hostname(source_url)
    allowed_hosts = tuple(candidate.image_output_hosts)
    if hostname not in allowed_hosts:
        return {
            "status": "approval_required",
            "delivery_format": "url",
            "detected_host": hostname,
            "host_approved": False,
        }

    fetched = fetch_provider_image_url(
        source_url,
        allowed_hosts=allowed_hosts,
    )
    try:
        cleaned = clean_provider_image(
            fetched.stream,
            declared_mime_types=tuple(
                value
                for value in (candidate.claimed_mime_type, fetched.declared_mime_type)
                if value
            ),
            max_output_bytes=PROVIDER_IMAGE_DEFAULT_MAX_BYTES,
        )
        try:
            return {
                "status": "ready",
                "delivery_format": "url",
                "detected_host": hostname,
                "host_approved": True,
                "content_type": cleaned.content_type,
                "width": cleaned.width,
                "height": cleaned.height,
            }
        finally:
            cleaned.stream.close()
    finally:
        fetched.close()


def _normalized_probe_hostname(source_url: str) -> str:
    try:
        hostname = urlsplit(source_url).hostname or ""
        return normalize_provider_image_output_hosts([hostname])[0]
    except (IndexError, ValueError) as error:
        raise ImageGenerationArtifactMaterializationError(
            "provider image delivery probe returned an invalid host"
        ) from error


def _boundary() -> dict[str, Any]:
    return {
        "owner": "cloud_runtime",
        "secret_exposure": "masked_status_only",
        "direct_wordpress_write": False,
        "final_writes": "core_proposal_required",
        "not_a_control_plane": True,
        "does_not_own": [
            "wordpress_writes",
            "approval_truth",
            "ability_registry",
            "workflow_registry",
            "prompt_router_preset_truth",
        ],
    }


def _catalog_preview_model(model: Any) -> dict[str, Any]:
    instances = list(getattr(model, "instances", []) or [])
    capability_tags = sorted(
        {
            str(tag)
            for instance in instances
            for tag in list(getattr(instance, "capability_tags", []) or [])
            if str(tag)
        }
    )
    runtime_supported = bool(instances)
    return {
        "model_id": str(getattr(model, "model_id", "") or ""),
        "family": str(getattr(model, "family", "") or ""),
        "feature": str(getattr(model, "feature", "") or ""),
        "status": str(getattr(model, "status", "") or ""),
        "is_deprecated": bool(getattr(model, "is_deprecated", False)),
        "runtime_supported": runtime_supported,
        "verified": False,
        "upstream_model_id": str(
            _dict(getattr(model, "raw_json", {})).get("upstream_model_id") or ""
        ),
        "capability_tags": capability_tags,
        "image_capability_declarations": _dict(
            _dict(getattr(model, "raw_json", {})).get("image_capability_declarations")
        ),
    }


def _connection_status(
    *,
    enabled: bool,
    configured: bool,
    credential_error: str = "",
) -> str:
    if not enabled:
        return "disabled"
    if credential_error:
        return credential_error
    return "ready" if configured else "missing_secret"


def _verification_status(
    *,
    last_tested_at: datetime | None,
    last_error_code: str,
) -> str:
    if last_tested_at is None:
        return "not_observed"
    return "failed" if _string(last_error_code) else "passed"


def _connection_attention_reasons(
    *,
    configuration_status: str,
    verification_status: str,
    capability_ids: list[str],
    config: dict[str, Any],
    image_delivery_probe: dict[str, Any] | None = None,
) -> list[str]:
    reasons: list[str] = []
    if configuration_status != "ready":
        reasons.append(configuration_status)
    if verification_status == "failed":
        reasons.append("last_test_failed")
    elif verification_status == "not_observed" and configuration_status == "ready":
        reasons.append("verification_not_observed")

    if "image_generation" in capability_ids:
        image_response_format = _string(config.get("image_response_format")).lower()
        probe_status = _string((image_delivery_probe or {}).get("status"))
        if not image_response_format and probe_status != "ready":
            reasons.append("image_delivery_unconfirmed")
        elif image_response_format == "url" and not normalize_projected_ids(
            config.get("image_output_hosts")
        ):
            reasons.append("image_output_hosts_missing")
    return reasons


def _credential_readiness(
    settings: Settings,
    row: ProviderConnection,
    *,
    config: dict[str, Any],
    rows: list[ProviderConnection] | None = None,
) -> tuple[bool, str]:
    kind = _string(config.get("kind") or row.provider_type).lower()
    if kind == "web_search_provider" and config.get("provider_id") == "deepseek_search":
        if rows is None:
            session = object_session(row)
            if session is None:
                return False, ""
            with session.no_autoflush:
                rows = list(session.scalars(select(ProviderConnection)))
        owner = deepseek_account(rows, settings.environment)
        if owner is None:
            return False, ""
        row = owner
    if kind not in {"image_source_provider", "web_search_provider"} and config.get("secretless"):
        return True, ""
    ciphertext = str(row.secret_ciphertext or "").strip()
    if not ciphertext:
        return False, ""
    try:
        return bool(decrypt_provider_connection_secret(ciphertext, settings=settings)), ""
    except RuntimeError:
        return False, "saved_credential_unreadable"


def _credential_display(configured: bool, credential_error: str) -> str:
    if configured:
        return "configured"
    if credential_error:
        return "unreadable"
    return "missing"


def _test_result(
    *,
    connection: dict[str, Any],
    status: str,
    stage: str,
    error_code: str,
    message: str,
    now: datetime,
    catalog: dict[str, Any] | None = None,
    probe: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return {
        "surface": "admin_provider_connection_test",
        "connection_id": str(connection.get("connection_id") or ""),
        "provider_id": str(connection.get("provider_id") or ""),
        "kind": str(connection.get("kind") or ""),
        "status": status,
        "stage": stage,
        "ok": status == "ready",
        "error_code": error_code,
        "message": message,
        "tested_at": _iso(now),
        "catalog": catalog or {},
        "probe": probe or {},
        "connection": connection,
        "boundary": _boundary(),
    }


def _map_test_error_code(error: Exception) -> str:
    provider_error_code = str(getattr(error, "error_code", "") or "").strip().lower()
    public_error_code = _PUBLIC_PROVIDER_TEST_ERROR_CODES.get(provider_error_code)
    if public_error_code:
        return public_error_code
    message = str(error).lower()
    if "401" in message or "403" in message or "auth" in message or "credential" in message:
        return "provider_connection.auth_failed"
    if "timed out" in message or "timeout" in message:
        return "provider_connection.network_error"
    if "network" in message or "connect" in message or "name resolution" in message:
        return "provider_connection.network_error"
    if "no usable models" in message:
        return "provider_connection.catalog_empty"
    return "provider_connection.test_failed"


def _normalize_identifier(value: str, *, field: str) -> str:
    normalized = _string(value).lower()
    if not _IDENTIFIER_PATTERN.match(normalized):
        raise ProviderConnectionAdminError(
            f"provider_connection.{field}_invalid",
            (
                f"{field} must be 2-64 lowercase characters using letters, numbers, "
                "dot, dash, or underscore"
            ),
        )
    return normalized


def _effective_capability_ids(config: dict[str, Any], kind: str) -> list[str]:
    capability_ids = normalize_projected_ids(config.get("capability_ids"))
    if _string(kind).lower() == "siliconflow" and "image_generation" not in capability_ids:
        capability_ids.append("image_generation")
    return capability_ids


def _normalize_image_delivery_config(config: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(config)
    response_format = _string(normalized.get("image_response_format")).lower()
    if response_format and response_format not in ALLOWED_PROVIDER_IMAGE_RESPONSE_FORMATS:
        raise ProviderConnectionAdminError(
            "provider_connection.image_response_format_invalid",
            "image_response_format must be url or b64_json",
        )

    raw_hosts = normalized.get("image_output_hosts")
    if raw_hosts is None:
        hosts_input: list[str] = []
    elif isinstance(raw_hosts, str):
        hosts_input = [item.strip() for item in raw_hosts.split(",") if item.strip()]
    elif isinstance(raw_hosts, list):
        if any(not isinstance(item, str) for item in raw_hosts):
            raise ProviderConnectionAdminError(
                "provider_connection.image_output_hosts_invalid",
                "image_output_hosts must contain strings only",
            )
        hosts_input = list(raw_hosts)
    else:
        raise ProviderConnectionAdminError(
            "provider_connection.image_output_hosts_invalid",
            "image_output_hosts must be a list of exact host names",
        )
    try:
        image_output_hosts = list(normalize_provider_image_output_hosts(hosts_input))
    except ValueError as error:
        raise ProviderConnectionAdminError(
            "provider_connection.image_output_hosts_invalid",
            "image_output_hosts must contain exact host names without schemes, paths, or wildcards",
        ) from error

    if response_format:
        normalized["image_response_format"] = response_format
    else:
        normalized.pop("image_response_format", None)
    if image_output_hosts:
        normalized["image_output_hosts"] = image_output_hosts
    else:
        normalized.pop("image_output_hosts", None)

    normalized.pop("audio_output_hosts", None)
    normalized.pop("default_voice_id", None)
    return normalized


def _unsupported_price_unit() -> ProviderConnectionAdminError:
    return ProviderConnectionAdminError(
        "provider_connection.price_unit_not_supported",
        "native pricing is not enabled; do not attach units to legacy price fields",
    )


def _preserve_connection_cost_fields(
    row: ProviderConnection | None, payload: dict[str, Any], normalized: dict[str, Any],
) -> None:
    """The connection form can echo these fields, but never owns their values."""
    protected_budget = False
    originals = {
        "config": _dict(row.config_json) if row is not None else {},
        "metadata": _dict(row.metadata_json) if row is not None else {},
    }
    saved_quotes = {key: native_quote_overrides(value) for key, value in originals.items()}
    quoted_models = saved_quotes["config"].keys() | saved_quotes["metadata"].keys()
    override_key = "model_metadata_overrides"
    for key, original in originals.items():
        incoming = _dict(payload.get(key))
        target = normalized[f"{key}_json"]
        if CONNECTION_SPEND_BUDGET in incoming and (
            CONNECTION_SPEND_BUDGET not in original
            or incoming[CONNECTION_SPEND_BUDGET] != original[CONNECTION_SPEND_BUDGET]
        ):
            raise ProviderConnectionAdminError(
                "provider_connection.spend_budget_managed",
                "provider spend limits are managed by the budget settings, not the connection form",
                status_code=409,
            )
        if CONNECTION_SPEND_BUDGET in original:
            protected_budget = True
            target[CONNECTION_SPEND_BUDGET] = original[CONNECTION_SPEND_BUDGET]

        for model, quote in native_quote_overrides(incoming).items():
            if model not in saved_quotes[key] or any(
                quote.get(field) != saved_quotes[key][model].get(field)
                for field in (TEXT_PRICE_CNY, IMAGE_PRICE_CNY)
            ):
                raise _unsupported_price_unit()
        if quoted_models:
            # Freeze the raw table, not a single key. The adapter resolves aliases
            # and considers only a bounded prefix, so other keys can change its meaning.
            if (
                override_key in incoming
                and incoming[override_key] != original.get(override_key, {})
            ):
                raise _cost_identity_conflict()
            if override_key in original:
                target[override_key] = original[override_key]
            else:
                target.pop(override_key, None)

    if row is None or not (protected_budget or quoted_models):
        return
    before, after = _dict(row.config_json), normalized["config_json"]
    # group_id is not echoed by the public connection form. Omission must not
    # move a saved budget to the adapter's default organization/group.
    account_fields = ("organization", "group_id")
    for key in account_fields:
        if key in before and key not in after:
            after[key] = before[key]
    before_provider = connection_runtime_provider_id(row.connection_id, before)
    namespace = catalog_model_namespace(before_provider, before, row.provider_type)
    next_namespace = catalog_model_namespace(
        normalized["provider_id"], after, normalized["provider_type"],
    )
    if (
        before_provider != normalized["provider_id"]
        or row.provider_type != normalized["provider_type"]
        or _string(before.get("kind") or row.provider_type).lower() != after["kind"].lower()
        or (row.base_url or "") != normalized["base_url"]
        or row.source_role != normalized["source_role"]
        or normalized["credential"] is not None
        or bool(before.get("secretless")) != bool(after.get("secretless"))
        or any(_string(before.get(key)) != _string(after.get(key)) for key in account_fields)
        or namespace != next_namespace
    ):
        raise _cost_identity_conflict()
    if quoted_models:
        quoted = {resolve_catalog_model_id(model, namespace) for model in quoted_models}
        old_selection = set(connection_model_ids(before, _dict(row.metadata_json)))
        new_selection = set(connection_model_ids(after, normalized["metadata_json"]))
        if any(
            resolve_catalog_model_id(model, namespace) in quoted
            for model in old_selection ^ new_selection
        ):
            raise _cost_identity_conflict()


def _cost_identity_conflict() -> ProviderConnectionAdminError:
    return ProviderConnectionAdminError(
        "provider_connection.cost_identity_conflict",
        "saved budget or pricing evidence cannot be moved to another connection or model identity",
        status_code=409,
    )


def _reject_duplicate_model_provider(session: Session, normalized: dict[str, Any]) -> None:
    provider_id = normalized["provider_id"]
    for row in session.scalars(
        select(ProviderConnection)
        .where(ProviderConnection.connection_id != normalized["connection_id"])
        .order_by(ProviderConnection.connection_id)
    ):
        config = _dict(row.config_json)
        if _string(config.get("kind") or row.provider_type).lower() in (
            _RUNTIME_CONFIG_CONNECTION_KINDS
        ):
            continue
        if connection_runtime_provider_id(row.connection_id, config) != provider_id:
            continue
        if not row.enabled and has_connection_cost_evidence(row.config_json, row.metadata_json):
            raise _cost_identity_conflict()
        if row.enabled:
            raise ProviderConnectionAdminError(
                "provider_connection.provider_id_conflict",
                "provider ID is already used by another enabled model connection",
                status_code=409,
                details={"conflicting_connection_id": row.connection_id},
            )


def _disable_competing_runtime_connections(
    session: Any,
    *,
    selected: ProviderConnection,
    selected_config: dict[str, Any],
    selected_provider_id: str,
) -> None:
    selected_slot = _runtime_selection_slot(
        kind=_string(selected_config.get("kind") or selected.provider_type),
        provider_id=selected_provider_id,
    )
    if not selected_slot:
        return
    rows = list(
        session.scalars(
            select(ProviderConnection).where(
                ProviderConnection.enabled.is_(True),
                ProviderConnection.connection_id != selected.connection_id,
            )
        )
    )
    for row in rows:
        config = _dict(row.config_json)
        slot = _runtime_selection_slot(
            kind=_string(config.get("kind") or row.provider_type),
            provider_id=_string(config.get("provider_id") or row.connection_id),
        )
        if slot == selected_slot:
            row.enabled = False
            row.status = "disabled"


def _unsupported_connection() -> ProviderConnectionAdminError:
    return ProviderConnectionAdminError(
        "provider_connection.unsupported_provider_kind",
        "Use a supported direct provider endpoint and its own credential.",
    )


def _retired_search_id(row: ProviderConnection | None) -> str:
    if row is None:
        return ""
    config = _dict(row.config_json)
    if "web_search_provider" not in (_string(config.get("kind")).lower(), row.provider_type):
        return ""
    provider_id = _string(config.get("provider_id") or row.connection_id).lower()
    return provider_id if provider_id not in SEARCH_ORIGINS else ""


def _retired_search_error() -> ProviderConnectionAdminError:
    return ProviderConnectionAdminError(
        "web_search.unsupported_source", "Retired search sources can only be disabled or cleared.",
        status_code=409,
    )


def _runtime_selection_slot(*, kind: str, provider_id: str) -> str:
    normalized_kind = _string(kind).lower()
    normalized_provider_id = _string(provider_id).lower()
    if normalized_kind == "web_search_provider":
        return (
            f"web_search_{normalized_provider_id}"
            if normalized_provider_id in SEARCH_ORIGINS
            else ""
        )
    if normalized_kind == "rerank_provider":
        return normalized_kind
    return ""


def _dict(value: object) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _string(value: object) -> str:
    return str(value or "").strip()


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value is not None else ""
