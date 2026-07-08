"""Tool 11 (Ticket T6, amended T6b): compute_key_rate_dv01 -- per-pillar DV01 of a
swap or a steepener.

This module, curves.py, vol.py, cms.py, scenario.py, and session.py are the
only places allowed to import eurates directly (CLAUDE.md repo map).
"""

import time
from datetime import date
from typing import Annotated, Literal

from eurates.cms.spread import SmileMarginal, capped_floored_spread_coupon
from eurates.curves.bootstrap import BootstrapError
from eurates.curves.market import build_eur_market
from eurates.instruments.linear import make_irs, make_ois
from eurates.risk.delta import parallel_dv01
from pydantic import BaseModel, ConfigDict, Field

from deskagent.registry.base import Tool, ToolError
from deskagent.toolpacks.eurates_pack.cms import _cms30_cms2
from deskagent.toolpacks.eurates_pack.scenario import _INTERPOLATION, _apply_shift, _rebuild_cube
from deskagent.toolpacks.eurates_pack.session import (
    CurveShift,
    MarketSession,
    SessionHandles,
    SessionStore,
    ToolMeta,
)

_DEFAULT_NOTIONAL_EUR = 10_000_000.0

# eurates.risk.delta keys sensitivities by calibration-instrument family; OIS
# anchors the ESTR curve, DEPO/IRS both anchor euribor6m (same mapping
# run_curve_scenario's _target_quote_dicts uses).
_FAMILY_CURVE: dict[str, Literal["estr", "euribor6m"]] = {
    "OIS": "estr",
    "DEPO": "euribor6m",
    "IRS": "euribor6m",
}

_BUMP = 1e-4  # 1bp, matches eurates.risk.delta's own default one-sided bump

# Ticket T6b/T6c: a coarse desk-standard subset used when `pillars` is
# omitted, to stay inside the agent loop's per-call cost budget (BLUEPRINT.md
# §3.4) instead of bumping the full ~30-pillar calibration ladder by default.
# Every tenor here is confirmed present in BOTH
# eurates.data.synthetic.SAMPLE_ESTR_OIS and SAMPLE_EURIBOR6M_IRS -- if the
# calibration ladder ever changes, unmatched defaults are silently dropped
# rather than raising (see _resolve_pillar_pairs). T6c widened this from
# ['2Y','5Y','10Y','15Y','20Y','30Y'] to add the belly (3Y, 7Y): the 5Y-10Y
# gap used to skip '7Y' entirely, which T6b's measurements showed is the
# actual dominant pillar for a 5Y-expiry steepener (its short CMS leg sits on
# the 5Y-7Y segment).
_DEFAULT_PILLARS: list[str] = ["2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y"]
_ALL_PILLARS_SENTINEL = ["ALL"]


class _UnknownPillarError(ValueError):
    """A `pillars` entry (explicitly requested, not the default) matched no tenor."""


