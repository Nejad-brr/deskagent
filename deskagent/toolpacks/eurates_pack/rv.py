"""Tools 12-13 (Ticket T6, amended T10d P2): compute_carry_rolldown, analyze_rv_curve.

This module, curves.py, vol.py, cms.py, scenario.py, risk.py, and session.py
are the only places allowed to import eurates directly (CLAUDE.md repo map).

Ticket T10d: `AnalyzeRvCurve.Input` no longer nests a discriminated-union
`params` field -- same root cause and same fix as `risk.py`'s
`ComputeKeyRateDV01.Input` (see ADR-004,
docs/decisions/ADR-004-flat-tool-inputs.md): a live eval run's traces showed
every `analyze_rv_curve` call for the two `rv_nss_*` cases failing with the
identical `params` string-serialization error. `Input` is now flat (`mode` +
root-level optional fields, cross-validated by
`AnalyzeRvCurve.Input._validate_mode_fields`).
"""

import time
from datetime import date
from typing import Literal

from eurates.conventions.schedule import add_tenor
from eurates.rv.carry import carry_rolldown
from eurates.rv.nss import fit_nss
from pydantic import BaseModel, ConfigDict, Field, model_validator

from deskagent.registry.base import Tool, ToolError
from deskagent.toolpacks.eurates_pack.session import SessionHandles, SessionStore, ToolMeta
from deskagent.toolpacks.eurates_pack.vol import _tenor_to_years


def _shortest_tenor(quotes: dict) -> str:
    return min(quotes, key=_tenor_to_years)


def _funding_rate(
    handles: SessionHandles, curve: Literal["estr", "euribor6m"], val_date: date
) -> float:
    """Financing rate for carry: the SAME curve's own shortest calibration pillar.

    Not a tool input -- BLUEPRINT.md §4.3 / Ticket T6 fixes
    compute_carry_rolldown's inputs to session_id, curve, maturity,
    horizon_months, so this is the one assumption the tool makes on the
    agent's behalf (e.g. curve='estr' funds at the '1W' OIS quote,
    curve='euribor6m' funds at the '6M' deposit quote). State it as a
    caveat when precision on the funding leg matters.
    """
    if curve == "estr":
        tenor = _shortest_tenor(handles.ois_quotes)
        curve_obj = handles.estr_curve
    else:
        tenor = _shortest_tenor({**handles.depo_quotes, **handles.irs_quotes})
        curve_obj = handles.euribor_curve
    return curve_obj.zero_rate(add_tenor(val_date, tenor))


class ComputeCarryRolldown(Tool):
    """Carry and roll-down of a point on the ESTR or Euribor 6M zero curve.

    Wraps `eurates.rv.carry.carry_rolldown`: assumes the curve does not move
    over `horizon_months` and decomposes the resulting log-return into carry
    (yield pick-up over the financing rate) and roll-down (price gain from
    sliding down the curve as maturity shortens over the horizon). The
    financing rate is the SAME curve's own shortest calibration pillar (e.g.
    the '1W' OIS quote for curve='estr') -- not a separate tool input; see
    `_funding_rate`'s docstring. All outputs are annualized (per annum), in
    bp -- see `eurates.rv.carry`'s module docstring for the full
    carry/roll-down decomposition -- except the last two:
    `total_over_horizon_bp` is the same total earned over the horizon, not
    annualized, and `breakeven_yield_rise_bp` is how far the yield of the
    point (aged by the horizon) can rise by the end of the horizon before
    that total is wiped out: total_over_horizon_bp / (maturity - horizon).
    It is exact for a zero-coupon bond. Negative: the yield must FALL by
    that much just to break even.

    When to use: to answer "is holding the 10Y point worth it" / "what's the
    roll-down of the 10Y" / "how much can yields back up before I lose money"
    questions. breakeven_yield_rise_bp, not total_bp, is the figure to set
    against a cheap/rich residual or a yield view: both are yield moves.
    When NOT to use: don't use this for a relative-value comparison against
    a smoothed curve (use analyze_rv_curve mode='nss_fit') or for a
    butterfly (mode='pca_butterfly', not available in v1 -- see that tool's
    docstring).

    Example:
        run(Input(session_id="base-a1b2c3d4", curve="estr", maturity="10Y",
                  horizon_months=3))
        # -> Output(session_id="base-a1b2c3d4", curve="estr", maturity="10Y",
        #           horizon_months=3, carry_bp=18.2, rolldown_bp=6.4,
        #           total_bp=24.6, total_over_horizon_bp=6.15,
        #           breakeven_yield_rise_bp=0.63, meta=ToolMeta(compute_ms=...))
    """

    name = "compute_carry_rolldown"
    description = (
        "Annualized carry and roll-down (bp per annum), assuming the curve does not move over "
        "horizon_months, of a point on the ESTR or Euribor 6M zero curve. The financing rate "
        "is the same curve's own shortest calibration pillar. total_over_horizon_bp is the total "
        "actually earned over the horizon, not annualized. breakeven_yield_rise_bp is the rise "
        "in the point's yield, by the end of the horizon, that wipes that total out (negative = "
        "the yield must fall to break even). Compare breakeven_yield_rise_bp, never the "
        "annualized total_bp, with an analyze_rv_curve residual or a yield view. Returns "
        "ToolError(code='UNKNOWN_SESSION') for an unknown session_id, or code='VALIDATION' for "
        "an unparseable maturity or a horizon_months not strictly between 0 and the maturity."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        curve: Literal["estr", "euribor6m"]
        maturity: str
        horizon_months: int = 3

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        curve: Literal["estr", "euribor6m"]
        maturity: str
        horizon_months: int
        carry_bp: float
        rolldown_bp: float
        total_bp: float
        total_over_horizon_bp: float
        breakeven_yield_rise_bp: float
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "ComputeCarryRolldown.Input"):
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
        curve_obj = handles.estr_curve if input.curve == "estr" else handles.euribor_curve

        try:
            maturity_years = _tenor_to_years(input.maturity)
        except ValueError as exc:
            return ToolError(
                code="VALIDATION",
                message=f"invalid maturity {input.maturity!r}: {exc}",
                hint="maturity must look like '5Y', '18M', '10Y'",
            )

        horizon_years = input.horizon_months / 12.0
        funding_rate = _funding_rate(handles, input.curve, session.valuation_date)

        try:
            result = carry_rolldown(
                curve_obj.zero_rate, maturity_years, horizon_years, funding_rate
            )
        except ValueError as exc:
            return ToolError(
                code="VALIDATION",
                message=f"invalid horizon/maturity combination: {exc}",
                hint="horizon_months must be strictly between 0 and the maturity, in months",
            )

        total_over_horizon_bp = result["total"] * 1e4
        return ComputeCarryRolldown.Output(
            session_id=input.session_id,
            curve=input.curve,
            maturity=input.maturity,
            horizon_months=input.horizon_months,
            carry_bp=result["carry_pa_bp"],
            rolldown_bp=result["rolldown_pa_bp"],
            total_bp=result["total_pa_bp"],
            total_over_horizon_bp=total_over_horizon_bp,
            breakeven_yield_rise_bp=total_over_horizon_bp / (maturity_years - horizon_years),
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )


