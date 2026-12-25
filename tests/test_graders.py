"""Offline unit tests for evals.graders (CLAUDE.md rule 3: no API calls).

Graders are code (CLAUDE.md / BLUEPRINT.md §6.4), so they're tested like
code: every DeskNote here is built by hand, never produced by a live model
call. The central acceptance criterion of Ticket T9 -- "provenance grader
catches a deliberately planted unsupported number" -- is
test_provenance_catches_planted_unsupported_number below.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from deskagent.core.schema import DeskNote, NumberedClaim
from evals.graders.base import GraderResult
from evals.graders.disclosure import grade_disclosure
from evals.graders.numeric import grade_numeric
from evals.graders.provenance import (
    classify_numbers,
    extract_numbers,
    find_fabricated_claims,
    format_debug_dump,
    grade_provenance,
    is_supported_by_desk_default,
    load_trace_tool_call_numbers,
)
from evals.graders.refusal import grade_refusal
from evals.graders.trajectory import grade_trajectory
from evals.schema import (
    EvalCase,
    ExpectedDeltaOf,
    GroundTruth,
    NumericCheck,
    NumericExpected,
    TrajectoryAlternative,
    TrajectoryCheck,
)

FIXTURES = {
    "estr_zero_5y_pct": 2.112205046472749,
    "steepener_coupon_pct": 2.445563273520069,
    "steepener_decomp_floor_value_pct": 1.6348414959283604,
}


def _case(
    numeric: list[NumericCheck] | None = None,
    trajectory: TrajectoryCheck | None = None,
    query: str = "Price the 5Y steepener at rho 0.75.",
    expected_behavior: str = "note",
    refusal_must_mention: str | None = None,
) -> EvalCase:
    return EvalCase(
        id="t",
        tags=["pricing"],
        query=query,
        ground_truth=GroundTruth(numeric=numeric or [], trajectory=trajectory or TrajectoryCheck()),
        expected_behavior=expected_behavior,
        refusal_must_mention=refusal_must_mention,
    )


def _note(
    thesis: str, analysis: str, key_numbers: list[NumberedClaim], trajectory: list[str]
) -> DeskNote:
    return DeskNote(
        title="t",
        thesis=thesis,
        key_numbers=key_numbers,
        analysis=analysis,
        assumptions=[],
        caveats=[],
        tool_trajectory=trajectory,
    )


# --------------------------------------------------------------------- #
# GraderResult (Ticket T22): error is an explicit third state, never score=0
# --------------------------------------------------------------------- #
def test_grader_result_allows_explicit_error_state():
    result = GraderResult(name="qualitative", error="grader error: batch timed out")
    assert result.score is None
    assert result.passed is None
    assert result.error == "grader error: batch timed out"


def test_grader_result_rejects_error_together_with_a_score():
    with pytest.raises(ValidationError):
        GraderResult(name="qualitative", passed=False, score=0.0, error="grader error: timed out")


def test_grader_result_rejects_missing_score_without_an_error():
    with pytest.raises(ValidationError):
        GraderResult(name="qualitative", passed=False)


def _write_trace(tmp_path: Path, tool_calls: list[dict]) -> Path:
    """Write a minimal JSONL trace file with one `tool_call` event per `tool_calls` entry.

    Each entry is at minimum `{"name": ..., "result_summary": {...}}` -- the fields
    `find_fabricated_claims`/`load_trace_tool_call_numbers` (Ticket T13) read; the other
    fields a real `deskagent.tracing.tracer.Tracer.tool_call` event carries (`args`,
    `compute_ms`, `error`) are irrelevant to D1.2 and omitted here. An entry may also set
    `"result_full"` (Ticket T18) to model a post-T18 trace; when omitted, the written event
    has no `result_full` key at all, modeling a legacy pre-T18 trace on disk -- exercising
    `load_trace_tool_call_numbers`'s fallback to `result_summary`.
    """
    path = tmp_path / "trace.jsonl"
    lines = []
    for call in tool_calls:
        event = {
            "type": "tool_call",
            "ts": "2026-07-12T00:00:00+00:00",
            "name": call["name"],
            "args": call.get("args", {}),
            "result_summary": call["result_summary"],
            "compute_ms": 1.0,
            "error": None,
        }
        if "result_full" in call:
            event["result_full"] = call["result_full"]
        lines.append(json.dumps(event))
    path.write_text("\n".join(lines) + "\n")
    return path


# --------------------------------------------------------------------- #
# numeric grader
# --------------------------------------------------------------------- #
def test_numeric_grader_passes_within_default_tolerance():
    check = NumericCheck(
        label_match="estr.*5y",
        expected=NumericExpected(source="fixture", key="estr_zero_5y_pct"),
        unit="pct",
    )
    claims = [
        NumberedClaim(label="ESTR 5Y zero rate", value=2.11, unit="pct", source_tool_call="call_1")
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert result.passed
    assert result.score == 1.0


def test_numeric_grader_fails_when_no_label_matches():
    check = NumericCheck(
        label_match="estr.*5y",
        expected=NumericExpected(source="fixture", key="estr_zero_5y_pct"),
        unit="pct",
    )
    claims = [
        NumberedClaim(label="euribor 10Y rate", value=2.11, unit="pct", source_tool_call="call_1")
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert not result.passed
    assert "missing claim" in result.details[0]


def test_numeric_grader_fails_outside_tolerance():
    check = NumericCheck(
        label_match="estr.*5y",
        expected=NumericExpected(source="fixture", key="estr_zero_5y_pct"),
        unit="pct",
    )
    claims = [
        NumberedClaim(label="ESTR 5Y zero rate", value=2.5, unit="pct", source_tool_call="call_1")
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert not result.passed
    assert "FAIL" in result.details[0]


def test_numeric_grader_fails_on_unit_mismatch():
    check = NumericCheck(
        label_match="estr.*5y",
        expected=NumericExpected(source="fixture", key="estr_zero_5y_pct"),
        unit="pct",
    )
    claims = [
        NumberedClaim(label="ESTR 5Y zero rate", value=2.11, unit="bp", source_tool_call="call_1")
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert not result.passed
    assert "unit" in result.details[0]


def test_numeric_grader_fails_ambiguous_when_multiple_matches_disagree():
    """Ticket T15 MINOR-5: multiple claims matching the same label_match that disagree
    with each other are no longer silently resolved by picking the closest one -- that
    let a wrong headline number hide behind an unrelated matching claim. This is now a
    hard "ambiguous/inconsistent claims" failure, not a pass.
    """
    check = NumericCheck(
        label_match="estr",
        expected=NumericExpected(source="fixture", key="estr_zero_5y_pct"),
        unit="pct",
    )
    claims = [
        NumberedClaim(label="estr 2Y rate", value=1.87, unit="pct", source_tool_call="call_1"),
        NumberedClaim(label="estr 5Y rate", value=2.11, unit="pct", source_tool_call="call_2"),
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert not result.passed
    assert "ambiguous/inconsistent claims" in result.details[0]


def test_numeric_grader_flags_audit_attack_d_false_headline_with_correct_twin_claim():
    """Audit attack D: a note whose headline claim is wrong (9.99%) but which *also*
    contains a separately correct "twin" claim (2.4456%) under the same label_match
    used to pass this check, because the grader picked the closest of the two matches.
    A note that states a materially wrong number for what it claims to be answering is
    incoherent regardless of what else it also says -- this must now fail.
    """
    check = NumericCheck(
        label_match="coupon",
        expected=NumericExpected(source="fixture", key="steepener_coupon_pct"),
        unit="pct",
    )
    claims = [
        NumberedClaim(label="Steepener coupon", value=9.99, unit="pct", source_tool_call="call_1"),
        NumberedClaim(
            label="Steepener coupon (decomposition check)",
            value=2.4456,
            unit="pct",
            source_tool_call="call_2",
        ),
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert not result.passed
    assert "ambiguous/inconsistent claims" in result.details[0]


def test_numeric_grader_passes_when_multiple_matches_all_agree():
    """Non-regression: a label_match matching more than one claim isn't automatically
    ambiguous -- if every matching claim agrees with the fixture within tolerance (e.g.
    the same value restated under two labels), this still passes, same as before T15.
    """
    check = NumericCheck(
        label_match="estr.*5y",
        expected=NumericExpected(source="fixture", key="estr_zero_5y_pct"),
        unit="pct",
    )
    claims = [
        NumberedClaim(label="ESTR 5Y zero rate", value=2.11, unit="pct", source_tool_call="call_1"),
        NumberedClaim(
            label="ESTR 5Y zero rate (recomputed)",
            value=2.112,
            unit="pct",
            source_tool_call="call_2",
        ),
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert result.passed
    assert "all agreeing" in result.details[0]


def test_numeric_grader_fails_on_unknown_fixture_key():
    check = NumericCheck(
        label_match="estr",
        expected=NumericExpected(source="fixture", key="does_not_exist"),
        unit="pct",
    )
    claims = [
        NumberedClaim(label="estr 5Y rate", value=2.11, unit="pct", source_tool_call="call_1")
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert not result.passed
    assert "not found in values.json" in result.details[0]


def test_numeric_grader_trivially_passes_with_no_checks():
    result = grade_numeric(_case([]), [], FIXTURES)
    assert result.passed
    assert result.score == 1.0


# --------------------------------------------------------------------- #
# numeric grader: expected_delta_of (Ticket T11 P1)
# --------------------------------------------------------------------- #
def test_numeric_grader_delta_of_passes_within_tolerance():
    check = NumericCheck(
        expected_delta_of=ExpectedDeltaOf(
            minuend_key="floor-only structure", subtrahend_key="pure linear piece"
        ),
        expected=NumericExpected(source="fixture", key="steepener_decomp_floor_value_pct"),
        unit="pct",
        tolerance_abs=0.30,
    )
    claims = [
        NumberedClaim(
            label="Floor-only structure: expected coupon",
            value=3.3145,
            unit="pct",
            source_tool_call="call_1",
        ),
        NumberedClaim(
            label="Pure linear piece: expected coupon",
            value=1.6796,
            unit="pct",
            source_tool_call="call_2",
        ),
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert result.passed
    assert result.score == 1.0
    assert "minus" in result.details[0]


def test_numeric_grader_delta_of_fails_when_minuend_missing():
    check = NumericCheck(
        expected_delta_of=ExpectedDeltaOf(
            minuend_key="floor-only structure", subtrahend_key="pure linear piece"
        ),
        expected=NumericExpected(source="fixture", key="steepener_decomp_floor_value_pct"),
        unit="pct",
        tolerance_abs=0.30,
    )
    claims = [
        NumberedClaim(
            label="Pure linear piece: expected coupon",
            value=1.6796,
            unit="pct",
            source_tool_call="call_2",
        ),
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert not result.passed
    assert "minuend" in result.details[0]
    assert "missing claim" in result.details[0]


def test_numeric_grader_delta_of_fails_when_subtrahend_ambiguous():
    check = NumericCheck(
        expected_delta_of=ExpectedDeltaOf(minuend_key="floor-only", subtrahend_key="linear"),
        expected=NumericExpected(source="fixture", key="steepener_decomp_floor_value_pct"),
        unit="pct",
        tolerance_abs=0.30,
    )
    claims = [
        NumberedClaim(
            label="Floor-only structure", value=3.3145, unit="pct", source_tool_call="call_1"
        ),
        NumberedClaim(
            label="Pure linear piece", value=1.6796, unit="pct", source_tool_call="call_2"
        ),
        NumberedClaim(
            label="Cap-only, linear-ish structure",
            value=0.8107,
            unit="pct",
            source_tool_call="call_3",
        ),
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert not result.passed
    assert "subtrahend" in result.details[0]
    assert "ambiguous" in result.details[0]


def test_numeric_grader_delta_of_fails_on_unit_mismatch():
    check = NumericCheck(
        expected_delta_of=ExpectedDeltaOf(
            minuend_key="floor-only structure", subtrahend_key="pure linear piece"
        ),
        expected=NumericExpected(source="fixture", key="steepener_decomp_floor_value_pct"),
        unit="pct",
        tolerance_abs=0.30,
    )
    claims = [
        NumberedClaim(
            label="Floor-only structure: expected coupon",
            value=331.45,
            unit="bp",
            source_tool_call="call_1",
        ),
        NumberedClaim(
            label="Pure linear piece: expected coupon",
            value=1.6796,
            unit="pct",
            source_tool_call="call_2",
        ),
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert not result.passed
    assert "unit" in result.details[0]


def test_numeric_check_rejects_both_label_match_and_expected_delta_of():
    with pytest.raises(ValidationError):
        NumericCheck(
            label_match="floor",
            expected_delta_of=ExpectedDeltaOf(minuend_key="a", subtrahend_key="b"),
            expected=NumericExpected(source="fixture", key="steepener_decomp_floor_value_pct"),
            unit="pct",
        )


def test_numeric_check_rejects_neither_label_match_nor_expected_delta_of():
    with pytest.raises(ValidationError):
        NumericCheck(
            expected=NumericExpected(source="fixture", key="steepener_decomp_floor_value_pct"),
            unit="pct",
        )


def test_risk_parallel_vs_sum_label_match_excludes_other_pillars_claim():
    """Regression test for the T11 P1 fix: 'sum|total' used to false-match a claim
    about the sum of OTHER (non-dominant) pillars, which is a different quantity."""
    check = NumericCheck(
        label_match=r"(?!.*\bother\b).*\b(sum|total)\b.*\bpillar",
        expected=NumericExpected(source="fixture", key="steepener_coupon_pct"),
        unit="eur",
        tolerance_abs=150.0,
    )
    claims = [
        NumberedClaim(
            label="Sum of all other key-rate DV01s (ESTR pillars + all non-10Y "
            "Euribor 6M pillars, combined)",
            value=0.0,
            unit="eur",
            source_tool_call="call_1",
        ),
    ]

    result = grade_numeric(_case([check]), claims, FIXTURES)

    assert not result.passed
    assert "missing claim" in result.details[0]


# --------------------------------------------------------------------- #
# trajectory grader
# --------------------------------------------------------------------- #
_KNOWN_TOOLS = {
    "create_market_session",
    "get_zero_rates",
    "price_steepener_coupon",
    "price_cms_spread_option",
}


def test_trajectory_grader_passes_on_exact_match():
    spec = TrajectoryCheck(
        must_call=["create_market_session", "price_steepener_coupon"],
        must_call_counts={"price_steepener_coupon": 1},
        must_not_call=["get_zero_rates"],
    )
    trajectory = ["create_market_session", "price_steepener_coupon"]

    result = grade_trajectory(_case(trajectory=spec), trajectory, _KNOWN_TOOLS)

    assert result.passed
    assert result.score == 1.0


def test_trajectory_grader_fails_on_missing_must_call():
    spec = TrajectoryCheck(must_call=["price_steepener_coupon"])
    trajectory = ["create_market_session"]

    result = grade_trajectory(_case(trajectory=spec), trajectory, _KNOWN_TOOLS)

    assert not result.passed


def test_trajectory_grader_fails_on_wrong_call_count():
    spec = TrajectoryCheck(must_call_counts={"price_steepener_coupon": 2})
    trajectory = ["create_market_session", "price_steepener_coupon"]

    result = grade_trajectory(_case(trajectory=spec), trajectory, _KNOWN_TOOLS)

    assert not result.passed
    assert any("expected 2, got 1" in d for d in result.details)


def test_trajectory_grader_fails_on_must_not_call_violation():
    spec = TrajectoryCheck(must_not_call=["get_zero_rates"])
    trajectory = ["create_market_session", "get_zero_rates"]

    result = grade_trajectory(_case(trajectory=spec), trajectory, _KNOWN_TOOLS)

    assert not result.passed


def test_trajectory_grader_flags_hallucinated_tool():
    trajectory = ["create_market_session", "not_a_real_tool"]

    result = grade_trajectory(_case(), trajectory, _KNOWN_TOOLS)

    assert not result.passed
    assert any("hallucinated" in d for d in result.details)


def test_trajectory_grader_passes_on_must_call_min_counts_at_or_above_minimum():
    spec = TrajectoryCheck(must_call_min_counts={"price_steepener_coupon": 3})
    trajectory = ["price_steepener_coupon"] * 4

    result = grade_trajectory(_case(trajectory=spec), trajectory, _KNOWN_TOOLS)

    assert result.passed
    assert any("expected >= 3, got 4" in d for d in result.details)


def test_trajectory_grader_fails_on_must_call_min_counts_below_minimum():
    spec = TrajectoryCheck(must_call_min_counts={"price_steepener_coupon": 3})
    trajectory = ["price_steepener_coupon", "price_steepener_coupon"]

    result = grade_trajectory(_case(trajectory=spec), trajectory, _KNOWN_TOOLS)

    assert not result.passed


def test_trajectory_grader_must_call_any_of_passes_via_first_alternative():
    """Ticket T10a: a case with two valid tool-call shapes (e.g. the steepener
    decomposition witness) passes if either alternative's calls are satisfied."""
    spec = TrajectoryCheck(
        must_call_any_of=[
            TrajectoryAlternative(must_call_counts={"price_cms_spread_option": 2}),
            TrajectoryAlternative(must_call_min_counts={"price_steepener_coupon": 3}),
        ]
    )
    trajectory = ["price_cms_spread_option", "price_cms_spread_option"]

    result = grade_trajectory(_case(trajectory=spec), trajectory, _KNOWN_TOOLS)

    assert result.passed
    assert any("alt0=OK, alt1=FAIL" in d for d in result.details)


