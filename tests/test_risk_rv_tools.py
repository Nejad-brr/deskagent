"""Offline unit tests for Ticket T6's risk/RV tools: compute_key_rate_dv01,
compute_carry_rolldown, analyze_rv_curve.

These call eurates directly (local NumPy/SciPy bootstrap + SABR/copula
pricing) but never the Anthropic API, so they comply with CLAUDE.md rule 3.

Timing note: compute_key_rate_dv01 bumps one calibration quote at a time and
re-bootstraps the WHOLE market per bump, because that is the definition of
key-rate risk (see eurates.risk.delta's module docstring). Measured on this
machine, with pillars=['ALL'] (the full ~31-pillar ladder): the swap path
takes ~14.5s; the steepener path (bump -> re-bootstrap -> sticky-ATM cube
rebuild -> reprice the coupon, once per pillar) takes ~15.6s -- right at the
ticket's ~15s flag threshold. Both numbers are dominated by
eurates.curves.bootstrap's own cost per call (~0.4s), not by anything
specific to this tool. Ticket T6b's `pillars` input mitigates this; T6c
widened the default subset to add the belly (3Y, 7Y) --
['2Y','3Y','5Y','7Y','10Y','15Y','20Y','30Y'] -- which takes ~8.2s (swap) /
~8.5s (steepener). Each distinct (spec, pillars) combination
is therefore called exactly ONCE per module (session-scoped fixtures below),
with every assertion derived from that single cached result -- calling it
per-test would make this file take minutes.
"""

from dataclasses import replace

import pytest
from eurates.products import sample_quotes
from eurates.rv.carry import carry_rolldown

from deskagent.registry.base import ToolError
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import register_eurates_tools
from deskagent.toolpacks.eurates_pack.risk import ComputeKeyRateDV01
from deskagent.toolpacks.eurates_pack.rv import AnalyzeRvCurve, ComputeCarryRolldown
from deskagent.toolpacks.eurates_pack.user_market import add_user_market

# sum(key-rate DV01) vs parallel_dv01: bump-one-at-a-time-summed differs from
# bump-all-simultaneously by a convexity/cross-term error (same rationale as
# eurates' own tests/test_risk_rv.py::test_key_rates_sum_to_parallel, which
# uses rel=2e-2); empirically the gap measured here is under 0.1%.
KRD_SUM_TOL_REL = 0.02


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


@pytest.fixture(scope="module")
def swap_dv01(session):
    """Full ladder (pillars=['ALL']) -- preserves the original T6 acceptance criteria."""
    registry, _store, session_id = session
    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": session_id,
            "kind": "swap",
            "curve": "euribor6m",
            "maturity": "10Y",
            "pillars": ["ALL"],
        },
    )
    assert isinstance(result, ComputeKeyRateDV01.Output)
    return result


@pytest.fixture(scope="module")
def steepener_dv01(session):
    """Full ladder (pillars=['ALL']) -- preserves the original T6 acceptance criteria."""
    registry, _store, session_id = session
    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": session_id,
            "kind": "steepener",
            "expiry": "5Y",
            "rho": 0.75,
            "pillars": ["ALL"],
        },
    )
    assert isinstance(result, ComputeKeyRateDV01.Output)
    return result


@pytest.fixture(scope="module")
def swap_dv01_default(session):
    """Ticket T6b: `pillars` omitted -- the fast, coarse desk-default subset."""
    registry, _store, session_id = session
    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": session_id,
            "kind": "swap",
            "curve": "euribor6m",
            "maturity": "10Y",
        },
    )
    assert isinstance(result, ComputeKeyRateDV01.Output)
    return result


@pytest.fixture(scope="module")
def steepener_dv01_default(session):
    """Ticket T6b: `pillars` omitted -- the fast, coarse desk-default subset."""
    registry, _store, session_id = session
    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": session_id,
            "kind": "steepener",
            "expiry": "5Y",
            "rho": 0.75,
        },
    )
    assert isinstance(result, ComputeKeyRateDV01.Output)
    return result


# --------------------------------------------------------------------- #
# compute_key_rate_dv01 -- swap
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_swap_key_rate_dv01_sums_to_parallel(swap_dv01):
    total = sum(p.dv01_eur for p in swap_dv01.key_rate_dv01)
    assert total == pytest.approx(swap_dv01.parallel_dv01_eur, rel=KRD_SUM_TOL_REL)


