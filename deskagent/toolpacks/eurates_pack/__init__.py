"""The eurates toolpack: the only place in deskagent allowed to import eurates."""

from deskagent.registry.registry import ToolRegistry
from deskagent.toolpacks.eurates_pack.curves import CreateMarketSession, DescribeSession
from deskagent.toolpacks.eurates_pack.session import SessionStore


def register_eurates_tools(
    registry: ToolRegistry, store: SessionStore | None = None
) -> SessionStore:
    """Register every implemented eurates_pack tool onto `registry`.

    Ticket T2 wires create_market_session and describe_session; later
    tickets add more tools to this same function as they land. All tools
    share one SessionStore — pass one in explicitly (e.g. in tests, to
    assert on its build_count) or let this create a fresh one.
    """
    store = store if store is not None else SessionStore()
    registry.register(CreateMarketSession(store))
    registry.register(DescribeSession(store))
    return store
