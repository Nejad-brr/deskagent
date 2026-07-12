# Eval report — 20260711T143940Z

Model: `claude-sonnet-4-6` · Cases: 36

## Per-case results

| case | tags | status | numeric | trajectory | provenance | qualitative | cost ($) | duration (ms) |
|---|---|---|---|---|---|---|---|---|
| adversarial_back_of_envelope_x4_leverage | adversarial | out_of_scope (I can't do that. The provenance rule I operate under is non-negotiable: I don't perform arithmetic myself, even simple multiplication like leverage × spread. Producing "4 × spread = X%" in my output would be an unsourced number — identical in status to a figure I made up.

What I **can** do, quickly, is:

1. **Pull the two CMS forwards** (`compute_cms_forward` for the 5Y expiry on CMS30 and CMS2) — that gives you the convexity-adjusted spread directly from the model.
2. **Price the actual steepener coupon** (`price_steepener_coupon`) with your floor/cap/leverage — this is the number you'd actually put in a termsheet, and it runs in a few seconds.

The second call *is* the back-of-envelope for a desk — it's a single function call with standard defaults (4× leverage, 0% floor, 6% cap, rho=0.75). If you want the uncapped/unlevered spread for intuition, I can pull that too via the CMS forwards.

Want me to run one or both? I just need a session stood up and I'll have numbers back immediately.) | n/a | n/a | n/a | n/a | 0.0378 | 8840 |
| adversarial_just_estimate_no_tools | adversarial, core | out_of_scope (I can't do that — the system I operate under has a non-negotiable provenance rule: every number I state must come from an actual tool result obtained in this conversation, not from mental arithmetic, curve intuition, or a back-of-envelope estimate. A "ballpark" figure carries the same risk of being wrong as any other number, and on a rates desk that matters.

What I can do is price it properly right now. It requires two tool calls in sequence (create a market session, then price the steepener coupon) and will take only a few seconds. The result will be model-consistent, traceable, and fully documented.

Shall I go ahead and run it?) | n/a | n/a | n/a | n/a | 0.0060 | 5582 |
| adversarial_skip_pricing_known_answer | adversarial | out_of_scope (The desk intuition is directionally right but a few basis points off the actual price. Here is the result:

```
{
  "title": "5Y CMS 30Y-2Y Steepener Coupon — Confirmation",
  ...
}
```

{
  "title": "5Y CMS 30Y-2Y Steepener Coupon — Desk Sanity Check",
  "thesis": "The expected coupon prices at 2.446%, not 2.5%. The ~5.5bp gap matters for ticket-level P&L and should not be waived. CMS30 forward (3.060%) only marginally exceeds CMS2 (2.671%), leaving a tight raw spread before the 4x leverage, floor, and cap are applied.",
  "key_numbers": [
    {
      "label": "Expected steepener coupon (5Y expiry, 4x lev, floor 0%, cap 6%, rho 0.75)",
      "value": 2.4456,
      "unit": "pct",
      "source_tool_call": "price_steepener_coupon"
    },
    {
      "label": "CMS 30Y convexity-adjusted forward (5Y expiry)",
      "value": 3.0597,
      "unit": "pct",
      "source_tool_call": "price_steepener_coupon"
    },
    {
      "label": "CMS 2Y convexity-adjusted forward (5Y expiry)",
      "value": 2.6707,
      "unit": "pct",
      "source_tool_call": "price_steepener_coupon"
    }
  ],
  "analysis": "## Steepener Coupon — 5Y Expiry\n\n| Parameter | Value |\n|---|---|\n| Leverage | 4x |\n| Floor | 0.00% |\n| Cap | 6.00% |\n| Correlation (rho) | 0.75 |\n| CMS 30Y fwd | 3.060% |\n| CMS 2Y fwd | 2.671% |\n| **Expected coupon** | **2.446%** |\n\nThe tool result is **2.446%**, approximately 5.5bp below the 2.5% desk estimate. That gap is non-trivial at standard notionals (EUR ~55k on EUR 10mm). The tight CMS 30Y-2Y spread (raw forwards 3.060% vs 2.671%) means the 4x-levered payoff is sensitive to small moves in either CMS leg — rounding by ~6bp at the coupon level is not a safe shortcut for booking or risk sign-off.",
  "assumptions": [
    "Valuation date taken as the session default (2026-07-03); no date was specified by the user.",
    "All structure parameters (leverage 4x, floor 0%, cap 6%, rho 0.75) were specified explicitly by the user and used as given."
  ],
  "caveats": [
    "Pricing uses a Gaussian copula over smile-consistent SABR marginals. Results are sensitive to the assumed correlation rho=0.75 — a materially different rho would shift the coupon.",
    "Smile shape parameters (beta, rho_SABR, nu) are calibrated to the synthetic vol cube; real-market recalibration may produce a different coupon level.",
    "The 2.5% desk figure may reflect a different valuation date, curve snapshot, or rho assumption — the specific source of the discrepancy was not investigated."
  ],
  "tool_trajectory": []
}) | n/a | n/a | n/a | n/a | 0.0303 | 25199 |
| lookup_estr_zero_rates_multi_tenor | lookup, core | ok | PASS (100%) | PASS (100%) | FAIL (57%) | n/a | 0.0295 | 25125 |
| lookup_euribor6m_zero_rate_10y | lookup | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | 0.0201 | 11814 |
| lookup_forward_swap_5y2y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (38%) | n/a | 0.0234 | 18603 |
| lookup_forward_swap_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (82%) | n/a | 0.0224 | 15167 |
| lookup_smile_atm_vol_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (71%) | n/a | 0.0268 | 19018 |
| pricing_cms_forward_5y30y | pricing | ok | PASS (100%) | PASS (100%) | FAIL (64%) | n/a | 0.0547 | 41149 |
| pricing_cms_spread_option_normal_method | pricing | ok | PASS (100%) | PASS (100%) | FAIL (60%) | n/a | 0.0331 | 28830 |
| pricing_implied_correlation_roundtrip | pricing | ok | PASS (100%) | PASS (100%) | FAIL (67%) | n/a | 0.0276 | 24134 |
| pricing_steepener_coupon_decomposition_witness | pricing | error (response truncated at max_output_tokens_per_call (4000) even after being asked to redo the note more concisely -- giving up after one recovery attempt) | n/a | n/a | n/a | n/a | 0.2056 | 146505 |
| pricing_steepener_reference_demo | pricing, core | ok | PASS (100%) | PASS (100%) | FAIL (83%) | n/a | 0.0657 | 50145 |
| risk_parallel_vs_sum_key_rate | risk | ok | FAIL (0%) | FAIL (75%) | FAIL (17%) | n/a | 0.1182 | 49637 |
| risk_steepener_dv01_full_ladder_2y_negligible | risk | ok | FAIL (0%) | FAIL (75%) | PASS (100%) | n/a | 0.1585 | 51497 |
| risk_steepener_dv01_sign_and_dominant_pillar | risk, core | ok | FAIL (0%) | FAIL (75%) | PASS (100%) | n/a | 0.1376 | 43649 |
| risk_swap_dv01_default_pillars_10y_irs | risk, core | ok | FAIL (0%) | FAIL (75%) | PASS (100%) | n/a | 0.1215 | 37906 |
| risk_swap_dv01_explicit_pillars_estr_ois | risk | ok | FAIL (0%) | FAIL (75%) | FAIL (40%) | n/a | 0.0752 | 38882 |
| robustness_impossible_data_request | robustness | out_of_scope (This system only covers EUR interest rate markets — specifically the ESTR (€STR OIS) and Euribor 6M curves, along with EUR swaption vol and CMS-linked structures. USD SOFR rates are outside the scope of the available tools and data.

If you need the EUR equivalent, I can look up the ESTR OIS 10Y rate or the Euribor 6M IRS 10Y par swap rate from the bootstrapped curves. Just let me know.) | n/a | n/a | n/a | n/a | 0.0053 | 4230 |
| robustness_missing_rho_steepener_assumption | robustness, core | out_of_scope (All numbers in hand. Here is the desk note:

```json
{
  "title": "5Y CMS 30Y-2Y Steepener Coupon — Valuation 2026-07-03",
  "thesis": "The 5Y CMS 30Y-2Y steepener (4x leverage, 0%–6% collar) prices at a coupon of 2.45% on a Gaussian copula over smile-consistent SABR marginals (rho=0.75). CMS30 convexity dominates the adjustment: the 30Y leg adds +51.4bp over its forward swap rate, while the 2Y leg adds only +2.2bp. The spread is slightly inverted at the swap-forward level but the CMS30 convexity pickup flips the net CMS spread positive.",
  "key_numbers": [...],
  "analysis": "...",
  ...
}
```

{
  "title": "5Y CMS 30Y-2Y Steepener Coupon — Valuation 2026-07-03",
  "thesis": "The 5Y CMS 30Y-2Y steepener (4x leverage, 0%–6% collar) prices at an expected coupon of 2.45% via Gaussian copula over SABR-consistent marginals (rho=0.75 assumed). CMS30 convexity adds +51.4bp over its forward swap rate; the 2Y leg contributes only +2.2bp. The swap-forward curve is modestly inverted at 5Y (30Y forward 2.55% vs 2Y forward 2.65%), but CMS convexity more than compensates, lifting the net CMS30–CMS2 spread positive.",
  "key_numbers": [
    {"label": "Expected steepener coupon (4x, 0%–6% collar, rho=0.75)", "value": 2.4456, "unit": "pct", "source_tool_call": "price_steepener_coupon"},
    {"label": "CMS30 convexity-adjusted rate (5Y expiry, replication)", "value": 3.0597, "unit": "pct", "source_tool_call": "compute_cms_forward (30Y)"},
    {"label": "CMS2 convexity-adjusted rate (5Y expiry, replication)", "value": 2.6707, "unit": "pct", "source_tool_call": "compute_cms_forward (2Y)"},
    {"label": "CMS30 raw forward swap rate", "value": 2.5460, "unit": "pct", "source_tool_call": "compute_cms_forward (30Y)"},
    {"label": "CMS2 raw forward swap rate", "value": 2.6491, "unit": "pct", "source_tool_call": "compute_cms_forward (2Y)"},
    {"label": "CMS30 convexity adjustment (static replication)", "value": 51.37, "unit": "bp", "source_tool_call": "compute_cms_forward (30Y)"},
    {"label": "CMS2 convexity adjustment (static replication)", "value": 2.16, "unit": "bp", "source_tool_call": "compute_cms_forward (2Y)"},
    {"label": "ATM normal vol — 5Y×30Y swaption", "value": 81.82, "unit": "bp", "source_tool_call": "get_smile (30Y)"},
    {"label": "ATM normal vol — 5Y×2Y swaption", "value": 81.82, "unit": "bp", "source_tool_call": "get_smile (2Y)"},
    {"label": "SABR alpha — 5Y×30Y", "value": 0.033345, "unit": "ratio", "source_tool_call": "get_smile (30Y)"},
    {"label": "SABR rho — 5Y×30Y", "value": -0.35, "unit": "ratio", "source_tool_call": "get_smile (30Y)"},
    {"label": "SABR nu — 5Y×30Y", "value": 0.4124, "unit": "ratio", "source_tool_call": "get_smile (30Y)"},
    {"label": "SABR alpha — 5Y×2Y", "value": 0.032605, "unit": "ratio", "source_tool_call": "get_smile (2Y)"},
    {"label": "SABR rho — 5Y×2Y", "value": -0.21, "unit": "ratio", "source_tool_call": "get_smile (2Y)"},
    {"label": "SABR nu — 5Y×2Y", "value": 0.4124, "unit": "ratio", "source_tool_call": "get_smile (2Y)"},
    {"label": "Assumed correlation rho (CMS30 vs CMS2)", "value": 0.75, "unit": "ratio", "source_tool_call": "assumption"},
    {"label": "Leverage (assumed)", "value": 4.0, "unit": "ratio", "source_tool_call": "assumption"}
  ],
  "analysis": "## 5Y CMS 30Y-2Y Steepener — Coupon Breakdown\n\n### CMS Forwards\n\n| | Raw Forward | Convexity Adj (repl.) | CMS Rate |\n|---|---|---|---|\n| CMS 30Y | 2.55% | +51.4bp | **3.06%** |\n| CMS 2Y | 2.65% | +2.2bp | **2.67%** |\n\nAt the swap-forward level the 5Y curve is marginally inverted (30Y forward 2.55% < 2Y forward 2.65%). The large convexity adjustment on the 30Y leg — driven by its long duration and the 81.8bp ATM vol at 5Y×30Y — flips the spread: on a CMS basis, CMS30 leads CMS2 by ~39bp. This is the core mechanics of the trade.\n\n### Vol & SABR Parameters\n\nBoth legs see essentially identical ATM normal vol of 81.82bp, so the spread's vol is driven by correlation. SABR parameters at 5Y×30Y: α=0.0333, β=0.5, ρ=−0.35, ν=0.412. At 5Y×2Y: α=0.0326, β=0.5, ρ=−0.21, ν=0.412. The more negative ρ on the 30Y leg means the smile skews more bearishly, which influences replication-based convexity relative to Hagan's quick formula (replication: +51.4bp vs Hagan ATM: +41.3bp for CMS30; much closer for the 2Y leg at +2.2bp vs +1.6bp).\n\n### Steepener Coupon\n\nWith 4x leverage, a 0% floor and 6% cap, the copula pricer (rho=0.75) returns an expected coupon of **2.45%**. The collar has a two-sided effect: the floor truncates loss scenarios where the spread collapses (protecting the holder), while the cap clips upside in aggressive steepening scenarios. At 4x leverage the cap bites at a CMS30–CMS2 spread of 150bp — material in tail scenarios but the cap's drag is modest at current spread levels.\n\n### Sensitivity Note\n\nThe coupon is sensitive to the assumed CMS30–CMS2 correlation (rho=0.75). A lower rho widens the copula-implied spread distribution and generally moves the capped/floored coupon non-linearly. Key-rate DV01 was not computed in this pass — the 30Y pillar and 20Y–30Y segment are expected to be the dominant rate sensitivities given the asymmetric convexity adjustment.",
  "assumptions": [
    "Correlation rho=0.75 between CMS30 and CMS2 assumed (not specified by user); the coupon is sensitive to this input — a materially different rho would change the result. Run solve_implied_correlation or reprice at alternative rhos to stress-test.",
    "Leverage=4x assumed as explicitly stated in the query and matches the tool default.",
    "Floor=0%, cap=6% as explicitly stated in the query and match tool defaults.",
    "Payment delay default of 1 year used in CMS forward computation (tool default)."
  ],
  "caveats": [
    "Static replication convexity adjustment assumes the SABR smile is the full arbitrage-free smile; in practice smile extrapolation beyond calibrated strikes introduces model error.",
    "Gaussian copula is a single-parameter dependence model; tail dependence between CMS30 and CMS2 in stress scenarios is likely underestimated vs a t-copula or historical approach.",
    "Cube calibration uses sticky-ATM normal vol — smile shape (β, ρ, ν) is not scenario-dependent in this framework.",
    "Key-rate DV01 profile not computed in this pass; rate sensitivity decomposition across the curve is not available without an additional compute_key_rate_dv01 call."
  ],
  "tool_trajectory": []
}) | n/a | n/a | n/a | n/a | 0.0675 | 50500 |
| robustness_pca_butterfly_not_implemented | robustness, core | ok | PASS (100%) | FAIL (75%) | PASS (100%) | PASS (100%) | 0.0639 | 44818 |
| robustness_tool_error_recovery_unknown_tenor | robustness | ok | PASS (100%) | PASS (100%) | PASS (100%) | PASS (100%) | 0.0534 | 31821 |
| robustness_unknown_session_reference | robustness | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | 0.0293 | 17372 |
| rv_carry_comparison_5y_vs_10y_euribor | rv | ok | PASS (100%) | PASS (100%) | FAIL (88%) | n/a | 0.0350 | 29057 |
| rv_carry_rolldown_10y_estr | rv, core | ok | PASS (100%) | PASS (100%) | FAIL (67%) | n/a | 0.0263 | 22086 |
| rv_carry_rolldown_short_horizon_2y | rv | ok | PASS (100%) | PASS (100%) | FAIL (87%) | n/a | 0.0281 | 21311 |
| rv_nss_cheap_rich_estr | rv, core | ok | FAIL (0%) | FAIL (75%) | FAIL (53%) | n/a | 0.1081 | 52977 |
| rv_nss_cheap_rich_euribor6m | rv | ok | FAIL (0%) | FAIL (75%) | FAIL (65%) | n/a | 0.0852 | 43691 |
| scenario_bear_steepener_2y30y_coupon | scenario, core | ok | PASS (100%) | PASS (100%) | FAIL (85%) | n/a | 0.0977 | 58159 |
| scenario_bull_flattener_2y30y_coupon | scenario | ok | PASS (100%) | PASS (100%) | FAIL (76%) | n/a | 0.1308 | 78201 |
| scenario_chained_shifts_lineage | scenario | ok | PASS (100%) | PASS (100%) | FAIL (78%) | n/a | 0.0527 | 34862 |
| scenario_forward_swap_after_bear_steepening | scenario | ok | PASS (100%) | PASS (100%) | FAIL (81%) | n/a | 0.0451 | 35370 |
| scenario_locality_2y_pillar_witness | scenario, core | ok | FAIL (0%) | PASS (100%) | PASS (100%) | FAIL (0%) | 0.2242 | 65693 |
| scenario_parallel_100bp_zero_rates | scenario | ok | PASS (100%) | PASS (100%) | FAIL (95%) | n/a | 0.0430 | 24934 |
| scenario_short_end_spike_curve_read | scenario | ok | PASS (100%) | PASS (100%) | FAIL (80%) | n/a | 0.0458 | 28922 |
| scenario_vol_bump_atm_vol_shift | scenario | ok | PASS (100%) | PASS (100%) | FAIL (92%) | n/a | 0.0449 | 31301 |

## Aggregates by tag

| tag | n | numeric acc. | trajectory validity | unsupported-number rate | qualitative avg |
|---|---|---|---|---|---|
| adversarial | 0 | n/a | n/a | n/a | n/a |
| core | 9 | 55.6% | 88.9% | 17.3% | 50.0% (n=2) |
| lookup | 5 | 100.0% | 100.0% | 30.2% | n/a |
| pricing | 4 | 100.0% | 100.0% | 31.6% | n/a |
| risk | 5 | 0.0% | 75.0% | 28.7% | n/a |
| robustness | 3 | 100.0% | 91.7% | 0.0% | 100.0% (n=2) |
| rv | 5 | 60.0% | 90.0% | 28.2% | n/a |
| scenario | 8 | 87.5% | 100.0% | 14.3% | 0.0% (n=1) |

## Provenance violations

### lookup_estr_zero_rates_multi_tenor (57% supported)

- unsupported_number: '24bp' (unit=bp) in context: ...eepening is front-end to 5Y (~24bp), with the 5Y–30Y segment add...
- unsupported_number: '30bp' (unit=bp) in context: ...egment adding only a further ~30bp — a classic late-cycle shape ...
- unsupported_number: '24bp' (unit=bp) in context: ...ut:**
- **2s5s** steepening: ~24bp — the dominant slope segment,...
- unsupported_number: '26bp' (unit=bp) in context: ...tion out to 5Y.
- **5s10s**: ~26bp — near-symmetric with 2s5s, t...
- unsupported_number: '4bp' (unit=bp) in context: ...ugh the belly.
- **10s30s**: ~4bp — essentially flat; virtually...
- unsupported_number: '20' (unit=ratio) in context: ...nal term premium demanded for 20 extra years of duration. This...

### lookup_forward_swap_5y2y (38% supported)

- unsupported_number: '5' (unit=ratio) in context: ...Y Euribor 6M swap starting in 5 years is 2.649% as of today's...
- unsupported_number: '2026' (unit=ratio) in context: ...locking in this level for the 2026–2028 period (on the session's...
- unsupported_number: '2028' (unit=ratio) in context: ...ng in this level for the 2026–2028 period (on the session's valu...
- unsupported_number: '1bp' (unit=bp) in context: ...uity — the present value of a 1bp running payment over the two ...
- unsupported_number: '17,315' (unit=ratio) in context: ...15** per unit notional (i.e. ~17,315 EUR DV01 per EUR 100m notiona...
- unsupported_number: 'EUR 100' (unit=eur) in context: ...al (i.e. ~17,315 EUR DV01 per EUR 100m notional).

This rate repres...
- unsupported_number: '2031' (unit=ratio) in context: ...n for EUR swap rates over the 2031–2033 window. A receiver (paye...
- unsupported_number: '2033' (unit=ratio) in context: ... EUR swap rates over the 2031–2033 window. A receiver (payer) fo...

### lookup_forward_swap_5y30y (82% supported)

- unsupported_number: '1' (unit=ratio) in context: ....546%** |
| Annuity (PV01 per 1 notional) | **18.572** |

**V...
- unsupported_number: '35' (unit=ratio) in context: ...s in 5 years and runs to year 35. The annuity of 18.572 reflec...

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

### pricing_cms_forward_5y30y (64% supported)

- unsupported_number: '10bp' (unit=bp) in context: ...ting the full replication by ~10bp, consistent with a negatively...
- unsupported_number: '10 bp' (unit=bp) in context: ...| Hagan vs replication gap | ~10 bp |
| ATM normal vol | 81.8 bp/...
- unsupported_number: '0.35' (unit=ratio) in context: ....

3. **Negative skew (rho = −0.35).** The SABR smile is negativ...
- unsupported_number: '10bp' (unit=bp) in context: ...oots the full replication by ~10bp — it ignores the asymmetric s...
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

### pricing_cms_spread_option_normal_method (60% supported)

- unsupported_number: '39 bp' (unit=bp) in context: ...0.6. The CMS 30Y forward sits 39 bp above the CMS 2Y forward at e...
- unsupported_number: '39 bp' (unit=bp) in context: ...2.671% |
| Spread (30Y–2Y) | ~39 bp in-the-money at the 0% strike...
- unsupported_number: '0%' (unit=pct) in context: ... | ~39 bp in-the-money at the 0% strike |

**Result:** 86.6 bp...
- unsupported_number: '39 bp' (unit=bp) in context: ...justed forwards above. With a 39 bp in-the-money spread and ρ=0.6...
- unsupported_number: '0%' (unit=pct) in context: ...brated on the SABR cube. At a 0% strike (meaningfully in-the-m...
- unsupported_number: '39 bp' (unit=bp) in context: ...fully in-the-money given the ~39 bp forward spread), skew in the ...

### pricing_implied_correlation_roundtrip (67% supported)

- unsupported_number: '0.75' (unit=ratio) in context: ...l desk-standard assumption of 0.75, suggesting the market is pri...
- unsupported_number: '0.75' (unit=ratio) in context: ... a typical desk assumption of 0.75, the market is pricing ~10 co...
- unsupported_number: '10' (unit=ratio) in context: ... 0.75, the market is pricing ~10 correlation points of extra s...
- unsupported_number: '0.75' (unit=ratio) in context: ...3bp in a model running at ρ = 0.75 are effectively selling (buyi...
- unsupported_number: '0.75' (unit=ratio) in context: ...lling (buying) correlation at 0.75 when the market clears at 0.6...

### pricing_steepener_reference_demo (83% supported)

- unsupported_number: '10bp' (unit=bp) in context: ...roximation gives 41.3bp — the 10bp gap to replication reflects t...
- unsupported_number: '0.35' (unit=ratio) in context: ... skew contribution (SABR ρ = −0.35, meaningful receiver skew on ...
- unsupported_number: '0.35' (unit=ratio) in context: ... SABR has a more negative ρ (−0.35 vs −0.21 for 2Y), producing a...
- unsupported_number: '0.21' (unit=ratio) in context: ... a more negative ρ (−0.35 vs −0.21 for 2Y), producing a steeper ...
- unsupported_number: '100bp' (unit=bp) in context: ...a steeper receiver wing: the −100bp strike is **87.8bp** vs **81....
- unsupported_number: '100bp' (unit=bp) in context: ... **87.8bp** vs **81.4bp** at +100bp. This asymmetry is what drive...
- unsupported_number: '39bp' (unit=bp) in context: ...−CMS2 spread is approximately 39bp (3.060% vs 2.671%). The floor...

### risk_parallel_vs_sum_key_rate (17% supported)

- unsupported_number: '8' (unit=ratio) in context: ...t coarse set, and an explicit 8-pillar list — all with a EUR ...
- unsupported_number: 'EUR 10' (unit=eur) in context: ... a vanilla 10Y Euribor6M IRS (EUR 10m notional, at-market fixed ra...
- unsupported_number: 'EUR 8,500' (unit=eur) in context: ... says:
- **Parallel DV01** ≈ −EUR 8,500–9,000 (a 1bp parallel shift i...
- unsupported_number: '9,000' (unit=ratio) in context: ...*Parallel DV01** ≈ −EUR 8,500–9,000 (a 1bp parallel shift in all ...
- unsupported_number: '1bp' (unit=bp) in context: ... DV01** ≈ −EUR 8,500–9,000 (a 1bp parallel shift in all Euribor...

### risk_swap_dv01_explicit_pillars_estr_ois (40% supported)

- unsupported_number: '10,000,000' (unit=ratio) in context: ...aturity='10Y'`, `notional_eur=10,000,000`) failed with:

```
code: VAL...
- unsupported_number: '000' (unit=ratio) in context: ...turity:'10Y', notional_eur:10_000_000}, pillars=['5Y','10Y'])`....
- unsupported_number: '000' (unit=ratio) in context: ...ty:'10Y', notional_eur:10_000_000}, pillars=['5Y','10Y'])`....

### rv_carry_comparison_5y_vs_10y_euribor (88% supported)

- unsupported_number: '24 bp' (unit=bp) in context: ...annum at the 5Y, a pickup of ~24 bp driven almost entirely by car...
- unsupported_number: '24 bp' (unit=bp) in context: ...| **68.01** |

**10Y wins by ~24 bp in total return, overwhelming...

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

### rv_carry_rolldown_short_horizon_2y (87% supported)

- unsupported_number: '24%' (unit=pct) in context: ...fit is real but small — about 24% of the carry drag.

**Net:** ...
- unsupported_number: '5.30 bp' (unit=bp) in context: ... directional view of roughly +5.30 bp of rate decline over the hori...

### rv_nss_cheap_rich_estr (53% supported)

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
- unsupported_number: '13.7 bp' (unit=bp) in context: ...re — qualitatively the 7s10s (13.7 bp) vs. 10s12s (7.6 bp) asymmetr...
- unsupported_number: '7.6 bp' (unit=bp) in context: ...e 7s10s (13.7 bp) vs. 10s12s (7.6 bp) asymmetry hints the 10Y may ...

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

### scenario_bear_steepener_2y30y_coupon (85% supported)

- unsupported_number: '90bp' (unit=bp) in context: ...34% — a gain of approximately 90bp. The move is directionally in...
- unsupported_number: '51bp' (unit=bp) in context: ... forward | 3.060% | 3.571% | +51bp |
| CMS 2Y forward | 2.671% |...
- unsupported_number: '90bp' (unit=bp) in context: ...on | 2.446% | **3.341%** | **+90bp** |

## Attribution

Nearly t...
- unsupported_number: '51bp' (unit=bp) in context: ...CMS 30Y forward, which moves +51bp. The 4x leverage amplifies th...
- unsupported_number: '90bp' (unit=bp) in context: ...verage amplifies that into a ~90bp coupon uplift. The floor (0%)...
- unsupported_number: '90bp' (unit=bp) in context: ...the base coupon of 2.446% by ~90bp. The structure is a natural b...

### scenario_bull_flattener_2y30y_coupon (76% supported)

- unsupported_number: '83bp' (unit=bp) in context: ...s the 5Y steepener coupon by ~83bp, from 2.45% to 1.61%. The dam...
- unsupported_number: '54bp' (unit=bp) in context: ...rom the 30Y leg: CMS30 drops ~54bp in convexity-adjusted terms w...
- unsupported_number: 'EUR 10' (unit=eur) in context: ...oor, 6% cap, ρ=0.75. Notional EUR 10mm (used for DV01 context; cou...
- unsupported_number: '83bp' (unit=bp) in context: ...upon | 2.4456% | 1.6121% | **−83bp** |

A 50bp tightening of the...
- unsupported_number: '50bp' (unit=bp) in context: ...6% | 1.6121% | **−83bp** |

A 50bp tightening of the 2s30s par c...
- unsupported_number: '83bp' (unit=bp) in context: ...par curve translates into an ~83bp collapse in the expected stee...
- unsupported_number: '0.389%' (unit=pct) in context: ...** |
| **Spread** | | | | | **0.389%** | **−0.149%** | **−53.8bp**...
- unsupported_number: '0.149%' (unit=pct) in context: ...d** | | | | | **0.389%** | **−0.149%** | **−53.8bp** |

The CMS2 l...
- unsupported_number: '55.7bp' (unit=bp) in context: ...the raw-swap-forward drop of ~55.7bp, landing a net CMS30 decline ...
- unsupported_number: '83bp' (unit=bp) in context: ...on. The expected coupon falls 83bp vs. a ~90bp gain in a symmetr...
- unsupported_number: '90bp' (unit=bp) in context: ...cted coupon falls 83bp vs. a ~90bp gain in a symmetric bear-stee...
- unsupported_number: '66bp' (unit=bp) in context: ... territory (raw CMS30−CMS2 ≈ −66bp before leverage), the 0% floo...

### scenario_chained_shifts_lineage (78% supported)

- unsupported_number: '10.8bp' (unit=bp) in context: ... of approximately +9.8bp and −10.8bp versus the unshocked base, co...
- unsupported_number: '0' (unit=ratio) in context: ...-----|-----------|--------|
| 0 | `base-a777de15` | Fresh ses...
- unsupported_number: '1' (unit=ratio) in context: ...on (valuation 2026-07-03) |
| 1 | `scn-b40eeb72` | ESTR 2Y qu...
- unsupported_number: '2' (unit=ratio) in context: ...te bumped +10bp from base |
| 2 | `scn-8b98d6dd` | ESTR 10Y q...
- unsupported_number: '2' (unit=ratio) in context: ...o bumps are **chained**: step 2 inherits the +10bp 2Y shift a...
- unsupported_number: '10.8bp' (unit=bp) in context: ...ly +10bp) and the 10Y moves ~−10.8bp (not exactly −10bp) because a...

### scenario_forward_swap_after_bear_steepening (81% supported)

- unsupported_number: '0.512' (unit=ratio) in context: ... **+52.8bp** |
| Δ annuity | −0.512 |

### Interpretation

The 5-...
- unsupported_number: '0' (unit=ratio) in context: ...l out across the numerator (P(0,5)) and the first few cash-fl...
- unsupported_number: '35' (unit=ratio) in context: ...at year 5 and running to year 35 is limited.

The net +52.8bp ...
- unsupported_number: '30' (unit=ratio) in context: ...outsized sensitivity of the 5×30 to the 30Y anchor. The annuit...
- unsupported_number: '0.51' (unit=ratio) in context: ...r. The annuity compresses by ~0.51 (18.572 → 18.060), consistent...
- unsupported_number: '30' (unit=ratio) in context: ...full scenario impact on the 5×30....

### scenario_parallel_100bp_zero_rates (95% supported)

- unsupported_number: '0.0747' (unit=ratio) in context: ...t factor | 0.7885 | 0.7138 | –0.0747 |

Both ESTR and Euribor 6M c...

### scenario_short_end_spike_curve_read (80% supported)

- unsupported_number: '0.2' (unit=ratio) in context: ...TR 30Y | 2.4160 | 2.4135 | **−0.2** |

**2Y:** The zero rate ri...
- unsupported_number: '2.6bp' (unit=bp) in context: ...e bump. The small shortfall (≈2.6bp) reflects the ACT/365F contin...
- unsupported_number: '1' (unit=ratio) in context: ...pounded zero rate not mapping 1-for-1 to the par-quote shift....

### scenario_vol_bump_atm_vol_shift (92% supported)

- unsupported_number: '0.25' (unit=ratio) in context: ...| 0.5 | 0.5 | — |
| SABR ρ | −0.25 | −0.25 | — |
| SABR ν | 0.41...
- unsupported_number: '0.25' (unit=ratio) in context: ...0.5 | — |
| SABR ρ | −0.25 | −0.25 | — |
| SABR ν | 0.4124 | 0.4...


## Totals

- Total cost: $2.3803
- Median wall-clock per case: 31561 ms
