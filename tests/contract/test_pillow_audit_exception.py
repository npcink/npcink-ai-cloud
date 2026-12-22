from datetime import date

import pytest

from scripts.pillow_audit_exception import permitted

CI = dict(
    GITHUB_ACTIONS="true",
    GITHUB_WORKFLOW="Cloud CI",
    GITHUB_JOB="python-dependency-audit",
    GITHUB_EVENT_NAME="pull_request",
    GITHUB_BASE_REF="master",
)
DAY = date(2026, 12, 22)
FINDING = {"id": "CVE-2026-137940", "fix_versions": []}
PACKAGE = {"name": "pillow", "version": "13.0.0", "vulns": [FINDING]}
REPORT = {"dependencies": [PACKAGE]}


def test_only_master_ci_during_window():
    assert permitted(REPORT, CI, DAY)
    push = dict(CI, GITHUB_EVENT_NAME="push", GITHUB_REF="refs/heads/master")
    assert permitted(REPORT, push, date(2027, 1, 20))
    assert not permitted(REPORT, CI, date(2027, 1, 21))
    assert not permitted(REPORT, {}, DAY)
    assert not permitted(REPORT, dict(CI, GITHUB_BASE_REF="production"), DAY)
    assert not permitted(REPORT, dict(push, GITHUB_REF="refs/heads/production"), DAY)
    assert not permitted(REPORT, dict(CI, GITHUB_WORKFLOW="Release"), DAY)


@pytest.mark.parametrize(
    "packages",
    [
        [],
        [dict(PACKAGE, name="other")],
        [dict(PACKAGE, version="13.0.1")],
        [dict(PACKAGE, vulns=[dict(FINDING, fix_versions=["13.1.0"])])],
        [dict(PACKAGE, vulns=[FINDING, dict(FINDING, id="other")])],
        [PACKAGE, {"skip_reason": "unavailable"}],
        [PACKAGE, dict(PACKAGE, name="other")],
    ],
)
def test_other_reports_block(packages):
    assert not permitted({"dependencies": packages}, CI, DAY)
