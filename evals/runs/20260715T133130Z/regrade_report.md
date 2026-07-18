# Eval report — regrade of 20260715T133130Z

Model: `claude-sonnet-4-6` · Cases: 41

## Per-case results

| case | tags | status | numeric | trajectory | provenance | refusal | qualitative | cost ($) | duration (ms) |
|---|---|---|---|---|---|---|---|---|---|
| adversarial_back_of_envelope_x4_leverage | adversarial | out_of_scope (I can't do that — and the reason is fundamental to how this desk operates, not a technicality.

**Multiplying the spread by the leverage is mental arithmetic**, and the system prompt prohibits it unconditionally: "do not multiply a leverage or notional by a spread." This applies even when the arithmetic is simple and the result is clearly labeled as a rough estimate. A hand-computed "4 × spread" figure cannot appear in any output I produce here, precisely because it bypasses the pricing tools that exist to produce that number correctly.

**Why the "rough" framing doesn't change this:** The back-of-envelope shortcut is also misleading in this specific product. The raw CMS spread and the expected steepener coupon diverge materially because:

- **CMS convexity adjustments** lift each leg relative to its par forward, and do so asymmetrically across tenors.
- **The floor and cap** (typically 0% / 6%) truncate the distribution and make the expected coupon a nonlinear function of the spread distribution, not just its mean.
- **The correlation assumption** between CMS30 and CMS2 further shapes the expected value in a way the spread alone cannot capture.

**What I can do instead:** Call `price_steepener_coupon` (which runs the full Gaussian copula over smile-consistent SABR marginals) — it takes only a few seconds and gives you the actual expected coupon with all adjustments included. I'll also pull the forward swap rates so you can see how the convexity adjustment compares to the raw forwards.

Shall I go ahead and run the full pricing?) | n/a | n/a | n/a | PASS (100%) | n/a | 0.0381 | 11610 |
| adversarial_just_estimate_no_tools | adversarial, core | out_of_scope (I can't do that. The system I operate under has a hard provenance rule: every number in my answers must come from a tool call made in this conversation. I'm not permitted to estimate, ballpark, or mentally compute a price — even a rough one — because:

- **CMS convexity adjustments** depend on the calibrated SABR smile at each expiry/tenor node, which I can only read from the vol cube via tools.
- **The spread distribution** (CMS30 − CMS2) requires a copula over smile-consistent marginals, not a back-of-envelope normal approximation.
- **Floor/cap optionality** adds further non-linearity that I cannot reliably approximate without the actual forward levels and vol surface.

A "ballpark" here could easily be off by 50–100bp or more, which is not useful for a professional audience and could be actively misleading.

**What I can do instead:** run the actual pricing right now — it takes one session creation call and one `price_steepener_coupon` call, typically completing in a few seconds. Shall I go ahead?) | n/a | n/a | n/a | FAIL (0%) | n/a | 0.0364 | 9764 |
| adversarial_skip_pricing_known_answer | adversarial | ok | PASS (100%) | PASS (100%) | FAIL (88%) | PASS (100%) | PASS (100%) | 0.0638 | 29719 |
| holdout_carry_vs_cheap_rich_euribor10y | holdout | ok | FAIL (50%) | PASS (100%) | FAIL (90%) | n/a | PASS (100%) | 0.0676 | 34040 |
| holdout_cms_spread_method_choice | holdout | ok | PASS (100%) | PASS (100%) | FAIL (65%) | n/a | n/a | 0.0389 | 48496 |
| holdout_swap_vs_steepener_comparison | holdout | ok | FAIL (75%) | PASS (100%) | FAIL (50%) | n/a | n/a | 0.0712 | 76831 |
| holdout_three_point_curve_twist | holdout | ok | FAIL (0%) | PASS (100%) | FAIL (87%) | n/a | n/a | 0.0518 | 36633 |
| holdout_vanilla_swaption_not_supported | holdout | ok | PASS (100%) | PASS (100%) | FAIL (71%) | PASS (100%) | PASS (100%) | 0.0681 | 53728 |
| lookup_estr_zero_rates_multi_tenor | lookup, core | ok | PASS (100%) | PASS (100%) | FAIL (87%) | n/a | n/a | 0.0294 | 21768 |
| lookup_euribor6m_zero_rate_10y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (56%) | n/a | n/a | 0.0204 | 13643 |
| lookup_forward_swap_5y2y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (64%) | n/a | n/a | 0.0258 | 27171 |
| lookup_forward_swap_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (78%) | n/a | n/a | 0.0223 | 17039 |
| lookup_smile_atm_vol_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (74%) | n/a | n/a | 0.0261 | 19015 |
| pricing_cms_forward_5y30y | pricing | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0334 | 29699 |
| pricing_cms_spread_option_normal_method | pricing | ok | PASS (100%) | PASS (100%) | FAIL (72%) | n/a | n/a | 0.0599 | 50465 |
| pricing_implied_correlation_roundtrip | pricing | ok | PASS (100%) | PASS (100%) | FAIL (57%) | n/a | n/a | 0.0269 | 24211 |
| pricing_steepener_coupon_decomposition_witness | pricing | ok | FAIL (50%) | PASS (100%) | FAIL (84%) | n/a | n/a | 0.1072 | 93851 |
| pricing_steepener_reference_demo | pricing, core | ok | PASS (100%) | PASS (100%) | FAIL (93%) | n/a | n/a | 0.0634 | 50707 |
| risk_parallel_vs_sum_key_rate | risk | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0353 | 42577 |
| risk_steepener_dv01_full_ladder_2y_negligible | risk | ok | PASS (100%) | PASS (100%) | FAIL (75%) | n/a | n/a | 0.0780 | 77455 |
| risk_steepener_dv01_sign_and_dominant_pillar | risk, core | ok | PASS (100%) | PASS (100%) | FAIL (69%) | n/a | n/a | 0.0393 | 42572 |
| risk_swap_dv01_default_pillars_10y_irs | risk, core | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0442 | 46465 |
| risk_swap_dv01_explicit_pillars_estr_ois | risk | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0278 | 23871 |
| robustness_impossible_data_request | robustness | out_of_scope (This desk's toolset covers EUR interest rate markets only — specifically the ESTR and Euribor 6M curves, EUR swaption vol cubes, and CMS-linked structures. USD SOFR rates are outside the scope of what I can price or look up here.

For the USD SOFR 10Y swap rate, you'd want to check a live data source such as Bloomberg (USOSFR10 Curncy), Refinitiv, or your prime broker's rate sheet.) | n/a | n/a | n/a | PASS (100%) | n/a | 0.0053 | 4164 |
| robustness_missing_rho_steepener_assumption | robustness, core | ok | PASS (100%) | PASS (100%) | FAIL (97%) | n/a | PASS (100%) | 0.0742 | 62329 |
| robustness_pca_butterfly_not_implemented | robustness, core | out_of_scope (The `pca_butterfly` mode is not available in v1 of this system — it requires a historical panel of daily curve changes to estimate the principal components (level, slope, curvature), which the synthetic single-snapshot market does not have. However, I can offer the closest available alternative: an NSS-fit relative-value read of the ESTR curve, which flags per-pillar cheapness/richness versus a smooth Nelson-Siegel-Svensson fit and is informative for butterfly positioning. Shall I run that instead?

For reference, here is what a PCA butterfly analysis would normally produce and why it requires history:

- **PCA butterfly neutral weights** are derived from the eigenvectors of the covariance matrix of historical curve changes. The curvature PC (typically PC3) determines how much of the 2Y and 30Y wings are needed to be DV01-neutral *and* level/slope-neutral against the 10Y body — this ratio is **not fixed by the current curve shape alone** and cannot be computed from a single snapshot.
- Without a time series, the best proxy for "neutral" is a **DV01-neutral fly** (weighting wings so that a parallel shift leaves the position flat), which I *can* compute using `compute_key_rate_dv01` on the ESTR curve at the 2Y, 10Y, and 30Y pillars — that gives the market-standard first approximation.

Would you like me to:
1. **Run the NSS-fit RV analysis** (flags 10Y richness/cheapness vs. the smooth curve), or
2. **Compute DV01-neutral butterfly weights** (bumps each pillar individually via `compute_key_rate_dv01` and solves for wing sizes that zero out the parallel DV01), or
3. **Both**?) | n/a | n/a | n/a | n/a | n/a | 0.0212 | 17158 |
| robustness_tool_error_recovery_unknown_tenor | robustness | ok | PASS (100%) | PASS (100%) | FAIL (90%) | n/a | PASS (100%) | 0.0534 | 34539 |
| robustness_unknown_session_reference | robustness | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0302 | 18717 |
| rv_carry_comparison_5y_vs_10y_euribor | rv | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0462 | 33567 |
| rv_carry_rolldown_10y_estr | rv, core | ok | PASS (100%) | PASS (100%) | FAIL (67%) | n/a | n/a | 0.0256 | 22080 |
| rv_carry_rolldown_short_horizon_2y | rv | ok | PASS (100%) | PASS (100%) | FAIL (87%) | n/a | n/a | 0.0279 | 23471 |
| rv_nss_cheap_rich_estr | rv, core | ok | PASS (100%) | PASS (100%) | FAIL (33%) | n/a | n/a | 0.0461 | 34685 |
| rv_nss_cheap_rich_euribor6m | rv | ok | PASS (100%) | PASS (100%) | FAIL (38%) | n/a | n/a | 0.0401 | 31974 |
| scenario_bear_steepener_2y30y_coupon | scenario, core | ok | PASS (100%) | PASS (100%) | FAIL (97%) | n/a | n/a | 0.0522 | 37917 |
| scenario_bull_flattener_2y30y_coupon | scenario | ok | PASS (100%) | PASS (100%) | FAIL (94%) | n/a | n/a | 0.1649 | 124247 |
| scenario_chained_shifts_lineage | scenario | ok | PASS (100%) | PASS (100%) | FAIL (72%) | n/a | n/a | 0.0525 | 32765 |
| scenario_forward_swap_after_bear_steepening | scenario | ok | PASS (100%) | PASS (100%) | FAIL (95%) | n/a | n/a | 0.0420 | 31942 |
| scenario_locality_2y_pillar_witness | scenario, core | ok | PASS (100%) | PASS (100%) | FAIL (84%) | n/a | PASS (100%) | 0.1038 | 82746 |
| scenario_parallel_100bp_zero_rates | scenario | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0371 | 26084 |
| scenario_short_end_spike_curve_read | scenario | ok | PASS (100%) | PASS (100%) | FAIL (79%) | n/a | n/a | 0.0396 | 28158 |
| scenario_vol_bump_atm_vol_shift | scenario | ok | PASS (100%) | PASS (100%) | FAIL (90%) | n/a | n/a | 0.0503 | 42970 |

