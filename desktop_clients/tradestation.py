"""Compatibility import for the backend-owned TradeStation Desktop client."""

from app.services.evidence_acquisition.desktop_trading_engine.clients.tradestation import (
    TradeStationAccountDiscoveryError,
    TradeStationAccountSelectionRequired,
    TradeStationAccountUnavailable,
    TradeStationDesktopClient,
    TradeStationDesktopError,
)

__all__ = [
    "TradeStationDesktopClient",
    "TradeStationDesktopError",
    "TradeStationAccountDiscoveryError",
    "TradeStationAccountUnavailable",
    "TradeStationAccountSelectionRequired",
]
