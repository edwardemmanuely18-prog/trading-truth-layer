"""Legacy runtime provider catalogues retained for adapter-registration compatibility.

Canonical provider identity, aliases and engine ownership are defined by
shared/contracts/provider_identity_catalogue.json and exposed to backend
callers through app.services.evidence_acquisition.provider_identity.

These tuples continue to describe the existing runtime-registration/read
projection surface. Their membership is not proof of provider verification,
operational maturity or inclusion in the new canonical target provider set.
"""

from .provider_identity import provider_identities_for_engine

DESKTOP_PROVIDER_NAMES: tuple[str, ...] = (
    "MetaTrader 4",
    "MetaTrader 5",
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

"""Descriptive provider directory projected from the canonical LPC identity contract.

The runtime tuples above remain compatibility catalogues consumed by engine
registries. This map is the broader identity directory used for read-only
catalogue visibility; inclusion does not register an adapter or enable a
provider connection.
"""
PROVIDER_NAMES_BY_ENGINE: dict[str, tuple[str, ...]] = {
    engine_id: tuple(
        identity.display_name
        for identity in provider_identities_for_engine(engine_id)
    )
    for engine_id in ("desktop_trading", "gateway", "financial")
}

__all__ = [
    "DESKTOP_PROVIDER_NAMES",
    "GATEWAY_PROVIDER_NAMES",
    "FINANCIAL_PROVIDER_NAMES",
    "PROVIDER_NAMES_BY_ENGINE",
]
