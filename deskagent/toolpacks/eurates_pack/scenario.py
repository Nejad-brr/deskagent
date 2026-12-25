"""Tool 10 (Ticket T5): run_curve_scenario, the scenario engine.

This module, curves.py, session.py, and vol.py are the only places allowed
to import eurates directly (CLAUDE.md repo map).
"""

import time
import uuid
from datetime import date
from typing import Literal

from eurates.curves.bootstrap import BootstrapError
from eurates.curves.curve import Curve
from eurates.curves.market import build_eur_market
from eurates.data.synthetic import SAMPLE_EXPIRY_TENORS, SAMPLE_SWAP_TENORS
from eurates.instruments.swaption import forward_swap_rate as swaption_forward_swap_rate
from eurates.instruments.swaption import make_swaption
from eurates.vol.calibration import SABRParams
from eurates.vol.cube import VolCube
from eurates.vol.sabr import alpha_from_atm
from pydantic import BaseModel, ConfigDict, Field

from deskagent.registry.base import Tool, ToolError
from deskagent.toolpacks.eurates_pack.curves import _max_curve_reprice_error_bp
from deskagent.toolpacks.eurates_pack.session import (
    CurveShift,
    MarketSession,
    SessionHandles,
    SessionStore,
    ToolMeta,
)

_INTERPOLATION = "log_linear"  # matches eurates.data.synthetic.sample_market's default


def _target_quote_dicts(
    curve: Literal["estr", "euribor6m"],
    ois_quotes: dict[str, float],
    depo_quotes: dict[str, float],
    irs_quotes: dict[str, float],
) -> list[dict[str, float]]:
    """The calibration-instrument quote dict(s) that anchor `curve`.

    euribor6m has two: the 6M deposit AND the IRS strip both feed its
    bootstrap, so tenor="ALL" (or a tenor that happens to live in either)
    must be able to reach both.
    """
    if curve == "estr":
        return [ois_quotes]
    return [depo_quotes, irs_quotes]


def _apply_shift(
    shift: CurveShift,
    ois_quotes: dict[str, float],
    depo_quotes: dict[str, float],
    irs_quotes: dict[str, float],
) -> str | None:
    """Bump the matching quote(s) in place. Returns an error hint, or None on success."""
    bump = shift.shift_bp / 1e4
    targets = _target_quote_dicts(shift.curve, ois_quotes, depo_quotes, irs_quotes)

    if shift.tenor == "ALL":
        for d in targets:
            for tenor in d:
                d[tenor] += bump
        return None

    for d in targets:
        if shift.tenor in d:
            d[shift.tenor] += bump
            return None

    available = [tenor for d in targets for tenor in d]
    return f"available tenors for curve {shift.curve!r}: {', '.join(available)} (or 'ALL')"


