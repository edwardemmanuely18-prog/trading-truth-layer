"""Consent-gated MT5 verification and read-only evidence acquisition.

This module runs only inside the customer's Windows Agent process. It never
accepts or stores broker credentials. Installation/account selectors are the
opaque HMAC references already published in the Agent inventory snapshot.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import math
import os
import re
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import psutil

from .discovery import discover_local_providers
from .inventory import collect_host_inventory
from .inventory_projection import build_inventory_projection
from .mt5_runtime.adapters.mt5_adapter import MT5Adapter, MT5_EVIDENCE_CATEGORIES
from .provider_plugins import configure_mt5_local_session_discovery
from .state import AgentStateStore

_LOGGER = logging.getLogger("ttl_windows_agent.mt5_acquisition")
_MAX_RESULT_BYTES = 3_500_000
_ALLOWED_CATEGORIES = MT5_EVIDENCE_CATEGORIES
_SECRET_KEYS = {"password", "passwd", "secret", "access_token", "refresh_token", "api_key", "token"}
_LOCAL_ID_KEYS = {"login", "broker_account_id", "account_id", "account_number", "accountid", "accountnumber", "user_id"}
_LOCAL_PATH_KEYS = {
    "path", "data_path", "config_path", "executable_path", "terminal_path",
    "installation_directory", "commondata_path", "commondata_directory",
    "common_path", "process_id", "pid",
}


class MT5AcquisitionError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _utc(value: datetime | date) -> str:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            value = value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return datetime.combine(value, datetime.min.time(), tzinfo=timezone.utc).isoformat().replace("+00:00", "Z")


def _json_safe(value: Any, *, account_ref: str | None = None) -> Any:
    """Convert native API values to bounded JSON types while removing secrets/local identity."""
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (datetime, date)):
        return _utc(value)
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for raw_key, item in value.items():
            key = str(raw_key)
            normalized = key.casefold()
            if normalized in _SECRET_KEYS or normalized in _LOCAL_PATH_KEYS:
                continue
            if normalized in _LOCAL_ID_KEYS:
                result[key] = account_ref
                continue
            result[key] = _json_safe(item, account_ref=account_ref)
        return result
    if isinstance(value, (tuple, list)):
        return [_json_safe(item, account_ref=account_ref) for item in value]
    # MetaTrader5 structures are namedtuples; avoid exposing repr() values.
    as_dict = getattr(value, "_asdict", None)
    if callable(as_dict):
        return _json_safe(as_dict(), account_ref=account_ref)
    raise MT5AcquisitionError("mt5_payload_type_unsupported", "MT5 returned an unsupported evidence value.")


def _canonical_sha256(value: Mapping[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _selection_payload(command: Mapping[str, Any]) -> dict[str, Any]:
    payload = command.get("payload")
    if not isinstance(payload, Mapping):
        raise MT5AcquisitionError("mt5_command_payload_invalid", "The MT5 command payload is invalid.")
    provider_key = payload.get("provider_key")
    if provider_key != "mt5":
        raise MT5AcquisitionError("mt5_provider_mismatch", "This command is not for MetaTrader 5.")
    installation_id = payload.get("installation_id")
    account_ref = payload.get("account_ref")
    inventory_sha256 = payload.get("inventory_sha256")
    for name, value in (("installation_id", installation_id), ("account_ref", account_ref), ("inventory_sha256", inventory_sha256)):
        if not isinstance(value, str) or len(value) != 64 or any(char not in "0123456789abcdef" for char in value):
            raise MT5AcquisitionError("mt5_selection_invalid", f"The MT5 {name} is invalid.")
    environment = str(payload.get("environment") or "").lower()
    if environment not in {"demo", "live"}:
        raise MT5AcquisitionError("mt5_environment_invalid", "Choose a Demo or Live MT5 account.")
    categories = payload.get("evidence_categories")
    if (
        not isinstance(categories, list)
        or not categories
        or any(not isinstance(item, str) or item not in _ALLOWED_CATEGORIES for item in categories)
    ):
        raise MT5AcquisitionError("mt5_evidence_scope_invalid", "The requested MT5 evidence scope is invalid.")
    history_days = payload.get("history_days", 30)
    if isinstance(history_days, bool) or not isinstance(history_days, int) or not 1 <= history_days <= 90:
        raise MT5AcquisitionError("mt5_history_window_invalid", "The MT5 history window must be between 1 and 90 days.")
    return {
        "installation_id": installation_id,
        "account_ref": account_ref,
        "inventory_sha256": inventory_sha256,
        "environment": environment,
        "evidence_categories": list(dict.fromkeys(categories)),
        "history_days": history_days,
    }


def _discover_selected_terminal(
    *,
    selection: Mapping[str, Any],
    state_store: AgentStateStore,
) -> tuple[str, str, dict[str, Any]]:
    state = state_store.read() or {}
    if state.get("mt5_read_only_session_discovery_enabled") is not True:
        raise MT5AcquisitionError(
            "mt5_local_consent_required",
            "Enable MT5 read-only session discovery on this Windows computer before running this operation.",
        )
    salt_hex = state.get("inventory_id_salt")
    if not isinstance(salt_hex, str) or len(salt_hex) != 64:
        raise MT5AcquisitionError("mt5_inventory_identity_unavailable", "The Agent installation identity is unavailable. Refresh Agent inventory.")
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError as exc:
        raise MT5AcquisitionError("mt5_inventory_identity_unavailable", "The Agent installation identity is invalid.") from exc

    configure_mt5_local_session_discovery(True)
    host = collect_host_inventory()
    if not host.platform_supported or host.platform_name.casefold() != "windows":
        raise MT5AcquisitionError("mt5_windows_runtime_required", "MT5 acquisition requires the supported Windows Agent runtime.")
    report = discover_local_providers(host)
    provider = next((item for item in report.providers if item.provider_key == "mt5"), None)
    if provider is None or not provider.installed_applications:
        raise MT5AcquisitionError("mt5_installation_not_detected", "The selected MT5 installation is no longer detected. Refresh Agent inventory.")
    if not provider.readiness or provider.readiness.get("status") != "native_session_attached":
        reason = str((provider.readiness or {}).get("reason_code") or "mt5_session_not_attached")
        raise MT5AcquisitionError(reason, "MT5 is installed, but a consented, connected terminal session and account were not confirmed.")

    projection = build_inventory_projection(report, state_store)
    projected_provider = next((item for item in projection.get("providers", []) if item.get("provider_key") == "mt5"), None)
    if not isinstance(projected_provider, dict):
        raise MT5AcquisitionError("mt5_inventory_invalid", "The current MT5 Agent inventory could not be validated.")
    installation = next(
        (item for item in projected_provider.get("installations", []) if item.get("installation_id") == selection["installation_id"]),
        None,
    )
    if not isinstance(installation, dict):
        raise MT5AcquisitionError("mt5_installation_changed", "The selected MT5 installation changed. Reload the Agent inventory and select it again.")

    selected_snapshot = None
    executable = None
    projected_accounts = projected_provider.get("accounts", [])
    if not isinstance(projected_accounts, list):
        projected_accounts = []

    # Recompute the selected opaque account reference for each currently
    # discovered local account, scoped to the exact installation selected in
    # the UI. Never select the first account from an arbitrary MT5 terminal.
    for account in provider.provider_accounts:
        raw_account_id = str(getattr(account, "account_id", "") or "")
        account_executable = str(getattr(account, "installation_identity", "") or "").strip()
        if not raw_account_id or not account_executable:
            continue
        normalized_executable = account_executable.casefold().replace("/", "\\")
        matching_apps = [
            app for app in provider.installed_applications
            if app.install_location
            and (
                normalized_executable == str(app.install_location).strip().casefold().replace("/", "\\").rstrip("\\")
                or normalized_executable.startswith(
                    str(app.install_location).strip().casefold().replace("/", "\\").rstrip("\\") + "\\"
                )
            )
        ]
        if not matching_apps:
            continue
        app = max(
            matching_apps,
            key=lambda candidate: len(str(candidate.install_location or "")),
        )
        identity_material = "\0".join((
            "mt5",
            app.display_name.strip().casefold(),
            (app.publisher or "").strip().casefold(),
            (app.install_location or "").strip().casefold().replace("/", "\\").rstrip("\\"),
        )).encode("utf-8")
        candidate_installation_ref = hmac.new(salt, identity_material, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(candidate_installation_ref, str(selection["installation_id"])):
            continue
        account_material = (
            "mt5" + "\0" + candidate_installation_ref + "\0" + raw_account_id
        ).encode("utf-8")
        candidate_account_ref = hmac.new(salt, account_material, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(candidate_account_ref, str(selection["account_ref"])):
            continue
        projected_match = next((
            item for item in projected_accounts
            if isinstance(item, dict)
            and item.get("account_ref") == selection["account_ref"]
            and item.get("installation_ref") == selection["installation_id"]
        ), None)
        if projected_match is None:
            continue
        selected_snapshot = account
        executable = account_executable
        break

    if selected_snapshot is None or executable is None:
        raise MT5AcquisitionError(
            "mt5_account_installation_mismatch",
            "The selected account is no longer associated with the selected MT5 installation. Refresh inventory and select both again.",
        )
    if Path(executable).name.casefold() not in {"terminal64.exe", "terminal.exe"}:
        raise MT5AcquisitionError("mt5_terminal_identity_invalid", "The selected MT5 terminal identity is invalid.")

    if selected_snapshot.connection_state != "connected":
        raise MT5AcquisitionError("mt5_terminal_disconnected", "The selected MT5 trading account is not connected.")
    if selected_snapshot.environment not in {"unknown", selection["environment"]}:
        raise MT5AcquisitionError("mt5_environment_mismatch", "The running MT5 account environment does not match the selected Demo or Live connection.")

    # Verify that the same process still owns the selected executable immediately
    # before initializing the terminal API. This closes the discovery/attach race.
    matching_process = None
    for process in provider.running_instances:
        if str(process.executable_path or "").casefold() != executable.casefold():
            continue
        try:
            if str(psutil.Process(process.process_id).exe()).casefold() == executable.casefold():
                matching_process = process
                break
        except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError):
            continue
    if matching_process is None or not Path(executable).is_file():
        raise MT5AcquisitionError("mt5_terminal_not_running", "The selected MT5 terminal process is no longer running. Start it and refresh inventory.")

    return executable, str(selected_snapshot.account_id), {
        "account_ref": str(selection["account_ref"]),
        "account_label": selected_snapshot.account_label,
        "broker_name": selected_snapshot.broker_name,
        "server_name": selected_snapshot.server_name,
        "environment": selected_snapshot.environment,
        "currency": selected_snapshot.currency,
        "terminal_version": None,
    }


_ACCOUNT_LABEL_RE = re.compile(r"^Account ••••[A-Za-z0-9]{0,4}$")


def _apply_selected_account_identity(
    evidence_payload: dict[str, Any],
    *,
    account_ref: str,
    account_label: str,
    account_selected: bool,
) -> None:
    """Project only the opaque account ref and safe display label into evidence.

    MT5's native account owner/name is private display data. The canonical
    Account Evidence contract requires a name, so use the already-masked
    inventory label rather than dropping the field or forwarding the native
    account name.
    """
    if not account_selected:
        evidence_payload.pop("account", None)
        return

    account_payload = evidence_payload.get("account")
    if not isinstance(account_payload, dict):
        raise MT5AcquisitionError(
            "mt5_account_evidence_missing",
            "The selected MT5 account evidence was not returned by the terminal.",
        )

    safe_label = str(account_label or "").strip()
    if not _ACCOUNT_LABEL_RE.fullmatch(safe_label):
        raise MT5AcquisitionError(
            "mt5_account_label_invalid",
            "The selected MT5 account does not have a valid masked display label.",
        )

    account_payload["login"] = account_ref
    account_payload["broker_account_id"] = account_ref
    account_payload["account_name"] = safe_label
    account_payload.pop("account_number", None)
    account_payload.pop("account_id", None)


def execute_mt5_agent_command(command: Mapping[str, Any], state_store: AgentStateStore) -> dict[str, Any]:
    """Execute one server-authorized MT5 verify/acquire command on the local terminal."""
    command_type = str(command.get("command_type") or "")
    if command_type not in {"mt5.verify", "mt5.acquire"}:
        raise MT5AcquisitionError("agent_command_unsupported", "The Agent command is not supported by this version.")
    selection = _selection_payload(command)
    executable, expected_account_id, account_metadata = _discover_selected_terminal(selection=selection, state_store=state_store)
    adapter = MT5Adapter(
        path=executable,
        history_days=int(selection["history_days"]),
        evidence_categories=set(selection["evidence_categories"]),
    )
    initialized = False
    try:
        adapter.connect()
        initialized = True
        # Confirm the process still maps to the selected executable after SDK
        # initialization. Never perform login() or any order/command operation.
        try:
            observed = str(psutil.Process(next(
                item.process_id for item in collect_host_inventory().running_processes
                if str(item.executable_path or "").casefold() == executable.casefold()
            )).exe())
        except (StopIteration, psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess, OSError) as exc:
            raise MT5AcquisitionError("mt5_terminal_identity_changed", "The MT5 terminal process changed during verification.") from exc
        if observed.casefold() != executable.casefold():
            raise MT5AcquisitionError("mt5_terminal_identity_changed", "The MT5 terminal process changed during verification.")
        snapshot = adapter.get_verification_snapshot()
        if not snapshot.connected or str(snapshot.account_id or "") != expected_account_id:
            raise MT5AcquisitionError("mt5_account_verification_failed", "The running MT5 terminal did not match the selected account.")
        if command_type == "mt5.verify":
            return {
                "success": True,
                "operation": "verify",
                "verified": True,
                "account_ref": selection["account_ref"],
                "account_label": account_metadata["account_label"],
                "broker_name": account_metadata["broker_name"],
                "server_name": account_metadata["server_name"],
                "environment": account_metadata["environment"],
                "currency": account_metadata["currency"],
                "terminal_version": snapshot.terminal_version,
                "checks": [
                    {"name": "agent_consent", "passed": True},
                    {"name": "installation_identity", "passed": True},
                    {"name": "native_session_attached", "passed": True},
                    {"name": "selected_account_match", "passed": True},
                    {"name": "provider_environment", "passed": True},
                ],
            }

        evidence_payload = _json_safe(adapter.acquire(), account_ref=selection["account_ref"])
        if not isinstance(evidence_payload, dict):
            raise MT5AcquisitionError("mt5_evidence_payload_invalid", "The MT5 adapter returned an invalid evidence package.")
        # This is trusted connection context from the authorized selection,
        # not inferred provider account data. The canonical translator uses it
        # only when native MT5 trade-mode metadata is unavailable.
        evidence_payload["connection_context"] = {
            "environment": selection["environment"],
            "account_ref": selection["account_ref"],
        }
        _apply_selected_account_identity(
            evidence_payload,
            account_ref=selection["account_ref"],
            account_label=str(account_metadata.get("account_label") or ""),
            account_selected="account" in selection["evidence_categories"],
        )
        encoded = json.dumps(evidence_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        if len(encoded) > _MAX_RESULT_BYTES:
            raise MT5AcquisitionError("mt5_evidence_payload_too_large", "The MT5 evidence result exceeds the secure Agent transport limit. Reduce the evidence scope or history window.")
        return {
            "success": True,
            "operation": "acquire",
            "verified": True,
            "account_ref": selection["account_ref"],
            "account_label": account_metadata["account_label"],
            "evidence_sha256": hashlib.sha256(encoded).hexdigest(),
            "evidence_bytes": len(encoded),
            "evidence_payload": evidence_payload,
        }
    finally:
        if initialized:
            try:
                adapter.disconnect()
            except Exception:
                _LOGGER.warning("MT5 local runtime shutdown failed; error_type=%s", "SHUTDOWN_ERROR")
