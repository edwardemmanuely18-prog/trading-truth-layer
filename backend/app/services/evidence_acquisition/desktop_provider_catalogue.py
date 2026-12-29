"""Canonical provider identities supported by the Desktop Trading Engine.

This module is deliberately dependency-light so API read projections can
expose supported provider identities without importing desktop runtime,
connector, terminal or adapter packages.
"""

DESKTOP_PROVIDER_NAMES: tuple[str, ...] = (
    "MetaTrader 4",
    "MetaTrader 5",
    "Interactive Brokers",
    "cTrader",
    "MotiveWave",
    "MultiCharts",
    "NinjaTrader",
    "Quantower",
    "Sierra Chart",
    "TradeStation",
    "Trading Technologies",
)

__all__ = ["DESKTOP_PROVIDER_NAMES"]


# Gateway identities are supported by the Provider Connections Gateway
# catalogue. Runtime registration is tracked independently by AcquisitionBridge.
GATEWAY_PROVIDER_NAMES: tuple[str, ...] = (
    "Interactive Brokers",
    "Binance",
    "TradeStation",
    "Bybit",
    "Kraken",
)

# The Financial Engine currently exposes one connection-scoped banking
# adapter. This is a supported provider identity, not proof of a configured
# bank connection or a live authenticated financial runtime.
FINANCIAL_PROVIDER_NAMES: tuple[str, ...] = (
    "Bank",
)

PROVIDER_NAMES_BY_ENGINE: dict[str, tuple[str, ...]] = {
    "desktop_trading": DESKTOP_PROVIDER_NAMES,
    "gateway": GATEWAY_PROVIDER_NAMES,
    "financial": FINANCIAL_PROVIDER_NAMES,
}

__all__ = [
    "DESKTOP_PROVIDER_NAMES",
    "GATEWAY_PROVIDER_NAMES",
    "FINANCIAL_PROVIDER_NAMES",
    "PROVIDER_NAMES_BY_ENGINE",
]