@pytest.mark.slow
def test_swap_key_rate_dv01_sum_field_matches_manual_sum(swap_dv01):
    """Ticket T20: sum_key_rate_dv01_eur is exactly sum(p.dv01_eur for p in key_rate_dv01)
    -- tool-computed, so the model never has to add the list up itself (BLUEPRINT.md
    §6.3 D1)."""
    total = sum(p.dv01_eur for p in swap_dv01.key_rate_dv01)
    assert swap_dv01.sum_key_rate_dv01_eur == pytest.approx(total)


@pytest.mark.slow
def test_swap_key_rate_dv01_sum_field_reconciles_with_parallel_only_at_pillars_all(swap_dv01):
    """With pillars=['ALL'] (this fixture), sum_key_rate_dv01_eur covers the full ladder,
    so it lands close to parallel_dv01_eur -- same convexity/cross-term tolerance as the
    plain sum-vs-parallel check above."""
    assert swap_dv01.sum_key_rate_dv01_eur == pytest.approx(
        swap_dv01.parallel_dv01_eur, rel=KRD_SUM_TOL_REL
    )


def test_swap_key_rate_dv01_sum_field_is_not_a_full_ladder_stand_in_when_pillars_restricted(
    session,
):
    """Ticket T20 -- the scope guard the docstring warns about: restrict `pillars` to a
    tenor with (provably) ~zero risk for this instrument, and sum_key_rate_dv01_eur must
    reflect ONLY that restricted subset (~0), nowhere near parallel_dv01_eur (~8865) --
    it must never be read as a full-ladder reconciliation unless pillars=['ALL']."""
    registry, _store, session_id = session
    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": session_id,
            "kind": "swap",
            "curve": "euribor6m",
            "maturity": "10Y",
            "pillars": ["2Y"],
        },
    )
    assert isinstance(result, ComputeKeyRateDV01.Output)
    total = sum(p.dv01_eur for p in result.key_rate_dv01)
    assert result.sum_key_rate_dv01_eur == pytest.approx(total)
    assert abs(result.sum_key_rate_dv01_eur) < 1.0  # ~0: 2Y carries negligible risk here
    assert abs(result.sum_key_rate_dv01_eur - result.parallel_dv01_eur) > 1000.0


@pytest.mark.slow
def test_swap_key_rate_dv01_dominated_by_own_pillar(swap_dv01):
    dominant = max(swap_dv01.key_rate_dv01, key=lambda p: abs(p.dv01_eur))
    assert dominant.curve == "euribor6m"
    assert dominant.pillar_tenor == "10Y"
    # payer swap: PV rises when its own pillar's rate rises
    assert dominant.dv01_eur > 0


@pytest.mark.slow
def test_swap_key_rate_dv01_echoes_instrument_spec(swap_dv01):
    assert swap_dv01.instrument_spec.kind == "swap"
    assert swap_dv01.instrument_spec.curve == "euribor6m"
    assert swap_dv01.instrument_spec.maturity == "10Y"
    assert swap_dv01.instrument_spec.notional_eur == 10_000_000.0
    assert swap_dv01.pillars == ["ALL"]


# --------------------------------------------------------------------- #
# compute_key_rate_dv01 -- Ticket T6b/T6c: `pillars` (default subset, ALL, explicit)
# --------------------------------------------------------------------- #
DEFAULT_PILLAR_TENORS = ("2Y", "3Y", "5Y", "7Y", "10Y", "15Y", "20Y", "30Y")


@pytest.mark.slow
def test_swap_key_rate_dv01_default_pillars_is_the_coarse_desk_subset(swap_dv01_default):
    assert swap_dv01_default.pillars is None  # echoes the omitted input verbatim
    seen = {(p.curve, p.pillar_tenor) for p in swap_dv01_default.key_rate_dv01}
    # euribor6m swap: both curves stay in scope, each restricted to the default subset
    assert seen == {
        (curve, tenor) for curve in ("estr", "euribor6m") for tenor in DEFAULT_PILLAR_TENORS
    }


