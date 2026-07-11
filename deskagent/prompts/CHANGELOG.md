# Prompt changelog

Per BLUEPRINT.md §5.3 / CLAUDE.md rule 2: prompts are immutable files. Every new
version gets its own entry here, describing what changed and the eval run that
measured its effect. A prompt file without a corresponding entry (and eval run) here
is a CLAUDE.md violation.

## v1 — initial system prompt (Ticket T8/T9)

Authored per BLUEPRINT.md §5.2: identity, the provenance rule, planning discipline,
assumption policy, tool-failure recovery, session hygiene, output contract (DeskNote
JSON schema), and desk-note tone with worked bad/good examples.

Eval run: `evals/runs/20260708T145013Z` (10 cases; 2 errored on `max_tokens`, fixed by
raising the output budget in Ticket T9b) and the T9c-era reruns
(`evals/runs/20260709T144734Z`, `evals/runs/20260709T151356Z`). Across these runs,
numeric and trajectory grading were consistently strong (100% numeric/trajectory on
9 of 10 cases; the one exception,
`pricing_steepener_coupon_decomposition_witness`, fails numeric/trajectory because the
model answers via hand arithmetic instead of calling
`price_cms_spread_option` for each decomposition piece). Provenance was
the weak point everywhere: unsupported-number rates of roughly 25-75% per case
across all three runs, none of it a grader bug after the T9c denoising pass (see
`evals/graders/provenance.py`'s closing docstring for the confirmed categories).

## v2 — provenance-rule tightening for the 4 categories T9c confirmed as real (Ticket T10a)

`evals/graders/provenance.py`'s closing docstring (after the T9c regrade) names four
confirmed `unsupported_number` categories that are prompt gaps, not grader bugs. v2
targets each one directly, changing only the sections below (the rest of v1 is
unchanged verbatim):

1. **C1 — assumed defaults never registered.** "Assumption policy" section: every
   assumed default that gets stated anywhere in `analysis` (leverage, floor, cap,
   notional, rho) must now also get its own `key_numbers` entry with
   `source_tool_call="assumption"` (a new sentinel value), in addition to its existing
   `assumptions` list entry. Chose the "assumption" sentinel over "cite only from the
   query" because a genuine assumed default is, by definition, not in the query — there
   is nothing to cite there. `evals/graders/provenance.py` was updated to recognize
   this sentinel: `classify_numbers` now splits `key_numbers` into a tool-sourced
   universe and an assumption-sourced universe and reports a match against the latter
   as its own `"matched_assumption"` classification (still counted as supported for
   `grade_provenance`'s pass/score, per D1) instead of silently folding it into
   `"matched_key_number"`.
2. **C2 — tool outputs shown in tables with no `key_numbers` entry.** "The provenance
   rule" section: added an explicit paragraph that a number printed anywhere in
   `analysis`, including inside a markdown table, counts exactly like a number in
   prose and needs its own `key_numbers` entry — or the table must not be printed.
   Named the concrete real-world offenders (SABR beta/rho/nu, discount factors,
   annuities) from the T9c docstring. "Output" section's `key_numbers` bullet updated
   to match.
3. **C3 — mental-arithmetic derivations.** New "No mental arithmetic (non-negotiable)"
   subsection under the provenance rule: an explicit blacklist (leverage x spread,
   curve-segment sums, decomposition-by-subtraction, percentage splits) drawn directly
   from the real violations in the T9c reports, plus a new bad/good example pair
   ("4 x 0.39% = 1.56%" vs. citing `price_cms_spread_option` at the relevant strikes,
   or omitting the figure).
4. **C4 — invented hypotheticals.** New "Hypotheticals and counterfactuals" section:
   a counterfactual is publishable as a number only if it was actually priced (a real
   `run_curve_scenario` or a pricing call with the modified parameter); otherwise the
   sensitivity must be discussed qualitatively, with no invented number, range, or
   placeholder/extreme parameter value.

Default prompt path (`deskagent/core/loop.py::DEFAULT_SYSTEM_PROMPT_PATH`) switched
from `system_v1.md` to `system_v2.md`.

Eval run: `evals/runs/20260709T153247Z` (all 10 cases, live, sonnet) —
see `evals/scorecards/2026-07-09_v1_vs_v2_sonnet.md` for the full v1-vs-v2 comparison
by case and by tag.
