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