@pytest.mark.slow
def test_swap_key_rate_dv01_default_pillars_still_dominated_by_own_pillar(swap_dv01_default):
    dominant = max(swap_dv01_default.key_rate_dv01, key=lambda p: abs(p.dv01_eur))
    assert dominant.curve == "euribor6m"
    assert dominant.pillar_tenor == "10Y"
    assert dominant.dv01_eur > 0
    # parallel_dv01_eur is unaffected by pillars: same full-ladder number as pillars=['ALL']
    assert swap_dv01_default.parallel_dv01_eur == pytest.approx(8865.22, abs=0.5)


@pytest.mark.slow
def test_estr_swap_default_pillars_only_covers_the_estr_curve(session):
    # an OIS/estr swap's pricer never reads the euribor curve, so DEPO/IRS
    # bumps are provably exact zeros for it -- excluded from scope entirely,
    # not just filtered down to the default subset.
    registry, _store, session_id = session

    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": session_id,
            "kind": "swap",
            "curve": "estr",
            "maturity": "10Y",
        },
    )
    assert isinstance(result, ComputeKeyRateDV01.Output)
    assert {p.curve for p in result.key_rate_dv01} == {"estr"}
    assert {p.pillar_tenor for p in result.key_rate_dv01} == set(DEFAULT_PILLAR_TENORS)


@pytest.mark.slow
def test_steepener_key_rate_dv01_default_pillars_captures_true_dominant_pillar(
    steepener_dv01_default,
):
    # Ticket T6c: the default subset was widened (belly added: 3Y, 7Y) precisely
    # because T6b's ['ALL'] measurement showed '7Y' -- previously skipped by the
    # 5Y->10Y gap in the old default -- is the actual dominant pillar for a
    # 5Y-expiry steepener (its short CMS leg, 5Yx2Y, sits on the 5Y-7Y segment).
    # The default must now capture this natively, with no explicit pillars needed.
    seven_y = next(
        p
        for p in steepener_dv01_default.key_rate_dv01
        if p.curve == "euribor6m" and p.pillar_tenor == "7Y"
    )
    thirty_y = next(
        p
        for p in steepener_dv01_default.key_rate_dv01
        if p.curve == "euribor6m" and p.pillar_tenor == "30Y"
    )
    dominant = max(steepener_dv01_default.key_rate_dv01, key=lambda p: abs(p.dv01_eur))

    assert dominant.curve == "euribor6m"
    assert dominant.pillar_tenor == "7Y"
    assert abs(seven_y.dv01_eur) > abs(thirty_y.dv01_eur) > 0
    assert seven_y.dv01_eur < 0  # the 7Y bump raises CMS2 more than CMS30 -> coupon falls


def test_compute_key_rate_dv01_unknown_pillar_is_unknown_tenor_error(session):
    # resolved (and errors on) before any bump-and-reprice work, so this is fast
    # despite using a real session.
    registry, _store, session_id = session

    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": session_id,
            "kind": "swap",
            "curve": "estr",
            "maturity": "10Y",
            "pillars": ["17Y"],
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_TENOR"
    assert "17Y" in result.hint or "17Y" in result.message


def test_compute_key_rate_dv01_empty_pillars_is_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": "does-not-matter",
            "kind": "swap",
            "curve": "estr",
            "maturity": "10Y",
            "pillars": [],
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


# --------------------------------------------------------------------- #
# compute_key_rate_dv01 -- steepener
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_steepener_key_rate_dv01_sums_to_parallel(steepener_dv01):
    # Unlike the swap's linear PV, the coupon is a leveraged, capped/floored,
    # correlation-driven function of two CMS legs, so bump-one-at-a-time-summed
    # vs bump-all-simultaneously carries a genuinely bigger cross-term/convexity
    # gap than the swap case -- and the parallel signal itself is small here
    # (a curve-spread product is close to parallel-shift-neutral by design), so
    # an absolute tolerance in EUR must be scaled to this output's own dominant
    # pillar rather than to the (small) parallel number being checked.
    total = sum(p.dv01_eur for p in steepener_dv01.key_rate_dv01)
    overall_max = max(abs(p.dv01_eur) for p in steepener_dv01.key_rate_dv01)
    assert total == pytest.approx(steepener_dv01.parallel_dv01_eur, abs=0.02 * overall_max)


@pytest.mark.slow
def test_steepener_key_rate_dv01_sum_field_matches_manual_sum(steepener_dv01):
    """Ticket T20: sum_key_rate_dv01_eur is exactly sum(p.dv01_eur for p in key_rate_dv01)
    on the steepener path too."""
    total = sum(p.dv01_eur for p in steepener_dv01.key_rate_dv01)
    assert steepener_dv01.sum_key_rate_dv01_eur == pytest.approx(total)


