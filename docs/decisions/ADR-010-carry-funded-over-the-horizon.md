# ADR-010: Carry is financed over the holding period

## Status

Accepted (2026-12-25). Eval run on the 4 carry cases: `deskagent/prompts/CHANGELOG.md`.

## Context

`compute_carry_rolldown` financed every position at the shortest pillar of its curve: the 1W quote
for ESTR, whatever the horizon. The demo curve is almost flat at the front, so it did not show.
On real curves of 2026-12-22 (1W 2.45%, 1Y 2.92%), a 7Y point held for 6 months showed a
break-even of +5.4bp. Financed at the 6M rate it is +2.1bp: the rest was the rate rise the curve
already prices, counted as profit.

## Decision

Finance at the same curve's zero rate at the horizon, and return it as `funding_rate_pct`. The
break-even is then the forward yield minus today's yield for the aged point, the usual desk
definition, and needs no view on the overnight rate.

## Consequences

- ESTR carry figures change; the two ESTR ground truths were rebuilt. Euribor figures do not up
  to 6M, where that curve is flat.
- Public ESTR curves have no quote between 1W and 1Y: the funding rate in between is
  interpolated, and only as good as the 1Y quote.
