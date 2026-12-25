"""Per-model token pricing, the single source of truth for cost accounting.

Consolidates the table that used to live directly in core/llm.py (T7 left a
todo to move it here once tracing/ existed -- T8 resolves it: core/llm.py
imports PRICING_USD_PER_MTOK from this module instead of keeping its own
copy). BLUEPRINT.md §7 asks for a source URL and a last-checked date on this
table because prices change and cost claims in a demo should be verifiable.

Source: https://docs.claude.com/en/docs/about-claude/pricing
Last checked: 2026-07-08 (`claude-sonnet-5-6`: 2026-12-25).

Cache-write/-read prices assume the default 5-minute ephemeral TTL used by
every `cache_control` marker in core/llm.py (1.25x / 0.1x of the input price; reads are 0.05x on
`claude-sonnet-5-6`).
"""

PRICING_USD_PER_MTOK: dict[str, dict[str, float]] = {
    "claude-sonnet-5-6": {"input": 2.00, "output": 10.00, "cache_write": 2.50, "cache_read": 0.10},
    "claude-sonnet-4-6": {"input": 3.00, "output": 15.00, "cache_write": 3.75, "cache_read": 0.30},
    "claude-opus-4-8": {"input": 5.00, "output": 25.00, "cache_write": 6.25, "cache_read": 0.50},
    "claude-haiku-4-5-20251001": {
        "input": 1.00,
        "output": 5.00,
        "cache_write": 1.25,
        "cache_read": 0.10,
    },
}