class RunCurveScenario(Tool):
    """Bump market quotes, re-bootstrap the curves, and derive a new session.

    Wraps the same quote-bump -> rebuild machinery `risk/delta.py` uses for
    key-rate DV01, but returns a full derived MarketSession instead of a
    single price delta: every other tool (get_zero_rates,
    get_forward_swap_rate, get_smile, the CMS suite) works exactly the same
    on `new_session_id` as on any base session_id. The parent session's
    curves, cube, and quotes are never touched — shifts are applied to
    COPIES of the parent's raw quotes, so the parent stays valid and
    addressable after this call.

    Each shift bumps one curve's calibration-instrument par rates by
    shift_bp/1e4: tenor="2Y" moves only that instrument; tenor="ALL" moves
    every calibration instrument of that curve in parallel. curve="euribor6m"
    can move either the 6M deposit or the IRS strip (both anchor that
    curve); a tenor that matches neither instrument set on the requested
    curve is a ToolError(code="UNKNOWN_TENOR") — a shift is never silently
    dropped. Because the Euribor 6M curve discounts on ESTR, an estr-only
    shift still moves euribor6m zero rates after re-bootstrap: that is the
    multi-curve discounting dependency, not a bug.

    Vol cube model: "sticky ATM normal vol" (the standard desk convention
    for a curve scenario short of a full smile recalibration). For every
    (expiry, tenor) grid node: the forward is recomputed from the
    RE-BOOTSTRAPPED scenario curves (forward_swap_rate); alpha is then
    re-anchored (alpha_from_atm) so that node's ATM normal vol lands on a
    target of parent_atm + vol_shift_bp (vol_shift_bp defaults to 0, i.e.
    the parent's own ATM vol is preserved on the new forward). beta, rho,
    and nu are carried over from the parent unchanged.

    ONE APPROXIMATION remains — cite it as a caveat when you use this
    tool's numbers: beta, rho, and nu are never refit, so each node's
    smile keeps its parent's shape (skew, curvature) — only its forward
    and ATM level move. There is no way to refit rho/nu to a new market
    strip in v1. cube_fit_error_bp in the output is the worst gap, across
    the whole grid, between the achieved ATM vol and its target — a
    numerical self-consistency check on the alpha solve, not a measure of
    the sticky-ATM approximation's economic accuracy.

    When to use: whenever a query asks "what if rates move X" or "what if
    vol moves Y bp" — any repricing under a shifted market. Call it once
    per scenario, then call the pricing/lookup tools you need on the
    returned new_session_id (and, for a base-vs-scenario comparison, on the
    original session_id too — both stay addressable).
    When NOT to use: don't use this to build the first session of a
    conversation (use create_market_session). Don't expect a full smile
    recalibration — vol_shift_bp only re-anchors alpha; there is no way to
    refit rho/nu to a new market strip in v1.

    Example:
        run(Input(session_id="base-a1b2c3d4",
                  shifts=[CurveShift(curve="estr", tenor="ALL", shift_bp=100.0),
                          CurveShift(curve="euribor6m", tenor="ALL", shift_bp=100.0)]))
        # -> Output(new_session_id="scn-9f3a1c2d", parent_id="base-a1b2c3d4",
        #           moved_nodes=[CurveShift(curve="estr", tenor="ALL", shift_bp=100.0),
        #                        CurveShift(curve="euribor6m", tenor="ALL", shift_bp=100.0)],
        #           vol_shift_bp=None, curve_reprice_error_bp=2.1e-12,
        #           cube_fit_error_bp=3.4e-9, meta=ToolMeta(compute_ms=...))
    """

    name = "run_curve_scenario"
    description = (
        "Bump 1-20 curve quotes (estr or euribor6m, a specific tenor or 'ALL') by "
        "shift_bp, re-bootstrap, and return a NEW derived session_id — the parent "
        "session is left untouched and stays addressable. Every vol-cube node's "
        "forward is recomputed on the new curves and alpha is re-anchored (sticky ATM "
        "normal vol) so its ATM vol lands on the parent's ATM vol plus vol_shift_bp "
        "(default 0); beta, rho, nu are carried over from the parent unchanged. "
        "Returns ToolError(code='UNKNOWN_SESSION') for an unknown session_id, or "
        "code='UNKNOWN_TENOR' if a shift's tenor doesn't match any calibration "
        "instrument of the requested curve."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        shifts: list[CurveShift] = Field(min_length=1, max_length=20)
        vol_shift_bp: float | None = None

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        new_session_id: str
        parent_id: str
        moved_nodes: list[CurveShift]
        vol_shift_bp: float | None
        curve_reprice_error_bp: float
        cube_fit_error_bp: float
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "RunCurveScenario.Input"):
        start = time.perf_counter()

        session = self._store.get(input.session_id)
        if session is None:
            known = ", ".join(self._store.session_ids()) or "<no sessions created yet>"
            return ToolError(
                code="UNKNOWN_SESSION",
                message=f"no session with id {input.session_id!r}",
                hint=f"existing sessions: {known}. Call create_market_session first.",
            )

        handles = self._store.get_handles(input.session_id)
        ois_quotes = dict(handles.ois_quotes)
        depo_quotes = dict(handles.depo_quotes)
        irs_quotes = dict(handles.irs_quotes)

        for shift in input.shifts:
            error_hint = _apply_shift(shift, ois_quotes, depo_quotes, irs_quotes)
            if error_hint is not None:
                return ToolError(
                    code="UNKNOWN_TENOR",
                    message=(
                        f"tenor {shift.tenor!r} matches no calibration instrument of "
                        f"curve {shift.curve!r}"
                    ),
                    hint=error_hint,
                )

        try:
            estr, euribor = build_eur_market(
                session.valuation_date, ois_quotes, depo_quotes, irs_quotes, _INTERPOLATION
            )
        except BootstrapError as exc:
            return ToolError(
                code="CALIBRATION_DIVERGED",
                message=f"re-bootstrap did not converge after applying shifts: {exc}",
                hint="retry with smaller shift_bp values",
            )

        curve_reprice_error_bp = _max_curve_reprice_error_bp(
            session.valuation_date, ois_quotes, depo_quotes, irs_quotes, estr, euribor
        )

        try:
            cube, cube_fit_error_bp = _rebuild_cube(
                handles.cube, session.valuation_date, estr, euribor, input.vol_shift_bp
            )
        except ValueError as exc:
            return ToolError(
                code="CALIBRATION_DIVERGED",
                message=f"could not re-anchor alpha while rebuilding the cube: {exc}",
                hint="retry with smaller shift_bp / vol_shift_bp values",
            )

        new_session_id = f"scn-{uuid.uuid4().hex[:8]}"
        new_session = MarketSession(
            session_id=new_session_id,
            valuation_date=session.valuation_date,
            source=session.source,
            parent_id=session.session_id,
            applied_shifts=input.shifts,
            data_warnings=session.data_warnings,
        )
        new_handles = SessionHandles(
            estr_curve=estr,
            euribor_curve=euribor,
            cube=cube,
            vol_quotes=handles.vol_quotes,
            ois_quotes=ois_quotes,
            depo_quotes=depo_quotes,
            irs_quotes=irs_quotes,
        )
        self._store.create(new_session, new_handles)

        return RunCurveScenario.Output(
            new_session_id=new_session_id,
            parent_id=session.session_id,
            moved_nodes=input.shifts,
            vol_shift_bp=input.vol_shift_bp,
            curve_reprice_error_bp=curve_reprice_error_bp,
            cube_fit_error_bp=cube_fit_error_bp,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )


def _rebuild_cube(
    cube: VolCube,
    valuation_date: date,
    estr: Curve,
    euribor: Curve,
    vol_shift_bp: float | None,
) -> tuple[VolCube, float]:
    """Rebuild every grid node on the scenario's re-bootstrapped curves, sticky-ATM.

    For each node: recompute the forward via forward_swap_rate on the new
    `estr`/`euribor`, then re-solve alpha (`alpha_from_atm`) so the node's
    ATM normal vol lands on parent_atm + vol_shift_bp (0 if omitted). beta,
    rho, nu, and shift are copied straight from the parent's node — this
    tool's one remaining approximation (see the tool docstring).

    Grid nodes map 1:1, in order, to `SAMPLE_EXPIRY_TENORS x
    SAMPLE_SWAP_TENORS` — the only grid shape `sample_swaption_market` ever
    produces (v1 has no csv-backed cube). If a differently-shaped cube ever
    reaches this tool the zip below would silently mispair nodes, so that
    assumption would need revisiting first.

    Returns the new cube plus the worst absolute gap, in bp, between the
    achieved ATM vol and each node's target — a numerical self-consistency
    check on the alpha solve, analogous to create_market_session's
    cube_fit_error_bp.
    """
    shift_dec = (vol_shift_bp or 0.0) / 1e4
    worst_bp = 0.0
    new_grid: list[list[SABRParams]] = []
    for expiry_tenor, row in zip(SAMPLE_EXPIRY_TENORS, cube.grid):
        new_row = []
        for swap_tenor, params in zip(SAMPLE_SWAP_TENORS, row):
            swpt = make_swaption(valuation_date, expiry_tenor, swap_tenor, strike=0.0)
            new_forward = swaption_forward_swap_rate(
                swpt.fixed_schedule, swpt.float_schedule, euribor, estr
            )
            target_atm = params.vol(params.forward) + shift_dec
            new_alpha = alpha_from_atm(
                target_atm,
                new_forward,
                params.expiry,
                params.beta,
                params.rho,
                params.nu,
                params.shift,
            )
            new_params = SABRParams(
                alpha=new_alpha,
                beta=params.beta,
                rho=params.rho,
                nu=params.nu,
                shift=params.shift,
                forward=new_forward,
                expiry=params.expiry,
            )
            achieved_atm = new_params.vol(new_params.forward)
            worst_bp = max(worst_bp, abs(achieved_atm - target_atm) * 1e4)
            new_row.append(new_params)
        new_grid.append(new_row)
    return VolCube(cube.expiries, cube.tenors, new_grid), worst_bp
