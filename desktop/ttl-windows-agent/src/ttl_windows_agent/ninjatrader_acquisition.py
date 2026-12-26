from __future__ import annotations

import hashlib
import hmac
import json
import os
import platform
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from .discovery import discover_local_providers
from .inventory import collect_host_inventory
from .inventory_projection import build_inventory_projection
from .state import AgentStateStore

_NINJATRADER_BRIDGE_BASE = "http://127.0.0.1:17843"
_MAX_BRIDGE_BYTES = 192 * 1024
_BRIDGE_TIMEOUT_SECONDS = 2.0


class NinjaTraderAcquisitionError(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, new_url):  # noqa: ANN001
        return None


def _bridge_headers() -> dict[str, str]:
    token = str(os.environ.get("NINJATRADER_BRIDGE_API_KEY") or "").strip()
    return {"Authorization": f"Bearer {token}"} if token else {}


def _bridge_get_json(path: str, *, query: dict[str, str] | None = None) -> dict[str, Any] | list[Any]:
    if not path.startswith("/") or "://" in path or ".." in path:
        raise NinjaTraderAcquisitionError("ninjatrader_bridge_path_invalid", "The local NinjaTrader bridge path is invalid.")
    query_string = urllib.parse.urlencode(query or {})
    url = _NINJATRADER_BRIDGE_BASE + path + (f"?{query_string}" if query_string else "")
    request = urllib.request.Request(
        url,
        headers={"Accept": "application/json", **_bridge_headers()},
        method="GET",
    )
    opener = urllib.request.build_opener(
        _NoRedirect,
        urllib.request.ProxyHandler({}),
        urllib.request.HTTPHandler,
    )
    try:
        with opener.open(request, timeout=_BRIDGE_TIMEOUT_SECONDS) as response:
            status = int(getattr(response, "status", 200))
            if status < 200 or status >= 300:
                raise NinjaTraderAcquisitionError(
                    "ninjatrader_bridge_http_error",
                    f"The local NinjaTrader bridge returned HTTP {status}.",
                )
            raw = response.read(_MAX_BRIDGE_BYTES + 1)
    except urllib.error.HTTPError as exc:
        # Never include response bodies, headers, or the local API key in errors.
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_http_error",
            f"The local NinjaTrader bridge returned HTTP {int(exc.code)}.",
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_unavailable",
            "The local NinjaTrader read-only bridge is unavailable. Check that NinjaTrader and its approved bridge are running.",
        ) from None
    if len(raw) > _MAX_BRIDGE_BYTES:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_response_too_large",
            "The local NinjaTrader bridge response exceeded the permitted size.",
        )
    try:
        result = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_response_invalid",
            "The local NinjaTrader bridge returned invalid JSON.",
        ) from None
    if not isinstance(result, (dict, list)):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_response_invalid",
            "The local NinjaTrader bridge response must be a JSON object or array.",
        )
    return result


def _canonical_sha256(value: Any) -> str:
    encoded = json.dumps(
        value,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _get(value: Any, *names: str, default: Any = None) -> Any:
    for name in names:
        if isinstance(value, dict) and name in value:
            return value[name]
        candidate = getattr(value, name, None)
        if candidate is not None:
            return candidate
    return default


def _account_rows(payload: dict[str, Any] | list[Any]) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        rows = payload
    else:
        rows = payload.get("accounts")
        if rows is None:
            rows = payload.get("data")
    if not isinstance(rows, list) or len(rows) > 200:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_accounts_invalid",
            "The NinjaTrader bridge returned an invalid or oversized account list.",
        )
    return [row for row in rows if isinstance(row, dict)]


def _raw_account_id(row: Any) -> str:
    value = _get(row, "account_id", "accountId", "id")
    if value is None:
        return ""
    normalized = str(value).strip()
    if not normalized or len(normalized) > 128 or any(ord(char) < 32 for char in normalized):
        return ""
    return normalized


def _bounded_display(value: Any, *, limit: int, fallback: str = "") -> str:
    text = " ".join(str(value or "").split())
    if not text or len(text) > limit:
        return fallback
    return text


def _account_projection(
    provider_report: Any,
    *,
    state_store: AgentStateStore,
    environment: str,
) -> tuple[list[dict[str, Any]], str, list[tuple[str, str]]]:
    state = state_store.read() or {}
    salt_hex = state.get("inventory_id_salt")
    if not isinstance(salt_hex, str) or len(salt_hex) != 64:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_identity_unavailable",
            "The Agent has no established local inventory identity. Refresh and acknowledge the Desktop inventory before discovery.",
        )
    try:
        salt = bytes.fromhex(salt_hex)
    except ValueError:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_identity_invalid",
            "The Agent local inventory identity is invalid. Refresh and acknowledge the Desktop inventory.",
        ) from None

    projection = build_inventory_projection(provider_report, state_store)
    current_provider = next(
        (item for item in projection.get("providers", []) if item.get("provider_key") == "ninjatrader"),
        None,
    )
    readiness = current_provider.get("readiness") if isinstance(current_provider, dict) else None
    if not isinstance(current_provider, dict) or not isinstance(readiness, dict) or readiness.get("status") != "local_bridge_healthy":
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_not_ready",
            "NinjaTrader is not ready for enrollment. The local read-only bridge must report healthy.",
        )

    acknowledged = state.get("last_inventory_projection")
    acknowledged_sha = state.get("last_inventory_sha256")
    if not isinstance(acknowledged, dict) or not isinstance(acknowledged_sha, str):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_not_acknowledged",
            "The current Desktop inventory has not been acknowledged by TTL. Refresh inventory before account discovery.",
        )
    if not hmac.compare_digest(_canonical_sha256(acknowledged), acknowledged_sha):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_acknowledgement_invalid",
            "The saved Desktop inventory acknowledgement is invalid. Refresh inventory before account discovery.",
        )

    acknowledged_provider = next(
        (
            item for item in acknowledged.get("providers", [])
            if isinstance(item, dict) and item.get("provider_key") == "ninjatrader"
        ),
        None,
    )
    if not isinstance(acknowledged_provider, dict):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_not_acknowledged",
            "NinjaTrader is absent from the acknowledged Desktop inventory.",
        )
    acknowledged_installations = {
        str(item.get("installation_id"))
        for item in acknowledged_provider.get("installations", [])
        if isinstance(item, dict) and item.get("installation_id")
    }
    acknowledged_accounts = {
        (str(item.get("account_ref")), str(item.get("installation_ref")))
        for item in acknowledged_provider.get("accounts", [])
        if isinstance(item, dict) and item.get("account_ref") and item.get("installation_ref")
    }
    current_installations = {
        str(item.get("installation_id"))
        for item in current_provider.get("installations", [])
        if isinstance(item, dict) and item.get("installation_id")
    }
    current_accounts = {
        (str(item.get("account_ref")), str(item.get("installation_ref")))
        for item in current_provider.get("accounts", [])
        if isinstance(item, dict) and item.get("account_ref") and item.get("installation_ref")
    }
    if not current_installations.issubset(acknowledged_installations) or not current_accounts.issubset(acknowledged_accounts):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_changed",
            "The NinjaTrader installation or account inventory changed after acknowledgement. Refresh and acknowledge inventory again.",
        )

    accounts_by_ref: dict[str, dict[str, Any]] = {}
    provider_accounts = next(
        (
            item.provider_accounts
            for item in getattr(provider_report, "providers", [])
            if getattr(item, "provider_key", None) == "ninjatrader"
        ),
        [],
    )
    projected_accounts = current_provider.get("accounts", [])
    projected_by_ref = {
        str(item.get("account_ref")): item
        for item in projected_accounts
        if isinstance(item, dict) and item.get("account_ref")
    }
    installations = current_provider.get("installations", [])
    visible_installations = {
        str(item.get("installation_id"))
        for item in installations
        if isinstance(item, dict) and item.get("installation_id")
    }
    from .inventory_projection import _account_installation_ref

    install_identities: list[tuple[str, str]] = []
    for application in getattr(
        next((p for p in getattr(provider_report, "providers", []) if getattr(p, "provider_key", None) == "ninjatrader"), None),
        "installed_applications",
        [],
    ):
        path = str(getattr(application, "install_location", None) or "").strip().casefold().replace("/", "\\").rstrip("\\")
        material = "\0".join((
            "ninjatrader",
            str(getattr(application, "display_name", "") or "").strip().casefold(),
            str(getattr(application, "publisher", "") or "").strip().casefold(),
            path,
        )).encode("utf-8")
        installation_id = hmac.new(salt, material, hashlib.sha256).hexdigest()
        if path and installation_id in visible_installations:
            install_identities.append((path, installation_id))

    for account in provider_accounts:
        raw_id = _raw_account_id(account)
        if not raw_id:
            continue
        installation_ref = _account_installation_ref(account, install_identities)
        if not installation_ref and len(install_identities) == 1:
            installation_ref = install_identities[0][1]
        if installation_ref not in visible_installations:
            continue
        account_ref = hmac.new(
            salt,
            "\0".join(("ninjatrader", installation_ref, raw_id)).encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()
        projected = projected_by_ref.get(account_ref)
        if not isinstance(projected, dict) or str(projected.get("installation_ref")) != installation_ref:
            continue
        if (account_ref, installation_ref) not in acknowledged_accounts:
            continue
        accounts_by_ref[account_ref] = {
            "account_ref": account_ref,
            "installation_ref": installation_ref,
            "account_id": raw_id,
            "account_name": _bounded_display(
                _get(account, "account_name", "account_label", "display_name", default="NinjaTrader account"),
                limit=96,
                fallback="NinjaTrader account",
            ),
            "account_type": _bounded_display(
                _get(account, "account_type", "broker", default="NinjaTrader"),
                limit=64,
                fallback="NinjaTrader",
            ),
            "currency": _bounded_display(_get(account, "currency", default=""), limit=8),
            "status": str(_get(account, "connection_state", "status", default="connected") or "connected"),
            "environment": str(_get(account, "environment", default=environment) or environment).lower(),
            "eligible": True,
        }
    if not accounts_by_ref:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_no_acknowledged_accounts",
            "No NinjaTrader accounts matched the acknowledged installation inventory. Refresh inventory and check the local bridge account list.",
        )
    return list(accounts_by_ref.values()), acknowledged_sha, install_identities


def _bridge_installation_ref(
    row: Mapping[str, Any],
    installation_identities: list[tuple[str, str]],
    visible_installations: set[str],
) -> str:
    """Resolve a bridge row only to an installation explicitly named by the bridge."""
    explicit_ref = _get(row, "agent_installation_ref", "installation_ref", "installation_id")
    if isinstance(explicit_ref, str) and explicit_ref in visible_installations:
        return explicit_ref

    raw_path = _get(
        row,
        "installation_identity",
        "installation_path",
        "install_location",
        "terminal_path",
        "executable_path",
        "application_path",
    )
    path = str(raw_path or "").strip().casefold().replace("/", "\\").rstrip("\\")
    if not path:
        return ""
    matches = [
        (len(root), installation_ref)
        for root, installation_ref in installation_identities
        if path == root or path.startswith(root + "\\")
    ]
    match = max(matches, default=(0, ""))
    return match[1] if match[1] in visible_installations else ""


def discover_ninjatrader_accounts(
    *,
    state_store: AgentStateStore,
    environment: str,
) -> dict[str, Any]:
    if platform.system().lower() != "windows":
        raise NinjaTraderAcquisitionError(
            "ninjatrader_platform_unsupported",
            "Native NinjaTrader discovery is supported only by the approved Windows Agent.",
        )
    normalized_environment = str(environment or "").strip().lower()
    if normalized_environment not in {"demo", "live"}:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_environment_invalid",
            "NinjaTrader discovery requires an explicit demo or live environment.",
        )

    host_inventory = collect_host_inventory()
    provider_report = discover_local_providers(host_inventory)
    accounts, inventory_sha256, installation_identities = _account_projection(
        provider_report,
        state_store=state_store,
        environment=normalized_environment,
    )
    live_payload = _bridge_get_json("/accounts")
    live_accounts = _account_rows(live_payload)
    live_by_id: dict[str, list[dict[str, Any]]] = {}
    for live_account in live_accounts:
        live_id = _raw_account_id(live_account)
        if live_id:
            live_by_id.setdefault(live_id, []).append(live_account)
    visible_installations = {installation_ref for _path, installation_ref in installation_identities}
    discovered: list[dict[str, Any]] = []
    for account in accounts:
        candidates = live_by_id.get(account["account_id"], [])
        if len(visible_installations) == 1 and len(candidates) == 1:
            live = candidates[0]
        else:
            matching = [
                row for row in candidates
                if _bridge_installation_ref(row, installation_identities, visible_installations)
                == account["installation_ref"]
            ]
            live = matching[0] if len(matching) == 1 else None
        if live is None:
            continue
        raw_bridge_environment = _get(live, "environment", "account_environment", "mode")
        bridge_environment = str(raw_bridge_environment or "").strip().lower()
        account_environment = str(account["environment"] or "unknown").strip().lower()
        if bridge_environment not in {"demo", "live"}:
            bridge_environment = account_environment
        raw_status = str(_get(live, "connection_state", "connection_status", "status", default=account["status"]) or "unknown").strip().lower()
        status = raw_status if raw_status in {"connected", "active", "ready", "logged_in", "disconnected", "unknown"} else "unknown"
        environment_matches = (
            bridge_environment == normalized_environment
            and account_environment in {normalized_environment, "unknown"}
        )
        eligible = environment_matches and status in {"connected", "active", "ready", "logged_in"}
        discovered.append({
            "account_ref": account["account_ref"],
            "agent_account_ref": account["account_ref"],
            "agent_installation_ref": account["installation_ref"],
            "agent_inventory_sha256": inventory_sha256,
            "account_id": account["account_id"],
            "account_name": _bounded_display(
                _get(live, "account_name", "name", default=account["account_name"]),
                limit=96,
                fallback=account["account_name"],
            ),
            "account_type": account["account_type"],
            "currency": _bounded_display(
                _get(live, "currency", default=account["currency"]) or account["currency"],
                limit=8,
            ),
            "status": status,
            "environment": bridge_environment,
            "eligible": bool(eligible),
        })
    if not discovered:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_live_accounts_mismatch",
            "No live NinjaTrader bridge accounts matched the locally discovered and acknowledged account inventory.",
        )
    observed = datetime.now(timezone.utc).replace(microsecond=0)
    snapshot_id = str(uuid4())
    revision = _canonical_sha256(sorted(item["account_ref"] for item in discovered))
    return {
        "success": True,
        "verified": True,
        "provider_key": "ninjatrader",
        "snapshot_id": snapshot_id,
        "revision": revision,
        "observed_at": observed.isoformat().replace("+00:00", "Z"),
        "expires_at": (observed + timedelta(minutes=15)).isoformat().replace("+00:00", "Z"),
        "inventory_sha256": inventory_sha256,
        "accounts": discovered,
    }


def execute_ninjatrader_connector_command(
    command: dict[str, Any],
    *,
    state_store: AgentStateStore,
) -> dict[str, Any]:
    if not isinstance(command, dict):
        raise NinjaTraderAcquisitionError("ninjatrader_command_invalid", "The NinjaTrader connector command is invalid.")
    command_type = str(command.get("command_type") or command.get("type") or "").strip().lower()
    payload = command.get("payload")
    if not isinstance(payload, dict):
        payload = {}
    if command_type == "discover_accounts":
        return discover_ninjatrader_accounts(
            state_store=state_store,
            environment=str(payload.get("environment") or ""),
        )
    raise NinjaTraderAcquisitionError(
        "ninjatrader_command_unsupported",
        "Only read-only NinjaTrader account discovery is enabled in this implementation slice. Historical and incremental acquisition remain gated.",
    )
