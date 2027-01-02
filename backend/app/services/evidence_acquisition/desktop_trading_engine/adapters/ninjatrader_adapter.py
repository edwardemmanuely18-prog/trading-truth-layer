"""
Trading Truth Layer (TTL)
Universal Evidence Adapter (UEA)

NinjaTrader Desktop Adapter

Provider-native acquisition only. The adapter delegates acquisition to the
NinjaTrader native bridge client and sends the resulting payload through the
shared desktop evidence normalizer.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from .base_adapter import BaseDesktopAdapter
from ..normalizer import desktop_evidence_normalizer
from ..verification import VerificationSnapshot
from .bridges.ninjatrader_bridge import (
    NinjaTraderBridge,
    NinjaTraderBridgeError,
    build_bridge_from_connection_config,
    build_default_bridge,
)


class NinjaTraderAdapter(BaseDesktopAdapter):
    """Thin provider adapter over the native NinjaTrader evidence bridge."""

    @classmethod
    def from_connection_config(
        cls,
        *,
        credentials: Dict[str, Any],
        environment: str,
    ) -> "NinjaTraderAdapter":
        """
        Construct NinjaTrader from the canonical TTL ProviderConnection
        configuration.

        The bridge endpoint remains an implementation detail and defaults
        to the native localhost AddOn endpoint. The provider connection
        environment is retained as TTL connection context so the canonical
        translator can classify evidence state when NinjaTrader itself does
        not expose a native environment label.
        """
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
        bridge: Optional[Any] = None,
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
        return "NinjaTrader"

    @property
    def provider_version(self) -> str:
        version = getattr(self.bridge, "version", None)
        if version:
            return str(version)
        try:
            return str(self.bridge.health().get("provider_version") or "unknown")
        except Exception:
            return "unknown"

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
        return self.bridge.server()

    def _resolve_account_context(
        self,
        accounts: Optional[list[dict[str, Any]]] = None,
    ) -> Optional[dict[str, Any]]:
        """
        Resolve the singular account context without trusting array position.

        Rules:
        1. Respect an explicitly configured account id.
        2. Respect an explicitly configured account name.
        3. Otherwise prefer a connected native account.
        4. Fall back to the bridge's account() result only when necessary.

        The full multi-account evidence remains available through `accounts`.
        """
        accounts = accounts if accounts is not None else self._build_accounts()
        accounts = accounts or []

        configured_id = getattr(self.bridge, "account_id", None)
        configured_name = getattr(self.bridge, "account_name", None)

        if configured_id:
            for item in accounts:
                if str(item.get("account_id")) == str(configured_id):
                    return dict(item)
            # Explicit account identity is authoritative. Never substitute a
            # different connected account when the requested account is absent.
            return None

        if configured_name:
            for item in accounts:
                if (
                    str(item.get("account_name", "")).strip().lower()
                    == str(configured_name).strip().lower()
                ):
                    return dict(item)
            return None

        connected = [
            item
            for item in accounts
            if str(item.get("connection_status", "")).strip().lower()
            == "connected"
        ]

        if connected:
            # Prefer a connected external/provider account over NinjaTrader's
            # built-in Simulator/Playback accounts when no explicit account
            # filter was supplied. The full account list is still preserved.
            external = [
                item
                for item in connected
                if str(item.get("provider", "")).strip().lower()
                not in {"simulator", "playback"}
            ]
            if external:
                return dict(external[0])
            return dict(connected[0])

        fallback = self.bridge.account()
        if isinstance(fallback, dict):
            fallback_id = fallback.get("account_id")
            fallback_name = fallback.get("account_name")

            for item in accounts:
                if (
                    fallback_id is not None
                    and str(item.get("account_id")) == str(fallback_id)
                ):
                    return dict(item)

                if (
                    fallback_name
                    and str(item.get("account_name", "")).strip().lower()
                    == str(fallback_name).strip().lower()
                ):
                    return dict(item)

            return dict(fallback)

        return None

    def _build_account(
        self,
        accounts: Optional[list[dict[str, Any]]] = None,
    ) -> Any:
        return self._resolve_account_context(accounts)

    def _build_accounts(self) -> Any:
        method = getattr(self.bridge, "accounts", None)
        return method() if callable(method) else []

    def _build_financial(self) -> Any:
        """
        Convert NinjaTrader-native AccountItem names into the canonical
        Desktop Trading Engine financial contract.

        Native bridge keys:
            CashValue                -> balance
            NetLiquidation           -> equity
            BuyingPower              -> buying_power
            AvailableFunds           -> available_funds
            RealizedProfitLoss       -> realized_pnl
            UnrealizedProfitLoss     -> unrealized_pnl

        The raw provider fields are preserved alongside canonical aliases.
        No values are fabricated.
        """
        raw = self.bridge.financial()

        if not isinstance(raw, dict):
            return raw

        def first(*keys: str) -> Any:
            for key in keys:
                value = raw.get(key)
                if value is not None:
                    return value
            return None

        canonical = dict(raw)
        canonical.update(
            {
                "balance": first("balance", "CashValue"),
                "equity": first("equity", "NetLiquidation"),
                "buying_power": first(
                    "buying_power",
                    "BuyingPower",
                    "AvailableFunds",
                ),
                "available_funds": first(
                    "available_funds",
                    "AvailableFunds",
                    "BuyingPower",
                ),
                "open_pl": first(
                    "open_pl",
                    "UnrealizedProfitLoss",
                ),
                "unrealized_pnl": first(
                    "unrealized_pnl",
                    "UnrealizedProfitLoss",
                ),
                "realized_pnl": first(
                    "realized_pnl",
                    "RealizedProfitLoss",
                ),
                "currency": first("currency"),
            }
        )

        # Only use a native margin field when the bridge actually supplies one.
        # Do not infer margin-used from excess/available funds.
        canonical["margin"] = first(
            "margin",
            "InitialMargin",
            "IntradayMargin",
            "MaintenanceMargin",
        )

        return canonical

    def _build_symbols(self) -> Any:
        return self.bridge.symbols()

    def _build_prices(self) -> Any:
        return self.bridge.prices()

    def _build_orders(self) -> Any:
        raw = self.bridge.orders()

        if not isinstance(raw, list):
            return raw

        normalized = []
        for order in raw:
            if not isinstance(order, dict):
                normalized.append(order)
                continue

            quantity = order.get("quantity")
            filled = order.get("filled")

            current = None
            try:
                if quantity is not None and filled is not None:
                    current = float(quantity) - float(filled)
            except (TypeError, ValueError):
                current = None

            item = dict(order)
            item.update(
                {
                    "volume_initial": quantity,
                    "volume_current": current,
                    "symbol": order.get("instrument"),
                    "type": order.get("type"),
                    "state": order.get("state"),
                    "time_in_force": order.get("time_in_force"),
                    "average_fill_price": order.get("average_fill_price"),
                    "client_order_id": order.get("order_id"),
                }
            )
            normalized.append(item)

        return normalized

    def _build_executions(self) -> Any:
        raw = self.bridge.executions()

        if not isinstance(raw, list):
            return raw

        normalized = []
        for execution in raw:
            if not isinstance(execution, dict):
                normalized.append(execution)
                continue

            item = dict(execution)
            item.update(
                {
                    "execution_price": execution.get("price"),
                    "execution_quantity": execution.get("quantity"),
                    "volume": execution.get("quantity"),
                    "symbol": execution.get("instrument"),
                    "execution_reference": execution.get("execution_id"),
                    "venue": execution.get("exchange"),
                    "fees": execution.get("fee"),
                }
            )
            normalized.append(item)

        return normalized

    def _build_deals(self) -> Any:
        return self.bridge.deals()

    def _build_trades(self) -> Any:
        # Keep provider-native trade matching honest. NinjaTrader's bridge
        # currently exposes orders/executions/positions, not a separate native
        # Trade object.
        return self.bridge.trades()

    def _build_positions(self) -> Any:
        raw = self.bridge.positions()

        if not isinstance(raw, list):
            return raw

        normalized = []
        for position in raw:
            if not isinstance(position, dict):
                normalized.append(position)
                continue

            item = dict(position)

            # Account.Position exposes a real native account reference and
            # provider-native position state, but not a provider position ID.
            # Preserve those facts and map them to TTL's canonical fields.
            account_id = position.get("account_id")
            account_name = position.get("account_name")
            instrument = position.get("instrument")
            market_position = position.get("market_position")
            quantity = position.get("quantity")
            average_price = position.get("average_price")
            market_price = position.get("market_price")
            unrealized = position.get("unrealized_pnl")

            item.update(
                {
                    "symbol": instrument,
                    "side": market_position,
                    "position_status": "open",
                    "volume": quantity,
                    "open_price": average_price,
                    "current_price": market_price,
                    "average_price": average_price,
                    "profit": unrealized,
                    "unrealized_pnl": unrealized,
                    "account_id": account_id,
                    "account_name": account_name,
                    "native_position_identity_available": False,
                    "position_reference_source": (
                        "provider_native_account_position"
                    ),
                }
            )

            # A canonical position_id is derived only to make the evidence
            # record addressable. It is explicitly not a provider reference.
            if not item.get("position_id"):
                account_key = str(account_id or account_name or "unknown")
                instrument_key = str(instrument or "unknown")
                side_key = str(market_position or "unknown").lower()
                item["position_id"] = (
                    f"ninjatrader:{account_key}:{instrument_key}:{side_key}"
                )

            normalized.append(item)

        return normalized

    def _build_history(self) -> Any:
        return self.bridge.history()

    def _build_activity(self) -> Any:
        return self.bridge.activity()

    def get_verification_snapshot(
        self,
    ) -> VerificationSnapshot:
        terminal = self._build_terminal()
        accounts = self._build_accounts()
        account = self._build_account(accounts)

        if account is not None:
            user = {
                "id": account.get("account_id"),
                "name": account.get("primary_user"),
            }
            broker = {"name": account.get("provider")}
            server = {
                "name": account.get("provider"),
                "connection_status": account.get("connection_status"),
            }
        else:
            user = self._build_user()
            broker = self._build_broker()
            server = self._build_server()

        connected = self.is_connected()

        def read_value(source: Any, *keys: str) -> Any:
            if source is None:
                return None
            if isinstance(source, dict):
                for key in keys:
                    value = source.get(key)
                    if value is not None:
                        return value
                return None
            for key in keys:
                value = getattr(source, key, None)
                if value is not None:
                    return value
            if isinstance(source, (str, int)):
                return source
            return None

        account_id = read_value(
            account,
            "account_id",
            "account_number",
            "login",
            "id",
            "number",
        )
        if account_id is None:
            account_id = read_value(
                user,
                "account_id",
                "account_number",
                "login",
                "id",
                "number",
            )

        broker_value = read_value(
            broker,
            "name",
            "company",
            "broker",
            "broker_name",
        )
        server_value = read_value(
            server,
            "name",
            "server",
            "server_name",
        )
        terminal_version = read_value(
            terminal,
            "version",
            "version_string",
            "terminal_version",
            "build",
        ) or self.provider_version

        accounts = self._build_accounts()

        return VerificationSnapshot(
            provider=self.provider_name,
            provider_version=self.provider_version,
            connected=connected,
            account_id=(str(account_id) if account_id is not None else None),
            broker=(str(broker_value) if broker_value is not None else None),
            server=(str(server_value) if server_value is not None else None),
            terminal=self.provider_name,
            terminal_version=(
                str(terminal_version) if terminal_version is not None else None
            ),
            metadata={
                "terminal_available": terminal is not None,
                "user_available": user is not None,
                "broker_available": broker is not None,
                "server_available": server is not None,
                "account_available": account is not None,
                "accounts_available": bool(accounts),
                "account_count": len(accounts),
                "multi_account_native": True,
                "account_modes": "live/demo/simulation/evaluation as exposed by NinjaTrader",
            },
        )

    def acquire(self) -> Dict[str, Any]:
        terminal = self._build_terminal()
        accounts = self._build_accounts()
        account = self._build_account(accounts)

        if account is not None:
            user = {
                "id": account.get("account_id"),
                "name": account.get("primary_user"),
            }
            broker = {"name": account.get("provider")}
            server = {
                "name": account.get("provider"),
                "connection_status": account.get("connection_status"),
            }
        else:
            user = self._build_user()
            broker = self._build_broker()
            server = self._build_server()

        financial = self._build_financial()
        symbols = self._build_symbols()
        prices = self._build_prices()
        orders = self._build_orders()
        executions = self._build_executions()
        deals = self._build_deals()
        trades = self._build_trades()
        positions = self._build_positions()
        history = self._build_history()
        activity = self._build_activity()

        payload: Dict[str, Any] = {
            "connector_name": self.provider_name,
            "connector_version": self.provider_version,
            "schema_version": "1.0",
            "terminal": terminal,
            "user": user,
            "broker": broker,
            "server": server,
            "account": account,
            "accounts": accounts,
            "connection_context": {
                "environment": self.connection_environment,
                "source": "TTL ProviderConnection environment",
            },
            "financial": financial,
            "symbols": symbols,
            "prices": prices,
            "orders": orders,
            "executions": executions,
            "deals": deals,
            "trades": trades,
            "positions": positions,
            "history": history,
            "activity": activity,
        }

        normalized = desktop_evidence_normalizer.normalize(payload)

        # NinjaTrader PositionAccount exposes account, instrument,
        # market-position, quantity and pricing, but the native position
        # surface does not expose a provider position-id property. Keep
        # provider_reference absent rather than fabricating one.
        if self.provider_name == "NinjaTrader":
            normalized.setdefault("metadata", {})
            normalized["metadata"].update(
                {
                    "position_reference_policy": (
                        "provider_native_position_id_unavailable"
                    ),
                    "position_id_policy": (
                        "derived_account_instrument_side_identity"
                    ),
                    "financial_mapping_policy": (
                        "native_account_item_to_canonical_financial_fields"
                    ),
                }
            )

        # Preserve provider-native bridge diagnostics for operational tracing.
        try:
            diagnostics = self.bridge.diagnostics()
            normalized.setdefault("metadata", {})
            normalized["metadata"].update(
                {
                    "bridge_account_count": (
                        diagnostics.get("account_count")
                        if isinstance(diagnostics.get("account_count"), int)
                        else len(diagnostics.get("accounts", []))
                        if isinstance(diagnostics.get("accounts"), list)
                        else 0
                    ),
                    "bridge_runtime_ready": diagnostics.get("runtime_ready"),
                    "bridge_port": diagnostics.get("port"),
                    "bridge_version": diagnostics.get("bridge_version"),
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
                    "multi_account_native": True,
                }
            )
        except Exception as exc:
            normalized.setdefault("metadata", {})
            normalized["metadata"]["bridge_diagnostics_error"] = str(exc)

        # Optional desktop-agent forward to the hosted TTL ingress. This does
        # not affect the provider-native payload and is disabled by default.
        publish = getattr(self.bridge, "publish_snapshot", None)
        if callable(publish):
            try:
                publish(normalized)
            except Exception as exc:
                normalized.setdefault("metadata", {})
                normalized["metadata"]["live_ingest_error"] = str(exc)

        return normalized
