# ADR-005: D1.2 — verify `key_numbers` claims against the run's own trace

## Status

Accepted (Ticket T13).

## Context

An external audit of `evals/graders/provenance.py` found that D1 (every prose number
must restate a `note.key_numbers` value) and D1.1 (a prose number may also restate the
difference of two `key_numbers` values) share a gap: neither ever checks whether the
`key_numbers` entries themselves are real. `classify_numbers` only asks "does this prose
number equal some `key_numbers` value" and "is that entry's `source_tool_call` the literal
sentinel `"assumption"`" — it never confirms `source_tool_call` names a tool actually
dispatched in the run, or that the tool's result actually produced that value.

Demonstrated exploit: a `DeskNote` with one `key_numbers` entry carrying a fully invented
`value` and a plausible, real-looking tool name in `source_tool_call` (e.g.
`"compute_cms_forward"`, a real tool this system exposes, just never called with that
result) restates itself trivially in prose and passes `grade_provenance` at 100%. The gap
composes with D1.1: a prose number stated as the *difference* of two such fabricated
`key_numbers` entries also passes, as `matched_derived_delta`, because D1.1 only checks
that the delta is internally consistent with the note's own (possibly fabricated)
`key_numbers`, never that the two terms are themselves real.

Aggravating factor: `evals/graders/provenance.py`'s `Classification` docstring, at the
`"matched_key_number"` entry, claimed this classification meant the claim had "a real
source_tool_call" — that was false; it only ever checked the sentinel string. The comment
has been corrected (see the file, "CORRECTION (Ticket T13)") to say what the code actually
does and to point at this ADR's fix.

The data needed to close this gap already existed: `Tracer.tool_call` (T8) persists every
dispatched tool's `result_summary` to the run's JSONL trace, and `run_end.note` (T9c)
persists the final `DeskNote` — a trace file alone is enough to check one against the
other, with no new instrumentation and no API call.

## Decision

Added a new rule, **D1.2**: every `note.key_numbers` claim whose `source_tool_call` is not
the `"assumption"` sentinel must have a `value` that appears, within the existing rounding
tolerance (and pct/bp conversion, same table D1/D1.1 already use), among the numeric leaves
of *some* `tool_call` event's `result_summary` in the run's own trace file. A claim that
fails this is `fabricated_claim` — a distinct, more severe category than D1's
`unsupported_number`, because it corrupts `key_numbers` itself, the one thing every other
check in this module treats as ground truth.

Implementation (`evals/graders/provenance.py`):
- `load_trace_tool_call_numbers(trace_path)`: reads the JSONL trace directly (no `Tracer`
  import needed — the same pattern `evals/run.py`'s `_last_run_end_event`/`_tool_call_names`
  already use) and recursively flattens every `tool_call` event's `result_summary` dict/list
  into a flat list of floats. Scoped to `result_summary` only, not `args` — an argument is a
  request the model made, not a number a tool produced.
- `_claim_matches_trace(value, unit, trace_numbers)`: checks `value` against that flat list
  with the same tolerance table (`_ROUNDING_TOLERANCE_ABS`) and pct/bp equivalence
  (`_pct_bp_equivalent`) D1/D1.1 already use. `trace_numbers` are untagged plain floats (a
  tool result field name like `ca_replication_bp` encodes its unit in the name, not in a form
  this function reads back out), so matching is value-only, not per-field-name.
- `find_fabricated_claims(note, trace_numbers)`: every non-assumption `key_numbers` claim
  that fails the above.
- `grade_provenance(case, note, trace_path=None)`: gained an optional `trace_path` parameter.
  When given, D1.2 runs and a case with ≥1 `fabricated_claim` **fails the grader**,
  independent of D1/D1.1's own score (the two are reported as separate detail categories,
  never folded into one number). `trace_path=None` (the default) skips D1.2 entirely, so
  every pre-T13 caller and any hand-built unit test exercising D1/D1.1 alone is unaffected.
- `evals/run.py`'s `grade_case` gained the same optional `trace_path` parameter, threaded
  from both real call sites (`run_cases`, `regrade_dir` — both already have the case's trace
  path on hand) into `grade_provenance`. `--provenance-debug` (`format_debug_dump`) gained
  the same parameter and now prints a D1.2 section alongside its existing per-number dump.

