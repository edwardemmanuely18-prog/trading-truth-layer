"""
Trading Truth Layer (TTL)

Universal Evidence Adapter (UEA)

MultiCharts Desktop Adapter
"""

from __future__ import annotations

from typing import Any, Dict

from .base_adapter import BaseDesktopAdapter
from ..normalizer import desktop_evidence_normalizer
from ..verification import VerificationSnapshot


class MultiChartsAdapter(BaseDesktopAdapter):
    """
    Thin adapter for MultiCharts Desktop.

    MultiCharts exposes its trading functionality through
    its native platform APIs. TTL communicates through an
    external bridge supplied to this adapter.

    This adapter performs only native evidence acquisition.

    It does not perform:

        • Translation
        • Validation
        • Verification
        • Business Logic
    """

    @classmethod
    def from_connection_config(
        cls,
        *,
        credentials: dict[str, Any],
        environment: str,
    ) -> "MultiChartsAdapter":
        """
        Construct MultiCharts from the canonical
        Provider Connections configuration.

        MultiCharts does not use broker login/password
        credentials for this desktop bridge. The native
        MultiCharts terminal owns account identity.
        """

        from .bridges.multicharts_bridge import (
            MultiChartsBridge,
        )

        credentials = credentials or {}

        endpoint = (
            credentials.get(
                "bridge_endpoint"
            )
            or MultiChartsBridge.DEFAULT_LOCAL_ENDPOINT
        )

        account_id = (
            credentials.get(
                "account_id"
            )
            or None
        )

        pairing_token = (
            credentials.get(
                "pairing_token"
            )
            or None
        )

        return cls(
            bridge=MultiChartsBridge(
                endpoint=str(
                    endpoint
                ),
                account_id=(
                    str(account_id)
                    if account_id
                    else None
                ),
                pairing_token=(
                    str(pairing_token)
                    if pairing_token
                    else None
                ),
            )
        )

    def __init__(
        self,
        bridge: Any,
    ) -> None:

        self.bridge = bridge

    @classmethod
    def from_connection_config(
        cls,
        *,
        credentials: dict[str, Any],
        environment: str,
    ) -> "MultiChartsAdapter":
        """
        Construct the MultiCharts adapter from the canonical
        Provider Connections configuration boundary.
        """

        from .bridges.multicharts_bridge import (
            MultiChartsBridge,
        )

        bridge = MultiChartsBridge(
            account_id=(
                credentials.get(
                    "account_id",
                )
                or credentials.get(
                    "account",
                )
            ),
            endpoint=credentials.get(
                "bridge_endpoint",
            ),
            environment=environment,
            pairing_token=credentials.get(
                "pairing_token",
            ),
            timeout=float(
                credentials.get(
                    "timeout",
                    18.0,
                )
            ),
        )

        return cls(
            bridge=bridge,
        )

    # ------------------------------------------------------------------
    # Provider Information
    # ------------------------------------------------------------------

    @property
    def provider_name(self) -> str:
        return "MultiCharts"

    @property
    def provider_version(self) -> str:

        version = getattr(
            self.bridge,
            "version",
            None,
        )

        return version or "unknown"

    # ------------------------------------------------------------------
    # Lifecycle
    # ------------------------------------------------------------------

    def connect(self) -> None:
        """
        Connect to the MultiCharts bridge.
        """

        self.bridge.connect()

    def disconnect(self) -> None:
        """
        Disconnect from the MultiCharts bridge.
        """

        self.bridge.disconnect()

    def is_connected(self) -> bool:
        """
        Determine whether the MultiCharts bridge
        is connected.
        """

        return self.bridge.is_connected()

    # ------------------------------------------------------------------
    # Infrastructure Builders
    # ------------------------------------------------------------------

    def _build_terminal(self):

        return self.bridge.terminal()

    def _build_user(self):

        return getattr(
            self.bridge,
            "user",
            lambda: None,
        )()

    def _build_broker(self):

        return getattr(
            self.bridge,
            "broker",
            lambda: None,
        )()

    def _build_server(self):

        return getattr(
            self.bridge,
            "server",
            lambda: None,
        )()

    def _build_account(self):

        return self.bridge.account()

    # ------------------------------------------------------------------
    # Financial Builders
    # ------------------------------------------------------------------

    def _build_financial(self):

        return self.bridge.financial()

    # ------------------------------------------------------------------
    # Market Builders
    # ------------------------------------------------------------------

    def _build_symbols(self):

        return self.bridge.symbols()

    def _build_prices(self):

        return self.bridge.prices()

    # ------------------------------------------------------------------
    # Trading Builders
    # ------------------------------------------------------------------

    def _build_orders(self):

        return self.bridge.orders()

    def _build_executions(self):

        return self.bridge.executions()

    def _build_deals(self):

        return self.bridge.deals()

    def _build_trades(self):

        return self.bridge.trades()

    def _build_positions(self):

        return self.bridge.positions()

    # ------------------------------------------------------------------
    # History Builders
    # ------------------------------------------------------------------

    def _build_history(self):

        return self.bridge.history()

    def _build_activity(self):

        return self.bridge.activity()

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
        Acquire the complete MultiCharts native evidence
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