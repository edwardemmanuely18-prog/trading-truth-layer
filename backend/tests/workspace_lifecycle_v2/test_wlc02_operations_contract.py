from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.schemas.workspace_lifecycle_v2 import (
    WorkspaceLifecycleDecisionRequest,
    WorkspaceLifecycleRequestCreate,
)
from app.services.workspace_lifecycle_v2.access_gate import assert_workspace_operational
from app.services.workspace_lifecycle_v2.operations_service import create_lifecycle_request

BACKEND_ROOT = Path(__file__).resolve().parents[2]
SQL_ROOT = BACKEND_ROOT / "sql" / "workspace_lifecycle_v2" / "batch_2"
INVENTORY_PATH = BACKEND_ROOT / "app" / "services" / "authorization_v2" / "route_policy_inventory.json"


class _MappedResult:
    def __init__(self, row):
        self.row = row
    def first(self):
        return self.row


class _Result:
    def __init__(self, scalar=None, row=None):
        self._scalar = scalar
        self._row = row
    def scalar(self):
        return self._scalar
    def mappings(self):
        return _MappedResult(self._row)


class _GateDB:
    def __init__(self, exists, row=None):
        self.results = [_Result(scalar=exists), _Result(row=row)]
        self.calls = 0
    def execute(self, statement, params=None):
        result = self.results[self.calls]
        self.calls += 1
        return result


def test_workspace_access_gate_allows_active_and_uses_mapped_row():
    db = _GateDB(True, {"operational_state": "ACTIVE", "state_version": 3})
    assert assert_workspace_operational(db, 12) == "ACTIVE"
    assert db.calls == 2


def test_workspace_access_gate_preserves_legacy_behavior_before_lifecycle_schema():
    db = _GateDB(False)
    assert assert_workspace_operational(db, 12) == "LEGACY_UNINITIALIZED_SCHEMA"
    assert db.calls == 1


@pytest.mark.parametrize("state", ["SUSPENDED", "QUARANTINED"])
def test_workspace_access_gate_blocks_non_operational_states(state):
    db = _GateDB(True, {"operational_state": state, "state_version": 4})
    with pytest.raises(HTTPException) as exc:
        assert_workspace_operational(db, 12)
    assert exc.value.status_code == 423
    assert exc.value.detail["operational_state"] == state


def test_workspace_access_gate_fails_closed_for_missing_state_after_schema_install():
    db = _GateDB(True, None)
    with pytest.raises(HTTPException) as exc:
        assert_workspace_operational(db, 12)
    assert exc.value.status_code == 503


def test_workspace_access_gate_returns_gone_for_decommissioned_workspace():
    db = _GateDB(True, {"operational_state": "DECOMMISSIONED", "state_version": 9})
    with pytest.raises(HTTPException) as exc:
        assert_workspace_operational(db, 12)
    assert exc.value.status_code == 410


def test_request_schema_requires_explicit_idempotency_and_reason():
    payload = WorkspaceLifecycleRequestCreate(
        request_type="SUSPEND", expected_state_version=1,
        reason_code="ADMIN_REVIEW", reason_text="Administrative suspension request for review.",
        idempotency_key=uuid4(),
    )
    assert payload.request_type == "SUSPEND"
    with pytest.raises(Exception):
        WorkspaceLifecycleRequestCreate(
            request_type="SUSPEND", expected_state_version=1,
            reason_code="A", reason_text="short", idempotency_key=uuid4(),
        )


def test_decision_schema_allows_only_recorded_approval_decisions():
    payload = WorkspaceLifecycleDecisionRequest(decision="APPROVED", reason_text="Independent approval based on completed assessment.")
    assert payload.decision == "APPROVED"
    with pytest.raises(Exception):
        WorkspaceLifecycleDecisionRequest(decision="PENDING", reason_text="Independent approval based on completed assessment.")


