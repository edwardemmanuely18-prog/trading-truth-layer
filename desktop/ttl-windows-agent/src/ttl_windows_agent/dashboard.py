"""Customer-facing Windows Agent dashboard and local consent controls."""

from __future__ import annotations

import logging
import os
import time
import webbrowser
from datetime import datetime, timezone
from typing import Any

from .paths import AgentPaths
from .state import AgentStateStore
from .tray import SystemTrayController, TrayUnavailableError

_TTL_SITE = "https://www.tradingtruthlayer.com"
_WINDOW_TITLE = "TTL Windows Agent"


def request_existing_agent_window(paths: AgentPaths) -> bool:
    """Ask an already-running Agent process to reveal its dashboard."""
    try:
        paths.ensure_directories()
        marker = paths.open_request_file
        temporary = marker.with_suffix(marker.suffix + ".tmp")
        temporary.write_text(str(time.time_ns()), encoding="ascii")
        os.replace(temporary, marker)
        return True
    except OSError:
        return False


def consume_open_window_request(paths: AgentPaths) -> bool:
    marker = paths.open_request_file
    try:
        marker.unlink()
        return True
    except FileNotFoundError:
        return False
    except OSError:
        return False


def persist_mt5_consent(state_store: AgentStateStore, enabled: bool) -> dict[str, Any]:
    """Apply revocation immediately; persist consent generations atomically.

    Revocation closes the process-wide native MT5 gate before disk I/O, so a
    new provider probe cannot attach during the persistence transition.
    Enabling is the reverse: durable consent is written before opening the
    process gate. Existing/in-flight probes are invalidated by the epoch.
    """
    if not isinstance(enabled, bool):
        raise TypeError("MT5 consent must be an explicit boolean value.")

    current = state_store.read() or {}
    previous_enabled = current.get("mt5_read_only_session_discovery_enabled") is True
    from .provider_plugins import configure_mt5_local_session_discovery

    # Security-sensitive ordering:
    # - revoke: disable local native access first, then persist/clear state;
    # - enable: persist the new consent epoch first, then allow native access.
    if previous_enabled and not enabled:
        configure_mt5_local_session_discovery(False)

    atomic_setter = getattr(state_store, "set_mt5_read_only_consent", None)
    try:
        if callable(atomic_setter):
            state = atomic_setter(enabled)
        else:
            # Lightweight test-double fallback; production uses AgentStateStore's
            # lock-serialized setter and inventory commit guard.
            try:
                epoch = max(0, int(current.get("mt5_consent_epoch") or 0))
            except (TypeError, ValueError):
                epoch = 0
            changes: dict[str, Any] = {
                "mt5_read_only_session_discovery_enabled": enabled,
                "mt5_consent_epoch": epoch + (1 if previous_enabled != enabled else 0),
            }
            if not enabled:
                projection = current.get("last_inventory_projection")
                if isinstance(projection, dict):
                    projection = dict(projection)
                    providers = projection.get("providers")
                    if isinstance(providers, list):
                        projection["providers"] = [
                            {
                                **provider,
                                "accounts": [],
                                "readiness": {
                                    "status": "native_session_consent_required",
                                    "reason_code": "mt5_local_session_discovery_not_enabled",
                                    "checked_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
                                },
                            } if isinstance(provider, dict) and provider.get("provider_key") == "mt5" else provider
                            for provider in providers
                        ]
                    changes["last_inventory_projection"] = projection
            state = state_store.update(**changes)
    except Exception:
        # Never reopen the native gate after a failed revocation persistence.
        if enabled or not previous_enabled:
            configure_mt5_local_session_discovery(previous_enabled)
        raise

    if enabled:
        configure_mt5_local_session_discovery(True)
    elif not previous_enabled:
        configure_mt5_local_session_discovery(False)
    return state


def format_heartbeat_utc(value: Any) -> str:
    """Render an ISO heartbeat timestamp as an explicit, readable UTC value."""
    if not isinstance(value, str) or not value.strip():
        return "pending"
    raw = value.strip()
    if raw.endswith(("Z", "z")):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(raw)
    except (TypeError, ValueError, OverflowError):
        return "unavailable"
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc).strftime("%d %b %Y, %H:%M:%S UTC")


