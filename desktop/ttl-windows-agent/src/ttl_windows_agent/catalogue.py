"""Additive discovery catalogue for TTL Desktop Engine providers.

This is intentionally not TTL's provider registry. It contains discovery
hints only and must not register or instantiate provider adapters.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from .models import IntegrationKind, ProviderFamily


def normalize_text(value: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").casefold())


@dataclass(frozen=True, slots=True)
class ProviderSpec:
    key: str
    display_name: str
    family: ProviderFamily
    integration_kind: IntegrationKind
    registry_match_terms: tuple[str, ...]
    process_names: tuple[str, ...]
    process_path_terms: tuple[str, ...] = ()
    notes: tuple[str, ...] = ()

    def matches_application(self, display_name: str | None, publisher: str | None = None) -> bool:
        candidate = normalize_text(display_name)
        publisher_text = normalize_text(publisher)
        terms = tuple(normalize_text(term) for term in self.registry_match_terms)
        return any(term and term in candidate for term in terms) or any(
            term and term in publisher_text for term in terms
        )

    def matches_process(self, name: str | None, executable_path: str | None = None) -> bool:
        candidate = str(name or "").casefold()
        expected = {item.casefold() for item in self.process_names}
        if candidate not in expected:
            return False
        if not self.process_path_terms:
            return True
        path = str(executable_path or "").casefold().replace("/", "\\")
        return any(term.casefold().replace("/", "\\") in path for term in self.process_path_terms)


# IBKR is deliberately absent: it belongs to the TTL Gateway Engine.
# Keep this list aligned with the ten Desktop providers, not the Gateway catalogue.
DESKTOP_PROVIDER_SPECS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        key="mt4",
        display_name="MetaTrader 4",
        family=ProviderFamily.DESKTOP,
        integration_kind=IntegrationKind.TTL_BRIDGE,
        registry_match_terms=("MetaTrader 4", "MetaTrader4", "MT4"),
        process_names=("terminal.exe",),
        process_path_terms=("metatrader 4", "metatrader4", "\\mt4\\"),
        notes=("A terminal.exe process is matched only when its path contains an MT4-specific marker.",
               "Existing TTLBridge.mq4 pairing remains owned by the current MT4 bridge implementation."),
    ),
    ProviderSpec(
        key="mt5",
        display_name="MetaTrader 5",
        family=ProviderFamily.DESKTOP,
        integration_kind=IntegrationKind.NATIVE,
        registry_match_terms=("MetaTrader 5", "MetaTrader5", "MT5"),
        process_names=("terminal64.exe", "terminal.exe"),
        process_path_terms=("metatrader 5", "metatrader5", "\\mt5\\"),
        notes=("Multiple MT5 terminal installations and processes are returned separately.",
               "Native session attachment will be implemented in the MT5 provider plugin stage."),
    ),
    ProviderSpec(
        key="ctrader",
        display_name="cTrader",
        family=ProviderFamily.DESKTOP,
        integration_kind=IntegrationKind.OAUTH,
        registry_match_terms=("cTrader", "Spotware"),
        process_names=("ctrader.exe",),
        notes=("Local application discovery is separate from the existing TTL/Spotware OAuth authorization flow.",),
    ),
    ProviderSpec(
        key="motivewave",
        display_name="MotiveWave",
        family=ProviderFamily.DESKTOP,
        integration_kind=IntegrationKind.TTL_BRIDGE,
        registry_match_terms=("MotiveWave",),
        process_names=("motivewave.exe",),
        notes=("Existing MotiveWave pairing and bridge contracts remain authoritative.",),
    ),
    ProviderSpec(
        key="multicharts",
        display_name="MultiCharts",
        family=ProviderFamily.DESKTOP,
        integration_kind=IntegrationKind.TTL_BRIDGE,
        registry_match_terms=("MultiCharts", "Multi Charts"),
        process_names=("multicharts.exe", "multicharts64.exe"),
        notes=("Discovery does not install, configure, or replace the existing TTL MultiCharts bridge.",),
    ),
    ProviderSpec(
        key="ninjatrader",
        display_name="NinjaTrader",
        family=ProviderFamily.DESKTOP,
        integration_kind=IntegrationKind.TTL_BRIDGE,
        registry_match_terms=("NinjaTrader",),
        process_names=("ninjatrader.exe",),
        notes=("Existing NinjaTrader AddOn/bridge remains the provider communication boundary.",),
    ),
    ProviderSpec(
        key="quantower",
        display_name="Quantower",
        family=ProviderFamily.DESKTOP,
        integration_kind=IntegrationKind.TTL_BRIDGE,
        registry_match_terms=("Quantower",),
        process_names=("quantower.exe",),
        notes=("Existing Quantower bridge remains unchanged; account discovery requires its authorized native integration.",),
    ),
    ProviderSpec(
        key="sierra-chart",
        display_name="Sierra Chart",
        family=ProviderFamily.DESKTOP,
        integration_kind=IntegrationKind.TTL_BRIDGE,
        registry_match_terms=("Sierra Chart", "SierraChart"),
        process_names=("sierrachart.exe", "sierrachart_64.exe"),
        notes=("Existing DTC configuration and adapter contracts remain unchanged.",),
    ),
    ProviderSpec(
        key="tradestation",
        display_name="TradeStation",
        family=ProviderFamily.DESKTOP,
        integration_kind=IntegrationKind.OAUTH,
        registry_match_terms=("TradeStation", "Trade Station"),
        process_names=("tradestation.exe",),
        notes=("Desktop detection is supplementary; provider authentication remains within the existing TradeStation integration.",),
    ),
    ProviderSpec(
        key="trading-technologies",
        display_name="Trading Technologies",
        family=ProviderFamily.DESKTOP,
        integration_kind=IntegrationKind.SDK,
        registry_match_terms=("Trading Technologies", "TT Desktop"),
        process_names=("tt.exe", "ttw.exe"),
        notes=("Application detection does not imply an authenticated SDK session.",),
    ),
)


def get_desktop_provider_spec(provider_key: str) -> ProviderSpec:
    normalized = str(provider_key or "").strip().casefold()
    for spec in DESKTOP_PROVIDER_SPECS:
        if spec.key == normalized:
            return spec
    raise KeyError(f"Unknown Desktop Agent provider key: {provider_key}")


def desktop_provider_keys() -> tuple[str, ...]:
    return tuple(spec.key for spec in DESKTOP_PROVIDER_SPECS)
