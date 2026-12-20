from datetime import datetime

import pytest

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


def test_mt5_consent_state_change_increments_epoch_and_clears_preview(tmp_path):
    store = AgentStateStore(tmp_path / "agent-state.json")
    store.update(
        mt5_read_only_session_discovery_enabled=True,
        mt5_consent_epoch=12,
        last_inventory_projection={
            "providers": [
                {
                    "provider_key": "mt5",
                    "accounts": [{"account_label": "Account ••••1234"}],
                    "readiness": {"status": "native_session_attached"},
                },
                {
                    "provider_key": "ctrader",
                    "accounts": [{"account_label": "Account ••••5678"}],
                    "readiness": {"status": "local_bridge_healthy"},
                },
            ],
        },
    )

    state = store.set_mt5_read_only_consent(False)
    providers = state["last_inventory_projection"]["providers"]
    mt5 = next(item for item in providers if item["provider_key"] == "mt5")
    ctrader = next(item for item in providers if item["provider_key"] == "ctrader")

    assert state["mt5_read_only_session_discovery_enabled"] is False
    assert state["mt5_consent_epoch"] == 13
    assert mt5["accounts"] == []
    assert mt5["readiness"]["status"] == "native_session_consent_required"
    assert ctrader["accounts"] == [{"account_label": "Account ••••5678"}]


def test_mt5_reconsent_requires_a_fresh_scan_and_advances_epoch(tmp_path):
    store = AgentStateStore(tmp_path / "agent-state.json")
    store.update(
        mt5_read_only_session_discovery_enabled=False,
        mt5_consent_epoch=3,
        last_inventory_projection={
            "providers": [{
                "provider_key": "mt5",
                "accounts": [],
                "readiness": {"status": "native_session_consent_required"},
            }],
        },
    )

    state = store.set_mt5_read_only_consent(True)
    mt5 = state["last_inventory_projection"]["providers"][0]

    assert state["mt5_read_only_session_discovery_enabled"] is True
    assert state["mt5_consent_epoch"] == 4
    assert mt5["accounts"] == []
    assert mt5["readiness"]["status"] == "native_session_refresh_required"


def test_mt5_consent_state_setter_is_idempotent_when_value_is_unchanged(tmp_path):
    store = AgentStateStore(tmp_path / "agent-state.json")
    store.update(mt5_read_only_session_discovery_enabled=False, mt5_consent_epoch=7)

    state = store.set_mt5_read_only_consent(False)

    assert state["mt5_consent_epoch"] == 7


def test_mt5_consent_state_setter_rejects_non_boolean_values(tmp_path):
    store = AgentStateStore(tmp_path / "agent-state.json")
    with pytest.raises(TypeError, match="explicit boolean"):
        store.set_mt5_read_only_consent("yes")
    assert store.read() is None


def test_inventory_send_guard_rejects_revoked_or_stale_projection(tmp_path):
    import hashlib
    import json

    store = AgentStateStore(tmp_path / "agent-state.json")
    state = store.set_mt5_read_only_consent(True)
    projection = {
        "providers": [{
            "provider_key": "mt5",
            "accounts": [{"account_label": "Account ••••1234"}],
        }]
    }
    state = store.commit_inventory_projection(
        projection,
        expected_mt5_consent_epoch=state["mt5_consent_epoch"],
    )
    canonical = json.dumps(
        state["last_inventory_projection"],
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
    digest = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    epoch = state["mt5_consent_epoch"]

    with store.inventory_projection_send_guard(
        expected_mt5_consent_epoch=epoch,
        expected_sha256=digest,
    ) as current:
        assert current is not None

    store.set_mt5_read_only_consent(False)
    with store.inventory_projection_send_guard(
        expected_mt5_consent_epoch=epoch,
        expected_sha256=digest,
    ) as current:
        assert current is None


def test_inventory_ack_cannot_mark_a_newer_projection_as_delivered(tmp_path):
    import hashlib
    import json

    store = AgentStateStore(tmp_path / "agent-state.json")
    state = store.set_mt5_read_only_consent(False)
    projection = {"providers": [{"provider_key": "mt5", "accounts": []}]}
    state = store.commit_inventory_projection(
        projection,
        expected_mt5_consent_epoch=state["mt5_consent_epoch"],
    )
    old_epoch = state["mt5_consent_epoch"]
    old_digest = hashlib.sha256(
        json.dumps(
            state["last_inventory_projection"],
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode("utf-8")
    ).hexdigest()

    store.set_mt5_read_only_consent(True)
    assert store.mark_inventory_projection_acknowledged(
        expected_mt5_consent_epoch=old_epoch,
        expected_sha256=old_digest,
    ) is False
    assert store.read().get("last_inventory_sha256") is None
