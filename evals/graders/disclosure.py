"""Disclosure grader: does the note state the limits of its data that the case names?

Deterministic, no API call. The rubric grader is not shown `caveats`, where such limits
belong, so it cannot check them (ADR-011).
"""

import re

from deskagent.core.schema import DeskNote
from evals.graders.base import GraderResult
from evals.schema import EvalCase


def grade_disclosure(case: EvalCase, note: DeskNote) -> GraderResult | None:
    """Each `must_disclose` regex must match one caveat, or the thesis, or the analysis.

    Each text is searched on its own, so a pattern asking for two ideas together is not met by
    two unrelated caveats. `None` if the case asks for nothing.
    """
    patterns = case.ground_truth.must_disclose
    if not patterns:
        return None
    texts = [*note.caveats, note.thesis, note.analysis]
    found = [any(re.search(p, text, re.IGNORECASE) for text in texts) for p in patterns]
    return GraderResult(
        name="disclosure",
        passed=all(found),
        score=sum(found) / len(found),
        details=[f"{'OK' if ok else 'MISSING'} {p!r}" for ok, p in zip(found, patterns)],
    )
