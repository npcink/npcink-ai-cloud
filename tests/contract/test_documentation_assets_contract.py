from __future__ import annotations

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "check_documentation_assets.py"


def _load_script():
    spec = importlib.util.spec_from_file_location("documentation_assets", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_current_documentation_asset_check_passes() -> None:
    module = _load_script()
    errors, warnings = module.scan_links()
    assert errors == []
    assert warnings == []


def test_lifecycle_inventory_reports_missing_status_without_rewriting_history() -> None:
    module = _load_script()
    statuses = module.lifecycle_inventory()
    assert statuses["(missing)"] > 0
    assert sum(statuses.values()) == len(list((ROOT / "docs").rglob("*.md")))


def test_changed_documentation_has_lifecycle_metadata() -> None:
    module = _load_script()
    documents = module.changed_documents()
    if not documents:
        return
    statuses = module.lifecycle_inventory(documents)
    assert statuses["(missing)"] == 0