def mt5_readiness_message(state: dict[str, Any] | None) -> str:
    current = state or {}
    if current.get("mt5_read_only_session_discovery_enabled") is not True:
        return "Read-only access is off. Enable it here to let the Agent inspect a connected MT5 session."
    projection = current.get("last_inventory_projection")
    providers = projection.get("providers", []) if isinstance(projection, dict) else []
    mt5 = next((item for item in providers if isinstance(item, dict) and item.get("provider_key") == "mt5"), None)
    if not mt5:
        return "Permission enabled. Run discovery to inspect MetaTrader 5."
    installations = int(mt5.get("installation_count") or 0)
    running = int(mt5.get("running_instance_count") or 0)
    readiness = mt5.get("readiness") if isinstance(mt5.get("readiness"), dict) else {}
    status = str(readiness.get("status") or "")
    if installations == 0:
        return "Permission enabled. No MT5 installation is currently detected."
    if running == 0 or status == "application_not_running":
        return "MT5 is installed but not running. Open MT5, connect to your account, then run discovery."
    if status == "native_session_attached":
        accounts = mt5.get("accounts") if isinstance(mt5.get("accounts"), list) else []
        return f"Connected MT5 session detected. {len(accounts)} masked account preview(s) available to TTL."
    if status == "native_runtime_unavailable":
        return "MT5 is running, but the native MT5 runtime is unavailable in this Agent build."
    if status == "native_terminal_disconnected":
        return "MT5 is open but its broker session is disconnected. Connect the account in MT5 and run discovery again."
    if status == "native_account_not_authorized":
        return "MT5 is running, but account metadata was not available. Confirm the terminal is logged in."
    if status == "native_session_consent_required":
        return "Read-only permission is enabled. Run discovery again to refresh the MT5 session."
    return f"MT5 readiness: {status.replace('_', ' ') or 'pending'}. Run discovery again after checking the terminal."


