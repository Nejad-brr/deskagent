"""Offline unit tests for evals.ci_gate (CLAUDE.md rule 3: no API calls).

`parse_core_row` is tested directly against hand-built report.md text --
the exact table shape `evals.run.build_report` produces (tests/test_eval_run.py
exercises the writer side; this file exercises the reader side the CI
workflow actually depends on).
"""

from __future__ import annotations

import pytest
from typer.testing import CliRunner

from evals.ci_gate import app, parse_core_row

_PER_CASE_HEADER = (
    "| case | tags | status | numeric | trajectory | provenance | qualitative | "
    "cost ($) | duration (ms) |"
)
_PER_CASE_ROW = (
    "| lookup_estr_zero_rates_multi_tenor | lookup, core | ok | PASS (100%) | "
    "PASS (100%) | FAIL (60%) | n/a | 0.01 | 500 |"
)

_REPORT_TEXT = f"""# Eval report — 20260711T000000Z

Model: `claude-sonnet-4-6` · Cases: 11

## Per-case results

{_PER_CASE_HEADER}
|---|---|---|---|---|---|---|---|---|
{_PER_CASE_ROW}

## Aggregates by tag

| tag | n | numeric acc. | trajectory validity | unsupported-number rate | qualitative avg |
|---|---|---|---|---|---|
| core | 11 | 95.5% | 100.0% | 8.0% | 66.7% (n=2) |
| lookup | 1 | 100.0% | 100.0% | 40.0% | n/a |

## Totals

- Total cost: $0.1100
- Median wall-clock per case: 500 ms
"""

runner = CliRunner()


def test_parse_core_row_reads_numeric_and_trajectory_fractions():
    numeric_acc, traj_validity = parse_core_row(_REPORT_TEXT)

    assert numeric_acc == pytest.approx(0.955)
    assert traj_validity == pytest.approx(1.0)


def test_parse_core_row_raises_when_no_core_row_present():
    text_without_core = _REPORT_TEXT.replace("| core |", "| notcore |")

    with pytest.raises(ValueError, match="no 'core' row"):
        parse_core_row(text_without_core)


def test_main_passes_when_thresholds_are_met(tmp_path):
    report_path = tmp_path / "report.md"
    report_path.write_text(_REPORT_TEXT)

    args = [str(report_path), "--min-numeric", "0.90", "--min-trajectory", "0.90"]
    result = runner.invoke(app, args)

    assert result.exit_code == 0
    assert "CI gate passed" in result.output


def test_main_fails_when_numeric_accuracy_below_threshold(tmp_path):
    report_path = tmp_path / "report.md"
    report_path.write_text(_REPORT_TEXT)

    args = [str(report_path), "--min-numeric", "0.99", "--min-trajectory", "0.90"]
    result = runner.invoke(app, args)

    assert result.exit_code == 1
    assert "numeric accuracy" in result.output


def test_main_fails_when_trajectory_validity_below_threshold(tmp_path):
    low_trajectory_text = _REPORT_TEXT.replace(
        "| core | 11 | 95.5% | 100.0% | 8.0% | 66.7% (n=2) |",
        "| core | 11 | 95.5% | 80.0% | 8.0% | 66.7% (n=2) |",
    )
    report_path = tmp_path / "report.md"
    report_path.write_text(low_trajectory_text)

    args = [str(report_path), "--min-numeric", "0.90", "--min-trajectory", "0.90"]
    result = runner.invoke(app, args)

    assert result.exit_code == 1
    assert "trajectory validity" in result.output
