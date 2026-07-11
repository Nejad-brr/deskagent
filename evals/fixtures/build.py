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

Run: `python -m evals.fixtures.build`
"""

from __future__ import annotations

import json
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
from eurates.conventions.schedule import add_tenor
from eurates.curves.curve import Curve
from eurates.data.synthetic import SAMPLE_VALUATION_DATE, sample_swaption_market
from eurates.instruments.swaption import annuity as swaption_annuity
from eurates.instruments.swaption import forward_swap_rate as swaption_forward_swap_rate
from eurates.instruments.swaption import make_swaption
from eurates.vol.calibration import SABRParams

VALUES_PATH = Path(__file__).resolve().parent / "values.json"

_VAL_DATE = SAMPLE_VALUATION_DATE
_STEEPENER_PAYMENT_DELAY_YEARS = 1.0
_CMS30_TENOR_YEARS = 30.0
_CMS2_TENOR_YEARS = 2.0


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
    m30 = SmileMarginal(p30, mean=cms30)
    m2 = SmileMarginal(p2, mean=cms2)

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

    return values


def main() -> None:
    values = build_fixtures()
    payload = {
        "valuation_date": _VAL_DATE.isoformat(),
        "values": {k: values[k] for k in sorted(values)},
    }
    VALUES_PATH.write_text(json.dumps(payload, indent=2) + "\n")
    print(f"wrote {len(values)} fixture values to {VALUES_PATH}")


if __name__ == "__main__":
    main()
