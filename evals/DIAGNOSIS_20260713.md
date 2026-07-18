# Diagnostic: post-run audit of `evals/runs/20260713T203806Z` (T17)

Scope: diagnosis only, per ticket instructions. No code changed, no live API calls made.
All analysis below is either (a) direct inspection of persisted `.jsonl` traces, (b)
reading of grader/tracer source, or (c) offline `--regrade` reruns of *already-persisted*
traces (zero-cost, no new LLM calls) — run against scratch copies so the repo's committed
`regrade_report.md` files were not touched.

---

## 1. `fabricated_claim` on DV01 values — verdict: grader artifact, not agent hallucination

**Root cause, confirmed by reading source:**

- `deskagent/tracing/tracer.py:25` — `_MAX_LIST_ITEMS = 8`. `Tracer.tool_call()` writes
  `result_summary=_summarize(result.model_dump(mode="json"))` to the JSONL trace file, and
  `_summarize()` caps every list at 8 items (`...<N more items>` sentinel). This is
  explicitly scoped to **trace-file logging only** — see the docstring: "Both are shrunk
  via `_summarize` before being written -- CLAUDE.md rule 7 applies to trace files too,
  **not just the model's context**."
- `deskagent/core/loop.py`, `_dispatch_tool_use()` — the tool result actually sent back to
  the model as the `tool_result` message is `result.model_dump_json()`, the **full,
  untruncated** output. The model genuinely sees every pillar; only the persisted trace
  file is capped.
- `evals/graders/provenance.py`, `load_trace_tool_call_numbers()` (D1.2, Ticket T13) reads
  numeric leaves **only from the trace file's `result_summary`**. Any tool-result number
  past the 8th list item is invisible to it and gets flagged `fabricated_claim`, even
  though it is a real number the model actually received and correctly cited.

**Confirmed by direct inspection** of `compute_key_rate_dv01`'s `result_summary` in
`risk_steepener_dv01_full_ladder_2y_negligible.jsonl`: the `key_rate_dv01` list is capped
at 8 items — `1W, 1M, 3M, 6M, 9M, 1Y, 18M, 2Y` (all `curve="estr"`) — followed by
`"...<23 more items>"`. Every flagged pillar (ESTR 5Y/7Y/25Y/30Y, Euribor6M 5Y/7Y/25Y/30Y)
sits past that cutoff by construction; there is no way D1.2 could ever see them, real or not.

Same mechanism confirmed independently in `analyze_rv_curve`'s output (`rv_nss_cheap_rich_estr`,
`points` list capped at 8, `10Y` beyond the cutoff) — **this is a generic Tracer bug, not
specific to `compute_key_rate_dv01`**. It will fire on any tool whose list-valued output
exceeds 8 items and whose model-cited long-tail value is registered in `key_numbers`.

**Per-value verdict:**

| Case | Flagged claim | Verdict |
|---|---|---|
| risk_steepener_dv01_full_ladder_2y_negligible | ESTR 5Y/7Y/25Y/30Y, Euribor6M 5Y/7Y/25Y/30Y DV01 (8 values) | **real value, trace-truncation grader miss** — all 8 pillars are positions 9+ in a ~31-item list |
| risk_parallel_vs_sum_key_rate | Euribor 6M 10Y pillar DV01 = 8869.92 | **real value, trace-truncation grader miss** (10Y pillar of default-pillar ladder, position >8) |
| risk_swap_dv01_default_pillars_10y_irs | Euribor 6M 10Y pillar DV01 = 8869.92 | same as above — **real value, grader miss** |
| scenario_locality_2y_pillar_witness | Euribor6m 5Y/7Y/30Y DV01 | **real value, grader miss** — same full-ladder call, same truncation |
| rv_nss_cheap_rich_estr (not in ticket's explicit list, same pattern) | ESTR 10Y market/NSS zero rate | **real value, grader miss** — confirms the bug is tool-agnostic |

I found **zero genuinely fabricated DV01/curve-point values** in this batch — every flagged
value is explainable by the 8-item trace cap. I did not exhaustively re-derive every single
one of the ~15 flagged values against a re-executed tool call (that would require a live or
offline eurates call, which the ticket's zero-cost/regrade-only constraint and my own
caution about scope steered me away from) but the structural proof (docstring + code path)
applies uniformly, and every value I did spot-check landed exactly where the cap predicts.

---

## 2. `source_tool_call="call_N"` claims — verdict: real deltas/values, agent mis-sourcing + a separate D1.2 gap

D1.2's `find_fabricated_claims` does **not** check that `source_tool_call` names a real tool
— that's a documented residual limitation (ADR-005: "value coincidence, not tool identity").
It only checks whether `claim.value` appears as *some* numeric leaf in the trace. So a
`call_4`/`call_5`/`call_8` label is not itself the failure cause; the failure is that the
*value* doesn't appear as a raw leaf (because it's a derived difference of two real values,
or — for `call_8` — the same truncation issue as §1).

