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
  the "bare" case (see below).
- A bare number (no %, bp, x, or EUR marker) is excluded when it is
  immediately followed by a tenor unit letter (Y/M/W/D, e.g. the "30" of
  "30Y", the "18" of "18M") -- financial tenor shorthand, not a quantity --
  and when it falls inside a whole `YYYY-MM-DD` ISO date token (all three
  components are excluded, not just the year). A standalone 4-digit number
  that merely looks like a year but isn't part of an ISO date (e.g. "the
  year 2026") is NOT excluded and must be independently supported.
- Markdown ordered-list markers ("1. ", "2) ") are excluded only when the
  digits are the first non-whitespace content on their line; a list marker
  embedded mid-sentence is not recognized as such.
- Every other bare number (no recognized suffix) is tagged unit="ratio".
  This is deliberately permissive for correlations/leverage figures, but it
  also means a pct-unit key_numbers value restated without its "%" sign
  will NOT match a pct check and will surface as unsupported -- treated as
  correct behavior (a dropped unit is exactly the kind of slip this grader
  exists to catch), not a bug.
- A comma-grouped amount with no "EUR" prefix (e.g. a notional written as
  "10,000,000" rather than "EUR 10,000,000") is tagged unit="ratio", not
  "eur"; it will only match a support source that also omits the prefix.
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

_TENOR_SUFFIX_RE = re.compile(r"[YMWD]", re.IGNORECASE)
_ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_LIST_MARKER_TAIL_RE = re.compile(r"[.)]\s")

_UNIT_BY_GROUP = {"eur": "eur", "pct": "pct", "bp": "bp", "mult": "ratio", "bare": "ratio"}


@dataclass(frozen=True)
class ExtractedNumber:
    """One quantitative number found in prose, with its inferred unit and surrounding text."""

    value: float
    unit: str
    raw: str
    context: str


def _is_list_marker(text: str, start: int, end: int) -> bool:
    """True if the bare match at [start:end) is a markdown ordered-list marker ("1. ", "2) ")."""
    line_start = text.rfind("\n", 0, start) + 1
    if text[line_start:start].strip():
        return False  # not the first non-whitespace content on its line
    return bool(_LIST_MARKER_TAIL_RE.match(text, end))


def extract_numbers(text: str) -> list[ExtractedNumber]:
    """Extract every quantitative number from `text`, tagged with its inferred unit.

    See this module's docstring for the extraction rules and their known limitations.
    """
    date_spans = [m.span() for m in _ISO_DATE_RE.finditer(text)]

    results: list[ExtractedNumber] = []
    for match in _NUMBER_RE.finditer(text):
        kind = match.lastgroup
        start, end = match.span()

        if kind == "bare":
            if _TENOR_SUFFIX_RE.match(text, end):
                continue
            if any(ds <= start < de for ds, de in date_spans):
                continue
            if _is_list_marker(text, start, end):
                continue

        value = float(match.group(kind).replace(",", ""))
        context = text[max(0, start - 30) : min(len(text), end + 30)]
        results.append(
            ExtractedNumber(
                value=value, unit=_UNIT_BY_GROUP[kind], raw=match.group(), context=context
            )
        )
    return results


#: A number's provenance classification (Ticket T9b P2 instrumentation).
#: "matched_key_number": restates a note.key_numbers value (within rounding).
#: "matched_query": restates a number given in the case's own query instead.
#: "unsupported": neither -- a D1 violation.
Classification = str  # Literal["matched_key_number", "matched_query", "unsupported"]


def _matches_any(number: ExtractedNumber, universe: list[tuple[float, str]]) -> bool:
    tolerance = _ROUNDING_TOLERANCE_ABS[number.unit]
    return any(
        unit == number.unit and abs(value - number.value) <= tolerance for value, unit in universe
    )


def classify_numbers(
    case: EvalCase, note: DeskNote
) -> list[tuple[ExtractedNumber, Classification]]:
    """Classify every number extracted from `note.thesis` + `note.analysis` (T9b P2).

    This is `grade_provenance`'s matching logic, split out and made
    inspectable so `--provenance-debug` (evals/run.py) and `grade_provenance`
    itself share one implementation instead of two copies that could drift.
    Checks `note.key_numbers` before `case.query` so a number that happens to
    appear in both is reported as the more informative "matched_key_number".
    """
    key_numbers_universe = [(c.value, c.unit) for c in note.key_numbers]
    query_universe = [(n.value, n.unit) for n in extract_numbers(case.query)]

    classified = []
    for number in extract_numbers(f"{note.thesis}\n\n{note.analysis}"):
        if _matches_any(number, key_numbers_universe):
            classification = "matched_key_number"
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
    (matched_key_number / matched_query / unsupported), and the surrounding
    text -- so a human can audit real D1 violations vs. regex-extraction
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