def _curve_pillar_tenors(handles: SessionHandles, curve: Literal["estr", "euribor6m"]) -> list[str]:
    """The curve's own calibration-instrument tenors, ascending -- the NSS fit's x-axis."""
    tenors = (
        list(handles.ois_quotes)
        if curve == "estr"
        else list(handles.depo_quotes) + list(handles.irs_quotes)
    )
    return sorted(tenors, key=_tenor_to_years)


class AnalyzeRvCurve(Tool):
    """Relative-value read of a curve: NSS smoother fit, cheap/rich residuals by pillar.

    mode='nss_fit' fits a Nelson-Siegel-Svensson curve
    (`eurates.rv.nss.fit_nss`) to the requested curve's own calibration
    pillars' zero rates, and returns the residual (market - fit) at each
    pillar, in bp: a POSITIVE residual means the market zero rate sits ABOVE
    the smooth NSS fit at that tenor -- i.e. that pillar is CHEAP (it offers
    more yield than the fair/smooth curve implies). This sign convention
    matches `eurates.rv.nss.NSSFit.residuals_bp` exactly (see its module
    docstring: "market - model").

    mode='pca_butterfly' is NOT AVAILABLE in v1: `eurates.rv.pca.pca` needs
    a (n_obs, n_tenors) matrix of HISTORICAL daily curve CHANGES to estimate
    level/slope/curvature factors, and the synthetic market this session is
    built from is a single snapshot with no history to differentiate.
    Calling with this mode returns ToolError(code='NOT_IMPLEMENTED') with a
    hint pointing at what would be needed (a synthetic history generator,
    e.g. `eurates.data.synthetic.generate_rate_history`, applied to a curve
    rather than the sovereign-yield fixture it targets today).

    When to use: mode='nss_fit' whenever a query asks which point(s) on a
    curve look cheap or rich relative to a smooth fit.
    When NOT to use: don't use mode='pca_butterfly' yet (see above); don't
    use this for carry/roll-down (use compute_carry_rolldown).

    Ticket T10d (ADR-004): this input is FLAT -- `mode` plus every variant's
    fields live at the top level of one JSON object, never nested inside a
    second `params` object. A live eval run's traces showed every
    `analyze_rv_curve` call for both `rv_nss_*` cases failing: the model
    serialized the nested `params` object as a JSON STRING instead of a
    native object, 0/11 calls across the two cases succeeding. Send `mode`
    plus only that mode's fields, all as siblings of `session_id` -- see the
    two complete example calls below.

    Example (nss_fit) -- complete input JSON, exactly as sent in a tool call:
        {"session_id": "base-a1b2c3d4", "mode": "nss_fit", "curve": "estr"}
        # -> Output(session_id="base-a1b2c3d4", curve="estr",
        #           points=[NssPoint(tenor="1W", market_zero_pct=1.90,
        #                             nss_zero_pct=1.92, residual_bp=-2.1), ...],
        #           rmse_bp=0.8, meta=ToolMeta(compute_ms=...))

    Example (pca_butterfly, accepted but NOT_IMPLEMENTED in v1) -- complete
    input JSON:
        {"session_id": "base-a1b2c3d4", "mode": "pca_butterfly",
         "body_tenor": "10Y", "wing_tenors": ["2Y", "30Y"]}
        # -> ToolError(code="NOT_IMPLEMENTED", ...)
    """

    name = "analyze_rv_curve"
    description = (
        "Relative-value read of the ESTR or Euribor 6M curve. FLAT input -- no nested object: "
        "set mode='nss_fit' plus curve ('estr'|'euribor6m'), OR mode='pca_butterfly' plus "
        "body_tenor and wing_tenors (a 2-element tenor list) -- never both sets of fields, and "
        "never curve/body_tenor/wing_tenors wrapped in a sub-object. mode='nss_fit' fits a "
        "Nelson-Siegel-Svensson smoother to the curve's own pillar zero rates and returns the "
        "per-pillar residual in bp (positive = market above the smooth fit = cheap). "
        "mode='pca_butterfly' returns ToolError(code='NOT_IMPLEMENTED') in v1 -- it needs a "
        "historical panel of curve changes the synthetic single-snapshot market doesn't have. "
        "Returns ToolError(code='UNKNOWN_SESSION') for an unknown session_id, or "
        "code='VALIDATION' for a missing required field for the given mode or a field from the "
        "wrong mode."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        mode: Literal["nss_fit", "pca_butterfly"]
        # nss_fit-only
        curve: Literal["estr", "euribor6m"] | None = None
        # pca_butterfly-only
        body_tenor: str | None = None
        wing_tenors: list[str] | None = Field(default=None, min_length=2, max_length=2)

        @model_validator(mode="after")
        def _validate_mode_fields(self) -> "AnalyzeRvCurve.Input":
            """Cross-field check replacing the discriminated union (Ticket T10d, ADR-004)."""
            if self.mode == "nss_fit":
                if self.curve is None:
                    raise ValueError(
                        "mode='nss_fit' requires 'curve' to be set (e.g. curve='estr')"
                    )
                extra = [f for f in ("body_tenor", "wing_tenors") if getattr(self, f) is not None]
                if extra:
                    raise ValueError(
                        f"mode='nss_fit' does not accept {extra} -- those fields are "
                        "pca_butterfly-only; omit them"
                    )
            else:
                missing = [f for f in ("body_tenor", "wing_tenors") if getattr(self, f) is None]
                if missing:
                    raise ValueError(f"mode='pca_butterfly' requires {missing} to be set")
                if self.curve is not None:
                    raise ValueError(
                        "mode='pca_butterfly' does not accept 'curve' -- that field is "
                        "nss_fit-only; omit it"
                    )
            return self

    class NssPoint(BaseModel):
        model_config = ConfigDict(extra="forbid")

        tenor: str
        market_zero_pct: float
        nss_zero_pct: float
        residual_bp: float

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        curve: Literal["estr", "euribor6m"]
        points: list["AnalyzeRvCurve.NssPoint"]
        rmse_bp: float
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "AnalyzeRvCurve.Input"):
        start = time.perf_counter()

        session = self._store.get(input.session_id)
        if session is None:
            known = ", ".join(self._store.session_ids()) or "<no sessions created yet>"
            return ToolError(
                code="UNKNOWN_SESSION",
                message=f"no session with id {input.session_id!r}",
                hint=f"existing sessions: {known}. Call create_market_session first.",
            )

        if input.mode == "pca_butterfly":
            return ToolError(
                code="NOT_IMPLEMENTED",
                message="mode='pca_butterfly' needs a historical panel of curve changes",
                hint=(
                    "not available in v1: the synthetic market is a single snapshot with no "
                    "day-over-day history to run PCA on; use mode='nss_fit' for a relative-value "
                    "read of this session instead"
                ),
            )

        handles = self._store.get_handles(input.session_id)
        curve = input.curve
        curve_obj = handles.estr_curve if curve == "estr" else handles.euribor_curve
        tenors = _curve_pillar_tenors(handles, curve)

        maturities = [_tenor_to_years(t) for t in tenors]
        yields_dec = [curve_obj.zero_rate(add_tenor(session.valuation_date, t)) for t in tenors]

        fit = fit_nss(maturities, yields_dec)

        points = [
            AnalyzeRvCurve.NssPoint(
                tenor=tenor,
                market_zero_pct=y * 100,
                nss_zero_pct=float(fit.params(t)) * 100,
                residual_bp=float(res),
            )
            for tenor, t, y, res in zip(tenors, maturities, yields_dec, fit.residuals_bp)
        ]

        return AnalyzeRvCurve.Output(
            session_id=input.session_id,
            curve=curve,
            points=points,
            rmse_bp=fit.rmse_bp,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )
