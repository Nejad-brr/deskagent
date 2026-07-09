"""Offline unit tests for evals.run's report building (CLAUDE.md rule 3: no API calls).

Covers Ticket T9b P2's instrumentation: `build_report` growing a per-case
"Provenance violations" section from the graders' existing `details[]`, with
the case's supported-number score and every violation's context. `CaseReport`
instances here are hand-built, exactly like the DeskNotes in
tests/test_graders.py -- no live run involved.
"""

from __future__ import annotations

from evals.graders.base import GraderResult
from evals.run import CaseReport, build_report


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
