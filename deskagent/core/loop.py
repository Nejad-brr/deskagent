"""The agent loop (BLUEPRINT.md §5.1). Domain-agnostic: no eurates imports.

`run()` owns message assembly, the tool_use/tool_result dispatch loop, budget
enforcement, and DeskNote parsing with one repair round-trip. It never raises
for a nominal failure mode (API error, tool error, budget exceeded, parse
failure, output truncated at max_output_tokens_per_call) -- every one of
those is a handled path that returns a RunResult.

The registry passed to `run()` must already have its tools registered by the
caller (e.g. `register_eurates_tools`, in toolpacks/eurates_pack). core/loop.py
cannot construct that registry itself without importing eurates, which the
repository map in CLAUDE.md forbids for everything under core/.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Literal

from anthropic.types import Message
from pydantic import BaseModel, ConfigDict, ValidationError

from deskagent.core.budget import Budget, BudgetExceeded, BudgetTracker
from deskagent.core.llm import DEFAULT_MODEL, LLMClient, estimate_cost_usd
from deskagent.core.schema import DeskNote
from deskagent.registry.base import ToolError
from deskagent.registry.registry import ToolRegistry
from deskagent.tracing.tracer import Tracer

DEFAULT_SYSTEM_PROMPT_PATH = Path(__file__).resolve().parent.parent / "prompts" / "system_v2.md"

_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.IGNORECASE | re.DOTALL)

#: Sent once when a response is cut off by max_output_tokens_per_call (P1a, T9b).
#: Asks for a shorter rewrite rather than an identical retry, which would just
#: retruncate at the same point.
_MAX_TOKENS_RECOVERY_MESSAGE = (
    "Your previous response was cut off because it exceeded the output token limit "
    "(max_output_tokens_per_call). Rewrite your final DeskNote now, but make it "
    "substantially more concise: shorter analysis prose, no verbatim restatement of tool "
    "outputs, and no more than one or two caveats/assumptions. Do not repeat the previous "
    "draft -- produce a complete, valid, shorter DeskNote JSON that fits within the limit."
)


class OutOfScopeResponse(BaseModel):
    """Plain-text answer for a query outside EUR rates analysis (system prompt's "Output" section).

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
    by `status`. A budget limit does NOT get its own status: BLUEPRINT.md
    §3.4 says the loop "aborts gracefully with a partial-answer note" when a
    budget is hit -- that is a variant of the ok path, not a separate
    outcome, so `status` stays "ok" and the limit shows up only as a
    "stopped: <reason>" entry in the note's `caveats` (see
    `_budget_exceeded_result`).

    Attributes:
        status: "ok" (note parsed successfully -- includes the partial-note
            case where a budget limit stopped the run early, see above),
            "out_of_scope" (short plain-text answer, no DeskNote attempted),
            or "error" (unrecoverable -- API failure, or DeskNote schema
            validation failed even after repair).
        note: the DeskNote, when status is "ok".
        out_of_scope: the plain-text answer, when status is "out_of_scope".
        error: human-readable failure description, when status is "error".
        iterations: number of Messages API calls made this run.
        cost_usd: estimated cumulative cost of this run.
    """

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok", "out_of_scope", "error"]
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
    tracer: Tracer | None = None,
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
    4. On `max_tokens` (the response was truncated by
       `budget.max_output_tokens_per_call`): one recovery attempt asking the
       model to redo the note more concisely -- not an identical retry, which
       would just retruncate at the same point. If the recovery attempt is
       itself cut off by `max_tokens`, the run ends with `status="error"`.

    `llm_client` and `system_prompt_path` default to a fresh
    `LLMClient(DEFAULT_MODEL)` and `prompts/system_v2.md` (DEFAULT_SYSTEM_PROMPT_PATH) respectively;
    both are overridable for tests and for alternate prompt versions.

    `tracer` is optional (BLUEPRINT.md §7 / CLAUDE.md rule on non-intrusive
    integration): when None (the default), nothing is written and every T7
    offline test keeps behaving exactly as before. When given a `Tracer`,
    `run_start`/`llm_call`/`tool_call`/`run_end` events are emitted inline as
    the loop actually reaches each point, not reconstructed afterwards.
    `run_end` carries the finished `DeskNote` (or out-of-scope text) itself
    (Ticket T9c), so a trace file is enough on its own to re-grade a run
    later with no live API call.
    """
    llm_client = llm_client if llm_client is not None else LLMClient(DEFAULT_MODEL)
    system_prompt_path = (
        system_prompt_path if system_prompt_path is not None else DEFAULT_SYSTEM_PROMPT_PATH
    )
    system_text = _render_system_prompt(system_prompt_path)

    start_time = time.perf_counter()
    if tracer is not None:
        tracer.run_start(
            query=query,
            prompt_version=system_prompt_path.stem,
            model=llm_client.model,
            budget=budget,
        )

    tracker = BudgetTracker(budget)
    tool_trajectory: list[str] = []
    messages: list[dict] = [
        {"role": "user", "content": _build_initial_user_content(query, session_hint)}
    ]
    max_tokens_retried = False

    while True:
        exceeded = tracker.check()
        if exceeded is not None:
            return _finish(
                tracer, start_time, _budget_exceeded_result(tracker, exceeded, tool_trajectory)
            )

        try:
            response = _timed_create_message(
                llm_client,
                tracer,
                system_text=system_text,
                tool_schemas=registry.export_schemas(),
                messages=list(messages),
                max_tokens=budget.max_output_tokens_per_call,
            )
        except Exception as exc:  # noqa: BLE001 - nominal-path API failure, not a crash
            return _finish(
                tracer,
                start_time,
                RunResult(
                    status="error",
                    error=f"Messages API call failed: {exc}",
                    iterations=tracker.iterations,
                    cost_usd=tracker.cost_usd,
                ),
            )

        tracker.record_iteration(
            output_tokens=response.usage.output_tokens,
            cost_usd=estimate_cost_usd(llm_client.model, response.usage),
        )
        messages.append({"role": "assistant", "content": response.content})

        if response.stop_reason == "tool_use":
            messages.append(_dispatch_tool_use(response.content, registry, tool_trajectory, tracer))
            continue

        if response.stop_reason == "end_turn":
            final_text = "".join(block.text for block in response.content if block.type == "text")
            return _finish(
                tracer,
                start_time,
                _finalize(
                    final_text=final_text,
                    tool_trajectory=tool_trajectory,
                    tracker=tracker,
                    messages=messages,
                    llm_client=llm_client,
                    system_text=system_text,
                    registry=registry,
                    budget=budget,
                    tracer=tracer,
                ),
            )

        if response.stop_reason == "max_tokens":
            if max_tokens_retried:
                return _finish(
                    tracer,
                    start_time,
                    RunResult(
                        status="error",
                        error=(
                            "response truncated at max_output_tokens_per_call "
                            f"({budget.max_output_tokens_per_call}) even after being asked "
                            "to redo the note more concisely -- giving up after one recovery "
                            "attempt"
                        ),
                        iterations=tracker.iterations,
                        cost_usd=tracker.cost_usd,
                    ),
                )
            max_tokens_retried = True
            messages.append({"role": "user", "content": _MAX_TOKENS_RECOVERY_MESSAGE})
            continue

        return _finish(
            tracer,
            start_time,
            RunResult(
                status="error",
                error=f"unexpected stop_reason from Messages API: {response.stop_reason!r}",
                iterations=tracker.iterations,
                cost_usd=tracker.cost_usd,
            ),
        )


def _finish(tracer: Tracer | None, start_time: float, result: RunResult) -> RunResult:
    """Emit the `run_end` trace event (if tracing) and pass `result` through unchanged.

    Called at every `run()` return site so run_end always reflects the
    actual outcome, whichever branch produced it -- see `run()`'s tracer
    docstring paragraph. This is also the single choke point that persists
    `result.note`/`result.out_of_scope` into the trace (Ticket T9c): every
    caller of `run()` with a tracer -- `deskagent ask --trace`, the eval
    runner -- gets a re-gradeable/auditable trace for free, not just the
    eval harness.
    """
    if tracer is not None:
        tracer.run_end(
            status=result.status,
            iterations=result.iterations,
            cost_usd=result.cost_usd,
            duration_ms=(time.perf_counter() - start_time) * 1000,
            note=result.note,
            out_of_scope=result.out_of_scope.text if result.out_of_scope else None,
        )
    return result


def _timed_create_message(llm_client: LLMClient, tracer: Tracer | None, **kwargs) -> Message:
    """Call `llm_client.create_message`, timing it and emitting an `llm_call` trace event.

    Exceptions from `create_message` propagate unchanged -- callers keep
    their own try/except around this, exactly as they did around a bare
    `create_message` call before tracing existed.
    """
    call_start = time.perf_counter()
    response = llm_client.create_message(**kwargs)
    latency_ms = (time.perf_counter() - call_start) * 1000
    if tracer is not None:
        usage = response.usage
        tracer.llm_call(
            input_tokens=usage.input_tokens,
            output_tokens=usage.output_tokens,
            cache_read_tokens=getattr(usage, "cache_read_input_tokens", 0) or 0,
            cache_creation_tokens=getattr(usage, "cache_creation_input_tokens", 0) or 0,
            cost_usd=estimate_cost_usd(llm_client.model, usage),
            latency_ms=latency_ms,
        )
    return response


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