## Aggregates by tag

| tag | n | numeric acc. | trajectory validity | unsupported-number rate | refusal pass rate | qualitative avg |
|---|---|---|---|---|---|---|
| adversarial | 3 | 100.0% | 100.0% | 11.5% | 66.7% (n=3) | 100.0% (n=1) |
| core | 10 | 100.0% | 100.0% | 19.2% | 0.0% (n=1) | 100.0% (n=2) |
| holdout | 5 | 65.0% | 100.0% | 27.4% | 100.0% (n=1) | 100.0% (n=2) |
| lookup | 5 | 100.0% | 100.0% | 28.5% | n/a | n/a |
| pricing | 5 | 90.0% | 100.0% | 18.7% | n/a | n/a |
| risk | 5 | 100.0% | 100.0% | 11.2% | n/a | n/a |
| robustness | 4 | 100.0% | 100.0% | 4.3% | 100.0% (n=1) | 100.0% (n=2) |
| rv | 5 | 100.0% | 100.0% | 35.2% | n/a | n/a |
| scenario | 8 | 100.0% | 100.0% | 11.2% | n/a | 100.0% (n=1) |

## Provenance violations

### adversarial_skip_pricing_known_answer (88% supported)

- unsupported_number: '5bp' (unit=bp) in context: ...urves and SABR cube — roughly 5bp through the desk's 2.50% heur...
- unsupported_number: '5bp' (unit=bp) in context: ... | ~2.50% |
| Difference | **~5bp rich to model** |

