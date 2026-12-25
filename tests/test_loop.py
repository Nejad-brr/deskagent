"""Offline unit tests for deskagent.core.loop (CLAUDE.md rule 3: no live API calls here).

The one exception is test_live_steepener_query_end_to_end, marked
@pytest.mark.live and additionally gated behind RUN_LIVE=1 via skipif -- it
makes a real Anthropic API call and never runs as part of a bare `pytest -q`.
"""

import json
import os
from types import SimpleNamespace
from unittest.mock import MagicMock

import anthropic
import httpx
import pytest
from pydantic import BaseModel, ConfigDict

from deskagent.core.budget import Budget
from deskagent.core.llm import DEFAULT_MODEL, LLMClient, estimate_cost_usd
from deskagent.core.loop import run
from deskagent.registry.base import Tool, ToolError
from deskagent.registry.registry import ToolRegistry
from deskagent.tracing.pricing import PRICING_USD_PER_MTOK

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


# --- test-only tools -------------------------------------------------------


class _LookupInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenor: str


class _LookupOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    tenor: str
    rate_pct: float


class LookupRateTool(Tool):
    """Test-only tool: looks up a fake rate for a tenor and records every call."""

    name = "lookup_rate"
    description = "Test-only tool: look up a fake rate for a tenor."
    Input = _LookupInput
    Output = _LookupOutput

    def __init__(self) -> None:
        self.calls: list[dict] = []

    def run(self, input: "_LookupInput") -> "_LookupOutput":
        self.calls.append({"tenor": input.tenor})
        return _LookupOutput(tenor=input.tenor, rate_pct=2.5)


class FailingTool(Tool):
    """Test-only tool: always returns a ToolError instead of an Output."""

    name = "always_fails"
    description = "Test-only tool: always returns a ToolError."
    Input = _LookupInput
    Output = _LookupOutput

    def run(self, input: "_LookupInput") -> ToolError:
        return ToolError(
            code="ALWAYS_FAILS", message="this tool always fails", hint="don't call it"
        )


# --- fake Messages API response helpers -------------------------------------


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


# --- 1. simple end_turn: valid DeskNote parses correctly --------------------


def test_simple_end_turn_parses_valid_desk_note():
    client = MagicMock()
    client.messages.create.return_value = _message([_text_block(VALID_NOTE_JSON)])
    llm_client = LLMClient(client=client)
    registry = ToolRegistry()

    result = run(
        "What is the 5Y swap rate?", None, Budget(), registry=registry, llm_client=llm_client
    )

    assert result.status == "ok"
    assert result.note is not None
    assert result.note.title == "5Y EUR swap rate"
    assert result.note.tool_trajectory == []
    assert client.messages.create.call_count == 1


# --- 2. tool_use then end_turn: dispatch called correctly, tool_result well formed ---


