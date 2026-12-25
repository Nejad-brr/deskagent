"""Offline unit tests for deskagent.tracing.tracer (CLAUDE.md rule 3: no live API calls here)."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from pydantic import BaseModel, ConfigDict

from deskagent.core.budget import Budget
from deskagent.core.llm import LLMClient
from deskagent.core.loop import run
from deskagent.core.schema import DeskNote, NumberedClaim
from deskagent.registry.base import Tool, ToolError
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import register_eurates_tools
from deskagent.toolpacks.eurates_pack.curves import CreateMarketSession
from deskagent.tracing.tracer import Tracer

VALID_NOTE_JSON = json.dumps(
    {
        "title": "5Y EUR swap rate",
        "thesis": "The 5Y EUR swap rate is 2.50%.",
        "key_numbers": [
            {"label": "5Y swap rate", "value": 2.5, "unit": "pct", "source_tool_call": "call_1"}
        ],
        "analysis": "Looked up the 5Y tenor via lookup_rate.",
        "assumptions": [],
        "caveats": [],
        "tool_trajectory": [],
    }
)


# --- test-only tool + fake Messages API response helpers --------------------


class _LookupInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenor: str


class _LookupOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenor: str
    rate_pct: float


class _ManyPillarsOutput(BaseModel):
    """Test-only Output shaped like a real multi-pillar tool result (e.g.
    ComputeKeyRateDV01.Output.key_rate_dv01) -- a list long enough to exercise
    _MAX_LIST_ITEMS' 8-item cap, used by the result_full/result_summary tests below."""

    model_config = ConfigDict(extra="forbid")
    pillar_dv01_eur: list[float]


class LookupRateTool(Tool):
    """Test-only tool: looks up a fake rate for a tenor."""

    name = "lookup_rate"
    description = "Test-only tool: look up a fake rate for a tenor."
    Input = _LookupInput
    Output = _LookupOutput

    def run(self, input: "_LookupInput") -> "_LookupOutput":
        return _LookupOutput(tenor=input.tenor, rate_pct=2.5)


def _usage(output_tokens=10, input_tokens=10):
    return SimpleNamespace(
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        cache_creation_input_tokens=0,
        cache_read_input_tokens=0,
    )


def _text_block(text: str):
    return SimpleNamespace(type="text", text=text)


def _tool_use_block(id_: str, name: str, input_: dict):
    return SimpleNamespace(type="tool_use", id=id_, name=name, input=input_)


def _message(content, stop_reason="end_turn"):
    return SimpleNamespace(content=content, stop_reason=stop_reason, usage=_usage())


def _read_events(path: Path) -> list[dict]:
    lines = path.read_text().splitlines()
    events = [json.loads(line) for line in lines]
    assert len(events) == len(lines)
    return events


# --- 1. Tracer writes well-formed JSONL, one event per call -----------------


def test_tracer_writes_valid_jsonl_events(tmp_path):
    tracer = Tracer(tmp_path / "run.jsonl")
    tracer.run_start(
        query="5Y rate?", prompt_version="system_v1", model="claude-sonnet-4-6", budget=Budget()
    )
    tracer.llm_call(
        input_tokens=100,
        output_tokens=20,
        cache_read_tokens=0,
        cache_creation_tokens=100,
        cost_usd=0.001,
        latency_ms=123.4,
    )
    tracer.tool_call(
        name="lookup_rate",
        args={"tenor": "5Y"},
        result=_LookupOutput(tenor="5Y", rate_pct=2.5),
        compute_ms=1.2,
    )
    tracer.run_end(status="ok", iterations=1, cost_usd=0.001, duration_ms=200.0)

    events = _read_events(tracer.path)
    assert [e["type"] for e in events] == ["run_start", "llm_call", "tool_call", "run_end"]
    for event in events:
        assert event["ts"]  # ISO8601 timestamp present on every event


# --- 1b. run_end persists the note / out_of_scope outcome (Ticket T9c) ------


def test_run_end_without_note_or_out_of_scope_writes_null_fields(tmp_path):
    """A caller that doesn't thread an outcome through (or a status="error" run)
    still gets a well-formed event with explicit nulls, not missing keys --
    --regrade (evals/run.py) tells this apart from a pre-T9c legacy trace by
    checking for the "note" key's presence, not its value."""
    tracer = Tracer(tmp_path / "run.jsonl")
    tracer.run_end(status="error", iterations=1, cost_usd=0.0, duration_ms=10.0)

    event = _read_events(tracer.path)[0]
    assert event["note"] is None
    assert event["out_of_scope"] is None


def test_run_end_persists_the_full_desk_note(tmp_path):
    tracer = Tracer(tmp_path / "run.jsonl")
    note = DeskNote(
        title="5Y EUR swap rate",
        thesis="The 5Y EUR swap rate is 2.50%.",
        key_numbers=[
            NumberedClaim(label="5Y swap rate", value=2.5, unit="pct", source_tool_call="call_1")
        ],
        analysis="Looked up via lookup_rate.",
        assumptions=[],
        caveats=[],
        tool_trajectory=["lookup_rate"],
    )
    tracer.run_end(status="ok", iterations=1, cost_usd=0.001, duration_ms=200.0, note=note)

    event = _read_events(tracer.path)[0]
    assert event["out_of_scope"] is None
    assert event["note"]["title"] == "5Y EUR swap rate"
    assert event["note"]["key_numbers"][0]["value"] == 2.5
    # round-trips back into a DeskNote with no loss
    assert DeskNote.model_validate(event["note"]) == note


def test_run_end_persists_out_of_scope_text(tmp_path):
    tracer = Tracer(tmp_path / "run.jsonl")
    tracer.run_end(
        status="out_of_scope",
        iterations=1,
        cost_usd=0.0,
        duration_ms=50.0,
        out_of_scope="I can only help with EUR rates questions.",
    )

    event = _read_events(tracer.path)[0]
    assert event["note"] is None
    assert event["out_of_scope"] == "I can only help with EUR rates questions."


def test_tool_call_records_tool_error_message(tmp_path):
    tracer = Tracer(tmp_path / "run.jsonl")
    tracer.tool_call(
        name="always_fails",
        args={"tenor": "5Y"},
        result=ToolError(code="ALWAYS_FAILS", message="boom", hint="don't call it"),
        compute_ms=0.5,
    )
    event = _read_events(tracer.path)[0]
    assert event["error"] == "ALWAYS_FAILS: boom"


def test_tool_call_summarizes_large_args_and_results(tmp_path):
    tracer = Tracer(tmp_path / "run.jsonl")
    tracer.tool_call(
        name="big_tool",
        args={"blob": "x" * 500, "items": list(range(20))},
        result=_LookupOutput(tenor="5Y", rate_pct=2.5),
        compute_ms=1.0,
    )
    event = _read_events(tracer.path)[0]
    assert len(event["args"]["blob"]) < 500
    assert "more chars" in event["args"]["blob"]
    assert len(event["args"]["items"]) <= 9
    assert "more items" in event["args"]["items"][-1]


def test_tool_call_result_full_is_not_truncated_while_result_summary_still_is(tmp_path):
    """Ticket T18: result_summary keeps _summarize's 8-item cap (readability/viewer,
    CLAUDE.md rule 7), but result_full -- read only by D1.2's trace-provenance check,
    never by the model or the viewer -- must carry every item, including the 9th+ that
    result_summary replaces with an "...<N more items>" string."""
    tracer = Tracer(tmp_path / "run.jsonl")
    pillars = [float(i) for i in range(12)]
    tracer.tool_call(
        name="compute_key_rate_dv01",
        args={},
        result=_ManyPillarsOutput(pillar_dv01_eur=pillars),
        compute_ms=1.0,
    )
    event = _read_events(tracer.path)[0]

    assert event["result_full"]["pillar_dv01_eur"] == pillars
    assert len(event["result_summary"]["pillar_dv01_eur"]) == 9  # 8 items + sentinel
    assert "more items" in event["result_summary"]["pillar_dv01_eur"][-1]