class SwapSpec(BaseModel):
    """An at-market vanilla payer swap: an OIS (curve='estr') or a EUR IRS (curve='euribor6m')."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["swap"] = "swap"
    curve: Literal["estr", "euribor6m"]
    maturity: str
    notional_eur: float = _DEFAULT_NOTIONAL_EUR


class SteepenerSpec(BaseModel):
    """A CMS 30Y-2Y capped/floored steepener leg (same product as price_steepener_coupon)."""

    model_config = ConfigDict(extra="forbid")

    kind: Literal["steepener"] = "steepener"
    expiry: str
    leverage: float = 4.0
    floor_pct: float = 0.0
    cap_pct: float = 6.0
    rho: float = Field(ge=-1.0, le=1.0)
    notional_eur: float = _DEFAULT_NOTIONAL_EUR


InstrumentSpec = Annotated[SwapSpec | SteepenerSpec, Field(discriminator="kind")]


def _resolve_pillar_pairs(
    requested: list[str] | None,
    available_by_family: dict[str, dict[str, float]],
) -> list[tuple[str, str]]:
    """Resolve the `pillars` input into an explicit, ordered (family, tenor) list.

    Three cases:
    - `requested is None` (the agent omitted `pillars`): the coarse
      `_DEFAULT_PILLARS` desk subset, matched against whatever families are
      actually relevant for this instrument (`available_by_family`). Any
      default entry absent from the ladder is silently skipped -- it is a
      resilience fallback, not a user request, so it must never error.
    - `requested == ["ALL"]`: every tenor of every relevant family -- the
      full calibration ladder, exactly this tool's original (pre-T6b)
      behavior.
    - any other explicit list: each tenor is matched against every relevant
      family that contains it (a tenor like "10Y" can exist in more than one
      family/curve); a tenor present in NONE of them raises
      `_UnknownPillarError` so the caller can surface it as a
      `ToolError(code='UNKNOWN_TENOR')` -- an explicit typo should be caught,
      not silently dropped.
    """
    if requested == _ALL_PILLARS_SENTINEL:
        return [
            (family, tenor) for family, quotes in available_by_family.items() for tenor in quotes
        ]

    wanted = requested if requested is not None else _DEFAULT_PILLARS
    strict = requested is not None

    pairs: list[tuple[str, str]] = []
    matched: set[str] = set()
    for family, quotes in available_by_family.items():
        for tenor in quotes:
            if tenor in wanted:
                pairs.append((family, tenor))
                matched.add(tenor)

    missing = [t for t in wanted if t not in matched]
    if missing and strict:
        available = sorted({t for quotes in available_by_family.values() for t in quotes})
        raise _UnknownPillarError(
            f"pillar(s) {missing!r} not found in this instrument's calibration ladder; "
            f"available tenors: {', '.join(available)} (or pillars=['ALL'])"
        )
    return pairs


def _bump_and_reprice_pairs(
    val_date: date,
    ois_quotes: dict[str, float],
    depo_quotes: dict[str, float],
    irs_quotes: dict[str, float],
    pricer,
    pairs: list[tuple[str, str]],
) -> tuple[float, dict[tuple[str, str], float]]:
    """One-sided bump-and-reprice restricted to an explicit (family, tenor) subset.

    Same math as `eurates.risk.delta.key_rate_dv01` (bump=1e-4, one quote at a
    time, full re-bootstrap of BOTH curves from the full base quote dicts --
    only the ONE tenor being bumped is perturbed per iteration). eurates' own
    function always bumps every quote in the dicts you pass it with no
    subsetting hook, so Ticket T6b's `pillars` filter needs this thin
    reimplementation; `parallel_dv01` (unfiltered, always the full ladder) is
    still reused directly from eurates since it has no per-pillar loop to
    restrict.

    Returns (base_price, {(family, tenor): dv01_per_unit_notional}).
    """
    base_curves = build_eur_market(val_date, ois_quotes, depo_quotes, irs_quotes, _INTERPOLATION)
    base_price = pricer(*base_curves)

    targets = {"OIS": ois_quotes, "DEPO": depo_quotes, "IRS": irs_quotes}
    result: dict[tuple[str, str], float] = {}
    for family, tenor in pairs:
        bumped = {name: dict(quotes) for name, quotes in targets.items()}
        bumped[family][tenor] += _BUMP
        curves = build_eur_market(
            val_date, bumped["OIS"], bumped["DEPO"], bumped["IRS"], _INTERPOLATION
        )
        result[(family, tenor)] = pricer(*curves) - base_price
    return base_price, result


def _swap_pricer(handles: SessionHandles, val_date: date, spec: SwapSpec):
    """Build spec's swap at par (PV=0 on the session's current curves) and its pricer.

    `pricer(estr, euribor) -> PV per unit notional of the PAYER swap`, matching
    the shape `eurates.risk.delta.parallel_dv01`/`_bump_and_reprice_pairs`
    expect (see eurates' own `tests/test_risk_rv.py::swap_krd`). The fixed
    rate is fixed to the swap's OWN par rate on the base curves, so a quote
    bump's dv01 is a genuine PV sensitivity, not an arbitrary off-market
    position.
    """
    if spec.curve == "estr":
        swap = make_ois(val_date, spec.maturity, 0.0)
        swap.quote = swap.par_rate(handles.estr_curve)

        def pricer(estr, euribor):
            return (swap.par_rate(estr) - swap.quote) * swap.annuity(estr)
    else:
        swap = make_irs(val_date, spec.maturity, 0.0)
        swap.quote = swap.par_rate(handles.euribor_curve, handles.estr_curve)

        def pricer(estr, euribor):
            return (swap.par_rate(euribor, estr) - swap.quote) * swap.annuity(estr)

    return pricer


def _swap_key_rate_dv01(
    handles: SessionHandles, val_date: date, spec: SwapSpec, pillars: list[str] | None
) -> tuple[list[tuple[str, str, float]], float]:
    """Per-pillar (restricted to `pillars`) and parallel (always full-ladder) DV01.

    An ESTR/OIS swap's pricer only ever reads the `estr` curve, so DEPO/IRS
    quote bumps are PROVABLY exact zeros for it -- `available_by_family`
    therefore excludes them entirely for curve='estr' (not an approximation,
    just skipping guaranteed-zero work); a euribor6m/IRS swap's pricer reads
    both curves, so all three families stay in scope.

    `parallel_dv01_eur` is always computed on the FULL ois/depo/irs ladder via
    eurates.risk.delta.parallel_dv01 regardless of `pillars` -- it is one
    single extra rebuild (cheap) and "parallel" should mean the whole curve,
    not a caller-chosen subset.

    Sign convention: positive dv01 means the payer swap's PV rises when that
    pillar's rate rises (a payer position gains as rates rise) -- matches
    eurates' own key_rate_dv01 test fixture.
    """
    available_by_family = (
        {"OIS": handles.ois_quotes}
        if spec.curve == "estr"
        else {"OIS": handles.ois_quotes, "DEPO": handles.depo_quotes, "IRS": handles.irs_quotes}
    )
    pairs = _resolve_pillar_pairs(pillars, available_by_family)

    pricer = _swap_pricer(handles, val_date, spec)
    _base_price, krd = _bump_and_reprice_pairs(
        val_date, handles.ois_quotes, handles.depo_quotes, handles.irs_quotes, pricer, pairs
    )
    parallel = parallel_dv01(
        val_date, handles.ois_quotes, handles.depo_quotes, handles.irs_quotes, pricer=pricer
    )

    points = [
        (_FAMILY_CURVE[family], tenor, spec.notional_eur * dv01)
        for (family, tenor), dv01 in krd.items()
    ]
    return points, spec.notional_eur * parallel


def _reprice_steepener_coupon_pct(
    session: MarketSession,
    handles: SessionHandles,
    spec: SteepenerSpec,
    shifts: list[CurveShift],
) -> float:
    """Bump quotes, re-bootstrap + sticky-ATM rebuild the cube, reprice the coupon (%).

    Reuses run_curve_scenario's own T5 machinery (`_apply_shift`,
    `build_eur_market`, `_rebuild_cube`) directly on copies of the quote
    dicts and a transient `SessionHandles` that is never registered in the
    store: this helper runs once per pillar per compute_key_rate_dv01 call on
    the steepener path, and materializing a full derived session via the
    run_curve_scenario Tool for each pillar would litter the session store
    for no benefit -- same math, lighter machinery.
    """
    ois = dict(handles.ois_quotes)
    depo = dict(handles.depo_quotes)
    irs = dict(handles.irs_quotes)
    for shift in shifts:
        _apply_shift(shift, ois, depo, irs)

    estr, euribor = build_eur_market(session.valuation_date, ois, depo, irs, _INTERPOLATION)
    cube, _fit_error_bp = _rebuild_cube(handles.cube, session.valuation_date, estr, euribor, None)
    tmp_handles = SessionHandles(
        estr_curve=estr,
        euribor_curve=euribor,
        cube=cube,
        vol_quotes=handles.vol_quotes,
        ois_quotes=ois,
        depo_quotes=depo,
        irs_quotes=irs,
    )

    p30, p2, cms30, cms2 = _cms30_cms2(tmp_handles, session.valuation_date, spec.expiry)
    m30 = SmileMarginal(p30, mean=cms30)
    m2 = SmileMarginal(p2, mean=cms2)
    coupon = capped_floored_spread_coupon(
        m30,
        m2,
        rho=spec.rho,
        leverage=spec.leverage,
        floor=spec.floor_pct / 100,
        cap=spec.cap_pct / 100,
    )
    return coupon * 100


def _steepener_key_rate_dv01(
    session: MarketSession,
    handles: SessionHandles,
    spec: SteepenerSpec,
    pillars: list[str] | None,
) -> tuple[list[tuple[str, str, float]], float]:
    """Per-pillar (restricted to `pillars`) and parallel (always full-ladder) DV01.

    One re-bootstrap + cube rebuild per requested pillar (plus one for the
    base coupon and one for the parallel bump) -- materially slower than the
    swap path; see compute_key_rate_dv01's docstring and meta.compute_ms for
    the default-vs-ALL timing difference.

    Both curves (OIS, DEPO, IRS) stay in scope regardless of `pillars` -- the
    steepener's CMS legs genuinely depend on both.

    Sign convention: positive dv01 means the coupon rises when that pillar's
    rate rises -- the same "priced quantity rises with the pillar" rule as
    the swap path. For a long-the-30Y-2Y-spread steepener, pillars feeding
    the 30Y leg's forward-start segment should dominate and come out
    positive, while the 2Y spot pillar should be small/negligible -- the
    quantitative confirmation of the T5b forward-segment-locality finding
    (see tests/test_scenario_tool.py's locality test, and
    tests/test_risk_rv_tools.py here for the per-pillar version of the same
    check).
    """
    available_by_family = {
        "OIS": handles.ois_quotes,
        "DEPO": handles.depo_quotes,
        "IRS": handles.irs_quotes,
    }
    pairs = _resolve_pillar_pairs(pillars, available_by_family)

    base_coupon = _reprice_steepener_coupon_pct(session, handles, spec, [])

    points: list[tuple[str, str, float]] = []
    for family, tenor in pairs:
        curve = _FAMILY_CURVE[family]
        bumped = _reprice_steepener_coupon_pct(
            session, handles, spec, [CurveShift(curve=curve, tenor=tenor, shift_bp=1.0)]
        )
        points.append((curve, tenor, spec.notional_eur * (bumped - base_coupon) / 100))

    parallel_bumped = _reprice_steepener_coupon_pct(
        session,
        handles,
        spec,
        [
            CurveShift(curve="estr", tenor="ALL", shift_bp=1.0),
            CurveShift(curve="euribor6m", tenor="ALL", shift_bp=1.0),
        ],
    )
    parallel = spec.notional_eur * (parallel_bumped - base_coupon) / 100
    return points, parallel


class ComputeKeyRateDV01(Tool):
    """Per-pillar (key-rate) and parallel DV01 of a vanilla swap or a CMS 30Y-2Y steepener.

    `instrument_spec.kind="swap"` prices an AT-MARKET payer swap (fixed rate
    = its own par rate on the session's current curves) of the requested
    `maturity` on `curve` ('estr' -> an OIS, 'euribor6m' -> a EUR IRS vs 6M).

    `instrument_spec.kind="steepener"` prices the same CMS 30Y-2Y
    capped/floored coupon as price_steepener_coupon, and computes key-rate
    risk by bump-and-reprice, reusing run_curve_scenario's own machinery
    (quote bump -> re-bootstrap -> sticky-ATM cube rebuild) once per pillar,
    then price_steepener_coupon's math on the rebumped curves/cube. This is
    NOT a stored derived session -- materializing one via run_curve_scenario
    per pillar would litter the session store for no benefit.

    `pillars` controls how many calibration quotes get bumped-and-repriced,
    which is the dominant cost of this tool (one full re-bootstrap per
    pillar, plus a cube rebuild too on the steepener path):
    - omitted (default): a coarse desk-standard subset, currently
      ['2Y','3Y','5Y','7Y','10Y','15Y','20Y','30Y'] (short end through belly
      through long end) -- a DELIBERATE approximation traded off against the
      agent loop's per-call cost budget (BLUEPRINT.md §3.4), not a claim
      that risk elsewhere on the curve is zero. Measured on this machine:
      ~8.2s for the swap path, ~8.5s for the steepener path (vs. ~14.5s /
      ~15.6s for the full ladder below). Pass an explicit list, or
      pillars=['ALL'], if a query needs a pillar outside this subset.
    - `pillars=['ALL']` (literal): every calibration quote of every relevant
      family -- the full ladder, ~14.5s (swap) / ~15.6s (steepener).
    - an explicit tenor list (e.g. ['2Y','7Y','30Y']): only those pillars,
      matched against every relevant family that has them. A tenor matching
      none of them is a ToolError(code='UNKNOWN_TENOR').
    `parallel_dv01_eur` is UNAFFECTED by `pillars` -- it is always one single
    full-ladder bump, since "parallel" should mean the whole curve moves.

    Sign convention (both kinds): dv01_eur is the change in the priced
    quantity (payer swap PV, or steepener coupon x notional) per +1bp bump
    of that pillar -- positive means the priced quantity RISES when that
    pillar's rate rises. This makes a payer swap's own-maturity pillar
    positive, and a long-the-30Y-2Y-spread steepener's long-end pillars
    positive (the short pillar near the spread's 2Y leg is small/negligible
    at a 5Y expiry -- see the T5b locality finding this quantifies).

    When to use: whenever a query asks for the key-rate or parallel DV01 of
    a swap or of the steepener leg, e.g. to size a hedge or to see where
    risk concentrates on the curve. The default pillar subset is enough for
    "where does risk concentrate" questions; ask for pillars=['ALL'] (or an
    explicit list) when the query needs every pillar accounted for.
    When NOT to use: don't use this for other instrument types (v1 only
    supports the swap and CMS 30Y-2Y steepener specs above).

    Example:
        run(Input(session_id="base-a1b2c3d4",
                  instrument_spec={"kind": "swap", "curve": "euribor6m",
                                   "maturity": "10Y", "notional_eur": 10_000_000}))
        # -> Output(session_id="base-a1b2c3d4",
        #           instrument_spec=SwapSpec(kind="swap", curve="euribor6m",
        #                                     maturity="10Y", notional_eur=1e7),
        #           key_rate_dv01=[KeyRateDV01Point(curve="euribor6m",
        #                                            pillar_tenor="10Y",
        #                                            dv01_eur=9130.5), ...],
        #           parallel_dv01_eur=9310.2, meta=ToolMeta(compute_ms=...))
    """

    name = "compute_key_rate_dv01"
    description = (
        "Per-pillar (key-rate) and parallel DV01, in EUR per +1bp, of a vanilla swap "
        "(instrument_spec.kind='swap', curve='estr' for an OIS or 'euribor6m' for a EUR IRS) "
        "or of the CMS 30Y-2Y capped/floored steepener coupon (kind='steepener', same "
        "parameters as price_steepener_coupon). Positive dv01_eur means the priced quantity "
        "rises when that pillar's rate rises. `pillars` (omit for a fast coarse desk subset "
        "['2Y','3Y','5Y','7Y','10Y','15Y','20Y','30Y'] -- ~8s; pass ['ALL'] for the full "
        "~30-pillar ladder -- ~15s; or an explicit tenor list) controls how many quotes get "
        "bumped-and-repriced, the dominant cost of this tool -- see meta.compute_ms. "
        "parallel_dv01_eur is always the full ladder, unaffected by `pillars`. Returns "
        "ToolError(code='UNKNOWN_SESSION') for an unknown session_id, code='UNKNOWN_TENOR' if "
        "an explicit pillars entry matches no calibration tenor, or code='VALIDATION' for an "
        "unparseable maturity/expiry or a malformed instrument_spec."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        instrument_spec: InstrumentSpec
        pillars: list[str] | None = Field(default=None, min_length=1)

    class KeyRateDV01Point(BaseModel):
        model_config = ConfigDict(extra="forbid")

        curve: Literal["estr", "euribor6m"]
        pillar_tenor: str
        dv01_eur: float

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        instrument_spec: InstrumentSpec
        pillars: list[str] | None
        key_rate_dv01: list["ComputeKeyRateDV01.KeyRateDV01Point"]
        parallel_dv01_eur: float
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "ComputeKeyRateDV01.Input"):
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
        spec = input.instrument_spec

        try:
            if isinstance(spec, SwapSpec):
                raw_points, parallel = _swap_key_rate_dv01(
                    handles, session.valuation_date, spec, input.pillars
                )
            else:
                raw_points, parallel = _steepener_key_rate_dv01(
                    session, handles, spec, input.pillars
                )
        except _UnknownPillarError as exc:
            return ToolError(
                code="UNKNOWN_TENOR",
                message=str(exc),
                hint="pass a tenor present in the session's calibration ladder, or pillars=['ALL']",
            )
        except ValueError as exc:
            field = "maturity" if isinstance(spec, SwapSpec) else "expiry"
            return ToolError(
                code="VALIDATION",
                message=f"invalid {field} on instrument_spec: {exc}",
                hint="expiry/maturity must look like '5Y', '18M', '30Y'",
            )
        except BootstrapError as exc:
            return ToolError(
                code="CALIBRATION_DIVERGED",
                message=f"re-bootstrap did not converge while bumping a pillar: {exc}",
                hint="unexpected for a 1bp bump; check the session's quotes are well-formed",
            )

        points = [
            ComputeKeyRateDV01.KeyRateDV01Point(curve=c, pillar_tenor=t, dv01_eur=v)
            for c, t, v in raw_points
        ]

        return ComputeKeyRateDV01.Output(
            session_id=input.session_id,
            instrument_spec=spec,
            pillars=input.pillars,
            key_rate_dv01=points,
            parallel_dv01_eur=parallel,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )
