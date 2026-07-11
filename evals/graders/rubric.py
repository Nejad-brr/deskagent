"""LLM-rubric grader (BLUEPRINT.md §6.3 #4, Ticket T10b): narrative-quality scoring.

Only cases with a `ground_truth.qualitative` block are graded here --
`grade_rubric_batch` simply skips any case without one, so `evals/run.py`
doesn't need a branch at every call site. Grading uses
`claude-haiku-4-5-20251001` per BLUEPRINT.md §3.3's routing table ("grading a
note against a rubric is easy"): the cheapest model is the deliberate
choice, not a placeholder.

Grading is a single turn -- system prompt + one user message -> one text
response, no tool use -- unlike the agent loop under test. BLUEPRINT.md
§3.4 point 4 asks for the Message Batches API on eval runs; a single-turn
call is exactly the request shape that API supports natively (contrast with
`evals/run.py::execute_case_batch`'s docstring, which explains why the
*agent* loop -- multi-turn, tool_use round-trips -- can't use the same
mechanism). `RubricBatchClient` submits every qualitative-graded case in one
run as ONE Message Batch, so a run with several rubric cases pays for one
batch submission/poll cycle, not one per case.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass

import anthropic

from deskagent.core.schema import DeskNote
from evals.graders.base import GraderResult
from evals.schema import EvalCase

RUBRIC_GRADER_MODEL = "claude-haiku-4-5-20251001"

#: Versioned grading prompt (Ticket T10b, v1). Not a user-facing agent
#: prompt (prompts/system_vN.md's immutability rule, CLAUDE.md rule 2,
#: doesn't literally apply), but the same discipline is worth keeping: a
#: future change to the wording below should be noted here, alongside
#: whichever eval run measured its effect on grading consistency.
GRADING_PROMPT_VERSION = "rubric_v1"

_SYSTEM_PROMPT = """You are grading one desk-note answer from a EUR rates-desk research \
assistant against a specific rubric. You are an independent reviewer, not the assistant \
being graded. Score strictly against the rubric text given to you, not your own opinion of \
what a good answer would look like, and do not reward confident tone over substance.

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


def parse_score(text: str) -> tuple[int, str]:
    """Extract (score, rationale) from the grader model's response text. Never raises.

    Defensive the same way core/loop.py's DeskNote JSON extraction is:
    strips a markdown fence if present, and falls back to score=0 with the
    raw text as the rationale if nothing parses -- an ungradeable grader
    response should read as a grading failure (score 0), not crash the run.
    """
    stripped = text.strip()
    fence_match = re.search(r"```(?:json)?\s*(.*?)```", stripped, re.IGNORECASE | re.DOTALL)
    candidate = fence_match.group(1).strip() if fence_match else stripped
    try:
        data = json.loads(candidate)
        score = int(data["score"])
        rationale = str(data.get("rationale", ""))
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        return 0, f"could not parse grader response: {stripped[:200]!r}"
    if score not in (0, 1, 2):
        return 0, f"grader returned out-of-range score {score!r}: {rationale}"
    return score, rationale


def build_grader_result(score: int, rationale: str, min_score: int) -> GraderResult:
    """Pure (score, rationale, min_score) -> GraderResult, no API involved.

    Split out from the batch-submission flow below so the scoring logic
    itself is directly unit-testable (CLAUDE.md rule 3: no API calls in
    tests) independent of how (score, rationale) was obtained.
    """
    return GraderResult(
        name="qualitative",
        passed=score >= min_score,
        score=score / 2.0,
        details=[f"score={score}/2 (min_score={min_score}): {rationale}"],
    )


class RubricBatchClient:
    """Thin wrapper around the Anthropic Message Batches API for rubric grading.

    Distinct from `core/llm.py`'s `LLMClient`: that one drives the
    multi-turn agent loop (tool_use round-trips), a shape the Message
    Batches API cannot express (see `evals/run.py::execute_case_batch`'s
    docstring). Rubric grading is a single turn, exactly what the Batches
    API is for, so this client uses it directly instead of the worker-pool
    workaround the agent loop needs.

    When to use: one instance per eval run that has at least one
    qualitative-graded case, normally constructed by `evals/run.py`'s
    `main()`. When NOT to use: don't use this for the agent loop itself.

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
    ) -> None:
        self.model = model
        self._client = client if client is not None else anthropic.Anthropic(api_key=api_key)

    def score_batch(
        self,
        requests: list[RubricRequest],
        *,
        poll_interval_s: float = 5.0,
        timeout_s: float = 900.0,
    ) -> dict[str, tuple[int, str]]:
        """Submit every request as one Message Batch, poll to completion, parse each result.

        Returns `{case_id: (score, rationale)}`. A request whose batch
        result errored, was canceled, or expired -- or a batch that never
        reaches `processing_status="ended"` within `timeout_s` -- is
        reported as `score=0` with the failure reason as its rationale
        (same "a grading failure reads as a 0, not a crash" policy as
        `parse_score`), so one bad request never loses every other case's
        grade from the same batch submission.
        """
        if not requests:
            return {}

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
            reason = f"batch did not complete in time: status={batch.processing_status!r}"
            return {req.case.id: (0, reason) for req in requests}

        results: dict[str, tuple[int, str]] = {}
        for entry in self._client.messages.batches.results(batch.id):
            if entry.result.type != "succeeded":
                results[entry.custom_id] = (0, f"batch request {entry.result.type}: no score")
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
    """Grade every entry in `requests` via one Message Batch submission.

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
