"""One question from the desk app, answered on the market the app has loaded (ADR-009).

The app (`app/desk_app.py` in the eurates repository) imports this module and nothing else
from deskagent: `ask`, `has_api_key` and the `Answer` model are its whole contract.
"""

import json
import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict

from deskagent.core.budget import Budget
from deskagent.core.llm import LLMClient
from deskagent.core.loop import RunResult, run
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import register_eurates_tools
from deskagent.toolpacks.eurates_pack.user_market import add_user_market
from deskagent.tracing.tracer import Tracer

if TYPE_CHECKING:
    from eurates.products import MarketQuotes


class Step(BaseModel):
    """One tool call of the run, as dispatched: what was asked and what came back."""

    model_config = ConfigDict(extra="forbid")

    tool: str
    args: dict[str, Any]
    result: dict[str, Any]
    error: str | None


class Answer(BaseModel):
    """What the app shows for one question. `result` is never an exception (see RunResult)."""

    model_config = ConfigDict(extra="forbid")

    result: RunResult
    steps: list[Step]
    duration_ms: float
    trace_path: Path


def has_api_key() -> bool:
    """True if ANTHROPIC_API_KEY is set. The key itself never goes through the app."""
    return bool(os.environ.get("ANTHROPIC_API_KEY"))


def ask(
    question: str,
    quotes: "MarketQuotes",
    limits: list[str],
    trace_dir: Path,
    *,
    llm_client: LLMClient | None = None,
) -> Answer:
    """Run the agent once on `quotes`, under the default Budget, and keep the trace.

    `limits` are the known weaknesses of that market, in English like the rest of what the
    model reads. Each call is independent: no earlier question is sent. Raises only if the
    market itself cannot be built.
    """
    registry = ToolRegistry()
    store = register_eurates_tools(registry)
    session = add_user_market(store, quotes, limits)
    trace_path = trace_dir / f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:4]}.jsonl"

    start = time.perf_counter()
    result = run(
        _with_market(question, session.valuation_date.isoformat(), limits),
        session.session_id,
        Budget(),
        registry=registry,
        llm_client=llm_client,
        tracer=Tracer(trace_path),
    )
    return Answer(
        result=result,
        steps=_steps(trace_path),
        duration_ms=(time.perf_counter() - start) * 1000,
        trace_path=trace_path,
    )


def _with_market(question: str, valuation_date: str, limits: list[str]) -> str:
    """The question plus what the model cannot guess from a bare session_id."""
    known = "; ".join(limits) or "none known"
    return (
        f"{question}\n\n[Market of that session, loaded by the user in the desk app: valuation "
        f"date {valuation_date}. Data limits to report as caveats when they matter: {known}.]"
    )


def _steps(trace_path: Path) -> list[Step]:
    events = [json.loads(line) for line in trace_path.read_text(encoding="utf-8").splitlines()]
    return [
        Step(tool=e["name"], args=e["args"], result=e["result_full"], error=e["error"])
        for e in events
        if e["type"] == "tool_call"
    ]
