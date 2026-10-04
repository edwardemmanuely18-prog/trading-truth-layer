from datetime import datetime, timezone

from app.services.institutional_source_topology.models import (
    AccountIdentityState,
    build_account_key,
    build_workspace_account_id,
    normalize_account_id,
)


def test_account_id_normalization():
    assert normalize_account_id("  DUP986794  ") == "DUP986794"
    assert normalize_account_id("") is None
    assert normalize_account_id(None) is None


def test_account_key_is_workspace_provider_environment_native_id():
    a = build_account_key(
        workspace_id=1,
        provider_id="IBKR",
        environment="LIVE",
        provider_account_id="DUP986794",
    )
    b = build_account_key(
        workspace_id=1,
        provider_id="ibkr",
        environment="live",
        provider_account_id="DUP986794",
    )
    assert a == b


def test_demo_and_live_do_not_share_identity_key():
    live = build_account_key(
        workspace_id=1,
        provider_id="MT5",
        environment="live",
        provider_account_id="123",
    )
    demo = build_account_key(
        workspace_id=1,
        provider_id="MT5",
        environment="demo",
        provider_account_id="123",
    )
    assert live != demo


def test_workspace_account_id_is_deterministic():
    key = build_account_key(
        workspace_id=1,
        provider_id="Kraken",
        environment="live",
        provider_account_id="abc",
    )
    assert build_workspace_account_id(key) == build_workspace_account_id(key)


def test_identity_states_are_explicit():
    assert AccountIdentityState.DISCOVERED.value == "DISCOVERED"
    assert AccountIdentityState.VERIFIED.value == "VERIFIED"
