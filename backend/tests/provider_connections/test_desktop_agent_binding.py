from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.services.provider_connections.desktop_agent_binding import (
    DesktopAgentBindingValidationError,
    build_desktop_agent_binding,
    desktop_agent_provider_key,
)


NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
AGENT_ID = "a5d2f4b2-6149-4a4c-8fc4-24c522deed10"
INSTALLATION_ID = "1" * 64
ACCOUNT_REF = "2" * 64
INVENTORY_SHA = "3" * 64
NATIVE_ACCOUNT_ID = "NATIVE-ACCOUNT-987654"


def valid_rows(
    *,
    agent_status: str = "active",
    provider_key: str = "mt5",
    provider_status: str = "running",
    account_environment: str = "demo",
    account_ref: str | None = ACCOUNT_REF,
    collected_age: timedelta = timedelta(seconds=20),
    received_age: timedelta = timedelta(seconds=10),
) -> tuple[dict, dict]:
    agent = {
        "agent_id": AGENT_ID,
        "agent_label": "Trading Computer",
        "agent_status": agent_status,
        "last_seen_at": NOW - timedelta(seconds=5),
    }
    provider = {
        "provider_key": provider_key,
        "status": provider_status,
        "installations": [
            {
                "installation_id": INSTALLATION_ID,
                "display_name": "MetaTrader 5",
                "publisher": "MetaQuotes Ltd.",
                "display_version": "5.00",
                "local_path": "C:\\\\Sensitive\\\\Local\\\\Path",
            }
        ],
        "accounts": [],
        "readiness": {
            "status": "ready",
            "reason_code": "terminal_detected",
            "checked_at": NOW.isoformat(),
        },
    }
    if account_ref is not None:
        provider["accounts"].append(
            {
                "account_ref": account_ref,
                "installation_ref": INSTALLATION_ID,
                "account_label": "Account ••••7654",
                "broker_name": "Example Broker",
                "server_name": "Example-Demo",
                "environment": account_environment,
                "currency": "USD",
                "connection_state": "connected",
                "source": "provider_native",
                # A malicious/legacy extra must not pass into the binding projection.
                "native_account_id": NATIVE_ACCOUNT_ID,
            }
        )
    payload = {
        "schema_version": 1,
        "platform": "windows",
        "discovered_at": (NOW - collected_age).isoformat(),
        "providers": [provider],
    }
    inventory = {
        "inventory_sha256": INVENTORY_SHA,
        "collected_at": NOW - collected_age,
        "received_at": NOW - received_age,
        "inventory_payload": payload,
    }
    return agent, inventory


def bind(
    agent: dict,
    inventory: dict,
    *,
    environment: str = "demo",
    account_ref: str | None = ACCOUNT_REF,
    installation_id: str = INSTALLATION_ID,
):
    return build_desktop_agent_binding(
        connection_provider="MetaTrader 5",
        connection_environment=environment,
        agent_row=agent,
        inventory_row=inventory,
        installation_id=installation_id,
        account_ref=account_ref,
        expected_inventory_sha256=INVENTORY_SHA,
        bound_by_user_id=17,
        now=NOW,
    )


def test_provider_aliases_normalize_to_agent_catalogue_keys() -> None:
    assert desktop_agent_provider_key("MetaTrader 5") == "mt5"
    assert desktop_agent_provider_key("MetaTrader_4") == "mt4"
    assert desktop_agent_provider_key("Sierra Chart") == "sierra-chart"
    assert desktop_agent_provider_key("Trading Technologies") == "trading-technologies"
    assert desktop_agent_provider_key("TT") == "trading-technologies"


def test_valid_binding_contains_only_opaque_account_and_installation_references() -> None:
    agent, inventory = valid_rows()
    result = bind(agent, inventory)

    assert result["binding_status"] == "discovery_bound"
    assert result["provider_verification_status"] == "not_verified"
    assert result["agent"]["agent_id"] == AGENT_ID
    assert result["installation"]["installation_id"] == INSTALLATION_ID
    assert result["account"]["account_ref"] == ACCOUNT_REF
    assert result["account"]["account_label"] == "Account ••••7654"
    serialized = repr(result)
    assert NATIVE_ACCOUNT_ID not in serialized
    assert "local_path" not in serialized
    assert "Sensitive" not in serialized


def test_account_selection_is_required_when_inventory_reports_accounts() -> None:
    agent, inventory = valid_rows()
    with pytest.raises(DesktopAgentBindingValidationError) as error:
        bind(agent, inventory, account_ref=None)
    assert error.value.code == "desktop_agent_account_selection_required"