def test_create_request_uses_security_definer_function_and_audits_once(monkeypatch):
    import app.services.workspace_lifecycle_v2.operations_service as service

    class Result:
        def scalar_one(self):
            return {"request_id": "11111111-1111-4111-8111-111111111111", "status": "REQUESTED", "idempotent_replay": False}
    class DB:
        def __init__(self): self.calls=[]; self.commits=0
        def execute(self, statement, params): self.calls.append((str(statement),params)); return Result()
        def commit(self): self.commits += 1

    audit=[]
    monkeypatch.setattr(service, "log_audit_event", lambda db, **kwargs: audit.append(kwargs))
    db=DB()
    payload=SimpleNamespace(request_type="SUSPEND",expected_state_version=1,reason_code="ADMIN_REVIEW",
        reason_text="Administrative suspension request for review.",idempotency_key=uuid4(),security_alert_id=None)
    result=create_lifecycle_request(db,workspace_id=7,actor_id=23,payload=payload)
    assert result["status"] == "REQUESTED"
    assert "ttl_wlc_create_request_v2" in db.calls[0][0]
    assert audit[0]["provenance_scope"] == "WORKSPACE"
    assert audit[0]["actor_id"] == "23"
    assert db.commits == 1


def test_idempotent_request_replay_does_not_duplicate_audit_or_commit(monkeypatch):
    import app.services.workspace_lifecycle_v2.operations_service as service
    class Result:
        def scalar_one(self):
            return {"request_id": "11111111-1111-4111-8111-111111111111", "status": "REQUESTED", "idempotent_replay": True}
    class DB:
        commits=0
        def execute(self, statement, params): return Result()
        def commit(self): self.commits += 1
    def audit(*args, **kwargs): raise AssertionError("idempotent replay must not duplicate audit")
    monkeypatch.setattr(service,"log_audit_event",audit)
    db=DB()
    payload=SimpleNamespace(request_type="SUSPEND",expected_state_version=1,reason_code="ADMIN_REVIEW",
        reason_text="Administrative suspension request for review.",idempotency_key=uuid4(),security_alert_id=None)
    result=create_lifecycle_request(db,workspace_id=7,actor_id=23,payload=payload)
    assert result["idempotent_replay"] is True
    assert db.commits == 0


def test_wlc02_sql_uses_security_definer_functions_and_no_direct_runtime_dml():
    apply_sql=(SQL_ROOT/"01_WLC02_APPLY.sql").read_text(encoding="utf-8")
    assert apply_sql.count("CREATE TABLE public.ttl_workspace_lifecycle_") == 3
    assert apply_sql.count("ENABLE ROW LEVEL SECURITY") == 3
    assert apply_sql.count("SECURITY DEFINER") >= 4
    assert "GRANT SELECT ON TABLE public.ttl_workspace_lifecycle_requests_v2 TO ttl_app_runtime" in apply_sql
    assert "GRANT INSERT ON TABLE public.ttl_workspace_lifecycle_requests_v2" not in apply_sql
    assert "GRANT UPDATE ON TABLE public.ttl_workspace_lifecycle_requests_v2" not in apply_sql
    assert "GRANT DELETE" not in apply_sql
    assert "ON DELETE RESTRICT" in apply_sql
    assert "DISPOSITION" in apply_sql and "REVIEW_REQUIRED" in apply_sql
    assert "ttl_workspace_lifecycle_states_v2" in apply_sql
    assert "UPDATE public.ttl_workspace_lifecycle_states_v2" in apply_sql
    assert "DELETE FROM public.workspaces" not in apply_sql
    assert "REVOKE ALL ON FUNCTION public.ttl_wlc_create_request_v2" in apply_sql
    assert "GRANT EXECUTE ON FUNCTION public.ttl_wlc_create_request_v2" in apply_sql


def test_wlc02_postcheck_is_read_only_and_reports_runtime_function_grants():
    post=(SQL_ROOT/"02_WLC02_POSTCHECK_READ_ONLY.sql").read_text(encoding="utf-8").strip().upper()
    first_statement = next(line.strip() for line in post.splitlines() if line.strip() and not line.lstrip().startswith("--"))
    assert first_statement.startswith("SELECT JSONB_PRETTY")
    assert "HAS_FUNCTION_PRIVILEGE" in post
    assert "HAS_TABLE_PRIVILEGE" in post
    assert "FOREIGN_KEYS" in post
    assert "SECURITY_DEFINER" in post


