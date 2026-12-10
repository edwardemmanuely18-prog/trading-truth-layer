"""
Trading Truth Layer (TTL)

Quantower Desktop Bridge

Provider-specific local transport client for the TTL Quantower native
desktop component.

The Quantower native component runs inside Quantower and uses the
official Quantower C# API. This Python bridge is only the TTL transport
and provider-specific observation boundary.

Expected native component transport:
    GET /ttl/v1/health
    GET /ttl/v1/snapshot

The snapshot is provider-native JSON. The bridge preserves it and exposes
typed convenience methods to QuantowerAdapter.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from typing import Any, Dict, Iterable, Optional
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


class QuantowerBridgeError(RuntimeError):
    """Raised when the TTL Quantower bridge cannot be used."""


@dataclass(frozen=True)
class QuantowerBridgeConfig:
    base_url: str = "http://127.0.0.1:17855"
    timeout_seconds: float = 10.0
    api_prefix: str = "/ttl/v1"

    @property
    def normalized_base_url(self) -> str:
        value = str(self.base_url).strip().rstrip("/")
        if not value:
            raise QuantowerBridgeError(
                "Quantower bridge base URL is empty."
            )
        return value


class QuantowerBridge:
    VERSION = "1.0"
    PROVIDER = "Quantower"
    PROTOCOL_VERSION = 1

    def __init__(
        self,
        *,
        base_url: str | None = None,
        timeout_seconds: float | None = None,
        api_prefix: str | None = None,
        account_id: str | None = None,
        account_name: str | None = None,
        environment: str | None = None,
        session_token: str | None = None,
    ) -> None:
        env_base = os.getenv("QUANTOWER_BRIDGE_URL")
        env_timeout = os.getenv("QUANTOWER_BRIDGE_TIMEOUT")
        env_prefix = os.getenv("QUANTOWER_BRIDGE_API_PREFIX")
        env_token = os.getenv("QUANTOWER_BRIDGE_TOKEN")

        try:
            resolved_timeout = (
                float(timeout_seconds)
                if timeout_seconds is not None
                else float(env_timeout or "10")
            )
        except (TypeError, ValueError) as exc:
            raise QuantowerBridgeError(
                "QUANTOWER_BRIDGE_TIMEOUT must be numeric."
            ) from exc

        self.config = QuantowerBridgeConfig(
            base_url=(
                base_url
                or env_base
                or "http://127.0.0.1:17855"
            ),
            timeout_seconds=resolved_timeout,
            api_prefix=(
                api_prefix
                or env_prefix
                or "/ttl/v1"
            ),
        )

        self.account_id = (
            str(account_id).strip()
            if account_id is not None and str(account_id).strip()
            else None
        )
        self.account_name = (
            str(account_name).strip()
            if account_name is not None and str(account_name).strip()
            else None
        )
        self.environment = (
            str(environment).strip().lower()
            if environment
            else None
        )
        self.session_token = session_token or env_token

        self._connected = False
        self._last_error: Optional[str] = None
        self._last_health: Dict[str, Any] = {}
        self._snapshot_cache: Optional[Dict[str, Any]] = None

    @property
    def base_url(self) -> str:
        return self.config.normalized_base_url

    @property
    def version(self) -> str:
        return self.VERSION

    @property
    def port(self) -> int | None:
        authority = self.base_url.split("://", 1)[-1].split("/", 1)[0]
        if ":" not in authority:
            return None
        try:
            return int(authority.rsplit(":", 1)[1])
        except ValueError:
            return None

    @property
    def provider_version(self) -> str:
        try:
            value = self.health().get("provider_version")
            return str(value) if value else "unknown"
        except Exception:
            return "unknown"

    def _host(self) -> str:
        authority = self.base_url.split("://", 1)[-1].split("/", 1)[0]
        return authority.split(":", 1)[0]

    def _path(self, suffix: str) -> str:
        prefix = self.config.api_prefix.strip("/")
        suffix = suffix.strip("/")
        return f"{self.base_url}/{prefix}/{suffix}"

    def _request(
        self,
        method: str,
        suffix: str,
        *,
        payload: Dict[str, Any] | None = None,
    ) -> Dict[str, Any]:
        url = self._path(suffix)
        headers = {
            "Accept": "application/json",
            "User-Agent": "TTL-QuantowerBridge/1.0",
        }

        if self.session_token:
            headers["Authorization"] = f"Bearer {self.session_token}"

        body = None
        if payload is not None:
            body = json.dumps(
                payload,
                separators=(",", ":"),
            ).encode("utf-8")
            headers["Content-Type"] = "application/json"

        request = Request(
            url=url,
            method=method.upper(),
            data=body,
            headers=headers,
        )

        try:
            with urlopen(
                request,
                timeout=self.config.timeout_seconds,
            ) as response:
                raw = response.read().decode(
                    "utf-8",
                    errors="replace",
                )
        except HTTPError as exc:
            try:
                raw = exc.read().decode(
                    "utf-8",
                    errors="replace",
                )
            except Exception:
                raw = ""
            raise QuantowerBridgeError(
                f"Quantower bridge HTTP {exc.code}: "
                f"{raw or exc.reason}"
            ) from exc
        except URLError as exc:
            raise QuantowerBridgeError(
                f"Unable to reach Quantower bridge at {url}: "
                f"{exc.reason}"
            ) from exc
        except TimeoutError as exc:
            raise QuantowerBridgeError(
                f"Quantower bridge request timed out: {url}"
            ) from exc
        except OSError as exc:
            raise QuantowerBridgeError(
                f"Quantower bridge transport error at {url}: {exc}"
            ) from exc

        if not raw.strip():
            return {}

        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise QuantowerBridgeError(
                f"Quantower bridge returned invalid JSON from {url}."
            ) from exc

        if not isinstance(data, dict):
            raise QuantowerBridgeError(
                "Quantower bridge response must be a JSON object."
            )

        if data.get("ok") is False:
            error = data.get("error")
            if isinstance(error, dict):
                message = (
                    error.get("message")
                    or error.get("detail")
                    or str(error)
                )
            else:
                message = str(error or "unknown bridge error")
            raise QuantowerBridgeError(message)

        return data

    # ------------------------------------------------------------------
    # Lifecycle / health
    # ------------------------------------------------------------------

    def connect(self) -> None:
        health = self.health()
        if not health.get("ok", False):
            raise QuantowerBridgeError(
                "Quantower bridge health check failed."
            )
        self._connected = True
        self._last_error = None
        self._snapshot_cache = None

    def disconnect(self) -> None:
        self._connected = False
        self._snapshot_cache = None

    def is_connected(self) -> bool:
        if not self._connected:
            return False
        try:
            return bool(self.health().get("ok", False))
        except QuantowerBridgeError as exc:
            self._last_error = str(exc)
            self._connected = False
            return False

    def health(self) -> Dict[str, Any]:
        try:
            data = self._request("GET", "health")
        except QuantowerBridgeError as exc:
            self._last_error = str(exc)
            return {
                "ok": False,
                "runtime_ready": False,
                "provider": self.PROVIDER,
                "transport": "HTTP/JSON",
                "host": self._host(),
                "port": self.port,
                "protocol_version": self.PROTOCOL_VERSION,
                "provider_version": None,
                "bridge_version": self.VERSION,
                "last_error": str(exc),
            }

        result = {
            "ok": bool(data.get("ok", True)),
            "runtime_ready": bool(
                data.get("runtime_ready", True)
            ),
            "provider": data.get(
                "provider",
                self.PROVIDER,
            ),
            "transport": data.get(
                "transport",
                "HTTP/JSON",
            ),
            "host": data.get(
                "host",
                self._host(),
            ),
            "port": data.get(
                "port",
                self.port,
            ),
            "protocol_version": data.get(
                "protocol_version",
                self.PROTOCOL_VERSION,
            ),
            "provider_version": data.get(
                "provider_version",
            ),
            "bridge_version": data.get(
                "bridge_version",
                self.VERSION,
            ),
            "last_error": data.get("last_error"),
        }
        self._last_health = result
        self._last_error = result.get("last_error")
        return result

    def diagnostics(self) -> Dict[str, Any]:
        health = self.health()
        result = {
            "runtime_ready": health.get(
                "runtime_ready",
                False,
            ),
            "bridge_version": health.get(
                "bridge_version",
                self.VERSION,
            ),
            "protocol_version": health.get(
                "protocol_version",
                self.PROTOCOL_VERSION,
            ),
            "transport": health.get(
                "transport",
                "HTTP/JSON",
            ),
            "host": health.get("host"),
            "port": health.get("port"),
            "provider_version": health.get(
                "provider_version",
            ),
            "trading_supported": None,
            "market_data_acquisition": None,
            "account_count": None,
            "last_error": health.get("last_error"),
        }

        try:
            snapshot = self.refresh()
            diagnostics = snapshot.get("diagnostics")
            if isinstance(diagnostics, dict):
                result.update(diagnostics)
            result["account_count"] = len(
                self.accounts_from_snapshot(snapshot)
            )
        except QuantowerBridgeError as exc:
            result["last_error"] = str(exc)

        return result

    # ------------------------------------------------------------------
    # Snapshot
    # ------------------------------------------------------------------

    def refresh(self) -> Dict[str, Any]:
        snapshot = self._request(
            "GET",
            "snapshot",
        )
        if isinstance(snapshot.get("data"), dict):
            snapshot = dict(snapshot["data"])

        snapshot["_ttl_bridge"] = {
            "provider": self.PROVIDER,
            "bridge_version": self.VERSION,
            "protocol_version": self.PROTOCOL_VERSION,
            "transport": "HTTP/JSON",
        }
        self._snapshot_cache = dict(snapshot)
        return dict(snapshot)

    def _snapshot(self) -> Dict[str, Any]:
        if self._snapshot_cache is None:
            return self.refresh()
        return dict(self._snapshot_cache)

    def native_snapshot(self) -> Dict[str, Any]:
        return self._snapshot()

    # ------------------------------------------------------------------
    # Account selection
    # ------------------------------------------------------------------

    @staticmethod
    def accounts_from_snapshot(
        snapshot: Dict[str, Any],
    ) -> list[Dict[str, Any]]:
        accounts = snapshot.get("accounts")
        if isinstance(accounts, list):
            return [
                dict(item)
                for item in accounts
                if isinstance(item, dict)
            ]
        account = snapshot.get("account")
        return [dict(account)] if isinstance(account, dict) else []

    def resolve_account(
        self,
        accounts: Iterable[Dict[str, Any]] | None = None,
    ) -> Optional[Dict[str, Any]]:
        normalized = [
            dict(item)
            for item in (
                accounts
                if accounts is not None
                else self.accounts()
            )
            if isinstance(item, dict)
        ]

        if self.account_id:
            for item in normalized:
                candidates = (
                    item.get("account_id"),
                    item.get("account_number"),
                    item.get("id"),
                    item.get("login"),
                )
                if any(
                    value is not None
                    and str(value).strip() == self.account_id
                    for value in candidates
                ):
                    return item

        if self.account_name:
            target = self.account_name.casefold()
            for item in normalized:
                candidates = (
                    item.get("account_name"),
                    item.get("name"),
                    item.get("Name"),
                )
                if any(
                    isinstance(value, str)
                    and value.strip().casefold() == target
                    for value in candidates
                ):
                    return item

        for item in normalized:
            if item.get("selected") is True:
                return item

        for item in normalized:
            if item.get("connected") is True and len(normalized) == 1:
                return item

        # A multi-account Quantower runtime must never silently bind TTL to
        # an arbitrary account. Require an explicit provider-native account
        # selection (account_id/account_name or the bridge's selected marker)
        # when more than one account is exposed.
        if len(normalized) > 1:
            for item in normalized:
                if item.get("selected") is True:
                    return item
            raise QuantowerBridgeError(
                "Quantower exposes multiple trading accounts but no explicit "
                "TTL account selection was provided. Select an account by "
                "account_id or account_name before acquiring evidence."
            )

        return normalized[0] if normalized else None

    def accounts(self) -> list[Dict[str, Any]]:
        return self.accounts_from_snapshot(
            self._snapshot()
        )

    def account(self) -> Dict[str, Any]:
        selected = self.resolve_account()
        if selected is None:
            return {
                "account_id": self.account_id,
                "account_name": self.account_name,
                "connection_status": "unavailable",
                "provider": self.PROVIDER,
            }

        return {
            **selected,
            "provider": selected.get(
                "provider",
                self.PROVIDER,
            ),
        }

    # ------------------------------------------------------------------
    # Evidence surfaces
    # ------------------------------------------------------------------

    def financial(self) -> Dict[str, Any]:
        """Return financial evidence for the selected native account.

        Quantower's native snapshot publishes ``financial`` as a list of
        per-account financial records. TTL's adapter contract expects the
        singular financial record corresponding to the selected account.
        Resolve that record deterministically using the same account context
        used by :meth:`account`, preferring the provider's explicit
        ``selected`` marker and then matching the canonical account identity.
        """
        snapshot = self._snapshot()
        raw = snapshot.get("financial")

        selected = self.account()
        selected_id = (
            selected.get("account_id")
            or selected.get("account_number")
            or selected.get("id")
        )
        selected_name = (
            selected.get("account_name")
            or selected.get("name")
        )

        candidates: list[Dict[str, Any]] = []
        if isinstance(raw, dict):
            candidates = [dict(raw)]
        elif isinstance(raw, list):
            candidates = [
                dict(item)
                for item in raw
                if isinstance(item, dict)
            ]

        value: Dict[str, Any] | None = None

        # 1. Prefer the provider's explicit selected marker.
        for item in candidates:
            if item.get("selected") is True:
                value = item
                break

        # 2. Match canonical account identity.
        if value is None and selected_id is not None:
            for item in candidates:
                candidate_id = (
                    item.get("account_id")
                    or item.get("account_number")
                    or item.get("id")
                )
                if (
                    candidate_id is not None
                    and str(candidate_id) == str(selected_id)
                ):
                    value = item
                    break

        # 3. Match account name when an ID is unavailable.
        if value is None and selected_name:
            target = str(selected_name).strip().casefold()
            for item in candidates:
                candidate_name = (
                    item.get("account_name")
                    or item.get("name")
                )
                if (
                    isinstance(candidate_name, str)
                    and candidate_name.strip().casefold() == target
                ):
                    value = item
                    break

        # 4. If the provider supplied exactly one financial record, use it.
        if value is None and len(candidates) == 1:
            value = candidates[0]

        if value is None:
            value = {}

        native_id = (
            value.get("account_id")
            or value.get("account_number")
            or value.get("id")
        )

        if (
            selected_id is not None
            and native_id is not None
            and str(selected_id) != str(native_id)
        ):
            raise QuantowerBridgeError(
                "Quantower financial evidence account does not match "
                "the selected canonical account."
            )

        value.setdefault("supported", bool(value))
        value.setdefault("account_id", selected_id)
        value.setdefault("account_name", selected_name)
        value.setdefault(
            "source",
            "QUANTOWER.NATIVE_ACCOUNT",
        )
        return value

    @staticmethod
    def _record_account_identity(item: Any) -> tuple[Any, Any]:
        if not isinstance(item, dict):
            return None, None
        account_id = (
            item.get("account_id")
            or item.get("accountId")
            or item.get("account_number")
            or item.get("AccountId")
            or item.get("login")
        )
        account_name = (
            item.get("account_name")
            or item.get("accountName")
            or item.get("Account")
            or item.get("account")
            or item.get("name")
        )
        return account_id, account_name

    def _scope_account_collection(self, items: Any) -> Any:
        """Return only records attributable to the selected native account."""
        if not isinstance(items, list):
            return items

        accounts = self.accounts()
        if len(accounts) <= 1:
            return list(items)

        selected = self.account()
        selected_id, selected_name = self._record_account_identity(selected)
        selected_id = str(selected_id).strip() if selected_id is not None else None
        selected_name = (
            str(selected_name).strip().casefold()
            if selected_name is not None
            else None
        )

        scoped: list[Any] = []
        for item in items:
            item_id, item_name = self._record_account_identity(item)
            if item_id is not None and selected_id is not None:
                if str(item_id).strip() == selected_id:
                    scoped.append(item)
                continue
            if item_name is not None and selected_name is not None:
                if str(item_name).strip().casefold() == selected_name:
                    scoped.append(item)
                continue
            # In a multi-account runtime an unscoped trading record cannot be
            # safely attributed to this connection. Preserve the trust gate by
            # omitting it rather than leaking another account's evidence.

        return scoped

    def symbols(self) -> Any:
        return self._snapshot().get("symbols", [])

    def prices(self) -> Any:
        return self._snapshot().get("prices", [])

    def orders(self) -> Any:
        return self._scope_account_collection(
            self._snapshot().get("orders", [])
        )

    def executions(self) -> Any:
        snapshot = self._snapshot()
        return self._scope_account_collection(
            snapshot.get("executions", snapshot.get("fills", []))
        )

    def deals(self) -> Any:
        return self._scope_account_collection(
            self._snapshot().get("deals", [])
        )

    def trades(self) -> Any:
        snapshot = self._snapshot()
        return self._scope_account_collection(
            snapshot.get("trades", snapshot.get("trade_history", []))
        )

    def positions(self) -> Any:
        return self._scope_account_collection(
            self._snapshot().get("positions", [])
        )

    def history(self) -> Any:
        snapshot = self._snapshot()
        return self._scope_account_collection(
            snapshot.get("history", snapshot.get("orders_history", []))
        )

    def activity(self) -> Any:
        snapshot = self._snapshot()
        return self._scope_account_collection(
            snapshot.get("activity", snapshot.get("activities", []))
        )

    def terminal(self) -> Any:
        snapshot = self._snapshot()
        return snapshot.get(
            "terminal",
            {
                "name": self.PROVIDER,
                "version": snapshot.get(
                    "provider_version"
                ),
            },
        )

    def user(self) -> Any:
        return self._snapshot().get("user", {})

    def broker(self) -> Any:
        return self._snapshot().get("broker", {})

    def server(self) -> Any:
        return self._snapshot().get("server", {})


def build_bridge_from_connection_config(
    *,
    credentials: Dict[str, Any] | None = None,
    environment: str | None = None,
) -> QuantowerBridge:
    credentials = credentials or {}

    account_id = (
        credentials.get("account_id")
        or credentials.get("account")
        or credentials.get("login")
        or credentials.get("account_number")
    )

    account_name = (
        credentials.get("account_name")
        or credentials.get("account_label")
    )

    base_url = (
        credentials.get("bridge_url")
        or credentials.get("base_url")
    )

    timeout = credentials.get(
        "bridge_timeout_seconds"
    )
    api_prefix = credentials.get(
        "bridge_api_prefix"
    )
    token = credentials.get("bridge_token")

    return QuantowerBridge(
        base_url=(
            str(base_url)
            if base_url
            else None
        ),
        timeout_seconds=(
            float(timeout)
            if timeout is not None
            else None
        ),
        api_prefix=(
            str(api_prefix)
            if api_prefix
            else None
        ),
        account_id=(
            str(account_id)
            if account_id is not None
            else None
        ),
        account_name=(
            str(account_name)
            if account_name is not None
            else None
        ),
        environment=environment,
        session_token=(
            str(token)
            if token
            else None
        ),
    )


def build_default_bridge() -> QuantowerBridge:
    return build_bridge_from_connection_config()


__all__ = [
    "QuantowerBridge",
    "QuantowerBridgeConfig",
    "QuantowerBridgeError",
    "build_bridge_from_connection_config",
    "build_default_bridge",
]
