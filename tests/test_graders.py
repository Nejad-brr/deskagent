"""Offline unit tests for evals.graders (CLAUDE.md rule 3: no API calls).

Graders are code (CLAUDE.md / BLUEPRINT.md §6.4), so they're tested like
code: every DeskNote here is built by hand, never produced by a live model
call. The central acceptance criterion of Ticket T9 -- "provenance grader
catches a deliberately planted unsupported number" -- is
test_provenance_catches_planted_unsupported_number below.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from deskagent.core.schema import DeskNote, NumberedClaim
from evals.graders.numeric import grade_numeric
from evals.graders.provenance import (
    classify_numbers,
    extract_numbers,
    format_debug_dump,
    grade_provenance,
    is_supported_by_desk_default,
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


def test_numeric_grader_picks_closest_of_multiple_matches():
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

    assert result.passed
    assert "chosen closest of 2 matches" in result.details[0]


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
