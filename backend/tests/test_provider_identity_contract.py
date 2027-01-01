from __future__ import annotations

from pathlib import Path

import pytest

from app.api.acquisition_entitlement import (
    normalize_engine_key as normalize_entitlement_engine_key,
    normalize_provider_code,
)
from app.services.evidence_acquisition.provider_identity import (
    AmbiguousProviderIdentityError,
    normalize_engine_id,
    normalize_identity_key,
    normalize_provider_id,
    provider_identities_for_engine,
    resolve_provider_identity,
)


TARGETS = {
    "desktop_trading": {"mt4", "mt5", "ctrader", "ninjatrader"},
    "gateway": {"ibkr", "match_trader", "dxtrade", "rithmic", "cqg", "trading_technologies"},
    "financial": {"addepar", "fundcount", "simcorp_one", "ss_c_geneva", "bloomberg_aim"},
}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("Desktop Trading Engine", "desktop_trading"),
        ("desktop_trading_engine", "desktop_trading"),
        ("Gateway Engine", "gateway"),
        ("gateway_trading_engine", "gateway"),
        ("Financial Engine", "financial"),
    ],
)
def test_engine_aliases_resolve_to_canonical_ids(raw, expected):
    assert normalize_engine_id(raw) == expected


def test_unknown_engine_fails_closed():
    assert normalize_engine_id("some future engine") is None


@pytest.mark.parametrize(
    ("raw", "expected", "engine"),
    [
        ("MT4", "mt4", "desktop_trading"),
        ("MetaTrader_5", "mt5", "desktop_trading"),
        ("c Trader", "ctrader", "desktop_trading"),
        ("Ninja Trader", "ninjatrader", "desktop_trading"),
        ("Interactive Brokers Gateway", "ibkr", "gateway"),
        ("IBKR", "ibkr", "gateway"),
        ("TWS", "ibkr", "gateway"),
        ("Match-Trader", "match_trader", "gateway"),
        ("DX trade", "dxtrade", "gateway"),
        ("Rithmic", "rithmic", "gateway"),
        ("CQG WebAPI", "cqg", "gateway"),
        ("TT", "trading_technologies", "gateway"),
        ("Addepar", "addepar", "financial"),
        ("Fund Count", "fundcount", "financial"),
        ("SimCorp", "simcorp_one", "financial"),
        ("SS&C Geneva", "ss_c_geneva", "financial"),
        ("Bloomberg AIM", "bloomberg_aim", "financial"),
    ],
)
def test_target_provider_aliases_resolve_to_canonical_identity(raw, expected, engine):
    identity = resolve_provider_identity(raw, engine_hint=engine)
    assert identity is not None
    assert identity.provider_id == expected
    assert identity.engine_id == engine
    assert identity.target is True


def test_ibkr_legacy_desktop_label_requires_engine_context_and_maps_to_gateway_canonically():
    with pytest.raises(AmbiguousProviderIdentityError):
        resolve_provider_identity("Interactive Brokers Desktop")

    desktop = resolve_provider_identity("Interactive Brokers Desktop", engine_hint="desktop_trading")
    gateway = resolve_provider_identity("Interactive Brokers Desktop", engine_hint="gateway")
    assert desktop is not None and desktop.provider_id == "ibkr_desktop_legacy"
    assert desktop.engine_id == "desktop_trading"
    assert desktop.target is False
    assert gateway is not None and gateway.provider_id == "ibkr"

    with pytest.raises(AmbiguousProviderIdentityError):
        resolve_provider_identity("IBKR")
    canonical = resolve_provider_identity("IBKR", engine_hint="gateway")
    legacy = resolve_provider_identity("IBKR", engine_hint="desktop_trading")
    assert canonical is not None and canonical.provider_id == "ibkr"
    assert legacy is not None and legacy.provider_id == "ibkr_desktop_legacy"


def test_trading_technologies_legacy_desktop_name_is_contextual_but_gateway_is_canonical():
    gateway = resolve_provider_identity("Trading Technologies", engine_hint="gateway")
    legacy_desktop = resolve_provider_identity("Trading Technologies", engine_hint="desktop_engine")
    assert gateway is not None
    assert legacy_desktop is not None
    assert gateway.provider_id == "trading_technologies"
    assert gateway.target is True
    assert legacy_desktop.provider_id == "trading_technologies_desktop_legacy"
    assert legacy_desktop.target is False
    with pytest.raises(AmbiguousProviderIdentityError):
        resolve_provider_identity("Trading Technologies")


def test_tradestation_requires_engine_context_when_both_legacy_paths_are_possible():
    with pytest.raises(AmbiguousProviderIdentityError):
        resolve_provider_identity("TradeStation")
    desktop = resolve_provider_identity("TradeStation", engine_hint="desktop_trading")
    gateway = resolve_provider_identity("TradeStation", engine_hint="gateway")
    assert desktop is not None and desktop.provider_id == "tradestation_desktop"
    assert gateway is not None and gateway.provider_id == "tradestation_gateway"