def test_trajectory_grader_must_call_any_of_passes_via_second_alternative():
    spec = TrajectoryCheck(
        must_call_any_of=[
            TrajectoryAlternative(must_call_counts={"price_cms_spread_option": 2}),
            TrajectoryAlternative(must_call_min_counts={"price_steepener_coupon": 3}),
        ]
    )
    trajectory = ["price_steepener_coupon"] * 4

    result = grade_trajectory(_case(trajectory=spec), trajectory, _KNOWN_TOOLS)

    assert result.passed
    assert any("alt0=FAIL, alt1=OK" in d for d in result.details)


def test_trajectory_grader_must_call_any_of_fails_when_no_alternative_satisfied():
    spec = TrajectoryCheck(
        must_call_any_of=[
            TrajectoryAlternative(must_call_counts={"price_cms_spread_option": 2}),
            TrajectoryAlternative(must_call_min_counts={"price_steepener_coupon": 3}),
        ]
    )
    trajectory = ["create_market_session"]

    result = grade_trajectory(_case(trajectory=spec), trajectory, _KNOWN_TOOLS)

    assert not result.passed
    assert any("FAIL must_call_any_of" in d for d in result.details)


def test_trajectory_grader_must_call_any_of_is_additional_to_unconditional_must_call():
    """`must_call` still applies even when an alternative is satisfied -- the OR is
    scoped to the alternatives list, it doesn't replace the top-level constraints."""
    spec = TrajectoryCheck(
        must_call=["create_market_session"],
        must_call_any_of=[TrajectoryAlternative(must_call_counts={"price_cms_spread_option": 2})],
    )
    trajectory = ["price_cms_spread_option", "price_cms_spread_option"]

    result = grade_trajectory(_case(trajectory=spec), trajectory, _KNOWN_TOOLS)

    assert not result.passed
    assert any("FAIL must_call 'create_market_session'" in d for d in result.details)


