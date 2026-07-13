# ADR-001: Single agent loop, not multi-agent orchestration

## Status

Accepted (Ticket T16; originally scoped as BLUEPRINT.md's Ticket T12).

## Context

`BLUEPRINT.md` §3.2 draws the line up front: a desk query is **deep, not wide** — a
handful of sequential tool calls where each step conditions the next (you need the CMS
forwards before you can price the spread option), not a set of independent subtasks that
could run in parallel. Multi-agent architectures (planner + sub-agents, or a fan-out of
parallel workers) earn their cost when the opposite is true: broad, independent research
that can be split and reconciled afterward.

Before committing to one agent, one loop, the concrete question was: does any real case
in this system's portfolio actually decompose into independent parallel subtasks, or is
every case a single dependency chain a lone loop can walk end to end?

## Options considered

1. **Single agent, single loop (chosen).** One `core/loop.py` conversation, one set of
   cached tool schemas, one budget. The model plans and executes the whole tool sequence
   itself, turn by turn.
2. **Planner + parallel sub-agents.** A top-level planner decomposes the query into
   independent sub-tasks (e.g. "get CMS 30Y forward" / "get CMS 2Y forward" run by two
   separate sub-agents), then a synthesis step reconciles their outputs into one note.
3. **Planner + sequential sub-agents** (one sub-agent per pricing stage, handed off in
   turn). Rejected alongside option 2 for the same reason below, plus it adds hand-off
   overhead without even claiming a parallelism benefit.

Options 2 and 3 were rejected: they add context-handoff loss (each sub-agent re-derives
context the single loop already has in one place), 2-4x cost (separate system-prompt +
tool-schema contexts per sub-agent, none of it prompt-cache-shared the way one loop's
turns are), and harder eval attribution (a wrong number could originate in the planner,
a sub-agent, or the synthesis step) — for a gain that only materializes if subtasks are
actually independent, which the evidence below says they aren't.

## Decision

**Option 1: one agent, one loop, strong tools.** `core/loop.py` runs a single
conversation per query; there is no planner/sub-agent split anywhere in this repo.

Concrete evidence this is the right shape, not just the cheap one: the committed trace
`evals/runs/20260709T151356Z/pricing_steepener_reference_demo.jsonl` (the
`pricing_steepener_reference_demo` case, cited from
`evals/scorecards/2026-07-09_v1_vs_v2_sonnet.md`) shows **8 sequential tool calls** for
one query ("Price the 5Y CMS 30Y-2Y steepener, rho 0.75"):

```
create_market_session
  → get_forward_swap_rate (30Y) → get_forward_swap_rate (2Y)
  → get_smile (30Y) → get_smile (2Y)
  → compute_cms_forward (30Y) → compute_cms_forward (2Y)
  → price_steepener_coupon
```

Every call after the first depends on `create_market_session`'s `session_id`; more to
the point, `price_steepener_coupon`'s result
(`cms30_pct: 3.0597203700595275, cms2_pct: 2.6707423308185216`) is the exact
`cms_rate_pct` this same trace's two `compute_cms_forward` calls already produced — the
model has to have those two numbers in hand (from calls made earlier in the same
conversation) before it can even frame the final pricing call correctly, precisely the
"you need the CMS forwards before pricing the spread option" example BLUEPRINT.md §3.2
gives. Nothing in this sequence is an independent subtask a second worker could have
computed in parallel without also duplicating the shared market session and every prior
result — there is no fan-out point.

## Consequences

- One system prompt, one tool-schema set, one prompt-cache lineage per query — no
  synthesis step, no cross-agent context loss, no ambiguity about which agent's turn
  produced a given number (the eval harness's provenance grader, ADR-003, attributes
  every number to one `tool_trajectory`).
- A ceiling this buys into: if a future case genuinely needs breadth (independent
  research across unrelated instruments, not a pricing dependency chain), a single loop
  has no parallelism to offer it, and every tool call still executes serially inside one
  conversation's turn-taking.
- Revisit trigger (unchanged from BLUEPRINT.md §3.2): if eval failures start showing a
  **planning-depth limit** — cases where the loop's `max_iterations` budget
  (`core/budget.py`) is routinely exhausted by legitimately-needed sequential depth
  rather than retries — that is the signal to re-open this decision, not a general
  preference for agent-framework fashion.
