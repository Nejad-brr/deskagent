"""Eval runner (BLUEPRINT.md §6.4, Ticket T9).

Loads cases (by tags or explicit ids), executes each one through the agent
loop, grades the resulting DeskNote with the deterministic graders
(evals/graders/), and writes a per-run scorecard.

Execution is a swappable strategy (`ExecuteCaseFn`): Ticket T9 implemented
`execute_case_live` (one interactive `core.loop.run()` call per case,
mirroring `deskagent ask`). Ticket T10b adds `execute_case_batch` for
BLUEPRINT.md §3.4 point 4's "batch mode" -- but NOT via the real Message
Batches API: that API is a single-turn, submit-and-poll request/response
shape, and the agent loop is multi-turn (tool_use round-trips, a variable
number of Messages API calls per case depending on how many tools the model
decides to call). There is no way to express "call this tool, see the
result, decide the next call" inside one Batches API request. So
`execute_case_batch` is a bounded worker-pool of ordinary, interactive
`execute_case_live` calls run concurrently (`concurrent.futures.ThreadPoolExecutor`,
default 4 workers) -- "batch mode" v1 means "run the cases in parallel", not
"submit them to the Batches API". This is documented here rather than forced,
because bending the agent loop's architecture to fit a single-turn API would
be a worse trade than being honest about the mismatch (CLAUDE.md's
scope-discipline rule). The rubric grader (evals/graders/rubric.py) is
genuinely single-turn, and can use the real Message Batches API -- but
(Ticket T23 / ADR-006) does not by default: that API has no latency SLA
(empirically confirmed to take 7.5+ hours for a single trivial request), so
the default transport is a plain synchronous `messages.create` call per
case, with `--rubric-transport batch` as an explicit, non-default opt-in.

CLAUDE.md rule 3 / this ticket's scope (item 7): this module is never
invoked in live mode by an automated agent -- only `--dry-run` (load +
validate cases and fixtures, no API calls) is safe to run unattended. A
human runs `python -m evals.run --tags ...` for the first live pass.
`--provenance-debug CASE_ID` (Ticket T9b P2) also makes a live call (it runs
the named case through `execute_case_live` and dumps the resulting note's
provenance classification instead of grading it) -- same live-mode caution
applies. `--regrade DIR` (Ticket T9c) is the exception: it re-grades an
existing run directory's persisted `run_end.note` events with the current
graders and makes no API calls at all, so it is safe to run unattended --
the whole point is measuring a grader change for free against
already-collected model output.
"""

from __future__ import annotations

import json
import statistics
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable, Literal

import typer
from pydantic import BaseModel, ConfigDict

from deskagent.core.budget import Budget
from deskagent.core.llm import DEFAULT_MODEL, LLMClient
from deskagent.core.loop import OutOfScopeResponse, RunResult, run, try_recover_desk_note_from_text
from deskagent.core.schema import DeskNote
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import register_eurates_tools
from deskagent.tracing.tracer import Tracer
from evals.fixtures.build import VALUES_PATH
from evals.fixtures.public_day import KEY_PREFIX, load_public_values
from evals.graders import (
    DEFAULT_BATCH_TIMEOUT_S,
    DEFAULT_RUBRIC_TRANSPORT,
    GraderResult,
    RubricBatchClient,
    RubricRequest,
    RubricTransport,
    format_debug_dump,
    grade_disclosure,
    grade_numeric,
    grade_provenance,
    grade_refusal,
    grade_rubric_batch,
    grade_trajectory,
)
from evals.schema import EvalCase, load_cases

DEFAULT_BATCH_WORKERS = 4

RUNS_DIR = Path(__file__).resolve().parent / "runs"

app = typer.Typer(add_completion=False, no_args_is_help=True)


def load_fixtures(path: Path | None = None) -> dict[str, float]:
    """`evals/fixtures/values.json`'s key -> value map, plus the local real-market values if built.

    The `public_*` values are never committed (ADR-011), so they are missing on a machine that
    did not build them: `_unresolved_keys` catches that before anything is spent.
    """
    path = path if path is not None else VALUES_PATH
    payload = json.loads(path.read_text())
    return {**payload["values"], **load_public_values()}


def _unresolved_keys(cases: list[EvalCase], fixtures: dict[str, float]) -> list[str]:
    """One line per expected value of `cases` that `fixtures` does not have."""
    problems = []
    for case in cases:
        for check in case.ground_truth.numeric:
            key = check.expected.key
            if key not in fixtures:
                fix = (
                    " -- run `python -m evals.fixtures.build --public` first"
                    if key.startswith(KEY_PREFIX)
                    else ""
                )
                problems.append(f"{case.id}: fixture key {key!r} not found{fix}")
    return problems