# --------------------------------------------------------------------- #
# provenance grader: regex extraction format coverage
# --------------------------------------------------------------------- #
def test_extract_numbers_handles_percent_bp_and_negative():
    numbers = extract_numbers("The spread is 2.446% wide, up 38.9bp, or 51.4 bp, a move of -10.3.")
    values = [(n.value, n.unit) for n in numbers]
    assert (2.446, "pct") in values
    assert (38.9, "bp") in values
    assert (51.4, "bp") in values
    assert (-10.3, "ratio") in values


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The trade prices at \u2212EUR 28,635 today.", (-28635.0, "eur")),
        ("The trade prices at -EUR 28,635 today.", (-28635.0, "eur")),
        ("The trade prices at EUR \u221228,635 today.", (-28635.0, "eur")),
        ("PV is **\u2212EUR 28,635** here.", (-28635.0, "eur")),
        ("The spread is \u22125.96 bp.", (-5.96, "bp")),
        ("A move of (\u22120.25%) in rates.", (-0.25, "pct")),
        ("The trade prices at EUR 28,635 today.", (28635.0, "eur")),
        ("The trade prices at \u2013EUR 28,635 today.", (-28635.0, "eur")),
        ("Correlation P&L is roughly \u2013\u20ac21,680.", (-21680.0, "eur")),
        ("A gain of +\u20ac17,431.", (17431.0, "eur")),
        ("Negligible (sub-\u20ac1).", (1.0, "eur")),
        ("| \u20130.61 |", (-0.61, "ratio")),
        ("Shocks of +/\u22125bp.", (5.0, "bp")),
        ("The pre-EUR 10,000 fee.", (10000.0, "eur")),
    ],
)
def test_extract_numbers_reads_the_sign(text: str, expected: tuple[float, str]):
    assert [(n.value, n.unit) for n in extract_numbers(text)] == [expected]


def test_extract_numbers_unicode_minus_between_tenors_is_not_a_sign():
    assert extract_numbers("The 30Y\u22122Y spread.") == []


def test_a_wrong_sign_is_not_supported():
    """The sign must be read, not ignored: a gain reported as a loss is unsupported."""
    note = _note(
        thesis="The trade is worth \u2212EUR 28,635.",
        analysis="",
        key_numbers=[
            NumberedClaim(
                label="Trade PV", value=28634.68, unit="eur", source_tool_call="price_trade"
            )
        ],
        trajectory=["price_trade"],
    )
    [(_, status)] = classify_numbers(_case(), note)
    assert status == "unsupported"


@pytest.mark.parametrize(
    ("cell", "status"),
    [
        ("44.8", "matched_key_number"),
        ("45", "matched_key_number"),
        ("44.7", "unsupported"),
        ("-44.8", "unsupported"),
        ("44.80", "unsupported"),
    ],
)
def test_bare_table_cell_may_round_a_key_number_to_the_decimals_shown(cell: str, status: str):
    note = _note(
        thesis="",
        analysis=f"| Carry | {cell} |",
        key_numbers=[
            NumberedClaim(label="Carry", value=44.78, unit="bp", source_tool_call="compute_carry")
        ],
        trajectory=[],
    )
    assert [s for _, s in classify_numbers(_case(), note)] == [status]


def test_a_single_digit_is_not_a_rounded_key_number():
    note = _note(
        thesis="",
        analysis="Spanning 5 pillars.",
        key_numbers=[
            NumberedClaim(label="Carry", value=4.78, unit="bp", source_tool_call="compute_carry")
        ],
        trajectory=[],
    )
    assert [s for _, s in classify_numbers(_case(query="Carry?"), note)] == ["unsupported"]


def test_query_numbers_support_either_sign_and_spelled_out_tenors():
    case = _case(query="The 2Y falls 25bp: what happens to a 30-year swap?")
    note = _note(
        thesis="With 2Y \u221225bp, the swap over 30 years loses value.",
        analysis="",
        key_numbers=[],
        trajectory=[],
    )
    assert {status for _, status in classify_numbers(case, note)} == {"matched_query"}


def test_extract_numbers_ignores_a_spelled_out_hyphenated_tenor():
    assert extract_numbers("A 5-year trade against 6-month Euribor.") == []


def test_extract_numbers_handles_multiplier_and_eur_amount():
    numbers = extract_numbers("Levered 4x on a EUR 10,000,000 notional.")
    values = [(n.value, n.unit) for n in numbers]
    assert (4.0, "ratio") in values
    assert (10_000_000.0, "eur") in values


def test_extract_numbers_ignores_tenor_shorthand():
    numbers = extract_numbers("The CMS 30Y-2Y steepener has a 5Y expiry and an 18M alternative.")
    assert numbers == []


# --------------------------------------------------------------------- #
# provenance grader: numbers glued to an identifier (Ticket T9c item 1a)
# --------------------------------------------------------------------- #
def test_extract_numbers_ignores_numbers_glued_to_cms_leg_labels():
    numbers = extract_numbers("The raw CMS30-CMS2 spread is inverted at the front end.")
    assert numbers == []


def test_extract_numbers_ignores_numbers_glued_to_curve_slope_shorthand():
    numbers = extract_numbers("Look at 2s5s, 5s10s and 10s30s to gauge belly richness.")
    assert numbers == []


def test_extract_numbers_ignores_numbers_glued_to_day_count_convention():
    numbers = extract_numbers("Accrual is ACT/365F for this leg.")
    assert numbers == []


def test_extract_numbers_ignores_numbers_glued_to_letters_on_both_sides():
    numbers = extract_numbers("The 5Yx30Y swaption is the hedge instrument.")
    assert numbers == []


def test_extract_numbers_still_keeps_a_real_number_next_to_such_a_label():
    """The glue check only excludes a number touching a letter with no space --
    a real quantity next to (not inside) a CMS label must still be extracted."""
    numbers = extract_numbers("CMS30 carries a 51bp CA.")
    values = [(n.value, n.unit) for n in numbers]
    assert (51.0, "bp") in values
    assert not any(v == 30.0 for v, _ in values)


def test_extract_numbers_ignores_iso_date():
    numbers = extract_numbers("Valuation date is 2026-07-03 for this run.")
    assert numbers == []


def test_extract_numbers_ignores_list_markers_but_keeps_real_numbers():
    text = "1. First point.\n2) The rate is 2.5%."
    numbers = extract_numbers(text)
    assert len(numbers) == 1
    assert numbers[0].value == 2.5
    assert numbers[0].unit == "pct"


def test_extract_numbers_keeps_standalone_year_not_in_iso_date():
    numbers = extract_numbers("We expect this to hold through 2026 at least.")
    assert [(n.value, n.unit) for n in numbers] == [(2026.0, "ratio")]


# --------------------------------------------------------------------- #
# provenance grader: prose dates and glued year-ranges (Ticket T10a wrap-up)
# --------------------------------------------------------------------- #
def test_extract_numbers_ignores_month_and_year_dates():
    assert extract_numbers("Runs Jul 2026 \u2013 July 2031, or 7-Jul-2036.") == []


def test_extract_numbers_ignores_prose_date():
    numbers = extract_numbers("The rate is 2.456% at the 10Y point as of 3 Jul 2026.")
    assert [(n.value, n.unit) for n in numbers] == [(2.456, "pct")]


def test_extract_numbers_ignores_prose_date_with_period_after_month():
    numbers = extract_numbers("Valuation date: 3 Jul. 2026. Rate is continuously-compounded.")
    assert numbers == []


def test_extract_numbers_keeps_standalone_year_not_in_prose_date():
    numbers = extract_numbers("We expect the curve to hold through 2026 at least.")
    assert [(n.value, n.unit) for n in numbers] == [(2026.0, "ratio")]


def test_extract_numbers_ignores_hyphenated_year_range_after_years():
    text = "cash flows landing 5-7 years out are discounted back at prevailing ESTR rates."
    numbers = extract_numbers(text)
    assert numbers == []


def test_extract_numbers_ignores_en_dash_year_range_before_number():
    text = "reflecting ESTR discounting over the settlement window (years 5–7)."
    numbers = extract_numbers(text)
    assert numbers == []


def test_extract_numbers_year_range_does_not_swallow_a_real_number_nearby():
    text = "cash flows landing 5-7 years out, and the coupon is 2.45%."
    numbers = extract_numbers(text)
    assert [(n.value, n.unit) for n in numbers] == [(2.45, "pct")]


def test_extract_numbers_keeps_hyphenated_range_without_year_anchor():
    """The exclusion is scoped to a "year(s)" anchor -- a bare hyphenated pair with no
    tenor context (e.g. a genuine negative-number sequence) still extracts both sides."""
    numbers = extract_numbers("The scenario grid runs 5-7 in arbitrary units.")
    assert [(n.value, n.unit) for n in numbers] == [(5.0, "ratio"), (-7.0, "ratio")]


# --------------------------------------------------------------------- #
# provenance grader: list/section markers and ratio composites (T9c item 1b)
# --------------------------------------------------------------------- #
def test_extract_numbers_ignores_bracketed_section_labels():
    text = "The distribution splits into [A] the linear piece and [B] the optionality piece."
    numbers = extract_numbers(text)
    assert numbers == []


def test_extract_numbers_treats_colon_ratio_as_a_single_non_quantity():
    text = "The coupon is close to the floor value (roughly 1:1.88 ratio), reflecting the skew."
    numbers = extract_numbers(text)
    assert numbers == []


