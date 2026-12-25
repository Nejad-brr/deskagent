"""price_trade: whole trades (every coupon, both legs) in EUR, on a MarketSession."""

import time
from datetime import date
from typing import Literal

from eurates.products import (
    CmsSwap,
    Market,
    Steepener,
    SwaptionTrade,
    SwapTrade,
    make_cms_swap,
    make_steepener,
    make_swap_trade,
    make_swaption_trade,
)
from eurates.products.risk import Product
from pydantic import BaseModel, ConfigDict, Field, model_validator

from deskagent.registry.base import Tool, ToolError
from deskagent.toolpacks.eurates_pack.public import (
    INDICATIVE_CURVES_WARNING,
    SYNTHETIC_VOLS_WARNING,
)
from deskagent.toolpacks.eurates_pack.session import (
    MAX_DATA_WARNINGS,
    MarketSession,
    SessionStore,
    ToolMeta,
)

MAX_COUPONS = 10

_REQUIRED: dict[str, tuple[str, ...]] = {
    "swap": (),
    "swaption": ("expiry",),
    "cms_swap": ("cms_tenor",),
    "steepener": ("leverage", "floor_pct", "cap_pct", "rho"),
}
_STRUCTURED = ("funding_spread_bp", "coupon_frequency_months", "forward_start", "include_coupons")
_OPTIONAL: dict[str, tuple[str, ...]] = {
    "swap": ("fixed_rate_pct", "forward_start"),
    "swaption": ("fixed_rate_pct", "strike_offset_bp", "sold"),
    "cms_swap": _STRUCTURED,
    "steepener": ("long_tenor", "short_tenor", *_STRUCTURED),
}


def unknown_session(store: SessionStore, session_id: str) -> ToolError:
    """The UNKNOWN_SESSION error shared by the whole-trade tools."""
    known = ", ".join(store.session_ids()) or "<no sessions created yet>"
    return ToolError(
        code="UNKNOWN_SESSION",
        message=f"no session with id {session_id!r}",
        hint=f"existing sessions: {known}. Call create_market_session first.",
    )