@dataclass(frozen=True)
class ExecutionOutcome:
    """What one case execution strategy hands back to `run_cases` for grading.

    `known_tools` is the set of tool names actually registered for this
    run -- the trajectory grader's hallucinated-tool check needs it, and
    it can differ in principle from one strategy/model to another.
    """

    result: RunResult
    known_tools: set[str]
    duration_ms: float


ExecuteCaseFn = Callable[[EvalCase, str, Path, Budget], ExecutionOutcome]


def _effective_budget(case: EvalCase, budget: Budget) -> Budget:
    """`budget`, with any field `case.budget` overrides applied (Ticket T10c P4).

    The global default stays untouched for every case that doesn't set a
    `budget:` block -- this only ever widens a single named field for the one
    case that opts in, never raises the shared default itself (CLAUDE.md rule
    10: budgets aren't raised globally to make a test pass).
    """
    if case.budget is None or case.budget.max_output_tokens_per_call is None:
        return budget
    return budget.model_copy(
        update={"max_output_tokens_per_call": case.budget.max_output_tokens_per_call}
    )


def execute_case_live(
    case: EvalCase, model: str, trace_path: Path, budget: Budget
) -> ExecutionOutcome:
    """Run one case through a real, interactive `core.loop.run()` call.

    Fresh `ToolRegistry` + `SessionStore` per case (via `register_eurates_tools`)
    so cases never share a market session -- matching how `deskagent ask`
    starts a query with no prior session unless one is passed explicitly.
    """
    registry = ToolRegistry()
    register_eurates_tools(registry)
    llm_client = LLMClient(model=model)
    tracer = Tracer(trace_path)
    known_tools = {schema["name"] for schema in registry.export_schemas()}
    case_budget = _effective_budget(case, budget)

    start = time.perf_counter()
    result = run(
        case.query, None, case_budget, registry=registry, llm_client=llm_client, tracer=tracer
    )
    duration_ms = (time.perf_counter() - start) * 1000

    return ExecutionOutcome(result=result, known_tools=known_tools, duration_ms=duration_ms)


def execute_case_batch(
    cases: list[EvalCase],
    model: str,
    runs_dir: Path,
    budget: Budget,
    *,
    workers: int = DEFAULT_BATCH_WORKERS,
) -> dict[str, ExecutionOutcome]:
    """ "Batch mode" v1 (Ticket T10b): run every case in `cases` concurrently.

    NOT the Message Batches API -- see this module's docstring for why the
    multi-turn agent loop can't use it. Each case still goes through
    `execute_case_live` (its own independent `core.loop.run()` call, its own
    trace file, its own fresh session/registry), just dispatched to a
    `ThreadPoolExecutor` of `workers` threads instead of run one at a time.
    `LLMClient`/`anthropic.Anthropic` are safe to use concurrently from
    multiple threads (the underlying `httpx` client is), so no locking is
    needed beyond each case's own independent state.

    `workers` bounds concurrent API calls to stay within Anthropic's rate
    limits and this project's own cost-consciousness (CLAUDE.md rule 10) --
    3-4 is the ticket's own suggested range; higher risks 429s that
    `LLMClient`'s retry-with-backoff would then have to absorb across every
    concurrent case at once.

    Returns `{case_id: ExecutionOutcome}` -- a dict, not a list, since
    `ThreadPoolExecutor.as_completed` yields results out of submission order
    and callers need to re-associate each outcome with its case afterward.
    """
    outcomes: dict[str, ExecutionOutcome] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        future_to_case_id = {
            pool.submit(
                execute_case_live, case, model, runs_dir / f"{case.id}.jsonl", budget
            ): case.id
            for case in cases
        }
        for future in as_completed(future_to_case_id):
            case_id = future_to_case_id[future]
            outcomes[case_id] = future.result()
    return outcomes


class CaseReport(BaseModel):
    """Graded outcome of one case, ready for `build_report`."""

    model_config = ConfigDict(extra="forbid")

    case_id: str
    tags: list[str]
    status: Literal["ok", "out_of_scope", "error"]
    iterations: int
    cost_usd: float
    duration_ms: float
    trace_path: str
    grades: dict[str, GraderResult] = {}
    note_error: str | None = None