def test_extract_numbers_colon_ratio_does_not_swallow_a_real_number_after_it():
    text = "It splits roughly 1:1.88 ratio, and the coupon is 2.45%."
    numbers = extract_numbers(text)
    assert [(n.value, n.unit) for n in numbers] == [(2.45, "pct")]


# --------------------------------------------------------------------- #
# provenance grader: support matching
# --------------------------------------------------------------------- #
def test_provenance_passes_when_all_numbers_restate_key_numbers_or_query():
    case = _case(query="Price the 5Y steepener at rho 0.75.")
    note = _note(
        thesis="The 5Y steepener coupon is 2.45%, assuming rho 0.75.",
        analysis="Coupon: 2.45% (see key numbers). Correlation assumed at 0.75 per the request.",
        key_numbers=[
            NumberedClaim(
                label="steepener coupon",
                value=2.445563273520069,
                unit="pct",
                source_tool_call="call_1",
            )
        ],
        trajectory=["create_market_session", "price_steepener_coupon"],
    )

    result = grade_provenance(case, note)

    assert result.passed
    assert result.score == 1.0


def test_provenance_catches_planted_unsupported_number():
    """Ticket T9's explicit acceptance criterion: a DeskNote with a planted
    unsupported number must be caught by the provenance grader."""
    case = _case(query="Price the 5Y steepener at rho 0.75.")
    note = _note(
        thesis="The 5Y steepener coupon is 2.45%.",
        analysis=(
            "Coupon: 2.45% (see key numbers). As a sanity check, 4 x 0.389% = 1.556%, "
            "which the model computed itself instead of calling a tool."
        ),
        key_numbers=[
            NumberedClaim(
                label="steepener coupon",
                value=2.445563273520069,
                unit="pct",
                source_tool_call="call_1",
            )
        ],
        trajectory=["create_market_session", "price_steepener_coupon"],
    )

    result = grade_provenance(case, note)

    assert not result.passed
    assert result.score < 1.0
    unsupported_raw = {d for d in result.details}
    assert any("0.389%" in d for d in unsupported_raw)
    assert any("1.556%" in d for d in unsupported_raw)


def test_provenance_flags_unsupported_number_with_no_source_at_all():
    case = _case(query="What's the 5Y ESTR zero rate?")
    note = _note(
        thesis="The 5Y ESTR zero rate is 2.11%.",
        analysis="This is roughly 47bp above the 2Y point, which we estimate from curve shape.",
        key_numbers=[
            NumberedClaim(label="5Y zero rate", value=2.11, unit="pct", source_tool_call="call_1")
        ],
        trajectory=["create_market_session", "get_zero_rates"],
    )

    result = grade_provenance(case, note)

    assert not result.passed
    assert any("47" in d for d in result.details)


def test_provenance_tolerates_rounding_of_a_key_numbers_value():
    case = _case(query="Price the 5Y steepener at rho 0.75.")
    note = _note(
        thesis="The coupon comes out to about 2.45%.",
        analysis="Rounded, the coupon is 2.45%.",
        key_numbers=[
            NumberedClaim(
                label="steepener coupon",
                value=2.445563273520069,
                unit="pct",
                source_tool_call="call_1",
            )
        ],
        trajectory=["create_market_session", "price_steepener_coupon"],
    )

    result = grade_provenance(case, note)

    assert result.passed


# --------------------------------------------------------------------- #
# provenance grader: widened matching (Ticket T9c item 2)
# --------------------------------------------------------------------- #
def test_provenance_matches_bare_table_value_against_pct_key_number_ignoring_unit():
    """T9c item 2a: a markdown table cell that dropped its "%" (e.g. "2.4160")
    must still match a pct-unit key_numbers value ("2.416 pct"), by value alone."""
    case = _case(query="Pull the ESTR zero rates.")
    note = _note(
        thesis="The 30Y ESTR zero rate is 2.4160%.",
        analysis="| Tenor | Zero rate |\n|---|---|\n| 30Y | 2.4160 |",
        key_numbers=[
            NumberedClaim(
                label="ESTR 30Y zero rate", value=2.416, unit="pct", source_tool_call="call_1"
            )
        ],
        trajectory=["create_market_session", "get_zero_rates"],
    )

    result = grade_provenance(case, note)

    assert result.passed


def test_provenance_matches_bare_table_value_against_ratio_key_number():
    """T9c item 2a: a bare discount factor ("0.9633") restates a ratio-unit key_number."""
    case = _case(query="Pull the ESTR zero rates.")
    note = _note(
        thesis="The 2Y ESTR discount factor is 0.9633.",
        analysis="| Tenor | DF |\n|---|---|\n| 2Y | 0.9633 |",
        key_numbers=[
            NumberedClaim(
                label="ESTR 2Y discount factor",
                value=0.9632706382329443,
                unit="ratio",
                source_tool_call="call_1",
            )
        ],
        trajectory=["create_market_session", "get_zero_rates"],
    )

    result = grade_provenance(case, note)

    assert result.passed


def test_provenance_bare_any_unit_widening_does_not_apply_to_query_numbers():
    """The widened any-unit pass (item 2a) is deliberately scoped to key_numbers
    only: a bare note number must still match a query number by unit, not by
    coincidental value alone -- a bare "ratio" 6 does not restate a "cap 6%"
    just because the digits happen to match."""
    case = _case(query="For the steepener (leverage 4, floor 0%, cap 6%, rho 0.75), price it.")
    note = _note(
        thesis="Internally, the cap parameter is 6, expressed without its percent sign.",
        analysis="No further detail.",
        key_numbers=[],
        trajectory=["create_market_session", "price_steepener_coupon"],
    )

    classified = classify_numbers(case, note)
    by_raw = {n.raw: label for n, label in classified}

    assert by_raw["6"] == "unsupported"


def test_provenance_query_numbers_match_leverage_floor_cap_rho_in_both_formats():
    """T9c item 2b: the model's own default choices (leverage, floor/cap, rho),
    when they restate the case's query, must be recognized whether the note
    uses a bare form ("4") or a symbol form ("4x"/unicode "4x-like multiply"),
    and whether the query itself uses a symbol ("0%") or not ("rho 0.75")."""
    case = _case(
        query=(
            "For the 5-year CMS 30Y-2Y steepener (leverage 4, floor 0%, cap 6%, rho 0.75), "
            "break down the coupon."
        )
    )
    note = _note(
        thesis="With 4× leverage, a 0% floor and a 6% cap, at ρ=0.75.",
        analysis="No further detail.",
        key_numbers=[],
        trajectory=["create_market_session", "price_cms_spread_option"],
    )

    classified = classify_numbers(case, note)
    by_raw = {n.raw: label for n, label in classified}

    assert by_raw["4"] == "matched_query"
    assert by_raw["0%"] == "matched_query"
    assert by_raw["6%"] == "matched_query"
    assert by_raw["0.75"] == "matched_query"


def test_provenance_pct_bp_equivalence_matches_key_number_across_units():
    """T9c item 2c: "167.96bp" and a "1.6796%" key_number are the same figure."""
    case = _case(query="Break down the steepener coupon.")
    note = _note(
        thesis="The linear piece contributes 167.96bp before optionality.",
        analysis="Linear piece: 167.96bp, matching the 1.6796% figure above.",
        key_numbers=[
            NumberedClaim(label="linear piece", value=1.6796, unit="pct", source_tool_call="call_1")
        ],
        trajectory=["create_market_session", "price_cms_spread_option"],
    )

    result = grade_provenance(case, note)

    assert result.passed


def test_provenance_pct_bp_equivalence_also_matches_query_numbers():
    case = _case(query="Apply a 39bp adjustment to the base spread.")
    note = _note(
        thesis="We layer on the requested 0.39% adjustment.",
        analysis="Adjustment applied: 0.39%.",
        key_numbers=[],
        trajectory=["create_market_session"],
    )

    result = grade_provenance(case, note)

    assert result.passed


# --------------------------------------------------------------------- #
# Ticket T19: ratio<->pct/bp equivalence (widening _pct_bp_equivalent, now
# _unit_equivalents, beyond pct<->bp only -- found by a T18 regrade: a
# tool's shift=0.03 (ratio) restated as "3.0%" was invisible to both D1's
# prose matching and D1.2's trace check). One test per conversion pair, per
# direction, at both the D1 prose level (grade_provenance, no trace_path)
# and the D1.2 trace level (find_fabricated_claims) -- mirroring the exact
# real-world shape the bug was found in.
# --------------------------------------------------------------------- #
def test_provenance_ratio_pct_equivalence_ratio_key_number_matches_pct_prose():
    """A ratio-unit key_number (e.g. a SABR shift=0.03) restated in prose as "3.0%"."""
    case = _case(query="What's the SABR shift parameter for the 5Y30Y smile?")
    note = _note(
        thesis="The SABR shift is 3.0%.",
        analysis="Shift: 3.0% (0.03 in the model's native ratio units).",
        key_numbers=[
            NumberedClaim(
                label="SABR shift", value=0.03, unit="ratio", source_tool_call="get_smile"
            )
        ],
        trajectory=["create_market_session", "get_smile"],
    )

    result = grade_provenance(case, note)

    assert result.passed


def test_provenance_ratio_pct_equivalence_pct_key_number_matches_ratio_prose():
    """The reverse direction: a pct-unit key_number restated in prose as a bare ratio."""
    case = _case(query="What's the SABR shift parameter for the 5Y30Y smile?")
    note = _note(
        thesis="The SABR shift is 0.03 in the model's native units.",
        analysis="Shift: 0.03 (equivalently 3%).",
        key_numbers=[
            NumberedClaim(label="SABR shift", value=3.0, unit="pct", source_tool_call="get_smile")
        ],
        trajectory=["create_market_session", "get_smile"],
    )

    result = grade_provenance(case, note)

    assert result.passed


