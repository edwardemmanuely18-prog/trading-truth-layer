from __future__ import annotations

import pytest
from fastapi import HTTPException

from app.api.routes.provider_connections import (
    _provider_sync_http_exception,
    _provider_sync_root_cause,
)
from app.services.evidence_acquisition.desktop_trading_engine.adapters.bridges.mt5_bridge import (
    MT5BridgeProtocolError,
)
from app.services.evidence_acquisition.desktop_trading_engine.exceptions import SynchronizationError


def test_wrapped_mt5_terminal_missing_maps_to_conflict_not_internal_server_error():
    original = MT5BridgeProtocolError(
        "MT5_TERMINAL_NOT_CONNECTED: No active MT5 terminal matches this Provider Connection."
    )
    wrapped = SynchronizationError(
        "Synchronization failed for provider 'MetaTrader 5'.",
        cause=original,
    )

    response = _provider_sync_http_exception(wrapped)

    assert response.status_code == 409
    assert response.detail["code"] == "mt5_terminal_not_connected"
    assert "Expert Advisor" in response.detail["message"]


def test_wrapped_mt5_transport_failure_maps_to_service_unavailable():
    original = MT5BridgeProtocolError(
        "MT5_TERMINAL_RESPONSE_TIMEOUT: The paired terminal did not respond."
    )
    wrapped = SynchronizationError(
        "Synchronization failed for provider 'MetaTrader 5'.",
        cause=original,
    )

    response = _provider_sync_http_exception(wrapped)

    assert response.status_code == 503
    assert response.detail["code"] == "mt5_bridge_unavailable"


def test_sync_root_cause_walks_nested_uea_wrappers_without_looping():
    original = MT5BridgeProtocolError("MT5_TERMINAL_NOT_CONNECTED: unavailable")
    outer = SynchronizationError("outer", cause=SynchronizationError("inner", cause=original))

    assert _provider_sync_root_cause(outer) is original


def test_unknown_sync_failure_maps_to_safe_provider_error():
    response = _provider_sync_http_exception(RuntimeError("internal detail"))

    assert response.status_code == 503
    assert response.detail["code"] == "provider_synchronization_failed"
    assert "internal detail" not in response.detail["message"]
