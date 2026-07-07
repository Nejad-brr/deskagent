"""Tool protocol and structured error type for the deskagent tool registry.

This module is domain-agnostic: it knows nothing about eurates or any specific
toolpack. See BLUEPRINT.md §4.2 for the design conventions tools must follow.
"""

from abc import ABC, abstractmethod

from pydantic import BaseModel, ConfigDict


class ToolError(BaseModel):
    """Structured failure result returned by a tool instead of a raised exception.

    Tools must never let exceptions escape into the agent loop (CLAUDE.md rule 6).
    When a tool cannot complete a request, it returns a ToolError so the LLM sees a
    normal tool_result message and can decide how to recover, instead of the run
    crashing.

    When to use: as the return value of Tool.run() (or of ToolRegistry.dispatch())
    whenever the request cannot be fulfilled.
    When NOT to use: don't raise this as an exception — construct and return it.

    Attributes:
        code: short machine-readable failure category, e.g. "VALIDATION",
            "CALIBRATION_DIVERGED", "NOT_IMPLEMENTED", "UNKNOWN_TOOL".
        message: human/LLM-readable explanation of what went wrong.
        hint: what the agent should try instead. Every ToolError needs one, e.g.
            hint="try method='hagan' or a smaller shift".

    Example:
        ToolError(
            code="VALIDATION",
            message="tenors must contain at most 12 entries",
            hint="split the request into batches of 12 tenors or fewer",
        )
    """

    model_config = ConfigDict(extra="forbid")

    code: str
    message: str
    hint: str


class Tool(ABC):
    """Base class for a typed tool exposed to the agent via the Anthropic Messages API.

    A subclass wraps one deterministic operation (a eurates call, a session lookup,
    ...) behind a pydantic Input/Output contract. The LLM never sees Python — it
    sees the JSON schema produced by to_anthropic() plus this class's docstring,
    which becomes the tool description in that schema. Write the docstring for the
    model reading it: say what the tool does, when to call it, when NOT to call it,
    and give one worked example.

    When to use: every tool the agent can call, including test-only tools that
    exercise the registry.
    When NOT to use: don't subclass Tool for internal helpers the agent never calls
    directly (e.g. the MarketSession store) — those are plain classes.

    Example:
        class DummyEcho(Tool):
            name = "dummy_echo"
            description = "Echo a message back verbatim. Use only in tests."

            class Input(BaseModel):
                model_config = ConfigDict(extra="forbid")
                message: str

            class Output(BaseModel):
                model_config = ConfigDict(extra="forbid")
                echoed: str

            def run(self, input: "DummyEcho.Input") -> "DummyEcho.Output":
                return DummyEcho.Output(echoed=input.message)
    """

    name: str
    description: str
    Input: type[BaseModel]
    Output: type[BaseModel]

    @abstractmethod
    def run(self, input: BaseModel) -> BaseModel:
        """Execute the tool against a validated Input instance and return an Output."""
        raise NotImplementedError

    def to_anthropic(self) -> dict:
        """Export this tool's schema in the format expected by the Messages API `tools` param.

        Returns a dict with "name", "description", and "input_schema" (the Input
        model's JSON schema). The Output model is deliberately not part of this —
        the API only needs the input contract to let the model call the tool.
        """
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.Input.model_json_schema(),
        }
