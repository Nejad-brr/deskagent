# Eval report — regrade of 20260709T153247Z

Model: `claude-sonnet-4-6` · Cases: 10

## Per-case results

| case | tags | status | numeric | trajectory | provenance | refusal | qualitative | cost ($) | duration (ms) |
|---|---|---|---|---|---|---|---|---|---|
| lookup_estr_zero_rates_multi_tenor | lookup, core | ok | PASS (100%) | PASS (100%) | PASS (100%) | n/a | n/a | 0.0583 | 21265 |
| lookup_euribor6m_zero_rate_10y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (83%) | n/a | n/a | 0.0208 | 12868 |
| lookup_forward_swap_5y2y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (80%) | n/a | n/a | 0.0248 | 20786 |
| lookup_forward_swap_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (86%) | n/a | n/a | 0.0226 | 18159 |
| lookup_smile_atm_vol_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (25%) | n/a | n/a | 0.0214 | 15927 |
| pricing_cms_forward_5y30y | pricing | ok | PASS (100%) | PASS (100%) | FAIL (91%) | n/a | n/a | 0.0487 | 39620 |
| pricing_cms_spread_option_normal_method | pricing | ok | PASS (100%) | PASS (100%) | FAIL (86%) | n/a | n/a | 0.0333 | 29373 |
| pricing_implied_correlation_roundtrip | pricing | ok | PASS (100%) | PASS (100%) | FAIL (75%) | n/a | n/a | 0.0286 | 24066 |
| pricing_steepener_coupon_decomposition_witness | pricing | ok | FAIL (50%) | PASS (100%) | FAIL (86%) | n/a | n/a | 0.0874 | 74284 |
| pricing_steepener_reference_demo | pricing, core | ok | PASS (100%) | PASS (100%) | FAIL (93%) | n/a | n/a | 0.1328 | 89467 |

## Aggregates by tag

| tag | n | numeric acc. | trajectory validity | unsupported-number rate | refusal pass rate | qualitative avg |
|---|---|---|---|---|---|---|
| core | 2 | 100.0% | 100.0% | 3.4% | n/a | n/a |
| lookup | 5 | 100.0% | 100.0% | 25.2% | n/a | n/a |
| pricing | 5 | 90.0% | 100.0% | 13.8% | n/a | n/a |

## Provenance violations

### lookup_euribor6m_zero_rate_10y (83% supported)

- unsupported_number: '22' (unit=ratio) in context: ...tor of 0.7821 implies roughly 22 points of discounting over th...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 2 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_forward_swap_5y2y (80% supported)

- unsupported_number: '5' (unit=ratio) in context: ...ating vs annual fixed) with a 5-year forward start, struck at...
- unsupported_number: '5' (unit=ratio) in context: ...t-to-medium rates will sit in 5 years; it is not a forecast b...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 2 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_forward_swap_5y30y (86% supported)

- unsupported_number: '18.6' (unit=ratio) in context: ...t gives an annuity just under 18.6, consistent with the long dur...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 2 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### lookup_smile_atm_vol_5y30y (25% supported)

- unsupported_number: '300bp' (unit=bp) in context: ...hifted-SABR vol cube (shift = 300bp, β = 0.5).

The 5Y×30Y node i...
- unsupported_number: '0.5' (unit=ratio) in context: ... vol cube (shift = 300bp, β = 0.5).

The 5Y×30Y node is a direc...
- unsupported_number: '0.0333' (unit=ratio) in context: ...| **81.8 bp** |
| α (level) | 0.0333 |
| β (backbone) | 0.50 |
| ρ...
- unsupported_number: '0.50' (unit=ratio) in context: ...) | 0.0333 |
| β (backbone) | 0.50 |
| ρ (skew) | −0.350 |
| ν (...
- unsupported_number: '0.350' (unit=ratio) in context: ...kbone) | 0.50 |
| ρ (skew) | −0.350 |
| ν (vol-of-vol) | 0.412 |
...
- unsupported_number: '0.412' (unit=ratio) in context: ...| −0.350 |
| ν (vol-of-vol) | 0.412 |
| Shift | 300 bp |

