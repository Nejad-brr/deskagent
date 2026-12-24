"""Offline unit tests for deskagent.registry (CLAUDE.md rule 3: no API calls here)."""

from pydantic import BaseModel

from deskagent.registry.base import Tool, ToolError
from deskagent.registry.registry import ToolRegistry
from tests.dummy_tool import DummyEcho


def _registry() -> ToolRegistry:
    registry = ToolRegistry()
    registry.register(DummyEcho())
    return registry


def test_export_schemas_matches_messages_api_format():
    schemas = _registry().export_schemas()

    assert schemas == [
        {
            "name": "dummy_echo",
            "description": DummyEcho.description,
            "input_schema": DummyEcho.Input.model_json_schema(),
        }
    ]
    schema = schemas[0]
    assert set(schema) == {"name", "description", "input_schema"}
    assert schema["input_schema"]["type"] == "object"
    assert "message" in schema["input_schema"]["properties"]


def test_export_schemas_is_deterministic_for_caching():
    assert _registry().export_schemas() == _registry().export_schemas()


def test_dispatch_success():
    result = _registry().dispatch("dummy_echo", {"message": "hi"})

    assert isinstance(result, DummyEcho.Output)
    assert result.echoed == "hi"


def test_dispatch_invalid_args_returns_validation_tool_error_not_exception():
    result = _registry().dispatch("dummy_echo", {"message": 123, "unexpected": "field"})

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_dispatch_missing_required_field_returns_validation_tool_error():
    result = _registry().dispatch("dummy_echo", {})

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"


def test_dispatch_unknown_tool_returns_tool_error():
    result = _registry().dispatch("does_not_exist", {"message": "hi"})

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_TOOL"


def test_dispatch_turns_a_crashing_tool_into_a_tool_error():
    class Crashing(Tool):
        """Always raises."""

        name = "crashing"
        description = "Always raises."

        class Input(BaseModel):
            pass

        class Output(BaseModel):
            pass

        def run(self, input):
            raise ZeroDivisionError("boom")

    registry = ToolRegistry()
    registry.register(Crashing())
    result = registry.dispatch("crashing", {})
    assert isinstance(result, ToolError)
    assert result.code == "INTERNAL"
    assert "ZeroDivisionError" in result.message
    assert result.hint
