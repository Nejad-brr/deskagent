# Retired cases

Kept for the record; the loader only reads `evals/cases/*.yaml`, so these never run.

Both were holdout cases, retired by a human decision (2026-12-24, ADR-008), not because of
their scores: the system they describe no longer exists.

- `holdout_vanilla_swaption_not_supported`: required the agent to say it cannot price a
  vanilla swaption. `price_trade` now does. Replaced by
  `holdout_callable_steepener_not_supported`, which tests the same behaviour on a product
  that is still unsupported.
- `holdout_swap_vs_steepener_comparison`: "our usual 5y CMS steepener" meant one coupon
  fixing in 5 years. It now means a 5-year trade, so its expected figures are wrong. Replaced
  by `holdout_swap_vs_steepener_trades`.
