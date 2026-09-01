"""
Trading Truth Layer (TTL)

Universal Evidence Adapter (UEA)

Quantower Desktop Adapter

Thin provider adapter over the native TTL Quantower bridge.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from .base_adapter import BaseDesktopAdapter
from ..normalizer import desktop_evidence_normalizer
from ..verification import VerificationSnapshot
from .bridges.quantower_bridge import (
    QuantowerBridge,
    QuantowerBridgeError,
    build_bridge_from_connection_config,
    build_default_bridge,
)


class QuantowerAdapter(BaseDesktopAdapter):
    """
    Thin provider adapter over the TTL Quantower native bridge.

    Provider-specific transport and native-field handling remain in
    QuantowerBridge. Shared normalization remains owned by the Desktop
    Evidence Normalizer.
    """

    @classmethod
    def from_connection_config(
        cls,
        *,
        credentials: Dict[str, Any],
        environment: str,
    ) -> "QuantowerAdapter":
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
        bridge: Optional[QuantowerBridge] = None,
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
        return "Quantower"

    @property
    def provider_version(self) -> str:
        try:
            return str(
                self.bridge.provider_version
                or "unknown"
            )
        except Exception:
            return "unknown"

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        self.bridge.connect()

    def disconnect(self) -> None:
        self.bridge.disconnect()

    def is_connected(self) -> bool:
        return self.bridge.is_connected()

    # ------------------------------------------------------------------
    # Observation builders
    # ------------------------------------------------------------------

    def _build_terminal(self) -> Any:
        return self.bridge.terminal()

    def _build_user(self) -> Any:
        return self.bridge.user()

    def _build_broker(self) -> Any:
        return self.bridge.broker()

    def _build_server(self) -> Any:
        return self.bridge.server()

    def _build_account(self) -> Any:
        return self.bridge.account()

    def _build_accounts(self) -> Any:
        return self.bridge.accounts()

    def _build_financial(self) -> Any:
        return self.bridge.financial()

    def _build_symbols(self) -> Any:
        return self.bridge.symbols()

    def _build_prices(self) -> Any:
        return self.bridge.prices()

    def _build_orders(self) -> Any:
        return self.bridge.orders()

    def _build_executions(self) -> Any:
        return self.bridge.executions()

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

    # ------------------------------------------------------------------
    # Provider -> canonical account/financial mapping
    # ------------------------------------------------------------------

    @staticmethod
    def _canonicalize_account(account: Any) -> Dict[str, Any]:
        if not isinstance(account, dict):
            return {}

        return {
            "broker_account_id": (
                account.get("broker_account_id")
                or account.get("account_id")
                or account.get("Id")
                or account.get("AccountId")
            ),
            "account_name": (
                account.get("account_name")
                or account.get("Name")
                or account.get("AccountName")
            ),
            "account_type": (
                account.get("account_type")
                or account.get("AccountType")
                or account.get("account_state")
                or account.get("AccountState")
            ),
            "currency": (
                account.get("currency")
                or account.get("AccountCurrency")
                or account.get("Currency")
            ),
            "balance": (
                account.get("balance")
                if account.get("balance") is not None
                else account.get("Balance")
            ),
            "equity": (
                account.get("equity")
                if account.get("equity") is not None
                else account.get("Equity")
            ),
            "margin": (
                account.get("margin")
                if account.get("margin") is not None
                else account.get("Margin")
            ),
            "buying_power": (
                account.get("buying_power")
                if account.get("buying_power") is not None
                else (
                    account.get("BuyingPower")
                    if account.get("BuyingPower") is not None
                    else account.get("AvailableFunds")
                )
            ),
            "server_name": (
                account.get("server_name")
                or account.get("Server")
                or account.get("ConnectionId")
            ),
            "broker_company": (
                account.get("broker_company")
                or account.get("BrokerCompany")
                or account.get("provider")
            ),
        }

    @staticmethod
    def _canonicalize_financial(
        financial: Any,
        account: Dict[str, Any],
    ) -> Dict[str, Any]:
        if isinstance(financial, list):
            records = [
                item for item in financial
                if isinstance(item, dict)
            ]
            target_id = account.get("broker_account_id")
            target_name = account.get("account_name")

            selected = next(
                (item for item in records if item.get("selected") is True),
                None,
            )

            if selected is None and target_id is not None:
                selected = next(
                    (
                        item for item in records
                        if str(
                            item.get("account_id")
                            or item.get("Id")
                            or item.get("AccountId")
                            or ""
                        ) == str(target_id)
                    ),
                    None,
                )

            if selected is None and target_name:
                selected = next(
                    (
                        item for item in records
                        if str(
                            item.get("account_name")
                            or item.get("Name")
                            or ""
                        ).strip().casefold() == str(target_name).strip().casefold()
                    ),
                    None,
                )

            financial = selected or {}

        if not isinstance(financial, dict):
            financial = {}

        result = dict(financial)
        result.setdefault("balance", result.get("Balance"))
        result.setdefault("equity", result.get("Equity"))
        result.setdefault("margin", result.get("Margin"))
        result.setdefault("buying_power", result.get("BuyingPower"))
        result.setdefault("account_id", account.get("broker_account_id"))
        result.setdefault("account_name", account.get("account_name"))
        result.setdefault("currency", account.get("currency"))
        result.setdefault("supported", bool(result))
        result.setdefault("source", "QUANTOWER.NATIVE_ACCOUNT")
        return result

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------

    @staticmethod
    def _read_value(
        source: Any,
        *keys: str,
    ) -> Any:
        if source is None:
            return None

        if isinstance(source, dict):
            for key in keys:
                value = source.get(key)
                if value is not None:
                    return value

        else:
            for key in keys:
                value = getattr(source, key, None)
                if value is not None:
                    return value

        if isinstance(source, (str, int, float)):
            return source

        return None

    def get_verification_snapshot(
        self,
    ) -> VerificationSnapshot:
        terminal = self._build_terminal()
        user = self._build_user()
        broker = self._build_broker()
        server = self._build_server()

        accounts = self._build_accounts()
        account = self._canonicalize_account(
            self.bridge.resolve_account(accounts)
        )

        connected = self.is_connected()

        account_id = self._read_value(
            account,
            "broker_account_id",
            "account_id",
            "account_number",
            "login",
            "id",
            "Id",
            "number",
        )

        if account_id is None:
            account_id = self._read_value(
                user,
                "account_id",
                "account_number",
                "login",
                "id",
                "number",
            )

        broker_value = self._read_value(
            broker,
            "name",
            "company",
            "broker",
            "broker_name",
        )
        if broker_value is None:
            broker_value = self._read_value(
                account,
                "broker_company",
                "provider",
                "Provider",
                "BrokerCompany",
            )

        server_value = self._read_value(
            server,
            "name",
            "server",
            "server_name",
        )
        if server_value is None:
            server_value = self._read_value(
                account,
                "server_name",
                "connection_name",
                "ConnectionName",
                "server",
                "Server",
            )

        terminal_version = self._read_value(
            terminal,
            "version",
            "version_string",
            "terminal_version",
            "build",
        ) or self.provider_version

        health = self.bridge.health()

        return VerificationSnapshot(
            provider=self.provider_name,
            provider_version=self.provider_version,
            connected=connected,
            account_id=(
                str(account_id)
                if account_id is not None
                else None
            ),
            broker=(
                str(broker_value)
                if broker_value is not None
                else None
            ),
            server=(
                str(server_value)
                if server_value is not None
                else None
            ),
            terminal=self.provider_name,
            terminal_version=str(terminal_version),
            metadata={
                "terminal_available": terminal is not None,
                "user_available": user is not None,
                "broker_available": broker is not None,
                "server_available": server is not None,
                "account_available": account is not None,
                "accounts_available": bool(accounts),
                "account_count": len(accounts),
                "multi_account_native": len(accounts) > 1,
                "bridge_runtime_ready": bool(
                    health.get(
                        "runtime_ready",
                        False,
                    )
                ),
                "bridge_version": self.bridge.version,
                "bridge_port": self.bridge.port,
                "connection_environment": (
                    self.connection_environment
                ),
            },
        )

    # ------------------------------------------------------------------
    # Canonical acquisition contract
    # ------------------------------------------------------------------

    def acquire(self) -> Dict[str, Any]:
        """
        Acquire the complete provider-native evidence surface.

        One bridge snapshot is refreshed first so account, financial,
        order, execution, position, history and market observations belong
        to the same provider observation cycle.
        """
        snapshot = self.bridge.refresh()

        native_account = self.bridge.resolve_account(
            self.bridge.accounts()
        )
        account = self._canonicalize_account(native_account)
        financial = self._canonicalize_financial(
            self._build_financial(),
            account,
        )

        payload = {
            "connector_name": self.provider_name,
            "connector_version": self.provider_version,
            "schema_version": "1.0",
            "terminal": snapshot.get(
                "terminal",
                self._build_terminal(),
            ),
            "user": snapshot.get(
                "user",
                self._build_user(),
            ),
            "broker": snapshot.get(
                "broker",
                self._build_broker(),
            ),
            "server": snapshot.get(
                "server",
                self._build_server(),
            ),
            "account": account,
            "accounts": self._build_accounts(),
            "financial": financial,
            "symbols": self._build_symbols(),
            "prices": self._build_prices(),
            "orders": self._build_orders(),
            "executions": self._build_executions(),
            "deals": self._build_deals(),
            "trades": self._build_trades(),
            "positions": self._build_positions(),
            "history": self._build_history(),
            "activity": self._build_activity(),
            "metadata": {
                "provider": self.provider_name,
                "provider_version": self.provider_version,
                "connection_environment": (
                    self.connection_environment
                ),
                "bridge_version": self.bridge.version,
                "bridge_port": self.bridge.port,
                "bridge_runtime_ready": bool(
                    self.bridge.health().get(
                        "runtime_ready",
                        False,
                    )
                ),
                "native_snapshot_available": True,
            },
        }

        return desktop_evidence_normalizer.normalize(
            payload,
        )


__all__ = [
    "QuantowerAdapter",
    "QuantowerBridge",
    "QuantowerBridgeError",
]
