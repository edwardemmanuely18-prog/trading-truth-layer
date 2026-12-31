from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.services.data_governance_v2.retention_events import (
    RETENTION_START_EVENT_CAPABILITIES,
    get_retention_start_event_options,
    get_retention_start_event_spec,
    validate_retention_start_event,
)
from app.services.data_governance_v2.retention_evaluation import (
    _parse_instant,
    _resolve_case_closed_start,
    _resolve_direct_start,
    _status_for_policy,
)
from app.services.investigation_center_v2.domain.case_closure import (
    lifecycle_event_hash,
)

BACKEND = Path(__file__).resolve().parents[2]
SQL_DIR = BACKEND / "app/services/data_governance_v2/sql"
APPLY_SQL = SQL_DIR / "008_dg07_record_level_retention_apply.sql"
PREFLIGHT_SQL = SQL_DIR / "009_dg07_record_level_retention_preflight_read_only.sql"
POSTCHECK_SQL = SQL_DIR / "010_dg07_record_level_retention_postcheck_read_only.sql"
EVALUATOR = BACKEND / "app/services/data_governance_v2/retention_evaluation.py"
EVENTS = BACKEND / "app/services/data_governance_v2/retention_events.py"
SERVICE = BACKEND / "app/services/data_governance_v2/service.py"
ROUTES = BACKEND / "app/api/routes/workspace_settings_v2.py"
INVENTORY = BACKEND / "app/services/authorization_v2/route_policy_inventory.json"
PANEL = BACKEND.parent / "frontend/src/components/settings-v2/DataGovernancePanel.tsx"
FRONTEND_API = BACKEND.parent / "frontend/src/lib/workspace-data-governance-v2-api.ts"


class Result:
    def __init__(self, *, first=None, rows=None, scalar=None):
        self._first = first
        self._rows = list(rows or [])
        self._scalar = scalar

    def mappings(self):
        return self

    def first(self):
        return self._first

    def all(self):
        return self._rows

    def scalar(self):
        return self._scalar


class CaseLifecycleDb:
    def __init__(self, *, event_type: str, case_status: str, tamper_case_hash: bool = False):
        self.calls = []
        self.event_type = event_type
        self.case_status = case_status
        lifecycle_id = "IIS-CASE-CLOSE-TEST" if event_type == "CASE_CLOSED" else "IIS-CASE-REOPEN-TEST"
        lifecycle_event_id = "IIS-CASE-LC-EVT-TEST"
        case_event_id = "IIS-EVT-TEST"
        actor_user_id = "41"
        actor_assignment_id = "assignment-41"
        lifecycle_payload = {"decision": "APPROVE"}
        calculated_lifecycle_hash = lifecycle_event_hash(
            lifecycle_id=lifecycle_id,
            sequence=1,
            event_type=event_type,
            payload=lifecycle_payload,
            previous_hash=None,
            actor_user_id=actor_user_id,
            actor_assignment_id=actor_assignment_id,
        )
        case_event_hash = "b" * 64
        if tamper_case_hash:
            case_event_hash = "c" * 64
        self.latest = {
            "case_event_sequence": 17,
            "case_event_id": case_event_id,
            "case_event_type": f"INVESTIGATION_{event_type}",
            "case_event_hash": case_event_hash,
            "lifecycle_id": lifecycle_id,
            "lifecycle_type": "CLOSURE" if event_type == "CASE_CLOSED" else "REOPENING",
            "event_type": event_type,
            "lifecycle_event_sequence": 1,
            "lifecycle_event_id": lifecycle_event_id,
            "lifecycle_case_event_id": case_event_id,
            "lifecycle_case_event_hash": case_event_hash,
            "event_sha256": calculated_lifecycle_hash,
            "created_at": datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc),
        }
        self.events = [{
            "lifecycle_id": lifecycle_id,
            "event_sequence": 1,
            "event_type": event_type,
            "event_payload_json": lifecycle_payload,
            "event_sha256": calculated_lifecycle_hash,
            "previous_event_sha256": None,
            "actor_user_id": actor_user_id,
            "actor_assignment_id": actor_assignment_id,
        }]
        self.case_event = {
            "event_id": case_event_id,
            "event_type": f"INVESTIGATION_{event_type}",
            "event_hash": case_event_hash,
            "event_sequence": 17,
            "payload_json": {
                "lifecycle_id": lifecycle_id,
                "lifecycle_type": "CLOSURE" if event_type == "CASE_CLOSED" else "REOPENING",
                "event_sequence": 1,
                "lifecycle_event_id": lifecycle_event_id,
                "lifecycle_event_sha256": calculated_lifecycle_hash,
                "event_type": event_type,
            },
        }

    def execute(self, statement, params=None):
        sql = str(statement)
        self.calls.append((sql, dict(params or {})))
        if "FROM public.ttl_investigation_events_v2 AS case_event" in sql:
            return Result(first=self.latest)
        if "FROM public.ttl_iis_case_lifecycle_events_v2" in sql:
            return Result(rows=self.events)
        if "FROM public.ttl_investigation_events_v2" in sql:
            return Result(first=self.case_event)
        raise AssertionError(f"Unexpected SQL in lifecycle unit test: {sql[:160]}")