def grade_case(
    case: EvalCase,
    result: RunResult,
    known_tools: set[str],
    fixtures: dict[str, float],
    trace_path: Path | None = None,
) -> dict[str, GraderResult]:
    """Apply the deterministic graders that apply to `case`/`result`.

    The three note graders (numeric/trajectory/provenance) run only when
    `result.status == "ok"` and a DeskNote exists -- unchanged pre-P6
    behavior. The refusal grader (Ticket T10c P6) runs instead/in addition
    whenever `case.expected_behavior` isn't the default `"note"`: a
    `refusal`/`refusal_or_note` case is graded even when `result.status ==
    "out_of_scope"`, which is exactly the gap this ticket closes -- before
    P6, such a case produced an empty dict here and vanished from every
    `build_report` aggregate ("adversarial n=0"), indistinguishable from a
    case that was never run at all.

    `trace_path` (Ticket T13) is this case's own JSONL trace file, threaded
    into `grade_provenance` so its D1.2 trace-provenance check
    (`find_fabricated_claims`) has the run's real tool_call results to check
    `note.key_numbers` against -- both call sites below (`run_cases`,
    `regrade_dir`) always pass a real path. Defaults to `None` (D1.2 skipped,
    same as `grade_provenance` itself) only so offline tests that build a
    `CaseReport`/`RunResult` by hand without a trace file on disk keep working.
    """
    grades: dict[str, GraderResult] = {}

    if case.expected_behavior != "note":
        out_of_scope_text = result.out_of_scope.text if result.out_of_scope else None
        grades["refusal"] = grade_refusal(case, result.status, out_of_scope_text)

    if result.status == "ok" and result.note is not None:
        note = result.note
        grades["numeric"] = grade_numeric(case, note.key_numbers, fixtures)
        grades["trajectory"] = grade_trajectory(case, note.tool_trajectory, known_tools)
        grades["provenance"] = grade_provenance(case, note, trace_path)
        if (disclosure := grade_disclosure(case, note)) is not None:
            grades["disclosure"] = disclosure

    return grades


def _note_error(result: RunResult) -> str | None:
    """`CaseReport.note_error` for `result`: the error text, or the out-of-scope answer."""
    if result.status == "error":
        return result.error
    if result.status == "out_of_scope":
        return result.out_of_scope.text if result.out_of_scope else None
    return None


def _merge_rubric_grades(
    reports: list[CaseReport],
    requests: list[RubricRequest],
    rubric_client: RubricBatchClient,
) -> None:
    """Grade `requests` via one Message Batch and merge the results into `reports` in place.

    Shared by `run_cases` (live/batch execution) and `regrade_dir`'s opt-in
    `rubric_client` (Ticket T22): both build a `CaseReport` list and a
    parallel list of `RubricRequest`s for the qualitative-graded, `note`-bearing
    cases among them, then need the identical "score once, splice back by
    case_id" merge.
    """
    if not requests:
        return
    rubric_results = grade_rubric_batch(requests, client=rubric_client)
    for report in reports:
        if report.case_id in rubric_results:
            report.grades = {**report.grades, "qualitative": rubric_results[report.case_id]}


def run_cases(
    cases: list[EvalCase],
    *,
    model: str,
    runs_dir: Path,
    fixtures: dict[str, float],
    budget: Budget | None = None,
    strategy: ExecuteCaseFn = execute_case_live,
    mode: Literal["live", "batch"] = "live",
    workers: int = DEFAULT_BATCH_WORKERS,
    rubric_client: RubricBatchClient | None = None,
) -> list[CaseReport]:
    """Execute and grade every case in `cases`, one JSONL trace per case under `runs_dir`.

    `mode="live"` (default) executes `cases` one at a time via `strategy`
    (normally `execute_case_live`) -- unchanged from Ticket T9. `mode="batch"`
    ignores `strategy` and dispatches every case through `execute_case_batch`
    instead, `workers` at a time (see that function's docstring for why this
    is a worker pool over the interactive API, not the Message Batches API).

    `rubric_client`, when given, grades every case with a
    `ground_truth.qualitative` block (BLUEPRINT.md §6.3 #4) via ONE Message
    Batch submission covering every such case in this run (`evals/graders/rubric.py`)
    -- not per case. `None` (the default) skips rubric grading entirely, so
    every pre-T10b caller (and every offline test) keeps working with no API
    calls beyond the agent loop itself.
    """
    budget = budget if budget is not None else Budget()
    runs_dir.mkdir(parents=True, exist_ok=True)

    if mode == "batch":
        outcomes = execute_case_batch(cases, model, runs_dir, budget, workers=workers)
    else:
        outcomes = {
            case.id: strategy(case, model, runs_dir / f"{case.id}.jsonl", budget) for case in cases
        }

    reports = []
    rubric_requests: list[RubricRequest] = []
    for case in cases:
        outcome = outcomes[case.id]
        result = outcome.result
        trace_path = runs_dir / f"{case.id}.jsonl"
        grades = grade_case(case, result, outcome.known_tools, fixtures, trace_path)

        reports.append(
            CaseReport(
                case_id=case.id,
                tags=case.tags,
                status=result.status,
                iterations=result.iterations,
                cost_usd=result.cost_usd,
                duration_ms=outcome.duration_ms,
                trace_path=str(trace_path),
                grades=grades,
                note_error=_note_error(result),
            )
        )
        if case.ground_truth.qualitative is not None and result.status == "ok" and result.note:
            rubric_requests.append(RubricRequest(case=case, note=result.note))

    if rubric_client is not None:
        _merge_rubric_grades(reports, rubric_requests, rubric_client)

    return reports


