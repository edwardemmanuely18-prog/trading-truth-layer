from __future__ import annotations

from pathlib import Path

import pytest
from fastapi import HTTPException

from app.services.evidence_acquisition.provider_identity import (
    TransportIdentity,
    resolve_provider_identity,
)
from app.services.evidence_acquisition.provider_runtime_capability import (
    evaluate_provider_runtime_readiness,
    get_provider_runtime_capability,
    load_provider_runtime_capability_catalogue,
)


def test_capability_contract_matches_all_canonical_provider_and_transport_identities():
    from app.services.evidence_acquisition.provider_identity import load_provider_identity_catalogue

    capability = load_provider_runtime_capability_catalogue(validate_evidence_paths=True)
    identity = load_provider_identity_catalogue()

    assert capability["contract_id"] == "ttl.provider-runtime-capability"
    assert len(capability["providers"]) == len(identity["providers"]) == 28
    assert {
        (item["provider_id"], item["engine_id"])
        for item in capability["providers"]
    } == {
        (item["provider_id"], item["engine_id"])
        for item in identity["providers"]
    }
    assert {
        item["transport_id"] for item in capability["transports"]
    } == {
        item["transport_id"] for item in identity["transports"]
    }
    assert all(item["provider_connection_eligible"] is False for item in capability["transports"])


@pytest.mark.parametrize(
    ("alias", "engine", "provider_id", "readiness"),
    [
        ("MT4", "desktop_trading", "mt4", "adapter_contract_verified"),
        ("MetaTrader 5", "desktop_trading", "mt5", "adapter_contract_verified"),
        ("cTrader", "desktop_trading", "ctrader", "adapter_contract_verified"),
        ("IBKR Gateway", "gateway", "ibkr", "adapter_contract_verified"),
        ("SWIFT API", "financial", "swift", "adapter_contract_verified"),
    ],
)
def test_verified_adapter_contracts_are_connection_eligible_but_not_live_verified(
    alias, engine, provider_id, readiness
):
    result = evaluate_provider_runtime_readiness(alias, engine_hint=engine)

    assert result["provider_id"] == provider_id
    assert result["readiness_state"] == readiness
    assert result["adapter_contract_verified"] is True
    assert result["connection_test_eligible"] is True
    assert result["new_connection_eligible"] is True
    assert result["runtime_registered"] is False
    assert result["runtime_state"] == "not_registered"
    assert result["live_provider_connection"] == "not_verified"
    assert result["can_acquire_evidence"] is False
    assert result["verification_evidence"]


def test_live_evidence_acquisition_requires_independent_runtime_registry_certification_and_connection():
    result = evaluate_provider_runtime_readiness(
        "MT4",
        engine_hint="desktop_trading",
        runtime_registered=True,
        engine_registry_registered=True,
        certified=True,
        connection_state="connected",
    )

    assert result["new_connection_eligible"] is True
    assert result["runtime_registered"] is True
    assert result["engine_registry_registered"] is True
    assert result["certified"] is True
    assert result["can_acquire_evidence"] is True
    assert result["live_provider_connection"] == "not_verified"


@pytest.mark.parametrize(
    ("provider", "engine", "readiness"),
    [
        ("Binance", "gateway", "verification_pending"),
        ("Bybit", "gateway", "verification_pending"),
        ("Kraken", "gateway", "verification_pending"),
        ("NinjaTrader", "desktop_trading", "verification_pending"),
        ("TradeStation", "gateway", "verification_pending"),
        ("CQG", "gateway", "not_implemented"),
        ("Addepar", "financial", "not_implemented"),
        ("Bank", "financial", "compatibility_only"),
        ("IBKR Desktop", "desktop_trading", "verification_pending"),
    ],
)
def test_unverified_planned_and_compatibility_adapters_are_not_connection_eligible(
    provider, engine, readiness
):
    result = evaluate_provider_runtime_readiness(provider, engine_hint=engine)

    assert result["readiness_state"] == readiness
    assert result["new_connection_eligible"] is False
    assert result["connection_test_eligible"] is False
    assert result["can_acquire_evidence"] is False
    assert result["live_provider_connection"] == "not_verified"


def test_transport_and_unknown_identities_never_become_provider_connections():
    transport = resolve_provider_identity("FIX")
    assert isinstance(transport, TransportIdentity)
    result = evaluate_provider_runtime_readiness("FIX", engine_hint="gateway")
    assert result["identity_kind"] == "transport"
    assert result["readiness_state"] == "transport_only"
    assert result["new_connection_eligible"] is False
    assert get_provider_runtime_capability("FIX", engine_hint="gateway") is None

    unknown = evaluate_provider_runtime_readiness("not-a-provider", engine_hint="gateway")
    assert unknown["identity_kind"] == "unknown"
    assert unknown["readiness_state"] == "unknown"
    assert unknown["new_connection_eligible"] is False


def test_new_connection_api_gate_uses_the_same_adapter_readiness_contract():
    from app.api.routes.provider_connections import _validate_new_provider_identity

    for provider, engine in [
        ("MT4", "desktop_trading"),
        ("MT5", "desktop_trading"),
        ("cTrader", "desktop_trading"),
        ("IBKR Gateway", "gateway"),
        ("SWIFT", "financial"),
    ]:
        _validate_new_provider_identity(provider, engine_key=engine)

    for provider, engine in [
        ("Binance", "gateway"),
        ("MotiveWave", "desktop_trading"),
        ("TradeStation", "gateway"),
    ]:
        with pytest.raises(HTTPException) as exc:
            _validate_new_provider_identity(provider, engine_key=engine)
        assert exc.value.status_code == 409
        assert exc.value.detail["code"] == "provider_adapter_not_ready"
        assert exc.value.detail["readiness"]["live_provider_connection"] == "not_verified"


def test_transport_and_legacy_api_restrictions_remain_more_specific_than_readiness():
    from app.api.routes.provider_connections import _validate_new_provider_identity

    with pytest.raises(HTTPException) as transport:
        _validate_new_provider_identity("FIX", engine_key="gateway")
    assert transport.value.detail["code"] == "provider_identity_is_transport"

    with pytest.raises(HTTPException) as legacy:
        _validate_new_provider_identity("IBKR Desktop", engine_key="desktop_trading")
    assert legacy.value.detail["code"] == "provider_legacy_identity_not_enrollable"

    with pytest.raises(HTTPException) as bank:
        _validate_new_provider_identity("Bank", engine_key="financial")
    assert bank.value.detail["code"] == "provider_legacy_identity_not_enrollable"


def test_runtime_capability_contract_mirrors_match_shared_source():
    repository_root = Path(__file__).resolve().parents[2]
    canonical = (
        repository_root / "shared" / "contracts" / "provider_runtime_capability_catalogue.json"
    ).read_bytes()
    backend_mirror = (
        repository_root
        / "backend"
        / "app"
        / "services"
        / "evidence_acquisition"
        / "provider_runtime_capability_catalogue.json"
    ).read_bytes()
    frontend_mirror = (
        repository_root
        / "frontend"
        / "src"
        / "generated"
        / "provider_runtime_capability_catalogue.json"
    ).read_bytes()

    assert backend_mirror == canonical
    assert frontend_mirror == canonical
