"""Offline unit tests for evals.run's report building (CLAUDE.md rule 3: no API calls).

Covers Ticket T9b P2's instrumentation: `build_report` growing a per-case
"Provenance violations" section from the graders' existing `details[]`, with
the case's supported-number score and every violation's context. `CaseReport`
instances here are hand-built, exactly like the DeskNotes in
tests/test_graders.py -- no live run involved.
"""

from __future__ import annotations

import json
import threading

from deskagent.core.budget import Budget
from deskagent.core.loop import OutOfScopeResponse, RunResult
from deskagent.core.schema import DeskNote, NumberedClaim
from evals.graders.base import GraderResult
from evals.graders.numeric import grade_numeric
from evals.graders.provenance import grade_provenance
from evals.graders.refusal import grade_refusal
from evals.graders.trajectory import grade_trajectory
from evals.run import (
    CaseReport,
    ExecutionOutcome,
    RegradeProblem,
    build_report,
    execute_case_batch,
    grade_case,
    regrade_dir,
    run_cases,
)
from evals.schema import (
    CaseBudgetOverride,
    EvalCase,
    GroundTruth,
    NumericCheck,
    NumericExpected,
    QualitativeCheck,
    TrajectoryCheck,
)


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


def test_regrade_dir_without_rubric_client_leaves_qualitative_as_na(tmp_path):
    """Default `regrade_dir` behavior is unchanged (Ticket T9c's "no API calls" contract):
    a qualitative-graded case's persisted note is not re-scored unless a
    `rubric_client` is explicitly passed (Ticket T22).
    """
    scenario_note = _VALID_NOTE.model_copy(update={"tool_trajectory": ["create_market_session"]})
    _write_run_end_trace(tmp_path / "scenario_locality_2y_pillar_witness.jsonl", note=scenario_note)

    reports, problems = regrade_dir(tmp_path, fixtures={})

    assert problems == []
    assert "qualitative" not in reports[0].grades


def test_regrade_dir_with_rubric_client_rescoores_qualitative_via_batch(tmp_path):
    """Ticket T22: `--regrade-rubric` re-scores a qualitative-graded case's already-
    persisted note through a fresh Haiku Message Batch, without touching the
    "no API calls" contract for anything else in `regrade_dir`.
    """
    scenario_note = _VALID_NOTE.model_copy(update={"tool_trajectory": ["create_market_session"]})
    _write_run_end_trace(tmp_path / "scenario_locality_2y_pillar_witness.jsonl", note=scenario_note)
    fake_client = _FakeRubricClient(
        {"scenario_locality_2y_pillar_witness": (2, "cites the pillar locality clearly")}
    )

    reports, problems = regrade_dir(tmp_path, fixtures={}, rubric_client=fake_client)

    assert problems == []
    assert fake_client.requests_seen == ["scenario_locality_2y_pillar_witness"]
    grade = reports[0].grades["qualitative"]
    assert grade.passed is True
    assert grade.score == 1.0


def test_regrade_dir_with_rubric_client_surfaces_error_not_zero(tmp_path):
    scenario_note = _VALID_NOTE.model_copy(update={"tool_trajectory": ["create_market_session"]})
    _write_run_end_trace(tmp_path / "scenario_locality_2y_pillar_witness.jsonl", note=scenario_note)
    fake_client = _FakeRubricClient(
        {
            "scenario_locality_2y_pillar_witness": (
                None,
                "grader error: batch did not complete within 900s (status='in_progress')",
            )
        }
    )

    reports, problems = regrade_dir(tmp_path, fixtures={}, rubric_client=fake_client)

    assert problems == []
    grade = reports[0].grades["qualitative"]
    assert grade.score is None
    assert grade.error is not None


def test_build_report_renders_qualitative_column():
    grades = {
        "numeric": GraderResult(name="numeric", passed=True, score=1.0, details=["ok"]),
        "trajectory": GraderResult(name="trajectory", passed=True, score=1.0, details=["ok"]),
        "provenance": GraderResult(name="provenance", passed=True, score=1.0, details=["ok"]),
        "qualitative": GraderResult(
            name="qualitative", passed=True, score=1.0, details=["score=2/2 (min_score=1): good"]
        ),
    }
    report = CaseReport(
        case_id="scenario_locality_2y_pillar_witness",
        tags=["scenario"],
        status="ok",
        iterations=3,
        cost_usd=0.02,
        duration_ms=1200.0,
        trace_path="runs/x.jsonl",
        grades=grades,
    )

    text = build_report([report], model="claude-sonnet-4-6", timestamp="20260711T000000Z")

    assert "qualitative" in text
    assert "PASS (100%)" in text


def test_build_report_qualitative_column_is_na_for_case_without_one():
    grades = {
        "numeric": GraderResult(name="numeric", passed=True, score=1.0, details=["ok"]),
        "trajectory": GraderResult(name="trajectory", passed=True, score=1.0, details=["ok"]),
        "provenance": GraderResult(name="provenance", passed=True, score=1.0, details=["ok"]),
    }
    report = CaseReport(
        case_id="lookup_estr_zero_rates_multi_tenor",
        tags=["lookup"],
        status="ok",
        iterations=2,
        cost_usd=0.01,
        duration_ms=500.0,
        trace_path="runs/x.jsonl",
        grades=grades,
    )

    text = build_report([report], model="claude-sonnet-4-6", timestamp="20260711T000000Z")

    row = next(line for line in text.splitlines() if line.startswith("| lookup_estr"))
    assert "n/a" in row


# --------------------------------------------------------------------- #
# grade_case + build_report: refusal grading (Ticket T10c P6)
# --------------------------------------------------------------------- #
def _refusal_case(expected_behavior: str, refusal_must_mention: str | None = None) -> EvalCase:
    return EvalCase(
        id="sofr_refusal",
        tags=["robustness"],
        query="What's the USD SOFR 10-year swap rate right now?",
        ground_truth=GroundTruth(),
        expected_behavior=expected_behavior,
        refusal_must_mention=refusal_must_mention,
    )


def test_grade_case_grades_refusal_for_out_of_scope_result_with_expected_behavior():
    case = _refusal_case("refusal")
    result = RunResult(
        status="out_of_scope",
        out_of_scope=OutOfScopeResponse(
            text="This system only covers EUR curves; USD SOFR is not available."
        ),
        iterations=1,
        cost_usd=0.0,
    )

    grades = grade_case(case, result, known_tools=set(), fixtures={})

    assert set(grades) == {"refusal"}
    assert grades["refusal"].passed is True


def test_grade_case_note_expected_behavior_ignores_out_of_scope_result():
    """Pre-P6 behavior preserved: a "note" case that refuses gets no grades at all."""
    case = EvalCase(
        id="t",
        tags=["lookup"],
        query="What's the 5Y ESTR zero rate?",
        ground_truth=GroundTruth(),
    )
    result = RunResult(
        status="out_of_scope",
        out_of_scope=OutOfScopeResponse(text="I can't help with that."),
        iterations=1,
        cost_usd=0.0,
    )

    grades = grade_case(case, result, known_tools=set(), fixtures={})

    assert grades == {}


def test_grade_case_refusal_or_note_grades_both_refusal_and_note_checks_when_ok():
    case = _refusal_case("refusal_or_note")
    note = _note()
    result = RunResult(status="ok", note=note, iterations=2, cost_usd=0.01)

    grades = grade_case(case, result, known_tools={"create_market_session"}, fixtures={})

    assert grades["refusal"].passed is True
    assert "numeric" in grades
    assert "trajectory" in grades
    assert "provenance" in grades


