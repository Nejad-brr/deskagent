"""compute_trade_risk and run_trade_scenario, on trades priced by price_trade."""

import time
from typing import Literal

from eurates.curves.bootstrap import BootstrapError
from eurates.products import (
    MarketQuotes,
    Scenario,
    Steepener,
    SwapTrade,
    key_rate_ladder,
    risk_summary,
    scenario_breakdown,
    vega_ladder,
)
from eurates.products.risk import Product
from pydantic import BaseModel, ConfigDict, Field, model_validator

from deskagent.registry.base import Tool, ToolError
from deskagent.toolpacks.eurates_pack.session import SessionStore, ToolMeta
from deskagent.toolpacks.eurates_pack.trades import unknown_session

MAX_LADDER_POINTS = 8

_CURVE_OF_FAMILY = {"OIS": "estr", "DEPO": "euribor6m", "IRS": "euribor6m"}


def _find(
    store: SessionStore, session_id: str, trade_id: str
) -> tuple[Product, MarketQuotes] | ToolError:
    """The trade and the market to value it on, or the error to return."""
    session = store.get(session_id)
    if session is None:
        return unknown_session(store, session_id)
    trade = store.get_trade(trade_id)
    if trade is None:
        known = ", ".join(store.trade_ids()) or "<no trade priced yet>"
        return ToolError(
            code="UNKNOWN_TRADE",
            message=f"no trade with id {trade_id!r}",
            hint=f"existing trades: {known}. Call price_trade first to get a trade_id.",
        )
    return trade, store.get_handles(session_id).market_quotes(session.valuation_date)


def _unpriceable(exc: Exception) -> ToolError:
    return ToolError(
        code="UNPRICEABLE",
        message=str(exc),
        hint="use smaller moves, or call price_trade again on this session_id if the trade was "
        "priced on a session with another valuation date",
    )


class ComputeTradeRisk(Tool):
    """DV01, vega and correlation risk of a whole trade, by bump and reprice.

    Works on the trade_id returned by price_trade. Every figure is the change
    of pv_eur, signed for the user's side, when one input moves:
    - dv01_eur: every ESTR and Euribor quote +1bp, ATM normal vols unchanged;
    - vega_eur: every ATM normal vol +1bp (omitted for a swap);
    - correlation_eur: rho +0.01 (steepener only).

    `include_ladder=True` also splits the DV01 by curve quote and the vega by
    expiry and swap tenor, largest first. It is slow: 5-20s for vanilla
    trades, about 40s for a 10Y steepener.

    When to use: "what's my risk / DV01 / vega on this trade", or to size a
    hedge. Ask for the ladder only when the question is WHERE the risk sits.
    When NOT to use: for one steepener coupon (use compute_key_rate_dv01), or
    for moves larger than a few bp (use run_trade_scenario: it reprices).

    Example:
        run(Input(session_id="base-a1b2c3d4", trade_id="trd-1a2b3c4d"))
        # -> Output(pv_eur=-217094.5, dv01_eur=-9119.4, vega_eur=17431.2,
        #           correlation_eur=-8671.9, ...)
    """

    name = "compute_trade_risk"
    description = (
        "Risk of a whole trade from price_trade, as the change in its pv_eur: dv01_eur (all "
        "curve quotes +1bp), vega_eur (all ATM normal vols +1bp), correlation_eur (rho +0.01, "
        "steepener only). include_ladder=true adds the DV01 by curve quote and the vega by "
        "expiry/tenor, largest first -- slow (about 40s for a steepener), so only when asked "
        "where the risk sits. For one steepener coupon use compute_key_rate_dv01; for large "
        "moves use run_trade_scenario. Errors: UNKNOWN_SESSION, UNKNOWN_TRADE, UNPRICEABLE."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        trade_id: str
        include_ladder: bool = False

    class Dv01Point(BaseModel):
        """DV01 to one curve quote."""

        model_config = ConfigDict(extra="forbid")

        curve: Literal["estr", "euribor6m"]
        pillar_tenor: str
        dv01_eur: float

    class VegaPoint(BaseModel):
        """Vega to one node of the vol grid."""

        model_config = ConfigDict(extra="forbid")

        expiry_years: float
        swap_tenor_years: float
        vega_eur: float

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        trade_id: str
        pv_eur: float
        dv01_eur: float
        vega_eur: float | None
        correlation_eur: float | None
        dv01_ladder: list["ComputeTradeRisk.Dv01Point"] = Field(
            default_factory=list, max_length=MAX_LADDER_POINTS
        )
        dv01_other_pillars_eur: float | None = None  # what the listed pillars leave out
        vega_ladder: list["ComputeTradeRisk.VegaPoint"] = Field(
            default_factory=list, max_length=MAX_LADDER_POINTS
        )
        vega_other_nodes_eur: float | None = None
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "ComputeTradeRisk.Input"):
        start = time.perf_counter()
        found = _find(self._store, input.session_id, input.trade_id)
        if isinstance(found, ToolError):
            return found
        trade, quotes = found
        has_vega = not isinstance(trade, SwapTrade)

        ladders = {}
        try:
            risk = risk_summary(trade, quotes)
            if input.include_ladder:
                listed, rest = _largest(key_rate_ladder(trade, quotes))
                ladders["dv01_ladder"] = [
                    ComputeTradeRisk.Dv01Point(
                        curve=_CURVE_OF_FAMILY[family], pillar_tenor=tenor, dv01_eur=value
                    )
                    for (family, tenor), value in listed
                ]
                ladders["dv01_other_pillars_eur"] = rest
                if has_vega:
                    listed, rest = _largest(vega_ladder(trade, quotes.market()))
                    ladders["vega_ladder"] = [
                        ComputeTradeRisk.VegaPoint(
                            expiry_years=round(float(expiry), 2),
                            swap_tenor_years=float(tenor),
                            vega_eur=value,
                        )
                        for (expiry, tenor), value in listed
                    ]
                    ladders["vega_other_nodes_eur"] = rest
        except (ValueError, BootstrapError) as exc:
            return _unpriceable(exc)

        return ComputeTradeRisk.Output(
            session_id=input.session_id,
            trade_id=input.trade_id,
            pv_eur=float(risk.pv_eur),
            dv01_eur=risk.dv01_eur,
            vega_eur=risk.vega_eur_per_bp if has_vega else None,
            correlation_eur=risk.correlation_eur_per_pt,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
            **ladders,
        )


def _largest(ladder: dict[tuple, float]) -> tuple[list[tuple[tuple, float]], float]:
    """The biggest non-zero entries, and the sum of everything else."""
    ranked = sorted(ladder.items(), key=lambda item: -abs(item[1]))
    listed = [(key, float(value)) for key, value in ranked[:MAX_LADDER_POINTS] if value != 0.0]
    return listed, float(sum(ladder.values()) - sum(value for _, value in listed))


class RunTradeScenario(Tool):
    """Reprice a whole trade after a market move and explain the P&L by driver.

    Works on the trade_id returned by price_trade. Combine any of:
    - parallel_bp: every curve quote;
    - slope_bp: 30Y minus 2Y. +50 = 2Y down 25bp and 30Y up 25bp, linear in
      between (a steepening); -50 is the matching flattening;
    - vol_bp: every ATM normal vol;
    - correlation_pts: rho in points (+5 = +0.05), steepener only.

    pnl_eur is the full repricing. The *_pnl_eur fields are each move alone,
    and cross_pnl_eur is what the moves add by happening together, so the
    parts sum to pnl_eur: cite them, never add or subtract them yourself.

    When to use: "what do I make or lose if ..." on a trade.
    When NOT to use: to move single pillars, or to read rates, forwards or a
    single coupon after a move -- use run_curve_scenario, then price_trade or
    the lookup tools on its new session.

    Example:
        run(Input(session_id="base-a1b2c3d4", trade_id="trd-1a2b3c4d",
                  parallel_bp=25, slope_bp=25))
        # -> Output(base_pv_eur=-217094.5, scenario_pv_eur=83909.4,
        #           pnl_eur=301003.9, parallel_pnl_eur=-225043.9,
        #           slope_pnl_eur=530193.4, cross_pnl_eur=-4145.6, ...)
    """

    name = "run_trade_scenario"
    description = (
        "Reprice a whole trade from price_trade after a market move and split its P&L by "
        "driver. Set at least one of parallel_bp (all curve quotes), slope_bp (30Y minus 2Y: "
        "+50 = 2Y -25bp, 30Y +25bp), vol_bp (all ATM normal vols), correlation_pts (rho, +5 = "
        "+0.05, steepener only). Returns base_pv_eur, scenario_pv_eur, pnl_eur, each move's own "
        "P&L and cross_pnl_eur, which add up to pnl_eur. No new session is created. To move "
        "single pillars, use run_curve_scenario then price_trade on the new session. Errors: "
        "UNKNOWN_SESSION, UNKNOWN_TRADE, VALIDATION, UNPRICEABLE."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        trade_id: str
        parallel_bp: float = Field(default=0.0, ge=-500, le=500)
        slope_bp: float = Field(default=0.0, ge=-500, le=500)
        vol_bp: float = Field(default=0.0, ge=-200, le=200)
        correlation_pts: float = Field(default=0.0, ge=-200, le=200)

        @model_validator(mode="after")
        def _some_move(self) -> "RunTradeScenario.Input":
            if not (self.parallel_bp or self.slope_bp or self.vol_bp or self.correlation_pts):
                raise ValueError(
                    "set at least one of parallel_bp, slope_bp, vol_bp, correlation_pts"
                )
            return self

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        trade_id: str
        base_pv_eur: float
        scenario_pv_eur: float
        pnl_eur: float
        parallel_pnl_eur: float
        slope_pnl_eur: float
        vol_pnl_eur: float
        correlation_pnl_eur: float
        cross_pnl_eur: float
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "RunTradeScenario.Input"):
        start = time.perf_counter()
        found = _find(self._store, input.session_id, input.trade_id)
        if isinstance(found, ToolError):
            return found
        trade, quotes = found
        if input.correlation_pts and not isinstance(trade, Steepener):
            return ToolError(
                code="VALIDATION",
                message="this trade does not depend on a correlation",
                hint="drop correlation_pts: only a steepener has a rho",
            )

        move = Scenario(input.parallel_bp, input.slope_bp, input.vol_bp, input.correlation_pts)
        try:
            base_pv_eur = float(trade.pv_eur(quotes.market()))
            pnl = scenario_breakdown(trade, quotes, move)
        except (ValueError, BootstrapError) as exc:
            return _unpriceable(exc)

        return RunTradeScenario.Output(
            session_id=input.session_id,
            trade_id=input.trade_id,
            base_pv_eur=base_pv_eur,
            scenario_pv_eur=base_pv_eur + pnl["total"],
            pnl_eur=pnl["total"],
            parallel_pnl_eur=pnl["parallel_bp"],
            slope_pnl_eur=pnl["slope_bp"],
            vol_pnl_eur=pnl["vol_bp"],
            correlation_pnl_eur=pnl["correlation_pts"],
            cross_pnl_eur=pnl["cross"],
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )
