"""Streamlit trace viewer (BLUEPRINT.md §7, Ticket T11).

Reads a JSONL trace written by `Tracer` -- no live agent run, no API calls,
just replaying what's already on disk. A trace file can hold more than one
run back to back (the tracer appends), so events are split into runs at each
`run_start` and the sidebar lets you pick which one to look at.

Demo/debugging tool, not a product: no caching, no pagination, no auth.
Run: `streamlit run deskagent/tracing/viewer.py`.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import streamlit as st

REPO_ROOT = Path(__file__).resolve().parents[2]
TRACE_GLOBS = ["runs/*.jsonl", "evals/runs/**/*.jsonl"]


def discover_trace_files() -> list[Path]:
    """Every `*.jsonl` under `runs/` or `evals/runs/**`, newest first."""
    files: list[Path] = []
    for pattern in TRACE_GLOBS:
        files.extend(REPO_ROOT.glob(pattern))
    return sorted(set(files), key=lambda p: p.stat().st_mtime, reverse=True)


def load_events(path: Path) -> list[dict[str, Any]]:
    events = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            events.append(json.loads(line))
    return events


def split_runs(events: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Split a flat event list into runs, one per `run_start`...`run_end` span."""
    runs: list[list[dict[str, Any]]] = []
    current: list[dict[str, Any]] = []
    for event in events:
        if event["type"] == "run_start" and current:
            runs.append(current)
            current = []
        current.append(event)
    if current:
        runs.append(current)
    return runs


def render_header(run_start: dict | None, run_end: dict | None) -> None:
    st.subheader(run_start["query"] if run_start else "(no run_start event in this run)")
    cols = st.columns(4)
    cols[0].metric("model", run_start["model"] if run_start else "?")
    cols[1].metric("status", run_end["status"] if run_end else "in progress")
    cols[2].metric("total cost", f"${run_end['cost_usd']:.4f}" if run_end else "-")
    cols[3].metric("duration", f"{run_end['duration_ms'] / 1000:.1f}s" if run_end else "-")


def render_timeline(run_events: list[dict[str, Any]]) -> None:
    st.header("Timeline")
    rows = []
    for event in run_events:
        if event["type"] == "llm_call":
            rows.append(
                {
                    "ts": event["ts"],
                    "event": "llm_call",
                    "detail": f"{event['input_tokens']} in / {event['output_tokens']} out tok",
                    "latency_ms": round(event["latency_ms"], 1),
                    "cost_usd": round(event["cost_usd"], 4),
                }
            )
        elif event["type"] == "tool_call":
            rows.append(
                {
                    "ts": event["ts"],
                    "event": f"tool_call: {event['name']}",
                    "detail": event["error"] or "ok",
                    "latency_ms": round(event["compute_ms"], 1),
                    "cost_usd": 0.0,
                }
            )
    if rows:
        st.dataframe(rows, width="stretch", hide_index=True)
    else:
        st.caption("No llm_call / tool_call events in this run.")


def render_cost_curve(llm_calls: list[dict[str, Any]]) -> None:
    st.header("Cumulative cost")
    if not llm_calls:
        st.caption("No llm_call events yet.")
        return
    cumulative = 0.0
    curve = []
    for call in llm_calls:
        cumulative += call["cost_usd"]
        curve.append(cumulative)
    st.line_chart({"cumulative_cost_usd": curve})


def render_tool_calls(tool_calls: list[dict[str, Any]]) -> None:
    st.header("Tool calls")
    if not tool_calls:
        st.caption("No tool calls in this run.")
        return
    st.dataframe(
        [
            {
                "name": tc["name"],
                "duration_ms": round(tc["compute_ms"], 1),
                "error": tc["error"] or "",
            }
            for tc in tool_calls
        ],
        width="stretch",
        hide_index=True,
    )


def _matching_tool_calls(source_tool_call: str, tool_calls: list[dict[str, Any]]) -> str:
    """Best-effort match of a claim's free-text `source_tool_call` to trace tool_calls.

    `NumberedClaim.source_tool_call` is model-written prose (e.g. "compute_cms_forward
    (30Y)", "assumption"), not a stable trace id -- substring matching on the tool name is
    a readable approximation here, not a provenance grader (see evals/graders/provenance.py
    for the mechanical version used by the eval harness).
    """
    if source_tool_call == "assumption":
        return "assumption (not a tool call)"
    matches = [tc for tc in tool_calls if tc["name"] in source_tool_call]
    if not matches:
        return "(no matching tool_call found)"
    return ", ".join(f"{m['name']} ({m['compute_ms']:.0f}ms)" for m in matches)


def render_note(run_end: dict | None, tool_calls: list[dict[str, Any]]) -> None:
    st.header("Final note")
    note = run_end.get("note") if run_end else None
    out_of_scope = run_end.get("out_of_scope") if run_end else None

    if note:
        left, right = st.columns(2)
        with left:
            st.subheader(note["title"])
            st.markdown(f"**Thesis:** {note['thesis']}")
            st.markdown(note["analysis"])
            if note["assumptions"]:
                st.markdown("**Assumptions:**\n" + "\n".join(f"- {a}" for a in note["assumptions"]))
            if note["caveats"]:
                st.markdown("**Caveats:**\n" + "\n".join(f"- {c}" for c in note["caveats"]))
        with right:
            st.subheader("Claims → tool calls")
            for claim in note["key_numbers"]:
                src = claim["source_tool_call"]
                mapped = _matching_tool_calls(src, tool_calls)
                st.markdown(
                    f"- **{claim['label']}** = {claim['value']}{claim['unit']}  \n"
                    f"  `{src}` → {mapped}"
                )
    elif out_of_scope:
        st.info(out_of_scope)
    else:
        st.caption("No persisted note on this run (older trace, or run in progress / errored).")


def main() -> None:
    st.set_page_config(page_title="deskagent trace viewer", layout="wide")
    st.title("deskagent trace viewer")

    files = discover_trace_files()
    if not files:
        st.warning(f"No trace files found under {' or '.join(TRACE_GLOBS)}.")
        st.stop()

    labels = {str(p.relative_to(REPO_ROOT)): p for p in files}
    selected_label = st.sidebar.selectbox("Trace file", list(labels))
    events = load_events(labels[selected_label])
    runs = split_runs(events)

    run_index = 0
    if len(runs) > 1:
        run_index = st.sidebar.selectbox(
            "Run in this file", range(len(runs)), format_func=lambda i: f"run {i + 1}/{len(runs)}"
        )
    run_events = runs[run_index]

    run_start = next((e for e in run_events if e["type"] == "run_start"), None)
    run_end = next((e for e in run_events if e["type"] == "run_end"), None)
    llm_calls = [e for e in run_events if e["type"] == "llm_call"]
    tool_calls = [e for e in run_events if e["type"] == "tool_call"]

    render_header(run_start, run_end)
    render_timeline(run_events)
    render_cost_curve(llm_calls)
    render_tool_calls(tool_calls)
    render_note(run_end, tool_calls)


if __name__ == "__main__":
    main()
