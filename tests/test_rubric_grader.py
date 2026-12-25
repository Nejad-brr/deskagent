"""Offline unit tests for evals.graders.rubric (CLAUDE.md rule 3: no API calls).

`RubricBatchClient` is tested against a hand-built fake of the Anthropic
`messages` surface -- both `messages.create` (transport="standard", the
default, Ticket T23) and `messages.batches.*` (transport="batch",
create/retrieve/results) -- never a real client, same "graders are tested
code" discipline as tests/test_graders.py, extended to the one grader that
talks to an API at all (Ticket T10b).
"""

from __future__ import annotations

import functools
from dataclasses import dataclass, field

from deskagent.core.schema import DeskNote
from evals.graders.rubric import (
    _SYSTEM_PROMPT,
    DEFAULT_BATCH_POLL_INTERVAL_S,
    DEFAULT_BATCH_TIMEOUT_S,
    DEFAULT_RUBRIC_TRANSPORT,
    GRADING_PROMPT_VERSION,
    RubricBatchClient,
    RubricRequest,
    build_grader_result,
    grade_rubric_batch,
    parse_score,
)
from evals.schema import EvalCase, GroundTruth, QualitativeCheck


def _case(case_id: str, min_score: int = 1, rubric: str = "must explain X") -> EvalCase:
    return EvalCase(
        id=case_id,
        tags=["scenario"],
        query="Why does the coupon barely move?",
        ground_truth=GroundTruth(qualitative=QualitativeCheck(rubric=rubric, min_score=min_score)),
    )


def _note() -> DeskNote:
    return DeskNote(
        title="t",
        thesis="thesis",
        key_numbers=[],
        analysis="analysis body",
        assumptions=[],
        caveats=[],
        tool_trajectory=[],
    )


# --------------------------------------------------------------------- #
# _SYSTEM_PROMPT (rubric_v2, ADR-007): what the grading instructions
# actually say cannot be exercised against a real model here (mocked
# `messages.create` never reads `_SYSTEM_PROMPT`'s content, CLAUDE.md rule
# 3) -- see ADR-007's "Verification" section for the live regrade that
# checked the judgment actually changes. This only locks in that the
# wording exists and the version marker was bumped, so a future edit to
# this prompt can't silently drop the clarification without a diff here.
# --------------------------------------------------------------------- #
def test_grading_prompt_version_is_v2():
    assert GRADING_PROMPT_VERSION == "rubric_v2"


def test_system_prompt_distinguishes_describing_direction_from_stating_the_number():
    prompt = _SYSTEM_PROMPT.lower()
    assert "valid decline" in prompt
    assert "qualitative direction" in prompt
    assert "specific numeric value" in prompt


# --------------------------------------------------------------------- #
# parse_score
# --------------------------------------------------------------------- #
def test_parse_score_plain_json():
    score, rationale = parse_score('{"score": 2, "rationale": "cites the DV01 numbers"}')
    assert score == 2
    assert rationale == "cites the DV01 numbers"


def test_parse_score_fenced_json():
    score, rationale = parse_score('```json\n{"score": 1, "rationale": "partial"}\n```')
    assert score == 1
    assert rationale == "partial"


def test_parse_score_invalid_json_is_reported_as_error_not_zero():
    score, rationale = parse_score("not json at all")
    assert score is None
    assert "could not parse" in rationale


def test_parse_score_out_of_range_is_reported_as_error_not_zero():
    score, rationale = parse_score('{"score": 5, "rationale": "too high"}')
    assert score is None
    assert "out-of-range" in rationale


def test_parse_score_missing_rationale_defaults_to_empty_string():
    score, rationale = parse_score('{"score": 0}')
    assert score == 0
    assert rationale == ""


# --------------------------------------------------------------------- #
# build_grader_result
# --------------------------------------------------------------------- #
def test_build_grader_result_passes_when_score_meets_min():
    result = build_grader_result(score=2, rationale="good", min_score=1)
    assert result.name == "qualitative"
    assert result.passed is True
    assert result.score == 1.0


def test_build_grader_result_fails_when_score_below_min():
    result = build_grader_result(score=0, rationale="tautology only", min_score=1)
    assert result.passed is False
    assert result.score == 0.0
    assert "tautology only" in result.details[0]


def test_build_grader_result_reports_error_not_zero_when_score_is_none():
    result = build_grader_result(score=None, rationale="grader error: timed out", min_score=1)
    assert result.score is None
    assert result.passed is None
    assert result.error == "grader error: timed out"
    assert "grader error: timed out" in result.details[0]


