"""First-run activation with explicit, informed customer consent."""

from __future__ import annotations

import hashlib
import re
import secrets
import sys
import threading
import webbrowser
from datetime import datetime, timezone
from typing import Any, Callable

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
_PUBLIC_KEY_HEX = re.compile(r"^[0-9a-fA-F]{64}$")


class ActivationError(RuntimeError):
    pass


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _new_user_code() -> str:
    return "".join(secrets.choice(_USER_ALPHABET) for _ in range(10))


def _set_no_store_headers() -> dict[str, str]:
    return {"Cache-Control": "no-store", "Pragma": "no-cache"}


def build_device_authorization_payload(
    *,
    device_code: str,
    user_code: str,
    access_token: str,
    public_key_hex: str,
    agent_label: str,
    consent_confirmed: bool,
) -> dict[str, str]:
    """Build the minimal activation request; raw secrets never leave this function."""
    if consent_confirmed is not True:
        raise ActivationError("Explicit customer consent is required before device pairing.")
    label = str(agent_label or "").strip()
    if not label or len(label) > 80:
        raise ActivationError("The workstation label must contain 1 to 80 characters.")
    if not _PUBLIC_KEY_HEX.fullmatch(str(public_key_hex or "")):
        raise ActivationError("The generated device public key is invalid.")
    if not device_code or not user_code or not access_token:
        raise ActivationError("The one-time activation material is incomplete.")

    return {
        "device_code_hash": _sha256(device_code),
        "user_code_hash": _sha256(user_code),
        "agent_token_prefix": access_token[:16],
        "agent_token_hash": _sha256(access_token),
        "device_public_key_hex": public_key_hex.lower(),
        "agent_label": label,
        "agent_version": __version__,
        "platform": "windows",
    }


