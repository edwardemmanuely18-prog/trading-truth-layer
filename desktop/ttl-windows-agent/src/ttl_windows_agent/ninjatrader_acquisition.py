from __future__ import annotations

import hashlib
import hmac
import json
import math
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
from .ninjatrader_bridge import bridge_port_for_installation, load_bridge_token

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
    try:
        token = load_bridge_token()
    except Exception as exc:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_identity_invalid",
            "The local NinjaTrader bridge credential could not be loaded or validated.",
        ) from exc
    return {"Authorization": f"Bearer {token}"} if token else {}


def _bridge_base_url_for_installation(installation_path: str) -> str:
    try:
        port = bridge_port_for_installation(installation_path)
    except ValueError as exc:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_installation_path_invalid",
            "The NinjaTrader installation path is invalid.",
        ) from exc
    return f"http://127.0.0.1:{port}"


def _bridge_get_json(
    path: str,
    *,
    query: dict[str, str] | None = None,
    base_url: str | None = None,
) -> dict[str, Any] | list[Any]:
    if not path.startswith("/") or "://" in path or ".." in path:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_path_invalid",
            "The local NinjaTrader bridge path is invalid.",
        )
    base = str(base_url or _NINJATRADER_BRIDGE_BASE).rstrip("/")
    parsed = urllib.parse.urlsplit(base)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.username
        or parsed.password
        or parsed.path
        or parsed.query
        or parsed.fragment
        or parsed.port is None
        or not 1 <= parsed.port <= 65535
    ):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_endpoint_invalid",
            "Only an explicit loopback HTTP bridge endpoint is permitted.",
        )
    query_string = urllib.parse.urlencode(query or {})
    request = urllib.request.Request(
        base + path + (f"?{query_string}" if query_string else ""),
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
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_http_error",
            f"The local NinjaTrader bridge returned HTTP {int(exc.code)}.",
        ) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_unavailable",
            "The local NinjaTrader read-only bridge is unavailable. Check that NinjaTrader and its approved AddOn are running.",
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
    live_by_installation: dict[str, list[dict[str, Any]]] = {}
    for installation_path, installation_ref in installation_identities:
        base_url = _bridge_base_url_for_installation(installation_path)
        rows = _account_rows(_bridge_get_json("/accounts", base_url=base_url))
        bound_rows: list[dict[str, Any]] = []
        for row in rows:
            reported_path = _get(
                row,
                "installation_path",
                "installation_identity",
                "install_location",
                "executable_path",
            )
            if reported_path and _bridge_installation_ref(
                row,
                [(installation_path, installation_ref)],
                {installation_ref},
            ) != installation_ref:
                continue
            # The deterministic loopback endpoint belongs to this exact AddOn installation.
            bound_rows.append({**row, "agent_installation_ref": installation_ref})
        live_by_installation[installation_ref] = bound_rows

    discovered: list[dict[str, Any]] = []
    for account in accounts:
        candidates = live_by_installation.get(account["installation_ref"], [])
        matching = [
            row for row in candidates
            if _raw_account_id(row) == account["account_id"]
            and str(row.get("agent_installation_ref") or "") == account["installation_ref"]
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


def _parse_event_timestamp(value: Any, *, field_name: str) -> datetime:
    if not isinstance(value, str) or not value.strip():
        raise NinjaTraderAcquisitionError(
            "ninjatrader_event_timestamp_missing",
            f"NinjaTrader {field_name} is missing an explicit event timestamp.",
        )
    try:
        parsed = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_event_timestamp_invalid",
            f"NinjaTrader {field_name} contains an invalid ISO-8601 timestamp.",
        ) from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_event_timezone_missing",
            f"NinjaTrader {field_name} must include an explicit UTC offset.",
        )
    return parsed.astimezone(timezone.utc)


def _event_timestamp(row: Mapping[str, Any], names: tuple[str, ...], *, field_name: str) -> datetime:
    for name in names:
        value = row.get(name)
        if value not in (None, ""):
            return _parse_event_timestamp(value, field_name=field_name)
    raise NinjaTraderAcquisitionError(
        "ninjatrader_event_timestamp_missing",
        f"NinjaTrader {field_name} is missing a provider event timestamp.",
    )


