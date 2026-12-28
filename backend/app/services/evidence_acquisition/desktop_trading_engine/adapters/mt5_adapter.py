"""Native MetaTrader 5 Expert Advisor adapter.

The hosted API never imports the Windows-only MetaTrader5 Python package and
never receives broker credentials.  It communicates with the already
authenticated MT5 terminal through a connection-scoped outbound HTTPS EA.
"""
from __future__ import annotations

from typing import Any

from .mt4_adapter import MT4Adapter
from .bridges.mt5_bridge import MT5Bridge


class MT5RuntimeUnavailableError(RuntimeError):
    """Compatibility exception retained for Provider Connections API handlers."""


class MT5Adapter(MT4Adapter):
    """MT5 provider adapter using the same canonical desktop evidence contract."""

    def __init__(
        self,
        *,
        endpoint: str | None = None,
        environment: str = "development",
        pairing_token: str | None = None,
        workspace_id: int | str | None = None,
        connection_id: str | None = None,
        bridge: Any = None,
    ) -> None:
        # Broker authentication is owned by MT5. Do not accept login, password,
        # server, or terminal path as hosted TTL credentials.
        self.login_id = None
        self.password = None
        self.server = None
        self.path = None
        self.bridge = bridge or MT5Bridge(
            endpoint=endpoint,
            environment=environment,
            pairing_token=pairing_token,
            workspace_id=workspace_id,
            connection_id=connection_id,
        )

    @classmethod
    def from_connection_config(
        cls,
        *,
        credentials: dict[str, Any],
        environment: str,
    ) -> "MT5Adapter":
        values = dict(credentials or {})
        forbidden = {
            "login", "password", "passwd", "account", "account_id",
            "account_number", "user", "server", "broker_server", "terminal_path", "path",
        }
        supplied = sorted(key for key in forbidden if values.get(key) not in (None, ""))
        if supplied:
            raise ValueError(
                "MT5 broker login credentials must remain inside the authenticated terminal; "
                "TTL accepts only its connection-scoped bridge credential."
            )
        return cls(
            endpoint=values.get("bridge_endpoint"),
            environment=environment,
            pairing_token=values.get("pairing_token"),
            workspace_id=values.get("mt5_workspace_id"),
            connection_id=values.get("mt5_connection_id"),
        )

    @property
    def provider_name(self) -> str:
        return "MetaTrader 5"

