"""MarketSession metadata model + in-memory session store (BLUEPRINT.md §4.1).

The only other files allowed to import eurates directly are the tool modules
in this same package (curves.py, and vol.py/cms.py/risk.py/rv.py in later
tickets) — see CLAUDE.md's repository map.
"""

import uuid
from dataclasses import dataclass
from datetime import date
from typing import Literal

from eurates.curves.curve import Curve
from eurates.products import MarketQuotes
from eurates.products.risk import Product
from eurates.vol.cube import VolCube
from pydantic import BaseModel, ConfigDict, Field

#: Cap on the input-quality warnings a session or a trade can carry (CLAUDE.md rule 7).
MAX_DATA_WARNINGS = 10


def short_end_warnings(ois_quotes: dict[str, float]) -> list[str]:
    """A warning if ESTR is only known at 1W then from 1Y: free sources quote nothing between.

    Carry over 3 or 6 months is funded exactly there, so the reader has to know.
    """
    if "1W" not in ois_quotes or any(tenor.endswith("M") for tenor in ois_quotes):
        return []
    return [
        "ESTR has no quote between 1W and 1Y: rates there, carry funding included, are interpolated"
    ]


class ToolMeta(BaseModel):
    """Attached to every eurates_pack tool output, for the tracer (BLUEPRINT.md §4.2).

    `compute_ms` is wall-clock time spent inside the tool's run(), so the
    tracer can report per-tool latency without instrumenting every call site.
    """

    model_config = ConfigDict(extra="forbid")

    compute_ms: float


class CurveShift(BaseModel):
    """One quote bump applied when deriving a scenario session.

    Not used until Ticket T5 (`run_curve_scenario`) — defined here because
    `MarketSession.applied_shifts` needs the type, and a freshly created
    session's `applied_shifts` is always empty.
    """

    model_config = ConfigDict(extra="forbid")

    curve: Literal["estr", "euribor6m"]
    tenor: str  # a specific tenor ("2Y") or "ALL" for a parallel shift
    shift_bp: float


class MarketSession(BaseModel):
    """Immutable metadata for one calibrated market snapshot (BLUEPRINT.md §4.1).

    Runtime handles (bootstrapped curves, the calibrated vol cube, raw
    quotes) are deliberately NOT fields here: Curve/VolCube hold NumPy
    arrays and closures that are neither pydantic-serializable nor meant to
    appear in a trace. They live in a SessionStore alongside this metadata,
    keyed by the same session_id.

    Sessions are immutable: nothing on an instance is mutated after
    creation. Deriving a scenario (Ticket T5) creates a brand new
    MarketSession with parent_id pointing back at this one.
    """

    model_config = ConfigDict(extra="forbid")

    session_id: str
    valuation_date: date
    source: Literal["synthetic", "csv", "public", "user"]  # "user": loaded by the desk app
    parent_id: str | None = None
    applied_shifts: list[CurveShift] = Field(default_factory=list)
    data_warnings: list[str] = Field(default_factory=list, max_length=MAX_DATA_WARNINGS)


@dataclass(frozen=True)
class SessionHandles:
    """Runtime objects for one session, kept out of the pydantic MarketSession.

    Attributes:
        estr_curve: bootstrapped ESTR discount curve.
        euribor_curve: bootstrapped Euribor 6M projection curve.
        cube: calibrated swaption VolCube.
        vol_quotes: the raw (expiry_tenor, swap_tenor) -> smile-quote dict
            returned by eurates.data.synthetic.sample_swaption_market, kept
            around for tools that need the underlying strikes/vols (e.g.
            get_smile, Ticket T3).
        ois_quotes: ESTR OIS calibration-instrument par rates (tenor ->
            decimal rate) used to bootstrap estr_curve. Kept so
            run_curve_scenario (Ticket T5) can bump a COPY of these and
            re-bootstrap without ever mutating this session's own curve.
        depo_quotes: Euribor 6M deposit (fixing) quote(s), same purpose.
        irs_quotes: Euribor 6M IRS calibration-instrument par rates, same
            purpose.
    """

    estr_curve: Curve
    euribor_curve: Curve
    cube: VolCube
    vol_quotes: dict
    ois_quotes: dict[str, float]
    depo_quotes: dict[str, float]
    irs_quotes: dict[str, float]

    def market_quotes(self, valuation_date: date) -> MarketQuotes:
        """This market as eurates.products wants it, for whole-trade pricing and risk."""
        return MarketQuotes(
            valuation_date, self.ois_quotes, self.depo_quotes, self.irs_quotes, self.cube
        )


class SessionStore:
    """Process-local store of MarketSession metadata + runtime handles.

    In-memory dict for v1 (BLUEPRINT.md §4.1: "single CLI run"). The public
    surface (create/get/get_handles/exists/session_ids) is deliberately
    small so a disk-cached backend can implement the same interface later
    without any tool code changing.

    `build_count` increments exactly once per create() call. It exists so
    tests can assert that reading an existing session (describe_session, or
    any future read-only tool) never triggers a re-bootstrap or
    re-calibration.
    """

    def __init__(self) -> None:
        self._sessions: dict[str, MarketSession] = {}
        self._handles: dict[str, SessionHandles] = {}
        self._trades: dict[str, Product] = {}
        self.build_count = 0

    def create(self, session: MarketSession, handles: SessionHandles) -> MarketSession:
        """Register a brand-new session and its runtime handles."""
        self._sessions[session.session_id] = session
        self._handles[session.session_id] = handles
        self.build_count += 1
        return session

    def get(self, session_id: str) -> MarketSession | None:
        """Look up a session's metadata, or None if unknown."""
        return self._sessions.get(session_id)

    def get_handles(self, session_id: str) -> SessionHandles | None:
        """Look up a session's runtime handles, or None if unknown."""
        return self._handles.get(session_id)

    def exists(self, session_id: str) -> bool:
        """True if `session_id` is a known session."""
        return session_id in self._sessions

    def add_trade(self, trade: Product) -> str:
        """Keep a trade's terms and return the trade_id later tools refer to it by."""
        trade_id = f"trd-{uuid.uuid4().hex[:8]}"
        self._trades[trade_id] = trade
        return trade_id

    def get_trade(self, trade_id: str) -> Product | None:
        """Look up a trade's terms, or None if unknown."""
        return self._trades.get(trade_id)

    def trade_ids(self) -> list[str]:
        """All known trade ids, for ToolError hints."""
        return list(self._trades.keys())

    def session_ids(self) -> list[str]:
        """All known session ids, for ToolError hints listing what's available."""
        return list(self._sessions.keys())
