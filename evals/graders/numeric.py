"""Numeric grader (BLUEPRINT.md §6.3 #1): DeskNote claims vs fixture ground truth.

For each `ground_truth.numeric` entry in an EvalCase: find every
`NumberedClaim` in the note whose `label` matches `label_match` (a regex,
matched case-insensitively). Zero matches is a hard failure ("missing
claim").

More than one match (Ticket T15 MINOR-5, tightened from the original
closest-match rule): if every matching claim agrees with the fixture value
within `check.resolved_tolerance_abs()` (same unit, small enough diff), they
aren't in conflict, so the check passes. If they *don't* all agree -- e.g. a
false headline claim and a separately correct "twin" claim both matched the
same `label_match` -- silently picking the closest one would let an
incoherent note (wrong number stated, right number buried elsewhere under
the same label) pass. That is now a hard failure: "ambiguous/inconsistent
claims", distinct from "missing claim" and from a single wrong value. A
`label_match` that legitimately matches more than one claim per note should
either be tightened, or the note should restate the same (agreeing) value
under every matching label.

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

    Unlike the plain `label_match` path (which tolerates several matches when they all
    agree with the fixture value -- see `_grade_one`), a delta-mode sub-key has no
    expected value of its own to check agreement against, so more than one match is
    always reported as ambiguous rather than guessed at.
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
    tolerance = check.resolved_tolerance_abs()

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

        if len(matches) > 1:
            agreeing = [
                m
                for m in matches
                if m.unit == check.unit and abs(m.value - expected_value) <= tolerance
            ]
            values_desc = ", ".join(f"{m.label!r}={m.value}{m.unit}" for m in matches)
            if len(agreeing) != len(matches):
                return False, (
                    f"FAIL {check.label_match!r}: ambiguous/inconsistent claims -- "
                    f"{len(matches)} key_numbers labels matched but do not all agree with "
                    f"expected {expected_value:.6g}{check.unit} (tolerance={tolerance}): "
                    f"{values_desc}"
                )
            chosen = matches[0]
            chosen_value = chosen.value
            chosen_desc = (
                f"claim {chosen.label!r}={chosen.value}{chosen.unit} "
                f"({len(matches)} matches, all agreeing: {values_desc})"
            )
            source_desc = check.label_match
        else:
            chosen = matches[0]
            if chosen.unit != check.unit:
                return False, (
                    f"{check.label_match!r}: matched claim {chosen.label!r} has "
                    f"unit={chosen.unit!r}, expected unit={check.unit!r}"
                )
            chosen_value = chosen.value
            chosen_desc = f"claim {chosen.label!r}={chosen.value}{chosen.unit}"
            source_desc = check.label_match

    diff = abs(chosen_value - expected_value)
    ok = diff <= tolerance
    verdict = "OK" if ok else "FAIL"
    return ok, (
        f"{verdict} {source_desc!r}: {chosen_desc} vs expected {expected_value:.6g}"
        f"{check.unit} (key={check.expected.key}, tolerance={tolerance}, diff={diff:.6g})"
    )
