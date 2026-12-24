"""Tool registration and dispatch for the deskagent agent loop.

This module is domain-agnostic: it dispatches to whatever Tool instances are
registered, without knowing about eurates or any specific toolpack.
"""

import logging

from pydantic import BaseModel, ValidationError

from deskagent.registry.base import Tool, ToolError

_LOG = logging.getLogger(__name__)


class ToolRegistry:
    """Holds the set of tools available to the agent loop for one run.

    Registers Tool instances by name, validates incoming LLM tool_use arguments
    against each tool's Input model, and dispatches to run(). Validation failures
    and unknown tool names become ToolError results — dispatch() never raises.

    When to use: one instance per agent run (or per process), populated once with
    all tools relevant to the toolpack in use, then queried by the agent loop for
    every tool_use block returned by the API.
    When NOT to use: don't use ToolRegistry for anything the LLM doesn't call
    directly — it exists purely as the LLM-facing dispatch table.

    Example:
        registry = ToolRegistry()
        registry.register(DummyEcho())
        registry.export_schemas()  # -> pass straight into Anthropic's `tools=`
        registry.dispatch("dummy_echo", {"message": "hi"})  # -> Output(echoed="hi")
    """

    def __init__(self) -> None:
        self._tools: dict[str, Tool] = {}

    def register(self, tool: Tool) -> None:
        """Register a tool under its `name`. Re-registering the same name overwrites it."""
        self._tools[tool.name] = tool

    def dispatch(self, name: str, args: dict) -> BaseModel | ToolError:
        """Validate args against the named tool's Input model, then run it.

        Returns the tool's Output on success. Returns a ToolError with
        code="UNKNOWN_TOOL" if `name` isn't registered, or code="VALIDATION" if
        `args` fails to parse against the tool's Input model, or code="INTERNAL" if
        the tool itself raised (the traceback is logged). Never raises.
        """
        tool = self._tools.get(name)
        if tool is None:
            known = ", ".join(sorted(self._tools)) or "<no tools registered>"
            return ToolError(
                code="UNKNOWN_TOOL",
                message=f"no tool registered under name {name!r}",
                hint=f"call one of: {known}",
            )
        try:
            validated_input = tool.Input.model_validate(args)
        except ValidationError as exc:
            return ToolError(
                code="VALIDATION",
                message=str(exc),
                hint="fix the reported fields and retry the tool call",
            )
        try:
            return tool.run(validated_input)
        except Exception as exc:  # last line of defence: CLAUDE.md rule 6
            _LOG.exception("tool %s failed on %s", name, args)
            return ToolError(
                code="INTERNAL",
                message=f"{name} failed: {type(exc).__name__}: {exc}",
                hint="no result was produced: check the inputs are economically meaningful and "
                "retry once with different ones, otherwise report the failure to the user",
            )

    def export_schemas(self) -> list[dict]:
        """Return every registered tool's Anthropic tool schema, in registration order.

        Order is stable for a given sequence of register() calls, which keeps this
        block byte-identical across turns of the same run — required for the
        `tools` block to be eligible for prompt caching (BLUEPRINT.md §3.4).
        """
        return [tool.to_anthropic() for tool in self._tools.values()]
