"""Test-only dummy tool used to exercise the ToolRegistry.

Not part of the deskagent package — this mirrors the conventions real tools
(e.g. the future eurates_pack tools) must follow, so registry tests stay
representative of production tool wiring.
"""

from pydantic import BaseModel, ConfigDict

from deskagent.registry.base import Tool


class DummyEcho(Tool):
    """Echo the given message back unchanged.

    When to use: only in tests, to exercise tool registration and dispatch
    without depending on a real toolpack.
    When NOT to use: never register this tool in a live agent run.

    Example:
        DummyEcho().run(DummyEcho.Input(message="hello"))
        # -> DummyEcho.Output(echoed="hello")
    """

    name = "dummy_echo"
    description = "Echo the given message back unchanged. Test-only tool."

    class Input(BaseModel):
        model_config = ConfigDict(extra="forbid")
        message: str

    class Output(BaseModel):
        model_config = ConfigDict(extra="forbid")
        echoed: str

    def run(self, input: "DummyEcho.Input") -> "DummyEcho.Output":
        return DummyEcho.Output(echoed=input.message)
