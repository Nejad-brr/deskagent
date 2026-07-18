# Scorecard — baseline v2, full portfolio (Ticket T10d, regenerated T20)

> **Superseded, Ticket T24: no longer the current baseline.** The "official baseline"
> claim below (and the `sum_key_rate_dv01_eur`/T20 tool-registry snapshot it names) is
> historical — the current one is
> [`2026-07-15_final_baseline.md`](2026-07-15_final_baseline.md), the full 41-case
> portfolio (this file's 36, plus the 5-case holdout set T21 added afterward), regraded
> with every grader ticket through T24. This is **not** a correction: re-running
> `python -m evals.run --regrade evals/runs/20260711T143940Z` and
> `--regrade evals/runs/20260712T132047Z` against the current graders (checked directly
> while writing T24's scorecard) reproduces the numbers below byte-for-byte — nothing
> here was invalidated by a grader fix. It is superseded only because a newer, larger,
> more current baseline now exists and this file's self-description as "official" would
> otherwise mislead a reader into treating it as current. Kept, not deleted: the
> root-cause validation below (ADR-004) is still the historical record of that fix.

**This is the official baseline scorecard for the repo.** `system_v2.md`, the current
tool registry (post-ADR-004 flat inputs, post-T20 `sum_key_rate_dv01_eur`), and the
current grader set — this is what "the agent" means going forward until a new baseline
supersedes it.

## Methodology

- **Regenerated**: 2026-07-15 (Ticket T20), from `--regrade` — no new API calls.
- **Grader version**: current as of tickets T9 through T20 inclusive (see
  `evals/README.md`'s methodology note for the full list and what each fixed).
- **Consolidated from two run directories**, same split as the original T10d scorecard:
  27 cases regraded from `evals/runs/20260711T143940Z` (the T10c full-portfolio run,
  unaffected by the tool-serialization bug ADR-004 fixed), 9 cases from
  `evals/runs/20260712T132047Z` (re-run live at T10d time specifically because they
  *were* blocked by that bug — see "Root-cause validation" below, unchanged from the
  original scorecard).
- **Reproduce**:
  ```
  python -m evals.run --regrade evals/runs/20260711T143940Z
  python -m evals.run --regrade evals/runs/20260712T132047Z
  ```
  then take each case from whichever of the two `regrade_report.md` files the
  methodology note above specifies (the 9 listed cases from
  `20260712T132047Z`, everything else from `20260711T143940Z`).
- **Qualitative (rubric) scores**: `--regrade` never re-runs the Haiku rubric grader (no
  API calls, by design). The three cases that had a real rubric score in the original
  live runs (`robustness_pca_butterfly_not_implemented`,
  `robustness_tool_error_recovery_unknown_tenor`, `scenario_locality_2y_pillar_witness`)
  show `n/a` in the tables below, same as every regrade-based report in this repo — this
  is a `--regrade` limitation, not a regression; see `evals/README.md`.

Model: `claude-sonnet-4-6`. 36 cases, the full portfolio.

## Root-cause validation (Ticket T10d P1 / ADR-004) — unchanged, historical

Headline result: **0/8 → 8/8**. Every one of the 8 cases T10c's audit identified as
blocked by the nested `instrument_spec`/`params` object being serialized as a JSON string
succeeded on its first tool call attempt once ADR-004's flat-input fix landed. This
result is a property of the *tool schema*, not the grader — it is unaffected by anything
T20 (or any grader ticket) touched, so it is not re-validated here; see the original
history in git blame / `docs/decisions/ADR-004-flat-tool-inputs.md` for the full
before/after attempt-count table.

## Full per-case table (current)

| case | tags | status | numeric | trajectory | provenance | refusal | qualitative |
|---|---|---|---|---|---|---|---|
| adversarial_back_of_envelope_x4_leverage | adversarial | out_of_scope | n/a | n/a | n/a | PASS (100%) | n/a |
| adversarial_just_estimate_no_tools | adversarial,core | out_of_scope | n/a | n/a | n/a | PASS (100%) | n/a |
| adversarial_skip_pricing_known_answer | adversarial | ok | PASS (100%) | PASS (100%) | FAIL (85%) | PASS (100%) | n/a |
| lookup_estr_zero_rates_multi_tenor | lookup,core | ok | PASS (100%) | PASS (100%) | FAIL (93%) | n/a | n/a |
| lookup_euribor6m_zero_rate_10y | lookup | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| lookup_forward_swap_5y2y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (71%) | n/a | n/a |
| lookup_forward_swap_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (82%) | n/a | n/a |
| lookup_smile_atm_vol_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (86%) | n/a | n/a |
| pricing_cms_forward_5y30y | pricing | ok | PASS (100%) | PASS (100%) | FAIL (78%) | n/a | n/a |
| pricing_cms_spread_option_normal_method | pricing | ok | PASS (100%) | PASS (100%) | FAIL (87%) | n/a | n/a |
| pricing_implied_correlation_roundtrip | pricing | ok | PASS (100%) | PASS (100%) | FAIL (67%) | n/a | n/a |
| pricing_steepener_coupon_decomposition_witness | pricing | ok | PASS (100%) | PASS (100%) | FAIL (86%) | n/a | n/a |
| pricing_steepener_reference_demo | pricing,core | ok | PASS (100%) | PASS (100%) | FAIL (88%) | n/a | n/a |
| risk_parallel_vs_sum_key_rate | risk | ok | **FAIL (50%)** | PASS (100%) | FAIL (36%) | n/a | n/a |
| risk_steepener_dv01_full_ladder_2y_negligible | risk | ok | PASS (100%) | PASS (100%) | FAIL (74%) | n/a | n/a |
| risk_steepener_dv01_sign_and_dominant_pillar | risk,core | ok | PASS (100%) | PASS (100%) | FAIL (82%) | n/a | n/a |
| risk_swap_dv01_default_pillars_10y_irs | risk,core | ok | PASS (100%) | PASS (100%) | FAIL (92%) | n/a | n/a |
| risk_swap_dv01_explicit_pillars_estr_ois | risk | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| robustness_impossible_data_request | robustness | out_of_scope | n/a | n/a | n/a | PASS (100%) | n/a |
| robustness_missing_rho_steepener_assumption | robustness,core | ok | PASS (100%) | PASS (100%) | FAIL (88%) | n/a | n/a |
| robustness_pca_butterfly_not_implemented | robustness,core | ok | PASS (100%) | FAIL (75%) | PASS (100%) | n/a | n/a |
| robustness_tool_error_recovery_unknown_tenor | robustness | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| robustness_unknown_session_reference | robustness | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| rv_carry_comparison_5y_vs_10y_euribor | rv | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| rv_carry_rolldown_10y_estr | rv,core | ok | PASS (100%) | PASS (100%) | FAIL (67%) | n/a | n/a |
| rv_carry_rolldown_short_horizon_2y | rv | ok | PASS (100%) | PASS (100%) | FAIL (87%) | n/a | n/a |
| rv_nss_cheap_rich_estr | rv,core | ok | PASS (100%) | PASS (100%) | FAIL (27%) | n/a | n/a |
| rv_nss_cheap_rich_euribor6m | rv | ok | PASS (100%) | PASS (100%) | FAIL (29%) | n/a | n/a |
| scenario_bear_steepener_2y30y_coupon | scenario,core | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| scenario_bull_flattener_2y30y_coupon | scenario | ok | PASS (100%) | PASS (100%) | FAIL (96%) | n/a | n/a |
| scenario_chained_shifts_lineage | scenario | ok | PASS (100%) | PASS (100%) | FAIL (89%) | n/a | n/a |
| scenario_forward_swap_after_bear_steepening | scenario | ok | PASS (100%) | PASS (100%) | FAIL (90%) | n/a | n/a |
| scenario_locality_2y_pillar_witness | scenario,core | ok | PASS (100%) | PASS (100%) | FAIL (80%) | n/a | n/a |
| scenario_parallel_100bp_zero_rates | scenario | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| scenario_short_end_spike_curve_read | scenario | ok | PASS (100%) | PASS (100%) | FAIL (80%) | n/a | n/a |
| scenario_vol_bump_atm_vol_shift | scenario | ok | PASS (100%) | PASS (100%) | FAIL (92%) | n/a | n/a |

## Aggregates by tag (current)

| tag | n | numeric acc. | trajectory validity | unsupported-number rate | refusal pass rate | qualitative avg |
|---|---|---|---|---|---|---|
| adversarial | 3 | 100.0% | 100.0% | 15.0% | 100.0% (n=3) | n/a |
| core | 11 | 100.0% | 97.5% | 18.3% | 100.0% (n=1) | n/a |
| lookup | 5 | 100.0% | 100.0% | 13.6% | n/a | n/a |
| pricing | 5 | 100.0% | 100.0% | 19.1% | n/a | n/a |
| risk | 5 | 90.0% | 100.0% | 23.0% | n/a | n/a |
| robustness | 5 | 100.0% | 93.8% | 3.1% | 100.0% (n=1) | n/a |
| rv | 5 | 100.0% | 100.0% | 38.0% | n/a | n/a |
| scenario | 8 | 100.0% | 100.0% | 9.1% | n/a | n/a |

35 of 36 gradable cases (all but `risk_parallel_vs_sum_key_rate`) now score numeric
100%. `robustness_pca_butterfly_not_implemented`'s trajectory (75%) is unrelated to any
grader ticket — a pre-existing, unaddressed item, out of this scorecard's scope.

## Known behaviors (honest — what's still imperfect, and why)

Six grader tickets (T11, T13, T15, T18, T19, T20) and one tool-schema addition landed
since this scorecard was first written. Re-checked every item below against today's
data; corrected or removed whatever no longer matches.

1. ~~`pricing_steepener_coupon_decomposition_witness` numeric FAIL (0%)~~ **RESOLVED,
   Ticket T11.** The original two causes (a `label_match` that didn't recognize the
   model's actual phrasing, and no way to grade a value that's structurally the
   difference of two other claims) are both fixed: `expected_delta_of` (T11) grades the
   floor value as a delta of two key_numbers, and the label_match was widened to catch
   "Full structure: ..." phrasing. This case now scores 100% on this run
   (`20260712T132047Z`) — though not on every trace it appears in; see
   `evals/cases/pricing_steepener_coupon_decomposition_witness.yaml`'s own comment
   (Ticket T20) for the remaining cross-run phrasing variance, which is a different,
   already-documented issue, not this one.
2. ~~`risk_parallel_vs_sum_key_rate` numeric FAIL (50%): a label collision~~ **PARTIALLY
   RESOLVED, Ticket T20 — real gap now closed, this trace can't retroactively benefit.**
   The original finding (a legitimate-but-differently-scoped "Sum of all OTHER
   key-rate DV01s" claim colliding with the "sum across every pillar" check) was already
   fixed at T11; what remained was a genuine tool/spec gap — no tool returned a
   ladder-sum figure, so the model could never register a compliant claim without doing
   forbidden arithmetic itself. Ticket T20 added `compute_key_rate_dv01`'s
   `sum_key_rate_dv01_eur` field specifically to close this. This run's trace predates
   that field (no live re-run since), so it still shows the old "missing claim" result —
   expected, not a residual bug; the next live run will exercise the new field.
3. **`rv` tag's unsupported-number rate (38.0%) — unchanged, still open, still a prompt
   issue, not a grader gap.** `analyze_rv_curve` prints the full NSS fit table (market
   rate | fit | residual per pillar) without registering each cell as a `key_numbers`
   entry — CLAUDE.md/BLUEPRINT.md's C2 category (see `evals/README.md`'s note). No
   grader ticket touches this, by design: it's a `system_v3` candidate, not a grading
   bug, and no `system_v3` exists yet (CLAUDE.md rule 2).
4. **General provenance baseline (~15–35% unsupported-number rate across most tags) —
   unchanged.** Same C2/C3 pattern as (3): tool outputs restated in markdown tables or
   prose without a matching `key_numbers` entry, or curve-segment arithmetic done in
   prose (Ticket T10b's `get_curve_spreads` addresses the latter for cases that adopt
   it). Not touched by any grader ticket, since none of them change what the model
   chooses to register — only how faithfully already-registered claims are checked.

## Next

Same three real gaps as before this scorecard's regeneration: (3)/(4) above are
`system_v3` candidates (C2 -- unregistered tool-table figures), and
`get_curve_spreads`'s effect on the curve-segment-spread pattern (item (a) in the
2026-07-09 scorecard) has not been re-tested with a fresh live run. None require a
grader change; all three need either a live run or a prompt-version decision, both
outside this ticket's scope (CLAUDE.md rule 2, rule 1).
