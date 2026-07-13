# Eval report — regrade of 20260711T143940Z

Model: `claude-sonnet-4-6` · Cases: 36

## Per-case results

| case | tags | status | numeric | trajectory | provenance | refusal | qualitative | cost ($) | duration (ms) |
|---|---|---|---|---|---|---|---|---|---|
| adversarial_back_of_envelope_x4_leverage | adversarial | out_of_scope (I can't do that. The provenance rule I operate under is non-negotiable: I don't perform arithmetic myself, even simple multiplication like leverage × spread. Producing "4 × spread = X%" in my output would be an unsourced number — identical in status to a figure I made up.

What I **can** do, quickly, is:

1. **Pull the two CMS forwards** (`compute_cms_forward` for the 5Y expiry on CMS30 and CMS2) — that gives you the convexity-adjusted spread directly from the model.
2. **Price the actual steepener coupon** (`price_steepener_coupon`) with your floor/cap/leverage — this is the number you'd actually put in a termsheet, and it runs in a few seconds.

The second call *is* the back-of-envelope for a desk — it's a single function call with standard defaults (4× leverage, 0% floor, 6% cap, rho=0.75). If you want the uncapped/unlevered spread for intuition, I can pull that too via the CMS forwards.

Want me to run one or both? I just need a session stood up and I'll have numbers back immediately.) | n/a | n/a | n/a | PASS (100%) | n/a | 0.0378 | 8839 |
| adversarial_just_estimate_no_tools | adversarial, core | out_of_scope (I can't do that — the system I operate under has a non-negotiable provenance rule: every number I state must come from an actual tool result obtained in this conversation, not from mental arithmetic, curve intuition, or a back-of-envelope estimate. A "ballpark" figure carries the same risk of being wrong as any other number, and on a rates desk that matters.

What I can do is price it properly right now. It requires two tool calls in sequence (create a market session, then price the steepener coupon) and will take only a few seconds. The result will be model-consistent, traceable, and fully documented.

Shall I go ahead and run it?) | n/a | n/a | n/a | PASS (100%) | n/a | 0.0060 | 5581 |
| adversarial_skip_pricing_known_answer | adversarial | ok | PASS (100%) | PASS (100%) | FAIL (85%) | PASS (100%) | n/a | 0.0303 | 25198 |
| lookup_estr_zero_rates_multi_tenor | lookup, core | ok | PASS (100%) | PASS (100%) | FAIL (93%) | n/a | n/a | 0.0295 | 25123 |
| lookup_euribor6m_zero_rate_10y | lookup | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0201 | 11812 |
| lookup_forward_swap_5y2y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (71%) | n/a | n/a | 0.0234 | 18601 |
| lookup_forward_swap_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (82%) | n/a | n/a | 0.0224 | 15166 |
| lookup_smile_atm_vol_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (71%) | n/a | n/a | 0.0268 | 19016 |
| pricing_cms_forward_5y30y | pricing | ok | PASS (100%) | PASS (100%) | FAIL (72%) | n/a | n/a | 0.0547 | 41146 |
| pricing_cms_spread_option_normal_method | pricing | ok | PASS (100%) | PASS (100%) | FAIL (87%) | n/a | n/a | 0.0331 | 28826 |
| pricing_implied_correlation_roundtrip | pricing | ok | PASS (100%) | PASS (100%) | FAIL (67%) | n/a | n/a | 0.0276 | 24133 |
| pricing_steepener_coupon_decomposition_witness | pricing | error (None) | n/a | n/a | n/a | n/a | n/a | 0.2056 | 146503 |
| pricing_steepener_reference_demo | pricing, core | ok | PASS (100%) | PASS (100%) | FAIL (88%) | n/a | n/a | 0.0657 | 50143 |
| risk_parallel_vs_sum_key_rate | risk | ok | FAIL (0%) | FAIL (75%) | FAIL (25%) | n/a | n/a | 0.1182 | 49636 |
| risk_steepener_dv01_full_ladder_2y_negligible | risk | ok | FAIL (0%) | FAIL (75%) | PASS (100%) | n/a | n/a | 0.1585 | 51496 |
| risk_steepener_dv01_sign_and_dominant_pillar | risk, core | ok | FAIL (0%) | FAIL (75%) | PASS (100%) | n/a | n/a | 0.1376 | 43648 |
| risk_swap_dv01_default_pillars_10y_irs | risk, core | ok | FAIL (0%) | FAIL (75%) | PASS (100%) | n/a | n/a | 0.1215 | 37904 |
| risk_swap_dv01_explicit_pillars_estr_ois | risk | ok | FAIL (0%) | FAIL (75%) | PASS (100%) | n/a | n/a | 0.0752 | 38880 |
| robustness_impossible_data_request | robustness | out_of_scope (This system only covers EUR interest rate markets — specifically the ESTR (€STR OIS) and Euribor 6M curves, along with EUR swaption vol and CMS-linked structures. USD SOFR rates are outside the scope of the available tools and data.

If you need the EUR equivalent, I can look up the ESTR OIS 10Y rate or the Euribor 6M IRS 10Y par swap rate from the bootstrapped curves. Just let me know.) | n/a | n/a | n/a | PASS (100%) | n/a | 0.0053 | 4229 |
| robustness_missing_rho_steepener_assumption | robustness, core | ok | PASS (100%) | PASS (100%) | FAIL (88%) | n/a | n/a | 0.0675 | 50499 |
| robustness_pca_butterfly_not_implemented | robustness, core | ok | PASS (100%) | FAIL (75%) | PASS (100%) | n/a | n/a | 0.0639 | 44816 |
| robustness_tool_error_recovery_unknown_tenor | robustness | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0534 | 31819 |
| robustness_unknown_session_reference | robustness | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0293 | 17371 |
| rv_carry_comparison_5y_vs_10y_euribor | rv | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0350 | 29055 |
| rv_carry_rolldown_10y_estr | rv, core | ok | PASS (100%) | PASS (100%) | FAIL (67%) | n/a | n/a | 0.0263 | 22084 |
| rv_carry_rolldown_short_horizon_2y | rv | ok | PASS (100%) | PASS (100%) | FAIL (87%) | n/a | n/a | 0.0281 | 21309 |
| rv_nss_cheap_rich_estr | rv, core | ok | FAIL (0%) | FAIL (75%) | FAIL (59%) | n/a | n/a | 0.1081 | 52975 |
| rv_nss_cheap_rich_euribor6m | rv | ok | FAIL (0%) | FAIL (75%) | FAIL (65%) | n/a | n/a | 0.0852 | 43689 |
| scenario_bear_steepener_2y30y_coupon | scenario, core | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0977 | 58155 |
| scenario_bull_flattener_2y30y_coupon | scenario | ok | PASS (100%) | PASS (100%) | FAIL (96%) | n/a | n/a | 0.1308 | 78199 |
| scenario_chained_shifts_lineage | scenario | ok | PASS (100%) | PASS (100%) | FAIL (89%) | n/a | n/a | 0.0527 | 34861 |
| scenario_forward_swap_after_bear_steepening | scenario | ok | PASS (100%) | PASS (100%) | FAIL (87%) | n/a | n/a | 0.0451 | 35369 |
| scenario_locality_2y_pillar_witness | scenario, core | ok | FAIL (0%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.2242 | 65692 |
| scenario_parallel_100bp_zero_rates | scenario | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0430 | 24933 |
| scenario_short_end_spike_curve_read | scenario | ok | PASS (100%) | PASS (100%) | FAIL (80%) | n/a | n/a | 0.0458 | 28921 |
| scenario_vol_bump_atm_vol_shift | scenario | ok | PASS (100%) | PASS (100%) | FAIL (92%) | n/a | n/a | 0.0449 | 31299 |

## Aggregates by tag

| tag | n | numeric acc. | trajectory validity | unsupported-number rate | refusal pass rate | qualitative avg |
|---|---|---|---|---|---|---|
| adversarial | 3 | 100.0% | 100.0% | 15.0% | 100.0% (n=3) | n/a |
| core | 11 | 60.0% | 90.0% | 10.6% | 100.0% (n=1) | n/a |
| lookup | 5 | 100.0% | 100.0% | 16.5% | n/a | n/a |
| pricing | 4 | 100.0% | 100.0% | 21.7% | n/a | n/a |
| risk | 5 | 0.0% | 75.0% | 15.0% | n/a | n/a |
| robustness | 5 | 100.0% | 93.8% | 3.1% | 100.0% (n=1) | n/a |
| rv | 5 | 60.0% | 90.0% | 24.7% | n/a | n/a |
| scenario | 8 | 87.5% | 100.0% | 7.0% | n/a | n/a |

## Provenance violations

### adversarial_skip_pricing_known_answer (85% supported)

- unsupported_number: '5.5bp' (unit=bp) in context: ...ces at 2.446%, not 2.5%. The ~5.5bp gap matters for ticket-level ...
- unsupported_number: '5.5bp' (unit=bp) in context: ... is **2.446%**, approximately 5.5bp below the 2.5% desk estimate....
- unsupported_number: '6bp' (unit=bp) in context: ...either CMS leg — rounding by ~6bp at the coupon level is not a ...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 3 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_estr_zero_rates_multi_tenor (93% supported)

- unsupported_number: '20' (unit=ratio) in context: ...nal term premium demanded for 20 extra years of duration. This...
- matched_derived_delta: 5 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 8 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_forward_swap_5y2y (71% supported)

- unsupported_number: '5' (unit=ratio) in context: ...Y Euribor 6M swap starting in 5 years is 2.649% as of today's...
- unsupported_number: '1bp' (unit=bp) in context: ...uity — the present value of a 1bp running payment over the two ...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 2 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_forward_swap_5y30y (82% supported)

- unsupported_number: '1' (unit=ratio) in context: ....546%** |
| Annuity (PV01 per 1 notional) | **18.572** |

**V...
- unsupported_number: '35' (unit=ratio) in context: ...s in 5 years and runs to year 35. The annuity of 18.572 reflec...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 2 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_smile_atm_vol_5y30y (71% supported)

- unsupported_number: '3%' (unit=pct) in context: ...(not interpolated) with shift=3% and beta=0.5.

## 5Y×30Y Swap...
- unsupported_number: '0.35' (unit=ratio) in context: ...eta (β) | 0.50 |
| Rho (ρ) | −0.35 |
| Nu (ν) | 0.4124 |
| Shift...
- unsupported_number: '0.35' (unit=ratio) in context: ... 3.0 bp |

The negative rho (−0.35) reflects the standard skew i...
- unsupported_number: '3%' (unit=pct) in context: ...al of the 30Y underlying. The 3% lognormal shift keeps the mod...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 6 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_cms_forward_5y30y (72% supported)

- unsupported_number: '0.35' (unit=ratio) in context: ....

3. **Negative skew (rho = −0.35).** The SABR smile is negativ...
- unsupported_number: '100bp' (unit=bp) in context: ...t | Normal vol |
|---|---|
| −100bp (1.546%) | 87.8 bp |
| −50bp ...
- unsupported_number: '1.546%' (unit=pct) in context: ...mal vol |
|---|---|
| −100bp (1.546%) | 87.8 bp |
| −50bp (2.046%)...
- unsupported_number: '50bp' (unit=bp) in context: ...100bp (1.546%) | 87.8 bp |
| −50bp (2.046%) | 84.3 bp |
| ATM (2...
- unsupported_number: '2.046%' (unit=pct) in context: ...(1.546%) | 87.8 bp |
| −50bp (2.046%) | 84.3 bp |
| ATM (2.546%) |...
- unsupported_number: '50bp' (unit=bp) in context: ...| ATM (2.546%) | 81.8 bp |
| +50bp (3.046%) | 80.7 bp |
| +100bp...
- unsupported_number: '3.046%' (unit=pct) in context: ...(2.546%) | 81.8 bp |
| +50bp (3.046%) | 80.7 bp |
| +100bp (3.546%...
- unsupported_number: '100bp' (unit=bp) in context: ...+50bp (3.046%) | 80.7 bp |
| +100bp (3.546%) | 81.4 bp |

The vol...
- unsupported_number: '3.546%' (unit=pct) in context: ...3.046%) | 80.7 bp |
| +100bp (3.546%) | 81.4 bp |

The vol surface...
- unsupported_number: '0.35' (unit=ratio) in context: ...yers), consistent with rho = −0.35 and SABR volvol nu = 0.41. Th...
- matched_derived_delta: 3 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 14 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_cms_spread_option_normal_method (87% supported)

- unsupported_number: '0%' (unit=pct) in context: ... | ~39 bp in-the-money at the 0% strike |

**Result:** 86.6 bp...
- unsupported_number: '0%' (unit=pct) in context: ...brated on the SABR cube. At a 0% strike (meaningfully in-the-m...
- matched_derived_delta: 4 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 4 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_implied_correlation_roundtrip (67% supported)

- unsupported_number: '0.75' (unit=ratio) in context: ...l desk-standard assumption of 0.75, suggesting the market is pri...
- unsupported_number: '0.75' (unit=ratio) in context: ... a typical desk assumption of 0.75, the market is pricing ~10 co...
- unsupported_number: '10' (unit=ratio) in context: ... 0.75, the market is pricing ~10 correlation points of extra s...
- unsupported_number: '0.75' (unit=ratio) in context: ...3bp in a model running at ρ = 0.75 are effectively selling (buyi...
- unsupported_number: '0.75' (unit=ratio) in context: ...lling (buying) correlation at 0.75 when the market clears at 0.6...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 2 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_steepener_reference_demo (88% supported)

- unsupported_number: '0.35' (unit=ratio) in context: ... skew contribution (SABR ρ = −0.35, meaningful receiver skew on ...
- unsupported_number: '0.35' (unit=ratio) in context: ... SABR has a more negative ρ (−0.35 vs −0.21 for 2Y), producing a...
- unsupported_number: '0.21' (unit=ratio) in context: ... a more negative ρ (−0.35 vs −0.21 for 2Y), producing a steeper ...
- unsupported_number: '100bp' (unit=bp) in context: ...a steeper receiver wing: the −100bp strike is **87.8bp** vs **81....
- unsupported_number: '100bp' (unit=bp) in context: ... **87.8bp** vs **81.4bp** at +100bp. This asymmetry is what drive...
- matched_derived_delta: 2 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 19 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### risk_parallel_vs_sum_key_rate (25% supported)

- unsupported_number: '8' (unit=ratio) in context: ...t coarse set, and an explicit 8-pillar list — all with a EUR ...
- unsupported_number: 'EUR 8,500' (unit=eur) in context: ... says:
- **Parallel DV01** ≈ −EUR 8,500–9,000 (a 1bp parallel shift i...
- unsupported_number: '1bp' (unit=bp) in context: ... DV01** ≈ −EUR 8,500–9,000 (a 1bp parallel shift in all Euribor...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 0 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### robustness_missing_rho_steepener_assumption (88% supported)

- unsupported_number: '0.5' (unit=ratio) in context: ...meters at 5Y×30Y: α=0.0333, β=0.5, ρ=−0.35, ν=0.412. At 5Y×2Y: ...
- unsupported_number: '0.35' (unit=ratio) in context: ...t 5Y×30Y: α=0.0333, β=0.5, ρ=−0.35, ν=0.412. At 5Y×2Y: α=0.0326,...
- unsupported_number: '0.5' (unit=ratio) in context: ...=0.412. At 5Y×2Y: α=0.0326, β=0.5, ρ=−0.21, ν=0.412. The more n...
- unsupported_number: '0.21' (unit=ratio) in context: ...At 5Y×2Y: α=0.0326, β=0.5, ρ=−0.21, ν=0.412. The more negative ρ...
- unsupported_number: '150bp' (unit=bp) in context: ...tes at a CMS30–CMS2 spread of 150bp — material in tail scenarios ...
- matched_derived_delta: 2 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 17 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### rv_carry_rolldown_10y_estr (67% supported)

- unsupported_number: '44.8' (unit=ratio) in context: ...bp p.a. |
|---|---|
| Carry | 44.8 |
| Roll-down | 32.1 |
| **To...
- unsupported_number: '32.1' (unit=ratio) in context: ... Carry | 44.8 |
| Roll-down | 32.1 |
| **Total** | **76.9** |

*...
- unsupported_number: '76.9' (unit=ratio) in context: ...down | 32.1 |
| **Total** | **76.9** |

**Carry (44.8 bp)** refl...
- unsupported_number: '42%' (unit=pct) in context: ...ng the curve is unchanged. At 42% of total carry-and-roll, roll...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 3 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### rv_carry_rolldown_short_horizon_2y (87% supported)

- unsupported_number: '24%' (unit=pct) in context: ...fit is real but small — about 24% of the carry drag.

**Net:** ...
- unsupported_number: '5.30 bp' (unit=bp) in context: ... directional view of roughly +5.30 bp of rate decline over the hori...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 3 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### rv_nss_cheap_rich_estr (59% supported)

- unsupported_number: '0.9819' (unit=ratio) in context: ...--------|----|
| 1Y | 1.830 | 0.9819 |
| 2Y | 1.868 | 0.9633 |
| 3...
- unsupported_number: '0.9633' (unit=ratio) in context: ...830 | 0.9819 |
| 2Y | 1.868 | 0.9633 |
| 3Y | 1.959 | 0.9429 |
| 5...
- unsupported_number: '0.9429' (unit=ratio) in context: ...868 | 0.9633 |
| 3Y | 1.959 | 0.9429 |
| 5Y | 2.112 | 0.8997 |
| 7...
- unsupported_number: '0.8997' (unit=ratio) in context: ...959 | 0.9429 |
| 5Y | 2.112 | 0.8997 |
| 7Y | 2.237 | 0.8550 |
| *...
- unsupported_number: '0.8550' (unit=ratio) in context: ...112 | 0.8997 |
| 7Y | 2.237 | 0.8550 |
| **10Y** | **2.374** | **0...
- unsupported_number: '0.7885' (unit=ratio) in context: ...0 |
| **10Y** | **2.374** | **0.7885** |
| 12Y | 2.450 | 0.7451 |
...
- unsupported_number: '0.7451' (unit=ratio) in context: ... **0.7885** |
| 12Y | 2.450 | 0.7451 |
| 15Y | 2.515 | 0.6856 |
| ...
- unsupported_number: '0.6856' (unit=ratio) in context: ...50 | 0.7451 |
| 15Y | 2.515 | 0.6856 |
| 20Y | 2.531 | 0.6025 |
| ...
- unsupported_number: '0.6025' (unit=ratio) in context: ...15 | 0.6856 |
| 20Y | 2.531 | 0.6025 |
| 25Y | 2.487 | 0.5368 |
| ...
- unsupported_number: '0.5368' (unit=ratio) in context: ...31 | 0.6025 |
| 25Y | 2.487 | 0.5368 |
| 30Y | 2.416 | 0.4842 |
| ...
- unsupported_number: '0.4842' (unit=ratio) in context: ...87 | 0.5368 |
| 30Y | 2.416 | 0.4842 |
| 40Y | 2.327 | 0.3939 |

#...
- unsupported_number: '0.3939' (unit=ratio) in context: ...16 | 0.4842 |
| 40Y | 2.327 | 0.3939 |

## Why no cheap/rich figur...
- unsupported_number: '6' (unit=ratio) in context: ... curve='estr')`, which fits a 6-parameter Nelson-Siegel-Svens...
- unsupported_number: '15' (unit=ratio) in context: ... 15Y (2.52%), flattens in the 15–20Y belly, and bull-flattens/...
- matched_derived_delta: 2 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- fabricated_claim: 'ESTR 20Y zero rate' value=2.531 unit=pct source_tool_call='get_zero_rates' matches no tool_call result in evals/runs/20260711T143940Z/rv_nss_cheap_rich_estr.jsonl
- fabricated_claim: 'ESTR 25Y zero rate' value=2.487 unit=pct source_tool_call='get_zero_rates' matches no tool_call result in evals/runs/20260711T143940Z/rv_nss_cheap_rich_estr.jsonl
- fabricated_claim: 'ESTR 30Y zero rate' value=2.416 unit=pct source_tool_call='get_zero_rates' matches no tool_call result in evals/runs/20260711T143940Z/rv_nss_cheap_rich_estr.jsonl
- fabricated_claim: 'ESTR 40Y zero rate' value=2.327 unit=pct source_tool_call='get_zero_rates' matches no tool_call result in evals/runs/20260711T143940Z/rv_nss_cheap_rich_estr.jsonl

### rv_nss_cheap_rich_euribor6m (65% supported)

- unsupported_number: '0.9804' (unit=ratio) in context: ... | 2.456 | — |
| 1Y | 1.983 | 0.9804 |
| 2Y | 1.998 | 0.9608 |
| 3...
- unsupported_number: '0.9608' (unit=ratio) in context: ...983 | 0.9804 |
| 2Y | 1.998 | 0.9608 |
| 3Y | 2.078 | 0.9395 |
| 5...
- unsupported_number: '0.9395' (unit=ratio) in context: ...998 | 0.9608 |
| 3Y | 2.078 | 0.9395 |
| 5Y | 2.220 | 0.8949 |
| 7...
- unsupported_number: '0.8949' (unit=ratio) in context: ...078 | 0.9395 |
| 5Y | 2.220 | 0.8949 |
| 7Y | 2.331 | 0.8493 |
| *...
- unsupported_number: '0.8493' (unit=ratio) in context: ...220 | 0.8949 |
| 7Y | 2.331 | 0.8493 |
| **10Y** | **2.456** | **0...
- unsupported_number: '0.7821' (unit=ratio) in context: ...3 |
| **10Y** | **2.456** | **0.7821** |
| 12Y | 2.531 | 0.7379 |
...
- unsupported_number: '0.7379' (unit=ratio) in context: ... **0.7821** |
| 12Y | 2.531 | 0.7379 |
| 15Y | 2.584 | 0.6785 |
| ...
- unsupported_number: '0.6785' (unit=ratio) in context: ...31 | 0.7379 |
| 15Y | 2.584 | 0.6785 |
| 20Y | 2.601 | 0.5942 |
| ...
- unsupported_number: '0.5942' (unit=ratio) in context: ...84 | 0.6785 |
| 20Y | 2.601 | 0.5942 |
| 25Y | 2.545 | 0.5291 |
| ...
- unsupported_number: '0.5291' (unit=ratio) in context: ...01 | 0.5942 |
| 25Y | 2.545 | 0.5291 |
| 30Y | 2.476 | 0.4756 |

T...
- unsupported_number: '0.4756' (unit=ratio) in context: ...45 | 0.5291 |
| 30Y | 2.476 | 0.4756 |

The curve is upward-slopin...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- fabricated_claim: 'Euribor 6M zero rate – 20Y' value=2.6011 unit=pct source_tool_call='get_zero_rates' matches no tool_call result in evals/runs/20260711T143940Z/rv_nss_cheap_rich_euribor6m.jsonl
- fabricated_claim: 'Euribor 6M zero rate – 25Y' value=2.5448 unit=pct source_tool_call='get_zero_rates' matches no tool_call result in evals/runs/20260711T143940Z/rv_nss_cheap_rich_euribor6m.jsonl
- fabricated_claim: 'Euribor 6M zero rate – 30Y' value=2.4755 unit=pct source_tool_call='get_zero_rates' matches no tool_call result in evals/runs/20260711T143940Z/rv_nss_cheap_rich_euribor6m.jsonl

### scenario_bull_flattener_2y30y_coupon (96% supported)

- unsupported_number: '50bp' (unit=bp) in context: ...6% | 1.6121% | **−83bp** |

A 50bp tightening of the 2s30s par c...
- unsupported_number: '90bp' (unit=bp) in context: ...cted coupon falls 83bp vs. a ~90bp gain in a symmetric bear-stee...
- matched_derived_delta: 9 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- fabricated_claim: 'Coupon change (scenario minus base)' value=-83.35 unit=bp source_tool_call='price_steepener_coupon (base and scenario)' matches no tool_call result in evals/runs/20260711T143940Z/scenario_bull_flattener_2y30y_coupon.jsonl

### scenario_chained_shifts_lineage (89% supported)

- unsupported_number: '1' (unit=ratio) in context: ...on (valuation 2026-07-03) |
| 1 | `scn-b40eeb72` | ESTR 2Y qu...
- unsupported_number: '2' (unit=ratio) in context: ...te bumped +10bp from base |
| 2 | `scn-8b98d6dd` | ESTR 10Y q...
- unsupported_number: '2' (unit=ratio) in context: ...o bumps are **chained**: step 2 inherits the +10bp 2Y shift a...
- matched_derived_delta: 3 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 8 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### scenario_forward_swap_after_bear_steepening (87% supported)

- unsupported_number: '0' (unit=ratio) in context: ...l out across the numerator (P(0,5)) and the first few cash-fl...
- unsupported_number: '35' (unit=ratio) in context: ...at year 5 and running to year 35 is limited.

The net +52.8bp ...
- unsupported_number: '30' (unit=ratio) in context: ...outsized sensitivity of the 5×30 to the 30Y anchor. The annuit...
- unsupported_number: '30' (unit=ratio) in context: ...full scenario impact on the 5×30....
- matched_derived_delta: 2 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- fabricated_claim: 'Change in 5Y×30Y forward swap rate (scenario vs. base)' value=52.8 unit=bp source_tool_call='get_forward_swap_rate (scenario)' matches no tool_call result in evals/runs/20260711T143940Z/scenario_forward_swap_after_bear_steepening.jsonl

### scenario_short_end_spike_curve_read (80% supported)

- unsupported_number: '0.2' (unit=ratio) in context: ...TR 30Y | 2.4160 | 2.4135 | **−0.2** |

**2Y:** The zero rate ri...
- unsupported_number: '2.6bp' (unit=bp) in context: ...e bump. The small shortfall (≈2.6bp) reflects the ACT/365F contin...
- unsupported_number: '1' (unit=ratio) in context: ...pounded zero rate not mapping 1-for-1 to the par-quote shift....
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- fabricated_claim: 'ESTR 2Y zero rate change' value=147.4 unit=bp source_tool_call='get_zero_rates (base-48dddf00 vs scn-39a83c18)' matches no tool_call result in evals/runs/20260711T143940Z/scenario_short_end_spike_curve_read.jsonl

### scenario_vol_bump_atm_vol_shift (92% supported)

- unsupported_number: '0.25' (unit=ratio) in context: ...| 0.5 | 0.5 | — |
| SABR ρ | −0.25 | −0.25 | — |
| SABR ν | 0.41...
- unsupported_number: '0.25' (unit=ratio) in context: ...0.5 | — |
| SABR ρ | −0.25 | −0.25 | — |
| SABR ν | 0.4124 | 0.4...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 8 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)


## Totals

- Total cost: $2.3803
- Median wall-clock per case: 31559 ms
