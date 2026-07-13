"""Offline check (CLAUDE.md rule 3: no API calls, no network) that every ADR referenced
from README.md / BLUEPRINT.md actually exists under docs/decisions/ (Ticket T16).

Both docs point readers at specific ADR files by path; a renamed or never-written ADR
leaves a dead link a reader only discovers by clicking it. This scans both files for the
`docs/decisions/ADR-NNN...md` pattern and asserts each one resolves, so a future rename
or a promised-but-unwritten ADR fails CI instead of rotting silently.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
ADR_LINK_PATTERN = re.compile(r"docs/decisions/ADR-\d{3}[\w-]*\.md")


def _referenced_adr_paths(text: str) -> set[str]:
    return set(ADR_LINK_PATTERN.findall(text))


def test_every_adr_referenced_from_readme_exists():
    text = (REPO_ROOT / "README.md").read_text()
    referenced = _referenced_adr_paths(text)
    assert referenced, "expected README.md to reference at least one ADR"
    missing = [path for path in referenced if not (REPO_ROOT / path).is_file()]
    assert not missing, f"README.md references missing ADR file(s): {sorted(missing)}"


def test_every_adr_referenced_from_blueprint_exists():
    text = (REPO_ROOT / "BLUEPRINT.md").read_text()
    referenced = _referenced_adr_paths(text)
    assert referenced, "expected BLUEPRINT.md to reference at least one ADR"
    missing = [path for path in referenced if not (REPO_ROOT / path).is_file()]
    assert not missing, f"BLUEPRINT.md references missing ADR file(s): {sorted(missing)}"


def test_every_committed_adr_is_referenced_from_readme_or_blueprint():
    """Catch the opposite drift too: an ADR written but never linked from either doc."""
    committed = {
        f"docs/decisions/{p.name}" for p in (REPO_ROOT / "docs" / "decisions").glob("ADR-*.md")
    }
    referenced = _referenced_adr_paths(
        (REPO_ROOT / "README.md").read_text() + (REPO_ROOT / "BLUEPRINT.md").read_text()
    )
    unreferenced = committed - referenced
    assert not unreferenced, (
        f"ADR file(s) not linked from README.md or BLUEPRINT.md: {sorted(unreferenced)}"
    )
