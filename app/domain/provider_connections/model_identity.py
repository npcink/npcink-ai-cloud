"""Connection model IDs: one exact catalog key, one upstream ID for dispatch."""

from collections.abc import Mapping

# Tombstones only. A persisted row must never re-enter dispatch as a generic account.
RETIRED_VECTOR_CONNECTION_IDS = frozenset({
    "site_knowledge_vector_siliconflow", "site_knowledge_vector_zilliz",
})

OPENAI_COMPATIBLE_CONNECTION_KINDS = frozenset(
    {
        "openai",
        "openai_compatible",
        "openai-compatible",
        "text_provider",
        "image_generation_provider",
    }
)


def connection_runtime_provider_id(connection_id: str, config: Mapping[str, object]) -> str:
    """The Provider adapter key is not necessarily the stored connection ID."""
    if str(connection_id or "").strip().lower() in RETIRED_VECTOR_CONNECTION_IDS:
        return ""
    return str(config.get("provider_id") or connection_id or "").strip()


def normalize_namespace(value: object) -> str:
    return str(value or "").strip().strip("/")


def connection_model_namespace(
    provider_id: str, config: Mapping[str, object], provider_type: str,
) -> str:
    # An explicit empty value disables the default, including on a custom adapter.
    if "model_namespace_prefix" in config:
        return normalize_namespace(config["model_namespace_prefix"])
    kind = str(config.get("kind") or provider_type).strip().lower()
    if kind in OPENAI_COMPATIBLE_CONNECTION_KINDS and provider_id != "openai":
        return normalize_namespace(provider_id)
    return ""


def catalog_model_namespace(
    provider_id: str, config: Mapping[str, object], provider_type: str,
) -> str:
    # SiliconFlow's dedicated catalog has a fixed prefix even for a custom provider ID.
    # Its execution allowlist still requires the saved full ID, not an inferred alias.
    if "model_namespace_prefix" not in config and str(
        config.get("kind") or provider_type
    ).strip().lower() == "siliconflow":
        return "siliconflow"
    return connection_model_namespace(provider_id, config, provider_type)


def resolve_catalog_model_id(model_id: str, namespace: str) -> str:
    """Saved choices may already include the exact, case-sensitive Cloud prefix."""
    value = model_id.strip()
    if not value or not namespace or value.startswith(f"{namespace}/"):
        return value
    return f"{namespace}/{value}"


def resolve_runtime_model_id(model_id: str, namespace: str) -> str:
    """Remove one Cloud prefix only. Vendor paths and their case are significant."""
    value = model_id.strip()
    return value.removeprefix(f"{namespace}/") if namespace else value
