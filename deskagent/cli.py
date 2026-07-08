"""Command-line entry point (BLUEPRINT.md §2, §7).

`deskagent ask "<query>"` is the only user-facing way into the agent loop
outside of tests and evals: it wires up the eurates toolpack, an LLMClient,
an optional Tracer, calls `core.loop.run()`, and renders the RunResult.
"""

from __future__ import annotations

import os
import time
from pathlib import Path

import typer
from rich.console import Console
from rich.markdown import Markdown
from rich.table import Table

from deskagent.core.budget import Budget
from deskagent.core.llm import DEFAULT_MODEL, LLMClient
from deskagent.core.loop import RunResult, run
from deskagent.core.schema import DeskNote
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import register_eurates_tools
from deskagent.tracing.tracer import Tracer

app = typer.Typer(add_completion=False, no_args_is_help=True)
console = Console()

_SUPPORTED_MARKET_SOURCES = ("synthetic",)


@app.callback()
def _main() -> None:
    """deskagent: an LLM agent for the EUR rates desk, orchestrating eurates through tools."""


@app.command()
def ask(
    query: str = typer.Argument(..., help="The question to ask the desk agent."),
    session: str | None = typer.Option(
        None, "--session", help="Existing market session_id to reuse."
    ),
    trace: Path | None = typer.Option(
        None, "--trace", help="Write a JSONL run trace to this file."
    ),
    model: str = typer.Option(DEFAULT_MODEL, "--model", help="Anthropic model id to use."),
    market_source: str = typer.Option(
        "synthetic", "--market-source", help="Market data source; only 'synthetic' ships in v1."
    ),
) -> None:
    """Ask the desk agent one question and print the resulting DeskNote."""
    if not os.environ.get("ANTHROPIC_API_KEY"):
        console.print(
            "[bold red]ANTHROPIC_API_KEY is not set.[/bold red] "
            "Export it before running `deskagent ask` (see README quickstart)."
        )
        raise typer.Exit(code=1)

    if market_source not in _SUPPORTED_MARKET_SOURCES:
        console.print(
            f"[bold red]--market-source {market_source!r} is not supported.[/bold red] "
            f"Only {_SUPPORTED_MARKET_SOURCES[0]!r} is available in v1."
        )
        raise typer.Exit(code=1)

    registry = ToolRegistry()
    register_eurates_tools(registry)
    llm_client = LLMClient(model=model)
    tracer = Tracer(trace) if trace is not None else None

    start_time = time.perf_counter()
    result = run(query, session, Budget(), registry=registry, llm_client=llm_client, tracer=tracer)
    duration_ms = (time.perf_counter() - start_time) * 1000

    _render_result(result, duration_ms)

    if result.status == "error":
        raise typer.Exit(code=1)


def _render_result(result: RunResult, duration_ms: float) -> None:
    """Render a RunResult to the console per its status, then a one-line cost/time summary.

    A budget-exceeded run is not a distinct status (core.loop.RunResult):
    it comes back as status="ok" with a partial note whose caveats include
    "stopped: <reason>", so it renders through the same branch as any other
    note and the limit is visible only in the Caveats section.
    """
    if result.status == "ok":
        _render_note(result.note)
    elif result.status == "out_of_scope":
        console.print(result.out_of_scope.text)
    elif result.status == "error":
        console.print(f"[bold red]Error:[/bold red] {result.error}")

    console.print(
        f"\n[dim]{result.iterations} iteration(s) · "
        f"${result.cost_usd:.4f} · {duration_ms:.0f} ms[/dim]"
    )


def _render_note(note: DeskNote) -> None:
    """Render a DeskNote as Markdown-ish rich output: thesis bold, key numbers as a table."""
    console.print(f"[bold]{note.title}[/bold]\n")
    console.print(f"[bold]{note.thesis}[/bold]\n")

    if note.key_numbers:
        table = Table(title="Key numbers")
        table.add_column("Label")
        table.add_column("Value", justify="right")
        table.add_column("Unit")
        table.add_column("Source")
        for claim in note.key_numbers:
            table.add_row(claim.label, f"{claim.value:g}", claim.unit, claim.source_tool_call)
        console.print(table)
        console.print()

    console.print(Markdown(note.analysis))

    if note.assumptions:
        console.print("\n[bold]Assumptions[/bold]")
        for assumption in note.assumptions:
            console.print(f"  - {assumption}")

    if note.caveats:
        console.print("\n[bold]Caveats[/bold]")
        for caveat in note.caveats:
            console.print(f"  - {caveat}")


if __name__ == "__main__":
    app()