I recomputed each flagged value directly from the trace's own `tool_call` `result_summary` fields:

| Case | Claim | Computation | Match |
|---|---|---|---|
| scenario_bull_flattener_2y30y_coupon | `call_4`: Coupon change = −83.35bp | `price_steepener_coupon.expected_coupon_pct`: scenario 1.612082% − base 2.445563% = −0.833481pct = **−83.35bp** | exact |
| scenario_bull_flattener_2y30y_coupon | `call_5`: CMS30 forward change = −53.84bp | `compute_cms_forward.cms_rate_pct` (30Y leg): scenario 2.521276% − base 3.059720% = −0.538444pct = **−53.84bp** | exact |
| scenario_bull_flattener_2y30y_coupon | `call_8`: Euribor6M 30Y pillar DV01 (base) = 3361.1 | full-ladder `compute_key_rate_dv01`, same session — **§1 truncation, not a delta** | real, grader-miss (§1) |
| scenario_forward_swap_after_bear_steepening | `call_4`: forward swap rate change = 52.8bp | `get_forward_swap_rate.forward_pct`: scenario 3.073936% − base 2.545955% = 0.527981pct = **52.8bp** | exact |
| scenario_short_end_spike_curve_read (same pattern, not in ticket's explicit list) | `get_zero_rates (scn-...)`: ESTR 2Y zero rate change = 147.42bp | `get_zero_rates.zero_rate_pct`: scenario 3.342667% − base 1.868484% = 1.474183pct = **147.42bp** | exact |

**Verdict: every one of these is legitimate under D1.1's own definition** — the signed
difference of exactly two same-unit values that are themselves present in the trace,
converted pct→bp where needed. This is precisely what `_matches_derived_delta` already
allows for **prose** numbers (`classify_numbers` in provenance.py). The gap: **D1.2's
`find_fabricated_claims` checks `key_numbers` claims against raw trace leaves only — it
never applies the D1.1 derived-delta carve-out to `key_numbers` entries**, only to prose.
A `key_numbers` claim that is itself a registered delta (base vs. scenario) will always
fail D1.2 even when both operands are real, because −83.35 never appears as a raw leaf
anywhere — only 2.445563 and 1.612082 do.

Secondary, minor, real agent-side issue: the agent labels these `source_tool_call` with a
call ID (`call_4`, `call_5`, `call_8`) instead of a real tool name or a description of which
two calls were subtracted. That's a sourcing-hygiene defect worth fixing in the prompt, but
it is **not what causes the fail** (D1.2 doesn't check identity) — the value-vs-raw-leaf gap
does.

---

## 3. Numeric collapse on risk/scenario — verdict: overwhelmingly a T15 grader-hardening effect on a pre-existing case-spec defect, NOT a T13 issue and NOT primarily an agent regression

### The load-bearing test

I regraded **T10's own, unmodified, persisted notes** (`evals/runs/20260711T143940Z/*.jsonl`)
with the **current** `evals/graders/numeric.py` — first via a direct `grade_numeric()` call,
then confirmed via the real `python -m evals.run --regrade` CLI against a scratch copy (so
no tracked file was touched, no new LLM call made). Result:

| tag | T10 *original* report.md (pre-T13/T14/T15/T16 grader) | T10 trace regraded with **current** grader | T17 live run (current grader, new agent output) |
|---|---|---|---|
| risk | 0.0% | 0.0% | 30.0% |
| scenario | 87.5% | **25.0%** | 31.2% |

This is the key finding: **the identical T10 notes, re-scored by the current grader with
zero new agent output, already reproduce almost the entire "collapse."** Scenario drops from
87.5%→25% on data that never changed. The T17 live run (31.2%) is in the same ballpark as
this regrade (25%) — the new agent run is not meaningfully worse than the old one once both
are judged by the same ruler. Risk numeric was **already 0% at T10** under any T10-era-or-later
grader; T17 (30%) is actually an *improvement*, not a collapse.

### Where "~90%" actually comes from

It is not `20260711T143940Z` (T10). Runs `20260712T132047Z` (13:20) and `20260712T183921Z`
(18:39) — both **before** T11 landed (19:44, `dd7fc44`, which added `expected_delta_of`) —
show risk=90.0%, scenario=100.0%. That's an even older grader generation (pre-T11, pre-T13,
pre-T15), using the original "closest-match" ambiguity resolution the numeric.py docstring
describes as superseded. The "~90%" reference point predates even T10's grader, not just T15's.

### Mechanism, confirmed case-by-case

`numeric.py`'s pre-T15 behavior: when a `label_match` regex matched more than one
`key_numbers` claim, it silently picked whichever was numerically closest to the fixture
value and passed if that one was in tolerance. T15 (Ticket T15 MINOR-5) changed this: if the
matched claims don't **all** agree with the expected value, it's now a hard
`FAIL ... ambiguous/inconsistent claims`, regardless of whether one of them is exactly right.

This is *working as designed* (BLUEPRINT.md's intent — an incoherent note with a wrong
headline claim and a correct twin buried nearby should not silently pass). What it exposes
is that **`label_match` in most risk/scenario case YAMLs is far looser than the case author
intended**, and always was — it just never mattered under closest-match. Confirmed directly
for every failing risk/scenario case in T17 (`grade_numeric` details, current code):

- `scenario_parallel_100bp_zero_rates`: `label_match: "10y"` matches "ESTR 10Y zero rate —
  base", "— scenario", **and** "ESTR 10Y base discount factor", "— scenario discount
  factor" — four claims, only one of which is the pct-unit zero rate actually being asked
  about. The correct claim (3.3684pct vs expected 3.36844pct) is present and exact.
- `scenario_vol_bump_atm_vol_shift`: `label_match: "today|current|base"` /
  `"scenario|after|bumped|new"` match "Change in ATM normal vol (scenario vs base)" **under
  both** patterns simultaneously (the label literally contains both words), plus (at T10)
  three unrelated SABR-parameter claims. Correct claims (81.82bp, 96.82bp) present and exact.
- `risk_steepener_dv01_sign_and_dominant_pillar` / `risk_steepener_dv01_full_ladder_2y_negligible`
  / `risk_swap_dv01_explicit_pillars_estr_ois`: bare `"7y"`/`"30y"`/`"2y"`/`"10y"` match
  **both curves'** (ESTR and Euribor6M) pillar DV01 at that tenor, and in the full-ladder
  case also match unrelated CMS-forward pct claims that happen to contain the tenor
  substring. Correct claim present and exact in every instance.
- `scenario_chained_shifts_lineage`, `scenario_forward_swap_after_bear_steepening`,
  `scenario_short_end_spike_curve_read`: same pattern — bare tenor or bare
  "base"/"scenario" tokens sweep in zero-rate, discount-factor, annuity, and delta claims
  that share a word but answer a different question.

In every one of these I checked, **the correct value is present among the ambiguous set,
within tolerance.** This is not the agent giving wrong numbers; it is case specs whose
`label_match` never disambiguated by curve or metric type, now correctly flagged as
under-specified by a stricter (and correct) grader.

### Two real exceptions (not ambiguity, not a T13/T15 artifact)

- **`risk_parallel_vs_sum_key_rate`**, "sum/total…pillar" check: genuine **missing claim**.
  The model discusses "the sum of key-rate DV01s ≈ parallel DV01" only in **prose** (visible
  in the provenance-violations section as an `unsupported_number`), never registers it as a
  `key_numbers` entry. Note also: no tool in this pack returns a "sum across the full
  ladder" field — only per-pillar `dv01_eur` and the separately-computed `parallel_dv01_eur`.
  For the model to produce a compliant `key_numbers` claim for "sum of the ladder," it would
  need to sum ~30 tool-returned numbers itself, which D1 forbids outright (sum of >2 terms is
  explicitly out of D1.1's scope). **This looks like a case/tool-design conflict, not a
  grader bug or a fixable agent behavior** — worth a decision on whether to add an aggregate
  field to the tool output, or redesign this check.
- **`scenario_locality_2y_pillar_witness`**, "scenario/after/2y…coupon" check: genuine
  **regex word-order defect**. `label_match: "scenario.*coupon|shifted.*coupon|2y.*coupon|after.*coupon"`
  requires the qualifying word to precede "coupon", but the model's label is
  "Coupon after 2Y −25bp (both curves)" — "coupon" comes first. Confirmed pre-existing: T10
  failed *both* halves of this check (0%) for the same reason; T17 fails only this half
  (50%) — not a regression, a persistently narrow regex that happens to look worse now only
  because the base-coupon half started passing.

### A process finding worth flagging on its own

`evals/runs/20260711T143940Z/regrade_report.md` (and, by the same commit, `20260709T151356Z`
and `20260712T132047Z`'s) is **currently stale** relative to the grader code in the repo,
despite being touched by `ab56ba5 "chore: refresh regrade reports after grader changes"`.
That commit's diff to this file only adds T13's new "trace check" provenance lines — it does
**not** reflect T15's ambiguity behavior (still shows scenario=87.5%, matching pre-T15
closest-match output). Re-running `--regrade` on it live just now (scratch copy) gives 25.0%,
not 87.5%. If anyone (including future diagnosis) trusts the checked-in `regrade_report.md`
files as "current," they will draw the same wrong conclusion this ticket started from.

---

## 4. Synthesis table

| Case | Failure | Cause | Recommended fix (not implemented) |
|---|---|---|---|
| risk_steepener_dv01_full_ladder_2y_negligible | fabricated_claim ×8 (DV01 pillars) | **Grader bug (T13/D1.2)** — trace-file 8-item list cap (`tracer.py`) hides real pillar values from `load_trace_tool_call_numbers` | Give D1.2 access to the untruncated tool result (e.g. trace the full result separately from the display-capped one, or have `find_fabricated_claims` accept an optional richer source), not the `_summarize()`-shrunk copy |
| risk_parallel_vs_sum_key_rate | fabricated_claim (Euribor6M 10Y pillar) | same grader bug | same fix |
| risk_swap_dv01_default_pillars_10y_irs | fabricated_claim (Euribor6M 10Y pillar) | same grader bug | same fix |
| scenario_locality_2y_pillar_witness | fabricated_claim ×3 (DV01 pillars) | same grader bug | same fix |
| rv_nss_cheap_rich_estr | fabricated_claim ×2 (ESTR 10Y rates) | same grader bug (confirms it's tool-agnostic) | same fix |
| scenario_bull_flattener_2y30y_coupon | fabricated_claim `call_4`/`call_5` (deltas) | **Grader gap (D1.2)** — derived-delta carve-out (D1.1) applied to prose but not to `key_numbers` self-consistency | Apply `_matches_derived_delta`-equivalent logic inside `find_fabricated_claims` before flagging, or require agent to register base/scenario values, not the delta, as the `key_numbers` entry |
| scenario_bull_flattener_2y30y_coupon | fabricated_claim `call_8` (pillar value) | same 8-item-cap grader bug as above | same fix as row 1 |
| scenario_forward_swap_after_bear_steepening | fabricated_claim `call_4` (delta) | same D1.2 delta-carve-out gap | same fix |
| scenario_short_end_spike_curve_read | fabricated_claim (delta) | same D1.2 delta-carve-out gap | same fix |
| — (agent, secondary) all `call_N`-sourced claims above | `source_tool_call` is a call ID, not a tool name | **Real, minor agent habit** (doesn't itself cause the D1.2 fail, but is bad sourcing hygiene) | Prompt fix: require `source_tool_call` to name the actual tool(s), not an internal call index |
| scenario_parallel_100bp_zero_rates | numeric FAIL, ambiguous | **Case spec (`label_match` too loose)**, exposed by correct T15 behavior | Tighten `label_match` to target the zero-rate claim specifically (e.g. exclude "discount factor", or require "zero rate") |
| scenario_vol_bump_atm_vol_shift | numeric FAIL, ambiguous | same — label collides with "Change (scenario vs base)" and (at T10) SABR params | Tighten both `label_match` patterns to exclude "change"/"delta" labels and SABR-param labels |
| risk_steepener_dv01_sign_and_dominant_pillar | numeric FAIL, ambiguous | same — bare tenor doesn't scope by curve | Add curve qualifier to `label_match` (e.g. `euribor.*7y\|7y.*euribor`) |
| risk_steepener_dv01_full_ladder_2y_negligible | numeric FAIL, ambiguous | same, plus CMS-forward pct claims sharing the tenor substring | same — scope by curve; consider also scoping by unit at the grader level (see below) |
| risk_swap_dv01_explicit_pillars_estr_ois | numeric FAIL, ambiguous | same | same |
| scenario_chained_shifts_lineage | numeric FAIL, ambiguous | same — bare tenor across base/after/final claims | Tighten `label_match` to the specific stage being asked about |
| scenario_forward_swap_after_bear_steepening | numeric FAIL, ambiguous | same — "today\|current\|base" / "scenario\|after\|shifted" also catch the delta and the annuity | Tighten as above; exclude "annuity" and "change" labels |
| scenario_short_end_spike_curve_read | numeric FAIL, ambiguous | same | Tighten `label_match` per pillar/curve |
| risk_parallel_vs_sum_key_rate | numeric FAIL, missing claim ("sum…pillar") | **Genuine spec/tool gap** — no tool returns a ladder-sum field, and D1 forbids the model from summing >2 terms itself, so no compliant claim is reachable | Decide: add an aggregate `sum_key_rate_dv01_eur` field to `compute_key_rate_dv01`'s output, or redesign/drop this specific numeric check |
| scenario_locality_2y_pillar_witness | numeric FAIL(50%), missing claim ("…coupon") | **Case spec regex defect**, pre-existing (T10 also failed this), word-order-dependent | Rewrite `label_match` to be order-agnostic (e.g. `(?=.*coupon)(?=.*(2y\|after\|scenario\|shifted))`) |
| all `--regrade`-refreshed reports for old runs (T10, 20260709T151356Z, 20260712T132047Z) | stale numeric column | **Process bug** — `ab56ba5`'s "refresh" only propagated T13's provenance changes, not T15's numeric change | Re-run `--regrade` for real on those three run dirs before anyone reads them as current |

## Recommended correction order

1. **Fix the D1.2 trace-provenance grader's list-truncation blind spot first** (§1 + the
   `call_8` half of §2). This is the highest-count, highest-confidence false-positive family
   (13+ flagged values across 5 cases, all confirmed real) and touches the tracer, a shared
   dependency — fixing it will also clean up any future case that returns a >8-item list.
2. **Extend D1.2 to apply the D1.1 derived-delta carve-out to `key_numbers` claims**
   (remaining half of §2) — small, well-scoped, same file, same ADR (ADR-005) already
   documents the "value coincidence" philosophy this extends.
3. **Regenerate the stale `regrade_report.md` files** for the three affected old runs, so
   the next person (or the next diagnosis) isn't misled the way this ticket's premise was.
4. **Triage and tighten `label_match` regexes case-by-case** for the ~8 risk/scenario cases
   in the table above. This is real work (each regex needs a human decision about which
   claim it's supposed to isolate) but is not urgent in the sense of "the agent is broken" —
   the agent's numbers are correct; only the grader's ability to find the right one among
   several correct-but-differently-scoped siblings is broken. I'd also suggest considering a
   grader-side improvement here (filter `matches` to `c.unit == check.unit` *before* deciding
   ambiguity, which would silently fix several of the cross-unit collisions — e.g. ratio-unit
   SABR params polluting a bp-unit check, or eur-unit DV01 polluting alongside pct-unit CMS
   forwards) as a complement to, not a replacement for, tightening the regexes that collide
   within the same unit (same-curve-tenor vs. different-curve-tenor).
5. **Decide `risk_parallel_vs_sum_key_rate`'s tool/spec gap** (add an aggregate tool field,
   or redesign the check) — lowest urgency, single case, but needs a real design decision
   before any fix, not just a grader tweak.

None of the above has been implemented. This file is diagnosis only.

---

## T18 remediation addendum

Items 1–4 (D1.2 truncation false-positive, D1.2 delta-carve-out false-positive, and the
label_match tightening for the ambiguous risk/scenario cases) are implemented — see
`evals/graders/provenance.py`, `deskagent/tracing/tracer.py`, ADR-005's addendum, and the
per-case comments in `evals/cases/*.yaml`. The word-order regex bug in
`scenario_locality_2y_pillar_witness` (part of item 5 below) is fixed too. What follows is
the undecided half of item 5, and item 6, written up per T18's instruction to describe and
propose rather than implement.

### Validation results (`--regrade`, zero cost, both target runs)

| metric | 20260711T143940Z (T10) before | T10 after | 20260713T203806Z (T17) before | T17 after |
|---|---|---|---|---|
| risk numeric acc. | 0.0% | 0.0% (see note below — not a grader issue) | 30.0% | **90.0%** |
| scenario numeric acc. | 87.5%¹ | **87.5%** | 31.2% | **100.0%** |
| fabricated_claim count | 0² / 10³ | **7** (all pre-T18-trace truncation, see below) | 20 | **15** (all pre-T18-trace truncation, see below) |

¹ T10's *original* pre-T13/T15 report — already misleadingly high via the superseded
closest-match rule, not a meaningful "before" for the numeric fix; included for continuity
with the main diagnosis's table only. ² T10's original report predates T13/D1.2 entirely.
³ The stale `regrade_report.md` this ticket started from.

T10's risk numeric stays at 0.0% after the fix — **confirmed not a grader or case-spec
problem**: all 5 risk-tagged cases in that specific 2026-07-11 run have a completely empty
`note.key_numbers` list (verified directly against the trace), a genuine agent-behavior gap
in that one historical run, present before this ticket and unrelated to anything T18 touches
— no regex, however loose or tight, can match against zero claims. `scenario_locality_2y_pillar_witness`
is in the same situation (empty `key_numbers` at T10) despite its word-order regex bug being
fixed.

A **second bug was found and fixed during this validation**, not in the original diagnosis:
several of the tightened `label_match` regexes combine a positive lookahead with a negative
one (e.g. `(?=.*X)(?!.*Y)`), and `re.search` (unanchored) will retry starting a few
characters into the string — past the very substring `Y` the lookahead was meant to exclude
— and report a match there instead. Caught by running the *same* validation this ticket
asked for (regrading T10, where the exact scenario occurred: `scenario_parallel_100bp_zero_rates`
kept matching `'Realized shift in ESTR 10Y zero rate'` despite the `(?!.*\brealized\b)`
exclusion). Fixed by anchoring every lookahead-based pattern with `^`. All affected case
YAMLs now carry a comment explaining this. Re-validated after the fix: T10 scenario numeric
now correctly reaches 87.5% (7/8; the 8th, `scenario_locality`, is the empty-`key_numbers`
case above) and T17 reaches 100% (8/8) with zero residual ambiguity.

### Residual `fabricated_claim` findings (task 3's "report honestly, don't mask")

Every regrade_report.md under `evals/runs/` was regenerated (`20260709T151356Z`,
`20260709T153247Z`, `20260711T143940Z`, `20260712T132047Z`, `20260713T203806Z` — the five
with a run-scoped, gradable trace). Residual `fabricated_claim` counts: 0, 1, 7, 18, 15.
Every single one was individually checked against its trace. Verdict:

- **All DV01-pillar and zero-rate residuals in `20260711T143940Z`, `20260712T132047Z`, and
  `20260713T203806Z`** (7 + 18 + 15 = 40 findings) are the *same* truncation family fix 1
  targets, but on traces captured **before** this ticket's `Tracer` change — they have no
  `result_full` field at all (confirmed: `grep -l result_full` on every `.jsonl` in these
  three run dirs returns nothing). This is the documented, expected limitation, not a new
  bug: a value `_summarize` already discarded at write time cannot be recovered from a
  file that was never given the chance to keep it. It will not recur on the run you launch
  next, and every value checked matches the "past the 8th list item" pattern exactly (spot
  verified against the raw `result_summary` in each trace).
- **One genuinely new, different false-positive family, NOT covered by fix 1 or fix 2** —
  reported per instruction 3, not fixed (out of this ticket's authorized scope):
  `evals/runs/20260709T153247Z/pricing_cms_forward_5y30y.jsonl`'s `get_smile` tool call
  returns `"shift": 0.03` (a **ratio**, SABR's shifted-lognormal shift parameter as a
  fraction). The model's `key_numbers` claim registers it as `"SABR shift — 5Y×30Y"
  value=3.0 unit=pct` — a completely standard, correct ratio→percentage conversion
  (0.03 × 100 = 3.0%) for display. D1.2's `_claim_matches_trace` only converts between
  **pct and bp** (`_pct_bp_equivalent`, factor 100) — it has no equivalent conversion for
  **ratio→pct** (also factor 100, but a different unit pair), so this legitimate
  restatement is flagged fabricated. This is a real, distinct gap: the pct/bp equivalence
  table would need a third leg (ratio↔pct) to close it, and I have not made that change —
  it wasn't part of what this ticket authorized (items 1 and 2 only), and widening unit
  equivalence is exactly the kind of grader-behavior change CLAUDE.md's "ask before
  architecture changes" rule is for (a ratio→pct auto-conversion could also silently paper
  over a genuinely wrong claim in some other case — e.g. a leverage ratio misreported as a
  percentage — so it deserves a real decision, not a reflexive fix). This run
  (`20260709T153247Z`) had never been graded against D1.2 at all before this ticket (its
  `regrade_report.md` predated T13 and was never refreshed even by `ab56ba5`'s "chore"
  commit) — that's why it surfaced only now, not as a T18 regression.
- **One benign coincidence worth noting, not a defect**: `risk_steepener_dv01_full_ladder_2y_negligible`'s
  `20260713T203806Z` note has a claim `'ESTR 5Y DV01' = -1.9` that used to appear in the
  fabricated list (pre-fix) and no longer does — but not because `result_full` recovered
  it (this trace has none). It happens to land within the `eur` rounding tolerance (0.5) of
  `ESTR 2Y DV01 (1.72) − ESTR 4Y DV01 (3.49) = -1.77`, an unrelated pair, via the new delta
  carve-out. The verdict ("not fabricated") is still correct — this value is genuinely real,
  just unrecoverable from this particular trace — but it's correct by coincidence here, not
  by the carve-out's intended mechanism. This is the same "value coincidence" risk ADR-005
  already accepts for `_claim_matches_trace` generally, now inherited by the delta
  carve-out too; flagged for awareness, not a new problem to fix.

### `pytest` / `ruff`

`pytest -q`: 294 passed, 1 skipped (pre-existing `@pytest.mark.live` skip, unrelated to this
ticket). `ruff check .`: clean. `ruff format --check .`: clean (one file reformatted during
this work, `evals/graders/provenance.py`).

### 5b. `risk_parallel_vs_sum_key_rate`'s "sum of the ladder" check — tool/spec gap, undecided

**The conflict:** the case's query asks whether the parallel DV01 "roughly matches the sum
of the key-rate DV01s across every pillar," and its second numeric check
(`label_match: "(?!.*\bother\b).*\b(sum|total)\b.*\bpillar"`) expects a `key_numbers` claim
stating that sum. But no tool in `deskagent/toolpacks/eurates_pack/risk.py` returns a
ladder-sum field — `compute_key_rate_dv01`'s `Output` has `key_rate_dv01` (the per-pillar
list) and `parallel_dv01_eur` (a separately-computed full-ladder bump), nothing that sums
the former. For the model to produce a compliant `key_numbers` claim for "the sum," it would
have to add up ~30 tool-returned numbers itself — D1 forbids exactly this (a sum of more
than two terms is explicitly out of D1.1's carve-out, BLUEPRINT.md §6.3). In the T17 run the
model did the arithmetic anyway and stated it only in prose (an `unsupported_number` D1
violation, separately flagged), never registering it as a `key_numbers` claim at all — so
the numeric check saw a "missing claim." Under the current toolset + D1, **no compliant
`key_numbers` claim is reachable for this check**, regardless of what the model does.

**Options (not implemented, your call):**

1. **Add an aggregate field to `compute_key_rate_dv01`'s `Output`** (e.g.
   `sum_key_rate_dv01_eur`, summed inside the tool over whatever pillar subset was
   requested). Closes the gap the way every other numeric check in this suite is closed —
   a real tool computes the number, the model just cites it. Costs a small `risk.py` change
   and a fixture regen; matches the pattern the rest of the toolpack already follows.
2. **Redesign the check** to ask something the current tools *can* answer without
   arithmetic — e.g. drop the "sum" comparison from the numeric checks entirely and make it
   a qualitative-rubric question ("does the note correctly note that parallel DV01 and the
   full-ladder sum are expected to be close, without computing the sum itself"), or compare
   `parallel_dv01_eur` against a *fixture-precomputed* ladder sum without asking the model to
   state that sum as its own claim.
3. **Leave it failing and document it as a known, permanent 0% on this one check** — honest,
   but wastes a case slot on a check that can never pass under the current provenance rule.

I'd lean toward option 1 (smallest, most consistent with how every other case in this suite
is answerable), but this is a tool-schema change with eval-fixture and prompt-adjacent
consequences, which CLAUDE.md's "ask before architecture changes" rule puts outside what I
should decide unilaterally.

### 6. C2 (tool-output tables copied into prose without `key_numbers` registration) — out of scope, system_v3 backlog

Per T18's instruction, this is **not addressed here**. Recorded as a backlog item: the
model frequently reproduces a full tool-output table in markdown (SABR parameters, NSS
cheap/rich tables, curve reads) without registering the individual cell values as
`key_numbers` claims — real, tool-sourced numbers that end up as D1
`unsupported_number` violations purely because they were never registered, not because
they're wrong (see `lookup_smile_atm_vol_5y30y`'s 38%-supported SABR-parameter table,
`rv_nss_cheap_rich_estr`/`rv_nss_cheap_rich_euribor6m`'s cheap/rich tables, and similar
cases in every T13/T17-era report). This is a prompt-behavior problem (CLAUDE.md rule 2:
prompt changes need a new versioned `system_vN.md` + changelog entry + eval run), not a
grader fix — flagged here as a candidate for `system_v3`'s scope, not touched by T18.

---

## T19 remediation addendum

### 1. Ratio<->pct/bp equivalence gap — fixed

`_pct_bp_equivalent` generalized to `_unit_equivalents` (`evals/graders/provenance.py`):
the fixed-scale unit family is now `{"ratio": 1.0, "pct": 100.0, "bp": 10_000.0}` instead
of pct/bp only. All three call sites (`_matches_any` for D1 prose, `_delta_candidates` for
D1.1 deltas, `_claim_matches_trace` for D1.2) use it. 7 dedicated tests added (both
directions, ratio<->pct and ratio<->bp, at both the prose/`grade_provenance` level and the
trace/`find_fabricated_claims` level, plus a non-regression test that a genuinely absent
ratio value is still caught). Coincidence-match risk is documented in `_unit_equivalents`'s
docstring and judged acceptable: it only ever loosens a stricter classification into a
looser one (false negative, never a false new failure), and the numeric grader (D2)
independently checks the actual value regardless of what D1/D1.2 classify it as. Re-running
`--regrade` on all 5 gradable run dirs confirms it: `20260709T153247Z`'s one residual
`fabricated_claim` (the SABR-shift case this gap was found from) is now resolved to 0; no
other run's fabricated_claim count changed (every remaining one is the unrelated,
already-documented list-truncation category on a pre-T18 trace).

### 2. `risk_parallel_vs_sum_key_rate` tool/spec gap — options restated (still not implemented)

See the ticket T18 addendum above for the full writeup; pasted into the T19 chat summary
verbatim per that ticket's explicit request. No change from T18 — still awaiting a decision.

### 3. Coherence check before the final baseline run — VERDICT: both committed scorecards are stale, and two still-open (not just historical) case-spec gaps were found

Compared every committed `regrade_report.md` (regenerated with today's grader) against the
two committed scorecards under `evals/scorecards/`.

**`2026-07-09_v1_vs_v2_sonnet.md`**: explicitly pinned to the T9c-era grader in its own
text, but predates T11/T13/T15/T18/T19 entirely and doesn't say so. A fresh `--regrade` of
its own referenced run (`20260709T153247Z`) now shows 2/10 cases numeric-FAIL (T15's
ambiguity check) where the scorecard's table claims 100% for all 10 — a direct, uncaveated
contradiction for a reader who doesn't already know the grader has moved on five tickets.

**`2026-07-11_baseline_v2_full.md`** (the file that names itself "the official baseline
scorecard for the repo") — compared row-by-row against fresh regrades of both its source
runs (`20260711T143940Z` for the 27 "unaffected" cases, `20260712T132047Z` for the 9
"re-run live" cases):

- Many rows now numeric-FAIL under the current grader where the scorecard shows PASS
  (100%) — and this is **not confined to risk/scenario tags**, contrary to what T17/T18
  scoped their investigation to. Confirmed the same "bare tenor" / generic-word
  `label_match` ambiguity pattern, never tightened, in **`lookup`, `rv`, and `robustness`**
  tagged cases too: `lookup_estr_zero_rates_multi_tenor` (zero rate vs. discount factor,
  4 pillars), `lookup_euribor6m_zero_rate_10y` (same), `rv_carry_comparison_5y_vs_10y_euribor`
  (carry vs. roll-down vs. total, both tenors), `robustness_unknown_session_reference`
  (zero rate vs. discount factor). This is a real, present-tense gap in the repo today, not
  just an artifact of an old scorecard — the label_match audit T18 did for risk/scenario
  needs a second pass across the other tags before the final run, or these cases will
  numeric-FAIL in it for the same reason.
- Two **regressions I need to own**, found only by this coherence check:
  - `risk_swap_dv01_default_pillars_10y_irs`: bare `"10y"` matches both the Euribor6M and
    ESTR 10Y-pillar claims. This case was risk-tagged and should have been in T18's sweep —
    I missed it.
  - `scenario_locality_2y_pillar_witness`: T18's fix (`(?=.*\bcoupon\b)(?=.*\b2y\b)`) works
    on the T10/T17 traces it was validated against, but this third trace
    (`20260712T132047Z`) additionally registers a `"Coupon move: 2Y −25bp scenario vs
    base"` claim (a delta, not the target value) that also matches — the same
    "exclude delta/change-labeled claims" gap already fixed for several *other* cases in
    T18, just not this one. My T18 validation checked 2 of the 3 traces this case appears
    in; the third surfaced the gap.
- One row **improved**, and the scorecard's own text is now stale in the good direction:
  `pricing_steepener_coupon_decomposition_witness` numeric went 0%→100%. The scorecard's
  own "Known behaviors #1" documents this as an open gap ("extending the numeric grader
  with a derived-value check is a reasonable follow-up ticket") — T11's `expected_delta_of`
  closed it. The caveat is still in the file, unmarked as resolved.

**Verdict**: neither scorecard should be read as current. Per the ticket's own
either/or, my recommendation is to regenerate both (zero cost, `--regrade`) rather than
hand-date them as historical, given the *two-scorecard, five-tickets-of-drift* situation
found here is exactly the kind of accumulating inconsistency that makes hand-maintained
"as of TXX" labels unreliable a ticket later. I have not touched either scorecard file —
this is diagnosis only, same as the two regex gaps above, pending your decision.
