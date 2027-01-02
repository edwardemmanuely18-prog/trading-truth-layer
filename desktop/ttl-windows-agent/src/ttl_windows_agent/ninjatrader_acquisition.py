"""Bounded, read-only NinjaTrader connector command executor for the Windows Agent.

The AddOn is accessed only through its authenticated loopback API. Account
identifiers stay in local memory until the existing connector service encrypts
them during discovery completion. Historical sync is deliberately rejected
until the vendor-native historical API has been implemented and certified.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import Any, Mapping

from .discovery import discover_local_providers
from .inventory import collect_host_inventory
from .inventory_projection import _account_installation_ref
from .state import AgentStateStore


_HEX_64 = re.compile(r"^[0-9a-f]{64}$")
_SUPPORTED_COMMANDS = {
    "discover_accounts",
    "verify_connection",
    "synchronize_history",
    "synchronize_incremental",
}


class NinjaTraderAcquisitionError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def _fresh_discovery_report():
    inventory = collect_host_inventory()
    if not inventory.platform_supported:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_windows_required",
            "NinjaTrader acquisition is supported only by the Windows Agent.",
        )
    return discover_local_providers(inventory)


def _inventory_sha256(inventory: Mapping[str, Any]) -> str:
    canonical = json.dumps(
        inventory,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _opaque_reference(value: Any, *, field_name: str) -> str:
    candidate = str(value or "").strip()
    if not _HEX_64.fullmatch(candidate):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_selection_invalid",
            f"The server-authorized NinjaTrader {field_name} reference is invalid.",
        )
    return candidate


def _uploaded_ninjatrader_inventory(
    state_store: AgentStateStore,
    expected_sha256: str | None = None,
) -> tuple[dict[str, Any], str]:
    state = state_store.read() or {}
    inventory = state.get("last_inventory_projection")
    if not isinstance(inventory, dict):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_unavailable",
            "The Agent has not published a desktop inventory. Refresh discovery and retry.",
        )
    digest = _inventory_sha256(inventory)
    stored_digest = str(state.get("last_inventory_sha256") or "")
    if not hmac.compare_digest(digest, stored_digest):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_not_acknowledged",
            "The current desktop inventory has not been acknowledged by TTL. Keep the Agent online and retry.",
        )
    if expected_sha256 is not None and not hmac.compare_digest(digest, expected_sha256):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_changed",
            "The selected account refers to a different Agent inventory. Refresh discovery and select the account again.",
        )
    providers = inventory.get("providers")
    if not isinstance(providers, list):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_invalid",
            "The acknowledged desktop inventory is malformed.",
        )
    selected = next(
        (item for item in providers if isinstance(item, dict) and item.get("provider_key") == "ninjatrader"),
        None,
    )
    if selected is None:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_missing_provider",
            "NinjaTrader is not present in the acknowledged desktop inventory.",
        )
    return selected, digest


def _current_account_bindings(
    report: Any,
    state_store: AgentStateStore,
    *,
    expected_inventory_sha256: str | None = None,
    expected_environment: str | None = None,
) -> tuple[list[dict[str, Any]], str, dict[str, Any]]:
    uploaded_provider, digest = _uploaded_ninjatrader_inventory(
        state_store,
        expected_sha256=expected_inventory_sha256,
    )
    providers = getattr(report, "providers", ())
    provider = next(
        (item for item in providers if getattr(item, "provider_key", None) == "ninjatrader"),
        None,
    )
    if provider is None:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_provider_not_discovered",
            "NinjaTrader was not found by the current local discovery scan.",
        )
    if len(getattr(provider, "running_instances", ())) != 1:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_terminal_scope_ambiguous",
            "Exactly one running NinjaTrader terminal is required. Multiple or unassociated terminals are not supported.",
        )
    readiness = dict(getattr(provider, "readiness", None) or {})
    if readiness.get("status") != "local_bridge_healthy":
        raise NinjaTraderAcquisitionError(
            "ninjatrader_addon_unavailable",
            "The authenticated NinjaTrader AddOn is not ready. Start NinjaTrader, load the TTL AddOn and retry.",
        )

    state = state_store.read() or {}
    salt_hex = state.get("inventory_id_salt")
    if not isinstance(salt_hex, str) or not _HEX_64.fullmatch(salt_hex):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_salt_unavailable",
            "The Agent inventory identity is unavailable. Run discovery again before pairing.",
        )
    salt = bytes.fromhex(salt_hex)

    installation_identities: list[tuple[str, str]] = []
    seen_installations: set[str] = set()
    for application in getattr(provider, "installed_applications", ())[:25]:
        normalized_path = (
            (getattr(application, "install_location", None) or "")
            .strip()
            .casefold()
            .replace("/", "\\")
            .rstrip("\\")
        )
        identity_material = "\0".join((
            "ninjatrader",
            str(getattr(application, "display_name", "")).strip().casefold(),
            str(getattr(application, "publisher", None) or "").strip().casefold(),
            normalized_path,
        )).encode("utf-8")
        installation_id = hmac.new(salt, identity_material, hashlib.sha256).hexdigest()
        if normalized_path and installation_id not in seen_installations:
            installation_identities.append((normalized_path, installation_id))
            seen_installations.add(installation_id)

    visible_installations = {
        str(item.get("installation_id"))
        for item in (uploaded_provider.get("installations") or [])[:5]
        if isinstance(item, dict) and _HEX_64.fullmatch(str(item.get("installation_id") or ""))
    }
    uploaded_accounts = {
        (str(item.get("account_ref") or ""), str(item.get("installation_ref") or ""))
        for item in (uploaded_provider.get("accounts") or [])
        if isinstance(item, dict)
    }

    bindings: list[dict[str, Any]] = []
    for account in getattr(provider, "provider_accounts", ())[:20]:
        installation_ref = _account_installation_ref(account, installation_identities)
        if not installation_ref and len(installation_identities) == 1:
            installation_ref = installation_identities[0][1]
        if installation_ref not in visible_installations:
            continue
        account_ref = hmac.new(
            salt,
            ("ninjatrader\0" + installation_ref + "\0" + str(account.account_id)).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        if (account_ref, installation_ref) not in uploaded_accounts:
            continue
        bindings.append({
            "account_id": str(account.account_id),
            "account_name": str(account.account_label),
            "account_type": None,
            "currency": getattr(account, "currency", None),
            "status": str(getattr(account, "connection_state", "unknown")),
            "environment": str(getattr(account, "environment", "unknown")),
            # Never infer a live account from a non-Sim account name. The AddOn
            # currently reports "unknown" for such accounts; only an exact
            # native environment match is eligible for human selection.
            "eligible": (
                str(getattr(account, "connection_state", "unknown")) == "connected"
                and expected_environment in {"demo", "live"}
                and str(getattr(account, "environment", "unknown")) == expected_environment
            ),
            "agent_account_ref": account_ref,
            "agent_installation_ref": installation_ref,
            "agent_inventory_sha256": digest,
            "_account_ref": account_ref,
            "_installation_ref": installation_ref,
        })

    return bindings, digest, readiness


def _selection(command: Mapping[str, Any]) -> dict[str, str]:
    payload = command.get("payload")
    if not isinstance(payload, Mapping):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_command_payload_invalid",
            "The NinjaTrader command payload is invalid.",
        )
    if payload.get("provider_key") != "ninjatrader":
        raise NinjaTraderAcquisitionError(
            "ninjatrader_provider_mismatch",
            "The queued command is not bound to NinjaTrader.",
        )
    return {
        "account_ref": _opaque_reference(payload.get("account_ref"), field_name="account"),
        "installation_id": _opaque_reference(payload.get("installation_id"), field_name="installation"),
        "inventory_sha256": _opaque_reference(payload.get("inventory_sha256"), field_name="inventory"),
        "environment": str(payload.get("environment") or "").strip().lower(),
    }


def execute_ninjatrader_connector_command(
    command: Mapping[str, Any],
    state_store: AgentStateStore,
) -> dict[str, Any]:
    """Execute one allowlisted NinjaTrader command without trading permissions."""
    command_type = str(command.get("command_type") or "").strip().lower()
    if command_type not in _SUPPORTED_COMMANDS:
        return {
            "success": False,
            "verified": False,
            "error_code": "ninjatrader_command_unsupported",
            "message": "This NinjaTrader command is not supported by the installed Agent.",
        }

    if command_type in {"synchronize_history", "synchronize_incremental"}:
        # The current AddOn explicitly reports /history as unsupported. Do not
        # synthesize a successful history response from its current-session
        # Orders/Executions collections: that would create a false checkpoint.
        return {
            "success": False,
            "verified": False,
            "error_code": "ninjatrader_historical_history_not_supported",
            "message": "NinjaTrader historical history is not implemented by the current AddOn. No evidence was ingested and no synchronization checkpoint was advanced.",
            "historical_supported": False,
            "scope": "current_session_only",
        }

    try:
        if command_type == "discover_accounts":
            payload = command.get("payload")
            requested_environment = (
                str(payload.get("environment") or "").strip().lower()
                if isinstance(payload, Mapping)
                else ""
            )
            if requested_environment not in {"demo", "live"}:
                raise NinjaTraderAcquisitionError(
                    "ninjatrader_environment_invalid",
                    "Choose Demo or Live in the workspace connection details.",
                )
            report = _fresh_discovery_report()
            bindings, digest, readiness = _current_account_bindings(
                report,
                state_store,
                expected_environment=requested_environment,
            )
            public_accounts = [
                {key: value for key, value in item.items() if not key.startswith("_")}
                for item in bindings
            ]
            if not public_accounts:
                raise NinjaTraderAcquisitionError(
                    "ninjatrader_account_scope_unavailable",
                    "No NinjaTrader account could be bound unambiguously to the acknowledged terminal inventory.",
                )
            return {
                "success": True,
                "verified": False,
                "provider_key": "ninjatrader",
                "accounts": public_accounts,
                "inventory_sha256": digest,
            }

        selection = _selection(command)
        report = _fresh_discovery_report()
        bindings, digest, readiness = _current_account_bindings(
            report,
            state_store,
            expected_inventory_sha256=selection["inventory_sha256"],
            expected_environment=selection["environment"],
        )
        matches = [
            item for item in bindings
            if hmac.compare_digest(item["_account_ref"], selection["account_ref"])
            and hmac.compare_digest(item["_installation_ref"], selection["installation_id"])
        ]
        if len(matches) != 1:
            raise NinjaTraderAcquisitionError(
                "ninjatrader_selected_account_not_found",
                "The selected NinjaTrader account is no longer associated with exactly one running terminal. Refresh discovery and select it again.",
            )
        account = matches[0]
        environment = selection["environment"]
        if environment not in {"demo", "live"}:
            raise NinjaTraderAcquisitionError(
                "ninjatrader_environment_invalid",
                "Choose Demo or Live in the workspace connection details.",
            )
        native_environment = str(account.get("environment") or "unknown")
        environment_verified = native_environment == environment
        connected = account.get("status") == "connected"
        return {
            "success": bool(connected and environment_verified),
            "verified": bool(connected and environment_verified),
            "provider_key": "ninjatrader",
            "account_ref": selection["account_ref"],
            "account_label": account["account_name"],
            "environment": native_environment,
            "environment_verified": environment_verified,
            "checks": [
                {"name": "addon_health", "passed": readiness.get("status") == "local_bridge_healthy"},
                {"name": "single_terminal_scope", "passed": True},
                {"name": "selected_account_match", "passed": True},
                {"name": "account_connected", "passed": connected},
                {"name": "provider_environment", "passed": environment_verified},
            ],
        }
    except NinjaTraderAcquisitionError as exc:
        return {
            "success": False,
            "verified": False,
            "error_code": exc.code,
            "message": str(exc),
        }
    except Exception as exc:
        # Raw local details may contain user paths or provider identity. Return
        # only a bounded failure code to the cloud.
        return {
            "success": False,
            "verified": False,
            "error_code": "ninjatrader_local_discovery_failed",
            "message": "Local NinjaTrader discovery could not be completed. Check the AddOn and Agent diagnostics.",
        }


__all__ = ["NinjaTraderAcquisitionError", "execute_ninjatrader_connector_command"]
