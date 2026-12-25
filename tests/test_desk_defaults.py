"""Offline unit test for deskagent.prompts.desk_defaults (Ticket T10d P6).

A guard against silent drift between this list and prompts/system_v5.md's
own "Assumption policy" wording -- see that module's docstring for why the
two must be kept in sync by hand.
"""

from __future__ import annotations

from deskagent.prompts.desk_defaults import DESK_STANDARD_DEFAULTS, MIRRORS_PROMPT_VERSION


def test_mirrors_prompt_version_is_the_active_system_prompt():
    assert MIRRORS_PROMPT_VERSION == "system_v5"


def test_desk_standard_defaults_match_system_v5_assumption_policy():
    by_label = {d.label: (d.value, d.unit) for d in DESK_STANDARD_DEFAULTS}

    assert by_label["rho (CMS30 vs CMS2)"] == (0.75, "ratio")
    assert by_label["notional"] == (10_000_000.0, "eur")
    assert by_label["leverage"] == (4.0, "ratio")
    assert by_label["floor"] == (0.0, "pct")
    assert by_label["cap"] == (6.0, "pct")
    assert len(DESK_STANDARD_DEFAULTS) == 5