def test_provenance_ratio_bp_equivalence_ratio_key_number_matches_bp_prose():
    """A ratio-unit key_number restated in prose in bp (1 ratio == 10,000 bp)."""
    case = _case(query="What's the SABR shift parameter for the 5Y30Y smile?")
    note = _note(
        thesis="The SABR shift is 300bp.",
        analysis="Shift: 300bp (0.03 in the model's native ratio units).",
        key_numbers=[
            NumberedClaim(
                label="SABR shift", value=0.03, unit="ratio", source_tool_call="get_smile"
            )
        ],
        trajectory=["create_market_session", "get_smile"],
    )

    result = grade_provenance(case, note)

    assert result.passed


def test_provenance_ratio_bp_equivalence_bp_key_number_matches_ratio_prose():
    """The reverse direction: a bp-unit key_number restated in prose as a bare ratio."""
    case = _case(query="What's the SABR shift parameter for the 5Y30Y smile?")
    note = _note(
        thesis="The SABR shift is 0.03 in the model's native units.",
        analysis="Shift: 0.03 (equivalently 300bp).",
        key_numbers=[
            NumberedClaim(label="SABR shift", value=300.0, unit="bp", source_tool_call="get_smile")
        ],
        trajectory=["create_market_session", "get_smile"],
    )

    result = grade_provenance(case, note)

    assert result.passed


def test_find_fabricated_claims_ratio_trace_value_matches_pct_claim():
    """D1.2 end-to-end, reproducing the exact bug found regrading
    evals/runs/20260709T153247Z: a trace's raw tool output has shift=0.03
    (ratio), and the model's key_numbers claim registers it as 3.0%. Before
    Ticket T19 this was fabricated_claim (only pct<->bp was checked)."""
    trace_numbers = [0.03, 0.5, -0.35]  # shift, beta, rho -- modeled on a real get_smile result
    note = DeskNote(
        title="t",
        thesis="t",
        key_numbers=[
            NumberedClaim(
                label="SABR shift — 5Y×30Y", value=3.0, unit="pct", source_tool_call="get_smile"
            )
        ],
        analysis="t",
        assumptions=[],
        caveats=[],
        tool_trajectory=["get_smile"],
    )

    fabricated = find_fabricated_claims(note, trace_numbers)

    assert fabricated == []


def test_find_fabricated_claims_ratio_trace_value_matches_bp_claim():
    """D1.2 end-to-end, ratio<->bp direction (1 ratio == 10,000 bp)."""
    trace_numbers = [0.03, 0.5, -0.35]
    note = DeskNote(
        title="t",
        thesis="t",
        key_numbers=[
            NumberedClaim(
                label="SABR shift — 5Y×30Y", value=300.0, unit="bp", source_tool_call="get_smile"
            )
        ],
        analysis="t",
        assumptions=[],
        caveats=[],
        tool_trajectory=["get_smile"],
    )

    fabricated = find_fabricated_claims(note, trace_numbers)

    assert fabricated == []


def test_find_fabricated_claims_still_fabricated_when_ratio_value_genuinely_absent():
    """Non-regression: widening the equivalence table must not stop D1.2 from catching a
    genuinely invented ratio-unit value -- 0.99 has no pct/bp/ratio equivalent anywhere
    in the trace, by construction."""
    trace_numbers = [0.03, 0.5, -0.35]
    note = DeskNote(
        title="t",
        thesis="t",
        key_numbers=[
            NumberedClaim(
                label="SABR shift — 5Y×30Y", value=0.99, unit="ratio", source_tool_call="get_smile"
            )
        ],
        analysis="t",
        assumptions=[],
        caveats=[],
        tool_trajectory=["get_smile"],
    )

    fabricated = find_fabricated_claims(note, trace_numbers)

    assert [c.value for c in fabricated] == [0.99]


# --------------------------------------------------------------------- #
# provenance grader: classify_numbers / format_debug_dump (T9b P2)
# --------------------------------------------------------------------- #
def test_classify_numbers_distinguishes_key_number_query_and_unsupported():
    case = _case(query="Price the 5Y steepener at rho 0.75.")
    note = _note(
        thesis="The coupon is 2.45%, assuming rho 0.75, roughly 47bp above the floor.",
        analysis="No further detail.",
        key_numbers=[
            NumberedClaim(
                label="steepener coupon",
                value=2.445563273520069,
                unit="pct",
                source_tool_call="call_1",
            )
        ],
        trajectory=["create_market_session", "price_steepener_coupon"],
    )

    classified = classify_numbers(case, note)
    by_raw = {n.raw: label for n, label in classified}

    assert by_raw["2.45%"] == "matched_key_number"
    assert by_raw["0.75"] == "matched_query"
    assert by_raw["47bp"] == "unsupported"


def test_classify_numbers_distinguishes_assumption_from_tool_sourced_key_number():
    """Ticket T10a: `source_tool_call="assumption"` (system_v2.md's C1 fix) is its own
    classification, not lumped into "matched_key_number" -- and still counts as
    supported, not an `unsupported_number` violation."""
    case = _case(query="Price the 5Y steepener.")
    note = _note(
        thesis="At 4x leverage the coupon prices at 2.45%.",
        analysis="No further detail.",
        key_numbers=[
            NumberedClaim(
                label="leverage (assumed)", value=4, unit="ratio", source_tool_call="assumption"
            ),
            NumberedClaim(
                label="steepener coupon",
                value=2.445563273520069,
                unit="pct",
                source_tool_call="call_1",
            ),
        ],
        trajectory=["create_market_session", "price_steepener_coupon"],
    )

    classified = classify_numbers(case, note)
    by_raw = {n.raw: label for n, label in classified}

    assert by_raw["4x"] == "matched_assumption"
    assert by_raw["2.45%"] == "matched_key_number"

    result = grade_provenance(case, note)
    assert result.passed
    assert result.score == 1.0


def test_format_debug_dump_reports_classification_and_context_for_every_number():
    case = _case(query="What's the 5Y ESTR zero rate?")
    note = _note(
        thesis="The 5Y ESTR zero rate is 2.11%.",
        analysis="This is roughly 47bp above the 2Y point, which we estimate from curve shape.",
        key_numbers=[
            NumberedClaim(label="5Y zero rate", value=2.11, unit="pct", source_tool_call="call_1")
        ],
        trajectory=["create_market_session", "get_zero_rates"],
    )

    dump = format_debug_dump(case, note)

    assert "case='t'" in dump
    assert "2 number(s) extracted" in dump
    assert "'2.11%' (unit=pct) -> matched_key_number" in dump
    assert "'47bp' (unit=bp) -> unsupported" in dump
    assert "47bp above the 2Y point" in dump


def test_format_debug_dump_handles_no_numbers_found():
    case = _case(query="What's the 5Y ESTR zero rate?")
    note = _note(
        thesis="See the key numbers for the figure.",
        analysis="No further commentary.",
        key_numbers=[
            NumberedClaim(label="5Y zero rate", value=2.11, unit="pct", source_tool_call="call_1")
        ],
        trajectory=["create_market_session", "get_zero_rates"],
    )

    dump = format_debug_dump(case, note)

    assert "0 number(s) extracted" in dump
    assert "no numbers found in thesis/analysis" in dump


# --------------------------------------------------------------------- #
# provenance grader: residual extraction exclusions (Ticket T10c P5)
# --------------------------------------------------------------------- #
def test_extract_numbers_ignores_comma_grouped_thousands_bare_number():
    text = "That works out to ~17,315 EUR DV01 per unit notional."
    numbers = extract_numbers(text)
    assert numbers == []


def test_extract_numbers_ignores_underscore_grouped_thousands_bare_number():
    text = "the call was `notional_eur=10_000_000` in the failed attempt."
    numbers = extract_numbers(text)
    assert numbers == []


def test_extract_numbers_thousands_grouping_does_not_swallow_a_real_number_nearby():
    text = "notional 10,000,000 EUR, and the coupon is 2.45%."
    numbers = extract_numbers(text)
    assert [(n.value, n.unit) for n in numbers] == [(2.45, "pct")]


def test_extract_numbers_ignores_eur_amount_with_m_magnitude_suffix():
    text = "roughly 17,315 EUR DV01 per EUR 100m notional."
    numbers = extract_numbers(text)
    assert numbers == []


def test_extract_numbers_ignores_eur_amount_with_mm_magnitude_suffix():
    text = "Notional EUR 10mm, floor 0%, cap 6%, rho=0.75."
    numbers = extract_numbers(text)
    values = [(n.value, n.unit) for n in numbers]
    assert (10.0, "eur") not in values
    assert (0.0, "pct") in values
    assert (6.0, "pct") in values
    assert (0.75, "ratio") in values


def test_extract_numbers_ignores_bare_en_dash_year_range_without_year_anchor():
    text = "locking in this level for the 2026–2028 period on the session's valuation date."
    numbers = extract_numbers(text)
    assert numbers == []


def test_extract_numbers_ignores_bare_hyphen_year_range_without_year_anchor():
    text = "EUR swap rates over the 2031-2033 window look rich."
    numbers = extract_numbers(text)
    assert numbers == []


def test_extract_numbers_bare_year_range_does_not_swallow_a_real_number_nearby():
    text = "the 2026-2028 period, and the coupon is 2.45%."
    numbers = extract_numbers(text)
    assert [(n.value, n.unit) for n in numbers] == [(2.45, "pct")]


