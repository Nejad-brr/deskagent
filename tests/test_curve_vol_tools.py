"""Offline unit tests for Ticket T3's curve/vol tools: get_zero_rates,
get_forward_swap_rate, get_smile.

These call eurates directly (local NumPy/SciPy bootstrap + SABR
calibration) but never the Anthropic API, so they comply with
CLAUDE.md rule 3.
"""

import pytest
from eurates.conventions.schedule import add_tenor
from eurates.instruments.swaption import annuity as swaption_annuity
from eurates.instruments.swaption import forward_swap_rate as swaption_forward_swap_rate
from eurates.instruments.swaption import make_swaption

from deskagent.registry.base import ToolError
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import register_eurates_tools
from deskagent.toolpacks.eurates_pack.curves import (
    GetCurveSpreads,
    GetForwardSwapRate,
    GetZeroRates,
)
from deskagent.toolpacks.eurates_pack.vol import GetSmile, _tenor_to_years

TOL = 1e-10


@pytest.fixture
def registry_and_store():
    registry = ToolRegistry()
    store = register_eurates_tools(registry)
    return registry, store


@pytest.fixture
def session(registry_and_store):
    registry, store = registry_and_store
    created = registry.dispatch("create_market_session", {"source": "synthetic"})
    return registry, store, created.session_id


# --------------------------------------------------------------------- #
# get_zero_rates
# --------------------------------------------------------------------- #
@pytest.mark.slow
@pytest.mark.parametrize("curve_name", ["estr", "euribor6m"])
def test_get_zero_rates_matches_direct_eurates_calls(session, curve_name):
    registry, store, session_id = session
    tenors = ["2Y", "5Y", "10Y", "30Y"]

    result = registry.dispatch(
        "get_zero_rates", {"session_id": session_id, "curve": curve_name, "tenors": tenors}
    )

    assert isinstance(result, GetZeroRates.Output)
    market = store.get(session_id)
    handles = store.get_handles(session_id)
    curve = handles.estr_curve if curve_name == "estr" else handles.euribor_curve

    assert [p.tenor for p in result.rates] == tenors
    for point, tenor in zip(result.rates, tenors):
        d = add_tenor(market.valuation_date, tenor)
        assert point.df == pytest.approx(curve.df(d), abs=TOL)
        assert point.zero_rate_pct / 100 == pytest.approx(curve.zero_rate(d), abs=TOL)


