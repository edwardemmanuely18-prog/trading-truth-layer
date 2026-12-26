from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from ttl_windows_agent.catalogue import DESKTOP_PROVIDER_SPECS
from ttl_windows_agent.models import (
    AgentDiscoveryReport,
    DiscoveryStatus,
    InstalledApplication,
    ProviderDiscoveryResult,
)
from ttl_windows_agent.provider_plugins import ProviderAccountSnapshot
from ttl_windows_agent.state import AgentStateStore
from ttl_windows_agent import ninjatrader_acquisition as nt


def _report(*, environment: str = "demo", installations: int = 1, account_installation: bool = True):
    providers = []
    first_path = r"C:\Program Files\NinjaTrader 8"
    account = ProviderAccountSnapshot(
        account_id="NT-ACCT-0001",
        account_label="Account ••••0001",
        broker_name="Example Broker",
        server_name="Demo",
        environment=environment,
        currency="USD",
        connection_state="connected",
        source="NinjaTrader.AddOn.accounts",
        installation_identity=(first_path + r"\bin\NinjaTrader.exe") if account_installation else None,
    )
    for spec in DESKTOP_PROVIDER_SPECS:
        apps = ()
        accounts = ()
        readiness = None
        status = DiscoveryStatus.NOT_DETECTED
        if spec.key == "ninjatrader":
            apps = tuple(
                InstalledApplication(
                    display_name=f"NinjaTrader {8 + index}",
                    publisher="NinjaTrader Group, LLC",
                    display_version="8.1.2",
                    install_location=(first_path if index == 0 else fr"D:\NinjaTrader{index}"),
                )
                for index in range(installations)
            )
            accounts = (account,)
            readiness = {"status": "local_bridge_healthy", "reason_code": "ninjatrader_health_and_account_endpoint_confirmed"}
            status = DiscoveryStatus.RUNNING
        providers.append(ProviderDiscoveryResult(
            provider_key=spec.key,
            display_name=spec.display_name,
            family=spec.family,
            integration_kind=spec.integration_kind,
            status=status,
            installed_applications=apps,
            readiness=readiness,
            provider_accounts=accounts,
        ))
    return AgentDiscoveryReport(
        agent_version="0.4.0",
        platform_name="Windows",
        architecture="AMD64",
        platform_supported=True,
        discovered_at=datetime.now(timezone.utc),
        providers=tuple(providers),
    )