def _dispatch_tool_use(
    content: list,
    registry: ToolRegistry,
    tool_trajectory: list[str],
    tracer: Tracer | None,
) -> dict:
    """Dispatch every tool_use block in `content`, in order, and build the tool_result message.

    Mutates `tool_trajectory` by appending each dispatched tool's name. Each
    dispatch is timed and, if tracing, emitted as its own `tool_call` event
    immediately (not batched).
    """
    tool_results = []
    for block in content:
        if block.type != "tool_use":
            continue
        tool_trajectory.append(block.name)
        call_start = time.perf_counter()
        result = registry.dispatch(block.name, block.input)
        compute_ms = (time.perf_counter() - call_start) * 1000
        if tracer is not None:
            tracer.tool_call(
                name=block.name, args=block.input, result=result, compute_ms=compute_ms
            )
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
    tracer: Tracer | None,
) -> RunResult:
    """Handle an `end_turn`: out-of-scope short-circuit, then DeskNote parsing with one repair."""
    stripped = final_text.strip()
    json_text = _extract_desk_note_json_text(stripped)
    if json_text is None:
        return RunResult(
            status="out_of_scope",
            out_of_scope=OutOfScopeResponse(text=stripped),
            iterations=tracker.iterations,
            cost_usd=tracker.cost_usd,
        )

    note, parse_error = _try_parse_desk_note(json_text, tool_trajectory)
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
        response = _timed_create_message(
            llm_client,
            tracer,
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


def _extract_desk_note_json_text(stripped: str) -> str | None:
    """Locate the substring of `stripped` most likely to be the DeskNote JSON payload.

    The system prompt asks for bare JSON with no surrounding prose or markdown
    fences, but the model does not always comply (BLUEPRINT.md §5.2 is a
    request, not a guarantee -- parsing here must be defensive). Tries, in
    order:

    1. If `stripped` already looks like raw JSON (starts with "{"), use it
       as-is -- unvalidated, since a malformed-but-JSON-shaped response
       (e.g. "{not valid json") should still go through `_try_parse_desk_note`
       and the repair round-trip, not be misclassified as out-of-scope.
    2. A ```json ... ``` or ``` ... ``` fenced code block, if its contents
       parse as JSON.
    3. The substring between the first "{" and the last "}" in the text, if
       it parses as JSON.

    Returns None if none of the above yields a JSON-parseable candidate, in
    which case the response is classified as out-of-scope.
    """
    if stripped.startswith("{"):
        return stripped

    fence_match = _FENCE_RE.search(stripped)
    if fence_match:
        candidate = fence_match.group(1).strip()
        try:
            json.loads(candidate)
        except json.JSONDecodeError:
            pass
        else:
            return candidate

    first_brace = stripped.find("{")
    last_brace = stripped.rfind("}")
    if first_brace != -1 and last_brace > first_brace:
        candidate = stripped[first_brace : last_brace + 1]
        try:
            json.loads(candidate)
        except json.JSONDecodeError:
            pass
        else:
            return candidate

    return None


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
    """Build the partial-note result returned when a budget limit stops the run cleanly.

    `status` is "ok", not a separate value -- BLUEPRINT.md §3.4 treats this
    as a graceful variant of the normal path ("aborts gracefully with a
    partial-answer note"), distinguished only by the "stopped: <reason>"
    caveat below (see `RunResult`'s docstring).
    """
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
        status="ok",
        note=note,
        iterations=tracker.iterations,
        cost_usd=tracker.cost_usd,
    )
