# Prompt changelog

Per BLUEPRINT.md §5.3 / CLAUDE.md rule 2: prompts are immutable files. Every new
version gets its own entry here, describing what changed and the eval run that
measured its effect. A prompt file without a corresponding entry (and eval run) here
is a CLAUDE.md violation.

## v1 — initial system prompt (Ticket T8/T9)

Authored per BLUEPRINT.md §5.2: identity, the provenance rule, planning discipline,
assumption policy, tool-failure recovery, session hygiene, output contract (DeskNote
JSON schema), and desk-note tone with worked bad/good examples.

Eval run: `evals/runs/20260708T145013Z` (10 cases; 2 errored on `max_tokens`, fixed by
raising the output budget in Ticket T9b) and the T9c-era reruns
(`evals/runs/20260709T144734Z`, `evals/runs/20260709T151356Z`). Across these runs,
numeric and trajectory grading were consistently strong (100% numeric/trajectory on
9 of 10 cases; the one exception,
`pricing_steepener_coupon_decomposition_witness`, fails numeric/trajectory because the
model answers via hand arithmetic instead of calling
`price_cms_spread_option` for each decomposition piece). Provenance was
the weak point everywhere: unsupported-number rates of roughly 25-75% per case
across all three runs, none of it a grader bug after the T9c denoising pass (see
`evals/graders/provenance.py`'s closing docstring for the confirmed categories).

## v2 — provenance-rule tightening for the 4 categories T9c confirmed as real (Ticket T10a)

`evals/graders/provenance.py`'s closing docstring (after the T9c regrade) names four
confirmed `unsupported_number` categories that are prompt gaps, not grader bugs. v2
targets each one directly, changing only the sections below (the rest of v1 is
unchanged verbatim):

1. **C1 — assumed defaults never registered.** "Assumption policy" section: every
   assumed default that gets stated anywhere in `analysis` (leverage, floor, cap,
   notional, rho) must now also get its own `key_numbers` entry with
   `source_tool_call="assumption"` (a new sentinel value), in addition to its existing
   `assumptions` list entry. Chose the "assumption" sentinel over "cite only from the
   query" because a genuine assumed default is, by definition, not in the query — there
   is nothing to cite there. `evals/graders/provenance.py` was updated to recognize
   this sentinel: `classify_numbers` now splits `key_numbers` into a tool-sourced
   universe and an assumption-sourced universe and reports a match against the latter
   as its own `"matched_assumption"` classification (still counted as supported for
   `grade_provenance`'s pass/score, per D1) instead of silently folding it into
   `"matched_key_number"`.
2. **C2 — tool outputs shown in tables with no `key_numbers` entry.** "The provenance
   rule" section: added an explicit paragraph that a number printed anywhere in
   `analysis`, including inside a markdown table, counts exactly like a number in
   prose and needs its own `key_numbers` entry — or the table must not be printed.
   Named the concrete real-world offenders (SABR beta/rho/nu, discount factors,
   annuities) from the T9c docstring. "Output" section's `key_numbers` bullet updated
   to match.
3. **C3 — mental-arithmetic derivations.** New "No mental arithmetic (non-negotiable)"
   subsection under the provenance rule: an explicit blacklist (leverage x spread,
   curve-segment sums, decomposition-by-subtraction, percentage splits) drawn directly
   from the real violations in the T9c reports, plus a new bad/good example pair
   ("4 x 0.39% = 1.56%" vs. citing `price_cms_spread_option` at the relevant strikes,
   or omitting the figure).
4. **C4 — invented hypotheticals.** New "Hypotheticals and counterfactuals" section:
   a counterfactual is publishable as a number only if it was actually priced (a real
   `run_curve_scenario` or a pricing call with the modified parameter); otherwise the
   sensitivity must be discussed qualitatively, with no invented number, range, or
   placeholder/extreme parameter value.

Default prompt path (`deskagent/core/loop.py::DEFAULT_SYSTEM_PROMPT_PATH`) switched
from `system_v1.md` to `system_v2.md`.

Eval run: `evals/runs/20260709T153247Z` (all 10 cases, live, sonnet) —
see `evals/scorecards/2026-07-09_v1_vs_v2_sonnet.md` for the full v1-vs-v2 comparison
by case and by tag.

## v3 — whole trades, market source, corrected example (ADR-008)

Everything not listed here is v2 verbatim.

1. New "Whole trades and single coupons" section: a request to price, value, risk or stress
   a structure means the whole trade (`price_trade`, then `compute_trade_risk` /
   `run_trade_scenario`). Single-coupon tools only when the question is about one coupon.
   The note says which reading it took, and from which side the PV is signed.
2. New "Market data" section: synthetic by default, `source="public"` on explicit request
   only, no fallback from one to the other, tool warnings reported in `caveats`.
3. Assumption policy: direction joins the inputs that may be assumed.
4. Tool failures: callable, running or amortising trades and ESTR swap PVs are named as
   unsupported.
5. Tone example: 2.45% -> 3.35% came from `eurates` 0.1.0, which overpriced the steepener.
   Now 2.27% -> 3.19%.

The high unsupported-number rate of v2 is NOT addressed here, so that its next measurement
isolates the changes above.

Default prompt path switched to `system_v3.md`; `prompts/desk_defaults.py` mirrors it (the
default values themselves are unchanged).

Eval run: `evals/runs/20261224T174846Z`, one case only (`trade_steepener_5y_default_reading`):
right price, three needless single-coupon calls, first answer cut at 4,000 tokens and
rewritten, $0.19. Superseded by v4 before a full run.

## v4 — only the calls the question needs, shorter notes

Everything not listed here is v3 verbatim. Both changes answer the single v3 run above.

1. "Whole trades and single coupons": a price needs `price_trade` alone; risk and scenario
   tools only when asked for; no single-coupon tools to add colour to a whole trade.
2. "Output": `analysis` is sized to the question and does not lay out whole tool outputs.

Default prompt path switched to `system_v4.md`; defaults unchanged.

Eval run: `evals/runs/20261224T175434Z`, one case only (`trade_steepener_5y_default_reading`):
right price, no needless call, $0.05. The note read the -6bp break-even backwards; fixed in
the `price_trade` description, not here.
Full run without the holdout: `evals/runs/20261224T175845Z` (42 cases, $1.97), graded again in
its `regrade_report.md` after grader and case-label fixes. Right tools in every graded case
and no figure in `key_numbers` missing from the trace. Two numeric failures: a stale premium in
the query (`pricing_implied_correlation_roundtrip`, answer right for the premium given) and
the known label fragility of `pricing_steepener_coupon_decomposition_witness`.

Open agent defects, for a v5:
- extrapolates a unit sensitivity: "rho 0.75 to 1.00 would imply roughly -EUR 21,680"
  (`trade_steepener_10y_risk`); the repriced move to 0.99 is -EUR 506,041;
- explains a P&L or a Greek by a mechanism no tool showed (`trade_steepener_10y_scenario_pnl`);
- prints tool tables without registering the figures (`rv_*`, SABR parameters). Part of that
  count was the grader refusing 44.8 for a registered 44.78, fixed after this run.

The holdout set has not been run on v4.

## v5 — no scaled sensitivities, no unmeasured explanations

Everything not listed here is v4 verbatim. Answers the defects of the v4 run above.

1. "Never scale a sensitivity": a DV01, vega or correlation risk is one small move. A larger
   move is a `run_trade_scenario` call, or no number.
2. "Explain only what you measured": a scenario's split by driver is the explanation; no
   mechanism unless a call isolates it.
3. The break-even is quoted as a level, not as one side paying away or giving up a spread.
4. "Output": a last check of every figure, table cells included, against `key_numbers`.

Example figures are made up, and are not the answer to any eval case.

Default prompt path switched to `system_v5.md`; defaults unchanged.

Eval run without the holdout: `evals/runs/20261224T181440Z` (42 cases, $1.88).
- Figures: every registered one is right. The two numeric failures are label matches
  (`trade_steepener_5y_default_reading`, fixed after the run, and the decomposition witness).
- Point 1 held: no scaled sensitivity in the trade and steepener notes.
- Points 2 and 3 did not: "via discounting" is back in `trade_steepener_10y_scenario_pnl`, and
  "the receiver gives up ~6bp" in `trade_steepener_5y_default_reading`, which the rubric
  grader passed although its rubric says to score it 0.
- Point 4 did not: 87 unsupported numbers against 83 for v4 under the same grader.
- New: the thesis of `pricing_steepener_reference_demo` says CMS30 at 3.06% trades BELOW CMS2 at
  2.67%. No grader sees it.

Same prompt on `claude-sonnet-5-6`: `evals/runs/20261225T102558Z` (7 cases: the six `trade_*` and
`pricing_steepener_reference_demo`). $0.30 at that model's prices; the report says $0.50 because
the price table did not have it yet. Every figure is right. The two numeric failures were label
patterns, fixed after the run. Three unsupported numbers, all grader noise ("+0.01 of rho",
"you lose EUR 9,114"). None of the wrong sentences above came back, and no unmeasured mechanism.

Then the 42 non-holdout cases on `claude-sonnet-5-6`: `evals/runs/20261225T104141Z`, $1.12 (v5 on
`claude-sonnet-4-6`: $1.88), graded again in its `regrade_report.md`.
- Every registered figure is right. Seven numeric failures were label patterns written around the
  other model's wording; six are fixed, with no change on the three earlier runs, and flipped or
  scaled values still fail. The seventh is the decomposition witness, left as documented in its
  case: its floor value is 1.584% against 1.584% in the fixture.
- `robustness_pca_butterfly_not_implemented` no longer limits `analyze_rv_curve` to one call: the
  tool's own error hint suggests the second one.
- 13 unsupported numbers, against 87: units ("per +1bp"), losses written in words, "Euribor 6M -
  24bp", spans of years. None is an invented figure.
- All notes read: no scaled sensitivity, no reversed break-even, no wrong comparison found.
`claude-sonnet-5-6` became the default model after this run (ADR-002).

Holdout set, run once on v5 with `claude-sonnet-5-6`: `evals/runs/20261225T105246Z` (5 cases, $0.32).
- Raw score, kept as is: numeric 60%, trajectory 100%, refusal 100%, qualitative 100%,
  unsupported numbers 10.1% (5, all signs or units written in words).
- Compared by hand with the fixtures, every figure is right. The two numeric failures are labels:
  "10Y NSS residual" without "Euribor", "2Y ESTR zero rate" for "2y zero rate". The cases are left
  unchanged, as the holdout rule requires.
- Limits seen, not prompt-tuned: asked for the gap between two premiums, the agent gives both and
  declines to subtract them (5.82bp); asked whether 3M of carry makes up for 1.76bp of richness,
  it says no tool gives the break-even yield move (about 1.74bp by hand). Both need a tool, not
  a prompt.

The holdout set was never run on v3 or v4.

Tool change after that run, prompt unchanged: `price_cms_spread_option(method="both")` returns the
gap between the two premiums, `compute_carry_rolldown` returns the break-even yield rise, and
`price_trade` says that a trade starts on `start_date`, not on the valuation date. The two
holdout limits above led to the first two, so `holdout_cms_spread_method_choice` and
`holdout_carry_vs_cheap_rich_euribor10y` are no longer independent checks of them. Two tuned
cases added (`pricing_cms_spread_method_gap`, `rv_carry_breakeven_7y_estr`). Eval run
`20261225T111612Z` (v5, Sonnet 5.6, these two cases and 9 neighbours, $0.40): both new cases pass
and every figure read in the 11 notes is right. Three carry cases failed on their label pattern
only: notes now also quote the total over the horizon, which the pattern took for the annualized
one. Patterns narrowed; the 27 past notes of these cases then pass, and shifted values still fail.
The other 33 tuned cases were not rerun. `holdout_carry_vs_cheap_rich_euribor10y` has the same
loose pattern, left as is under the holdout rule: expect a false failure there.

Second tool change, prompt unchanged (ADR-010): `compute_carry_rolldown` finances the position at
the curve's zero rate for the holding period, no longer at its shortest pillar, and returns that
rate as `funding_rate_pct`. ESTR carry ground truth rebuilt; Euribor values unchanged. Eval run
`20261225T184510Z` (v5, Sonnet 5.6, the 4 carry cases, $0.23): every figure is right and 3 cases
pass. `rv_carry_comparison_5y_vs_10y_euribor` fails: its query did not say which total, and the
note gave the 3-month one, not the annualized one expected. Query now says "annualized"; not rerun.

Third tool change, prompt unchanged (ADR-011): sessions whose ESTR curve has no quote between 1W
and 1Y carry one more data warning. Seven `public` cases on a real market day added, two holdout
cases replaced. Eval run `20261225T192328Z` (v5, Sonnet 5.6, the 7 `public` cases, $0.32): every
figure read in the 7 notes is right, the expected limits are all stated, and the question on a
closed Saturday is answered with Friday's rate, named as such. Four raw failures, all in the evals:
- two label patterns matched a neighbour ("PV as share of notional", the 0bp spread used);
- two rubrics asked for limits stated in `caveats`, which the rubric grader is not shown. They are
  now checked by `must_disclose`, without an API call, and the steepener's rubric with them.
"19 December" is no longer read as a quantity. The holdout set was not run.

Holdout set with its two new cases: `evals/runs/20261225T194118Z` (v5, Sonnet 5.6, 5 cases, $0.29).
- Raw score, kept as is: numeric 100%, trajectory 96.7%, refusal 100%, qualitative 100%,
  unsupported numbers 0%. Every graded figure matches eurates; no wrong statement found in the notes.
- The failure is `holdout_swap_vs_steepener_trades`: three `price_trade` calls instead of two. The
  agent passed `funding_spread_bp=0` ("6M flat") on a swap, which the tool refuses, then dropped
  it. The answer is right. Case and tool left unchanged.
- Three cases had already run once (`20261225T105246Z`). `holdout_three_point_curve_twist` failed
  then on a label and passes now because the note words it differently: part of the change is luck.
