"""
Trading Truth Layer (TTL)
Universal Evidence Adapter (UEA)

Sierra Chart Desktop Adapter.

The adapter is deliberately thin:
- provider connection lifecycle
- provider-native evidence acquisition
- provider-native -> canonical acquisition mapping
- shared normalizer boundary

Transport/account selection is delegated to SierraChartBridge.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, Optional

from .base_adapter import BaseDesktopAdapter
from ..normalizer import desktop_evidence_normalizer
from ..verification import VerificationSnapshot
from .bridges.sierrachart_bridge import (
    SierraChartBridge,
    SierraChartBridgeError,
    build_bridge_from_connection_config,
    build_default_bridge,
)


class SierraChartAdapter(BaseDesktopAdapter):
    """Thin provider adapter over the Sierra Chart evidence bridge."""

    @classmethod
    def from_connection_config(
        cls,
        *,
        credentials: Dict[str, Any],
        environment: str,
    ) -> "SierraChartAdapter":
        bridge = build_bridge_from_connection_config(
            credentials=credentials or {},
            environment=environment,
        )
        return cls(
            bridge=bridge,
            connection_environment=environment,
        )

    def __init__(
        self,
        bridge: Optional[SierraChartBridge] = None,
        connection_environment: Optional[str] = None,
    ) -> None:
        self.bridge = bridge or build_default_bridge()
        self.connection_environment = (
            str(connection_environment).strip().lower()
            if connection_environment
            else None
        )

    @property
    def provider_name(self) -> str:
        return "Sierra Chart"

    @property
    def provider_version(self) -> str:
        try:
            health = self.bridge.health()
            return str(health.get("provider_version") or "unknown")
        except Exception:
            return str(getattr(self.bridge, "version", "unknown"))

    def connect(self) -> None:
        self.bridge.connect()

    def disconnect(self) -> None:
        self.bridge.disconnect()

    def is_connected(self) -> bool:
        return self.bridge.is_connected()

    def _build_terminal(self) -> Any:
        return self.bridge.terminal()

    def _build_user(self) -> Any:
        return self.bridge.user()

    def _build_broker(self) -> Any:
        return self.bridge.broker()

    def _build_server(self) -> Any:
        """
        Build the canonical Sierra server/runtime surface.

        Sierra's current DTC server response does not expose a conventional
        broker-server name/version through the server object, so preserve the
        authoritative DTC runtime identity from the bridge configuration and
        provider health/version surface.
        """
        native = self.bridge.server()

        if isinstance(native, dict):
            server = dict(native)
        else:
            server = {}

        provider_version = self.provider_version

        # The native Sierra response may contain the keys with None values.
        # Therefore use truthiness checks rather than setdefault().
        if not server.get("server_name"):
            server["server_name"] = "Sierra Chart DTC Server"

        host = getattr(self.bridge, "host", None)
        port = getattr(self.bridge, "port", None)

        if not server.get("server_location") and host:
            server["server_location"] = (
                f"{host}:{port}"
                if port is not None
                else str(host)
            )

        if not server.get("server_version") and provider_version:
            server["server_version"] = provider_version

        if not server.get("environment") and self.connection_environment:
            server["environment"] = self.connection_environment

        return server

    def _build_accounts(self) -> list[dict[str, Any]]:
        accounts = self.bridge.accounts()
        return accounts if isinstance(accounts, list) else []

    def _resolve_account_context(
        self,
        accounts: Optional[list[dict[str, Any]]] = None,
    ) -> Optional[dict[str, Any]]:
        """
        Resolve one canonical account without trusting array position.

        Priority:
        1. explicit account_id
        2. explicit account_name
        3. exactly one connected account
        4. one unambiguous account
        5. bridge.account() fallback
        """
        accounts = accounts if accounts is not None else self._build_accounts()
        accounts = accounts or []

        configured_id = getattr(self.bridge, "account_id", None)
        configured_name = getattr(self.bridge, "account_name", None)

        if configured_id:
            for item in accounts:
                if str(item.get("account_id")) == str(configured_id):
                    return dict(item)

        if configured_name:
            for item in accounts:
                if (
                    str(item.get("account_name", "")).strip().lower()
                    == str(configured_name).strip().lower()
                ):
                    return dict(item)

        connected = [
            item
            for item in accounts
            if str(item.get("connection_status", "")).strip().lower()
            in {"connected", "online", "active"}
        ]

        if len(connected) == 1:
            return dict(connected[0])

        if len(accounts) == 1:
            return dict(accounts[0])

        fallback = self.bridge.account()
        return dict(fallback) if isinstance(fallback, dict) else None

    @staticmethod
    def _normalize_account_provenance(account: Any) -> dict[str, Any] | None:
        """Preserve Sierra-native account identity and provenance only."""
        if not isinstance(account, dict):
            return None
        normalized = dict(account)
        normalized.setdefault("provider", "Sierra Chart")
        normalized.setdefault("platform", "Desktop Trading Engine")
        normalized.setdefault("source", "DTC.TRADE_ACCOUNT_RESPONSE")
        return normalized

    def _build_account(
        self,
        accounts: Optional[list[dict[str, Any]]] = None,
    ) -> Any:
        return self._normalize_account_provenance(
            self._resolve_account_context(accounts)
        )

    def _build_financial(self) -> Any:
        return self.bridge.financial()

    def _build_symbols(self) -> Any:
        return self.bridge.symbols()

    @staticmethod
    def _collect_evidence_symbols(*surfaces: Any) -> set[str]:
        """Collect symbol identities actually observed in trading evidence."""
        names: set[str] = set()

        for surface in surfaces:
            if not isinstance(surface, list):
                continue

            for item in surface:
                if not isinstance(item, dict):
                    continue

                value = (
                    item.get("symbol")
                    or item.get("Symbol")
                    or item.get("instrument")
                    or item.get("Instrument")
                )
                if value is None:
                    continue

                name = str(value).strip()
                if name:
                    names.add(name)

        return names

    def _build_relevant_symbols(
        self,
        *,
        positions: Any,
        orders: Any,
        executions: Any,
        history: Any,
    ) -> list[dict[str, Any]]:
        """Return only symbols represented by the acquired Sierra evidence."""
        relevant_names = self._collect_evidence_symbols(
            positions,
            orders,
            executions,
            history,
        )

        if not relevant_names:
            return []

        available = self._build_symbols()
        selected: list[dict[str, Any]] = []
        selected_names: set[str] = set()

        if isinstance(available, list):
            for item in available:
                if not isinstance(item, dict):
                    continue

                value = item.get("symbol") or item.get("name")
                if value is None:
                    continue

                name = str(value).strip()
                if name.upper() not in {n.upper() for n in relevant_names}:
                    continue

                selected.append(dict(item))
                selected_names.add(name.upper())

        # Preserve symbols that are directly evidenced by positions/orders/fills
        # even when Sierra has not supplied a separate security-definition record.
        for name in sorted(relevant_names):
            if name.upper() in selected_names:
                continue

            selected.append(
                {
                    "name": name,
                    "symbol": name,
                    "source": "derived_from_sierra_trading_evidence",
                    "evidence_relevant": True,
                }
            )

        return selected

    def _build_prices(self) -> Any:
        return self.bridge.prices()

    def _build_orders(self) -> Any:
        return self.bridge.orders()

    def _build_executions(self) -> Any:
        """
        Map Sierra DTC historical-fill records into the canonical desktop
        execution field names expected by DesktopEvidencePackage.

        Provider-native values remain preserved in the returned dictionary;
        the canonical aliases are added at this provider boundary so the
        shared normalizer does not need Sierra-specific logic.
        """
        raw = self.bridge.executions()

        if not isinstance(raw, list):
            return raw

        normalized: list[Any] = []

        for execution in raw:
            if not isinstance(execution, dict):
                normalized.append(execution)
                continue

            quantity = execution.get("quantity")
            price = execution.get("price")
            symbol = (
                execution.get("symbol")
                or execution.get("instrument")
            )
            exchange = execution.get("exchange")

            side = execution.get("side_text")
            if side is None:
                native_side = execution.get("side")
                side = (
                    "BUY"
                    if native_side == 1
                    else "SELL"
                    if native_side == 2
                    else native_side
                )

            execution_time = execution.get("timestamp")
            if isinstance(execution_time, (int, float)):
                try:
                    execution_time = datetime.fromtimestamp(
                        float(execution_time),
                        tz=timezone.utc,
                    )
                except (OverflowError, OSError, ValueError):
                    execution_time = None

            item = dict(execution)

            item.update(
                {
                    # Canonical desktop execution fields.
                    "symbol": symbol,
                    "asset_class": execution.get("asset_class"),
                    "exchange": exchange,
                    "market": execution.get("market"),
                    "side": side,
                    "execution_price": price,
                    "execution_quantity": quantity,
                    "execution_time": execution_time,
                    "execution_reference": (
                        execution.get("execution_id")
                    ),
                    "account_id": execution.get("account_id")
                    or execution.get("TradeAccount"),
                    "order_id": execution.get("order_id")
                    or execution.get("ServerOrderID"),
                    "entry_exit": execution.get("OpenClose"),
                    "position_quantity": execution.get("PositionQuantity"),
                    "info_text": execution.get("InfoText"),
                    "exchange_order_id": execution.get("ExchangeOrderID"),
                    "provider_execution_id": execution.get("UniqueExecutionID"),
                    "source": execution.get("source_surface")
                    or "DTC.HISTORICAL_ORDER_FILL_RESPONSE",

                    # Compatibility aliases used elsewhere in the
                    # desktop acquisition model.
                    "volume": quantity,
                    "price": price,
                    "venue": exchange,
                    "fees": execution.get("fee"),
                }
            )

            normalized.append(item)

        return normalized

    def _build_deals(self) -> Any:
        return self.bridge.deals()

    def _build_trades(self) -> Any:
        return self.bridge.trades()

    def _build_positions(self) -> Any:
        return self.bridge.positions()

    def _build_history(self) -> Any:
        return self.bridge.history()

    def _build_activity(self) -> Any:
        return self.bridge.activity()

    def get_verification_snapshot(self) -> VerificationSnapshot:
        terminal = self._build_terminal()
        accounts = self._build_accounts()
        account = self._build_account(accounts)

        user = (
            self._build_user()
            if account is None
            else {
                "id": account.get("account_id"),
                "name": account.get("account_name"),
            }
        )

        # Broker and server are independent native evidence surfaces.
        # Never derive either one from account fields when the bridge exposes
        # authoritative provider-native surfaces.
        broker = self._build_broker()
        server = self._build_server()

        account_id = None
        if isinstance(account, dict):
            account_id = (
                account.get("account_id")
                or account.get("account_name")
                or account.get("id")
            )

        terminal_version = None
        if isinstance(terminal, dict):
            terminal_version = (
                terminal.get("version")
                or terminal.get("provider_version")
                or terminal.get("terminal_version")
            )

        broker_value = (
            broker.get("name")
            if isinstance(broker, dict)
            else broker
        )
        server_value = (
            server.get("name")
            if isinstance(server, dict)
            else server
        )

        return VerificationSnapshot(
            provider=self.provider_name,
            provider_version=self.provider_version,
            connected=self.is_connected(),
            account_id=str(account_id) if account_id is not None else None,
            broker=str(broker_value) if broker_value is not None else None,
            server=str(server_value) if server_value is not None else None,
            terminal=self.provider_name,
            terminal_version=(
                str(terminal_version)
                if terminal_version is not None
                else self.provider_version
            ),
            metadata={
                "account_available": account is not None,
                "accounts_available": bool(accounts),
                "account_count": len(accounts),
                "multi_account_native": True,
                "connection_environment": self.connection_environment,
                "bridge_runtime_ready": self.is_connected(),
            },
        )

    def acquire(self) -> Dict[str, Any]:
        accounts = self._build_accounts()
        account = self._build_account(accounts)

        # Account identity comes from the selected native account record.
        # Broker and server remain independent native bridge surfaces.
        user = (
            {
                "id": account.get("account_id"),
                "name": account.get("account_name"),
            }
            if account is not None
            else self._build_user()
        )
        broker = self._build_broker()
        server = self._build_server()

        # Acquire trading evidence before deriving the symbol universe so
        # synchronization remains scoped to symbols actually represented by
        # Sierra evidence.
        orders = self._build_orders()
        executions = self._build_executions()
        positions = self._build_positions()
        history = self._build_history()

        symbols = self._build_relevant_symbols(
            positions=positions,
            orders=orders,
            executions=executions,
            history=history,
        )

        payload: Dict[str, Any] = {
            "connector_name": self.provider_name,
            "connector_version": self.provider_version,
            "schema_version": "1.0",
            "terminal": self._build_terminal(),
            "user": user,
            "broker": broker,
            "server": server,
            "account": account,
            "accounts": accounts,
            "connection_context": {
                "environment": self.connection_environment,
                "source": "TTL ProviderConnection environment",
            },
            "financial": self._build_financial(),
            "symbols": symbols,
            "prices": self._build_prices(),
            "orders": orders,
            "executions": executions,
            "deals": self._build_deals(),
            "trades": self._build_trades(),
            "positions": positions,
            "history": history,
            "activity": self._build_activity(),
        }

        normalized = desktop_evidence_normalizer.normalize(payload)

        normalized.setdefault("metadata", {})
        normalized["metadata"].update(
            {
                "multi_account_native": True,
                "account_identity_source": (
                    "DTC.TRADE_ACCOUNT_RESPONSE"
                    if isinstance(account, dict)
                    and account.get("account_id")
                    else "unavailable"
                ),
                "account_identity_confidence": (
                    "observed"
                    if isinstance(account, dict)
                    and account.get("account_id")
                    else "unavailable"
                ),
                "price_capability": "PROVIDER_LIMITED",
                "deal_capability": "UNSUPPORTED",
                "trade_capability": "UNSUPPORTED",
                "activity_capability": "UNSUPPORTED",
                "connection_environment": self.connection_environment,
                "resolved_account_id": (
                    account.get("account_id")
                    if isinstance(account, dict)
                    else None
                ),
                "resolved_account_name": (
                    account.get("account_name")
                    if isinstance(account, dict)
                    else None
                ),
                "bridge_protocol": getattr(
                    self.bridge, "protocol_version", "unknown"
                ),
            }
        )

        diagnostics = self.bridge.diagnostics()
        normalized["metadata"].update(
            {
                "bridge_runtime_ready": diagnostics.get("runtime_ready"),
                "bridge_version": diagnostics.get("bridge_version"),
                "bridge_account_count": len(
                    diagnostics.get("accounts", [])
                )
                if isinstance(diagnostics.get("accounts"), list)
                else 0,
            }
        )

        publish = getattr(self.bridge, "publish_snapshot", None)
        if callable(publish):
            try:
                publish(normalized)
            except Exception as exc:
                normalized["metadata"]["live_ingest_error"] = str(exc)

        return normalized


__all__ = ["SierraChartAdapter"]
