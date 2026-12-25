"""Tools 6-9 (Ticket T4): CMS forwards and the 30Y-2Y spread/steepener suite.

This module, curves.py, session.py, and vol.py are the only places allowed
to import eurates directly (CLAUDE.md repo map).

Tools 7-9 fix the spread underlying to CMS 30Y - CMS 2Y (BLUEPRINT.md §4.3,
Ticket T4 scope) — that is the only spread pair the steepener desk trades in
v1, so generalizing the pair is deliberately out of scope here.
"""

import math
import time
from datetime import date
from typing import Literal

from eurates.cms.convexity import (
    AnnuityMapping,
    cms_rate,
    convexity_adjustment,
    convexity_adjustment_hagan,
)
from eurates.cms.spread import (
    SmileMarginal,
    capped_floored_spread_coupon,
    implied_correlation,
    spread_option_copula,
    spread_option_normal,
)
from eurates.instruments.swaption import make_swaption
from eurates.vol.calibration import SABRParams
from eurates.vol.cube import OutsideCalibratedDomain
from pydantic import BaseModel, ConfigDict, Field

from deskagent.registry.base import Tool, ToolError
from deskagent.toolpacks.eurates_pack.session import SessionHandles, SessionStore, ToolMeta
from deskagent.toolpacks.eurates_pack.vol import _tenor_to_years

_CMS30_TENOR_YEARS = 30.0
_CMS2_TENOR_YEARS = 2.0
_STEEPENER_PAYMENT_DELAY_YEARS = 1.0
_MAP30 = AnnuityMapping(n_payments=30, payment_delay=_STEEPENER_PAYMENT_DELAY_YEARS)
_MAP2 = AnnuityMapping(n_payments=2, payment_delay=_STEEPENER_PAYMENT_DELAY_YEARS)


def _cms30_cms2(
    handles: SessionHandles, valuation_date: date, expiry: str
) -> tuple[SABRParams, SABRParams, float, float]:
    """Shared setup for tools 7-9: CMS30/CMS2 SABR params and CMS-adjusted forwards.

    Payment delay is fixed at 1.0y, matching `examples/03_cms_steepener.py` — the
    spread-option/steepener/implied-correlation tools don't expose a
    `payment_delay_years` input (only `compute_cms_forward` does).

    Raises ValueError (propagated from `make_swaption`) if `expiry` doesn't parse;
    callers turn that into a `ToolError(code="VALIDATION")`.
    """
    swpt = make_swaption(valuation_date, expiry, "30Y", strike=0.0)
    expiry_years = swpt.expiry_time(handles.estr_curve)
    swpt2 = make_swaption(valuation_date, expiry, "2Y", strike=0.0)
    fwd30 = swpt.forward(handles.euribor_curve, handles.estr_curve)
    fwd2 = swpt2.forward(handles.euribor_curve, handles.estr_curve)
    p30 = handles.cube.params_at(expiry_years, _CMS30_TENOR_YEARS, fwd30)
    p2 = handles.cube.params_at(expiry_years, _CMS2_TENOR_YEARS, fwd2)
    return p30, p2, cms_rate(p30, _MAP30), cms_rate(p2, _MAP2)


def _cms_marginals(p30: SABRParams, p2: SABRParams) -> tuple[SmileMarginal, SmileMarginal]:
    """CMS30/CMS2 laws under the payment measure, the inputs of the copula pricer."""
    return SmileMarginal(p30, _MAP30), SmileMarginal(p2, _MAP2)


def _expiry_error(expiry: str, exc: ValueError) -> ToolError:
    """Tell an expiry the vol cube cannot price apart from one that doesn't parse."""
    if isinstance(exc, OutsideCalibratedDomain):
        return ToolError(
            code="VALIDATION",
            message=f"expiry {expiry!r} cannot be priced: {exc}",
            hint="the vol cube is calibrated from 3M to 10Y expiry and is never extrapolated; "
            "use an expiry in that range and tell the user the requested one has no quote",
        )
    return ToolError(
        code="VALIDATION",
        message=f"invalid expiry {expiry!r}: {exc}",
        hint="expiry must look like '5Y', '18M', '30Y'",
    )


