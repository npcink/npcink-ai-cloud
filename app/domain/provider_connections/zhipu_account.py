"""Storage only: this account is not a model route or a catalog source."""

from hashlib import sha256

from app.core.models import ProviderConnection

ACCOUNT = "zhipu"
KIND = "managed_agent_account"
ORIGIN = "https://agent-api.bigmodel.cn/api/agent/managed/v1/"


def account_shape(connection_id: str, kind: str, url: str, role: str, config: object) -> bool:
    return (
        (connection_id, kind, url, role) == (ACCOUNT, KIND, ORIGIN, "execution_source")
        and isinstance(config, dict)
        and config.get("provider_id") == ACCOUNT
        and config.get("kind") == KIND
        and config.get("secretless") is False
        and config.get("capability_ids") == []
        and config.get("runtime_profile_ids") == []
        and config.get("model_ids", []) == []
        and not config.keys()
        - {
            "provider_id",
            "kind",
            "secretless",
            "capability_ids",
            "runtime_profile_ids",
            "model_ids",
        }
    )


def stored_account(row: ProviderConnection) -> bool:
    return account_shape(
        row.connection_id, row.provider_type, row.base_url, row.source_role, row.config_json
    )


def revision(row: ProviderConnection) -> str:
    # Even disable/re-enable requires a new host attestation.
    return sha256(
        f"{row.connection_id}:{row.updated_at}:{row.secret_ciphertext}".encode()
    ).hexdigest()
