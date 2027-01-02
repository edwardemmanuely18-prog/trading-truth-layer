from __future__ import annotations

from datetime import datetime, timezone

import pytest

from ttl_windows_agent.catalogue import DESKTOP_PROVIDER_SPECS
from ttl_windows_agent.models import (
    AgentDiscoveryReport,
    DiscoveryStatus,
    InstalledApplication,
    ProviderDiscoveryResult,
    RunningProcess,
)
from ttl_windows_agent.provider_plugins import ProviderAccountSnapshot
from ttl_windows_agent.state import AgentStateStore
from ttl_windows_agent.inventory_projection import build_inventory_projection
from ttl_windows_agent import ninjatrader_acquisition as acquisition


_NT_ROOT = r"C:\Program Files\NinjaTrader 8"
_NT_EXE = _NT_ROOT + r"\bin\NinjaTrader.exe"


def _fixture(tmp_path, *, environment="demo", running_count=1):
    store = AgentStateStore(tmp_path / "state.json")
    account = ProviderAccountSnapshot(
        account_id="Sim101" if environment == "demo" else "Broker-Account-009",
        account_label="Account ••••m101" if environment == "demo" else "Account ••••t009",
        broker_name="Test Brokerage",
        server_name="Test Server",
        environment=environment,
        currency="USD",
        connection_state="connected",
        source="NinjaTrader.AddOn.accounts",
        installation_identity=_NT_EXE,
    )
    applications = (
        InstalledApplication(
            display_name="NinjaTrader 8",
            publisher="NinjaTrader",
            display_version="8.1",
            install_location=_NT_ROOT,
        ),
    )
    running = tuple(
        RunningProcess(1000 + index, "NinjaTrader.exe", _NT_EXE)
        for index in range(running_count)
    )
    providers = []
    for spec in DESKTOP_PROVIDER_SPECS:
        is_nt = spec.key == "ninjatrader"
        providers.append(
            ProviderDiscoveryResult(
                provider_key=spec.key,
                display_name=spec.display_name,
                family=spec.family,
                integration_kind=spec.integration_kind,
                status=DiscoveryStatus.RUNNING if is_nt else DiscoveryStatus.NOT_DETECTED,
                installed_applications=applications if is_nt else (),
                running_instances=running if is_nt else (),
                readiness=(
                    {"status": "local_bridge_healthy", "reason_code": "ninjatrader_addon_ready"}
                    if is_nt else None
                ),
                provider_accounts=(account,) if is_nt else (),
            )
        )
    report = AgentDiscoveryReport(
        agent_version="0.4.0",
        platform_name="Windows",
        architecture="x64",
        platform_supported=True,
        discovered_at=datetime.now(timezone.utc),
        providers=tuple(providers),
    )
    projection = build_inventory_projection(report, store)
    import hashlib
    import json

    encoded = json.dumps(projection, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    store.update(last_inventory_projection=projection, last_inventory_sha256=digest)
    nt_projection = next(item for item in projection["providers"] if item["provider_key"] == "ninjatrader")
    assert nt_projection["accounts"]
    return store, report, digest, nt_projection["accounts"][0]


def test_ninjatrader_discovery_returns_opaque_binding_for_demo_account(monkeypatch, tmp_path):
    store, report, digest, account = _fixture(tmp_path, environment="demo")
    monkeypatch.setattr(acquisition, "_fresh_discovery_report", lambda: report)

    result = acquisition.execute_ninjatrader_connector_command(
        {"command_type": "discover_accounts", "payload": {"environment": "demo"}},
        store,
    )

    assert result["success"] is True
    assert result["verified"] is False
    assert result["inventory_sha256"] == digest
    discovered = result["accounts"][0]
    assert discovered["eligible"] is True
    assert discovered["agent_account_ref"] == account["account_ref"]
    assert discovered["agent_installation_ref"] == account["installation_ref"]
    assert discovered["agent_inventory_sha256"] == digest
    assert discovered["account_name"] == "Account ••••m101"


def test_ninjatrader_unknown_environment_is_never_eligible(monkeypatch, tmp_path):
    store, report, _digest, _account = _fixture(tmp_path, environment="unknown")
    monkeypatch.setattr(acquisition, "_fresh_discovery_report", lambda: report)

    result = acquisition.execute_ninjatrader_connector_command(
        {"command_type": "discover_accounts", "payload": {"environment": "live"}},
        store,
    )

    assert result["success"] is True
    assert result["accounts"][0]["environment"] == "unknown"
    assert result["accounts"][0]["eligible"] is False


def test_ninjatrader_verify_requires_exact_account_installation_inventory_and_environment(
    monkeypatch, tmp_path
):
    store, report, digest, account = _fixture(tmp_path, environment="demo")
    monkeypatch.setattr(acquisition, "_fresh_discovery_report", lambda: report)
    command = {
        "command_type": "verify_connection",
        "payload": {
            "provider_key": "ninjatrader",
            "account_ref": account["account_ref"],
            "installation_id": account["installation_ref"],
            "inventory_sha256": digest,
            "environment": "demo",
        },
    }

    result = acquisition.execute_ninjatrader_connector_command(command, store)

    assert result["success"] is True
    assert result["verified"] is True
    assert result["environment"] == "demo"
    assert all(item["passed"] for item in result["checks"])


def test_ninjatrader_verify_fails_when_selected_inventory_is_stale(monkeypatch, tmp_path):
    store, report, _digest, account = _fixture(tmp_path, environment="demo")
    monkeypatch.setattr(acquisition, "_fresh_discovery_report", lambda: report)
    command = {
        "command_type": "verify_connection",
        "payload": {
            "provider_key": "ninjatrader",
            "account_ref": account["account_ref"],
            "installation_id": account["installation_ref"],
            "inventory_sha256": "f" * 64,
            "environment": "demo",
        },
    }

    result = acquisition.execute_ninjatrader_connector_command(command, store)

    assert result["success"] is False
    assert result["error_code"] == "ninjatrader_inventory_changed"


def test_ninjatrader_fails_closed_when_multiple_terminals_are_running(monkeypatch, tmp_path):
    store, report, _digest, _account = _fixture(tmp_path, environment="demo", running_count=2)
    monkeypatch.setattr(acquisition, "_fresh_discovery_report", lambda: report)

    result = acquisition.execute_ninjatrader_connector_command(
        {"command_type": "discover_accounts", "payload": {"environment": "demo"}},
        store,
    )

    assert result["success"] is False
    assert result["error_code"] == "ninjatrader_terminal_scope_ambiguous"


def test_ninjatrader_history_is_explicitly_rejected_without_advancing_a_checkpoint(tmp_path):
    store = AgentStateStore(tmp_path / "state.json")
    result = acquisition.execute_ninjatrader_connector_command(
        {
            "command_type": "synchronize_history",
            "payload": {
                "provider_key": "ninjatrader",
                "account_ref": "a" * 64,
            },
        },
        store,
    )

    assert result["success"] is False
    assert result["error_code"] == "ninjatrader_historical_history_not_supported"
    assert result["historical_supported"] is False
    assert "records" not in result
    assert "sync_window" not in result
    assert store.read() is None


def test_ninjatrader_executor_rejects_unknown_commands(tmp_path):
    store = AgentStateStore(tmp_path / "state.json")
    result = acquisition.execute_ninjatrader_connector_command(
        {"command_type": "submit_order", "payload": {}},
        store,
    )
    assert result["success"] is False
    assert result["error_code"] == "ninjatrader_command_unsupported"
