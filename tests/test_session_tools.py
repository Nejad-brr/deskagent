"""Offline unit tests for the eurates session store + create/describe tools.

These call eurates directly (local NumPy/SciPy bootstrap + SABR calibration)
but never the Anthropic API, so they comply with CLAUDE.md rule 3.
"""

import ast
from pathlib import Path

import pytest

import deskagent
from deskagent.registry.base import ToolError
from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack import register_eurates_tools
from deskagent.toolpacks.eurates_pack.curves import CreateMarketSession, DescribeSession

RESTRICTED_PACKAGES = ["core", "registry"]


def _imported_top_level_modules(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    modules: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            modules.add(node.module.split(".")[0])
    return modules


def test_core_and_registry_never_import_eurates():
    deskagent_root = Path(deskagent.__file__).parent
    offenders = [
        str(path)
        for package in RESTRICTED_PACKAGES
        for path in (deskagent_root / package).rglob("*.py")
        if "eurates" in _imported_top_level_modules(path)
    ]
    assert not offenders, f"eurates imported outside eurates_pack: {offenders}"


@pytest.fixture
def registry_and_store():
    registry = ToolRegistry()
    store = register_eurates_tools(registry)
    return registry, store


@pytest.mark.slow
def test_create_market_session_builds_curves_and_cube_once(registry_and_store):
    registry, store = registry_and_store

    result = registry.dispatch("create_market_session", {"source": "synthetic"})

    assert isinstance(result, CreateMarketSession.Output)
    assert store.build_count == 1
    assert result.curves_built == ["estr", "euribor6m"]
    assert result.cube_nodes_calibrated == 30
    assert result.curve_reprice_error_bp < 0.01
    assert result.cube_fit_error_bp < 0.01


@pytest.mark.slow
def test_describe_session_on_same_session_triggers_no_rebuild(registry_and_store):
    registry, store = registry_and_store
    created = registry.dispatch("create_market_session", {"source": "synthetic"})
    assert store.build_count == 1

    for _ in range(3):
        result = registry.dispatch("describe_session", {"session_id": created.session_id})
        assert isinstance(result, DescribeSession.Output)

    assert store.build_count == 1


@pytest.mark.slow
def test_describe_session_reports_metadata(registry_and_store):
    registry, _store = registry_and_store
    created = registry.dispatch("create_market_session", {"source": "synthetic"})

    result = registry.dispatch("describe_session", {"session_id": created.session_id})

    assert result.session_id == created.session_id
    assert result.valuation_date == created.valuation_date
    assert result.source == "synthetic"
    assert result.parent_id is None
    assert result.applied_shifts == []


def test_describe_session_unknown_id_returns_tool_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch("describe_session", {"session_id": "does-not-exist"})

    assert isinstance(result, ToolError)
    assert result.code == "UNKNOWN_SESSION"


def test_create_market_session_csv_source_returns_not_implemented(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch("create_market_session", {"source": "csv"})

    assert isinstance(result, ToolError)
    assert result.code == "NOT_IMPLEMENTED"


def test_create_market_session_invalid_source_returns_validation_error(registry_and_store):
    registry, _store = registry_and_store

    result = registry.dispatch("create_market_session", {"source": "bloomberg"})

    assert isinstance(result, ToolError)
    assert result.code == "VALIDATION"
