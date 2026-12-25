"""Tools 1-4 over MarketSession: create_market_session, describe_session,
get_zero_rates, get_forward_swap_rate.

Tool 5 (get_smile) lives in vol.py, per BLUEPRINT.md §2's repo map. This
module, vol.py, and session.py are the only places allowed to import
eurates directly (CLAUDE.md repo map).
"""

import time
import uuid
from datetime import date
from typing import Literal

from eurates.conventions.schedule import add_tenor
from eurates.data.synthetic import (
    SAMPLE_ESTR_OIS,
    SAMPLE_EURIBOR6M_DEPOSIT,
    SAMPLE_EURIBOR6M_IRS,
    SAMPLE_VALUATION_DATE,
    sample_swaption_market,
)
from eurates.instruments.linear import make_deposit, make_irs, make_ois
from eurates.instruments.swaption import annuity as swaption_annuity
from eurates.instruments.swaption import forward_swap_rate as swaption_forward_swap_rate
from eurates.instruments.swaption import make_swaption
from pydantic import BaseModel, ConfigDict, Field

from deskagent.registry.base import Tool, ToolError
from deskagent.toolpacks.eurates_pack.public import SYNTHETIC_MARKET_WARNING, load_public_session
from deskagent.toolpacks.eurates_pack.session import (
    CurveShift,
    MarketSession,
    SessionHandles,
    SessionStore,
    ToolMeta,
)