@dataclass(frozen=True)
class RegradeProblem:
    """One trace file `regrade_dir` could not turn into a `CaseReport`, and why."""

    case_id: str
    reason: str


def _last_run_end_event(trace_path: Path) -> dict | None:
    """The last `run_end` event in `trace_path`, or None if the trace has none.

    A trace missing `run_end` entirely means the process was killed
    mid-run (Tracer's docstring: the file always reflects exactly how far a
    run got) -- `regrade_dir` reports that as a `RegradeProblem`, not a crash.
    """
    run_end = None
    for line in trace_path.read_text().splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if event.get("type") == "run_end":
            run_end = event
    return run_end


def _tool_call_names(trace_path: Path) -> list[str]:
    """Every dispatched tool name in `trace_path`'s `tool_call` events, in order.

    Used to reconstruct `DeskNote.tool_trajectory` when regrading recovers a
    note out of a persisted `out_of_scope` text (Ticket T10c P1,
    `try_recover_desk_note_from_text`): the model's own JSON always leaves
    tool_trajectory empty by convention, so a recovered note has nothing to
    copy it from except the trace's own tool_call events.
    """
    names = []
    for line in trace_path.read_text().splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if event.get("type") == "tool_call":
            names.append(event["name"])
    return names


def _reconstruct_run_result(run_end: dict, tool_trajectory: list[str]) -> RunResult:
    """Rebuild the `RunResult` `run_end` was traced from (Ticket T9c `--regrade`).

    Only reconstructs the fields graders/reporting need (`status`, `note`,
    `out_of_scope`, `iterations`, `cost_usd`) -- `run_end["error"]` was never
    persisted (T9c added `note`/`out_of_scope` only), so an "error" status
    regrades with `error=None`; `_note_error` and `grade_case` both already
    treat "no note" as "nothing to grade" for that status, so this loses no
    grading behavior.

    Ticket T10c P1: a `status="out_of_scope"` run_end is given one more
    chance before being accepted as out-of-scope -- `try_recover_desk_note_from_text`
    re-runs *today's* JSON-extraction/validation logic against the raw
    persisted text, using `tool_trajectory` (reconstructed by the caller from
    this same trace's tool_call events) to fill the recovered note's
    trajectory field. This is exactly how a parsing-logic fix (e.g. the P1
    multi-candidate extraction) turns a run that was misclassified as
    out-of-scope at run time into a gradable "ok" result on regrade, with no
    new API call: the raw model text was already captured, only the parsing
    logic changed.
    """
    note = None
    out_of_scope = None
    if run_end["status"] == "ok" and run_end.get("note") is not None:
        note = DeskNote.model_validate(run_end["note"])
    elif run_end["status"] == "out_of_scope" and run_end.get("out_of_scope") is not None:
        recovered = try_recover_desk_note_from_text(run_end["out_of_scope"], tool_trajectory)
        if recovered is not None:
            return RunResult(
                status="ok",
                note=recovered,
                iterations=run_end["iterations"],
                cost_usd=run_end["cost_usd"],
            )
        out_of_scope = OutOfScopeResponse(text=run_end["out_of_scope"])
    return RunResult(
        status=run_end["status"],
        note=note,
        out_of_scope=out_of_scope,
        iterations=run_end["iterations"],
        cost_usd=run_end["cost_usd"],
    )


