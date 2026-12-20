"""Review tripwire, never an authorization source."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DOC = ROOT / "docs/engineering/admin-cli-read-coverage-v1.md"


def proxy_reads() -> list[str]:
    rules = (ROOT / "frontend/src/app/api/admin/[...path]/route.ts").read_text()
    rules = rules.split("const ADMIN_ROUTE_RULES:", 1)[1].split("];", 1)[0]
    result = []
    for block in rules.split("methods:")[1:]:
        if "'GET'" not in block.split("]", 1)[0]:
            continue
        pattern = block.split("pattern: /", 1)[1].split("/,", 1)[0].replace(r"\/", "/")
        namespace = block.split("namespace: '", 1)[1].split("'", 1)[0]
        capability = re.search(r"requiredCapability: '([^']+)'", block)
        result.append(f"{namespace} {capability[1] if capability else 'platform_admin'} {pattern}")
    return sorted(result)


def test_admin_pages_and_read_rules_require_cli_review() -> None:
    admin = ROOT / "frontend/src/app/admin"
    doc = DOC.read_text()
    pages = {p.parent.relative_to(admin).as_posix() for p in admin.rglob("page.tsx")}
    reviewed = re.findall(r"^\| `([^`]+)` \| .+? \| (?:已接|部分|隔离|排除) \| .+? \|$", doc, re.M)
    assert sorted(pages) == sorted(reviewed)
    assert proxy_reads() == doc.split("```text\n", 1)[1].split("```", 1)[0].splitlines()