def _safe_event_text(row: Mapping[str, Any], *names: str, limit: int = 256) -> str | None:
    for name in names:
        value = row.get(name)
        if value is None:
            continue
        normalized = " ".join(str(value).split())
        if normalized and len(normalized) <= limit and not any(ord(ch) < 32 for ch in normalized):
            return normalized
    return None


def _safe_event_number(row: Mapping[str, Any], *names: str) -> float | None:
    for name in names:
        value = row.get(name)
        if value is None or isinstance(value, bool):
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if math.isfinite(number):
            return number
    return None


def _bridge_array(
    payload: Any,
    *,
    endpoint: str,
    keys: tuple[str, ...] = (),
    require_complete: bool = False,
) -> list[dict[str, Any]]:
    rows: Any = payload
    if isinstance(payload, dict):
        if require_complete and (
            payload.get("complete") is not True
            or payload.get("coverage") not in {"complete_history", "provider_history"}
        ):
            raise NinjaTraderAcquisitionError(
                "ninjatrader_history_coverage_incomplete",
                f"The NinjaTrader {endpoint} response does not prove complete coverage for the requested window.",
            )
        rows = None
        for key in (*keys, "data", "records"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                rows = candidate
                break
    elif require_complete:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_history_coverage_unverified",
            f"The NinjaTrader {endpoint} response has no explicit completeness envelope.",
        )
    if not isinstance(rows, list) or len(rows) > 2_000:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_records_invalid",
            f"The local NinjaTrader {endpoint} endpoint returned an invalid or oversized record list.",
        )
    if any(not isinstance(item, dict) for item in rows):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_bridge_record_invalid",
            f"The local NinjaTrader {endpoint} endpoint returned a non-object record.",
        )
    return rows


def _selection_for_sync(
    payload: Mapping[str, Any],
    *,
    state_store: AgentStateStore,
) -> tuple[dict[str, Any], str, str, str, datetime, datetime, list[str], str]:
    environment = str(payload.get("environment") or "").strip().lower()
    if environment not in {"demo", "live"}:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_environment_invalid",
            "The NinjaTrader enrollment environment must be Demo or Live.",
        )

    account_ref = str(payload.get("account_ref") or "").strip().lower()
    installation_ref = str(payload.get("installation_id") or "").strip().lower()
    inventory_sha256 = str(payload.get("inventory_sha256") or "").strip().lower()
    for name, value in (
        ("account", account_ref),
        ("installation", installation_ref),
        ("inventory", inventory_sha256),
    ):
        if len(value) != 64 or any(ch not in "0123456789abcdef" for ch in value):
            raise NinjaTraderAcquisitionError(
                "ninjatrader_inventory_binding_invalid",
                f"The approved NinjaTrader {name} reference is invalid.",
            )

    raw_categories = payload.get("evidence_categories")
    if raw_categories is None:
        raw_categories = ["orders", "executions"]
    allowed_categories = {"orders", "executions", "account"}
    if (
        not isinstance(raw_categories, list)
        or not raw_categories
        or any(not isinstance(item, str) or item not in allowed_categories for item in raw_categories)
    ):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_evidence_scope_invalid",
            "NinjaTrader currently supports only account, orders and executions evidence categories.",
        )
    categories = list(dict.fromkeys(raw_categories))

    history_days = payload.get("history_days", 30)
    if isinstance(history_days, bool) or not isinstance(history_days, int) or not 1 <= history_days <= 90:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_history_window_invalid",
            "The NinjaTrader historical window must be between 1 and 90 days.",
        )

    window_end = datetime.now(timezone.utc).replace(microsecond=0)
    raw_checkpoint = payload.get("history_since")
    if raw_checkpoint is None:
        window_start = window_end - timedelta(days=history_days)
    else:
        window_start = _parse_event_timestamp(
            raw_checkpoint,
            field_name="server-authorized incremental checkpoint",
        )
        if window_start >= window_end:
            raise NinjaTraderAcquisitionError(
                "ninjatrader_incremental_checkpoint_invalid",
                "The NinjaTrader incremental checkpoint must precede the current synchronization time.",
            )

    host_inventory = collect_host_inventory()
    provider_report = discover_local_providers(host_inventory)
    accounts, current_inventory_sha, installation_identities = _account_projection(
        provider_report,
        state_store=state_store,
        environment=environment,
    )
    if not hmac.compare_digest(current_inventory_sha, inventory_sha256):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_inventory_changed",
            "The approved NinjaTrader inventory changed. Refresh and acknowledge the Desktop inventory before synchronizing.",
        )

    selected = next(
        (
            item for item in accounts
            if hmac.compare_digest(str(item.get("account_ref") or ""), account_ref)
            and hmac.compare_digest(str(item.get("installation_ref") or ""), installation_ref)
        ),
        None,
    )
    if selected is None or str(selected.get("environment") or "unknown").lower() not in {environment, "unknown"}:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_selected_account_unavailable",
            "The human-approved NinjaTrader account is no longer present in the acknowledged local inventory.",
        )

    installation_paths = [
        path for path, ref in installation_identities
        if hmac.compare_digest(str(ref), installation_ref)
    ]
    if len(installation_paths) != 1:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_installation_binding_unavailable",
            "The approved NinjaTrader account is not associated with exactly one local installation path.",
        )
    installation_path = installation_paths[0]
    selected_base_url = _bridge_base_url_for_installation(installation_path)
    capabilities = _bridge_get_json("/capabilities", base_url=selected_base_url)
    if (
        not isinstance(capabilities, dict)
        or capabilities.get("historical_complete") is not True
        or capabilities.get("incremental_complete") is not True
        or capabilities.get("checkpoint_eligible") is not True
    ):
        raise NinjaTraderAcquisitionError(
            "ninjatrader_history_coverage_unavailable",
            "The installed NinjaTrader AddOn reports current-session-only collections. Historical and incremental synchronization remain disabled until a separately accepted source proves complete coverage.",
        )

    live_rows = _bridge_array(
        _bridge_get_json("/accounts", base_url=selected_base_url),
        endpoint="accounts",
    )
    live_matches = []
    for row in live_rows:
        if _raw_account_id(row) != str(selected["account_id"]):
            continue
        reported_path = _get(
            row,
            "installation_path",
            "installation_identity",
            "install_location",
            "executable_path",
        )
        if reported_path and _bridge_installation_ref(
            row, [(installation_path, installation_ref)], {installation_ref}
        ) != installation_ref:
            continue
        live_matches.append(row)
    if len(live_matches) != 1:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_selected_bridge_account_ambiguous",
            "The approved NinjaTrader account could not be uniquely matched to one active local bridge account.",
        )

    live = live_matches[0]
    raw_bridge_environment = _get(live, "environment", "account_environment", "mode")
    bridge_environment = str(raw_bridge_environment or selected.get("environment") or "unknown").strip().lower()
    if bridge_environment != environment:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_selected_environment_mismatch",
            "The active NinjaTrader bridge account does not match the Demo or Live environment selected in the enrollment.",
        )
    connection_state = str(_get(live, "connection_state", "connection_status", "status", default="unknown") or "unknown").strip().lower()
    if connection_state not in {"connected", "active", "ready", "logged_in"}:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_selected_account_disconnected",
            "The approved NinjaTrader account is not currently connected in the local terminal.",
        )

    return (
        selected,
        str(selected["account_id"]),
        str(_get(live, "account_name", "name", default=selected.get("account_name") or "NinjaTrader account")),
        environment,
        window_start,
        window_end,
        categories,
        selected_base_url,
    )


def _native_records_for_window(
    *,
    account: Mapping[str, Any],
    orders: list[dict[str, Any]],
    executions: list[dict[str, Any]],
    categories: list[str],
    window_start: datetime,
    window_end: datetime,
    maximum_records: int = 500,
) -> list[dict[str, Any]]:
    observed_at = window_end.isoformat().replace("+00:00", "Z")
    records: list[dict[str, Any]] = []

    def append(record: dict[str, Any]) -> None:
        records.append(record)
        if len(records) > maximum_records:
            raise NinjaTraderAcquisitionError(
                "ninjatrader_native_record_limit",
                f"NinjaTrader returned more than {maximum_records} normalized evidence records. Narrow the history window.",
            )

    if "account" in categories:
        append({
            "evidence_type": "ACCOUNT",
            "status": "NEW",
            "provider_ids": {},
            "instrument": {},
            "trading": {
                key: value for key, value in {
                    "currency": _bounded_display(account.get("currency"), limit=8) or None,
                }.items() if value is not None
            },
            "timing": {"observed_at": observed_at},
            "raw_payload": {
                "account_name": _bounded_display(account.get("account_name"), limit=96, fallback="NinjaTrader account"),
                "account_type": _bounded_display(account.get("account_type"), limit=64, fallback="NinjaTrader"),
                "environment": str(account.get("environment") or "unknown"),
            },
            "custom_fields": {},
            "tags": ["native", "ninjatrader", "account"],
        })

    if "orders" in categories:
        for order in orders:
            order_id = _safe_event_text(order, "order_id", "orderId", "id")
            if not order_id:
                raise NinjaTraderAcquisitionError(
                    "ninjatrader_order_identifier_missing",
                    "NinjaTrader returned an order without a provider-native order identifier.",
                )
            event_time = _event_timestamp(
                order,
                ("created_at", "order_time", "time", "timestamp", "submitted_at"),
                field_name="order",
            )
            if event_time < window_start:
                continue
            if event_time > window_end + timedelta(minutes=5):
                raise NinjaTraderAcquisitionError(
                    "ninjatrader_order_timestamp_future",
                    "NinjaTrader returned an order timestamp outside the requested synchronization window.",
                )
            instrument = _safe_event_text(order, "instrument", "symbol", limit=96)
            side = _safe_event_text(order, "side", "action", "order_action", limit=32)
            order_status = _safe_event_text(order, "state", "status", "order_status", limit=48)
            raw = {
                key: order[key]
                for key in (
                    "order_id", "orderId", "instrument", "symbol", "type", "state",
                    "status", "quantity", "filled", "limit_price", "stop_price",
                    "average_fill_price", "time", "time_in_force", "side",
                )
                if key in order and isinstance(order[key], (str, int, float, bool))
            }
            append({
                "evidence_type": "ORDER",
                "status": "NEW",
                "provider_ids": {"order_id": order_id},
                "instrument": {"symbol": instrument} if instrument else {},
                "trading": {
                    key: value for key, value in {
                        "side": side,
                        "status": order_status,
                        "volume": _safe_event_number(order, "quantity", "volume"),
                        "limit_price": _safe_event_number(order, "limit_price", "limitPrice", "price"),
                        "stop_price": _safe_event_number(order, "stop_price", "stopPrice"),
                        "average_fill_price": _safe_event_number(order, "average_fill_price"),
                    }.items() if value is not None
                },
                "timing": {"created_at": event_time.isoformat().replace("+00:00", "Z"), "observed_at": observed_at},
                "raw_payload": raw,
                "custom_fields": {"order_type": _safe_event_text(order, "type", "order_type", limit=48)},
                "tags": ["native", "ninjatrader", "orders"],
            })

    if "executions" in categories:
        for execution in executions:
            execution_id = _safe_event_text(execution, "execution_id", "executionId", "id")
            if not execution_id:
                raise NinjaTraderAcquisitionError(
                    "ninjatrader_execution_identifier_missing",
                    "NinjaTrader returned an execution without a provider-native execution identifier.",
                )
            event_time = _event_timestamp(
                execution,
                ("executed_at", "execution_time", "time", "timestamp", "created_at"),
                field_name="execution",
            )
            if event_time < window_start:
                continue
            if event_time > window_end + timedelta(minutes=5):
                raise NinjaTraderAcquisitionError(
                    "ninjatrader_execution_timestamp_future",
                    "NinjaTrader returned an execution timestamp outside the requested synchronization window.",
                )
            order_id = _safe_event_text(execution, "order_id", "orderId")
            provider_ids = {"execution_id": execution_id}
            if order_id:
                provider_ids["order_id"] = order_id
            instrument = _safe_event_text(execution, "instrument", "symbol", limit=96)
            side = _safe_event_text(execution, "side", "action", "market_position", limit=32)
            raw = {
                key: execution[key]
                for key in (
                    "execution_id", "executionId", "order_id", "orderId",
                    "instrument", "symbol", "price", "execution_price",
                    "quantity", "filled", "time", "side", "exchange", "fee",
                )
                if key in execution and isinstance(execution[key], (str, int, float, bool))
            }
            append({
                "evidence_type": "EXECUTION",
                "status": "NEW",
                "provider_ids": provider_ids,
                "instrument": {"symbol": instrument} if instrument else {},
                "trading": {
                    key: value for key, value in {
                        "side": side,
                        "volume": _safe_event_number(execution, "quantity", "filled", "volume"),
                        "average_fill_price": _safe_event_number(execution, "price", "execution_price", "average_fill_price"),
                        "fees": _safe_event_number(execution, "fee", "fees"),
                        "commission": _safe_event_number(execution, "commission"),
                    }.items() if value is not None
                },
                "timing": {"executed_at": event_time.isoformat().replace("+00:00", "Z"), "observed_at": observed_at},
                "raw_payload": raw,
                "custom_fields": {"exchange": _safe_event_text(execution, "exchange", "venue", limit=64)},
                "tags": ["native", "ninjatrader", "executions"],
            })

    encoded = json.dumps(records, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    if len(encoded) > 235_000:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_native_payload_too_large",
            "The normalized NinjaTrader evidence package exceeds the secure connector response limit.",
        )
    return records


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
    if command_type not in {"synchronize_history", "synchronize_incremental"}:
        raise NinjaTraderAcquisitionError(
            "ninjatrader_command_unsupported",
            "Only discovery, historical and incremental read-only acquisition commands are supported.",
        )

    if platform.system().lower() != "windows":
        raise NinjaTraderAcquisitionError(
            "ninjatrader_platform_unsupported",
            "Native NinjaTrader acquisition is supported only by the approved Windows Agent.",
        )
    (
        selected,
        raw_account_id,
        account_name,
        environment,
        window_start,
        window_end,
        categories,
        selected_base_url,
    ) = _selection_for_sync(payload, state_store=state_store)
    # The local bridge only receives a raw account identifier in loopback query
    # parameters. It is never returned in the command response or persisted by
    # the Agent's cloud transport state.
    account_query = {"accountId": raw_account_id}
    if account_name:
        account_query["accountName"] = account_name
    orders = (
        _bridge_array(_bridge_get_json("/orders", query=account_query, base_url=selected_base_url), endpoint="orders", keys=("orders",), require_complete=True)
        if "orders" in categories else []
    )
    executions = (
        _bridge_array(_bridge_get_json("/executions", query=account_query, base_url=selected_base_url), endpoint="executions", keys=("executions",), require_complete=True)
        if "executions" in categories else []
    )
    records = _native_records_for_window(
        account=selected,
        orders=orders,
        executions=executions,
        categories=categories,
        window_start=window_start,
        window_end=window_end,
    )
    return {
        "success": True,
        "verified": True,
        "provider_key": "ninjatrader",
        "account_ref": selected["account_ref"],
        "installation_ref": selected["installation_ref"],
        "inventory_sha256": payload["inventory_sha256"],
        "records": records,
        "sync_window": {
            "start_at": window_start.isoformat().replace("+00:00", "Z"),
            "end_at": window_end.isoformat().replace("+00:00", "Z"),
        },
        "records_sha256": _canonical_sha256(records),
    }
