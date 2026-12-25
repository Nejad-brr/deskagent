# ADR-002: Model routing — Sonnet default, Opus behind a flag, Haiku for rubric grading

## Status

Accepted (Ticket T16; originally scoped as BLUEPRINT.md's Ticket T12).

Updated 2026-12-25: the default is now `claude-sonnet-5-6`. The policy (Sonnet by default, Opus
behind a flag, Haiku for rubrics) is unchanged; see "Update" at the end. The sections in between
describe the original choice.

## Context

Three distinct jobs in this system need an LLM, and they aren't the same job:
orchestrating a multi-step tool sequence and writing the final note (the agent loop,
`core/loop.py`), scoring a note against a qualitative rubric text (the eval harness's
rubric grader, `evals/graders/rubric.py`), and — hypothetically — the agent loop again on
whatever case turns out to be hard enough that the default model's trajectory accuracy
degrades. `BLUEPRINT.md` §3.3 states the routing policy as a table; this ADR is that
policy's justification and the empirical evidence for it, so the routing choice is a
measured claim rather than a default nobody re-examined.

## Options considered

1. **Sonnet (`claude-sonnet-4-6`) default for the agent loop, Opus (`claude-opus-4-8`)
   behind an explicit `--model opus` flag, Haiku (`claude-haiku-4-5-20251001`) for the
   rubric grader (chosen).**
2. **Opus for everything.** Simpler (one model, no flag, no "is this case hard enough"
   judgment call), but pays Opus pricing on every one of the 36 portfolio cases and every
   rubric-graded case, whether or not the extra capability changes the answer.
3. **Sonnet for everything, including rubric grading.** Removes the Haiku dependency, but
   grading a short rubric ("does the note cite the DV01 numbers") is not a task that needs
   agentic tool-orchestration capability — paying Sonnet-per-token rates for it is waste
   with no measured accuracy benefit, and rubric grading already runs as a batched,
   API-cost-bearing step (`evals/graders/rubric.py`'s `grade_rubric_batch`) whose cost
   scales with every qualitative case in a run.

## Decision

**Option 1**, per `BLUEPRINT.md` §3.3's table. Concrete evidence Sonnet is the right
*default* rather than a cost-cutting compromise: in the committed baseline run
(`evals/runs/20260711T143940Z`, cited in `evals/scorecards/2026-07-11_baseline_v2_full.md`
and `README.md`'s "Scorecard headline"), the `pricing` tag scores **100% trajectory
validity (5/5 cases)** with Sonnet, and 4 of those 5 cases individually pass **numeric at
100%** too, each for $0.028-$0.066 (`report.md`'s per-case cost column:
`pricing_cms_forward_5y30y` $0.0547, `pricing_cms_spread_option_normal_method` $0.0331,
`pricing_implied_correlation_roundtrip` $0.0276, `pricing_steepener_reference_demo`
$0.0657). The 5th pricing case's numeric FAIL at that snapshot
(`pricing_steepener_coupon_decomposition_witness`) was diagnosed in the scorecard's "Known
behaviors" #1 as two **grader** gaps (an over-narrow `label_match`, and no
difference-of-two-claims rule) — not a model reasoning failure; both were closed by
Ticket T11's `evals.schema.ExpectedDeltaOf` (see `evals/cases/
pricing_steepener_coupon_decomposition_witness.yaml`'s T11 P1 comments), with no model or
routing change involved. The whole 36-case portfolio run with Sonnet cost **$2.3803**
total (scorecard "Totals" section) — evidence that the default model's cost profile
supports running the full suite routinely, not just a hand-picked subset.

None of this evidence shows Opus is *unnecessary* in general — it shows Sonnet clears the
bar on the cases measured so far, which is exactly the condition under which routing to a
cheaper default is justified. `--model opus` exists precisely for the day a case's
trajectory accuracy drops below that bar; it isn't there yet.

## Consequences

- The routing table is an **empirical, re-testable claim**, not a fixed architectural
  commitment: it is falsifiable by the same scorecard mechanism that currently supports
  it. If a future case (or a harder addition to the portfolio) shows Sonnet's trajectory
  accuracy degrading, the fix is to run it with `--model opus`, add the comparison to a
  new dated scorecard, and update this ADR's evidence — not to change the default without
  a number behind the change (CLAUDE.md rule 10's cost-consciousness rule applies equally
  to "make it Opus by default").
- Every scorecard going forward must report cost alongside accuracy per `BLUEPRINT.md`
  §3.3 ("accuracy *and* cost per model"), so this ADR's evidence trail doesn't go stale
  silently.
- The rubric grader stays on Haiku independent of what the agent loop's default model is
  — grading a rubric and orchestrating a pricing sequence are different jobs with
  different capability floors, and conflating them would hide the actual cost driver
  (agent loop token volume dominates; grading is a small, fixed-shape task per case).

## Update (2026-12-25): `claude-sonnet-5-6` replaces `claude-sonnet-4-6`

Same prompt (`system_v5`), same 42 non-holdout cases, same graders:

| | `claude-sonnet-4-6` | `claude-sonnet-5-6` |
|---|---|---|
| Run | `20261224T181440Z` | `20261225T104141Z` |
| Wrong registered figures | 0 | 0 |
| Unsupported numbers flagged | 87 | 13, all grader noise |
| Notes with a wrong statement (found by reading) | at least 3 | 0 |
| Cost | $1.88 | $1.12 |
| Median time per case | 24 s | 12 s |

The wrong statements are the reason for the change, for example CMS30 at 3.06% "below" CMS2 at
2.67%. Scores did not show them, and two prompt versions did not remove them.

Limits: one run per model, on the synthetic market, and on cases used to tune the prompt and the
label patterns. The holdout set was run once on the new
model only (numeric 60%, both failures being labels; every figure is right). The model always thinks before answering, and
those tokens count against `max_output_tokens_per_call`; the longest answer took 2,665 of 4,000.
A model without a price in `tracing/pricing.py` is still costed at `claude-sonnet-4-6` prices, so
the cost budget is no looser than before.
