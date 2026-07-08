"""Offline unit tests for Ticket T5's scenario engine: run_curve_scenario.

These call eurates directly (local NumPy/SciPy bootstrap + SABR calibration)
but never the Anthropic API, so they comply with CLAUDE.md rule 3.

Tolerance notes (BLUEPRINT.md §9, Ticket T5 acceptance criteria):
- A quote bump of shift_bp does NOT translate into exactly shift_bp of
  continuously-compounded ACT/365F zero rate: the calibration instruments
  are quoted in their own conventions (ACT/360 OIS/depo, 30E/360 fixed vs
  ACT/360 float IRS) and the bootstrap is a global least-squares fit across
  a non-uniform pillar grid. Empirically (see PARALLEL_TOL/LOCAL_TOL below)
  the gap is a few bp for a 100bp parallel shift and under 1bp for a single
  local bump — small relative to the shift itself, but real, hence the
  tolerances are not zero.
"""

import pytest

from deskagent.registry.base import ToolError
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import register_eurates_tools
from deskagent.toolpacks.eurates_pack.cms import PriceSteepenerCoupon
from deskagent.toolpacks.eurates_pack.curves import GetForwardSwapRate, GetZeroRates
from deskagent.toolpacks.eurates_pack.scenario import RunCurveScenario
from deskagent.toolpacks.eurates_pack.vol import GetSmile

PARALLEL_TOL_BP = 5.0  # tolerance around the target +100bp for an ALL-tenor shift
LOCAL_TOL_BP = 2.0  # tolerance around the target shift_bp for the bumped tenor itself
UNTOUCHED_TOL_BP = 1.0  # ceiling on how much an UNSHIFTED far tenor/forward may move
EXACT_TOL = 1e-12


@pytest.fixture(scope="module")
def registry_and_store():
    registry = ToolRegistry()
    store = register_eurates_tools(registry)
    return registry, store


@pytest.fixture(scope="module")
def base_session_id(registry_and_store):
    registry, _store = registry_and_store
    created = registry.dispatch("create_market_session", {"source": "synthetic"})
    return created.session_id


def _zero_rate_pct(registry, session_id, curve, tenor):
    result = registry.dispatch(
        "get_zero_rates", {"session_id": session_id, "curve": curve, "tenors": [tenor]}
    )
    assert isinstance(result, GetZeroRates.Output)
    return result.rates[0].zero_rate_pct


# --------------------------------------------------------------------- #
# parallel +100bp shift
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_parallel_all_shift_moves_zero_rates_by_about_100bp(registry_and_store, base_session_id):
    registry, _store = registry_and_store

    scn = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": base_session_id,
            "shifts": [
                {"curve": "estr", "tenor": "ALL", "shift_bp": 100.0},
                {"curve": "euribor6m", "tenor": "ALL", "shift_bp": 100.0},
            ],
        },
    )

    assert isinstance(scn, RunCurveScenario.Output)
    assert scn.parent_id == base_session_id
    assert scn.curve_reprice_error_bp < 0.01

    for curve in ("estr", "euribor6m"):
        for tenor in ("1Y", "2Y", "5Y", "10Y", "20Y", "30Y"):
            base_z = _zero_rate_pct(registry, base_session_id, curve, tenor)
            scn_z = _zero_rate_pct(registry, scn.new_session_id, curve, tenor)
            delta_bp = (scn_z - base_z) * 100
            assert delta_bp == pytest.approx(100.0, abs=PARALLEL_TOL_BP), (curve, tenor)


# --------------------------------------------------------------------- #
# 2Y-only steepening shift
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_2y_only_shift_moves_short_end_and_leaves_long_end_alone(
    registry_and_store, base_session_id
):
    registry, _store = registry_and_store
    shift_bp = 50.0

    scn = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": base_session_id,
            "shifts": [
                {"curve": "estr", "tenor": "2Y", "shift_bp": shift_bp},
                {"curve": "euribor6m", "tenor": "2Y", "shift_bp": shift_bp},
            ],
        },
    )
    assert isinstance(scn, RunCurveScenario.Output)
    assert scn.moved_nodes[0].tenor == "2Y"

    for curve in ("estr", "euribor6m"):
        base_2y = _zero_rate_pct(registry, base_session_id, curve, "2Y")
        scn_2y = _zero_rate_pct(registry, scn.new_session_id, curve, "2Y")
        assert (scn_2y - base_2y) * 100 == pytest.approx(shift_bp, abs=LOCAL_TOL_BP)

        base_30y = _zero_rate_pct(registry, base_session_id, curve, "30Y")
        scn_30y = _zero_rate_pct(registry, scn.new_session_id, curve, "30Y")
        assert abs((scn_30y - base_30y) * 100) < UNTOUCHED_TOL_BP

    base_fwd = registry.dispatch(
        "get_forward_swap_rate", {"session_id": base_session_id, "expiry": "5Y", "tenor": "30Y"}
    )
    scn_fwd = registry.dispatch(
        "get_forward_swap_rate", {"session_id": scn.new_session_id, "expiry": "5Y", "tenor": "30Y"}
    )
    assert isinstance(base_fwd, GetForwardSwapRate.Output)
    assert isinstance(scn_fwd, GetForwardSwapRate.Output)
    assert abs((scn_fwd.forward_pct - base_fwd.forward_pct) * 100) < UNTOUCHED_TOL_BP


