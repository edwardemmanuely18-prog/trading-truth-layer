from datetime import datetime

from ttl_windows_agent.state import AgentStateStore


def test_state_store_writes_and_reads_atomically(tmp_path):
    store = AgentStateStore(tmp_path / "state" / "agent-state.json")
    first = store.initialize(pid=123)
    assert first["status"] == "starting"
    assert first["pid"] == 123

    updated = store.record_scan(
        summary={
            "provider_count": 10,
            "installed_provider_count": 3,
            "running_provider_count": 2,
            "status_counts": {"running": 2, "installed": 1, "not_detected": 7},
        }
    )
    assert updated["status"] == "running"
    assert store.read()["last_scan_summary"]["provider_count"] == 10
    assert list((tmp_path / "state").glob(".agent-state-*.tmp")) == []


def test_state_store_returns_none_for_missing_or_invalid_json(tmp_path):
    state_file = tmp_path / "agent-state.json"
    store = AgentStateStore(state_file)
    assert store.read() is None

    state_file.write_text("{bad json", encoding="utf-8")
    assert store.read() is None


def test_state_store_uses_timezone_aware_timestamps(tmp_path):
    store = AgentStateStore(tmp_path / "agent-state.json")
    state = store.initialize(pid=456)
    assert datetime.fromisoformat(state["heartbeat_at"]).tzinfo is not None
    assert state["schema_version"] == 1


def test_inventory_commit_discards_mt5_accounts_when_consent_epoch_changed(tmp_path):
    store = AgentStateStore(tmp_path / "agent-state.json")
    store.update(mt5_read_only_session_discovery_enabled=True, mt5_consent_epoch=4)

    projection = {
        "schema_version": 1,
        "providers": [
            {
                "provider_key": "mt5",
                "accounts": [{"account_label": "Account ••••1234"}],
                "readiness": {"status": "native_session_attached"},
            },
            {
                "provider_key": "ctrader",
                "accounts": [],
                "readiness": {"status": "oauth_authorization_managed_by_ttl"},
            },
        ],
    }
    store.update(mt5_consent_epoch=5)
    state = store.commit_inventory_projection(
        projection,
        expected_mt5_consent_epoch=4,
    )

    providers = state["last_inventory_projection"]["providers"]
    assert providers[0]["accounts"] == []
    assert providers[0]["readiness"]["status"] == "native_session_refresh_required"
    assert providers[1]["readiness"]["status"] == "oauth_authorization_managed_by_ttl"


def test_inventory_commit_removes_mt5_accounts_when_consent_is_disabled(tmp_path):
    store = AgentStateStore(tmp_path / "agent-state.json")
    store.update(mt5_read_only_session_discovery_enabled=False, mt5_consent_epoch=2)

    state = store.commit_inventory_projection(
        {
            "providers": [{
                "provider_key": "mt5",
                "accounts": [{"account_label": "Account ••••5678"}],
                "readiness": {"status": "native_session_attached"},
            }],
        },
        expected_mt5_consent_epoch=2,
    )

    mt5 = state["last_inventory_projection"]["providers"][0]
    assert mt5["accounts"] == []
    assert mt5["readiness"]["status"] == "native_session_consent_required"