class PriceTrade(Tool):
    """Price a WHOLE trade in EUR: swap, swaption, CMS swap, or CMS steepener.

    A trade is every coupon of the structure plus its other leg, as booked on
    a desk: a "5Y CMS steepener" here is a 5-year swap paying a yearly
    min(max(leverage x (CMS30 - CMS2), floor), cap) coupon against Euribor 6M
    plus a spread. price_steepener_coupon and compute_cms_forward, by
    contrast, look at ONE coupon fixing at a given expiry.

    The input is FLAT (ADR-004): `product` plus only that product's fields.
    - swap: maturity; optional fixed_rate_pct (omit for at-market).
    - swaption: expiry, maturity (length of the UNDERLYING swap); strike by
      fixed_rate_pct OR strike_offset_bp from the forward (omit both for ATM).
    - cms_swap: maturity (of the trade), cms_tenor (the rate it pays).
    - steepener: maturity (of the trade), leverage, floor_pct, cap_pct, rho.

    `direction` is about the leg that defines the product: pay/receive the
    fixed rate (swap, swaption) or the structured CMS coupon (cms_swap,
    steepener). pv_eur is signed for that side.

    When to use: any request for the value, PV, price, fair rate or fair
    spread of a trade. Reprice under another session by calling again with
    that session_id.
    When NOT to use: for one coupon's expected level or decomposition (use
    price_steepener_coupon), for an ESTR swap, or for callable, already
    running or amortising trades, which are not supported.

    Example:
        run(Input(session_id="base-a1b2c3d4", product="steepener", maturity="10Y",
                  direction="receive", leverage=4, floor_pct=0, cap_pct=6, rho=0.75))
        # -> Output(trade_id="trd-1a2b3c4d", pv_eur=-217094.5, pv_bp=-217.1,
        #           fair_funding_spread_bp=..., warnings=[...], ...)
    """

    name = "price_trade"
    description = (
        "Price a WHOLE trade in EUR (all coupons, both legs) and get a trade_id for "
        "compute_trade_risk and run_trade_scenario. FLAT input: product plus only its fields. "
        "swap: maturity, optional fixed_rate_pct (omit = at-market). swaption: expiry, maturity "
        "= UNDERLYING swap length, strike as fixed_rate_pct or strike_offset_bp from the forward "
        "(+50 = 50bp above; omit both = ATM), sold=true if written. cms_swap: maturity, "
        "cms_tenor. steepener: maturity = length of the trade, leverage, floor_pct, cap_pct, rho "
        "(all required; long/short tenors default 30Y/2Y). direction = pay or receive the fixed "
        "rate (swap, swaption) or the CMS coupon (cms_swap, steepener); the other leg is Euribor "
        "6M + funding_spread_bp. The trade starts on start_date (spot: two business days after the "
        "valuation date, unless forward_start is set), NOT on the valuation date. "
        "Returns signed pv_eur, pv_bp (of notional), the break-even "
        "rate or spread, and warnings to report as caveats. fair_funding_spread_bp is the "
        "spread on the EURIBOR leg that makes pv_eur zero: -6 means the CMS side is worth "
        "Euribor - 6bp, so whoever RECEIVES the CMS coupon should pay 6bp LESS than Euribor "
        "flat (they are compensated, they do not give up 6bp); +6 means they should pay 6bp "
        "more. Use this for the price/PV/value of a trade; for ONE coupon fixing at a given "
        "expiry use price_steepener_coupon. Not supported: ESTR swaps, callable, running or "
        "amortising trades. Errors: UNKNOWN_SESSION, "
        "VALIDATION, UNPRICEABLE."
    )

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        product: Literal["swap", "swaption", "cms_swap", "steepener"]
        maturity: str
        direction: Literal["pay", "receive"]
        notional_eur: float = Field(default=10_000_000.0, gt=0, le=1e11)
        fixed_rate_pct: float | None = Field(default=None, ge=-5, le=25)
        strike_offset_bp: float | None = Field(default=None, ge=-1000, le=1000)
        expiry: str | None = None
        sold: bool | None = None
        cms_tenor: str | None = None
        long_tenor: str | None = None
        short_tenor: str | None = None
        leverage: float | None = Field(default=None, gt=0, le=100)
        floor_pct: float | None = Field(default=None, ge=-10, le=50)
        cap_pct: float | None = Field(default=None, ge=-10, le=50)
        rho: float | None = Field(default=None, ge=-1.0, le=1.0)
        funding_spread_bp: float | None = Field(default=None, ge=-2000, le=2000)
        coupon_frequency_months: Literal[3, 6, 12] | None = None
        forward_start: str | None = None
        include_coupons: bool | None = None

        @model_validator(mode="after")
        def _validate_product_fields(self) -> "PriceTrade.Input":
            """Name the fields missing from, or foreign to, `product` (ADR-004)."""
            required, optional = _REQUIRED[self.product], _OPTIONAL[self.product]
            missing = [f for f in required if getattr(self, f) is None]
            if missing:
                raise ValueError(
                    f"product={self.product!r} requires {missing}: take them from the user, or "
                    "use the desk defaults and list them in assumptions"
                )
            variants = {f for fields in (*_REQUIRED.values(), *_OPTIONAL.values()) for f in fields}
            foreign = sorted(
                f for f in variants - set(required) - set(optional) if getattr(self, f) is not None
            )
            if foreign:
                raise ValueError(f"product={self.product!r} does not accept {foreign}; omit them")
            if self.fixed_rate_pct is not None and self.strike_offset_bp is not None:
                raise ValueError("set fixed_rate_pct or strike_offset_bp, not both")
            return self

    class CouponRow(BaseModel):
        """One structured coupon; `pv_eur` is the received leg, before direction."""

        model_config = ConfigDict(extra="forbid")

        fixing_date: date
        cms_rates_pct: list[float]
        expected_coupon_pct: float
        pv_eur: float

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")

        session_id: str
        trade_id: str
        product: str
        start_date: date
        end_date: date
        notional_eur: float
        pv_eur: float
        pv_bp: float
        fixed_rate_pct: float | None = None  # swap rate or strike actually used
        market_rate_pct: float | None = None  # par swap rate, or the swaption's forward
        normal_vol_bp: float | None = None  # at the strike
        fair_funding_spread_bp: float | None = None  # Euribor spread that makes pv_eur zero
        note_price_pct: float | None = None  # coupons + redemption, no credit risk
        coupons: list["PriceTrade.CouponRow"] = Field(default_factory=list, max_length=MAX_COUPONS)
        coupons_omitted: int = 0
        warnings: list[str] = Field(max_length=MAX_DATA_WARNINGS)
        meta: ToolMeta

    def __init__(self, store: SessionStore):
        self._store = store

    def run(self, input: "PriceTrade.Input"):
        start = time.perf_counter()
        session = self._store.get(input.session_id)
        if session is None:
            return unknown_session(self._store, input.session_id)
        handles = self._store.get_handles(input.session_id)
        market = Market(handles.estr_curve, handles.euribor_curve, handles.cube)

        try:
            trade = _build(input, session.valuation_date, market)
            pv_eur = float(trade.pv_eur(market))
            details = _details(trade, market, bool(input.include_coupons))
        except ValueError as exc:
            return ToolError(
                code="UNPRICEABLE",
                message=str(exc),
                hint="fix the term the message names (tenors look like '10Y', valuation dates "
                "are business days, coupons must fix within the vol grid's last expiry), or "
                "report that this trade is outside what the engine prices",
            )

        return PriceTrade.Output(
            session_id=input.session_id,
            trade_id=self._store.add_trade(trade),
            product=input.product,
            notional_eur=input.notional_eur,
            pv_eur=pv_eur,
            pv_bp=pv_eur / input.notional_eur * 1e4,
            warnings=_warnings(trade, market, session),
            meta=ToolMeta(compute_ms=(time.perf_counter() - start) * 1000),
            **details,
        )


