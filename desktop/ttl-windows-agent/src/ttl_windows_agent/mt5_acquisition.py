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
    history_since = None
    raw_history_since = payload.get("history_since")
    if raw_history_since is not None:
        if not isinstance(raw_history_since, str) or not raw_history_since.strip():
            raise MT5AcquisitionError(
                "mt5_incremental_checkpoint_invalid",
                "The MT5 incremental checkpoint must be an ISO-8601 timestamp with an explicit UTC offset.",
            )
        try:
            parsed_history_since = datetime.fromisoformat(raw_history_since.strip().replace("Z", "+00:00"))
            if parsed_history_since.tzinfo is None or parsed_history_since.utcoffset() is None:
                raise ValueError("timezone required")
            parsed_history_since = parsed_history_since.astimezone(timezone.utc)
            if parsed_history_since >= datetime.now(timezone.utc):
                raise ValueError("checkpoint is not in the past")
            history_since = parsed_history_since.isoformat().replace("+00:00", "Z")
        except ValueError:
            raise MT5AcquisitionError(
                "mt5_incremental_checkpoint_invalid",
                "The MT5 incremental checkpoint must be a valid past ISO-8601 timestamp with an explicit UTC offset.",
            ) from None
    return {
        "installation_id": installation_id,
        "account_ref": account_ref,
        "inventory_sha256": inventory_sha256,
        "environment": environment,
        "evidence_categories": list(dict.fromkeys(categories)),
        "history_days": history_days,
        "history_since": history_since,
    }