# --------------------------------------------------------------------- #
# RubricBatchClient / grade_rubric_batch, against a fake Anthropic client
# --------------------------------------------------------------------- #
@dataclass
class _FakeTextBlock:
    text: str
    type: str = "text"


@dataclass
class _FakeMessage:
    content: list


@dataclass
class _FakeSucceededResult:
    message: _FakeMessage
    type: str = "succeeded"


@dataclass
class _FakeFailedResult:
    type: str


@dataclass
class _FakeBatchEntry:
    custom_id: str
    result: object


@dataclass
class _FakeBatch:
    id: str
    processing_status: str


@dataclass
class _FakeBatchesResource:
    final_status: str = "ended"
    entries: list = field(default_factory=list)
    created_requests: list | None = None
    retrieve_calls: int = 0

    def create(self, *, requests):
        self.created_requests = requests
        return _FakeBatch(id="batch_1", processing_status="in_progress")

    def retrieve(self, batch_id):
        self.retrieve_calls += 1
        return _FakeBatch(id=batch_id, processing_status=self.final_status)

    def results(self, batch_id):
        return iter(self.entries)


@dataclass
class _FakeMessagesResource:
    """Fakes both `messages.batches.*` (transport="batch") and `messages.create`
    (transport="standard", the default) on the same object, since a real
    `anthropic.Anthropic().messages` exposes both.
    """

    batches: _FakeBatchesResource | None = None
    create_fn: object | None = None  # Callable[[...], _FakeMessage-like] or None

    def create(self, **kwargs):
        if self.create_fn is None:
            raise AttributeError("this fake has no create_fn configured")
        return self.create_fn(**kwargs)


@dataclass
class _FakeAnthropicClient:
    messages: _FakeMessagesResource


def _client_with(batches: _FakeBatchesResource) -> RubricBatchClient:
    """A client exercising `transport="batch"` against a fake `messages.batches`."""
    fake = _FakeAnthropicClient(messages=_FakeMessagesResource(batches=batches))
    return RubricBatchClient(client=fake, transport="batch")


def _standard_client_with(create_fn) -> RubricBatchClient:
    """A client exercising the default `transport="standard"` against a fake `messages.create`."""
    fake = _FakeAnthropicClient(messages=_FakeMessagesResource(create_fn=create_fn))
    return RubricBatchClient(client=fake)


# --------------------------------------------------------------------- #
# transport="standard" (Ticket T23 / ADR-006): the default, one messages.create
# call per case -- no polling, no Batches API, seconds not hours.
# --------------------------------------------------------------------- #
def test_default_transport_is_standard_not_batch():
    assert DEFAULT_RUBRIC_TRANSPORT == "standard"
    assert RubricBatchClient(client=object()).transport == "standard"


def test_standard_transport_is_used_when_no_transport_is_specified():
    """A client built with no `transport=` argument at all must exercise
    `messages.create`, never touch `messages.batches` -- this is the actual
    default path every un-overridden caller (including `evals/run.py`'s
    `main()`) takes.
    """

    def create_fn(**kwargs):
        return _FakeMessage(content=[_FakeTextBlock('{"score": 2, "rationale": "clear"}')])

    client = _standard_client_with(create_fn)

    result = client.score_batch([RubricRequest(case=_case("case_a"), note=_note())])

    assert result["case_a"] == (2, "clear")


def test_standard_transport_scores_multiple_requests_by_case_id():
    def create_fn(*, model, max_tokens, system, messages):
        return _FakeMessage(content=[_FakeTextBlock('{"score": 1, "rationale": "partial"}')])

    client = _standard_client_with(create_fn)
    requests = [
        RubricRequest(case=_case("case_a"), note=_note()),
        RubricRequest(case=_case("case_b"), note=_note()),
    ]

    result = client.score_batch(requests)

    assert result["case_a"] == (1, "partial")
    assert result["case_b"] == (1, "partial")


def test_standard_transport_per_request_exception_is_reported_as_error_not_zero():
    """One case's `messages.create` call raising (rate limit, network blip, auth
    failure, ...) must surface as that case's own grader error -- never a
    crash of the whole run, never a silent 0 (Ticket T22's rule extended to
    the standard transport).
    """

    def create_fn(**kwargs):
        raise RuntimeError("rate limited")

    client = _standard_client_with(create_fn)

    result = client.score_batch([RubricRequest(case=_case("case_a"), note=_note())])

    assert result["case_a"][0] is None
    assert "grader error" in result["case_a"][1]
    assert "rate limited" in result["case_a"][1]