def regrade_dir(
    run_dir: Path,
    fixtures: dict[str, float],
    *,
    rubric_client: RubricBatchClient | None = None,
) -> tuple[list[CaseReport], list[RegradeProblem]]:
    """Re-run the deterministic graders against every trace in `run_dir`, no API calls.

    Ticket T9c: `run_end["note"]` (persisted since the tracer change in this
    same ticket) is enough to rebuild a `RunResult` and re-grade it with
    whatever the *current* code of `evals/graders/` does -- the point is
    measuring a grader fix against real, previously-collected model output
    without spending anything on a fresh live run.

    Each `*.jsonl` file directly under `run_dir` is treated as one case's
    trace, keyed by its filename stem (`run_cases` names them `{case.id}.jsonl`).
    A file that can't be regraded (no `run_end` event at all, a `run_end`
    from before Ticket T9c with no `"note"` key, or a case id no longer in
    `evals/cases/`) is reported as a `RegradeProblem` instead of raising --
    one bad/legacy file must not abort regrading the rest of the directory.

    Ticket T10b: `grade_case` (which this calls) never runs the rubric
    grader -- only an explicit `rubric_client` here does. Passing `None`
    (the default) keeps this function's "no API calls" contract exactly as
    before: a regraded qualitative-tagged case's report shows `qualitative`
    as "n/a".

    Ticket T22: `rubric_client`, when given, is the one deliberate exception
    to that contract -- it re-scores every qualitative-graded, note-bearing
    case's *already-persisted* note through a fresh Haiku Message Batch
    (`_merge_rubric_grades`, shared with `run_cases`). This re-runs only the
    cheap rubric grader, not the agent loop that produced the note, so it's
    safe to use for "the deterministic graders changed, or the rubric grader
    itself had a bug, re-score what we already collected" without paying for
    a brand new live run. Opt-in only (`main`'s `--regrade-rubric` flag) --
    never on by default, since that would silently reintroduce a live API
    call into a function whose entire point is running unattended for free.
    """
    registry = ToolRegistry()
    register_eurates_tools(registry)
    known_tools = {schema["name"] for schema in registry.export_schemas()}

    reports: list[CaseReport] = []
    problems: list[RegradeProblem] = []
    rubric_requests: list[RubricRequest] = []
    for trace_path in sorted(run_dir.glob("*.jsonl")):
        case_id = trace_path.stem
        run_end = _last_run_end_event(trace_path)
        if run_end is None:
            problems.append(
                RegradeProblem(case_id, "trace has no run_end event (run never finished)")
            )
            continue
        if "note" not in run_end:
            problems.append(
                RegradeProblem(
                    case_id, "no persisted notes in this run dir -- predates note persistence"
                )
            )
            continue
        try:
            (case,) = load_cases(ids=[case_id])
        except ValueError:
            problems.append(
                RegradeProblem(case_id, "case id not found in evals/cases (renamed or removed?)")
            )
            continue

        result = _reconstruct_run_result(run_end, _tool_call_names(trace_path))
        grades = grade_case(case, result, known_tools, fixtures, trace_path)
        reports.append(
            CaseReport(
                case_id=case.id,
                tags=case.tags,
                status=result.status,
                iterations=result.iterations,
                cost_usd=result.cost_usd,
                duration_ms=run_end["duration_ms"],
                trace_path=str(trace_path),
                grades=grades,
                note_error=_note_error(result),
            )
        )
        if case.ground_truth.qualitative is not None and result.status == "ok" and result.note:
            rubric_requests.append(RubricRequest(case=case, note=result.note))

    if rubric_client is not None:
        _merge_rubric_grades(reports, rubric_requests, rubric_client)

    return reports, problems


