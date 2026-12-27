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
