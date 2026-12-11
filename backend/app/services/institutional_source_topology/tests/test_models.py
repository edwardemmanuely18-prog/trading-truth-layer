from datetime import datetime, timezone

from app.services.institutional_source_topology.models import (
    AccountIdentityState,
    build_account_key,
    build_workspace_account_id,
    normalize_account_id,
    normalize_environment,
    normalize_provider_id,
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
    paper = build_account_key(
        workspace_id=1,
        provider_id="MT5",
        environment="paper",
        provider_account_id="123",
    )
    assert paper != demo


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


def test_provider_aliases_share_one_canonical_identity():
    aliases = (
        "Interactive Brokers",
        "interactive_brokers",
        "IBKR",
        "IBKR Gateway",
        "interactive_brokers_desktop",
    )
    assert {normalize_provider_id(value) for value in aliases} == {"interactive_brokers"}


def test_platform_aliases_are_normalized_without_guessing_metaquotes_vendor():
    assert normalize_provider_id("MetaTrader 4") == "metatrader_4"
    assert normalize_provider_id("MT4") == "metatrader_4"
    assert normalize_provider_id("MetaTrader 5") == "metatrader_5"
    assert normalize_provider_id("MT5") == "metatrader_5"
    # Similar platform metadata is not enough to silently alias a different
    # provider/vendor label into MetaTrader 5.
    assert normalize_provider_id("MetaQuotes-Demo") == "metaquotes_demo"


def test_placeholder_native_account_ids_are_rejected():
    for value in (None, "", "   ", "unknown", "UNKNOWN", "n/a", "null", "undefined"):
        assert normalize_account_id(value) is None
    assert normalize_account_id("  5053586340  ") == "5053586340"
    assert normalize_account_id("TTLTEST01") == "TTLTEST01"


def test_environment_normalization_keeps_unknown_explicit():
    assert normalize_environment(" DEMO ") == "demo"
    assert normalize_environment("Paper") == "paper"
    assert normalize_environment("LIVE") == "live"
    assert normalize_environment("simulation") == "demo"
    assert normalize_environment("sandbox") == "demo"
    assert normalize_environment("paper") == "paper"
    assert normalize_environment("test-environment") == "unknown"
    assert normalize_environment(None) == "unknown"
    assert normalize_environment("unknown") == "unknown"


def test_account_key_rejects_missing_provider_or_placeholder_account_id():
    import pytest

    with pytest.raises(ValueError, match="provider_id"):
        build_account_key(
            workspace_id=1,
            provider_id="unknown",
            environment="demo",
            provider_account_id="123",
        )
    with pytest.raises(ValueError, match="provider_account_id"):
        build_account_key(
            workspace_id=1,
            provider_id="Binance",
            environment="demo",
            provider_account_id="unknown",
        )