def build_report(reports: list[CaseReport], *, model: str, timestamp: str) -> str:
    """Render `reports` to the markdown scorecard (BLUEPRINT.md §6.4)."""
    lines = [
        f"# Eval report — {timestamp}",
        "",
        f"Model: `{model}` · Cases: {len(reports)}",
        "",
        "## Per-case results",
        "",
        "| case | tags | status | numeric | trajectory | provenance | refusal | qualitative | "
        "disclosure | cost ($) | duration (ms) |",
        "|---|---|---|---|---|---|---|---|---|---|---|",
    ]
    for r in reports:
        numeric = _grade_cell(r.grades.get("numeric"))
        trajectory = _grade_cell(r.grades.get("trajectory"))
        provenance = _grade_cell(r.grades.get("provenance"))
        refusal = _grade_cell(r.grades.get("refusal"))
        qualitative = _grade_cell(r.grades.get("qualitative"))
        disclosure = _grade_cell(r.grades.get("disclosure"))
        status = r.status if r.status == "ok" else f"{r.status} ({r.note_error})"
        lines.append(
            f"| {r.case_id} | {', '.join(r.tags)} | {status} | {numeric} | {trajectory} | "
            f"{provenance} | {refusal} | {qualitative} | {disclosure} | "
            f"{r.cost_usd:.4f} | {r.duration_ms:.0f} |"
        )

    lines += [
        "",
        "## Aggregates by tag",
        "",
        "| tag | n | numeric acc. | trajectory validity | unsupported-number rate | "
        "refusal pass rate | qualitative avg | disclosure |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for tag in sorted({t for r in reports for t in r.tags}):
        # A case now contributes to this tag's row whenever ANY grader ran for
        # it (Ticket T10c P6): a refusal-graded case (expected_behavior !=
        # "note") may have ONLY a "refusal" grade and no numeric/trajectory/
        # provenance at all (status="out_of_scope", by design, no DeskNote to
        # grade) -- each metric column below is therefore averaged only over
        # the subset of `in_tag` that actually has that specific grader,
        # rather than assuming every non-empty-grades case has all three.
        in_tag = [r for r in reports if tag in r.tags and r.grades]
        n = len(in_tag)
        if n == 0:
            lines.append(f"| {tag} | 0 | n/a | n/a | n/a | n/a | n/a | n/a |")
            continue

        def _mean_or_na(grader_name: str, in_tag=in_tag) -> str:
            scores = [r.grades[grader_name].score for r in in_tag if grader_name in r.grades]
            return f"{statistics.mean(scores):.1%}" if scores else "n/a"

        numeric_acc = _mean_or_na("numeric")
        traj_validity = _mean_or_na("trajectory")
        provenance_scores = [
            r.grades["provenance"].score for r in in_tag if "provenance" in r.grades
        ]
        unsupported_rate = (
            f"{1.0 - statistics.mean(provenance_scores):.1%}" if provenance_scores else "n/a"
        )
        with_refusal = [r for r in in_tag if "refusal" in r.grades]
        refusal_pass_rate = (
            f"{statistics.mean(r.grades['refusal'].score for r in with_refusal):.1%} "
            f"(n={len(with_refusal)})"
            if with_refusal
            else "n/a"
        )
        with_qualitative = [r for r in in_tag if "qualitative" in r.grades]
        qualitative_scores = [
            r.grades["qualitative"].score
            for r in with_qualitative
            if r.grades["qualitative"].score is not None
        ]
        qualitative_errors = len(with_qualitative) - len(qualitative_scores)
        if qualitative_scores:
            avg = statistics.mean(qualitative_scores)
            qualitative_avg = f"{avg:.1%} (n={len(qualitative_scores)}"
            qualitative_avg += f", errors={qualitative_errors})" if qualitative_errors else ")"
        elif with_qualitative:
            qualitative_avg = f"grader error (n={qualitative_errors})"
        else:
            qualitative_avg = "n/a"
        lines.append(
            f"| {tag} | {n} | {numeric_acc} | {traj_validity} | {unsupported_rate} | "
            f"{refusal_pass_rate} | {qualitative_avg} | {_mean_or_na('disclosure')} |"
        )

    lines += _provenance_violations_section(reports)

    total_cost = sum(r.cost_usd for r in reports)
    durations = [r.duration_ms for r in reports]
    median_ms = statistics.median(durations) if durations else 0.0
    lines += [
        "",
        "## Totals",
        "",
        f"- Total cost: ${total_cost:.4f}",
        f"- Median wall-clock per case: {median_ms:.0f} ms",
    ]
    return "\n".join(lines) + "\n"


def _grade_cell(grade: GraderResult | None) -> str:
    if grade is None:
        return "n/a"
    if grade.error is not None:
        return f"ERROR ({grade.error})"
    mark = "PASS" if grade.passed else "FAIL"
    return f"{mark} ({grade.score:.0%})"


def _provenance_violations_section(reports: list[CaseReport]) -> list[str]:
    """Per-case provenance violation listing (Ticket T9b P2 instrumentation).

    The aggregate "unsupported-number rate" column in the by-tag table tells
    you *how much* provenance failed, not *which numbers, in what context* --
    this section is the detail view needed to tell a real D1 violation apart
    from a regex-extraction artifact before touching the rule (see
    evals/graders/provenance.py's module docstring). Only cases with at
    least one violation get a subsection; a clean run adds nothing here.
    """
    failing = [
        r for r in reports if (grade := r.grades.get("provenance")) is not None and not grade.passed
    ]
    if not failing:
        return []

    lines = ["", "## Provenance violations", ""]
    for r in failing:
        grade = r.grades["provenance"]
        lines.append(f"### {r.case_id} ({grade.score:.0%} supported)")
        lines.append("")
        for detail in grade.details:
            lines.append(f"- {detail}")
        lines.append("")
    return lines


@app.command()
def main(
    tags: str | None = typer.Option(
        None, "--tags", help="Comma-separated tags to filter cases by (e.g. 'lookup,pricing')."
    ),
    cases: str | None = typer.Option(
        None, "--cases", help="Comma-separated explicit case ids to run (overrides --tags)."
    ),
    model: str = typer.Option(
        DEFAULT_MODEL, "--model", help="Anthropic model id for the agent loop."
    ),
    mode: str = typer.Option(
        "live",
        "--mode",
        help=(
            "'live': run cases one at a time. 'batch': run cases concurrently via a bounded "
            "worker pool over the standard API (Ticket T10b's 'batch mode' -- see evals/run.py's "
            "module docstring for why this isn't the real Message Batches API)."
        ),
    ),
    workers: int = typer.Option(
        DEFAULT_BATCH_WORKERS,
        "--workers",
        help="Concurrent workers when --mode=batch (ignored for --mode=live).",
    ),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Load and validate cases + fixtures; make no API calls."
    ),
    provenance_debug: str | None = typer.Option(
        None,
        "--provenance-debug",
        help=(
            "Case id: run only that case live and print every number extracted from its "
            "final note's thesis/analysis, its provenance classification "
            "(matched_key_number/matched_query/unsupported), and surrounding context. Makes "
            "no scorecard -- for auditing provenance-grader false positives (Ticket T9b)."
        ),
    ),
    regrade: Path | None = typer.Option(
        None,
        "--regrade",
        help=(
            "Path to an existing run directory (e.g. evals/runs/<timestamp>/): re-grade its "
            "persisted notes with the current graders and write regrade_report.md. Makes no "
            "API calls -- for measuring a grader fix against already-collected model output "
            "(Ticket T9c)."
        ),
    ),
    regrade_rubric: bool = typer.Option(
        False,
        "--regrade-rubric",
        help=(
            "With --regrade, also re-score every qualitative-graded case's already-persisted "
            "note through a fresh rubric-grader call (evals/graders/rubric.py). The only live "
            "call --regrade otherwise never makes -- cost is the rubric grader alone, not a "
            "fresh agent run (Ticket T22, e.g. after a rubric-grader bug fix)."
        ),
    ),
    rubric_transport: str = typer.Option(
        DEFAULT_RUBRIC_TRANSPORT,
        "--rubric-transport",
        help=(
            "'standard' (default): one synchronous messages.create call per qualitative case, "
            "typically seconds. 'batch': the Message Batches API (Ticket T10b's original "
            "design) -- cheaper, but with no latency SLA (ADR-006: measured 7.5+ hours for a "
            "single trivial request), so it is opt-in only, e.g. for a nightly/CI run where "
            "cost matters more than a human waiting on the result (Ticket T23)."
        ),
    ),
    rubric_timeout_s: float = typer.Option(
        DEFAULT_BATCH_TIMEOUT_S,
        "--rubric-timeout-s",
        help=(
            "With --rubric-transport batch, how long to poll the Message Batch before giving "
            "up (Ticket T22). The Batches API is asynchronous with no latency SLA, so this is "
            "deliberately generous by default; a hang past it is still reported as an explicit "
            "grader error, never a silent 0. Ignored by the default 'standard' transport, which "
            "doesn't poll at all."
        ),
    ),
) -> None:
    """Run the eval suite (or, with --dry-run, just validate it) and write a scorecard."""
    if rubric_transport not in ("standard", "batch"):
        typer.echo(
            f"error: --rubric-transport must be 'standard' or 'batch', got {rubric_transport!r}"
        )
        raise typer.Exit(code=1)

    if regrade is not None:
        _run_regrade(
            regrade,
            rubric=regrade_rubric,
            rubric_transport=rubric_transport,
            rubric_timeout_s=rubric_timeout_s,
        )
        return

    if provenance_debug:
        _run_provenance_debug(provenance_debug, model=model)
        return

    if mode not in ("live", "batch"):
        typer.echo(f"error: --mode must be 'live' or 'batch', got {mode!r}")
        raise typer.Exit(code=1)

    tag_list = [t.strip() for t in tags.split(",")] if tags else None
    case_ids = [c.strip() for c in cases.split(",")] if cases else None

    try:
        selected = load_cases(tags=tag_list, ids=case_ids)
    except ValueError as exc:
        typer.echo(f"error: {exc}")
        raise typer.Exit(code=1) from exc
    fixtures = load_fixtures()

    if dry_run:
        _print_dry_run_summary(selected, fixtures)
        return
    if problems := _unresolved_keys(selected, fixtures):
        typer.echo("error: nothing was run, no API call was made\n" + "\n".join(problems))
        raise typer.Exit(code=1)

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = RUNS_DIR / timestamp
    # A RubricBatchClient is only constructed (and only ever makes an API
    # call) when at least one selected case actually has a qualitative
    # block -- most runs (e.g. --tags lookup) never touch the rubric grader.
    has_qualitative = any(c.ground_truth.qualitative for c in selected)
    rubric_client = (
        RubricBatchClient(transport=rubric_transport, timeout_s=rubric_timeout_s)
        if has_qualitative
        else None
    )
    reports = run_cases(
        selected,
        model=model,
        runs_dir=run_dir,
        fixtures=fixtures,
        mode=mode,
        workers=workers,
        rubric_client=rubric_client,
    )

    report_text = build_report(reports, model=model, timestamp=timestamp)
    report_path = run_dir / "report.md"
    report_path.write_text(report_text)
    typer.echo(report_text)
    typer.echo(f"wrote {report_path}")