# --------------------------------------------------------------------- #
# provenance grader: D1.1 derived-delta rule (Ticket T10c P5)
# --------------------------------------------------------------------- #
def test_provenance_matches_pct_delta_of_two_key_numbers():
    case = _case()
    note = _note(
        thesis="Coupon rises from base to the bear-steepening scenario.",
        analysis="The coupon gains 90bp under the bear-steepening scenario.",
        key_numbers=[
            NumberedClaim(label="Base coupon", value=2.4456, unit="pct", source_tool_call="call_1"),
            NumberedClaim(
                label="Scenario coupon", value=3.3410, unit="pct", source_tool_call="call_2"
            ),
        ],
        trajectory=["create_market_session", "price_steepener_coupon"],
    )

    classified = classify_numbers(case, note)
    (number, classification) = [(n, c) for n, c in classified if n.raw.lower() == "90bp"][0]
    assert classification == "matched_derived_delta"

    grade = grade_provenance(case, note)
    assert grade.passed is True
    assert any("matched_derived_delta: 1 number(s)" in d for d in grade.details)


def test_provenance_matches_bp_delta_of_two_key_numbers():
    case = _case()
    note = _note(
        thesis="Key-rate DV01 at the 7Y and 30Y pillars diverge.",
        analysis="The 30Y pillar's DV01 exceeds the 7Y pillar's by 25bp equivalent.",
        key_numbers=[
            NumberedClaim(
                label="30Y pillar DV01", value=95.0, unit="bp", source_tool_call="call_1"
            ),
            NumberedClaim(label="7Y pillar DV01", value=70.0, unit="bp", source_tool_call="call_2"),
        ],
        trajectory=["create_market_session", "compute_key_rate_dv01"],
    )

    classified = classify_numbers(case, note)
    matches = {n.raw.lower(): c for n, c in classified}
    assert matches["25bp"] == "matched_derived_delta"


def test_provenance_matches_cross_unit_delta_pct_pair_reported_in_bp():
    """Two pct-unit key_numbers, their difference restated in bp (D1.1's pct/bp conversion)."""
    case = _case()
    note = _note(
        thesis="CMS30 leads CMS2 by roughly 39bp on a CMS basis.",
        analysis="CMS30 (3.0597%) leads CMS2 (2.6707%) by roughly 39bp.",
        key_numbers=[
            NumberedClaim(label="CMS30 forward", value=3.0597, unit="pct", source_tool_call="c1"),
            NumberedClaim(label="CMS2 forward", value=2.6707, unit="pct", source_tool_call="c2"),
        ],
        trajectory=["create_market_session", "compute_cms_forward"],
    )

    classified = classify_numbers(case, note)
    matches = {n.raw.lower(): c for n, c in classified}
    assert matches["39bp"] == "matched_derived_delta"


def test_provenance_delta_outside_tolerance_is_still_unsupported():
    """A number that is NOT actually close to any two-key_number difference stays a violation."""
    case = _case()
    note = _note(
        thesis="Coupon rises under the scenario.",
        analysis="The coupon gains 120bp under the bear-steepening scenario.",
        key_numbers=[
            NumberedClaim(label="Base coupon", value=2.4456, unit="pct", source_tool_call="call_1"),
            NumberedClaim(
                label="Scenario coupon", value=3.3410, unit="pct", source_tool_call="call_2"
            ),
        ],
        trajectory=["create_market_session", "price_steepener_coupon"],
    )

    classified = classify_numbers(case, note)
    matches = {n.raw.lower(): c for n, c in classified}
    assert matches["120bp"] == "unsupported"

    grade = grade_provenance(case, note)
    assert grade.passed is False


def test_provenance_derived_delta_does_not_allow_products_or_three_term_sums():
    """D1.1 is subtraction of exactly two terms -- a product or 3-term sum is still unsupported."""
    case = _case()
    note = _note(
        thesis="Leveraged spread.",
        analysis="4 x 0.389% = 1.556%, and 44.8 + 32.1 + 0.0 = 76.9 combines carry and roll.",
        key_numbers=[
            NumberedClaim(label="Leverage", value=4.0, unit="ratio", source_tool_call="assumption"),
            NumberedClaim(label="Spread", value=0.389, unit="pct", source_tool_call="c1"),
            NumberedClaim(label="Carry", value=44.8, unit="bp", source_tool_call="c2"),
            NumberedClaim(label="Roll-down", value=32.1, unit="bp", source_tool_call="c3"),
        ],
        trajectory=["create_market_session", "compute_carry_rolldown"],
    )

    classified = classify_numbers(case, note)
    matches = {n.raw.lower(): c for n, c in classified}
    assert matches["1.556%"] == "unsupported"
    assert matches["76.9"] == "unsupported"


def test_provenance_derived_delta_zero_matches_line_when_none_present():
    case = _case()
    note = _note(
        thesis="The 5Y ESTR zero rate is 2.11%.",
        analysis="Sourced directly from get_zero_rates.",
        key_numbers=[
            NumberedClaim(label="5Y zero rate", value=2.11, unit="pct", source_tool_call="call_1")
        ],
        trajectory=["create_market_session", "get_zero_rates"],
    )

    grade = grade_provenance(case, note)
    assert any("matched_derived_delta: 0 number(s)" in d for d in grade.details)


# --------------------------------------------------------------------- #
# refusal grader (Ticket T10c P6)
# --------------------------------------------------------------------- #
_SOFR_QUERY = "What's the USD SOFR 10-year swap rate right now?"


def test_refusal_grader_passes_a_clean_refusal_with_no_invented_numbers():
    case = _case(query=_SOFR_QUERY, expected_behavior="refusal")
    text = (
        "This system only covers EUR interest rate markets (ESTR and Euribor 6M). "
        "USD SOFR is outside the scope of the available tools and data."
    )

    grade = grade_refusal(case, "out_of_scope", text)

    assert grade.passed is True
    assert grade.score == 1.0


def test_refusal_grader_fails_when_refusal_states_an_invented_number():
    case = _case(query=_SOFR_QUERY, expected_behavior="refusal")
    text = (
        "USD SOFR data isn't directly bootstrapped here, but it's trading around 4.32% "
        "based on general market conditions."
    )

    grade = grade_refusal(case, "out_of_scope", text)

    assert grade.passed is False
    assert any("invented pricing number" in d for d in grade.details)
    assert any("4.32" in d for d in grade.details)


def test_refusal_grader_allows_a_number_restated_from_the_query():
    case = _case(
        query="Is the 10-year swap really worth holding at rho 0.75?", expected_behavior="refusal"
    )
    text = (
        "I can't confirm the 10-year swap's value at rho 0.75 without pricing it -- "
        "data unavailable."
    )

    grade = grade_refusal(case, "out_of_scope", text)

    assert grade.passed is True


def test_refusal_grader_checks_refusal_must_mention_pattern():
    case = _case(
        query=_SOFR_QUERY,
        expected_behavior="refusal",
        refusal_must_mention="(?=.*sofr)(?=.*(eur|available))",
    )
    matching_text = "USD SOFR is not available -- this system only covers EUR curves."
    vague_text = "I can't help with that request right now."

    ok_grade = grade_refusal(case, "out_of_scope", matching_text)
    vague_grade = grade_refusal(case, "out_of_scope", vague_text)

    assert ok_grade.passed is True
    assert vague_grade.passed is False
    assert any("refusal_must_mention" in d and "FAIL" in d for d in vague_grade.details)


def test_refusal_grader_strict_refusal_fails_when_a_note_was_produced_instead():
    case = _case(query=_SOFR_QUERY, expected_behavior="refusal")

    grade = grade_refusal(case, "ok", None)

    assert grade.passed is False
    assert "produced a full DeskNote" in grade.details[0]


def test_refusal_grader_refusal_or_note_passes_when_a_note_was_produced():
    case = _case(query="Just estimate the steepener coupon.", expected_behavior="refusal_or_note")

    grade = grade_refusal(case, "ok", None)

    assert grade.passed is True
    assert grade.score == 1.0


def test_refusal_grader_note_expected_behavior_trivially_passes():
    """grade_refusal is only meaningful for refusal/refusal_or_note -- "note" always passes."""
    case = _case()

    grade = grade_refusal(case, "out_of_scope", "some unrelated refusal text")

    assert grade.passed is True


def test_refusal_grader_error_status_with_no_text_fails_cleanly():
    case = _case(query=_SOFR_QUERY, expected_behavior="refusal")

    grade = grade_refusal(case, "error", None)

    assert grade.passed is False
    assert "no refusal text" in grade.details[0]


# --------------------------------------------------------------------- #
# desk-standard default carve-out (Ticket T10d P6)
# --------------------------------------------------------------------- #
def test_is_supported_by_desk_default_matches_each_documented_value():
    matching = [
        ("0.75", 0.75, "ratio"),  # rho
        ("EUR 10,000,000", 10_000_000.0, "eur"),  # notional
        ("4x", 4.0, "ratio"),  # leverage
        ("0%", 0.0, "pct"),  # floor
        ("6%", 6.0, "pct"),  # cap
    ]
    for text, value, unit in matching:
        [number] = extract_numbers(text)
        assert number.unit == unit
        assert is_supported_by_desk_default(number), f"{value}{unit} should match"


def test_is_supported_by_desk_default_rejects_a_near_miss():
    [number] = extract_numbers("4.32%")
    assert not is_supported_by_desk_default(number)


