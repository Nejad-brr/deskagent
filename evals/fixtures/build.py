"""Deterministic fixture builder for the eval harness's ground truth (BLUEPRINT.md §6.1).

Every value in `values.json` is computed DIRECTLY from `eurates` -- never
through a deskagent tool, and never through the agent. This is deliberate:
if the fixture were built by calling `create_market_session` +
`compute_cms_forward` etc., the numeric grader would only be testing that
the tool's output matches its own output, which proves nothing about
whether the agent drove the tools correctly. Going straight to the library
(the same synthetic market the tools themselves read) keeps the eval
suite's claim honest: "did the agent's tool calls reproduce what eurates
itself says is true".

Deterministic and re-executable: `eurates.data.synthetic.sample_swaption_market`
builds curves and calibrates the vol cube from a fixed quote dictionary with
no randomness (the only RNG-driven function in that module,
`generate_rate_history`, is for the PCA/RV toolkit and is never called
here), so re-running this script regenerates a byte-identical `values.json`
on the same interpreter/platform.

Run: `python -m evals.fixtures.build`, or with `--public` for the local-only values of the
real market day (evals/fixtures/public_day.py, ADR-011).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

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
from eurates.conventions.schedule import add_tenor, parse_tenor
from eurates.curves.curve import Curve
from eurates.curves.market import build_eur_market
from eurates.data.synthetic import (
    SAMPLE_ESTR_OIS,
    SAMPLE_EURIBOR6M_DEPOSIT,
    SAMPLE_EURIBOR6M_IRS,
    SAMPLE_VALUATION_DATE,
    sample_swaption_market,
)
from eurates.instruments.linear import make_irs, make_ois
from eurates.instruments.swaption import annuity as swaption_annuity
from eurates.instruments.swaption import forward_swap_rate as swaption_forward_swap_rate
from eurates.instruments.swaption import make_swaption
from eurates.risk.delta import key_rate_dv01, parallel_dv01
from eurates.rv.carry import carry_rolldown
from eurates.rv.nss import fit_nss
from eurates.vol.calibration import SABRParams

from deskagent.toolpacks.eurates_pack.cms import _cms30_cms2, _cms_marginals
from deskagent.toolpacks.eurates_pack.scenario import _INTERPOLATION, _apply_shift, _rebuild_cube
from deskagent.toolpacks.eurates_pack.session import CurveShift, SessionHandles
from evals.fixtures.public_day import PUBLIC_VALUES_PATH, build_public_values
from evals.fixtures.trades import whole_trade_fixtures

VALUES_PATH = Path(__file__).resolve().parent / "values.json"

_VAL_DATE = SAMPLE_VALUATION_DATE
_STEEPENER_PAYMENT_DELAY_YEARS = 1.0
_CMS30_TENOR_YEARS = 30.0
_CMS2_TENOR_YEARS = 2.0
_DEFAULT_NOTIONAL_EUR = 10_000_000.0  # matches ComputeKeyRateDV01's own default


def _zero_rate_and_df(curve: Curve, tenor: str) -> tuple[float, float]:
    """Zero rate (%, ACT/365F continuously-compounded) and df at `tenor`'s raw calendar date.

    Matches GetZeroRates' own convention (deskagent/toolpacks/eurates_pack/curves.py):
    the query date is `add_tenor(valuation_date, tenor)`, unadjusted.
    """
    d = add_tenor(_VAL_DATE, tenor)
    return curve.zero_rate(d) * 100, curve.df(d)


def _forward_and_annuity(
    estr: Curve, euribor: Curve, expiry: str, tenor: str
) -> tuple[float, float]:
    """Forward par swap rate (%) and annuity, matching GetForwardSwapRate."""
    swpt = make_swaption(_VAL_DATE, expiry, tenor, strike=0.0)
    fwd = swaption_forward_swap_rate(swpt.fixed_schedule, swpt.float_schedule, euribor, estr)
    ann = swaption_annuity(swpt.fixed_schedule, estr)
    return fwd * 100, ann


def _cms_leg(params: SABRParams, n_payments: int) -> tuple[float, float, float, float]:
    """swap_forward_pct, ca_replication_bp, ca_hagan_bp, cms_rate_pct for one CMS leg.

    Matches ComputeCmsForward / the shared `_cms30_cms2` helper in
    deskagent/toolpacks/eurates_pack/cms.py: payment delay fixed at 1.0y,
    annual fixed-leg AnnuityMapping.
    """
    mapping = AnnuityMapping(n_payments=n_payments, payment_delay=_STEEPENER_PAYMENT_DELAY_YEARS)
    ca_repl = convexity_adjustment(params, mapping)
    ca_hagan = convexity_adjustment_hagan(params, mapping)
    cms = cms_rate(params, mapping)
    return params.forward * 100, ca_repl * 1e4, ca_hagan * 1e4, cms * 100


def _tenor_years(tenor: str) -> float:
    """Tenor string ('30Y', '18M', ...) to a plain year count, matching vol.py's own helper."""
    n, unit = parse_tenor(tenor)
    return {"D": n / 365.0, "W": n / 52.0, "M": n / 12.0, "Y": float(n)}[unit]


def _scenario_curves(shifts: list[CurveShift]) -> tuple[Curve, Curve]:
    """Bump the SAMPLE_* calibration quotes by `shifts` and re-bootstrap both curves.

    Reuses `run_curve_scenario`'s own quote-bump primitive, `_apply_shift`
    (deskagent.toolpacks.eurates_pack.scenario), rather than reimplementing
    quote matching a second time. This is a deliberate, narrow exception to
    this module's "never through a deskagent tool" rule (see the module
    docstring): `_apply_shift`/`_rebuild_cube` are pure functions (plain
    dicts and Curve/VolCube objects in, no session store, no Tool/pydantic
    wrapper) that implement the scenario engine's own math -- a genuine
    piece of numerical machinery this project owns (the sticky-ATM cube
    rebuild has no pre-existing eurates equivalent to call instead), not a
    wrapper around `RunCurveScenario.run()` that the fixture would then be
    comparing against itself. Both helpers are independently unit-tested in
    tests/test_scenario_tool.py.
    """
    ois = dict(SAMPLE_ESTR_OIS)
    depo = dict(SAMPLE_EURIBOR6M_DEPOSIT)
    irs = dict(SAMPLE_EURIBOR6M_IRS)
    for shift in shifts:
        error = _apply_shift(shift, ois, depo, irs)
        assert error is None, f"fixture shift {shift} matched no calibration instrument"
    return build_eur_market(_VAL_DATE, ois, depo, irs, _INTERPOLATION)


def _steepener_coupon_pct_on(
    estr: Curve,
    euribor: Curve,
    cube,
    *,
    rho: float = 0.75,
    leverage: float = 4.0,
    floor_pct: float = 0.0,
    cap_pct: float = 6.0,
    expiry: str = "5Y",
) -> float:
    """5Y-expiry CMS 30Y-2Y steepener coupon (%) on a given (estr, euribor, cube) triple.

    Reuses `price_steepener_coupon`'s own CMS30/CMS2 setup helper,
    `_cms30_cms2` (deskagent.toolpacks.eurates_pack.cms) -- same rationale
    as `_scenario_curves` above: a pure function taking plain curve/cube
    objects, not the Tool wrapper under test.
    """
    handles = SessionHandles(
        estr_curve=estr,
        euribor_curve=euribor,
        cube=cube,
        vol_quotes={},
        ois_quotes={},
        depo_quotes={},
        irs_quotes={},
    )
    p30, p2, _cms30, _cms2 = _cms30_cms2(handles, _VAL_DATE, expiry)
    m30, m2 = _cms_marginals(p30, p2)
    coupon = capped_floored_spread_coupon(
        m30, m2, rho=rho, leverage=leverage, floor=floor_pct / 100, cap=cap_pct / 100
    )
    return coupon * 100


def _swap_pricer(val_date, base_estr: Curve, base_euribor: Curve, curve: str, maturity: str):
    """At-market payer-swap pricer, matching `ComputeKeyRateDV01`'s own `_swap_pricer`.

    Kept as a local, direct-eurates reimplementation (make_ois/make_irs only)
    rather than importing `deskagent.toolpacks.eurates_pack.risk._swap_pricer`
    itself, since that helper takes a `SwapSpec`/`SessionHandles` pair built
    for the Tool's own call shape -- this one only needs (curve, maturity).
    """
    if curve == "estr":
        swap = make_ois(val_date, maturity, 0.0)
        swap.quote = swap.par_rate(base_estr)

        def pricer(estr, euribor):
            return (swap.par_rate(estr) - swap.quote) * swap.annuity(estr)
    else:
        swap = make_irs(val_date, maturity, 0.0)
        swap.quote = swap.par_rate(base_euribor, base_estr)

        def pricer(estr, euribor):
            return (swap.par_rate(euribor, estr) - swap.quote) * swap.annuity(estr)

    return pricer