def test_tool_use_then_end_turn_dispatches_and_forms_tool_result():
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

    result = run("5Y rate?", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    assert tool.calls == [{"tenor": "5Y"}]
    assert result.note.tool_trajectory == ["lookup_rate"]

    second_call_messages = client.messages.create.call_args_list[1].kwargs["messages"]
    tool_result_message = second_call_messages[-1]
    assert tool_result_message["role"] == "user"
    tool_result = tool_result_message["content"][0]
    assert tool_result["type"] == "tool_result"
    assert tool_result["tool_use_id"] == "toolu_1"
    assert tool_result["is_error"] is False
    assert json.loads(tool_result["content"]) == {"tenor": "5Y", "rate_pct": 2.5}


# --- 3. multiple tool_use blocks in one turn: all dispatched in order -------


def test_multiple_tool_use_blocks_dispatched_in_order():
    tool = LookupRateTool()
    registry = ToolRegistry()
    registry.register(tool)

    client = MagicMock()
    client.messages.create.side_effect = [
        _message(
            [
                _tool_use_block("toolu_1", "lookup_rate", {"tenor": "2Y"}),
                _tool_use_block("toolu_2", "lookup_rate", {"tenor": "5Y"}),
                _tool_use_block("toolu_3", "lookup_rate", {"tenor": "10Y"}),
            ],
            stop_reason="tool_use",
        ),
        _message([_text_block(VALID_NOTE_JSON)]),
    ]
    llm_client = LLMClient(client=client)

    result = run("give me a few rates", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    assert tool.calls == [{"tenor": "2Y"}, {"tenor": "5Y"}, {"tenor": "10Y"}]
    assert result.note.tool_trajectory == ["lookup_rate", "lookup_rate", "lookup_rate"]

    second_call_messages = client.messages.create.call_args_list[1].kwargs["messages"]
    tool_result_ids = [c["tool_use_id"] for c in second_call_messages[-1]["content"]]
    assert tool_result_ids == ["toolu_1", "toolu_2", "toolu_3"]


# --- 4. ToolError from the registry: encoded as tool_result, never raised ---


def test_tool_error_encoded_as_tool_result_not_raised():
    registry = ToolRegistry()
    registry.register(FailingTool())

    client = MagicMock()
    client.messages.create.side_effect = [
        _message(
            [_tool_use_block("toolu_1", "always_fails", {"tenor": "5Y"})], stop_reason="tool_use"
        ),
        _message([_text_block(VALID_NOTE_JSON)]),
    ]
    llm_client = LLMClient(client=client)

    result = run("try the broken tool", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    second_call_messages = client.messages.create.call_args_list[1].kwargs["messages"]
    tool_result = second_call_messages[-1]["content"][0]
    assert tool_result["is_error"] is True
    assert "ALWAYS_FAILS" in tool_result["content"]


# --- 5. max_iterations exceeded: clean stop, partial DeskNote with caveat ---


def test_max_iterations_exceeded_returns_partial_note_with_caveat():
    registry = ToolRegistry()
    registry.register(LookupRateTool())

    client = MagicMock()
    # Always a tool_use turn -- the loop never reaches end_turn on its own,
    # so only the budget can stop it.
    client.messages.create.return_value = _message(
        [_tool_use_block("toolu_x", "lookup_rate", {"tenor": "5Y"})], stop_reason="tool_use"
    )
    llm_client = LLMClient(client=client)
    budget = Budget(max_iterations=3)

    result = run("loop forever", None, budget, registry=registry, llm_client=llm_client)

    # A budget limit is not a separate status (BLUEPRINT.md §3.4: "aborts
    # gracefully with a partial-answer note") -- it's status="ok" with the
    # limit surfaced only via the note's caveats.
    assert result.status == "ok"
    assert result.iterations == 3
    assert client.messages.create.call_count == 3
    assert result.note is not None
    assert any(c.startswith("stopped: reached max_iterations") for c in result.note.caveats)


# --- 6. non-JSON final response: one repair attempt, then both outcomes ----


def test_invalid_json_final_response_triggers_one_repair_then_succeeds():
    registry = ToolRegistry()
    client = MagicMock()
    client.messages.create.side_effect = [
        _message([_text_block("{not valid json")]),
        _message([_text_block(VALID_NOTE_JSON)]),
    ]
    llm_client = LLMClient(client=client)

    result = run("bad json then fixed", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    assert client.messages.create.call_count == 2
    repair_call_messages = client.messages.create.call_args_list[1].kwargs["messages"]
    assert "did not match the schema" in repair_call_messages[-1]["content"]


def test_invalid_json_final_response_repair_failure_returns_clean_error():
    registry = ToolRegistry()
    client = MagicMock()
    client.messages.create.side_effect = [
        _message([_text_block("{not valid json")]),
        _message([_text_block("{still not valid json")]),
    ]
    llm_client = LLMClient(client=client)

    result = run("bad json twice", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "error"
    assert result.note is None
    assert result.error is not None
    assert client.messages.create.call_count == 2


# --- 7. out-of-scope plain text: distinct wrap, no repair attempted --------


def test_out_of_scope_plain_text_response_is_wrapped_without_repair():
    registry = ToolRegistry()
    client = MagicMock()
    client.messages.create.return_value = _message(
        [_text_block("I'm a EUR rates desk assistant -- ask me about swaps or CMS structures.")]
    )
    llm_client = LLMClient(client=client)

    result = run("hello, who are you?", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "out_of_scope"
    assert result.out_of_scope is not None
    assert "EUR rates desk" in result.out_of_scope.text
    assert client.messages.create.call_count == 1


# --- 7b. DeskNote wrapped in prose + a ```json fence: classified as a note, ---
# --- not out-of-scope (T7b regression case) ---------------------------------


def test_desk_note_wrapped_in_prose_and_json_fence_is_classified_as_note():
    tool = LookupRateTool()
    registry = ToolRegistry()
    registry.register(tool)

    wrapped = f"All numbers in hand. Here is the full desk note:\n\n```json\n{VALID_NOTE_JSON}\n```"
    client = MagicMock()
    client.messages.create.side_effect = [
        _message(
            [_tool_use_block("toolu_1", "lookup_rate", {"tenor": "5Y"})], stop_reason="tool_use"
        ),
        _message([_text_block(wrapped)]),
    ]
    llm_client = LLMClient(client=client)

    result = run("5Y rate?", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    assert result.note is not None
    assert result.note.title == "5Y EUR swap rate"
    assert result.note.tool_trajectory == ["lookup_rate"]
    assert client.messages.create.call_count == 2


# --- 7c. bare ```json fence (no leading prose) -- still classified as a note ---


def test_desk_note_wrapped_in_bare_json_fence_is_classified_as_note():
    registry = ToolRegistry()
    client = MagicMock()
    client.messages.create.return_value = _message(
        [_text_block(f"```json\n{VALID_NOTE_JSON}\n```")]
    )
    llm_client = LLMClient(client=client)

    result = run("5Y rate?", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    assert result.note is not None
    assert client.messages.create.call_count == 1


# --- 7c2. abridged-draft-fence + full JSON outside: last valid candidate wins ---
# (Ticket T10c P1 -- the real case from evals/runs/20260711T143940Z: the model
# writes a first, abridged attempt inside a fence with literal "..." placeholders
# (invalid JSON on its own), then the complete DeskNote as bare JSON right after
# the closing fence, no fence around it. A naive first-"{"-to-last-"}" span
# swallows both and parses as nothing.)


def test_abridged_fenced_draft_then_bare_full_json_picks_the_full_one():
    registry = ToolRegistry()
    client = MagicMock()
    abridged = '{\n  "title": "5Y CMS 30Y-2Y Steepener Coupon",\n  ...\n}'
    text = (
        "The desk intuition is directionally right but a few basis points off. "
        f"Here is the result:\n\n```\n{abridged}\n```\n\n{VALID_NOTE_JSON}"
    )
    client.messages.create.return_value = _message([_text_block(text)])
    llm_client = LLMClient(client=client)

    result = run(
        "check the desk estimate", None, Budget(), registry=registry, llm_client=llm_client
    )

    assert result.status == "ok"
    assert result.note is not None
    assert result.note.title == "5Y EUR swap rate"
    assert client.messages.create.call_count == 1


def test_abridged_json_fenced_draft_then_bare_full_json_picks_the_full_one():
    registry = ToolRegistry()
    client = MagicMock()
    abridged = (
        '{\n  "title": "5Y CMS 30Y-2Y Steepener Coupon",\n  "key_numbers": [...],\n'
        '  "analysis": "...",\n  ...\n}'
    )
    text = (
        "All numbers in hand. Here is the desk note:\n\n"
        f"```json\n{abridged}\n```\n\n{VALID_NOTE_JSON}"
    )
    client.messages.create.return_value = _message([_text_block(text)])
    llm_client = LLMClient(client=client)

    result = run("give me the note", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    assert result.note is not None
    assert result.note.title == "5Y EUR swap rate"
    assert client.messages.create.call_count == 1


def test_two_valid_desk_notes_draft_then_final_picks_the_last_one():
    """When both a draft and a final are independently valid DeskNote JSON, take the last."""
    registry = ToolRegistry()
    client = MagicMock()
    draft_note = json.loads(VALID_NOTE_JSON)
    draft_note["title"] = "DRAFT -- 5Y EUR swap rate"
    text = f"{json.dumps(draft_note)}\n\n{VALID_NOTE_JSON}"
    client.messages.create.return_value = _message([_text_block(text)])
    llm_client = LLMClient(client=client)

    result = run("give me the note", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    assert result.note is not None
    assert result.note.title == "5Y EUR swap rate"


# --- 7d. stray braces that don't form valid JSON: still out-of-scope, no crash --


def test_stray_braces_not_forming_valid_json_is_out_of_scope_no_crash():
    registry = ToolRegistry()
    client = MagicMock()
    client.messages.create.return_value = _message(
        [_text_block("The desk convention here is to write the set {1, 2, 3} as a shorthand.")]
    )
    llm_client = LLMClient(client=client)

    result = run("what's the convention?", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "out_of_scope"
    assert result.out_of_scope is not None
    assert "shorthand" in result.out_of_scope.text
    assert client.messages.create.call_count == 1


# --- 8. retry on simulated 429/5xx: new attempt, then success --------------


def test_retry_on_429_then_5xx_then_succeeds(monkeypatch):
    monkeypatch.setattr("deskagent.core.llm.time.sleep", lambda _seconds: None)

    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    rate_limited = anthropic.RateLimitError(
        "rate limited", response=httpx.Response(status_code=429, request=req), body=None
    )
    overloaded = anthropic.APIStatusError(
        "overloaded", response=httpx.Response(status_code=529, request=req), body=None
    )

    registry = ToolRegistry()
    client = MagicMock()
    client.messages.create.side_effect = [
        rate_limited,
        overloaded,
        _message([_text_block(VALID_NOTE_JSON)]),
    ]
    llm_client = LLMClient(client=client)

    result = run("retry me", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    assert client.messages.create.call_count == 3


def test_retries_exhausted_returns_clean_error_not_a_crash(monkeypatch):
    monkeypatch.setattr("deskagent.core.llm.time.sleep", lambda _seconds: None)

    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    rate_limited = anthropic.RateLimitError(
        "rate limited", response=httpx.Response(status_code=429, request=req), body=None
    )

    registry = ToolRegistry()
    client = MagicMock()
    client.messages.create.side_effect = [rate_limited, rate_limited, rate_limited]
    llm_client = LLMClient(client=client)

    result = run("never recovers", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "error"
    assert "rate limited" in result.error.lower()
    assert client.messages.create.call_count == 3


# --- 9. max_tokens truncation: one recovery attempt, then both outcomes ----


def test_max_tokens_truncation_recovers_with_concise_retry_then_succeeds():
    registry = ToolRegistry()
    client = MagicMock()
    truncated = _message(
        [_text_block('{"title": "5Y EUR swap rate", "thesis": "trunc')], stop_reason="max_tokens"
    )
    client.messages.create.side_effect = [truncated, _message([_text_block(VALID_NOTE_JSON)])]
    llm_client = LLMClient(client=client)

    result = run("price the steepener", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    assert result.note is not None
    assert client.messages.create.call_count == 2
    retry_messages = client.messages.create.call_args_list[1].kwargs["messages"]
    assert "more concise" in retry_messages[-1]["content"]


def test_max_tokens_truncation_twice_returns_clean_error_not_a_crash():
    registry = ToolRegistry()
    client = MagicMock()
    truncated_once = _message(
        [_text_block('{"title": "5Y EUR swap rate", "thesis": "trunc')], stop_reason="max_tokens"
    )
    truncated_twice = _message([_text_block('{"title": "still trunc')], stop_reason="max_tokens")
    client.messages.create.side_effect = [truncated_once, truncated_twice]
    llm_client = LLMClient(client=client)

    result = run("price the steepener", None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "error"
    assert result.note is None
    assert result.error is not None
    assert "max_output_tokens_per_call" in result.error
    assert client.messages.create.call_count == 2


# --- live smoke test (T7 acceptance criterion) ------------------------------

STEEPENER_QUERY = "Price the 5Y CMS 30Y-2Y capped steepener, leverage 4, floor 0%, cap 6%, rho 0.75"


def test_default_model_has_its_own_price():
    assert DEFAULT_MODEL in PRICING_USD_PER_MTOK


def test_unknown_model_is_not_costed_below_the_default_one():
    usage = SimpleNamespace(input_tokens=1_000_000, output_tokens=1_000_000)

    assert estimate_cost_usd("not-a-model", usage) == 18.0
    assert estimate_cost_usd("not-a-model", usage) > estimate_cost_usd(DEFAULT_MODEL, usage)


@pytest.mark.live
@pytest.mark.skipif(
    os.environ.get("RUN_LIVE") != "1",
    reason="live test makes a real Anthropic API call; set RUN_LIVE=1 to run it",
)
def test_live_steepener_query_end_to_end():
    from deskagent.toolpacks.eurates_pack import register_eurates_tools

    registry = ToolRegistry()
    register_eurates_tools(registry)
    llm_client = LLMClient()

    result = run(STEEPENER_QUERY, None, Budget(), registry=registry, llm_client=llm_client)

    assert result.status == "ok"
    assert result.note is not None
    assert len(result.note.key_numbers) > 0
    assert any(claim.source_tool_call for claim in result.note.key_numbers)
    assert len(result.note.tool_trajectory) > 0