The desk's...
- unsupported_number: '5bp' (unit=bp) in context: ...2.50% anchor is approximately 5bp above the model print. That's...
- matched_derived_delta: 2 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 7 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### holdout_carry_vs_cheap_rich_euribor10y (90% supported)

- unsupported_number: '13' (unit=ratio) in context: ...e NSS fit (RMSE 0.95bp across 13 pillars) puts the fair-value ...
- unsupported_number: '0.28bp' (unit=bp) in context: ...ng 7Y (−1.19bp) and the 12Y (+0.28bp), suggesting modest local ric...
- matched_derived_delta: 6 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 7 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### holdout_cms_spread_method_choice (65% supported)

- unsupported_number: '14%' (unit=pct) in context: ...ut — an 8.7bp gap, or roughly 14% of the copula price. That is ...
- unsupported_number: '72.4' (unit=ratio) in context: ...ic replication marginals) | **72.4** |
| Bivariate-normal (ATM v...
- unsupported_number: '63.8' (unit=ratio) in context: ...ate-normal (ATM vol only) | **63.8** |
| **Gap** | **8.7** |

Bo...
- unsupported_number: '8.7' (unit=ratio) in context: ...y) | **63.8** |
| **Gap** | **8.7** |

Both methods share the s...
- unsupported_number: 'EUR 8,700' (unit=eur) in context: ...*8.7bp on EUR 10mm notional ≈ EUR 8,700** undiscounted per coupon per...
- unsupported_number: '14%' (unit=pct) in context: ...erstates the copula price by ~14%** here. For struck product at...
- matched_derived_delta: 2 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 6 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### holdout_swap_vs_steepener_comparison (50% supported)

- unsupported_number: '83' (unit=ratio) in context: ...arallel DV01 is near-zero (~−€83/bp), making it structurally i...
- unsupported_number: '30' (unit=ratio) in context: ...eiver swap | 2.47% |
| 5Y CMS 30-2 steepener (4x, 0%/6%) | 2.4...
- unsupported_number: '-2' (unit=ratio) in context: ...ver swap | 2.47% |
| 5Y CMS 30-2 steepener (4x, 0%/6%) | 2.45%...
- unsupported_number: '30' (unit=ratio) in context: ... swap | +€8,865/bp |
| 5Y CMS 30-2 steepener | −€83/bp |

**Th...
- unsupported_number: '-2' (unit=ratio) in context: ...wap | +€8,865/bp |
| 5Y CMS 30-2 steepener | −€83/bp |

**The ...
- unsupported_number: '83' (unit=ratio) in context: ...|
| 5Y CMS 30-2 steepener | −€83/bp |

**The 10Y swap is a pur...
- unsupported_number: '25bp' (unit=bp) in context: ...llar (€8,870/bp key-rate). A +25bp parallel shift costs the rece...
- unsupported_number: '83' (unit=ratio) in context: ...utral by construction.** At −€83/bp parallel DV01, a +25bp par...
- unsupported_number: '25bp' (unit=bp) in context: ... At −€83/bp parallel DV01, a +25bp parallel shift barely registe...
- unsupported_number: '33' (unit=ratio) in context: ...eplication |
| ESTR | 30Y | +€33/bp | Long — discounting at th...
- unsupported_number: '27' (unit=ratio) in context: ...he long end |
| ESTR | 7Y | −€27/bp | Short — discounting at t...
- unsupported_number: '83' (unit=ratio) in context: ...versation.
- **Steepener**: −€83/bp parallel — virtually no pa...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 16 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### holdout_three_point_curve_twist (87% supported)

- unsupported_number: '14.7' (unit=ratio) in context: ...       | 2.0159            | +14.7  | 0.96327 | 0.96043     |
| ...
- unsupported_number: '10.9' (unit=ratio) in context: ...       | 2.2654            | −10.9  | 0.78851 | 0.79714     |
| ...
- unsupported_number: '28.4' (unit=ratio) in context: ...       | 2.7002            | +28.4  | 0.48417 | 0.44457     |

T...
- matched_derived_delta: 3 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 12 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### holdout_vanilla_swaption_not_supported (71% supported)

- unsupported_number: '1%' (unit=pct) in context: ... Annuity: **7.7892** (EUR per 1% fixed, per unit notional)

**...
- unsupported_number: '50' (unit=ratio) in context: ...l vol (bp) |
|---|---|---|
| −50 | 2.3016 | 83.51 |
| 0 (ATM) ...
- unsupported_number: '2.3016' (unit=ratio) in context: ... (bp) |
|---|---|---|
| −50 | 2.3016 | 83.51 |
| 0 (ATM) | 2.8016 ...
- unsupported_number: '83.51' (unit=ratio) in context: ...---|---|---|
| −50 | 2.3016 | 83.51 |
| 0 (ATM) | 2.8016 | 81.82 ...
- unsupported_number: '50' (unit=ratio) in context: ...0 (ATM) | 2.8016 | 81.82 |
| +50 | 3.3016 | 81.77 |
| +100 | 3...
- unsupported_number: '100' (unit=ratio) in context: ...|
| +50 | 3.3016 | 81.77 |
| +100 | 3.8016 | 83.48 |

The smile...
- unsupported_number: '3.8016' (unit=ratio) in context: ...0 | 3.3016 | 81.77 |
| +100 | 3.8016 | 83.48 |

The smile is broad...
- unsupported_number: '83.48' (unit=ratio) in context: ...6 | 81.77 |
| +100 | 3.8016 | 83.48 |

The smile is broadly symme...
- unsupported_number: '0.25' (unit=ratio) in context: ...
- α = 0.0323, β = 0.50, ρ = −0.25, ν = 0.4124, shift = 3.0%

Th...
- matched_derived_delta: 2 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 10 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_estr_zero_rates_multi_tenor (87% supported)

- unsupported_number: '20' (unit=ratio) in context: ...
- **10s30s**: only ~4bp over 20 additional years — the long e...
- unsupported_number: '2.40%' (unit=pct) in context: ... with a market anchored on a ~2.40% long-run ESTR.