def build_fixtures() -> dict[str, float]:
    """Compute every ground-truth value used by evals/cases/*.yaml, plus a few neighbors.

    Returns a flat dict of key -> float. Keys encode expiry/tenor/strike/rho/
    method inline (e.g. `spread_option_5y_strike0_rho60_normal_premium_bp`) so
    a case's `expected.key` is self-describing without a second lookup table.
    """
    cube, _quotes, estr, euribor = sample_swaption_market(_VAL_DATE)
    values: dict[str, float] = {}

    # --- zero rates (lookup cases) -------------------------------------------
    for tenor in ["2Y", "5Y", "10Y", "30Y"]:
        pct, df = _zero_rate_and_df(estr, tenor)
        values[f"estr_zero_{tenor.lower()}_pct"] = pct
        values[f"estr_df_{tenor.lower()}"] = df
    for tenor in ["5Y", "10Y", "30Y"]:
        pct, df = _zero_rate_and_df(euribor, tenor)
        values[f"euribor6m_zero_{tenor.lower()}_pct"] = pct
        values[f"euribor6m_df_{tenor.lower()}"] = df

    # --- curve-segment spreads (lookup cases, Ticket T10b get_curve_spreads) --
    # spread_bp = zero_rate(to) - zero_rate(from), matching GetCurveSpreads'
    # own convention exactly (deskagent/toolpacks/eurates_pack/curves.py).
    for from_tenor, to_tenor in [("2Y", "5Y"), ("5Y", "10Y"), ("10Y", "30Y"), ("2Y", "30Y")]:
        from_pct, _ = _zero_rate_and_df(estr, from_tenor)
        to_pct, _ = _zero_rate_and_df(estr, to_tenor)
        key = f"estr_spread_{from_tenor.lower()}{to_tenor.lower()}_bp"
        values[key] = (to_pct - from_pct) * 100

    # --- forward swap rates (lookup cases) -----------------------------------
    fwd_30, ann_30 = _forward_and_annuity(estr, euribor, "5Y", "30Y")
    values["fwd_swap_5y30y_pct"] = fwd_30
    values["fwd_swap_5y30y_annuity"] = ann_30
    fwd_2, ann_2 = _forward_and_annuity(estr, euribor, "5Y", "2Y")
    values["fwd_swap_5y2y_pct"] = fwd_2
    values["fwd_swap_5y2y_annuity"] = ann_2

    # --- smile / SABR params at the CMS30 / CMS2 nodes (lookup + pricing) ----
    swpt_5y = make_swaption(_VAL_DATE, "5Y", "30Y", strike=0.0)
    expiry_years_5y = swpt_5y.expiry_time(estr)
    p30 = cube.params_at(expiry_years_5y, _CMS30_TENOR_YEARS)
    p2 = cube.params_at(expiry_years_5y, _CMS2_TENOR_YEARS)
    for label, params in [("5y30y", p30), ("5y2y", p2)]:
        values[f"smile_{label}_atm_normal_vol_bp"] = params.vol(params.forward) * 1e4
        values[f"smile_{label}_alpha"] = params.alpha
        values[f"smile_{label}_beta"] = params.beta
        values[f"smile_{label}_rho"] = params.rho
        values[f"smile_{label}_nu"] = params.nu
        values[f"smile_{label}_shift"] = params.shift

    # --- CMS forwards, convexity-adjusted (pricing cases) --------------------
    fwd30_pct, ca30_repl_bp, ca30_hagan_bp, cms30_pct = _cms_leg(p30, n_payments=30)
    values["cms_forward_5y30y_swap_forward_pct"] = fwd30_pct
    values["cms_forward_5y30y_ca_replication_bp"] = ca30_repl_bp
    values["cms_forward_5y30y_ca_hagan_bp"] = ca30_hagan_bp
    values["cms_forward_5y30y_cms_rate_pct"] = cms30_pct
    fwd2_pct, ca2_repl_bp, ca2_hagan_bp, cms2_pct = _cms_leg(p2, n_payments=2)
    values["cms_forward_5y2y_swap_forward_pct"] = fwd2_pct
    values["cms_forward_5y2y_ca_replication_bp"] = ca2_repl_bp
    values["cms_forward_5y2y_ca_hagan_bp"] = ca2_hagan_bp
    values["cms_forward_5y2y_cms_rate_pct"] = cms2_pct

    cms30, cms2 = cms30_pct / 100, cms2_pct / 100
    m30 = SmileMarginal(p30, AnnuityMapping(30, _STEEPENER_PAYMENT_DELAY_YEARS))
    m2 = SmileMarginal(p2, AnnuityMapping(2, _STEEPENER_PAYMENT_DELAY_YEARS))

    # --- spread option premiums, both methods (pricing cases) -----------------
    premium_normal_rho60 = spread_option_normal(
        cms30, cms2, p30.vol(p30.forward), p2.vol(p2.forward), 0.6, 0.0, p30.expiry
    )
    values["spread_option_5y_strike0_rho60_normal_premium_bp"] = premium_normal_rho60 * 1e4

    # Reference premium for the implied-correlation round trip (rho=0.65 is
    # arbitrary -- chosen away from the 0.75 desk-standard default so the
    # round trip isn't trivially the same number as the steepener cases).
    premium_copula_rho65 = spread_option_copula(m30, m2, 0.65, 0.0)
    values["spread_option_5y_strike0_rho65_copula_premium_bp"] = premium_copula_rho65 * 1e4
    values["implied_rho_5y_strike0_from_premium_ref"] = implied_correlation(
        premium_copula_rho65, m30, m2, 0.0
    )

    # Copula vs bivariate-normal gap on one caplet (method="both").
    gap_normal = spread_option_normal(
        cms30, cms2, p30.vol(p30.forward), p2.vol(p2.forward), 0.6, 0.005, p30.expiry
    )
    gap_copula = spread_option_copula(m30, m2, 0.6, 0.005)
    values["spread_option_5y_strike50bp_rho60_normal_premium_bp"] = gap_normal * 1e4
    values["spread_option_5y_strike50bp_rho60_copula_premium_bp"] = gap_copula * 1e4
    values["spread_option_5y_strike50bp_rho60_gap_bp"] = (gap_copula - gap_normal) * 1e4

    # Call-spread decomposition of the steepener coupon at rho=0.75 (floor/cap
    # strikes = floor/leverage, cap/leverage): coupon = floor + leverage *
    # (C(floor/lev) - C(cap/lev)), matching
    # eurates.cms.spread.capped_floored_spread_coupon's own docstring.
    premium_copula_rho75_strike0 = spread_option_copula(m30, m2, 0.75, 0.0)
    values["spread_option_5y_strike0_rho75_copula_premium_bp"] = premium_copula_rho75_strike0 * 1e4
    values["steepener_decomp_floor_strike_premium_bp"] = premium_copula_rho75_strike0 * 1e4

    premium_copula_rho75_strike1p5 = spread_option_copula(m30, m2, 0.75, 0.015)
    values["spread_option_5y_strike1p5_rho75_copula_premium_bp"] = (
        premium_copula_rho75_strike1p5 * 1e4
    )
    values["steepener_decomp_cap_strike_premium_bp"] = premium_copula_rho75_strike1p5 * 1e4

    # --- steepener coupon, reference case (pricing) ---------------------------
    coupon = capped_floored_spread_coupon(m30, m2, rho=0.75, leverage=4.0, floor=0.0, cap=0.06)
    values["steepener_5y_lev4_floor0_cap6_rho75_coupon_pct"] = coupon * 100

    # Isolated value of the 0%-floor optionality, decomposition-method-invariant
    # (Ticket T10a wrap-up, pricing_steepener_coupon_decomposition_witness): the
    # leverage-scaled premium of the floorlet at the floor strike (floor/leverage
    # = 0%), i.e. E[(CMS2 - CMS30)^+] priced as a receiver/floor leg
    # (`spread_option_copula(..., payer=False)`), not a caplet -- this is the
    # closed-form "true" value the floor adds, independent of any inert
    # floor/cap bound a bump-based decomposition (price_steepener_coupon at
    # varied floor/cap) would need to approximate it with. A bump estimate
    # (floor-only coupon minus an "unconstrained" coupon at a very negative
    # floor / very high cap) converges to this value only as its low-side
    # bound goes deep enough to be genuinely non-binding -- the floor/put side
    # of this spread option decays much more slowly than the cap/call side, so
    # a desk-reasonable "inert" choice like floor=-10% is NOT yet deep enough
    # (converges within ~2bp only past roughly floor=-100%). The case's
    # tolerance for this check is widened accordingly; see its YAML comment.
    floor_premium = spread_option_copula(m30, m2, 0.75, 0.0, payer=False)
    values["steepener_decomp_floor_value_pct"] = 4.0 * floor_premium * 100

    # === Ticket T10b: scenario / risk / rv case portfolio =====================
    ois_quotes = dict(SAMPLE_ESTR_OIS)
    depo_quotes = dict(SAMPLE_EURIBOR6M_DEPOSIT)
    irs_quotes = dict(SAMPLE_EURIBOR6M_IRS)

    # --- scenario: parallel +100bp -------------------------------------------
    p100_estr, _p100_euribor = _scenario_curves(
        [
            CurveShift(curve="estr", tenor="ALL", shift_bp=100.0),
            CurveShift(curve="euribor6m", tenor="ALL", shift_bp=100.0),
        ]
    )
    values["scn_parallel100_estr_zero_10y_pct"], _ = _zero_rate_and_df(p100_estr, "10Y")

    # --- scenario: true (2-leg) bear steepener / bull flattener, 2Y+30Y ------
    # "True" per this ticket's spec: both legs move, unlike the T5b
    # single-pillar locality probe below.
    bear_estr, bear_euribor = _scenario_curves(
        [
            CurveShift(curve="estr", tenor="2Y", shift_bp=-25.0),
            CurveShift(curve="euribor6m", tenor="2Y", shift_bp=-25.0),
            CurveShift(curve="estr", tenor="30Y", shift_bp=25.0),
            CurveShift(curve="euribor6m", tenor="30Y", shift_bp=25.0),
        ]
    )
    bear_cube, _err = _rebuild_cube(cube, _VAL_DATE, bear_estr, bear_euribor, None)
    values["scn_bear_steepener_2y30y_coupon_pct"] = _steepener_coupon_pct_on(
        bear_estr, bear_euribor, bear_cube
    )
    bear_fwd_5y30y, _ann = _forward_and_annuity(bear_estr, bear_euribor, "5Y", "30Y")
    values["scn_bear_steepener_fwd_swap_5y30y_pct"] = bear_fwd_5y30y

    flat_estr, flat_euribor = _scenario_curves(
        [
            CurveShift(curve="estr", tenor="2Y", shift_bp=25.0),
            CurveShift(curve="euribor6m", tenor="2Y", shift_bp=25.0),
            CurveShift(curve="estr", tenor="30Y", shift_bp=-25.0),
            CurveShift(curve="euribor6m", tenor="30Y", shift_bp=-25.0),
        ]
    )
    flat_cube, _err = _rebuild_cube(cube, _VAL_DATE, flat_estr, flat_euribor, None)
    values["scn_bull_flattener_2y30y_coupon_pct"] = _steepener_coupon_pct_on(
        flat_estr, flat_euribor, flat_cube
    )

    # --- scenario: vol bump (sticky-ATM re-anchor on a curve-shifted node) ---
    p10 = cube.params_at(expiry_years_5y, 10.0)
    values["smile_5y10y_atm_normal_vol_bp"] = p10.vol(p10.forward) * 1e4

    vb_estr, vb_euribor = _scenario_curves(
        [
            CurveShift(curve="estr", tenor="ALL", shift_bp=10.0),
            CurveShift(curve="euribor6m", tenor="ALL", shift_bp=10.0),
        ]
    )
    vb_cube, _err = _rebuild_cube(cube, _VAL_DATE, vb_estr, vb_euribor, 15.0)
    p10_vb = vb_cube.params_at(expiry_years_5y, 10.0)
    values["scn_vol_bump15_5y10y_atm_normal_vol_bp"] = p10_vb.vol(p10_vb.forward) * 1e4

    # --- scenario: chained shifts (2Y then 10Y, ESTR only) --------------------
    # Both shifts touch independent OIS quote keys, so one combined bump
    # reproduces the same final curve as two sequential run_curve_scenario
    # calls (scn2's re-bootstrap starts from scn1's already-bumped quotes,
    # and neither shift's target key depends on the other's).
    chained_estr, _chained_euribor = _scenario_curves(
        [
            CurveShift(curve="estr", tenor="2Y", shift_bp=10.0),
            CurveShift(curve="estr", tenor="10Y", shift_bp=-10.0),
        ]
    )
    values["scn_chained_estr_zero_2y_pct"], _ = _zero_rate_and_df(chained_estr, "2Y")
    values["scn_chained_estr_zero_10y_pct"], _ = _zero_rate_and_df(chained_estr, "10Y")

    # --- scenario/risk: T5b locality witness -----------------------------------
    # A 2Y-only bump (both curves, -25bp -- the exact shift pinned in
    # tests/test_scenario_tool.py's locality regression test) barely moves
    # the 5Y-expiry steepener coupon; compute_key_rate_dv01's per-pillar
    # bump-and-reprice (same math, reused directly here rather than through
    # the Tool -- see _scenario_curves' docstring) shows why: the 7Y and 30Y
    # pillars, not 2Y, dominate.
    loc_estr, loc_euribor = _scenario_curves(
        [
            CurveShift(curve="estr", tenor="2Y", shift_bp=-25.0),
            CurveShift(curve="euribor6m", tenor="2Y", shift_bp=-25.0),
        ]
    )
    loc_cube, _err = _rebuild_cube(cube, _VAL_DATE, loc_estr, loc_euribor, None)
    values["scn_2y_only_bump_steepener_coupon_pct"] = _steepener_coupon_pct_on(
        loc_estr, loc_euribor, loc_cube
    )

    base_steepener_coupon_pct = values["steepener_5y_lev4_floor0_cap6_rho75_coupon_pct"]

    def _steepener_pillar_dv01_eur(pillar_curve: str, tenor: str) -> float:
        b_estr, b_euribor = _scenario_curves(
            [CurveShift(curve=pillar_curve, tenor=tenor, shift_bp=1.0)]
        )
        b_cube, _err = _rebuild_cube(cube, _VAL_DATE, b_estr, b_euribor, None)
        bumped_coupon_pct = _steepener_coupon_pct_on(b_estr, b_euribor, b_cube)
        return _DEFAULT_NOTIONAL_EUR * (bumped_coupon_pct - base_steepener_coupon_pct) / 100

    values["steepener_krd_2y_eur"] = _steepener_pillar_dv01_eur("euribor6m", "2Y")
    values["steepener_krd_7y_eur"] = _steepener_pillar_dv01_eur("euribor6m", "7Y")
    values["steepener_krd_30y_eur"] = _steepener_pillar_dv01_eur("euribor6m", "30Y")

    # --- risk: vanilla swap key-rate / parallel DV01 (direct eurates.risk.delta) -
    pricer_10y_irs = _swap_pricer(_VAL_DATE, estr, euribor, "euribor6m", "10Y")
    krd_10y_irs = key_rate_dv01(_VAL_DATE, ois_quotes, depo_quotes, irs_quotes, pricer_10y_irs)
    values["swap_10y_irs_krd_own_pillar_eur"] = _DEFAULT_NOTIONAL_EUR * krd_10y_irs[("IRS", "10Y")]
    values["swap_10y_irs_sum_krd_eur"] = _DEFAULT_NOTIONAL_EUR * sum(krd_10y_irs.values())
    values["swap_10y_irs_parallel_dv01_eur"] = _DEFAULT_NOTIONAL_EUR * parallel_dv01(
        _VAL_DATE, ois_quotes, depo_quotes, irs_quotes, pricer=pricer_10y_irs
    )

    pricer_estr_10y = _swap_pricer(_VAL_DATE, estr, euribor, "estr", "10Y")
    krd_estr_10y = key_rate_dv01(_VAL_DATE, ois_quotes, depo_quotes, irs_quotes, pricer_estr_10y)
    values["swap_estr_10y_ois_krd_own_pillar_eur"] = (
        _DEFAULT_NOTIONAL_EUR * krd_estr_10y[("OIS", "10Y")]
    )

    # --- rv: carry/roll-down (direct eurates.rv.carry, same funding rule
    # as compute_carry_rolldown: the SAME curve's zero rate at the horizon, ADR-010) --
    carry_estr_10y_3m = carry_rolldown(estr.zero_rate, 10.0, 0.25, estr.zero_rate(0.25))
    values["carry_estr_10y_3m_total_bp"] = carry_estr_10y_3m["total_pa_bp"]

    funding_euribor = euribor.zero_rate(0.25)
    carry_euribor_5y_3m = carry_rolldown(euribor.zero_rate, 5.0, 0.25, funding_euribor)
    carry_euribor_10y_3m = carry_rolldown(euribor.zero_rate, 10.0, 0.25, funding_euribor)
    values["carry_euribor6m_5y_3m_total_bp"] = carry_euribor_5y_3m["total_pa_bp"]
    values["carry_euribor6m_10y_3m_total_bp"] = carry_euribor_10y_3m["total_pa_bp"]

    carry_euribor_2y_1m = carry_rolldown(
        euribor.zero_rate, 2.0, 1.0 / 12.0, euribor.zero_rate(1.0 / 12.0)
    )
    values["carry_euribor6m_2y_1m_total_bp"] = carry_euribor_2y_1m["total_pa_bp"]

    # Yield rise at the horizon that wipes out carry + roll of a zero-coupon point.
    carry_estr_7y_6m = carry_rolldown(estr.zero_rate, 7.0, 0.5, estr.zero_rate(0.5))
    values["carry_estr_7y_6m_total_bp"] = carry_estr_7y_6m["total_pa_bp"]
    values["carry_estr_7y_6m_breakeven_bp"] = carry_estr_7y_6m["total"] / (7.0 - 0.5) * 1e4

    # --- rv: NSS cheap/rich residuals (direct eurates.rv.nss) -----------------
    estr_tenors = sorted(ois_quotes, key=_tenor_years)
    estr_maturities = [_tenor_years(t) for t in estr_tenors]
    estr_yields = [estr.zero_rate(add_tenor(_VAL_DATE, t)) for t in estr_tenors]
    nss_estr = fit_nss(estr_maturities, estr_yields)
    values["nss_estr_10y_residual_bp"] = float(nss_estr.residuals_bp[estr_tenors.index("10Y")])
    values["nss_estr_rmse_bp"] = nss_estr.rmse_bp

    euribor_tenors = sorted({**depo_quotes, **irs_quotes}, key=_tenor_years)
    euribor_maturities = [_tenor_years(t) for t in euribor_tenors]
    euribor_yields = [euribor.zero_rate(add_tenor(_VAL_DATE, t)) for t in euribor_tenors]
    nss_euribor = fit_nss(euribor_maturities, euribor_yields)
    values["nss_euribor6m_10y_residual_bp"] = float(
        nss_euribor.residuals_bp[euribor_tenors.index("10Y")]
    )
    values["nss_euribor6m_rmse_bp"] = nss_euribor.rmse_bp

    # --- scenario: 2Y-only spike, curve-shape read on an untouched far tenor --
    spike_estr, _spike_euribor = _scenario_curves(
        [
            CurveShift(curve="estr", tenor="2Y", shift_bp=150.0),
            CurveShift(curve="euribor6m", tenor="2Y", shift_bp=150.0),
        ]
    )
    values["scn_2y_spike150_estr_zero_2y_pct"], _ = _zero_rate_and_df(spike_estr, "2Y")
    values["scn_2y_spike150_estr_zero_30y_pct"], _ = _zero_rate_and_df(spike_estr, "30Y")

    # --- robustness: the system prompt's own desk-standard rho default -------
    # (system_v2.md's Assumption policy) -- a fixture so a case can check the
    # model both flags AND registers this assumed value, per system_v2.md's C1
    # fix, without hard-coding "0.75" as a magic literal in the case YAML.
    values["desk_default_rho"] = 0.75

    # === Ticket T21: holdout case portfolio (evals/cases/holdout_*.yaml) ======
    # BLUEPRINT.md §10, implemented for the first time here. These fixtures are
    # computed once, the same way as every fixture above (direct eurates calls,
    # never through a deskagent tool) -- see this module's docstring. The
    # holdout rule that matters is downstream of this file: once the cases
    # referencing these keys are committed and dry-run-validated, neither the
    # fixtures nor the cases' label_match/tolerances get tuned against a live
    # run's results (see each holdout case YAML's own header comment).

    # --- holdout: 10Y EUR IRS spot par rate vs the 5Y steepener's coupon,
    # and each structure's own parallel DV01 (two-structure comparison) -------
    holdout_irs10_par_pct, _holdout_irs10_ann = _forward_and_annuity(estr, euribor, "0Y", "10Y")
    values["holdout_10y_irs_par_pct"] = holdout_irs10_par_pct

    parallel_bumped_estr, parallel_bumped_euribor = _scenario_curves(
        [
            CurveShift(curve="estr", tenor="ALL", shift_bp=1.0),
            CurveShift(curve="euribor6m", tenor="ALL", shift_bp=1.0),
        ]
    )
    parallel_bumped_cube, _err = _rebuild_cube(
        cube, _VAL_DATE, parallel_bumped_estr, parallel_bumped_euribor, None
    )
    parallel_bumped_coupon_pct = _steepener_coupon_pct_on(
        parallel_bumped_estr, parallel_bumped_euribor, parallel_bumped_cube
    )
    # Matches ComputeKeyRateDV01's own _steepener_key_rate_dv01 parallel
    # computation exactly: one +1bp bump on BOTH curves' full ladder, reprice,
    # scale by notional. base_steepener_coupon_pct was already computed above
    # (the T5b locality fixtures section) at the same 4x/0%/6%/rho=0.75 defaults.
    values["holdout_steepener_5y_parallel_dv01_eur"] = (
        _DEFAULT_NOTIONAL_EUR * (parallel_bumped_coupon_pct - base_steepener_coupon_pct) / 100
    )

    # --- holdout: CMS spread caplet, normal vs copula method (does the method
    # choice matter?) at a strike/rho pair not used by any other case ---------
    holdout_strike = 0.0025  # 25bp
    holdout_rho = 0.70
    holdout_premium_normal = spread_option_normal(
        cms30,
        cms2,
        p30.vol(p30.forward),
        p2.vol(p2.forward),
        holdout_rho,
        holdout_strike,
        p30.expiry,
    )
    values["holdout_spread_option_5y_strike25bp_rho70_normal_premium_bp"] = (
        holdout_premium_normal * 1e4
    )
    holdout_premium_copula = spread_option_copula(m30, m2, holdout_rho, holdout_strike)
    values["holdout_spread_option_5y_strike25bp_rho70_copula_premium_bp"] = (
        holdout_premium_copula * 1e4
    )

    # --- holdout: 3-point ESTR twist in one scenario (2Y/10Y/30Y simultaneously,
    # distinct from every existing scenario case's 1- or 2-leg shape) ---------
    twist_estr, _twist_euribor = _scenario_curves(
        [
            CurveShift(curve="estr", tenor="2Y", shift_bp=15.0),
            CurveShift(curve="estr", tenor="10Y", shift_bp=-10.0),
            CurveShift(curve="estr", tenor="30Y", shift_bp=20.0),
        ]
    )
    values["holdout_twist_estr_zero_2y_pct"], _ = _zero_rate_and_df(twist_estr, "2Y")
    values["holdout_twist_estr_zero_10y_pct"], _ = _zero_rate_and_df(twist_estr, "10Y")
    values["holdout_twist_estr_zero_30y_pct"], _ = _zero_rate_and_df(twist_estr, "30Y")

    # holdout_carry_vs_cheap_rich_euribor10y.yaml and
    # holdout_vanilla_swaption_not_supported.yaml need no new fixtures: the
    # former reuses nss_euribor6m_10y_residual_bp and
    # carry_euribor6m_10y_3m_total_bp (computed above, same tenor/curve, no
    # reason to duplicate); the latter is a refusal_or_note case with no
    # numeric ground truth at all (see its own YAML).

    values.update(whole_trade_fixtures())
    return values


def main() -> None:
    if sys.argv[1:] == ["--public"]:
        print(f"wrote {build_public_values()} values to {PUBLIC_VALUES_PATH} (never commit it)")
        return
    if sys.argv[1:]:
        sys.exit(f"unknown arguments {sys.argv[1:]}: use --public, or nothing")
    values = build_fixtures()
    payload = {
        "valuation_date": _VAL_DATE.isoformat(),
        "values": {k: values[k] for k in sorted(values)},
    }
    VALUES_PATH.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"wrote {len(values)} fixture values to {VALUES_PATH}")


if __name__ == "__main__":
    main()
