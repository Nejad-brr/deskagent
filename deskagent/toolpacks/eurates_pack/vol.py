"""Tool 5 (of the T3 batch): get_smile, over the calibrated swaption VolCube.

This module, curves.py, and session.py are the only places allowed to
import eurates directly (CLAUDE.md repo map).
"""

import time

import numpy as np
from eurates.conventions.schedule import parse_tenor
from eurates.instruments.swaption import make_swaption
from eurates.vol.cube import OutsideCalibratedDomain
from pydantic import BaseModel, ConfigDict, Field

from deskagent.registry.base import Tool, ToolError
from deskagent.toolpacks.eurates_pack.session import SessionStore, ToolMeta

_GRID_TOLERANCE = 1e-9


def _tenor_to_years(tenor: str) -> float:
    """Convert a tenor string ('30Y', '18M', ...) to a plain year count.

    Generalises the convention `eurates.data.synthetic.sample_swaption_market`
    uses to build the cube's tenor axis (`float(swap_tenor[:-1])`, which only
    handles whole-year 'Y' tenors) to every unit
    `eurates.conventions.schedule.parse_tenor` recognises, since get_smile's
    `tenor` input isn't restricted to whole years.
    """
    n, unit = parse_tenor(tenor)
    return {"D": n / 365.0, "W": n / 52.0, "M": n / 12.0, "Y": float(n)}[unit]


class GetSmile(Tool):
    """Read the calibrated SABR smile at an expiry x tenor node of the vol cube.

    Wraps `VolCube.params_at` (shifted-SABR parameters) and `VolCube.vol`
    (normal vol at a strike). The cube stores one calibrated SABRParams per
    (expiry, tenor) grid node and bilinearly interpolates the *parameters*
    (not the vols themselves) between nodes — see `VolCube`'s docstring for
    why. `interpolated=True` in the output means the requested (expiry,
    tenor) fell strictly between grid nodes rather than landing exactly on
    one calibrated smile; the agent should surface that as a caveat.

    When to use: to get ATM vol, SABR parameters, or vols at specific strike
    offsets for an expiry x tenor swaption node.
    When NOT to use: don't use this for the forward swap rate itself (use
    get_forward_swap_rate) or a curve zero rate (use get_zero_rates).

    Example:
        run(Input(session_id="base-a1b2c3d4", expiry="5Y", tenor="30Y",
                  strikes_offset_bp=[-50, 0, 50]))
        # -> Output(session_id="base-a1b2c3d4", expiry="5Y", tenor="30Y",
        #           alpha=0.041, beta=0.5, rho=-0.35, nu=0.42, shift=0.03,
        #           atm_normal_vol_bp=78.4, interpolated=False,
        #           strikes=[StrikeVol(strike_offset_bp=-50, strike_pct=1.91,
        #                              normal_vol_bp=81.2), ...],
        #           meta=ToolMeta(compute_ms=...))
    """

    name = "get_smile"
    description = (
        "Read the calibrated shifted-SABR smile (alpha, beta, rho, nu, shift) and ATM "
        "normal vol (bp) at an expiry x tenor node of the session's vol cube; optionally "
        "also the normal vol (bp) at up to 10 strike offsets (bp) from the ATM forward. "
        "Returns ToolError(code='UNKNOWN_SESSION') for an unknown session_id, or "
        "code='VALIDATION' for more than 10 strike offsets or an unparseable "
        "expiry/tenor string."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        expiry: str
        tenor: str
        strikes_offset_bp: list[int] | None = Field(default=None, max_length=10)

    class StrikeVol(BaseModel):
        model_config = ConfigDict(extra="forbid")

        strike_offset_bp: int
        strike_pct: float
        normal_vol_bp: float

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        expiry: str
        tenor: str
        alpha: float
        beta: float
        rho: float
        nu: float
        shift: float
        atm_normal_vol_bp: float
        interpolated: bool
        strikes: list["GetSmile.StrikeVol"] = Field(default_factory=list)
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "GetSmile.Input"):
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
        cube = handles.cube

        try:
            swpt = make_swaption(session.valuation_date, input.expiry, input.tenor, strike=0.0)
            tenor_years = _tenor_to_years(input.tenor)
        except ValueError as exc:
            return ToolError(
                code="VALIDATION",
                message=f"invalid expiry/tenor ({input.expiry!r}, {input.tenor!r}): {exc}",
                hint="expiry and tenor must look like '5Y', '18M', '30Y'",
            )

        expiry_years = swpt.expiry_time(handles.estr_curve)
        forward = swpt.forward(handles.euribor_curve, handles.estr_curve)
        try:
            params = cube.params_at(expiry_years, tenor_years, forward)
        except OutsideCalibratedDomain as exc:
            return ToolError(
                code="VALIDATION",
                message=f"no smile at {input.expiry}x{input.tenor}: {exc}",
                hint="the vol cube covers expiries 3M-10Y and tenors 1Y-30Y and is never "
                "extrapolated; pick a point inside that range",
            )
        interpolated = not (
            np.any(np.isclose(cube.expiries, expiry_years, atol=_GRID_TOLERANCE))
            and np.any(np.isclose(cube.tenors, tenor_years, atol=_GRID_TOLERANCE))
        )

        strikes = []
        for offset_bp in input.strikes_offset_bp or []:
            strike = params.forward + offset_bp / 1e4
            if strike <= -params.shift:
                return ToolError(
                    code="VALIDATION",
                    message=f"strike offset {offset_bp}bp is below the smile's lower bound",
                    hint=f"strikes must stay above {-params.shift * 100:.2f}% "
                    f"(forward is {params.forward * 100:.3f}%)",
                )
            vol = params.vol(strike)
            strikes.append(
                GetSmile.StrikeVol(
                    strike_offset_bp=offset_bp,
                    strike_pct=strike * 100,
                    normal_vol_bp=vol * 1e4,
                )
            )

        return GetSmile.Output(
            session_id=input.session_id,
            expiry=input.expiry,
            tenor=input.tenor,
            alpha=params.alpha,
            beta=params.beta,
            rho=params.rho,
            nu=params.nu,
            shift=params.shift,
            atm_normal_vol_bp=cube.atm_vol(expiry_years, tenor_years) * 1e4,
            interpolated=interpolated,
            strikes=strikes,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )
