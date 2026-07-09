"""Run budgets and the tracker that enforces them (BLUEPRINT.md §3.4, §5.1).

Domain-agnostic: no eurates imports (CLAUDE.md repository map).
"""

from pydantic import BaseModel, ConfigDict


class Budget(BaseModel):
    """Limits for one agent run, enforced by BudgetTracker.

    Defaults match BLUEPRINT.md §3.4. `max_output_tokens_per_call` is passed
    straight through as the `max_tokens` request parameter on each Messages
    API call (core/llm.py); the other two fields are cumulative limits
    BudgetTracker checks before every iteration.

    `max_output_tokens_per_call` was raised from 2000 to 4000 after the first
    eval run (Ticket T9b, P1): the final DeskNote is structurally the
    largest output of a run, and 2000 -- sized for intermediate tool-planning
    turns -- truncated it on the two `pricing`-tagged steepener cases
    (`stop_reason="max_tokens"`, JSON cut mid-note). See core/loop.py's
    max_tokens recovery path for the runtime-side complement to this bump.

    Attributes:
        max_iterations: maximum number of Messages API calls in one run.
        max_output_tokens_per_call: `max_tokens` cap for every individual call.
        max_cost_per_run_usd: cumulative estimated cost ceiling for the run.
    """

    model_config = ConfigDict(extra="forbid")

    max_iterations: int = 12
    max_output_tokens_per_call: int = 4000
    max_cost_per_run_usd: float = 0.25


class BudgetExceeded(BaseModel):
    """Stop signal returned by BudgetTracker.check() when a limit is hit.

    This is a plain data object, not an exception -- the agent loop is
    expected to check for it and stop gracefully (CLAUDE.md rule 6's "no raw
    exceptions" philosophy applied to budget enforcement, not just tools).

    Attributes:
        reason: human-readable explanation, meant to be dropped directly into
            a DeskNote caveat as "stopped: <reason>".
    """

    model_config = ConfigDict(extra="forbid")

    reason: str


class BudgetTracker:
    """Accumulates iterations and cost over one run and signals when to stop.

    One instance per agent run. core/loop.py calls `check()` before every
    Messages API call and `record_iteration()` after every successful one.

    When to use: exactly one instance, owned by core.loop.run() for the
    duration of a single run.
    When NOT to use: don't share one tracker across concurrent runs -- it has
    no locking and its state is meaningless mixed across runs.

    Example:
        tracker = BudgetTracker(Budget())
        while (exceeded := tracker.check()) is None:
            ...  # call the API
            tracker.record_iteration(output_tokens=123, cost_usd=0.004)
        print(exceeded.reason)
    """

    def __init__(self, budget: Budget) -> None:
        self.budget = budget
        self.iterations = 0
        self.output_tokens = 0
        self.cost_usd = 0.0

    def record_iteration(self, *, output_tokens: int, cost_usd: float) -> None:
        """Record the completion of one Messages API call."""
        self.iterations += 1
        self.output_tokens += output_tokens
        self.cost_usd += cost_usd

    def check(self) -> BudgetExceeded | None:
        """Return a BudgetExceeded if any cumulative limit has been reached, else None.

        Call this before starting the next iteration's API call, not after --
        it guards the call about to happen.
        """
        if self.iterations >= self.budget.max_iterations:
            return BudgetExceeded(reason=f"reached max_iterations ({self.budget.max_iterations})")
        if self.cost_usd >= self.budget.max_cost_per_run_usd:
            return BudgetExceeded(
                reason=(
                    f"reached max_cost_per_run_usd (${self.budget.max_cost_per_run_usd:.2f}), "
                    f"spent ${self.cost_usd:.4f}"
                )
            )
        return None
