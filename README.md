# deskagent

An LLM agent that answers EUR rates-desk questions by orchestrating the [`eurates`](https://github.com/Nejad-brr/eurates)
pricing library through typed tool use — with a versioned evaluation harness that
measures, rather than asserts, how well it does that.

## The thesis

Four design principles run through every part of this repo (`BLUEPRINT.md` §1.2):

1. **LLM as orchestrator, not calculator.** All arithmetic lives in tested NumPy/SciPy
   code (`eurates`). The agent's job is planning, tool selection, parameterization, and
   synthesis — never mental arithmetic.
2. **Provenance or it didn't happen.** Every numeric claim in the agent's final note must
   map to a tool result in the run trace. This is enforced mechanically by the eval
   harness's provenance grader, not just requested in a prompt.
3. **Evals are the product.** An agent without a benchmark is a demo. The eval suite is
   versioned, regradable offline, and gates every change to prompts, tools, or models.
4. **Cost is a first-class constraint.** Prompt caching, per-query budgets, model routing,
   and a worker-pool "batch mode" for eval runs are designed in from day one, not bolted
   on after a surprise bill.

## A concrete example

```
deskagent ask "Price the single CMS 30Y-2Y steepener coupon fixing in 5Y, rho 0.75"
```

> Since `system_v3`, "the 5Y steepener" means a whole 5-year trade, priced in EUR by
> `price_trade` ([ADR-008](docs/decisions/ADR-008-whole-trades-and-public-data.md)). The run
> below predates that and shows the single-coupon tools.

Tool trajectory (from a real run, `evals/runs/20260711T143940Z/pricing_steepener_reference_demo.jsonl`):

```
create_market_session → compute_cms_forward (30Y) → compute_cms_forward (2Y)
  → price_steepener_coupon → get_smile (30Y) → get_smile (2Y)
```

Excerpt of the resulting note:

> **Thesis:** The 5Y CMS 30Y-2Y steepener (4x leverage, 0% floor, 6% cap, ρ=0.75) prices
> at an expected coupon of 2.45% p.a. under Gaussian copula replication. The CMS30
> convexity adjustment (51.4bp via static replication) is the dominant uplift driver
> relative to the raw swap forward spread; the CMS2 convexity is near-negligible at
> 2.2bp. The floor is binding and meaningfully raises the coupon above the uncapped
> linear expectation.
>
> | | Swap Fwd | CA (replication) | CA (Hagan) | CMS Rate |
> |---|---|---|---|---|
> | CMS 30Y | 2.546% | +51.4bp | +41.3bp | 3.060% |
> | CMS 2Y | 2.649% | +2.2bp | +1.6bp | 2.671% |
>
> With ρ=0.75, 4x leverage, 0% floor, 6% cap, the Gaussian copula pricer returns an
> expected coupon of **2.446%**.

> **Superseded figure.** This run used `eurates` 0.1.0, which overpriced the steepener:
> the same case is **2.27%** with 0.2.0. The committed scorecards predate the fix too and
> are not comparable with new runs.

Every number above (2.546%, 51.4bp, 3.060%, 2.446%, ...) is a `NumberedClaim` in the
note's `key_numbers`, each tagged with the tool call it came from — that's what the
provenance grader checks mechanically rather than trusting the prose.

## Scorecard headline

Current agent: `system_v5` on `claude-sonnet-5-6`, 42 cases, $1.12, median 12 s per case. These
cases were used to tune the prompt and the graders' label patterns, so read this table as a
regression check, not as an unbiased score; the holdout result is below it.

| tag | n | numeric acc. | trajectory validity | unsupported-number rate |
|---|---|---|---|---|
| adversarial | 3 | 100.0% | 100.0% | 0.0% |
| core | 12 | 100.0% | 100.0% | 4.8% |
| lookup | 5 | 100.0% | 100.0% | 6.7% |
| pricing | 5 | 90.0% | 100.0% | 0.0% |
| risk | 5 | 100.0% | 100.0% | 17.7% |
| robustness | 5 | 100.0% | 100.0% | 0.0% |
| rv | 5 | 100.0% | 100.0% | 0.0% |
| scenario | 8 | 100.0% | 100.0% | 0.6% |
| trade | 6 | 100.0% | 100.0% | 10.6% |

Holdout set, 5 cases never tuned on their results, raw score: numeric acc. 100.0%, trajectory
validity 96.7%, unsupported-number rate 0.0%, refusal 100.0%. Two cases were new; the other three
had been run once before, when the set scored 60.0% numeric on labels alone. The one failure is a
call the tool rejected and the agent corrected. Five cases show no problem; they do not prove an
error rate.

In the table, the one numeric failure is a label the grader does not recognise; the figure is right. The 13
unsupported numbers were read one by one: units ("per +1bp") and wording, no invented figure. See
`deskagent/prompts/CHANGELOG.md` and [ADR-002](docs/decisions/ADR-002-model-routing.md).

The rest of this section is `system_v2` on `eurates` 0.1.0, kept for the record; it does not
describe the current agent.

From the last baseline (`system_v2`, post-ADR-004 flat tool inputs), full 41-case
portfolio (36 tuned cases + the 5-case holdout set, reported separately — see below),
Sonnet, graders current through Ticket T24:

| tag | n | numeric acc. | trajectory validity | unsupported-number rate |
|---|---|---|---|---|
| adversarial | 3 | 100.0% | 100.0% | 11.5% |
| core | 10 | 100.0% | 100.0% | 19.2% |
| lookup | 5 | 100.0% | 100.0% | 28.5% |
| pricing | 5 | 90.0% | 100.0% | 18.7% |
| risk | 5 | 90.0% | 100.0% | 11.2% |
| robustness | 4 | 100.0% | 100.0% | 4.3% |
| rv | 5 | 100.0% | 100.0% | 35.2% |
| scenario | 8 | 100.0% | 100.0% | 11.2% |

The 5-case holdout set (never blended into the table above — see why in the scorecard):
numeric acc. 65.0%, trajectory validity 100.0%, unsupported-number rate 27.4%, zero
`fabricated_claim` findings across all 41 cases including holdout.

Full breakdown, methodology, cost/latency, and per-case detail:
[`evals/scorecards/2026-07-15_final_baseline.md`](evals/scorecards/2026-07-15_final_baseline.md)
(supersedes `2026-07-11_baseline_v2_full.md`, kept for its historical root-cause record —
see that file's own superseded-notice header).

**Honest limitation:** the unsupported-number rate — figures the note states in prose or
markdown tables without a matching `key_numbers` entry — sits at 15-38% across most tags,
well above the ≤2% target in `BLUEPRINT.md` §1.5. The dominant cause is understood (tool
output restated in a table without being individually registered as a claim) and the fix
was not the prompt (`system_v5` asked for it without effect) but the model, see the first table.

## Architecture

```
 user query ─► CLI / Streamlit
                  │
                  ▼
          ┌─────────────────┐   messages + tool schemas (cached)
          │   Agent Loop    │ ─────────────────────────────► Anthropic API
          │  (core/loop.py) │ ◄───────────────────────────── (Sonnet default)
          └───────┬─────────┘   text / tool_use blocks
                  │ dispatch(tool_name, args)
                  ▼
          ┌─────────────────┐        ┌──────────────────────┐
          │  Tool Registry  │ ─────► │  eurates toolpack     │
          │ (pydantic I/O)  │        │  MarketSession store  │──► eurates lib
          └───────┬─────────┘        └──────────────────────┘
                  │ every event
                  ▼
          ┌─────────────────┐
          │     Tracer      │──► runs/*.jsonl ──► Streamlit viewer / eval graders
          └─────────────────┘
```

`core/` and `registry/` are domain-agnostic (no `eurates` imports, enforced by a test);
`toolpacks/eurates_pack/` is the only place the pricing library is touched. That split is
the whole argument for "orchestrator, not calculator": swap the toolpack and the same
loop, budgets, and eval machinery work on a different domain (`BLUEPRINT.md` §8's
`voltlib` roadmap item).

Full design: [`BLUEPRINT.md`](BLUEPRINT.md). Design decisions with eval evidence:
[`docs/decisions/`](docs/decisions/) —
[ADR-001](docs/decisions/ADR-001-single-agent.md) (single-agent loop, not multi-agent),
[ADR-002](docs/decisions/ADR-002-model-routing.md) (Sonnet default / Opus flag / Haiku
rubric grader),
[ADR-003](docs/decisions/ADR-003-provenance-rule.md) (provenance graded mechanically, not
by confidence),
[ADR-004](docs/decisions/ADR-004-flat-tool-inputs.md) (the tool-input schema fix that took
8 blocked eval cases to 8/8 live successes), and
[ADR-005](docs/decisions/ADR-005-trace-provenance-check.md) (closing the `key_numbers`
trace-fabrication gap D1/D1.1 left open),
[ADR-006](docs/decisions/ADR-006-rubric-grader-sync-transport.md) (rubric grader defaults
to the standard API, not the Message Batches API, which measured 7.5+ hours of latency for
a single request),
[ADR-007](docs/decisions/ADR-007-rubric-refusal-direction-not-penalized.md) (rubric grader
must not penalize a decline for naming a withheld result's direction, found while writing
the final baseline scorecard), and
[ADR-008](docs/decisions/ADR-008-whole-trades-and-public-data.md) (whole-trade tools and
an optional public market source). [ADR-011](docs/decisions/ADR-011-real-market-evals.md) adds
eval cases on one real market day, whose rates stay on the machine that runs them.

## Quickstart

```bash
# Install (editable, with dev/eval/viewer extras)
pip install -e ".[dev]"

# Export your API key (only needed for live agent runs / live evals)
export ANTHROPIC_API_KEY=sk-...

# Ask the agent a question, with a trace written to disk
deskagent ask "Price the 5Y CMS 30Y-2Y steepener, rho 0.75" --trace runs/demo.jsonl

# Or run the 3-minute demo script (5 queries, each with its own trace)
bash demo/demo_queries.sh

# Offline unit tests (no API calls, CLAUDE.md rule 3)
pytest -q

# Evals: validate every case + fixture cross-reference first, free, no API calls
python -m evals.run --dry-run

# Then run the small CI-gated core subset live (costs money)
python -m evals.run --tags core --mode batch

# Explore any trace (from `deskagent ask` or an eval run) visually
streamlit run deskagent/tracing/viewer.py

# Ask from the desk app instead (eurates checked out next to this repository, ADR-009)
(cd ../eurates && ../deskagent/.venv/bin/streamlit run app/desk_app.py)
```

See [`evals/README.md`](evals/README.md) for the full eval-runner reference (tags, batch
mode, `--regrade`, `--provenance-debug`).

## Limits and non-goals

Deliberate v1 scope cuts (`BLUEPRINT.md` §1.4):

- **No RAG / document ingestion.** Different skill, different project.
- **Synthetic market by default** (`eurates.data.synthetic`), a *requirement* for
  reproducible evals. Ask explicitly for real data and the agent loads curves from free
  public sources: indicative levels, a day or two old, with vols that remain synthetic.
- **No callable, running or amortising trades.**
- **`eurates` is pinned to a tag** (`pyproject.toml`, currently `v0.4.0`). The fixtures
  under `evals/fixtures/` and every committed scorecard were generated against that exact
  version. Bumping the pin is not a routine dependency update: it invalidates ground
  truth, so it must be followed by `python -m evals.fixtures.build` and a freshly dated,
  re-committed scorecard before the new pin is trusted.
- **No multi-agent orchestration.** A desk query is deep (sequential, conditioned steps),
  not wide (parallel, independent subtasks) — see `docs/decisions/ADR-001-single-agent.md`
  once Ticket T12 lands, or `BLUEPRINT.md` §3.2 for the reasoning now.
- **No autonomous trading semantics.** The agent produces analysis, never "recommendations
  to execute."
- **No fine-tuning.** The bet is on architecture + prompting + evals, not weight updates.

Known behaviors worth knowing before you trust an output (full detail in the scorecard's
"Known behaviors" section):

- Residual unsupported-number rate above target (see Scorecard headline above).
- The numeric grader occasionally needs a case-specific fix for label ambiguity or a
  derived-value check (`evals/schema.py`'s `ExpectedDeltaOf`, added in Ticket T11) — the
  grader is code, and like any code it has bugs that get found and fixed, tracked the
  same way as agent bugs.
- Grader/case-spec fragility, not model behavior (fixed, Ticket T25): the agent always
  computed and stated both figures correctly for `risk_parallel_vs_sum_key_rate`, but the
  case's own `"parallel"` `label_match` used to ambiguously match a second,
  differently-scoped claim that also contains the word "parallel" — which the grader
  correctly refused to guess between (T15's ambiguity hard-fail) rather than silently
  picking one. The `label_match` is now `^`-anchored with a negative lookahead excluding
  "difference"/"minus"; see the scorecard's "Known behaviors" section for detail.

## How this was built

Spec-driven development: `BLUEPRINT.md` is the authoritative design doc, `CLAUDE.md` is
the binding rulebook for any coding agent (human-directed, via Claude Code) working in
this repo — scope discipline per ticket, immutable versioned prompts, no API calls in
unit tests, pydantic at every boundary, structured errors, cost budgets that don't move
to make a test pass. Each ticket in `BLUEPRINT.md` §9 (T0 through T12, this README being
T11's own deliverable) is implemented the same way: one ticket, one branch, one PR,
acceptance criteria checked before merge — the tickets themselves are the changelog of
how this codebase came to exist.

## License

MIT — see [`LICENSE`](LICENSE).
