"""Temporary development CI decision for a completed pip-audit report."""

import json
import os
import sys
from collections.abc import Mapping
from datetime import date, datetime, timezone
from pathlib import Path


def permitted(report: dict, env: Mapping[str, str], today: date) -> bool:
    if not (
        env.get("GITHUB_ACTIONS") == "true"
        and env.get("GITHUB_WORKFLOW") == "Cloud CI"
        and env.get("GITHUB_JOB") == "python-dependency-audit"
        and (
            (
                env.get("GITHUB_EVENT_NAME") == "pull_request"
                and env.get("GITHUB_BASE_REF") == "master"
            )
            or (
                env.get("GITHUB_EVENT_NAME") == "push"
                and env.get("GITHUB_REF") == "refs/heads/master"
            )
        )
        and date(2026, 12, 22) <= today < date(2027, 1, 21)
    ):
        return False
    findings = []
    for package in report["dependencies"]:
        if "skip_reason" in package or not isinstance(package.get("vulns"), list):
            return False
        for vuln in package["vulns"]:
            findings.append((package["name"], package["version"], vuln["id"], vuln["fix_versions"]))
    return findings == [("pillow", "13.0.0", "CVE-2026-137940", [])]


if __name__ == "__main__":
    today = datetime.now(timezone.utc).date()  # noqa: UP017 - standalone system Python 3.9
    if not permitted(json.loads(Path(sys.argv[1]).read_text()), os.environ, today):
        sys.exit(1)
    print(
        "::warning::Pillow 13.0.0 CVE-2026-137940 unresolved; dev exception expires 2027-01-21 UTC"
    )
