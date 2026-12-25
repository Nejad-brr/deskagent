"""Offline unit tests for Ticket T4's CMS tools: compute_cms_forward,
price_cms_spread_option, price_steepener_coupon, solve_implied_correlation.

These call eurates directly (local NumPy/SciPy static replication and
copula pricing) but never the Anthropic API, so they comply with
CLAUDE.md rule 3. The central acceptance criterion (BLUEPRINT.md §9,
Ticket T4) is reproducing examples/03_cms_steepener.py's numbers to 1e-8
via the tools: CMS forwards 30Y/2Y at expiry 5Y, the steepener coupon at
rho=0.75, and an implied-correlation round trip. Session creation is the
only slow part (~0.5s calibration); every CMS computation itself is a few
ms, so one module-scoped session is shared across the numeric-comparison
tests instead of rebuilding it per test.
"""

import pytest
from eurates.cms.convexity import AnnuityMapping, cms_rate
from eurates.cms.spread import (
    SmileMarginal,
    capped_floored_spread_coupon,
    spread_option_copula,
    spread_option_normal,
)
from eurates.instruments.swaption import make_swaption

from deskagent.registry.base import ToolError
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import register_eurates_tools
from deskagent.toolpacks.eurates_pack.cms import (
    ComputeCmsForward,
    PriceCmsSpreadOption,
    PriceSteepenerCoupon,
    SolveImpliedCorrelation,
)

TOL = 1e-8


@pytest.fixture(scope="module")
def registry_and_store():
    registry = ToolRegistry()
    store = register_eurates_tools(registry)
    return registry, store


@pytest.fixture(scope="module")
def session(registry_and_store):
    registry, store = registry_and_store
    created = registry.dispatch("create_market_session", {"source": "synthetic"})
    return registry, store, created.session_id


def _expected_cms30_cms2(store, session_id, expiry):
    """Recompute the 30Y/2Y CMS legs directly via eurates, for comparison."""
    market = store.get(session_id)
    handles = store.get_handles(session_id)
    swpt = make_swaption(market.valuation_date, expiry, "30Y", strike=0.0)
    expiry_years = swpt.expiry_time(handles.estr_curve)
    p30 = handles.cube.params_at(expiry_years, 30.0)
    p2 = handles.cube.params_at(expiry_years, 2.0)
    map30 = AnnuityMapping(30, 1.0)
    map2 = AnnuityMapping(2, 1.0)
    return p30, p2, cms_rate(p30, map30), cms_rate(p2, map2)


# --------------------------------------------------------------------- #
# compute_cms_forward
# --------------------------------------------------------------------- #
@pytest.mark.slow
@pytest.mark.parametrize("tenor", ["30Y", "2Y"])
def test_compute_cms_forward_matches_example_numbers(session, tenor):
    registry, store, session_id = session

    result = registry.dispatch(
        "compute_cms_forward", {"session_id": session_id, "expiry": "5Y", "tenor": tenor}
    )

    assert isinstance(result, ComputeCmsForward.Output)
    p30, p2, cms30, cms2 = _expected_cms30_cms2(store, session_id, "5Y")
    params, expected_cms = (p30, cms30) if tenor == "30Y" else (p2, cms2)

    assert result.swap_forward_pct / 100 == pytest.approx(params.forward, abs=TOL)
    assert result.cms_rate_pct / 100 == pytest.approx(expected_cms, abs=TOL)
    assert result.ca_replication_bp / 1e4 == pytest.approx(expected_cms - params.forward, abs=TOL)


def test_compute_cms_forward_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "compute_cms_forward", {"session_id": "does-not-exist", "expiry": "5Y", "tenor": "30Y"}
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


