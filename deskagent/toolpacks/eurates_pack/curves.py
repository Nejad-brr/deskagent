"""Tools 1-2 (of 4) over MarketSession: create_market_session, describe_session.

Tools 3-4 (get_zero_rates, get_forward_swap_rate) join this module in
Ticket T3, per BLUEPRINT.md §2's repo map. This module and session.py are
the only places allowed to import eurates directly (CLAUDE.md repo map).
"""

import time
import uuid
from datetime import date
from typing import Literal

from eurates.data.synthetic import (
    SAMPLE_ESTR_OIS,
    SAMPLE_EURIBOR6M_DEPOSIT,
    SAMPLE_EURIBOR6M_IRS,
    SAMPLE_VALUATION_DATE,
    sample_swaption_market,
)
from eurates.instruments.linear import make_deposit, make_irs, make_ois
from pydantic import BaseModel, ConfigDict

from deskagent.registry.base import Tool, ToolError
from deskagent.toolpacks.eurates_pack.session import (
    CurveShift,
    MarketSession,
    SessionHandles,
    SessionStore,
    ToolMeta,
)


def _max_curve_reprice_error_bp(valuation_date: date, estr, euribor) -> float:
    """Recompute the worst calibration-instrument repricing error, in bp of rate.

    `sample_swaption_market` bootstraps internally via `bootstrap()`, which
    only raises if the error exceeds its own 1e-3 bp tolerance — it never
    returns the residuals. We rebuild the same instruments from the
    published synthetic quotes to surface an actual number for the tool
    output and trace, instead of just trusting that bootstrap() didn't raise.
    """
    errors_bp = []
    for tenor, quote in SAMPLE_ESTR_OIS.items():
        ins = make_ois(valuation_date, tenor, quote)
        errors_bp.append(abs(ins.par_rate(estr) - quote) * 1e4)
    for tenor, quote in SAMPLE_EURIBOR6M_DEPOSIT.items():
        ins = make_deposit(valuation_date, tenor, quote)
        errors_bp.append(abs(ins.par_rate(euribor) - quote) * 1e4)
    for tenor, quote in SAMPLE_EURIBOR6M_IRS.items():
        ins = make_irs(valuation_date, tenor, quote)
        errors_bp.append(abs(ins.par_rate(euribor, estr) - quote) * 1e4)
    return max(errors_bp)


def _max_cube_fit_error_bp(quotes: dict) -> float:
    """Worst SABR smile-fit error across the calibrated cube, in bp of normal vol.

    Each (expiry, tenor) node's `SmileFit.max_error_bp` (from
    `eurates.vol.calibration.calibrate_smile`) is the largest vol misfit
    across that smile's strike strip. We take the max over the whole grid
    so the tool output reflects the worst-calibrated node, not an average
    that could hide a bad fit.
    """
    return max(quote["fit"].max_error_bp for quote in quotes.values())


class CreateMarketSession(Tool):
    """Bootstrap curves and calibrate the swaption vol cube for a new session.

    Call this first, before any other eurates tool — every other tool takes
    the `session_id` this returns as its first argument. Bootstrapping and
    cube calibration are expensive (order of a second); this tool does them
    exactly once per session and caches the resulting handles in the
    session store, so downstream tools reading this session never rebuild.

    When to use: at the start of a query, once, to get a session_id to work
    with — unless the conversation already gave you one from an earlier
    create_market_session or run_curve_scenario (Ticket T5) call.
    When NOT to use: don't call this again "to be safe" once you already
    have a session_id — it creates a brand NEW, independent session and
    re-pays the calibration cost. Use describe_session to inspect one you
    already have.

    Example:
        run(Input(source="synthetic"))
        # -> Output(session_id="base-a1b2c3d4", valuation_date=date(2026, 7, 3),
        #           curves_built=["estr", "euribor6m"], cube_nodes_calibrated=30,
        #           curve_reprice_error_bp=2.5e-12, cube_fit_error_bp=1.6e-13,
        #           meta=ToolMeta(compute_ms=...))
    """

    name = "create_market_session"
    description = (
        "Bootstrap the ESTR and Euribor 6M curves and calibrate the swaption vol cube, "
        "returning a session_id required by every other tool. Call once per query; "
        "only source='synthetic' is available in v1 (source='csv' returns a "
        "NOT_IMPLEMENTED error)."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        source: Literal["synthetic", "csv"] = "synthetic"
        valuation_date: date | None = None
        csv_dir: str | None = None

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        valuation_date: date
        curves_built: list[str]
        cube_nodes_calibrated: int
        curve_reprice_error_bp: float
        cube_fit_error_bp: float
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "CreateMarketSession.Input"):
        start = time.perf_counter()

        if input.source == "csv":
            return ToolError(
                code="NOT_IMPLEMENTED",
                message="source='csv' is not implemented",
                hint="only source='synthetic' is available in v1",
            )

        val_date = input.valuation_date or SAMPLE_VALUATION_DATE
        cube, quotes, estr, euribor = sample_swaption_market(val_date)
        curve_reprice_error_bp = _max_curve_reprice_error_bp(val_date, estr, euribor)
        cube_fit_error_bp = _max_cube_fit_error_bp(quotes)

        session_id = f"base-{uuid.uuid4().hex[:8]}"
        session = MarketSession(session_id=session_id, valuation_date=val_date, source="synthetic")
        handles = SessionHandles(estr_curve=estr, euribor_curve=euribor, cube=cube, quotes=quotes)
        self._store.create(session, handles)

        return CreateMarketSession.Output(
            session_id=session_id,
            valuation_date=val_date,
            curves_built=["estr", "euribor6m"],
            cube_nodes_calibrated=len(cube.expiries) * len(cube.tenors),
            curve_reprice_error_bp=curve_reprice_error_bp,
            cube_fit_error_bp=cube_fit_error_bp,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )


class DescribeSession(Tool):
    """Look up metadata for an existing market session: valuation date, source, lineage.

    Read-only — never rebuilds curves or the vol cube. Use it to check what
    a session_id refers to, e.g. after receiving one from
    create_market_session or run_curve_scenario (Ticket T5), or when a
    session_id appears earlier in the conversation and you want to confirm
    its lineage before reusing it.

    When to use: whenever you need to confirm a session's valuation date,
    source, or scenario lineage before running further calculations on it.
    When NOT to use: don't use this to fetch curve or cube values — use
    get_zero_rates, get_forward_swap_rate, or get_smile (Ticket T3) instead.

    Example:
        run(Input(session_id="base-a1b2c3d4"))
        # -> Output(session_id="base-a1b2c3d4", valuation_date=date(2026, 7, 3),
        #           source="synthetic", parent_id=None, applied_shifts=[],
        #           meta=ToolMeta(compute_ms=...))
    """

    name = "describe_session"
    description = (
        "Look up an existing session's valuation date, source, and scenario lineage. "
        "Read-only; never rebuilds curves. Returns ToolError(code='UNKNOWN_SESSION') "
        "if session_id doesn't exist."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        valuation_date: date
        source: Literal["synthetic", "csv"]
        parent_id: str | None
        applied_shifts: list[CurveShift]
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "DescribeSession.Input"):
        start = time.perf_counter()

        session = self._store.get(input.session_id)
        if session is None:
            known = ", ".join(self._store.session_ids()) or "<no sessions created yet>"
            return ToolError(
                code="UNKNOWN_SESSION",
                message=f"no session with id {input.session_id!r}",
                hint=f"existing sessions: {known}. Call create_market_session first.",
            )

        return DescribeSession.Output(
            session_id=session.session_id,
            valuation_date=session.valuation_date,
            source=session.source,
            parent_id=session.parent_id,
            applied_shifts=session.applied_shifts,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )
