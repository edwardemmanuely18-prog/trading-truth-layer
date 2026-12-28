from __future__ import annotations

from types import SimpleNamespace

import pytest

from app.services.evidence_acquisition.gateway_engine.adapters.base_adapter import (
    AdapterState,
)
from app.services.evidence_acquisition.gateway_engine.adapters.grpc_adapter import (
    GRPCAdapter,
    GRPCConfiguration,
)
from app.services.provider_connections import service as provider_service_module
from app.services.provider_connections.provider_dependencies import (
    ProviderRuntimeUnavailable,
)
from app.services.provider_connections.service import ProviderConnectionsService


def _service() -> ProviderConnectionsService:
    return object.__new__(ProviderConnectionsService)


@pytest.mark.parametrize(
    "provider",
    ["Trading Technologies", "TT"],
)
def test_desktop_providers_without_native_client_factory_fail_explicitly(provider):
    service = _service()

    with pytest.raises(ProviderRuntimeUnavailable) as captured:
        service._resolve_desktop_adapter(
            provider=provider,
            environment="live",
            credentials={},
        )

    detail = captured.value.as_detail()
    assert detail["code"] == "PROVIDER_RUNTIME_UNAVAILABLE"
    assert detail["provider"]
    assert detail["runtime"]
    assert detail["message"]


def test_tradestation_passive_hydration_allows_legacy_connection_without_account_id():
    adapter = _service()._resolve_desktop_adapter(
        provider="TradeStation",
        environment="live",
        credentials={
            "client_id": "public-client-id",
            "client_secret": "runtime-only-client-secret",
            "refresh_token": "runtime-only-refresh-token",
        },
        require_runtime=False,
    )

    assert adapter.client.selected_account_id is None
    assert adapter.is_connected() is False


def test_tradestation_desktop_factory_uses_shared_server_managed_oauth_client():
    with pytest.raises(ValueError, match="explicit account_id"):
        _service()._resolve_desktop_adapter(
            provider="TradeStation",
            environment="live",
            credentials={
                "client_id": "public-client-id",
                "client_secret": "runtime-only-client-secret",
                "refresh_token": "runtime-only-refresh-token",
            },
        )

    from app.services.evidence_acquisition.desktop_trading_engine.adapters.tradestation_adapter import (
        TradeStationAdapter as DesktopTradeStationAdapter,
    )
    from app.services.evidence_acquisition.desktop_trading_engine.clients.tradestation import TradeStationDesktopClient

    adapter = _service()._resolve_desktop_adapter(
        provider="TradeStation",
        environment="live",
        credentials={
            "client_id": "public-client-id",
            "client_secret": "runtime-only-client-secret",
            "refresh_token": "runtime-only-refresh-token",
            "account_id": "TS-ACCOUNT-001",
        },
        require_runtime=False,
    )

    assert isinstance(adapter, DesktopTradeStationAdapter)
    assert isinstance(adapter.client, TradeStationDesktopClient)
    assert adapter.client.configuration.environment == "live"
    assert adapter.client.configuration.api_base.endswith("api.tradestation.com/v3")
    assert adapter.client.selected_account_id == "TS-ACCOUNT-001"
    assert adapter.refresh_token == "runtime-only-refresh-token"


@pytest.mark.parametrize(
    "provider,credentials",
    [
        ("NinjaTrader", {}),
        ("Sierra Chart", {}),
        ("Quantower", {}),
        ("MultiCharts", {}),
        ("NinjaTrader", {"bridge_endpoint": "http://127.0.0.1:17843"}),
        ("Sierra Chart", {"dtc_host": "127.0.0.1"}),
        ("Quantower", {"bridge_endpoint": "http://localhost:17855"}),
        ("MultiCharts", {"bridge_endpoint": "http://127.0.0.1:17842"}),
    ],
)
def test_hosted_desktop_runtime_rejects_missing_or_loopback_customer_agents(
    monkeypatch,
    provider,
    credentials,
):
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    for name in (
        "NINJATRADER_BRIDGE_URL",
        "QUANTOWER_BRIDGE_URL",
        "MULTICHARTS_BRIDGE_ENDPOINT",
        "SIERRACHART_DTC_HOST",
        "SIERRA_CHART_DTC_HOST",
    ):
        monkeypatch.delenv(name, raising=False)

    with pytest.raises(ProviderRuntimeUnavailable):
        _service()._resolve_desktop_adapter(
            provider=provider,
            environment="live",
            credentials=credentials,
        )


def test_ibkr_desktop_factory_uses_native_host_port_and_client_id(monkeypatch):
    captured = {}

    class FakeIBKRAdapter:
        def __init__(self, *, host, port, client_id):
            captured.update(host=host, port=port, client_id=client_id)

    monkeypatch.delenv("RENDER_SERVICE_ID", raising=False)
    monkeypatch.setattr(
        provider_service_module,
        "load_optional_provider_adapter",
        lambda **_kwargs: FakeIBKRAdapter,
    )

    result = _service()._resolve_desktop_adapter(
        provider="interactive_brokers",
        environment="live",
        credentials={"host": "192.0.2.10", "port": "7497", "client_id": "23"},
    )

    assert isinstance(result, FakeIBKRAdapter)
    assert captured == {
        "host": "192.0.2.10",
        "port": 7497,
        "client_id": 23,
    }


def test_desktop_test_opens_native_session_verifies_and_always_disconnects(monkeypatch):
    service = _service()
    events = []

    class FakeProvider:
        connected = False

        def connect(self):
            events.append("connect")
            self.connected = True

        def verify(self, **kwargs):
            events.append(("verify", kwargs))
            assert self.connected is True
            return SimpleNamespace(verified=True, failed_checks=())

        def disconnect(self):
            events.append("disconnect")
            self.connected = False

    provider = FakeProvider()
    monkeypatch.setattr(service, "_ensure_desktop_engine_running", lambda: None)
    monkeypatch.setattr(
        service,
        "_build_desktop_provider",
        lambda **_kwargs: provider,
    )
    monkeypatch.setattr(service, "_connection_overview", lambda **_kwargs: "connection")
    monkeypatch.setattr(service, "_provider_discovery", lambda **_kwargs: "discovery")
    monkeypatch.setattr(service, "_synchronization_overview", lambda **_kwargs: "sync")
    monkeypatch.setattr(
        service,
        "_desktop_response",
        lambda **kwargs: SimpleNamespace(**kwargs),
    )

    result = service.test_desktop_connection(
        workspace_id=41,
        provider="Interactive Brokers",
        connection_name="Test IBKR",
        environment="live",
        synchronization_profile="institutional",
        evidence_categories=["accounts", "positions"],
        credentials={"host": "192.0.2.10", "port": 7497, "client_id": 23},
    )

    assert result.success is True
    assert events[0] == "connect"
    assert events[1][0] == "verify"
    assert events[1][1]["expected_provider"] == "Interactive Brokers"
    assert events[-1] == "disconnect"
    assert provider.connected is False
    assert result.synchronization == "sync"


def test_grpc_adapter_closes_channel_and_fails_closed_when_handshake_times_out(monkeypatch):
    from app.services.evidence_acquisition.gateway_engine.adapters import (
        grpc_adapter as grpc_module,
    )

    class FakeChannel:
        closed = False

        def close(self):
            self.closed = True

    class FakeReadyFuture:
        def result(self, *, timeout):
            assert timeout == 30
            raise TimeoutError("gRPC channel readiness timeout")

    channel = FakeChannel()
    monkeypatch.setattr(
        grpc_module.grpc,
        "insecure_channel",
        lambda *_args, **_kwargs: channel,
    )
    monkeypatch.setattr(
        grpc_module.grpc,
        "channel_ready_future",
        lambda _channel: FakeReadyFuture(),
    )

    adapter = GRPCAdapter(
        GRPCConfiguration(host="grpc.example.test", port=443, secure=False)
    )
    adapter.initialize()

    with pytest.raises(TimeoutError, match="readiness timeout"):
        adapter.connect()

    assert channel.closed is True
    assert adapter.channel is None
    assert adapter.state == AdapterState.FAILED
    assert adapter.is_connected is False


def test_grpc_adapter_marks_connected_only_after_channel_handshake(monkeypatch):
    from app.services.evidence_acquisition.gateway_engine.adapters import (
        grpc_adapter as grpc_module,
    )

    class FakeChannel:
        closed = False

        def close(self):
            self.closed = True

    class FakeReadyFuture:
        def result(self, *, timeout):
            assert timeout == 30
            return None

    channel = FakeChannel()
    monkeypatch.setattr(
        grpc_module.grpc,
        "insecure_channel",
        lambda *_args, **_kwargs: channel,
    )
    monkeypatch.setattr(
        grpc_module.grpc,
        "channel_ready_future",
        lambda _channel: FakeReadyFuture(),
    )

    adapter = GRPCAdapter(
        GRPCConfiguration(host="grpc.example.test", port=443, secure=False)
    )
    adapter.initialize()
    adapter.connect()

    assert adapter.is_connected is True
    assert adapter.state == AdapterState.CONNECTED

    adapter.disconnect()
    assert channel.closed is True
    assert adapter.channel is None
    assert adapter.is_connected is False


def test_desktop_bridge_catalogue_covers_all_eleven_advertised_providers():
    from app.services.provider_connections.desktop_bridge_provisioning import (
        DESKTOP_BRIDGE_DEFINITIONS,
        DesktopConnectionMode,
        get_bridge_definition,
    )

    expected = {
        "metatrader 5",
        "metatrader 4",
        "motivewave",
        "ninjatrader",
        "sierra chart",
        "multicharts",
        "quantower",
        "ctrader",
        "interactive brokers",
        "tradestation",
        "trading technologies",
    }
    assert set(DESKTOP_BRIDGE_DEFINITIONS) == expected

    assert get_bridge_definition("IBKR").provider == "Interactive Brokers"
    assert get_bridge_definition("TWS").provider == "Interactive Brokers"
    assert get_bridge_definition("IBKR Gateway").provider == "Interactive Brokers"
    assert get_bridge_definition("Interactive Brokers Gateway").provider == "Interactive Brokers"
    assert get_bridge_definition("Trade Station").provider == "TradeStation"
    assert get_bridge_definition("TT").provider == "Trading Technologies"
    assert get_bridge_definition("SierraChart").provider == "Sierra Chart"

    # Provider catalogue presence is not a claim that an agent/client is live.
    assert (
        get_bridge_definition("TradeStation").mode
        == DesktopConnectionMode.DIRECT
    )
    assert (
        get_bridge_definition("Trading Technologies").mode
        == DesktopConnectionMode.DIRECT
    )
    assert (
        get_bridge_definition("TradeStation").environment_discovery
        == "provider_native_desktop_client_factory_required"
    )
    assert (
        get_bridge_definition("Trading Technologies").environment_discovery
        == "provider_native_sdk_client_factory_required"
    )


def test_hosted_sierra_chart_requires_a_secure_dtc_tunnel_even_with_a_reachable_host(monkeypatch):
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    monkeypatch.setenv("SIERRACHART_DTC_HOST", "192.0.2.10")
    monkeypatch.delenv("SIERRA_CHART_DTC_HOST", raising=False)

    with pytest.raises(ProviderRuntimeUnavailable) as captured:
        provider_service_module._require_hosted_desktop_agent(
            "Sierra Chart",
            {},
        )

    assert captured.value.as_detail()["runtime"] == "secure Sierra Chart DTC tunnel"


def test_hosted_sierra_chart_guard_rejects_implicit_loopback_dtc(monkeypatch):
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    monkeypatch.delenv("SIERRACHART_DTC_HOST", raising=False)
    monkeypatch.delenv("SIERRA_CHART_DTC_HOST", raising=False)

    with pytest.raises(ProviderRuntimeUnavailable):
        provider_service_module._require_hosted_desktop_agent(
            "Sierra Chart",
            {},
        )


def test_hosted_mt5_uses_connection_scoped_native_expert_advisor_and_rejects_broker_credentials(monkeypatch):
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    credentials = {
        "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge",
        "pairing_token": "x" * 48,
        "mt5_workspace_id": "41",
        "mt5_connection_id": "41:MetaTrader 5:Live",
    }

    adapter = _service()._resolve_desktop_adapter(
        provider="MetaTrader 5",
        environment="live",
        credentials=credentials,
        require_runtime=True,
    )
    assert adapter.provider_name == "MetaTrader 5"
    assert adapter.bridge.endpoint == credentials["bridge_endpoint"]
    assert adapter.bridge.workspace_id == 41
    assert adapter.bridge.connection_id == credentials["mt5_connection_id"]
    assert adapter.bridge.pairing_token == credentials["pairing_token"]
    assert adapter.login_id is None
    assert adapter.password is None
    assert adapter.is_connected() is False

    # Passive registry/list hydration remains inert and still avoids broker credentials.
    passive = _service()._resolve_desktop_adapter(
        provider="MetaTrader 5",
        environment="live",
        credentials=credentials,
        require_runtime=False,
    )
    assert passive.provider_name == "MetaTrader 5"
    assert passive.is_connected() is False

    with pytest.raises(ValueError, match="must remain inside the authenticated terminal"):
        _service()._resolve_desktop_adapter(
            provider="MetaTrader 5",
            environment="live",
            credentials={**credentials, "login": "12345"},
            require_runtime=True,
        )