@pytest.mark.slow
def test_tool_call_with_real_date_field_writes_valid_json(tmp_path):
    """Regression: a real Output with a `date` field must not crash `_write`.

    Reproduces a real-usage crash: `Tracer.tool_call` used to call
    `result.model_dump()` (default mode="python"), which leaves `date`
    fields (e.g. `CreateMarketSession.Output.valuation_date`) as native
    `datetime.date` objects. `_write` then called plain `json.dumps(event)`
    with no `default=`, raising `TypeError: Object of type date is not JSON
    serializable` on the first tool call of any real run. The T8 test plan
    only exercised `_summarize`/`_write` against test-only tools with no
    date fields, so no offline test caught this until it hit the CLI.
    """
    registry = ToolRegistry()
    register_eurates_tools(registry)
    result = registry.dispatch("create_market_session", {"source": "synthetic"})
    assert isinstance(result, CreateMarketSession.Output)

    trace_path = tmp_path / "run.jsonl"
    tracer = Tracer(trace_path)
    tracer.tool_call(
        name="create_market_session",
        args={"source": "synthetic"},
        result=result,
        compute_ms=1.0,
    )

    lines = trace_path.read_text().splitlines()
    assert len(lines) == 1
    event = json.loads(lines[0])  # raises if the line isn't valid JSON
    assert event["result_summary"]["valuation_date"] == result.valuation_date.isoformat()


# --- 2. all 4 event types present on a full mocked run ----------------------


def test_full_mocked_run_produces_all_four_event_types(tmp_path):
    tool = LookupRateTool()
    registry = ToolRegistry()
    registry.register(tool)

    client = MagicMock()
    client.messages.create.side_effect = [
        _message(
            [_tool_use_block("toolu_1", "lookup_rate", {"tenor": "5Y"})], stop_reason="tool_use"
        ),
        _message([_text_block(VALID_NOTE_JSON)]),
    ]
    llm_client = LLMClient(client=client)
    trace_path = tmp_path / "run.jsonl"
    tracer = Tracer(trace_path)

    result = run(
        "5Y rate?", None, Budget(), registry=registry, llm_client=llm_client, tracer=tracer
    )

    assert result.status == "ok"
    events = _read_events(trace_path)
    types = [e["type"] for e in events]
    assert types[0] == "run_start"
    assert types[-1] == "run_end"
    assert types.count("llm_call") == 2
    assert types.count("tool_call") == 1

    run_start = events[0]
    assert run_start["query"] == "5Y rate?"
    assert run_start["prompt_version"] == "system_v5"

    tool_call = next(e for e in events if e["type"] == "tool_call")
    assert tool_call["name"] == "lookup_rate"
    assert tool_call["error"] is None

    run_end = events[-1]
    assert run_end["status"] == "ok"
    assert run_end["iterations"] == 2
    # Ticket T9c: run_end persists the finished note itself, not just "ok".
    assert run_end["note"]["title"] == "5Y EUR swap rate"
    assert run_end["out_of_scope"] is None


def test_budget_exceeded_run_still_writes_run_start_and_run_end(tmp_path):
    registry = ToolRegistry()
    registry.register(LookupRateTool())

    client = MagicMock()
    client.messages.create.return_value = _message(
        [_tool_use_block("toolu_x", "lookup_rate", {"tenor": "5Y"})], stop_reason="tool_use"
    )
    llm_client = LLMClient(client=client)
    trace_path = tmp_path / "run.jsonl"
    tracer = Tracer(trace_path)
    budget = Budget(max_iterations=2)

    result = run(
        "loop forever", None, budget, registry=registry, llm_client=llm_client, tracer=tracer
    )

    # Budget exceeded is not a separate RunResult status (see core/loop.py's
    # RunResult docstring) -- it's status="ok" with a "stopped: ..." caveat,
    # and run_end's "status" field mirrors that.
    assert result.status == "ok"
    assert any(c.startswith("stopped:") for c in result.note.caveats)
    events = _read_events(trace_path)
    assert events[0]["type"] == "run_start"
    assert events[-1]["type"] == "run_end"
    assert events[-1]["status"] == "ok"


# --- 3. run() without a tracer is unaffected (non-regression vs T7) ---------


def test_run_without_tracer_is_unaffected(tmp_path):
    registry = ToolRegistry()
    client = MagicMock()
    client.messages.create.return_value = _message([_text_block(VALID_NOTE_JSON)])
    llm_client = LLMClient(client=client)

    result = run("5Y rate?", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    assert result.note is not None
    assert result.note.title == "5Y EUR swap rate"
    assert client.messages.create.call_count == 1
    assert list(tmp_path.iterdir()) == []
