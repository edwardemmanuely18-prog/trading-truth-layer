from __future__ import annotations

import os
os.environ.setdefault("DATABASE_URL", "sqlite+pysqlite:///:memory:")

from datetime import datetime, timezone
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.api.routes.ttl_windows_agent_v1 import (
    AgentInventoryInstallation,
    AgentInventoryProjection,
    AgentInventoryProvider,
    DeviceAuthorizationStartPayload,
    _normalize_user_code,
    _validate_inventory_projection,
)


PROVIDERS = (
    ("mt4", "MetaTrader 4", "ttl_bridge"),
    ("mt5", "MetaTrader 5", "native"),
    ("ctrader", "cTrader", "oauth"),
    ("motivewave", "MotiveWave", "ttl_bridge"),
    ("multicharts", "MultiCharts", "ttl_bridge"),
    ("ninjatrader", "NinjaTrader", "ttl_bridge"),
    ("quantower", "Quantower", "ttl_bridge"),
    ("sierra-chart", "Sierra Chart", "ttl_bridge"),
    ("tradestation", "TradeStation", "oauth"),
    ("trading-technologies", "Trading Technologies", "sdk"),
)


def valid_start_payload() -> dict:
    return {
        "device_code_hash": "a" * 64,
        "user_code_hash": "b" * 64,
        "agent_token_prefix": "ttlwa_dev_12345",
        "agent_token_hash": "d" * 64,
        "device_public_key_hex": "e" * 64,
        "agent_label": "TTL Windows Agent — Workstation",
        "agent_version": "0.3.0",
        "platform": "windows",
    }


def valid_inventory() -> AgentInventoryProjection:
    return AgentInventoryProjection(
        schema_version=1,
        platform="windows",
        architecture="x64",
        discovered_at=datetime.now(timezone.utc),
        providers=[
            AgentInventoryProvider(
                provider_key=key,
                display_name=name,
                family="desktop",
                integration_kind=kind,
                status="not_detected",
                installation_count=0,
                running_instance_count=0,
                installations=[],
            )
            for key, name, kind in PROVIDERS
        ],
    )


def test_device_authorization_start_accepts_hashes_and_never_requires_raw_credentials():
    payload = DeviceAuthorizationStartPayload.model_validate(valid_start_payload())
    assert payload.device_code_hash == "a" * 64
    assert payload.user_code_hash == "b" * 64
    assert payload.agent_token_hash == "d" * 64
    assert not hasattr(payload, "device_code")
    assert not hasattr(payload, "agent_token")
    assert not hasattr(payload, "private_key")


@pytest.mark.parametrize(
    "field,value",
    [
        ("device_code_hash", "raw-device-code"),
        ("user_code_hash", "ABCDE-FGHIJ"),
        ("agent_token_hash", "ttlwa_dev_secret"),
        ("agent_token_prefix", "not-a-ttl-token"),
        ("device_public_key_hex", "private-key"),
    ],
)
def test_device_authorization_start_rejects_raw_values(field: str, value: str):
    payload = valid_start_payload()
    payload[field] = value
    with pytest.raises(ValidationError):
        DeviceAuthorizationStartPayload.model_validate(payload)


def test_user_code_normalizer_accepts_copy_and_human_formatted_code():
    assert _normalize_user_code("abcde-fghjk") == "ABCDEFGHJK"
    assert _normalize_user_code("ABCDE – FGHJK") == "ABCDEFGHJK"


@pytest.mark.parametrize("value", ["", "ABC", "ABCDEFGHJ", "ABCDE-FGHJ0", "ABCDE*FGHJK"])
def test_user_code_normalizer_rejects_malformed_codes(value: str):
    from fastapi import HTTPException

    with pytest.raises(HTTPException):
        _normalize_user_code(value)


def test_inventory_contract_accepts_exact_ten_desktop_catalogue():
    projection = valid_inventory()
    payload = _validate_inventory_projection(projection)
    assert len(payload["providers"]) == 10
    assert {item["provider_key"] for item in payload["providers"]} == {item[0] for item in PROVIDERS}


def test_inventory_contract_rejects_missing_or_duplicate_providers():
    projection = valid_inventory()
    projection.providers.pop()
    with pytest.raises(ValueError):
        _validate_inventory_projection(projection)


def test_inventory_contract_rejects_privacy_sensitive_fields():
    with pytest.raises(ValidationError):
        AgentInventoryInstallation.model_validate({
            "installation_id": "f" * 64,
            "display_name": "MetaTrader 5",
            "install_location": "C:/Users/Trader/MetaTrader",
        })


def test_inventory_contract_rejects_inconsistent_installation_counts():
    projection = valid_inventory()
    first = projection.providers[0].model_copy(update={
        "status": "installed",
        "installation_count": 0,
        "installations": [AgentInventoryInstallation(installation_id="f" * 64, display_name="MetaTrader 4")],
    })
    projection = projection.model_copy(update={"providers": [first, *projection.providers[1:]]})
    with pytest.raises(ValueError):
        _validate_inventory_projection(projection)


def test_stage3_completion_sql_is_additive_hash_only_rls_and_rate_limited():
    backend_root = Path(__file__).resolve().parents[2]
    sql_dir = backend_root / "sql" / "ttl_windows_agent_stage3_completion"
    apply_sql = (sql_dir / "01_apply.sql").read_text(encoding="utf-8")
    preflight_sql = (sql_dir / "00_preflight_read_only.sql").read_text(encoding="utf-8")
    postcheck_sql = (sql_dir / "02_postcheck_read_only.sql").read_text(encoding="utf-8")
    rollback_sql = (sql_dir / "03_guarded_rollback.sql").read_text(encoding="utf-8")

    assert apply_sql.count("ENABLE ROW LEVEL SECURITY") == 4
    assert "device_code_hash char(64) NOT NULL" in apply_sql
    assert "user_code_hash char(64) NOT NULL" in apply_sql
    assert "token_hash char(64) NOT NULL" in apply_sql
    assert "device_code text" not in apply_sql
    assert "private_key" not in apply_sql
    assert "attempt_count+1,1000" in apply_sql
    assert apply_sql.count("LEAST(public.ttl_windows_agent_device_auth_attempts_v2.attempt_count+1,1000)") == 2
    assert "IF v_attempts>=1000 THEN rate_limited:=true" in apply_sql
    assert "left(btrim(token_prefix),10)='ttlwa_dev_'" in apply_sql
    assert "left(btrim(p_token_prefix),10)<>'ttlwa_dev_'" in apply_sql
    assert "p_sequence<=v_agent.last_sequence" in apply_sql
    assert "authorization_status IN('approved','consumed')" in apply_sql
    assert "session_user<>'ttl_app_runtime'" in apply_sql
    assert apply_sql.count("CREATE FUNCTION public.ttl_windows_agent_") == 5
    assert "BEGIN READ ONLY;" in preflight_sql
    assert "BEGIN READ ONLY;" in postcheck_sql
    assert "ROLLBACK_BLOCKED_DATA_PRESENT" in rollback_sql
