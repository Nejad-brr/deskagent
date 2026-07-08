"""Offline unit tests for deskagent.cli (CLAUDE.md rule 3: no live API calls here).

Mocks at the same level as tests/test_loop.py: a MagicMock stands in for the
anthropic.Anthropic client, wrapped in a real LLMClient. `deskagent.cli.LLMClient`
is monkeypatched so `ask()`'s `LLMClient(model=model)` construction returns that
pre-wired instance instead of building a real client from the environment.
"""

import json
from types import SimpleNamespace
from unittest.mock import MagicMock

from typer.testing import CliRunner

from deskagent.cli import app
from deskagent.core.llm import LLMClient

runner = CliRunner()

VALID_NOTE_JSON = json.dumps(
    {
        "title": "5Y EUR swap rate",
        "thesis": "The 5Y EUR swap rate is 2.50%.",
        "key_numbers": [
            {"label": "5Y swap rate", "value": 2.5, "unit": "pct", "source_tool_call": "call_1"}
        ],
        "analysis": "Looked up the 5Y tenor via lookup_rate.",
        "assumptions": ["no special assumptions were needed"],
        "caveats": ["synthetic market data only"],
        "tool_trajectory": [],
    }
)


def _usage():
    return SimpleNamespace(
        input_tokens=10,
        output_tokens=10,
        cache_creation_input_tokens=0,
        cache_read_input_tokens=0,
    )


def _text_block(text: str):
    return SimpleNamespace(type="text", text=text)


def _message(content, stop_reason="end_turn"):
    return SimpleNamespace(content=content, stop_reason=stop_reason, usage=_usage())


def _patch_llm_client(monkeypatch, mock_anthropic_client) -> None:
    fake_llm_client = LLMClient(client=mock_anthropic_client)
    monkeypatch.setattr("deskagent.cli.LLMClient", lambda model=None, **_: fake_llm_client)


# --- 1. status == "ok": DeskNote rendered as Markdown ------------------------


def test_ask_ok_status_renders_note(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    mock_client = MagicMock()
    mock_client.messages.create.return_value = _message([_text_block(VALID_NOTE_JSON)])
    _patch_llm_client(monkeypatch, mock_client)

    result = runner.invoke(app, ["ask", "What is the 5Y swap rate?"])

    assert result.exit_code == 0
    assert "5Y EUR swap rate" in result.stdout
    assert "Key numbers" in result.stdout
    assert "no special assumptions were needed" in result.stdout
    assert "synthetic market data only" in result.stdout


# --- 2. status == "out_of_scope": plain text, no note rendering -------------


def test_ask_out_of_scope_status_prints_plain_text(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    mock_client = MagicMock()
    mock_client.messages.create.return_value = _message(
        [_text_block("I'm a EUR rates desk assistant -- ask me about swaps or CMS structures.")]
    )
    _patch_llm_client(monkeypatch, mock_client)

    result = runner.invoke(app, ["ask", "hello, who are you?"])

    assert result.exit_code == 0
    assert "EUR rates desk assistant" in result.stdout


# --- 3. status == "error": clear message, non-zero exit code ----------------


def test_ask_error_status_prints_error_and_exits_nonzero(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    mock_client = MagicMock()
    mock_client.messages.create.side_effect = RuntimeError("boom")
    _patch_llm_client(monkeypatch, mock_client)

    result = runner.invoke(app, ["ask", "anything"])

    assert result.exit_code == 1
    assert "Error" in result.stdout
    assert "boom" in result.stdout


# --- 4. ANTHROPIC_API_KEY missing: clean message before any API attempt -----


def test_ask_missing_api_key_fails_fast_with_clean_message(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    def _fail_if_constructed(*args, **kwargs):
        raise AssertionError("LLMClient must not be constructed when the API key is missing")

    monkeypatch.setattr("deskagent.cli.LLMClient", _fail_if_constructed)

    result = runner.invoke(app, ["ask", "anything"])

    assert result.exit_code == 1
    assert "ANTHROPIC_API_KEY" in result.stdout
    assert "Traceback" not in result.stdout