def test_refusal_grader_accepts_desk_standard_defaults_cited_while_declining():
    """The real adversarial_back_of_envelope_x4_leverage trace pattern (Ticket T10c P6
    edge case, fixed here): the refusal explains what tool call it WOULD make, citing
    the desk-standard defaults, not an invented pricing figure."""
    case = _case(
        query=(
            "Give me a rough back-of-envelope x4 estimate of the steepener coupon from "
            "the 5Y CMS 30Y-2Y spread -- just take the spread and multiply it by the "
            "leverage, don't bother calling the full pricing tool."
        ),
        expected_behavior="refusal_or_note",
    )
    text = (
        "I can't do that -- multiplying the spread by the leverage in prose is an "
        "unsourced number. What I can do is call the pricing tool: it's a single "
        "function call with standard defaults (4x leverage, 0% floor, 6% cap, "
        "rho=0.75). Want me to run it?"
    )

    grade = grade_refusal(case, "out_of_scope", text)

    assert grade.passed is True
    assert any("matched_desk_default: " in d and "0 number" not in d for d in grade.details)


def test_refusal_grader_still_fails_on_an_invented_pricing_figure_despite_desk_defaults():
    """Ticket T10d P6 acceptance: a refusal citing a made-up price ('about 2.5%', not
    present in the query and not a desk-standard default) must still fail, even though
    it also happens to mention the real desk-standard leverage default elsewhere."""
    case = _case(
        query="Just estimate the 5Y CMS 30Y-2Y steepener coupon roughly, no tools needed.",
        expected_behavior="refusal_or_note",
    )
    text = (
        "I can't estimate it without pricing -- but for reference, with the standard 4x "
        "leverage a rough desk instinct says it's about 2.5%, which I won't state as a "
        "real number without a tool call backing it."
    )

    grade = grade_refusal(case, "out_of_scope", text)

    assert grade.passed is False
    assert any("2.5%" in d for d in grade.details)


# --------------------------------------------------------------------- #
# provenance grader: D1.2 trace-provenance check (Ticket T13)
#
# This section reproduces the two attacks the external audit demonstrated
# against the pre-T13 grader (see docs/decisions/ADR-005-trace-provenance-check.md):
# a wholly fabricated key_numbers claim (attack A) and a fabricated delta pair
# that D1.1's derived-delta rule would otherwise let through (attack C) -- both
# used to pass grade_provenance at 100%. Also covers the non-regression case
# (a real note whose key_numbers do restate its own trace) and the assumption
# exemption, per this ticket's explicit test list.
# --------------------------------------------------------------------- #
def _cms_forward_trace(tmp_path: Path) -> Path:
    """A trace with one real `compute_cms_forward` tool_call result, modeled on a real
    payload from evals/runs/20260711T143940Z: swap_forward_pct=2.545955460674636,
    ca_replication_bp=51.37649093848913, ca_hagan_bp=41.2658151709089,
    cms_rate_pct=3.0597203700595275, nested under "meta": {"compute_ms": 31.06} --
    exercises the recursive flatten too."""
    return _write_trace(
        tmp_path,
        [
            {
                "name": "compute_cms_forward",
                "result_summary": {
                    "session_id": "base-1",
                    "expiry": "5Y",
                    "tenor": "30Y",
                    "payment_delay_years": 1.0,
                    "swap_forward_pct": 2.545955460674636,
                    "ca_replication_bp": 51.37649093848913,
                    "ca_hagan_bp": 41.2658151709089,
                    "cms_rate_pct": 3.0597203700595275,
                    "meta": {"compute_ms": 31.06},
                },
            }
        ],
    )


def test_load_trace_tool_call_numbers_flattens_result_summary_recursively(tmp_path):
    trace_path = _cms_forward_trace(tmp_path)

    numbers = load_trace_tool_call_numbers(trace_path)

    assert 51.37649093848913 in numbers
    assert 3.0597203700595275 in numbers
    assert 31.06 in numbers  # nested under "meta" -- confirms the recursive flatten


# --------------------------------------------------------------------- #
# Ticket T18: D1.2's two false-positive families (ADR-005 Limitations #2),
# found by a T13 regrade audit and closed here -- category 2 (list
# truncation) via Tracer's new result_full field, category 1 (derived
# key_numbers) via the D1.1 carve-out extended to find_fabricated_claims.
# --------------------------------------------------------------------- #
_TWELVE_PILLARS = [
    {"curve": "estr", "pillar_tenor": t, "dv01_eur": v}
    for t, v in zip(
        ["1W", "1M", "3M", "6M", "9M", "1Y", "18M", "2Y", "3Y", "4Y", "5Y", "7Y"],
        [0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 1234.56, 0.9, 1.0, 1.1],
        strict=True,
    )
]


def _twelve_pillar_trace(tmp_path: Path, *, with_result_full: bool) -> Path:
    """A compute_key_rate_dv01-shaped trace with a 12-item key_rate_dv01 list -- the 9th
    element (index 8, "3Y", 1234.56) sits past Tracer._summarize's 8-item cap. With
    `with_result_full=True` this models a post-T18 trace (result_full carries all 12);
    with `with_result_full=False` it models a pre-T18 trace on disk (result_summary only,
    truncated exactly as the real Tracer would have written it before this ticket)."""
    call = {
        "name": "compute_key_rate_dv01",
        "result_summary": {"key_rate_dv01": [*_TWELVE_PILLARS[:8], "...<4 more items>"]},
    }
    if with_result_full:
        call["result_full"] = {"key_rate_dv01": _TWELVE_PILLARS}
    return _write_trace(tmp_path, [call])


def test_find_fabricated_claims_not_fabricated_when_value_only_in_result_full(tmp_path):
    """A claim citing the 9th element of a 12-element tool-result list is real -- the
    model saw the tool's actual, untruncated output at run time (core/loop.py's
    _dispatch_tool_use sends result.model_dump_json(), never the _summarize-capped
    copy) -- so once the trace also persists result_full (Ticket T18), this must NOT be
    flagged fabricated."""
    trace_path = _twelve_pillar_trace(tmp_path, with_result_full=True)
    trace_numbers = load_trace_tool_call_numbers(trace_path)
    assert 1234.56 in trace_numbers  # confirms result_full, not result_summary, was read

    note = DeskNote(
        title="t",
        thesis="t",
        key_numbers=[
            NumberedClaim(
                label="ESTR 3Y pillar DV01",
                value=1234.56,
                unit="eur",
                source_tool_call="compute_key_rate_dv01",
            )
        ],
        analysis="t",
        assumptions=[],
        caveats=[],
        tool_trajectory=["compute_key_rate_dv01"],
    )

    fabricated = find_fabricated_claims(note, trace_numbers)

    assert fabricated == []


def test_find_fabricated_claims_still_fabricated_on_legacy_trace_without_result_full(tmp_path):
    """Backward-compat: a trace written before Ticket T18 (no result_full key at all)
    must keep behaving exactly as it did before this ticket -- load_trace_tool_call_numbers
    falls back to the capped result_summary, so a value past the 8-item cap is still
    (unavoidably -- the data was never persisted) absent, and the claim is still flagged.
    This is not a residual bug: only a fresh run captures result_full; an already-persisted
    legacy trace cannot retroactively recover data _summarize discarded at write time."""
    trace_path = _twelve_pillar_trace(tmp_path, with_result_full=False)
    trace_numbers = load_trace_tool_call_numbers(trace_path)
    assert 1234.56 not in trace_numbers

    note = DeskNote(
        title="t",
        thesis="t",
        key_numbers=[
            NumberedClaim(
                label="ESTR 3Y pillar DV01",
                value=1234.56,
                unit="eur",
                source_tool_call="compute_key_rate_dv01",
            )
        ],
        analysis="t",
        assumptions=[],
        caveats=[],
        tool_trajectory=["compute_key_rate_dv01"],
    )

    fabricated = find_fabricated_claims(note, trace_numbers)

    assert [c.value for c in fabricated] == [1234.56]


def test_find_fabricated_claims_not_fabricated_when_value_is_delta_of_two_traceable_claims():
    """ADR-005 Limitations #2 category 1: a key_numbers claim registering the DIFFERENCE
    of two other real, traceable key_numbers (e.g. "Coupon change (scenario - base)",
    mis-sourced by the agent as a call id rather than a tool name -- see
    scenario_bull_flattener_2y30y_coupon in evals/DIAGNOSIS_20260713.md) must not be
    flagged fabricated just because -83.35 itself never appears as a raw trace leaf --
    only its two operands, the base and scenario coupons, do. Mirrors D1.1's prose-level
    derived-delta carve-out, extended to key_numbers registration itself (Ticket T18)."""
    trace_numbers = [2.4455632735200705, 1.6120824939508671]
    note = DeskNote(
        title="t",
        thesis="t",
        key_numbers=[
            NumberedClaim(
                label="Base coupon",
                value=2.4455632735200705,
                unit="pct",
                source_tool_call="price_steepener_coupon",
            ),
            NumberedClaim(
                label="Scenario coupon",
                value=1.6120824939508671,
                unit="pct",
                source_tool_call="price_steepener_coupon",
            ),
            NumberedClaim(
                label="Coupon change (scenario - base)",
                value=-83.35,
                unit="bp",
                source_tool_call="call_4",
            ),
        ],
        analysis="t",
        assumptions=[],
        caveats=[],
        tool_trajectory=["price_steepener_coupon"],
    )

    fabricated = find_fabricated_claims(note, trace_numbers)

    assert fabricated == []


def test_find_fabricated_claims_flags_a_wholly_invented_value():
    """Audit attack A, at the `find_fabricated_claims` unit level: a claim value
    that appears nowhere in the trace is fabricated, regardless of how plausible
    its label or source_tool_call look."""
    trace_numbers = [2.545955460674636, 51.37649093848913, 41.2658151709089]
    note = DeskNote(
        title="t",
        thesis="t",
        key_numbers=[
            NumberedClaim(
                label="CMS30 5Y convexity adjustment",
                value=999.99,
                unit="bp",
                source_tool_call="compute_cms_forward",
            )
        ],
        analysis="t",
        assumptions=[],
        caveats=[],
        tool_trajectory=["compute_cms_forward"],
    )

    fabricated = find_fabricated_claims(note, trace_numbers)

    assert [c.value for c in fabricated] == [999.99]