@pytest.mark.parametrize("transport", ["FIX", "REST API", "WebSocket", "gRPC", "OpenAPI"])
def test_gateway_protocols_are_transport_identities_not_providers(transport):
    identity = resolve_provider_identity(transport)
    assert identity is not None
    assert identity.kind == "transport"
    assert identity.engine_id == "gateway"
    assert not hasattr(identity, "provider_id")
    assert normalize_provider_id(transport) is None


def test_unknown_provider_is_not_defaulted_to_desktop():
    assert resolve_provider_identity("unregistered broker") is None
    assert normalize_provider_id("unregistered broker") is None


@pytest.mark.parametrize("engine, expected", TARGETS.items())
def test_target_provider_sets_are_exact(engine, expected):
    actual = {
        item.provider_id
        for item in provider_identities_for_engine(engine, target_only=True)
    }
    assert actual == expected


def test_identity_key_normalization_is_stable():
    assert normalize_identity_key("SS&C Geneva") == "sscgeneva"
    assert normalize_identity_key("MetaTrader_5") == "metatrader5"


@pytest.mark.parametrize(
    ("provider", "engine", "expected"),
    [
        ("Interactive Brokers Desktop", "desktop_trading_engine", "ibkr"),
        ("IBKR Gateway", "gateway_engine", "ibkr"),
        ("TT", "desktop_trading", "trading_technologies"),
        ("Trading Technologies", "gateway", "trading_technologies"),
        ("TradeStation", "desktop_engine", "tradestation"),
        ("TradeStation", "gateway", "tradestation"),
        ("FIX", "gateway", "fix"),
        ("REST API", "gateway", "rest_api"),
        ("WebSocket", "gateway", "websocket"),
    ],
)
def test_entitlement_provider_codes_use_persisted_engine_context(provider, engine, expected):
    assert normalize_provider_code(provider, engine_key=engine) == expected


def test_entitlement_engine_normalization_uses_canonical_contract_and_preserves_reporting():
    assert normalize_entitlement_engine_key("desktop_trading_engine") == "desktop_trading"
    assert normalize_entitlement_engine_key("gateway_engine") == "gateway"
    assert normalize_entitlement_engine_key("financial_engine") == "financial"
    assert normalize_entitlement_engine_key("provider_reporting_engine") == "reporting"


def test_context_free_legacy_provider_code_normalization_remains_compatible():
    assert normalize_provider_code("interactive_brokers") == "ibkr"
    assert normalize_provider_code("metatrader_5") == "mt5"
    assert normalize_provider_code("institutional_https_json_v1") == "institutional-https-json-v1"

def test_non_catalogue_reporting_provider_alias_uses_legacy_fallback():
    assert normalize_provider_code(
        "institutional_https_json_v1",
        engine_key="provider_reporting_engine",
    ) == "institutional-https-json-v1"


def test_backend_and_frontend_identity_mirrors_match_the_canonical_contract():
    repository_root = Path(__file__).resolve().parents[2]
    canonical = (
        repository_root
        / "shared"
        / "contracts"
        / "provider_identity_catalogue.json"
    ).read_bytes()
    backend_mirror = (
        repository_root
        / "backend"
        / "app"
        / "services"
        / "evidence_acquisition"
        / "provider_identity_catalogue.json"
    ).read_bytes()
    frontend_mirror = (
        repository_root
        / "frontend"
        / "src"
        / "generated"
        / "provider_identity_catalogue.json"
    ).read_bytes()

    assert backend_mirror == canonical
    assert frontend_mirror == canonical


def test_entitlement_normalizer_propagates_ambiguous_provider_identity(monkeypatch):
    from app.api import acquisition_entitlement

    def ambiguous(*args, **kwargs):
        raise AmbiguousProviderIdentityError("ambiguous provider alias")

    monkeypatch.setattr(acquisition_entitlement, "resolve_provider_identity", ambiguous)
    with pytest.raises(AmbiguousProviderIdentityError):
        normalize_provider_code("legacy ambiguous alias", engine_key="gateway")


def test_runtime_provider_registry_uses_engine_qualified_canonical_identity():
    from app.services.evidence_acquisition.runtime import EvidenceAcquisitionRuntime

    runtime = EvidenceAcquisitionRuntime()
    desktop_provider = object()
    gateway_provider = object()

    runtime.register_provider(
        "TradeStation",
        "desktop_trading",
        desktop_provider,
    )
    runtime.register_provider(
        "TradeStation",
        "gateway",
        gateway_provider,
    )

    assert runtime.statistics.registered_providers == 2
    assert runtime.providers.get("TradeStation", "desktop_trading").provider is desktop_provider
    assert runtime.providers.get("Trade Station", "gateway").provider is gateway_provider
    with pytest.raises(KeyError, match="ambiguous across registered engines"):
        runtime.providers.get("TradeStation")


def test_runtime_provider_registry_rejects_duplicate_alias_within_engine():
    from app.services.evidence_acquisition.runtime import EvidenceAcquisitionRuntime

    runtime = EvidenceAcquisitionRuntime()
    runtime.register_provider("MetaTrader 4", "desktop_trading", object())

    with pytest.raises(ValueError, match="already registered"):
        runtime.register_provider("MT4", "desktop_trading", object())


