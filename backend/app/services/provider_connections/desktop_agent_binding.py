"""Validated, privacy-minimized binding between an Agent inventory and a Provider Connection."""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Any

_ACCOUNT_LABEL = re.compile(r"^Account ••••[A-Za-z0-9]{0,4}$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_OPAQUE_ID = re.compile(r"^[0-9a-f]{64}$")
_MAX_AGE = timedelta(minutes=10)
_MAX_FUTURE_SKEW = timedelta(minutes=2)

_PROVIDER_KEYS = {
    "metatrader 4": "mt4",
    "mt4": "mt4",
    "metatrader 5": "mt5",
    "mt5": "mt5",
    "ctrader": "ctrader",
    "c trader": "ctrader",
    "motivewave": "motivewave",
    "multicharts": "multicharts",
    "multi charts": "multicharts",
    "ninjatrader": "ninjatrader",
    "quantower": "quantower",
    "sierra chart": "sierra-chart",
    "sierrachart": "sierra-chart",
    "tradestation": "tradestation",
    "trade station": "tradestation",
    "trading technologies": "trading-technologies",
    "tt": "trading-technologies",
}


class DesktopAgentBindingValidationError(ValueError):
    """A safe, client-displayable rejection of a stale or mismatched selection."""

    def __init__(self, code: str, message: str, status_code: int = 409) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def desktop_agent_provider_key(provider: str) -> str | None:
    normalized = " ".join(
        str(provider or "").strip().lower().replace("_", " ").replace("-", " ").split()
    )
    return _PROVIDER_KEYS.get(normalized)


def _timestamp(value: Any, field: str) -> datetime:
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise DesktopAgentBindingValidationError(
                "desktop_agent_inventory_timestamp_invalid",
                f"The Agent {field} timestamp is invalid. Reload the inventory and try again.",
                409,
            ) from exc
    if not isinstance(value, datetime):
        raise DesktopAgentBindingValidationError(
            "desktop_agent_inventory_timestamp_invalid",
            f"The Agent {field} timestamp is unavailable. Reload the inventory and try again.",
            409,
        )
    if value.tzinfo is None or value.utcoffset() is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _require_recent(value: Any, field: str, now: datetime) -> datetime:
    parsed = _timestamp(value, field)
    age = now - parsed
    if age < -_MAX_FUTURE_SKEW or age > _MAX_AGE:
        raise DesktopAgentBindingValidationError(
            "desktop_agent_inventory_stale",
            "The approved computer or its inventory snapshot is stale. Keep TTL Windows Agent running and reload its latest inventory.",
            409,
        )
    return parsed


def _safe_text(value: Any, maximum: int) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    return cleaned[:maximum] if cleaned else None


def build_desktop_agent_binding(
    *,
    connection_provider: str,
    connection_environment: str,
    agent_row: Mapping[str, Any],
    inventory_row: Mapping[str, Any],
    installation_id: str,
    account_ref: str | None,
    expected_inventory_sha256: str,
    bound_by_user_id: int,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Validate selection against the latest authenticated Agent snapshot.

    Only installation/account opaque references and allowlisted display metadata
    are returned. Raw provider account IDs, local paths, executable paths,
    process IDs and credentials are never accepted or copied into the binding.
    """
    provider_key = desktop_agent_provider_key(connection_provider)
    if provider_key is None:
        raise DesktopAgentBindingValidationError(
            "desktop_agent_provider_not_supported",
            "This Provider Connection is not part of the TTL Windows Agent Desktop catalogue.",
            422,
        )

    current_time = now or datetime.now(timezone.utc)
    if current_time.tzinfo is None or current_time.utcoffset() is None:
        current_time = current_time.replace(tzinfo=timezone.utc)
    current_time = current_time.astimezone(timezone.utc)

    if str(agent_row.get("agent_status") or "") != "active":
        raise DesktopAgentBindingValidationError(
            "desktop_agent_not_active",
            "This Windows computer is no longer approved. Approve an active computer before binding it.",
            409,
        )

    agent_last_seen = _require_recent(agent_row.get("last_seen_at"), "heartbeat", current_time)
    received_at = _require_recent(inventory_row.get("received_at"), "inventory receipt", current_time)
    collected_at = _require_recent(inventory_row.get("collected_at"), "inventory collection", current_time)

    actual_sha256 = str(inventory_row.get("inventory_sha256") or "").strip()
    if not _SHA256.fullmatch(actual_sha256) or actual_sha256 != expected_inventory_sha256:
        raise DesktopAgentBindingValidationError(
            "desktop_agent_inventory_changed",
            "The computer inventory changed after you selected it. Reload the latest inventory and select the installation/account again.",
            409,
        )

    inventory = inventory_row.get("inventory_payload")
    if not isinstance(inventory, Mapping) or inventory.get("schema_version") != 1 or inventory.get("platform") != "windows":
        raise DesktopAgentBindingValidationError(
            "desktop_agent_inventory_invalid",
            "The latest Windows Agent inventory is not a supported snapshot. Reload the inventory and try again.",
            409,
        )

    providers = inventory.get("providers")
    if not isinstance(providers, list):
        raise DesktopAgentBindingValidationError(
            "desktop_agent_inventory_invalid",
            "The latest Windows Agent inventory does not contain a provider catalogue.",
            409,
        )
    provider = next(
        (item for item in providers if isinstance(item, Mapping) and item.get("provider_key") == provider_key),
        None,
    )
    if provider is None or provider.get("status") not in {"installed", "running"}:
        raise DesktopAgentBindingValidationError(
            "desktop_agent_provider_not_detected",
            f"The approved computer has not reported an installation of {connection_provider}.",
            409,
        )

    installations = provider.get("installations")
    if not isinstance(installations, list):
        installations = []
    installation = next(
        (item for item in installations if isinstance(item, Mapping) and item.get("installation_id") == installation_id),
        None,
    )
    if installation is None or not _OPAQUE_ID.fullmatch(str(installation_id or "")):
        raise DesktopAgentBindingValidationError(
            "desktop_agent_installation_not_found",
            "The selected installation is no longer in the latest computer inventory. Reload and select an available installation.",
            409,
        )

    raw_accounts = provider.get("accounts")
    accounts = raw_accounts if isinstance(raw_accounts, list) else []
    installation_accounts = [
        item for item in accounts
        if isinstance(item, Mapping) and item.get("installation_ref") == installation_id
    ]
    selected_account: Mapping[str, Any] | None = None
    if account_ref is not None:
        if not _OPAQUE_ID.fullmatch(account_ref):
            raise DesktopAgentBindingValidationError(
                "desktop_agent_account_reference_invalid",
                "The selected account reference is invalid. Reload the computer inventory and select the account again.",
                422,
            )
        selected_account = next(
            (item for item in installation_accounts if item.get("account_ref") == account_ref),
            None,
        )
        if selected_account is None:
            raise DesktopAgentBindingValidationError(
                "desktop_agent_account_not_found",
                "The selected account no longer belongs to this installation. Reload and select the account again.",
                409,
            )
    elif installation_accounts:
        raise DesktopAgentBindingValidationError(
            "desktop_agent_account_selection_required",
            "This installation reports one or more trading accounts. Select the exact account that belongs to this Provider Connection.",
            422,
        )

    account_projection: dict[str, Any] | None = None
    if selected_account is not None:
        account_label = str(selected_account.get("account_label") or "")
        if not _ACCOUNT_LABEL.fullmatch(account_label):
            raise DesktopAgentBindingValidationError(
                "desktop_agent_account_label_invalid",
                "The selected account preview does not meet the privacy-safe account-label contract.",
                409,
            )
        account_environment = str(selected_account.get("environment") or "unknown").lower()
        expected_environment = str(connection_environment or "").strip().lower()
        compatible_connection_environments = {
            "demo": {"demo", "sandbox", "paper"},
            "live": {"live"},
            "contest": {"contest"},
        }
        if (
            account_environment in compatible_connection_environments
            and expected_environment not in compatible_connection_environments[account_environment]
        ):
            raise DesktopAgentBindingValidationError(
                "desktop_agent_environment_mismatch",
                "The selected trading account environment does not match this Provider Connection. Choose the matching Demo or Live connection environment.",
                409,
            )
        account_projection = {
            "account_ref": str(selected_account["account_ref"]),
            "account_label": account_label,
            "broker_name": _safe_text(selected_account.get("broker_name"), 64),
            "server_name": _safe_text(selected_account.get("server_name"), 64),
            "environment": account_environment if account_environment in {"demo", "live", "contest", "unknown"} else "unknown",
            "currency": _safe_text(selected_account.get("currency"), 8),
            "connection_state": (
                str(selected_account.get("connection_state"))
                if selected_account.get("connection_state") in {"connected", "disconnected", "unknown"}
                else "unknown"
            ),
            "source": _safe_text(selected_account.get("source"), 64),
        }

    readiness_source = provider.get("readiness")
    readiness_projection = None
    if isinstance(readiness_source, Mapping):
        readiness_status = readiness_source.get("status")
        reason_code = readiness_source.get("reason_code")
        if isinstance(readiness_status, str) and isinstance(reason_code, str):
            readiness_projection = {
                "status": readiness_status[:64],
                "reason_code": reason_code[:64],
                "checked_at": str(readiness_source.get("checked_at"))[:64] if readiness_source.get("checked_at") is not None else None,
            }

    discovered_at = inventory.get("discovered_at")
    if not isinstance(discovered_at, str):
        discovered_at = collected_at.isoformat().replace("+00:00", "Z")

    return {
        "schema_version": 1,
        "binding_status": "discovery_bound",
        "provider_verification_status": "not_verified",
        "provider_key": provider_key,
        "agent": {
            "agent_id": str(agent_row.get("agent_id") or ""),
            "agent_label": _safe_text(agent_row.get("agent_label"), 80),
            "last_seen_at": agent_last_seen.isoformat().replace("+00:00", "Z"),
        },
        "installation": {
            "installation_id": str(installation_id),
            "display_name": _safe_text(installation.get("display_name"), 64),
            "publisher": _safe_text(installation.get("publisher"), 32),
            "display_version": _safe_text(installation.get("display_version"), 16),
        },
        "account": account_projection,
        "provider_readiness": readiness_projection,
        "inventory": {
            "sha256": actual_sha256,
            "discovered_at": discovered_at[:64],
            "collected_at": collected_at.isoformat().replace("+00:00", "Z"),
            "received_at": received_at.isoformat().replace("+00:00", "Z"),
        },
        "bound_at": current_time.isoformat().replace("+00:00", "Z"),
        "bound_by_user_id": int(bound_by_user_id),
    }