def test_steepener_key_rate_dv01_sum_field_negligible_when_restricted_to_2y(session):
    """Ticket T20, steepener path: the T5b locality finding says the 2Y pillar barely
    moves this coupon at a 5Y expiry -- restrict `pillars` to just it, and
    sum_key_rate_dv01_eur must reflect only that (near-zero), not the full-ladder
    parallel_dv01_eur, confirming the field is scoped to what was actually returned."""
    registry, _store, session_id = session
    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": session_id,
            "kind": "steepener",
            "expiry": "5Y",
            "rho": 0.75,
            "pillars": ["2Y"],
        },
    )
    assert isinstance(result, ComputeKeyRateDV01.Output)
    total = sum(p.dv01_eur for p in result.key_rate_dv01)
    assert result.sum_key_rate_dv01_eur == pytest.approx(total)
    assert abs(result.sum_key_rate_dv01_eur) < 5.0  # negligible vs. the ~83 EUR parallel signal


@pytest.mark.slow
def test_steepener_key_rate_dv01_30y_pillar_is_positive(steepener_dv01):
    # sign convention: bumping the 30Y pillar +1bp widens the long end of the
    # 30Y-2Y spread the steepener is long, so the coupon rises -> dv01 > 0.
    thirty_y = next(
        p
        for p in steepener_dv01.key_rate_dv01
        if p.curve == "euribor6m" and p.pillar_tenor == "30Y"
    )
    assert thirty_y.dv01_eur > 0


@pytest.mark.slow
def test_steepener_key_rate_dv01_2y_pillar_is_negligible_vs_long_end(steepener_dv01):
    # T5b locality, quantified: at a 5Y expiry both CMS legs (5Yx30Y and
    # 5Yx2Y) are forward-starting past the [0, 2Y] segment a "2Y" quote
    # bump actually moves (see tests/test_scenario_tool.py's
    # test_2y_only_shift_barely_moves_a_5y_expiry_steepener_coupon). The
    # pillars around the expiry (5Y, 7Y) and the far end (25Y, 30Y) --
    # exactly the segments the two CMS legs' forward-start/end straddle --
    # should dominate by a wide margin over the front 2Y pillar on both
    # curves.
    by_key = {(p.curve, p.pillar_tenor): p.dv01_eur for p in steepener_dv01.key_rate_dv01}
    two_y_max = max(abs(by_key[("estr", "2Y")]), abs(by_key[("euribor6m", "2Y")]))
    overall_max = max(abs(v) for v in by_key.values())

    assert overall_max > 0
    assert two_y_max < 0.05 * overall_max


@pytest.mark.slow
def test_steepener_key_rate_dv01_echoes_instrument_spec(steepener_dv01):
    assert steepener_dv01.instrument_spec.kind == "steepener"
    assert steepener_dv01.instrument_spec.expiry == "5Y"
    assert steepener_dv01.instrument_spec.rho == 0.75
    assert steepener_dv01.instrument_spec.leverage == 4.0
    assert steepener_dv01.instrument_spec.notional_eur == 10_000_000.0
    assert steepener_dv01.pillars == ["ALL"]


@pytest.mark.slow
def test_steepener_key_rate_dv01_default_pillars_is_the_coarse_desk_subset(
    steepener_dv01_default,
):
    assert steepener_dv01_default.pillars is None
    seen = {(p.curve, p.pillar_tenor) for p in steepener_dv01_default.key_rate_dv01}
    assert seen == {
        (curve, tenor) for curve in ("estr", "euribor6m") for tenor in DEFAULT_PILLAR_TENORS
    }
    # parallel_dv01_eur is unaffected by pillars: same full-ladder number as pillars=['ALL']
    assert steepener_dv01_default.parallel_dv01_eur == pytest.approx(-48.32, abs=0.5)


@pytest.mark.slow
def test_steepener_key_rate_dv01_default_pillars_30y_still_positive(steepener_dv01_default):
    thirty_y = next(
        p
        for p in steepener_dv01_default.key_rate_dv01
        if p.curve == "euribor6m" and p.pillar_tenor == "30Y"
    )
    assert thirty_y.dv01_eur > 0


