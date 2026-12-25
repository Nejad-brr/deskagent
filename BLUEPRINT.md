# deskagent — Engineering Blueprint

**An agentic rates-desk research assistant orchestrating the `eurates` pricing library through typed tool use, with a versioned evaluation harness and full observability.**

Version 1.0 — Specification document. Implementation is delegated to coding agents (Claude Code)
under the conventions defined in `CLAUDE.md`. Every ticket in §9 carries acceptance criteria
that must pass before the ticket is considered done.

---

## 1. Vision & Scope

### 1.1 Problem statement

Rates desks constantly answer questions that mix *market data retrieval*, *quantitative
computation*, and *judgment*: "reprice this steepener under a bull-steepening scenario",
"is the carry worth holding the 10Y vs the fly?", "what correlation is the market implying
at this premium?". Answering requires chaining deterministic quant tools in the right order
and interpreting the numbers.

`deskagent` is an LLM agent that answers such questions end-to-end by orchestrating the
`eurates` library (multi-curve bootstrap, shifted-SABR cube, CMS convexity by static
replication, spread-option pricing, key-rate risk, sovereign RV toolkit). The LLM **never
computes numbers itself** — it plans, calls typed tools, and writes a desk-style note in
which every figure is traceable to a tool call.

### 1.2 Design philosophy (the thesis of the project)

1. **LLM as orchestrator, not calculator.** All arithmetic lives in tested NumPy/SciPy code.
   The agent's job is planning, tool selection, parameterization, and synthesis.
2. **Provenance or it didn't happen.** Every numeric claim in the final note must map to a
   tool result in the trace. This is enforced by the eval harness (§6), not just by prompting.
3. **Evals are the product.** An agent without a benchmark is a demo. The eval suite is
   versioned, run in CI, and gates every change to prompts, tools, or models.
4. **Cost is a first-class constraint.** Prompt caching, per-query budgets, model routing,
   and batch-mode evals are designed in from day one.

### 1.3 In scope (v1)

- Single-agent tool-use loop over the Anthropic Messages API.
- Typed tools wrapping `eurates` (§4), operating on immutable market *sessions*.
- Scenario engine: bump quotes → re-bootstrap → recalibrate → derived session.
- Structured final output (desk note schema, §5.4) rendered to Markdown.
- Eval harness: ~40 cases, deterministic numeric graders + trajectory checks + a small
  LLM-rubric grader for narrative quality. CI integration with cost guardrails.
- JSONL tracing of every run (tools, tokens, latency, cost) + Streamlit trace viewer.
- CLI entry point: `deskagent ask "…" [--session synthetic|csv] [--trace out.jsonl]`.

### 1.4 Out of scope (v1) — deliberate non-goals

- **No RAG / document ingestion.** Different skill, different project; would dilute the thesis.
- **No live market data.** Synthetic market from `eurates.data.synthetic` (plus optional
  local CSVs, never committed) keeps runs reproducible — a *requirement* for evals.
  Amended by [ADR-008](docs/decisions/ADR-008-whole-trades-and-public-data.md): real
  public curves on explicit user request. Evals stay synthetic, except the `public` cases on
  one fixed day ([ADR-011](docs/decisions/ADR-011-real-market-evals.md)).
- **No multi-agent orchestration.** §3.2 justifies single-agent; multi-agent is v2 material
  only if evals demonstrate a need.
- **No autonomous trading semantics.** The agent produces analysis, never "recommendations
  to execute"; the system prompt pins this framing.
- **No fine-tuning.** The point is maximal capability from architecture + prompting + evals.

### 1.5 Success criteria (measurable)

| Metric | Target |
|---|---|
| Numeric accuracy on eval suite (claims within tolerance of ground truth) | ≥ 95% |
| Tool-trajectory validity (required tools called, no hallucinated tools) | ≥ 95% |
| Unsupported-number rate (figures in note absent from trace) | ≤ 2% |
| Median cost per standard query (with prompt caching) | ≤ $0.05 |
| Median wall-clock per standard query | ≤ 60 s |
| Eval suite runs in CI on every PR touching prompts/tools | yes |

---

## 2. Repository & packaging decisions

**Decision: separate repo `deskagent`, depending on `eurates` as an installable package.**

Rationale: (a) demonstrates the decoupling story — the agent core is domain-agnostic, `eurates`
is plugged in as a *tool pack*; (b) keeps `eurates`'s "pure NumPy/SciPy pricing library"
identity clean; (c) yields two strong repos on the GitHub profile instead of one mixed repo.

