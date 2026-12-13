from datetime import datetime, timedelta, timezone

from ttl_windows_agent.cli import health_projection


def test_health_projection_recognizes_fresh_heartbeat():
    now = datetime.now(timezone.utc)
    state = {
        "status": "running",
        "heartbeat_at": now.isoformat(),
        "agent_version": "0.2.0",
        "last_scan_summary": {"provider_count": 10},
    }
    result = health_projection(state, now=now)
    assert result["runtime_state"] == "running"
    assert result["heartbeat_age_seconds"] == 0.0


def test_health_projection_marks_stale_heartbeat_not_running():
    now = datetime.now(timezone.utc)
    state = {
        "status": "running",
        "heartbeat_at": (now - timedelta(minutes=2)).isoformat(),
    }
    result = health_projection(state, now=now)
    assert result["runtime_state"] == "not_running"
    assert result["reported_state"] == "running"
