from __future__ import annotations

import os

# App imports construct SQLAlchemy's engine at module load. Use a process-local
# SQLite URL for this schema-free contract suite; no connection is opened.
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

import json
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app.api.routes.ttl_windows_agent_v1 import (
    AgentHeartbeatPayload,
    AgentInventoryMessage,
    AgentInventoryProjection,
    _validate_inventory_projection,
    AgentRevokePayload,
    _require_agent_bearer,
    _INTERNAL_VALIDATION_ARTIFACT_NAME,
    _INTERNAL_VALIDATION_SOURCE_SHA,
    _INTERNAL_VALIDATION_ARTIFACT_DIGEST,
    _internal_validation_settings,
)



def test_internal_validation_artifact_pin_targets_agent_14():
    assert _INTERNAL_VALIDATION_ARTIFACT_NAME == "TTLWindowsAgent-14"
    assert _INTERNAL_VALIDATION_SOURCE_SHA == "614a093314aa5354bf1f887af56df92fc42527d7"
    assert _INTERNAL_VALIDATION_ARTIFACT_DIGEST == (
        "sha256:92a6a4d5aa20a5598ad3c3ad0049222f562bc53177954a75cf14a77e1eb96810"
    )


def test_internal_validation_artifact_configuration_is_workspace_scoped(monkeypatch):
    monkeypatch.setenv("TTL_WINDOWS_AGENT_INTERNAL_VALIDATION_WORKSPACE_IDS", "731, 902")
    monkeypatch.setenv("TTL_WINDOWS_AGENT_INTERNAL_VALIDATION_ARTIFACT_ID", "17300203876")
    monkeypatch.setenv("TTL_GITHUB_ACTIONS_READ_TOKEN", "test-token")

    assert _internal_validation_settings(902) == ("17300203876", "test-token")
    assert _internal_validation_settings(903) is None

    monkeypatch.setenv("TTL_WINDOWS_AGENT_INTERNAL_VALIDATION_ARTIFACT_ID", "not-an-id")
    assert _internal_validation_settings(902) is None

def valid_heartbeat_payload() -> dict:
    return {
        "schema_version": 1,
        "type": "heartbeat",
        "message_id": "f58f1792-0b41-4b63-bc0e-7d079bc1a52e",
        "sequence": 1,
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "payload": {
            "runtime_state": "running",
            "agent_version": "0.3.0",
            "provider_count": 10,
            "installed_provider_count": 2,
            "running_provider_count": 1,
            "last_scan_at": datetime.now(timezone.utc).isoformat(),
        },
    }


def test_heartbeat_contract_accepts_only_allowlisted_aggregate_health():
    payload = AgentHeartbeatPayload.model_validate_json(json.dumps(valid_heartbeat_payload()))
    normalized = payload.validated_health()

    assert normalized["runtime_state"] == "running"
    assert normalized["provider_count"] == 10
    assert normalized["installed_provider_count"] == 2
    assert normalized["running_provider_count"] == 1
    assert normalized["last_scan_at"].tzinfo is not None


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value["payload"].update(account_id="private-account"),
        lambda value: value["payload"].update(install_location="C:/Users/example"),
        lambda value: value["payload"].update(password="should-never-be-accepted"),
        lambda value: value["payload"].update(provider_count=True),
        lambda value: value["payload"].update(running_provider_count=11),
        lambda value: value.update(type="execute_command"),
    ],
)
def test_heartbeat_contract_rejects_unknown_or_invalid_values(mutation):
    value = valid_heartbeat_payload()
    mutation(value)
    try:
        payload = AgentHeartbeatPayload.model_validate_json(json.dumps(value))
    except ValidationError:
        return
    with pytest.raises(ValueError):
        payload.validated_health()


def test_heartbeat_contract_rejects_extra_top_level_fields():
    value = valid_heartbeat_payload()
    value["command"] = "powershell"
    with pytest.raises(ValidationError):
        AgentHeartbeatPayload.model_validate_json(json.dumps(value))


def test_device_bearer_is_distinct_from_user_jwt():
    token = "ttlwa_dev_" + ("A" * 64)
    assert _require_agent_bearer(f"Bearer {token}") == token
    with pytest.raises(HTTPException) as error:
        _require_agent_bearer("Bearer eyJhbGciOiJIUzI1NiJ9.user.signature")
    assert error.value.status_code == 401


