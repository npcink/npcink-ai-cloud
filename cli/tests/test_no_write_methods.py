from __future__ import annotations

from pathlib import Path

PACKAGE_ROOT = Path(__file__).resolve().parents[1] / "npcink_cli"
FORBIDDEN = ('"POST"', '"PUT"', '"PATCH"', '"DELETE"')


def test_cli_source_contains_no_write_methods() -> None:
    for path in PACKAGE_ROOT.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        for method in FORBIDDEN:
            assert method not in source, f"{path} declares {method}"


def test_transport_hardcodes_get() -> None:
    source = (PACKAGE_ROOT / "http.py").read_text(encoding="utf-8")
    assert 'method="GET"' in source
    assert "self._opener.open(request, timeout=timeout)" in source