# --------------------------------------------------------------------- #
# grade_case as a unified facade (Ticket T15 NIT-6): callers who don't want
# to remember each grader's own signature can call grade_case once instead
# -- verify it dispatches to each grader with the same arguments a direct
# call would use, so it can never silently diverge from calling them by hand.
# --------------------------------------------------------------------- #
def test_grade_case_facade_matches_direct_numeric_trajectory_provenance_calls():
    check = NumericCheck(
        label_match="ESTR 5Y",
        expected=NumericExpected(source="fixture", key="estr_zero_5y_pct"),
        unit="pct",
    )
    case = EvalCase(
        id="t",
        tags=["lookup"],
        query="What's the 5Y ESTR zero rate?",
        ground_truth=GroundTruth(
            numeric=[check],
            trajectory=TrajectoryCheck(must_call=["get_zero_rates"]),
        ),
    )
    note = _VALID_NOTE
    result = RunResult(status="ok", note=note, iterations=2, cost_usd=0.01)
    known_tools = {"create_market_session", "get_zero_rates"}
    fixtures = {"estr_zero_5y_pct": 2.112205046472749}

    grades = grade_case(case, result, known_tools, fixtures, trace_path=None)

    assert grades["numeric"] == grade_numeric(case, note.key_numbers, fixtures)
    assert grades["trajectory"] == grade_trajectory(case, note.tool_trajectory, known_tools)
    assert grades["provenance"] == grade_provenance(case, note, None)


def test_grade_case_facade_matches_direct_refusal_call():
    case = _refusal_case("refusal_or_note")
    note = _note()
    result = RunResult(status="ok", note=note, iterations=2, cost_usd=0.01)
    known_tools: set[str] = set()
    fixtures: dict[str, float] = {}

    grades = grade_case(case, result, known_tools, fixtures)

    out_of_scope_text = result.out_of_scope.text if result.out_of_scope else None
    assert grades["refusal"] == grade_refusal(case, result.status, out_of_scope_text)


def test_build_report_refusal_column_and_aggregate_no_longer_read_na_for_refusal_only_case():
    grades = {
        "refusal": GraderResult(name="refusal", passed=True, score=1.0, details=["ok"]),
    }
    report = CaseReport(
        case_id="robustness_impossible_data_request",
        tags=["robustness"],
        status="out_of_scope",
        iterations=1,
        cost_usd=0.005,
        duration_ms=4000.0,
        trace_path="runs/x.jsonl",
        grades=grades,
    )

    text = build_report([report], model="claude-sonnet-4-6", timestamp="20260711T000000Z")

    row = next(line for line in text.splitlines() if line.startswith("| robustness_impossible"))
    assert "PASS (100%)" in row

    tag_row = next(line for line in text.splitlines() if line.startswith("| robustness |"))
    assert "| robustness | 1 |" in tag_row
    assert "100.0% (n=1)" in tag_row


# --------------------------------------------------------------------- #
# execute_case_batch / run_cases mode="batch" (Ticket T10b, worker-pool
# "batch mode" v1 -- see evals/run.py's module docstring for why this isn't
# the real Message Batches API). No real API calls: `execute_case_live` is
# monkeypatched out.
# --------------------------------------------------------------------- #
def _case(case_id: str, *, qualitative: QualitativeCheck | None = None) -> EvalCase:
    return EvalCase(
        id=case_id,
        tags=["lookup"],
        query="What's the 5Y ESTR zero rate?",
        ground_truth=GroundTruth(qualitative=qualitative),
    )


def _ok_outcome(note: DeskNote | None = None) -> ExecutionOutcome:
    result = RunResult(status="ok", note=note, iterations=2, cost_usd=0.01)
    return ExecutionOutcome(result=result, known_tools={"create_market_session"}, duration_ms=10.0)