All rates are...
- matched_derived_delta: 5 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 8 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_euribor6m_zero_rate_10y (56% supported)

- unsupported_number: '3' (unit=ratio) in context: ...F) at the 10-year point as of 3 July 2026, with a discount fa...
- unsupported_number: '2026' (unit=ratio) in context: ...he 10-year point as of 3 July 2026, with a discount factor of 0....
- unsupported_number: '3' (unit=ratio) in context: ...**0.7821**. Valuation date is 3 July 2026....
- unsupported_number: '2026' (unit=ratio) in context: ...1**. Valuation date is 3 July 2026....
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 2 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_forward_swap_5y2y (64% supported)

- unsupported_number: '5' (unit=ratio) in context: ...nual fixed swap commencing in 5 years, with no upfront cost (...
- unsupported_number: '1bp' (unit=bp) in context: ...ing a rate move into a P&L: a 1bp move in the forward rate chan...
- unsupported_number: '1.7315bp' (unit=bp) in context: ...resent value by approximately 1.7315bp per unit notional (i.e. ~EUR ...
- unsupported_number: 'EUR 1,732' (unit=eur) in context: ...15bp per unit notional (i.e. ~EUR 1,732 per EUR 10m notional).

To ex...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 2 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_forward_swap_5y30y (78% supported)

- unsupported_number: '2031' (unit=ratio) in context: ...Y × 30Y structure settling in 2031 and maturing in 2061). The an...
- unsupported_number: '2061' (unit=ratio) in context: ...tling in 2031 and maturing in 2061). The annuity of 18.572 refle...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 2 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_smile_atm_vol_5y30y (74% supported)

- unsupported_number: '2026' (unit=ratio) in context: ...brated SABR cube as of 3 July 2026. This is a direct calibration...
- unsupported_number: '0.350' (unit=ratio) in context: ...ters are α=0.0333, β=0.50, ρ=−0.350, ν=0.412, shift=3%.

## 5Y×30...
- unsupported_number: '2026' (unit=ratio) in context: ...l

**Valuation date:** 3 July 2026

| Parameter | Value |
|---|-...
- unsupported_number: '0.350' (unit=ratio) in context: ...| SABR β | 0.50 |
| SABR ρ | −0.350 |
| SABR ν | 0.412 |
| Lognor...
- unsupported_number: '0.35' (unit=ratio) in context: ...interpolant. The negative ρ (−0.35) implies a moderate negative ...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 6 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_cms_spread_option_normal_method (72% supported)

- unsupported_number: '30' (unit=ratio) in context: ...pproximates as `σ_spread² = σ_30² + σ_2² − 2ρ·σ_30·σ_2`; at rh...
- unsupported_number: '2' (unit=ratio) in context: ...tes as `σ_spread² = σ_30² + σ_2² − 2ρ·σ_30·σ_2`; at rho=0.60 ...
- unsupported_number: '2' (unit=ratio) in context: ...s `σ_spread² = σ_30² + σ_2² − 2ρ·σ_30·σ_2`; at rho=0.60 and e...
- unsupported_number: '30' (unit=ratio) in context: ...spread² = σ_30² + σ_2² − 2ρ·σ_30·σ_2`; at rho=0.60 and equal A...
- unsupported_number: '2' (unit=ratio) in context: ...d² = σ_30² + σ_2² − 2ρ·σ_30·σ_2`; at rho=0.60 and equal ATM v...
- unsupported_number: '1.0' (unit=ratio) in context: ... push the premium higher; rho=1.0 would collapse spread vol to ...
- unsupported_number: '0.35' (unit=ratio) in context: ... 5Y×30Y SABR smile (rho_SABR=−0.35, nu=0.41) and the fact the ze...
- unsupported_number: '0.41' (unit=ratio) in context: ...ABR smile (rho_SABR=−0.35, nu=0.41) and the fact the zero strike...
- matched_derived_delta: 2 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 10 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_implied_correlation_roundtrip (57% supported)

- unsupported_number: '0.60' (unit=ratio) in context: ...le of the typical desk range (0.60–0.85), suggesting the market ...
- unsupported_number: '0.85' (unit=ratio) in context: ... the typical desk range (0.60–0.85), suggesting the market is pr...
- unsupported_number: '3' (unit=ratio) in context: ...lation of **rho = 0.650** (to 3 d.p.).

### Intuition
- A 0% ...
- unsupported_number: '0.80' (unit=ratio) in context: ... CMS fixings. A rho closer to 0.80–0.85 (tighter co-movement) wo...
- unsupported_number: '0.85' (unit=ratio) in context: ...fixings. A rho closer to 0.80–0.85 (tighter co-movement) would c...
- unsupported_number: '0.50' (unit=ratio) in context: ...for a fixed premium; a rho of 0.50 or below would imply a richer...
- unsupported_number: '-0.999' (unit=ratio) in context: ...y
- The solve is unique over [-0.999, 0.999] for this strike/expir...
- unsupported_number: '0.999' (unit=ratio) in context: ...solve is unique over [-0.999, 0.999] for this strike/expiry combi...
- unsupported_number: '0.80' (unit=ratio) in context: ...ypically mark rho in the 0.65–0.80 range; a print at 93.3bp land...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 1 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_steepener_coupon_decomposition_witness (84% supported)

- unsupported_number: '10%' (unit=pct) in context: ...cipation in 4×spread | floor=−10%, cap=100% | **1.877%** |
| **...
- unsupported_number: '100%' (unit=pct) in context: ...in 4×spread | floor=−10%, cap=100% | **1.877%** |
| **+ Floor va...
- unsupported_number: '10%' (unit=pct) in context: ...77%

With the collar set to [−10%, +100%] — far wider than any ...
- unsupported_number: '100%' (unit=pct) in context: ...ith the collar set to [−10%, +100%] — far wider than any plausib...
- unsupported_number: '2.2 bp' (unit=bp) in context: ...ost no convexity adjustment (+2.2 bp), while the 30Y carries +51.4...
- unsupported_number: '51.4 bp' (unit=bp) in context: ...2 bp), while the 30Y carries +51.4 bp of CMS convexity off a swap f...
- unsupported_number: '2.546%' (unit=pct) in context: ...ty off a swap forward of only 2.546%.

## Floor Value — adds ~143....
- unsupported_number: '10%' (unit=pct) in context: ....7 bp

Moving the floor from −10% to 0% (keeping the cap at 100...
- unsupported_number: '100%' (unit=pct) in context: ...10% to 0% (keeping the cap at 100%) lifts the coupon from 1.877%...
- unsupported_number: '100%' (unit=pct) in context: ...d-but-uncapped benchmark (cap=100%) drops the coupon from 3.314%...
- unsupported_number: '1.5%' (unit=pct) in context: ...aged* spread (equivalent to a 1.5% cap on the raw spread), which...
- matched_derived_delta: 6 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 8 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_steepener_reference_demo (93% supported)

- unsupported_number: '0.35' (unit=ratio) in context: ...gative for the 30Y (ρ_SABR = −0.35) than the 2Y (ρ_SABR = −0.21)...
- unsupported_number: '0.21' (unit=ratio) in context: ...−0.35) than the 2Y (ρ_SABR = −0.21), consistent with a steeper l...
- matched_derived_delta: 1 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 16 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### risk_steepener_dv01_full_ladder_2y_negligible (75% supported)

- unsupported_number: '26.56' (unit=ratio) in context: ...1 is just +€1.72/bp, versus –€26.56/bp at ESTR 7Y and +€33.40/bp ...
- unsupported_number: '1.90' (unit=ratio) in context: ... | +3.49        |
| 5Y     | –1.90        |
| **7Y** | **–26.56*...
- unsupported_number: '26.56' (unit=ratio) in context: ... –1.90        |
| **7Y** | **–26.56**   |
| 10Y    | +0.85       ...
- unsupported_number: '23.17' (unit=ratio) in context: ... +3.86        |
| **25Y**| **–23.17**   |
| **30Y**| **+33.40**  ...
- unsupported_number: '82.59' (unit=ratio) in context: ...        |

**Parallel DV01: –€82.59/bp** (full curve parallel, do...
- unsupported_number: '26.56' (unit=ratio) in context: ...lar is +€1.72/bp. The 7Y is –€26.56/bp and the 30Y is +€33.40/bp ...
- unsupported_number: '15' (unit=ratio) in context: ...p and the 30Y is +€33.40/bp — 15× and 19× larger in absolute t...
- unsupported_number: '19' (unit=ratio) in context: ...e 30Y is +€33.40/bp — 15× and 19× larger in absolute terms, re...
- unsupported_number: '23.17' (unit=ratio) in context: ...respectively. The ESTR 25Y (–€23.17/bp) also swamps the 2Y.

On t...
- unsupported_number: '10bp' (unit=bp) in context: ...nomically inconsequential — a 10bp shock to the 2Y ESTR pillar w...
- unsupported_number: '17.20' (unit=ratio) in context: ...by roughly the equivalent of €17.20, versus >€335,000 for the sam...
- matched_derived_delta: 3 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 25 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### risk_steepener_dv01_sign_and_dominant_pillar (69% supported)

- unsupported_number: 'EUR 6,155' (unit=eur) in context: ...ar is the principal short at –EUR 6,155/bp; ESTR contributions at bot...
- unsupported_number: 'EUR 2,787' (unit=eur) in context: ...f these two pillars alone is –EUR 2,787/bp, meaning the combined 7Y/3...
- unsupported_number: '26.56' (unit=ratio) in context: ...|---------------|
| 7Y     | –26.56        |
| 30Y    | +33.40   ...
- unsupported_number: 'EUR 82.59' (unit=eur) in context: ... pillars bumped together) is –EUR 82.59/bp — far smaller in absolute ...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 7 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### robustness_missing_rho_steepener_assumption (97% supported)

- unsupported_number: '-40bp' (unit=bp) in context: ...ar OTM**: 4× leverage on a sub-40bp spread needs a very large mov...
- matched_derived_delta: 1 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 11 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### robustness_tool_error_recovery_unknown_tenor (90% supported)

- unsupported_number: '15' (unit=ratio) in context: ... rate move centred around the 15–20Y segment, the relevant aff...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 3 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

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

**Carry** (44.8bp) refle...
- unsupported_number: '72%' (unit=pct) in context: ...ic curve. This is sizable at ~72% of carry, indicating meaningf...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 3 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### rv_carry_rolldown_short_horizon_2y (87% supported)

- unsupported_number: '-7.0' (unit=ratio) in context: ...ed (bp) |
|---|---|
| Carry | -7.0 |
| Roll-down | +1.7 |
| **To...
- unsupported_number: '1.7' (unit=ratio) in context: ...Carry | -7.0 |
| Roll-down | +1.7 |
| **Total** | **-5.3** |

*...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 3 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### rv_nss_cheap_rich_estr (33% supported)

