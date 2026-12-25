"""Offline tests for the whole-trade tools and the public market source (ADR-008).

They run eurates locally and never touch the network or the Anthropic API: the
public market is built from synthetic quotes standing in for the downloads.
"""

import json

import pytest
from eurates.data.public_market import ParQuote, PublicMarket
from eurates.data.public_sources import MarketDataUnavailable, SourceUnreachable
from eurates.products import (
    Scenario,
    make_cms_swap,
    make_steepener,
    make_swap_trade,
    make_swaption_trade,
    risk_summary,
    sample_quotes,
    scenario_pv,
)

from deskagent.registry.base import ToolError
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import public, register_eurates_tools

NOTIONAL = 10_000_000.0
STEEPENER = {
    "product": "steepener",
    "maturity": "3Y",
    "direction": "receive",
    "leverage": 4,
    "floor_pct": 0,
    "cap_pct": 6,
    "rho": 0.75,
}

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def desk():
    """A registry with one synthetic session, shared because nothing mutates it."""
    registry = ToolRegistry()
    store = register_eurates_tools(registry)
    session = registry.dispatch("create_market_session", {})
    return registry, store, session.session_id


@pytest.fixture(scope="module")
def quotes():
    return sample_quotes()


@pytest.fixture(scope="module")
def steepener_id(desk):
    registry, _, sid = desk
    return registry.dispatch("price_trade", {"session_id": sid, **STEEPENER}).trade_id


def _price(desk, **terms):
    registry, _, sid = desk
    return registry.dispatch("price_trade", {"session_id": sid, **terms})


# --------------------------------------------------------------------- #
# price_trade
# --------------------------------------------------------------------- #
def test_every_product_matches_the_engine(desk, quotes):
    day, market = quotes.valuation_date, quotes.market()
    cases = [
        (
            {"product": "swap", "maturity": "10Y", "direction": "pay", "fixed_rate_pct": 2.5},
            make_swap_trade(day, "10Y", 0.025, NOTIONAL),
        ),
        (
            {
                "product": "swaption",
                "expiry": "5Y",
                "maturity": "10Y",
                "direction": "receive",
                "fixed_rate_pct": 3,
                "sold": True,
            },
            make_swaption_trade(day, "5Y", "10Y", 0.03, NOTIONAL, payer=False, bought=False),
        ),
        (
            {
                "product": "cms_swap",
                "maturity": "5Y",
                "cms_tenor": "10Y",
                "direction": "pay",
                "funding_spread_bp": 20,
            },
            make_cms_swap(day, "5Y", "10Y", NOTIONAL, funding_spread=0.002, receive_cms=False),
        ),
        (
            STEEPENER,
            make_steepener(day, "3Y", NOTIONAL, leverage=4, floor=0.0, cap=0.06, rho=0.75),
        ),
    ]
    for terms, trade in cases:
        out = _price(desk, **terms)
        assert out.pv_eur == pytest.approx(trade.pv_eur(market), abs=0.01), terms["product"]
        assert out.pv_bp == pytest.approx(out.pv_eur / NOTIONAL * 1e4)


def test_at_market_and_break_even_levels_are_worth_zero(desk):
    swap = _price(desk, product="swap", maturity="10Y", direction="receive")
    assert swap.pv_eur == pytest.approx(0.0, abs=0.01)
    assert swap.fixed_rate_pct == swap.market_rate_pct
    spread = _price(desk, **STEEPENER).fair_funding_spread_bp
    fair = _price(desk, **STEEPENER, funding_spread_bp=spread)
    assert fair.pv_eur == pytest.approx(0.0, abs=0.01)


def test_strike_offset_is_measured_from_the_forward(desk):
    terms = {"product": "swaption", "expiry": "5Y", "maturity": "10Y", "direction": "pay"}
    atm, otm = _price(desk, **terms), _price(desk, **terms, strike_offset_bp=50)
    assert atm.fixed_rate_pct == pytest.approx(atm.market_rate_pct)
    assert otm.fixed_rate_pct == pytest.approx(otm.market_rate_pct + 0.50)
    assert 0 < otm.pv_eur < atm.pv_eur


def test_coupons_only_on_request_and_capped(desk):
    assert _price(desk, **STEEPENER).coupons == []
    out = _price(desk, **STEEPENER, include_coupons=True, coupon_frequency_months=3)
    assert len(out.coupons) == 10 and out.coupons_omitted == 2
    assert all(0 <= c.expected_coupon_pct <= 6 for c in out.coupons)


