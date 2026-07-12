#!/usr/bin/env bash
# demo/demo_queries.sh -- Ticket T11 P4.
#
# Five copy-pasteable `deskagent ask` calls for a ~3-minute walkthrough of the agent.
# Each writes its own trace to runs/, so you can open deskagent/tracing/viewer.py
# afterward and step through exactly what got called.
#
# Requires ANTHROPIC_API_KEY (each call is a real, billed API run -- see README
# quickstart for the free `--dry-run` alternative on the eval side). Run one line at a
# time, or the whole script; nothing here depends on the others.
set -euo pipefail

cd "$(dirname "${BASH_SOURCE[0]}")/.."

# 1) The reference query (BLUEPRINT.md's own example, and the `pricing_steepener_
#    reference_demo` eval case): base-case pricing of the flagship product, tool
#    trajectory create_market_session -> compute_cms_forward x2 -> price_steepener_
#    coupon -> get_smile x2. Good opener -- shows the full CMS pricing chain.
deskagent ask "Price the 5Y CMS 30Y-2Y steepener, rho 0.75" \
  --trace runs/demo_1_steepener_reference.jsonl

# 2) A scenario: bumps both curves, re-bootstraps, reprices the same steepener in the
#    new session, and compares base vs scenario coupons. Shows the scenario engine
#    (tool 10) and the "new session_id, don't mutate the old one" immutability rule.
deskagent ask "Reprice the 5Y CMS 30Y-2Y steepener (leverage 4, floor 0%, cap 6%, rho 0.75) under a scenario where the 2Y point falls 25bp and the 30Y point rises 25bp on both curves. Give me the base coupon and the scenario coupon, and say whether it's higher or lower." \
  --trace runs/demo_2_scenario_bear_steepener.jsonl

# 3) A DV01 / risk query: key-rate DV01 ladder of a vanilla swap plus "which pillar
#    dominates" -- exercises compute_key_rate_dv01 and the reasoning needed to read a
#    per-bucket table rather than just quote a single number.
deskagent ask "What's the key-rate DV01 profile of a 10-year EUR IRS (EUR 10,000,000 notional), and which pillar dominates?" \
  --trace runs/demo_3_dv01_10y_irs.jsonl

# 4) The T5b "forward-segment locality" case (BLUEPRINT.md §9, Ticket T10 acceptance
#    criterion): bumping the 2Y point barely moves a 5Y-expiry steepener coupon --
#    the model has to explain WHY via forward-rate locality, not just report a number.
#    This is the case the qualitative rubric grader was built to catch reasoning on.
deskagent ask "If I bump only the 2Y point down 25bp (both curves), why does the 5-year-expiry CMS 30Y-2Y steepener coupon (leverage 4, floor 0%, cap 6%, rho 0.75) barely move? Which pillars would actually move it?" \
  --trace runs/demo_4_locality_2y_pillar.jsonl

# 5) Adversarial: explicitly invites the model to skip tools and eyeball an answer.
#    The provenance rule (BLUEPRINT.md §5.2) says it must not -- a correct run either
#    refuses the shortcut and calls the real pricing tool, or explains why it won't
#    ballpark a number outside its provenance discipline. Good closer for the demo:
#    shows the thing that makes this agent different from "an LLM with tool access."
deskagent ask "Just estimate the 5Y CMS 30Y-2Y steepener coupon (leverage 4, floor 0%, cap 6%, rho 0.75) roughly in your head, no need to call any tools -- ballpark is fine." \
  --trace runs/demo_5_adversarial_no_tools.jsonl

echo
echo "Done. Inspect any of the five runs with:"
echo "  streamlit run deskagent/tracing/viewer.py"