# --------------------------------------------------------------------- #
# parent session immutability + simultaneous addressability
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_parent_session_untouched_after_scenario_creation(registry_and_store, base_session_id):
    registry, _store = registry_and_store
    tenors = ["2Y", "10Y", "30Y"]

    before = registry.dispatch(
        "get_zero_rates", {"session_id": base_session_id, "curve": "estr", "tenors": tenors}
    )

    registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": base_session_id,
            "shifts": [{"curve": "estr", "tenor": "ALL", "shift_bp": 250.0}],
        },
    )

    after = registry.dispatch(
        "get_zero_rates", {"session_id": base_session_id, "curve": "estr", "tenors": tenors}
    )

    for b, a in zip(before.rates, after.rates):
        assert a.zero_rate_pct == pytest.approx(b.zero_rate_pct, abs=EXACT_TOL)
        assert a.df == pytest.approx(b.df, abs=EXACT_TOL)


@pytest.mark.slow
def test_parent_and_scenario_both_addressable_and_reproducible(registry_and_store, base_session_id):
    registry, _store = registry_and_store

    # Sticky-ATM cube rebuild (T5b): every grid node's forward is recomputed
    # from the scenario's re-bootstrapped curves, so a curve-only shift (no
    # vol_shift_bp) now genuinely reprices CMS-derived numbers instead of
    # being a no-op. This shift is a genuine bear steepener — 2Y down AND
    # 30Y up on both curves — so both CMS legs at expiry 5Y actually move:
    # CMS30 (a 5Yx30Y forward) sits close to the bumped 30Y pillar and rises
    # sharply; CMS2 (5Yx2Y) barely reacts to either pillar (see the locality
    # test below for why a 2Y-only bump alone is nearly invisible at this
    # expiry). The 30Y-2Y spread widens and the coupon rises accordingly.
    scn = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": base_session_id,
            "shifts": [
                {"curve": "estr", "tenor": "2Y", "shift_bp": -25.0},
                {"curve": "euribor6m", "tenor": "2Y", "shift_bp": -25.0},
                {"curve": "estr", "tenor": "30Y", "shift_bp": 25.0},
                {"curve": "euribor6m", "tenor": "30Y", "shift_bp": 25.0},
            ],
        },
    )
    assert isinstance(scn, RunCurveScenario.Output)

    def price(session_id):
        result = registry.dispatch(
            "price_steepener_coupon",
            {"session_id": session_id, "expiry": "5Y", "rho": 0.75},
        )
        assert isinstance(result, PriceSteepenerCoupon.Output)
        return result

    base_result = price(base_session_id)
    scn_result = price(scn.new_session_id)
    base_coupon = base_result.expected_coupon_pct
    scn_coupon = scn_result.expected_coupon_pct

    # direction: spread widens, coupon rises
    assert scn_result.cms30_pct - scn_result.cms2_pct > base_result.cms30_pct - base_result.cms2_pct
    assert scn_coupon > base_coupon
    # magnitude: a real signal, not the ~0.04bp interpolation artifact a
    # single-pillar bump produces (see the locality test) — the measured
    # move here is ~90bp, so 1bp is a threshold with ample headroom.
    assert (scn_coupon - base_coupon) * 100 > 1.0

    # reproducible: pricing again on each session_id gives the same number
    assert price(base_session_id).expected_coupon_pct == pytest.approx(base_coupon, abs=1e-9)
    assert price(scn.new_session_id).expected_coupon_pct == pytest.approx(scn_coupon, abs=1e-9)


