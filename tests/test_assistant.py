"""Offline tests for deskagent.assistant, the desk app's entry point (mocked Anthropic client)."""

import json
import re
from dataclasses import replace
from types import SimpleNamespace

import pytest
from eurates.products import make_steepener, make_swap_trade, sample_quotes

from deskagent import assistant
from deskagent.core.llm import LLMClient
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import register_eurates_tools
from deskagent.toolpacks.eurates_pack.user_market import add_user_market

LIMITS = ["vols not confirmed by the user"]
NOTE = {
    "title": "t",
    "thesis": "done",
    "key_numbers": [],
    "analysis": "a",
    "assumptions": [],
    "caveats": [],
    "tool_trajectory": [],
}


class FakeAnthropic:
    """Calls price_trade on the session it is told about, then writes a note."""

    def __init__(self, error: Exception | None = None):
        self.messages = self
        self.error = error
        self.first_message = ""

    def create(self, *, messages, **_):
        if self.error:
            raise self.error
        usage = SimpleNamespace(
            input_tokens=1000,
            output_tokens=100,
            cache_creation_input_tokens=0,
            cache_read_input_tokens=0,
        )
        if len(messages) > 1:
            block = SimpleNamespace(type="text", text=json.dumps(NOTE))
            return SimpleNamespace(content=[block], stop_reason="end_turn", usage=usage)
        self.first_message = messages[0]["content"]
        args = {
            "session_id": re.search(r"base-\w{8}", self.first_message).group(),
            "product": "swap",
            "maturity": "10Y",
            "direction": "pay",
            "fixed_rate_pct": 2.0,
        }
        block = SimpleNamespace(type="tool_use", id="t1", name="price_trade", input=args)
        return SimpleNamespace(content=[block], stop_reason="tool_use", usage=usage)


@pytest.fixture
def edited_quotes():
    """The sample market with a hand-corrected 10Y quote, as the app would hold it."""
    quotes = sample_quotes()
    return replace(quotes, irs={**quotes.irs, "10Y": quotes.irs["10Y"] + 0.0020})


def test_the_agent_prices_on_the_market_of_the_app(edited_quotes, tmp_path):
    fake = FakeAnthropic()
    answer = assistant.ask(
        "Price it", edited_quotes, LIMITS, tmp_path, llm_client=LLMClient(client=fake)
    )

    trade = make_swap_trade(edited_quotes.valuation_date, "10Y", 0.02, 10e6, payer=True)
    [step] = answer.steps
    assert (step.tool, step.error) == ("price_trade", None)
    assert step.result["pv_eur"] == pytest.approx(trade.pv_eur(edited_quotes.market()), abs=0.01)
    assert step.result["pv_eur"] != pytest.approx(trade.pv_eur(sample_quotes().market()), abs=1000)
    assert LIMITS[0] in step.result["warnings"]
    assert LIMITS[0] in fake.first_message and "2026-07-03" in fake.first_message
    assert answer.result.status == "ok"
    assert answer.result.cost_usd > 0
    assert answer.trace_path.parent == tmp_path and answer.trace_path.exists()


def test_an_api_failure_is_an_answer_not_an_exception(edited_quotes, tmp_path):
    client = LLMClient(client=FakeAnthropic(RuntimeError("boom")))
    answer = assistant.ask("Price it", edited_quotes, [], tmp_path, llm_client=client)
    assert answer.result.status == "error" and "boom" in answer.result.error
    assert answer.steps == []


@pytest.mark.slow
def test_user_market_survives_a_scenario_and_prices_options(edited_quotes):
    registry = ToolRegistry()
    store = register_eurates_tools(registry)
    session = add_user_market(store, edited_quotes, LIMITS)

    described = registry.dispatch("describe_session", {"session_id": session.session_id})
    assert (described.source, described.data_warnings) == ("user", LIMITS)
    scenario = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": session.session_id,
            "shifts": [{"curve": "euribor6m", "tenor": "ALL", "shift_bp": 10.0}],
        },
    )
    assert store.get(scenario.new_session_id).data_warnings == LIMITS

    args = {"product": "steepener", "maturity": "5Y", "direction": "receive"}
    terms = {"leverage": 4, "floor_pct": 0, "cap_pct": 6, "rho": 0.75}
    priced = registry.dispatch("price_trade", {"session_id": session.session_id, **args, **terms})
    trade = make_steepener(
        edited_quotes.valuation_date, "5Y", 10e6, leverage=4.0, floor=0.0, cap=0.06, rho=0.75
    )
    assert priced.pv_eur == pytest.approx(trade.pv_eur(edited_quotes.market()), abs=0.01)
    assert set(LIMITS) <= set(priced.warnings)


def test_a_market_without_vols_is_refused(edited_quotes):
    store = register_eurates_tools(ToolRegistry())
    with pytest.raises(ValueError, match="vol cube"):
        add_user_market(store, replace(edited_quotes, cube=None), [])


def test_api_key_presence(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert not assistant.has_api_key()
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    assert assistant.has_api_key()
