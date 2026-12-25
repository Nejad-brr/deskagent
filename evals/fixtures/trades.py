"""Ground truth for the whole-trade cases (ADR-008), straight from `eurates.products`.

Same rule as build.py: never computed through a deskagent tool. Synthetic
market, EUR 10,000,000 notional, fixed valuation date.
"""

from eurates.products import (
    Scenario,
    Steepener,
    make_cms_swap,
    make_steepener,
    make_swap_trade,
    make_swaption_trade,
    risk_summary,
    sample_quotes,
    scenario_breakdown,
)

_NOTIONAL_EUR = 10_000_000.0


def whole_trade_fixtures() -> dict[str, float]:
    """Every `trade_*` and `holdout_trades_*` value used by evals/cases/*.yaml."""
    quotes = sample_quotes()
    day, market = quotes.valuation_date, quotes.market()

    def steepener(maturity: str, **terms: float) -> Steepener:
        terms = {"leverage": 4.0, "floor": 0.0, "cap": 0.06, "rho": 0.75, **terms}
        return make_steepener(day, maturity, _NOTIONAL_EUR, **terms)

    values: dict[str, float] = {}

    five = steepener("5Y")
    values["trade_steepener_5y_pv_eur"] = five.pv_eur(market)
    values["trade_steepener_5y_fair_spread_bp"] = five.fair_funding_spread(market) * 1e4

    ten = steepener("10Y")
    risk = risk_summary(ten, quotes)
    values["trade_steepener_10y_dv01_eur"] = risk.dv01_eur
    values["trade_steepener_10y_vega_eur"] = risk.vega_eur_per_bp
    values["trade_steepener_10y_correlation_eur"] = risk.correlation_eur_per_pt
    move = scenario_breakdown(ten, quotes, Scenario(parallel_bp=25.0, slope_bp=50.0))
    values["trade_steepener_10y_up25_steeper50_pnl_eur"] = move["total"]
    values["trade_steepener_10y_up25_steeper50_slope_pnl_eur"] = move["slope_bp"]

    receiver = make_swap_trade(day, "10Y", 0.03, _NOTIONAL_EUR, payer=False)
    values["trade_receiver_10y_300_pv_eur"] = receiver.pv_eur(market)
    values["trade_receiver_10y_300_dv01_eur"] = risk_summary(receiver, quotes).dv01_eur

    forward = make_swaption_trade(day, "5Y", "10Y", 0.0, _NOTIONAL_EUR).fair_rate(market)
    payer = make_swaption_trade(day, "5Y", "10Y", forward + 0.0050, _NOTIONAL_EUR)
    values["trade_payer_5y10y_otm50_premium_bp"] = payer.pv_eur(market) / _NOTIONAL_EUR * 1e4
    values["trade_payer_5y10y_otm50_strike_pct"] = (forward + 0.0050) * 100

    cms = make_cms_swap(day, "10Y", "10Y", _NOTIONAL_EUR)
    values["trade_cms10_swap_10y_fair_spread_bp"] = cms.fair_funding_spread(market) * 1e4

    # --- holdout: frozen once committed, see evals/README.md --------------------
    seven = steepener("7Y", leverage=3.0, cap=0.05, rho=0.6)
    swap = make_swap_trade(day, "7Y", 0.0275, _NOTIONAL_EUR, payer=False)
    for name, trade in {"steepener": seven, "receiver": swap}.items():
        values[f"holdout_trades_7y_{name}_pv_eur"] = trade.pv_eur(market)
        values[f"holdout_trades_7y_{name}_dv01_eur"] = risk_summary(trade, quotes).dv01_eur

    # Bought receiver swaption 25bp out of the money, then vols down 10bp.
    forward_3y7y = make_swaption_trade(day, "3Y", "7Y", 0.0, _NOTIONAL_EUR).fair_rate(market)
    receiver_option = make_swaption_trade(
        day, "3Y", "7Y", forward_3y7y - 0.0025, _NOTIONAL_EUR, payer=False
    )
    values["holdout_receiver_3y7y_otm25_pv_eur"] = receiver_option.pv_eur(market)
    values["holdout_receiver_3y7y_otm25_vol_down10_pnl_eur"] = scenario_breakdown(
        receiver_option, quotes, Scenario(vol_bp=-10.0)
    )["total"]

    return {key: float(value) for key, value in values.items()}
