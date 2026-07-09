"""Eval runner (BLUEPRINT.md §6.4, Ticket T9).

Loads cases (by tags or explicit ids), executes each one through the agent
loop, grades the resulting DeskNote with the deterministic graders
(evals/graders/), and writes a per-run scorecard.

Execution is a swappable strategy (`ExecuteCaseFn`): Ticket T9 only
implements `execute_case_live` (one interactive `core.loop.run()` call per
case, mirroring `deskagent ask`); the Message Batches API mode is Ticket
T10's job (BLUEPRINT.md §3.4 point 4) and plugs in as a second function of
the same shape, not a rewrite of `run_cases`.

CLAUDE.md rule 3 / this ticket's scope (item 7): this module is never
invoked in live mode by an automated agent -- only `--dry-run` (load +
validate cases and fixtures, no API calls) is safe to run unattended. A
human runs `python -m evals.run --tags ...` for the first live pass.
`--provenance-debug CASE_ID` (Ticket T9b P2) also makes a live call (it runs
the named case through `execute_case_live` and dumps the resulting note's
provenance classification instead of grading it) -- same live-mode caution
applies.
"""

from __future__ import annotations

import json
import statistics
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable, Literal

import typer
from pydantic import BaseModel, ConfigDict

from deskagent.core.budget import Budget
from deskagent.core.llm import DEFAULT_MODEL, LLMClient
from deskagent.core.loop import RunResult, run
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import register_eurates_tools
from deskagent.tracing.tracer import Tracer
from evals.fixtures.build import VALUES_PATH
from evals.graders import (
    GraderResult,
    format_debug_dump,
    grade_numeric,
    grade_provenance,
    grade_trajectory,
)
from evals.schema import EvalCase, load_cases

RUNS_DIR = Path(__file__).resolve().parent / "runs"

app = typer.Typer(add_completion=False, no_args_is_help=True)


def load_fixtures(path: Path | None = None) -> dict[str, float]:
    """Load `evals/fixtures/values.json`'s flat key -> value map."""
    path = path if path is not None else VALUES_PATH
    payload = json.loads(path.read_text())
    return payload["values"]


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

    start = time.perf_counter()
    result = run(case.query, None, budget, registry=registry, llm_client=llm_client, tracer=tracer)
    duration_ms = (time.perf_counter() - start) * 1000

    return ExecutionOutcome(result=result, known_tools=known_tools, duration_ms=duration_ms)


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
    case: EvalCase, result: RunResult, known_tools: set[str], fixtures: dict[str, float]
) -> dict[str, GraderResult]:
    """Apply the three deterministic graders to `result.note`, empty dict if there is none."""
    if result.status != "ok" or result.note is None:
        return {}
    note = result.note
    return {
        "numeric": grade_numeric(case, note.key_numbers, fixtures),
        "trajectory": grade_trajectory(case, note.tool_trajectory, known_tools),
        "provenance": grade_provenance(case, note),
    }


def run_cases(
    cases: list[EvalCase],
    *,
    model: str,
    runs_dir: Path,
    fixtures: dict[str, float],
    budget: Budget | None = None,
    strategy: ExecuteCaseFn = execute_case_live,
) -> list[CaseReport]:
    """Execute and grade every case in `cases`, one JSONL trace per case under `runs_dir`."""
    budget = budget if budget is not None else Budget()
    runs_dir.mkdir(parents=True, exist_ok=True)

    reports = []
    for case in cases:
        trace_path = runs_dir / f"{case.id}.jsonl"
        outcome = strategy(case, model, trace_path, budget)
        result = outcome.result
        grades = grade_case(case, result, outcome.known_tools, fixtures)

        note_error = None
        if result.status == "error":
            note_error = result.error
        elif result.status == "out_of_scope":
            note_error = result.out_of_scope.text if result.out_of_scope else None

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
                note_error=note_error,
            )
        )
    return reports


def build_report(reports: list[CaseReport], *, model: str, timestamp: str) -> str:
    """Render `reports` to the markdown scorecard (BLUEPRINT.md §6.4)."""
    lines = [
        f"# Eval report — {timestamp}",
        "",
        f"Model: `{model}` · Cases: {len(reports)}",
        "",
        "## Per-case results",
        "",
        "| case | tags | status | numeric | trajectory | provenance | cost ($) | duration (ms) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for r in reports:
        numeric = _grade_cell(r.grades.get("numeric"))
        trajectory = _grade_cell(r.grades.get("trajectory"))
        provenance = _grade_cell(r.grades.get("provenance"))
        status = r.status if r.status == "ok" else f"{r.status} ({r.note_error})"
        lines.append(
            f"| {r.case_id} | {', '.join(r.tags)} | {status} | {numeric} | {trajectory} | "
            f"{provenance} | {r.cost_usd:.4f} | {r.duration_ms:.0f} |"
        )

    lines += [
        "",
        "## Aggregates by tag",
        "",
        "| tag | n | numeric acc. | trajectory validity | unsupported-number rate |",
        "|---|---|---|---|---|",
    ]
    for tag in sorted({t for r in reports for t in r.tags}):
        in_tag = [r for r in reports if tag in r.tags and r.grades]
        n = len(in_tag)
        if n == 0:
            lines.append(f"| {tag} | 0 | n/a | n/a | n/a |")
            continue
        numeric_acc = statistics.mean(r.grades["numeric"].score for r in in_tag)
        traj_validity = statistics.mean(r.grades["trajectory"].score for r in in_tag)
        unsupported_rate = 1.0 - statistics.mean(r.grades["provenance"].score for r in in_tag)
        lines.append(
            f"| {tag} | {n} | {numeric_acc:.1%} | {traj_validity:.1%} | {unsupported_rate:.1%} |"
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
) -> None:
    """Run the eval suite (or, with --dry-run, just validate it) and write a scorecard."""
    if provenance_debug:
        _run_provenance_debug(provenance_debug, model=model)
        return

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

    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
    run_dir = RUNS_DIR / timestamp
    reports = run_cases(selected, model=model, runs_dir=run_dir, fixtures=fixtures)

    report_text = build_report(reports, model=model, timestamp=timestamp)
    report_path = run_dir / "report.md"
    report_path.write_text(report_text)
    typer.echo(report_text)
    typer.echo(f"wrote {report_path}")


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

    typer.echo(format_debug_dump(case, result.note))
    typer.echo(f"\ntrace: {trace_path}")


def _print_dry_run_summary(selected: list[EvalCase], fixtures: dict[str, float]) -> None:
    """Validate case/fixture cross-references and print a summary, with no API calls."""
    typer.echo(f"{len(selected)} case(s) selected:")
    problems: list[str] = []
    for case in selected:
        n_numeric = len(case.ground_truth.numeric)
        n_traj = (
            len(case.ground_truth.trajectory.must_call)
            + len(case.ground_truth.trajectory.must_call_counts)
            + len(case.ground_truth.trajectory.must_not_call)
        )
        typer.echo(
            f"  - {case.id} [{', '.join(case.tags)}]: {n_numeric} numeric check(s), "
            f"{n_traj} trajectory check(s)"
        )
        for check in case.ground_truth.numeric:
            if check.expected.key not in fixtures:
                problems.append(f"{case.id}: fixture key {check.expected.key!r} not found")

    if problems:
        typer.echo("\nproblems found:")
        for p in problems:
            typer.echo(f"  - {p}")
        raise typer.Exit(code=1)

    typer.echo("\nall cases valid; all referenced fixture keys resolved.")


if __name__ == "__main__":
    app()
