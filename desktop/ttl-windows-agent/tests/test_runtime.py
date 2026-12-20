import logging
import threading
from dataclasses import replace
import time
from datetime import datetime, timezone

from ttl_windows_agent.catalogue import DESKTOP_PROVIDER_SPECS
from ttl_windows_agent.models import (
    AgentDiscoveryReport,
    DiscoveryStatus,
    HostInventory,
    InstalledApplication,
    ProviderDiscoveryResult,
)
from ttl_windows_agent.provider_plugins import ProviderAccountSnapshot
from ttl_windows_agent.runtime import AgentRuntime
from ttl_windows_agent.state import AgentStateStore


def _empty_report():
    return AgentDiscoveryReport(
        agent_version="0.4.0",
        platform_name="Windows",
        architecture="AMD64",
        platform_supported=True,
        discovered_at=datetime.now(timezone.utc),
        providers=tuple(
            ProviderDiscoveryResult(
                provider_key=spec.key,
                display_name=spec.display_name,
                family=spec.family,
                integration_kind=spec.integration_kind,
                status=DiscoveryStatus.NOT_DETECTED,
            )
            for spec in DESKTOP_PROVIDER_SPECS
        ),
    )


def test_runtime_scans_and_stops_gracefully(tmp_path):
    scans = []
    store = AgentStateStore(tmp_path / "agent-state.json")

    def inventory():
        return HostInventory("Windows", "AMD64", True)

    def discover(_inventory):
        scans.append(1)
        return _empty_report()

    runtime = AgentRuntime(
        state_store=store,
        scan_interval_seconds=5,
        heartbeat_interval_seconds=1,
        inventory_collector=inventory,
        discovery_function=discover,
        logger=logging.getLogger("ttl_windows_agent.tests"),
    )
    runtime_thread = threading.Thread(target=runtime.run_forever)
    runtime_thread.start()

    assert runtime.started_event.wait(timeout=3)
    deadline = time.monotonic() + 3
    while not scans and time.monotonic() < deadline:
        time.sleep(0.02)

    runtime.stop()
    runtime_thread.join(timeout=3)

    assert not runtime_thread.is_alive()
    assert scans
    state = store.read()
    assert state["status"] == "stopped"
    assert state["last_scan_summary"]["provider_count"] == 10
    projection = state["last_inventory_projection"]
    assert len(projection["providers"]) == 10


def test_runtime_does_not_override_process_consent_during_each_scan(tmp_path):
    from ttl_windows_agent import provider_plugins

    provider_plugins.configure_mt5_local_session_discovery(False)
    store = AgentStateStore(tmp_path / "agent-state.json")
    # A stale scan must not re-read persisted consent and re-enable the process gate.
    store.update(mt5_read_only_session_discovery_enabled=True, mt5_consent_epoch=1)
    runtime = AgentRuntime(
        state_store=store,
        inventory_collector=lambda: HostInventory("Windows", "AMD64", True),
        discovery_function=lambda _inventory: _empty_report(),
    )

    runtime._perform_scan()

    assert provider_plugins._mt5_consent_snapshot()[0] is False
    assert store.read()["mt5_consent_epoch"] == 1


def test_runtime_discards_inventory_from_scan_that_overlaps_consent_change(tmp_path):
    store = AgentStateStore(tmp_path / "agent-state.json")
    store.update(mt5_read_only_session_discovery_enabled=True, mt5_consent_epoch=6)

    def discover(_inventory):
        # Simulate revocation followed by re-enablement while the older scan is running.
        store.update(mt5_read_only_session_discovery_enabled=False, mt5_consent_epoch=7)
        store.update(mt5_read_only_session_discovery_enabled=True, mt5_consent_epoch=8)

        report = _empty_report()
        mt5_base = next(item for item in report.providers if item.provider_key == "mt5")
        mt5_with_account = replace(
            mt5_base,
            installed_applications=(
                InstalledApplication(
                    "MetaTrader 5",
                    publisher="MetaQuotes",
                    install_location=r"C:\MT5",
                ),
            ),
            provider_accounts=(
                ProviderAccountSnapshot(
                    account_id="1234567890",
                    account_label="Account ••••7890",
                    installation_identity=r"C:\MT5\terminal64.exe",
                ),
            ),
        )
        return replace(
            report,
            providers=tuple(
                mt5_with_account if item.provider_key == "mt5" else item
                for item in report.providers
            ),
        )

    runtime = AgentRuntime(
        state_store=store,
        inventory_collector=lambda: HostInventory("Windows", "AMD64", True),
        discovery_function=discover,
    )
    runtime._perform_scan()

    state = store.read()
    mt5 = next(
        item for item in state["last_inventory_projection"]["providers"]
        if item["provider_key"] == "mt5"
    )
    assert state["mt5_read_only_session_discovery_enabled"] is True
    assert state["mt5_consent_epoch"] == 8
    assert mt5["accounts"] == []
    assert mt5["readiness"]["status"] == "native_session_refresh_required"
    assert mt5["readiness"]["reason_code"] == "mt5_consent_changed_during_scan"


def test_runtime_marks_unsupported_host_as_degraded(tmp_path):
    store = AgentStateStore(tmp_path / "agent-state.json")
    runtime = AgentRuntime(
        state_store=store,
        inventory_collector=lambda: HostInventory("Linux", "x86_64", False),
        discovery_function=lambda _inventory: (_ for _ in ()).throw(AssertionError("must not run")),
    )
    runtime_thread = threading.Thread(target=runtime.run_forever)
    runtime_thread.start()
    assert runtime.started_event.wait(timeout=3)
    time.sleep(0.1)
    runtime.stop()
    runtime_thread.join(timeout=3)

    assert store.read()["last_error_code"] == "UNSUPPORTED_PLATFORM"
