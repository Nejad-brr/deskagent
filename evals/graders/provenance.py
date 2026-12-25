"""Provenance grader (BLUEPRINT.md §6.3 #3, Ticket T9 decision D1, extended D1.1 by T10c P5,
D1.2 by T13, D1.2 fixed/extended by T18, unit-equivalence widened to ratio by T19).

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

D1.1 (controlled extension, Ticket T10c P5, decided after auditing
evals/runs/20260711T143940Z): a number is ALSO supported if it equals, to
rounding tolerance, the DIFFERENCE of exactly two `note.key_numbers` values
of the same unit (after pct/bp conversion of the difference, if the note
expressed it in the other of that pair). This is deliberately narrow --
subtraction of exactly two terms, nothing else. Products, ratios, and sums
of more than two terms remain forbidden and still classify as
`unsupported`: "the base coupon of 2.446% by ~90bp" (a subtraction of two
coupon key_numbers) is now `matched_derived_delta`, but "4 x 0.389% = 1.556%"
(a product) is still a D1 violation, and so is a three-term combination like
"44.8 + 32.1 = 76.9" even though each individual number might separately be
a restatement of something else. See `classify_numbers` / `_matches_derived_delta`
for the implementation and `grade_provenance` for how this classification is
surfaced (as its own counted category, not folded into the plain
"supported" bucket silently).

D1.2 (trace-provenance check, Ticket T13, fixing a gap an external audit demonstrated):
everything above -- D1 and D1.1 -- only ever checks that a PROSE number restates a
`note.key_numbers` entry. Neither ever asked whether the `key_numbers` entries
themselves are real: a `NumberedClaim` with a fabricated `value` and a plausible-looking
`source_tool_call` (a real tool name that was simply never called with that result, or
never called at all) restates itself trivially and sailed through both D1 and D1.1 at
100%. D1.2 closes that gap by checking `note.key_numbers` directly against the run's own
trace, independent of prose: `find_fabricated_claims` flags any non-assumption claim
whose `value` matches no numeric field in any `tool_call` event's real tool output in the
trace file. This runs only when `grade_provenance` is given a `trace_path` (the runner
always has one; a hand-built unit test that only wants D1/D1.1 behavior may omit it, and
D1.2 is then simply skipped -- see `grade_provenance`'s docstring). See
`docs/decisions/ADR-005-trace-provenance-check.md` for the audit, the fix, and its
documented residual limitation (value coincidence, not tool identity).

D1.2 was itself found to false-positive two ways by a T13 regrade audit (ADR-005's
Limitations #2), both fixed/closed by Ticket T18:
- **Category 1 (derived key_numbers)**: a `key_numbers` entry that is itself the
  registered difference of two other real, traceable `key_numbers` (e.g. "Coupon change
  (scenario - base)") has no raw leaf of its own in any tool result -- only its two
  operands do. Fixed by extending D1.1's derived-delta carve-out to `key_numbers`
  themselves, not just prose -- see `find_fabricated_claims`'s docstring and
  `_directly_traceable_key_numbers`.
- **Category 2 (list truncation)**: `Tracer._summarize`'s `_MAX_LIST_ITEMS=8` cap
  (CLAUDE.md rule 7) truncates a long list-shaped tool result before it reaches the trace
  file, so a real value past the 8th item was invisible to D1.2 even though the model saw
  and correctly cited the tool's real, untruncated response. Fixed by `Tracer.tool_call`
  persisting an untruncated `result_full` field alongside the display-oriented
  `result_summary`; `load_trace_tool_call_numbers` reads `result_full` when present (see
  that function's docstring for the fallback behavior on pre-T18 traces).

Validating the T18 fixes (regrading every committed run) surfaced a third, distinct
false-positive family, closed by Ticket T19: **ratio<->pct/bp equivalence**. A tool
field like SABR's `shift=0.03` (unit="ratio" by this module's bare-number default) is
frequently restated by the model as "3.0%" (pct) -- a completely standard unit
conversion, not a fabrication -- but the equivalence check only ever covered pct<->bp,
never ratio against either. See `_unit_equivalents` (the generalization of the old
pct/bp-only `_pct_bp_equivalent`) for the fix and its documented coincidence-match
trade-off.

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
  prose "D Mon YYYY" or "Mon YYYY" date (e.g. "3 Jul 2026", this repo's valuation-date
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
- "€" is read like "EUR". A minus sign counts whether it is ascii, U+2212 or an
  en dash, before the number or before the currency ("-EUR 28,635"). A loss
  told in words ("loses EUR 28,635") is still read as positive.
- A tenor spelled out with a hyphen ("5-year", "3-month") is excluded like
  "5Y"; "5 years" is not. The query keeps both, and its numbers support either
  sign in the note ("falls 25bp" -> "-25bp"): see `_query_universe`.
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
- A thousands-separated bare number (comma-grouped, "17,315", or
  Python-literal underscore-grouped, "10_000_000" -- both seen in a raw tool
  error/args echo) is excluded from extraction entirely (Ticket T10c P5),
  not merely tagged unit="ratio": these are unreliable to match against
  key_numbers (the model is free to drop/add the separator or the "EUR"
  prefix) and this run's audit found only false positives from trying. An
  "EUR 100m"/"EUR 10mm" magnitude-suffixed amount is excluded the same way,
  for a different reason -- the numeric group alone ("100"/"10") is not the
  real magnitude (see `_EUR_MAGNITUDE_SUFFIX_RE`).
- A bare calendar-year range with no "year(s)" anchor word ("the 2026-2028
  period", en-dash or hyphen, both sides a 19xx/20xx-looking 4-digit number)
  is excluded the same way the "year(s)"-anchored range above is (Ticket
  T10c P5) -- one derived range, not two independent quantities.

Matching (`classify_numbers` / `_matches_any`), beyond plain same-unit,
within-tolerance comparison -- both added in Ticket T9c after auditing
real `--provenance-debug` output for false positives that were matching
bugs, not real D1 violations:
- ratio/pct/bp equivalence: a bp-unit number is also checked against pct- and
  ratio-unit key_numbers (and vice versa in every direction) after converting
  via `_UNIT_SCALE`'s fixed 1 ratio = 100 pct = 10,000 bp factors, with that
  side's own rounding tolerance -- "0.39%" and "39bp" (or "167.96bp" and
  "1.6796%") are the same figure written two ways, not an unsupported one
  just because the note picked a different unit than key_numbers did; so is
  a bare "0.03" restating a "3.0%" (or "300bp") key_number (Ticket T19 --
  see `_unit_equivalents`'s docstring for why "ratio" was added later than
  pct/bp, and the coincidence-match risk that widening accepts).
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

import json
import re
from dataclasses import dataclass
from pathlib import Path

from deskagent.core.schema import DeskNote, NumberedClaim
from deskagent.prompts.desk_defaults import DESK_STANDARD_DEFAULTS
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
    (?:(?<!\w)(?P<eur_sign>-))?(?:EUR|€)\s?(?P<eur>-?\d{1,3}(?:,\d{3})*(?:\.\d+)?)
  | (?P<pct>-?\d+(?:\.\d+)?)\s?%
  | (?P<bp>-?\d+(?:\.\d+)?)\s?bp\b
  | (?P<mult>-?\d+(?:\.\d+)?)\s?x\b
  | (?P<bare>-?\d+(?:[,_]\d{3})*(?:\.\d+)?)
    """,
    re.VERBOSE | re.IGNORECASE,
)

