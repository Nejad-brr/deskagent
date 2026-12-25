"""Real EUR curves from free public data, as a MarketSession (ADR-008)."""

import uuid
from datetime import date

import numpy as np
from eurates.data.public_market import PublicMarket, load_public_market
from eurates.data.public_sources import (
    MarketDataUnavailable,
    SourceUnreachable,
    latest_complete_day,
)
from eurates.products import MarketQuotes, sample_vol_grid, with_vols

from deskagent.registry.base import ToolError
from deskagent.toolpacks.eurates_pack.session import (
    MAX_DATA_WARNINGS,
    MarketSession,
    SessionHandles,
    short_end_warnings,
)

SYNTHETIC_MARKET_WARNING = "synthetic demo market, not real levels"
SYNTHETIC_VOLS_WARNING = (
    "vols are synthetic (no free source quotes them): option and CMS values are illustrative"
)
INDICATIVE_CURVES_WARNING = "curves are indicative: medians of publicly reported trades"


def _quotes(market: PublicMarket) -> MarketQuotes:
    front = {} if market.estr_fixing is None else {"1W": market.estr_fixing}
    return MarketQuotes(
        market.valuation_date,
        {**front, **{tenor: q.rate for tenor, q in market.ois.items()}},
        {"6M": market.euribor6m_fixing},
        {tenor: q.rate for tenor, q in market.irs.items()},
    )


def load_public_session(
    day: date | None,
) -> tuple[MarketSession, SessionHandles, float] | ToolError:
    """Load `day` (default: the latest complete one) and put the synthetic vol grid on it.

    Returns the session, its handles and the worst ATM vol error in bp, or a
    ToolError if the day is unpublished or a source is down.
    """
    try:
        market = load_public_market(day or latest_complete_day(date.today()))
    except MarketDataUnavailable as exc:
        return ToolError(
            code="DATA_UNAVAILABLE",
            message=str(exc),
            hint="omit valuation_date to get the latest complete day, or tell the user this day "
            "has no usable public data; do not silently fall back to the synthetic market",
        )
    except SourceUnreachable as exc:
        return ToolError(
            code="DATA_UNAVAILABLE",
            message=str(exc),
            hint="a data source is not responding: retry once, then tell the user; do not "
            "silently fall back to the synthetic market",
        )

    grid = sample_vol_grid()
    quotes = with_vols(_quotes(market), grid)
    achieved_bp = np.array([[p.vol(p.forward) * 1e4 for p in row] for row in quotes.cube.grid])
    warnings = [
        SYNTHETIC_VOLS_WARNING,
        INDICATIVE_CURVES_WARNING,
        *short_end_warnings(quotes.ois),
        *market.warnings,
    ]
    session = MarketSession(
        session_id=f"base-{uuid.uuid4().hex[:8]}",
        valuation_date=market.valuation_date,
        source="public",
        data_warnings=warnings[:MAX_DATA_WARNINGS],
    )
    handles = SessionHandles(
        estr_curve=market.estr,
        euribor_curve=market.euribor,
        cube=quotes.cube,
        vol_quotes={},
        ois_quotes=quotes.ois,
        depo_quotes=quotes.depo,
        irs_quotes=quotes.irs,
    )
    return session, handles, float(np.max(np.abs(achieved_bp - grid.atm_bp)))
