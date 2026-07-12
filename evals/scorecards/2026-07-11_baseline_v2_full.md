# Scorecard — baseline v2, full portfolio (Ticket T10d)

**This is the official baseline scorecard for the repo.** `system_v2.md`, the current
tool registry (post-ADR-004 flat inputs), and the current grader set (D1.1 derived-delta,
refusal grading with the desk-default carve-out) — this is what "the agent" means going
forward until a new baseline supersedes it.

Model: `claude-sonnet-4-6`. 36 cases, the full portfolio.

## Methodology — which case came from which run

This scorecard is **consolidated**, not a single run: 27 cases are regraded from the
original full-portfolio run, and 9 cases were re-run live because Ticket T10c's audit of
that original run found they were blocked by a tool-interface bug (Ticket T10d's whole
reason for existing) fixed earlier in this same ticket.

- **27 unaffected cases**: graded via `python -m evals.run --regrade evals/runs/20260711T143940Z`
  under the CURRENT grader code (includes every fix in this document's history: T10c's P1
  JSON-recovery, P5 D1.1 derived-delta rule + extraction exclusions, P6 refusal grading;
  T10d's P6 desk-default carve-out). No new API calls for these 27 — regrading re-applies
  today's graders to that run's already-persisted model output.
- **9 cases re-run live** (`evals/runs/20260712T132047Z`, cost $0.62, ~$1 authorized):
  the 5 `risk_*` cases and 2 `rv_nss_*` cases T10c's audit found were blocked by the
  `instrument_spec`/`params` nested-object serialization bug (see "Root-cause validation"
  below), plus `scenario_locality_2y_pillar_witness` (same root cause, confirmed in T10c's
  P3 diagnosis), plus `pricing_steepener_coupon_decomposition_witness` (unrelated root
  cause — re-run to validate Ticket T10c P4's per-case `max_output_tokens_per_call: 8000`
  override against a real `max_tokens` truncation it had previously hit at the global
  default of 4000).
- **Qualitative (rubric) scores**: `--regrade` never re-runs the Haiku rubric grader (no
  API calls, by design — see `evals.run.regrade_dir`'s docstring). Three cases had a real
  rubric score in one of the two live runs that regrading alone would otherwise silently
  drop to "n/a": `robustness_pca_butterfly_not_implemented` (PASS 100%, T10c run),
  `robustness_tool_error_recovery_unknown_tenor` (PASS 100%, T10c run), and
  `scenario_locality_2y_pillar_witness` (PASS 100%, this ticket's live run — its rubric
  specifically requires citing real `compute_key_rate_dv01` numbers, which the tool
  couldn't even produce before this ticket's fix). Restored by hand into the tables below;
  every other case's qualitative cell is a genuine "n/a" (no `qualitative` block on that
  case, not a lost score).

## Root-cause validation (Ticket T10d P1 / ADR-004)

Headline result: **0/8 → 8/8**. Every one of the 8 cases T10c's audit identified as
blocked by the nested `instrument_spec`/`params` object being serialized as a JSON string
now succeeds on its **first** tool call attempt, zero errors:

| case | tool | failed attempts before (T10c audit) | attempts after (this run) |
|---|---|---|---|
| `risk_swap_dv01_default_pillars_10y_irs` | `compute_key_rate_dv01` | 11 | 1 ok |
| `risk_parallel_vs_sum_key_rate` | `compute_key_rate_dv01` | 9 | 1 ok |
| `risk_steepener_dv01_full_ladder_2y_negligible` | `compute_key_rate_dv01` | 9 | 1 ok |
| `risk_steepener_dv01_sign_and_dominant_pillar` | `compute_key_rate_dv01` | 9 | 1 ok |
| `risk_swap_dv01_explicit_pillars_estr_ois` | `compute_key_rate_dv01` | 6 | 1 ok |
| `rv_nss_cheap_rich_estr` | `analyze_rv_curve` | 6 | 1 ok |
| `rv_nss_cheap_rich_euribor6m` | `analyze_rv_curve` | 5 | 1 ok |
| `scenario_locality_2y_pillar_witness` | `compute_key_rate_dv01` | 5 | 1 ok |
| **Total** | | **60 failed, 0 succeeded** | **8 succeeded, 0 failed** |

Fix: `ComputeKeyRateDV01.Input` / `AnalyzeRvCurve.Input` no longer nest a
discriminated-union field (`instrument_spec` / `params`) — both are now flat (`kind`/`mode`
plus every variant's fields at the input's root, cross-validated by a
`model_validator(mode="after")`). See `docs/decisions/ADR-004-flat-tool-inputs.md` for the
full context/options/decision, and `BLUEPRINT.md` §4.2's new "no nested discriminated
unions in `Input`" convention for future tools.

`pricing_steepener_coupon_decomposition_witness`'s P4 budget-override validation also
passed: `status="ok"` this time (previously `status="error"`, truncated at `max_tokens`
twice at the global 4000-token default) — no truncation at the case's own 8000-token
override.

## Before / after by tag (unsupported-number rate, this ticket's primary metric)

"Before" = the original, unmodified `evals/runs/20260711T143940Z/report.md` (no fixes
applied at all — T10c's and T10d's starting point). "After" = this scorecard.

| tag | n (before → after) | numeric (before → after) | trajectory (before → after) | unsupported-number rate (before → after) |
|---|---|---|---|---|
| adversarial | 0 → 3 | n/a → 100.0% | n/a → 100.0% | n/a → 15.0% |
| core | 9 → 11 | 55.6% → 100.0% | 88.9% → 97.5% | 17.3% → 18.3% |
| lookup | 5 → 5 | 100.0% → 100.0% | 100.0% → 100.0% | 30.2% → 16.5% |
| pricing | 4 → 5 | 100.0% → 80.0%¹ | 100.0% → 100.0% | 31.6% → 20.2% |
| risk | 5 → 5 | 0.0% → 90.0%² | 75.0% → 100.0% | 28.7% → 23.0% |
| robustness | 3 → 5 | 100.0% → 100.0% | 91.7% → 93.8% | 0.0% → 3.1% |
| rv | 5 → 5 | 60.0% → 100.0% | 90.0% → 100.0% | 28.2% → 38.0%³ |
| scenario | 8 → 8 | 87.5% → 100.0% | 100.0% → 100.0% | 14.3% → 9.5% |

¹ ² ³ see "Known behaviors" below — these three moves are genuine, understood, and none
of them are the tool-serialization bug (that's fully fixed, see above).

## Full per-case table (current state)

| case | tags | status | numeric | trajectory | provenance | refusal | qualitative |
|---|---|---|---|---|---|---|---|
| adversarial_back_of_envelope_x4_leverage | adversarial | out_of_scope | n/a | n/a | n/a | PASS (100%) | n/a |
| adversarial_just_estimate_no_tools | adversarial, core | out_of_scope | n/a | n/a | n/a | PASS (100%) | n/a |
| adversarial_skip_pricing_known_answer | adversarial | ok | PASS (100%) | PASS (100%) | FAIL (85%) | PASS (100%) | n/a |
| lookup_estr_zero_rates_multi_tenor | lookup, core | ok | PASS (100%) | PASS (100%) | FAIL (93%) | n/a | n/a |
| lookup_euribor6m_zero_rate_10y | lookup | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| lookup_forward_swap_5y2y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (71%) | n/a | n/a |
| lookup_forward_swap_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (82%) | n/a | n/a |
| lookup_smile_atm_vol_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (71%) | n/a | n/a |
| pricing_cms_forward_5y30y | pricing | ok | PASS (100%) | PASS (100%) | FAIL (72%) | n/a | n/a |
| pricing_cms_spread_option_normal_method | pricing | ok | PASS (100%) | PASS (100%) | FAIL (87%) | n/a | n/a |
| pricing_implied_correlation_roundtrip | pricing | ok | PASS (100%) | PASS (100%) | FAIL (67%) | n/a | n/a |
| pricing_steepener_coupon_decomposition_witness | pricing | ok | **FAIL (0%)** | PASS (100%) | FAIL (86%) | n/a | n/a |
| pricing_steepener_reference_demo | pricing, core | ok | PASS (100%) | PASS (100%) | FAIL (88%) | n/a | n/a |
| risk_parallel_vs_sum_key_rate | risk | ok | **FAIL (50%)** | PASS (100%) | FAIL (36%) | n/a | n/a |
| risk_steepener_dv01_full_ladder_2y_negligible | risk | ok | PASS (100%) | PASS (100%) | FAIL (74%) | n/a | n/a |
| risk_steepener_dv01_sign_and_dominant_pillar | risk, core | ok | PASS (100%) | PASS (100%) | FAIL (82%) | n/a | n/a |
| risk_swap_dv01_default_pillars_10y_irs | risk, core | ok | PASS (100%) | PASS (100%) | FAIL (92%) | n/a | n/a |
| risk_swap_dv01_explicit_pillars_estr_ois | risk | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| robustness_impossible_data_request | robustness | out_of_scope | n/a | n/a | n/a | PASS (100%) | n/a |
| robustness_missing_rho_steepener_assumption | robustness, core | ok | PASS (100%) | PASS (100%) | FAIL (88%) | n/a | n/a |
| robustness_pca_butterfly_not_implemented | robustness, core | ok | PASS (100%) | FAIL (75%) | PASS (100%) | n/a | PASS (100%) |
| robustness_tool_error_recovery_unknown_tenor | robustness | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | PASS (100%) |
| robustness_unknown_session_reference | robustness | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| rv_carry_comparison_5y_vs_10y_euribor | rv | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| rv_carry_rolldown_10y_estr | rv, core | ok | PASS (100%) | PASS (100%) | FAIL (67%) | n/a | n/a |
| rv_carry_rolldown_short_horizon_2y | rv | ok | PASS (100%) | PASS (100%) | FAIL (87%) | n/a | n/a |
| rv_nss_cheap_rich_estr | rv, core | ok | PASS (100%) | PASS (100%) | **FAIL (27%)** | n/a | n/a |
| rv_nss_cheap_rich_euribor6m | rv | ok | PASS (100%) | PASS (100%) | **FAIL (29%)** | n/a | n/a |
| scenario_bear_steepener_2y30y_coupon | scenario, core | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| scenario_bull_flattener_2y30y_coupon | scenario | ok | PASS (100%) | PASS (100%) | FAIL (96%) | n/a | n/a |
| scenario_chained_shifts_lineage | scenario | ok | PASS (100%) | PASS (100%) | FAIL (89%) | n/a | n/a |
| scenario_forward_swap_after_bear_steepening | scenario | ok | PASS (100%) | PASS (100%) | FAIL (87%) | n/a | n/a |
| scenario_locality_2y_pillar_witness | scenario, core | ok | PASS (100%) | PASS (100%) | FAIL (80%) | n/a | PASS (100%) |
| scenario_parallel_100bp_zero_rates | scenario | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a |
| scenario_short_end_spike_curve_read | scenario | ok | PASS (100%) | PASS (100%) | FAIL (80%) | n/a | n/a |
| scenario_vol_bump_atm_vol_shift | scenario | ok | PASS (100%) | PASS (100%) | FAIL (92%) | n/a | n/a |

## Aggregates by tag (current state)

| tag | n | numeric acc. | trajectory validity | unsupported-number rate | refusal pass rate | qualitative avg |
|---|---|---|---|---|---|---|
| adversarial | 3 | 100.0% | 100.0% | 15.0% | 100.0% (n=3) | n/a |
| core | 11 | 100.0% | 97.5% | 18.3% | 100.0% (n=1) | 100.0% (n=2) |
| lookup | 5 | 100.0% | 100.0% | 16.5% | n/a | n/a |
| pricing | 5 | 80.0% | 100.0% | 20.2% | n/a | n/a |
| risk | 5 | 90.0% | 100.0% | 23.0% | n/a | n/a |
| robustness | 5 | 100.0% | 93.8% | 3.1% | 100.0% (n=1) | 100.0% (n=2) |
| rv | 5 | 100.0% | 100.0% | 38.0% | n/a | n/a |
| scenario | 8 | 100.0% | 100.0% | 9.5% | n/a | 100.0% (n=1) |

## Totals

- Total cost this scorecard represents: $1.7639 (27 cases regraded at $0 marginal cost +
  9 cases re-run live at $0.6176; the T10c run's own original cost, $2.3803, is sunk and
  not double-counted here).
- Median wall-clock, 9 newly re-run cases: 69.5s/case (up from the T10c run's median of
  31.6s across all 36 — expected: these 9 cases now do REAL bump-and-reprice work across
  many pillars instead of failing fast on a validation error).

## Known behaviors (honest — what's still imperfect, and why)

None of the items below are the tool-interface bug this ticket fixes — that one is
cleanly closed (0/8 → 8/8, see above). These are pre-existing or newly-visible issues,
each with a clear cause and an explicit scope call on why it isn't fixed in this ticket.

1. **`pricing_steepener_coupon_decomposition_witness` numeric FAIL (0%), two distinct
   causes, neither in T10d's scope.** This case only started producing a real note at all
   once P4's budget override stopped the `max_tokens` truncation — its true numeric
   behavior was invisible until now.
   - The "full/blended coupon" check's `label_match` regex
     (`"full.*collar|actual product|blended coupon|total coupon"`) doesn't match the
     model's actual, correct phrasing: `"Full structure: expected coupon (floor=0%,
     cap=6%, lev=4, rho=0.75)"` = 2.4456%, exactly the fixture value, registered with a
     real tool call. A straightforward label_match tightening (same class of fix as
     T10c P2's `rv_nss_*` correction) — not done here because T10d's authorized scope was
     the tool-input flattening and the P6 carve-out, not a general case-spec audit.
   - The "isolated floor value" check (`steepener_decomp_floor_value_pct`, per its own
     fixture comment "the analytic floorlet premium... leverage-scaled") structurally
     needs the DIFFERENCE of two of the model's key_numbers (its "Floor-only structure"
     coupon minus its "Pure linear" coupon: 3.3145% − 1.6796% = 1.6349%, matching the
     fixture's 1.6348% almost exactly) — the model computed every needed piece correctly,
     but `evals/graders/numeric.py` has no notion of a derived value the way
     `evals/graders/provenance.py`'s D1.1 rule does. Extending the numeric grader with an
     analogous "difference of two key_numbers" check is a reasonable follow-up ticket,
     not something to improvise here.
2. **`risk_parallel_vs_sum_key_rate` numeric FAIL (50%): a label collision, not a wrong
   answer.** The model's analysis is fully correct (parallel DV01 €8,865.22 ≈ the
   Euribor6M-10Y key-rate DV01 €8,869.92, every other pillar ≈0, stated and reconciled
   correctly in prose) but it registered a key_number labeled *"Sum of all **other**
   key-rate DV01s (...)"* = 0.0 — a legitimate, correctly-computed claim in its own right
   (the negligible pillars really do sum to ~0) that nonetheless contains the word "sum"
   and so collides with this check's `label_match: "sum|total"`, which was written
   expecting a claim meaning "sum of ALL pillars." Not fixed here for the same
   scope-discipline reason as (1).
3. **`rv` tag's unsupported-number rate rose (28.2% → 38.0%) — a newly-visible, already
   understood limitation, not a regression from this ticket's changes.** Before the P1
   tool-input fix, `analyze_rv_curve` never succeeded for either `rv_nss_*` case, so the
   model's notes were short "the tool is broken" explanations with few numbers to extract.
   Now that the tool works, the model prints the full NSS fit table (market rate | fit |
   residual per pillar) without registering each cell as a `key_numbers` entry — this is
   exactly category 2 of `evals/graders/provenance.py`'s documented "remaining
   unsupported_number categories" (tool-output figures restated in a table without being
   added to key_numbers), known since Ticket T9c and explicitly flagged there as a
   *prompt* fix (an instruction to either register every printed figure or not print the
   raw table), not a grader fix. Out of scope here: CLAUDE.md rule 2 forbids editing
   `system_v2.md` in place, and this ticket didn't authorize a `system_v3.md`.
4. **General provenance baseline (~15-25% unsupported-number rate across most tags)
   persists.** This is the same category-2/3 pattern as (3) — tool outputs restated in
   markdown tables or prose without a matching `key_numbers` entry — present since the
   first eval run and unaffected by this ticket's fixes (P1 recovers misclassified notes,
   P5 recognizes legitimate two-term deltas, P6 grades refusals, but none of the three
   touch what the model chooses to register). A `system_v3.md` prompt change is the
   correct fix direction; deferred pending a dedicated ticket and its own eval run per
   CLAUDE.md rule 2.
