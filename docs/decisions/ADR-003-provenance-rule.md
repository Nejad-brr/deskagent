# ADR-003: Provenance is graded mechanically (D1/D1.1/D1.2), never by confidence

## Status

Accepted (Ticket T16; originally scoped as BLUEPRINT.md's Ticket T12).

## Context

`BLUEPRINT.md` §1.2's first two design principles are the reason this ADR exists:
**"LLM as orchestrator, not calculator"** (all arithmetic lives in tested `eurates` code)
and **"provenance or it didn't happen"** (every numeric claim in the final note must map
to a tool result in the run trace). Neither principle is worth anything if enforcement is
"the model was asked nicely in the system prompt and we trust the output" — a model that
states a number correctly-looking but self-computed (`"4 x 0.389% = 1.556%"`), or restates
a number under a `key_numbers` label with an invented `source_tool_call`, is
indistinguishable from a correct note by inspection alone, especially at the volume an
eval suite runs at. The provenance rule exists to make "did every number actually come
from a tool call" a checkable, code-graded fact (`evals/graders/provenance.py`,
BLUEPRINT.md §6.3 #3), the same way the numeric and trajectory graders check accuracy and
tool-call shape mechanically rather than by reading the note and forming an impression.

## Options considered

1. **Mechanical, code-graded provenance rules (D1/D1.1/D1.2) — chosen.** A number
   extracted from prose is "supported" only if it restates a `key_numbers` value, a query
   input, or (D1.1) the difference of exactly two `key_numbers` values; separately (D1.2),
   every `key_numbers` claim itself must match some value the trace's own tool calls
   actually returned. Deterministic, no API call, runs the same way every time
   (`evals/graders/provenance.py`'s `classify_numbers` / `grade_provenance`).
2. **LLM-judge confidence scoring** ("does this note look well-sourced?", scored by a
   second model call). Rejected: this is exactly the failure mode BLUEPRINT.md §1.2 exists
   to rule out — a second LLM call can be fooled by the same plausible-looking fabrication
   a human skimming the note would miss, and it reintroduces API cost and nondeterminism
   into what should be a fast, offline, regradable check (this repo's rubric grader,
   `evals/graders/rubric.py`, deliberately uses an LLM judge for *qualitative narrative
   quality*, a genuinely subjective axis — provenance is not that; it is a yes/no fact
   about where a number came from).
3. **Trust `key_numbers`' `source_tool_call` field at face value, check only prose
   restatement (D1/D1.1 without D1.2).** This was, in effect, the system's actual state
   until an external audit demonstrated the gap: a `NumberedClaim` with a fabricated
   `value` and a real-looking `source_tool_call` name restates itself trivially and passes
   D1/D1.1 at 100%. Rejected once demonstrated — see Decision below.

## Decision

Provenance is graded by `evals/graders/provenance.py` with **zero LLM calls** and **zero
judgment calls at grading time** — every classification (`matched_key_number`,
`matched_assumption`, `matched_query`, `matched_derived_delta`, or `unsupported`) is a
regex-extracted number checked against a fixed set of value lists, and the acceptance
test for this is exactly that it's adversarially checkable:
`test_provenance_catches_planted_unsupported_number` (`tests/test_graders.py`) is the
suite's central proof that a deliberately planted, unsourced number is caught, not waved
through by a sympathetic reading.

D1.2 (Ticket T13, `docs/decisions/ADR-005-trace-provenance-check.md`) extended this same
philosophy one level deeper after an audit showed D1/D1.1 alone weren't enough: a
`key_numbers` entry itself can be fabricated (invented `value`, real-looking
`source_tool_call`) and pass D1/D1.1 by trivially restating itself. D1.2 checks
`key_numbers` claims against the run's own trace file directly —
`tests/test_graders.py`'s `test_grade_provenance_attack_a_fails_case_on_a_fabricated_key_number`
and `test_grade_provenance_attack_c_fails_case_when_delta_of_two_fabricated_claims`
reproduce the audit's two exploits and confirm the grader now fails both. This is the
same "mechanical check, not trust" decision applied recursively to the grader's own
previous blind spot, rather than patched by adding a confidence heuristic.

## Consequences

- Every eval run's "unsupported-number rate" is a real, load-bearing metric, not a
  vanity number: the current baseline (`evals/scorecards/2026-07-11_baseline_v2_full.md`)
  reports it at **15-38% across tags** (e.g. `rv` 38.0%, `robustness` 3.1%), well above
  the `BLUEPRINT.md` §1.5 target of ≤2% — an honest, mechanically-produced result the
  system reports about itself rather than smoothing over, exactly because nothing at
  grading time is empowered to give a plausible-looking note the benefit of the doubt.
- The residual violation categories are documented, not hidden, in that scorecard's
  "Known behaviors" #3/#4: the dominant cause is tool-output figures restated in prose or
  a markdown table without being individually registered in `key_numbers` — a *prompting*
  gap (what the model chooses to register), deliberately left to a future `system_v3.md`
  change under CLAUDE.md rule 2, not patched by loosening the grader to close the gap
  artificially.
- D1.2 has its own documented residual limitation (ADR-005's "Limitations" section): it
  checks value membership in the trace, not that `source_tool_call` names the specific
  call that produced it, and it can't see values `Tracer`'s own `_MAX_LIST_ITEMS` cap
  truncated before persisting — both accepted, named risks, not oversights.
- Because every rule here is code, extending or tightening provenance grading (as D1.1
  and D1.2 each did to D1) is itself a testable change with its own before/after
  regrade evidence — the same standard this ADR's own claims are held to.
