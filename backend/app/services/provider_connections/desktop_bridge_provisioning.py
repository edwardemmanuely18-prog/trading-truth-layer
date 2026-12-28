"""Shared Desktop provider runtime and bridge classification.

This catalogue classifies the execution boundary. A DIRECT entry does not by
itself certify that a native client is installed or that a provider is usable.
Operational readiness is determined by the provider resolver and live
connectivity/verification checks.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import secrets
from typing import Final


class DesktopConnectionMode(str, Enum):
    DIRECT = "direct"
    LOCAL_BRIDGE = "local_bridge"
    PAIRING_AGENT = "pairing_agent"
    NATIVE_CONNECTOR = "provider_native_connector"


class BridgePairingState(str, Enum):
    NOT_APPLICABLE = "not_applicable"
    PENDING = "pending"
    PAIRED = "paired"
    EXPIRED = "expired"
    REVOKED = "revoked"


@dataclass(frozen=True, slots=True)
class DesktopBridgeDefinition:
    provider: str
    mode: DesktopConnectionMode
    bridge_name: str | None
    bridge_version: str | None
    template_path: str | None
    production_endpoint: str | None
    local_endpoint: str | None
    pairing_supported: bool
    environment_discovery: str


_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_MT4_TEMPLATE = str(_BACKEND_ROOT / "assets" / "bridges" / "mt4" / "TTLBridge.mq4")
_MT5_TEMPLATE = str(_BACKEND_ROOT / "assets" / "bridges" / "mt5" / "TTLBridge.mq5")


DESKTOP_BRIDGE_DEFINITIONS: Final[dict[str, DesktopBridgeDefinition]] = {
    "metatrader 5": DesktopBridgeDefinition(
        "MetaTrader 5", DesktopConnectionMode.NATIVE_CONNECTOR,
        "TTL MT5 Expert Advisor", "1.0", _MT5_TEMPLATE,
        None, None, True, "provider_native",
    ),
    "metatrader 4": DesktopBridgeDefinition(
        "MetaTrader 4", DesktopConnectionMode.NATIVE_CONNECTOR,
        "TTL MT4 Expert Advisor", "1.1", _MT4_TEMPLATE,
        None,
        None,
        True, "provider_native",
    ),
    "motivewave": DesktopBridgeDefinition(
        "MotiveWave", DesktopConnectionMode.PAIRING_AGENT,
        "TTL MotiveWave Bridge", "1.1", None,
        "https://www.tradingtruthlayer.com/api/evidence-acquisition/motivewave-bridge",
        "http://127.0.0.1:17841",
        True, "provider_native",
    ),
    "ninjatrader": DesktopBridgeDefinition(
        "NinjaTrader", DesktopConnectionMode.LOCAL_BRIDGE,
        "TTL NinjaTrader Bridge", "1.2", None, None,
        "http://127.0.0.1:17843",
        False, "provider_native_or_not_captured",
    ),
    "sierra chart": DesktopBridgeDefinition(
        "Sierra Chart", DesktopConnectionMode.LOCAL_BRIDGE,
        "TTL Sierra Chart Bridge", None, None, None, None,
        False, "provider_native_or_not_captured",
    ),
    "multicharts": DesktopBridgeDefinition(
        "MultiCharts", DesktopConnectionMode.LOCAL_BRIDGE,
        "TTL MultiCharts Bridge", "5.0", None, None,
        "http://127.0.0.1:17842",
        False, "provider_native_or_not_captured",
    ),
    "quantower": DesktopBridgeDefinition(
        "Quantower", DesktopConnectionMode.LOCAL_BRIDGE,
        "TTL Quantower Bridge", "1.0", None, None,
        "http://127.0.0.1:17855",
        False, "provider_native_or_not_captured",
    ),
    "ctrader": DesktopBridgeDefinition(
        "cTrader", DesktopConnectionMode.DIRECT,
        None, None, None, None, None, False, "provider_native",
    ),
    "interactive brokers": DesktopBridgeDefinition(
        "Interactive Brokers", DesktopConnectionMode.DIRECT,
        None, None, None, None, None, False,
        "provider_native_tws_or_ib_gateway_endpoint_required",
    ),
    "tradestation": DesktopBridgeDefinition(
        "TradeStation", DesktopConnectionMode.DIRECT,
        None, None, None, None, None, False,
        "provider_native_desktop_client_factory_required",
    ),
    "trading technologies": DesktopBridgeDefinition(
        "Trading Technologies", DesktopConnectionMode.DIRECT,
        None, None, None, None, None, False,
        "provider_native_sdk_client_factory_required",
    ),
}


_PROVIDER_ALIASES: Final[dict[str, str]] = {
    "mt4": "metatrader 4",
    "metatrader4": "metatrader 4",
    "mt5": "metatrader 5",
    "metatrader5": "metatrader 5",
    "sierrachart": "sierra chart",
    "ibkr": "interactive brokers",
    "interactive_brokers": "interactive brokers",
    "ibkr desktop": "interactive brokers",
    "ibkr gateway": "interactive brokers",
    "ibkr_gateway": "interactive brokers",
    "interactive brokers gateway": "interactive brokers",
    "interactive_brokers_gateway": "interactive brokers",
    "trader workstation": "interactive brokers",
    "trader workstation (tws)": "interactive brokers",
    "tws": "interactive brokers",
    "trade station": "tradestation",
    "trade_station": "tradestation",
    "tradingtechnologies": "trading technologies",
    "trading_technologies": "trading technologies",
    "tt": "trading technologies",
    "c trader": "ctrader",
    "c_trader": "ctrader",
    "multi charts": "multicharts",
}


def normalize_desktop_provider(provider: str) -> str:
    """Return the canonical bridge-catalogue key for a Desktop provider."""
    key = " ".join(str(provider or "").strip().lower().split())
    return _PROVIDER_ALIASES.get(key, key)


def get_bridge_definition(provider: str) -> DesktopBridgeDefinition:
    key = normalize_desktop_provider(provider)
    try:
        return DESKTOP_BRIDGE_DEFINITIONS[key]
    except KeyError as exc:
        raise ValueError(f"Unsupported desktop provider '{provider}'.") from exc


def generate_pairing_token() -> str:
    return secrets.token_urlsafe(24)


def environment_to_bridge_target(
    environment: str,
    definition: DesktopBridgeDefinition,
) -> str | None:
    normalized = str(environment or "demo").strip().lower()
    if normalized in {"live", "production", "prod"}:
        return definition.production_endpoint
    return definition.local_endpoint
