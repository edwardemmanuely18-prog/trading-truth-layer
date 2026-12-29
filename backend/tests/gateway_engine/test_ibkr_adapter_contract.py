from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from app.services.evidence_acquisition.gateway_engine.adapters.base_adapter import AdapterState
from app.services.evidence_acquisition.gateway_engine.adapters.ibkr_gateway_adapter import IBKRGatewayAdapter


def _adapter(*, callback=None, socket_connected=True):
    adapter = object.__new__(IBKRGatewayAdapter)
    adapter.state = AdapterState.CONNECTED
    event = threading.Event()
    session = SimpleNamespace(
        managed_accounts=[],
        managed_accounts_event=event,
        isConnected=lambda: socket_connected,
    )

    def request_managed_accounts():
        if callback is not None:
            callback(session, event)

    session.reqManagedAccts = request_managed_accounts
    adapter.session = session
    return adapter, session, event


def test_ibkr_discover_accounts_requires_and_returns_managed_account_callback():
    def callback(session, event):
        session.managed_accounts = ["DU123456", "DU987654", "DU123456"]
        event.set()

    adapter, _, _ = _adapter(callback=callback)

    assert adapter.discover_accounts(timeout_seconds=0.1) == [
        "DU123456",
        "DU987654",
    ]


def test_ibkr_discover_accounts_fails_closed_when_callback_times_out():
    adapter, _, _ = _adapter()

    with pytest.raises(TimeoutError, match="managed-account callback did not complete"):
        adapter.discover_accounts(timeout_seconds=0.01)


def test_ibkr_discover_accounts_rejects_empty_account_list():
    adapter, _, event = _adapter(callback=lambda _session, callback_event: callback_event.set())

    with pytest.raises(RuntimeError, match="no managed accounts were returned"):
        adapter.discover_accounts(timeout_seconds=0.1)


def test_ibkr_discover_accounts_requires_live_socket():
    adapter, _, _ = _adapter(socket_connected=False)

    with pytest.raises(RuntimeError, match="must be connected"):
        adapter.discover_accounts(timeout_seconds=0.1)
