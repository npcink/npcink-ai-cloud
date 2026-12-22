"""Emit the reviewed 119 zero-price fixture from Cloud's offline runtime suite."""

import ast
import hashlib
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[2] / "tests/domain/test_runtime_provider_execution.py"
DIGEST = "f1098d868786b1c5fa08e0bf77158c576fc3e2b1b3a1f09c96ca2be3c888cc02"


def render(source: str) -> str:
    tree = ast.parse(source)
    tree.body = [
        node
        for node in tree.body
        if isinstance(node, (ast.ImportFrom, ast.ClassDef))
        or (
            isinstance(node, ast.FunctionDef)
            and node.name
            in {
                "create_run",
                "execution_service",
                "execute_chain",
            }
        )
    ]
    # Change only the frozen fixture quote, never application defaults or stored prices.
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            for i, key in enumerate(node.keys):
                if isinstance(key, ast.Constant) and key.value in {
                    "price_input",
                    "price_output",
                    "price_cache_read",
                    "price_cache_write",
                }:
                    node.values[i] = ast.Constant(value=0)
    result = ast.unparse(tree) + "\n"
    if hashlib.sha256(result.encode()).hexdigest() != DIGEST:
        raise ValueError("119 fixture changed; review the helpers and zero quote before use")
    return result


if __name__ == "__main__":
    print(render(SOURCE.read_text(encoding="utf-8")), end="")
