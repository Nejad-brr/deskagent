"""Thin wrapper around the Anthropic Python SDK (BLUEPRINT.md §3.4, §5.1).

Handles client construction (API key from the environment only -- CLAUDE.md
rule 8), prompt-caching breakpoints on the system prompt and tools blocks,
and retry-with-backoff restricted to 429/5xx. Domain-agnostic: no eurates
imports (CLAUDE.md repository map).

Prompt-caching syntax verified against the Anthropic docs before writing this
module: a `cache_control: {"type": "ephemeral"}` marker on a content block
caches everything up to and including that block. Render order for one
Messages API request is tools -> system -> messages, so a breakpoint on the
last tool definition caches the tools block, and a second breakpoint on the
system text block caches system on top of that -- both are byte-identical
across every iteration of one run (registry.export_schemas() is
order-stable; the system prompt text never changes mid-run), so both are
cache-eligible from the second API call onward.
"""

from __future__ import annotations

import os
import random
import time

import anthropic
from anthropic.types import Message, Usage

DEFAULT_MODEL = "claude-sonnet-4-6"

_MAX_ATTEMPTS = 3
_RETRY_BASE_DELAY_S = 1.0
_RETRY_MAX_DELAY_S = 20.0

# Minimal per-model pricing, used only to feed BudgetTracker's cost ceiling
# (core/budget.py). T8's tracer is expected to own the authoritative pricing
# table (tracing/pricing.py, with a source URL and last-checked date per
# BLUEPRINT.md §7) -- duplicating a small map here is a deliberate scope
# call for T7, documented in the ticket summary rather than left silent.
# Cache-write/-read prices assume the default 5-minute ephemeral TTL used by
# every cache_control marker in this module (1.25x / 0.1x of input price).
PRICING_USD_PER_MTOK: dict[str, dict[str, float]] = {
    "claude-sonnet-4-6": {"input": 3.00, "output": 15.00, "cache_write": 3.75, "cache_read": 0.30},
    "claude-opus-4-8": {"input": 5.00, "output": 25.00, "cache_write": 6.25, "cache_read": 0.50},
    "claude-haiku-4-5-20251001": {
        "input": 1.00,
        "output": 5.00,
        "cache_write": 1.25,
        "cache_read": 0.10,
    },
}


def estimate_cost_usd(model: str, usage: Usage) -> float:
    """Estimate the USD cost of one API call from its reported token usage.

    Falls back to the default model's pricing if `model` isn't in
    PRICING_USD_PER_MTOK, so an unrecognized model still yields a
    (conservative) budget signal instead of raising.
    """
    prices = PRICING_USD_PER_MTOK.get(model, PRICING_USD_PER_MTOK[DEFAULT_MODEL])
    cache_creation = getattr(usage, "cache_creation_input_tokens", 0) or 0
    cache_read = getattr(usage, "cache_read_input_tokens", 0) or 0
    return (
        usage.input_tokens * prices["input"]
        + usage.output_tokens * prices["output"]
        + cache_creation * prices["cache_write"]
        + cache_read * prices["cache_read"]
    ) / 1_000_000


class LLMClient:
    """Minimal wrapper around anthropic.Anthropic for the deskagent agent loop.

    Applies the two cost controls from BLUEPRINT.md §3.4 on every call:
    prompt-caching breakpoints on the system prompt and the tools block (the
    two blocks that stay byte-identical across iterations of one run), and
    exponential-backoff retry (max 3 attempts total) restricted to
    `anthropic.RateLimitError` (429) and 5xx `anthropic.APIStatusError`. Any
    other exception -- including 4xx errors other than 429 -- propagates to
    the caller immediately, unretried.

    When to use: one instance per agent run, normally constructed by
    core/loop.py (or injected into it for tests via the `client` param).
    When NOT to use: don't call the Anthropic SDK directly from loop.py or
    anywhere else in core/ -- this is the only place that talks to the API.

    Example:
        client = LLMClient()
        message = client.create_message(
            system_text=SYSTEM_PROMPT,
            tool_schemas=registry.export_schemas(),
            messages=[{"role": "user", "content": "Price the 5Y swap."}],
            max_tokens=2000,
        )
    """

    def __init__(
        self,
        model: str = DEFAULT_MODEL,
        api_key: str | None = None,
        client: anthropic.Anthropic | None = None,
    ) -> None:
        self.model = model
        if client is not None:
            self._client = client
        else:
            resolved_key = api_key if api_key is not None else os.environ.get("ANTHROPIC_API_KEY")
            self._client = anthropic.Anthropic(api_key=resolved_key)

    def create_message(
        self,
        *,
        system_text: str,
        tool_schemas: list[dict],
        messages: list[dict],
        max_tokens: int,
    ) -> Message:
        """Call the Messages API with caching breakpoints and 429/5xx retry.

        `system_text` gets one cache_control breakpoint on its own block;
        `tool_schemas` gets one on the last tool definition (a copy -- the
        caller's schema list is never mutated). Retries up to
        `_MAX_ATTEMPTS` times total on a RateLimitError or a 5xx
        APIStatusError, with exponential backoff and jitter between
        attempts; any other error is raised immediately.
        """
        system_blocks = [
            {
                "type": "text",
                "text": system_text,
                "cache_control": {"type": "ephemeral"},
            }
        ]
        tools = [dict(schema) for schema in tool_schemas]
        if tools:
            tools[-1] = {**tools[-1], "cache_control": {"type": "ephemeral"}}

        last_error: Exception | None = None
        for attempt in range(_MAX_ATTEMPTS):
            try:
                return self._client.messages.create(
                    model=self.model,
                    max_tokens=max_tokens,
                    system=system_blocks,
                    tools=tools,
                    messages=messages,
                )
            except anthropic.RateLimitError as exc:
                last_error = exc
            except anthropic.APIStatusError as exc:
                if exc.status_code < 500:
                    raise
                last_error = exc

            if attempt < _MAX_ATTEMPTS - 1:
                delay = min(
                    _RETRY_BASE_DELAY_S * (2**attempt) + random.uniform(0, 1),
                    _RETRY_MAX_DELAY_S,
                )
                time.sleep(delay)

        assert last_error is not None
        raise last_error
