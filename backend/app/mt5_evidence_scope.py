"""Canonical evidence-family allowlist for Agent-native MT5 acquisition."""

from typing import Any


MT5_EVIDENCE_CATEGORIES = frozenset({
    "trades", "orders", "deals", "positions", "account", "balance", "equity",
    "margin", "buying_power", "broker", "server", "terminal",
    "symbols", "prices", "history",
})


def apply_mt5_evidence_scope(package: Any, categories: set[str]) -> Any:
    """Enforce selected MT5 evidence families after provider-neutral translation."""
    singleton_categories = {
        "terminal": "terminal",

        "broker": "broker",
        "server": "server",
        "account": "account",
        "balance": "balance",
        "equity": "equity",
        "margin": "margin",
        "buying_power": "buying_power",
        "history": "history",
    }
    collection_categories = {
        "symbols": "symbols",
        "prices": "prices",
        "orders": "orders",
        "deals": "deals",
        "trades": "trades",
        "positions": "positions",

    }
    for category, attribute in singleton_categories.items():
        if category not in categories:
            setattr(package, attribute, None)
    for category, attribute in collection_categories.items():
        if category not in categories:
            setattr(package, attribute, [])
    # MT5 has no dedicated User or Activity evidence source. Strip these
    # translator families unconditionally, even if a stale caller requests them.
    package.user = None
    package.activities = []
    # MT5 currently has no separate executions category; do not permit
    # translator-derived executions to escape the declared category contract.
    package.executions = []
    return package
