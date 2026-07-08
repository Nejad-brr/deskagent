"""Numeric grader (BLUEPRINT.md §6.3 #1): DeskNote claims vs fixture ground truth.

For each `ground_truth.numeric` entry in an EvalCase: find every
`NumberedClaim` in the note whose `label` matches `label_match` (a regex,
matched case-insensitively). Zero matches is a hard failure ("missing
claim"). More than one match picks the claim whose value is closest to the
expected fixture value -- looser than intended usually means the case's
`label_match` should be tightened, but grading still proceeds rather than
failing outright, since the closest match is the model's best-supported
attempt at answering that check.
"""

from __future__ import annotations

import re

from deskagent.core.schema import NumberedClaim
from evals.graders.base import GraderResult
from evals.schema import EvalCase, NumericCheck


def grade_numeric(
    case: EvalCase, claims: list[NumberedClaim], fixtures: dict[str, float]
) -> GraderResult:
    """Grade every `case.ground_truth.numeric` check against `claims` (`note.key_numbers`)."""
    checks = case.ground_truth.numeric
    if not checks:
        return GraderResult(
            name="numeric", passed=True, score=1.0, details=["no numeric checks for this case"]
        )

    details: list[str] = []
    passed_count = 0
    for check in checks:
        ok, detail = _grade_one(check, claims, fixtures)
        details.append(detail)
        passed_count += ok

    return GraderResult(
        name="numeric",
        passed=passed_count == len(checks),
        score=passed_count / len(checks),
        details=details,
    )


def _grade_one(
    check: NumericCheck, claims: list[NumberedClaim], fixtures: dict[str, float]
) -> tuple[bool, str]:
    if check.expected.key not in fixtures:
        return False, (
            f"{check.label_match!r}: fixture key {check.expected.key!r} not found in values.json"
        )
    expected_value = fixtures[check.expected.key]

    pattern = re.compile(check.label_match, re.IGNORECASE)
    matches = [c for c in claims if pattern.search(c.label)]
    if not matches:
        return False, f"{check.label_match!r}: missing claim (no key_numbers label matched)"

    chosen = min(matches, key=lambda c: abs(c.value - expected_value))
    multi_note = f" (chosen closest of {len(matches)} matches)" if len(matches) > 1 else ""

    if chosen.unit != check.unit:
        return False, (
            f"{check.label_match!r}: matched claim {chosen.label!r} has unit={chosen.unit!r}, "
            f"expected unit={check.unit!r}{multi_note}"
        )

    tolerance = check.resolved_tolerance_abs()
    diff = abs(chosen.value - expected_value)
    ok = diff <= tolerance
    verdict = "OK" if ok else "FAIL"
    return ok, (
        f"{verdict} {check.label_match!r}: claim {chosen.label!r}={chosen.value}{chosen.unit} "
        f"vs expected {expected_value:.6g}{check.unit} (key={check.expected.key}, "
        f"tolerance={tolerance}, diff={diff:.6g}){multi_note}"
    )
