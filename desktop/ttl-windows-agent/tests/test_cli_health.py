from datetime import datetime, timedelta, timezone

from ttl_windows_agent.cli import health_projection, _should_prompt_for_first_run_activation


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



def test_interactive_first_launch_prompts_for_activation_when_unpaired():
    assert _should_prompt_for_first_run_activation(identity_exists=False, background=False) is True


def test_background_sign_in_launch_does_not_prompt_before_first_pairing():
    assert _should_prompt_for_first_run_activation(identity_exists=False, background=True) is False


def test_paired_agent_never_prompts_for_activation_again():
    assert _should_prompt_for_first_run_activation(identity_exists=True, background=False) is False
    assert _should_prompt_for_first_run_activation(identity_exists=True, background=True) is False
