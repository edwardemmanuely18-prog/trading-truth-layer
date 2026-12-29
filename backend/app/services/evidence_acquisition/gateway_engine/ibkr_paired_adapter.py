"""Gateway Engine adapter for the paired local IBKR HTTPS bridge.

This adapter preserves the canonical IBKR snapshot contract while the customer
bridge owns the local TWS API socket. It never opens a public/customer socket.
"""
from __future__ import annotations

from typing import Any

from .models import GatewayType
from .adapters.base_adapter import BaseGatewayAdapter
from .adapters.ibkr_gateway_adapter import IBKRGatewaySnapshot
from .registry import ProviderDescriptor
from .ibkr_persistent_bridge import (
    IBKRBridgeAuthorizationError,
    IBKRBridgeConnectionError,
    request_ibkr_bridge_operation,
)


class IBKRPairedGatewayAdapter(BaseGatewayAdapter):
    """Remote-command adapter that returns the existing IBKR native snapshot."""

    def __init__(
        self,
        *,
        workspace_id: int,
        connection_id: str,
        pairing_token: str,
        environment: str,
        port: int = 4002,
        client_id: int = 1,
    ) -> None:
        super().__init__(
            provider_name="interactive_brokers",
            gateway_type=GatewayType.IBKR_GATEWAY,
        )
        self.workspace_id = int(workspace_id)
        self.connection_id = str(connection_id)
        self.pairing_token = str(pairing_token)
        self.environment = str(environment)
        self.port = int(port)
        self.client_id = int(client_id)
        self.descriptor = ProviderDescriptor(
            provider_name="interactive_brokers",
            gateway_type=GatewayType.IBKR_GATEWAY,
            provider_version="9.81.1",
            vendor="Interactive Brokers",
            description="Interactive Brokers Gateway through TTL paired local bridge",
            supports_streaming=True,
            supports_positions=True,
            supports_market_data=True,
            supports_account_information=True,
            supports_multi_account=True,
            supports_reconnection=True,
            supported_protocols=["IB Gateway", "TWS API", "TTL HTTPS paired bridge"],
        )
        self._managed_accounts: list[str] = []

    def _request(self, operation: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        envelope = request_ibkr_bridge_operation(
            workspace_id=self.workspace_id,
            connection_id=self.connection_id,
            pairing_token=self.pairing_token,
            operation=operation,
            payload=payload or {},
        )
        if not isinstance(envelope, dict):
            raise IBKRBridgeConnectionError("The local IBKR bridge returned an invalid response envelope.")
        if not envelope.get("ok"):
            error = envelope.get("error") or {}
            raise IBKRBridgeConnectionError(
                str(error.get("message") or "The local IBKR bridge rejected the requested operation.")
            )
        data = envelope.get("data")
        if not isinstance(data, dict):
            raise IBKRBridgeConnectionError("The local IBKR bridge returned an invalid response payload.")
        return data

    def initialize(self) -> None:
        if self.is_closed:
            raise RuntimeError("Cannot initialize a closed IBKR paired Gateway adapter.")
        self.mark_initialized()

    def connect(self) -> None:
        if self.is_closed:
            raise RuntimeError("Cannot connect a closed IBKR paired Gateway adapter.")
        if self.is_connected:
            return
        try:
            response = self._request("connect", {
                "environment": self.environment,
                "local_port": self.port,
                "client_id": self.client_id,
            })
            if not response.get("connected"):
                raise IBKRBridgeConnectionError("The local IBKR bridge did not confirm an authenticated Gateway API session.")
            self.mark_connected()
        except Exception as exc:
            self.mark_failed(exc)
            raise

    def discover_accounts(self) -> list[str]:
        response = self._request("discover_accounts")
        accounts = response.get("account_ids")
        if not isinstance(accounts, list):
            raise IBKRBridgeConnectionError("The local IBKR bridge returned an invalid managed-account response.")
        self._managed_accounts = [str(value).strip() for value in accounts if str(value).strip()]
        if not self._managed_accounts:
            raise IBKRBridgeConnectionError("IBKR Gateway returned no managed accounts.")
        return list(self._managed_accounts)

    @property
    def accounts(self) -> list[str]:
        return list(self._managed_accounts)

    def acquire(self) -> IBKRGatewaySnapshot:
        if not self.is_connected:
            raise IBKRBridgeConnectionError("The paired IBKR Gateway bridge is not connected.")
        response = self._request("acquire")
        snapshot = response.get("snapshot")
        if not isinstance(snapshot, dict):
            raise IBKRBridgeConnectionError("The local IBKR bridge returned an invalid evidence snapshot.")
        allowed = set(IBKRGatewaySnapshot.__dataclass_fields__)
        clean = {key: value for key, value in snapshot.items() if key in allowed}
        for key in allowed:
            clean.setdefault(key, [])
        self.record_acquisition()
        return IBKRGatewaySnapshot(**clean)

    def health(self) -> dict[str, Any]:
        if not self.is_connected:
            return {"connected": False, "transport": "paired_https_bridge"}
        try:
            result = self._request("health")
            return {
                "connected": bool(result.get("connected")),
                "transport": "paired_https_bridge",
                "bridge_online": True,
                "account_count": len(self._managed_accounts),
            }
        except Exception as exc:
            return {
                "connected": False,
                "transport": "paired_https_bridge",
                "bridge_online": False,
                "error": type(exc).__name__,
            }

    def diagnostics(self) -> dict[str, Any]:
        return {
            "ibkr": {
                "connected": self.is_connected,
                "transport": "paired_https_bridge",
                "workspace_id": self.workspace_id,
                "connection_id": self.connection_id,
                "local_api_port": self.port,
                "client_id": self.client_id,
                "account_count": len(self._managed_accounts),
            }
        }

    def ping(self) -> bool:
        try:
            return bool(self._request("health").get("connected"))
        except Exception:
            return False

    def disconnect(self) -> None:
        if self.is_closed:
            return
        try:
            if self.is_connected:
                self._request("disconnect")
        finally:
            self.mark_disconnected()

    def close(self) -> None:
        try:
            self.disconnect()
        finally:
            self.mark_closed()


__all__ = ["IBKRPairedGatewayAdapter", "IBKRBridgeAuthorizationError", "IBKRBridgeConnectionError"]
