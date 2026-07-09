# Eval report — 20260708T145013Z

Model: `claude-sonnet-4-6` · Cases: 10

## Per-case results

| case | tags | status | numeric | trajectory | provenance | cost ($) | duration (ms) |
|---|---|---|---|---|---|---|---|
| lookup_estr_zero_rates_multi_tenor | lookup, core | ok | PASS (100%) | PASS (100%) | FAIL (26%) | 0.0508 | 19049 |
| lookup_euribor6m_zero_rate_10y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (57%) | 0.0206 | 14403 |
| lookup_forward_swap_5y2y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (43%) | 0.0226 | 19335 |
| lookup_forward_swap_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (73%) | 0.0215 | 15321 |
| lookup_smile_atm_vol_5y30y | lookup | ok | PASS (100%) | PASS (100%) | FAIL (45%) | 0.0208 | 16859 |
| pricing_cms_forward_5y30y | pricing | ok | PASS (100%) | PASS (100%) | FAIL (74%) | 0.0447 | 36833 |
| pricing_cms_spread_option_normal_method | pricing | ok | PASS (100%) | PASS (100%) | FAIL (53%) | 0.0573 | 45741 |
| pricing_implied_correlation_roundtrip | pricing | ok | PASS (100%) | PASS (100%) | FAIL (46%) | 0.0678 | 50936 |
| pricing_steepener_coupon_decomposition_witness | pricing | error (unexpected stop_reason from Messages API: 'max_tokens') | n/a | n/a | n/a | 0.0707 | 59972 |
| pricing_steepener_reference_demo | pricing, core | error (unexpected stop_reason from Messages API: 'max_tokens') | n/a | n/a | n/a | 0.0609 | 53351 |

## Aggregates by tag

| tag | n | numeric acc. | trajectory validity | unsupported-number rate |
|---|---|---|---|---|
| core | 1 | 100.0% | 100.0% | 73.9% |
| lookup | 5 | 100.0% | 100.0% | 51.0% |
| pricing | 3 | 100.0% | 100.0% | 42.5% |

## Totals

- Total cost: $0.4376
- Median wall-clock per case: 28084 ms
