# Retired cases

Kept for the record; the loader only reads `evals/cases/*.yaml`, so these never run.

The first two were holdout cases, retired by a human decision (2026-12-24, ADR-008), not because of
their scores: the system they describe no longer exists.

- `holdout_vanilla_swaption_not_supported`: required the agent to say it cannot price a
  vanilla swaption. `price_trade` now does. Replaced by
  `holdout_callable_steepener_not_supported`, which tests the same behaviour on a product
  that is still unsupported.
- `holdout_swap_vs_steepener_comparison`: "our usual 5y CMS steepener" meant one coupon
  fixing in 5 years. It now means a 5-year trade, so its expected figures are wrong. Replaced
  by `holdout_swap_vs_steepener_trades`.

Two more were retired on 2026-12-25 with the user's agreement (ADR-011). Their single
measurement (`20261225T105246Z`) stands; what it showed led to new tool outputs, so they no
longer check those tools independently.

- `holdout_cms_spread_method_choice`: led to `price_cms_spread_option(method="both")`. Replaced by
  `holdout_receiver_swaption_vol_drop`.
- `holdout_carry_vs_cheap_rich_euribor10y`: led to the carry break-even. Replaced by
  `holdout_public_forward_swaps`.