class AgentDashboard:
    """Tk dashboard. The window is the primary UI; the tray is a companion."""

    def __init__(
        self,
        *,
        paths: AgentPaths,
        state_store: AgentStateStore,
        runtime: Any,
        stop_agent,
        logger: logging.Logger | None = None,
        start_hidden: bool = False,
    ) -> None:
        try:
            import tkinter as tk
            from tkinter import messagebox, ttk
        except ImportError as exc:
            raise RuntimeError("The TTL Windows Agent dashboard is unavailable in this build.") from exc

        self.tk = tk
        self.messagebox = messagebox
        self.ttk = ttk
        self.paths = paths
        self.state_store = state_store
        self.runtime = runtime
        self.stop_agent = stop_agent
        self.logger = logger or logging.getLogger("ttl_windows_agent")
        self.start_hidden = start_hidden
        self.root = tk.Tk()
        self.root.title(_WINDOW_TITLE)
        self.root.geometry("760x760")
        self.root.minsize(660, 680)
        self.root.configure(background="#f8fafc")
        self._closing = False
        self._rendered_accounts: tuple[tuple[str, ...], ...] = ()
        self._build()
        self.tray = SystemTrayController(
            request_scan=self.runtime.request_scan,
            open_window=self.show_window,
            stop_agent=self.exit_agent,
            log_file=self.paths.log_file,
            logger=self.logger,
        )

    def _build(self) -> None:
        tk, ttk = self.tk, self.ttk
        style = ttk.Style(self.root)
        try:
            style.theme_use("vista")
        except tk.TclError:
            try:
                style.theme_use("clam")
            except tk.TclError:
                pass

        outer = ttk.Frame(self.root, padding=22)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="TRADING TRUTH LAYER", font=("Segoe UI", 9, "bold")).pack(anchor="w")
        ttk.Label(outer, text="TTL Windows Agent", font=("Segoe UI", 22, "bold")).pack(anchor="w", pady=(6, 2))
        ttk.Label(
            outer,
            text="Your local desktop connection to TTL. Manage discovery permission, inspect terminal readiness and keep your Agent connected.",
            wraplength=690,
            justify="left",
        ).pack(anchor="w", pady=(0, 14))

        status_box = ttk.LabelFrame(outer, text="Agent status", padding=12)
        status_box.pack(fill="x", pady=(0, 10))
        self.agent_status_var = tk.StringVar(value="Starting…")
        self.cloud_status_var = tk.StringVar(value="TTL connection: checking…")
        ttk.Label(status_box, textvariable=self.agent_status_var, font=("Segoe UI", 10, "bold")).pack(anchor="w")
        ttk.Label(status_box, textvariable=self.cloud_status_var).pack(anchor="w", pady=(4, 0))

        security_box = ttk.LabelFrame(outer, text="Security and privacy", padding=12)
        security_box.pack(fill="x", pady=(0, 10))
        ttk.Label(
            security_box,
            text=(
                "The Agent runs as your signed-in Windows user; it does not install a Windows service "
                "or request administrator elevation. After pairing, it sends the supported provider names, "
                "integration types, statuses/readiness, bounded installed-application names/publishers/versions, "
                "installation and running-instance counts, platform/architecture, discovery timestamps and Agent "
                "health/connection status to the TTL workspace that approved this device over encrypted outbound "
                "connections. Local executable paths and process IDs may be used on this computer to verify "
                "discovered applications, but they are not included in the inventory projection sent to TTL. "
                "MT5 account metadata is separate and is sent only after you enable the read-only permission below: "
                "masked account label, opaque account/installation references, broker, server, trading environment, "
                "currency and connection status. Broker passwords and raw account numbers are not sent. The Agent "
                "does not read process command lines, process memory, browser profiles or password stores. Device "
                "identity material is protected with Windows DPAPI for this user."
            ),
            wraplength=690,
            justify="left",
        ).pack(anchor="w")
        ttk.Label(
            security_box,
            text=(
                "Exit Agent stops local discovery and the cloud connection. Disabling MT5 permission below "
                "stops MT5 session discovery and clears the local masked account preview."
            ),
            wraplength=690,
            justify="left",
        ).pack(anchor="w", pady=(7, 0))

        consent_box = ttk.LabelFrame(outer, text="MetaTrader 5 · Read-only session access", padding=12)
        consent_box.pack(fill="x", pady=(0, 10))
        self.consent_var = tk.BooleanVar(value=(self.state_store.read() or {}).get("mt5_read_only_session_discovery_enabled") is True)
        self.consent_check = ttk.Checkbutton(
            consent_box,
            text="Allow read-only MT5 session and account discovery on this computer",
            variable=self.consent_var,
            command=self._change_mt5_consent,
        )
        self.consent_check.pack(anchor="w")
        ttk.Label(
            consent_box,
            text=(
                "When enabled, the Agent attaches to an already-running MT5 terminal to read its connected account metadata. "
                "The metadata that may be synchronized to your approved TTL workspace is limited to a masked account label, "
                "broker, server, trading environment, currency, connection status and an opaque account reference. "
                "Broker passwords and raw account numbers are not sent. The Agent does not place orders or trades. "
                "You can revoke this permission at any time."
            ),
            wraplength=690,
            justify="left",
        ).pack(anchor="w", pady=(7, 8))
        self.mt5_status_var = tk.StringVar(value="")
        ttk.Label(consent_box, textvariable=self.mt5_status_var, wraplength=690, justify="left").pack(anchor="w")

        inventory_box = ttk.LabelFrame(outer, text="Discovered MT5 accounts", padding=10)
        inventory_box.pack(fill="both", expand=True, pady=(0, 10))
        ttk.Label(
            inventory_box,
            text="Only masked account labels and non-secret provider metadata are shown here.",
        ).pack(anchor="w", pady=(0, 7))
        columns = ("account", "broker", "server", "environment", "currency", "session")
        self.account_tree = ttk.Treeview(inventory_box, columns=columns, show="headings", height=5)
        headings = {"account": "Account", "broker": "Broker", "server": "Server", "environment": "Environment", "currency": "Currency", "session": "Connection"}
        widths = {"account": 115, "broker": 120, "server": 135, "environment": 85, "currency": 75, "session": 95}
        for column in columns:
            self.account_tree.heading(column, text=headings[column])
            self.account_tree.column(column, width=widths[column], minwidth=70, stretch=True)
        self.account_tree.pack(fill="both", expand=True)
        self.no_accounts_var = tk.StringVar(value="No MT5 account preview yet. Open MT5, enable permission above and run discovery.")
        ttk.Label(inventory_box, textvariable=self.no_accounts_var, wraplength=690).pack(anchor="w", pady=(7, 0))

        actions = ttk.Frame(outer)
        actions.pack(fill="x")
        ttk.Button(actions, text="Run discovery now", command=self.run_discovery).pack(side="left")
        ttk.Button(actions, text="Open Agent log", command=self.open_log).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Open TTL website", command=lambda: webbrowser.open(_TTL_SITE)).pack(side="left", padx=(8, 0))
        ttk.Button(actions, text="Exit Agent", command=self.exit_agent).pack(side="right")
        ttk.Label(
            outer,
            text="Closing this window keeps the Agent running in the system tray. Use Exit Agent to stop local discovery and synchronization.",
            wraplength=690,
            justify="left",
        ).pack(anchor="w", pady=(10, 0))
        self.root.protocol("WM_DELETE_WINDOW", self.hide_window)

    def _change_mt5_consent(self) -> None:
        current = (self.state_store.read() or {}).get("mt5_read_only_session_discovery_enabled") is True
        requested = bool(self.consent_var.get())
        if requested == current:
            return
        if requested:
            accepted = self.messagebox.askyesno(
                "Allow read-only MT5 discovery?",
                "TTL Windows Agent attaches only to an MT5 terminal that is already running. "
                "The approved TTL workspace may receive a masked account label, broker, server, demo/live environment, "
                "currency, connection status, and opaque account and installation references. "
                "Raw account numbers and broker passwords are not sent. The Agent cannot place orders or trades.\n\n"
                "Enable read-only MT5 discovery?",
                parent=self.root,
            )
        else:
            accepted = self.messagebox.askyesno(
                "Revoke MT5 read-only permission?",
                "The Agent will stop attaching to MT5 for session and account discovery. Existing TTL connections are not deleted.\n\nRevoke permission?",
                parent=self.root,
            )
        if not accepted:
            self.consent_var.set(current)
            return
        try:
            persist_mt5_consent(self.state_store, requested)
            self.runtime.request_scan()
        except Exception:
            self.logger.exception("Could not update local MT5 consent")
            self.consent_var.set(current)
            self.messagebox.showerror("MT5 permission not changed", "The Agent could not save this permission. No setting was changed.", parent=self.root)
            return
        self._refresh()

    def run_discovery(self) -> None:
        self.runtime.request_scan()
        self.agent_status_var.set("Discovery requested. Refreshing local provider inventory…")

    def open_log(self) -> None:
        try:
            if os.name == "nt":
                os.startfile(str(self.paths.log_file))  # type: ignore[attr-defined]
            else:
                webbrowser.open(self.paths.log_file.as_uri())
        except OSError:
            self.logger.exception("Could not open the Agent log")
            self.messagebox.showerror("Agent log unavailable", "The Agent log could not be opened.", parent=self.root)

    def show_window(self) -> None:
        if self._closing:
            return
        try:
            self.root.after(0, self._show_window)
        except Exception:
            pass

    def _show_window(self) -> None:
        if self._closing:
            return
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        try:
            self.root.focus_force()
        except self.tk.TclError:
            pass

    def hide_window(self) -> None:
        if not self._closing:
            self.root.withdraw()

    def exit_agent(self) -> None:
        if self._closing:
            return
        try:
            self.root.after(0, self._confirm_exit)
        except Exception:
            pass

    def _confirm_exit(self) -> None:
        if self._closing:
            return
        self._show_window()
        if not self.messagebox.askyesno(
            "Exit TTL Windows Agent?",
            "This stops local discovery and the connection to TTL until you open the Agent again.\n\nExit now?",
            parent=self.root,
        ):
            return
        self._closing = True
        try:
            self.tray.stop()
        except Exception:
            pass
        self.stop_agent()
        self.root.destroy()

    def _refresh(self) -> None:
        if self._closing:
            return
        state = self.state_store.read() or {}
        if consume_open_window_request(self.paths):
            self._show_window()
        self.consent_var.set(state.get("mt5_read_only_session_discovery_enabled") is True)
        runtime_state = str(state.get("status") or "starting")
        heartbeat = format_heartbeat_utc(state.get("heartbeat_at"))
        self.agent_status_var.set(f"Agent: {runtime_state.replace('_', ' ').title()}  ·  Version {state.get('agent_version') or 'unknown'}  ·  Last heartbeat {heartbeat}")
        cloud = str(state.get("cloud_connection_state") or "not_paired").replace("_", " ")
        cloud_error = state.get("cloud_last_error_code")
        self.cloud_status_var.set("TTL connection: " + cloud + (f" · {cloud_error}" if cloud_error else ""))
        self.mt5_status_var.set(mt5_readiness_message(state))
        projection = state.get("last_inventory_projection")
        providers = projection.get("providers", []) if isinstance(projection, dict) else []
        mt5 = next((item for item in providers if isinstance(item, dict) and item.get("provider_key") == "mt5"), None)
        accounts = mt5.get("accounts", []) if isinstance(mt5, dict) and isinstance(mt5.get("accounts"), list) else []
        if state.get("mt5_read_only_session_discovery_enabled") is not True:
            accounts = []
        rows = tuple(
            (
                str(item.get("account_label") or "Masked account"),
                str(item.get("broker_name") or "—"),
                str(item.get("server_name") or "—"),
                str(item.get("environment") or "unknown").title(),
                str(item.get("currency") or item.get("account_currency") or "—"),
                str(item.get("connection_state") or "unknown").replace("_", " ").title(),
            )
            for item in accounts[:20] if isinstance(item, dict)
        )
        if rows != self._rendered_accounts:
            for item_id in self.account_tree.get_children():
                self.account_tree.delete(item_id)
            for row in rows:
                self.account_tree.insert("", "end", values=row)
            self._rendered_accounts = rows
        self.no_accounts_var.set("" if rows else "No MT5 account preview yet. Open MT5, enable permission above and run discovery.")
        try:
            self.root.after(1200, self._refresh)
        except self.tk.TclError:
            return

    def run(self) -> None:
        try:
            self.tray.start(open_window=self.show_window)
        except TrayUnavailableError:
            self.logger.warning("System tray is unavailable; the Agent dashboard remains active")
        if self.start_hidden:
            self.root.withdraw()
        self._refresh()
        self.root.mainloop()
        self._closing = True
        self.tray.stop()