## Options considered

1. **Value-membership against the trace's numeric leaves (chosen).** Simple, needs no
   change to `Tracer`, `NumberedClaim`, or the DeskNote schema, and directly closes the
   demonstrated exploit (a value that was never returned by *anything* the run actually
   called).
2. **Verify `source_tool_call` against a real, dispatched tool_call id.** Would require
   `Tracer` to assign and expose a stable per-call id, and the system prompt / DeskNote
   schema to have the model echo that id verbatim in `source_tool_call` — today
   `source_tool_call` is free text the model writes (real examples in this repo's own
   committed runs include `"get_zero_rates"`, `"get_zero_rates (base-48dddf00)"`, and
   `"derived: price_steepener_coupon (floor=0%, cap=6%) minus price_steepener_coupon
   (floor=-99%, cap=99%)"` — never a literal call id). Rejected as out of this ticket's
   scope: it's a prompt-and-schema change (CLAUDE.md rule 2, needs its own versioned prompt
   and eval run), not a grader fix, and the system prompt was explicitly out of scope for
   T13.
3. **Per-field, unit-aware matching** (require e.g. a `bp`-unit claim to match a trace field
   whose *name* suggests a bp quantity). Rejected: tool result field names aren't
   standardized enough across the 13 tools to build a reliable name→unit map, and the
   ticket's own guidance was to accept the resulting false-negative risk (see Limitations)
   rather than build that mapping.

## Limitations (documented, not oversights)

1. **Value coincidence, not tool identity (accepted risk, per the ticket).** D1.2 checks
   that a claim's value appears *somewhere* in the trace's tool results — it does not check
   that `source_tool_call` names the specific tool call that produced it. A claim citing the
   wrong tool but the right value is not caught. This is deliberate: the grader is permissive
   in the direction of not accusing a real claim, matching this module's existing tolerance
   philosophy (D1/D1.1 already accept the analogous risk for prose-restatement matching).
2. **Derived key_numbers entries (found empirically, see Regrade evidence below).**
   `--regrade` against two already-committed run directories surfaced 13 `fabricated_claim`
   findings across 5 cases. All 13 trace back to two benign, explainable causes, not model
   hallucination:
   - **6 instances**: a `key_numbers` entry that is itself a correctly-computed *difference*
     of two other real, tool-sourced `key_numbers` (a curve spread, a scenario-vs-base
     change, a floor/cap decomposition term) — e.g. `ESTR 2s10s zero spread` = 50.56bp,
     exactly `10Y zero rate − 2Y zero rate` from the same `get_zero_rates` call, registered
     with a descriptive `source_tool_call` like `"get_zero_rates (base vs scn)"` or
     `"derived: A minus B"` rather than a literal tool result. D1.1 already has a carve-out
     for exactly this shape at the *prose* level (a delta of two `key_numbers`); D1.2 has no
     equivalent carve-out at the `key_numbers`-registration level, so it flags these as
     fabricated even though they're fully traceable to two real numbers.
   - **7 instances**: `Tracer._summarize`'s own `_MAX_LIST_ITEMS=8` cap (CLAUDE.md rule 7,
     "compact tool outputs") truncates a long list-shaped tool result (here,
     `get_zero_rates`'s `rates` list, 12 tenors) to its first 8 entries before it is ever
     persisted to the trace file. The model saw and correctly cited the real, untruncated
     tool response at run time (e.g. `ESTR 20Y/25Y/30Y/40Y zero rate`), but those entries
     are invisible to D1.2 because the *trace itself* never recorded them — this is a
     genuine blind spot where compact tracing and after-the-fact trace-provenance checking
     work against each other.

   Neither category is fixed by this ticket (out of scope: T13's brief was closing the two
   demonstrated attacks with the described narrow rule, and reporting regrade findings
   honestly rather than expanding the rule's scope). Both are flagged here as follow-up
   candidates: a `key_numbers`-level derived-delta carve-out (mirroring D1.1) for category 1,
   and either raising `_MAX_LIST_ITEMS` for `get_zero_rates` specifically or excluding it
   from D1.2's ground truth for category 2.
3. Zero of the 13 regrade findings looked like genuine model fabrication — every one traces
   to a benign, identified cause. This is reported as-is (a clean result on the evidence
   available), not as proof D1.2 will never catch a real case; the attack tests in
   `tests/test_graders.py` are the actual proof the check works.

## Regrade evidence

- `evals/runs/20260709T151356Z/regrade_report.md`: 3 `fabricated_claim` findings across 2
  cases (`lookup_estr_zero_rates_multi_tenor`: 2s10s/10s30s spreads;
  `pricing_steepener_coupon_decomposition_witness`: the floor/cap decomposition's "net
  optionality" delta) — all category-1 (derived `key_numbers`) false positives.
- `evals/runs/20260711T143940Z/regrade_report.md`: 10 `fabricated_claim` findings across 3
  cases (`rv_nss_cheap_rich_estr`: 4 long-tenor zero rates; `rv_nss_cheap_rich_euribor6m`: 3
  long-tenor zero rates — both category-2, `_MAX_LIST_ITEMS` truncation;
  `scenario_bull_flattener_2y30y_coupon` / `scenario_forward_swap_after_bear_steepening` /
  `scenario_short_end_spike_curve_read`: 1 each, category-1 scenario-vs-base deltas).
- The acceptance tests in `tests/test_graders.py` (`test_grade_provenance_attack_a_...`,
  `test_grade_provenance_attack_c_...`) reproduce the audit's two exploits directly and
  confirm D1.2 fails both, while
  `test_grade_provenance_non_regression_real_key_numbers_match_their_own_trace` and
  `test_grade_provenance_assumption_sourced_claim_not_treated_as_fabricated` confirm it
  does not regress a legitimate tool-sourced or assumption-sourced claim.

## Addendum (Ticket T18): both Limitations #2 categories closed

A post-run audit (`evals/DIAGNOSIS_20260713.md`) found the two false-positive families
documented above under Limitations #2 firing at scale on a fresh live run (13+ flagged
values across 5 cases for category 2, 4 for category 1). Both are now fixed, not just
flagged as follow-up candidates:

- **Category 1 (derived `key_numbers`)**: `find_fabricated_claims` now applies D1.1's
  derived-delta carve-out to `key_numbers` entries themselves, not just prose. A claim is
  no longer `fabricated` if its value is the difference of exactly two *other*
  `key_numbers` entries that are themselves directly traceable to the trace (or
  assumption-sourced) -- see `_directly_traceable_key_numbers` in `provenance.py`. The two
  operands must themselves be real, so this cannot chain two fabricated claims into
  covering for each other (option considered and rejected: allowing any two `key_numbers`
  regardless of their own traceability, which would reopen exactly the composition the
  original D1.1-alone gap exploited).
- **Category 2 (`_MAX_LIST_ITEMS` truncation)**: rejected the "raise `_MAX_LIST_ITEMS`" and
  "exclude `get_zero_rates` from D1.2" options this ADR originally floated -- both are
  point fixes for one tool and would recur for the next tool with a long list output.
  Instead, `Tracer.tool_call` now persists a second field, `result_full`
  (`result.model_dump(mode="json")`, no `_summarize` cap), alongside the existing
  `result_summary`. `result_summary` is unchanged and remains what the Streamlit viewer and
  a human reading the trace by eye should use (CLAUDE.md rule 7 still applies there -- the
  concern was context-token cost and readability, and `result_full` is read by nothing
  except `load_trace_tool_call_numbers`). `load_trace_tool_call_numbers` prefers
  `result_full` and falls back to `result_summary` only for a trace written before this
  ticket (no `result_full` key present), so regrading an old trace behaves exactly as it
  did before -- old traces cannot retroactively recover data `_summarize` already discarded
  at write time; only a fresh run captures the fix.

New tests: `tests/test_tracer.py` confirms `result_full` is not list-capped while
`result_summary` still is; `tests/test_graders.py` adds a dedicated case for each carve-out
(a claim citing the 9th element of a 12-item tool list; a claim that is the delta of two
traceable claims) plus confirms the original attack-A/attack-C tests still fail as designed
(both operands fabricated -> the delta itself is still fabricated, no chaining).
