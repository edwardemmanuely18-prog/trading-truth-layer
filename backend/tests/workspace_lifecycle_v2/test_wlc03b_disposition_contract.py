from __future__ import annotations

from pathlib import Path
from uuid import uuid4

import pytest

from app.services.workspace_lifecycle_v2 import operations_service


ROOT = Path(__file__).resolve().parents[2]
SQL_PATH = ROOT / "sql" / "workspace_lifecycle_v2" / "batch_3" / "01_WLC03B_APPLY.sql"


class _DB:
    def __init__(self):
        self.commits = 0

    def commit(self):
        self.commits += 1


def test_disposition_assessment_routes_to_batch3_function(monkeypatch):
    db = _DB()
    request_id = uuid4()
    called = {}
    audits = []

    monkeypatch.setattr(operations_service, "_lifecycle_request_type", lambda *a, **k: "DISPOSITION")
    def call(_db, sql, params):
        called["sql"] = sql
        called["params"] = params
        return {"status": "REVIEW_REQUIRED", "outcome": "REVIEW_REQUIRED"}
    monkeypatch.setattr(operations_service, "_call", call)
    monkeypatch.setattr(operations_service, "_audit", lambda *a, **k: audits.append(k))

    result = operations_service.assess_lifecycle_request(
        db, workspace_id=2, actor_id=11, request_id=request_id,
        reason_text="Reassess the recorded workspace disposition dependencies.",
    )

    assert "ttl_wlc_assess_disposition_request_v2" in called["sql"]
    assert result["outcome"] == "REVIEW_REQUIRED"
    assert db.commits == 1
    assert audits[0]["event_type"] == "workspace.lifecycle.assessed"


def test_ordinary_assessment_stays_on_existing_batch2_function(monkeypatch):
    db = _DB()
    request_id = uuid4()
    called = {}

    monkeypatch.setattr(operations_service, "_lifecycle_request_type", lambda *a, **k: "SUSPEND")
    def call(_db, sql, params):
        called["sql"] = sql
        return {"status": "ASSESSED", "outcome": "READY"}
    monkeypatch.setattr(operations_service, "_call", call)
    monkeypatch.setattr(operations_service, "_audit", lambda *a, **k: None)

    operations_service.assess_lifecycle_request(
        db, workspace_id=2, actor_id=11, request_id=request_id,
        reason_text="Assess the existing operational suspension request.",
    )
    assert "ttl_wlc_assess_request_v2" in called["sql"]
    assert "ttl_wlc_assess_disposition_request_v2" not in called["sql"]


def test_disposition_approval_revalidation_failure_is_audited_as_not_approved(monkeypatch):
    db = _DB()
    request_id = uuid4()
    called = {}
    audits = []

    monkeypatch.setattr(operations_service, "_lifecycle_request_type", lambda *a, **k: "DISPOSITION")
    def call(_db, sql, params):
        called["sql"] = sql
        return {"approval_created": False, "status": "REVIEW_REQUIRED"}
    monkeypatch.setattr(operations_service, "_call", call)
    monkeypatch.setattr(operations_service, "_audit", lambda *a, **k: audits.append(k))

    result = operations_service.decide_lifecycle_request(
        db, workspace_id=2, actor_id=12, request_id=request_id, decision="APPROVED",
        reason_text="Independent approval review with current dependency evidence.",
    )

    assert "ttl_wlc_approve_disposition_request_v2" in called["sql"]
    assert result["approval_created"] is False
    assert audits[0]["event_type"] == "workspace.lifecycle.approval_revalidation_blocked"
    assert db.commits == 1


def test_disposition_execution_routes_to_logical_decommission_function(monkeypatch):
    db = _DB()
    request_id = uuid4()
    called = {}
    audits = []

    monkeypatch.setattr(operations_service, "_lifecycle_request_type", lambda *a, **k: "DISPOSITION")
    def call(_db, sql, params):
        called["sql"] = sql
        return {"executed": False, "status": "BLOCKED", "workspace_state_changed": False}
    monkeypatch.setattr(operations_service, "_call", call)
    monkeypatch.setattr(operations_service, "_audit", lambda *a, **k: audits.append(k))

    result = operations_service.execute_lifecycle_request(
        db, workspace_id=2, actor_id=13, request_id=request_id,
        reason_text="Revalidate dependencies before logical decommission execution.",
    )

    assert "ttl_wlc_execute_disposition_request_v2" in called["sql"]
    assert result["executed"] is False
    assert audits[0]["event_type"] == "workspace.lifecycle.decommission_revalidation_blocked"
    assert db.commits == 1


