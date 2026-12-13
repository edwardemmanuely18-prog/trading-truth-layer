"""First-run Windows activation window for self-service TTL enrollment."""

from __future__ import annotations

import hashlib
import secrets
import sys
import threading
import webbrowser
from datetime import datetime, timezone
from typing import Any

import httpx

from . import __version__
from .device_identity import (
    DeviceIdentity,
    DeviceIdentityStore,
    generate_device_keypair,
    normalize_api_base_url,
)

_USER_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
_TTL_SITE = "https://www.tradingtruthlayer.com"
_AUTH_PATH = "/api/ttl-windows-agent/v1/device-authorizations"
_POLL_PATH = "/api/ttl-windows-agent/v1/device-authorizations/poll"


class ActivationError(RuntimeError):
    pass


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _new_user_code() -> str:
    return "".join(secrets.choice(_USER_ALPHABET) for _ in range(10))


def _set_no_store_headers() -> dict[str, str]:
    return {"Cache-Control": "no-store", "Pragma": "no-cache"}


def run_first_launch_activation(
    *,
    api_base_url: str,
    identity_store: DeviceIdentityStore,
    agent_label: str = "TTL Windows Agent — Workstation",
    http_client: Any | None = None,
) -> bool:
    """Show a simple pairing window and store the DPAPI identity after approval.

    The browser receives only the ten-character user code. The high-entropy
    device code, generated bearer token and private key stay on this computer.
    """
    if sys.platform != "win32":
        raise ActivationError("First-run activation is supported only on Windows.")
    if identity_store.exists():
        return True

    try:
        import tkinter as tk
        from tkinter import ttk
    except ImportError as exc:
        raise ActivationError("Windows activation UI is unavailable in this package.") from exc

    base_url = normalize_api_base_url(api_base_url)
    private_key, public_key_hex = generate_device_keypair()
    device_code = secrets.token_urlsafe(48)
    user_code = _new_user_code()
    access_token = "ttlwa_dev_" + secrets.token_urlsafe(48)
    client = http_client or httpx.Client(
        verify=True,
        timeout=httpx.Timeout(10.0, connect=5.0),
        follow_redirects=False,
    )
    owns_client = http_client is None

    try:
        response = client.post(
            base_url + _AUTH_PATH,
            json={
                "device_code_hash": _sha256(device_code),
                "user_code_hash": _sha256(user_code),
                "agent_token_prefix": access_token[:16],
                "agent_token_hash": _sha256(access_token),
                "device_public_key_hex": public_key_hex,
                "agent_label": agent_label,
                "agent_version": __version__,
                "platform": "windows",
            },
            headers=_set_no_store_headers(),
        )
        if response.status_code == 429:
            raise ActivationError("Too many activation attempts. Please retry later.")
        if response.status_code != 201:
            raise ActivationError("TTL could not start device activation. Check your connection and retry.")
        response_payload = response.json()
        str(response_payload["authorization_id"])
        expires_at = datetime.fromisoformat(
            str(response_payload["expires_at"]).replace("Z", "+00:00")
        )
        if expires_at.tzinfo is None or expires_at.utcoffset() is None:
            raise ActivationError("TTL returned an invalid activation expiry.")
        expires_at = expires_at.astimezone(timezone.utc)
    except ActivationError:
        if owns_client:
            client.close()
        raise
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
        if owns_client:
            client.close()
        raise ActivationError("TTL device activation could not be started.") from exc

    root = tk.Tk()
    root.title("Connect TTL Windows Agent")
    root.geometry("510x390")
    root.minsize(480, 360)
    root.configure(background="#f8fafc")
    root.protocol("WM_DELETE_WINDOW", root.destroy)

    frame = ttk.Frame(root, padding=24)
    frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="TRADING TRUTH LAYER", font=("Segoe UI", 9, "bold")).pack(anchor="w")
    ttk.Label(frame, text="Connect this computer to TTL", font=("Segoe UI", 18, "bold")).pack(anchor="w", pady=(12, 5))
    ttk.Label(
        frame,
        text="Keep this window open. Sign in to TTL in your browser, open a Desktop provider connection, and enter this one-time code.",
        wraplength=450,
        justify="left",
    ).pack(anchor="w", pady=(0, 18))

    code_var = tk.StringVar(value=f"{user_code[:5]} – {user_code[5:]}")
    code = ttk.Label(frame, textvariable=code_var, font=("Consolas", 27, "bold"), anchor="center")
    code.pack(fill="x", pady=7)

    expiry_label = ttk.Label(frame, text="This code expires in 10 minutes.")
    expiry_label.pack(anchor="center", pady=(0, 15))

    status_var = tk.StringVar(value="Waiting for you to approve this computer in TTL…")
    status = ttk.Label(frame, textvariable=status_var, wraplength=450, justify="left")
    status.pack(fill="x", pady=(12, 10))

    controls = ttk.Frame(frame)
    controls.pack(fill="x", pady=(12, 0))

    def copy_code() -> None:
        root.clipboard_clear()
        root.clipboard_append(user_code)
        status_var.set("Code copied. Paste it into the Desktop provider connection page in TTL.")

    ttk.Button(controls, text="Copy activation code", command=copy_code).pack(side="left")
    ttk.Button(controls, text="Open TTL website", command=lambda: webbrowser.open(_TTL_SITE)).pack(side="left", padx=8)
    ttk.Button(controls, text="Cancel", command=root.destroy).pack(side="right")

    poll_interval_ms = 2500
    closed = False
    poll_in_progress = False
    stop_polling = threading.Event()

    def apply_poll_result(kind: str, data: dict[str, Any] | None = None) -> None:
        nonlocal poll_in_progress
        poll_in_progress = False
        if closed:
            return
        if kind == "rate_limited":
            status_var.set("Activation is temporarily rate-limited. The Agent will keep waiting.")
        elif kind == "unavailable":
            status_var.set("Temporarily unable to reach TTL. Retrying automatically…")
        elif kind == "waiting":
            status_var.set("Waiting for approval in TTL. This window will update automatically.")
        elif kind == "ended":
            stop_polling.set()
            status_var.set("This activation request has expired or is no longer valid. Close the window and start the Agent again.")
            expiry_label.configure(text="Activation ended")
        elif kind == "approved" and data is not None:
            try:
                identity = DeviceIdentity(
                    agent_id=str(data["agent_id"]),
                    access_token=access_token,
                    private_key=private_key,
                    api_base_url=base_url,
                )
                identity_store.save(identity)
            except Exception:
                status_var.set("Approval succeeded, but the protected local identity could not be saved. Contact TTL support before retrying.")
                expiry_label.configure(text="Local setup failed")
                return
            status_var.set("Computer connected successfully. Starting the TTL Windows Agent…")
            expiry_label.configure(text="Activation approved")
            root.after(900, root.destroy)

    def poll_worker() -> None:
        try:
            if stop_polling.is_set():
                return
            poll_response = client.post(
                base_url + _POLL_PATH,
                json={"device_code": device_code},
                headers=_set_no_store_headers(),
            )
            if poll_response.status_code == 429:
                result = ("rate_limited", None)
            elif poll_response.status_code == 200:
                response_data = poll_response.json()
                state = str(response_data.get("status") or "invalid")
                if state == "consumed" and response_data.get("agent_id"):
                    result = ("approved", response_data)
                elif state in {"expired", "invalid", "denied"}:
                    result = ("ended", None)
                else:
                    result = ("waiting", None)
            else:
                result = ("unavailable", None)
        except (httpx.HTTPError, ValueError, TypeError):
            result = ("unavailable", None)
        if stop_polling.is_set():
            return
        try:
            root.after(0, lambda: apply_poll_result(*result))
        except Exception:
            return

    def poll() -> None:
        nonlocal poll_in_progress
        if closed or not root.winfo_exists():
            return
        if not poll_in_progress:
            poll_in_progress = True
            threading.Thread(target=poll_worker, name="TTLWindowsAgentActivationPoll", daemon=True).start()
        root.after(poll_interval_ms, poll)

    root.after(350, poll)
    try:
        root.mainloop()
    finally:
        closed = True
        stop_polling.set()
        if owns_client:
            client.close()
    return identity_store.exists()
