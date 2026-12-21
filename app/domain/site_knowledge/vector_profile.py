from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.core.db import get_session
from app.core.models import (
    ServiceSetting,
)
from app.core.secrets import (
    decrypt_service_setting_secret,
    encrypt_service_setting_secret,
)
from app.domain.provider_connections.runtime_settings import (
    apply_provider_connection_runtime_settings,
)

ARTICLE_DRAFT = "native_articles_zilliz_draft"


class SiteKnowledgeVectorProfileAdminError(ValueError):
    def __init__(self, error_code: str, message: str, *, status_code: int = 400) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.message = message
        self.status_code = status_code


@dataclass(slots=True)
class SiteKnowledgeVectorProfileAdminService:
    database_url: str
    settings: Settings

    def _article_setup_available(self) -> bool:
        return (
            self.settings.environment in {"development", "test"}
            and self.settings.site_knowledge_vector_backend == "postgres_json"
        )

    @staticmethod
    def _draft_conflict() -> SiteKnowledgeVectorProfileAdminError:
        return SiteKnowledgeVectorProfileAdminError(
            "site_knowledge_vector_profile.draft_unavailable",
            "Reload vector settings",
            status_code=409,
        )

    @staticmethod
    def _article_endpoint(endpoint: str | None) -> str:
        try:
            uri = _normalized_zilliz_endpoint(endpoint)
            parsed = urlsplit(uri)
            if (
                parsed.port == 0
                or "@" in parsed.netloc
                or not parsed.hostname
                or any(
                    not part or not part.replace("-", "").isalnum()
                    for part in parsed.hostname.split(".")
                )
            ):
                uri = ""
        except ValueError:
            uri = ""
        return uri

    def _article_draft(self, row: ServiceSetting | None) -> dict[str, Any]:
        if row is None:
            return {"endpoint": "", "token_configured": False}
        if (
            row.setting_kind != ARTICLE_DRAFT
            or row.enabled
            or row.status != "draft"
            or row.metadata_json != {"managed_surface": "site_knowledge_vector_profile"}
            or not isinstance(row.config_json, dict)
            or set(row.config_json) != {"endpoint"}
            or not isinstance(row.secret_ciphertext_json, dict)
            or set(row.secret_ciphertext_json) != {"token"}
        ):
            raise self._draft_conflict()
        uri = row.config_json["endpoint"]
        if not isinstance(uri, str) or not uri or self._article_endpoint(uri) != uri:
            raise self._draft_conflict()
        try:
            configured = bool(
                decrypt_service_setting_secret(
                    row.secret_ciphertext_json["token"], settings=self.settings
                )
            )
        except RuntimeError:
            configured = False
        return {"endpoint": uri, "token_configured": configured}

    def save_article_draft(self, endpoint: str | None, token: str | None) -> dict[str, Any]:
        """Store an inactive connection only. Never probe, provision, or select a backend."""
        uri = self._article_endpoint(endpoint)
        if not uri:
            raise SiteKnowledgeVectorProfileAdminError(
                "site_knowledge_vector_profile.zilliz_endpoint_invalid", "Invalid Zilliz endpoint"
            )
        value = (token or "").strip()
        with get_session(self.database_url) as session:
            if not self._article_setup_available():
                raise self._draft_conflict()
            row = session.get(ServiceSetting, ARTICLE_DRAFT, with_for_update=True)
            current = self._article_draft(row)
            if not value and (
                token is not None or current["endpoint"] != uri or not current["token_configured"]
            ):
                raise SiteKnowledgeVectorProfileAdminError(
                    "site_knowledge_vector_profile.zilliz_token_required",
                    "Enter a new Zilliz token",
                )
            if row is None:
                row = ServiceSetting(
                    setting_id=ARTICLE_DRAFT,
                    setting_kind=ARTICLE_DRAFT,
                    enabled=False,
                    status="draft",
                    metadata_json={"managed_surface": "site_knowledge_vector_profile"},
                )
                session.add(row)
            row.config_json = {"endpoint": uri}
            if value:
                row.secret_ciphertext_json = {
                    "token": encrypt_service_setting_secret(value, settings=self.settings)
                }
            try:
                session.commit()
            except IntegrityError as exc:
                raise self._draft_conflict() from exc
        return self.get_profile()

    def get_profile(self) -> dict[str, Any]:
        runtime = self.settings.model_copy(deep=True)
        apply_provider_connection_runtime_settings(runtime)
        result: dict[str, Any] = {
            "runtime": {
                "environment": runtime.environment,
                "provider_id": runtime.site_knowledge_embedding_provider,
                "model_id": runtime.site_knowledge_embedding_model,
                "dimensions": runtime.site_knowledge_embedding_dimensions,
                "backend": runtime.site_knowledge_vector_backend,
            },
        }
        if self._article_setup_available():
            with get_session(self.database_url) as session:
                result["article_draft"] = self._article_draft(
                    session.get(ServiceSetting, ARTICLE_DRAFT)
                )
        return result


def _normalized_zilliz_endpoint(value: object) -> str:
    candidate = str(value or "").strip()
    if not candidate:
        return ""
    parsed = urlsplit(candidate)
    hostname = str(parsed.hostname or "").lower()
    china_serverless_hostname = ".serverless." in hostname and hostname.endswith(
        ".cloud.zilliz.com.cn"
    )
    supported_hostname = (
        hostname.endswith(".zillizcloud.com")
        or hostname.endswith(".vectordb.zilliz.com.cn")
        or china_serverless_hostname
    )
    if (
        parsed.scheme.lower() != "https"
        or not supported_hostname
        or parsed.username
        or parsed.password
        or parsed.path.rstrip("/")
        or parsed.query
        or parsed.fragment
    ):
        raise SiteKnowledgeVectorProfileAdminError(
            "site_knowledge_vector_profile.zilliz_endpoint_invalid",
            "Zilliz endpoint must be a Zilliz Cloud HTTPS root URL",
        )
    return urlunsplit(("https", parsed.netloc, "", "", ""))
