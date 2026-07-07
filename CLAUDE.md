# CLAUDE.md — deskagent

Instructions for coding agents working in this repository. These rules are binding.
The authoritative specification is `BLUEPRINT.md`; when in doubt, the blueprint wins.
If the blueprint is ambiguous or wrong, STOP and ask — do not improvise architecture.

## Project in one paragraph

`deskagent` is an LLM agent that answers rates-desk questions by orchestrating the
`eurates` pricing library through typed tools. The LLM never computes numbers itself:
all arithmetic happens in tested library code, and every figure in the final note must
be traceable to a tool call in the run trace. The eval harness enforces this.

## Hard rules

1. **Scope discipline.** Implement only the ticket you were given. Do not refactor
   unrelated code, do not add features "while you're at it", do not touch other tickets'
   areas. If you believe an out-of-scope change is necessary, list it in your summary
   instead of doing it.
2. **Never edit a versioned prompt in place.** `deskagent/prompts/system_vN.md` files are
   immutable. Changes = new file `system_vN+1.md` + entry in `prompts/CHANGELOG.md`.
   A prompt change without a corresponding eval run noted in the changelog is a violation.
3. **No API calls in unit tests.** Tests under `tests/` must run offline (mock the
   Anthropic client). Live tests are gated behind `RUN_LIVE=1` and marked
   `@pytest.mark.live`. Eval runs are launched explicitly via `python -m evals.run`,
   never as a side effect of pytest.
4. **Pydantic everywhere at boundaries.** Tool inputs/outputs, DeskNote, eval cases:
   pydantic v2 models with `extra="forbid"`. No raw dicts crossing module boundaries.
5. **Units in field names.** `_pct`, `_bp`, `_years`, `_ms`. A bare `float rate` is a
   review-blocking defect. Tenors/expiries are strings like `"2Y"`, `"30Y"` (eurates
   convention).
6. **Structured errors.** Tools return `ToolError(code, message, hint)`; they never let
   exceptions escape into the agent loop. Every `ToolError` needs a `hint` that tells the
   agent what to try instead.
7. **Compact tool outputs.** Tool results go into the model's context and cost tokens.
   Return the numbers that answer the request, not data dumps. Any list output must have
   an enforced max length.
8. **No secrets, no licensed data.** API keys come from `ANTHROPIC_API_KEY` env var only.
   Market data is synthetic (`eurates.data.synthetic`) or local CSVs under gitignored
   paths. Never commit real terminal exports, keys, `.venv/`, or build artifacts.
9. **Determinism where possible.** Anything used as eval ground truth must be reproducible:
   fixed seeds, fixed valuation dates, fixtures regenerated only via
   `evals/fixtures/build.py`.
10. **Cost consciousness.** Prompt caching stays enabled; budgets in `core/budget.py` are
    not to be raised to make a test pass. If a budget blocks a legitimate case, flag it.

## Definition of done (every ticket)

- Acceptance criteria of the ticket (see `BLUEPRINT.md` §9) demonstrably pass.
- `pytest -q` green locally; new code has unit tests in the same PR.
- `ruff check .` and `ruff format --check .` pass.
- Public functions/classes have docstrings; tool docstrings follow §4.2 of the blueprint
  (they are prompts — write them for the model: purpose, when to use, when NOT to use,
  one worked example).
- Your final summary lists: files changed, deviations from the spec (with justification),
  and anything you noticed that the spec should address.

## Code conventions

- Python ≥ 3.11, type hints everywhere, `from __future__ import annotations` not needed.
- Formatting/linting: ruff (config in `pyproject.toml`). Line length 100.
- Imports: stdlib / third-party / local, separated. No wildcard imports.
- Logging via `structlog` or stdlib logging — never `print` outside the CLI layer.
- Keep modules under ~300 lines; split rather than grow.

## Repository map (see BLUEPRINT.md §2 for full detail)

- `deskagent/core/` — agent loop, LLM client wrapper, budgets, schemas. Domain-agnostic:
  **no eurates imports allowed here** (enforce with a test).
- `deskagent/registry/` — tool protocol + dispatch. Domain-agnostic as well.
- `deskagent/toolpacks/eurates_pack/` — the only place that imports eurates.
- `deskagent/prompts/` — versioned system prompts + changelog.
- `deskagent/tracing/` — JSONL tracer + Streamlit viewer.
- `evals/` — cases (YAML), fixtures, graders, runner. Graders are tested code.
- `tests/` — offline unit tests only.

## Commands

```bash
pip install -e ".[dev]"
pytest -q                                   # offline suite
RUN_LIVE=1 pytest -q -m live                # smoke tests (costs money — ask first)
python -m evals.run --tags core --mode batch
deskagent ask "Price the 5Y CMS 30Y-2Y steepener, rho 0.75" --trace runs/demo.jsonl
streamlit run deskagent/tracing/viewer.py
```

## When you are unsure

Prefer asking over guessing for: architecture deviations, new dependencies, changes to
tool schemas (they are a public contract with the eval suite), anything touching cost
controls. For small implementation details, decide, document the choice in your summary,
and move on.