@pytest.mark.parametrize(
    ("record_type", "event_code"),
    [
        ("BROKER_CONNECTION", "RECORD_CREATED"),
        ("CLAIM_RECORD", "RECORD_FINALIZED"),
        ("CLAIM_SNAPSHOT", "RECORD_CREATED"),
        ("INVESTIGATION_CASE", "CASE_CLOSED"),
        ("INVESTIGATION_PRESERVATION", "RELATIONSHIP_CLOSED"),
        ("MARKET_ENVIRONMENT_RECORD", "RECORD_CREATED"),
        ("NOTIFICATION_EVENT", "RECEIVED"),
        ("PROVIDER_CONNECTION", "RECORD_CREATED"),
        ("PROVIDER_REPORT", "RECORD_CREATED"),
        ("PUBLIC_TRUST_RECORD", "RECORD_CREATED"),
        ("REGISTERED_EVIDENCE", "RECORD_CREATED"),
        ("TRADING_RECORD", "RECORD_FINALIZED"),
        ("WORKSPACE_AUDIT_EVENT", "RECORD_CREATED"),
        ("WORKSPACE_IDENTITY", "RECORD_CREATED"),
        ("WORKSPACE_MEMBERSHIP", "RELATIONSHIP_CLOSED"),
        ("WORKSPACE_PREFERENCES", "RECORD_CREATED"),
    ],
)
def test_supported_family_event_pairs_are_explicitly_registered(record_type, event_code):
    validate_retention_start_event(record_type, event_code)
    assert get_retention_start_event_spec(record_type, event_code) is not None
    assert event_code in {option["value"] for option in get_retention_start_event_options(record_type)}


def test_event_contract_covers_all_17_workspace_catalogue_families():
    expected = {
        "BROKER_CONNECTION", "CLAIM_RECORD", "CLAIM_SNAPSHOT", "INSTITUTIONAL_PROFILE",
        "INVESTIGATION_CASE", "INVESTIGATION_PRESERVATION", "MARKET_ENVIRONMENT_RECORD",
        "NOTIFICATION_EVENT", "PROVIDER_CONNECTION", "PROVIDER_REPORT", "PUBLIC_TRUST_RECORD",
        "REGISTERED_EVIDENCE", "TRADING_RECORD", "WORKSPACE_AUDIT_EVENT", "WORKSPACE_IDENTITY",
        "WORKSPACE_MEMBERSHIP", "WORKSPACE_PREFERENCES",
    }
    assert set(RETENTION_START_EVENT_CAPABILITIES) == expected
    assert all(get_retention_start_event_options(code) for code in expected)


def test_unsupported_family_event_pair_is_rejected_instead_of_using_generic_created_at():
    with pytest.raises(ValueError, match="not supported"):
        validate_retention_start_event("WORKSPACE_MEMBERSHIP", "CASE_CLOSED")
    with pytest.raises(ValueError, match="not supported"):
        validate_retention_start_event("UNKNOWN_RECORD_FAMILY", "RECORD_CREATED")


def test_retention_start_event_options_are_labelled_and_explain_source_semantics():
    options = get_retention_start_event_options("INVESTIGATION_CASE")
    assert options == [{
        "value": "RECORD_CREATED",
        "label": "Record created",
        "description": "The case's authoritative detection timestamp.",
    }, {
        "value": "CASE_CLOSED",
        "label": "Case closed",
        "description": "A verified, hash-chained IIS CASE_CLOSED lifecycle event that remains the latest closure state; a later CASE_REOPENED cancels this trigger.",
    }]


def test_case_and_trade_event_contracts_use_authoritative_source_fields():
    assert get_retention_start_event_spec("INVESTIGATION_CASE", "CASE_CLOSED")["source_relation"] == "ttl_iis_case_lifecycle_events_v2"
    assert get_retention_start_event_spec("TRADING_RECORD", "RECORD_CREATED")["timestamp_fields"] == {"trades": "opened_at"}
    assert get_retention_start_event_spec("TRADING_RECORD", "RECORD_FINALIZED")["timestamp_fields"] == {"trades": "closed_at"}


def test_parse_instant_normalizes_aware_and_database_local_naive_timestamps_to_utc():
    aware = _parse_instant("2026-12-01T12:00:00+03:00", "GMT")
    naive = _parse_instant("2026-12-01T09:00:00", "GMT")
    assert aware == datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    assert naive == datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


def test_parse_instant_rejects_invalid_timestamp_and_unknown_database_timezone():
    with pytest.raises(ValueError, match="ISO-8601"):
        _parse_instant("not-a-date", "GMT")
    with pytest.raises(ValueError, match="timezone"):
        _parse_instant("2026-12-01T09:00:00", "Mars/Olympus_Mons")


def test_claim_finalization_requires_terminal_state_and_immutable_lock_timestamp():
    spec = get_retention_start_event_spec("CLAIM_RECORD", "RECORD_FINALIZED")
    start, status, _ = _resolve_direct_start(
        record_type_code="CLAIM_RECORD", source_relation="ucs_claims",
        metadata={"terminal": False, "locked_at": None}, spec=spec, database_timezone="GMT",
    )
    assert start is None and status == "AWAITING_START_EVENT"

    start, status, _ = _resolve_direct_start(
        record_type_code="CLAIM_RECORD", source_relation="ucs_claims",
        metadata={"terminal": True, "locked_at": "2026-12-01T09:00:00+00:00"},
        spec=spec, database_timezone="GMT",
    )
    assert start == datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    assert status == "START_EVENT_VERIFIED"


def test_restored_membership_does_not_restart_retention_from_historical_revocation():
    spec = get_retention_start_event_spec("WORKSPACE_MEMBERSHIP", "RELATIONSHIP_CLOSED")
    start, status, detail = _resolve_direct_start(
        record_type_code="WORKSPACE_MEMBERSHIP",
        source_relation="workspace_memberships",
        metadata={"membership_status": "ACTIVE", "revoked_at": "2026-11-01T12:00:00+00:00"},
        spec=spec,
        database_timezone="GMT",
    )
    assert start is None
    assert status == "AWAITING_START_EVENT"
    assert "historical revocation" in detail


def test_revoked_membership_requires_a_real_revocation_timestamp():
    spec = get_retention_start_event_spec("WORKSPACE_MEMBERSHIP", "RELATIONSHIP_CLOSED")
    start, status, _ = _resolve_direct_start(
        record_type_code="WORKSPACE_MEMBERSHIP",
        source_relation="workspace_memberships",
        metadata={"membership_status": "REVOKED", "revoked_at": None},
        spec=spec,
        database_timezone="GMT",
    )
    assert start is None and status == "INVALID_SOURCE_EVENT"


def test_released_iis_preservation_instruction_uses_release_timestamp_only():
    spec = get_retention_start_event_spec("INVESTIGATION_PRESERVATION", "RELATIONSHIP_CLOSED")
    start, status, _ = _resolve_direct_start(
        record_type_code="INVESTIGATION_PRESERVATION",
        source_relation="ttl_iis_preservation_records_v2",
        metadata={"record_status": "RELEASED", "released_at": "2026-12-01T09:00:00Z"},
        spec=spec,
        database_timezone="GMT",
    )
    assert start == datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    assert status == "START_EVENT_VERIFIED"


