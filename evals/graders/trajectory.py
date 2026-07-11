"""Trajectory grader (BLUEPRINT.md §6.3 #2): shape of DeskNote.tool_trajectory.

Checks `must_call` (each name called at least once), `must_call_counts`
(exact counts), `must_call_min_counts` (at least N counts), `must_not_call`
(none of these called), `must_call_any_of` (Ticket T10a: at least one
alternative tool-call shape satisfied -- "grade behavior, not path"), plus
one global check applied regardless of the case's `ground_truth.trajectory`:
every tool name in the trajectory must exist in the registry passed to the
run. This is normally impossible to violate by construction (core/loop.py
only ever appends a name it actually dispatched through the registry to
`tool_trajectory` -- see core/loop.py's `_dispatch_tool_use`), but
BLUEPRINT.md §1.5 lists "no hallucinated tools" as one of its headline
success-criteria metrics, so it is graded here rather than assumed.
"""

from __future__ import annotations

from collections import Counter

from evals.graders.base import GraderResult
from evals.schema import EvalCase, TrajectoryAlternative


def _alternative_satisfied(alt: TrajectoryAlternative, counts: Counter[str]) -> bool:
    """True if every must_call/must_call_counts/must_call_min_counts in `alt` holds."""
    if any(counts[name] < 1 for name in alt.must_call):
        return False
    if any(counts[name] != expected for name, expected in alt.must_call_counts.items()):
        return False
    if any(counts[name] < minimum for name, minimum in alt.must_call_min_counts.items()):
        return False
    return True


def grade_trajectory(
    case: EvalCase, tool_trajectory: list[str], known_tools: set[str]
) -> GraderResult:
    """Grade `tool_trajectory` (`note.tool_trajectory`) against `case.ground_truth.trajectory`.

    `known_tools` is the set of tool names actually registered for the run
    (e.g. `set(registry.export_schemas_names())` or simply the registry's
    tool names) -- used only for the hallucinated-tool check.
    """
    spec = case.ground_truth.trajectory
    counts = Counter(tool_trajectory)

    details: list[str] = []
    checks_passed = 0
    checks_total = 0

    for name in spec.must_call:
        checks_total += 1
        ok = counts[name] >= 1
        checks_passed += ok
        details.append(
            f"{'OK' if ok else 'FAIL'} must_call {name!r}: called {counts[name]} time(s)"
        )

    for name, expected_count in spec.must_call_counts.items():
        checks_total += 1
        actual = counts[name]
        ok = actual == expected_count
        checks_passed += ok
        details.append(
            f"{'OK' if ok else 'FAIL'} must_call_counts {name!r}: "
            f"expected {expected_count}, got {actual}"
        )

    for name, minimum in spec.must_call_min_counts.items():
        checks_total += 1
        actual = counts[name]
        ok = actual >= minimum
        checks_passed += ok
        details.append(
            f"{'OK' if ok else 'FAIL'} must_call_min_counts {name!r}: "
            f"expected >= {minimum}, got {actual}"
        )

    for name in spec.must_not_call:
        checks_total += 1
        ok = counts[name] == 0
        checks_passed += ok
        details.append(
            f"{'OK' if ok else 'FAIL'} must_not_call {name!r}: called {counts[name]} time(s)"
        )

    if spec.must_call_any_of:
        checks_total += 1
        satisfied = [_alternative_satisfied(alt, counts) for alt in spec.must_call_any_of]
        ok = any(satisfied)
        checks_passed += ok
        per_alt = ", ".join(f"alt{i}={'OK' if s else 'FAIL'}" for i, s in enumerate(satisfied))
        details.append(f"{'OK' if ok else 'FAIL'} must_call_any_of: {per_alt}")

    checks_total += 1
    hallucinated = sorted(set(tool_trajectory) - known_tools)
    ok = not hallucinated
    checks_passed += ok
    details.append(
        "OK no hallucinated tools" if ok else f"FAIL hallucinated tool(s): {hallucinated}"
    )

    return GraderResult(
        name="trajectory",
        passed=checks_passed == checks_total,
        score=checks_passed / checks_total,
        details=details,
    )
