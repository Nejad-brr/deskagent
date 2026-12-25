"""A market already loaded elsewhere (the desk app), as a MarketSession (ADR-009)."""

import uuid

from eurates.products import MarketQuotes

from deskagent.toolpacks.eurates_pack.session import (
    MAX_DATA_WARNINGS,
    MarketSession,
    SessionHandles,
    SessionStore,
    short_end_warnings,
)


def add_user_market(store: SessionStore, quotes: MarketQuotes, limits: list[str]) -> MarketSession:
    """Register `quotes` in `store` so that every tool prices on exactly this market.

    `limits` says what is wrong with the data (synthetic vols, thin quotes...). It becomes the
    session's `data_warnings`, which `price_trade` repeats on every price. Raises ValueError
    without a vol cube, and eurates' BootstrapError if the curves cannot be built.
    """
    if quotes.cube is None:
        raise ValueError("the market has no vol cube")
    market = quotes.market()
    session = MarketSession(
        session_id=f"base-{uuid.uuid4().hex[:8]}",
        valuation_date=quotes.valuation_date,
        source="user",
        data_warnings=[*short_end_warnings(quotes.ois), *limits][:MAX_DATA_WARNINGS],
    )
    handles = SessionHandles(
        estr_curve=market.estr,
        euribor_curve=market.euribor,
        cube=quotes.cube,
        vol_quotes={},
        ois_quotes=dict(quotes.ois),
        depo_quotes=dict(quotes.depo),
        irs_quotes=dict(quotes.irs),
    )
    return store.create(session, handles)
