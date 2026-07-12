"""CI gate (BLUEPRINT.md §6.4, Ticket T10b): pass/fail check over a scorecard's "core" row.

`.github/workflows/ci.yml`'s `evals` job runs `python -m evals.run --tags core
--mode batch` and then this script against the resulting `report.md`: it
parses the "core" row of that report's "Aggregates by tag" table (every
`core`-tagged case has "core" among its tags, so that row aggregates exactly
the CI subset regardless of each case's other tags) and fails (non-zero exit)
if numeric accuracy or trajectory validity drops below the thresholds passed
in on the command line. Kept as a small, separately-testable module rather
than inline shell in the workflow file so the parsing logic has an offline
unit test (tests/test_ci_gate.py) like every other piece of grading logic in
this repo (CLAUDE.md: "graders are tested code").

Run: `python -m evals.ci_gate path/to/report.md --min-numeric 0.90 --min-trajectory 0.90`
"""

from __future__ import annotations

from pathlib import Path

import typer

app = typer.Typer(add_completion=False, no_args_is_help=True)


def parse_core_row(report_text: str) -> tuple[float, float]:
    """Return (numeric_acc, trajectory_validity) as fractions in [0, 1] from the "core" row.

    `report_text` is the full text of a `report.md` produced by
    `evals.run.build_report`. Only reads cells[0..3] (tag, n, numeric acc.,
    trajectory validity) by position, so it is unaffected by columns added
    after trajectory validity (e.g. Ticket T10c P6's "refusal pass rate") --
    see `evals.run.build_report` for the table's current full column order.

    Raises `ValueError` if no row's first cell is exactly "core" -- e.g. the
    run selected zero core-tagged cases, which is itself a CI-worthy
    failure: the gate has nothing to check and should not silently pass.
    """
    for line in report_text.splitlines():
        if not line.strip().startswith("|"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) < 4 or cells[0] != "core":
            continue
        numeric_acc = float(cells[2].rstrip("%")) / 100
        traj_validity = float(cells[3].rstrip("%")) / 100
        return numeric_acc, traj_validity
    raise ValueError("no 'core' row found in the report's 'Aggregates by tag' table")


@app.command()
def main(
    report_path: Path = typer.Argument(..., help="Path to a report.md written by evals.run."),
    min_numeric: float = typer.Option(
        0.90, "--min-numeric", help="Minimum numeric accuracy on the core subset, as a fraction."
    ),
    min_trajectory: float = typer.Option(
        0.90,
        "--min-trajectory",
        help="Minimum trajectory validity on the core subset, as a fraction.",
    ),
) -> None:
    """Fail (exit 1) if the core subset's numeric accuracy or trajectory validity regressed."""
    numeric_acc, traj_validity = parse_core_row(report_path.read_text())
    typer.echo(
        f"core subset: numeric accuracy={numeric_acc:.1%}, trajectory validity={traj_validity:.1%}"
    )

    failures = []
    if numeric_acc < min_numeric:
        failures.append(f"numeric accuracy {numeric_acc:.1%} < required {min_numeric:.0%}")
    if traj_validity < min_trajectory:
        failures.append(f"trajectory validity {traj_validity:.1%} < required {min_trajectory:.0%}")

    if failures:
        typer.echo("CI gate FAILED: " + "; ".join(failures))
        raise typer.Exit(code=1)
    typer.echo("CI gate passed.")


if __name__ == "__main__":
    app()