def test_trade_reprices_on_a_scenario_session(desk, quotes):
    registry, _, sid = desk
    shifts = [
        {"curve": c, "tenor": "ALL", "shift_bp": 50} for c in ("estr", "euribor6m")
    ]  # same move as Scenario(parallel_bp=50, vol_bp=5)
    scn = registry.dispatch(
        "run_curve_scenario", {"session_id": sid, "shifts": shifts, "vol_shift_bp": 5}
    )
    out = registry.dispatch("price_trade", {"session_id": scn.new_session_id, **STEEPENER})
    trade = make_steepener(
        quotes.valuation_date, "3Y", NOTIONAL, leverage=4, floor=0.0, cap=0.06, rho=0.75
    )
    expected = scenario_pv(trade, quotes, Scenario(parallel_bp=50, vol_bp=5))
    assert out.pv_eur == pytest.approx(expected, abs=0.5)
    assert public.SYNTHETIC_MARKET_WARNING in out.warnings  # inherited from the parent


@pytest.mark.parametrize(
    "terms, code, mention",
    [
        ({"product": "steepener", "maturity": "5Y", "direction": "pay"}, "VALIDATION", "rho"),
        ({**STEEPENER, "expiry": "5Y"}, "VALIDATION", "expiry"),
        (
            {"product": "swap", "maturity": "5Y", "direction": "pay", "cap_pct": 5},
            "VALIDATION",
            "cap_pct",
        ),
        ({"product": "swaption", "maturity": "5Y", "direction": "pay"}, "VALIDATION", "expiry"),
        (
            {
                "product": "swaption",
                "expiry": "1Y",
                "maturity": "5Y",
                "direction": "pay",
                "fixed_rate_pct": 2,
                "strike_offset_bp": 10,
            },
            "VALIDATION",
            "not both",
        ),
        ({"product": "swap", "maturity": "banana", "direction": "pay"}, "UNPRICEABLE", "banana"),
        ({**STEEPENER, "floor_pct": 8}, "UNPRICEABLE", "floor"),
        ({**STEEPENER, "maturity": "20Y"}, "UNPRICEABLE", ""),  # beyond the 10Y vols
    ],
)
def test_bad_terms_are_structured_errors(desk, terms, code, mention):
    out = _price(desk, **terms)
    assert isinstance(out, ToolError)
    assert out.code == code and out.hint
    assert mention in out.message


# --------------------------------------------------------------------- #
# compute_trade_risk, run_trade_scenario
# --------------------------------------------------------------------- #
def test_risk_matches_the_engine(desk, quotes, steepener_id):
    registry, _, sid = desk
    out = registry.dispatch("compute_trade_risk", {"session_id": sid, "trade_id": steepener_id})
    trade = make_steepener(
        quotes.valuation_date, "3Y", NOTIONAL, leverage=4, floor=0.0, cap=0.06, rho=0.75
    )
    risk = risk_summary(trade, quotes)
    assert out.dv01_eur == pytest.approx(risk.dv01_eur, abs=0.01)
    assert out.vega_eur == pytest.approx(risk.vega_eur_per_bp, abs=0.01)
    assert out.correlation_eur == pytest.approx(risk.correlation_eur_per_pt, abs=0.01)
    assert out.dv01_ladder == [] and out.vega_ladder == []


def test_ladder_is_capped_and_accounts_for_the_whole_dv01(desk):
    registry, _, sid = desk
    terms = {"product": "swaption", "expiry": "5Y", "maturity": "10Y", "direction": "pay"}
    trade_id = _price(desk, **terms).trade_id
    out = registry.dispatch(
        "compute_trade_risk", {"session_id": sid, "trade_id": trade_id, "include_ladder": True}
    )
    assert 0 < len(out.dv01_ladder) <= 8 and 0 < len(out.vega_ladder) <= 8
    sizes = [abs(p.dv01_eur) for p in out.dv01_ladder]
    assert sizes == sorted(sizes, reverse=True)
    total = sum(p.dv01_eur for p in out.dv01_ladder) + out.dv01_other_pillars_eur
    assert total == pytest.approx(out.dv01_eur, rel=0.01)
    assert len(out.model_dump_json()) < 2500  # it goes into the model's context


def test_swap_has_no_vega_nor_correlation(desk):
    registry, _, sid = desk
    trade_id = _price(desk, product="swap", maturity="5Y", direction="pay").trade_id
    out = registry.dispatch("compute_trade_risk", {"session_id": sid, "trade_id": trade_id})
    assert out.dv01_eur > 0
    assert out.vega_eur is None and out.correlation_eur is None


def test_scenario_parts_add_up(desk, steepener_id):
    registry, store, sid = desk
    sessions = store.session_ids()
    out = registry.dispatch(
        "run_trade_scenario",
        {
            "session_id": sid,
            "trade_id": steepener_id,
            "parallel_bp": 25,
            "slope_bp": 25,
            "vol_bp": 5,
            "correlation_pts": -5,
        },
    )
    parts = (
        out.parallel_pnl_eur
        + out.slope_pnl_eur
        + out.vol_pnl_eur
        + out.correlation_pnl_eur
        + out.cross_pnl_eur
    )
    assert parts == pytest.approx(out.pnl_eur, abs=0.01)
    assert out.scenario_pv_eur - out.base_pv_eur == pytest.approx(out.pnl_eur)
    assert out.slope_pnl_eur > 0 and out.correlation_pnl_eur > 0
    assert store.session_ids() == sessions