def test_trading_close_is_not_inferred_for_open_trade():
    spec = get_retention_start_event_spec("TRADING_RECORD", "RECORD_FINALIZED")
    start, status, _ = _resolve_direct_start(
        record_type_code="TRADING_RECORD", source_relation="trades",
        metadata={"closed_at": None}, spec=spec, database_timezone="GMT",
    )
    assert start is None and status == "AWAITING_START_EVENT"


def test_retention_status_calculates_fixed_period_and_marks_expiry_at_boundary():
    start = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)
    expiry = start + timedelta(days=30)
    status, actual_expiry, code, _ = _status_for_policy(
        retention_mode="FIXED_PERIOD", retention_period_days=30,
        start_at=start, source_status="START_EVENT_VERIFIED", evaluated_at=expiry - timedelta(seconds=1),
    )
    assert status == "RETENTION_ACTIVE"
    assert actual_expiry == expiry
    assert code == "RETENTION_IN_FORCE"

    status, actual_expiry, code, _ = _status_for_policy(
        retention_mode="FIXED_PERIOD", retention_period_days=30,
        start_at=start, source_status="START_EVENT_VERIFIED", evaluated_at=expiry,
    )
    assert status == "EXPIRY_REACHED"
    assert actual_expiry == expiry
    assert code == "RETENTION_PERIOD_ELAPSED"


@pytest.mark.parametrize(
    ("mode", "expected_status"),
    [("INDEFINITE", "RETAINED_INDEFINITE"), ("REVIEW_REQUIRED", "REVIEW_REQUIRED")],
)
def test_non_fixed_retention_modes_never_calculate_expiry(mode, expected_status):
    status, expiry, _, _ = _status_for_policy(
        retention_mode=mode, retention_period_days=None,
        start_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        source_status="START_EVENT_VERIFIED",
        evaluated_at=datetime(2026, 12, 2, tzinfo=timezone.utc),
    )
    assert status == expected_status
    assert expiry is None


def test_missing_and_future_source_events_fail_closed():
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    status, expiry, code, _ = _status_for_policy(
        retention_mode="FIXED_PERIOD", retention_period_days=10,
        start_at=None, source_status="AWAITING_START_EVENT", evaluated_at=now,
    )
    assert (status, expiry, code) == ("AWAITING_START_EVENT", None, "START_EVENT_PENDING")

    status, expiry, code, _ = _status_for_policy(
        retention_mode="FIXED_PERIOD", retention_period_days=10,
        start_at=now + timedelta(days=1), source_status="START_EVENT_VERIFIED", evaluated_at=now,
    )
    assert (status, expiry, code) == ("INVALID_SOURCE_EVENT", None, "SOURCE_EVENT_IN_FUTURE")


@pytest.mark.parametrize(
    ("event_type", "status", "expected_status"),
    [
        ("CASE_CLOSED", "CLOSED", "START_EVENT_VERIFIED"),
        ("CASE_REOPENED", "REOPENED", "AWAITING_START_EVENT"),
    ],
)
def test_case_closure_and_reopening_lifecycle_events_are_hash_verified(event_type, status, expected_status):
    from app.services.data_governance_v2.retention_evaluation import _resolve_case_closed_start

    db = CaseLifecycleDb(event_type=event_type, case_status=status)
    start, result_status, _, event_ref, event_hash = _resolve_case_closed_start(
        db,
        workspace_id=12,
        record={"source_record_key": "12:CASE-1"},
        metadata={"investigation_id": "CASE-1", "status": status},
        database_timezone="GMT",
    )
    assert result_status == expected_status
    assert event_ref == "IIS-EVT-TEST"
    assert len(event_hash or "") == 64
    assert (start is not None) is (expected_status == "START_EVENT_VERIFIED")


def test_case_lifecycle_cross_ledger_hash_mismatch_is_not_accepted():
    from app.services.data_governance_v2.retention_evaluation import _resolve_case_closed_start

    db = CaseLifecycleDb(event_type="CASE_CLOSED", case_status="CLOSED", tamper_case_hash=True)
    start, status, detail, *_ = _resolve_case_closed_start(
        db,
        workspace_id=12,
        record={"source_record_key": "12:CASE-1"},
        metadata={"investigation_id": "CASE-1", "status": "CLOSED"},
        database_timezone="GMT",
    )
    assert start is None
    assert status == "INVALID_SOURCE_EVENT"
    assert "cross-ledger" in detail.lower() or "hash" in detail.lower()


def test_dg07_schema_is_workspace_scoped_append_only_and_has_no_disposition_privileges():
    sql = APPLY_SQL.read_text(encoding="utf-8")
    for table in ("ttl_dg_retention_evaluations_v2", "ttl_dg_retention_current_v2"):
        assert f"CREATE TABLE public.{table}" in sql
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY" in sql
        assert f"GRANT SELECT ON TABLE public.{table} TO ttl_app_runtime" in sql
    assert "trg_ttl_dg_retention_evaluation_immutable_v2" in sql
    assert "trg_ttl_dg_retention_evaluation_no_truncate_v2" in sql
    assert "trg_ttl_dg_retention_current_guard_v2" in sql
    assert "evaluation history is immutable" in sql
    assert "e.reason_detail=NEW.reason_detail" in sql
    assert "e.source_event_hash IS NOT DISTINCT FROM NEW.source_event_hash" in sql
    assert "ttl.workspace_id" in sql and "ttl.user_id" in sql
    assert "GRANT DELETE" not in sql.upper()
    assert "GRANT TRUNCATE" not in sql.upper()
    assert "GRANT ALL PRIVILEGES" not in sql.upper()
    assert "DO $dg07_guard$" in sql
    assert "runtime unexpectedly has CREATE on public" in sql


def test_dg07_preflight_and_postcheck_are_read_only_and_inspect_rls_and_immutable_history():
    preflight = PREFLIGHT_SQL.read_text(encoding="utf-8")
    postcheck = POSTCHECK_SQL.read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY" in preflight
    assert "target_tables_absent" in preflight
    assert "draft_only_constraint" in preflight
    assert "BEGIN TRANSACTION READ ONLY" in postcheck
    assert "history_immutable_triggers" in postcheck
    assert "no_disposition_privileges" in postcheck
    assert "DELETE FROM" not in preflight.upper()
    assert "UPDATE " not in preflight.upper()


def test_dg07_routes_are_workspace_scoped_and_reuse_existing_data_governance_capabilities():
    routes = ROUTES.read_text(encoding="utf-8")
    assert '@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluations")' in routes
    assert '@router.get("/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluation-history")' in routes
    assert '@router.post("/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluations/{record_type_code}/evaluate")' in routes
    assert routes.count("DATA_GOVERNANCE_READ") >= 4
    assert routes.count("DATA_GOVERNANCE_RETENTION_MANAGE") >= 8
    assert "actor_user_id=access.user_id" in routes
    assert "RetentionEvaluationRequest" in routes


def test_dg07_route_inventory_has_three_additive_routes_without_new_router_or_capabilities():
    import json
    inventory = json.loads(INVENTORY.read_text(encoding="utf-8"))
    expected = {
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluations"),
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluation-history"),
        ("POST", "/api/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluations/{record_type_code}/evaluate"),
    }
    rows = {(item["method"], item["path"]): item for item in inventory["routes"]}
    assert expected.issubset(rows)
    assert inventory["router_registration_count"] == 66
    assert inventory["route_registration_count"] == 791 == len(inventory["routes"])
    assert inventory["unique_method_path_count"] == 787
    for key in expected:
        row = rows[key]
        assert row["policy_id"] is None
        assert row["required_domain"] == "administration"
        assert row["dependency_scope"] == "workspace"
        assert row["implementation_status"] == "implemented_pending_dg07_acceptance"


def test_frontend_exposes_family_specific_events_bounded_evaluation_and_immutable_history():
    api = FRONTEND_API.read_text(encoding="utf-8")
    panel = PANEL.read_text(encoding="utf-8")
    assert "retention_start_event_options" in api
    assert "evaluateDataGovernanceRetentionRecords" in api
    assert "getDataGovernanceRetentionEvaluationHistory" in api
    assert "policyDraftEvents.map" in panel and "versionDraftEvents.map" in panel
    assert "Evaluate next source page" in panel
    assert "Immutable history" in panel
    assert "evaluationSourceOffset" in panel
    assert "item.reason_detail" in panel
    assert "preservation-hold integration" in panel.lower()