def _acknowledge_inventory(store: AgentStateStore, report: AgentDiscoveryReport):
    projection = nt.build_inventory_projection(report, store)
    encoded = json.dumps(projection, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    digest = hashlib.sha256(encoded).hexdigest()
    store.update(last_inventory_projection=projection, last_inventory_sha256=digest)
    return projection, digest


def test_ninjatrader_discovery_uses_acknowledged_installation_and_opaque_account_ref(tmp_path, monkeypatch):
    state = AgentStateStore(tmp_path / "state.json")
    state.update(inventory_id_salt=bytes(range(32)).hex())
    report = _report()
    projection, digest = _acknowledge_inventory(state, report)
    monkeypatch.setattr(nt.platform, "system", lambda: "Windows")
    monkeypatch.setattr(nt, "collect_host_inventory", lambda: SimpleNamespace(platform_supported=True, platform_name="Windows"))
    monkeypatch.setattr(nt, "discover_local_providers", lambda _host: report)
    monkeypatch.setattr(nt, "_bridge_get_json", lambda _path, **_kwargs: [{
        "account_id": "NT-ACCT-0001",
        "account_name": "Primary Demo",
        "connection_status": "connected",
        "environment": "demo",
        "currency": "USD",
    }])

    result = nt.discover_ninjatrader_accounts(state_store=state, environment="demo")

    expected = next(item for item in projection["providers"] if item["provider_key"] == "ninjatrader")["accounts"][0]
    assert result["success"] is True
    assert result["verified"] is True
    assert result["provider_key"] == "ninjatrader"
    assert result["inventory_sha256"] == digest
    assert result["accounts"][0]["account_ref"] == expected["account_ref"]
    assert result["accounts"][0]["agent_account_ref"] == expected["account_ref"]
    assert result["accounts"][0]["agent_installation_ref"] == expected["installation_ref"]
    assert result["accounts"][0]["agent_inventory_sha256"] == digest
    assert result["accounts"][0]["account_id"] == "NT-ACCT-0001"
    assert result["accounts"][0]["eligible"] is True


def test_ninjatrader_discovery_rejects_inventory_before_server_ack(tmp_path, monkeypatch):
    state = AgentStateStore(tmp_path / "state.json")
    state.update(inventory_id_salt=bytes(range(32)).hex())
    report = _report()
    monkeypatch.setattr(nt.platform, "system", lambda: "Windows")
    monkeypatch.setattr(nt, "collect_host_inventory", lambda: SimpleNamespace(platform_supported=True, platform_name="Windows"))
    monkeypatch.setattr(nt, "discover_local_providers", lambda _host: report)

    with pytest.raises(nt.NinjaTraderAcquisitionError) as error:
        nt.discover_ninjatrader_accounts(state_store=state, environment="demo")
    assert error.value.code == "ninjatrader_inventory_not_acknowledged"


def test_ninjatrader_discovery_rejects_tampered_inventory_acknowledgement(tmp_path, monkeypatch):
    state = AgentStateStore(tmp_path / "state.json")
    state.update(inventory_id_salt=bytes(range(32)).hex())
    report = _report()
    projection, _digest = _acknowledge_inventory(state, report)
    state.update(last_inventory_projection={**projection, "schema_version": 999})
    monkeypatch.setattr(nt.platform, "system", lambda: "Windows")
    monkeypatch.setattr(nt, "collect_host_inventory", lambda: SimpleNamespace(platform_supported=True, platform_name="Windows"))
    monkeypatch.setattr(nt, "discover_local_providers", lambda _host: report)

    with pytest.raises(nt.NinjaTraderAcquisitionError) as error:
        nt.discover_ninjatrader_accounts(state_store=state, environment="demo")
    assert error.value.code == "ninjatrader_inventory_acknowledgement_invalid"


def test_ninjatrader_discovery_fails_closed_when_multiple_installations_make_account_scope_ambiguous(tmp_path, monkeypatch):
    state = AgentStateStore(tmp_path / "state.json")
    state.update(inventory_id_salt=bytes(range(32)).hex())
    report = _report(installations=2, account_installation=False)
    _acknowledge_inventory(state, report)
    monkeypatch.setattr(nt.platform, "system", lambda: "Windows")
    monkeypatch.setattr(nt, "collect_host_inventory", lambda: SimpleNamespace(platform_supported=True, platform_name="Windows"))
    monkeypatch.setattr(nt, "discover_local_providers", lambda _host: report)
    monkeypatch.setattr(nt, "_bridge_get_json", lambda _path, **_kwargs: [{
        "account_id": "NT-ACCT-0001",
        "account_name": "Primary Demo",
        "connection_status": "connected",
        "environment": "demo",
    }])

    with pytest.raises(nt.NinjaTraderAcquisitionError) as error:
        nt.discover_ninjatrader_accounts(state_store=state, environment="demo")
    assert error.value.code == "ninjatrader_no_acknowledged_accounts"


def test_ninjatrader_discovery_never_guesses_demo_or_live_environment(tmp_path, monkeypatch):
    state = AgentStateStore(tmp_path / "state.json")
    state.update(inventory_id_salt=bytes(range(32)).hex())
    report = _report(environment="unknown")
    _acknowledge_inventory(state, report)
    monkeypatch.setattr(nt.platform, "system", lambda: "Windows")
    monkeypatch.setattr(nt, "collect_host_inventory", lambda: SimpleNamespace(platform_supported=True, platform_name="Windows"))
    monkeypatch.setattr(nt, "discover_local_providers", lambda _host: report)
    monkeypatch.setattr(nt, "_bridge_get_json", lambda _path, **_kwargs: [{
        "account_id": "NT-ACCT-0001",
        "account_name": "Primary",
        "connection_status": "connected",
    }])

    result = nt.discover_ninjatrader_accounts(state_store=state, environment="demo")
    assert result["accounts"][0]["eligible"] is False
    assert result["accounts"][0]["environment"] == "unknown"


def _report_with_duplicate_ninjatrader_accounts(first_path: str, second_path: str):
    first_account = ProviderAccountSnapshot(
        account_id="NT-DUPLICATE-0001",
        account_label="Account ••••0001",
        broker_name="Broker A",
        environment="demo",
        currency="USD",
        connection_state="connected",
        installation_identity=first_path + r"\bin\NinjaTrader.exe",
    )
    second_account = ProviderAccountSnapshot(
        account_id="NT-DUPLICATE-0001",
        account_label="Account ••••0001",
        broker_name="Broker B",
        environment="live",
        currency="EUR",
        connection_state="connected",
        installation_identity=second_path + r"\bin\NinjaTrader.exe",
    )
    providers = []
    for spec in DESKTOP_PROVIDER_SPECS:
        apps = ()
        accounts = ()
        readiness = None
        status = DiscoveryStatus.NOT_DETECTED
        if spec.key == "ninjatrader":
            apps = (
                InstalledApplication("NinjaTrader A", "NinjaTrader Group, LLC", "8.1.2", first_path),
                InstalledApplication("NinjaTrader B", "NinjaTrader Group, LLC", "8.1.2", second_path),
            )
            accounts = (first_account, second_account)
            readiness = {"status": "local_bridge_healthy"}
            status = DiscoveryStatus.RUNNING
        providers.append(ProviderDiscoveryResult(
            provider_key=spec.key,
            display_name=spec.display_name,
            family=spec.family,
            integration_kind=spec.integration_kind,
            status=status,
            installed_applications=apps,
            readiness=readiness,
            provider_accounts=accounts,
        ))
    return AgentDiscoveryReport(
        agent_version="0.4.0",
        platform_name="Windows",
        architecture="AMD64",
        platform_supported=True,
        discovered_at=datetime.now(timezone.utc),
        providers=tuple(providers),
    )


def test_ninjatrader_discovery_matches_duplicate_native_ids_to_exact_installations(tmp_path, monkeypatch):
    state = AgentStateStore(tmp_path / "state.json")
    first_path = r"C:\Program Files\NinjaTrader 8"
    second_path = r"D:\NinjaTrader 8"
    state.update(inventory_id_salt=bytes(range(32)).hex())
    report = _report_with_duplicate_ninjatrader_accounts(first_path, second_path)
    projection, digest = _acknowledge_inventory(state, report)
    monkeypatch.setattr(nt.platform, "system", lambda: "Windows")
    monkeypatch.setattr(nt, "collect_host_inventory", lambda: SimpleNamespace(platform_supported=True, platform_name="Windows"))
    monkeypatch.setattr(nt, "discover_local_providers", lambda _host: report)
    monkeypatch.setattr(nt, "_bridge_get_json", lambda _path, **_kwargs: [
        {
            "account_id": "NT-DUPLICATE-0001",
            "account_name": "Broker A",
            "connection_status": "connected",
            "environment": "demo",
            "installation_path": first_path,
        },
        {
            "account_id": "NT-DUPLICATE-0001",
            "account_name": "Broker B",
            "connection_status": "connected",
            "environment": "live",
            "installation_path": second_path,
        },
    ])

    result = nt.discover_ninjatrader_accounts(state_store=state, environment="demo")

    expected = next(p for p in projection["providers"] if p["provider_key"] == "ninjatrader")["accounts"]
    assert len(expected) == 2
    assert len(result["accounts"]) == 2
    by_name = {item["account_name"]: item for item in result["accounts"]}
    assert by_name["Broker A"]["agent_account_ref"] != by_name["Broker B"]["agent_account_ref"]
    assert by_name["Broker A"]["agent_inventory_sha256"] == digest
    assert by_name["Broker B"]["agent_inventory_sha256"] == digest
    assert by_name["Broker A"]["eligible"] is True
    assert by_name["Broker B"]["eligible"] is False


def test_ninjatrader_discovery_rejects_duplicate_account_without_installation_evidence(tmp_path, monkeypatch):
    state = AgentStateStore(tmp_path / "state.json")
    first_path = r"C:\Program Files\NinjaTrader 8"
    second_path = r"D:\NinjaTrader 8"
    state.update(inventory_id_salt=bytes(range(32)).hex())
    report = _report_with_duplicate_ninjatrader_accounts(first_path, second_path)
    _acknowledge_inventory(state, report)
    monkeypatch.setattr(nt.platform, "system", lambda: "Windows")
    monkeypatch.setattr(nt, "collect_host_inventory", lambda: SimpleNamespace(platform_supported=True, platform_name="Windows"))
    monkeypatch.setattr(nt, "discover_local_providers", lambda _host: report)
    monkeypatch.setattr(nt, "_bridge_get_json", lambda _path, **_kwargs: [
        {
            "account_id": "NT-DUPLICATE-0001",
            "account_name": "Broker A",
            "connection_status": "connected",
            "environment": "demo",
        },
        {
            "account_id": "NT-DUPLICATE-0001",
            "account_name": "Broker B",
            "connection_status": "connected",
            "environment": "live",
        },
    ])

    with pytest.raises(nt.NinjaTraderAcquisitionError) as error:
        nt.discover_ninjatrader_accounts(state_store=state, environment="demo")
    assert error.value.code == "ninjatrader_live_accounts_mismatch"


def test_ninjatrader_discovery_rejects_non_windows_runtime(tmp_path, monkeypatch):
    state = AgentStateStore(tmp_path / "state.json")
    monkeypatch.setattr(nt.platform, "system", lambda: "Linux")

    with pytest.raises(nt.NinjaTraderAcquisitionError) as error:
        nt.discover_ninjatrader_accounts(state_store=state, environment="demo")
    assert error.value.code == "ninjatrader_platform_unsupported"


def test_ninjatrader_command_allowlist_requires_approved_identity_for_history(tmp_path, monkeypatch):
    state = AgentStateStore(tmp_path / "state.json")
    expected = {"success": True, "verified": True, "provider_key": "ninjatrader", "accounts": []}
    calls = []

    monkeypatch.setattr(
        nt,
        "discover_ninjatrader_accounts",
        lambda *, state_store, environment: calls.append((state_store, environment)) or expected,
    )
    result = nt.execute_ninjatrader_connector_command(
        {"command_type": "discover_accounts", "payload": {"environment": "demo"}},
        state_store=state,
    )
    assert result == expected
    assert calls == [(state, "demo")]

    monkeypatch.setattr(nt.platform, "system", lambda: "Windows")
    with pytest.raises(nt.NinjaTraderAcquisitionError) as error:
        nt.execute_ninjatrader_connector_command(
            {
                "command_type": "synchronize_history",
                "payload": {
                    "environment": "demo",
                    "account_ref": "not-an-opaque-reference",
                    "installation_id": "b" * 64,
                    "inventory_sha256": "c" * 64,
                    "evidence_categories": ["orders", "executions"],
                    "history_days": 14,
                },
            },
            state_store=state,
        )
    assert error.value.code == "ninjatrader_inventory_binding_invalid"


def test_ninjatrader_history_records_are_normalized_to_strict_native_order_and_execution_records():
    start = datetime(2026, 12, 1, tzinfo=timezone.utc)
    end = datetime(2026, 12, 2, tzinfo=timezone.utc)
    orders = [{
        "order_id": "NT-ORDER-0001",
        "instrument": "ES 03-27",
        "type": "Limit",
        "state": "Filled",
        "side": "Buy",
        "quantity": 2,
        "filled": 2,
        "limit_price": 6050.25,
        "time": "2026-12-01T12:00:00Z",
    }]
    executions = [{
        "execution_id": "NT-EXEC-0001",
        "order_id": "NT-ORDER-0001",
        "instrument": "ES 03-27",
        "side": "Buy",
        "quantity": 2,
        "price": 6050.25,
        "fee": 1.24,
        "time": "2026-12-01T12:00:01Z",
        "exchange": "CME",
    }]

    records = nt._native_records_for_window(
        account={
            "account_name": "Primary Demo",
            "account_type": "Futures",
            "currency": "USD",
            "environment": "demo",
        },
        orders=orders,
        executions=executions,
        categories=["account", "orders", "executions"],
        window_start=start,
        window_end=end,
    )

    assert [item["evidence_type"] for item in records] == ["ACCOUNT", "ORDER", "EXECUTION"]
    order = records[1]
    assert order["provider_ids"] == {"order_id": "NT-ORDER-0001"}
    assert order["instrument"]["symbol"] == "ES 03-27"
    assert order["trading"]["volume"] == 2.0
    assert order["timing"]["created_at"] == "2026-12-01T12:00:00Z"
    execution = records[2]
    assert execution["provider_ids"] == {
        "execution_id": "NT-EXEC-0001",
        "order_id": "NT-ORDER-0001",
    }
    assert execution["trading"]["average_fill_price"] == 6050.25
    assert execution["trading"]["fees"] == 1.24
    assert execution["timing"]["executed_at"] == "2026-12-01T12:00:01Z"


@pytest.mark.parametrize(
    ("orders", "executions", "expected_code"),
    [
        ([{"order_id": "O1"}], [], "ninjatrader_event_timestamp_missing"),
        ([{"order_id": "O1", "time": "2026-12-01T12:00:00"}], [], "ninjatrader_event_timezone_missing"),
        ([], [{"time": "2026-12-01T12:00:00Z"}], "ninjatrader_execution_identifier_missing"),
    ],
)
def test_ninjatrader_native_record_conversion_rejects_missing_identifiers_and_timestamps(
    orders,
    executions,
    expected_code,
):
    with pytest.raises(nt.NinjaTraderAcquisitionError) as error:
        nt._native_records_for_window(
            account={},
            orders=orders,
            executions=executions,
            categories=["orders", "executions"],
            window_start=datetime(2026, 12, 1, tzinfo=timezone.utc),
            window_end=datetime(2026, 12, 2, tzinfo=timezone.utc),
        )
    assert error.value.code == expected_code


def test_ninjatrader_native_record_conversion_excludes_records_before_incremental_checkpoint():
    start = datetime(2026, 12, 2, tzinfo=timezone.utc)
    end = datetime(2026, 12, 3, tzinfo=timezone.utc)
    records = nt._native_records_for_window(
        account={},
        orders=[
            {"order_id": "OLD", "time": "2026-12-01T23:59:59Z"},
            {"order_id": "NEW", "time": "2026-12-02T00:00:01Z"},
        ],
        executions=[],
        categories=["orders"],
        window_start=start,
        window_end=end,
    )
    assert [item["provider_ids"]["order_id"] for item in records] == ["NEW"]


def test_ninjatrader_bridge_account_array_and_bounded_native_records():
    assert nt._account_rows([{"account_id": "1"}]) == [{"account_id": "1"}]
    assert nt._bridge_array(
        {"orders": [{"order_id": "1"}]},
        endpoint="orders",
        keys=("orders",),
    ) == [{"order_id": "1"}]
    with pytest.raises(nt.NinjaTraderAcquisitionError) as error:
        nt._bridge_array([{"order_id": "1"}, "invalid"], endpoint="orders")
    assert error.value.code == "ninjatrader_bridge_record_invalid"


def _prepare_ninjatrader_history_sync(tmp_path, monkeypatch):
    state = AgentStateStore(tmp_path / "ninjatrader-history-state.json")
    state.update(inventory_id_salt=bytes(range(32)).hex())
    report = _report()
    projection, digest = _acknowledge_inventory(state, report)
    provider = next(item for item in projection["providers"] if item["provider_key"] == "ninjatrader")
    selected = provider["accounts"][0]

    monkeypatch.setattr(nt.platform, "system", lambda: "Windows")
    monkeypatch.setattr(
        nt,
        "collect_host_inventory",
        lambda: SimpleNamespace(platform_supported=True, platform_name="Windows"),
    )
    monkeypatch.setattr(nt, "discover_local_providers", lambda _host: report)
    return state, selected, digest


def test_ninjatrader_incremental_command_revalidates_account_and_scopes_bridge_queries(
    tmp_path,
    monkeypatch,
):
    state, selected, inventory_sha256 = _prepare_ninjatrader_history_sync(tmp_path, monkeypatch)
    checkpoint = "2026-12-25T00:00:00Z"
    bridge_calls = []
    bridge_payloads = {
        "/capabilities": {
            "historical_complete": True,
            "incremental_complete": True,
            "checkpoint_eligible": True,
        },
        "/accounts": [{
            "account_id": "NT-ACCT-0001",
            "account_name": "Primary Demo",
            "connection_status": "connected",
            "environment": "demo",
        }],
        "/orders": {
            "coverage": "complete_history",
            "complete": True,
            "orders": [
                {"order_id": "OLD-ORDER", "time": "2026-12-24T23:59:59Z"},
                {
                    "order_id": "NEW-ORDER",
                    "instrument": "ES 03-27",
                    "side": "Buy",
                    "quantity": 1,
                    "time": "2026-12-25T03:00:00Z",
                },
            ],
        },
        "/executions": {
            "coverage": "complete_history",
            "complete": True,
            "executions": [{
                "execution_id": "NEW-EXECUTION",
                "order_id": "NEW-ORDER",
                "instrument": "ES 03-27",
                "side": "Buy",
                "quantity": 1,
                "price": 6050.25,
                "time": "2026-12-25T03:00:01Z",
            }],
        },
    }

    def bridge_get(path, *, query=None, base_url=None):
        bridge_calls.append((path, dict(query or {}), base_url))
        return bridge_payloads[path]

    monkeypatch.setattr(nt, "_bridge_get_json", bridge_get)
    result = nt.execute_ninjatrader_connector_command(
        {
            "command_type": "synchronize_incremental",
            "payload": {
                "environment": "demo",
                "account_ref": selected["account_ref"],
                "installation_id": selected["installation_ref"],
                "inventory_sha256": inventory_sha256,
                "evidence_categories": ["orders", "executions"],
                "history_since": checkpoint,
            },
        },
        state_store=state,
    )

    assert result["success"] is True
    assert result["verified"] is True
    assert result["provider_key"] == "ninjatrader"
    assert result["account_ref"] == selected["account_ref"]
    assert result["installation_ref"] == selected["installation_ref"]
    assert result["inventory_sha256"] == inventory_sha256
    assert result["sync_window"]["start_at"] == checkpoint
    assert [item["evidence_type"] for item in result["records"]] == ["ORDER", "EXECUTION"]
    assert result["records"][0]["provider_ids"]["order_id"] == "NEW-ORDER"
    assert result["records"][1]["provider_ids"]["execution_id"] == "NEW-EXECUTION"
    assert [call[0] for call in bridge_calls] == ["/capabilities", "/accounts", "/orders", "/executions"]
    scoped_calls = [call for call in bridge_calls if call[0] in {"/orders", "/executions"}]
    assert len(scoped_calls) == 2
    assert all(call[1].get("accountId") == "NT-ACCT-0001" for call in scoped_calls)
    expected_base = nt._bridge_base_url_for_installation(r"C:\Program Files\NinjaTrader 8")
    assert all(call[2] == expected_base for call in bridge_calls)
    assert "NT-ACCT-0001" not in json.dumps(result, sort_keys=True)


def test_ninjatrader_history_command_rejects_account_reference_outside_acknowledged_inventory(
    tmp_path,
    monkeypatch,
):
    state, selected, inventory_sha256 = _prepare_ninjatrader_history_sync(tmp_path, monkeypatch)
    bridge_calls = []
    monkeypatch.setattr(
        nt,
        "_bridge_get_json",
        lambda path, **kwargs: bridge_calls.append(path) or [],
    )

    with pytest.raises(nt.NinjaTraderAcquisitionError) as error:
        nt.execute_ninjatrader_connector_command(
            {
                "command_type": "synchronize_history",
                "payload": {
                    "environment": "demo",
                    "account_ref": "a" * 64,
                    "installation_id": selected["installation_ref"],
                    "inventory_sha256": inventory_sha256,
                    "evidence_categories": ["orders"],
                    "history_days": 14,
                },
            },
            state_store=state,
        )

    assert error.value.code == "ninjatrader_selected_account_unavailable"
    assert bridge_calls == []



def test_ninjatrader_current_session_only_addon_cannot_advance_history_checkpoint(
    tmp_path,
    monkeypatch,
):
    state, selected, inventory_sha256 = _prepare_ninjatrader_history_sync(tmp_path, monkeypatch)
    calls = []

    def bridge_get(path, *, query=None, base_url=None):
        calls.append(path)
        if path == "/capabilities":
            return {
                "provider_key": "ninjatrader",
                "historical_complete": False,
                "incremental_complete": False,
                "checkpoint_eligible": False,
                "history_coverage": "current_session_only",
            }
        raise AssertionError("Account and evidence endpoints must not be called without complete-history support.")

    monkeypatch.setattr(nt, "_bridge_get_json", bridge_get)
    with pytest.raises(nt.NinjaTraderAcquisitionError) as error:
        nt.execute_ninjatrader_connector_command(
            {
                "command_type": "synchronize_incremental",
                "payload": {
                    "environment": "demo",
                    "account_ref": selected["account_ref"],
                    "installation_id": selected["installation_ref"],
                    "inventory_sha256": inventory_sha256,
                    "evidence_categories": ["orders", "executions"],
                    "history_since": "2026-12-25T00:00:00Z",
                },
            },
            state_store=state,
        )
    assert error.value.code == "ninjatrader_history_coverage_unavailable"
    assert calls == ["/capabilities"]