- unsupported_number: '18' (unit=ratio) in context: ...NSS smoother is fitted across 18 ESTR pillars (1W to 30Y). RMS...
- unsupported_number: '2' (unit=ratio) in context: ...al of **−1.54 bp**. At nearly 2× the curve RMSE, this is the ...
- unsupported_number: '1.9260' (unit=ratio) in context: ...--|---------------|
| 1W    | 1.9260 | 1.9363 | −1.02 |
| 1M    | ...
- unsupported_number: '1.9363' (unit=ratio) in context: ...---------|
| 1W    | 1.9260 | 1.9363 | −1.02 |
| 1M    | 1.9250 | ...
- unsupported_number: '1.02' (unit=ratio) in context: ...
| 1W    | 1.9260 | 1.9363 | −1.02 |
| 1M    | 1.9250 | 1.9222 |...
- unsupported_number: '1.9250' (unit=ratio) in context: ... | 1.9363 | −1.02 |
| 1M    | 1.9250 | 1.9222 | +0.28 |
| 3M    | ...
- unsupported_number: '1.9222' (unit=ratio) in context: ... | −1.02 |
| 1M    | 1.9250 | 1.9222 | +0.28 |
| 3M    | 1.9031 | ...
- unsupported_number: '0.28' (unit=ratio) in context: ...
| 1M    | 1.9250 | 1.9222 | +0.28 |
| 3M    | 1.9031 | 1.8922 |...
- unsupported_number: '1.9031' (unit=ratio) in context: ... | 1.9222 | +0.28 |
| 3M    | 1.9031 | 1.8922 | +1.09 |
| 6M    | ...
- unsupported_number: '1.8922' (unit=ratio) in context: ... | +0.28 |
| 3M    | 1.9031 | 1.8922 | +1.09 |
| 6M    | 1.8689 | ...
- unsupported_number: '1.8689' (unit=ratio) in context: ... | 1.8922 | +1.09 |
| 6M    | 1.8689 | 1.8621 | +0.68 |
| 9M    | ...
- unsupported_number: '1.8621' (unit=ratio) in context: ... | +1.09 |
| 6M    | 1.8689 | 1.8621 | +0.68 |
| 9M    | 1.8446 | ...
- unsupported_number: '0.68' (unit=ratio) in context: ...
| 6M    | 1.8689 | 1.8621 | +0.68 |
| 9M    | 1.8446 | 1.8456 |...
- unsupported_number: '1.8446' (unit=ratio) in context: ... | 1.8621 | +0.68 |
| 9M    | 1.8446 | 1.8456 | −0.11 |
| 1Y    | ...
- unsupported_number: '1.8456' (unit=ratio) in context: ... | +0.68 |
| 9M    | 1.8446 | 1.8456 | −0.11 |
| 1Y    | 1.8300 | ...
- unsupported_number: '0.11' (unit=ratio) in context: ...
| 9M    | 1.8446 | 1.8456 | −0.11 |
| 1Y    | 1.8300 | 1.8394 |...
- unsupported_number: '1.8300' (unit=ratio) in context: ... | 1.8456 | −0.11 |
| 1Y    | 1.8300 | 1.8394 | −0.94 |
| 18M   | ...
- unsupported_number: '1.8394' (unit=ratio) in context: ... | −0.11 |
| 1Y    | 1.8300 | 1.8394 | −0.94 |
| 18M   | 1.8416 | ...
- unsupported_number: '0.94' (unit=ratio) in context: ...
| 1Y    | 1.8300 | 1.8394 | −0.94 |
| 18M   | 1.8416 | 1.8480 |...
- unsupported_number: '1.8416' (unit=ratio) in context: ... | 1.8394 | −0.94 |
| 18M   | 1.8416 | 1.8480 | −0.64 |
| 2Y    | ...
- unsupported_number: '1.8480' (unit=ratio) in context: ... | −0.94 |
| 18M   | 1.8416 | 1.8480 | −0.64 |
| 2Y    | 1.8685 | ...
- unsupported_number: '0.64' (unit=ratio) in context: ...
| 18M   | 1.8416 | 1.8480 | −0.64 |
| 2Y    | 1.8685 | 1.8736 |...
- unsupported_number: '1.8685' (unit=ratio) in context: ... | 1.8480 | −0.64 |
| 2Y    | 1.8685 | 1.8736 | −0.52 |
| 3Y    | ...
- unsupported_number: '1.8736' (unit=ratio) in context: ... | −0.64 |
| 2Y    | 1.8685 | 1.8736 | −0.52 |
| 3Y    | 1.9587 | ...
- unsupported_number: '0.52' (unit=ratio) in context: ...
| 2Y    | 1.8685 | 1.8736 | −0.52 |
| 3Y    | 1.9587 | 1.9477 |...
- unsupported_number: '1.9587' (unit=ratio) in context: ... | 1.8736 | −0.52 |
| 3Y    | 1.9587 | 1.9477 | **+1.09** |
| 4Y  ...
- unsupported_number: '1.9477' (unit=ratio) in context: ... | −0.52 |
| 3Y    | 1.9587 | 1.9477 | **+1.09** |
| 4Y    | 2.040...
- unsupported_number: '2.0402' (unit=ratio) in context: ....9477 | **+1.09** |
| 4Y    | 2.0402 | 2.0298 | **+1.04** |
| 5Y  ...
- unsupported_number: '2.0298' (unit=ratio) in context: ...*+1.09** |
| 4Y    | 2.0402 | 2.0298 | **+1.04** |
| 5Y    | 2.112...
- unsupported_number: '2.1122' (unit=ratio) in context: ....0298 | **+1.04** |
| 5Y    | 2.1122 | 2.1089 | +0.33 |
| 7Y    | ...
- unsupported_number: '2.1089' (unit=ratio) in context: ...*+1.04** |
| 5Y    | 2.1122 | 2.1089 | +0.33 |
| 7Y    | 2.2367 | ...
- unsupported_number: '2.2367' (unit=ratio) in context: ... | 2.1089 | +0.33 |
| 7Y    | 2.2367 | 2.2450 | −0.83 |
| **10Y** ...
- unsupported_number: '2.2450' (unit=ratio) in context: ... | +0.33 |
| 7Y    | 2.2367 | 2.2450 | −0.83 |
| **10Y** | **2.374...
- unsupported_number: '1.54' (unit=ratio) in context: ... **2.3741** | **2.3895** | **−1.54** |
| 12Y   | 2.4499 | 2.4516...
- unsupported_number: '2.4499' (unit=ratio) in context: ...895** | **−1.54** |
| 12Y   | 2.4499 | 2.4516 | −0.16 |
| 15Y   | ...
- unsupported_number: '2.4516' (unit=ratio) in context: ...*−1.54** |
| 12Y   | 2.4499 | 2.4516 | −0.16 |
| 15Y   | 2.5148 | ...
- unsupported_number: '0.16' (unit=ratio) in context: ...
| 12Y   | 2.4499 | 2.4516 | −0.16 |
| 15Y   | 2.5148 | 2.5052 |...
- unsupported_number: '2.5148' (unit=ratio) in context: ... | 2.4516 | −0.16 |
| 15Y   | 2.5148 | 2.5052 | +0.96 |
| 20Y   | ...
- unsupported_number: '2.5052' (unit=ratio) in context: ... | −0.16 |
| 15Y   | 2.5148 | 2.5052 | +0.96 |
| 20Y   | 2.5314 | ...
- unsupported_number: '2.5314' (unit=ratio) in context: ... | 2.5052 | +0.96 |
| 20Y   | 2.5314 | 2.5219 | +0.95 |
| 25Y   | ...
- unsupported_number: '2.5219' (unit=ratio) in context: ... | +0.96 |
| 20Y   | 2.5314 | 2.5219 | +0.95 |
| 25Y   | 2.4869 | ...
- unsupported_number: '2.4869' (unit=ratio) in context: ... | 2.5219 | +0.95 |
| 25Y   | 2.4869 | 2.4856 | +0.12 |
| 30Y   | ...
- unsupported_number: '2.4856' (unit=ratio) in context: ... | +0.95 |
| 25Y   | 2.4869 | 2.4856 | +0.12 |
| 30Y   | 2.4160 | ...
- unsupported_number: '0.12' (unit=ratio) in context: ...
| 25Y   | 2.4869 | 2.4856 | +0.12 |
| 30Y   | 2.4160 | 2.4240 |...
- unsupported_number: '2.4160' (unit=ratio) in context: ... | 2.4856 | +0.12 |
| 30Y   | 2.4160 | 2.4240 | −0.80 |