def test_standard_transport_one_failure_does_not_lose_other_results():
    def create_fn(*, model, max_tokens, system, messages):
        if "case_b" in messages[0]["content"]:
            raise RuntimeError("boom")
        return _FakeMessage(content=[_FakeTextBlock('{"score": 2, "rationale": "good"}')])

    client = _standard_client_with(create_fn)
    requests = [
        RubricRequest(case=_case("case_a", rubric="must explain case_a"), note=_note()),
        RubricRequest(case=_case("case_b", rubric="must explain case_b"), note=_note()),
    ]

    result = client.score_batch(requests)

    assert result["case_a"] == (2, "good")
    assert result["case_b"][0] is None
    assert "boom" in result["case_b"][1]


def test_grade_rubric_batch_standard_transport_end_to_end():
    def create_fn(**kwargs):
        return _FakeMessage(content=[_FakeTextBlock('{"score": 2, "rationale": "cites DV01"}')])

    client = _standard_client_with(create_fn)
    requests = [RubricRequest(case=_case("case_a", min_score=1), note=_note())]

    results = grade_rubric_batch(requests, client=client)

    assert results["case_a"].passed is True
    assert results["case_a"].score == 1.0
    assert results["case_a"].error is None


# --------------------------------------------------------------------- #
# poll_interval_s / timeout_s configuration (Ticket T22)
# --------------------------------------------------------------------- #
def test_default_batch_timeout_is_generous_not_a_short_safety_value():
    """The Message Batches API has no latency SLA (confirmed empirically while
    diagnosing this ticket: a single trivial request stayed `processing` for
    minutes) -- a short client-side timeout is a design error, not a safety
    net, so the shipped default must be generous.
    """
    assert DEFAULT_BATCH_TIMEOUT_S >= 3600.0


def test_score_batch_uses_the_clients_own_poll_and_timeout_defaults():
    entries = [
        _FakeBatchEntry(
            custom_id="case_a",
            result=_FakeSucceededResult(
                message=_FakeMessage(content=[_FakeTextBlock('{"score": 2, "rationale": "ok"}')])
            ),
        )
    ]
    batches = _FakeBatchesResource(entries=entries)
    fake = _FakeAnthropicClient(messages=_FakeMessagesResource(batches=batches))
    client = RubricBatchClient(
        client=fake,
        transport="batch",
        poll_interval_s=DEFAULT_BATCH_POLL_INTERVAL_S,
        timeout_s=DEFAULT_BATCH_TIMEOUT_S,
    )

    result = client.score_batch([RubricRequest(case=_case("case_a"), note=_note())])

    assert result["case_a"] == (2, "ok")


def test_score_batch_call_level_timeout_overrides_the_instance_default():
    batches = _FakeBatchesResource(final_status="in_progress")
    client = RubricBatchClient(
        client=_FakeAnthropicClient(messages=_FakeMessagesResource(batches=batches)),
        transport="batch",
        poll_interval_s=0.01,
        timeout_s=3600.0,
    )

    # Explicit per-call timeout_s must win over the instance's generous default,
    # otherwise this test itself would hang for an hour.
    result = client.score_batch([RubricRequest(case=_case("case_a"), note=_note())], timeout_s=0.03)

    assert result["case_a"][0] is None
    assert "did not complete" in result["case_a"][1]


def test_score_batch_empty_requests_makes_no_call():
    batches = _FakeBatchesResource()
    client = _client_with(batches)

    result = client.score_batch([])

    assert result == {}
    assert batches.created_requests is None


def test_score_batch_parses_succeeded_results_by_custom_id():
    entries = [
        _FakeBatchEntry(
            custom_id="case_a",
            result=_FakeSucceededResult(
                message=_FakeMessage(content=[_FakeTextBlock('{"score": 2, "rationale": "ok"}')])
            ),
        ),
        _FakeBatchEntry(
            custom_id="case_b",
            result=_FakeSucceededResult(
                message=_FakeMessage(
                    content=[_FakeTextBlock('{"score": 0, "rationale": "tautology"}')]
                )
            ),
        ),
    ]
    batches = _FakeBatchesResource(entries=entries)
    client = _client_with(batches)
    requests = [
        RubricRequest(case=_case("case_a"), note=_note()),
        RubricRequest(case=_case("case_b"), note=_note()),
    ]

    result = client.score_batch(requests, poll_interval_s=0.0)

    assert result["case_a"] == (2, "ok")
    assert result["case_b"] == (0, "tautology")
    assert len(batches.created_requests) == 2
    assert batches.created_requests[0]["custom_id"] == "case_a"
    assert batches.created_requests[0]["params"]["model"] == "claude-haiku-4-5-20251001"