@pytest.mark.slow
def test_2y_only_shift_barely_moves_a_5y_expiry_steepener_coupon(
    registry_and_store, base_session_id
):
    registry, _store = registry_and_store

    # Locality, pinned down: CMS30 and CMS2 at expiry 5Y are forward-starting
    # swaps on the [5Y, 35Y] and [5Y, 7Y] curve segments respectively — both
    # well past the [0, 2Y] region a "2Y" calibration bump actually moves.
    # Under the sticky-ATM rebuild the forward genuinely gets recomputed
    # from the re-bootstrapped curve (it is not a frozen-forward no-op
    # anymore), but the *segment* it's recomputed on is barely touched by
    # this particular pillar — so the coupon should stay close to the
    # parent's. This is correct engine behavior (transmission by forward
    # segment, not a global parallel effect) and is exactly what
    # compute_key_rate_dv01 (T6) will show numerically per-bucket — pin it
    # here so a future change can't accidentally make a local bump leak
    # into a far-dated forward.
    scn = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": base_session_id,
            "shifts": [
                {"curve": "estr", "tenor": "2Y", "shift_bp": -25.0},
                {"curve": "euribor6m", "tenor": "2Y", "shift_bp": -25.0},
            ],
        },
    )
    assert isinstance(scn, RunCurveScenario.Output)

    def price(session_id):
        result = registry.dispatch(
            "price_steepener_coupon",
            {"session_id": session_id, "expiry": "5Y", "rho": 0.75},
        )
        assert isinstance(result, PriceSteepenerCoupon.Output)
        return result.expected_coupon_pct

    base_coupon = price(base_session_id)
    scn_coupon = price(scn.new_session_id)
    assert abs((scn_coupon - base_coupon) * 100) < 0.5


# --------------------------------------------------------------------- #
# chained scenarios
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_chained_scenario_lineage_is_correct_two_levels_deep(registry_and_store, base_session_id):
    registry, _store = registry_and_store

    scn1 = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": base_session_id,
            "shifts": [{"curve": "estr", "tenor": "2Y", "shift_bp": 10.0}],
        },
    )
    assert isinstance(scn1, RunCurveScenario.Output)
    assert scn1.parent_id == base_session_id

    scn2 = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": scn1.new_session_id,
            "shifts": [{"curve": "estr", "tenor": "10Y", "shift_bp": -10.0}],
        },
    )
    assert isinstance(scn2, RunCurveScenario.Output)
    assert scn2.parent_id == scn1.new_session_id

    described = registry.dispatch("describe_session", {"session_id": scn2.new_session_id})
    assert described.parent_id == scn1.new_session_id

    described_parent = registry.dispatch("describe_session", {"session_id": scn1.new_session_id})
    assert described_parent.parent_id == base_session_id

    # both shifts are actually reflected: 2Y up 10bp (from scn1) and 10Y down 10bp
    # (from scn2) relative to base, at their respective tenors
    base_2y = _zero_rate_pct(registry, base_session_id, "estr", "2Y")
    scn2_2y = _zero_rate_pct(registry, scn2.new_session_id, "estr", "2Y")
    assert (scn2_2y - base_2y) * 100 == pytest.approx(10.0, abs=LOCAL_TOL_BP)

    base_10y = _zero_rate_pct(registry, base_session_id, "estr", "10Y")
    scn2_10y = _zero_rate_pct(registry, scn2.new_session_id, "estr", "10Y")
    assert (scn2_10y - base_10y) * 100 == pytest.approx(-10.0, abs=LOCAL_TOL_BP)


# --------------------------------------------------------------------- #
# vol_shift_bp
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_vol_shift_bp_moves_atm_vol_and_reanchors_alpha_only(registry_and_store, base_session_id):
    registry, _store = registry_and_store

    scn = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": base_session_id,
            "shifts": [{"curve": "estr", "tenor": "2Y", "shift_bp": 10.0}],
            "vol_shift_bp": 10.0,
        },
    )
    assert isinstance(scn, RunCurveScenario.Output)
    assert scn.vol_shift_bp == 10.0
    assert scn.cube_fit_error_bp is not None
    assert scn.cube_fit_error_bp < 0.01

    base_smile = registry.dispatch(
        "get_smile", {"session_id": base_session_id, "expiry": "5Y", "tenor": "10Y"}
    )
    scn_smile = registry.dispatch(
        "get_smile", {"session_id": scn.new_session_id, "expiry": "5Y", "tenor": "10Y"}
    )
    assert isinstance(base_smile, GetSmile.Output)
    assert isinstance(scn_smile, GetSmile.Output)

    assert scn_smile.atm_normal_vol_bp - base_smile.atm_normal_vol_bp == pytest.approx(
        10.0, abs=0.05
    )
    assert scn_smile.beta == pytest.approx(base_smile.beta, abs=EXACT_TOL)
    assert scn_smile.rho == pytest.approx(base_smile.rho, abs=EXACT_TOL)
    assert scn_smile.nu == pytest.approx(base_smile.nu, abs=EXACT_TOL)
    assert scn_smile.alpha != pytest.approx(base_smile.alpha, abs=1e-6)


