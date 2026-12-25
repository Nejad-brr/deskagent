# ADR-008: Whole-trade tools, and an optional public market source

## Status

Accepted (2026-12-24). `system_v5`, the current prompt, has been run on every case,
the holdout set once (`deskagent/prompts/CHANGELOG.md`).

## Context

`eurates` 0.4.0 prices whole trades (`eurates.products`): swap, swaption, CMS swap, CMS
steepener, with their risk and scenarios. The 14 tools of v1 stop at one coupon. On a desk
"the 5Y CMS steepener" is a 5-year trade; the agent answered with the expected level of one
coupon fixing in 5 years, a correct number for a question nobody on a desk asks that way.

`eurates` can also build real EUR curves from free public data. BLUEPRINT.md §1.4 lists live
market data as a non-goal that needs an ADR to change.

## Decision

1. **Three new tools**: `price_trade`, `compute_trade_risk`, `run_trade_scenario`. Inputs are
   flat (ADR-004). `price_trade` returns a `trade_id`; the other two take it instead of the
   terms, so the model cannot mistype them on the second call. Trades hold terms only and can
   be valued on any session with the same valuation date.
2. **`create_market_session(source="public")`**, on explicit request only. The default stays
   synthetic, and evals never use anything else, so runs stay reproducible. A failed download
   is an error, never a silent switch to synthetic levels. Downloads are cached in
   `data/private/`, gitignored.
3. **Input quality travels with the numbers**: sessions carry `data_warnings`, prices carry
   `warnings`. No free source quotes EUR vols, so public sessions use the synthetic vol grid
   and every option or CMS price says so.
4. **"5Y steepener" means a 5-year trade** (`system_v3`). The single-coupon tools are
   unchanged and used when the question is about one coupon.
5. **Eval cases**: 10 queries reworded to say "coupon fixing in 5Y", ground truth unchanged;
   6 `trade` cases added; 2 holdout cases retired because their premise became false (they
   are kept in `evals/cases/retired/`) and replaced by 2 new ones.

## Alternatives rejected

- **Replacing the single-coupon tools.** They answer decomposition and spread-option
  questions the trade tools do not.
- **Passing the trade terms to every tool.** Three copies of a 20-field schema in the cached
  prefix, and one more chance per call to change a term by accident.
- **Public data by default.** Not reproducible, and it would present synthetic vols on real
  curves as today's prices.

## Consequences

- 17 tools; the tool schemas grow from about 14,600 to 20,700 characters. They are cached,
  so this is mostly a one-off cost per run. Budgets are unchanged.
- Scores are not comparable with scorecards before `system_v3`: other prompt, other queries,
  other engine.
- `include_ladder=true` takes about 40 s on a 10Y steepener.
