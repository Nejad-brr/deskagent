"""Numeric grader (BLUEPRINT.md §6.3 #1): DeskNote claims vs fixture ground truth.

For each `ground_truth.numeric` entry in an EvalCase: find every
`NumberedClaim` in the note whose `label` matches `label_match` (a regex,
matched case-insensitively). Zero matches is a hard failure ("missing
claim"). More than one match picks the claim whose value is closest to the
expected fixture value -- looser than intended usually means the case's
`label_match` should be tightened, but grading still proceeds rather than
failing outright, since the closest match is the model's best-supported
attempt at answering that check.

Ticket T11 P1 adds a second way to arrive at the graded value:
`expected_delta_of` (see `evals.schema.ExpectedDeltaOf`) computes it as the
difference of two separately-matched claims instead of picking one. The
`expected` fixture side is unaffected by which mode is used.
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


def _find_one(pattern_str: str, claims: list[NumberedClaim]) -> tuple[NumberedClaim | None, str]:
    """Find the single claim matching `pattern_str`; `None` + a note if 0 or >1 matched.

    Unlike the plain `label_match` path (which picks the closest of several matches
    against a known expected value), a delta-mode sub-key has no expected value of its
    own to disambiguate with, so more than one match is reported rather than guessed at.
    """
    pattern = re.compile(pattern_str, re.IGNORECASE)
    matches = [c for c in claims if pattern.search(c.label)]
    if not matches:
        return None, f"{pattern_str!r}: missing claim (no key_numbers label matched)"
    if len(matches) > 1:
        return None, f"{pattern_str!r}: ambiguous, {len(matches)} key_numbers labels matched"
    return matches[0], ""


def _grade_one(
    check: NumericCheck, claims: list[NumberedClaim], fixtures: dict[str, float]
) -> tuple[bool, str]:
    if check.expected.key not in fixtures:
        key_desc = check.label_match if check.label_match is not None else "expected_delta_of"
        return False, (f"{key_desc!r}: fixture key {check.expected.key!r} not found in values.json")
    expected_value = fixtures[check.expected.key]

    if check.expected_delta_of is not None:
        delta = check.expected_delta_of
        minuend, minuend_err = _find_one(delta.minuend_key, claims)
        subtrahend, subtrahend_err = _find_one(delta.subtrahend_key, claims)
        if minuend is None:
            return False, f"expected_delta_of minuend {minuend_err}"
        if subtrahend is None:
            return False, f"expected_delta_of subtrahend {subtrahend_err}"
        if minuend.unit != check.unit or subtrahend.unit != check.unit:
            return False, (
                f"expected_delta_of: minuend {minuend.label!r} has unit={minuend.unit!r}, "
                f"subtrahend {subtrahend.label!r} has unit={subtrahend.unit!r}, "
                f"expected unit={check.unit!r}"
            )
        chosen_value = minuend.value - subtrahend.value
        chosen_desc = (
            f"{minuend.label!r}={minuend.value}{minuend.unit} minus "
            f"{subtrahend.label!r}={subtrahend.value}{subtrahend.unit} = "
            f"{chosen_value:.6g}{check.unit}"
        )
        source_desc = f"expected_delta_of({delta.minuend_key!r}, {delta.subtrahend_key!r})"
    else:
        pattern = re.compile(check.label_match, re.IGNORECASE)
        matches = [c for c in claims if pattern.search(c.label)]
        if not matches:
            return False, f"{check.label_match!r}: missing claim (no key_numbers label matched)"

        chosen = min(matches, key=lambda c: abs(c.value - expected_value))
        multi_note = f" (chosen closest of {len(matches)} matches)" if len(matches) > 1 else ""

        if chosen.unit != check.unit:
            return False, (
                f"{check.label_match!r}: matched claim {chosen.label!r} has "
                f"unit={chosen.unit!r}, expected unit={check.unit!r}{multi_note}"
            )
        chosen_value = chosen.value
        chosen_desc = f"claim {chosen.label!r}={chosen.value}{chosen.unit}{multi_note}"
        source_desc = check.label_match

    tolerance = check.resolved_tolerance_abs()
    diff = abs(chosen_value - expected_value)
    ok = diff <= tolerance
    verdict = "OK" if ok else "FAIL"
    return ok, (
        f"{verdict} {source_desc!r}: {chosen_desc} vs expected {expected_value:.6g}"
        f"{check.unit} (key={check.expected.key}, tolerance={tolerance}, diff={diff:.6g})"
    )
