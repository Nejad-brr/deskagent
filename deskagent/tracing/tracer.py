"""JSONL run tracer (BLUEPRINT.md §7).

Domain-agnostic: no eurates imports (CLAUDE.md repository map). One `Tracer`
per agent run, writing one JSON object per line to a file supplied by the
caller (deskagent/cli.py). Every public method appends exactly one event as
the loop reaches that point -- core/loop.py calls these methods inline
during `run()`, so a trace on disk always reflects exactly how far a run got,
even if the process is later killed.
"""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from deskagent.core.budget import Budget
from deskagent.core.schema import DeskNote
from deskagent.registry.base import ToolError

_MAX_STR_LEN = 200
_MAX_LIST_ITEMS = 8


class Tracer:
    """Appends one JSON event per line to `path`, timestamped in ISO8601 UTC.

    Each event-emitting method (`run_start`, `llm_call`, `tool_call`,
    `run_end`) opens `path` in append mode, writes one line, and closes it
    again -- so the trace file is durable and readable by a viewer while the
    run is still in progress, with no buffered state to lose on a crash.

    When to use: constructed once by the caller of `core.loop.run()` (the
    `deskagent ask --trace FILE` CLI command) and passed into `run()` as the
    `tracer` argument. `run()` treats `tracer=None` (the default) as "don't
    trace" -- no file is created or written in that case.
    When NOT to use: don't share one Tracer across concurrent runs -- events
    from both would interleave in one file with no run boundary marker
    beyond the run_start/run_end pair each run writes.

    Example:
        tracer = Tracer("runs/demo.jsonl")
        tracer.run_start(query="...", prompt_version="system_v1", model="...", budget=Budget())
        tracer.llm_call(input_tokens=500, output_tokens=120, cache_read_tokens=0,
                         cache_creation_tokens=500, cost_usd=0.0033, latency_ms=812.4)
        tracer.run_end(status="ok", iterations=1, cost_usd=0.0033, duration_ms=830.1, note=note)
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def run_start(self, *, query: str, prompt_version: str, model: str, budget: Budget) -> None:
        """Trace the start of a run: the query, prompt version, model, and budget in force."""
        self._write(
            "run_start",
            {
                "query": query,
                "prompt_version": prompt_version,
                "model": model,
                "budget": budget.model_dump(),
            },
        )

    def llm_call(
        self,
        *,
        input_tokens: int,
        output_tokens: int,
        cache_read_tokens: int,
        cache_creation_tokens: int,
        cost_usd: float,
        latency_ms: float,
    ) -> None:
        """Trace one completed Messages API call."""
        self._write(
            "llm_call",
            {
                "input_tokens": input_tokens,
                "output_tokens": output_tokens,
                "cache_read_tokens": cache_read_tokens,
                "cache_creation_tokens": cache_creation_tokens,
                "cost_usd": cost_usd,
                "latency_ms": latency_ms,
            },
        )

    def tool_call(
        self,
        *,
        name: str,
        args: dict[str, Any],
        result: Any,
        compute_ms: float,
    ) -> None:
        """Trace one dispatched tool call.

        `args` is the raw tool_use input; `result` is whatever
        `ToolRegistry.dispatch()` returned (an Output model or a ToolError).
        `args` and `result_summary` are shrunk via `_summarize` before being
        written -- CLAUDE.md rule 7 applies to trace files too, not just the
        model's context -- and remain the field the Streamlit viewer and any
        human reading the JSONL by eye should use.

        `result_full` (Ticket T18) is the SAME `result`, dumped without
        `_summarize`'s list cap. This does not re-open CLAUDE.md rule 7: rule 7
        is about what's compact enough for the *model's context* (tokens,
        cost), and `result_full` is never sent to the model or shown in the
        viewer -- its only reader is `evals.graders.provenance`'s D1.2
        trace-provenance check (`load_trace_tool_call_numbers`), which needs
        the tool's real output to tell "value past the 8-item cap" apart from
        "value the model invented" (see ADR-005's Limitations #2, category 2,
        and its T18 addendum). Kept as a second field rather than replacing
        `result_summary` so every existing reader of the truncated field
        (viewer, humans, pre-T18 tests) is unaffected.
        """
        is_error = isinstance(result, ToolError)
        result_json = result.model_dump(mode="json")
        self._write(
            "tool_call",
            {
                "name": name,
                "args": _summarize(args),
                "result_summary": _summarize(result_json),
                "result_full": result_json,
                "compute_ms": compute_ms,
                "error": f"{result.code}: {result.message}" if is_error else None,
            },
        )

    def run_end(
        self,
        *,
        status: str,
        iterations: int,
        cost_usd: float,
        duration_ms: float,
        note: DeskNote | None = None,
        out_of_scope: str | None = None,
    ) -> None:
        """Trace the end of a run: final status, totals, and the persisted outcome.

        `note` (status="ok") and `out_of_scope` (status="out_of_scope") persist
        the actual outcome, not just the status label -- this is what makes a
        trace file alone sufficient to audit or re-grade a run after the fact
        (`evals/run.py --regrade`, Ticket T9c) with no live API call. Both
        default to None so every pre-T9c call site (offline tests included)
        keeps working unchanged; they are also both None together when
        status="error" (no outcome to persist) or when a caller traces a
        status="ok"/"out_of_scope" run without threading the outcome through
        (legacy trace, not a supported combination going forward -- see
        BLUEPRINT.md §7).
        """
        self._write(
            "run_end",
            {
                "status": status,
                "iterations": iterations,
                "cost_usd": cost_usd,
                "duration_ms": duration_ms,
                "note": note.model_dump(mode="json") if note is not None else None,
                "out_of_scope": out_of_scope,
            },
        )

    def _write(self, event_type: str, fields: dict[str, Any]) -> None:
        event = {"type": event_type, "ts": datetime.now(UTC).isoformat(), **fields}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(event, default=_json_safe) + "\n")


def _summarize(value: Any) -> Any:
    """Shrink a value for trace logging: long strings truncated, long lists capped.

    Applied recursively to dict/list values so a tool that returns e.g. a
    long tenor list or a large text blob doesn't bloat the trace file.
    """
    if isinstance(value, str) and len(value) > _MAX_STR_LEN:
        return value[:_MAX_STR_LEN] + f"...<{len(value) - _MAX_STR_LEN} more chars>"
    if isinstance(value, list):
        shrunk = [_summarize(item) for item in value[:_MAX_LIST_ITEMS]]
        if len(value) > _MAX_LIST_ITEMS:
            shrunk.append(f"...<{len(value) - _MAX_LIST_ITEMS} more items>")
        return shrunk
    if isinstance(value, dict):
        return {key: _summarize(item) for key, item in value.items()}
    return value


def _json_safe(obj: Any) -> Any:
    """Fallback for `json.dumps(..., default=...)`: never let a trace write crash.

    Only invoked for values `json.dumps` can't handle natively. Handles the
    known non-JSON-native types this codebase actually produces (`date`/
    `datetime`, stray pydantic models that reached `_write` un-dumped) and
    falls back to `str(obj)` for anything else, so a surprising type in a
    tool's args/result degrades to a readable string instead of crashing the
    run (CLAUDE.md rule 6 in spirit: tracing must never take down the loop).
    """
    if isinstance(obj, datetime | date):
        return obj.isoformat()
    if isinstance(obj, BaseModel):
        return obj.model_dump(mode="json")
    return str(obj)
