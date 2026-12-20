from __future__ import annotations

from ttl_windows_agent.dashboard import (
    consume_open_window_request,
    format_heartbeat_utc,
    mt5_readiness_message,
    persist_mt5_consent,
    request_existing_agent_window,
)
from ttl_windows_agent.paths import AgentPaths


class FakeStateStore:
    def __init__(self, state=None):
        self.state = dict(state or {})

    def update(self, **changes):
        self.state.update(changes)
        return dict(self.state)

    def read(self):
        return dict(self.state)


def test_shortcut_second_launch_creates_one_shot_local_open_request(tmp_path):
    paths = AgentPaths(tmp_path)
    assert request_existing_agent_window(paths) is True
    assert paths.open_request_file.exists()
    assert consume_open_window_request(paths) is True
    assert consume_open_window_request(paths) is False


def test_mt5_consent_is_persisted_and_applied(monkeypatch):
    from ttl_windows_agent import provider_plugins

    store = FakeStateStore({"mt5_read_only_session_discovery_enabled": False})
    applied = []
    monkeypatch.setattr(provider_plugins, "configure_mt5_local_session_discovery", lambda enabled: applied.append(enabled))

    state = persist_mt5_consent(store, True)

    assert state["mt5_read_only_session_discovery_enabled"] is True
    assert store.read()["mt5_read_only_session_discovery_enabled"] is True
    assert store.read()["mt5_consent_epoch"] == 1
    assert applied == [True]


def test_mt5_consent_requires_a_boolean():
    store = FakeStateStore()
    try:
        persist_mt5_consent(store, "yes")
    except TypeError:
        pass
    else:
        raise AssertionError("non-boolean MT5 consent was accepted")
    assert store.read() == {}


def test_revoking_mt5_consent_clears_local_account_previews(monkeypatch):
    from ttl_windows_agent import provider_plugins

    store = FakeStateStore({
        "mt5_read_only_session_discovery_enabled": True,
        "last_inventory_projection": {"providers": [
            {"provider_key": "mt5", "accounts": [{"account_label": "Account ••••1234"}]},
            {"provider_key": "ctrader", "accounts": []},
        ]},
    })
    applied = []
    monkeypatch.setattr(provider_plugins, "configure_mt5_local_session_discovery", lambda enabled: applied.append(enabled))

    state = persist_mt5_consent(store, False)

    providers = state["last_inventory_projection"]["providers"]
    assert providers[0]["accounts"] == []
    assert providers[0]["readiness"]["status"] == "native_session_consent_required"
    assert providers[1]["accounts"] == []
    assert state["mt5_consent_epoch"] == 1
    assert applied == [False]


def test_mt5_readiness_messages_distinguish_consent_running_and_connected():
    assert "access is off" in mt5_readiness_message({}).lower()
    assert "open mt5" in mt5_readiness_message({
        "mt5_read_only_session_discovery_enabled": True,
        "last_inventory_projection": {"providers": [{"provider_key": "mt5", "installation_count": 1, "running_instance_count": 0}]},
    }).lower()
    assert "connected mt5 session" in mt5_readiness_message({
        "mt5_read_only_session_discovery_enabled": True,
        "last_inventory_projection": {"providers": [{
            "provider_key": "mt5", "installation_count": 1, "running_instance_count": 1,
            "readiness": {"status": "native_session_attached"}, "accounts": [{}],
        }]},
    }).lower()

def test_format_heartbeat_utc_formats_z_timestamp_without_fractional_noise():
    assert format_heartbeat_utc("2026-12-19T07:46:33.292859Z") == "19 Dec 2026, 07:46:33 UTC"


def test_format_heartbeat_utc_normalizes_offset_to_utc():
    assert format_heartbeat_utc("2026-12-19T10:46:33.292859+03:00") == "19 Dec 2026, 07:46:33 UTC"


def test_format_heartbeat_utc_treats_legacy_naive_timestamp_as_utc():
    assert format_heartbeat_utc("2026-12-19T07:46:33.292859") == "19 Dec 2026, 07:46:33 UTC"


def test_format_heartbeat_utc_handles_pending_and_invalid_values():
    assert format_heartbeat_utc(None) == "pending"
    assert format_heartbeat_utc("") == "pending"
    assert format_heartbeat_utc("not-a-timestamp") == "unavailable"


def test_mt5_reconsent_advances_epoch_and_applies_process_gate(monkeypatch):
    from ttl_windows_agent import provider_plugins

    store = FakeStateStore({
        "mt5_read_only_session_discovery_enabled": False,
        "mt5_consent_epoch": 9,
    })
    applied = []
    monkeypatch.setattr(
        provider_plugins,
        "configure_mt5_local_session_discovery",
        lambda enabled: applied.append(enabled),
    )

    state = persist_mt5_consent(store, True)

    assert state["mt5_read_only_session_discovery_enabled"] is True
    assert state["mt5_consent_epoch"] == 10
    assert applied == [True]


def test_mt5_consent_persists_before_process_gate_is_enabled(monkeypatch):
    from ttl_windows_agent import provider_plugins

    events = []

    class RecordingStateStore(FakeStateStore):
        def set_mt5_read_only_consent(self, enabled):
            events.append(("persist", enabled))
            return self.update(
                mt5_read_only_session_discovery_enabled=enabled,
                mt5_consent_epoch=self.state.get("mt5_consent_epoch", 0) + (
                    1 if self.state.get("mt5_read_only_session_discovery_enabled") is not enabled else 0
                ),
            )

    monkeypatch.setattr(
        provider_plugins,
        "configure_mt5_local_session_discovery",
        lambda enabled: events.append(("configure", enabled)),
    )
    store = RecordingStateStore({"mt5_read_only_session_discovery_enabled": False})
    state = persist_mt5_consent(store, True)

    assert state["mt5_read_only_session_discovery_enabled"] is True
    assert events == [("persist", True), ("configure", True)]