def test_sql_reuses_existing_wlc_tables_and_retains_single_approval_constraint():
    sql = SQL_PATH.read_text(encoding="utf-8")
    upper = sql.upper()
    assert "CREATE TABLE" not in upper
    assert "UQ_TTL_WLC_ONE_APPROVAL_PER_REQUEST" in upper
    assert "DROP CONSTRAINT" not in upper
    assert "DEPENDENCY_ASSESSMENT_ID" in upper
    assert "DEPENDENCY_SNAPSHOT_SHA256" in upper
    assert "APPROVED_STATE_VERSION" in upper
    assert "TTL_WLC_COLLECT_DISPOSITION_EVIDENCE_V2" in upper
    assert "TTL_WLC_ASSESS_DISPOSITION_REQUEST_V2" in upper
    assert "TTL_WLC_APPROVE_DISPOSITION_REQUEST_V2" in upper
    assert "TTL_WLC_EXECUTE_DISPOSITION_REQUEST_V2" in upper


def test_sql_fail_closes_on_known_source_coverage_gaps_and_incomplete_dependencies():
    sql = SQL_PATH.read_text(encoding="utf-8")
    for marker in (
        "SECURITY_CONTAINMENT_SOURCE_COVERAGE_UNAVAILABLE",
        "FORENSIC_EVIDENCE_SOURCE_COVERAGE_UNAVAILABLE",
        "LEGAL_HOLD_MANAGEMENT_COVERAGE_UNAVAILABLE",
        "NON_PROVIDER_RESOURCE_ADAPTER_INVENTORY_INCOMPLETE",
        "APPROVED_RETENTION_AUTHORITY_INCOMPLETE",
        "WORKSPACE_CLASSIFICATION_COVERAGE_INCOMPLETE",
        "ACTIVE_BILLING_ACCOUNT_ASSOCIATION_REQUIRES_EXTERNAL_OWNER_RESOLUTION",
    ):
        assert marker in sql
    assert "pg_catalog.sha256" in sql
    assert "dependency_snapshot_sha256" in sql


def test_sql_preserves_lock_order_and_has_no_dependent_data_mutations():
    sql = SQL_PATH.read_text(encoding="utf-8")
    for function_name in (
        "ttl_wlc_assess_disposition_request_v2",
        "ttl_wlc_approve_disposition_request_v2",
        "ttl_wlc_execute_disposition_request_v2",
    ):
        body = sql.split(f"CREATE FUNCTION public.{function_name}", 1)[1].split("$function$;", 1)[0]
        state_lock = body.index("FROM public.ttl_workspace_lifecycle_states_v2 WHERE workspace_id=p_workspace_id FOR UPDATE")
        request_lock = body.index("FROM public.ttl_workspace_lifecycle_requests_v2")
        assert state_lock < request_lock

    upper = sql.upper()
    assert "DELETE FROM PUBLIC.WORKSPACES" not in upper
    assert "DELETE FROM PUBLIC.WORKSPACE_MEMBERSHIPS" not in upper
    assert "UPDATE PUBLIC.WORKSPACE_MEMBERSHIPS" not in upper
    assert "UPDATE PUBLIC.TTL_BILLING_" not in upper
    assert "DELETE FROM PUBLIC.TTL_BILLING_" not in upper
    assert "UPDATE PUBLIC.TTL_SUBSCRIPTIONS_V2" not in upper
    assert "DELETE FROM PUBLIC.TTL_SUBSCRIPTIONS_V2" not in upper
    assert "UPDATE PUBLIC.TTL_IIS_" not in upper
    assert "DELETE FROM PUBLIC.TTL_IIS_" not in upper
    assert "PHYSICAL_DELETION_PERFORMED',FALSE" in upper
    assert "ARCHIVE_EXECUTION_PERFORMED',FALSE" in upper