def test_mt5_runtime_hydration_keeps_account_identity_out_of_adapter_credentials(monkeypatch):
    from types import SimpleNamespace

    monkeypatch.setattr(
        provider_service_module,
        "open_mt5_bridge_pairing_token",
        lambda _envelope: "p" * 48,
    )
    monkeypatch.setattr(
        provider_service_module,
        "_mt5_connection_bridge_endpoint",
        lambda **_kwargs: "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge",
    )

    service = _service()
    captured = {}
    registered = []

    def build_desktop_provider(**kwargs):
        captured.update(kwargs)
        return SimpleNamespace(connected=False)

    service._build_desktop_provider = build_desktop_provider
    service.registry = SimpleNamespace(register=registered.append)

    configuration = {
        "credentials": {"account_id": "987654321"},
        "bridge": {
            "pairing_token_envelope": {"status": "active"},
        },
    }
    connection = SimpleNamespace(
        id="41:MetaTrader 5:Demo",
        workspace_id=41,
        provider="MetaTrader 5",
        engine="desktop_trading_engine",
        environment=SimpleNamespace(value="demo"),
        configuration=configuration,
    )

    runtime = service._hydrate_runtime_connection(connection, connect=False)

    assert runtime.connection is connection
    assert registered == [runtime]
    assert captured["credentials"] == {
        "pairing_token": "p" * 48,
        "bridge_endpoint": "https://www.tradingtruthlayer.com/api/evidence-acquisition/mt5-bridge",
        "mt5_workspace_id": "41",
        "mt5_connection_id": "41:MetaTrader 5:Demo",
    }
    # Keep the canonical account ID on the connection for verification's
    # expected-account comparison; only the adapter copy is sanitized.
    assert runtime.connection.configuration["credentials"]["account_id"] == "987654321"


def test_hosted_mt4_demo_uses_remote_pairing_bridge_not_loopback(monkeypatch):
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    monkeypatch.delenv("MT4_BRIDGE_PRODUCTION_ENDPOINT", raising=False)

    adapter = _service()._resolve_desktop_adapter(
        provider="MetaTrader 4",
        environment="demo",
        credentials={"pairing_token": "test-pairing-token"},
    )

    assert adapter.bridge.endpoint.startswith("https://")
    assert "127.0.0.1" not in adapter.bridge.endpoint
    assert "localhost" not in adapter.bridge.endpoint


def test_hosted_motivewave_defaults_to_remote_pairing_for_demo(monkeypatch):
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    monkeypatch.delenv("MOTIVEWAVE_BRIDGE_PRODUCTION_ENDPOINT", raising=False)

    adapter = _service()._resolve_desktop_adapter(
        provider="MotiveWave",
        environment="demo",
        credentials={},
    )

    assert adapter.connection_mode == "remote"
    assert adapter.bridge.endpoint.startswith("https://")
    assert "127.0.0.1" not in adapter.bridge.endpoint
    assert "localhost" not in adapter.bridge.endpoint


def test_hosted_mt4_rejects_non_tls_remote_pairing_endpoint(monkeypatch):
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")

    with pytest.raises(ProviderRuntimeUnavailable, match="HTTPS"):
        _service()._resolve_desktop_adapter(
            provider="MetaTrader 4",
            environment="demo",
            credentials={"bridge_endpoint": "http://bridge.example.test/mt4"},
        )


def test_hosted_ninjatrader_requires_authenticated_https_bridge_and_uses_native_credentials(monkeypatch):
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    monkeypatch.delenv("NINJATRADER_BRIDGE_API_KEY", raising=False)

    adapter = _service()._resolve_desktop_adapter(
        provider="NinjaTrader",
        environment="demo",
        credentials={
            "bridge_endpoint": "https://agent.example.test/ttl",
            "bridge_api_key": "test-bridge-key",
        },
    )

    assert adapter.bridge.base_url == "https://agent.example.test/ttl"
    assert adapter.bridge.api_key == "test-bridge-key"


def test_hosted_quantower_requires_authenticated_https_bridge_and_uses_native_token(monkeypatch):
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")
    monkeypatch.delenv("QUANTOWER_BRIDGE_TOKEN", raising=False)

    adapter = _service()._resolve_desktop_adapter(
        provider="Quantower",
        environment="demo",
        credentials={
            "bridge_endpoint": "https://agent.example.test/quantower",
            "bridge_token": "test-quantower-token",
        },
    )

    assert adapter.bridge.base_url == "https://agent.example.test/quantower"
    assert adapter.bridge.session_token == "test-quantower-token"


def test_hosted_multicharts_fails_closed_until_authenticated_relay_exists(monkeypatch):
    monkeypatch.setenv("RENDER_SERVICE_ID", "srv-test")

    with pytest.raises(ProviderRuntimeUnavailable) as captured:
        _service()._resolve_desktop_adapter(
            provider="MultiCharts",
            environment="live",
            credentials={
                "bridge_endpoint": "https://agent.example.test/multicharts",
                "bridge_token": "test-token",
            },
        )

    assert captured.value.as_detail()["runtime"] == "authenticated MultiCharts hosted relay"