def _run_regrade(
    run_dir: Path,
    *,
    rubric: bool = False,
    rubric_transport: RubricTransport = DEFAULT_RUBRIC_TRANSPORT,
    rubric_timeout_s: float = DEFAULT_BATCH_TIMEOUT_S,
) -> None:
    """`--regrade` entry point: re-grade every trace under `run_dir` (Ticket T9c).

    Prints one line per skipped file (`RegradeProblem`) before the scorecard
    so a directory that predates note persistence fails loudly and
    per-case, not with a silently empty report. Writes `regrade_report.md`
    into `run_dir` itself, alongside the original `report.md` (if any) --
    the two are directly comparable: same traces, same case ids, graded by
    whatever `evals/graders/` does at the time each was run.

    Makes no API calls, per Ticket T9c's original contract -- unless
    `rubric=True` (`main`'s `--regrade-rubric`, Ticket T22), which is the one
    deliberate, opt-in exception: it also re-scores every qualitative-graded
    case's persisted note via a fresh rubric-grader call, `rubric_transport`
    (`main`'s `--rubric-transport`, Ticket T23) picking standard/synchronous
    (default, typically seconds) vs. batch (`rubric_timeout_s`-bounded polling
    of the Message Batches API; see `evals.graders.rubric`'s module docstring
    and ADR-006 for why that transport is opt-in, not the default).
    """
    if not run_dir.is_dir():
        typer.echo(f"error: {run_dir} is not a directory")
        raise typer.Exit(code=1)

    fixtures = load_fixtures()
    rubric_client = (
        RubricBatchClient(transport=rubric_transport, timeout_s=rubric_timeout_s)
        if rubric
        else None
    )
    reports, problems = regrade_dir(run_dir, fixtures, rubric_client=rubric_client)

    for problem in problems:
        typer.echo(f"skipped {problem.case_id}: {problem.reason}")

    if not reports:
        typer.echo("\nno regradeable cases found in this run dir.")
        raise typer.Exit(code=1)

    model = _infer_model(run_dir)
    report_text = build_report(reports, model=model, timestamp=f"regrade of {run_dir.name}")
    report_path = run_dir / "regrade_report.md"
    report_path.write_text(report_text)
    typer.echo("\n" + report_text)
    typer.echo(f"wrote {report_path}")


