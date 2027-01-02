"""Command-line interface and packaged Agent entry point."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import signal
import sys
import threading
from getpass import getpass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import __version__
from .activation import ActivationError, run_first_launch_activation
from .discovery import discover_local_providers
from .device_identity import DeviceIdentityStore
from .pairing import PairingError, pair_agent
from .transport import AgentTransportClient
from .instance_lock import AgentInstanceLock
from .inventory import collect_host_inventory
from .logging_config import configure_agent_logging
from .paths import AgentPaths
from .runtime import AgentRuntime
from .startup import StartupRegistrationError, install_startup, remove_startup
from .state import AgentStateStore
from .support import create_support_bundle
from .provider_plugins import configure_mt5_local_session_discovery
from .ninjatrader_acquisition import execute_ninjatrader_connector_command
from .dashboard import AgentDashboard, request_existing_agent_window


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ttl-windows-agent",
        description="Trading Truth Layer customer-side Windows discovery Agent.",
    )
    parser.add_argument("--version", action="version", version=f"TTL Windows Agent {__version__}")
    subparsers = parser.add_subparsers(dest="command", required=True)

    scan = subparsers.add_parser("scan", help="Run one read-only Desktop provider discovery scan.")
    scan.add_argument("--include-local-paths", action="store_true")
    scan.add_argument("--allow-mt5-session-discovery", action="store_true", help="Explicitly allow read-only attachment to the currently running MT5 terminal for this scan.")

    run = subparsers.add_parser("run", help="Run the per-user Agent lifecycle.")
    run.add_argument("--tray", action="store_true", help="Show the Windows system-tray control.")
    run.add_argument("--no-tray", action="store_true", help="Run without a tray UI (diagnostics/development).")
    run.add_argument("--background", action="store_true", help=argparse.SUPPRESS)

    subparsers.add_parser(
        "allow-mt5-session-discovery",
        help="Opt in to local read-only MT5 session/account discovery for this Windows user.",
    )
    subparsers.add_parser(
        "disable-mt5-session-discovery",
        help="Disable local MT5 session/account discovery for this Windows user.",
    )

    pair = subparsers.add_parser("pair", help="Pair this Agent to a TTL workspace using a one-time code.")
    pair.add_argument("--api-base-url", required=True)
    pair.add_argument("--label", default="TTL Windows Agent")

    subparsers.add_parser("unpair", help="Remove the local DPAPI-protected Agent identity.")
    subparsers.add_parser("status", help="Show local Agent health and heartbeat status.")
    subparsers.add_parser("install-startup", help="Enable Agent startup at this Windows user's sign-in.")
    subparsers.add_parser("remove-startup", help="Disable Agent startup at this Windows user's sign-in.")

    support = subparsers.add_parser("support-bundle", help="Create a local privacy-minimized diagnostic ZIP.")
    support.add_argument("--output", type=Path, default=None)

    return parser


def health_projection(
    state: dict[str, Any] | None,
    *,
    now: datetime | None = None,
) -> dict[str, Any]:
    current = now or datetime.now(timezone.utc)
    if not state:
        return {
            "runtime_state": "not_running",
            "reported_state": None,
            "heartbeat_age_seconds": None,
        }

    heartbeat = state.get("heartbeat_at")
    age_seconds: float | None = None
    if isinstance(heartbeat, str):
        try:
            timestamp = datetime.fromisoformat(heartbeat.replace("Z", "+00:00"))
            if timestamp.tzinfo is None:
                timestamp = timestamp.replace(tzinfo=timezone.utc)
            age_seconds = max(0.0, (current - timestamp).total_seconds())
        except ValueError:
            age_seconds = None

    reported = state.get("status")
    alive = (
        reported in {"starting", "running", "degraded"}
        and age_seconds is not None
        and age_seconds <= 45
    )
    return {
        "runtime_state": reported if alive else "not_running",
        "reported_state": reported,
        "heartbeat_age_seconds": round(age_seconds, 1) if age_seconds is not None else None,
        "agent_version": state.get("agent_version"),
        "started_at": state.get("started_at"),
        "last_scan_at": state.get("last_scan_at"),
        "last_scan_summary": state.get("last_scan_summary"),
        "last_error_code": state.get("last_error_code"),
        "cloud_connection_state": state.get("cloud_connection_state", "not_paired"),
        "cloud_last_error_code": state.get("cloud_last_error_code"),
        "mt5_read_only_session_discovery_enabled": state.get("mt5_read_only_session_discovery_enabled") is True,
    }


def _should_prompt_for_first_run_activation(*, identity_exists: bool, background: bool) -> bool:
    """Only an interactive first launch may open the one-time activation window."""
    return not identity_exists and not background


def _show_user_error(title: str, message: str) -> None:
    """Show startup failures in the windowed build, which has no console."""
    try:
        import tkinter as tk
        from tkinter import messagebox

        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(title, message, parent=root)
        root.destroy()
    except Exception:
        # Logging remains the durable fallback when Tk itself is unavailable.
        return


def _run_agent(*, paths: AgentPaths, use_tray: bool, background: bool = False) -> int:
    if sys.platform != "win32":
        print("The persistent TTL Windows Agent runtime is supported only on Windows.", file=sys.stderr)
        return 2

    paths.ensure_directories()
    logger = configure_agent_logging(paths.log_file)
    state_store = AgentStateStore(paths.state_file)
    instance_lock = AgentInstanceLock(paths.lock_file)
    if not instance_lock.acquire():
        if request_existing_agent_window(paths):
            print("TTL Windows Agent is already running. Opening its existing window.")
        else:
            message = "TTL Windows Agent is already running, but its window could not be opened. Use the Agent tray menu to reopen it."
            _show_user_error("TTL Windows Agent", message)
            print(message, file=sys.stderr)
        return 0

    runtime = AgentRuntime(state_store=state_store, logger=logger)
    transport_stop = threading.Event()
    transport_worker: threading.Thread | None = None
    identity_store = DeviceIdentityStore(paths.identity_file)
    try:
        identity = identity_store.load()
    except Exception as exc:
        identity = None
        logger.error("Stored Agent identity is unavailable; transport disabled; error_type=%s", type(exc).__name__)
        state_store.update(cloud_connection_state="identity_error", cloud_last_error_code=type(exc).__name__.upper()[:96])
        message = "TTL Windows Agent could not read its protected identity. Contact your workspace administrator or TTL support to repair this installation."
        _show_user_error("TTL Windows Agent", message)
        print(message, file=sys.stderr)
        instance_lock.release()
        return 2

    identity_exists = identity_store.exists()
    if identity is None and not identity_exists and background:
        logger.info(
            "Background sign-in launch skipped first-run activation because this Windows user has not paired the Agent yet."
        )
        instance_lock.release()
        return 0

    if _should_prompt_for_first_run_activation(
        identity_exists=identity is not None or identity_exists,
        background=background,
    ):
        api_base_url = str(os.environ.get("TTL_API_BASE_URL", "https://trading-truth-layer.onrender.com")).strip()
        try:
            activated = run_first_launch_activation(
                api_base_url=api_base_url,
                identity_store=identity_store,
                agent_label="TTL Windows Agent — " + os.environ.get("COMPUTERNAME", "Workstation")[:48],
            )
        except ActivationError as exc:
            logger.error("First-run activation failed; error_code=%s", type(exc).__name__)
            _show_user_error("TTL Windows Agent activation", str(exc))
            print(str(exc), file=sys.stderr)
            instance_lock.release()
            return 2
        if not activated:
            logger.info("First-run activation was cancelled; runtime was not started.")
            instance_lock.release()
            return 0
        identity = identity_store.load()
        if identity is None:
            logger.error("Activation completed without a persisted local identity.")
            instance_lock.release()
            return 2

    if identity is not None:
        transport_client = AgentTransportClient(
            identity=identity,
            state_store=state_store,
            logger=logger,
            provider_connector_executors={
                "ninjatrader": execute_ninjatrader_connector_command,
            },
        )
        def run_transport() -> None:
            asyncio.run(transport_client.run_forever(transport_stop))
        transport_worker = threading.Thread(target=run_transport, name="TTLWindowsAgentTransport", daemon=True)

    worker = threading.Thread(
        target=runtime.run_forever,
        name="TTLWindowsAgentRuntime",
        daemon=False,
    )

    def request_stop(_signal: int | None = None, _frame: object | None = None) -> None:
        transport_stop.set()
        runtime.stop()

    previous_handlers: dict[int, Any] = {}
    for signal_name in ("SIGINT", "SIGTERM"):
        signal_value = getattr(signal, signal_name, None)
        if signal_value is not None:
            try:
                previous_handlers[signal_value] = signal.getsignal(signal_value)
                signal.signal(signal_value, request_stop)
            except (ValueError, OSError):
                pass

    try:
        state_store.initialize(pid=os.getpid())
        worker.start()
        if transport_worker is not None:
            transport_worker.start()
            logger.info("Paired Agent outbound transport started")

        if use_tray:
            try:
                dashboard = AgentDashboard(
                    paths=paths,
                    state_store=state_store,
                    runtime=runtime,
                    stop_agent=request_stop,
                    logger=logger,
                    start_hidden=background,
                )
                dashboard.run()
            except Exception as exc:
                logger.exception("Agent dashboard could not start; error_type=%s", type(exc).__name__)
                request_stop()
                worker.join(timeout=15)
                _show_user_error(
                    "TTL Windows Agent",
                    "The Agent dashboard could not open. Restart TTL Windows Agent or contact TTL support if this continues.",
                )
                return 2
        else:
            worker.join()

        request_stop()
        worker.join(timeout=15)
        if worker.is_alive():
            logger.error("Runtime did not stop within the shutdown grace period")
            return 3
        return 0
    except KeyboardInterrupt:
        request_stop()
        worker.join(timeout=15)
        return 0
    finally:
        transport_stop.set()
        runtime.stop()
        if worker.is_alive():
            worker.join(timeout=15)
        if transport_worker is not None and transport_worker.is_alive():
            transport_worker.join(timeout=5)
        instance_lock.release()
        for signal_value, previous_handler in previous_handlers.items():
            try:
                signal.signal(signal_value, previous_handler)
            except (ValueError, OSError):
                pass


def main(argv: list[str] | None = None) -> int:
    if argv is None:
        argv = sys.argv[1:]
        if not argv and getattr(sys, "frozen", False):
            argv = ["run", "--tray"]

    args = build_parser().parse_args(argv)
    paths = AgentPaths.from_environment()
    state_store = AgentStateStore(paths.state_file)

    if args.command == "scan":
        current_state = state_store.read() or {}
        configure_mt5_local_session_discovery(
            args.allow_mt5_session_discovery
            or current_state.get("mt5_read_only_session_discovery_enabled") is True
        )
        inventory = collect_host_inventory()
        report = discover_local_providers(inventory)
        print(json.dumps(report.to_dict(include_local_paths=args.include_local_paths), indent=2))
        return 0 if inventory.platform_supported else 2

    if args.command == "pair":
        if sys.platform != "win32":
            print("Pairing is supported only on Windows.", file=sys.stderr)
            return 2
        paths.ensure_directories()
        try:
            identity = pair_agent(
                api_base_url=args.api_base_url,
                pairing_code=getpass("Paste one-time TTL pairing code (input hidden): "),
                agent_label=args.label,
                identity_store=DeviceIdentityStore(paths.identity_file),
            )
        except PairingError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(f"TTL Windows Agent paired successfully. Agent ID: {identity.agent_id}")
        print("The device token and private key are protected using Windows DPAPI for this user.")
        return 0

    if args.command == "allow-mt5-session-discovery":
        if sys.platform != "win32":
            print("MT5 native session discovery is supported only on Windows.", file=sys.stderr)
            return 2
        state_store.update(mt5_read_only_session_discovery_enabled=True)
        print("MT5 read-only session discovery is enabled for this Windows user.")
        print("The Agent may attach to an already-running MT5 terminal and read its current account metadata.")
        print("MetaQuotes initialize() may start the specified terminal if it exits during attachment. No login, password or server is supplied, and the Agent does not switch accounts or trade.")
        return 0

    if args.command == "disable-mt5-session-discovery":
        state_store.update(mt5_read_only_session_discovery_enabled=False)
        configure_mt5_local_session_discovery(False)
        print("MT5 read-only session discovery is disabled for this Windows user.")
        return 0

    if args.command == "run":
        if args.tray and args.no_tray:
            print("Choose either --tray or --no-tray, not both.", file=sys.stderr)
            return 2
        return _run_agent(paths=paths, use_tray=not args.no_tray, background=args.background)

    if args.command == "unpair":
        if sys.platform != "win32":
            print("Unpair is supported only on Windows.", file=sys.stderr)
            return 2
        removed = DeviceIdentityStore(paths.identity_file).delete()
        print("Local TTL Agent identity removed." if removed else "No local TTL Agent identity was present.")
        return 0

    if args.command == "status":
        paths.ensure_directories()
        print(json.dumps(health_projection(state_store.read()), indent=2))
        return 0

    if args.command == "install-startup":
        try:
            install_startup()
        except StartupRegistrationError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print("TTL Windows Agent startup enabled for this Windows user.")
        return 0

    if args.command == "remove-startup":
        try:
            removed = remove_startup()
        except StartupRegistrationError as exc:
            print(str(exc), file=sys.stderr)
            return 2
        print(
            "TTL Windows Agent startup entry removed."
            if removed
            else "No TTL Windows Agent startup entry was present."
        )
        return 0

    if args.command == "support-bundle":
        destination = create_support_bundle(paths, args.output)
        print(str(destination))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