def test_account_must_belong_to_selected_installation() -> None:
    agent, inventory = valid_rows()
    inventory["inventory_payload"]["providers"][0]["accounts"][0]["installation_ref"] = "9" * 64
    with pytest.raises(DesktopAgentBindingValidationError) as error:
        bind(agent, inventory)
    assert error.value.code == "desktop_agent_account_not_found"


def test_stale_heartbeat_is_rejected() -> None:
    agent, inventory = valid_rows()
    agent["last_seen_at"] = NOW - timedelta(minutes=11)
    with pytest.raises(DesktopAgentBindingValidationError) as error:
        bind(agent, inventory)
    assert error.value.code == "desktop_agent_inventory_stale"


def test_stale_inventory_receipt_is_rejected() -> None:
    agent, inventory = valid_rows(received_age=timedelta(minutes=11))
    with pytest.raises(DesktopAgentBindingValidationError) as error:
        bind(agent, inventory)
    assert error.value.code == "desktop_agent_inventory_stale"


def test_changed_inventory_checksum_is_rejected() -> None:
    agent, inventory = valid_rows()
    inventory["inventory_sha256"] = "4" * 64
    with pytest.raises(DesktopAgentBindingValidationError) as error:
        bind(agent, inventory)
    assert error.value.code == "desktop_agent_inventory_changed"


def test_revoked_agent_is_rejected() -> None:
    agent, inventory = valid_rows(agent_status="revoked")
    with pytest.raises(DesktopAgentBindingValidationError) as error:
        bind(agent, inventory)
    assert error.value.code == "desktop_agent_not_active"


def test_undetected_provider_is_rejected() -> None:
    agent, inventory = valid_rows(provider_status="not_detected")
    with pytest.raises(DesktopAgentBindingValidationError) as error:
        bind(agent, inventory)
    assert error.value.code == "desktop_agent_provider_not_detected"


def test_demo_account_can_bind_to_sandbox_or_paper_connection() -> None:
    agent, inventory = valid_rows(account_environment="demo")
    assert bind(agent, inventory, environment="sandbox")["account"]["environment"] == "demo"
    assert bind(agent, inventory, environment="paper")["account"]["environment"] == "demo"


def test_live_account_cannot_bind_to_demo_connection() -> None:
    agent, inventory = valid_rows(account_environment="live")
    with pytest.raises(DesktopAgentBindingValidationError) as error:
        bind(agent, inventory, environment="demo")
    assert error.value.code == "desktop_agent_environment_mismatch"


def test_unknown_account_environment_does_not_claim_a_verified_environment() -> None:
    agent, inventory = valid_rows(account_environment="unknown")
    assert bind(agent, inventory)["account"]["environment"] == "unknown"

def test_connection_detail_projects_only_desktop_agent_binding_from_psc_authorization() -> None:
    from app.api.routes.provider_connections import _project_desktop_agent_binding

    safe_binding = {
        "schema_version": 1,
        "binding_status": "discovery_bound",
        "provider_verification_status": "not_verified",
        "provider_key": "mt5",
        "agent": {"agent_id": AGENT_ID, "agent_label": "Trading Computer", "last_seen_at": NOW.isoformat()},
        "installation": {"installation_id": INSTALLATION_ID, "display_name": "MetaTrader 5"},
        "account": {"account_ref": ACCOUNT_REF, "account_label": "Account ••••7654"},
        "inventory": {"sha256": INVENTORY_SHA},
    }
    psc_binding = {
        "credential_reference": "must-not-leak",
        "authorization": {
            "desktop_agent_binding": safe_binding,
            "provider_secret": "must-not-leak",
        },
    }

    result = _project_desktop_agent_binding(
        {"id": "connection-1", "provider": "MetaTrader 5"},
        psc_binding,
    )

    assert result["desktop_agent_binding"] == safe_binding
    assert "authorization" not in result
    assert "credential_reference" not in result
    assert "must-not-leak" not in repr(result)


def test_connection_detail_returns_no_desktop_agent_binding_when_psc_has_none() -> None:
    from app.api.routes.provider_connections import _project_desktop_agent_binding

    assert _project_desktop_agent_binding(
        {"id": "connection-1"},
        {"authorization": {"other_authorization": "preserved privately"}},
    ) == {"id": "connection-1", "desktop_agent_binding": None}

