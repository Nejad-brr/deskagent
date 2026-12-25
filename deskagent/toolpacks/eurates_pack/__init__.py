"""The eurates toolpack: the only place in deskagent allowed to import eurates."""

from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack.cms import (
    ComputeCmsForward,
    PriceCmsSpreadOption,
    PriceSteepenerCoupon,
    SolveImpliedCorrelation,
)
from deskagent.toolpacks.eurates_pack.curves import (
    CreateMarketSession,
    DescribeSession,
    GetCurveSpreads,
    GetForwardSwapRate,
    GetZeroRates,
)
from deskagent.toolpacks.eurates_pack.risk import ComputeKeyRateDV01
from deskagent.toolpacks.eurates_pack.rv import AnalyzeRvCurve, ComputeCarryRolldown
from deskagent.toolpacks.eurates_pack.scenario import RunCurveScenario
from deskagent.toolpacks.eurates_pack.session import SessionStore
from deskagent.toolpacks.eurates_pack.trade_risk import ComputeTradeRisk, RunTradeScenario
from deskagent.toolpacks.eurates_pack.trades import PriceTrade
from deskagent.toolpacks.eurates_pack.vol import GetSmile


def register_eurates_tools(
    registry: ToolRegistry, store: SessionStore | None = None
) -> SessionStore:
    """Register every implemented eurates_pack tool onto `registry`.

    Ticket T2 wired create_market_session and describe_session; Ticket T3
    added get_zero_rates, get_forward_swap_rate, and get_smile; Ticket T4
    added the CMS tools (compute_cms_forward, price_cms_spread_option,
    price_steepener_coupon, solve_implied_correlation); Ticket T5 added the
    scenario engine (run_curve_scenario); Ticket T6 adds the risk/RV tools
    (compute_key_rate_dv01, compute_carry_rolldown, analyze_rv_curve) --
    every tool of the v1 registry now exists. Ticket T10b adds a 14th tool,
    get_curve_spreads, so curve-segment spread questions (2s5s, 5s10s, 2s30s)
    have a tool result to cite instead of a mental subtraction of two
    get_zero_rates outputs. The whole-trade tools (price_trade,
    compute_trade_risk, run_trade_scenario, ADR-008) work on complete trades
    rather than single coupons. All tools share one SessionStore — pass one in
    explicitly (e.g. in tests, to assert on its build_count) or let this
    create a fresh one.
    """
    store = store if store is not None else SessionStore()
    registry.register(CreateMarketSession(store))
    registry.register(DescribeSession(store))
    registry.register(GetZeroRates(store))
    registry.register(GetCurveSpreads(store))
    registry.register(GetForwardSwapRate(store))
    registry.register(GetSmile(store))
    registry.register(ComputeCmsForward(store))
    registry.register(PriceCmsSpreadOption(store))
    registry.register(PriceSteepenerCoupon(store))
    registry.register(SolveImpliedCorrelation(store))
    registry.register(RunCurveScenario(store))
    registry.register(ComputeKeyRateDV01(store))
    registry.register(ComputeCarryRolldown(store))
    registry.register(AnalyzeRvCurve(store))
    registry.register(PriceTrade(store))
    registry.register(ComputeTradeRisk(store))
    registry.register(RunTradeScenario(store))
    return store