The neg...
- unsupported_number: '300 bp' (unit=bp) in context: ...l-of-vol) | 0.412 |
| Shift | 300 bp |

The negative ρ (−0.35) ind...
- unsupported_number: '0.35' (unit=ratio) in context: ... | 300 bp |

The negative ρ (−0.35) indicates a standard receive...
- unsupported_number: '300bp' (unit=bp) in context: ... level, OTM payers below. The 300bp shift accommodates potential ...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 1 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_cms_forward_5y30y (91% supported)

- unsupported_number: '0.35' (unit=ratio) in context: ...aptured by shifted-SABR (ρ = −0.35, ν = 0.41, β = 0.5). The nega...
- unsupported_number: '1' (unit=ratio) in context: ...0% CMS rate above assumes a **1-year payment delay** from the...
- matched_derived_delta: 3 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 11 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_cms_spread_option_normal_method (86% supported)

- unsupported_number: '0%' (unit=pct) in context: ...-|
| Expiry | 5Y |
| Strike | 0% |
| Method | Bivariate-normal...
- unsupported_number: '1' (unit=ratio) in context: ...tive spread vol); ρ closer to 1 would suppress it. This sensi...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 5 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_implied_correlation_roundtrip (75% supported)

- unsupported_number: '0.75' (unit=ratio) in context: ...ypical desk assumption of ρ = 0.75, suggesting the market is pri...
- unsupported_number: '0.75' (unit=ratio) in context: ...vs. a typical desk default of 0.75, the market is effectively pr...
- unsupported_number: '0.75' (unit=ratio) in context: .... A move from ρ = 0.65 to ρ = 0.75 would require a market premiu...
- unsupported_number: '0.75' (unit=ratio) in context: ...ally above 93.3bp to re-imply 0.75 — this gap is the "correlatio...
- matched_derived_delta: 0 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 2 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_steepener_coupon_decomposition_witness (86% supported)

- unsupported_number: '10%' (unit=pct) in context: ...**Linear (unconstrained)** | −10% (inert) | 100% (inert) | **1....
- unsupported_number: '100%' (unit=pct) in context: ...nstrained)** | −10% (inert) | 100% (inert) | **1.877%** |
| **+ ...
- unsupported_number: '100%' (unit=pct) in context: ...* |
| **+ Floor only** | 0% | 100% (inert) | **3.314%** |
| **+ ...
- unsupported_number: '10%' (unit=pct) in context: ....314%** |
| **+ Cap only** | −10% (inert) | 6% | **1.008%** |
|...
- unsupported_number: '10%' (unit=pct) in context: ... unconstrained coupon (floor=−10%, cap=100%) approximates but i...
- unsupported_number: '100%' (unit=pct) in context: ...ained coupon (floor=−10%, cap=100%) approximates but is not exac...
- unsupported_number: '10%' (unit=pct) in context: ...pula — the residual floor at −10% and residual cap at 100% are ...
- unsupported_number: '100%' (unit=pct) in context: ...r at −10% and residual cap at 100% are effectively inert for rea...
- matched_derived_delta: 2 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 12 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)

### pricing_steepener_reference_demo (93% supported)

- unsupported_number: '0.35' (unit=ratio) in context: ...kew on the 30Y leg (SABR rho=−0.35 vs −0.21 on the 2Y).

## Stee...
- unsupported_number: '0.21' (unit=ratio) in context: ...e 30Y leg (SABR rho=−0.35 vs −0.21 on the 2Y).

## Steepener Cou...
- matched_derived_delta: 6 number(s) supported via D1.1's derived-delta rule (difference of two key_numbers)
- trace check: all 14 key_numbers claim(s) traceable to a tool_call result (or exempt via the assumption sentinel)


## Totals

- Total cost: $0.4787
- Median wall-clock per case: 22666 ms
