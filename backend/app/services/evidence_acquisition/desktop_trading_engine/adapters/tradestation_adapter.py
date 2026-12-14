"""
Trading Truth Layer (TTL)

Universal Evidence Adapter (UEA)

TradeStation Desktop Adapter
"""

from __future__ import annotations

from typing import Any, Dict

from .base_adapter import BaseDesktopAdapter
from ..normalizer import desktop_evidence_normalizer
from ..verification import VerificationSnapshot


class TradeStationAdapter(BaseDesktopAdapter):
    """
    Thin adapter for TradeStation Desktop.

    This adapter performs only native evidence acquisition.

    It does not perform:

        • Translation
        • Validation
        • Verification
        • Business Logic
    """

    def __init__(
        self,
        client: Any,
    ) -> None:

        self.client = client

    @classmethod
    def from_connection_config(
        cls,
        *,
        credentials: dict[str, Any],
        environment: str,
    ) -> "TradeStationAdapter":
        """Reuse TTL's Gateway OAuth/API client through the Desktop contract."""
        from app.services.evidence_acquisition.desktop_trading_engine.clients.tradestation import TradeStationDesktopClient

        client = TradeStationDesktopClient.from_connection_config(
            credentials=credentials,
            environment=environment,
        )
        return cls(client=client)

    @property
    def refresh_token(self) -> str | None:
        """Expose the rotated token to TTL's encrypted persistence boundary."""
        return getattr(self.client, "refresh_token", None)

    # ------------------------------------------------------------------
    # Provider Information
    # ------------------------------------------------------------------

    @property
    def provider_name(self) -> str:
        return "TradeStation"

    @property
    def provider_version(self) -> str:

        version = getattr(
            self.client,
            "version",
            None,
        )

        return version or "unknown"

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """
        Connect to TradeStation.
        """

        self.client.connect()

    def disconnect(self) -> None:
        """
        Disconnect from TradeStation.
        """

        self.client.disconnect()

    def is_connected(self) -> bool:
        """
        Determine whether the client is connected.
        """

        return self.client.is_connected()

    # ------------------------------------------------------------------
    # Infrastructure Builders
    # ------------------------------------------------------------------

    def _build_terminal(self):

        return self.client.terminal()

    def _build_user(self):

        return getattr(
            self.client,
            "user",
            lambda: None,
        )()

    def _build_broker(self):

        return getattr(
            self.client,
            "broker",
            lambda: None,
        )()

    def _build_server(self):

        return getattr(
            self.client,
            "server",
            lambda: None,
        )()

    def _build_account(self):

        return self.client.account()

    # ------------------------------------------------------------------
    # Financial Builders
    # ------------------------------------------------------------------

    def _build_financial(self):

        return self.client.financial()

    # ------------------------------------------------------------------
    # Market Builders
    # ------------------------------------------------------------------

    def _build_symbols(self):

        return self.client.symbols()

    def _build_prices(self):

        return self.client.prices()

    # ------------------------------------------------------------------
    # Trading Builders
    # ------------------------------------------------------------------

    def _build_orders(self):

        return self.client.orders()

    def _build_executions(self):

        return self.client.executions()

    def _build_deals(self):

        return self.client.deals()

    def _build_trades(self):

        return self.client.trades()

    def _build_positions(self):

        return self.client.positions()

    # ------------------------------------------------------------------
    # History Builders
    # ------------------------------------------------------------------

    def _build_history(self):

        return self.client.history()

    def _build_activity(self):

        return self.client.activity()

    # ------------------------------------------------------------------
    # Verification
    # ------------------------------------------------------------------

    def get_verification_snapshot(
        self,
    ) -> VerificationSnapshot:
        """
        Return provider-neutral verification facts.

        This method performs provider-native observation only.
        Verification decisions remain in the shared
        Desktop Verification Engine.
        """

        terminal = self._build_terminal()
        user = self._build_user()
        broker = self._build_broker()
        server = self._build_server()
        account = self._build_account()

        connected = self.is_connected()

        def read_value(source, *keys):
            if source is None:
                return None

            if isinstance(source, dict):
                for key in keys:
                    value = source.get(key)
                    if value is not None:
                        return value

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
            "broker_account_id",
            "account_number",
            "AccountID",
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

        if broker_value is None and isinstance(
            broker,
            (str, int),
        ):
            broker_value = str(broker)

        server_value = read_value(
            server,
            "name",
            "server",
            "server_name",
        )

        if server_value is None and isinstance(
            server,
            (str, int),
        ):
            server_value = str(server)

        terminal_version = read_value(
            terminal,
            "version",
            "version_string",
            "terminal_version",
            "build",
        )

        if terminal_version is None:
            terminal_version = self.provider_version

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
            terminal_version=(
                str(terminal_version)
                if terminal_version is not None
                else None
            ),
            metadata={
                "terminal_available": terminal is not None,
                "user_available": user is not None,
                "broker_available": broker is not None,
                "server_available": server is not None,
                "account_available": account is not None,
            },
        )

    # ------------------------------------------------------------------
    # Evidence Acquisition
    # ------------------------------------------------------------------

    def acquire(self) -> Dict[str, Any]:
        """
        Acquire the complete TradeStation native evidence
        surface.

        The returned payload is broker-independent and follows
        the canonical Desktop Trading Engine acquisition contract.
        """

        terminal = self._build_terminal()

        user = self._build_user()

        broker = self._build_broker()

        server = self._build_server()

        account = self._build_account()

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

        payload = {

            # ----------------------------------------------------------
            # Connector Metadata
            # ----------------------------------------------------------

            "connector_name": self.provider_name,

            "connector_version": self.provider_version,

            "schema_version": "1.0",

            # ----------------------------------------------------------
            # Infrastructure
            # ----------------------------------------------------------

            "terminal": terminal,

            "user": user,

            "broker": broker,

            "server": server,

            "account": account,

            # ----------------------------------------------------------
            # Financial
            # ----------------------------------------------------------

            "financial": financial,

            # ----------------------------------------------------------
            # Market
            # ----------------------------------------------------------

            "symbols": symbols,

            "prices": prices,

            # ----------------------------------------------------------
            # Trading
            # ----------------------------------------------------------

            "orders": orders,

            "executions": executions,

            "deals": deals,

            "trades": trades,

            "positions": positions,

            # ----------------------------------------------------------
            # History
            # ----------------------------------------------------------

            "history": history,

            "activity": activity,
        }

        return desktop_evidence_normalizer.normalize(
            payload,
        )