def test_get_zero_rates_more_than_12_tenors_is_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "get_zero_rates",
        {
            "session_id": "does-not-matter",
            "curve": "estr",
            "tenors": [f"{i}Y" for i in range(1, 14)],
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_get_zero_rates_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "get_zero_rates", {"session_id": "does-not-exist", "curve": "estr", "tenors": ["2Y"]}
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


@pytest.mark.slow
def test_get_zero_rates_bad_tenor_is_validation_error(session):
    registry, _store, session_id = session

    result = registry.dispatch(
        "get_zero_rates", {"session_id": session_id, "curve": "estr", "tenors": ["notatenor"]}
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


# --------------------------------------------------------------------- #
# get_curve_spreads (Ticket T10b)
# --------------------------------------------------------------------- #
@pytest.mark.slow
@pytest.mark.parametrize("curve_name", ["estr", "euribor6m"])
def test_get_curve_spreads_matches_get_zero_rates_subtraction(session, curve_name):
    registry, _store, session_id = session
    segments = [("2Y", "5Y"), ("5Y", "10Y"), ("10Y", "30Y"), ("2Y", "30Y")]

    result = registry.dispatch(
        "get_curve_spreads",
        {"session_id": session_id, "curve": curve_name, "segments": segments},
    )
    assert isinstance(result, GetCurveSpreads.Output)

    tenors = sorted({t for pair in segments for t in pair}, key=_tenor_to_years)
    zero_rates = registry.dispatch(
        "get_zero_rates", {"session_id": session_id, "curve": curve_name, "tenors": tenors}
    )
    assert isinstance(zero_rates, GetZeroRates.Output)
    pct_by_tenor = {p.tenor: p.zero_rate_pct for p in zero_rates.rates}

    assert [(s.from_tenor, s.to_tenor) for s in result.spreads] == segments
    for point, (from_tenor, to_tenor) in zip(result.spreads, segments):
        expected_bp = (pct_by_tenor[to_tenor] - pct_by_tenor[from_tenor]) * 100
        assert point.spread_bp == pytest.approx(expected_bp, abs=TOL)


def test_get_curve_spreads_more_than_8_segments_is_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "get_curve_spreads",
        {
            "session_id": "does-not-matter",
            "curve": "estr",
            "segments": [("2Y", "5Y")] * 9,
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_get_curve_spreads_empty_segments_is_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "get_curve_spreads",
        {"session_id": "does-not-matter", "curve": "estr", "segments": []},
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


@pytest.mark.slow
def test_get_curve_spreads_bad_tenor_is_validation_error(session):
    registry, _store, session_id = session

    result = registry.dispatch(
        "get_curve_spreads",
        {"session_id": session_id, "curve": "estr", "segments": [("2Y", "notatenor")]},
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_get_curve_spreads_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "get_curve_spreads",
        {"session_id": "does-not-exist", "curve": "estr", "segments": [("2Y", "5Y")]},
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


# --------------------------------------------------------------------- #
# get_forward_swap_rate
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_get_forward_swap_rate_matches_direct_eurates_call(session):
    registry, store, session_id = session

    result = registry.dispatch(
        "get_forward_swap_rate", {"session_id": session_id, "expiry": "5Y", "tenor": "30Y"}
    )

    assert isinstance(result, GetForwardSwapRate.Output)
    market = store.get(session_id)
    handles = store.get_handles(session_id)
    swpt = make_swaption(market.valuation_date, "5Y", "30Y", strike=0.0)
    expected_forward = swaption_forward_swap_rate(
        swpt.fixed_schedule, swpt.float_schedule, handles.euribor_curve, handles.estr_curve
    )
    expected_annuity = swaption_annuity(swpt.fixed_schedule, handles.estr_curve)

    assert result.forward_pct / 100 == pytest.approx(expected_forward, abs=TOL)
    assert result.annuity == pytest.approx(expected_annuity, abs=TOL)
    assert result.session_id == session_id
    assert result.expiry == "5Y"
    assert result.tenor == "30Y"


def test_get_forward_swap_rate_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "get_forward_swap_rate", {"session_id": "does-not-exist", "expiry": "5Y", "tenor": "30Y"}
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


@pytest.mark.slow
def test_get_forward_swap_rate_bad_tenor_is_validation_error(session):
    registry, _store, session_id = session

    result = registry.dispatch(
        "get_forward_swap_rate", {"session_id": session_id, "expiry": "bogus", "tenor": "30Y"}
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


# --------------------------------------------------------------------- #
# get_smile
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_get_smile_params_match_params_at_exact_node(session):
    registry, store, session_id = session

    result = registry.dispatch(
        "get_smile", {"session_id": session_id, "expiry": "5Y", "tenor": "30Y"}
    )

    assert isinstance(result, GetSmile.Output)
    handles = store.get_handles(session_id)
    market = store.get(session_id)
    swpt = make_swaption(market.valuation_date, "5Y", "30Y", strike=0.0)
    expiry_years = swpt.expiry_time(handles.estr_curve)
    tenor_years = _tenor_to_years("30Y")
    expected = handles.cube.params_at(expiry_years, tenor_years)

    assert result.alpha == pytest.approx(expected.alpha, abs=TOL)
    assert result.beta == pytest.approx(expected.beta, abs=TOL)
    assert result.rho == pytest.approx(expected.rho, abs=TOL)
    assert result.nu == pytest.approx(expected.nu, abs=TOL)
    assert result.shift == pytest.approx(expected.shift, abs=TOL)
    assert result.atm_normal_vol_bp / 1e4 == pytest.approx(
        handles.cube.atm_vol(expiry_years, tenor_years), abs=TOL
    )
    assert result.strikes == []
    # "5Y" expiry and "30Y" tenor are both exact grid nodes.
    assert result.interpolated is False


@pytest.mark.slow
def test_get_smile_interpolated_flag_true_off_grid(session):
    registry, _store, session_id = session

    # "3Y" is not in SAMPLE_EXPIRY_TENORS -> falls strictly between grid nodes.
    result = registry.dispatch(
        "get_smile", {"session_id": session_id, "expiry": "3Y", "tenor": "30Y"}
    )

    assert isinstance(result, GetSmile.Output)
    assert result.interpolated is True


@pytest.mark.slow
def test_get_smile_vols_match_cube_vol_with_strike_offsets(session):
    registry, store, session_id = session
    offsets = [-100, -50, 0, 50, 100]

    result = registry.dispatch(
        "get_smile",
        {
            "session_id": session_id,
            "expiry": "5Y",
            "tenor": "30Y",
            "strikes_offset_bp": offsets,
        },
    )

    assert isinstance(result, GetSmile.Output)
    handles = store.get_handles(session_id)
    market = store.get(session_id)
    swpt = make_swaption(market.valuation_date, "5Y", "30Y", strike=0.0)
    expiry_years = swpt.expiry_time(handles.estr_curve)
    tenor_years = _tenor_to_years("30Y")
    params = handles.cube.params_at(expiry_years, tenor_years)

    assert [s.strike_offset_bp for s in result.strikes] == offsets
    for point, offset_bp in zip(result.strikes, offsets):
        strike = params.forward + offset_bp / 1e4
        expected_vol = handles.cube.vol(expiry_years, tenor_years, strike)
        assert point.strike_pct / 100 == pytest.approx(strike, abs=TOL)
        assert point.normal_vol_bp / 1e4 == pytest.approx(expected_vol, abs=TOL)


def test_get_smile_more_than_10_strike_offsets_is_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "get_smile",
        {
            "session_id": "does-not-matter",
            "expiry": "5Y",
            "tenor": "30Y",
            "strikes_offset_bp": list(range(11)),
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_get_smile_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "get_smile", {"session_id": "does-not-exist", "expiry": "5Y", "tenor": "30Y"}
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


@pytest.mark.slow
def test_get_smile_bad_expiry_is_validation_error(session):
    registry, _store, session_id = session

    result = registry.dispatch(
        "get_smile", {"session_id": session_id, "expiry": "bogus", "tenor": "30Y"}
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


@pytest.mark.parametrize(
    "overrides", [{"expiry": "20Y"}, {"tenor": "40Y"}, {"strikes_offset_bp": [-600.0]}]
)
def test_get_smile_refuses_points_without_a_smile(session, overrides):
    registry, _store, session_id = session
    args = {"session_id": session_id, "expiry": "5Y", "tenor": "30Y"} | overrides
    result = registry.dispatch("get_smile", args)
    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"