def _build(terms: "PriceTrade.Input", day: date, market: Market) -> Product:
    """The eurates trade for these terms, at-market if no rate is given."""
    paying = terms.direction == "pay"
    if terms.product == "swap":

        def swap(rate: float) -> SwapTrade:
            return make_swap_trade(
                day, terms.maturity, rate, terms.notional_eur, paying, terms.forward_start
            )

        if terms.fixed_rate_pct is None:
            return swap(swap(0.0).fair_rate(market))
        return swap(terms.fixed_rate_pct / 100)

    if terms.product == "swaption":

        def swaption(strike: float) -> SwaptionTrade:
            return make_swaption_trade(
                day,
                terms.expiry,
                terms.maturity,
                strike,
                terms.notional_eur,
                payer=paying,
                bought=not terms.sold,
            )

        if terms.fixed_rate_pct is None:
            forward = swaption(0.0).fair_rate(market)
            return swaption(forward + (terms.strike_offset_bp or 0.0) / 1e4)
        return swaption(terms.fixed_rate_pct / 100)

    common = {
        "funding_spread": (terms.funding_spread_bp or 0.0) / 1e4,
        "frequency_months": terms.coupon_frequency_months or 12,
        "forward_start": terms.forward_start,
    }
    if terms.product == "cms_swap":
        return make_cms_swap(
            day, terms.maturity, terms.cms_tenor, terms.notional_eur,
            receive_cms=not paying, **common,
        )  # fmt: skip
    return make_steepener(
        day, terms.maturity, terms.notional_eur,
        leverage=terms.leverage, floor=terms.floor_pct / 100, cap=terms.cap_pct / 100,
        rho=terms.rho, receive_structured=not paying,
        long_tenor=terms.long_tenor or "30Y", short_tenor=terms.short_tenor or "2Y", **common,
    )  # fmt: skip


def _details(trade: Product, market: Market, include_coupons: bool) -> dict:
    """The Output fields that depend on the product."""
    if isinstance(trade, SwapTrade):
        periods = trade.swap.fixed_schedule
        return {
            "start_date": periods[0].start,
            "end_date": periods[-1].end,
            "fixed_rate_pct": trade.swap.quote * 100,
            "market_rate_pct": float(trade.fair_rate(market)) * 100,
        }
    if isinstance(trade, SwaptionTrade):
        periods = trade.swaption.fixed_schedule
        return {
            "start_date": periods[0].start,
            "end_date": periods[-1].end,
            "fixed_rate_pct": trade.swaption.strike * 100,
            "market_rate_pct": float(trade.fair_rate(market)) * 100,
            "normal_vol_bp": float(trade.normal_vol(market)) * 1e4,
        }
    rows = trade.coupons(market)
    out = {
        "start_date": rows[0].period.start,
        "end_date": rows[-1].period.end,
        "fair_funding_spread_bp": float(trade.fair_funding_spread(market)) * 1e4,
    }
    if isinstance(trade, Steepener):
        out["note_price_pct"] = float(trade.note_value_eur(market)) / trade.notional_eur * 100
    if include_coupons:
        out["coupons"] = [
            PriceTrade.CouponRow(
                fixing_date=row.fixing,
                cms_rates_pct=[float(rate) * 100 for rate in row.cms_rates],
                expected_coupon_pct=float(row.expected_rate) * 100,
                pv_eur=float(row.pv_eur),
            )
            for row in rows[:MAX_COUPONS]
        ]
        out["coupons_omitted"] = max(len(rows) - MAX_COUPONS, 0)
    return out


def _warnings(trade: Product, market: Market, session: MarketSession) -> list[str]:
    """What limits this price, most specific first.

    The per-tenor detail of a public session stays in create_market_session's output."""
    found = []
    if isinstance(trade, (CmsSwap, Steepener)):
        rows = trade.coupons(market)
        if max(row.beyond_curve_years for row in rows) > 0:
            found.append("some coupons depend on rates beyond the last Euribor quote")
        if max(row.smile_error_bp for row in rows) > 1.0:
            found.append("the long-dated smile was repaired by more than 1bp to stay consistent")
    if isinstance(trade, Steepener):
        found.append("rho is an assumption, the same for every coupon")
    if session.source != "public":
        return found + session.data_warnings  # the one "synthetic market" line
    if not isinstance(trade, SwapTrade):
        found.append(SYNTHETIC_VOLS_WARNING)
    return found + [INDICATIVE_CURVES_WARNING]
