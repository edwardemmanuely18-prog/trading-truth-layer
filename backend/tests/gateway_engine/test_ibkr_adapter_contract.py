from __future__ import annotations

import threading
from types import SimpleNamespace

import pytest

from app.services.evidence_acquisition.gateway_engine.adapters.base_adapter import AdapterState
from app.services.evidence_acquisition.gateway_engine.adapters.ibkr_gateway_adapter import IBKRGatewayAdapter


def _adapter(*, callback=None):
    adapter = object.__new__(IBKRGatewayAdapter)
    adapter.state = AdapterState.CONNECTED
    event = threading.Event()
    session = SimpleNamespace(
        managed_accounts=[],
        managed_accounts_event=event,
        isConnected=lambda: True,
        reqManagedAccts=lambda: callback(session, event) if callback else None,
    )
    adapter.session = session
    return adapter, session, event


def test_ibkr_account_discovery_returns_callback_accounts():
    def callback(session, event):
        session.managed_accounts = ["DU123456", "DU987654", "DU123456"]
        event.set()

    adapter, _, _ = _adapter(callback=callback)

    assert adapter.discover_accounts(timeout_seconds=0.1) == ["DU123456", "DU987654"]


def test_ibkr_account_discovery_times_out_without_callback():
    adapter, _, _ = _adapter()

    with pytest.raises(TimeoutError, match="did not return managed accounts"):
        adapter.discover_accounts(timeout_seconds=0.01)


def test_ibkr_account_discovery_rejects_empty_account_list():
    adapter, _, event = _adapter(callback=lambda _session, callback_event: callback_event.set())

    with pytest.raises(RuntimeError, match="returned no managed accounts"):
        adapter.discover_accounts(timeout_seconds=0.1)


def test_ibkr_account_discovery_requires_connected_gateway():
    adapter, session, _ = _adapter()
    session.isConnected = lambda: False

    with pytest.raises(RuntimeError, match="must be connected"):
        adapter.discover_accounts(timeout_seconds=0.1)