def _infer_model(run_dir: Path) -> str:
    """Best-effort model id for the regrade report header: read any trace's run_start event."""
    for trace_path in sorted(run_dir.glob("*.jsonl")):
        for line in trace_path.read_text().splitlines():
            event = json.loads(line)
            if event.get("type") == "run_start":
                return event["model"]
    return "unknown"


def _run_provenance_debug(case_id: str, *, model: str) -> None:
    """`--provenance-debug` entry point: run one case live and dump its classified numbers.

    Reuses `execute_case_live` (the same strategy `run_cases` uses) so the
    debugged note comes from a real end-to-end run, not a hand-built one --
    the whole point is auditing what the model actually wrote. Writes its own
    trace under `RUNS_DIR/<timestamp>-provenance-debug/` but no scorecard.
    """
    try:
        (case,) = load_cases(ids=[case_id])
    except ValueError as exc:
        typer.echo(f"error: {exc}")
        raise typer.Exit(code=1) from exc

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    trace_path = RUNS_DIR / f"{timestamp}-provenance-debug" / f"{case.id}.jsonl"
    outcome = execute_case_live(case, model, trace_path, Budget())
    result = outcome.result

    if result.status != "ok" or result.note is None:
        typer.echo(
            f"case {case.id!r} did not produce a DeskNote (status={result.status!r}); "
            "nothing to debug"
        )
        raise typer.Exit(code=1)

    typer.echo(format_debug_dump(case, result.note, trace_path))
    typer.echo(f"\ntrace: {trace_path}")


def _print_dry_run_summary(selected: list[EvalCase], fixtures: dict[str, float]) -> None:
    """Validate case/fixture cross-references and print a summary, with no API calls."""
    typer.echo(f"{len(selected)} case(s) selected:")
    for case in selected:
        n_numeric = len(case.ground_truth.numeric)
        n_traj = (
            len(case.ground_truth.trajectory.must_call)
            + len(case.ground_truth.trajectory.must_call_counts)
            + len(case.ground_truth.trajectory.must_not_call)
        )
        qualitative_note = " + qualitative rubric" if case.ground_truth.qualitative else ""
        typer.echo(
            f"  - {case.id} [{', '.join(case.tags)}]: {n_numeric} numeric check(s), "
            f"{n_traj} trajectory check(s){qualitative_note}"
        )

    if problems := _unresolved_keys(selected, fixtures):
        typer.echo("\nproblems found:")
        for p in problems:
            typer.echo(f"  - {p}")
        raise typer.Exit(code=1)

    typer.echo("\nall cases valid; all referenced fixture keys resolved.")


if __name__ == "__main__":
    app()
