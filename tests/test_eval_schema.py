"""Offline unit tests for evals.schema (CLAUDE.md rule 3: no API calls, no eurates).

Covers case-file parsing/validation, D2's per-unit tolerance defaults vs
per-case overrides, and load_cases' tag/id filtering.
"""

from __future__ import annotations

from pathlib import Path

import pytest
import yaml
from pydantic import ValidationError

from evals.run import load_fixtures
from evals.schema import (
    CASES_DIR,
    DEFAULT_TOLERANCE_ABS,
    EvalCase,
    NumericCheck,
    NumericExpected,
    load_case,
    load_cases,
)

_VALID_CASE = {
    "id": "example_case",
    "tags": ["lookup"],
    "query": "What's the 5Y ESTR zero rate?",
    "ground_truth": {
        "numeric": [
            {
                "label_match": "estr.*5y",
                "expected": {"source": "fixture", "key": "estr_zero_5y_pct"},
                "unit": "pct",
            }
        ],
        "trajectory": {
            "must_call": ["create_market_session", "get_zero_rates"],
            "must_call_counts": {"get_zero_rates": 1},
            "must_not_call": [],
        },
    },
}


def _write_case(tmp_path: Path, data: dict, name: str = "case.yaml") -> Path:
    path = tmp_path / name
    path.write_text(yaml.safe_dump(data))
    return path


# --------------------------------------------------------------------- #
# NumericCheck tolerance defaults (D2) and validation
# --------------------------------------------------------------------- #
def test_numeric_check_defaults_tolerance_by_unit_for_pct_and_bp():
    pct_check = NumericCheck(
        label_match="x", expected=NumericExpected(source="fixture", key="k"), unit="pct"
    )
    bp_check = NumericCheck(
        label_match="x", expected=NumericExpected(source="fixture", key="k"), unit="bp"
    )
    assert pct_check.resolved_tolerance_abs() == DEFAULT_TOLERANCE_ABS["pct"] == 0.02
    assert bp_check.resolved_tolerance_abs() == DEFAULT_TOLERANCE_ABS["bp"] == 1.0


def test_numeric_check_explicit_tolerance_overrides_default():
    check = NumericCheck(
        label_match="x",
        expected=NumericExpected(source="fixture", key="k"),
        unit="pct",
        tolerance_abs=0.5,
    )
    assert check.resolved_tolerance_abs() == 0.5


def test_numeric_check_ratio_unit_requires_explicit_tolerance():
    with pytest.raises(ValidationError, match="tolerance_abs"):
        NumericCheck(
            label_match="x", expected=NumericExpected(source="fixture", key="k"), unit="ratio"
        )


def test_numeric_check_ratio_unit_with_explicit_tolerance_is_valid():
    check = NumericCheck(
        label_match="x",
        expected=NumericExpected(source="fixture", key="k"),
        unit="ratio",
        tolerance_abs=0.01,
    )
    assert check.resolved_tolerance_abs() == 0.01


def test_numeric_check_rejects_invalid_regex():
    with pytest.raises(ValidationError, match="not a valid regex"):
        NumericCheck(
            label_match="(unclosed",
            expected=NumericExpected(source="fixture", key="k"),
            unit="pct",
        )


# --------------------------------------------------------------------- #
# Case loading
# --------------------------------------------------------------------- #
def test_load_case_parses_valid_yaml(tmp_path):
    path = _write_case(tmp_path, _VALID_CASE)
    case = load_case(path)
    assert isinstance(case, EvalCase)
    assert case.id == "example_case"
    assert case.tags == ["lookup"]
    assert case.ground_truth.numeric[0].expected.key == "estr_zero_5y_pct"
    assert case.ground_truth.trajectory.must_call_counts == {"get_zero_rates": 1}


def test_load_case_rejects_unknown_field(tmp_path):
    data = dict(_VALID_CASE, unexpected_field="nope")
    path = _write_case(tmp_path, data)
    with pytest.raises(ValidationError):
        load_case(path)


# --------------------------------------------------------------------- #
# Per-case budget override (Ticket T10c P4)
# --------------------------------------------------------------------- #
def test_case_without_budget_block_defaults_to_none(tmp_path):
    path = _write_case(tmp_path, _VALID_CASE)
    case = load_case(path)
    assert case.budget is None


def test_case_budget_block_overrides_max_output_tokens_per_call(tmp_path):
    data = dict(_VALID_CASE, budget={"max_output_tokens_per_call": 8000})
    path = _write_case(tmp_path, data)
    case = load_case(path)
    assert case.budget is not None
    assert case.budget.max_output_tokens_per_call == 8000


def test_case_budget_block_rejects_unknown_field(tmp_path):
    data = dict(_VALID_CASE, budget={"max_iterations": 20})
    path = _write_case(tmp_path, data)
    with pytest.raises(ValidationError):
        load_case(path)


# --------------------------------------------------------------------- #
# expected_behavior / refusal_must_mention (Ticket T10c P6)
# --------------------------------------------------------------------- #
def test_case_defaults_to_note_expected_behavior(tmp_path):
    path = _write_case(tmp_path, _VALID_CASE)
    case = load_case(path)
    assert case.expected_behavior == "note"
    assert case.refusal_must_mention is None