def test_revocation_payload_requires_a_reason():
    with pytest.raises(Exception):
        AgentRevokePayload.model_validate({"reason": "no"})
    assert AgentRevokePayload.model_validate({"reason": "Device replaced by owner"}).reason


def test_stage3_sql_is_additive_and_enforces_replay_rls_and_hash_storage():
    backend_root = Path(__file__).resolve().parents[2]
    sql = (backend_root / "sql" / "ttl_windows_agent_stage3" / "01_apply.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE public.ttl_windows_agents_v2" in sql
    assert "CREATE TABLE public.ttl_windows_agent_pairing_codes_v2" in sql
    assert "CREATE TABLE public.ttl_windows_agent_challenges_v2" in sql
    assert "CREATE TABLE public.ttl_windows_agent_events_v2" in sql
    assert sql.count("ENABLE ROW LEVEL SECURITY") == 4
    assert "token_hash char(64) NOT NULL" in sql
    assert "public.ttl_windows_agent_record_heartbeat_v1" in sql
    assert "p_sequence <= v_agent.last_sequence" in sql
    assert "p_message_id IS NOT DISTINCT FROM v_agent.last_message_id" in sql
    assert "expires_at > clock_timestamp()" in sql
    assert "IF p_nonce_hash IS NULL OR p_nonce_hash !~ '^[0-9a-f]{64}$' THEN" in sql
    assert "ON public.ttl_windows_agents_v2 (workspace_id, paired_at DESC)" in sql
    assert "ON public.ttl_windows_agents_v2 (workspace_id, created_at DESC)" not in sql
    assert len([
        line for line in sql.splitlines()
        if line.startswith("CREATE FUNCTION public.ttl_windows_agent_")
    ]) == 7
    assert sql.count("\nCOMMIT;") == 1


def test_stage3_sql_never_persists_raw_pairing_code_or_agent_token():
    backend_root = Path(__file__).resolve().parents[2]
    sql = (backend_root / "sql" / "ttl_windows_agent_stage3" / "01_apply.sql").read_text(encoding="utf-8")
    assert "code_hash char(64) NOT NULL" in sql
    assert "token_hash char(64) NOT NULL" in sql
    assert "agent_token text" not in sql
    assert "pairing_code text" not in sql



def valid_inventory_payload(*, include_readiness: bool) -> dict:
    provider_keys = (
        "mt4", "mt5", "ctrader", "motivewave", "multicharts",
        "ninjatrader", "quantower", "sierra-chart", "tradestation",
        "trading-technologies",
    )
    providers = []
    for key in provider_keys:
        provider = {
            "provider_key": key,
            "display_name": key,
            "family": "desktop",
            "integration_kind": "native" if key == "mt5" else "ttl_bridge",
            "status": "running",
            "installation_count": 1,
            "running_instance_count": 1,
            "installations": [{
                "installation_id": "a" * 64,
                "display_name": key,
                "publisher": "Vendor",
                "display_version": "1.0",
            }],
        }
        if include_readiness:
            provider["readiness"] = {
                "status": "local_bridge_healthy" if key == "multicharts" else "native_session_consent_required",
                "reason_code": "health_ok" if key == "multicharts" else "mt5_local_session_discovery_not_enabled",
                "checked_at": datetime.now(timezone.utc).isoformat(),
            }
        providers.append(provider)
    return {
        "schema_version": 1,
        "platform": "windows",
        "architecture": "x64",
        "discovered_at": datetime.now(timezone.utc).isoformat(),
        "providers": providers,
    }


def test_agent_stream_frames_accept_strict_json_uuid_and_datetime_fields():
    heartbeat_raw = json.dumps(valid_heartbeat_payload())

    # Strict Python-object validation rejects the UUID/timestamp strings that
    # are valid JSON wire representations. The stream must validate raw JSON.
    with pytest.raises(ValidationError):
        AgentHeartbeatPayload.model_validate(json.loads(heartbeat_raw))

    heartbeat = AgentHeartbeatPayload.model_validate_json(heartbeat_raw)
    assert heartbeat.message_id is not None
    assert heartbeat.sent_at.tzinfo is not None

    inventory_message = {
        "schema_version": 1,
        "type": "inventory.snapshot",
        "message_id": "f58f1792-0b41-4b63-bc0e-7d079bc1a52e",
        "sequence": 2,
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "payload": valid_inventory_payload(include_readiness=True),
    }
    inventory_raw = json.dumps(inventory_message)

    with pytest.raises(ValidationError):
        AgentInventoryMessage.model_validate(json.loads(inventory_raw))

    parsed_inventory = AgentInventoryMessage.model_validate_json(inventory_raw)
    assert parsed_inventory.message_id is not None
    assert parsed_inventory.sent_at.tzinfo is not None
    assert len(parsed_inventory.payload.providers) == 10


def test_stage4_inventory_accepts_additive_provider_readiness():
    payload = AgentInventoryProjection.model_validate_json(json.dumps(valid_inventory_payload(include_readiness=True)))
    providers = {item.provider_key: item for item in payload.providers}
    assert providers["multicharts"].readiness.status == "local_bridge_healthy"
    assert providers["mt5"].readiness.status == "native_session_consent_required"


def test_stage3_inventory_without_readiness_remains_compatible():
    payload = AgentInventoryProjection.model_validate_json(json.dumps(valid_inventory_payload(include_readiness=False)))
    assert all(item.readiness is None for item in payload.providers)


@pytest.mark.parametrize(
    "mutation",
    [
        lambda value: value["providers"][0]["readiness"].update(account_id="private-account"),
        lambda value: value["providers"][0]["readiness"].update(password="must-not-be-accepted"),
        lambda value: value["providers"][0]["readiness"].update(status="connected"),
        lambda value: value["providers"][0]["readiness"].update(reason_code="Provider is ready"),
        lambda value: value["providers"][0]["readiness"].update(command="powershell"),
    ],
)
def test_stage4_readiness_contract_rejects_secrets_commands_and_unrecognized_status(mutation):
    value = valid_inventory_payload(include_readiness=True)
    mutation(value)
    with pytest.raises(ValidationError):
        AgentInventoryProjection.model_validate_json(json.dumps(value))


def _valid_masked_account(*, installation_ref: str | None = "a" * 64, account_ref: str = "b" * 64) -> dict:
    return {
        "account_ref": account_ref,
        "installation_ref": installation_ref,
        "account_label": "Account ••••7890",
        "broker_name": "Example Broker",
        "server_name": "Example-Demo",
        "environment": "demo",
        "currency": "USD",
        "connection_state": "connected",
        "source": "MetaTrader5.account_info",
    }


def test_stage4_inventory_accepts_masked_installation_scoped_account_metadata():
    value = valid_inventory_payload(include_readiness=False)
    value["providers"][1]["accounts"] = [_valid_masked_account()]
    payload = AgentInventoryProjection.model_validate_json(json.dumps(value))
    normalized = _validate_inventory_projection(payload)
    mt5 = next(item for item in normalized["providers"] if item["provider_key"] == "mt5")
    assert mt5["accounts"][0]["installation_ref"] == "a" * 64
    assert mt5["accounts"][0]["account_label"] == "Account ••••7890"
    assert "account_id" not in mt5["accounts"][0]


@pytest.mark.parametrize(
    "mutation",
    [
        lambda account: account.update(account_id="1234567890"),
        lambda account: account.update(password="not-allowed"),
        lambda account: account.update(account_label="1234567890"),
        lambda account: account.update(credential="secret"),
    ],
)
def test_stage4_account_contract_rejects_raw_identifiers_and_secrets(mutation):
    value = valid_inventory_payload(include_readiness=False)
    account = _valid_masked_account()
    mutation(account)
    value["providers"][1]["accounts"] = [account]
    with pytest.raises(ValidationError):
        AgentInventoryProjection.model_validate_json(json.dumps(value))


def test_stage4_account_contract_rejects_unknown_installation_reference():
    value = valid_inventory_payload(include_readiness=False)
    value["providers"][1]["accounts"] = [_valid_masked_account(installation_ref="c" * 64)]
    payload = AgentInventoryProjection.model_validate_json(json.dumps(value))
    with pytest.raises(ValueError, match="unknown installation"):
        _validate_inventory_projection(payload)


def test_stage4_account_contract_rejects_duplicate_account_references():
    value = valid_inventory_payload(include_readiness=False)
    value["providers"][1]["accounts"] = [
        _valid_masked_account(account_ref="b" * 64),
        _valid_masked_account(account_ref="b" * 64),
    ]
    payload = AgentInventoryProjection.model_validate_json(json.dumps(value))
    with pytest.raises(ValueError, match="duplicate provider account"):
        _validate_inventory_projection(payload)
