"""Provenance grader (BLUEPRINT.md §6.3 #3, Ticket T9 decision D1).

D1 (strict provenance rule, adopted after a manual trace audit): every
number appearing in `DeskNote.thesis` or `DeskNote.analysis` must either
(a) restate a value already present in `note.key_numbers` (reasonable
rounding tolerated), or (b) restate a number given in the case's own
`query` (a user-given strike, leverage, rho, notional, ...). Any other
number is an `unsupported_number` violation -- including a model-performed
arithmetic derivation, even one shown with its formula (e.g.
"4 x 0.389% = 1.556%") and even when the arithmetic is correct: the point
of this grader is that the number did not come from a tool call, not
whether it happens to be right.

Known limitations of the regex extraction (documented, not oversights --
this is a regex over free-form model prose, not a parser):
- Unit suffixes are recognized with zero or one space before them
  ("38.9bp", "51.4 bp", "2.446%", "4x"); multiple spaces or a line break
  between the number and its unit are not recognized and fall through to
  the "bare" case (see below). The multiplier suffix only recognizes ascii
  "x" -- a unicode multiplication sign ("4× leverage") also falls
  through to "bare" (harmless: it still extracts as unit="ratio", same as
  an ascii-x-less bare number would).
- A bare number (no %, bp, x, or EUR marker) is excluded when it is
  glued directly (no space) to a letter on either side -- e.g. the "30" of
  "30Y" or "CMS30", the "2" of "CMS2", either digit of "2s5s"/"5s10s", the
  "365" of "ACT/365F" -- financial shorthand (tenors, CMS leg labels,
  curve-slope codes, day-count conventions), not a quantity in prose. This
  subsumes the older tenor-only (Y/M/W/D) check: any adjacent letter
  disqualifies a bare match now, ticket T9c (an audit of real traces found
  "CMS30"/"CMS2" leaking a bare "30"/"2" past the tenor-only check). It
  also excludes when the match falls inside a whole `YYYY-MM-DD` ISO date
  token (all three components excluded, not just the year), inside a
  prose "D Mon YYYY" date (e.g. "3 Jul 2026", this repo's valuation-date
  convention -- day and year both excluded, ticket T10a wrap-up), or inside
  an "a:b" colon-ratio composite ("roughly 1:1.88 ratio" -- a derived
  comparison, not two independent quantities; both sides excluded as a
  unit). A standalone 4-digit number that merely looks like a year but
  isn't part of a recognized date token (e.g. "the year 2026") is NOT
  excluded and must be independently supported.
- A numeric range glued directly onto "year(s)" ("years 5-7", "5-7 years",
  hyphen or en-dash, ticket T10a wrap-up) is excluded as a unit, both sides
  -- one derived range, not two independent quantities. Without this, the
  bare-number regex reads the hyphen of "5-7" as the second number's minus
  sign ("5" and "-7" as two separate bare numbers) rather than a range.
  Scoped to a "year(s)" anchor; a hyphenated number pair without one is not
  excluded.
- Markdown ordered-list markers ("1. ", "2) ") are excluded only when the
  digits are the first non-whitespace content on their line; a list marker
  embedded mid-sentence is not recognized as such.
- Every other bare number (no recognized suffix) is tagged unit="ratio".
  This is deliberately permissive for correlations/leverage figures, but it
  also means a pct-unit key_numbers value restated without its "%" sign
  will NOT match a pct check via the normal same-unit comparison -- see
  the widened bare-number matching below, which was added precisely
  because a markdown table often drops the unit and this grader still
  needs to recognize the restatement.
- A comma-grouped amount with no "EUR" prefix (e.g. a notional written as
  "10,000,000" rather than "EUR 10,000,000") is tagged unit="ratio", not
  "eur"; it will only match a support source that also omits the prefix.

Matching (`classify_numbers` / `_matches_any`), beyond plain same-unit,
within-tolerance comparison -- both added in Ticket T9c after auditing
real `--provenance-debug` output for false positives that were matching
bugs, not real D1 violations:
- pct/bp equivalence: a bp-unit number is also checked against pct-unit
  key_numbers (and vice versa) after converting by the fixed 1 pct = 100 bp
  factor, with that side's own rounding tolerance -- "0.39%" and "39bp" (or
  "167.96bp" and "1.6796%") are the same figure written two ways, not an
  unsupported one just because the note picked a different unit than
  key_numbers did.
- Bare numbers (no %, bp, x, or EUR marker -- see extraction limitations
  above) get a second matching pass against `key_numbers` **ignoring
  unit**, comparing value only with the "ratio" tolerance: a markdown table
  cell that dropped its "%"/no-unit df value ("2.4160" restating a
  2.416-pct key_number, "0.9633" restating a 0.9633-ratio discount factor)
  still counts as a restatement. This widened pass is intentionally scoped
  to `key_numbers` only, not `case.query` -- a bare query number's unit is
  never ambiguous the way a stripped-down table cell's is.

See this module's docstring's closing note (bottom of file, after
`format_debug_dump`) for the categories of `unsupported_number` still
expected to fire after all of the above -- those are real D1 violations,
not grader bugs, and are BLUEPRINT.md/CLAUDE.md's cue to fix the *prompt*
(Ticket T10), not this file.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from deskagent.core.schema import DeskNote
from evals.graders.base import GraderResult
from evals.schema import EvalCase

#: Rounding tolerance for "this prose number restates that ground-truth
#: number", by unit. Deliberately looser than D2's grading tolerance
#: (evals/schema.py's DEFAULT_TOLERANCE_ABS): this grader only asks "is this
#: plausibly the same number written with fewer decimal places", not "is
#: this within the case's numeric-accuracy tolerance" (that's numeric.py's
#: job).
_ROUNDING_TOLERANCE_ABS: dict[str, float] = {"pct": 0.011, "bp": 0.6, "ratio": 0.006, "eur": 0.5}

_NUMBER_RE = re.compile(
    r"""
    EUR\s?(?P<eur>-?\d{1,3}(?:,\d{3})*(?:\.\d+)?)
  | (?P<pct>-?\d+(?:\.\d+)?)\s?%
  | (?P<bp>-?\d+(?:\.\d+)?)\s?bp\b
  | (?P<mult>-?\d+(?:\.\d+)?)\s?x\b
  | (?P<bare>-?\d+(?:,\d{3})*(?:\.\d+)?)
    """,
    re.VERBOSE | re.IGNORECASE,
)

_LETTER_RE = re.compile(r"[A-Za-z]")
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_LIST_MARKER_TAIL_RE = re.compile(r"[.)]\s")
#: "a:b" colon-ratio composite ("1:1.88") -- a single derived comparison, not
#: two independent quantities (Ticket T9c item 1b).
_RATIO_COMPOSITE_RE = re.compile(r"\b\d+(?:\.\d+)?\s*:\s*\d+(?:\.\d+)?\b")
#: Prose date "3 Jul 2026" (this repo's valuation-date convention, e.g.
#: DeskNote prose's "as of 3 Jul 2026" / "Valuation date: 3 Jul 2026") --
#: excludes both the day and the year, same treatment as an ISO date (Ticket
#: T10a wrap-up, item 3). A standalone 4-digit year with no adjacent day+month
#: is deliberately NOT covered here (see this module's docstring: "the year
#: 2026" alone must still be independently supported -- only a full date
#: token is a date, not a number).
_MONTH_ABBR_RE = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)"
_PROSE_DATE_RE = re.compile(rf"\b\d{{1,2}}\s+{_MONTH_ABBR_RE}\.?\s+\d{{4}}\b", re.IGNORECASE)
#: A numeric range glued directly onto "year(s)" ("years 5-7", "5-7 years",
#: en-dash or hyphen) -- one derived range, not two independent quantities
#: (Ticket T10a wrap-up, item 3). Without this, the bare-number extractor
#: reads the hyphen of "5-7" as the second number's minus sign ("5" and
#: "-7"), same failure mode the colon-ratio composite check above targets for
#: "1:1.88". Scoped to a "year(s)" anchor on either side, not bare "N-M"
#: anywhere -- a hyphenated number pair with no tenor context (e.g. a genuine
#: negative range) is not what was observed and stays in scope for D1.
_YEAR_RANGE_RE = re.compile(
    r"""
    \byears?\s+-?\d+(?:\.\d+)?\s?[-–]\s?-?\d+(?:\.\d+)?\b
  | \b-?\d+(?:\.\d+)?\s?[-–]\s?-?\d+(?:\.\d+)?\s+years?\b
    """,
    re.VERBOSE | re.IGNORECASE,
)

_UNIT_BY_GROUP = {"eur": "eur", "pct": "pct", "bp": "bp", "mult": "ratio", "bare": "ratio"}


@dataclass(frozen=True)
class ExtractedNumber:
    """One quantitative number found in prose, with its inferred unit and surrounding text.

    `has_unit_marker` is True for eur/pct/bp/mult matches (an explicit "%",
    "bp", "x", or "EUR" in the text) and False for a bare match with none of
    those -- `_matches_any`'s widened key_numbers pass (Ticket T9c item 2a)
    only applies when this is False, since only a bare number's unit is
    actually ambiguous.
    """

    value: float
    unit: str
    raw: str
    context: str
    has_unit_marker: bool


def _is_list_marker(text: str, start: int, end: int) -> bool:
    """True if the bare match at [start:end) is a markdown ordered-list marker ("1. ", "2) ")."""
    line_start = text.rfind("\n", 0, start) + 1
    if text[line_start:start].strip():
        return False  # not the first non-whitespace content on its line
    return bool(_LIST_MARKER_TAIL_RE.match(text, end))


def _is_glued_to_letter(text: str, start: int, end: int) -> bool:
    """True if the bare match at [start:end) has a letter immediately before or after it.

    No space means the digits are part of a token, not a number in prose --
    tenor/frequency shorthand (30Y, 18M), CMS leg labels (CMS30, CMS2),
    curve-slope shorthand (2s5s, 5s10s, 10s30s), day-count conventions
    (ACT/365F) all glue digits directly to letters (Ticket T9c item 1a).
    """
    before = text[start - 1] if start > 0 else ""
    after = text[end] if end < len(text) else ""
    return bool(_LETTER_RE.match(before) or _LETTER_RE.match(after))


def extract_numbers(text: str) -> list[ExtractedNumber]:
    """Extract every quantitative number from `text`, tagged with its inferred unit.

    See this module's docstring for the extraction rules and their known limitations.
    """
    date_spans = [m.span() for m in _ISO_DATE_RE.finditer(text)]
    date_spans += [m.span() for m in _PROSE_DATE_RE.finditer(text)]
    ratio_spans = [m.span() for m in _RATIO_COMPOSITE_RE.finditer(text)]
    ratio_spans += [m.span() for m in _YEAR_RANGE_RE.finditer(text)]

    results: list[ExtractedNumber] = []
    for match in _NUMBER_RE.finditer(text):
        kind = match.lastgroup
        start, end = match.span()

        if kind == "bare":
            if _is_glued_to_letter(text, start, end):
                continue
            if any(ds <= start < de for ds, de in date_spans):
                continue
            if any(rs <= start < re_ for rs, re_ in ratio_spans):
                continue
            if _is_list_marker(text, start, end):
                continue

        value = float(match.group(kind).replace(",", ""))
        context = text[max(0, start - 30) : min(len(text), end + 30)]
        results.append(
            ExtractedNumber(
                value=value,
                unit=_UNIT_BY_GROUP[kind],
                raw=match.group(),
                context=context,
                has_unit_marker=kind != "bare",
            )
        )
    return results


#: A number's provenance classification (Ticket T9b P2 instrumentation; "matched_assumption"
#: added Ticket T10a for the system_v2.md assumption convention -- see classify_numbers).
#: "matched_key_number": restates a note.key_numbers value with a real source_tool_call.
#: "matched_assumption": restates a note.key_numbers value whose source_tool_call is the
#:   literal sentinel "assumption" (system_v2.md's C1 fix: an assumed default, e.g. an
#:   unspecified leverage/floor/cap/notional/rho, registered with no real tool call behind
#:   it because none exists -- still a supported number, not a D1 violation, but tagged
#:   separately so a human reading --provenance-debug can tell "sourced from a tool" apart
#:   from "sourced from a documented assumption").
#: "matched_query": restates a number given in the case's own query instead.
#: "unsupported": none of the above -- a D1 violation.
Classification = (
    str  # Literal["matched_key_number", "matched_assumption", "matched_query", "unsupported"]
)

#: Sentinel `NumberedClaim.source_tool_call` value for an assumed default with no real
#: tool call behind it (system_v2.md's Assumption policy). Recognized here so
#: classify_numbers can report "matched_assumption" instead of lumping it into
#: "matched_key_number" -- the two mean different things even though both count as
#: supported for grade_provenance's score/pass computation.
ASSUMPTION_SOURCE_TOOL_CALL = "assumption"


#: 1 pct == 100 bp -- fixed conversion factor for the pct/bp equivalence
#: check in `_matches_any` (Ticket T9c item 2c). "0.39%" and "39bp" are the
#: same figure written in two units, not two independent numbers.
_PCT_BP_FACTOR = 100.0


def _pct_bp_equivalent(value: float, unit: str) -> tuple[float, str] | None:
    """The (value, unit) `value`/`unit` would be if expressed in the other pct/bp unit.

    Returns None for any unit other than "pct"/"bp" -- there's no equivalent
    conversion for ratio/eur numbers.
    """
    if unit == "pct":
        return value * _PCT_BP_FACTOR, "bp"
    if unit == "bp":
        return value / _PCT_BP_FACTOR, "pct"
    return None


def _matches_any(
    number: ExtractedNumber,
    universe: list[tuple[float, str]],
    *,
    allow_bare_any_unit: bool = False,
) -> bool:
    """True if `number` restates some (value, unit) pair in `universe`, within tolerance.

    Three passes, each widening on a real false-positive family found by the
    T9c trace audit (see this module's docstring):
    1. Same unit, within that unit's rounding tolerance -- the original rule.
    2. pct/bp equivalence (item 2c): converts `number` to its pct/bp opposite
       and retries with the converted unit's own tolerance, so "39bp" matches
       a "0.39%" key_number and vice versa.
    3. `allow_bare_any_unit` (item 2a, `classify_numbers` only sets this for
       the `key_numbers` universe): a bare number (no %, bp, x, or EUR
       marker -- see `ExtractedNumber.has_unit_marker`) also matches on value
       alone, ignoring unit, with the "ratio" tolerance -- a markdown table
       cell that dropped its unit still restates the value.
    """
    tolerance = _ROUNDING_TOLERANCE_ABS[number.unit]
    if any(
        unit == number.unit and abs(value - number.value) <= tolerance for value, unit in universe
    ):
        return True

    equivalent = _pct_bp_equivalent(number.value, number.unit)
    if equivalent is not None:
        equiv_value, equiv_unit = equivalent
        equiv_tolerance = _ROUNDING_TOLERANCE_ABS[equiv_unit]
        if any(
            unit == equiv_unit and abs(value - equiv_value) <= equiv_tolerance
            for value, unit in universe
        ):
            return True

    if allow_bare_any_unit and not number.has_unit_marker:
        ratio_tolerance = _ROUNDING_TOLERANCE_ABS["ratio"]
        if any(abs(value - number.value) <= ratio_tolerance for value, _unit in universe):
            return True

    return False


def classify_numbers(
    case: EvalCase, note: DeskNote
) -> list[tuple[ExtractedNumber, Classification]]:
    """Classify every number extracted from `note.thesis` + `note.analysis` (T9b P2).

    This is `grade_provenance`'s matching logic, split out and made
    inspectable so `--provenance-debug` (evals/run.py) and `grade_provenance`
    itself share one implementation instead of two copies that could drift.
    Checks `note.key_numbers` before `case.query` so a number that happens to
    appear in both is reported as the more informative "matched_key_number"
    (or "matched_assumption"). Within `key_numbers`, real tool-sourced claims
    are checked before assumption-sourced ones (Ticket T10a): a value that
    happens to coincide with both is reported as the more informative
    "matched_key_number" rather than "matched_assumption". The unit-agnostic
    bare-number pass (`_matches_any`'s `allow_bare_any_unit`, Ticket T9c item
    2a) is only enabled for `key_numbers` -- a bare query number's unit is
    never ambiguous the way a stripped-down table cell's is.
    """
    tool_sourced_universe = [
        (c.value, c.unit)
        for c in note.key_numbers
        if c.source_tool_call != ASSUMPTION_SOURCE_TOOL_CALL
    ]
    assumption_universe = [
        (c.value, c.unit)
        for c in note.key_numbers
        if c.source_tool_call == ASSUMPTION_SOURCE_TOOL_CALL
    ]
    query_universe = [(n.value, n.unit) for n in extract_numbers(case.query)]

    classified = []
    for number in extract_numbers(f"{note.thesis}\n\n{note.analysis}"):
        if _matches_any(number, tool_sourced_universe, allow_bare_any_unit=True):
            classification = "matched_key_number"
        elif _matches_any(number, assumption_universe, allow_bare_any_unit=True):
            classification = "matched_assumption"
        elif _matches_any(number, query_universe):
            classification = "matched_query"
        else:
            classification = "unsupported"
        classified.append((number, classification))
    return classified


def grade_provenance(case: EvalCase, note: DeskNote) -> GraderResult:
    """Grade D1's provenance rule against `note.thesis` + `note.analysis`.

    A number is "supported" if it matches (within rounding) a
    `note.key_numbers` value of the same unit, or a number appearing in
    `case.query` of the same unit. Everything else is an unsupported_number
    violation. `score` is the fraction of extracted numbers that are
    supported (1.0 if none were found at all).
    """
    classified = classify_numbers(case, note)
    if not classified:
        return GraderResult(
            name="provenance",
            passed=True,
            score=1.0,
            details=["no numbers found in thesis/analysis"],
        )

    violations = [n for n, classification in classified if classification == "unsupported"]
    score = (len(classified) - len(violations)) / len(classified)

    if violations:
        details = [
            f"unsupported_number: {v.raw!r} (unit={v.unit}) in context: ...{v.context}..."
            for v in violations
        ]
    else:
        details = [f"all {len(classified)} extracted number(s) supported"]

    return GraderResult(name="provenance", passed=not violations, score=score, details=details)


def format_debug_dump(case: EvalCase, note: DeskNote) -> str:
    """Human-readable per-number classification dump for `--provenance-debug` (T9b P2).

    Lists every number `extract_numbers` finds in `note.thesis` +
    `note.analysis`, its inferred unit, its classification
    (matched_key_number / matched_assumption / matched_query / unsupported),
    and the surrounding text -- so a human can audit real D1 violations vs. regex-extraction
    artifacts (tenor shorthand slipping through, a dropped "%" sign, ...)
    before deciding whether to fix the regex, the D1 rule, or the system
    prompt. Deliberately not machine-parsed elsewhere -- this is for reading,
    not for another grader to consume.
    """
    classified = classify_numbers(case, note)
    lines = [f"provenance debug: case={case.id!r} ({len(classified)} number(s) extracted)", ""]
    if not classified:
        lines.append("(no numbers found in thesis/analysis)")
        return "\n".join(lines)

    for number, classification in classified:
        lines.append(f"- {number.raw!r} (unit={number.unit}) -> {classification}")
        lines.append(f"    context: ...{number.context}...")
    return "\n".join(lines)


#: Remaining `unsupported_number` categories, confirmed by a Ticket T9c regrade of a
#: fresh live run over lookup_estr_zero_rates_multi_tenor,
#: pricing_steepener_reference_demo, and pricing_steepener_coupon_decomposition_witness
#: after the item 1/2 fixes above landed (evals/runs/20260709T151356Z). These are D1
#: doing its job, not grader bugs -- BLUEPRINT.md/CLAUDE.md's cue to fix the *prompt*
#: (Ticket T10), not extraction/matching here. Ticket T10a (system_v2.md) is that prompt
#: fix for items 1/2/3/4 below (prompts/CHANGELOG.md has the mapping); this grader's half
#: of items 1/2 is the "matched_assumption" classification and ASSUMPTION_SOURCE_TOOL_CALL
#: above, which only *recognizes* a claim the model chooses to register -- whether v2
#: actually gets the model to register more of them is an empirical eval question, not
#: something this grader can force, and is exactly what the T10a scorecard measures:
#:
#: 1. Assumed defaults restated in prose but never registered as a key_numbers claim
#:    or given in the query -- e.g. pricing_steepener_reference_demo's query never
#:    specifies leverage/floor/cap, so the model's own desk-standard default ("4x
#:    leverage, 0%/6% floor/cap", BLUEPRINT.md §5.2) has nowhere to restate from.
#:    Fix: the prompt should tell the model to add every assumed default it states to
#:    key_numbers, not just to `assumptions`.
#: 2. Tool-output figures restated in prose or a markdown table without being added
#:    to key_numbers -- SABR beta/rho/nu, discount factors, CMS annuities. The
#:    fixed value is real and tool-sourced, but classify_numbers has nothing in
#:    key_numbers to match it against. Fix: same as above, or a prompt instruction
#:    to not print a raw tool-output table at all if its cells won't be registered.
#: 3. Genuine arithmetic the model performed on tool outputs and stated, with or
#:    without showing its formula (curve-segment differences, leveraged sums,
#:    decomposition breakdowns, percentage splits) -- this is D1's central target,
#:    the canonical "4 x 0.389% = 1.556%" case in this module's opening docstring.
#:    Not a bug to fix; a correct catch. Fix (T10): a tool for the specific
#:    decomposition, or an explicit instruction to state the derivation is
#:    unavailable rather than compute it inline.
#: 4. Model-invented hypothetical/placeholder values used as a reasoning device,
#:    never tool-sourced and never meant to be a claim -- a counterfactual ("vs.
#:    rho=0") or a placeholder extreme (floor=-99%/cap=99% to simulate "no
#:    floor/cap" in prose without an actual tool call at those strikes). Same
#:    fix direction as #1/#2 if the placeholder was in fact used in a real tool
#:    call (then it's a tool-call argument, not a derivation); otherwise a prompt
#:    instruction against inventing illustrative numbers not backed by a call.
#:
#: Separately, this same regrade surfaced extraction gaps this ticket deliberately
#: did NOT fix (not in its scope -- item 1's exclusion list is letter-glued numbers
#: and colon-ratio composites only): a number hyphen-glued to a word ("20-year",
#: no letter directly touching the digits so the item-1a check doesn't fire), a
#: markdown heading number with a space before it ("Piece 2"), and the literal "0"
#: inside a max(...,0) floor-function formula. These read as false positives in a
#: debug dump but are genuinely out of this ticket's item 1/2 scope (CLAUDE.md rule
#: 1) -- worth a follow-up ticket if they recur often enough to matter.
