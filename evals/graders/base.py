"""Shared result type for evals/graders/* (BLUEPRINT.md §6.3).

Graders are code, not prompts: BLUEPRINT.md §6.4 / CLAUDE.md's "graders are
tested code" rule means they return a structured result object instead of
printing, so tests/test_graders.py and evals/run.py's report builder can
assert on / aggregate them directly.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator


class GraderResult(BaseModel):
    """Outcome of one grader run against one case's DeskNote (BLUEPRINT.md §6.3).

    Attributes:
        name: grader identifier, e.g. "numeric", "trajectory", "provenance".
        passed: overall pass/fail for this grader on this case. `None` iff
            `error` is set -- the grader itself failed to produce a verdict
            (see `error` below), which is not the same thing as a fail.
        score: a 0.0-1.0 fraction (checks passed / checks total, or the
            provenance grader's supported-number rate). Defined even when
            there was nothing to check for this case (score=1.0, passed=True).
            `None` iff `error` is set.
        details: one human-readable string per individual check or
            violation, for debugging a failure -- branch on `passed`/`score`,
            not on the contents of this list.
        error: set only when the grader itself could not run to completion
            (e.g. an API/timeout failure in `evals/graders/rubric.py`'s
            Batch API call, or a response that couldn't be parsed) --
            distinct from a legitimate low `score`. A grader that fails must
            report `error` with `passed=None, score=None`; it must never
            fall back to `score=0.0`, which would be indistinguishable from
            a real bad grade (the exact false signal this project's
            provenance/numeric graders otherwise work hard to rule out).
    """

    model_config = ConfigDict(extra="forbid")

    name: str
    passed: bool | None = None
    score: float | None = Field(default=None, ge=0.0, le=1.0)
    details: list[str] = Field(default_factory=list)
    error: str | None = None

    @model_validator(mode="after")
    def _error_xor_verdict(self) -> "GraderResult":
        if self.error is not None and (self.passed is not None or self.score is not None):
            raise ValueError("GraderResult.error is set but passed/score is also set")
        if self.error is None and (self.passed is None or self.score is None):
            raise ValueError("GraderResult.passed/score must be set when error is None")
        return self