Prerequisite fix in `eurates` (Ticket T0): the repo currently commits `.venv/` and
`eurates.egg-info/` (~8,700 files). These must be removed and gitignored before anything else —
a recruiter opening the repo should not see a committed virtualenv. Exact commands in Ticket T0 (§9).

```
deskagent/
├── CLAUDE.md                  # conventions for coding agents (committed)
├── BLUEPRINT.md               # this document
├── pyproject.toml             # deps: anthropic, pydantic>=2, eurates (git), typer, rich
├── deskagent/
│   ├── core/
│   │   ├── loop.py            # agent loop (§5)
│   │   ├── llm.py             # Anthropic client wrapper, retries, caching headers
│   │   ├── schema.py          # DeskNote, ToolError, RunTrace pydantic models
│   │   └── budget.py          # token/cost/iteration budget enforcement
│   ├── registry/
│   │   ├── base.py            # Tool protocol: pydantic in → pydantic out, to_anthropic()
│   │   └── registry.py        # registration, dispatch, JSON-schema export
│   ├── toolpacks/
│   │   └── eurates_pack/
│   │       ├── session.py     # MarketSession store (§4.1)
│   │       ├── curves.py      # tools 1–4
│   │       ├── vol.py         # tool 5
│   │       ├── cms.py         # tools 6–9
│   │       ├── risk.py        # tools 10–11
│   │       └── rv.py          # tools 12–13
│   ├── prompts/
│   │   ├── system_v1.md       # versioned system prompts (never edited in place)
│   │   └── CHANGELOG.md
│   ├── tracing/
│   │   ├── tracer.py          # JSONL writer, cost accounting
│   │   └── viewer.py          # Streamlit trace viewer
│   ├── assistant.py           # entry point for the eurates desk app (docs/decisions/ADR-009-desk-app-assistant.md)
│   └── cli.py
├── evals/
│   ├── cases/                 # YAML eval cases (§6)
│   ├── graders/               # numeric, trajectory, provenance, rubric
│   ├── run.py                 # local + batch-mode runner
│   └── report.py              # scorecard generation
├── tests/                     # unit tests (no API calls)
└── .github/workflows/ci.yml
```

---

## 3. System architecture

### 3.1 Component diagram

```
 user query ─► CLI / Streamlit
                  │
                  ▼
          ┌─────────────────┐   messages + tool schemas (cached)
          │   Agent Loop    │ ─────────────────────────────► Anthropic API
          │  (core/loop.py) │ ◄───────────────────────────── (Sonnet default)
          └───────┬─────────┘   text / tool_use blocks
                  │ dispatch(tool_name, args)
                  ▼
          ┌─────────────────┐        ┌──────────────────────┐
          │  Tool Registry  │ ─────► │  eurates toolpack     │
          │ (pydantic I/O)  │        │  MarketSession store  │──► eurates lib
          └───────┬─────────┘        └──────────────────────┘
                  │ every event
                  ▼
          ┌─────────────────┐
          │     Tracer      │──► runs/*.jsonl ──► Streamlit viewer / eval graders
          └─────────────────┘
```

### 3.2 Why single-agent (documented tradeoff)

A desk query is **deep, not wide**: 4–10 sequential tool calls where each step conditions
the next (you need the CMS forwards before pricing the spread option). Multi-agent
architectures pay off when subtasks are parallel and independent (broad research). Here they
would add: context-handoff loss, 2–4× cost, and harder eval attribution — for no measured
gain. Decision: **one agent, one loop, strong tools**. Revisit only if eval failures show
planning-depth limits (record this in `docs/decisions/ADR-001-single-agent.md`).

### 3.3 Model routing policy

| Role | Model | Why |
|---|---|---|
| Agent loop (default) | `claude-sonnet-5-6` (ADR-002, updated 2026-12-25) | Best cost/capability for tool orchestration |
| Hard-mode flag `--model opus` | `claude-opus-4-8` | Measured on evals, used only if Sonnet's trajectory accuracy drops on multi-scenario cases |
| Eval rubric grader | `claude-haiku-4-5-20251001` | Cheap; grading a note against a rubric is easy |