#: A typographic minus (U+2212, or the en dash models often type for it) that is a
#: sign: glued to a digit or a currency marker, and not
#: glued to something before it ("5−7", "30Y−2Y" and "+/−5bp" are not negative numbers).
_UNICODE_MINUS_SIGN_RE = re.compile(r"(?<![\w%)/])[\u2212\u2013](?=\d|EUR|\u20ac)")
#: "5-year", "3-month": a tenor spelled out, same non-quantity as "5Y" / "3M".
_HYPHENATED_TENOR_TAIL_RE = re.compile(r"-(?:day|week|month|year)s?\b", re.IGNORECASE)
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
#: The day is optional: "Jul 2026 - Jul 2031" gives a trade's dates, not quantities.
_PROSE_DATE_RE = re.compile(
    rf"\b(?:\d{{1,2}}[\s-]+)?{_MONTH_ABBR_RE}[a-z]*\.?[\s-]+\d{{4}}\b", re.IGNORECASE
)
#: "19 December" without a year. Case-sensitive, so "10 may rise" keeps its number.
_DAY_MONTH_RE = re.compile(
    r"\b\d{1,2}[\s-]+(?:January|February|March|April|May|June|July|August|September|October"
    r"|November|December|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\b"
)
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
#: A bare calendar-year range with no "year(s)" anchor word at all ("the
#: 2026-2028 period", "the 2031–2033 window", en-dash or hyphen) -- Ticket
#: T10c P5's residual exclusion: the existing _YEAR_RANGE_RE above only fires
#: next to a literal "year(s)" token, so it missed this shape entirely in the
#: audited run (both endpoints logged as separate unsupported_number bare
#: "ratio" violations). Restricted to a 19xx/20xx-looking pair on both sides
#: so a genuine numeric range (e.g. "100-200 bp") is not swallowed by
#: accident.
_YEAR_EN_DASH_RANGE_RE = re.compile(r"\b(?:19|20)\d{2}\s?[-–]\s?(?:19|20)\d{2}\b")
#: "EUR 100m" / "EUR 10mm" -- bond-desk shorthand for "million" (Ticket T10c
#: P5). `_NUMBER_RE`'s `eur` group only captures the numeric part ("100",
#: "10"), silently dropping the magnitude suffix -- the resulting claim is a
#: guaranteed-wrong value (100 or 10, not 100,000,000 or 10,000,000)
#: extracted from what was never meant to be a bare EUR amount. Excluded the
#: same way a tenor-glued bare number is, rather than taught to multiply by
#: 1e6, since D1.1's scope is the derived-delta rule, not magnitude parsing.
_EUR_MAGNITUDE_SUFFIX_RE = re.compile(r"mm?\b", re.IGNORECASE)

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


