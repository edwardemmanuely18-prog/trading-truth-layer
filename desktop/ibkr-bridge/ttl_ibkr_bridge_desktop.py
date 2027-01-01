"""Native cross-platform desktop shell for the TTL IBKR collector."""
from __future__ import annotations

import argparse
import json
import logging
import os
import queue
import secrets
import sys
import traceback
import uuid
import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

# Source/dev and source-package entry points use the shared LPC package.
for _candidate in (
    Path(__file__).resolve().parent / "vendor",
    Path(__file__).resolve().parent.parent / "ttl-local-provider-connector" / "src",
):
    if (_candidate / "ttl_local_provider_connector" / "runtime" / "local_ipc.py").is_file():
        candidate_text = str(_candidate)
        if candidate_text not in sys.path:
            sys.path.insert(0, candidate_text)
        break

from ttl_local_provider_connector.runtime.local_ipc import (
    LocalIPCError,
    load_local_ipc_secret,
    provision_local_ipc_secret,
)
from ttl_ibkr_bridge_paths import find_ibkr_python_client, get_profile_path
from ttl_ibkr_bridge_security import get_secure_keyring

LOG = logging.getLogger("ttl_ibkr_bridge")
KEYRING_SERVICE = "com.tradingtruthlayer.ibkrbridge"