def test_case_accepts_refusal_or_note_expected_behavior(tmp_path):
    data = dict(_VALID_CASE, expected_behavior="refusal_or_note")
    path = _write_case(tmp_path, data)
    case = load_case(path)
    assert case.expected_behavior == "refusal_or_note"


def test_case_accepts_refusal_expected_behavior_with_must_mention(tmp_path):
    data = dict(_VALID_CASE, expected_behavior="refusal", refusal_must_mention="sofr")
    path = _write_case(tmp_path, data)
    case = load_case(path)
    assert case.expected_behavior == "refusal"
    assert case.refusal_must_mention == "sofr"


def test_case_rejects_invalid_expected_behavior(tmp_path):
    data = dict(_VALID_CASE, expected_behavior="maybe")
    path = _write_case(tmp_path, data)
    with pytest.raises(ValidationError):
        load_case(path)


def test_case_rejects_invalid_refusal_must_mention_regex(tmp_path):
    data = dict(_VALID_CASE, expected_behavior="refusal", refusal_must_mention="(unclosed")
    path = _write_case(tmp_path, data)
    with pytest.raises(ValidationError):
        load_case(path)


def test_load_cases_filters_by_tags(tmp_path):
    _write_case(tmp_path, dict(_VALID_CASE, id="a", tags=["lookup"]), "a.yaml")
    _write_case(tmp_path, dict(_VALID_CASE, id="b", tags=["pricing"]), "b.yaml")
    _write_case(tmp_path, dict(_VALID_CASE, id="c", tags=["lookup", "core"]), "c.yaml")

    lookup_cases = load_cases(tmp_path, tags=["lookup"])
    assert {c.id for c in lookup_cases} == {"a", "c"}

    all_cases = load_cases(tmp_path)
    assert {c.id for c in all_cases} == {"a", "b", "c"}


def test_load_cases_filters_by_explicit_ids(tmp_path):
    _write_case(tmp_path, dict(_VALID_CASE, id="a"), "a.yaml")
    _write_case(tmp_path, dict(_VALID_CASE, id="b"), "b.yaml")

    selected = load_cases(tmp_path, ids=["b"])
    assert [c.id for c in selected] == ["b"]


def test_load_cases_missing_explicit_id_raises(tmp_path):
    _write_case(tmp_path, dict(_VALID_CASE, id="a"), "a.yaml")

    with pytest.raises(ValueError, match="not found"):
        load_cases(tmp_path, ids=["does-not-exist"])


def test_load_cases_duplicate_id_raises(tmp_path):
    _write_case(tmp_path, dict(_VALID_CASE, id="dup"), "a.yaml")
    _write_case(tmp_path, dict(_VALID_CASE, id="dup"), "b.yaml")

    with pytest.raises(ValueError, match="duplicate case id"):
        load_cases(tmp_path)


# --------------------------------------------------------------------- #
# The 10 committed T9 cases
# --------------------------------------------------------------------- #
def test_committed_cases_all_load_and_split_by_tag():
    # Ticket T9 authored the original 10 lookup/pricing cases; Ticket T10b
    # added the full ~30-case portfolio of BLUEPRINT.md §6.2's remaining
    # categories (scenario/risk/rv/robustness/adversarial). Ticket T21 added
    # 5 holdout cases (BLUEPRINT.md §10) -- a separate tag, deliberately not
    # folded into any existing category (see evals/README.md's "Holdout set"
    # section: these 5 are measured once and never re-tuned, so this test's
    # own count must not become a place that quietly gets "corrected" if a
    # holdout case's spec is ever adjusted after seeing its result -- that
    # would itself violate the rule).
    cases = load_cases(CASES_DIR)
    # ADR-008 added 6 `trade` cases and replaced two holdout cases whose premise the
    # whole-trade tools made false (kept under evals/cases/retired/).
    # Then one pricing case (copula/normal gap) and one rv case (carry break-even).
    # ADR-011 added 7 `public` cases and replaced two holdout cases that had inspired tools.
    assert len(cases) == 56

    by_tag = {
        "lookup": 5,
        "pricing": 6,
        "scenario": 8,
        "risk": 5,
        "rv": 6,
        "robustness": 5,
        "adversarial": 3,
        "holdout": 5,
        "trade": 6,
        "public": 7,
    }
    for tag, expected_count in by_tag.items():
        matching = [c for c in cases if tag in c.tags]
        assert len(matching) == expected_count, tag

    assert len({c.id for c in cases}) == len(cases)  # all ids unique


def test_implied_correlation_query_quotes_the_current_reference_premium():
    """The premium is typed in the query, so a pricer change can leave it stale."""
    [case] = load_cases(CASES_DIR, ids=["pricing_implied_correlation_roundtrip"])
    premium_bp = load_fixtures()["spread_option_5y_strike0_rho65_copula_premium_bp"]
    assert f"{premium_bp:.1f}bp" in case.query