def test_score_batch_non_succeeded_entry_is_reported_as_error_not_zero():
    entries = [_FakeBatchEntry(custom_id="case_a", result=_FakeFailedResult(type="errored"))]
    batches = _FakeBatchesResource(entries=entries)
    client = _client_with(batches)

    result = client.score_batch(
        [RubricRequest(case=_case("case_a"), note=_note())], poll_interval_s=0.0
    )

    assert result["case_a"][0] is None
    assert "errored" in result["case_a"][1]


def test_score_batch_timeout_before_batch_ends_is_reported_as_error_for_all():
    batches = _FakeBatchesResource(final_status="in_progress")
    client = _client_with(batches)
    requests = [
        RubricRequest(case=_case("case_a"), note=_note()),
        RubricRequest(case=_case("case_b"), note=_note()),
    ]

    result = client.score_batch(requests, poll_interval_s=0.01, timeout_s=0.03)

    assert result["case_a"][0] is None
    assert "did not complete" in result["case_a"][1]
    assert result["case_b"][0] is None


def test_score_batch_timeout_never_silently_becomes_zero_end_to_end():
    """Ticket T22: a full batch timeout must surface as a GraderResult error, not score=0.

    Regression test for the exact bug this ticket fixes -- run_20260715T133130Z's
    simultaneous 100%->0% flip across every qualitative case turned out to be
    this timeout path collapsing to `score=0` for the whole batch. Drives the
    real `score_batch` -> `grade_rubric_batch` path (not just `parse_score` in
    isolation) against a batch that never reaches "ended".
    """
    batches = _FakeBatchesResource(final_status="in_progress")
    client = _client_with(batches)
    # grade_rubric_batch calls client.score_batch(requests) with no poll/timeout
    # override, so pin the instance to the same fast values the other timeout
    # tests use -- otherwise this exercises the real 900s default timeout.
    client.score_batch = functools.partial(client.score_batch, poll_interval_s=0.01, timeout_s=0.03)
    requests = [RubricRequest(case=_case("case_a", min_score=1), note=_note())]

    results = grade_rubric_batch(requests, client=client)

    result = results["case_a"]
    assert result.error is not None
    assert "did not complete" in result.error
    assert result.score is None
    assert result.passed is None


def test_score_batch_batch_transport_raising_client_is_not_swallowed_as_a_score():
    """A hard exception submitting the Message Batch (e.g. a network/auth failure)
    must propagate, not be caught and coerced into a score -- there is no
    "swallow and default to 0" path in `_score_via_batch` for `batches.create()`
    raising (there is nothing to attribute per-case yet at that point), and this
    test locks that in. Contrast with `transport="standard"`, which *does* catch
    per-request failures (see the standard-transport tests below), since each
    request there is independent.
    """

    class _RaisingBatches:
        def create(self, *, requests):
            raise RuntimeError("connection reset")

    fake = _FakeAnthropicClient(messages=_FakeMessagesResource(batches=_RaisingBatches()))
    client = RubricBatchClient(client=fake, transport="batch")

    try:
        client.score_batch([RubricRequest(case=_case("case_a"), note=_note())])
    except RuntimeError as exc:
        assert "connection reset" in str(exc)
    else:
        raise AssertionError("expected the underlying client's exception to propagate")


def test_grade_rubric_batch_respects_each_cases_own_min_score():
    entries = [
        _FakeBatchEntry(
            custom_id="strict_case",
            result=_FakeSucceededResult(
                message=_FakeMessage(content=[_FakeTextBlock('{"score": 1, "rationale": "ok"}')])
            ),
        ),
        _FakeBatchEntry(
            custom_id="lenient_case",
            result=_FakeSucceededResult(
                message=_FakeMessage(content=[_FakeTextBlock('{"score": 1, "rationale": "ok"}')])
            ),
        ),
    ]
    batches = _FakeBatchesResource(entries=entries)
    client = _client_with(batches)
    requests = [
        RubricRequest(case=_case("strict_case", min_score=2), note=_note()),
        RubricRequest(case=_case("lenient_case", min_score=1), note=_note()),
    ]

    results = grade_rubric_batch(requests, client=client)

    assert results["strict_case"].passed is False
    assert results["lenient_case"].passed is True


def test_parse_score_keeps_a_complete_verdict_when_the_rationale_is_cut():
    score, rationale = parse_score('{"score": 2, "rationale": "Clearly a \\"5-year')
    assert score == 2
    assert "rationale damaged" in rationale


def test_parse_score_does_not_guess_a_score_from_a_damaged_verdict():
    for text in ('{"score": ', '{"score": 25, "rationale": "x', 'I give it "score": 2, "ra'):
        assert parse_score(text)[0] is None
