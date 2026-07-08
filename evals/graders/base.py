"""Shared result type for evals/graders/* (BLUEPRINT.md §6.3).

Graders are code, not prompts: BLUEPRINT.md §6.4 / CLAUDE.md's "graders are
tested code" rule means they return a structured result object instead of
printing, so tests/test_graders.py and evals/run.py's report builder can
assert on / aggregate them directly.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class GraderResult(BaseModel):
    """Outcome of one grader run against one case's DeskNote (BLUEPRINT.md §6.3).

    Attributes:
        name: grader identifier, e.g. "numeric", "trajectory", "provenance".
        passed: overall pass/fail for this grader on this case.
        score: a 0.0-1.0 fraction (checks passed / checks total, or the
            provenance grader's supported-number rate). Defined even when
            there was nothing to check for this case (score=1.0, passed=True).
        details: one human-readable string per individual check or
            violation, for debugging a failure -- branch on `passed`/`score`,
            not on the contents of this list.
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    passed: bool
    score: float = Field(ge=0.0, le=1.0)
    details: list[str] = Field(default_factory=list)
