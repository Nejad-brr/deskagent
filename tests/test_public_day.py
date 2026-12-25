"""Offline tests for the real-market ground truth (ADR-011), on a stand-in for the download."""

import dataclasses
import json

import pytest
from eurates.data.public_market import ParQuote, PublicMarket
from eurates.products import MarketQuotes, sample_quotes, with_vols
from eurates.products import sample_vol_grid as vol_grid
from typer.testing import CliRunner

from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import public, register_eurates_tools
from deskagent.toolpacks.eurates_pack.session import SessionStore, short_end_warnings
from deskagent.toolpacks.eurates_pack.user_market import add_user_market
from evals import run as eval_run
from evals.fixtures import public_day
from evals.schema import load_cases


@pytest.fixture(scope="module")
def market() -> PublicMarket:
    """Synthetic quotes with the holes of a public day: ESTR at 1W, then nothing before 1Y."""
    quotes = sample_quotes()

    def par(rates):
        return {t: ParQuote(t, r, 5, 0.3) for t, r in rates.items() if t.endswith("Y")}

    ois, irs = par(quotes.ois), par(quotes.irs)
    curves = MarketQuotes(
        quotes.valuation_date,
        {"1W": quotes.ois["1W"], **{t: q.rate for t, q in ois.items()}},
        {"6M": quotes.depo["6M"]},
        {t: q.rate for t, q in irs.items()},
    )
    priced = with_vols(curves, vol_grid()).market()
    return PublicMarket(
        quotes.valuation_date,
        priced.estr,
        priced.euribor,
        quotes.ois["1W"],
        quotes.depo["6M"],
        ois,
        irs,
        [],
    )


def test_ground_truth_matches_what_the_tools_return(market, monkeypatch):
    """The two are computed separately: a gap would fail every `public` case for no reason."""
    monkeypatch.setattr(public, "load_public_market", lambda day: market)
    registry = ToolRegistry()
    register_eurates_tools(registry)
    session = registry.dispatch(
        "create_market_session",
        {"source": "public", "valuation_date": market.valuation_date.isoformat()},
    )

    def call(tool, **args):
        return registry.dispatch(tool, {"session_id": session.session_id, **args})

    def forward(expiry, tenor):
        return call("get_forward_swap_rate", expiry=expiry, tenor=tenor).forward_pct

    rates = call("get_zero_rates", curve="estr", tenors=["2Y", "10Y"]).rates
    slope = call("get_curve_spreads", curve="estr", segments=[["2Y", "10Y"]]).spreads[0]
    carry = call("compute_carry_rolldown", curve="estr", maturity="7Y", horizon_months=6)
    swap = call("price_trade", product="swap", maturity="10Y", direction="pay", fixed_rate_pct=3.0)
    rally = call("run_trade_scenario", trade_id=swap.trade_id, parallel_bp=-40)
    swaption = call(
        "price_trade",
        product="swaption",
        maturity="10Y",
        expiry="5Y",
        direction="pay",
        strike_offset_bp=0,
    )
    steepener = call(
        "price_trade",
        product="steepener",
        maturity="10Y",
        direction="receive",
        leverage=4,
        floor_pct=0,
        cap_pct=6,
        rho=0.75,
    )
    expected = {
        "estr_zero_2y_pct": rates[0].zero_rate_pct,
        "estr_zero_10y_pct": rates[1].zero_rate_pct,
        "estr_2s10s_bp": slope.spread_bp,
        "carry_estr_7y_6m_total_bp": carry.total_bp,
        "carry_estr_7y_6m_breakeven_bp": carry.breakeven_yield_rise_bp,
        "payer_10y_300_pv_eur": swap.pv_eur,
        "payer_10y_300_dv01_eur": call("compute_trade_risk", trade_id=swap.trade_id).dv01_eur,
        "payer_10y_300_down40_pnl_eur": rally.pnl_eur,
        "payer_5y10y_atm_premium_bp": swaption.pv_bp,
        "payer_5y10y_atm_strike_pct": swaption.fixed_rate_pct,
        "steepener_10y_pv_eur": steepener.pv_eur,
        "steepener_10y_fair_spread_bp": steepener.fair_funding_spread_bp,
        "holdout_fwd_swap_5y5y_pct": forward("5Y", "5Y"),
        "holdout_fwd_swap_10y10y_pct": forward("10Y", "10Y"),
    }
    values = public_day.public_fixtures(market)
    assert values == pytest.approx({f"public_{k}": v for k, v in expected.items()}, rel=1e-6)
    used = {
        check.expected.key
        for case in load_cases()
        for check in case.ground_truth.numeric
        if check.expected.key.startswith(public_day.KEY_PREFIX)
    }
    assert used == set(values)


def test_missing_estr_fixing_is_refused(market, monkeypatch, tmp_path):
    """The ECB portal stalls at random, and eurates then builds a different curve."""
    path = tmp_path / "values.json"
    monkeypatch.setattr(public_day, "PUBLIC_VALUES_PATH", path)
    monkeypatch.setattr(public_day, "PUBLIC_FINGERPRINT", public_day.fingerprint(market))
    without = dataclasses.replace(market, estr_fixing=None)

    monkeypatch.setattr(public_day, "load_public_market", lambda day, cache: without)
    with pytest.raises(public_day.PublicDayMismatch, match="run the same command again"):
        public_day.build_public_values()
    assert not path.exists()

    monkeypatch.setattr(public_day, "load_public_market", lambda day, cache: market)
    assert public_day.build_public_values() == len(public_day.load_public_values(path))


def test_values_of_another_market_are_ignored(tmp_path):
    path = tmp_path / "values.json"
    assert public_day.load_public_values(path) == {}
    path.write_text(json.dumps({"fingerprint": "other", "values": {"public_x": 1.0}}))
    assert public_day.load_public_values(path) == {}


def test_a_run_without_the_local_values_stops_before_spending(monkeypatch):
    monkeypatch.setattr(eval_run, "load_public_values", dict)
    monkeypatch.setattr(eval_run, "run_cases", lambda *a, **k: pytest.fail("cases were run"))
    result = CliRunner().invoke(eval_run.app, ["--tags", "public"])
    assert result.exit_code == 1
    assert "evals.fixtures.build --public" in result.output


def test_interpolated_short_end_is_flagged_in_both_market_sources(market, monkeypatch):
    [warning] = short_end_warnings({"1W": 0.02, "1Y": 0.02})
    assert short_end_warnings({"1W": 0.02, "3M": 0.02, "1Y": 0.02}) == []
    assert short_end_warnings({"1Y": 0.02}) == []  # flat below 1Y: eurates already says so

    monkeypatch.setattr(public, "load_public_market", lambda day: market)
    session, handles, _ = public.load_public_session(market.valuation_date)
    assert warning in session.data_warnings
    quotes = handles.market_quotes(market.valuation_date)
    user = add_user_market(SessionStore(), quotes, [f"limit {i}" for i in range(20)])
    assert user.data_warnings[0] == warning and len(user.data_warnings) == 10