class QueueLogHandler(logging.Handler):
    def __init__(self, events: queue.Queue[str]) -> None:
        super().__init__()
        self.events = events
        self.setFormatter(logging.Formatter("%(asctime)s  %(levelname)s  %(message)s"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self.events.put_nowait(self.format(record))
        except Exception:
            pass


class TTLIBKRDesktopApp:
    """Small native Tk application; the collector runs in a managed background thread."""

    def __init__(self, root: tk.Tk, initial_config: Path | None = None) -> None:
        self.root = root
        self.root.title("TTL IBKR Bridge")
        self.root.geometry("640x560")
        self.root.minsize(580, 500)
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self.events: queue.Queue[str] = queue.Queue()
        self.bridge: TTLIBKRBridge | None = None
        self.worker: threading.Thread | None = None
        self._closing = False
        self.log_handler = QueueLogHandler(self.events)
        LOG.addHandler(self.log_handler)
        self.status = tk.StringVar(value="No connection profile imported")
        self.profile_label = tk.StringVar(value="Import the connection profile supplied by TTL.")
        self.gateway_label = tk.StringVar(value="Official IBKR Python API: not checked")
        self.sdk_path = tk.StringVar(value="")
        self.local_ipc_status = tk.StringVar(value="Local provider connector: disabled")
        self._build_ui()
        self._refresh_profile_state()
        if initial_config is not None:
            self._import_profile(initial_config, quiet=True)
        self.root.after(150, self._drain_events)

    def _build_ui(self) -> None:
        outer = ttk.Frame(self.root, padding=20)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="TTL IBKR Bridge", font=("TkDefaultFont", 18, "bold")).pack(anchor="w")
        ttk.Label(
            outer,
            text="Connect TTL to the IB Gateway or Trader Workstation already running on this computer.",
            wraplength=560,
        ).pack(anchor="w", pady=(6, 16))
        status_frame = ttk.LabelFrame(outer, text="Connection status", padding=12)
        status_frame.pack(fill="x")
        ttk.Label(status_frame, textvariable=self.status, font=("TkDefaultFont", 11, "bold")).pack(anchor="w")
        ttk.Label(status_frame, textvariable=self.profile_label, wraplength=540).pack(anchor="w", pady=(6, 0))
        ttk.Label(status_frame, textvariable=self.gateway_label, wraplength=540).pack(anchor="w", pady=(5, 0))

        actions = ttk.Frame(outer)
        actions.pack(fill="x", pady=14)
        ttk.Button(actions, text="Import TTL connection profile", command=self.import_profile).pack(side="left")
        self.start_button = ttk.Button(actions, text="Start bridge", command=self.start_bridge)
        self.start_button.pack(side="left", padx=(8, 0))
        self.stop_button = ttk.Button(actions, text="Stop bridge", command=self.stop_bridge, state="disabled")
        self.stop_button.pack(side="left", padx=(8, 0))

        local_frame = ttk.LabelFrame(outer, text="Local Provider Connector", padding=10)
        local_frame.pack(fill="x", pady=(0, 12))
        ttk.Label(
            local_frame,
            text="Optional authenticated, encrypted read-only access for the TTL local connector. Disabled by default; the secret is stored only in Windows Credential Manager or macOS Keychain.",
            wraplength=540,
        ).pack(anchor="w")
        ttk.Label(local_frame, textvariable=self.local_ipc_status).pack(anchor="w", pady=(5, 5))
        local_buttons = ttk.Frame(local_frame)
        local_buttons.pack(fill="x")
        self.enable_local_ipc_button = ttk.Button(
            local_buttons,
            text="Provision and enable",
            command=self.enable_local_connector,
        )
        self.enable_local_ipc_button.pack(side="left")
        self.disable_local_ipc_button = ttk.Button(
            local_buttons,
            text="Disable",
            command=self.disable_local_connector,
        )
        self.disable_local_ipc_button.pack(side="left", padx=(8, 0))

        advanced = ttk.LabelFrame(outer, text="Advanced: IBKR API SDK location", padding=10)
        advanced.pack(fill="x", pady=(0, 12))
        ttk.Label(
            advanced,
            text="Normally detected automatically. The official SDK is not bundled until IBKR distribution terms are cleared.",
            wraplength=540,
        ).pack(anchor="w")
        path_row = ttk.Frame(advanced)
        path_row.pack(fill="x", pady=(7, 0))
        ttk.Entry(path_row, textvariable=self.sdk_path).pack(side="left", fill="x", expand=True)
        ttk.Button(path_row, text="Browse", command=self.browse_sdk).pack(side="left", padx=(8, 0))

        log_frame = ttk.LabelFrame(outer, text="Activity", padding=8)
        log_frame.pack(fill="both", expand=True)
        self.log_text = tk.Text(log_frame, height=8, wrap="word", state="disabled")
        self.log_text.pack(fill="both", expand=True)
        self.log_text.configure(font=("TkFixedFont", 9))
        ttk.Label(
            outer,
            text="TTL IBKR Bridge is read-only. It does not place, modify or cancel orders. Keep TWS / IB Gateway open.",
            wraplength=560,
        ).pack(anchor="w", pady=(10, 0))

    def _refresh_profile_state(self) -> None:
        from ttl_ibkr_bridge import BridgeConfigurationError, load_config
        profile = get_profile_path()
        if profile.is_file():
            try:
                raw = json.loads(profile.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    self._set_local_ipc_ui_state(raw.get("local_ipc_enabled") is True)
                config = load_config(profile)
                self.profile_label.set(f"Profile: {config['connection_name']}  ·  {config['environment'].upper()}")
                self.status.set("Ready to start")
            except (BridgeConfigurationError, OSError, json.JSONDecodeError) as exc:
                self.profile_label.set(str(exc))
                self.status.set("Profile needs attention")
        self._refresh_sdk_state()

    def _set_local_ipc_ui_state(self, enabled: bool) -> None:
        if enabled:
            try:
                load_local_ipc_secret()
                self.local_ipc_status.set("Local provider connector: enabled · credential available")
            except LocalIPCError:
                self.local_ipc_status.set("Local provider connector: enabled · credential unavailable")
        else:
            self.local_ipc_status.set("Local provider connector: disabled")
        running = self.worker is not None and self.worker.is_alive()
        self.enable_local_ipc_button.configure(state="disabled" if running or enabled else "normal")
        self.disable_local_ipc_button.configure(state="disabled" if running or not enabled else "normal")

    def _write_profile_ipc_setting(self, enabled: bool) -> None:
        profile = get_profile_path()
        try:
            raw = json.loads(profile.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise RuntimeError("Import a valid TTL IBKR connection profile before changing local connector settings.") from exc
        if not isinstance(raw, dict):
            raise RuntimeError("The TTL IBKR connection profile is invalid.")
        raw["local_ipc_enabled"] = bool(enabled)
        profile.parent.mkdir(parents=True, exist_ok=True)
        temporary = profile.with_name(f".{profile.name}.{uuid.uuid4().hex}.tmp")
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        if hasattr(os, "O_NOFOLLOW"):
            flags |= os.O_NOFOLLOW
        descriptor = os.open(temporary, flags, 0o600)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                json.dump(raw, handle, ensure_ascii=False, indent=2)
                handle.flush()
                os.fsync(handle.fileno())
            if os.name != "nt":
                os.chmod(temporary, 0o600)
            temporary.replace(profile)
        finally:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

    def enable_local_connector(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning(
                "Stop the Bridge first",
                "Stop the IBKR Bridge before changing local connector settings.",
                parent=self.root,
            )
            return
        try:
            try:
                provision_local_ipc_secret()
            except LocalIPCError as exc:
                if exc.code != "ipc_credential_already_provisioned":
                    raise
                # Reuse a previously provisioned key; never rotate or overwrite
                # it automatically because another same-user component may use it.
                load_local_ipc_secret()
            self._write_profile_ipc_setting(True)
            self._refresh_profile_state()
            self.status.set("Local provider connector enabled · restart the Bridge to publish its authenticated endpoint")
        except Exception as exc:
            self.local_ipc_status.set("Local provider connector: not enabled")
            messagebox.showerror(
                "Could not enable local connector",
                str(exc) if isinstance(exc, RuntimeError) else "The OS credential store is unavailable or the credential could not be provisioned.",
                parent=self.root,
            )

    def disable_local_connector(self) -> None:
        if self.worker is not None and self.worker.is_alive():
            messagebox.showwarning(
                "Stop the Bridge first",
                "Stop the IBKR Bridge before changing local connector settings.",
                parent=self.root,
            )
            return
        try:
            self._write_profile_ipc_setting(False)
            self._refresh_profile_state()
            self.status.set("Local provider connector disabled · the OS credential is retained")
        except Exception as exc:
            messagebox.showerror(
                "Could not disable local connector",
                str(exc) if isinstance(exc, RuntimeError) else "The profile setting could not be saved.",
                parent=self.root,
            )

    def _refresh_sdk_state(self) -> None:
        configured = self.sdk_path.get().strip() or None
        found = find_ibkr_python_client(configured)
        if found:
            self.sdk_path.set(str(found))
            self.gateway_label.set(f"Official IBKR Python API: detected at {found}")
        else:
            self.gateway_label.set("Official IBKR Python API: not detected")

    def import_profile(self) -> None:
        selected = filedialog.askopenfilename(
            title="Select the TTL IBKR connection profile",
            filetypes=[("TTL connection profile", "*.json"), ("JSON files", "*.json"), ("All files", "*.*")],
        )
        if selected:
            self._import_profile(Path(selected), quiet=False)

    def _import_profile(self, source: Path, *, quiet: bool) -> None:
        from ttl_ibkr_bridge import BridgeConfigurationError, load_config
        try:
            raw = json.loads(source.read_text(encoding="utf-8-sig"))
            if not isinstance(raw, dict):
                raise BridgeConfigurationError("The selected profile is not a valid TTL connection profile.")
            # This endpoint and credential are machine-local. Strip any
            # imported flag before validating the profile; a different machine
            # must never silently activate a listener here.
            sanitized_profile = dict(raw)
            sanitized_profile["local_ipc_enabled"] = False
            parsed = load_config(sanitized_profile)
            token = str(parsed["pairing_token"])
            connection_id = str(parsed["connection_id"])
            try:
                keyring = get_secure_keyring()
                keyring.set_password(KEYRING_SERVICE, connection_id, token)
                if keyring.get_password(KEYRING_SERVICE, connection_id) != token:
                    raise RuntimeError("The operating-system credential store did not confirm the saved credential.")
            except Exception as exc:
                raise BridgeConfigurationError(
                    "Windows Credential Manager or macOS Keychain is unavailable. The connection credential was not saved."
                ) from exc

            stored = dict(sanitized_profile)
            stored.pop("pairing_token", None)
            target = get_profile_path()
            target.parent.mkdir(parents=True, exist_ok=True)
            temporary = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
            if hasattr(os, "O_NOFOLLOW"):
                flags |= os.O_NOFOLLOW
            descriptor = os.open(temporary, flags, 0o600)
            try:
                with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                    json.dump(stored, handle, ensure_ascii=False, indent=2)
                    handle.flush()
                    os.fsync(handle.fileno())
                try:
                    os.chmod(temporary, 0o600)
                except OSError:
                    pass
                temporary.replace(target)
            finally:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
            self._refresh_profile_state()
            self.status.set("Connection profile securely imported")
            if not quiet:
                messagebox.showinfo(
                    "TTL IBKR Bridge",
                    "Connection profile imported. The pairing credential is stored in the operating-system credential store.",
                    parent=self.root,
                )
        except (OSError, json.JSONDecodeError, BridgeConfigurationError) as exc:
            if not quiet:
                messagebox.showerror("Could not import profile", str(exc), parent=self.root)
            self.status.set("Profile import failed")

    def browse_sdk(self) -> None:
        selected = filedialog.askdirectory(title="Select the official IBKR TWS API source/pythonclient folder")
        if selected:
            self.sdk_path.set(selected)
            self._refresh_sdk_state()
            profile = get_profile_path()
            if profile.is_file():
                try:
                    raw = json.loads(profile.read_text(encoding="utf-8"))
                    raw["ibkr_python_client_path"] = selected
                    profile.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
                    try:
                        os.chmod(profile, 0o600)
                    except OSError:
                        pass
                except (OSError, json.JSONDecodeError):
                    messagebox.showwarning("Settings not saved", "The SDK path could not be saved.", parent=self.root)

    def start_bridge(self) -> None:
        from ttl_ibkr_bridge import BridgeConfigurationError, TTLIBKRBridge, load_config
        if self.worker is not None and self.worker.is_alive():
            return
        try:
            config = load_config(get_profile_path())
            sdk = find_ibkr_python_client(self.sdk_path.get().strip() or config.get("ibkr_python_client_path"))
            if sdk is None:
                raise BridgeConfigurationError(
                    "The official IBKR TWS API Python source was not detected. Install it, or use Browse to select its source/pythonclient folder."
                )
            config["ibkr_python_client_path"] = str(sdk)
            self.bridge = TTLIBKRBridge(config)
            self.worker = threading.Thread(target=self.bridge.run, name="ttl-ibkr-bridge", daemon=True)
            self.worker.start()
            self.status.set("Bridge running · waiting for TTL verification and commands")
            self.start_button.configure(state="disabled")
            self.stop_button.configure(state="normal")
            self._set_local_ipc_ui_state(config.get("local_ipc_enabled") is True)
        except BridgeConfigurationError as exc:
            messagebox.showerror("Bridge prerequisites", str(exc), parent=self.root)
            self.status.set("Setup required")

    def stop_bridge(self) -> None:
        if self.bridge is not None:
            self.bridge.stop()
        if self.worker is not None and self.worker.is_alive():
            self.status.set("Stopping bridge…")
            self.stop_button.configure(state="disabled")
            self.start_button.configure(state="disabled")
        else:
            self.status.set("Bridge stopped")
            self.stop_button.configure(state="disabled")
            self.start_button.configure(state="normal")

    def _drain_events(self) -> None:
        while True:
            try:
                message = self.events.get_nowait()
            except queue.Empty:
                break
            self.log_text.configure(state="normal")
            self.log_text.insert("end", message + "\n")
            self.log_text.see("end")
            self.log_text.configure(state="disabled")
        if self.worker is not None and not self.worker.is_alive():
            self.start_button.configure(state="normal")
            self.stop_button.configure(state="disabled")
            try:
                raw = json.loads(get_profile_path().read_text(encoding="utf-8"))
                self._set_local_ipc_ui_state(isinstance(raw, dict) and raw.get("local_ipc_enabled") is True)
            except (OSError, json.JSONDecodeError):
                self._set_local_ipc_ui_state(False)
            if self.status.get().startswith(("Bridge running", "Stopping bridge")):
                self.status.set("Bridge stopped")
        self.root.after(150, self._drain_events)

    def close(self) -> None:
        """Stop the collector cleanly before destroying the native window."""
        if self._closing:
            return
        self._closing = True
        self.stop_bridge()
        self.start_button.configure(state="disabled")
        self.stop_button.configure(state="disabled")
        self.status.set("Stopping bridge before exit…")
        self._finish_close_when_stopped()

    def _finish_close_when_stopped(self) -> None:
        # The server uses a bounded long-poll, and the HTTP client has a
        # bounded request timeout. Keep Tk responsive while the worker exits;
        # destroying the root immediately would terminate the daemon thread
        # before it can close its IBKR adapter and HTTPS client.
        if self.worker is not None and self.worker.is_alive():
            self.root.after(200, self._finish_close_when_stopped)
            return
        LOG.removeHandler(self.log_handler)
        self.root.destroy()


def main() -> int:
    parser = argparse.ArgumentParser(description="TTL IBKR Bridge desktop application")
    parser.add_argument("--config", type=Path, help="Import a connection profile on launch")
    parser.add_argument("--self-test", action="store_true", help="Validate bundled desktop dependencies without opening a window")
    args = parser.parse_args()
    if args.self_test:
        # Exercise the real platform backend in the packaged process. Import-only
        # checks can pass even when PyInstaller omitted a dynamically loaded
        # Windows Credential Manager or macOS Keychain backend. A windowed
        # executable has no console, so CI can request a non-secret traceback
        # file when the native backend cannot be initialized.
        try:
            keyring = get_secure_keyring()
            get_profile_path()
            # Prove the packaged process can actually use the native store.
            # The credential is random, temporary, and removed immediately.
            test_service = f"{KEYRING_SERVICE}.self-test"
            test_user = f"self-test-{uuid.uuid4()}"
            test_secret = secrets.token_urlsafe(32)
            keyring.set_password(test_service, test_user, test_secret)
            if keyring.get_password(test_service, test_user) != test_secret:
                raise RuntimeError("The operating-system credential store did not return the saved self-test credential.")
            keyring.delete_password(test_service, test_user)
            if keyring.get_password(test_service, test_user) is not None:
                raise RuntimeError("The operating-system credential store did not remove the temporary self-test credential.")
            return 0
        except Exception:
            report_path = os.environ.get("TTL_IBKR_BRIDGE_SELF_TEST_REPORT")
            if report_path:
                try:
                    Path(report_path).write_text(traceback.format_exc(), encoding="utf-8")
                except OSError:
                    pass
            return 1
    from ttl_ibkr_bridge import TTLIBKRBridge  # noqa: F401
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    root = tk.Tk()
    TTLIBKRDesktopApp(root, initial_config=args.config)
    root.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