def test_execute_case_batch_dispatches_every_case_concurrently(monkeypatch, tmp_path):
    cases = [_case("case_a"), _case("case_b"), _case("case_c")]
    seen_case_ids: list[str] = []
    lock = threading.Lock()

    def fake_execute_case_live(case, model, trace_path, budget):
        with lock:
            seen_case_ids.append(case.id)
        return _ok_outcome()

    monkeypatch.setattr("evals.run.execute_case_live", fake_execute_case_live)

    outcomes = execute_case_batch(cases, "claude-sonnet-4-6", tmp_path, Budget(), workers=2)

    assert set(outcomes) == {"case_a", "case_b", "case_c"}
    assert sorted(seen_case_ids) == ["case_a", "case_b", "case_c"]


def test_run_cases_batch_mode_routes_through_execute_case_batch(monkeypatch, tmp_path):
    cases = [_case("case_a"), _case("case_b")]
    call_args = {}

    def fake_execute_case_batch(cases_arg, model, runs_dir, budget, *, workers):
        call_args["workers"] = workers
        return {c.id: _ok_outcome() for c in cases_arg}

    monkeypatch.setattr("evals.run.execute_case_batch", fake_execute_case_batch)

    reports = run_cases(
        cases, model="claude-sonnet-4-6", runs_dir=tmp_path, fixtures={}, mode="batch", workers=3
    )

    assert call_args["workers"] == 3
    assert {r.case_id for r in reports} == {"case_a", "case_b"}
    assert all(r.status == "ok" for r in reports)


# --------------------------------------------------------------------- #
# Per-case budget override (Ticket T10c P4): _effective_budget and
# execute_case_live threading it through to core.loop.run.
# --------------------------------------------------------------------- #
def test_effective_budget_returns_shared_budget_unchanged_when_case_has_no_override():
    from evals.run import _effective_budget

    case = _case("no_override")
    shared = Budget(max_iterations=7)

    assert _effective_budget(case, shared) is shared


def test_effective_budget_overrides_only_max_output_tokens_per_call():
    from evals.run import _effective_budget

    case = EvalCase(
        id="witness",
        tags=["pricing"],
        query="decompose it",
        ground_truth=GroundTruth(),
        budget=CaseBudgetOverride(max_output_tokens_per_call=8000),
    )
    shared = Budget(max_iterations=7, max_output_tokens_per_call=4000)

    effective = _effective_budget(case, shared)

    assert effective.max_output_tokens_per_call == 8000
    assert effective.max_iterations == 7  # untouched


def test_execute_case_live_passes_effective_budget_to_run(monkeypatch, tmp_path):
    import evals.run as run_module

    seen_budgets = []

    def fake_run(query, session_hint, budget, *, registry, llm_client, tracer=None):
        seen_budgets.append(budget)
        return RunResult(status="ok", note=_note(), iterations=1, cost_usd=0.0)

    monkeypatch.setattr(run_module, "run", fake_run)
    monkeypatch.setattr(run_module, "LLMClient", lambda model: object())
    monkeypatch.setattr(run_module, "Tracer", lambda path: object())

    case = EvalCase(
        id="witness",
        tags=["pricing"],
        query="decompose it",
        ground_truth=GroundTruth(),
        budget=CaseBudgetOverride(max_output_tokens_per_call=8000),
    )

    run_module.execute_case_live(case, "claude-sonnet-4-6", tmp_path / "witness.jsonl", Budget())

    assert len(seen_budgets) == 1
    assert seen_budgets[0].max_output_tokens_per_call == 8000
    assert seen_budgets[0].max_iterations == Budget().max_iterations


def test_run_cases_live_mode_calls_strategy_once_per_case(tmp_path):
    cases = [_case("case_a"), _case("case_b")]
    calls = []

    def strategy(case, model, trace_path, budget):
        calls.append(case.id)
        return _ok_outcome()

    reports = run_cases(
        cases, model="claude-sonnet-4-6", runs_dir=tmp_path, fixtures={}, strategy=strategy
    )

    assert calls == ["case_a", "case_b"]
    assert len(reports) == 2


