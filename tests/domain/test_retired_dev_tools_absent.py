"""Keep the entire retired demo/import tree absent, including namespace packages."""

from __future__ import annotations

import importlib.util
from pathlib import Path


def test_app_dev_package_is_absent() -> None:
    app = Path(__file__).resolve().parents[2] / "app"
    assert not (app / "dev").exists(), "Keep retired demo and import tools out of app/dev"
    assert not (app / "dev.py").exists(), "Do not replace the retired package with a module"
    assert importlib.util.find_spec("app.dev") is None, "Operator tooling lives in app.ops"
