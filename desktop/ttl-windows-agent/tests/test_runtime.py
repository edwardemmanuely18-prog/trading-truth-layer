import logging
import threading
import time
from datetime import datetime, timezone

from ttl_windows_agent.models import (
    AgentDiscoveryReport,
    DiscoveryStatus,
    HostInventory,
    IntegrationKind,
    ProviderDiscoveryResult,
    ProviderFamily,
)
from ttl_windows_agent.runtime import AgentRuntime
from ttl_windows_agent.state import AgentStateStore


def _empty_report():
    return AgentDiscoveryReport(
        agent_version="0.2.0",
        platform_name="Windows",
        architecture="AMD64",
        platform_supported=True,
        discovered_at=datetime.now(timezone.utc),
        providers=(
            ProviderDiscoveryResult(
                provider_key="mt5",
                display_name="MetaTrader 5",
                family=ProviderFamily.DESKTOP,
                integration_kind=IntegrationKind.NATIVE,
                status=DiscoveryStatus.NOT_DETECTED,
            ),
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
    assert state["last_scan_summary"]["provider_count"] == 1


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
