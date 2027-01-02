from __future__ import annotations

from types import SimpleNamespace
from typing import Any

import pytest

from evidence_acquisition.desktop_trading_engine.adapters.bridges.ninjatrader_bridge import (
    NinjaTraderBridge,
)
from evidence_acquisition.desktop_trading_engine.adapters.ninjatrader_adapter import (
    NinjaTraderAdapter,
)


class FakeResponse:
    def __init__(self, payload: Any, status_code: int = 200) -> None:
        self._payload = payload
        self.status_code = status_code
        self.text = ""

    def json(self):
        return self._payload


class FakeSession:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.headers = {}
        self.calls = []

    def get(self, url, *, params=None, timeout=None):
        self.calls.append({"url": url, "params": params, "timeout": timeout})
        return FakeResponse(self.payloads.pop(0))

    def close(self):
        return None


def _accounts():
    return [
        {
            "account_id": "SIM101",
            "account_name": "Sim101",
            "provider": "Simulator",
            "connection_status": "connected",
        },
        {
            "account_id": "LIVE-001",
            "account_name": "Primary Live",
            "provider": "Broker",
            "connection_status": "connected",
        },
    ]


def test_bridge_explicit_account_id_never_falls_back_to_another_account():
    bridge = NinjaTraderBridge(api_key="local-test-key", account_id="MISSING")
    bridge.session = FakeSession([_accounts()])

    assert bridge.account() is None


def test_bridge_explicit_account_name_never_falls_back_to_another_account():
    bridge = NinjaTraderBridge(api_key="local-test-key", account_name="Not Configured")
    bridge.session = FakeSession([_accounts()])

    assert bridge.account() is None


def test_bridge_explicit_account_selection_returns_exact_match():
    bridge = NinjaTraderBridge(api_key="local-test-key", account_id="LIVE-001")
    bridge.session = FakeSession([_accounts()])

    assert bridge.account()["account_id"] == "LIVE-001"


def test_bridge_without_explicit_selection_prefers_connected_external_account():
    bridge = NinjaTraderBridge(api_key="local-test-key")
    bridge.session = FakeSession([_accounts()])

    assert bridge.account()["account_id"] == "LIVE-001"


def test_snapshot_account_filter_does_not_return_other_accounts_on_mismatch():
    bridge = NinjaTraderBridge(api_key="local-test-key", account_id="MISSING")
    snapshot = [
        {"account": {"account_id": "SIM101"}},
        {"account": {"account_id": "LIVE-001"}},
    ]

    assert bridge._select_snapshot_accounts(snapshot) == []


def test_snapshot_account_filter_returns_exact_match():
    bridge = NinjaTraderBridge(api_key="local-test-key", account_id="LIVE-001")
    snapshot = [
        {"account": {"account_id": "SIM101"}},
        {"account": {"account_id": "LIVE-001"}},
    ]

    assert bridge._select_snapshot_accounts(snapshot) == [
        {"account": {"account_id": "LIVE-001"}}
    ]


@pytest.mark.parametrize(
    ("bridge", "accounts"),
    [
        (SimpleNamespace(account_id="MISSING", account_name=None), _accounts()),
        (SimpleNamespace(account_id=None, account_name="Not Configured"), _accounts()),
    ],
)
def test_adapter_explicit_account_context_does_not_select_another_account(bridge, accounts):
    adapter = object.__new__(NinjaTraderAdapter)
    adapter.bridge = bridge

    assert adapter._resolve_account_context(accounts) is None


def test_adapter_without_explicit_selection_chooses_connected_external_account():
    adapter = object.__new__(NinjaTraderAdapter)
    adapter.bridge = SimpleNamespace(account_id=None, account_name=None)

    account = adapter._resolve_account_context(_accounts())

    assert account is not None
    assert account["account_id"] == "LIVE-001"