def extract_numbers(text: str, *, keep_hyphenated_tenors: bool = False) -> list[ExtractedNumber]:
    """Extract every quantitative number from `text`, tagged with its inferred unit.

    `keep_hyphenated_tenors` keeps the 5 of "5-year": see `_query_universe`.

    See this module's docstring for the extraction rules and their known limitations.
    """
    date_spans = [m.span() for m in _ISO_DATE_RE.finditer(text)]
    date_spans += [m.span() for m in _PROSE_DATE_RE.finditer(text)]
    date_spans += [m.span() for m in _DAY_MONTH_RE.finditer(text)]
    ratio_spans = [m.span() for m in _RATIO_COMPOSITE_RE.finditer(text)]
    ratio_spans += [m.span() for m in _YEAR_RANGE_RE.finditer(text)]
    ratio_spans += [m.span() for m in _YEAR_EN_DASH_RANGE_RE.finditer(text)]

    results: list[ExtractedNumber] = []
    # One character for one: offsets into `signed` are offsets into `text`.
    signed = _UNICODE_MINUS_SIGN_RE.sub("-", text)
    for match in _NUMBER_RE.finditer(signed):
        kind = match.lastgroup
        start, end = match.span()
        raw = text[start:end]

        if kind == "bare":
            if _is_glued_to_letter(text, start, end):
                continue
            if not keep_hyphenated_tenors and _HYPHENATED_TENOR_TAIL_RE.match(text, end):
                continue
            if any(ds <= start < de for ds, de in date_spans):
                continue
            if any(rs <= start < re_ for rs, re_ in ratio_spans):
                continue
            if _is_list_marker(text, start, end):
                continue
            if "," in raw or "_" in raw:
                # Thousands-separated (comma or Python-literal underscore) --
                # excluded, not just tagged, per Ticket T10c P5: a grouped
                # notional/context figure like "17,315" or "10_000_000" is
                # unreliable to match reliably against key_numbers (the model
                # is free to drop or add the separator), and this run's audit
                # found only false positives from trying.
                continue

        if kind == "eur" and _EUR_MAGNITUDE_SUFFIX_RE.match(text, end):
            # "EUR 100m" / "EUR 10mm" -- see _EUR_MAGNITUDE_SUFFIX_RE's
            # comment: the numeric group alone ("100", "10") is not the real
            # magnitude, so it is excluded rather than extracted wrong.
            continue

        value = float(match.group(kind).replace(",", "").replace("_", ""))
        if match.group("eur_sign"):
            value = -value
        context = text[max(0, start - 30) : min(len(text), end + 30)]
        results.append(
            ExtractedNumber(
                value=value,
                unit=_UNIT_BY_GROUP[kind],
                raw=raw,
                context=context,
                has_unit_marker=kind != "bare",
            )
        )
    return results


#: A number's provenance classification (Ticket T9b P2 instrumentation; "matched_assumption"
#: added Ticket T10a for the system_v2.md assumption convention -- see classify_numbers).
#: "matched_key_number": the prose number restates a note.key_numbers value whose
#:   source_tool_call is not the "assumption" sentinel below. CORRECTION (Ticket T13):
#:   an earlier version of this line claimed this label meant the claim had "a real
#:   source_tool_call" -- that was false, and was exactly the gap an external audit
#:   found (see ADR-005): this classification only ever checks that the *value* equals
#:   some key_numbers entry and that entry's source_tool_call isn't literally the string
#:   "assumption". It never confirms source_tool_call names a tool actually dispatched in
#:   the run, nor that the tool's result actually produced this value -- a fully
#:   fabricated key_numbers entry with an invented value and a plausible tool name
#:   classifies here and reads as "supported". That verification now exists, but lives
#:   separately from this classification: `find_fabricated_claims`, checked directly
#:   against note.key_numbers and the run's trace, wired into `grade_provenance` via its
#:   `trace_path` parameter (D1.2, see this module's opening docstring).
#: "matched_assumption": restates a note.key_numbers value whose source_tool_call is the
#:   literal sentinel "assumption" (system_v2.md's C1 fix: an assumed default, e.g. an
#:   unspecified leverage/floor/cap/notional/rho, registered with no real tool call behind
#:   it because none exists -- still a supported number, not a D1 violation, but tagged
#:   separately so a human reading --provenance-debug can tell "sourced from a tool" apart
#:   from "sourced from a documented assumption").
#: "matched_query": restates a number given in the case's own query instead.
#: "matched_derived_delta": restates the difference of exactly two note.key_numbers
#:   values of the same unit, converted to this number's unit if needed (D1.1, Ticket
#:   T10c P5) -- e.g. "the coupon rises ~90bp" when key_numbers has a base and a
#:   scenario coupon 90bp apart. Still supported for grade_provenance's score/pass
#:   computation, but tagged separately (its own counted category, see grade_provenance)
#:   since it is a narrow, deliberate carve-out, not a plain restatement.
#: "unsupported": none of the above -- a D1 violation.
Classification = (
    str  # Literal["matched_key_number", "matched_assumption", "matched_query",
    #              "matched_derived_delta", "unsupported"]
)

#: Sentinel `NumberedClaim.source_tool_call` value for an assumed default with no real
#: tool call behind it (system_v2.md's Assumption policy). Recognized here so
#: classify_numbers can report "matched_assumption" instead of lumping it into
#: "matched_key_number" -- the two mean different things even though both count as
#: supported for grade_provenance's score/pass computation.
ASSUMPTION_SOURCE_TOOL_CALL = "assumption"


