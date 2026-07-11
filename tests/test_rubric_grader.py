"""Offline unit tests for evals.graders.rubric (CLAUDE.md rule 3: no API calls).

`RubricBatchClient` is tested against a hand-built fake of the Anthropic
`messages.batches` surface (create/retrieve/results), never a real client --
same "graders are tested code" discipline as tests/test_graders.py, extended
to the one grader that talks to an API at all (Ticket T10b).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from deskagent.core.schema import DeskNote
from evals.graders.rubric import (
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


def test_parse_score_invalid_json_falls_back_to_zero():
    score, rationale = parse_score("not json at all")
    assert score == 0
    assert "could not parse" in rationale


def test_parse_score_out_of_range_falls_back_to_zero():
    score, rationale = parse_score('{"score": 5, "rationale": "too high"}')
    assert score == 0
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
    batches: _FakeBatchesResource


@dataclass
class _FakeAnthropicClient:
    messages: _FakeMessagesResource


def _client_with(batches: _FakeBatchesResource) -> RubricBatchClient:
    fake = _FakeAnthropicClient(messages=_FakeMessagesResource(batches=batches))
    return RubricBatchClient(client=fake)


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


def test_score_batch_non_succeeded_entry_is_score_zero():
    entries = [_FakeBatchEntry(custom_id="case_a", result=_FakeFailedResult(type="errored"))]
    batches = _FakeBatchesResource(entries=entries)
    client = _client_with(batches)

    result = client.score_batch(
        [RubricRequest(case=_case("case_a"), note=_note())], poll_interval_s=0.0
    )

    assert result["case_a"][0] == 0
    assert "errored" in result["case_a"][1]


def test_score_batch_timeout_before_batch_ends_is_score_zero_for_all():
    batches = _FakeBatchesResource(final_status="in_progress")
    client = _client_with(batches)
    requests = [
        RubricRequest(case=_case("case_a"), note=_note()),
        RubricRequest(case=_case("case_b"), note=_note()),
    ]

    result = client.score_batch(requests, poll_interval_s=0.01, timeout_s=0.03)

    assert result["case_a"][0] == 0
    assert "did not complete" in result["case_a"][1]
    assert result["case_b"][0] == 0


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
