"""Offline unit tests for evals.run's report building (CLAUDE.md rule 3: no API calls).

Covers Ticket T9b P2's instrumentation: `build_report` growing a per-case
"Provenance violations" section from the graders' existing `details[]`, with
the case's supported-number score and every violation's context. `CaseReport`
instances here are hand-built, exactly like the DeskNotes in
tests/test_graders.py -- no live run involved.
"""

from __future__ import annotations

import json

from deskagent.core.schema import DeskNote, NumberedClaim
from evals.graders.base import GraderResult
from evals.run import CaseReport, RegradeProblem, build_report, regrade_dir


def _report(case_id: str, *, provenance: GraderResult, tags: list[str] | None = None) -> CaseReport:
    grades = {
        "numeric": GraderResult(name="numeric", passed=True, score=1.0, details=["ok"]),
        "trajectory": GraderResult(name="trajectory", passed=True, score=1.0, details=["ok"]),
        "provenance": provenance,
    }
    return CaseReport(
        case_id=case_id,
        tags=tags or ["lookup"],
        status="ok",
        iterations=2,
        cost_usd=0.01,
        duration_ms=500.0,
        trace_path=f"runs/{case_id}.jsonl",
        grades=grades,
    )


def test_report_has_no_provenance_violations_section_when_all_cases_pass():
    passing = GraderResult(
        name="provenance", passed=True, score=1.0, details=["all 2 extracted number(s) supported"]
    )
    reports = [_report("case_a", provenance=passing)]

    text = build_report(reports, model="claude-sonnet-4-6", timestamp="20260709T000000Z")

    assert "## Provenance violations" not in text


def test_report_lists_violation_details_and_context_per_failing_case():
    failing = GraderResult(
        name="provenance",
        passed=False,
        score=0.5,
        details=[
            "unsupported_number: '47' (unit=bp) in context: ...roughly 47bp above the 2Y "
            "point, which we estimate from curve shape..."
        ],
    )
    passing = GraderResult(name="provenance", passed=True, score=1.0, details=["ok"])
    reports = [
        _report("case_fails", provenance=failing),
        _report("case_passes", provenance=passing),
    ]

    text = build_report(reports, model="claude-sonnet-4-6", timestamp="20260709T000000Z")

    assert "## Provenance violations" in text
    assert "### case_fails (50% supported)" in text
    assert "case_passes" not in text.split("## Provenance violations")[1]
    assert "unsupported_number: '47' (unit=bp)" in text
    assert "roughly 47bp above the 2Y point" in text


def test_report_omits_violations_section_for_a_case_with_no_grades_at_all():
    # grade_case (evals/run.py) returns an empty grades dict when a run
    # didn't reach status="ok" (error/out_of_scope) -- never a partial dict
    # with some grader keys missing and others present.
    ungraded = CaseReport(
        case_id="case_errored",
        tags=["lookup"],
        status="error",
        iterations=1,
        cost_usd=0.0,
        duration_ms=100.0,
        trace_path="runs/case_errored.jsonl",
        grades={},
        note_error="Messages API call failed",
    )

    text = build_report([ungraded], model="claude-sonnet-4-6", timestamp="20260709T000000Z")

    assert "## Provenance violations" not in text


# --------------------------------------------------------------------- #
# regrade_dir (Ticket T9c): re-grade persisted notes, no API calls
# --------------------------------------------------------------------- #

_VALID_NOTE = DeskNote(
    title="ESTR zero rates",
    thesis="The ESTR zero rates are 1.87% (2Y), 2.11% (5Y), 2.37% (10Y), 2.42% (30Y).",
    key_numbers=[
        NumberedClaim(label="ESTR 2Y", value=1.87, unit="pct", source_tool_call="call_1"),
        NumberedClaim(label="ESTR 5Y", value=2.11, unit="pct", source_tool_call="call_1"),
        NumberedClaim(label="ESTR 10Y", value=2.37, unit="pct", source_tool_call="call_1"),
        NumberedClaim(label="ESTR 30Y", value=2.42, unit="pct", source_tool_call="call_1"),
    ],
    analysis="Pulled directly from get_zero_rates.",
    assumptions=[],
    caveats=[],
    tool_trajectory=["create_market_session", "get_zero_rates"],
)


def _write_run_end_trace(
    path, *, status="ok", note: DeskNote | None = None, include_note_key: bool = True
) -> None:
    """Write a minimal one-event trace file: just the `run_end` event `regrade_dir` reads.

    `include_note_key=False` simulates a pre-T9c trace (no "note" key at
    all) to test the "predates note persistence" path.
    """
    event = {
        "type": "run_end",
        "ts": "2026-07-09T00:00:00+00:00",
        "status": status,
        "iterations": 2,
        "cost_usd": 0.01,
        "duration_ms": 500.0,
    }
    if include_note_key:
        event["note"] = note.model_dump(mode="json") if note is not None else None
        event["out_of_scope"] = None
    path.write_text(json.dumps(event) + "\n")


def test_regrade_dir_grades_a_trace_with_a_persisted_note(tmp_path):
    _write_run_end_trace(tmp_path / "lookup_estr_zero_rates_multi_tenor.jsonl", note=_VALID_NOTE)

    reports, problems = regrade_dir(tmp_path, fixtures={})

    assert problems == []
    assert len(reports) == 1
    assert reports[0].case_id == "lookup_estr_zero_rates_multi_tenor"
    assert reports[0].status == "ok"
    assert "trajectory" in reports[0].grades
    assert reports[0].grades["trajectory"].passed


def test_regrade_dir_reports_legacy_trace_without_note_key(tmp_path):
    _write_run_end_trace(
        tmp_path / "lookup_estr_zero_rates_multi_tenor.jsonl", include_note_key=False
    )

    reports, problems = regrade_dir(tmp_path, fixtures={})

    assert reports == []
    assert len(problems) == 1
    assert problems[0] == RegradeProblem(
        "lookup_estr_zero_rates_multi_tenor",
        "no persisted notes in this run dir -- predates note persistence",
    )


def test_regrade_dir_reports_unknown_case_id(tmp_path):
    _write_run_end_trace(tmp_path / "not_a_real_case_id.jsonl", note=_VALID_NOTE)

    reports, problems = regrade_dir(tmp_path, fixtures={})

    assert reports == []
    assert len(problems) == 1
    assert problems[0].case_id == "not_a_real_case_id"
    assert "not found" in problems[0].reason


def test_regrade_dir_reports_trace_with_no_run_end_event(tmp_path):
    trace_path = tmp_path / "lookup_estr_zero_rates_multi_tenor.jsonl"
    event = {"type": "run_start", "ts": "2026-07-09T00:00:00+00:00"}
    trace_path.write_text(json.dumps(event) + "\n")

    reports, problems = regrade_dir(tmp_path, fixtures={})

    assert reports == []
    assert len(problems) == 1
    assert "no run_end event" in problems[0].reason


def test_regrade_dir_handles_error_and_out_of_scope_statuses_without_crashing(tmp_path):
    _write_run_end_trace(tmp_path / "lookup_estr_zero_rates_multi_tenor.jsonl", status="error")

    reports, problems = regrade_dir(tmp_path, fixtures={})

    assert problems == []
    assert len(reports) == 1
    assert reports[0].status == "error"
    assert reports[0].grades == {}
