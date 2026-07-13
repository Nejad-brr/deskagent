# deskagent evals

The eval harness (BLUEPRINT.md §6) is what makes claims about this agent's accuracy
checkable rather than asserted. This is a quick reference for running it locally; see
BLUEPRINT.md §6 for the full design and `prompts/CHANGELOG.md` for what each prompt
version changed and which eval run measured it.

## Layout

- `cases/*.yaml` — one query + `ground_truth` block per case (BLUEPRINT.md §6.1).
- `fixtures/build.py` — regenerates `fixtures/values.json`, the ground-truth numbers,
  computed directly from `eurates` (never through a deskagent tool or the agent).
- `graders/` — `numeric.py`, `trajectory.py`, `provenance.py` (deterministic, no API
  calls) and `rubric.py` (Haiku-graded, only for cases with a `qualitative` block).
- `run.py` — the runner: loads cases, executes them, grades them, writes `report.md`.
- `ci_gate.py` — parses a `report.md`'s core-subset row and fails CI on regression.
- `runs/<timestamp>/` — one directory per run: a `*.jsonl` trace per case + `report.md`.
- `scorecards/` — hand-curated, committed writeups of specific runs (interview
  artifacts, prompt-version comparisons). Not regenerated automatically.

## Which `runs/` directories are committed, and why

`evals/runs/*/` is gitignored by default (see `.gitignore`) — a run you launch locally
stays local unless you `git add -f` it. The handful of run directories that *are*
tracked are committed on purpose, not left over by accident: every one of them is cited
by name from a committed scorecard, `docs/decisions/`, `deskagent/prompts/CHANGELOG.md`,
or a test docstring, as the run backing a specific written claim. Before removing a
tracked run directory, `grep -rn <its timestamp> .` first to confirm nothing still
points to it.

Keeping these traces in the repo is deliberate: it means a reader can regrade a
committed run's raw traces with the *current* graders, and check that against a
committed scorecard's numbers, with **no `ANTHROPIC_API_KEY` and no network call**:

```bash
# Re-grade a committed baseline run's traces with today's graders, offline:
python -m evals.run --regrade evals/runs/20260712T132047Z

# Compare the resulting report.md against evals/scorecards/2026-07-11_baseline_v2_full.md.
# A diff means either the graders changed behavior since the scorecard was written, or
# the scorecard needs updating -- not that the run itself is stale.
```

To add a new baseline: run the eval, write or update the scorecard that cites it, then
force-add the run directory so it survives the gitignore rule:
`git add -f evals/runs/<timestamp>/`.

## Running locally

Everything below except `--dry-run` and `--regrade` makes real Anthropic API calls and
costs money. Set `ANTHROPIC_API_KEY` first.

```bash
# Validate every case + fixture cross-reference, no API calls:
python -m evals.run --dry-run

# Regenerate fixtures/values.json after touching eurates conventions or fixtures/build.py:
python -m evals.fixtures.build

# Run the small CI subset (11 cases spanning every tag) live, one at a time:
python -m evals.run --tags core

# Run a specific set of cases by id:
python -m evals.run --cases lookup_estr_zero_rates_multi_tenor,pricing_steepener_reference_demo

# Run everything (~36 cases) -- concurrent "batch mode" (worker pool over the
# standard API; NOT the Anthropic Message Batches API -- see evals/run.py's
# module docstring for why the multi-turn agent loop can't use that API):
python -m evals.run --mode batch --workers 4

# Re-grade an existing run directory with the CURRENT graders, no API calls
# (for measuring a grader/prompt-spec fix against already-collected output):
python -m evals.run --regrade evals/runs/20260709T153247Z

# Debug the provenance grader's number-by-number classification for one case:
python -m evals.run --provenance-debug pricing_steepener_reference_demo
```

Every run writes `evals/runs/<timestamp>/report.md` (also printed to stdout): a
per-case table (numeric/trajectory/provenance/qualitative scores, cost, duration), an
aggregate-by-tag table, and a "Provenance violations" section listing every unsupported
number found, with context.

## Tags

`lookup`, `pricing`, `scenario`, `risk`, `rv`, `robustness`, `adversarial` group cases
by BLUEPRINT.md §6.2's portfolio. `core` marks the ~11-case representative subset CI
runs on a labeled PR or nightly on `main` — small enough to run in a few minutes,
spanning every tag including one qualitative (rubric-graded) case.

## Qualitative (rubric) cases

A case with a `ground_truth.qualitative` block gets an extra grader pass: every
qualitative case selected in one run is graded together via a single Message Batch
submission to `claude-haiku-4-5-20251001` (`evals/graders/rubric.py`), scored 0-2
against the case's own rubric text, and must reach `min_score` to pass. `--regrade`
never re-runs this grader (it makes an API call; `--regrade`'s whole point is making
none) — a regraded qualitative case shows `qualitative: n/a`.

## CI

`.github/workflows/ci.yml` has two jobs:

- **offline** — `ruff check`, `ruff format --check`, `pytest -q`. Runs on every push/PR,
  no secrets needed.
- **evals** — `python -m evals.run --tags core --mode batch`, gated on a PR labeled
  `run-evals` or the nightly schedule on `main`. Requires the `ANTHROPIC_API_KEY` repo
  secret; the nightly trigger skips (does not fail) if the secret isn't configured.
  Fails if the core subset's numeric accuracy or trajectory validity drops below 90%
  (`evals/ci_gate.py`); uploads `report.md` as a build artifact either way.
