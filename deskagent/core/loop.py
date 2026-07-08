"""The agent loop (BLUEPRINT.md §5.1). Domain-agnostic: no eurates imports.

`run()` owns message assembly, the tool_use/tool_result dispatch loop, budget
enforcement, and DeskNote parsing with one repair round-trip. It never raises
for a nominal failure mode (API error, tool error, budget exceeded, parse
failure) -- every one of those is a handled path that returns a RunResult.

The registry passed to `run()` must already have its tools registered by the
caller (e.g. `register_eurates_tools`, in toolpacks/eurates_pack). core/loop.py
cannot construct that registry itself without importing eurates, which the
repository map in CLAUDE.md forbids for everything under core/.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, ValidationError

from deskagent.core.budget import Budget, BudgetExceeded, BudgetTracker
from deskagent.core.llm import DEFAULT_MODEL, LLMClient, estimate_cost_usd
from deskagent.core.schema import DeskNote
from deskagent.registry.base import ToolError
from deskagent.registry.registry import ToolRegistry

DEFAULT_SYSTEM_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "system_v1.md"


class OutOfScopeResponse(BaseModel):
    """Plain-text answer for a query outside EUR rates analysis (system_v1.md's "Output" section).

    Returned instead of a DeskNote when the model's final text does not look
    like an attempted DeskNote at all (see `run()`'s out-of-scope heuristic).

    Attributes:
        text: the model's plain-text response, stripped of surrounding whitespace.
    """

    model_config = ConfigDict(extra="forbid")

    text: str


class RunResult(BaseModel):
    """Result of one core.loop.run() call. Always returned, never an exception.

    Exactly one of `note` / `out_of_scope` / `error` is populated, selected
    by `status`. `note` is also populated (as a partial note with an
    explicit caveat) when `status == "budget_exceeded"` -- BLUEPRINT.md §5.1
    requires a clean stop with a partial answer, not a bare error.

    Attributes:
        status: "ok" (note parsed successfully), "out_of_scope" (short plain-text
            answer, no DeskNote attempted), "budget_exceeded" (partial note with
            a "stopped: <reason>" caveat), or "error" (unrecoverable -- API
            failure, or DeskNote schema validation failed even after repair).
        note: the DeskNote, when status is "ok" or "budget_exceeded".
        out_of_scope: the plain-text answer, when status is "out_of_scope".
        error: human-readable failure description, when status is "error".
        iterations: number of Messages API calls made this run.
        cost_usd: estimated cumulative cost of this run.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "out_of_scope", "budget_exceeded", "error"]
    note: DeskNote | None = None
    out_of_scope: OutOfScopeResponse | None = None
    error: str | None = None
    iterations: int
    cost_usd: float


def run(
    query: str,
    session_hint: str | None,
    budget: Budget,
    *,
    registry: ToolRegistry,
    llm_client: LLMClient | None = None,
    system_prompt_path: Path | None = None,
) -> RunResult:
    """Run the agent loop for one query end to end (BLUEPRINT.md §5.1).

    1. Assemble messages: system prompt (cached) + tool schemas (cached) +
       user query, with the DeskNote JSON schema injected into the system
       prompt's `{schema}` placeholder.
    2. Call the Messages API. On `tool_use`: dispatch every tool_use block in
       the turn, in order, through `registry`, and append one `tool_result`
       message with all results. Loop until `end_turn` or the budget is hit.
    3. On `end_turn`, parse the final text into a DeskNote (with the
       out-of-scope short-circuit and one repair round-trip described on
       `RunResult`).

    `llm_client` and `system_prompt_path` default to a fresh
    `LLMClient(DEFAULT_MODEL)` and `prompts/system_v1.md` respectively;
    both are overridable for tests and for alternate prompt versions.
    """
    llm_client = llm_client if llm_client is not None else LLMClient(DEFAULT_MODEL)
    system_prompt_path = (
        system_prompt_path if system_prompt_path is not None else DEFAULT_SYSTEM_PROMPT_PATH
    )
    system_text = _render_system_prompt(system_prompt_path)

    tracker = BudgetTracker(budget)
    tool_trajectory: list[str] = []
    messages: list[dict] = [
        {"role": "user", "content": _build_initial_user_content(query, session_hint)}
    ]

    while True:
        exceeded = tracker.check()
        if exceeded is not None:
            return _budget_exceeded_result(tracker, exceeded, tool_trajectory)

        try:
            response = llm_client.create_message(
                system_text=system_text,
                tool_schemas=registry.export_schemas(),
                messages=list(messages),
                max_tokens=budget.max_output_tokens_per_call,
            )
        except Exception as exc:  # noqa: BLE001 - nominal-path API failure, not a crash
            return RunResult(
                status="error",
                error=f"Messages API call failed: {exc}",
                iterations=tracker.iterations,
                cost_usd=tracker.cost_usd,
            )

        tracker.record_iteration(
            output_tokens=response.usage.output_tokens,
            cost_usd=estimate_cost_usd(llm_client.model, response.usage),
        )
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "tool_use":
            messages.append(_dispatch_tool_use(response.content, registry, tool_trajectory))
            continue

        if response.stop_reason == "end_turn":
            final_text = "".join(block.text for block in response.content if block.type == "text")
            return _finalize(
                final_text=final_text,
                tool_trajectory=tool_trajectory,
                tracker=tracker,
                messages=messages,
                llm_client=llm_client,
                system_text=system_text,
                registry=registry,
                budget=budget,
            )

        return RunResult(
            status="error",
            error=f"unexpected stop_reason from Messages API: {response.stop_reason!r}",
            iterations=tracker.iterations,
            cost_usd=tracker.cost_usd,
        )


def _render_system_prompt(system_prompt_path: Path) -> str:
    """Read the system prompt file and inject the DeskNote JSON schema into `{schema}`."""
    template = system_prompt_path.read_text()
    schema_json = json.dumps(DeskNote.model_json_schema(), indent=2)
    return template.replace("{schema}", schema_json)


def _build_initial_user_content(query: str, session_hint: str | None) -> str:
    """Prepend a session-reuse note to the query when a session_hint is given."""
    if not session_hint:
        return query
    return (
        f"An existing market session is available: session_id={session_hint!r}. "
        f"Reuse it rather than creating a new one unless the request requires a reset."
        f"\n\n{query}"
    )


def _dispatch_tool_use(content: list, registry: ToolRegistry, tool_trajectory: list[str]) -> dict:
    """Dispatch every tool_use block in `content`, in order, and build the tool_result message.

    Mutates `tool_trajectory` by appending each dispatched tool's name.
    """
    tool_results = []
    for block in content:
        if block.type != "tool_use":
            continue
        tool_trajectory.append(block.name)
        result = registry.dispatch(block.name, block.input)
        tool_results.append(
            {
                "type": "tool_result",
                "tool_use_id": block.id,
                "content": result.model_dump_json(),
                "is_error": isinstance(result, ToolError),
            }
        )
    return {"role": "user", "content": tool_results}


def _finalize(
    *,
    final_text: str,
    tool_trajectory: list[str],
    tracker: BudgetTracker,
    messages: list[dict],
    llm_client: LLMClient,
    system_text: str,
    registry: ToolRegistry,
    budget: Budget,
) -> RunResult:
    """Handle an `end_turn`: out-of-scope short-circuit, then DeskNote parsing with one repair."""
    stripped = final_text.strip()
    if not stripped.startswith("{"):
        return RunResult(
            status="out_of_scope",
            out_of_scope=OutOfScopeResponse(text=stripped),
            iterations=tracker.iterations,
            cost_usd=tracker.cost_usd,
        )

    note, parse_error = _try_parse_desk_note(stripped, tool_trajectory)
    if note is not None:
        return RunResult(
            status="ok", note=note, iterations=tracker.iterations, cost_usd=tracker.cost_usd
        )

    messages.append(
        {
            "role": "user",
            "content": f"your output did not match the schema: {parse_error}",
        }
    )
    try:
        response = llm_client.create_message(
            system_text=system_text,
            tool_schemas=registry.export_schemas(),
            messages=list(messages),
            max_tokens=budget.max_output_tokens_per_call,
        )
    except Exception as exc:  # noqa: BLE001 - nominal-path API failure, not a crash
        return RunResult(
            status="error",
            error=f"DeskNote repair call failed: {exc}",
            iterations=tracker.iterations,
            cost_usd=tracker.cost_usd,
        )

    tracker.record_iteration(
        output_tokens=response.usage.output_tokens,
        cost_usd=estimate_cost_usd(llm_client.model, response.usage),
    )
    repaired_text = "".join(
        block.text for block in response.content if block.type == "text"
    ).strip()
    note, repair_error = _try_parse_desk_note(repaired_text, tool_trajectory)
    if note is not None:
        return RunResult(
            status="ok", note=note, iterations=tracker.iterations, cost_usd=tracker.cost_usd
        )
    return RunResult(
        status="error",
        error=f"DeskNote schema validation failed after repair attempt: {repair_error}",
        iterations=tracker.iterations,
        cost_usd=tracker.cost_usd,
    )


def _try_parse_desk_note(
    text: str, tool_trajectory: list[str]
) -> tuple[DeskNote | None, str | None]:
    """Parse `text` as JSON and validate it against DeskNote, filling in `tool_trajectory`.

    Returns (note, None) on success or (None, error_message) on failure --
    never raises.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        return None, f"invalid JSON: {exc}"
    try:
        note = DeskNote.model_validate(data)
    except ValidationError as exc:
        return None, str(exc)
    return note.model_copy(update={"tool_trajectory": list(tool_trajectory)}), None


def _budget_exceeded_result(
    tracker: BudgetTracker, exceeded: BudgetExceeded, tool_trajectory: list[str]
) -> RunResult:
    """Build the partial DeskNote returned when a budget limit stops the run cleanly."""
    note = DeskNote(
        title="Partial result -- budget exceeded",
        thesis="The run stopped before completion because a budget limit was reached.",
        key_numbers=[],
        analysis=(
            "No further tool calls or model reasoning were performed after the "
            "budget limit was reached."
        ),
        assumptions=[],
        caveats=[f"stopped: {exceeded.reason}"],
        tool_trajectory=list(tool_trajectory),
    )
    return RunResult(
        status="budget_exceeded",
        note=note,
        iterations=tracker.iterations,
        cost_usd=tracker.cost_usd,
    )
