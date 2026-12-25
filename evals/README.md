# deskagent evals

The eval harness (BLUEPRINT.md §6) is what makes claims about this agent's accuracy
checkable rather than asserted. This is a quick reference for running it locally; see
BLUEPRINT.md §6 for the full design and `prompts/CHANGELOG.md` for what each prompt
version changed and which eval run measured it.

## Layout

- `cases/*.yaml` — one query + `ground_truth` block per case (BLUEPRINT.md §6.1).
- `fixtures/build.py` — regenerates `fixtures/values.json`, the ground-truth numbers,
  computed directly from `eurates` (never through a deskagent tool or the agent).
- `graders/` — `numeric.py`, `trajectory.py`, `provenance.py`, `disclosure.py` (deterministic, no API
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

## Methodology note: the grader has been corrected repeatedly, and that's by design

An external reader comparing two scorecards, or a scorecard against a fresh `--regrade`,
will find numbers that moved — sometimes by a lot — between tickets T13 and T20. This
section explains why that's a sign the process is working, not a sign the numbers are
unreliable.

**Every correction here was made for a mechanical reason found by reading code and
traces, never to make a score look better.** Four examples, each traceable to a specific
commit/ticket:

- **Trace truncation (T18).** `Tracer._summarize` caps any list in a persisted trace at 8
  items, for trace-file readability (CLAUDE.md rule 7). The D1.2 provenance check
  (`find_fabricated_claims`) read that same capped copy, so a real tool-output value past
  the 8th item — genuinely returned to the model, genuinely cited correctly — was
  invisible to the grader and flagged `fabricated_claim`. Fixed by persisting a second,
  uncapped field (`result_full`) alongside the display copy. This wasn't found by staring
  at a bad percentage; it was found by opening one flagged trace, comparing the model's
  cited value against the tool's actual JSON payload, and discovering the value *was*
  there, just past index 8.
- **Unit equivalence gaps (T19).** The provenance grader recognized pct↔bp restatements
  ("0.39%" and "39bp" are the same figure) but not ratio↔pct/bp — so a SABR `shift=0.03`
  (a ratio field name, per this grader's own bare-number convention) cited by the model
  as "3.0%" was flagged fabricated for a unit-conversion reason, not a real one. Found by
  tracing one specific flagged value back to its raw tool JSON and doing the arithmetic
  by hand (0.03 × 100 = 3.0).
- **Regex anchor bug (T18/T20).** Several `label_match` patterns combine a positive
  lookahead with a negative one, e.g. `(?=.*X)(?!.*Y)`. Python's `re.search` tries every
  start position, and a negative lookahead's scope shrinks as the start position moves
  forward — so a pattern meant to exclude a label containing "Y" can still match by
  starting the scan a few characters past where "Y" appears. Fixed by anchoring every
  such pattern with `^`. Found by re-grading an *old* trace with a *new* fix and getting
  a result that shouldn't have been possible given the fix — the only way to find this
  class of bug is exactly what this section is arguing for: keep re-grading old traces
  every time the grader changes, and treat an unexpected result as a bug to chase, not
  noise to ignore.
- **Label ambiguity (T15, extended T18/T20).** `numeric.py` used to silently pick the
  closest match when a `label_match` regex matched more than one `key_numbers` claim. If
  a case's regex was too loose (a bare tenor like `"10y"`, matching both a curve's zero
  rate AND its discount factor), the closest-match rule would usually still land on the
  right value by luck, hiding the looseness. T15 replaced that with a hard fail on any
  disagreement among matches — which is stricter, correct, and immediately surfaced every
  case where the regex was doing less work than it looked like. T18/T20 then tightened
  the regexes themselves, case by case, checked against every trace the case appears in.

**Why the comparison stays honest despite this churn**: `DeskNote`s are persisted verbatim
in each run's trace (`run_end.note`, Ticket T9c). A grader fix is therefore applied
*identically* to every historical run via `--regrade` — there is no way to special-case
an old run or cherry-pick which traces get the fix. If a fix changes a score, it changes
it the same way on 2026-07-09's traces and today's. That's what makes "regrade the old
run, diff against the committed scorecard" (see above) a meaningful check rather than
security theater: the old run's *behavior* is frozen, only the *grading* of that
unchanging behavior can move, and it moves the same way everywhere at once.

**The honest limitation**: `label_match` is a regex over free-form text the model wrote,
not a parser over a fixed protocol. Every fix above (and the ones still open — see
`evals/DIAGNOSIS_20260713.md` and the case-level comments in `evals/cases/*.yaml` tagged
"Ticket T20 full sweep") is a patch on a fundamentally soft contract: nothing stops a
future model generation from labeling the same claim in a way no existing regex
anticipates, and nothing in this design can fully distinguish "the model phrased it
differently" from "the model matched the wrong thing" without a human reading the trace.
The structurally sound fix is a **stable claim-identifier scheme** — e.g. the case
declares the *roles* it needs (`"base_coupon"`, `"scenario_coupon"`) and the model (or a
schema-level constraint on `NumberedClaim`) tags each `key_numbers` entry with a role
from a closed set, so grading is a lookup, not a text match. That's a schema/prompt
change (CLAUDE.md rule 2 — needs a new `system_vN.md` and its own eval run), out of scope
for every grader-only ticket so far, and the right thing to scope explicitly if this
harness gets another round of investment.

## Running locally

Everything below except `--dry-run` and `--regrade` makes real Anthropic API calls and
costs money. Set `ANTHROPIC_API_KEY` first.

```bash
# Validate every case + fixture cross-reference, no API calls:
python -m evals.run --dry-run

# Regenerate fixtures/values.json after touching eurates conventions or fixtures/build.py:
python -m evals.fixtures.build

# Once per machine, before any `public` case (or a full run): download the fixed real market
# day and compute its expected values into gitignored data/private/ (ADR-011):
python -m evals.fixtures.build --public

# Run the small CI subset (12 cases spanning every tag) live, one at a time:
python -m evals.run --tags core

# Run a specific set of cases by id:
python -m evals.run --cases lookup_estr_zero_rates_multi_tenor,pricing_steepener_reference_demo

# Run everything (56 cases, including the 5-case holdout set -- see
# "Holdout set" below) -- concurrent "batch mode" (worker pool over the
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
by BLUEPRINT.md §6.2's portfolio; `trade` covers the whole-trade tools (ADR-008);
`public` runs on one real market day
([ADR-011](../docs/decisions/ADR-011-real-market-evals.md)), whose rates are never committed:
neither are the traces of those runs. `core` marks the 12-case representative subset CI
runs on a labeled PR — small enough to run in a few minutes,
spanning every tag including one qualitative (rubric-graded) case. `holdout` is a
separate 5-case set — see below; it is never included in `core` and is not meant to be
run routinely.

## Holdout set (`tags: [holdout]`, Ticket T21, BLUEPRINT.md §10)

Five cases (`evals/cases/holdout_*.yaml`) that exist specifically to be **measured once
and left alone**. Every other case in this suite has, at some point across tickets
T17–T20 and T25, had its `label_match` tightened *after* looking at a live run's actual
output —
legitimate case-spec debugging, but it means those 36 cases can no longer tell you
whether the harness generalizes to a query it hasn't already been fitted to. The holdout
set is the honest check for that.

**The rule, stated plainly**: once a holdout case and the fixture(s) it checks against
are committed and `--dry-run`-validated, its `label_match`, `tolerance_abs`, trajectory
requirements, and fixture values do not change in response to any live run's result —
not a tightened regex, not a widened tolerance, not a "the model phrased it differently
so let's accept that too." The case is scored exactly as written, including a bad score.
If a live run surfaces what looks like an actual spec defect (not a model failure) in a
holdout case, that gets reported and flagged for an explicit human decision — never
silently patched. Every holdout case's own YAML header repeats this rule; this section is
the canonical statement of it.

Two of the original five were retired by a human decision when the whole-trade tools made
their premise false (ADR-008), and replaced by two new, never-measured ones. The originals
and the reasons are in `cases/retired/`.

Two more were retired on 2026-12-25 because their results had led to new tools (ADR-011): they
could no longer be an independent check of those tools.

Why this matters: a grader/case-spec fix validated only against cases it was tuned on
proves the fix works on data it has already seen — the same overfitting risk as tuning a
model against its own test set. Re-grading the holdout cases after a genuine grader
change (e.g. a future ticket's regex-anchor or unit-equivalence fix) is fine and expected
— that re-applies a general fix uniformly, the same as it does to every other case. What
the rule forbids is writing or adjusting a holdout case's *own* spec because of what that
specific case's own result looked like.

The five cases cover angles the other 36 don't: comparing two different structures
(a plain swap vs. the desk's steepener), an open method choice the agent must engage
with rather than being told, a genuine three-leg simultaneous scenario, an RV question
that combines carry/roll-down and NSS cheap/rich in one ask, and a request for a product
this toolset has no pricer for at all. See each case's own header comment for the
specific gap it targets. They are graded and reported, but kept in their own scorecard
section, separate from the tag aggregates — see "Final baseline run" below.

## Qualitative (rubric) cases

A case with a `ground_truth.qualitative` block gets an extra grader pass:
`evals/graders/rubric.py` sends the note against the case's own rubric text to
`claude-haiku-4-5-20251001`, scored 0-2, and must reach `min_score` to pass. Default
transport is one standard (synchronous) `messages.create` call per case, seconds not
hours — `--rubric-transport batch` opts into the original Message Batches API design
instead (cheaper, but with no latency SLA: ADR-006 measured 7.5+ hours for a single
trivial request, which is why it's not the default). A grader failure (either transport)
is reported as an explicit `qualitative: ERROR (...)`, never a `0%` — see ADR-006 and the
Ticket T22 fix in `evals/graders/rubric.py` for why a silent 0 is treated as a bug, not a
grade.

By default, `--regrade` never re-runs this grader (it would mean an API call;
`--regrade`'s whole point is making none) — a regraded qualitative case shows
`qualitative: n/a`. Pass `--regrade-rubric` to opt in: it re-scores every
qualitative-graded case's already-persisted note via a fresh rubric-grader call (standard
transport by default, same `--rubric-transport`/`--rubric-timeout-s` flags apply) without
re-running the agent loop — useful for measuring a rubric-grader fix against
already-collected notes, same spirit as `--regrade` itself.

## CI

`.github/workflows/ci.yml` has two jobs:

- **offline** — `ruff check`, `ruff format --check`, `pytest -q`. Runs on every push/PR,
  no secrets needed.
- **evals** — `python -m evals.run --tags core --mode batch`, gated on a PR labeled
  `run-evals` (never on a schedule). Requires the `ANTHROPIC_API_KEY` repo
  secret; the job skips (does not fail) if the secret isn't configured.
  Fails if the core subset's numeric accuracy or trajectory validity drops below 90%
  (`evals/ci_gate.py`); uploads `report.md` as a build artifact either way.

## Final baseline run (Ticket T21)

> Historical: written for the 41-case portfolio. The suite now has 56 cases (51 tuned + 5
> holdout); the command and the scorecard structure still apply, with a `trade` row.

The command to reproduce the full 41-case portfolio, including the holdout set, exactly
as this ticket left it:

```bash
python -m evals.run --mode batch --workers 4
```

No `--tags` filter — this runs all 41 cases (36 tuned + 5 holdout) in one pass, so the
holdout cases are graded under the exact same conditions (same session, same model, same
run timestamp) as everything else, not as a separately-run afterthought that could drift.

**Expected scorecard structure** for the write-up of that run:

1. **Per-tag aggregates for the 36 non-holdout tags** (`adversarial`, `core`, `lookup`,
   `pricing`, `risk`, `robustness`, `rv`, `scenario`) — same shape as every prior
   scorecard in `evals/scorecards/`: numeric accuracy, trajectory validity,
   unsupported-number rate, refusal pass rate, qualitative avg, per tag.
2. **A separate "Holdout" section, not folded into the tag aggregates above**, with its
   own aggregate row (n=5) and its own per-case table. It must not be averaged into
   `core` or any other tag's numbers, and no tag-level number elsewhere in the scorecard
   should silently include the 5 holdout cases.
3. **One explanatory sentence next to the holdout section**, close to: *"Reported
   separately because these 5 cases were frozen after a single `--dry-run` check and
   never re-tuned against their own results (see this README's 'Holdout set' section and
   BLUEPRINT.md §10) — folding them into the tag averages above would mix a measurement
   of genuine generalization with 36 cases whose specs were iteratively corrected against
   their own output, making the blended number uninterpretable as either one."*
4. Per this file's holdout rule: if any holdout case scores badly, the write-up reports
   the score and, if the cause looks like a spec defect rather than a model failure,
   names that suspicion explicitly — it does not fix the case as part of writing up the
   run that just measured it.

This section documents the command and structure only. The live run itself is Ticket
T21's explicit hold-out — see the ticket for who runs it.
