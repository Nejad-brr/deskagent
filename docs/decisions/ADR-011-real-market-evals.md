# ADR-011: Evaluate on one real market day, without publishing it

## Status

Accepted (2026-12-25). First run of the `public` cases: `deskagent/prompts/CHANGELOG.md`. The
holdout set has not been run since.

## Context

Every case ran on the synthetic market. The first question asked on real curves found a wrong
funding rate that the flat synthetic front end had hidden (ADR-010). Real data also has limits
the agent must report: synthetic vols, indicative levels, holes in the quotes.

The free sources do not clearly allow republishing: Euribor needs an EMMI licence for commercial
use, and DTCC publishes trades without stating reuse terms. This repository is public.

## Decision

1. Seven `public` cases and one holdout case use the market of 2026-12-22.
2. Rates, and prices computed from them, stay in gitignored `data/private/`. The repository holds
   the date and a SHA-256 of the quotes (`evals/fixtures/public_day.py`).
   `python -m evals.fixtures.build --public` downloads the day, refuses any other quotes, and
   writes the expected values. In particular it refuses a day without its ESTR fixing: the ECB
   portal stalls at random, and the curve is then built differently.
3. A run that selects these cases without the local values stops before any API call.
4. An ESTR curve quoted at 1W then from 1Y carries a warning that rates in between, carry funding
   included, are interpolated. The agent could not report it before: nothing told it.
5. The limits a note must state are checked by regex on its caveats, thesis and analysis
   (`must_disclose`): the rubric grader is not shown the caveats.
6. The two holdout cases that had inspired tools are retired and replaced.

## Consequences

- CI does not run these cases, and a new machine needs network access once. If a source withdraws
  or corrects the day, they can only run where it is already cached.
- Traces of these runs contain real levels: do not commit them, and quote no level in a scorecard.
- One day, chosen because it was already loaded, is a check of behaviour, not a sample of markets.
