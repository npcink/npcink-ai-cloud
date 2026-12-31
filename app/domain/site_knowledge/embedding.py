from __future__ import annotations

import hashlib
import math

DETERMINISTIC_EMBEDDING_MODEL = "deterministic-sha256-mvp"
DETERMINISTIC_EMBEDDING_DIMENSIONS = 32


def embed_text_deterministic(
    text: str,
    *,
    dimensions: int = DETERMINISTIC_EMBEDDING_DIMENSIONS,
) -> list[float]:
    normalized = " ".join(str(text or "").lower().split())
    values: list[float] = []
    seed = normalized or "empty"
    counter = 0

    while len(values) < dimensions:
        digest = hashlib.sha256(f"{seed}|{counter}".encode()).digest()
        for byte in digest:
            values.append((byte / 127.5) - 1.0)
            if len(values) >= dimensions:
                break
        counter += 1

    magnitude = math.sqrt(sum(value * value for value in values)) or 1.0
    return [value / magnitude for value in values]