#: Fixed-scale unit family for provenance equivalence checks (pct/bp, Ticket T9c item
#: 2c; extended to ratio, Ticket T19): every pair in {"ratio", "pct", "bp"} is a
#: constant multiple of every other -- 1 ratio == 100 pct == 10,000 bp. "0.39%" and
#: "39bp" are the same figure written in two units, not two independent numbers, and so
#: is a tool's `shift=0.03` (ratio, `_UNIT_BY_GROUP`'s bare-number default) restated as
#: "3.0%" or "300bp". `eur` has no fixed relationship to any of these and is
#: deliberately absent -- there is no scale factor between a EUR amount and a
#: rate/ratio, so no conversion is invented for it.
_UNIT_SCALE: dict[str, float] = {"ratio": 1.0, "pct": 100.0, "bp": 10_000.0}


def _unit_equivalents(value: float, unit: str) -> list[tuple[float, str]]:
    """Every OTHER convertible unit's equivalent representation of `value` (given `unit`).

    Ticket T19: generalizes the original pct<->bp-only conversion (Ticket T9c item 2c)
    to the full {"ratio", "pct", "bp"} family via `_UNIT_SCALE` -- closes a gap a T18
    regrade found (`evals/DIAGNOSIS_20260713.md`): a tool's `shift=0.03` (ratio)
    restated by the model as "3.0%" (pct) was invisible to both D1's prose matching and
    D1.2's trace check, since neither equivalence checked ratio against pct/bp, only pct
    against bp. Returns `[]` for `unit not in _UNIT_SCALE` (i.e. "eur").

    Coincidence-match risk (documented, not overlooked -- judged acceptable, see below):
    "ratio" is this grader's bare-number catch-all (`_UNIT_BY_GROUP`'s "bare" default),
    used for leverage, correlation, discount factors, and any unlabeled table cell
    alike -- unlike pct/bp, which are (almost) always the same *kind* of quantity (a
    rate or spread) just scaled differently, "ratio" numbers span many unrelated
    quantity types. Widening ratio<->pct/bp equivalence therefore widens the
    coincidence-match surface more than the original pct<->bp equivalence did: e.g. a
    correlation rho=0.75 (ratio) is now also checked against a 75%/7500bp key_number,
    which could coincidentally exist for an unrelated reason. Accepted because (a) it
    only ever turns a stricter classification (`unsupported`/`fabricated`) into a looser
    one (`supported`/not-fabricated) -- the failure mode is a false negative (a real
    problem going uncaught), never a false new failure, matching every other tolerance
    widening this module already makes (ADR-005's "permissive in the direction of not
    accusing a real claim" principle); and (b) the numeric grader (D2,
    `evals/graders/numeric.py`) independently checks the claimed VALUE against the
    fixture, so a coincidental provenance match here cannot let a wrong NUMBER pass the
    suite, only a wrong *classification* of an already-correct number's source.
    """
    if unit not in _UNIT_SCALE:
        return []
    base_value = value / _UNIT_SCALE[unit]
    return [
        (base_value * scale, other_unit)
        for other_unit, scale in _UNIT_SCALE.items()
        if other_unit != unit
    ]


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
    2. ratio/pct/bp equivalence (item 2c, extended ratio<->pct/bp by Ticket T19):
       converts `number` to each of its other convertible-unit representations and
       retries with the converted unit's own tolerance, so "39bp" matches a "0.39%"
       key_number, and a bare "0.03" matches a "3.0%" (or "300bp") key_number, and
       vice versa in both cases.
    3. `allow_bare_any_unit` (item 2a, `classify_numbers` only sets this for
       the `key_numbers` universe): a bare number (no %, bp, x, or EUR
       marker -- see `ExtractedNumber.has_unit_marker`) also matches on value
       alone, ignoring unit, with the "ratio" tolerance -- a markdown table
       cell that dropped its unit still restates the value, also when rounded to
       fewer decimals (`_is_rounded_restatement`).
    """
    tolerance = _ROUNDING_TOLERANCE_ABS[number.unit]
    if any(
        unit == number.unit and abs(value - number.value) <= tolerance for value, unit in universe
    ):
        return True

    for equiv_value, equiv_unit in _unit_equivalents(number.value, number.unit):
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
        if any(_is_rounded_restatement(number, value) for value, _unit in universe):
            return True

    return False


def _is_rounded_restatement(number: ExtractedNumber, value: float) -> bool:
    """True if a bare `number` is `value` rounded to the decimals the note shows.

    A table column headed "bp" writes 44.8 for a registered 44.78, further away than the
    flat ratio tolerance allows. Single digits are left out: a "5" in prose is within
    rounding of too many registered values to be evidence of anything.
    """
    decimals = len(number.raw.partition(".")[2])
    if decimals == 0 and abs(number.value) < 10:
        return False
    return abs(value - number.value) <= 0.5 * 10**-decimals + 1e-9


def _delta_candidates(
    pair_unit: str, value_i: float, value_j: float, target_unit: str
) -> list[float]:
    """Signed difference of two `pair_unit`-valued numbers, expressed in `target_unit`.

    Returns both `value_i - value_j` and its negation (D1.1 doesn't require a
    particular sign convention -- "the coupon rises ~90bp" and a literal
    "-90bp" both restate the same magnitude) when `pair_unit == target_unit`
    -- a plain same-unit subtraction, no conversion needed. When they differ,
    only a ratio/pct/bp conversion (Ticket T19; was pct/bp-only, Ticket T9c)
    of the DIFFERENCE (not of `value_i`/`value_j` individually) is attempted,
    matching D1.1's "difference of two key_numbers of the same unit, after
    unit conversion" wording. Returns an empty list if no conversion applies
    (e.g. `pair_unit="eur"`, `target_unit="bp"` -- there's no fixed factor
    between a EUR amount and a rate/ratio).
    """
    delta = value_i - value_j
    if pair_unit == target_unit:
        return [delta, -delta]
    for equiv_value, equiv_unit in _unit_equivalents(delta, pair_unit):
        if equiv_unit == target_unit:
            return [equiv_value, -equiv_value]
    return []


def _value_is_derived_delta(value: float, unit: str, key_numbers: list[tuple[float, str]]) -> bool:
    """True if `value` (given `unit`) is the difference of exactly two `key_numbers` entries.

    Core of D1.1's derived-delta rule, factored out of `_matches_derived_delta` (Ticket
    T18) so it can be shared by two callers that need the identical "difference of two
    same-unit entries, pct/bp conversion allowed" logic against two different kinds of
    universe: `_matches_derived_delta` below (a *prose* `ExtractedNumber` against the
    note's full `key_numbers`) and `find_fabricated_claims`'s `_key_number_is_derived_delta`
    (a *key_numbers claim itself* against the subset of `key_numbers` already confirmed
    traceable -- see that function's docstring for why the universe differs). Only ever
    combines TWO distinct entries by subtraction -- never a sum of more than two terms, a
    product, or a ratio (BLUEPRINT.md §6.3 D1.1 keeps all three forbidden). O(n^2) in the
    number of key_numbers, which is small (single digits to low tens) for every case in
    this suite.
    """
    tolerance = _ROUNDING_TOLERANCE_ABS[unit]
    for i in range(len(key_numbers)):
        value_i, unit_i = key_numbers[i]
        for j in range(i + 1, len(key_numbers)):
            value_j, unit_j = key_numbers[j]
            if unit_i != unit_j:
                continue
            for candidate in _delta_candidates(unit_i, value_i, value_j, unit):
                if abs(candidate - value) <= tolerance:
                    return True
    return False


def _matches_derived_delta(number: ExtractedNumber, key_numbers: list[tuple[float, str]]) -> bool:
    """True if `number` restates the difference of exactly two `key_numbers` entries (D1.1).

    `key_numbers` is the note's full key_numbers list (tool-sourced and
    assumption-sourced together -- D1.1 doesn't distinguish the two the way the plain-
    restatement passes above do, since either kind of registered value is a legitimate
    term for a delta). See `_value_is_derived_delta` for the shared matching logic.
    """
    return _value_is_derived_delta(number.value, number.unit, key_numbers)


def _flatten_numeric_leaves(value: object) -> list[float]:
    """Recursively collect every int/float leaf of a JSON-decoded dict/list/scalar.

    `bool` is excluded even though `isinstance(True, int)` is true in Python --
    a tool result's boolean field (there are none today, but nothing rules one
    out) is not a candidate provenance value. Used only by
    `load_trace_tool_call_numbers` below, on a `tool_call` event's already
    JSON-decoded `result_full` (or, for a pre-T18 trace, `result_summary`) dict.
    """
    if isinstance(value, bool):
        return []
    if isinstance(value, int | float):
        return [float(value)]
    if isinstance(value, dict):
        return [leaf for v in value.values() for leaf in _flatten_numeric_leaves(v)]
    if isinstance(value, list):
        return [leaf for v in value for leaf in _flatten_numeric_leaves(v)]
    return []


def load_trace_tool_call_numbers(trace_path: Path) -> list[float]:
    """Every numeric leaf found in `trace_path`'s `tool_call` events' real tool output.

    D1.2 (Ticket T13): this is the ground truth `find_fabricated_claims` checks
    `note.key_numbers` values against. Reads the JSONL trace `deskagent.tracing.tracer.Tracer`
    wrote during the run (or a hand-built one in a test) directly -- no re-execution, no
    Tracer import, just `json.loads` per line, matching how `evals/run.py`'s own
    `_last_run_end_event`/`_tool_call_names` already read trace files. Deliberately scoped
    to each `tool_call` event's result, NOT its `args`: an argument is a request the model
    made, not a number a tool produced, and D1.2's whole point is verifying `key_numbers`
    values came from a tool's output. A malformed or missing line is skipped, not raised
    (mirrors `_last_run_end_event`'s blank-line handling) -- one bad line must not crash
    grading of an otherwise-usable trace file.

    Reads `result_full` (Ticket T18) when the event has it -- the tool's real,
    untruncated output -- and falls back to `result_summary` (the `_summarize`-capped
    copy, list items beyond `tracer._MAX_LIST_ITEMS` replaced by a `"...<N more items>"`
    string) only for a trace written before T18 added `result_full`, or a hand-built test
    trace that only sets `result_summary`. This fallback is deliberately silent, not a
    warning: a pre-T18 trace regraded today should behave exactly as it did before this
    ticket (same truncation, same false positives on a long list's tail), not start
    failing to load. See ADR-005's T18 addendum -- `result_full` is what actually closes
    the "category 2" false-positive family the ADR documented as a known limitation.
    """
    numbers: list[float] = []
    for line in trace_path.read_text().splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        if event.get("type") != "tool_call":
            continue
        result = event["result_full"] if "result_full" in event else event.get("result_summary")
        numbers.extend(_flatten_numeric_leaves(result))
    return numbers


def _claim_matches_trace(value: float, unit: str, trace_numbers: list[float]) -> bool:
    """True if `value` (given `unit`) appears, within tolerance, among `trace_numbers`.

    Same tolerance table and ratio/pct/bp conversion as `_matches_any`'s same-unit and
    unit-equivalence passes (Ticket T19 widened this from pct/bp-only to also cover
    ratio, e.g. a tool's `shift=0.03` matching a `key_numbers` claim registered as
    "3.0%" -- see `_unit_equivalents`'s docstring for the conversion table and the
    coincidence-match risk this widening accepts) -- but `trace_numbers` are untagged
    plain floats (a tool result field name, e.g. `ca_replication_bp`, encodes its unit
    in the name, not in a form this function can read back out), so there is no unit
    filter on the trace side, only on `value`'s own declared unit and its equivalents.

    This is deliberately permissive in the direction of NOT accusing a real claim
    (documented in ADR-005): if some unrelated tool_call result happens to contain
    the same number for an unrelated reason (e.g. a `compute_ms` timing field that
    coincidentally lands within tolerance of a real claim), that claim is accepted
    as a false negative rather than flagged -- D1.2's goal is catching values that
    appear NOWHERE in the trace, not auditing which specific field a claim came
    from (see this module's D1.2 docstring section for the named residual gap:
    correct value, wrong tool, is not detected).
    """
    tolerance = _ROUNDING_TOLERANCE_ABS[unit]
    if any(abs(n - value) <= tolerance for n in trace_numbers):
        return True

    for equiv_value, equiv_unit in _unit_equivalents(value, unit):
        equiv_tolerance = _ROUNDING_TOLERANCE_ABS[equiv_unit]
        if any(abs(n - equiv_value) <= equiv_tolerance for n in trace_numbers):
            return True

    return False


def _directly_traceable_key_numbers(
    note: DeskNote, trace_numbers: list[float]
) -> list[tuple[float, str]]:
    """`key_numbers` values usable as a delta operand for `find_fabricated_claims` (Ticket T18).

    An assumption-sourced claim is included unconditionally -- it's exempt from the trace
    check by design (a documented desk default with no tool call behind it, not an
    unverified value), so it's as legitimate a delta operand as D1.1 already treats it at
    the prose level (`_matches_derived_delta` uses the same "tool-sourced and
    assumption-sourced together" universe). A non-assumption claim is included only if it
    is itself directly traceable to a `tool_call` result. This is deliberately conservative:
    it prevents one fabricated claim from "explaining" another via a coincidental
    difference (two invented numbers 90 apart would otherwise let each one pass as the
    other's "delta") -- mirrors D1.1's own two-term-only restriction (BLUEPRINT.md §6.3),
    just extended to say the two terms must also be real, not merely present in the note.
    """
    return [
        (c.value, c.unit)
        for c in note.key_numbers
        if c.source_tool_call == ASSUMPTION_SOURCE_TOOL_CALL
        or _claim_matches_trace(c.value, c.unit, trace_numbers)
    ]


def find_fabricated_claims(note: DeskNote, trace_numbers: list[float]) -> list[NumberedClaim]:
    """Every `note.key_numbers` claim whose value matches no tool_call result (D1.2, Ticket T13).

    Skips `source_tool_call == ASSUMPTION_SOURCE_TOOL_CALL` claims -- a documented
    assumed desk default legitimately has no tool call behind it (the same exemption
    `classify_numbers` gives them via `matched_assumption`). Every other claim must
    have its value traceable to *some* `tool_call` event's real output in `trace_numbers`
    (see `load_trace_tool_call_numbers`): this is the check that closes the gap an
    external audit found -- `classify_numbers` above only ever checks that a *prose*
    number restates a `key_numbers` entry; it never checked that the `key_numbers`
    entries themselves are real. A claim that fails this is called "fabricated" rather
    than "unsupported" (D1/D1.1's term) because it is a strictly worse violation: the
    model didn't just fail to cite a tool call, it invented a number and dressed it up
    with a `source_tool_call` that names no real result -- see `grade_provenance`, which
    fails a case on this independently of D1/D1.1's own pass/fail.

    D1.1 derived-delta carve-out (Ticket T18, ADR-005's Limitations #2 category 1): a
    claim not directly traceable is still NOT fabricated if its value is the difference
    of exactly two OTHER `key_numbers` entries that are themselves directly traceable (or
    assumption-sourced) -- see `_directly_traceable_key_numbers`. This mirrors D1.1's
    prose-level "matched_derived_delta" carve-out at the `key_numbers`-registration level:
    a claim like "Coupon change (scenario - base)" = -83.35bp, registered alongside real,
    traceable "Base coupon" / "Scenario coupon" claims 83.35bp apart, is fully accounted
    for by the trace even though -83.35 itself never appears as a raw tool-output leaf.
    The two operands must themselves be traceable (not merely present in the note) so this
    carve-out can't chain two fabricated claims into covering for each other.
    """
    directly_traceable = _directly_traceable_key_numbers(note, trace_numbers)
    fabricated = []
    for claim in note.key_numbers:
        if claim.source_tool_call == ASSUMPTION_SOURCE_TOOL_CALL:
            continue
        if _claim_matches_trace(claim.value, claim.unit, trace_numbers):
            continue
        if _value_is_derived_delta(claim.value, claim.unit, directly_traceable):
            continue
        fabricated.append(claim)
    return fabricated


def _query_universe(case: EvalCase) -> list[tuple[float, str]]:
    """Every number the user gave, usable with either sign.

    A user says "the 2Y falls 25bp" and the note writes "2Y -25bp": the direction was in
    the words. Tool results get no such latitude, their sign is data. A "30-year" in the
    query also supports "30 years" in the note, so hyphenated tenors are kept here.
    """
    numbers = extract_numbers(case.query, keep_hyphenated_tenors=True)
    return [(sign * n.value, n.unit) for n in numbers for sign in (1.0, -1.0)]


def is_supported_by_query(number: ExtractedNumber, case: EvalCase) -> bool:
    """True if `number` restates a number from `case.query` (ratio/pct/bp equivalence included).

    Public (unlike this module's other matching helpers) because
    `evals.graders.refusal.grade_refusal` (Ticket T10c P6) needs exactly this
    one check: a refusal/out-of-scope response has no DeskNote, hence no
    `key_numbers` or assumption universe to check against -- only "did this
    response just echo a number the user already gave" is meaningful for it.
    """
    query_universe = _query_universe(case)
    return _matches_any(number, query_universe)


def is_supported_by_desk_default(number: ExtractedNumber) -> bool:
    """True if `number` restates one of `prompts.desk_defaults.DESK_STANDARD_DEFAULTS`.

    Public for the same reason as `is_supported_by_query` (Ticket T10d P6,
    following T10c P6): a refusal citing "standard defaults -- 4x leverage,
    0% floor, 6% cap, rho=0.75" while explaining what it WOULD price is
    naming the system prompt's own documented convention (`system_v2.md`'s
    Assumption policy), not inventing a pricing figure -- but it's a narrow
    carve-out (five specific values), so it stays a separate check from
    `is_supported_by_query` rather than silently widening what "supported"
    means everywhere.
    """
    universe = [(d.value, d.unit) for d in DESK_STANDARD_DEFAULTS]
    return _matches_any(number, universe)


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
    never ambiguous the way a stripped-down table cell's is. D1.1's
    derived-delta pass (Ticket T10c P5) runs last, after every plain
    restatement pass has failed -- it is the loosest of the checks, so a
    number that's already a direct restatement of something should be
    reported as that, not as a coincidental delta match.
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
    query_universe = _query_universe(case)
    all_key_numbers_universe = [(c.value, c.unit) for c in note.key_numbers]

    classified = []
    for number in extract_numbers(f"{note.thesis}\n\n{note.analysis}"):
        if _matches_any(number, tool_sourced_universe, allow_bare_any_unit=True):
            classification = "matched_key_number"
        elif _matches_any(number, assumption_universe, allow_bare_any_unit=True):
            classification = "matched_assumption"
        elif _matches_any(number, query_universe):
            classification = "matched_query"
        elif _matches_derived_delta(number, all_key_numbers_universe):
            classification = "matched_derived_delta"
        else:
            classification = "unsupported"
        classified.append((number, classification))
    return classified


def grade_provenance(
    case: EvalCase, note: DeskNote, trace_path: Path | None = None
) -> GraderResult:
    """Grade D1/D1.1/D1.2's provenance rules against `note`.

    D1/D1.1 (prose-restatement, unchanged): a number extracted from
    `note.thesis` + `note.analysis` is "supported" if it matches (within
    rounding) a `note.key_numbers` value of the same unit, a number appearing
    in `case.query` of the same unit, or the difference of exactly two
    `note.key_numbers` values of the same unit. Everything else is an
    `unsupported_number` violation. `score` is the fraction of extracted
    numbers that are supported (1.0 if none were found at all) -- D1.2 below
    does not affect `score`, only `passed`.

    D1.2 (trace-provenance, Ticket T13, only runs when `trace_path` is given):
    every `note.key_numbers` claim not exempted by the "assumption" sentinel
    must itself be traceable to some `tool_call` result in the trace at
    `trace_path` -- see `find_fabricated_claims`. A case with at least one
    `fabricated_claim` FAILS this grader regardless of the D1/D1.1 score: an
    invented number dressed up with a plausible `source_tool_call` is a worse
    violation than an un-cited prose number, since it corrupts the one place
    (`key_numbers`) every other check treats as ground truth. `trace_path=None`
    (the default) skips D1.2 entirely -- every pre-T13 caller, and any
    hand-built unit test that only wants to exercise D1/D1.1, is unaffected.
    """
    classified = classify_numbers(case, note)
    violations = [n for n, classification in classified if classification == "unsupported"]
    derived_delta_matches = [
        n for n, classification in classified if classification == "matched_derived_delta"
    ]
    score = (len(classified) - len(violations)) / len(classified) if classified else 1.0

    fabricated_claims: list[NumberedClaim] = []
    checkable_claims = [
        c for c in note.key_numbers if c.source_tool_call != ASSUMPTION_SOURCE_TOOL_CALL
    ]
    if trace_path is not None and checkable_claims:
        # Only reads the trace file when there's actually something in
        # key_numbers to check against it -- a note with no (non-assumption)
        # claims has nothing for D1.2 to flag, so skip the I/O rather than
        # require every trace_path passed in to point at a real file on disk
        # (a hand-built RunResult with an empty-key_numbers note, as several
        # offline tests use, has no trace file at all).
        trace_numbers = load_trace_tool_call_numbers(trace_path)
        fabricated_claims = find_fabricated_claims(note, trace_numbers)

    if not classified:
        details = ["no numbers found in thesis/analysis"]
    elif violations:
        details = [
            f"unsupported_number: {v.raw!r} (unit={v.unit}) in context: ...{v.context}..."
            for v in violations
        ]
    else:
        details = [f"all {len(classified)} extracted number(s) supported"]

    if classified:
        # D1.1's own counted category (Ticket T10c P5) -- kept separate from
        # the summary line above rather than folded into "supported"
        # silently, so a report reader (and this ticket's before/after
        # regrade table) can see exactly how much of a case's provenance
        # score comes from the new, narrower derived-delta rule rather than
        # a plain restatement.
        details.append(
            f"matched_derived_delta: {len(derived_delta_matches)} number(s) supported via D1.1's "
            "derived-delta rule (difference of two key_numbers)"
        )

    if trace_path is not None:
        # D1.2's own counted category (Ticket T13), independent of the prose
        # checks above -- see this function's docstring.
        if fabricated_claims:
            details.extend(
                f"fabricated_claim: {claim.label!r} value={claim.value} unit={claim.unit} "
                f"source_tool_call={claim.source_tool_call!r} matches no tool_call result "
                f"in {trace_path}"
                for claim in fabricated_claims
            )
        else:
            details.append(
                f"trace check: all {len(note.key_numbers)} key_numbers claim(s) traceable to a "
                "tool_call result (or exempt via the assumption sentinel)"
            )

    passed = not violations and not fabricated_claims
    return GraderResult(name="provenance", passed=passed, score=score, details=details)


def format_debug_dump(case: EvalCase, note: DeskNote, trace_path: Path | None = None) -> str:
    """Human-readable per-number classification dump for `--provenance-debug` (T9b P2, T13).

    Lists every number `extract_numbers` finds in `note.thesis` +
    `note.analysis`, its inferred unit, its classification
    (matched_key_number / matched_assumption / matched_query / unsupported),
    and the surrounding text -- so a human can audit real D1 violations vs. regex-extraction
    artifacts (tenor shorthand slipping through, a dropped "%" sign, ...)
    before deciding whether to fix the regex, the D1 rule, or the system
    prompt. Deliberately not machine-parsed elsewhere -- this is for reading,
    not for another grader to consume.

    When `trace_path` is given (Ticket T13), also appends a D1.2 section
    listing every `note.key_numbers` claim `find_fabricated_claims` flags --
    the same check `grade_provenance` fails a case on, surfaced here for
    `--provenance-debug`'s human-auditing use case.
    """
    classified = classify_numbers(case, note)
    lines = [f"provenance debug: case={case.id!r} ({len(classified)} number(s) extracted)", ""]
    if not classified:
        lines.append("(no numbers found in thesis/analysis)")
    else:
        for number, classification in classified:
            lines.append(f"- {number.raw!r} (unit={number.unit}) -> {classification}")
            lines.append(f"    context: ...{number.context}...")

    if trace_path is not None:
        trace_numbers = load_trace_tool_call_numbers(trace_path)
        fabricated = find_fabricated_claims(note, trace_numbers)
        lines.append("")
        lines.append(
            f"D1.2 trace check ({len(note.key_numbers)} key_numbers claim(s), trace={trace_path}):"
        )
        if fabricated:
            for claim in fabricated:
                lines.append(
                    f"  - FABRICATED: {claim.label!r} value={claim.value} unit={claim.unit} "
                    f"source_tool_call={claim.source_tool_call!r} -- matches no tool_call "
                    "result in this trace"
                )
        else:
            lines.append("  - all key_numbers claim(s) traceable (or exempt via assumption)")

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
#:
#: Ticket T10c P5 follow-up (regrade of evals/runs/20260711T143940Z): three more
#: extraction-side false-positive families confirmed and fixed --
#: thousands-separated bare numbers (comma- or underscore-grouped, "17,315" /
#: "10_000_000"), "EUR 100m"/"EUR 10mm" magnitude-suffixed amounts, and a bare
#: calendar-year en-dash range with no "year(s)" anchor ("the 2026-2028 period").
#: Same ticket also added the D1.1 derived-delta classification (see this
#: module's opening docstring and `_matches_derived_delta`) -- a real widening
#: of what counts as supported, not an extraction fix, so it's called out
#: separately from the three exclusions above.
