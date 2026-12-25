"""Desk-standard default parameter values, mirrored from the active system prompt.

Ticket T10d P6: `prompts/system_v5.md`'s "Assumption policy" section tells the
model to fall back to a documented desk-standard value when a required input
(rho, notional, leverage, floor, cap) is unspecified: "Standard defaults
unless context suggests otherwise: `rho` between CMS30 and CMS2 around 0.75,
EUR notional EUR 10,000,000, leverage 4x, floor 0%, cap 6%". A refusal
response citing one of these values while explaining what it WOULD price
(e.g. "a single function call with standard defaults, 4x leverage, 0% floor,
6% cap, rho=0.75") is not inventing a pricing figure -- it's naming the
system's own documented convention.

`evals.graders.refusal.grade_refusal` is the current consumer: it needs a
narrow, centralized carve-out so this doesn't get flagged as an invented
number the way a genuinely fabricated coupon/rate would be. Centralized here
(not duplicated inline in the grader) so there is exactly one place to update
if `system_v5.md`'s own defaults ever change.

Keep this in sync BY HAND with whichever `prompts/system_vN.md` is
`DEFAULT_SYSTEM_PROMPT_PATH` in `core/loop.py` -- CLAUDE.md rule 2 (prompts
are versioned files, never edited in place) means a defaults change always
ships as a new `system_vN+1.md`; update `MIRRORS_PROMPT_VERSION` and this
list together in that same change, not independently of it.
"""

from __future__ import annotations

from dataclasses import dataclass

#: Which prompt version's "Assumption policy" section this list mirrors.
#: Update alongside DESK_STANDARD_DEFAULTS whenever a new system_vN.md
#: changes the desk-standard defaults it documents.
MIRRORS_PROMPT_VERSION = "system_v5"


@dataclass(frozen=True)
class DeskDefault:
    """One desk-standard default value, as stated in the system prompt.

    `value`/`unit` use the same units as `evals.graders.provenance.ExtractedNumber`
    (pct/bp/ratio/eur), so a number extracted from free-form text can be
    compared against this list directly.
    """

    label: str
    value: float
    unit: str


#: system_v5.md's Assumption policy, verbatim: "rho between CMS30 and CMS2
#: around 0.75, EUR notional EUR 10,000,000, leverage 4x, floor 0%, cap 6%".
DESK_STANDARD_DEFAULTS: tuple[DeskDefault, ...] = (
    DeskDefault(label="rho (CMS30 vs CMS2)", value=0.75, unit="ratio"),
    DeskDefault(label="notional", value=10_000_000.0, unit="eur"),
    DeskDefault(label="leverage", value=4.0, unit="ratio"),
    DeskDefault(label="floor", value=0.0, unit="pct"),
    DeskDefault(label="cap", value=6.0, unit="pct"),
)