def _parse_authorization_expiry(value: Any) -> datetime:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError, OverflowError) as exc:
        raise ActivationError("TTL returned an invalid activation expiry.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise ActivationError("TTL returned an activation expiry without a timezone.")
    normalized = parsed.astimezone(timezone.utc)
    if normalized <= datetime.now(timezone.utc):
        raise ActivationError("TTL returned an activation request that has already expired.")
    return normalized


def _remaining_seconds(expires_at: datetime) -> int:
    return max(0, int((expires_at - datetime.now(timezone.utc)).total_seconds()))



def _insert_disclosure_items(disclosure_text: Any, items: tuple[tuple[str, str], ...]) -> None:
    """Render disclosure sections with actual line breaks in the read-only text control."""
    for heading, body in items:
        disclosure_text.insert("end", heading + "\n", "heading")
        disclosure_text.insert("end", body + "\n\n", "body")


def _clear_activation_code_from_clipboard(root: Any, activation_code: str | None) -> bool:
    """Clear only this activation code; never overwrite a newer clipboard value."""
    if not activation_code:
        return False
    try:
        if root.clipboard_get() != activation_code:
            return False
        root.clipboard_clear()
        return True
    except Exception:
        return False


def _classify_activation_poll_response(payload: Any) -> tuple[str, dict[str, Any] | None]:
    """Fail closed on malformed TTL responses and classify known authorization states."""
    if not isinstance(payload, dict):
        return "unavailable", None
    state = str(payload.get("status") or "invalid")
    if state == "consumed" and payload.get("agent_id"):
        return "approved", payload
    if state in {"expired", "invalid", "denied"}:
        return "ended", None
    return "waiting", None


def run_first_launch_activation(
    *,
    api_base_url: str,
    identity_store: DeviceIdentityStore,
    agent_label: str = "TTL Windows Agent — Workstation",
    http_client: Any | None = None,
    client_factory: Callable[..., Any] | None = None,
) -> bool:
    """Show the security disclosure before sending any activation request.

    The customer must affirmatively select the disclosure checkbox and continue.
    Only then does the Agent create and submit the minimal device-authorization
    request. The user code is shown after TTL acknowledges that request.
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
    root = tk.Tk()
    root.title("Connect TTL Windows Agent")
    root.geometry("660x650")
    root.minsize(600, 600)
    root.configure(background="#f8fafc")

    outer = ttk.Frame(root, padding=24)
    outer.pack(fill="both", expand=True)
    brand = ttk.Label(outer, text="TRADING TRUTH LAYER", font=("Segoe UI", 9, "bold"))
    brand.pack(anchor="w")
    ttk.Label(
        outer,
        text="Before you connect this computer",
        font=("Segoe UI", 19, "bold"),
    ).pack(anchor="w", pady=(10, 6))
    ttk.Label(
        outer,
        text=(
            "Review what the TTL Windows Agent can access and what is sent to your "
            "approved TTL workspace. Device pairing does not grant MT5 account access."
        ),
        wraplength=600,
        justify="left",
    ).pack(anchor="w", pady=(0, 14))

    disclosure = ttk.LabelFrame(outer, text="Security and data access", padding=12)
    disclosure.pack(fill="both", expand=True, pady=(0, 12))

    items = (
        (
            "Local discovery",
            "The Agent checks Windows for supported trading applications using installed-app "
            "metadata and running-process metadata. It does not read process command lines, "
            "process memory, browser profiles, cookies or password stores.",
        ),
        (
            "MT5 access is separate and off by default",
            "The Agent does not inspect MT5 account details until you separately enable "
            "read-only MT5 session discovery inside the Agent. That permission is controlled "
            "independently from this device-pairing step.",
        ),
        (
            "What TTL receives",
            "After pairing, TTL receives the supported provider names, bounded installation "
            "application names/publishers/versions, provider and running-instance counts, "
            "readiness states, platform/architecture and Agent health timestamps/status. Local "
            "executable paths and process IDs are used for local verification but are not included "
            "in the inventory projection. If you separately enable MT5 access, the preview may "
            "also include a masked account label, opaque account/installation references, broker "
            "and server names, demo/live environment, currency and connection status. Raw account "
            "numbers, executable paths and process IDs are not included in that projection.",
        ),
        (
            "Credentials and trading",
            "The Agent does not ask for broker passwords, log in to a broker, switch MT5 "
            "accounts, place orders, modify trades, transfer funds or withdraw money.",
        ),
        (
            "Connection and local protection",
            "Activation and Agent traffic use HTTPS/WSS with TLS certificate validation. "
            "The device private key and issued Agent identity are stored locally using "
            "Windows DPAPI for this Windows user.",
        ),
        (
            "Your control",
            "You can cancel before pairing. MT5 access requires a separate affirmative "
            "permission. Exit Agent stops its local runtime and cloud connection.",
        ),
    )

    details_frame = ttk.Frame(disclosure)
    details_frame.pack(fill="both", expand=True)
    disclosure_text = tk.Text(
        details_frame,
        wrap="word",
        height=14,
        borderwidth=0,
        highlightthickness=0,
        padx=8,
        pady=8,
        font=("Segoe UI", 9),
        background="#ffffff",
        foreground="#1f2937",
    )
    disclosure_scroll = ttk.Scrollbar(
        details_frame,
        orient="vertical",
        command=disclosure_text.yview,
    )
    disclosure_text.configure(yscrollcommand=disclosure_scroll.set)
    disclosure_text.pack(side="left", fill="both", expand=True)
    disclosure_scroll.pack(side="right", fill="y")
    disclosure_text.tag_configure("heading", font=("Segoe UI", 9, "bold"), spacing1=5)
    disclosure_text.tag_configure("body", font=("Segoe UI", 9), spacing3=5)
    _insert_disclosure_items(disclosure_text, items)
    disclosure_text.configure(state="disabled")

    ttk.Label(
        outer,
        text=(
            "Publisher check: install TTL Windows Agent only from its official Microsoft "
            "Store listing. Confirm the publisher shown by Microsoft Store before installing. "
            "TTL will never ask you to bypass a Windows security warning."
        ),
        wraplength=600,
        justify="left",
    ).pack(anchor="w", pady=(0, 10))

    consent_var = tk.BooleanVar(value=False)
    status_var = tk.StringVar(value="No activation request has been sent.")
    closed = False
    stop_polling = threading.Event()
    poll_interval_ms = 2500
    poll_in_progress = False
    client: Any | None = http_client
    owns_client = http_client is None
    activation_started = False
    activation_context: dict[str, Any] = {}

    def close_window() -> None:
        nonlocal closed
        closed = True
        stop_polling.set()
        _clear_activation_code_from_clipboard(root, activation_context.get("user_code"))
        try:
            root.destroy()
        except Exception:
            pass

    def schedule_ui(callback: Callable[[], None]) -> None:
        if closed:
            return
        try:
            root.after(0, callback)
        except Exception:
            return

    controls = ttk.Frame(outer)
    controls.pack(fill="x", pady=(4, 0))

    consent_check: Any
    continue_button: Any

    def set_consent_state() -> None:
        continue_button.configure(
            state="normal" if consent_var.get() is True and not activation_started else "disabled"
        )

    consent_check = ttk.Checkbutton(
        outer,
        text="I have reviewed this disclosure and want to continue with device pairing.",
        variable=consent_var,
        command=set_consent_state,
    )
    consent_check.pack(anchor="w", pady=(0, 8))

    ttk.Label(
        outer,
        textvariable=status_var,
        wraplength=600,
        justify="left",
    ).pack(anchor="w", pady=(0, 8))

    def show_retry(message: str) -> None:
        nonlocal activation_started
        if closed:
            return
        activation_started = False
        consent_check.configure(state="normal")
        continue_button.configure(
            state="normal" if consent_var.get() is True else "disabled",
            text="Retry secure pairing" if activation_context else "Continue to secure pairing",
        )
        status_var.set(message)

    def render_pairing_page(expires_at: datetime) -> None:
        nonlocal poll_in_progress
        if closed:
            return
        for widget in outer.winfo_children():
            if widget is not brand:
                try:
                    widget.destroy()
                except Exception:
                    pass

        ttk.Label(
            outer,
            text="Connect this computer to TTL",
            font=("Segoe UI", 19, "bold"),
        ).pack(anchor="w", pady=(12, 6))
        ttk.Label(
            outer,
            text=(
                "Sign in to TTL in your browser, open the intended workspace and MetaTrader 5 "
                "provider connection, then enter this one-time code. Do not share the code "
                "with anyone else."
            ),
            wraplength=600,
            justify="left",
        ).pack(anchor="w", pady=(0, 18))

        code_value = str(activation_context["user_code"])
        code_var = tk.StringVar(value=f"{code_value[:5]} – {code_value[5:]}")
        ttk.Label(
            outer,
            textvariable=code_var,
            font=("Consolas", 29, "bold"),
            anchor="center",
        ).pack(fill="x", pady=8)

        expiry_var = tk.StringVar(value="")
        ttk.Label(outer, textvariable=expiry_var).pack(anchor="center", pady=(0, 12))
        status_var.set("Waiting for you to approve this computer in TTL…")
        ttk.Label(
            outer,
            textvariable=status_var,
            wraplength=600,
            justify="left",
        ).pack(fill="x", pady=(8, 14))

        pairing_controls = ttk.Frame(outer)
        pairing_controls.pack(fill="x", pady=(8, 0))

        def copy_code() -> None:
            try:
                root.clipboard_clear()
                root.clipboard_append(code_value)
                status_var.set("Code copied. Paste it into the MT5 provider connection page in TTL.")
            except Exception:
                status_var.set("Unable to copy the code. You can select and copy it manually.")

        ttk.Button(pairing_controls, text="Copy activation code", command=copy_code).pack(side="left")
        ttk.Button(
            pairing_controls,
            text="Open TTL website",
            command=lambda: webbrowser.open(_TTL_SITE),
        ).pack(side="left", padx=8)
        ttk.Button(pairing_controls, text="Cancel", command=close_window).pack(side="right")

        def update_expiry() -> None:
            if closed:
                return
            remaining = _remaining_seconds(expires_at)
            if remaining <= 0:
                stop_polling.set()
                _clear_activation_code_from_clipboard(root, activation_context.get("user_code"))
                status_var.set("This activation request has expired. Close the window and start again.")
                expiry_var.set("Activation code expired.")
                return
            minutes, seconds = divmod(remaining, 60)
            expiry_var.set(f"Code expires in {minutes}:{seconds:02d}.")
            try:
                root.after(1000, update_expiry)
            except Exception:
                return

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
                _clear_activation_code_from_clipboard(root, activation_context.get("user_code"))
                status_var.set(
                    "This activation request expired or was denied. Close the window and start pairing again."
                )
                expiry_var.set("Activation ended")
            elif kind == "approved" and data is not None:
                agent_id = str(data.get("agent_id") or "").strip()
                if not agent_id:
                    stop_polling.set()
                    status_var.set("TTL returned an incomplete approval. Contact TTL support before retrying.")
                    expiry_var.set("Local setup not completed")
                    return
                try:
                    identity = DeviceIdentity(
                        agent_id=agent_id,
                        access_token=str(activation_context["access_token"]),
                        private_key=activation_context["private_key"],
                        api_base_url=base_url,
                    )
                    identity_store.save(identity)
                except Exception:
                    stop_polling.set()
                    status_var.set(
                        "Approval succeeded, but the protected local identity could not be saved. "
                        "Contact TTL support before retrying."
                    )
                    expiry_var.set("Local setup not completed")
                    return
                stop_polling.set()
                _clear_activation_code_from_clipboard(root, activation_context.get("user_code"))
                status_var.set("Computer connected successfully. Starting the TTL Windows Agent…")
                expiry_var.set("Activation approved")
                try:
                    root.after(900, close_window)
                except Exception:
                    close_window()

        def poll_worker() -> None:
            try:
                if client is None:
                    result = ("unavailable", None)
                else:
                    poll_response = client.post(
                        base_url + _POLL_PATH,
                        json={"device_code": activation_context["device_code"]},
                        headers=_set_no_store_headers(),
                    )
                    if poll_response.status_code == 429:
                        result = ("rate_limited", None)
                    elif poll_response.status_code == 200:
                        response_data = poll_response.json()
                        result = _classify_activation_poll_response(response_data)
                    else:
                        result = ("unavailable", None)
            except (httpx.HTTPError, ValueError, TypeError):
                result = ("unavailable", None)
            if stop_polling.is_set():
                return
            schedule_ui(lambda: apply_poll_result(*result))

        def poll() -> None:
            nonlocal poll_in_progress
            if closed or stop_polling.is_set():
                return
            if _remaining_seconds(expires_at) <= 0:
                stop_polling.set()
                _clear_activation_code_from_clipboard(root, activation_context.get("user_code"))
                status_var.set("This activation request has expired. Close the window and start again.")
                expiry_var.set("Activation expired")
                return
            if not poll_in_progress:
                poll_in_progress = True
                threading.Thread(
                    target=poll_worker,
                    name="TTLWindowsAgentActivationPoll",
                    daemon=True,
                ).start()
            try:
                root.after(poll_interval_ms, poll)
            except Exception:
                return

        update_expiry()
        root.after(500, poll)

    def begin_activation() -> None:
        nonlocal activation_started, client
        if activation_started or consent_var.get() is not True or closed:
            return
        activation_started = True
        consent_check.configure(state="disabled")
        continue_button.configure(state="disabled", text="Preparing secure pairing…")
        status_var.set("Preparing a one-time device authorization request…")

        try:
            private_key, public_key_hex = generate_device_keypair()
            device_code = secrets.token_urlsafe(48)
            user_code = _new_user_code()
            access_token = "ttlwa_dev_" + secrets.token_urlsafe(48)
            request_payload = build_device_authorization_payload(
                device_code=device_code,
                user_code=user_code,
                access_token=access_token,
                public_key_hex=public_key_hex,
                agent_label=agent_label,
                consent_confirmed=consent_var.get() is True,
            )
            if client is None:
                factory = client_factory or httpx.Client
                client = factory(
                    verify=True,
                    timeout=httpx.Timeout(10.0, connect=5.0),
                    follow_redirects=False,
                )
            activation_context.update(
                private_key=private_key,
                device_code=device_code,
                user_code=user_code,
                access_token=access_token,
            )
        except Exception as exc:
            show_retry(str(exc) if isinstance(exc, ActivationError) else "Could not prepare secure device pairing.")
            return

        def request_worker() -> None:
            try:
                response = client.post(
                    base_url + _AUTH_PATH,
                    json=request_payload,
                    headers=_set_no_store_headers(),
                )
                if response.status_code == 429:
                    raise ActivationError("Too many activation attempts. Please retry later.")
                if response.status_code != 201:
                    raise ActivationError("TTL could not start device activation. Check your connection and retry.")
                response_payload = response.json()
                if not isinstance(response_payload, dict):
                    raise ActivationError("TTL returned an invalid activation response.")
                authorization_id = str(response_payload.get("authorization_id") or "").strip()
                if not authorization_id:
                    raise ActivationError("TTL returned an incomplete activation response.")
                expires_at = _parse_authorization_expiry(response_payload.get("expires_at"))
                schedule_ui(lambda: render_pairing_page(expires_at))
            except ActivationError as exc:
                schedule_ui(lambda message=str(exc): show_retry(message))
            except (httpx.HTTPError, ValueError, KeyError, TypeError):
                schedule_ui(lambda: show_retry("TTL device activation could not be started. Check your connection and retry."))

        threading.Thread(
            target=request_worker,
            name="TTLWindowsAgentActivationStart",
            daemon=True,
        ).start()

    continue_button = ttk.Button(
        controls,
        text="Continue to secure pairing",
        command=begin_activation,
        state="disabled",
    )
    continue_button.pack(side="left")
    ttk.Button(controls, text="Cancel", command=close_window).pack(side="right")
    root.protocol("WM_DELETE_WINDOW", close_window)

    try:
        root.mainloop()
    finally:
        closed = True
        stop_polling.set()
        if owns_client and client is not None:
            client.close()

    return identity_store.exists()
