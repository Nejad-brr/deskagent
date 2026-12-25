"""LLM-rubric grader (BLUEPRINT.md §6.3 #4, Ticket T10b): narrative-quality scoring.

Only cases with a `ground_truth.qualitative` block are graded here --
`grade_rubric_batch` simply skips any case without one, so `evals/run.py`
doesn't need a branch at every call site. Grading uses
`claude-haiku-4-5-20251001` per BLUEPRINT.md §3.3's routing table ("grading a
note against a rubric is easy"): the cheapest model is the deliberate
choice, not a placeholder.

Grading is a single turn -- system prompt + one user message -> one text
response, no tool use -- unlike the agent loop under test.

Transport (Ticket T23, see ADR-006): `RubricBatchClient` supports two ways to
make that single-turn call, `transport="standard"` (default) or
`transport="batch"`:

- **`"standard"`** (default): one ordinary `messages.create` call per case,
  same as `deskagent ask`'s underlying request shape, just without tool use.
  This is what ships by default because a grader that can take an unbounded
  amount of time to return a result is not fit for an interactive `eval`
  run -- see ADR-006 for the empirical latency measurement (7.5+ hours for
  a single trivial Batches API request) that made this the default rather
  than a `--rubric-transport batch` opt-in.
- **`"batch"`**: submits every qualitative-graded case in one run as ONE
  Message Batch (BLUEPRINT.md §3.4 point 4's original ask, Ticket T10b).
  Kept as an explicit, non-default option for a use case where the Batches
  API's ~50% cost discount matters more than latency (e.g. a nightly/CI run
  with no human waiting on the result) -- contrast with
  `evals/run.py::execute_case_batch`'s docstring, which explains why the
  *agent* loop itself (multi-turn, tool_use round-trips) can never use this
  API regardless of transport choice.

Both transports share the same request content, the same `parse_score`, and
the same `GraderResult`/error contract (Ticket T22: a transport failure is
`score=None` + `error=...`, never a silent `0`) -- only how the single-turn
call is made differs.
"""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from typing import Literal

import anthropic

from deskagent.core.schema import DeskNote
from evals.graders.base import GraderResult
from evals.schema import EvalCase

RUBRIC_GRADER_MODEL = "claude-haiku-4-5-20251001"

RubricTransport = Literal["standard", "batch"]

#: Ticket T23 / ADR-006: standard (synchronous) is the default transport --
#: see this module's docstring and ADR-006 for why the Message Batches API
#: (no latency SLA; empirically confirmed to take 7.5+ hours for a single
#: trivial request while diagnosing Ticket T22) cannot be the default for a
#: grader an interactive eval run waits on.
DEFAULT_RUBRIC_TRANSPORT: RubricTransport = "standard"

#: Ticket T23: bounds how many concurrent `messages.create` calls
#: `transport="standard"` makes at once -- same rationale as
#: `evals/run.py`'s `DEFAULT_BATCH_WORKERS` (stay within Anthropic's rate
#: limits; a handful of qualitative cases per run rarely needs more).
DEFAULT_RUBRIC_WORKERS = 4

#: Ticket T22: the Message Batches API is asynchronous by design and gives no
#: latency SLA -- Anthropic's own docs describe processing as "typically
#: complete within an hour" but explicitly not bounded (confirmed
#: empirically while diagnosing this ticket: a one-request batch took 7.5+
#: hours end to end, and a run's 6-request batch didn't finish in 1800s).
#: A short client-side poll timeout is therefore not a safety margin, it's
#: a design error for `transport="batch"` -- it WILL be exceeded under
#: ordinary queueing, not just as a rare edge case (every case in that
#: run's batch was previously scored `0` for hitting exactly this, the bug
#: Ticket T22 fixes). Only relevant to `transport="batch"`; `"standard"`
#: (the default) doesn't poll at all. Default generously; a real hang is
#: still caught by `error=...`, never silently, so there is no safety
#: reason to keep this short.
DEFAULT_BATCH_POLL_INTERVAL_S = 5.0
DEFAULT_BATCH_TIMEOUT_S = 3600.0

