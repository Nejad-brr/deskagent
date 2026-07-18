# ADR-006: rubric grader defaults to the standard (synchronous) API, not the Message Batches API

## Status

Accepted (Ticket T23).

## Context

Ticket T10b built `evals/graders/rubric.py`'s `RubricBatchClient` around the Anthropic
Message Batches API: BLUEPRINT.md §3.4 point 4 asks for eval runs to use the Batches API,
and rubric grading — one system prompt, one user message, one text response, no tool use —
is exactly the single-turn shape that API is designed for. It looked like a clean fit and
shipped that way.

Ticket T22 investigated why `evals/runs/20260715T133130Z` (`--mode batch`, 41 cases) showed
`qualitative` at 0.0% on every case that had scored 100% two runs earlier. Root cause: the
run's rubric batch took 905.9s to reach `processing_status="ended"` — 5.9 seconds past
`RubricBatchClient.score_batch`'s hardcoded `timeout_s=900.0` — and the pre-T22 code
collapsed a timed-out batch to `score=0` for every case in it, indistinguishable from a real
"fails the rubric" verdict. T22 fixed that specific bug (an explicit `error=...` +
`score=None` state, never a silent 0) and made the timeout configurable with a more generous
default (3600s).

That fix was necessary but not sufficient, and the gap surfaced immediately on the very next
step (re-grading `20260715T133130Z` for real scores):

- A `--regrade --regrade-rubric` run against that same run directory, given 1800s, still
  timed out on every one of its 6 qualitative cases.
- A dedicated probe — one trivial one-token request (`"Say OK."`) submitted as its own
  Message Batch, polled independently of any eval run — stayed `processing_status="in_progress"`
  for over two minutes with `request_counts.processing=1, succeeded=0`, then took **7 hours
  27 minutes** end to end (`created_at` 17:16:40 → `ended_at` 00:43:54) to reach `"ended"`.

This is not a sizing bug fixable by picking a bigger number. The Message Batches API is
asynchronous by design and carries no latency SLA — Anthropic's own docs describe typical
turnaround, not a bound, and this ticket's own probe demonstrates a **7.5-hour** wait for a
single token-trivial request with nothing unusual about it. Any fixed client-side timeout in
the range of seconds, minutes, or even several hours can be exceeded by ordinary queueing,
not just as a rare edge case. A grader an interactive `eval` run waits on cannot be built on
top of a transport with this shape and still reliably produce a result inside a human's
working session.

## Decision

`RubricBatchClient` now supports two transports for the same single-turn rubric-grading
call, selected by `transport: Literal["standard", "batch"]`:

- **`"standard"` (new default, `DEFAULT_RUBRIC_TRANSPORT`)**: one ordinary
  `messages.create` call per case, the same request shape `deskagent ask` uses minus tool
  use. Calls for multiple qualitative cases in one run are parallelized with a bounded
  `ThreadPoolExecutor` (`workers`, default `DEFAULT_RUBRIC_WORKERS = 4` — same rate-limit
  rationale as `evals/run.py`'s `execute_case_batch`), and each request's failure is caught
  independently: one case's API error becomes that case's own `(None, "grader error: ...")`
  and never affects any other case's grade (Ticket T22's error contract, extended to this
  transport). No polling, no unbounded wait — a Haiku call over the standard API returns in
  seconds.
- **`"batch"` (opt-in, `evals/run.py`'s `--rubric-transport batch`)**: the original Ticket
  T10b design, submitting every qualitative case in the run as one Message Batch and polling
  `poll_interval_s`/`timeout_s` (still configurable, still defaulting generously per T22) to
  completion. Kept, not deleted — the Batches API offers a real cost discount, which is the
  right trade for a use case where nothing is waiting on the result synchronously (e.g. a
  nightly/CI sweep). It remains fully tested and available, just not the default.

Both transports share the same `RubricRequest`/`parse_score`/`build_grader_result`/
`GraderResult` contract; only the mechanics of making the single-turn call differ, so
`grade_rubric_batch` and every caller above it (`evals/run.py`'s `run_cases`/`regrade_dir`)
are transport-agnostic and needed no changes beyond threading the new parameter through.

`evals/run.py`'s CLI gained `--rubric-transport {standard,batch}` (applies to both a live
run and `--regrade --regrade-rubric`) alongside the existing `--rubric-timeout-s` (now
documented as batch-transport-only; the standard transport ignores it).

## Options considered

1. **Standard API by default, batch as an opt-in (chosen).** Matches the actual usage
   pattern — a human runs `python -m evals.run` and waits for a scorecard — with a transport
   whose latency is proportional to one Haiku call, not to an unbounded queue. Preserves the
   Batches API path for whoever explicitly wants its cost profile and can tolerate the
   latency.
2. **Keep batch as the only transport, just make the timeout large enough (e.g. 24h,
   matching the API's own batch expiry).** Rejected: this "fixes" the symptom (a run
   eventually gets real scores) while making an interactive eval command block for up to a
   day, which is not a workable default for a tool a human runs and waits on. Sizing the
   timeout is the wrong axis to fix on for this transport.
3. **Drop the Batches API entirely.** Rejected: it has a genuine cost advantage for a
   non-interactive use case (nightly/CI runs, no one waiting synchronously), and BLUEPRINT.md
   §3.4 point 4 explicitly asked for it; removing it outright throws away a real option
   instead of just fixing which one is the default.
4. **Poll with a short timeout and treat a timeout as "fall back to standard API for the
   still-pending cases."** Rejected as unnecessary complexity: since the standard transport
   alone already returns in seconds, there is no case where starting with `"batch"` and
   falling back helps — it only adds a second code path and a race to reason about, for no
   benefit over simply defaulting to `"standard"`.

## Evidence

- `evals/runs/20260715T133130Z`: rubric batch took 905.9s (900s default timeout, T22's bug).
- Same run, re-graded via `--regrade --regrade-rubric` with a 1800s timeout (T22's fix,
  generous but still batch transport): still timed out on all 6 qualitative cases.
- Dedicated probe (one-request batch, independent of any eval run): `created_at`
  2026-07-17T17:16:40Z, `ended_at` 2026-07-18T00:43:54Z — **7h27m** for a single
  `"Say OK."` request, with `request_counts.processing=1` for over two minutes at the start
  of that window. This is the evidence that ruled out "just raise the timeout further" as a
  fix and motivated the transport change instead.
- Post-fix: `tests/test_rubric_grader.py`'s standard-transport tests exercise the new
  default path (success, per-request failure isolation, multi-case scoring) against a fake
  `messages.create`, with no polling/sleep involved — these run in milliseconds, unlike the
  batch-transport timeout tests which still need short real sleeps to exercise
  `_poll_until_done`.

## Limitations

- The standard transport's per-case parallelism (`workers`, default 4) means a run with many
  qualitative cases makes that many concurrent Haiku calls rather than one batch submission
  — slightly more total API round-trips, and it forgoes the Batches API's cost discount.
  This is the intended trade (latency over cost) for the default; `--rubric-transport batch`
  is there for whoever wants the other side of that trade.
- `workers` is not currently exposed via the CLI (only `transport`/`timeout_s` are) — if a
  future run has enough qualitative cases that rate limits become a concern, threading a
  `--rubric-workers` option through is a small follow-up, not implemented here since no
  run has needed it yet.
