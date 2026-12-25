#!/usr/bin/env python3
"""Check current documentation links and report lifecycle metadata coverage.

This is intentionally narrower than ``check_doc_reachability.py``. Reachability
proves that every tracked document is discoverable from the main index; this
check verifies that links used by current documents still resolve and reports
how much of the corpus has an explicit lifecycle status.

Historical records are not rewritten in bulk. Broken links in ``docs/history``
are warnings so old evidence remains visible for repair without blocking
current work. Legacy contract snapshots are intentionally excluded because
their internal links belong to the preserved source snapshot, not this repo's
current documentation graph.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"
STATUS = re.compile(r"^>?\s*(?:status|状态)\s*:\s*([^\n]+)", re.I | re.M)
INLINE_LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)")
REFERENCE_LINK = re.compile(r"^\s*\[[^\]]+\]:\s*(\S+)", re.M)
EXTERNAL_PREFIXES = ("http://", "https://", "mailto:", "thread://", "file:", "#")


def strip_code_fences(text: str) -> str:
    kept: list[str] = []
    fenced = False
    for line in text.splitlines():
        stripped = line.lstrip()
        if stripped.startswith(("```", "~~~")):
            fenced = not fenced
            continue
        if not fenced:
            kept.append(line)
    return "\n".join(kept)


def resolve_target(document: Path, raw_target: str) -> Path | None:
    target = raw_target.strip().strip("<>").split("#", 1)[0]
    if not target or target.startswith(EXTERNAL_PREFIXES) or target.startswith("/"):
        return None
    if not (target.endswith(".md") or target.endswith(".markdown")):
        return None
    candidate = (document.parent / target).resolve()
    if candidate.exists():
        return candidate
    # Links into a sibling checkout are cross-repository references, not
    # broken files in this repository. Keep them visible to humans but do not
    # fail the Cloud documentation gate on their local availability.
    if ROOT not in candidate.parents:
        return None
    root_candidate = (ROOT / target).resolve()
    return root_candidate


def changed_documents(base: str | None = None) -> list[Path]:
    """Return changed or untracked Markdown documents in the current checkout."""
    command = (
        ["git", "diff", "--name-only", f"{base}...HEAD"]
        if base
        else ["git", "diff", "--name-only"]
    )
    paths: set[Path] = set()
    result = subprocess.run(command, cwd=ROOT, check=False, capture_output=True, text=True)
    if result.returncode == 0:
        paths.update(ROOT / line.strip() for line in result.stdout.splitlines() if line.strip())
    result = subprocess.run(
        ["git", "ls-files", "--others", "--exclude-standard", "--", "docs"],
        cwd=ROOT, check=False, capture_output=True, text=True
    )
    if result.returncode == 0:
        paths.update(ROOT / line.strip() for line in result.stdout.splitlines() if line.strip())
    return sorted(
        path for path in paths if path.suffix == ".md" and path.is_file() and DOCS in path.parents
    )


def scan_links(
    documents: list[Path] | None = None,
) -> tuple[list[tuple[Path, str]], list[tuple[Path, str]]]:
    errors: list[tuple[Path, str]] = []
    warnings: list[tuple[Path, str]] = []
    for document in sorted(DOCS.rglob("*.md")) if documents is None else documents:
        body = strip_code_fences(document.read_text(encoding="utf-8", errors="replace"))
        targets = INLINE_LINK.findall(body) + REFERENCE_LINK.findall(body)
        for raw_target in targets:
            resolved = resolve_target(document, raw_target)
            if resolved is None or resolved.exists():
                continue
            relative = document.relative_to(ROOT).as_posix()
            item = (document, raw_target)
            if relative.startswith("docs/legacy-contracts/"):
                continue
            if relative.startswith("docs/history/"):
                warnings.append(item)
            else:
                errors.append(item)
    return errors, warnings


def lifecycle_inventory(documents: list[Path] | None = None) -> Counter[str]:
    statuses: Counter[str] = Counter()
    for document in sorted(DOCS.rglob("*.md")) if documents is None else documents:
        head = "\n".join(document.read_text(encoding="utf-8", errors="replace").splitlines()[:30])
        match = STATUS.search(head)
        if not match:
            statuses["(missing)"] += 1
            continue
        value = match.group(1).strip().lower()
        if value.startswith("current") or value.startswith("active"):
            category = "current"
        elif (
            value.startswith("history")
            or value.startswith("historical")
            or value.startswith("time-bounded")
        ):
            category = "history"
        elif value.startswith("plan"):
            category = "plan"
        elif value.startswith("retired"):
            category = "retired"
        elif value.startswith("superseded"):
            category = "superseded"
        elif value.startswith("draft"):
            category = "draft"
        else:
            category = "other"
        statuses[category] += 1
    return statuses


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--strict-history", action="store_true", help="fail on historical broken links too"
    )
    parser.add_argument(
        "--strict-status", action="store_true", help="fail when any document lacks Status metadata"
    )
    parser.add_argument(
        "--changed-only",
        action="store_true",
        help="check only changed and untracked Markdown documents"
    )
    parser.add_argument(
        "--base", help="Git revision used with --changed-only, for example origin/master"
    )
    args = parser.parse_args()

    documents = changed_documents(args.base) if args.changed_only else None
    if args.changed_only:
        print(f"[info] changed documentation files: {len(documents or [])}")
    errors, warnings = scan_links(documents)
    statuses = lifecycle_inventory(documents)

    for document, target in errors:
        print(
            f"[error] broken current-document link: {document.relative_to(ROOT)} -> {target}",
            file=sys.stderr,
        )
    for document, target in warnings:
        print(
            f"[warning] broken historical-document link: {document.relative_to(ROOT)} -> {target}"
        )

    print(
        "[info] documentation lifecycle statuses: "
        + ", ".join(f"{key}={value}" for key, value in statuses.most_common())
    )
    print(f"[info] broken links: current={len(errors)}, historical={len(warnings)}")

    if args.strict_status and statuses.get("(missing)", 0):
        print("[error] documents are missing lifecycle Status metadata", file=sys.stderr)
        return 1
    if errors or (args.strict_history and warnings):
        return 1
    print("[ok] documentation asset checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