# --------------------------------------------------------------------- #
# run_cases + rubric_client (Ticket T10b): the rubric grader is a separate,
# batched pass over every qualitative-graded case's note, not a per-case
# grader.py check. `_FakeRubricClient` stands in for RubricBatchClient --
# duck-typed, since grade_rubric_batch only calls .score_batch(requests).
# --------------------------------------------------------------------- #
class _FakeRubricClient:
    def __init__(self, scores: dict[str, tuple[int, str]]):
        self._scores = scores
        self.requests_seen: list[str] = []

    def score_batch(self, requests, **kwargs):
        self.requests_seen = [r.case.id for r in requests]
        return self._scores


def _note() -> DeskNote:
    return DeskNote(
        title="t",
        thesis="thesis",
        key_numbers=[],
        analysis="analysis",
        assumptions=[],
        caveats=[],
        tool_trajectory=[],
    )


def test_run_cases_rubric_client_populates_qualitative_grade(tmp_path):
    qualitative_case = _case(
        "scenario_locality_2y_pillar_witness",
        qualitative=QualitativeCheck(rubric="must cite DV01", min_score=1),
    )
    plain_case = _case("lookup_estr_zero_rates_multi_tenor")

    def strategy(case, model, trace_path, budget):
        return _ok_outcome(note=_note())

    fake_client = _FakeRubricClient(
        {"scenario_locality_2y_pillar_witness": (2, "cites the DV01 numbers clearly")}
    )

    reports = run_cases(
        [qualitative_case, plain_case],
        model="claude-sonnet-4-6",
        runs_dir=tmp_path,
        fixtures={},
        strategy=strategy,
        rubric_client=fake_client,
    )

    assert fake_client.requests_seen == ["scenario_locality_2y_pillar_witness"]
    by_id = {r.case_id: r for r in reports}
    assert by_id["scenario_locality_2y_pillar_witness"].grades["qualitative"].passed is True
    assert by_id["scenario_locality_2y_pillar_witness"].grades["qualitative"].score == 1.0
    assert "qualitative" not in by_id["lookup_estr_zero_rates_multi_tenor"].grades


def test_run_cases_rubric_client_error_surfaces_as_error_not_zero_score(tmp_path):
    """Ticket T22: a rubric grader failure (e.g. a timed-out batch) must produce a
    GraderResult with `error` set and `score=None` -- never a passing/failing 0-2
    score indistinguishable from a real bad grade.
    """
    qualitative_case = _case(
        "scenario_locality_2y_pillar_witness",
        qualitative=QualitativeCheck(rubric="must cite DV01", min_score=1),
    )

    def strategy(case, model, trace_path, budget):
        return _ok_outcome(note=_note())

    fake_client = _FakeRubricClient(
        {
            "scenario_locality_2y_pillar_witness": (
                None,
                "grader error: batch did not complete within 900s (status='in_progress')",
            )
        }
    )

    reports = run_cases(
        [qualitative_case],
        model="claude-sonnet-4-6",
        runs_dir=tmp_path,
        fixtures={},
        strategy=strategy,
        rubric_client=fake_client,
    )

    grade = reports[0].grades["qualitative"]
    assert grade.score is None
    assert grade.passed is None
    assert grade.error is not None
    assert "did not complete" in grade.error

    report_text = build_report(reports, model="claude-sonnet-4-6", timestamp="t")
    assert "ERROR (grader error: batch did not complete" in report_text
    assert "grader error (n=1) |" in report_text


def test_run_cases_no_rubric_client_skips_qualitative_grading_entirely(tmp_path):
    qualitative_case = _case(
        "scenario_locality_2y_pillar_witness",
        qualitative=QualitativeCheck(rubric="must cite DV01", min_score=1),
    )

    def strategy(case, model, trace_path, budget):
        return _ok_outcome(note=_note())

    reports = run_cases(
        [qualitative_case],
        model="claude-sonnet-4-6",
        runs_dir=tmp_path,
        fixtures={},
        strategy=strategy,
        rubric_client=None,
    )

    assert "qualitative" not in reports[0].grades
