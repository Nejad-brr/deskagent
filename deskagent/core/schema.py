"""Output contract for the agent loop: NumberedClaim and DeskNote (BLUEPRINT.md §5.4).

DeskNote.model_json_schema() is the single source of truth for the JSON schema
injected into the system prompt's ``{schema}`` placeholder at message-assembly
time (see core/loop.py). Never hand-copy this schema into prompt text -- if the
model changes, the prompt picks it up automatically on the next run.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class NumberedClaim(BaseModel):
    """One quantitative claim in a DeskNote, traceable to the tool call that produced it.

    Every figure that appears in `DeskNote.analysis` must have a corresponding
    NumberedClaim in `DeskNote.key_numbers` -- this is what makes the eval
    suite's provenance grader (BLUEPRINT.md §6.3) mechanical.

    Attributes:
        label: short human-readable description, e.g. "CMS 30Y forward (5Y expiry)".
        value: the numeric value, in the unit given by `unit`.
        unit: the value's unit.
        source_tool_call: the tracer id of the tool call this value came from,
            e.g. "call_7". Filled from the run trace, not invented by the model.
    """

    model_config = ConfigDict(extra="forbid")

    label: str
    value: float
    unit: Literal["pct", "bp", "ratio", "eur"]
    source_tool_call: str


class DeskNote(BaseModel):
    """Structured final output of one agent run (BLUEPRINT.md §5.4).

    This is the exact JSON shape the model must emit at `end_turn`, and the
    exact shape the CLI (T8) renders to Markdown. `tool_trajectory` is filled
    in by core/loop.py from the actual dispatched tool calls, not by the
    model -- the system prompt tells the model to leave it as an empty list.

    Attributes:
        title: short title for the note.
        thesis: 2-3 sentence direct answer to the question.
        key_numbers: every figure cited in `analysis`, each traceable to a tool call.
        analysis: the reasoning, in markdown, desk-note register.
        assumptions: assumptions made because a required input was unspecified.
        caveats: model or data limitations relevant to trusting this answer.
        tool_trajectory: ordered list of tool names actually called this run.
    """

    model_config = ConfigDict(extra="forbid")

    title: str
    thesis: str
    key_numbers: list[NumberedClaim]
    analysis: str
    assumptions: list[str]
    caveats: list[str]
    tool_trajectory: list[str]
