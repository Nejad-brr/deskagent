# ADR-009: The desk app asks the agent through one function, on its own market

## Status

Accepted (2026-12-25). Tested offline only; no eval case covers this path.

## Context

The desk app lives in the `eurates` repository and must keep working without an agent or an
API key. The agent lives here and already depends on `eurates`. A user who corrects a quote or
types vols in the app expects the assistant to price on those, not on the demo market.

## Decision

1. **`deskagent/assistant.py` is the whole contract**: `ask(question, quotes, limits, trace_dir)`
   returns an `Answer` (run result, tool calls, duration). The app imports it only if installed,
   so `eurates` gains no dependency.
2. **The app's market becomes a session** (`user_market.py`, `source="user"`). `limits`, the known
   weaknesses of its data, become `data_warnings`, so `price_trade` repeats them. Tool inputs
   are unchanged. The model gets the session id, valuation date and limits in the user message.
3. **Same prompt, model and budget as `deskagent ask`.** One question per run, no memory.
4. **The key is only read from the environment.** The app has no field for it. Traces stay in the
   app's gitignored `data/private/`.

## Consequences

- The model can still call `create_market_session` and leave the app's market. The app lists
  every call, so this is visible, but nothing prevents it.
- Evals run on the synthetic market only: answers on other markets are not measured.
