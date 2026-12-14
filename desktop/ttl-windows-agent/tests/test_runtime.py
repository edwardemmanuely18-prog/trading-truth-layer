import logging
import threading
import time
from datetime import datetime, timezone

from ttl_windows_agent.catalogue import DESKTOP_PROVIDER_SPECS
from ttl_windows_agent.models import (
    AgentDiscoveryReport,
    DiscoveryStatus,
    HostInventory,
    ProviderDiscoveryResult,
)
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


def test_runtime_applies_persisted_mt5_discovery_consent_before_provider_scan(tmp_path, monkeypatch):
    configured = []
    monkeypatch.setattr(
        "ttl_windows_agent.runtime.configure_mt5_local_session_discovery",
        configured.append,
    )
    store = AgentStateStore(tmp_path / "agent-state.json")
    store.update(mt5_read_only_session_discovery_enabled=True)
    runtime = AgentRuntime(
        state_store=store,
        inventory_collector=lambda: HostInventory("Windows", "AMD64", True),
        discovery_function=lambda _inventory: _empty_report(),
    )

    runtime._perform_scan()

    assert configured == [True]


def test_runtime_defaults_mt5_discovery_consent_to_disabled(tmp_path, monkeypatch):
    configured = []
    monkeypatch.setattr(
        "ttl_windows_agent.runtime.configure_mt5_local_session_discovery",
        configured.append,
    )
    store = AgentStateStore(tmp_path / "agent-state.json")
    runtime = AgentRuntime(
        state_store=store,
        inventory_collector=lambda: HostInventory("Windows", "AMD64", True),
        discovery_function=lambda _inventory: _empty_report(),
    )

    runtime._perform_scan()

    assert configured == [False]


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
