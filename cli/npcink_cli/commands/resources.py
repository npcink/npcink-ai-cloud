"""Explicitly granted configuration reads, never operations or live probes."""

from __future__ import annotations

from ..specs import CommandSpec

DOMAIN = "resources"
SUMMARY = "Current configuration (requires resource_read; not proof of dispatch)"
SPECS = tuple(
    CommandSpec(
        name,
        "/internal/admin/v1/cli-resources",
        f"{summary}; requires resource_read",
        fixed_query=(("dataset", name),),
    )
    for name, summary in (
        ("providers", "Connection states, selected models, budget keys and source prices"),
        ("models", "Hosted catalog instances, fresh capability evidence, prices and blocks"),
        ("bindings", "Global embedding and rerank settings vs native contracts; not site grants"),
        ("profiles", "Configured and effective candidate order, blocks and binding revision"),
    )
)