def test_wlc02_route_inventory_has_seven_scoped_controlled_operations():
    from collections import Counter

    data = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    routes = data["routes"]
    rows = [route for route in routes if "/lifecycle/requests" in route["path"]]

    # Keep the WLC contract precise without freezing the repository-wide route
    # total. Other independently governed domains can add routes over time.
    expected_wlc_routes = {
        ("GET", "/api/workspaces/{workspace_id}/lifecycle/requests"),
        ("GET", "/api/workspaces/{workspace_id}/lifecycle/requests/{request_id}"),
        ("POST", "/api/workspaces/{workspace_id}/lifecycle/requests"),
        ("POST", "/api/workspaces/{workspace_id}/lifecycle/requests/{request_id}/assess"),
        ("POST", "/api/workspaces/{workspace_id}/lifecycle/requests/{request_id}/approve"),
        ("POST", "/api/workspaces/{workspace_id}/lifecycle/requests/{request_id}/reject"),
        ("POST", "/api/workspaces/{workspace_id}/lifecycle/requests/{request_id}/execute"),
    }
    observed_wlc_routes = {
        (str(route["method"]).upper(), route["path"])
        for route in rows
    }
    assert len(rows) == 7
    assert observed_wlc_routes == expected_wlc_routes
    assert all("{workspace_id}" in route["path"] for route in rows)
    assert all(route["scope_kind"] == "workspace" for route in rows)

    # Validate inventory totals from the actual route rows. Duplicate method/path
    # pairs are allowed only when they are explicitly listed in the canonical
    # legacy_duplicate_exemptions register.
    method_path_counts = Counter(
        (str(route["method"]).upper(), route["path"])
        for route in routes
    )
    observed_duplicate_pairs = {
        pair for pair, count in method_path_counts.items() if count > 1
    }
    declared_legacy_duplicate_pairs = {
        (str(item["method"]).upper(), item["path"])
        for item in data.get("legacy_duplicate_exemptions", [])
    }

    assert data["route_registration_count"] == len(routes)
    assert data["unique_method_path_count"] == len(method_path_counts)
    assert observed_duplicate_pairs == declared_legacy_duplicate_pairs


def test_batch2_never_revokes_global_user_sessions_or_changes_membership():
    root=BACKEND_ROOT
    source=(root/"app/services/workspace_lifecycle_v2/operations_service.py").read_text(encoding="utf-8")
    sql=(SQL_ROOT/"01_WLC02_APPLY.sql").read_text(encoding="utf-8")
    assert "revoke_all_user_sessions" not in source
    assert "UPDATE public.workspace_memberships" not in sql
    assert "DELETE FROM public.workspace_memberships" not in sql
    assert "DELETE FROM public.workspaces" not in sql
    assert "uq_ttl_wlc_one_disposition_review_per_workspace" in sql
    assert "SUPERSEDED_BY_EMERGENCY_QUARANTINE" in sql


def test_lifecycle_state_gate_is_wired_into_legacy_and_v2_workspace_boundaries():
    deps = (BACKEND_ROOT / "app" / "api" / "deps.py").read_text(encoding="utf-8")
    v2 = (BACKEND_ROOT / "app" / "api" / "authorization_v2_deps.py").read_text(encoding="utf-8")
    route_policy = (BACKEND_ROOT / "app" / "api" / "route_policy_dependencies.py").read_text(encoding="utf-8")
    assert "assert_workspace_operational(db, workspace_id)" in deps
    assert "assert_workspace_operational(db, workspace_id)" in v2
    assert "get_v2_workspace_lifecycle_authorization" in route_policy
    assert "allow_inactive_workspace" in route_policy


def test_suspension_does_not_revoke_global_user_sessions_or_mutate_memberships():
    operations = (BACKEND_ROOT / "app" / "services" / "workspace_lifecycle_v2" / "operations_service.py").read_text(encoding="utf-8")
    apply_sql = (SQL_ROOT / "01_WLC02_APPLY.sql").read_text(encoding="utf-8")
    assert "revoke_all_user_sessions" not in operations
    assert "UPDATE public.workspace_memberships" not in apply_sql
    assert "DELETE FROM public.workspace_memberships" not in apply_sql
    assert "DELETE FROM public.workspaces" not in apply_sql
    assert "requester cannot approve or reject own request" in apply_sql
    assert "executor must differ from approver" in apply_sql


def test_quarantine_release_restores_pre_quarantine_state_instead_of_forcing_active():
    apply_sql = (SQL_ROOT / "01_WLC02_APPLY.sql").read_text(encoding="utf-8")
    assert "SELECT e.from_state INTO v_quarantine_prior_state" in apply_sql
    assert "v_quarantine_prior_state IS NULL OR v_quarantine_prior_state NOT IN ('ACTIVE','SUSPENDED')" in apply_sql
    assert "v_to_state:=v_quarantine_prior_state" in apply_sql
    assert "previously suspended workspace must not become ACTIVE" in apply_sql
    assert "restore_to_prior_state" in apply_sql

def test_wlc02_mutating_functions_use_workspace_state_then_request_lock_order():
    apply_sql = (SQL_ROOT / "01_WLC02_APPLY.sql").read_text(encoding="utf-8")

    def function_body(name: str) -> str:
        marker = f"CREATE OR REPLACE FUNCTION public.{name}"
        start = apply_sql.index(marker)
        end = apply_sql.index("$function$;", start)
        return apply_sql[start:end]

    for name in ("ttl_wlc_assess_request_v2", "ttl_wlc_execute_request_v2"):
        body = function_body(name)
        state_lock = body.index("SELECT * INTO v_state FROM public.ttl_workspace_lifecycle_states_v2 WHERE workspace_id=p_workspace_id FOR UPDATE")
        request_lock = body.index("SELECT * INTO v_request FROM public.ttl_workspace_lifecycle_requests_v2 WHERE workspace_id=p_workspace_id AND request_id=p_request_id FOR UPDATE")
        assert state_lock < request_lock, f"{name} must lock lifecycle state before request"

    create_body = function_body("ttl_wlc_create_request_v2")
    state_lock = create_body.index("SELECT * INTO v_state FROM public.ttl_workspace_lifecycle_states_v2 WHERE workspace_id=p_workspace_id FOR UPDATE")
    supersede_update = create_body.index("UPDATE public.ttl_workspace_lifecycle_requests_v2 SET status='BLOCKED'")
    assert state_lock < supersede_update, "quarantine must lock lifecycle state before superseding requests"

def test_quarantine_release_must_reference_the_alert_bound_to_the_active_quarantine():
    apply_sql = (SQL_ROOT / "01_WLC02_APPLY.sql").read_text(encoding="utf-8")
    create_fn = apply_sql.split("CREATE OR REPLACE FUNCTION public.ttl_wlc_create_request_v2", 1)[1].split("$function$;", 1)[0]
    assess_fn = apply_sql.split("CREATE OR REPLACE FUNCTION public.ttl_wlc_assess_request_v2", 1)[1].split("$function$;", 1)[0]
    execute_fn = apply_sql.split("CREATE OR REPLACE FUNCTION public.ttl_wlc_execute_request_v2", 1)[1].split("$function$;", 1)[0]
    for function_sql in (create_fn, assess_fn, execute_fn):
        assert "metadata_json->>'security_alert_id'" in function_sql
        assert "v_active_alert_id IS DISTINCT FROM" in function_sql
    assert "RELEASE_ALERT_DOES_NOT_MATCH_ACTIVE_QUARANTINE" in assess_fn
    assert "quarantine release alert does not match the active quarantine" in create_fn
    assert "quarantine release alert does not match the active quarantine" in execute_fn