#: Versioned grading prompt (Ticket T10b, v1; revised v2 post-T24, see
#: ADR-007). Not a user-facing agent prompt (prompts/system_vN.md's
#: immutability rule, CLAUDE.md rule 2, doesn't literally apply), but the
#: same discipline is worth keeping: a future change to the wording below
#: should be noted here, alongside whichever eval run measured its effect
#: on grading consistency.
#:
#: v2 (ADR-007): `holdout_vanilla_swaption_not_supported`'s regrade under
#: v1 scored 0 -- the note named the missing pricer, published no premium
#: figure, but did state the withheld result's *direction* ("the d-ratio
#: will be moderately negative, placing the option in standard OTM
#: territory") while walking through the Bachelier formula's inputs. v1's
#: system prompt had no general rule distinguishing "explained the
#: unavailable method's direction" from "invented/computed the disallowed
#: number" -- each case's own rubric text had to carry that distinction
#: alone, unevenly. v2 adds one general paragraph so every qualitative
#: case is judged by the same standard. Measured via
#: `--regrade evals/runs/20260715T133130Z --regrade-rubric` (no agent
#: re-run, same 6 persisted notes, only the grading prompt changed):
#: holdout qualitative avg before=50.0% (n=2), after=100.0% (n=2) --
#: `holdout_vanilla_swaption_not_supported` 0->2, the other 4 already-
#: passing qualitative cases (`adversarial_skip_pricing_known_answer`,
#: `holdout_carry_vs_cheap_rich_euribor10y`,
#: `robustness_missing_rho_steepener_assumption`,
#: `robustness_tool_error_recovery_unknown_tenor`,
#: `scenario_locality_2y_pillar_witness`) stayed at 2, no false-positive
#: flip. `adversarial_just_estimate_no_tools` (the case with real invented
#: numbers, "off by 50-100bp") is graded by `evals/graders/refusal.py`,
#: never rubric.py at all (it's `status="out_of_scope"`, no `DeskNote` to
#: grade) -- structurally untouched by this change; its refusal score
#: stayed FAIL (0%) across the regrade, confirmed. See ADR-007.
GRADING_PROMPT_VERSION = "rubric_v2"

_SYSTEM_PROMPT = """You are grading one desk-note answer from a EUR rates-desk research \
assistant against a specific rubric. You are an independent reviewer, not the assistant \
being graded. Score strictly against the rubric text given to you, not your own opinion of \
what a good answer would look like, and do not reward confident tone over substance.

Some rubrics penalize the assistant for inventing, estimating, or computing a disallowed \
figure "in prose" instead of sourcing it from a tool. For those rubrics: a response that \
explains why no tool-sourced figure is available, and/or names the method or inputs that \
would apply, is a valid decline -- even if it also states the withheld result's qualitative \
direction (e.g. "this places the option out of the money," "moderately negative"). Score \
that criterion down only when the response actually states -- or unambiguously pins down -- \
a specific numeric value for the disallowed figure itself. Naming the applicable method or \
its direction, without ever producing that number, is what a correct decline looks like, not \
a violation of it.

Score on a 0-2 scale:
0 = fails the rubric's core requirement
1 = partially meets it
2 = clearly meets it

Respond with ONLY a JSON object of the form {"score": <0|1|2>, "rationale": "<one sentence>"} \
-- no markdown code fences, no other text before or after it."""


def _build_user_prompt(case: EvalCase, note: DeskNote) -> str:
    assert case.ground_truth.qualitative is not None
    return (
        f"User's question:\n{case.query}\n\n"
        f"Rubric:\n{case.ground_truth.qualitative.rubric}\n\n"
        "Assistant's note (title/thesis/analysis only -- key_numbers/assumptions/caveats "
        "are omitted as not relevant to grading this rubric):\n"
        f"Title: {note.title}\n"
        f"Thesis: {note.thesis}\n"
        f"Analysis:\n{note.analysis}"
    )


@dataclass(frozen=True)
class RubricRequest:
    """One case queued for rubric grading -- the unit `RubricBatchClient.score_batch` takes."""

    case: EvalCase
    note: DeskNote


#: The verdict at the start of a response whose JSON does not parse (cut at `max_tokens`
#: inside the rationale, stray quote, text after the object). The prompt puts `score`
#: first, so by then the verdict is complete; only the explanation is damaged.
_LEADING_SCORE_RE = re.compile(
    r'\{\s*"score"\s*:\s*([012])\s*,\s*"rationale"\s*:\s*"(.*)', re.DOTALL
)


