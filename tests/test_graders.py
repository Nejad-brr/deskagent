"""Offline unit tests for evals.graders (CLAUDE.md rule 3: no API calls).

Graders are code (CLAUDE.md / BLUEPRINT.md §6.4), so they're tested like
code: every DeskNote here is built by hand, never produced by a live model
call. The central acceptance criterion of Ticket T9 -- "provenance grader
catches a deliberately planted unsupported number" -- is
test_provenance_catches_planted_unsupported_number below.
"""

from __future__ import annotations

from deskagent.core.schema import DeskNote, NumberedClaim
from evals.graders.numeric import grade_numeric
from evals.graders.provenance import (
    classify_numbers,
    extract_numbers,
    format_debug_dump,
    grade_provenance,
)
from evals.graders.trajectory import grade_trajectory
from evals.schema import EvalCase, GroundTruth, NumericCheck, NumericExpected, TrajectoryCheck

FIXTURES = {
    "estr_zero_5y_pct": 2.112205046472749,
    "steepener_coupon_pct": 2.445563273520069,
}


def _case(
    numeric: list[NumericCheck] | None = None,
    trajectory: TrajectoryCheck | None = None,
    query: str = "Price the 5Y steepener at rho 0.75.",
) -> EvalCase:
    return EvalCase(
        id="t",
        tags=["pricing"],
        query=query,
        ground_truth=GroundTruth(numeric=numeric or [], trajectory=trajectory or TrajectoryCheck()),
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
# trajectory grader
# --------------------------------------------------------------------- #
_KNOWN_TOOLS = {"create_market_session", "get_zero_rates", "price_steepener_coupon"}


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