def _max_curve_reprice_error_bp(
    valuation_date: date,
    ois_quotes: dict[str, float],
    depo_quotes: dict[str, float],
    irs_quotes: dict[str, float],
    estr,
    euribor,
) -> float:
    """Recompute the worst calibration-instrument repricing error, in bp of rate.

    `bootstrap()` only raises if the error exceeds its own 1e-3 bp
    tolerance — it never returns the residuals. We rebuild the same
    instruments from the quote dicts actually used to build `estr`/
    `euribor` to surface an actual number for the tool output and trace,
    instead of just trusting that bootstrap() didn't raise.

    Quote dicts are taken as explicit arguments (rather than reading the
    SAMPLE_* module constants directly) so this same helper can verify a
    scenario session's BUMPED quotes (Ticket T5's run_curve_scenario), not
    just the base synthetic market.
    """
    errors_bp = []
    for tenor, quote in ois_quotes.items():
        ins = make_ois(valuation_date, tenor, quote)
        errors_bp.append(abs(ins.par_rate(estr) - quote) * 1e4)
    for tenor, quote in depo_quotes.items():
        ins = make_deposit(valuation_date, tenor, quote)
        errors_bp.append(abs(ins.par_rate(euribor) - quote) * 1e4)
    for tenor, quote in irs_quotes.items():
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

    `source="public"` builds the curves from free public data (DTCC trade
    reports, Euribor 6M and ESTR fixings) and puts the synthetic vol grid on
    top, since no free source quotes EUR vols. Files are cached locally in a
    gitignored folder.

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
        #           data_warnings=["synthetic demo market, not real levels"],
        #           meta=ToolMeta(compute_ms=...))
    """

    name = "create_market_session"
    description = (
        "Bootstrap the ESTR and Euribor 6M curves and calibrate the swaption vol cube, "
        "returning a session_id required by every other tool. Call once per query. "
        "source='synthetic' (default) is a fixed demo market. source='public' downloads real "
        "EUR curves (medians of publicly reported trades, fixings) for valuation_date, or for "
        "the latest complete day if omitted: use it ONLY when the user explicitly asks for "
        "real, live or public market data. Its vols stay SYNTHETIC -- state that as a caveat, "
        "with data_warnings. Returns ToolError(code='DATA_UNAVAILABLE') if that day cannot be "
        "loaded; source='csv' returns NOT_IMPLEMENTED."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        source: Literal["synthetic", "csv", "public"] = "synthetic"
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
        data_warnings: list[str]
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "CreateMarketSession.Input"):
        start = time.perf_counter()

        if input.source == "csv":
            return ToolError(
                code="NOT_IMPLEMENTED",
                message="source='csv' is not implemented",
                hint="use source='synthetic', or source='public' for real curves",
            )
        if input.source == "public":
            return self._run_public(input.valuation_date, start)

        val_date = input.valuation_date or SAMPLE_VALUATION_DATE
        cube, quotes, estr, euribor = sample_swaption_market(val_date)
        ois_quotes = dict(SAMPLE_ESTR_OIS)
        depo_quotes = dict(SAMPLE_EURIBOR6M_DEPOSIT)
        irs_quotes = dict(SAMPLE_EURIBOR6M_IRS)
        curve_reprice_error_bp = _max_curve_reprice_error_bp(
            val_date, ois_quotes, depo_quotes, irs_quotes, estr, euribor
        )
        cube_fit_error_bp = _max_cube_fit_error_bp(quotes)

        session_id = f"base-{uuid.uuid4().hex[:8]}"
        session = MarketSession(
            session_id=session_id,
            valuation_date=val_date,
            source="synthetic",
            data_warnings=[SYNTHETIC_MARKET_WARNING],
        )
        handles = SessionHandles(
            estr_curve=estr,
            euribor_curve=euribor,
            cube=cube,
            vol_quotes=quotes,
            ois_quotes=ois_quotes,
            depo_quotes=depo_quotes,
            irs_quotes=irs_quotes,
        )
        self._store.create(session, handles)

        return CreateMarketSession.Output(
            session_id=session_id,
            valuation_date=val_date,
            curves_built=["estr", "euribor6m"],
            cube_nodes_calibrated=len(cube.expiries) * len(cube.tenors),
            curve_reprice_error_bp=curve_reprice_error_bp,
            cube_fit_error_bp=cube_fit_error_bp,
            data_warnings=session.data_warnings,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )

    def _run_public(self, day: date | None, start: float):
        """Same output as run(), on curves loaded from public data."""
        loaded = load_public_session(day)
        if isinstance(loaded, ToolError):
            return loaded
        session, handles, cube_fit_error_bp = loaded
        self._store.create(session, handles)
        return CreateMarketSession.Output(
            session_id=session.session_id,
            valuation_date=session.valuation_date,
            curves_built=["estr", "euribor6m"],
            cube_nodes_calibrated=len(handles.cube.expiries) * len(handles.cube.tenors),
            curve_reprice_error_bp=_max_curve_reprice_error_bp(
                session.valuation_date,
                handles.ois_quotes,
                handles.depo_quotes,
                handles.irs_quotes,
                handles.estr_curve,
                handles.euribor_curve,
            ),
            cube_fit_error_bp=cube_fit_error_bp,
            data_warnings=session.data_warnings,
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
        source: Literal["synthetic", "csv", "public", "user"]
        parent_id: str | None
        applied_shifts: list[CurveShift]
        data_warnings: list[str]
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
            data_warnings=session.data_warnings,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )


class GetZeroRates(Tool):
    """Read discount factors and zero rates off a bootstrapped curve.

    Zero rates are continuously-compounded, ACT/365F (`Curve.zero_rate`'s own
    convention: P(0,t) = exp(-z*t) with t measured in ACT/365F years from the
    session's valuation date). The query point for a tenor is
    `add_tenor(valuation_date, tenor)` — an unadjusted calendar date, not a
    business-day-rolled swap pillar, since this is a curve read rather than a
    cashflow date.

    When to use: whenever a query needs one or more point zero rates or
    discount factors off the ESTR or Euribor 6M curve of an existing session.
    When NOT to use: don't use this for forward swap rates (use
    get_forward_swap_rate) or for vol/SABR lookups (use get_smile). At most
    12 tenors per call — split larger requests across multiple calls.

    Example:
        run(Input(session_id="base-a1b2c3d4", curve="estr", tenors=["2Y", "10Y"]))
        # -> Output(session_id="base-a1b2c3d4",
        #           rates=[ZeroRatePoint(tenor="2Y", zero_rate_pct=1.87, df=0.9631),
        #                  ZeroRatePoint(tenor="10Y", zero_rate_pct=2.28, df=0.7986)],
        #           meta=ToolMeta(compute_ms=...))
    """

    name = "get_zero_rates"
    description = (
        "Read discount factors and continuously-compounded ACT/365F zero rates (in %) "
        "at up to 12 tenors off the ESTR or Euribor 6M curve of an existing session. "
        "Returns ToolError(code='UNKNOWN_SESSION') for an unknown session_id, or "
        "code='VALIDATION' for more than 12 tenors or an unparseable tenor string."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        curve: Literal["estr", "euribor6m"]
        tenors: list[str] = Field(min_length=1, max_length=12)

    class ZeroRatePoint(BaseModel):
        model_config = ConfigDict(extra="forbid")

        tenor: str
        zero_rate_pct: float
        df: float

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        rates: list["GetZeroRates.ZeroRatePoint"]
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "GetZeroRates.Input"):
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
        curve = handles.estr_curve if input.curve == "estr" else handles.euribor_curve

        rates = []
        for tenor in input.tenors:
            try:
                d = add_tenor(session.valuation_date, tenor)
                zero_rate_pct = curve.zero_rate(d) * 100
                df = curve.df(d)
            except ValueError as exc:
                return ToolError(
                    code="VALIDATION",
                    message=f"invalid tenor {tenor!r}: {exc}",
                    hint="tenors must look like '2Y', '18M', '10Y'",
                )
            rates.append(
                GetZeroRates.ZeroRatePoint(tenor=tenor, zero_rate_pct=zero_rate_pct, df=df)
            )

        return GetZeroRates.Output(
            session_id=input.session_id,
            rates=rates,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )


class GetCurveSpreads(Tool):
    """Read curve-segment spreads (e.g. 2s5s, 5s10s, 10s30s) off a bootstrapped curve.

    Wraps the exact same zero-rate read as `get_zero_rates` (continuously-
    compounded ACT/365F, at `add_tenor(valuation_date, tenor)` — an
    unadjusted calendar date, the raw curve-read convention, not a
    business-day-rolled cashflow date). Each segment's `spread_bp` is
    `zero_rate(to_tenor) - zero_rate(from_tenor)`, in bp: this tool exists
    (Ticket T10b, decision from the T10a scorecard) because a desk-standard
    curve-shape question — "how steep is 2s30s right now" — is legitimate
    analysis that needs its own tool result, not a subtraction the model
    performs on two `get_zero_rates` outputs in its head (the provenance
    rule forbids that mental arithmetic, and before this tool existed there
    was no other way to answer the question).

    When to use: whenever a query asks for the steepness/spread between two
    points on the ESTR or Euribor 6M curve (2s5s, 5s10s, 10s30s, 2s30s, or
    any other pair), instead of computing the difference yourself from two
    get_zero_rates calls.
    When NOT to use: don't use this for a single point's zero rate or
    discount factor (use get_zero_rates), or for a forward swap rate (use
    get_forward_swap_rate). At most 8 segments per call.

    Example:
        run(Input(session_id="base-a1b2c3d4", curve="estr",
                   segments=[("2Y", "5Y"), ("5Y", "10Y"), ("10Y", "30Y")]))
        # -> Output(session_id="base-a1b2c3d4",
        #           spreads=[CurveSpreadPoint(from_tenor="2Y", to_tenor="5Y", spread_bp=24.1),
        #                    CurveSpreadPoint(from_tenor="5Y", to_tenor="10Y", spread_bp=26.3),
        #                    CurveSpreadPoint(from_tenor="10Y", to_tenor="30Y", spread_bp=14.2)],
        #           meta=ToolMeta(compute_ms=...))
    """

    name = "get_curve_spreads"
    description = (
        "Read curve-segment spreads (e.g. 2s5s, 5s10s, 10s30s), in bp, off the ESTR or "
        "Euribor 6M curve of an existing session: spread_bp = zero_rate(to_tenor) - "
        "zero_rate(from_tenor), same continuously-compounded ACT/365F convention as "
        "get_zero_rates. Up to 8 segments per call. Returns "
        "ToolError(code='UNKNOWN_SESSION') for an unknown session_id, or "
        "code='VALIDATION' for more than 8 segments or an unparseable tenor string."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        curve: Literal["estr", "euribor6m"]
        segments: list[tuple[str, str]] = Field(min_length=1, max_length=8)

    class CurveSpreadPoint(BaseModel):
        model_config = ConfigDict(extra="forbid")

        from_tenor: str
        to_tenor: str
        spread_bp: float

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        spreads: list["GetCurveSpreads.CurveSpreadPoint"]
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "GetCurveSpreads.Input"):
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
        curve = handles.estr_curve if input.curve == "estr" else handles.euribor_curve

        spreads = []
        for from_tenor, to_tenor in input.segments:
            try:
                from_zero = curve.zero_rate(add_tenor(session.valuation_date, from_tenor)) * 100
                to_zero = curve.zero_rate(add_tenor(session.valuation_date, to_tenor)) * 100
            except ValueError as exc:
                return ToolError(
                    code="VALIDATION",
                    message=f"invalid tenor in segment ({from_tenor!r}, {to_tenor!r}): {exc}",
                    hint="tenors must look like '2Y', '18M', '10Y'",
                )
            spreads.append(
                GetCurveSpreads.CurveSpreadPoint(
                    from_tenor=from_tenor,
                    to_tenor=to_tenor,
                    spread_bp=(to_zero - from_zero) * 100,
                )
            )

        return GetCurveSpreads.Output(
            session_id=input.session_id,
            spreads=spreads,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )


class GetForwardSwapRate(Tool):
    """Compute the forward par swap rate and annuity for an expiry x tenor swaption underlying.

    Wraps `eurates.instruments.swaption.forward_swap_rate` and `.annuity`
    over the schedules `make_swaption` builds: Euribor 6M float leg
    (projection curve) discounted on ESTR, annual 30E/360 fixed leg.

    When to use: to get the forward swap rate or annuity underlying a
    swaption, e.g. before pricing it or as an input to a CMS calculation.
    When NOT to use: don't use this for a vol/SABR lookup (use get_smile) or
    a plain curve zero rate (use get_zero_rates).

    Example:
        run(Input(session_id="base-a1b2c3d4", expiry="5Y", tenor="30Y"))
        # -> Output(session_id="base-a1b2c3d4", expiry="5Y", tenor="30Y",
        #           forward_pct=2.41, annuity=18.73, meta=ToolMeta(compute_ms=...))
    """

    name = "get_forward_swap_rate"
    description = (
        "Compute the forward par swap rate (%) and annuity for a given expiry x tenor "
        "swaption underlying (Euribor 6M vs annual fixed, ESTR discounting). Returns "
        "ToolError(code='UNKNOWN_SESSION') for an unknown session_id, or "
        "code='VALIDATION' for an unparseable expiry or tenor string."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        expiry: str
        tenor: str

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        expiry: str
        tenor: str
        forward_pct: float
        annuity: float
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "GetForwardSwapRate.Input"):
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
        except ValueError as exc:
            return ToolError(
                code="VALIDATION",
                message=f"invalid expiry/tenor ({input.expiry!r}, {input.tenor!r}): {exc}",
                hint="expiry and tenor must look like '5Y', '18M', '30Y'",
            )

        forward = swaption_forward_swap_rate(
            swpt.fixed_schedule, swpt.float_schedule, handles.euribor_curve, handles.estr_curve
        )
        ann = swaption_annuity(swpt.fixed_schedule, handles.estr_curve)

        return GetForwardSwapRate.Output(
            session_id=input.session_id,
            expiry=input.expiry,
            tenor=input.tenor,
            forward_pct=forward * 100,
            annuity=ann,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )
