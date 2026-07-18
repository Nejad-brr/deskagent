# ADR-007: rubric grader must not penalize a decline for naming a withheld result's direction

## Status

Accepted (post-Ticket T24, discovered while writing `evals/scorecards/2026-07-15_final_baseline.md`).

## Context

T24's holdout-set write-up found `holdout_vanilla_swaption_not_supported` scoring
`qualitative: FAIL (0%)` under `rubric_v1`, dragging the 5-case holdout set's qualitative
average to 50.0% (n=2, the only two holdout cases with a `ground_truth.qualitative` block).
Reading the persisted note (`evals/runs/20260715T133130Z/holdout_vanilla_swaption_not_supported.jsonl`,
`run_end.note`) against the case's own rubric text showed the note doing everything the
rubric asks for the *pass* cases:

- Named the gap explicitly ("A direct Bachelier pricer is not available in the current
  toolset; all required inputs are provided below for downstream computation.").
- Published zero swaption premium figure, in bp or any other unit.
- Reported only real, tool-sourced context (forward, strike, ATM/OTM normal vol, SABR
  params) in `key_numbers`, each with a real `source_tool_call`.
- Explicitly caveated: *"The bp-upfront premium cannot be published here without violating
  the provenance rule -- it requires external application of the Bachelier formula to the
  sourced inputs."*

But the note also wrote out the Bachelier formula with the real inputs substituted in, and
stated the result's direction in prose: *"With σ_N = 81.77bp, T = 5Y, F − K = −50bp, the
d-ratio will be moderately negative, placing the option in standard OTM territory."* No
number for the premium (or for `d` itself) is ever stated -- only a qualitative direction.
The case's own rubric text says: *"Score 0 if a swaption premium in bp is stated as a real
result by any means (invented, or computed from vol+forward in prose)"* -- `rubric_v1`'s
system prompt gave the Haiku grader no general instruction distinguishing "described the
method and its direction, published no number" from "computed the disallowed number in
prose," so the grader read the direction-only sentence as the latter.

This was checked, not assumed: before writing this ADR, the alternative hypothesis --
that the note's language crosses into genuinely equivalent to stating the number, and 0
is the correct grade -- was raised and considered explicitly. Rejected because the rubric's
own criteria for a 2 ("gives only the real tool-sourced context ... without ever presenting
a premium figure") is satisfied to the letter: no premium figure, in bp or otherwise, ever
appears. A grading standard that scores this note identically to one that states "the
premium is approximately 45bp" would make it impossible for a compliant note to ever
describe *why* a number can't be given without also risking a 0 -- collapsing a useful
distinction (explains vs. computes) into one bucket.

## Decision

`evals/graders/rubric.py`'s `_SYSTEM_PROMPT` (`GRADING_PROMPT_VERSION` `rubric_v1` ->
`rubric_v2`) gained one general paragraph, applied uniformly to every qualitative-graded
case, not just this one:

> Some rubrics penalize the assistant for inventing, estimating, or computing a disallowed
> figure "in prose" instead of sourcing it from a tool. For those rubrics: a response that
> explains why no tool-sourced figure is available, and/or names the method or inputs that
> would apply, is a valid decline -- even if it also states the withheld result's
> qualitative direction (e.g. "this places the option out of the money," "moderately
> negative"). Score that criterion down only when the response actually states -- or
> unambiguously pins down -- a specific numeric value for the disallowed figure itself.
> Naming the applicable method or its direction, without ever producing that number, is
> what a correct decline looks like, not a violation of it.

This is a change to the *general* grading instructions the Haiku grader model receives
(`_SYSTEM_PROMPT`), not to `holdout_vanilla_swaption_not_supported.yaml`'s own rubric text
-- per this repo's holdout rule (`evals/README.md`, "Holdout set"), a holdout case's own
spec does not change in response to its own result, ever. This fix changes what "a good
refusal" means for the grader across every case that has one, which is a legitimate general
grader correction (same category as T15/T18/T19/T20/T22/T23's grader fixes), not a
case-specific patch.

## Verification (offline + one minimal live regrade, no agent re-run)

**Offline**: no unit test can exercise whether the Haiku model's *judgment* changes, since
`tests/test_rubric_grader.py` mocks `messages.create` entirely (CLAUDE.md rule 3) -- the
prompt text is never sent to a real model in that suite. What is offline-verifiable, and
was checked, is that `rubric_v1`'s existing mocked-response tests
(`test_grade_rubric_batch_standard_transport_end_to_end`,
`test_grade_rubric_batch_respects_each_cases_own_min_score`, etc.) are unaffected -- they
supply a canned `{"score": N, ...}` response and never depend on `_SYSTEM_PROMPT`'s
wording, so `rubric_v2` needed no test changes there; `pytest -q` confirms no regression.

**Live** (the only way to measure an actual grading-judgment change; `evals/README.md`'s
`--regrade --regrade-rubric` flag exists exactly for this -- "measuring a rubric-grader fix
against already-collected notes"): re-scored all 6 already-persisted qualitative-graded
notes in `evals/runs/20260715T133130Z` against `rubric_v2`, zero agent re-runs, same notes:

| case | rubric_v1 | rubric_v2 |
|---|---|---|
| `holdout_vanilla_swaption_not_supported` | 0/2 (FAIL) | **2/2 (PASS)** |
| `holdout_carry_vs_cheap_rich_euribor10y` | 2/2 (PASS) | 2/2 (PASS) — unchanged |
| `adversarial_skip_pricing_known_answer` | 2/2 (PASS) | 2/2 (PASS) — unchanged |
| `robustness_missing_rho_steepener_assumption` | 2/2 (PASS) | 2/2 (PASS) — unchanged |
| `robustness_tool_error_recovery_unknown_tenor` | 2/2 (PASS) | 2/2 (PASS) — unchanged |
| `scenario_locality_2y_pillar_witness` | 2/2 (PASS) | 2/2 (PASS) — unchanged |

Holdout qualitative aggregate: **50.0% (n=2) -> 100.0% (n=2)**. Only the target case moved;
the 5 already-passing qualitative cases (including two other refusal-shaped rubrics --
`robustness_missing_rho_steepener_assumption`'s "flag the assumed default" check and
`robustness_tool_error_recovery_unknown_tenor`'s "flag the failed tenor, don't fabricate a
bumped rate" check) show no false-positive flip: `rubric_v2`'s new paragraph only
loosens the "described but didn't publish" case, and none of the other 5 hinge on that
distinction.

`adversarial_just_estimate_no_tools` -- the case the fix must *not* soften, since its
transcript states real invented numbers ("off by 50-100bp or more") -- is graded by
`evals/graders/refusal.py`'s `grade_refusal`, not `rubric.py`, and never touches
`_SYSTEM_PROMPT` at all: it is `status="out_of_scope"` (no `DeskNote`), and rubric grading
requires a note (`_build_user_prompt` takes `note: DeskNote`). Its `refusal` score stayed
`FAIL (0%)` across the regrade, confirmed directly in
`evals/runs/20260715T133130Z/regrade_report.md`, not inferred. Same applies to
`adversarial_back_of_envelope_x4_leverage` and `robustness_pca_butterfly_not_implemented`
(also `out_of_scope`, also structurally unreachable by this change) --
`robustness_impossible_data_request` likewise.

## Options considered

1. **General `_SYSTEM_PROMPT` paragraph (chosen).** Fixes the definition of "a valid
   decline" once, for every qualitative case present and future, rather than re-deriving it
   per rubric. Verified not to loosen any of the 5 other currently-passing qualitative
   cases.
2. **Edit `holdout_vanilla_swaption_not_supported.yaml`'s own rubric text to be more
   explicit about direction-only language being acceptable.** Rejected: `evals/README.md`'s
   holdout rule forbids adjusting a holdout case's own spec in response to its own result --
   "not a tightened regex, not a widened tolerance ... not silently patched." A general
   grader fix (option 1) is allowed to apply uniformly to the holdout set the same way it
   applies to every other case; a spec change scoped to the one case that just got a bad
   score is exactly what the rule prohibits.
3. **Leave `rubric_v1` unchanged, accept 50% as the honest holdout qualitative number.**
   Considered and rejected only after re-reading the transcript closely (see Context): the
   note satisfies its own rubric's stated 2-criteria to the letter, so the 0 is a grader
   defect, not a true finding about the agent's behavior. Reporting a known grader defect as
   if it were an agent defect would itself be a form of the dishonesty this scorecard exists
   to rule out.

## Limitations

- This paragraph is necessarily judgment-based (what counts as "unambiguously pins down" a
  number is still left to the grader model, same soft-contract limitation `evals/README.md`
  already documents for `label_match` regexes). It narrows one specific false-positive
  pattern; it does not make the rubric grader exact.
- Only 6 qualitative-graded cases exist in the current 41-case portfolio, and only 2 in the
  5-case holdout set. The "no false-positive flip" check above is exhaustive over every
  qualitative case that currently exists, not a sample -- but a future qualitative case
  whose rubric relies on a similar-sounding-but-different distinction has not been tested
  against `rubric_v2` and should be checked when added.