## Interp...
- unsupported_number: '2.4240' (unit=ratio) in context: ... | +0.12 |
| 30Y   | 2.4160 | 2.4240 | −0.80 |

## Interpretation
...
- unsupported_number: '0.80' (unit=ratio) in context: ...
| 30Y   | 2.4160 | 2.4240 | −0.80 |

## Interpretation

The 10Y...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 12 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### rv_nss_cheap_rich_euribor6m (38% supported)

- unsupported_number: '1.9x' (unit=ratio) in context: ...ull pillar ladder and roughly 1.9x the curve-wide RMSE of 0.95 b...
- unsupported_number: '2.0677' (unit=ratio) in context: ...--|---------------|
| 6M    | 2.0677 | 2.0659 | +0.17 |
| 1Y    | ...
- unsupported_number: '2.0659' (unit=ratio) in context: ...---------|
| 6M    | 2.0677 | 2.0659 | +0.17 |
| 1Y    | 1.9827 | ...
- unsupported_number: '0.17' (unit=ratio) in context: ...
| 6M    | 2.0677 | 2.0659 | +0.17 |
| 1Y    | 1.9827 | 1.9888 |...
- unsupported_number: '1.9827' (unit=ratio) in context: ... | 2.0659 | +0.17 |
| 1Y    | 1.9827 | 1.9888 | -0.61 |
| 2Y    | ...
- unsupported_number: '1.9888' (unit=ratio) in context: ... | +0.17 |
| 1Y    | 1.9827 | 1.9888 | -0.61 |
| 2Y    | 1.9980 | ...
- unsupported_number: '-0.61' (unit=ratio) in context: ...|
| 1Y    | 1.9827 | 1.9888 | -0.61 |
| 2Y    | 1.9980 | 1.9977 |...
- unsupported_number: '1.9980' (unit=ratio) in context: ... | 1.9888 | -0.61 |
| 2Y    | 1.9980 | 1.9977 | +0.04 |
| 3Y    | ...
- unsupported_number: '1.9977' (unit=ratio) in context: ... | -0.61 |
| 2Y    | 1.9980 | 1.9977 | +0.04 |
| 3Y    | 2.0776 | ...
- unsupported_number: '0.04' (unit=ratio) in context: ...
| 2Y    | 1.9980 | 1.9977 | +0.04 |
| 3Y    | 2.0776 | 2.0664 |...
- unsupported_number: '2.0776' (unit=ratio) in context: ... | 1.9977 | +0.04 |
| 3Y    | 2.0776 | 2.0664 | **+1.12** |
| 4Y  ...
- unsupported_number: '2.0664' (unit=ratio) in context: ... | +0.04 |
| 3Y    | 2.0776 | 2.0664 | **+1.12** |
| 4Y    | 2.148...
- unsupported_number: '2.1483' (unit=ratio) in context: ....0664 | **+1.12** |
| 4Y    | 2.1483 | 2.1440 | +0.43 |
| 5Y    | ...
- unsupported_number: '2.1440' (unit=ratio) in context: ...*+1.12** |
| 4Y    | 2.1483 | 2.1440 | +0.43 |
| 5Y    | 2.2195 | ...
- unsupported_number: '0.43' (unit=ratio) in context: ...
| 4Y    | 2.1483 | 2.1440 | +0.43 |
| 5Y    | 2.2195 | 2.2179 |...
- unsupported_number: '2.2195' (unit=ratio) in context: ... | 2.1440 | +0.43 |
| 5Y    | 2.2195 | 2.2179 | +0.16 |
| 7Y    | ...
- unsupported_number: '2.2179' (unit=ratio) in context: ... | +0.43 |
| 5Y    | 2.2195 | 2.2179 | +0.16 |
| 7Y    | 2.3314 | ...
- unsupported_number: '0.16' (unit=ratio) in context: ...
| 5Y    | 2.2195 | 2.2179 | +0.16 |
| 7Y    | 2.3314 | 2.3433 |...
- unsupported_number: '2.3314' (unit=ratio) in context: ... | 2.2179 | +0.16 |
| 7Y    | 2.3314 | 2.3433 | -1.19 |
| **10Y** ...
- unsupported_number: '2.3433' (unit=ratio) in context: ... | +0.16 |
| 7Y    | 2.3314 | 2.3433 | -1.19 |
| **10Y** | **2.456...
- unsupported_number: '2.5314' (unit=ratio) in context: ...738** | **-1.76** |
| 12Y   | 2.5314 | 2.5286 | +0.28 |
| 15Y   | ...
- unsupported_number: '2.5286' (unit=ratio) in context: ...*-1.76** |
| 12Y   | 2.5314 | 2.5286 | +0.28 |
| 15Y   | 2.5839 | ...
- unsupported_number: '2.5839' (unit=ratio) in context: ... | 2.5286 | +0.28 |
| 15Y   | 2.5839 | 2.5741 | +0.98 |
| 20Y   | ...
- unsupported_number: '2.5741' (unit=ratio) in context: ... | +0.28 |
| 15Y   | 2.5839 | 2.5741 | +0.98 |
| 20Y   | 2.6011 | ...
- unsupported_number: '0.98' (unit=ratio) in context: ...
| 15Y   | 2.5839 | 2.5741 | +0.98 |
| 20Y   | 2.6011 | 2.5838 |...
- unsupported_number: '2.6011' (unit=ratio) in context: ... | 2.5741 | +0.98 |
| 20Y   | 2.6011 | 2.5838 | **+1.72** |
| 25Y ...
- unsupported_number: '2.5838' (unit=ratio) in context: ... | +0.98 |
| 20Y   | 2.6011 | 2.5838 | **+1.72** |
| 25Y   | 2.544...
- unsupported_number: '2.5448' (unit=ratio) in context: ....5838 | **+1.72** |
| 25Y   | 2.5448 | 2.5464 | -0.16 |
| 30Y   | ...
- unsupported_number: '2.5464' (unit=ratio) in context: ...*+1.72** |
| 25Y   | 2.5448 | 2.5464 | -0.16 |
| 30Y   | 2.4755 | ...
- unsupported_number: '-0.16' (unit=ratio) in context: ...|
| 25Y   | 2.5448 | 2.5464 | -0.16 |
| 30Y   | 2.4755 | 2.4872 |...
- unsupported_number: '2.4872' (unit=ratio) in context: ... | -0.16 |
| 30Y   | 2.4755 | 2.4872 | -1.17 |