# --------------------------------------------------------------------- #
# compute_key_rate_dv01 -- errors
# --------------------------------------------------------------------- #
def test_compute_key_rate_dv01_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": "does-not-exist",
            "kind": "swap",
            "curve": "estr",
            "maturity": "10Y",
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


def test_compute_key_rate_dv01_unknown_kind_is_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "compute_key_rate_dv01",
        {"session_id": "does-not-matter", "kind": "bogus"},
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_compute_key_rate_dv01_steepener_missing_rho_is_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": "does-not-matter",
            "kind": "steepener",
            "expiry": "5Y",
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_compute_key_rate_dv01_steepener_rejects_swap_only_fields_is_validation_error(
    registry_and_store,
):
    """Ticket T10d: the flat-schema cross-field check (ADR-004), not just presence/absence."""
    registry, _store = registry_and_store

    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": "does-not-matter",
            "kind": "steepener",
            "expiry": "5Y",
            "rho": 0.75,
            "curve": "estr",
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"
    assert "curve" in result.message


@pytest.mark.slow
def test_compute_key_rate_dv01_bad_maturity_is_validation_error(session):
    registry, _store, session_id = session

    result = registry.dispatch(
        "compute_key_rate_dv01",
        {
            "session_id": session_id,
            "kind": "swap",
            "curve": "estr",
            "maturity": "bogus",
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


# --------------------------------------------------------------------- #
# compute_carry_rolldown
# --------------------------------------------------------------------- #
@pytest.mark.slow
@pytest.mark.parametrize("curve", ["estr", "euribor6m"])
def test_carry_rolldown_matches_direct_eurates_call(session, curve):
    registry, store, session_id = session

    result = registry.dispatch(
        "compute_carry_rolldown",
        {"session_id": session_id, "curve": curve, "maturity": "10Y", "horizon_months": 3},
    )
    assert isinstance(result, ComputeCarryRolldown.Output)

    handles = store.get_handles(session_id)
    curve_obj = handles.estr_curve if curve == "estr" else handles.euribor_curve
    funding_rate = curve_obj.zero_rate(0.25)
    assert result.funding_rate_pct == pytest.approx(funding_rate * 100)
    expected = carry_rolldown(curve_obj.zero_rate, 10.0, 0.25, funding_rate)

    assert result.carry_bp == pytest.approx(expected["carry_pa_bp"], abs=1e-10)
    assert result.rolldown_bp == pytest.approx(expected["rolldown_pa_bp"], abs=1e-10)
    assert result.total_bp == pytest.approx(expected["total_pa_bp"], abs=1e-10)


@pytest.mark.slow
@pytest.mark.parametrize("maturity, years, months", [("10Y", 10.0, 3), ("2Y", 2.0, 1)])
def test_carry_breakeven_wipes_out_the_position(session, maturity, years, months):
    """Reprice the aged zero-coupon bond at the break-even yield: nothing is left after funding.

    The Euribor 2Y point has negative carry plus roll, so it covers the negative sign.
    """
    registry, store, session_id = session
    args = {"session_id": session_id, "curve": "euribor6m", "maturity": maturity}
    result = registry.dispatch("compute_carry_rolldown", {**args, "horizon_months": months})

    curve, horizon = store.get_handles(session_id).euribor_curve, months / 12
    funding = curve.zero_rate(horizon)
    aged_yield = curve.zero_rate(years - horizon) + result.breakeven_yield_rise_bp / 1e4
    log_return = curve.zero_rate(years) * years - aged_yield * (years - horizon)

    assert log_return - funding * horizon == pytest.approx(0.0, abs=1e-12)
    assert result.total_over_horizon_bp == pytest.approx(result.total_bp * horizon)
    assert (result.breakeven_yield_rise_bp > 0) == (result.total_bp > 0)


@pytest.mark.slow
def test_carry_breakeven_is_forward_minus_spot_when_the_curve_prices_hikes():
    """Every ESTR quote 1% above the 1W one: funding at the 1W rate would overstate the cushion."""
    registry = ToolRegistry()
    store = register_eurates_tools(registry)
    quotes = sample_quotes()
    steep = {t: rate if t == "1W" else rate + 0.01 for t, rate in quotes.ois.items()}
    session_id = add_user_market(store, replace(quotes, ois=steep), []).session_id

    result = registry.dispatch(
        "compute_carry_rolldown",
        {"session_id": session_id, "curve": "estr", "maturity": "7Y", "horizon_months": 6},
    )

    curve = store.get_handles(session_id).estr_curve
    forward = (curve.zero_rate(7.0) * 7.0 - curve.zero_rate(0.5) * 0.5) / 6.5
    expected_bp = (forward - curve.zero_rate(6.5)) * 1e4
    assert result.breakeven_yield_rise_bp == pytest.approx(expected_bp, abs=1e-9)
    assert result.funding_rate_pct > quotes.ois["1W"] * 100 + 0.8


def test_carry_rolldown_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "compute_carry_rolldown",
        {"session_id": "does-not-exist", "curve": "estr", "maturity": "10Y"},
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


@pytest.mark.slow
def test_carry_rolldown_bad_maturity_is_validation_error(session):
    registry, _store, session_id = session

    result = registry.dispatch(
        "compute_carry_rolldown",
        {"session_id": session_id, "curve": "estr", "maturity": "bogus"},
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


@pytest.mark.slow
def test_carry_rolldown_horizon_not_less_than_maturity_is_validation_error(session):
    registry, _store, session_id = session

    result = registry.dispatch(
        "compute_carry_rolldown",
        {"session_id": session_id, "curve": "estr", "maturity": "1M", "horizon_months": 3},
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


# --------------------------------------------------------------------- #
# analyze_rv_curve -- nss_fit
# --------------------------------------------------------------------- #
# The synthetic market's curves are smooth (log-linear bootstrap on a
# handful of realistic pillars), so an NSS fit should track them closely;
# eurates' own tests/test_risk_rv.py uses the same 2bp bar for its
# "realistic curve fits within 2bp" case.
NSS_RMSE_TOL_BP = 2.0


@pytest.mark.slow
@pytest.mark.parametrize("curve", ["estr", "euribor6m"])
def test_nss_fit_residuals_are_small_on_synthetic_market(session, curve):
    registry, _store, session_id = session

    result = registry.dispatch(
        "analyze_rv_curve",
        {"session_id": session_id, "mode": "nss_fit", "curve": curve},
    )
    assert isinstance(result, AnalyzeRvCurve.Output)

    assert result.rmse_bp < NSS_RMSE_TOL_BP
    assert all(abs(p.residual_bp) < 5 * NSS_RMSE_TOL_BP for p in result.points)
    for p in result.points:
        assert p.residual_bp == pytest.approx((p.market_zero_pct - p.nss_zero_pct) * 100, abs=1e-6)


@pytest.mark.slow
def test_nss_fit_covers_every_pillar_of_the_curve(session):
    registry, store, session_id = session

    result = registry.dispatch(
        "analyze_rv_curve",
        {"session_id": session_id, "mode": "nss_fit", "curve": "estr"},
    )
    handles = store.get_handles(session_id)
    assert {p.tenor for p in result.points} == set(handles.ois_quotes)


def test_analyze_rv_curve_unknown_session_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "analyze_rv_curve",
        {"session_id": "does-not-exist", "mode": "nss_fit", "curve": "estr"},
    )

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


def test_analyze_rv_curve_malformed_params_is_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch(
        "analyze_rv_curve",
        {"session_id": "does-not-matter", "mode": "bogus"},
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_analyze_rv_curve_nss_fit_rejects_pca_only_fields_is_validation_error(
    registry_and_store,
):
    """Ticket T10d: the flat-schema cross-field check (ADR-004), not just presence/absence."""
    registry, _store = registry_and_store

    result = registry.dispatch(
        "analyze_rv_curve",
        {"session_id": "does-not-matter", "mode": "nss_fit", "curve": "estr", "body_tenor": "10Y"},
    )

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"
    assert "body_tenor" in result.message


# --------------------------------------------------------------------- #
# analyze_rv_curve -- pca_butterfly (not implemented in v1)
# --------------------------------------------------------------------- #
@pytest.mark.slow
def test_analyze_rv_curve_pca_butterfly_is_not_implemented(session):
    registry, _store, session_id = session

    result = registry.dispatch(
        "analyze_rv_curve",
        {
            "session_id": session_id,
            "mode": "pca_butterfly",
            "body_tenor": "10Y",
            "wing_tenors": ["2Y", "30Y"],
        },
    )

    assert isinstance(result, ToolError)
    assert result.code == "NOT_IMPLEMENTED"