The eval scorecard reports accuracy *and* cost per model, so the routing choice is an
empirical claim, not a vibe. (Interview line: "Sonnet matched Opus within noise on my
benchmark at a fraction of the cost — here's the scorecard.")

### 3.4 Cost controls (hard requirements)

1. **Prompt caching** on the system prompt + tool definitions (they dominate input tokens
   and are identical across iterations). Use the API's cache-control breakpoints; see
   https://docs.claude.com/en/docs/build-with-claude/prompt-caching.
2. **Budgets** (`core/budget.py`): `max_iterations=12`, `max_output_tokens_per_call=4000`
   (raised from 2000 after the first eval run, Ticket T9b: the final DeskNote is
   structurally the largest output of a run, and 2000 only covered intermediate
   tool-planning turns — it truncated the two steepener `pricing` cases), `max_cost_per_run`
   (default $0.25) — the loop aborts gracefully with a partial-answer note explaining what
   was and wasn't computed. A response still truncated at `max_output_tokens_per_call` gets
   one recovery attempt (redo more concisely, not an identical retry) before the run ends
   in a clean error (`core/loop.py`).
3. **Compact tool results.** Tools return *summaries with the numbers that matter*, never
   array dumps. A curve tool returns 8 requested zero rates, not 200 nodes.
4. **Message Batches API for eval runs** (roughly half-price, async) — evals never run
   interactively except a smoke subset. See
   https://docs.claude.com/en/docs/build-with-claude/batch-processing.
5. **CI cost gate:** API-dependent evals run on a `run-evals` PR label only, never on
   every push or on a schedule; unit tests + grader tests (no API) run always.

---

## 4. Tool registry specification

### 4.1 MarketSession — state model

Bootstrapping + cube calibration is expensive (seconds); tools must not rebuild per call.

```python
class MarketSession(BaseModel):
    session_id: str                    # "base" or "scn-<hash>"
    valuation_date: date
    source: Literal["synthetic", "csv"]
    parent_id: str | None = None       # set for scenario sessions
    applied_shifts: list[CurveShift] = []
    # non-serialized runtime handles (curves, cube, quotes) live in a process-local store
```

Rules: sessions are **immutable**; scenarios create *derived* sessions (`run_curve_scenario`
returns a new `session_id`). Every tool takes `session_id` as its first argument. The store
is an in-process dict for v1 (single CLI run); the interface must allow a disk-cache backend
later without touching tools.

### 4.2 Tool design conventions (these ARE the prompt engineering)

- Input/output are **Pydantic v2 models**; JSON schemas are auto-exported to the API's
  `tools` parameter. `model_config = ConfigDict(extra="forbid")` everywhere.
- **Units are explicit in field names**: `rate_pct`, `spread_bp`, `premium_bp`, `tenor` as
  strings `"2Y"|"30Y"` matching eurates conventions, `expiry` likewise. Never a bare `float x`.
- **Docstrings address the model**: what the tool does, when to use it, what it must NOT be
  used for, and one worked example. These docstrings are part of the tool schema description
  and are versioned like prompts.
- **Errors are structured**, never raised into the loop:
  `ToolError(code, message, hint)` — e.g. `code="CALIBRATION_DIVERGED"`,
  `hint="try method='hagan' or a smaller shift"`. The agent is prompted to read `hint`
  and recover.
- Every output includes `session_id` echo + a `meta.compute_ms` field for the tracer.
- **Date convention for curve reads**: a zero rate or df at tenor N is a raw curve read at
  `add_tenor(valuation_date, N)`, unadjusted (no spot lag, no business-day roll). Instrument
  cashflow dates, by contrast, follow eurates conventions (spot lag and business-day
  adjustment). Tools must never mix the two semantics.
- **No nested discriminated unions in `Input`** (Ticket T10d, ADR-004 —
  `docs/decisions/ADR-004-flat-tool-inputs.md`): a variant field like "swap or steepener"
  models as `kind: Literal[...]` plus every variant's fields flat at the input's root,
  cross-validated by a `model_validator(mode="after")` that names exactly which fields are
  missing or don't belong for the given `kind`/`mode`. A nested sub-object measured 0/7
  successful live calls — the model serialized it as a JSON string instead of a native
  object every time. `Output` may still nest a variant object freely (the model only reads
  it, never constructs it).

### 4.3 The tools (grounded in the actual eurates API)

| # | Tool | Wraps (eurates) | Input (summary) | Output (summary) |
|---|---|---|---|---|
| 1 | `create_market_session` | `data.synthetic.sample_market` / `sample_swaption_market`, `data.csv_loader` | `source`, optional `valuation_date`, optional `csv_dir` | `session_id`, curves built, cube nodes calibrated, max reprice error (bp) |
| 2 | `describe_session` | session store | `session_id` | valuation date, source, applied shifts, lineage |
| 3 | `get_zero_rates` | `Curve.df` → zero conversion | `session_id`, `curve∈{estr,euribor6m}`, `tenors: list[str]` (≤ 12) | list of `{tenor, zero_rate_pct, df}` |
| 4 | `get_forward_swap_rate` | `instruments.swaption.forward_swap_rate` | `session_id`, `expiry`, `tenor` | `forward_pct`, `annuity` |
| 5 | `get_smile` | `VolCube.params_at`, `VolCube.vol` | `session_id`, `expiry`, `tenor`, optional `strikes_offset_bp: list[int]` | SABR params (alpha, beta, rho, nu, shift), ATM normal vol (bp), vols at requested strikes |
| 6 | `compute_cms_forward` | `cms.convexity.cms_rate`, `convexity_adjustment`, `convexity_adjustment_hagan`, `AnnuityMapping` | `session_id`, `expiry`, `tenor`, `payment_delay_years=1.0` | `swap_forward_pct`, `ca_replication_bp`, `ca_hagan_bp`, `cms_rate_pct` |
| 7 | `price_cms_spread_option` | `cms.spread.spread_option_copula` / `spread_option_normal`, `SmileMarginal` | `session_id`, `expiry`, `strike_pct`, `rho`, `method∈{copula,normal,both}` | `premium_bp` (undiscounted), inputs echo (cms30, cms2); `both` adds `normal_premium_bp`, `copula_minus_normal_bp` |
| 8 | `price_steepener_coupon` | `cms.spread.capped_floored_spread_coupon` | `session_id`, `expiry`, `leverage`, `floor_pct`, `cap_pct`, `rho` | `expected_coupon_pct`, decomposition (floor/cap optionality vs linear part if cheap to compute) |
| 9 | `solve_implied_correlation` | `cms.spread.implied_correlation` | `session_id`, `market_premium_bp`, `strike_pct`, `expiry` | `rho_implied`, convergence info |
| 10 | `run_curve_scenario` | quote-bump → re-`bootstrap` → re-calibrate | `session_id`, `shifts: list[{curve, tenor|'ALL', shift_bp}]`, optional `vol_shift_bp` | **new** `session_id`, summary of moved nodes, reprice error |
| 11 | `compute_key_rate_dv01` | `risk.delta.key_rate_dv01`, `parallel_dv01` | `session_id`, `kind∈{swap,steepener}` + that kind's fields flat at the root (curve/maturity, or expiry/leverage/floor_pct/cap_pct/rho) -- **not** a nested object, see ADR-004 | per-bucket DV01 table, parallel DV01 |
| 12 | `compute_carry_rolldown` | `rv.carry.carry_rolldown` | `session_id`, `maturity`, `horizon_months` | `funding_rate_pct` (zero rate at the horizon, [ADR-010](docs/decisions/ADR-010-carry-funded-over-the-horizon.md)), `carry_bp`, `rolldown_bp`, `total_bp` (per annum), `total_over_horizon_bp`, `breakeven_yield_rise_bp` |
| 13 | `analyze_rv_curve` | `rv.nss.fit_nss`, `rv.pca.pca`, `butterfly_weights` | `session_id`, `mode∈{nss_fit, pca_butterfly}` + that mode's fields flat at the root (curve, or body_tenor/wing_tenors) -- **not** a nested `params` object, see ADR-004 | NSS residuals by tenor (cheap/rich) or PCA-neutral fly weights |
| 14 | `get_curve_spreads` | `Curve.zero_rate` | `session_id`, curve, segments | spreads in bp (Ticket T10b) |
| 15 | `price_trade` | `products.make_*`, `pv_eur` | `session_id`, `product`, `maturity`, `direction` + that product's fields, flat | `trade_id`, `pv_eur`, break-even rate or spread, warnings, coupons on request |
| 16 | `compute_trade_risk` | `products.risk_summary`, `key_rate_ladder`, `vega_ladder` | `session_id`, `trade_id`, `include_ladder` | DV01, vega, correlation in EUR; top 8 buckets on request |
| 17 | `run_trade_scenario` | `products.scenario_breakdown` | `session_id`, `trade_id`, parallel / slope / vol / correlation moves | P&L in EUR, total and by driver |

Tools 15-17: [ADR-008](docs/decisions/ADR-008-whole-trades-and-public-data.md).

Notes for the implementer:
- Tool 10 is the only genuinely new engineering (the scenario engine). Reuse the
  bump-and-reprice machinery pattern from `risk/delta.py`. Vol cube model: sticky ATM
  normal vol. Every grid node's forward is recomputed from the re-bootstrapped scenario
  curves (`forward_swap_rate`); alpha is then re-anchored (`alpha_from_atm`) so the node's
  ATM normal vol lands on parent_atm + `vol_shift_bp` (0 if omitted) — a full smile
  recalibration per scenario is wasteful, so beta/rho/nu are carried over from the parent
  unchanged (document this approximation in the tool docstring — the agent should be able
  to state it as a caveat). `cube_fit_error_bp` is always returned (not just when
  `vol_shift_bp` is given).
- Tool 7/8: `rho` is a required input by design — the agent must either get it from the user,
  solve it from a premium (tool 9), or state the assumption explicitly. Eval cases test this.

---

## 5. Agent loop specification

### 5.1 Loop contract (`core/loop.py`)

```
run(query, session_hint, budget) -> RunResult{note: DeskNote, trace: RunTrace, cost: Cost}
```

1. Assemble messages: system prompt (cached) + tool schemas (cached) + user query.
2. Call Messages API. On `tool_use` blocks: dispatch through the registry, append
   `tool_result` blocks (multiple tool calls in one turn are dispatched in order).
3. Trace every event (§7). Enforce budgets before each API call.
4. On `end_turn`: parse the final block into `DeskNote` (§5.4). If parsing fails, one
   repair round-trip max ("your output did not match the schema: <errors>").
5. Return note + trace.

Retries: exponential backoff on 429/5xx (max 3). Tool exceptions become `ToolError` results,
never crash the loop.

### 5.2 System prompt v1 — required content (author it as `prompts/system_v1.md`)

- Identity: research assistant on a EUR rates desk; produces analysis, not trade instructions.
- **The provenance rule**: "Every number in your final note must come from a tool result in
  this conversation. You must not perform arithmetic yourself beyond trivial restatement
  (sign, rounding). If you need a derived quantity, find the tool that computes it or state
  that it is unavailable."
- Planning discipline: restate the task, list needed quantities, then call tools; prefer
  fewest calls; batch independent lookups in one turn.
- Assumption policy: if `rho`, expiry, or notional is unspecified — choose the desk-standard
  default, **flag it in `assumptions`**, and proceed (don't stall on clarifying questions in v1).
- Error recovery: read `ToolError.hint`, adjust, retry once; else report the limitation.
- Output: emit the `DeskNote` JSON schema exactly (schema included in the prompt).

### 5.3 Prompt versioning

Prompts are immutable files (`system_v1.md`, `system_v2.md`, …) + `CHANGELOG.md` explaining
each change and the eval delta it produced. The trace records the prompt version. **A prompt
change without an eval run is a violation of `CLAUDE.md`.**

### 5.4 Output contract — `DeskNote` (pydantic)

```python
class NumberedClaim(BaseModel):
    label: str          # "CMS 30Y forward (5Y expiry)"
    value: float
    unit: Literal["pct", "bp", "ratio", "eur"]
    source_tool_call: str   # tracer id, e.g. "call_7"

class DeskNote(BaseModel):
    title: str
    thesis: str                      # 2–3 sentence answer to the question
    key_numbers: list[NumberedClaim] # every figure cited in prose must appear here
    analysis: str                    # markdown body
    assumptions: list[str]
    caveats: list[str]               # model limitations (e.g. cube not recalibrated in scenario)
    tool_trajectory: list[str]       # ordered tool names, filled by the loop not the model
```

The CLI renders this to a clean Markdown note. `source_tool_call` is what makes the
provenance grader (§6.3) mechanical.

---

## 6. Evaluation harness specification

### 6.1 Case schema (`evals/cases/*.yaml`)

```yaml
id: steepener_bull_steepen_25bp
tags: [pricing, scenario, core]
query: >
  Reprice the 5Y-expiry CMS 30Y-2Y capped steepener (leverage 4, floor 0%, cap 6%,
  rho 0.75) under a bull-steepening scenario: 2Y down 25bp, 30Y unchanged.
  Is the coupon higher or lower than base, and why?
ground_truth:
  numeric:
    - label_match: "base.*coupon"        # regex over NumberedClaim.label
      expected: {source: fixture, key: base_coupon_pct}
      tolerance_abs: 0.02                # in the claim's unit
    - label_match: "scenario.*coupon"
      expected: {source: fixture, key: scn_coupon_pct}
      tolerance_abs: 0.02
  trajectory:
    must_call: [create_market_session, compute_cms_forward, run_curve_scenario, price_steepener_coupon]
    must_call_counts: {price_steepener_coupon: 2}   # base AND scenario
    must_not_call: []
  qualitative:
    rubric: >
      The note must explain the direction of the coupon change via the CMS spread widening
      and mention any convexity/vol caveat. Score 0-2.
    min_score: 1
```

Ground-truth numbers come from **fixtures computed directly with eurates** (a script
`evals/fixtures/build.py` regenerates them; committed as JSON). The agent and the fixtures
share the same library, so tolerance tests "did the agent drive the tools correctly", which
is exactly the skill under test.

### 6.2 Case portfolio (~40 cases, build incrementally)

| Tag | # | Examples |
|---|---|---|
| `lookup` | 6 | zero rates, forward swap rates, ATM vols, SABR params |
| `pricing` | 8 | CMS forwards, spread options (both methods), coupon, implied rho |
| `scenario` | 8 | parallel shifts, steepening/flattening, vol bump, chained scenarios |
| `risk` | 5 | key-rate DV01 of a swap and of the steepener, parallel DV01 |
| `rv` | 5 | carry/roll comparisons, NSS cheap/rich, PCA fly |
| `robustness` | 5 | ambiguous queries (missing rho → assumption flagged), impossible asks (must refuse to invent), tool-error recovery |
| `adversarial` | 3 | queries inviting mental arithmetic ("just estimate it") — provenance must hold |

### 6.3 Graders (in priority order — mostly deterministic)

1. **Numeric grader** (no API): match `NumberedClaim`s against fixtures within tolerance.
2. **Trajectory grader** (no API): check `must_call` / counts / ordering constraints on the trace.
3. **Provenance grader** (no API): extract all numbers from `analysis` prose (regex + unit
   normalization); each must correspond to a `key_numbers` entry whose `source_tool_call`
   exists in the trace with a matching value (D1). D1.1 (Ticket T10c, decided after auditing
   `evals/runs/20260711T143940Z`): a number is also supported if it equals, to rounding
   tolerance, the DIFFERENCE of exactly two `key_numbers` values of the same unit (converting
   that difference by the fixed pct/bp factor if the note expressed it in the other unit) --
   e.g. "the coupon rises ~90bp" when `key_numbers` has a base and a scenario coupon 90bp
   apart. Deliberately narrow: subtraction of exactly two terms only. Products, ratios, and
   sums of more than two terms stay forbidden and still fail as `unsupported_number` (the
   canonical "4 x 0.389% = 1.556%" case in `evals/graders/provenance.py`'s docstring is a
   product, not a difference, and is not affected by D1.1). Classified separately
   (`matched_derived_delta` in `classify_numbers`/`--provenance-debug`) from a plain
   restatement, with its own counted line in the grader's `details`, so a report reader can
   see how much of a case's provenance score comes from the new rule versus a direct match.
4. **Rubric grader** (Haiku, only for cases with a `qualitative` block): pass/score the
   narrative. Keep it last and cheap.

### 6.4 Runner & CI

- `python -m evals.run --tags core --mode live|batch --model sonnet` → per-case results +
  `report.md` scorecard (accuracy by tag, cost, latency, regression vs last committed scorecard).
- CI (`ci.yml`): always run unit tests + grader unit tests (fixtures, no API). Run the
  `core`-tagged eval subset in batch mode on PRs labeled `run-evals` only (no scheduled run).
  Fail CI if any success criterion of §1.5 regresses by more than 2 points.
- Scorecards are committed (`evals/scorecards/YYYY-MM-DD_<prompt>_<model>.md`) — the
  historical series is itself an interview artifact.

---

## 7. Observability

Trace = one JSONL file per run. Event types: `run_start` (query, prompt version, model,
budgets), `llm_call` (input/output tokens, cache hit tokens, cost, latency), `tool_call`
(name, args, result summary, compute_ms, error?), `run_end` (status, totals, **and the run's
persisted outcome**: the full `DeskNote` when `status="ok"`, or the plain-text answer when
`status="out_of_scope"` -- added Ticket T9c so a trace file alone is sufficient to re-grade a
run afterward with no live API call, e.g. `python -m evals.run --regrade DIR`).

`tracing/viewer.py` (Streamlit): pick a run → timeline of events, cumulative cost curve,
tool latency table, final note side-by-side with its claims-to-calls mapping. Reuse your
existing Streamlit fluency; keep it under ~200 lines.

Cost accounting: token prices live in one `pricing.py` map with a source URL and a
last-checked date (prices change; verify at https://docs.claude.com before demoing numbers).

---

## 8. Phase 2 (explicitly deferred, documented for the roadmap section of the README)

1. **MCP server**: expose the registry over MCP stdio so the toolpack plugs into Claude Code /
   Claude Desktop directly (`docs: https://docs.claude.com` → MCP). High demo value, ~1 day
   once the registry exists, because the registry was designed transport-agnostic.
2. **voltlib toolpack**: second domain plugged into the same core — the proof of the
   domain-agnostic claim.
3. Disk-cached sessions; QuantLib cross-checks as an eval grader; a "compare two structures"
   composite tool.
4. `pca_butterfly` needs a synthetic curve-history generator (panel of curve changes over
   time, analogous to `generate_rate_history`) -- deferred, not required for v1 evals.

---

## 9. Execution plan — tickets for Claude Code

Conventions: one ticket = one branch = one PR. A ticket is DONE only when its acceptance
criteria pass locally (`pytest -q` + any specified command) and `CLAUDE.md` rules are
respected. Suggested order is dependency order. Standard prompt template:

> You are implementing ticket T<N> of deskagent. Read CLAUDE.md and BLUEPRINT.md §<refs>
> first. Implement exactly the scope below; do not touch other areas. Write unit tests
> alongside. When done, run `pytest -q` and show me the output plus a summary of files
> changed and any deviations from the spec with justification.

---

**T0 — eurates repo hygiene** *(in the eurates repo, not deskagent — do this by hand, 5 min)*
Scope: remove `.venv/` and `eurates.egg-info/` from the repo; extend `.gitignore`; verify
`pip install -e . && pytest` still passes from a clean clone.

Option A — minimum fix (removes files from HEAD; history keeps them but nobody browses it):

```bash
cd eurates
git rm -r --cached .venv eurates.egg-info
printf '.venv/\n*.egg-info/\n__pycache__/\n.pytest_cache/\n' >> .gitignore
git add .gitignore
git commit -m "chore: remove committed virtualenv and build artifacts"
git push
```

Option B — full clean (also shrinks clone size by rewriting history; safe on a solo repo,
requires a force-push):

```bash
pip install git-filter-repo
cd eurates
git filter-repo --invert-paths --path .venv --path eurates.egg-info --force
git remote add origin https://github.com/Nejad-brr/eurates.git   # filter-repo drops the remote
git push --force origin main
```

Recommendation: Option B — the repo is young and personal, and the ~8,700 junk files bloat
every clone forever under Option A. After either option, re-clone into a temp dir and check:
`git clone <url> /tmp/e && cd /tmp/e && pip install -e . && pytest -q`.
Acceptance: fresh clone contains no venv/egg-info; the 55 tests pass; README quickstart
duplicate line removed.

**T1 — Skeleton & registry core**
Scope: repo scaffold per §2; `registry/base.py` (Tool protocol: name, description,
`Input`/`Output` pydantic models, `run()`, `to_anthropic()` schema export) and
`registry/registry.py` (register, dispatch by name with validation, structured `ToolError`).
No eurates imports yet — include a `dummy_echo` tool for tests.
Acceptance: `pytest tests/test_registry.py`; schema export matches the Messages API tools
format; invalid args produce `ToolError(code="VALIDATION")`, never an exception.

**T2 — MarketSession store + tools 1–2**
Scope: §4.1 store; `create_market_session` (synthetic path only; csv stub raising a clean
`ToolError(code="NOT_IMPLEMENTED")`), `describe_session`.
Acceptance: creating a session bootstraps both curves + cube once; second tool call on the
same session does zero rebuild (assert via a build counter); reprice error reported < 0.01 bp.

**T3 — Curve & vol tools (3, 4, 5)**
Acceptance: values equal direct eurates calls to 1e-10 in unit tests; outputs are compact
(≤ 12 tenors enforced); unit conventions per §4.2 respected in field names.

**T4 — CMS tools (6, 7, 8, 9)**
Acceptance: reproduce the numbers of `examples/03_cms_steepener.py` (CMS forwards, coupon at
rho 0.75, implied rho from 60 bp) within 1e-8; `rho` outside [-1, 1] → `ToolError`.

**T5 — Scenario engine + tool 10**
Scope: quote-bump → re-bootstrap; vol cube rebuilt sticky-ATM — every grid node's forward
is recomputed on the re-bootstrapped curves (`forward_swap_rate`) and alpha is re-anchored
via `alpha_from_atm` to hit parent_atm + `vol_shift_bp` (0 if omitted); beta/rho/nu carried
from parent unchanged; derived session lineage.
Acceptance: parallel +100bp shifts zero rates ~+100bp across the curve; a parallel +50bp
shift moves a cube node's embedded forward by ~+50bp; ATM vol read back via `get_smile` on
a scenario without `vol_shift_bp` matches the parent's (sticky-ATM preservation); with
`vol_shift_bp` the ATM vol moves by that amount; derived sessions immutable and
independently addressable; the remaining approximation (beta/rho/nu never refit) is
documented in the docstring; unit tests for a steepening shift (2Y only) verifying the 30Y
leg's outright forward is untouched; a genuine bear-steepener (2Y down, 30Y up, no
`vol_shift_bp`) moves the CMS 30Y-2Y steepener coupon in the expected direction with a
real (>1bp) magnitude; and — pinned separately as a locality regression guard — a 2Y-only
bump alone leaves a 5Y-expiry steepener coupon nearly unchanged, since both its CMS legs
are forward-starting past 5Y and the 2Y pillar barely reaches that segment.

**T6 — Risk & RV tools (11, 12, 13)**
Acceptance: DV01 matches direct `key_rate_dv01` calls; carry/roll matches `rv.carry`;
NSS residuals mode returns per-tenor cheap/rich in bp.

**T7 — Agent loop + system prompt v1 + DeskNote**
Scope: §5 complete, incl. prompt caching headers, budgets, retry policy, DeskNote parsing
with one repair round.
Acceptance: mocked-API unit tests for the loop mechanics (tool dispatch, budget abort,
repair path); one live smoke test behind `RUN_LIVE=1` answering the steepener base-pricing
query end-to-end with a valid DeskNote.

**T8 — Tracer + CLI**
Acceptance: every live run writes a complete JSONL trace; `deskagent ask "…"` renders the
note as Markdown; cost totals within 5% of the API-reported usage.

**T9 — Eval harness: schema, fixtures, deterministic graders**
Scope: §6.1 loader, `fixtures/build.py`, numeric + trajectory + provenance graders with
their own unit tests (graders are code; they get tested like code). 10 `lookup`/`pricing`
cases authored.
Acceptance: `python -m evals.run --tags lookup --mode live` produces a scorecard; provenance
grader catches a deliberately planted unsupported number in a test fixture.

**T10 — Full case portfolio + rubric grader + batch mode + CI**
Acceptance: ~40 cases per §6.2; batch-mode run completes; `ci.yml` green with the gating
logic of §6.4; first committed scorecard. Portfolio must include a `scenario`-tagged case
where the agent is asked to explain why bumping the spot 2Y pillar barely moves a 5Y-expiry
steepener coupon, and which pillars *do* move it (T5b's forward-segment-locality finding) —
a reasoning check the numeric/trajectory graders can't cover on their own.

**T11 — Trace viewer + README + demo**
Scope: Streamlit viewer (§7); README with architecture diagram, scorecard headline, honest
limitations section; 2-minute demo script (base price → scenario → implied rho → note).
Acceptance: viewer renders any trace from T8+; README reviewed against §1.2 (the thesis must
be the first thing a reader sees).

**T12 — ADRs & design writeup**
Scope: `docs/decisions/ADR-001-single-agent.md`, `ADR-002-model-routing.md`,
`ADR-003-provenance-rule.md` — each ≤ 1 page: context, options, decision, eval evidence.
Acceptance: each ADR cites at least one scorecard number.

Estimated calendar (part-time alongside the internship): T0–T4 ≈ 2 weeks, T5–T8 ≈ 2 weeks,
T9–T12 ≈ 2–3 weeks. No deadline pressure — quality gates over speed.

---

## 10. Risks & mitigations

| Risk | Mitigation |
|---|---|
| Agent "does math in its head" despite prompting | Provenance grader (§6.3) makes it measurable; adversarial eval tag targets it |
| Scenario recalibration correctness | T5 unit tests pin curve behavior; approximation surfaced as a caveat in notes |
| Eval overfitting (tuning prompts to the suite) | Hold out 5 cases never used during prompt iteration; report both scores |
| API cost creep during development | Budgets on by default; batch evals; mocked-API tests for loop work |
| Scope creep (RAG, live data, multi-agent) | §1.4 non-goals are contractual; changes require an ADR |