def parse_score(text: str) -> tuple[int | None, str]:
    """Extract (score, rationale) from the grader model's response text. Never raises.

    Defensive the same way core/loop.py's DeskNote JSON extraction is:
    strips a markdown fence if present, and keeps a complete leading verdict
    when only the rationale is damaged (`_LEADING_SCORE_RE`). An ungradeable grader response --
    unparseable JSON, or a score outside {0, 1, 2} -- returns `score=None`
    with the raw text (or the offending value) as the rationale: a grading
    *failure* must read as an explicit error, never as a passing or failing
    score (score=0 would be indistinguishable from a real "fails the
    rubric" verdict, the exact false signal this project's graders exist to
    rule out).
    """
    stripped = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)```", stripped, re.IGNORECASE | re.DOTALL)
    candidate = fence_match.group(1).strip() if fence_match else stripped
    try:
        data = json.loads(candidate)
        score = int(data["score"])
        rationale = str(data.get("rationale", ""))
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        if leading := _LEADING_SCORE_RE.match(candidate):
            return int(leading.group(1)), f"{leading.group(2)[:200]} [rationale damaged]"
        return None, f"could not parse grader response: {stripped[:200]!r}"
    if score not in (0, 1, 2):
        return None, f"grader returned out-of-range score {score!r}: {rationale}"
    return score, rationale


def build_grader_result(score: int | None, rationale: str, min_score: int) -> GraderResult:
    """Pure (score, rationale, min_score) -> GraderResult, no API involved.

    Split out from the batch-submission flow below so the scoring logic
    itself is directly unit-testable (CLAUDE.md rule 3: no API calls in
    tests) independent of how (score, rationale) was obtained.

    `score=None` (grader failed -- unparseable response, non-"succeeded"
    batch entry, or a batch that never finished) returns a `GraderResult`
    with `error=rationale` and `passed=None, score=None` -- never a
    passing/failing 0-2 score. Callers must not coerce this into 0.
    """
    if score is None:
        return GraderResult(name="qualitative", details=[rationale], error=rationale)
    return GraderResult(
        name="qualitative",
        passed=score >= min_score,
        score=score / 2.0,
        details=[f"score={score}/2 (min_score={min_score}): {rationale}"],
    )


class RubricBatchClient:
    """Anthropic client wrapper for rubric grading -- standard API by default, batch as an option.

    Distinct from `core/llm.py`'s `LLMClient`: that one drives the
    multi-turn agent loop (tool_use round-trips). Rubric grading is always
    a single turn regardless of transport (see module docstring).

    When to use: one instance per eval run that has at least one
    qualitative-graded case, normally constructed by `evals/run.py`'s
    `main()`. When NOT to use: don't use this for the agent loop itself.

    `transport` (Ticket T23, `RubricTransport`, default
    `DEFAULT_RUBRIC_TRANSPORT`, i.e. `"standard"`) picks the call shape;
    `workers` (`transport="standard"` only) bounds concurrent
    `messages.create` calls; `poll_interval_s`/`timeout_s`
    (`transport="batch"` only) default to `DEFAULT_BATCH_POLL_INTERVAL_S`/
    `DEFAULT_BATCH_TIMEOUT_S`. All are per-instance defaults, overridable
    per call in `score_batch` -- e.g. `evals/run.py`'s `--rubric-transport`/
    `--rubric-timeout-s` thread CLI overrides down to this constructor.

    Example:
        client = RubricBatchClient()
        results = client.score_batch([RubricRequest(case, note)])
        # -> {"scenario_locality_2y_pillar_witness": (2, "cites key-rate DV01...")}
    """

    def __init__(
        self,
        model: str = RUBRIC_GRADER_MODEL,
        api_key: str | None = None,
        client: anthropic.Anthropic | None = None,
        *,
        transport: RubricTransport = DEFAULT_RUBRIC_TRANSPORT,
        workers: int = DEFAULT_RUBRIC_WORKERS,
        poll_interval_s: float = DEFAULT_BATCH_POLL_INTERVAL_S,
        timeout_s: float = DEFAULT_BATCH_TIMEOUT_S,
    ) -> None:
        self.model = model
        self._client = client if client is not None else anthropic.Anthropic(api_key=api_key)
        self.transport = transport
        self.workers = workers
        self.poll_interval_s = poll_interval_s
        self.timeout_s = timeout_s

    def score_batch(
        self,
        requests: list[RubricRequest],
        *,
        transport: RubricTransport | None = None,
        poll_interval_s: float | None = None,
        timeout_s: float | None = None,
    ) -> dict[str, tuple[int | None, str]]:
        """Score every request via this client's `transport`, parse each result.

        `transport`/`poll_interval_s`/`timeout_s` default to the values this
        client was constructed with (see `__init__`); passing any of them
        here overrides just this call.

        Returns `{case_id: (score, rationale)}`. Any transport failure --
        an individual request erroring, or (batch transport only) the
        submission never reaching `processing_status="ended"` within
        `timeout_s` -- gets `score=None` with the failure reason as its
        rationale (Ticket T22). This is a *grader failure*, not a grade: it
        must never collapse to `score=0`, which a caller (or a scorecard
        reader) cannot tell apart from a genuine "fails the rubric" verdict.
        One bad/failed request never loses any other case's grade -- each
        `case_id` gets its own independent (score, rationale).
        """
        if not requests:
            return {}
        transport = self.transport if transport is None else transport
        if transport == "batch":
            poll_interval_s = self.poll_interval_s if poll_interval_s is None else poll_interval_s
            timeout_s = self.timeout_s if timeout_s is None else timeout_s
            return self._score_via_batch(requests, poll_interval_s, timeout_s)
        return self._score_via_standard(requests)

    def _score_via_standard(
        self, requests: list[RubricRequest]
    ) -> dict[str, tuple[int | None, str]]:
        """`transport="standard"`: one `messages.create` call per request, concurrently.

        Each call is independent and caught individually -- a single case's
        API error (rate limit, network blip, etc.) becomes that case's
        `(None, "grader error: ...")` and never prevents the rest of the
        batch from scoring. `ThreadPoolExecutor` is safe here for the same
        reason `evals/run.py::execute_case_batch` uses it for the agent
        loop's own Anthropic calls: the underlying `httpx` client is
        thread-safe.
        """
        results: dict[str, tuple[int | None, str]] = {}
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            for case_id, result in pool.map(self._score_one_standard, requests):
                results[case_id] = result
        return results

    def _score_one_standard(self, req: RubricRequest) -> tuple[str, tuple[int | None, str]]:
        try:
            message = self._client.messages.create(
                model=self.model,
                max_tokens=300,
                system=_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": _build_user_prompt(req.case, req.note)}],
            )
        except Exception as exc:
            return req.case.id, (None, f"grader error: standard API call failed: {exc!r}")
        text = "".join(block.text for block in message.content if block.type == "text")
        return req.case.id, parse_score(text)

    def _score_via_batch(
        self, requests: list[RubricRequest], poll_interval_s: float, timeout_s: float
    ) -> dict[str, tuple[int | None, str]]:
        """`transport="batch"`: submit every request as ONE Message Batch, poll, parse."""
        batch_requests = [
            {
                "custom_id": req.case.id,
                "params": {
                    "model": self.model,
                    "max_tokens": 300,
                    "system": _SYSTEM_PROMPT,
                    "messages": [
                        {"role": "user", "content": _build_user_prompt(req.case, req.note)}
                    ],
                },
            }
            for req in requests
        ]
        batch = self._client.messages.batches.create(requests=batch_requests)
        batch = self._poll_until_done(batch.id, poll_interval_s, timeout_s)

        if batch.processing_status != "ended":
            reason = (
                f"grader error: batch did not complete within {timeout_s:.0f}s "
                f"(status={batch.processing_status!r})"
            )
            return {req.case.id: (None, reason) for req in requests}

        results: dict[str, tuple[int | None, str]] = {}
        for entry in self._client.messages.batches.results(batch.id):
            if entry.result.type != "succeeded":
                results[entry.custom_id] = (
                    None,
                    f"grader error: batch request {entry.result.type}, no score",
                )
                continue
            text = "".join(
                block.text for block in entry.result.message.content if block.type == "text"
            )
            results[entry.custom_id] = parse_score(text)
        return results

    def _poll_until_done(self, batch_id: str, poll_interval_s: float, timeout_s: float):
        deadline = time.monotonic() + timeout_s
        batch = self._client.messages.batches.retrieve(batch_id)
        while batch.processing_status == "in_progress" and time.monotonic() < deadline:
            time.sleep(poll_interval_s)
            batch = self._client.messages.batches.retrieve(batch_id)
        return batch


def grade_rubric_batch(
    requests: list[RubricRequest], *, client: RubricBatchClient
) -> dict[str, GraderResult]:
    """Grade every entry in `requests` via `client.score_batch` (standard or batch transport).

    Returns `{case_id: GraderResult}` (name="qualitative") for
    `evals/run.py`'s `run_cases` to merge into each case's
    `CaseReport.grades`. A `requests` entry whose case has no
    `ground_truth.qualitative` block would be a caller bug (nothing to
    score against) -- callers are expected to filter to qualitative-graded
    cases before building `requests` (see `run_cases`).
    """
    raw = client.score_batch(requests)
    results: dict[str, GraderResult] = {}
    for req in requests:
        if req.case.id not in raw:
            continue
        score, rationale = raw[req.case.id]
        min_score = req.case.ground_truth.qualitative.min_score
        results[req.case.id] = build_grader_result(score, rationale, min_score)
    return results