class ComputeCmsForward(Tool):
    """Compute the convexity-adjusted CMS rate for one expiry x tenor node.

    Wraps `eurates.cms.convexity`: `AnnuityMapping` models the (flat-curve,
    annual fixed leg) measure change from the swap annuity measure to the
    `Tp`-forward measure paying the CMS coupon; `cms_rate`/`convexity_adjustment`
    integrate it against the full calibrated SABR smile (static replication),
    while `convexity_adjustment_hagan` is the cheap ATM-vol-only linearization.
    Both are returned side by side so the agent can cross-check the two methods
    rather than trusting either blindly.

    When to use: whenever a query needs the CMS-adjusted rate for a specific
    swap tenor (not the raw forward — use get_forward_swap_rate for that), e.g.
    as a building block before pricing a CMS product, or to quantify how much
    convexity is worth on a given underlying.
    When NOT to use: don't use this for the CMS 30Y-2Y spread/steepener suite —
    use price_cms_spread_option / price_steepener_coupon, which already compute
    both legs' CMS forwards internally. Requires a whole-year tenor (the
    AnnuityMapping bond-math approximation assumes an annual fixed leg); a
    fractional-year tenor like "18M" returns ToolError(code="VALIDATION").

    Example:
        run(Input(session_id="base-a1b2c3d4", expiry="5Y", tenor="30Y"))
        # -> Output(session_id="base-a1b2c3d4", expiry="5Y", tenor="30Y",
        #           payment_delay_years=1.0, swap_forward_pct=2.41,
        #           ca_replication_bp=18.3, ca_hagan_bp=17.9, cms_rate_pct=2.59,
        #           meta=ToolMeta(compute_ms=...))
    """

    name = "compute_cms_forward"
    description = (
        "Compute the CMS (convexity-adjusted) rate for an expiry x tenor swap underlying, "
        "via static replication on the calibrated SABR smile. Returns both the full "
        "replication adjustment and Hagan's quick ATM-vol formula side by side, plus the "
        "raw swap forward. Requires a whole-year tenor. Returns "
        "ToolError(code='UNKNOWN_SESSION') for an unknown session_id, or "
        "code='VALIDATION' for an unparseable expiry/tenor or a non-whole-year tenor."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        expiry: str
        tenor: str
        payment_delay_years: float = 1.0

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        expiry: str
        tenor: str
        payment_delay_years: float
        swap_forward_pct: float
        ca_replication_bp: float
        ca_hagan_bp: float
        cms_rate_pct: float
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "ComputeCmsForward.Input"):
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

        try:
            swpt = make_swaption(session.valuation_date, input.expiry, input.tenor, strike=0.0)
            tenor_years = _tenor_to_years(input.tenor)
        except ValueError as exc:
            return ToolError(
                code="VALIDATION",
                message=f"invalid expiry/tenor ({input.expiry!r}, {input.tenor!r}): {exc}",
                hint="expiry and tenor must look like '5Y', '18M', '30Y'",
            )

        n_payments = round(tenor_years)
        if n_payments < 1 or not math.isclose(tenor_years, n_payments, abs_tol=1e-9):
            return ToolError(
                code="VALIDATION",
                message=f"tenor {input.tenor!r} ({tenor_years}y) is not a whole number of years",
                hint=(
                    "compute_cms_forward needs a whole-year tenor (e.g. '2Y', '30Y') for the "
                    "annual fixed-leg AnnuityMapping; use get_forward_swap_rate for the raw "
                    "forward at any tenor"
                ),
            )

        expiry_years = swpt.expiry_time(handles.estr_curve)
        forward = swpt.forward(handles.euribor_curve, handles.estr_curve)
        try:
            params = handles.cube.params_at(expiry_years, tenor_years, forward)
        except OutsideCalibratedDomain as exc:
            return ToolError(
                code="VALIDATION",
                message=f"{input.expiry}x{input.tenor} cannot be priced: {exc}",
                hint="the vol cube covers expiries 3M-10Y and tenors 1Y-30Y and is never "
                "extrapolated; get_forward_swap_rate still gives the unadjusted forward",
            )
        mapping = AnnuityMapping(n_payments=n_payments, payment_delay=input.payment_delay_years)

        ca_replication = convexity_adjustment(params, mapping)
        ca_hagan = convexity_adjustment_hagan(params, mapping)
        cms = cms_rate(params, mapping)

        return ComputeCmsForward.Output(
            session_id=input.session_id,
            expiry=input.expiry,
            tenor=input.tenor,
            payment_delay_years=input.payment_delay_years,
            swap_forward_pct=params.forward * 100,
            ca_replication_bp=ca_replication * 1e4,
            ca_hagan_bp=ca_hagan * 1e4,
            cms_rate_pct=cms * 100,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )


class PriceCmsSpreadOption(Tool):
    """Price a CMS 30Y-2Y spread caplet: E[(CMS30 - CMS2 - K)^+], undiscounted.

    Two pricers (`method`): `"copula"` builds a Gaussian copula over
    smile-consistent marginals (`SmileMarginal`, Breeden-Litzenberger off each
    leg's SABR smile) — keeps each leg's skew/wings, which matter because a
    steepener struck near zero lives in the joint tail. `"normal"` is the desk
    quick quote: both legs Gaussian at their ATM normal vol, spread priced by a
    closed-form Bachelier formula. `"both"` runs the two and returns their gap:
    `premium_bp` is then the copula premium, with `normal_premium_bp` and
    `copula_minus_normal_bp` beside it. All take `rho` as a required input — this
    tool never assumes a correlation; see solve_implied_correlation to back one
    out from a market premium instead.

    When to use: to price a CMS30-CMS2 spread caplet/floorlet at a given
    strike and correlation; method="both" when the question compares the two
    methods. When NOT to use: don't use this for other spread
    pairs (not supported in v1) or for the capped/floored coupon of a full
    steepener note — use price_steepener_coupon for that.

    Example:
        run(Input(session_id="base-a1b2c3d4", expiry="5Y", strike_pct=0.0,
                  rho=0.75, method="copula"))
        # -> Output(session_id="base-a1b2c3d4", expiry="5Y", strike_pct=0.0,
        #           rho=0.75, method="copula", premium_bp=42.1,
        #           cms30_pct=2.59, cms2_pct=1.98, meta=ToolMeta(compute_ms=...))
    """

    name = "price_cms_spread_option"
    description = (
        "Price a CMS 30Y-2Y spread caplet E[(CMS30 - CMS2 - K)^+], undiscounted, in bp. "
        "method='copula' uses a Gaussian copula over smile-consistent marginals; "
        "method='normal' is the closed-form bivariate-normal desk quote (ATM vols only); "
        "method='both' compares them in one call: premium_bp is the copula premium, "
        "normal_premium_bp the other one, copula_minus_normal_bp the gap. "
        "rho is a required input in [-1, 1]. Returns ToolError(code='UNKNOWN_SESSION') for "
        "an unknown session_id, or code='VALIDATION' for an unparseable expiry, rho outside "
        "[-1, 1], or an invalid method."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        expiry: str
        strike_pct: float
        rho: float = Field(ge=-1.0, le=1.0)
        method: Literal["copula", "normal", "both"]

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        expiry: str
        strike_pct: float
        rho: float
        method: Literal["copula", "normal", "both"]
        premium_bp: float
        normal_premium_bp: float | None = None
        copula_minus_normal_bp: float | None = None
        cms30_pct: float
        cms2_pct: float
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "PriceCmsSpreadOption.Input"):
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

        try:
            p30, p2, cms30, cms2 = _cms30_cms2(handles, session.valuation_date, input.expiry)
        except ValueError as exc:
            return _expiry_error(input.expiry, exc)

        strike = input.strike_pct / 100
        copula = normal = None
        if input.method != "normal":
            m30, m2 = _cms_marginals(p30, p2)
            copula = spread_option_copula(m30, m2, input.rho, strike)
        if input.method != "copula":
            expiry_years = p30.expiry
            sigma30 = p30.vol(p30.forward)
            sigma2 = p2.vol(p2.forward)
            normal = spread_option_normal(
                cms30, cms2, sigma30, sigma2, input.rho, strike, expiry_years
            )
        both = input.method == "both"
        premium = normal if copula is None else copula

        return PriceCmsSpreadOption.Output(
            session_id=input.session_id,
            expiry=input.expiry,
            strike_pct=input.strike_pct,
            rho=input.rho,
            method=input.method,
            premium_bp=premium * 1e4,
            normal_premium_bp=normal * 1e4 if both else None,
            copula_minus_normal_bp=(copula - normal) * 1e4 if both else None,
            cms30_pct=cms30 * 100,
            cms2_pct=cms2 * 100,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )


class PriceSteepenerCoupon(Tool):
    """Expected coupon of a capped/floored CMS 30Y-2Y steepener note.

    Coupon = min(max(leverage * (CMS30 - CMS2), floor), cap), priced by
    `capped_floored_spread_coupon` as a call spread on the spread: long a
    spread caplet struck at floor/leverage, short one struck at cap/leverage
    (Gaussian copula over smile-consistent marginals, same machinery as
    price_cms_spread_option's method='copula').

    When to use: to get the expected coupon of a steepener leg at a given
    correlation. When NOT to use: don't use this for a single spread
    caplet/floorlet at an arbitrary strike (use price_cms_spread_option), and
    don't use it for other spread pairs (not supported in v1).

    Example:
        run(Input(session_id="base-a1b2c3d4", expiry="5Y", leverage=4.0,
                  floor_pct=0.0, cap_pct=6.0, rho=0.75))
        # -> Output(session_id="base-a1b2c3d4", expiry="5Y", leverage=4.0,
        #           floor_pct=0.0, cap_pct=6.0, rho=0.75,
        #           expected_coupon_pct=2.45, cms30_pct=2.59, cms2_pct=1.98,
        #           meta=ToolMeta(compute_ms=...))
    """

    name = "price_steepener_coupon"
    description = (
        "Expected coupon E[min(max(leverage*(CMS30-CMS2), floor), cap)] of a CMS 30Y-2Y "
        "steepener leg, via a Gaussian copula over smile-consistent marginals. rho is a "
        "required input in [-1, 1]. Returns ToolError(code='UNKNOWN_SESSION') for an unknown "
        "session_id, or code='VALIDATION' for an unparseable expiry or rho outside [-1, 1]."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        expiry: str
        leverage: float = 4.0
        floor_pct: float = 0.0
        cap_pct: float = 6.0
        rho: float = Field(ge=-1.0, le=1.0)

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        expiry: str
        leverage: float
        floor_pct: float
        cap_pct: float
        rho: float
        expected_coupon_pct: float
        cms30_pct: float
        cms2_pct: float
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "PriceSteepenerCoupon.Input"):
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

        try:
            p30, p2, cms30, cms2 = _cms30_cms2(handles, session.valuation_date, input.expiry)
        except ValueError as exc:
            return _expiry_error(input.expiry, exc)

        m30, m2 = _cms_marginals(p30, p2)
        try:
            coupon = capped_floored_spread_coupon(
                m30,
                m2,
                rho=input.rho,
                leverage=input.leverage,
                floor=input.floor_pct / 100,
                cap=input.cap_pct / 100,
            )
        except ValueError as exc:
            return ToolError(
                code="VALIDATION",
                message=f"meaningless steepener terms: {exc}",
                hint="leverage must be > 0 and floor_pct must not exceed cap_pct",
            )

        return PriceSteepenerCoupon.Output(
            session_id=input.session_id,
            expiry=input.expiry,
            leverage=input.leverage,
            floor_pct=input.floor_pct,
            cap_pct=input.cap_pct,
            rho=input.rho,
            expected_coupon_pct=coupon * 100,
            cms30_pct=cms30 * 100,
            cms2_pct=cms2 * 100,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )


class SolveImpliedCorrelation(Tool):
    """Back out the copula rho that reprices a given CMS 30Y-2Y spread caplet premium.

    Inverts price_cms_spread_option's method='copula' pricer (Brent's method,
    searching rho in [-0.999, 0.999]) against an observed market premium. rho
    is genuinely the free parameter of the CMS spread market — there is no
    "correlation curve" to read off a session, so this is the only way to
    ground a spread/steepener price in an actual market quote instead of an
    assumed rho.

    When to use: whenever a query gives a market premium for a CMS 30Y-2Y
    spread caplet/floorlet and asks for the implied correlation. When NOT to
    use: don't use this to solve for anything other than rho (e.g. it doesn't
    invert for strike or leverage), and don't assume the result generalizes to
    other strikes — a single rho cannot fit spread options at all strikes
    (the "correlation smile"), so treat it as a strike-specific quote.

    Example:
        run(Input(session_id="base-a1b2c3d4", market_premium_bp=60.0,
                  strike_pct=0.0, expiry="5Y"))
        # -> Output(session_id="base-a1b2c3d4", expiry="5Y",
        #           market_premium_bp=60.0, strike_pct=0.0, rho_implied=0.922,
        #           meta=ToolMeta(compute_ms=...))
    """

    name = "solve_implied_correlation"
    description = (
        "Invert the CMS 30Y-2Y spread caplet copula pricer for the correlation rho that "
        "reprices a given undiscounted market_premium_bp at strike_pct. Returns "
        "ToolError(code='UNKNOWN_SESSION') for an unknown session_id, "
        "code='VALIDATION' for an unparseable expiry, or code='NO_SOLUTION' if no rho in "
        "[-0.999, 0.999] reprices the given premium."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        market_premium_bp: float
        strike_pct: float
        expiry: str

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        expiry: str
        market_premium_bp: float
        strike_pct: float
        rho_implied: float
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "SolveImpliedCorrelation.Input"):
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

        try:
            p30, p2, cms30, cms2 = _cms30_cms2(handles, session.valuation_date, input.expiry)
        except ValueError as exc:
            return _expiry_error(input.expiry, exc)

        m30, m2 = _cms_marginals(p30, p2)
        target = input.market_premium_bp / 1e4
        strike = input.strike_pct / 100

        try:
            rho = implied_correlation(target, m30, m2, strike)
        except ValueError as exc:
            return ToolError(
                code="NO_SOLUTION",
                message=(
                    f"no rho in [-0.999, 0.999] reprices market_premium_bp="
                    f"{input.market_premium_bp} at strike_pct={input.strike_pct}: {exc}"
                ),
                hint=(
                    "check the premium against the copula price at rho=-0.999 and rho=0.999 "
                    "(call price_cms_spread_option at those bounds) — the target is likely "
                    "outside the attainable range for this strike/expiry"
                ),
            )

        return SolveImpliedCorrelation.Output(
            session_id=input.session_id,
            expiry=input.expiry,
            market_premium_bp=input.market_premium_bp,
            strike_pct=input.strike_pct,
            rho_implied=rho,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )
