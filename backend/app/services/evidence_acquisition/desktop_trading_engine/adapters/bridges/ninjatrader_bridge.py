"""
Trading Truth Layer (TTL)
NinjaTrader native bridge client.

This is intentionally provider-native and thin. The NinjaTrader Desktop AddOn
runs locally and exposes evidence-only HTTP endpoints. This client reads that
endpoint and provides the method surface expected by NinjaTraderAdapter.

Local mode:
    NINJATRADER_BRIDGE_URL=http://127.0.0.1:17843

Optional live-domain forwarding (desktop agent -> TTL live API):
    TTL_LIVE_INGEST_URL=https://your-live-domain.example/api/...
    TTL_LIVE_INGEST_TOKEN=...

The live-domain setting is outbound only. The NinjaTrader AddOn remains bound
only to loopback; a hosted backend must never be expected to reach the user's
127.0.0.1 directly.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

import requests


class NinjaTraderBridgeError(RuntimeError):
    """Raised when the native NinjaTrader bridge cannot satisfy a request."""


@dataclass
class NinjaTraderBridge:
    base_url: str = "http://127.0.0.1:17843"
    timeout: float = 10.0
    api_key: Optional[str] = None
    account_id: Optional[str] = None
    account_name: Optional[str] = None
    live_ingest_url: Optional[str] = None
    live_ingest_token: Optional[str] = None

    def __post_init__(self) -> None:
        self.base_url = self.base_url.rstrip("/")
        self.session = requests.Session()
        if self.api_key:
            self.session.headers.update(
                {"Authorization": f"Bearer {self.api_key}"}
            )

    @classmethod
    def from_environment(cls) -> "NinjaTraderBridge":
        return cls(
            base_url=os.getenv(
                "NINJATRADER_BRIDGE_URL",
                "http://127.0.0.1:17843",
            ),
            timeout=float(os.getenv("NINJATRADER_BRIDGE_TIMEOUT", "10")),
            api_key=os.getenv("NINJATRADER_BRIDGE_API_KEY"),
            account_id=os.getenv("NINJATRADER_ACCOUNT_ID"),
            account_name=os.getenv("NINJATRADER_ACCOUNT_NAME"),
            live_ingest_url=os.getenv("TTL_LIVE_INGEST_URL"),
            live_ingest_token=os.getenv("TTL_LIVE_INGEST_TOKEN"),
        )

    def connect(self) -> None:
        result = self.health()
        if not result.get("ok"):
            raise NinjaTraderBridgeError(
                f"NinjaTrader bridge is not ready: {result}"
            )

    def disconnect(self) -> None:
        self.session.close()

    def is_connected(self) -> bool:
        try:
            return bool(self.health().get("ok"))
        except Exception:
            return False

    def health(self) -> Dict[str, Any]:
        return self._get_json("/health")

    def diagnostics(self) -> Dict[str, Any]:
        return self._get_json("/diagnostics")

    def accounts(self) -> List[Dict[str, Any]]:
        data = self._get_json("/accounts")
        return data if isinstance(data, list) else []

    def snapshot(self) -> Any:
        return self._get_json(
            "/snapshot",
            self._account_query(),
        )

    def account(self) -> Optional[Dict[str, Any]]:
        """Resolve the singular account context consistently.

        Priority:
          1. Explicit account_id/account_name supplied by the connection.
          2. Connected external/provider account.
          3. Any connected account.
          4. First discovered account.

        IMPORTANT:
        When no account filter is configured, do NOT treat the first item
        returned by /accounts as the selected account. NinjaTrader commonly
        exposes built-in Simulator/Playback accounts before the real connected
        broker/demo account.
        """
        accounts = self.accounts()

        # Only honor _select_accounts() when the connection explicitly
        # requested an account ID or account name.
        if self.account_id or self.account_name:
            selected = self._select_accounts(accounts)
            if selected:
                return dict(selected[0])

        connected = [
            item
            for item in accounts
            if str(item.get("connection_status", "")).strip().lower()
            == "connected"
        ]

        if connected:
            external = [
                item
                for item in connected
                if str(item.get("provider", "")).strip().lower()
                not in {"simulator", "playback"}
            ]

            if external:
                return dict(external[0])

            return dict(connected[0])

        return dict(accounts[0]) if accounts else None

    def financial(self) -> Any:
        """Return financial data for the same account as account()."""
        account = self.account()
        if not isinstance(account, dict):
            return None

        account_id = account.get("account_id")
        account_name = account.get("account_name")

        if account_id is not None:
            snap = self._get_json("/snapshot", {"accountId": str(account_id)})
        elif account_name:
            snap = self._get_json("/snapshot", {"accountName": str(account_name)})
        else:
            snap = self.snapshot()

        selected = self._select_snapshot_accounts(snap)
        if not selected:
            return None
        return selected[0].get("financial")

    def terminal(self) -> Dict[str, Any]:
        health = self.health()
        return {
            "provider": "NinjaTrader",
            "version": health.get("provider_version"),
            "bridge_version": health.get("bridge_version"),
        }

    def user(self) -> Optional[Dict[str, Any]]:
        account = self.account()
        if not account:
            return None
        return {
            "id": account.get("account_id"),
            "name": account.get("primary_user"),
        }

    def broker(self) -> Optional[Dict[str, Any]]:
        account = self.account()
        if not account:
            return None
        return {"name": account.get("provider")}

    def server(self) -> Optional[Dict[str, Any]]:
        account = self.account()
        if not isinstance(account, dict):
            return None
        return {
            "name": account.get("provider"),
            "connection_status": account.get("connection_status"),
            "provider": account.get("provider"),
        }

    def symbols(self) -> List[Any]:
        # Market-data enumeration is deliberately not fabricated here.
        return []

    def prices(self) -> List[Any]:
        # Price acquisition is not part of the account evidence bridge.
        return []

    def orders(self) -> List[Dict[str, Any]]:
        return self._get_json("/orders", self._account_query())

    def executions(self) -> List[Dict[str, Any]]:
        return self._get_json("/executions", self._account_query())

    def positions(self) -> List[Dict[str, Any]]:
        return self._get_json("/positions", self._account_query())

    def history(self) -> Dict[str, Any]:
        return self._get_json("/history", self._account_query())

    def activity(self) -> List[Dict[str, Any]]:
        return self._get_json("/activity", self._account_query())

    def deals(self) -> Dict[str, Any]:
        return {
            "supported": False,
            "data": [],
            "reason": (
                "NinjaTrader native Account evidence is represented by "
                "orders/executions/positions; a separate provider Deal object "
                "has not been established."
            ),
        }

    def trades(self) -> List[Dict[str, Any]]:
        # Keep trade matching downstream/provider-neutral. Do not invent a
        # trade model from incomplete executions here.
        return []

    def publish_snapshot(
        self,
        payload: Dict[str, Any],
    ) -> Optional[Dict[str, Any]]:
        """Optionally push a canonical payload to the TTL live domain."""
        if not self.live_ingest_url:
            return None

        headers = {"Content-Type": "application/json"}
        if self.live_ingest_token:
            headers["Authorization"] = f"Bearer {self.live_ingest_token}"

        response = requests.post(
            self.live_ingest_url,
            json=payload,
            headers=headers,
            timeout=self.timeout,
        )
        response.raise_for_status()

        if not response.content:
            return {"status_code": response.status_code}

        try:
            return response.json()
        except ValueError:
            return {
                "status_code": response.status_code,
                "text": response.text,
            }

    def _account_query(self) -> Dict[str, str]:
        query: Dict[str, str] = {}
        if self.account_id:
            query["accountId"] = self.account_id
        elif self.account_name:
            query["accountName"] = self.account_name
        return query

    def _get_json(
        self,
        path: str,
        params: Optional[Dict[str, str]] = None,
    ) -> Any:
        url = f"{self.base_url}{path}"
        try:
            response = self.session.get(
                url,
                params=params or {},
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            raise NinjaTraderBridgeError(
                f"NinjaTrader bridge request failed: {url}: {exc}"
            ) from exc

        if response.status_code >= 400:
            raise NinjaTraderBridgeError(
                f"NinjaTrader bridge returned HTTP {response.status_code}: "
                f"{response.text[:500]}"
            )

        try:
            return response.json()
        except ValueError as exc:
            raise NinjaTraderBridgeError(
                f"NinjaTrader bridge returned invalid JSON from {url}"
            ) from exc

    def _select_accounts(
        self,
        accounts: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        if self.account_id:
            return [
                a for a in accounts
                if str(a.get("account_id")) == str(self.account_id)
            ]
        if self.account_name:
            return [
                a for a in accounts
                if str(a.get("account_name", "")).lower()
                == self.account_name.lower()
            ]
        return accounts

    def _select_snapshot_accounts(self, snapshot: Any) -> List[Dict[str, Any]]:
        if not isinstance(snapshot, list):
            return []
        selected = []
        for item in snapshot:
            account = item.get("account", {}) if isinstance(item, dict) else {}
            account_id = account.get("account_id")
            account_name = account.get("account_name")
            if self.account_id and str(account_id) != str(self.account_id):
                continue
            if self.account_name and str(account_name).lower() != self.account_name.lower():
                continue
            selected.append(item)
        return selected or snapshot


def build_default_bridge() -> NinjaTraderBridge:
    """Construct the production client from environment configuration."""
    return NinjaTraderBridge.from_environment()

def build_bridge_from_connection_config(
    *,
    credentials: Optional[Dict[str, Any]] = None,
    environment: str = "development",
) -> NinjaTraderBridge:
    """
    Construct the NinjaTrader bridge from the canonical TTL provider
    connection configuration.

    The frontend does not need to provide the local bridge endpoint.
    The desktop NinjaTrader bridge defaults to 127.0.0.1:17843.
    """
    cfg = credentials or {}

    endpoint = (
        cfg.get("bridge_endpoint")
        or cfg.get("endpoint")
        or os.getenv("NINJATRADER_BRIDGE_URL")
        or "http://127.0.0.1:17843"
    )

    api_key = (
        cfg.get("bridge_api_key")
        or cfg.get("api_key")
        or os.getenv("NINJATRADER_BRIDGE_API_KEY")
    )

    account_id = cfg.get("account_id")
    account_name = cfg.get("account_name")

    live_ingest_url = (
        cfg.get("live_ingest_url")
        or cfg.get("ttl_live_ingest_url")
        or os.getenv("TTL_LIVE_INGEST_URL")
    )

    live_ingest_token = (
        cfg.get("live_ingest_token")
        or cfg.get("ttl_live_ingest_token")
        or os.getenv("TTL_LIVE_INGEST_TOKEN")
    )

    timeout_value = cfg.get("timeout", 10.0)

    try:
        timeout = float(timeout_value)
    except (TypeError, ValueError):
        timeout = 10.0

    return NinjaTraderBridge(
        base_url=str(endpoint),
        timeout=timeout,
        api_key=str(api_key) if api_key else None,
        account_id=str(account_id) if account_id not in (None, "") else None,
        account_name=(
            str(account_name)
            if account_name not in (None, "")
            else None
        ),
        live_ingest_url=(
            str(live_ingest_url)
            if live_ingest_url
            else None
        ),
        live_ingest_token=(
            str(live_ingest_token)
            if live_ingest_token
            else None
        ),
    )