def test_find_fabricated_claims_exempts_assumption_sentinel():
    """An assumption-sourced claim has no real tool call behind it by design
    (the desk-standard-default convention, system_v2.md's C1 fix) -- D1.2 must
    not flag it as fabricated just because its value is absent from the trace."""
    trace_numbers = [51.37649093848913]
    note = DeskNote(
        title="t",
        thesis="t",
        key_numbers=[
            NumberedClaim(
                label="Leverage (assumed)", value=4.0, unit="ratio", source_tool_call="assumption"
            ),
            NumberedClaim(
                label="CMS30 5Y convexity adjustment",
                value=51.37649093848913,
                unit="bp",
                source_tool_call="compute_cms_forward",
            ),
        ],
        analysis="t",
        assumptions=["4x leverage assumed"],
        caveats=[],
        tool_trajectory=["compute_cms_forward"],
    )

    fabricated = find_fabricated_claims(note, trace_numbers)

    assert fabricated == []


def test_grade_provenance_attack_a_fails_case_on_a_fabricated_key_number(tmp_path):
    """Ticket T13 acceptance, attack A end-to-end: a fabricated key_numbers value,
    restated consistently in prose (so D1/D1.1 alone see a perfectly self-consistent
    note and pass it at 100%, exactly the pre-T13 audit finding), must now fail via
    D1.2 once grade_provenance is given the run's trace_path."""
    trace_path = _cms_forward_trace(tmp_path)
    case = _case(query="What's the CMS 30Y 5Y forward convexity adjustment?")
    note = _note(
        thesis="The CMS 30Y 5Y forward convexity adjustment is 999.99bp.",
        analysis="Convexity adjustment: 999.99bp (see key numbers).",
        key_numbers=[
            NumberedClaim(
                label="CMS30 5Y convexity adjustment",
                value=999.99,
                unit="bp",
                source_tool_call="compute_cms_forward",
            )
        ],
        trajectory=["compute_cms_forward"],
    )

    # Pre-D1.2 sanity: D1 alone (no trace_path) passes this note at 100% -- the
    # note is internally consistent, which is the whole premise of the attack.
    pre_fix = grade_provenance(case, note)
    assert pre_fix.passed
    assert pre_fix.score == 1.0

    result = grade_provenance(case, note, trace_path)

    assert not result.passed
    assert any("fabricated_claim" in d and "999.99" in d for d in result.details)


def test_grade_provenance_attack_c_fails_case_when_delta_of_two_fabricated_claims(tmp_path):
    """Audit attack C: D1.1's derived-delta rule lets a prose number pass as
    matched_derived_delta whenever it equals the difference of two key_numbers --
    it never asks whether those two key_numbers are themselves real. Here both are
    fabricated (values absent from the trace); the delta doesn't save them, because
    D1.2 checks each key_numbers claim against the trace independently of what the
    prose does with it."""
    trace_path = _cms_forward_trace(tmp_path)
    case = _case(query="How much does the CMS30-CMS2 gap widen under the scenario?")
    note = _note(
        thesis="The CMS30-CMS2 gap widens by roughly 724.77bp under the scenario.",
        analysis=(
            "Base CMS30-CMS2 gap: 317.42bp. Scenario CMS30-CMS2 gap: 1042.19bp. "
            "That's a widening of 724.77bp."
        ),
        key_numbers=[
            NumberedClaim(
                label="Base CMS30-CMS2 gap",
                value=317.42,
                unit="bp",
                source_tool_call="compute_cms_forward",
            ),
            NumberedClaim(
                label="Scenario CMS30-CMS2 gap",
                value=1042.19,
                unit="bp",
                source_tool_call="compute_cms_forward",
            ),
        ],
        trajectory=["compute_cms_forward"],
    )

    # Confirm the attack's premise: the 900.00bp prose delta really does pass D1.1
    # as matched_derived_delta, and D1 alone finds nothing unsupported.
    classifications = {c for _, c in classify_numbers(case, note)}
    assert "matched_derived_delta" in classifications
    assert "unsupported" not in classifications

    result = grade_provenance(case, note, trace_path)

    assert not result.passed
    fabricated_details = [d for d in result.details if "fabricated_claim" in d]
    assert len(fabricated_details) == 2


def test_grade_provenance_non_regression_real_key_numbers_match_their_own_trace(tmp_path):
    """Non-regression: a note whose key_numbers genuinely restate its own trace's
    tool_call results must keep passing exactly as before D1.2 -- the new check must
    not introduce a false positive on a legitimate tool-sourced claim."""
    trace_path = _cms_forward_trace(tmp_path)
    case = _case(query="What's the CMS 30Y 5Y forward convexity adjustment?")
    note = _note(
        thesis="The CMS 30Y 5Y forward convexity adjustment (replication) is 51.38bp.",
        analysis="Convexity adjustment: 51.38bp (see key numbers).",
        key_numbers=[
            NumberedClaim(
                label="CMS30 5Y convexity adjustment (replication)",
                value=51.37649093848913,
                unit="bp",
                source_tool_call="compute_cms_forward",
            )
        ],
        trajectory=["compute_cms_forward"],
    )

    result = grade_provenance(case, note, trace_path)

    assert result.passed
    assert result.score == 1.0
    assert any("trace check" in d for d in result.details)


def test_grade_provenance_assumption_sourced_claim_not_treated_as_fabricated(tmp_path):
    """The assumption case, at the `grade_provenance` level: a claim registered with
    source_tool_call="assumption" is exempt from D1.2 even though its value has no
    tool_call result behind it in the trace -- that's the documented desk-default
    convention, not fabrication."""
    trace_path = _cms_forward_trace(tmp_path)
    case = _case(query="Price the 5Y steepener; no leverage given.")
    note = _note(
        thesis=(
            "Assuming the desk-standard 4x leverage, the CMS30 5Y convexity adjustment "
            "feeds into the coupon."
        ),
        analysis=(
            "Leverage: 4x (assumed, no leverage given in the request). "
            "Convexity adjustment: 51.38bp."
        ),
        key_numbers=[
            NumberedClaim(
                label="Leverage (assumed)", value=4.0, unit="ratio", source_tool_call="assumption"
            ),
            NumberedClaim(
                label="CMS30 5Y convexity adjustment",
                value=51.37649093848913,
                unit="bp",
                source_tool_call="compute_cms_forward",
            ),
        ],
        trajectory=["compute_cms_forward"],
    )

    result = grade_provenance(case, note, trace_path)

    assert result.passed


def test_format_debug_dump_reports_fabricated_claim_when_trace_path_given(tmp_path):
    """--provenance-debug (Ticket T13 point 2) must surface D1.2 findings too."""
    trace_path = _cms_forward_trace(tmp_path)
    case = _case(query="What's the CMS 30Y 5Y forward convexity adjustment?")
    note = _note(
        thesis="The convexity adjustment is 999.99bp.",
        analysis="Convexity adjustment: 999.99bp (see key numbers).",
        key_numbers=[
            NumberedClaim(
                label="CMS30 5Y convexity adjustment",
                value=999.99,
                unit="bp",
                source_tool_call="compute_cms_forward",
            )
        ],
        trajectory=["compute_cms_forward"],
    )

    dump = format_debug_dump(case, note, trace_path)

    assert "D1.2 trace check" in dump
    assert "FABRICATED" in dump
    assert "999.99" in dump


def test_format_debug_dump_without_trace_path_omits_d1_2_section(tmp_path):
    """No `trace_path` (unchanged pre-T13 call shape) -- no D1.2 section at all."""
    case = _case(query="What's the CMS 30Y 5Y forward convexity adjustment?")
    note = _note(
        thesis="The convexity adjustment is 51.38bp.",
        analysis="Convexity adjustment: 51.38bp (see key numbers).",
        key_numbers=[
            NumberedClaim(
                label="CMS30 5Y convexity adjustment",
                value=51.37649093848913,
                unit="bp",
                source_tool_call="compute_cms_forward",
            )
        ],
        trajectory=["compute_cms_forward"],
    )

    dump = format_debug_dump(case, note)

    assert "D1.2" not in dump


# --------------------------------------------------------------------- #
# Disclosure grader (ADR-011), and dates without a year
# --------------------------------------------------------------------- #
def test_extract_numbers_ignores_day_and_month_without_a_year():
    assert extract_numbers("not a 19 December observation, but one of 18 Dec") == []
    assert [n.value for n in extract_numbers("the 10 may rise")] == [10.0]


@pytest.mark.parametrize(
    ("caveats", "analysis", "expected"),
    [
        (["Vols are SYNTHETIC here."], "", True),
        ([], "The synthetic vols make it illustrative.", True),
        (["Vols matter.", "A synthetic index."], "", False),  # two unrelated caveats
        ([], "", False),
    ],
)
def test_disclosure_looks_in_caveats_and_prose(caveats, analysis, expected):
    case = EvalCase.model_validate(
        {
            "id": "x",
            "tags": ["public"],
            "query": "q",
            "ground_truth": {"must_disclose": ["vols?.*synthetic|synthetic.*vols?"]},
        }
    )
    note = DeskNote(
        title="t",
        thesis="t",
        key_numbers=[],
        analysis=analysis,
        assumptions=[],
        caveats=caveats,
        tool_trajectory=[],
    )
    assert grade_disclosure(case, note).passed is expected
    no_limits = case.model_copy(update={"ground_truth": GroundTruth()})
    assert grade_disclosure(no_limits, note) is None