def _discover_mt5_inventory(
    *,
    state_store: AgentStateStore,
) -> tuple[dict[str, Any], Any, Any, bytes, str]:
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
    projected_provider = next(
        (item for item in projection.get("providers", []) if item.get("provider_key") == "mt5"),
        None,
    )
    if not isinstance(projected_provider, dict):
        raise MT5AcquisitionError("mt5_inventory_invalid", "The current MT5 Agent inventory could not be validated.")
    # Use the exact inventory snapshot acknowledged by TTL. A new discovery
    # projection has a new timestamp and must not create a new fingerprint
    # every time a queued connector command is executed.
    last_projection = state.get("last_inventory_projection")
    last_inventory_sha256 = str(state.get("last_inventory_sha256") or "")
    if not isinstance(last_projection, dict) or (
        len(last_inventory_sha256) != 64
        or any(character not in "0123456789abcdef" for character in last_inventory_sha256)
    ):
        raise MT5AcquisitionError(
            "mt5_inventory_snapshot_not_published",
            "Refresh and acknowledge the Agent inventory before executing MT5 connector commands.",
        )
    encoded_last_inventory = json.dumps(
        last_projection,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    computed_last_hash = hashlib.sha256(encoded_last_inventory).hexdigest()
    if not hmac.compare_digest(computed_last_hash, last_inventory_sha256):
        raise MT5AcquisitionError(
            "mt5_inventory_snapshot_invalid",
            "The acknowledged Agent inventory snapshot failed its integrity check.",
        )
    last_provider = next(
        (
            item for item in last_projection.get("providers", [])
            if isinstance(item, dict) and item.get("provider_key") == "mt5"
        ),
        None,
    )
    if not isinstance(last_provider, dict):
        raise MT5AcquisitionError(
            "mt5_inventory_snapshot_invalid",
            "The acknowledged Agent inventory contains no MT5 provider record.",
        )
    current_installations = {
        str(item.get("installation_id"))
        for item in projected_provider.get("installations", [])
        if isinstance(item, dict)
    }
    acknowledged_installations = {
        str(item.get("installation_id"))
        for item in last_provider.get("installations", [])
        if isinstance(item, dict)
    }
    current_accounts = {
        (str(item.get("account_ref")), str(item.get("installation_ref")))
        for item in projected_provider.get("accounts", [])
        if isinstance(item, dict)
    }
    acknowledged_accounts = {
        (str(item.get("account_ref")), str(item.get("installation_ref")))
        for item in last_provider.get("accounts", [])
        if isinstance(item, dict)
    }
    if (
        not current_installations.issubset(acknowledged_installations)
        or not current_accounts.issubset(acknowledged_accounts)
    ):
        raise MT5AcquisitionError(
            "mt5_inventory_changed",
            "MT5 installations or accounts changed after the last acknowledged Agent inventory. Refresh and approve the current inventory again.",
        )
    return projected_provider, provider, report, salt, last_inventory_sha256


def _discover_selected_terminal(
    *,
    selection: Mapping[str, Any],
    state_store: AgentStateStore,
) -> tuple[str, str, dict[str, Any]]:
    projected_provider, provider, _report, salt, inventory_sha256 = _discover_mt5_inventory(
        state_store=state_store,
    )
    if not hmac.compare_digest(inventory_sha256, str(selection.get("inventory_sha256") or "")):
        raise MT5AcquisitionError(
            "mt5_inventory_changed",
            "MT5 Agent inventory changed after the account was approved. Refresh discovery and finalize the current account again.",
        )
    state = state_store.read() or {}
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


def execute_mt5_agent_command(command: Mapping[str, Any], state_store: AgentStateStore) -> dict[str, Any]:
    """Execute one server-authorized MT5 verify/acquire command on the local terminal."""
    command_type = str(command.get("command_type") or "")
    if command_type not in {"mt5.verify", "mt5.acquire"}:
        raise MT5AcquisitionError("agent_command_unsupported", "The Agent command is not supported by this version.")
    selection = _selection_payload(command)
    executable, expected_account_id, account_metadata = _discover_selected_terminal(selection=selection, state_store=state_store)
    history_since = (
        datetime.fromisoformat(str(selection["history_since"]).replace("Z", "+00:00"))
        if selection.get("history_since") else None
    )
    adapter = MT5Adapter(
        path=executable,
        history_days=int(selection["history_days"]),
        evidence_categories=set(selection["evidence_categories"]),
        history_since=history_since,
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
        sync_window = evidence_payload.pop("_ttl_sync_window", None)
        if (
            not isinstance(sync_window, dict)
            or not isinstance(sync_window.get("start_at"), str)
            or not isinstance(sync_window.get("end_at"), str)
        ):
            raise MT5AcquisitionError(
                "mt5_sync_window_missing",
                "The MT5 adapter did not return a valid synchronization time window.",
            )
        # This is trusted connection context from the authorized selection,
        # not inferred provider account data. The canonical translator uses it
        # only when native MT5 trade-mode metadata is unavailable.
        evidence_payload["connection_context"] = {
            "environment": selection["environment"],
            "account_ref": selection["account_ref"],
        }
        account_payload = evidence_payload.get("account")
        if "account" in selection["evidence_categories"] and isinstance(account_payload, dict):
            # The adapter's canonical normalizer renames MT5's native login to
            # broker_account_id. Both forms must contain only the HMAC ref.
            account_payload["login"] = selection["account_ref"]
            account_payload["broker_account_id"] = selection["account_ref"]
            account_payload.pop("account_number", None)
            account_payload.pop("account_id", None)
            # The account owner's display name is not part of the selected
            # pseudonymous account evidence contract.
            account_payload.pop("account_name", None)
        else:
            evidence_payload.pop("account", None)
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
            "sync_window": sync_window,
        }
    finally:
        if initialized:
            try:
                adapter.disconnect()
            except Exception:
                _LOGGER.warning("MT5 local runtime shutdown failed; error_type=%s", "SHUTDOWN_ERROR")


def _mt5_records_from_evidence_payload(
    payload: Mapping[str, Any],
    *,
    environment: str,
    maximum_records: int = 500,
) -> list[dict[str, Any]]:
    """Translate consented MT5 acquisition output into the strict native UEA record envelope."""
    if not isinstance(payload, Mapping):
        raise MT5AcquisitionError("mt5_evidence_payload_invalid", "MT5 returned an invalid evidence package.")

    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    account = payload.get("account") if isinstance(payload.get("account"), Mapping) else {}
    financial = payload.get("financial") if isinstance(payload.get("financial"), Mapping) else {}
    records: list[dict[str, Any]] = []

    def _number(source: Mapping[str, Any], *keys: str) -> float | None:
        for key in keys:
            value = source.get(key)
            if isinstance(value, bool) or value is None:
                continue
            try:
                result = float(value)
            except (TypeError, ValueError):
                continue
            if math.isfinite(result):
                return result
        return None

    def _text(source: Mapping[str, Any], *keys: str) -> str | None:
        for key in keys:
            value = source.get(key)
            if value is not None and str(value).strip():
                return str(value).strip()[:256]
        return None

    def _timestamp(source: Mapping[str, Any], *keys: str) -> str:
        for key in keys:
            value = source.get(key)
            if isinstance(value, str) and value.strip():
                try:
                    parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
                except ValueError as exc:
                    raise MT5AcquisitionError(
                        "mt5_event_timestamp_invalid",
                        f"MT5 evidence field '{key}' contains an invalid timestamp.",
                    ) from exc
                if parsed.tzinfo is None or parsed.utcoffset() is None:
                    raise MT5AcquisitionError(
                        "mt5_event_timestamp_timezone_missing",
                        f"MT5 evidence field '{key}' must include an explicit timezone.",
                    )
                return _utc(parsed)
        raise MT5AcquisitionError(
            "mt5_event_timestamp_missing",
            f"MT5 evidence is missing its provider event timestamp ({', '.join(keys)}).",
        )

    def _append(
        evidence_type: str,
        *,
        provider_ids: Mapping[str, Any] | None = None,
        instrument: Mapping[str, Any] | None = None,
        trading: Mapping[str, Any] | None = None,
        timing: Mapping[str, Any] | None = None,
        raw_payload: Mapping[str, Any] | None = None,
        custom_fields: Mapping[str, Any] | None = None,
        tags: list[str] | None = None,
    ) -> None:
        record = {
            "evidence_type": evidence_type,
            "status": "NEW",
            "provider_ids": dict(provider_ids or {}),
            "instrument": dict(instrument or {}),
            "trading": dict(trading or {}),
            "timing": {"observed_at": now, **dict(timing or {})},
            "raw_payload": _json_safe(dict(raw_payload or {}), account_ref=None),
            "custom_fields": dict(custom_fields or {}),
            "tags": list(tags or ["native", "mt5"]),
        }
        records.append(record)
        if len(records) > maximum_records:
            raise MT5AcquisitionError(
                "mt5_native_evidence_record_limit",
                f"MT5 returned more than {maximum_records} normalized evidence records. Narrow the evidence scope or history window.",
            )

    # One account anchor per completed command ensures each batch remains
    # explicitly tied to the opaque account selected in the enrollment.
    if account or financial:
        account_trading: dict[str, Any] = {}
        for key in ("balance", "equity", "margin", "margin_free", "margin_level", "leverage"):
            value = _number(account, key)
            if value is not None:
                mapped = {
                    "margin_free": "free_margin",
                    "margin_level": "margin_level",
                }.get(key, key)
                if mapped in {
                    "balance", "equity", "margin", "free_margin", "margin_level", "leverage"
                }:
                    account_trading[mapped] = value
        _append(
            "ACCOUNT",
            instrument={},
            trading=account_trading,
            raw_payload={"account": account, "financial": financial},
        )

    financial_types = (
        ("BALANCE", "balance", ("balance", "current_balance")),
        ("EQUITY", "equity", ("equity", "current_equity")),
        ("MARGIN", "margin", ("margin", "used_margin")),
        ("BUYING_POWER", "buying_power", ("buying_power", "margin_free", "available_margin")),
    )
    for evidence_type, canonical_key, keys in financial_types:
        value = _number(financial, *keys)
        if value is None:
            value = _number(account, *keys)
        if value is not None:
            _append(
                evidence_type,
                trading={canonical_key: value, "currency": _text(account, "currency")},
                raw_payload={"value": value, "currency": _text(account, "currency")},
            )

    for order in payload.get("orders") or []:
        if not isinstance(order, Mapping):
            continue
        order_id = _text(order, "order_id", "ticket_id", "ticket")
        if not order_id:
            raise MT5AcquisitionError("mt5_order_identifier_missing", "MT5 returned an order without a provider order identifier.")
        _append(
            "ORDER",
            provider_ids={"order_id": order_id},
            instrument={"symbol": _text(order, "symbol")},
            trading={
                key: value for key, value in {
                    "side": _text(order, "side"),
                    "status": _text(order, "status", "order_type"),
                    "volume": _number(order, "volume_initial", "volume_current", "volume"),
                    "limit_price": _number(order, "price_open"),
                    "stop_price": _number(order, "price_stoplimit"),
                    "stop_loss": _number(order, "stop_loss"),
                    "take_profit": _number(order, "take_profit"),
                }.items() if value is not None
            },
            timing={"created_at": _timestamp(order, "time", "time_done")},
            raw_payload=order,
            custom_fields={"order_type": _text(order, "order_type")},
        )

    for deal in payload.get("deals") or []:
        if not isinstance(deal, Mapping):
            continue
        deal_id = _text(deal, "deal_id", "ticket_id", "ticket")
        if not deal_id:
            raise MT5AcquisitionError("mt5_deal_identifier_missing", "MT5 returned a deal without a provider deal identifier.")
        provider_ids = {"deal_id": deal_id}
        order_id = _text(deal, "order_id")
        if order_id:
            provider_ids["order_id"] = order_id
        trading = {
            key: value for key, value in {
                "side": _text(deal, "side"),
                "volume": _number(deal, "volume"),
                "entry_price": _number(deal, "price"),
                "profit": _number(deal, "profit"),
                "realized_pnl": _number(deal, "realized_pnl", "profit"),
                "commission": _number(deal, "commission"),
                "swap": _number(deal, "swap"),
                "fees": _number(deal, "fee"),
                "currency": _text(account, "currency"),
            }.items() if value is not None
        }
        _append(
            "DEAL",
            provider_ids=provider_ids,
            instrument={"symbol": _text(deal, "symbol")},
            trading=trading,
            timing={"executed_at": _timestamp(deal, "deal_time", "time")},
            raw_payload=deal,
            custom_fields={"transaction_type": _text(deal, "deal_type")},
        )

    for position in payload.get("positions") or []:
        if not isinstance(position, Mapping):
            continue
        position_id = _text(position, "position_id", "ticket_id")
        if not position_id:
            raise MT5AcquisitionError("mt5_position_identifier_missing", "MT5 returned a position without a provider position identifier.")
        timing = {
            "opened_at": _timestamp(position, "time"),
            "modified_at": _timestamp(position, "time_update", "time"),
        }
        _append(
            "POSITION",
            provider_ids={"position_id": position_id},
            instrument={"symbol": _text(position, "symbol")},
            trading={
                key: value for key, value in {
                    "side": _text(position, "side"),
                    "position_status": _text(position, "position_status") or "OPEN",
                    "volume": _number(position, "volume"),
                    "entry_price": _number(position, "open_price"),
                    "current_price": _number(position, "current_price"),
                    "stop_loss": _number(position, "stop_loss"),
                    "take_profit": _number(position, "take_profit"),
                    "unrealized_pnl": _number(position, "unrealized_pnl"),
                    "swap": _number(position, "overnight_swap"),
                }.items() if value is not None
            },
            timing=timing,
            raw_payload=position,
        )

    for history_order in payload.get("history") or []:
        if not isinstance(history_order, Mapping):
            continue
        history_id = _text(history_order, "order_id", "ticket_id", "ticket")
        if not history_id:
            continue
        _append(
            "HISTORY",
            provider_ids={"order_id": history_id},
            instrument={"symbol": _text(history_order, "symbol")},
            trading={
                key: value for key, value in {
                    "status": _text(history_order, "status", "state"),
                    "volume": _number(history_order, "volume_initial", "volume_current", "volume"),
                    "side": _text(history_order, "side", "order_type"),
                }.items() if value is not None
            },
            timing={"created_at": _timestamp(history_order, "time_setup", "time", "time_done")},
            raw_payload=history_order,
        )

    for symbol in payload.get("symbols") or []:
        if not isinstance(symbol, Mapping):
            continue
        name = _text(symbol, "name", "symbol")
        if not name:
            continue
        _append(
            "SYMBOL",
            provider_ids={"external_id": name},
            instrument={
                key: value for key, value in {
                    "symbol": name,
                    "asset_class": _text(symbol, "path"),
                    "market": _text(symbol, "description"),
                    "contract_size": _number(symbol, "trade_contract_size"),
                    "point_size": _number(symbol, "point"),
                }.items() if value is not None
            },
            raw_payload=symbol,
        )

    for price in payload.get("prices") or []:
        if not isinstance(price, Mapping):
            continue
        symbol = _text(price, "name", "symbol")
        if not symbol:
            continue
        current_price = _number(price, "last", "bid", "ask")
        trading = {"current_price": current_price} if current_price is not None else {}
        _append(
            "PRICE",
            provider_ids={"external_id": f"{symbol}:{_timestamp(price, 'time')}"},
            instrument={"symbol": symbol},
            trading=trading,
            timing={"observed_at": _timestamp(price, "time")},
            raw_payload=price,
        )

    encoded = json.dumps(records, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(encoded) > 235_000:
        raise MT5AcquisitionError(
            "mt5_native_evidence_payload_too_large",
            "The normalized MT5 evidence package exceeds the secure 256 KB connector command limit. Narrow the evidence scope or history window.",
        )
    return records


def _discover_mt5_connector_accounts(
    *,
    payload: Mapping[str, Any],
    state_store: AgentStateStore,
) -> dict[str, Any]:
    environment = str(payload.get("environment") or "").strip().lower()
    if environment not in {"demo", "live"}:
        raise MT5AcquisitionError("mt5_environment_invalid", "The enrollment environment must be Demo or Live.")

    projected_provider, provider, _report, salt, inventory_sha256 = _discover_mt5_inventory(
        state_store=state_store,
    )
    installations = projected_provider.get("installations", [])
    projected_accounts = projected_provider.get("accounts", [])
    if not isinstance(installations, list) or not isinstance(projected_accounts, list):
        raise MT5AcquisitionError("mt5_inventory_invalid", "The projected MT5 inventory is malformed.")

    installation_refs = {
        str(item.get("installation_id")) for item in installations
        if isinstance(item, Mapping) and isinstance(item.get("installation_id"), str)
    }
    visible_refs = {
        (str(item.get("account_ref")), str(item.get("installation_ref")))
        for item in projected_accounts
        if isinstance(item, Mapping)
    }
    installation_identities: list[tuple[str, str]] = []
    for application in provider.installed_applications:
        normalized_path = (application.install_location or "").strip().casefold().replace("/", "\\").rstrip("\\")
        material = "\0".join((
            "mt5",
            application.display_name.strip().casefold(),
            (application.publisher or "").strip().casefold(),
            normalized_path,
        )).encode("utf-8")
        installation_ref = hmac.new(salt, material, hashlib.sha256).hexdigest()
        if normalized_path and installation_ref in installation_refs:
            installation_identities.append((normalized_path, installation_ref))

    accounts: list[dict[str, Any]] = []
    requested_environment = environment
    for account in provider.provider_accounts:
        raw_account_id = str(getattr(account, "account_id", "") or "").strip()
        source_path = str(getattr(account, "installation_identity", "") or "").casefold().replace("/", "\\").rstrip("\\")
        if not raw_account_id or not source_path:
            continue
        matching = [
            installation_ref for path, installation_ref in installation_identities
            if source_path == path or source_path.startswith(path + "\\")
        ]
        installation_ref = max(
            ((len(path), reference) for path, reference in installation_identities
             if source_path == path or source_path.startswith(path + "\\")),
            default=(0, ""),
        )[1]
        if not installation_ref or not matching:
            continue
        account_ref = hmac.new(
            salt,
            ("mt5" + "\0" + installation_ref + "\0" + raw_account_id).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if (account_ref, installation_ref) not in visible_refs:
            continue
        account_environment = str(getattr(account, "environment", "unknown") or "unknown").lower()
        connection_state = str(getattr(account, "connection_state", "unknown") or "unknown").lower()
        accounts.append({
            "account_id": raw_account_id,
            "agent_account_ref": account_ref,
            "agent_installation_ref": installation_ref,
            "agent_inventory_sha256": inventory_sha256,
            "account_name": str(getattr(account, "account_label", "MT5 account"))[:64],
            "account_type": "MetaTrader 5",
            "currency": getattr(account, "currency", None),
            "status": connection_state,
            "environment": account_environment,
            "eligible": connection_state == "connected" and account_environment == requested_environment,
        })
        if len(accounts) > 500:
            raise MT5AcquisitionError("mt5_account_limit", "MT5 returned more than 500 visible accounts.")
    if not accounts:
        raise MT5AcquisitionError(
            "mt5_account_discovery_empty",
            "No MT5 account could be tied to the current Agent installation inventory.",
        )
    return {
        "success": True,
        "accounts": accounts,
        "inventory_sha256": inventory_sha256,
        "observed_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }


def execute_mt5_connector_command(
    command: Mapping[str, Any],
    state_store: AgentStateStore,
) -> dict[str, Any]:
    """Execute only bounded, read-only MT5 connector command types."""
    command_type = str(command.get("command_type") or "")
    payload = command.get("payload")
    if not isinstance(payload, Mapping):
        raise MT5AcquisitionError("mt5_command_payload_invalid", "The MT5 connector command payload is invalid.")

    if command_type == "discover_accounts":
        return _discover_mt5_connector_accounts(payload=payload, state_store=state_store)

    if command_type not in {"verify_connection", "synchronize_history", "synchronize_incremental"}:
        raise MT5AcquisitionError("agent_command_unsupported", "The MT5 connector command is not supported.")

    legacy_type = "mt5.verify" if command_type == "verify_connection" else "mt5.acquire"
    result = execute_mt5_agent_command(
        {"command_type": legacy_type, "payload": dict(payload)},
        state_store,
    )
    if not result.get("success"):
        return result
    if command_type == "verify_connection":
        return {
            "success": True,
            "verified": True,
            "connector_provider": "mt5",
            "account_ref": payload.get("account_ref"),
            "checks": result.get("checks", []),
            "environment": result.get("environment"),
        }

    evidence_payload = result.get("evidence_payload")
    records = _mt5_records_from_evidence_payload(
        evidence_payload if isinstance(evidence_payload, Mapping) else {},
        environment=str(payload.get("environment") or "demo"),
    )
    return {
        "success": True,
        "verified": True,
        "provider_key": "mt5",
        "account_ref": payload.get("account_ref"),
        "records": records,
        "sync_window": result.get("sync_window"),
        "records_sha256": hashlib.sha256(
            json.dumps(records, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        ).hexdigest(),
    }



