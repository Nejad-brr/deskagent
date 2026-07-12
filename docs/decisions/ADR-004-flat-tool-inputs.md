# ADR-004: No nested discriminated unions in tool `Input` schemas

## Status

Accepted (Ticket T10d).

## Context

Two of the 13 tools originally modeled a "this or that" instrument/mode choice as a
nested, Pydantic-discriminated-union field on `Input`:

- `compute_key_rate_dv01`: `Input.instrument_spec: SwapSpec | SteepenerSpec`
  (`Field(discriminator="kind")`).
- `analyze_rv_curve`: `Input.params: NssFitParams | PcaButterflyParams`
  (`Field(discriminator="mode")`).

Both render, in the JSON Schema handed to the Messages API, as an `instrument_spec`/
`params` property whose value is itself an object with its own `anyOf` shape.

A live eval run (`evals/runs/20260711T143940Z`, Ticket T10c's audit) showed this
failing **systematically**: every one of the 7 affected cases (5 `risk_*` cases
calling `compute_key_rate_dv01`, 2 `rv_nss_*` cases calling `analyze_rv_curve`)
produced **zero successful calls** to the tool in question, out of 6-11 attempts
each. In every attempt, the model sent the nested field as a **JSON string**
(e.g. `"instrument_spec": "{\"kind\": \"swap\", \"curve\": \"euribor6m\", ...}"`)
instead of a native nested object, tripping Pydantic's `model_attributes_type`
check every time:

```
1 validation error for Input
instrument_spec
  Input should be a valid dictionary or object to extract fields from
  [type=model_attributes_type, input_value='{"kind": "swap", "curve"...']
```

The model retried with different string formatting (spaces, no spaces, Python-literal
underscores in numbers) but never switched to sending an actual object. Three of the
five `risk_*` cases then exhausted `max_iterations=12` retrying; the other four
(including both `rv_nss_*` cases) gave an honest "the tool keeps failing, no numbers
to report" note rather than fabricating a result -- correct agent behavior given a
persistently broken tool, but the tool itself was never usable in this run.

## Options considered

1. **Flatten**: `kind`/`mode` plus every variant's fields live at the input's root,
   as siblings of `session_id`. Cross-field requirements ("swap needs curve+maturity,
   not expiry/rho") enforced by a `model_validator(mode="after")` that raises a
   descriptive `ValueError`, surfaced by `ToolRegistry.dispatch` as a
   `ToolError(code="VALIDATION", ...)`.
2. **Prompt/docstring fix only**: keep the nested union, add an explicit instruction
   ("`instrument_spec` must be a JSON object, not a string") to the tool docstring
   and/or system prompt.
3. **Loosen validation**: accept a JSON string for `instrument_spec`/`params` and
   `json.loads` it server-side before validating.

Option 2 was rejected: the existing docstring's `Example` already showed a native
dict, and the model still stringified it on every one of 7 traces across two
different tools -- there's no evidence a stronger instruction would change this
behavior, and it leaves the failure mode live for every *future* tool that reaches
for a nested union out of habit. Option 3 was rejected because it treats the symptom,
not the schema: it would work for this exact failure shape but does nothing to
prevent the next nested-union tool from hitting it, and silently accepting
malformed-but-parseable input is the kind of implicit leniency CLAUDE.md's "Pydantic
everywhere at boundaries" rule exists to avoid.

## Decision

**Option 1: flatten.** `compute_key_rate_dv01.Input` and `analyze_rv_curve.Input` no
longer nest a discriminated union. `Output` may still nest a variant object freely
(e.g. `ComputeKeyRateDV01.Output.instrument_spec: SwapSpec | SteepenerSpec`) --
nesting only ever failed on the *input* side, because that is the side the model has
to *construct*; a nested `Output` field is only ever *read*, so it costs nothing and
keeps the returned data well-typed.

**General rule for future tools** (added to BLUEPRINT.md §4.2): a tool `Input` never
nests a discriminated union. A variant field ("this kind of thing or that kind of
thing") is modeled as `kind: Literal[...]` (or `mode: Literal[...]`) plus every
variant's fields flat at the input's root, each variant-specific field typed
`X | None = None`, cross-validated by one `model_validator(mode="after")` that raises
a `ValueError` naming exactly which fields are missing or don't belong for the given
`kind` -- since a plain JSON Schema `anyOf`/`oneOf` can't express "these fields go
together" on its own, that validator's error message is the primary defense, so it
must be written for the model reading it, not just for a human debugging a test
failure. Every tool docstring showing a variant input includes a complete example
JSON object for *each* variant, not just a prose description -- BLUEPRINT.md §4.2's
"one worked example" convention now means "one complete input JSON per branch" for
any tool with a `kind`/`mode` field.

## Eval evidence

- Root-cause audit: `evals/runs/20260711T143940Z` -- 7/7 affected cases showed
  0 successful calls to the nested-union tool, 100% consistent
  `model_attributes_type` string-serialization failure (see T10c's summary and the
  per-case YAML comments in `evals/cases/risk_*.yaml` / `rv_nss_*.yaml`).
- Fix validation: the 9 cases directly affected by this root cause (5 `risk_*`,
  2 `rv_nss_*`, `scenario_locality_2y_pillar_witness`, plus the unrelated
  `pricing_steepener_coupon_decomposition_witness` P4 budget check) were re-run live
  after the flatten -- see `evals/scorecards/2026-07-11_baseline_v2_full.md`'s
  methodology section for the exact run directory and per-case before/after.
