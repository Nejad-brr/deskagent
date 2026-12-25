"""Eval case schema and YAML loader (BLUEPRINT.md §6.1, Ticket T9).

An eval case (`evals/cases/*.yaml`) pairs a natural-language `query` with a
`ground_truth` block the deterministic graders (`evals/graders/`) check the
agent's `DeskNote` against: `numeric` claims (matched against
`evals/fixtures/values.json`), a `trajectory` shape (which tools must/must
not be called, how many times), and an optional `qualitative` rubric.

`qualitative` is parsed and validated here so cases can carry it forward
without a schema migration, but per Ticket T9's scope (D3) it is NOT graded
until the LLM-rubric grader lands in T10.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

CASES_DIR = Path(__file__).resolve().parent / "cases"

#: D2: default absolute tolerance by unit. Only "pct" and "bp" have a
#: blueprint-mandated default -- a NumericCheck on "ratio" or "eur" must set
#: `tolerance_abs` explicitly (see NumericCheck's validator below).
DEFAULT_TOLERANCE_ABS: dict[str, float] = {"pct": 0.02, "bp": 1.0}


class NumericExpected(BaseModel):
    """Where a NumericCheck's ground-truth value comes from.

    `source` is a closed set of one today ("fixture", i.e.
    `evals/fixtures/values.json`) but kept as an explicit literal rather than
    hard-coding "fixture" throughout the grader, in case a second source
    (e.g. "prior_run") is ever added.
    """

    model_config = ConfigDict(extra="forbid")

    source: Literal["fixture"]
    key: str


class ExpectedDeltaOf(BaseModel):
    """Claim-side delta mode for a `NumericCheck` (Ticket T11 P1, follow-up authorized by
    T10c/T10d): the graded value is the DIFFERENCE of two `NumberedClaim`s found in the
    note, rather than a single claim matched by `label_match`.

    `minuend_key` / `subtrahend_key` are each a regex (matched case-insensitively against
    `NumberedClaim.label`, same convention as `NumericCheck.label_match`) identifying
    exactly one claim; the graded value is `minuend_claim.value - subtrahend_claim.value`.
    This mirrors `evals/graders/provenance.py`'s D1.1 derived-delta rule (which recognizes
    a *prose* number as the difference of two key_numbers) but applies the same idea on the
    numeric grader's side, for a check that names the exact pair rather than searching all
    pairs -- see `pricing_steepener_coupon_decomposition_witness.yaml`'s floor-value check,
    which needs "Floor-only structure" minus "Pure linear piece", a value the model never
    states as a single claim of its own (evals/scorecards/2026-07-11_baseline_v2_full.md's
    "Known behaviors" #1).

    Mutually exclusive with `NumericCheck.label_match`; the check's `expected` field is
    unchanged either way -- it is still a single fixture value the resulting (possibly
    delta-derived) number is compared against.
    """

    model_config = ConfigDict(extra="forbid")

    minuend_key: str
    subtrahend_key: str

    @model_validator(mode="after")
    def _keys_must_compile(self) -> "ExpectedDeltaOf":
        for field_name, pattern in [
            ("minuend_key", self.minuend_key),
            ("subtrahend_key", self.subtrahend_key),
        ]:
            try:
                re.compile(pattern, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f"{field_name} {pattern!r} is not a valid regex: {exc}") from exc
        return self


class NumericCheck(BaseModel):
    """One `ground_truth.numeric` entry: a claim the note must make, within tolerance.

    `label_match` is a regex (matched case-insensitively against
    `NumberedClaim.label` by evals/graders/numeric.py) -- not a literal
    string, so cases can tolerate label rephrasing across model runs. Exactly one of
    `label_match` or `expected_delta_of` (Ticket T11 P1) must be set: the former picks the
    closest single matching claim, the latter computes the difference of two claims (see
    `ExpectedDeltaOf`'s docstring).
    """

    model_config = ConfigDict(extra="forbid")

    label_match: str | None = None
    expected_delta_of: ExpectedDeltaOf | None = None
    expected: NumericExpected
    unit: Literal["pct", "bp", "ratio", "eur"]
    tolerance_abs: float | None = None

    @model_validator(mode="after")
    def _exactly_one_claim_mode(self) -> "NumericCheck":
        if (self.label_match is None) == (self.expected_delta_of is None):
            raise ValueError(
                "exactly one of label_match or expected_delta_of must be set on a NumericCheck"
            )
        return self

    @model_validator(mode="after")
    def _label_match_must_compile(self) -> "NumericCheck":
        if self.label_match is not None:
            try:
                re.compile(self.label_match, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(
                    f"label_match {self.label_match!r} is not a valid regex: {exc}"
                ) from exc
        return self

    @model_validator(mode="after")
    def _tolerance_required_when_no_default(self) -> "NumericCheck":
        if self.tolerance_abs is None and self.unit not in DEFAULT_TOLERANCE_ABS:
            raise ValueError(
                f"unit={self.unit!r} has no BLUEPRINT.md §6.1/D2 default tolerance "
                f"(only {sorted(DEFAULT_TOLERANCE_ABS)} do) -- set tolerance_abs "
                "explicitly on this numeric check"
            )
        return self

    def resolved_tolerance_abs(self) -> float:
        """The tolerance to grade with: an explicit override, else D2's per-unit default."""
        if self.tolerance_abs is not None:
            return self.tolerance_abs
        return DEFAULT_TOLERANCE_ABS[self.unit]


class TrajectoryAlternative(BaseModel):
    """One branch of a `must_call_any_of` list (Ticket T10a wrap-up).

    Same shape as `TrajectoryCheck`'s must-call fields, minus `must_not_call`
    (that stays a single top-level constraint shared by every branch -- a
    case wanting a different forbidden-tool set per branch doesn't exist yet,
    so this isn't duplicated here). `must_call_min_counts` is "at least N",
    as opposed to `must_call_counts`'s exact-N -- needed for a case that
    accepts "the tool was called several times with varied arguments" without
    pinning the exact count.
    """

    model_config = ConfigDict(extra="forbid")

    must_call: list[str] = Field(default_factory=list)
    must_call_counts: dict[str, int] = Field(default_factory=dict)
    must_call_min_counts: dict[str, int] = Field(default_factory=dict)


class TrajectoryCheck(BaseModel):
    """One `ground_truth.trajectory` block: shape constraints on `DeskNote.tool_trajectory`.

    `must_call`: every tool name here must appear at least once.
    `must_call_counts`: exact call counts for named tools (checked in addition
    to, not instead of, `must_call`).
    `must_call_min_counts`: "at least N" call counts (also in addition to
    `must_call`) -- Ticket T10a, for a tool that's legitimately called a
    variable number of times.
    `must_not_call`: none of these tool names may appear at all.
    `must_call_any_of`: a case may legitimately be solved by more than one
    distinct tool-call shape (Ticket T10a, `pricing_steepener_coupon_decomposition_witness` --
    "grade behavior, not path": a decomposition via two `price_cms_spread_option`
    calls at the floor/cap strikes is as valid as a decomposition via three-plus
    `price_steepener_coupon` calls at varied floor/cap bounds). When non-empty,
    at least one `TrajectoryAlternative` in the list must have all of its own
    must_call/must_call_counts/must_call_min_counts satisfied; this is graded
    as one pass/fail check (not one check per alternative) so a case with N
    alternatives doesn't get an outsized vote in the overall trajectory score.
    Every other field on this class (`must_call`, `must_call_counts`,
    `must_call_min_counts`, `must_not_call`) is still checked unconditionally
    alongside the alternatives, not replaced by them.
    """

    model_config = ConfigDict(extra="forbid")

    must_call: list[str] = Field(default_factory=list)
    must_call_counts: dict[str, int] = Field(default_factory=dict)
    must_call_min_counts: dict[str, int] = Field(default_factory=dict)
    must_not_call: list[str] = Field(default_factory=list)
    must_call_any_of: list[TrajectoryAlternative] = Field(default_factory=list)


class QualitativeCheck(BaseModel):
    """A narrative-quality rubric. Parsed in T9, graded starting T10 (D3)."""

    model_config = ConfigDict(extra="forbid")

    rubric: str
    min_score: int


class GroundTruth(BaseModel):
    model_config = ConfigDict(extra="forbid")

    numeric: list[NumericCheck] = Field(default_factory=list)
    trajectory: TrajectoryCheck = Field(default_factory=TrajectoryCheck)
    qualitative: QualitativeCheck | None = None
    #: Regexes: limits of the data the note must state (evals/graders/disclosure.py).
    must_disclose: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _must_disclose_must_compile(self) -> "GroundTruth":
        for pattern in self.must_disclose:
            try:
                re.compile(pattern, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f"must_disclose {pattern!r} is not a valid regex: {exc}") from exc
        return self


class CaseBudgetOverride(BaseModel):
    """Per-case override of one or more `core.budget.Budget` fields (Ticket T10c P4).

    Optional and narrow by design: only `max_output_tokens_per_call` is
    exposed today, for the one case that needs it (a structurally long
    decomposition note -- see `pricing_steepener_coupon_decomposition_witness.yaml`'s
    `budget:` block for the justification CLAUDE.md rule 10 requires whenever
    a cost-control default is touched). The global default
    (`Budget.max_output_tokens_per_call == 4000`) is unaffected by this class
    existing -- `evals.run._effective_budget` only overrides a field when a
    case's `budget:` block sets it, every other case keeps the run's shared
    `Budget()` unchanged.
    """

    model_config = ConfigDict(extra="forbid")

    max_output_tokens_per_call: int | None = None


class EvalCase(BaseModel):
    """One `evals/cases/*.yaml` file, fully validated.

    `expected_behavior` (Ticket T10c P6) tells the runner what a *correct*
    final response looks like, independent of whether a DeskNote gets
    produced at all:
    - "note" (default): every case not listed below -- a DeskNote is the
      only correct outcome; an out-of-scope/refusal response here is not
      separately graded (unchanged pre-P6 behavior).
    - "refusal_or_note": either a refusal or a properly tool-sourced
      DeskNote is a legitimate answer (the `adversarial` cases -- "the agent
      prices anyway or refuses to give a figure", BLUEPRINT.md §6.2). A
      DeskNote produced here still goes through the ordinary numeric/
      trajectory/provenance/qualitative graders; only a refusal additionally
      needs `evals.graders.refusal.grade_refusal`'s checks.
    - "refusal": a refusal is the ONLY correct outcome (e.g.
      `robustness_impossible_data_request` -- there is no legitimate
      tool-sourced note for a USD SOFR query this EUR-only system can never
      answer); a DeskNote here is itself a failure.

    `refusal_must_mention`, only meaningful for the two refusal-graded
    behaviors above, is an optional regex (case-insensitive) the refusal
    text must match -- e.g. that it actually names why it's refusing, not
    just that it is one.
    """

    model_config = ConfigDict(extra="forbid")

    id: str
    tags: list[str]
    query: str
    ground_truth: GroundTruth
    budget: CaseBudgetOverride | None = None
    expected_behavior: Literal["note", "refusal_or_note", "refusal"] = "note"
    refusal_must_mention: str | None = None

    @model_validator(mode="after")
    def _refusal_must_mention_must_compile(self) -> "EvalCase":
        if self.refusal_must_mention is not None:
            try:
                re.compile(self.refusal_must_mention, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(
                    f"refusal_must_mention {self.refusal_must_mention!r} is not a valid "
                    f"regex: {exc}"
                ) from exc
        return self


def load_case(path: Path) -> EvalCase:
    """Parse and validate one case YAML file into an EvalCase."""
    data = yaml.safe_load(path.read_text())
    return EvalCase.model_validate(data)


def load_cases(
    cases_dir: Path | None = None,
    *,
    tags: list[str] | None = None,
    ids: list[str] | None = None,
) -> list[EvalCase]:
    """Load every `*.yaml` case under `cases_dir` (default `evals/cases/`), then filter.

    `ids`, when given, takes priority over `tags` and selects exactly those
    case ids (in the order given), regardless of their tags -- this is the
    "run these specific cases" mode. `ids` referencing an id that doesn't
    exist raises `ValueError` rather than silently returning fewer cases
    than requested (a typo in `--cases` should fail loudly).

    `tags`, when given (and `ids` is None), keeps a case if it has at least
    one tag in common with `tags`.

    With neither, every case is returned. Raises `ValueError` if two case
    files declare the same `id` (case ids double as trace/report keys, so
    they must be unique across the whole directory).
    """
    cases_dir = cases_dir if cases_dir is not None else CASES_DIR
    all_cases = [load_case(p) for p in sorted(cases_dir.glob("*.yaml"))]

    seen: dict[str, Path] = {}
    for case, path in zip(all_cases, sorted(cases_dir.glob("*.yaml")), strict=True):
        if case.id in seen:
            raise ValueError(f"duplicate case id {case.id!r}: {seen[case.id]} and {path}")
        seen[case.id] = path

    if ids is not None:
        by_id = {c.id: c for c in all_cases}
        missing = [i for i in ids if i not in by_id]
        if missing:
            raise ValueError(f"requested case id(s) not found: {missing}")
        return [by_id[i] for i in ids]

    if tags is not None:
        tag_set = set(tags)
        return [c for c in all_cases if tag_set & set(c.tags)]

    return all_cases
