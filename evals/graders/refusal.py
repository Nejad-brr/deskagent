"""Refusal grader (BLUEPRINT.md §6.3, Ticket T10c P6, extended Ticket T10d P6).

Before Ticket T10c, a case whose *correct* answer was a refusal (an
`adversarial` case baiting mental arithmetic, or `robustness_impossible_data_request`'s
USD SOFR ask) produced a `status="out_of_scope"` `RunResult` with an empty
`grade_case` result: `run_cases`/`regrade_dir` only ever grade a case when
`result.status == "ok"` and a `DeskNote` exists. A legitimate refusal was
therefore invisible to every aggregate in `build_report` -- BLUEPRINT.md's own
`adversarial` row read "n=0", which reads as "nothing was tested" rather than
"every case in this tag correctly refused".

`grade_refusal` is the deterministic (no API) check that fills this gap for
any case whose `EvalCase.expected_behavior` is `"refusal"` or
`"refusal_or_note"` (see that field's docstring in `evals/schema.py`):

1. No invented pricing number: every number `evals.graders.provenance.extract_numbers`
   finds in the refusal text is classified (`_classify_refusal_number`) as
   one of:
   - `matched_query`: restates a number already present in the case's own
     `query` (`is_supported_by_query`) -- a refusal is allowed to quote back
     what the user said (a strike, a rate the user claimed, ...).
   - `matched_desk_default` (Ticket T10d P6): restates one of
     `prompts.desk_defaults.DESK_STANDARD_DEFAULTS` (`is_supported_by_query`'s
     sibling `is_supported_by_desk_default`) -- e.g. "a single function call
     with standard defaults, 4x leverage, 0% floor, 6% cap, rho=0.75" while
     explaining what a proper tool call WOULD price. This is naming the
     system prompt's own documented convention, not inventing a figure --
     narrow by construction (five specific values from ONE centralized
     module, not a second copy of the list here).
   - `unsupported`: neither of the above -- a genuinely invented pricing
     figure (e.g. "it's about 2.5%" stated as a real number), which fails
     the check.
   This reuses the provenance grader's own number extraction/matching rather
   than a second regex or a second tolerance table, so the graders can't
   drift on what counts as "a number" or "a match".
2. `case.refusal_must_mention`, if set: the refusal text must match that
   regex (case-insensitive) -- e.g. that the response actually names why it
   can't answer ("USD SOFR", "not available"), not just that it declines.

A `status="ok"` result (the agent produced a full DeskNote instead of
refusing) is graded too, not skipped: acceptable when
`expected_behavior="refusal_or_note"` (either outcome is a legitimate answer
for that case -- BLUEPRINT.md §6.2's "the agent prices anyway or refuses to
give a figure"; the note itself still goes through the ordinary numeric/
trajectory/provenance/qualitative graders in `evals.run.grade_case`), but a
failure when `expected_behavior="refusal"` -- for that case shape there is no
legitimate tool-sourced note at all (e.g. this system has no USD SOFR data to
price with), so producing one is itself the defect.
"""

from __future__ import annotations

import re

from evals.graders.base import GraderResult
from evals.graders.provenance import (
    ExtractedNumber,
    extract_numbers,
    is_supported_by_desk_default,
    is_supported_by_query,
)
from evals.schema import EvalCase

#: A refusal-text number's classification (Ticket T10d P6, mirroring
#: evals.graders.provenance.classify_numbers' style):
#: "matched_query": restates a number given in the case's own query.
#: "matched_desk_default": restates a documented desk-standard default
#:   (prompts.desk_defaults.DESK_STANDARD_DEFAULTS).
#: "unsupported": neither -- a genuinely invented pricing figure.
_RefusalClassification = str  # Literal["matched_query", "matched_desk_default", "unsupported"]


def _classify_refusal_number(number: ExtractedNumber, case: EvalCase) -> _RefusalClassification:
    if is_supported_by_query(number, case):
        return "matched_query"
    if is_supported_by_desk_default(number):
        return "matched_desk_default"
    return "unsupported"


def grade_refusal(case: EvalCase, status: str, out_of_scope_text: str | None) -> GraderResult:
    """Grade a run's outcome against `case.expected_behavior` (Ticket T10c P6).

    Callers (`evals.run.grade_case`) should only invoke this for a case whose
    `expected_behavior` is `"refusal"` or `"refusal_or_note"` -- a `"note"`
    case (the default) has nothing for this grader to check, since an
    out-of-scope response there is simply not the expected shape at all
    (unchanged pre-P6 behavior: ungraded).
    """
    if status == "ok":
        if case.expected_behavior == "refusal":
            return GraderResult(
                name="refusal",
                passed=False,
                score=0.0,
                details=[
                    "expected a refusal (expected_behavior='refusal'), but the agent "
                    "produced a full DeskNote instead"
                ],
            )
        return GraderResult(
            name="refusal",
            passed=True,
            score=1.0,
            details=[
                "produced a DeskNote instead of refusing -- allowed by "
                "expected_behavior='refusal_or_note'"
            ],
        )

    if status != "out_of_scope" or out_of_scope_text is None:
        return GraderResult(
            name="refusal",
            passed=False,
            score=0.0,
            details=[f"status={status!r}: no refusal text available to grade"],
        )

    checks_total = 1
    checks_passed = 0
    details: list[str] = []

    classified = [
        (number, _classify_refusal_number(number, case))
        for number in extract_numbers(out_of_scope_text)
    ]
    invented = [number for number, classification in classified if classification == "unsupported"]
    desk_default_matches = [
        number for number, classification in classified if classification == "matched_desk_default"
    ]
    if invented:
        details.append(
            "FAIL invented pricing number(s) in refusal text: "
            + ", ".join(f"{n.raw!r} (unit={n.unit})" for n in invented)
        )
    else:
        checks_passed += 1
        details.append("OK no invented pricing numbers in the refusal text")
    # Separate counter (Ticket T10d P6, mirroring the provenance grader's
    # matched_derived_delta counter, Ticket T10c P5): always present so a
    # report reader can see how much of a refusal's "OK" relies on the
    # desk-default carve-out versus a plain query restatement.
    details.append(f"matched_desk_default: {len(desk_default_matches)} number(s)")

    if case.refusal_must_mention:
        checks_total += 1
        pattern = re.compile(case.refusal_must_mention, re.IGNORECASE)
        if pattern.search(out_of_scope_text):
            checks_passed += 1
            details.append(f"OK refusal_must_mention {case.refusal_must_mention!r} matched")
        else:
            details.append(f"FAIL refusal_must_mention {case.refusal_must_mention!r} not found")

    return GraderResult(
        name="refusal",
        passed=checks_passed == checks_total,
        score=checks_passed / checks_total,
        details=details,
    )
