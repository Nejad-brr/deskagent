"""Tool 11 (Ticket T6, amended T6b, T10d P1): compute_key_rate_dv01 -- per-pillar
DV01 of a swap or a steepener.

This module, curves.py, vol.py, cms.py, scenario.py, and session.py are the
only places allowed to import eurates directly (CLAUDE.md repo map).

Ticket T10d: `ComputeKeyRateDV01.Input` no longer nests a discriminated-union
`instrument_spec` field -- see ADR-004 (docs/decisions/ADR-004-flat-tool-inputs.md)
for why. `SwapSpec`/`SteepenerSpec`/`InstrumentSpec` below are kept as
INTERNAL/OUTPUT-ONLY types: `Input` is now flat (`kind` + root-level optional
fields, cross-validated by `ComputeKeyRateDV01.Input._validate_kind_fields`),
and `run()` builds one of these two spec objects from the validated flat
input before handing off to the unchanged internal bump-and-reprice helpers
and echoing it back on `Output.instrument_spec` (an output field, never
something the model has to construct, so nesting it costs nothing there).
"""

import time
from datetime import date
from typing import Annotated, Literal

from eurates.cms.spread import SmileMarginal, capped_floored_spread_coupon
from eurates.curves.bootstrap import BootstrapError
from eurates.curves.market import build_eur_market
from eurates.instruments.linear import make_irs, make_ois
from eurates.risk.delta import parallel_dv01
from pydantic import BaseModel, ConfigDict, Field, model_validator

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
    """An at-market vanilla payer swap: an OIS (curve='estr') or a EUR IRS (curve='euribor6m').

    Internal/output-only (Ticket T10d, ADR-004): the model never constructs
    this directly -- `ComputeKeyRateDV01.Input` is flat, and `run()` builds
    one of these from the validated flat input.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["swap"] = "swap"
    curve: Literal["estr", "euribor6m"]
    maturity: str
    notional_eur: float = _DEFAULT_NOTIONAL_EUR


class SteepenerSpec(BaseModel):
    """A CMS 30Y-2Y capped/floored steepener leg (same product as price_steepener_coupon).

    Internal/output-only (Ticket T10d, ADR-004) -- see `SwapSpec`'s docstring.
    """

    model_config = ConfigDict(extra="forbid")

    kind: Literal["steepener"] = "steepener"
    expiry: str
    leverage: float = 4.0
    floor_pct: float = 0.0
    cap_pct: float = 6.0
    rho: float = Field(ge=-1.0, le=1.0)
    notional_eur: float = _DEFAULT_NOTIONAL_EUR


#: Echoed on `ComputeKeyRateDV01.Output.instrument_spec` only -- never part of
#: `Input` (Ticket T10d, ADR-004). An output field costs nothing to nest: the
#: model reads it, never constructs it.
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

    `kind="swap"` prices an AT-MARKET payer swap (fixed rate = its own par
    rate on the session's current curves) of the requested `maturity` on
    `curve` ('estr' -> an OIS, 'euribor6m' -> a EUR IRS vs 6M). Requires
    `curve` and `maturity`; must NOT set `expiry`, `leverage`, `floor_pct`,
    `cap_pct`, or `rho` (those are steepener-only and rejected with a
    VALIDATION error naming them if set).

    `kind="steepener"` prices the same CMS 30Y-2Y capped/floored coupon as
    price_steepener_coupon, and computes key-rate risk by bump-and-reprice,
    reusing run_curve_scenario's own machinery (quote bump -> re-bootstrap ->
    sticky-ATM cube rebuild) once per pillar, then price_steepener_coupon's
    math on the rebumped curves/cube. This is NOT a stored derived session --
    materializing one via run_curve_scenario per pillar would litter the
    session store for no benefit. Requires `expiry` and `rho`; `leverage`
    (default 4), `floor_pct` (default 0), `cap_pct` (default 6) are
    optional; must NOT set `curve` or `maturity` (swap-only, rejected the
    same way).

    Ticket T10d (ADR-004): this input is FLAT -- `kind` plus every variant's
    fields live at the top level of one JSON object, never nested inside a
    second object. An earlier nested-`instrument_spec` design measured 0/7
    successful calls across a live eval run: the model consistently
    serialized the nested object as a nested JSON STRING instead of a native
    object, and every call failed Pydantic's `model_attributes_type` check.
    Send `kind` plus only that kind's fields, all as siblings of
    `session_id` -- see the two complete example calls below.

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

    `sum_key_rate_dv01_eur` (Ticket T20) is the sum of `dv01_eur` over exactly the
    pillars in `key_rate_dv01` above -- i.e. over whatever `pillars` actually resolved
    to for THIS call, never the full calibration ladder unless `pillars=['ALL']` was
    passed. This is a DELIBERATE scope choice, not an oversight: comparing this field to
    `parallel_dv01_eur` is only a meaningful "does the ladder sum reconcile with the
    parallel bump" check when `pillars=['ALL']` -- with the default coarse subset or an
    explicit partial list, `sum_key_rate_dv01_eur` sums only the pillars that were
    actually bumped, so it will read far below `parallel_dv01_eur` whenever material risk
    sits outside the requested subset, and citing it as if it were a full-ladder sum in
    that case would misrepresent the ladder. Same resolution as Ticket T10b's
    `get_curve_spreads` tool: whenever a query needs a derived quantity (there, a
    curve-segment spread; here, a sum across pillars), a TOOL computes it and the model
    only ever cites the result -- BLUEPRINT.md §6.3's D1 rule forbids the model
    performing that arithmetic itself, and before this field existed, "does parallel
    match the ladder sum" had no tool-sourced answer at all (see
    `evals/DIAGNOSIS_20260713.md`'s T18 addendum, item 5b, and ADR-005).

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

    Example (swap) -- complete input JSON, exactly as sent in a tool call:
        {"session_id": "base-a1b2c3d4", "kind": "swap", "curve": "euribor6m",
         "maturity": "10Y", "notional_eur": 10000000}
        # -> Output(session_id="base-a1b2c3d4",
        #           instrument_spec=SwapSpec(kind="swap", curve="euribor6m",
        #                                     maturity="10Y", notional_eur=1e7),
        #           key_rate_dv01=[KeyRateDV01Point(curve="euribor6m",
        #                                            pillar_tenor="10Y",
        #                                            dv01_eur=9130.5), ...],
        #           sum_key_rate_dv01_eur=9128.9,  # sum over just the default pillars above
        #           parallel_dv01_eur=9310.2, meta=ToolMeta(compute_ms=...))

    Example (steepener) -- complete input JSON:
        {"session_id": "base-a1b2c3d4", "kind": "steepener", "expiry": "5Y",
         "leverage": 4, "floor_pct": 0, "cap_pct": 6, "rho": 0.75,
         "pillars": ["7Y", "30Y"]}
        # -> Output(instrument_spec=SteepenerSpec(kind="steepener", expiry="5Y",
        #                                          leverage=4.0, floor_pct=0.0,
        #                                          cap_pct=6.0, rho=0.75, notional_eur=1e7),
        #           pillars=["7Y", "30Y"],
        #           key_rate_dv01=[KeyRateDV01Point(curve="euribor6m",
        #                                            pillar_tenor="7Y", dv01_eur=-1834.2),
        #                          KeyRateDV01Point(curve="euribor6m",
        #                                            pillar_tenor="30Y", dv01_eur=2210.7)],
        #           sum_key_rate_dv01_eur=376.5,  # just 7Y+30Y here -- NOT comparable to
        #                                          # parallel_dv01_eur, since pillars was
        #                                          # restricted to those two tenors only
        #           parallel_dv01_eur=-82.6, meta=ToolMeta(compute_ms=...))
    """

    name = "compute_key_rate_dv01"
    description = (
        "Per-pillar (key-rate) and parallel DV01, in EUR per +1bp, of a vanilla swap or of "
        "the CMS 30Y-2Y capped/floored steepener coupon. FLAT input -- no nested object: set "
        "kind='swap' plus curve ('estr'|'euribor6m') and maturity (e.g. '10Y'), OR "
        "kind='steepener' plus expiry (e.g. '5Y') and rho (required, [-1,1]; leverage/"
        "floor_pct/cap_pct optional, default 4/0/6) -- never both sets of fields, and never "
        "curve/maturity/expiry/leverage/floor_pct/cap_pct/rho wrapped in a sub-object. "
        "Positive dv01_eur means the priced quantity rises when that pillar's rate rises. "
        "`pillars` (omit for a fast coarse desk subset "
        "['2Y','3Y','5Y','7Y','10Y','15Y','20Y','30Y'] -- ~8s; pass ['ALL'] for the full "
        "~30-pillar ladder -- ~15s; or an explicit tenor list) controls how many quotes get "
        "bumped-and-repriced, the dominant cost of this tool -- see meta.compute_ms. "
        "parallel_dv01_eur is always the full ladder, unaffected by `pillars`. Returns "
        "ToolError(code='UNKNOWN_SESSION') for an unknown session_id, code='UNKNOWN_TENOR' if "
        "an explicit pillars entry matches no calibration tenor, or code='VALIDATION' for an "
        "unparseable maturity/expiry, a missing required field for the given kind, or a field "
        "from the wrong kind (e.g. curve set while kind='steepener')."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        kind: Literal["swap", "steepener"]
        # swap-only
        curve: Literal["estr", "euribor6m"] | None = None
        maturity: str | None = None
        # steepener-only
        expiry: str | None = None
        leverage: float | None = None
        floor_pct: float | None = None
        cap_pct: float | None = None
        rho: float | None = Field(default=None, ge=-1.0, le=1.0)
        # shared
        notional_eur: float = _DEFAULT_NOTIONAL_EUR
        pillars: list[str] | None = Field(default=None, min_length=1)

        @model_validator(mode="after")
        def _validate_kind_fields(self) -> "ComputeKeyRateDV01.Input":
            """Cross-field check replacing the discriminated union (Ticket T10d, ADR-004).

            Raises `ValueError` (surfaced by the registry as a VALIDATION
            ToolError) naming exactly which fields are missing or don't
            belong for `self.kind` -- the model-facing error message is the
            main defense against a malformed call now that the schema alone
            can't express "these fields go together" the way JSON Schema's
            discriminated `anyOf` almost did (and which the model
            nonetheless failed to satisfy in practice).
            """
            swap_fields = ("curve", "maturity")
            steepener_fields = ("expiry", "leverage", "floor_pct", "cap_pct", "rho")
            if self.kind == "swap":
                missing = [f for f in swap_fields if getattr(self, f) is None]
                if missing:
                    raise ValueError(
                        f"kind='swap' requires {missing} to be set (e.g. curve='euribor6m', "
                        "maturity='10Y')"
                    )
                extra = [f for f in steepener_fields if getattr(self, f) is not None]
                if extra:
                    raise ValueError(
                        f"kind='swap' does not accept {extra} -- those fields are "
                        "steepener-only; omit them"
                    )
            else:
                missing = [f for f in ("expiry", "rho") if getattr(self, f) is None]
                if missing:
                    raise ValueError(
                        f"kind='steepener' requires {missing} to be set (e.g. expiry='5Y', "
                        "rho=0.75)"
                    )
                extra = [f for f in swap_fields if getattr(self, f) is not None]
                if extra:
                    raise ValueError(
                        f"kind='steepener' does not accept {extra} -- those fields are "
                        "swap-only; omit them"
                    )
                if self.leverage is None:
                    self.leverage = 4.0
                if self.floor_pct is None:
                    self.floor_pct = 0.0
                if self.cap_pct is None:
                    self.cap_pct = 6.0
            return self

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
        sum_key_rate_dv01_eur: float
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
        spec: SwapSpec | SteepenerSpec
        if input.kind == "swap":
            spec = SwapSpec(
                curve=input.curve, maturity=input.maturity, notional_eur=input.notional_eur
            )
        else:
            spec = SteepenerSpec(
                expiry=input.expiry,
                leverage=input.leverage,
                floor_pct=input.floor_pct,
                cap_pct=input.cap_pct,
                rho=input.rho,
                notional_eur=input.notional_eur,
            )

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
                message=f"invalid {field}: {exc}",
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
            sum_key_rate_dv01_eur=sum(v for _, _, v in raw_points),
            parallel_dv01_eur=parallel,
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
        )
