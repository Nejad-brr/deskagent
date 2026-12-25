"""Ground truth on one REAL market day, kept on the machine that built it (ADR-011).

The rates come from free public sources whose terms do not clearly allow republishing them,
so neither the rates nor the prices derived from them are committed. The repository holds the
date and a fingerprint of the quotes: two machines that build this file grade against exactly
the same market, or the build fails.

Same rule as build.py: straight from eurates, never through a deskagent tool. The vols are the
synthetic grid, as in a `source="public"` session.

Run: `python -m evals.fixtures.build --public`
"""

import hashlib
import json
from datetime import date
from pathlib import Path

from eurates.conventions.schedule import add_tenor
from eurates.data.public_market import PublicMarket, load_public_market
from eurates.instruments.swaption import forward_swap_rate, make_swaption
from eurates.products import (
    MarketQuotes,
    Scenario,
    make_steepener,
    make_swap_trade,
    make_swaption_trade,
    risk_summary,
    sample_vol_grid,
    scenario_breakdown,
    with_vols,
)
from eurates.rv.carry import carry_rolldown

PUBLIC_DAY = date(2026, 12, 22)
#: SHA-256 of the day's quotes (see `fingerprint`). Changing it means changing the market.
PUBLIC_FINGERPRINT = "3a6bd1a477a961348a42a1e6a69d37eed9519cef3ff7d362011015c65c427bb5"
CACHE_DIR = Path(__file__).resolve().parents[2] / "data" / "private"
PUBLIC_VALUES_PATH = CACHE_DIR / "eval_values.json"
KEY_PREFIX = "public_"

_NOTIONAL_EUR = 10_000_000.0


class PublicDayMismatch(RuntimeError):
    """The downloaded quotes are not the ones the public cases were written for."""


def fingerprint(market: PublicMarket) -> str:
    """Hash of every quote the curves are built from, to a millionth of a bp."""
    quotes = {
        "day": market.valuation_date.isoformat(),
        "estr_fixing": None if market.estr_fixing is None else f"{market.estr_fixing:.10f}",
        "euribor6m_fixing": f"{market.euribor6m_fixing:.10f}",
        "ois": {tenor: f"{q.rate:.10f}" for tenor, q in market.ois.items()},
        "irs": {tenor: f"{q.rate:.10f}" for tenor, q in market.irs.items()},
    }
    return hashlib.sha256(json.dumps(quotes, sort_keys=True).encode()).hexdigest()


def public_fixtures(market: PublicMarket) -> dict[str, float]:
    """Every `public_*` value used by evals/cases/*.yaml, on `market`."""
    day, estr, euribor = market.valuation_date, market.estr, market.euribor
    front = {} if market.estr_fixing is None else {"1W": market.estr_fixing}
    quotes = with_vols(
        MarketQuotes(
            day,
            {**front, **{tenor: q.rate for tenor, q in market.ois.items()}},
            {"6M": market.euribor6m_fixing},
            {tenor: q.rate for tenor, q in market.irs.items()},
        ),
        sample_vol_grid(),
    )
    priced = quotes.market()

    def estr_zero(tenor: str) -> float:
        return estr.zero_rate(add_tenor(day, tenor))

    values = {
        "estr_zero_2y_pct": estr_zero("2Y") * 100,
        "estr_zero_10y_pct": estr_zero("10Y") * 100,
        "estr_2s10s_bp": (estr_zero("10Y") - estr_zero("2Y")) * 1e4,
    }

    carry = carry_rolldown(estr.zero_rate, 7.0, 0.5, estr.zero_rate(0.5))
    values["carry_estr_7y_6m_total_bp"] = carry["total_pa_bp"]
    values["carry_estr_7y_6m_breakeven_bp"] = carry["total"] / (7.0 - 0.5) * 1e4

    payer = make_swap_trade(day, "10Y", 0.03, _NOTIONAL_EUR, payer=True)
    values["payer_10y_300_pv_eur"] = payer.pv_eur(priced)
    values["payer_10y_300_dv01_eur"] = risk_summary(payer, quotes).dv01_eur
    move = scenario_breakdown(payer, quotes, Scenario(parallel_bp=-40.0))
    values["payer_10y_300_down40_pnl_eur"] = move["total"]

    swaption = make_swaption_trade(day, "5Y", "10Y", 0.0, _NOTIONAL_EUR)
    forward = swaption.fair_rate(priced)
    atm = make_swaption_trade(day, "5Y", "10Y", forward, _NOTIONAL_EUR)
    values["payer_5y10y_atm_premium_bp"] = atm.pv_eur(priced) / _NOTIONAL_EUR * 1e4
    values["payer_5y10y_atm_strike_pct"] = forward * 100

    steepener = make_steepener(
        day, "10Y", _NOTIONAL_EUR, leverage=4.0, floor=0.0, cap=0.06, rho=0.75
    )
    values["steepener_10y_pv_eur"] = steepener.pv_eur(priced)
    values["steepener_10y_fair_spread_bp"] = steepener.fair_funding_spread(priced) * 1e4

    # --- holdout: frozen once committed, see evals/README.md --------------------
    for expiry, tenor in (("5Y", "5Y"), ("10Y", "10Y")):
        swpt = make_swaption(day, expiry, tenor, strike=0.0)
        values[f"holdout_fwd_swap_{expiry.lower()}{tenor.lower()}_pct"] = (
            forward_swap_rate(swpt.fixed_schedule, swpt.float_schedule, euribor, estr) * 100
        )
    return {f"{KEY_PREFIX}{key}": float(value) for key, value in values.items()}


def build_public_values() -> int:
    """Download the day if needed, check it, write `PUBLIC_VALUES_PATH`; return the count."""
    market = load_public_market(PUBLIC_DAY, CACHE_DIR)
    if (found := fingerprint(market)) != PUBLIC_FINGERPRINT:
        why = (
            "the ESTR fixing could not be downloaded: run the same command again"
            if market.estr_fixing is None
            else "the source published different data, or eurates now reads it differently"
        )
        raise PublicDayMismatch(f"quotes for {PUBLIC_DAY} do not match ({found[:12]}): {why}")
    values = public_fixtures(market)
    payload = {"fingerprint": found, "values": {k: values[k] for k in sorted(values)}}
    PUBLIC_VALUES_PATH.write_text(json.dumps(payload, indent=2) + "\n")
    return len(values)


def load_public_values(path: Path = PUBLIC_VALUES_PATH) -> dict[str, float]:
    """The values built on this machine; empty if absent or built for another market."""
    if not path.exists():
        return {}
    payload = json.loads(path.read_text())
    return payload["values"] if payload["fingerprint"] == PUBLIC_FINGERPRINT else {}