def test_risk_and_scenario_errors(desk, steepener_id):
    registry, _, sid = desk
    swap_id = _price(desk, product="swap", maturity="5Y", direction="pay").trade_id

    def code(tool, **args):
        out = registry.dispatch(tool, args)
        assert isinstance(out, ToolError) and out.hint
        return out.code

    assert code("compute_trade_risk", session_id=sid, trade_id="trd-x") == "UNKNOWN_TRADE"
    assert code("compute_trade_risk", session_id="x", trade_id=swap_id) == "UNKNOWN_SESSION"
    assert code("price_trade", session_id="x", **STEEPENER) == "UNKNOWN_SESSION"
    scenario = {"session_id": sid, "trade_id": swap_id}
    assert code("run_trade_scenario", **scenario) == "VALIDATION"
    assert code("run_trade_scenario", **scenario, correlation_pts=5) == "VALIDATION"
    impossible = {"session_id": sid, "trade_id": steepener_id, "correlation_pts": 50}
    assert code("run_trade_scenario", **impossible) == "UNPRICEABLE"


# --------------------------------------------------------------------- #
# source="public"
# --------------------------------------------------------------------- #
@pytest.fixture
def public_market(monkeypatch, quotes):
    """The synthetic curves, dressed up as a downloaded day with fewer tenors."""
    market = quotes.market()

    def par(rates):
        return {t: ParQuote(t, r, 5, 0.3) for t, r in rates.items() if t.endswith("Y")}

    day = PublicMarket(
        quotes.valuation_date,
        market.estr,
        market.euribor,
        quotes.ois["1W"],
        quotes.depo["6M"],
        par(quotes.ois),
        par(quotes.irs),
        [f"warning {i}" for i in range(20)],
    )
    monkeypatch.setattr(public, "load_public_market", lambda when: day)
    monkeypatch.setattr(public, "latest_complete_day", lambda today: quotes.valuation_date)
    return day


def test_public_session_works_with_every_kind_of_tool(public_market):
    registry = ToolRegistry()
    register_eurates_tools(registry)
    session = registry.dispatch("create_market_session", {"source": "public"})
    sid = session.session_id
    assert session.data_warnings[0] == public.SYNTHETIC_VOLS_WARNING
    assert len(session.data_warnings) == 10
    assert session.cube_fit_error_bp < 1e-3
    assert registry.dispatch("describe_session", {"session_id": sid}).source == "public"

    calls = {
        "get_zero_rates": {"curve": "estr", "tenors": ["5Y"]},
        "get_smile": {"expiry": "5Y", "tenor": "10Y"},
        "price_steepener_coupon": {
            "expiry": "5Y",
            "leverage": 4,
            "floor_pct": 0,
            "cap_pct": 6,
            "rho": 0.75,
        },
        "compute_key_rate_dv01": {
            "kind": "swap",
            "curve": "euribor6m",
            "maturity": "5Y",
            "pillars": ["5Y"],
        },
        "compute_carry_rolldown": {"curve": "estr", "maturity": "5Y", "horizon_months": 3},
        "analyze_rv_curve": {"mode": "nss_fit", "curve": "euribor6m"},
        "price_trade": STEEPENER,
    }
    for tool, args in calls.items():
        out = registry.dispatch(tool, {"session_id": sid, **args})
        assert not isinstance(out, ToolError), (tool, out)
    assert public.SYNTHETIC_VOLS_WARNING in out.warnings

    scn = registry.dispatch(
        "run_curve_scenario",
        {"session_id": sid, "shifts": [{"curve": "estr", "tenor": "ALL", "shift_bp": 10}]},
    )
    child = registry.dispatch("describe_session", {"session_id": scn.new_session_id})
    assert child.source == "public" and child.data_warnings == session.data_warnings


@pytest.mark.parametrize("error", [MarketDataUnavailable, SourceUnreachable])
def test_public_data_failure_never_falls_back_to_synthetic(monkeypatch, error):
    def fail(*args):
        raise error("nothing there")

    monkeypatch.setattr(public, "load_public_market", fail)
    registry = ToolRegistry()
    store = register_eurates_tools(registry)
    out = registry.dispatch(
        "create_market_session", {"source": "public", "valuation_date": "2026-12-22"}
    )
    assert isinstance(out, ToolError) and out.code == "DATA_UNAVAILABLE"
    assert "synthetic" in out.hint
    assert store.session_ids() == []


# --------------------------------------------------------------------- #
# what the model sees
# --------------------------------------------------------------------- #
def test_new_tool_inputs_are_flat():
    registry = ToolRegistry()
    register_eurates_tools(registry)
    schemas = {s["name"]: s for s in registry.export_schemas()}
    assert len(schemas) == 17
    for name in ("price_trade", "compute_trade_risk", "run_trade_scenario"):
        assert "$defs" not in schemas[name]["input_schema"], name
        assert len(json.dumps(schemas[name])) < 5000