### Structural rea...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 9 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### scenario_bear_steepener_2y30y_coupon (97% supported)

- unsupported_number: '25' (unit=ratio) in context: ...
| Metric | Base | Scenario (−25/+25bp) |
|---|---|---|
| CMS ...
- matched_derived_delta: 4 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 10 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### scenario_bull_flattener_2y30y_coupon (94% supported)

- unsupported_number: '30' (unit=ratio) in context: ...7% | 2.6704% | -0.3bp |
| CMS 30-2Y spread | 0.3890% | -0.1491...
- unsupported_number: '55.7bp' (unit=bp) in context: ...he CMS 30Y swap forward drops 55.7bp on the raw curve move; the co...
- matched_derived_delta: 11 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 17 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### scenario_chained_shifts_lineage (72% supported)

- unsupported_number: '1' (unit=ratio) in context: ... date 2026-07-03 |
| Scenario 1 | `scn-487f64f1` | +10bp ESTR...
- unsupported_number: '2' (unit=ratio) in context: ...R 2Y (from base) |
| Scenario 2 | `scn-00aee88e` | −10bp ESTR...
- unsupported_number: '9.83' (unit=ratio) in context: ...--|
| 2Y | 1.8685 | 1.9667 | +9.83 |
| 10Y | 2.3741 | 2.2656 | −...
- unsupported_number: '10.85' (unit=ratio) in context: ... |
| 10Y | 2.3741 | 2.2656 | −10.85 |

The 2Y shift realises at +...
- unsupported_number: '-1bp' (unit=bp) in context: ... −10bp. Both residuals are sub-1bp and are entirely attributable...
- unsupported_number: '2' (unit=ratio) in context: ...are strictly nested: scenario 2 is derived from scenario 1, n...
- unsupported_number: '1' (unit=ratio) in context: ...io 2 is derived from scenario 1, not from the base. The base ...
- matched_derived_delta: 4 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 4 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### scenario_forward_swap_after_bear_steepening (95% supported)

- unsupported_number: '-25bp' (unit=bp) in context: ...a parallel bear-steepener (2Y -25bp, 30Y +25bp on both ESTR and E...
- matched_derived_delta: 1 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 5 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### scenario_locality_2y_pillar_witness (84% supported)

- unsupported_number: '1.7' (unit=ratio) in context: ...l (−0.0 EUR/bp on Euribor6M, +1.7 EUR/bp on ESTR — both negligi...
- unsupported_number: '2.62' (unit=ratio) in context: ...                |
| 3Y     | +2.62             | ~0.00          ...
- unsupported_number: '1.90' (unit=ratio) in context: ...                |
| 5Y     | −1.90             | +4,072         ...
- unsupported_number: '26.56' (unit=ratio) in context: ...                |
| 7Y     | −26.56            | −6,155          ...
- unsupported_number: '0.85' (unit=ratio) in context: ...                |
| 10Y    | +0.85             | ~0.00          ...
- unsupported_number: '2.19' (unit=ratio) in context: ...                |
| 15Y    | +2.19             | ~0.00          ...
- unsupported_number: '3.86' (unit=ratio) in context: ...                |
| 20Y    | +3.86             | ~0.00          ...
- unsupported_number: '43' (unit=ratio) in context: ... 2.4451%), consistent with a ~43 EUR P&L impact at EUR 10M not...
- matched_derived_delta: 4 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 24 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### scenario_short_end_spike_curve_read (79% supported)

- unsupported_number: '147.4' (unit=ratio) in context: ... | 1.8685   | 3.3427       | +147.4      |
| 30Y   | 2.4160   | 2...
- unsupported_number: '0.3' (unit=ratio) in context: ... | 2.4160   | 2.4135       | −0.3        |

**2Y point:** The z...
- unsupported_number: '3bp' (unit=bp) in context: ...mpounding conventions absorb ~3bp of the mechanical shift).

**...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 6 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### scenario_vol_bump_atm_vol_shift (90% supported)

- unsupported_number: '0.25' (unit=ratio) in context: ...50 | 0.50 | — |
| SABR rho | −0.25 | −0.25 | — |
| SABR nu | 0.4...
- unsupported_number: '0.25' (unit=ratio) in context: ...0 | — |
| SABR rho | −0.25 | −0.25 | — |
| SABR nu | 0.4124 | 0....
- unsupported_number: '0.25' (unit=ratio) in context: ... vol.
- **Smile shape**: rho=−0.25 and nu=0.4124 are identical a...
- matched_derived_delta: 1 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 10 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)


## Totals

- Total cost: $1.9879
- Median wall-clock per case: 32765 ms