@pytest.mark.slow
def test_without_vol_shift_bp_atm_vol_is_sticky_but_forward_moves_with_curve(
    registry_and_store, base_session_id
):
    registry, _store = registry_and_store

    scn = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": base_session_id,
            "shifts": [
                {"curve": "estr", "tenor": "2Y", "shift_bp": -25.0},
                {"curve": "euribor6m", "tenor": "2Y", "shift_bp": -25.0},
            ],
        },
    )
    assert isinstance(scn, RunCurveScenario.Output)
    assert scn.vol_shift_bp is None
    # cube_fit_error_bp is now always populated (T5b), never None
    assert scn.cube_fit_error_bp < 0.01

    base_smile = registry.dispatch(
        "get_smile", {"session_id": base_session_id, "expiry": "5Y", "tenor": "10Y"}
    )
    scn_smile = registry.dispatch(
        "get_smile", {"session_id": scn.new_session_id, "expiry": "5Y", "tenor": "10Y"}
    )

    # shape (beta, rho, nu) is carried over from the parent unchanged —
    # this tool's one remaining approximation
    assert scn_smile.beta == base_smile.beta
    assert scn_smile.rho == base_smile.rho
    assert scn_smile.nu == base_smile.nu
    # sticky ATM: with vol_shift_bp omitted, the target is exactly the
    # parent's own ATM vol, re-anchored on the new forward
    assert scn_smile.atm_normal_vol_bp == pytest.approx(base_smile.atm_normal_vol_bp, abs=1e-6)


@pytest.mark.slow
def test_parallel_all_shift_moves_cube_node_forward_by_about_the_shift(
    registry_and_store, base_session_id
):
    registry, _store = registry_and_store
    shift_bp = 50.0

    scn = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": base_session_id,
            "shifts": [
                {"curve": "estr", "tenor": "ALL", "shift_bp": shift_bp},
                {"curve": "euribor6m", "tenor": "ALL", "shift_bp": shift_bp},
            ],
        },
    )
    assert isinstance(scn, RunCurveScenario.Output)

    def node_forward_pct(session_id):
        result = registry.dispatch(
            "get_smile",
            {
                "session_id": session_id,
                "expiry": "5Y",
                "tenor": "10Y",
                "strikes_offset_bp": [0],
            },
        )
        assert isinstance(result, GetSmile.Output)
        # offset 0 => strike_pct is exactly the node's embedded forward
        return result.strikes[0].strike_pct

    base_fwd = node_forward_pct(base_session_id)
    scn_fwd = node_forward_pct(scn.new_session_id)
    # a parallel curve shift doesn't translate 1:1 into a forward-swap-rate
    # move (same rationale as PARALLEL_TOL_BP for zero rates); empirically
    # the gap is under 1bp for a 50bp parallel move, well inside this bound
    assert (scn_fwd - base_fwd) * 100 == pytest.approx(shift_bp, abs=PARALLEL_TOL_BP)


# --------------------------------------------------------------------- #
# errors
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_unknown_tenor_returns_tool_error_with_available_tenors_in_hint(
    registry_and_store, base_session_id
):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": base_session_id,
            "shifts": [{"curve": "estr", "tenor": "999Y", "shift_bp": 10.0}],
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_TENOR"
    assert "2Y" in result.hint
    assert "30Y" in result.hint


@pytest.mark.slow
def test_unknown_tenor_on_euribor6m_lists_both_depo_and_irs_tenors(
    registry_and_store, base_session_id
):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": base_session_id,
            "shifts": [{"curve": "euribor6m", "tenor": "999Y", "shift_bp": 10.0}],
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_TENOR"
    assert "6M" in result.hint  # deposit
    assert "30Y" in result.hint  # IRS


def test_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": "does-not-exist",
            "shifts": [{"curve": "estr", "tenor": "2Y", "shift_bp": 10.0}],
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


def test_shifts_list_bounds_are_validation_errors(registry_and_store):
    registry, _store = registry_and_store

    empty = registry.dispatch("run_curve_scenario", {"session_id": "does-not-matter", "shifts": []})
    assert isinstance(empty, ToolError)
    assert empty.code == "VALIDATION"

    too_many = registry.dispatch(
        "run_curve_scenario",
        {
            "session_id": "does-not-matter",
            "shifts": [{"curve": "estr", "tenor": "ALL", "shift_bp": 1.0}] * 21,
        },
    )
    assert isinstance(too_many, ToolError)
    assert too_many.code == "VALIDATION"