def test_desktop_engine_registry_resolves_canonical_aliases_and_rejects_duplicates():
    from app.services.evidence_acquisition.desktop_trading_engine.registry import (
        ProviderDescriptor as DesktopProviderDescriptor,
        ProviderRegistry as DesktopProviderRegistry,
    )
    from app.services.evidence_acquisition.desktop_trading_engine.translators import DesktopTranslator

    registry = DesktopProviderRegistry()
    registry.register(
        DesktopProviderDescriptor(
            name="MetaTrader 4",
            version="test",
            translator=DesktopTranslator(),
        )
    )

    assert registry.exists("MT4") is True
    assert registry.get("MT4").provider_id == "mt4"
    with pytest.raises(Exception, match="already registered"):
        registry.register(
            DesktopProviderDescriptor(
                name="MT4",
                version="test",
                translator=DesktopTranslator(),
            )
        )


def test_gateway_engine_registry_resolves_aliases_and_keeps_transports_distinct():
    from app.services.evidence_acquisition.gateway_engine.models import GatewayType
    from app.services.evidence_acquisition.gateway_engine.registry import (
        GatewayProviderRegistry,
        ProviderDescriptor as GatewayProviderDescriptor,
        ProviderRegistrationError,
    )

    registry = GatewayProviderRegistry()
    ibkr = object()
    descriptor = GatewayProviderDescriptor(
        provider_name="Interactive Brokers",
        gateway_type=GatewayType.UNKNOWN,
    )
    registry.register(descriptor, ibkr)

    assert descriptor.provider_id == "ibkr"
    assert descriptor.engine_id == "gateway"
    assert registry.exists("IBKR") is True
    assert registry.get("TWS") is ibkr

    with pytest.raises(ProviderRegistrationError, match="already registered"):
        registry.register(
            GatewayProviderDescriptor(
                provider_name="IBKR",
                gateway_type=GatewayType.UNKNOWN,
            ),
            object(),
        )

    fix_descriptor = GatewayProviderDescriptor(
        provider_name="FIX",
        gateway_type=GatewayType.UNKNOWN,
    )
    assert fix_descriptor.identity_kind == "transport"
    assert fix_descriptor.transport_id == "fix"
    assert fix_descriptor.provider_id is None


def test_financial_engine_registry_resolves_swift_aliases_without_duplicate_registration():
    from app.services.evidence_acquisition.financial_engine.provider import (
        FinancialProvider,
        FinancialProviderRegistry,
        ProviderCapability,
        ProviderDescriptor as FinancialProviderDescriptor,
    )

    class FakeFinancialProvider(FinancialProvider):
        def __init__(self, name: str):
            super().__init__(connector=object())
            self._descriptor = FinancialProviderDescriptor(
                name=name,
                display_name=name,
                version="test",
                description="test provider",
                vendor="test",
            )

        def descriptor(self):
            return self._descriptor

        def capability(self):
            return ProviderCapability()

        def acquire(self):
            return []

    registry = FinancialProviderRegistry()
    swift = FakeFinancialProvider("SWIFT")
    registry.register(swift)

    assert registry.provider("SWIFT API") is swift
    with pytest.raises(ValueError, match="already registered"):
        registry.register(FakeFinancialProvider("SWIFT API"))


def test_new_provider_connection_boundary_rejects_transport_and_planned_provider():
    from fastapi import HTTPException
    from app.api.routes.provider_connections import _validate_new_provider_identity

    # IBKR is in active implementation and remains eligible for Gateway
    # connection testing/creation.
    _validate_new_provider_identity("IBKR Gateway", engine_key="gateway")

    with pytest.raises(HTTPException) as transport:
        _validate_new_provider_identity("FIX", engine_key="gateway")
    assert transport.value.status_code == 422
    assert transport.value.detail["code"] == "provider_identity_is_transport"

    with pytest.raises(HTTPException) as planned:
        _validate_new_provider_identity("CQG", engine_key="gateway")
    assert planned.value.status_code == 409
    assert planned.value.detail["code"] == "provider_implementation_pending"

    with pytest.raises(HTTPException) as wrong_engine:
        _validate_new_provider_identity("MT4", engine_key="gateway")
    assert wrong_engine.value.status_code == 422
    assert wrong_engine.value.detail["code"] == "provider_engine_mismatch"

    with pytest.raises(HTTPException) as legacy:
        _validate_new_provider_identity("IBKR Desktop", engine_key="desktop_trading")
    assert legacy.value.status_code == 409
    assert legacy.value.detail["code"] == "provider_legacy_identity_not_enrollable"

    with pytest.raises(HTTPException) as bank_placeholder:
        _validate_new_provider_identity("Bank", engine_key="financial")
    assert bank_placeholder.value.status_code == 409
    assert bank_placeholder.value.detail["code"] == "provider_legacy_identity_not_enrollable"