@pytest.mark.slow
def test_compute_cms_forward_non_whole_year_tenor_is_validation_error(session):
    registry, _store, session_id = session

    result = registry.dispatch(
        "compute_cms_forward", {"session_id": session_id, "expiry": "5Y", "tenor": "18M"}
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


@pytest.mark.slow
def test_compute_cms_forward_bad_tenor_is_validation_error(session):
    registry, _store, session_id = session

    result = registry.dispatch(
        "compute_cms_forward", {"session_id": session_id, "expiry": "5Y", "tenor": "bogus"}
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


# --------------------------------------------------------------------- #
# price_cms_spread_option
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_price_cms_spread_option_copula_matches_direct_eurates_call(session):
    registry, store, session_id = session

    result = registry.dispatch(
        "price_cms_spread_option",
        {
            "session_id": session_id,
            "expiry": "5Y",
            "strike_pct": 0.0,
            "rho": 0.75,
            "method": "copula",
        },
    )

    assert isinstance(result, PriceCmsSpreadOption.Output)
    p30, p2, cms30, cms2 = _expected_cms30_cms2(store, session_id, "5Y")
    m30 = SmileMarginal(p30, AnnuityMapping(30, 1.0))
    m2 = SmileMarginal(p2, AnnuityMapping(2, 1.0))
    expected_premium = spread_option_copula(m30, m2, 0.75, strike=0.0)

    assert result.premium_bp / 1e4 == pytest.approx(expected_premium, abs=TOL)
    assert result.cms30_pct / 100 == pytest.approx(cms30, abs=TOL)
    assert result.cms2_pct / 100 == pytest.approx(cms2, abs=TOL)


@pytest.mark.slow
def test_price_cms_spread_option_both_methods_and_their_gap(session):
    registry, _store, session_id = session

    def price(method):
        args = {"session_id": session_id, "expiry": "5Y", "strike_pct": 0.25, "rho": 0.7}
        return registry.dispatch("price_cms_spread_option", {**args, "method": method})

    both, copula, normal = price("both"), price("copula"), price("normal")

    assert both.premium_bp == pytest.approx(copula.premium_bp, abs=1e-9)
    assert both.normal_premium_bp == pytest.approx(normal.premium_bp, abs=1e-9)
    assert both.copula_minus_normal_bp == pytest.approx(copula.premium_bp - normal.premium_bp)
    assert both.copula_minus_normal_bp > 1.0
    for single in (copula, normal):
        assert single.normal_premium_bp is None
        assert single.copula_minus_normal_bp is None


@pytest.mark.slow
def test_price_cms_spread_option_normal_method_matches_direct_eurates_call(session):
    registry, store, session_id = session

    result = registry.dispatch(
        "price_cms_spread_option",
        {
            "session_id": session_id,
            "expiry": "5Y",
            "strike_pct": 0.0,
            "rho": 0.5,
            "method": "normal",
        },
    )

    assert isinstance(result, PriceCmsSpreadOption.Output)
    p30, p2, cms30, cms2 = _expected_cms30_cms2(store, session_id, "5Y")
    sigma30, sigma2 = p30.vol(p30.forward), p2.vol(p2.forward)
    expected_premium = spread_option_normal(cms30, cms2, sigma30, sigma2, 0.5, 0.0, p30.expiry)

    assert result.premium_bp / 1e4 == pytest.approx(expected_premium, abs=TOL)


def test_price_cms_spread_option_rho_out_of_range_is_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "price_cms_spread_option",
        {
            "session_id": "does-not-matter",
            "expiry": "5Y",
            "strike_pct": 0.0,
            "rho": 1.5,
            "method": "copula",
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_price_cms_spread_option_invalid_method_is_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "price_cms_spread_option",
        {
            "session_id": "does-not-matter",
            "expiry": "5Y",
            "strike_pct": 0.0,
            "rho": 0.5,
            "method": "bogus",
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_price_cms_spread_option_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "price_cms_spread_option",
        {
            "session_id": "does-not-exist",
            "expiry": "5Y",
            "strike_pct": 0.0,
            "rho": 0.5,
            "method": "copula",
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


# --------------------------------------------------------------------- #
# price_steepener_coupon
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_price_steepener_coupon_matches_example_at_rho_075(session):
    registry, store, session_id = session

    result = registry.dispatch(
        "price_steepener_coupon", {"session_id": session_id, "expiry": "5Y", "rho": 0.75}
    )

    assert isinstance(result, PriceSteepenerCoupon.Output)
    p30, p2, cms30, cms2 = _expected_cms30_cms2(store, session_id, "5Y")
    m30 = SmileMarginal(p30, AnnuityMapping(30, 1.0))
    m2 = SmileMarginal(p2, AnnuityMapping(2, 1.0))
    expected_coupon = capped_floored_spread_coupon(
        m30, m2, rho=0.75, leverage=4.0, floor=0.0, cap=0.06
    )

    assert result.expected_coupon_pct / 100 == pytest.approx(expected_coupon, abs=TOL)
    assert result.cms30_pct / 100 == pytest.approx(cms30, abs=TOL)
    assert result.cms2_pct / 100 == pytest.approx(cms2, abs=TOL)


def test_price_steepener_coupon_rho_out_of_range_is_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "price_steepener_coupon",
        {"session_id": "does-not-matter", "expiry": "5Y", "rho": -1.5},
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_price_steepener_coupon_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "price_steepener_coupon", {"session_id": "does-not-exist", "expiry": "5Y", "rho": 0.5}
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


# --------------------------------------------------------------------- #
# solve_implied_correlation
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_solve_implied_correlation_roundtrip_recovers_original_rho(session):
    registry, _store, session_id = session
    rho_original = 0.75

    priced = registry.dispatch(
        "price_cms_spread_option",
        {
            "session_id": session_id,
            "expiry": "5Y",
            "strike_pct": 0.0,
            "rho": rho_original,
            "method": "copula",
        },
    )
    assert isinstance(priced, PriceCmsSpreadOption.Output)

    solved = registry.dispatch(
        "solve_implied_correlation",
        {
            "session_id": session_id,
            "market_premium_bp": priced.premium_bp,
            "strike_pct": 0.0,
            "expiry": "5Y",
        },
    )

    assert isinstance(solved, SolveImpliedCorrelation.Output)
    assert solved.rho_implied == pytest.approx(rho_original, abs=1e-6)


@pytest.mark.slow
def test_solve_implied_correlation_unattainable_premium_returns_no_solution(session):
    registry, _store, session_id = session

    # A spread caplet premium is E[(CMS30-CMS2-K)^+] >= 0 always; a negative
    # target premium is unattainable at any rho in [-0.999, 0.999], so brentq
    # can't bracket a root.
    result = registry.dispatch(
        "solve_implied_correlation",
        {
            "session_id": session_id,
            "market_premium_bp": -10.0,
            "strike_pct": 0.0,
            "expiry": "5Y",
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "NO_SOLUTION"


def test_solve_implied_correlation_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "solve_implied_correlation",
        {
            "session_id": "does-not-exist",
            "market_premium_bp": 60.0,
            "strike_pct": 0.0,
            "expiry": "5Y",
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


@pytest.mark.slow
def test_solve_implied_correlation_bad_expiry_is_validation_error(session):
    registry, _store, session_id = session

    result = registry.dispatch(
        "solve_implied_correlation",
        {
            "session_id": session_id,
            "market_premium_bp": 60.0,
            "strike_pct": 0.0,
            "expiry": "bogus",
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


# ---------------------------------------------------------------------------
# refusing to quote rather than returning a wrong number (eurates 0.2.0)
# ---------------------------------------------------------------------------


def _steepener_args(session_id, **overrides):
    return {
        "session_id": session_id,
        "expiry": "5Y",
        "leverage": 4.0,
        "floor_pct": 0.0,
        "cap_pct": 6.0,
        "rho": 0.75,
    } | overrides


def test_reference_steepener_price_is_pinned(session):
    """2.446% under eurates 0.1.0, whose copula marginals contradicted its CMS caplets."""
    registry, _store, session_id = session
    result = registry.dispatch("price_steepener_coupon", _steepener_args(session_id))
    assert result.expected_coupon_pct == pytest.approx(2.270, abs=0.002)


@pytest.mark.parametrize("expiry", ["0Y", "1M", "15Y", "60Y"])
def test_steepener_outside_the_calibrated_cube_is_refused(session, expiry):
    registry, _store, session_id = session
    result = registry.dispatch("price_steepener_coupon", _steepener_args(session_id, expiry=expiry))
    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"
    assert "never extrapolated" in result.hint


@pytest.mark.parametrize(
    "terms", [{"leverage": 0.0}, {"leverage": -2.0}, {"floor_pct": 6.0, "cap_pct": 0.0}]
)
def test_meaningless_steepener_terms_are_refused(session, terms):
    registry, _store, session_id = session
    result = registry.dispatch("price_steepener_coupon", _steepener_args(session_id, **terms))
    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"
    assert "leverage must be > 0" in result.hint


def test_cms_forward_off_node_uses_the_curve_forward(session):
    registry, _store, session_id = session
    args = {"session_id": session_id, "expiry": "3Y", "tenor": "15Y"}
    cms = registry.dispatch("compute_cms_forward", args | {"payment_delay_years": 1.0})
    fwd = registry.dispatch("get_forward_swap_rate", args)
    assert cms.swap_forward_pct == pytest.approx(fwd.forward_pct, abs=1e-9)


def test_cms_forward_outside_the_cube_is_refused(session):
    registry, _store, session_id = session
    result = registry.dispatch(
        "compute_cms_forward",
        {"session_id": session_id, "expiry": "5Y", "tenor": "60Y", "payment_delay_years": 1.0},
    )
    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"
