"""Single-instance, user-session lifecycle and health heartbeat."""

from __future__ import annotations

import logging
import threading
import time
from collections import Counter
from typing import Callable

from .discovery import discover_local_providers
from .inventory import collect_host_inventory
from .models import AgentDiscoveryReport
from .inventory_projection import build_inventory_projection
from .state import AgentStateStore


InventoryCollector = Callable[[], object]
DiscoveryFunction = Callable[[object], AgentDiscoveryReport]


class AgentRuntime:
    def __init__(
        self,
        *,
        state_store: AgentStateStore,
        scan_interval_seconds: float = 90.0,
        heartbeat_interval_seconds: float = 10.0,
        inventory_collector: InventoryCollector = collect_host_inventory,
        discovery_function: DiscoveryFunction = discover_local_providers,
        logger: logging.Logger | None = None,
    ) -> None:
        if scan_interval_seconds < 5:
            raise ValueError("scan_interval_seconds must be at least 5.")
        if heartbeat_interval_seconds < 1:
            raise ValueError("heartbeat_interval_seconds must be at least 1.")

        self.state_store = state_store
        self.scan_interval_seconds = float(scan_interval_seconds)
        self.heartbeat_interval_seconds = float(heartbeat_interval_seconds)
        self.inventory_collector = inventory_collector
        self.discovery_function = discovery_function
        self.logger = logger or logging.getLogger("ttl_windows_agent")
        self._stop_event = threading.Event()
        self._scan_requested = threading.Event()
        self._started_event = threading.Event()

    @property
    def started_event(self) -> threading.Event:
        return self._started_event

    @property
    def is_stopping(self) -> bool:
        return self._stop_event.is_set()

    def request_scan(self) -> None:
        self._scan_requested.set()

    def stop(self) -> None:
        self._stop_event.set()

    def run_forever(self) -> None:
        self.state_store.heartbeat(status="running")
        self._started_event.set()
        next_scan = 0.0
        next_heartbeat = 0.0

        try:
            while not self._stop_event.is_set():
                now = time.monotonic()
                scan_requested = self._scan_requested.is_set()
                if scan_requested:
                    self._scan_requested.clear()

                if scan_requested or now >= next_scan:
                    self._perform_scan()
                    next_scan = time.monotonic() + self.scan_interval_seconds

                now = time.monotonic()
                if now >= next_heartbeat:
                    state = self.state_store.read() or {}
                    status = "degraded" if state.get("last_error_code") else "running"
                    self.state_store.heartbeat(
                        status=status,
                        last_error_code=state.get("last_error_code"),
                    )
                    next_heartbeat = now + self.heartbeat_interval_seconds

                self._stop_event.wait(min(0.5, self.heartbeat_interval_seconds))
        finally:
            from datetime import datetime, timezone

            stopped_at = datetime.now(timezone.utc).isoformat()
            self.state_store.update(
                status="stopped",
                stopped_at=stopped_at,
                heartbeat_at=stopped_at,
            )
            self.logger.info("Agent runtime stopped")

    def _perform_scan(self) -> None:
        try:
            scan_state = self.state_store.read() or {}
            try:
                consent_epoch = max(0, int(scan_state.get("mt5_consent_epoch") or 0))
            except (TypeError, ValueError):
                consent_epoch = 0

            inventory = self.inventory_collector()
            if not getattr(inventory, "platform_supported", False):
                self.state_store.heartbeat(
                    status="degraded",
                    last_error_code="UNSUPPORTED_PLATFORM",
                )
                return

            report = self.discovery_function(inventory)
            status_counts = Counter(item.status.value for item in report.providers)
            summary = {
                "provider_count": len(report.providers),
                "installed_provider_count": sum(
                    1 for item in report.providers if item.installed_applications
                ),
                "running_provider_count": sum(
                    1 for item in report.providers if item.running_instances
                ),
                "status_counts": dict(status_counts),
            }
            self.state_store.record_scan(summary=summary)
            projection = build_inventory_projection(report, self.state_store)
            self.state_store.commit_inventory_projection(
                projection,
                expected_mt5_consent_epoch=consent_epoch,
            )
            self.logger.info(
                "Local discovery completed: providers=%s installed=%s running=%s",
                summary["provider_count"],
                summary["installed_provider_count"],
                summary["running_provider_count"],
            )
        except Exception as exc:
            error_code = f"DISCOVERY_{type(exc).__name__.upper()}"
            self.state_store.heartbeat(
                status="degraded",
                last_error_code=error_code[:96],
            )
            # OS exceptions can contain personal filesystem paths. Keep logs
            # diagnostic without persisting raw exception text or tracebacks.
            self.logger.error(
                "Local discovery failed; error_type=%s",
                type(exc).__name__,
            )
