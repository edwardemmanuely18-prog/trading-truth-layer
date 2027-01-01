from __future__ import annotations

import ast
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.services.data_governance_v2 import service as dg_service
from app.services.data_governance_v2.adapter_registry import (
    get_adapter_contract_for_test,
    get_adapter_contract_metadata,
    registered_workspace_record_types,
)


BACKEND_ROOT = Path(__file__).resolve().parents[2]
REPO_ROOT = BACKEND_ROOT.parent
ROUTE_PATH = BACKEND_ROOT / "app/api/routes/workspace_settings_v2.py"
AUTH_PATH = BACKEND_ROOT / "app/api/authorization_v2_deps.py"
RLS_SCOPE_PATH = BACKEND_ROOT / "app/api/workspace_rls_scope.py"

EXPECTED_DG_ROUTES = {
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/overview"):
        ("read_workspace_data_governance_overview", "DATA_GOVERNANCE_READ", "get_data_governance_overview"),
    ("PUT", "/workspaces/{workspace_id}/settings/v2/data-governance/classifications/{record_type_code}"):
        ("put_workspace_data_governance_classification", "DATA_GOVERNANCE_CLASSIFICATION_MANAGE", "update_record_classification"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies"):
        ("post_workspace_data_governance_retention_policy", "DATA_GOVERNANCE_RETENTION_MANAGE", "create_retention_policy"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/versions"):
        ("post_workspace_data_governance_retention_policy_version", "DATA_GOVERNANCE_RETENTION_MANAGE", "create_retention_policy_version"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/versions/{policy_version_id}/submit"):
        ("post_workspace_data_governance_retention_submission", "DATA_GOVERNANCE_RETENTION_MANAGE", "submit_retention_policy_version"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/retention-submissions/{submission_id}/decision"):
        ("post_workspace_data_governance_retention_decision", "DATA_GOVERNANCE_RETENTION_MANAGE", "decide_retention_policy_submission"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/retention-policies/{policy_id}/activate"):
        ("post_workspace_data_governance_retention_activation", "DATA_GOVERNANCE_RETENTION_MANAGE", "activate_retention_policy_version"),
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/source-acquisition/{record_type_code}"):
        ("read_workspace_data_governance_source_records", "DATA_GOVERNANCE_READ", "get_workspace_source_record_page"),
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/source-acquisition/{record_type_code}/relations/{source_relation}"):
        ("read_workspace_data_governance_support_records", "DATA_GOVERNANCE_READ", "get_workspace_source_support_record_page"),
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluations"):
        ("read_workspace_data_governance_retention_evaluations", "DATA_GOVERNANCE_READ", "get_workspace_retention_evaluation_page"),
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluation-history"):
        ("read_workspace_data_governance_retention_evaluation_history", "DATA_GOVERNANCE_READ", "get_workspace_retention_evaluation_history_page"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/retention-evaluations/{record_type_code}/evaluate"):
        ("post_workspace_data_governance_retention_evaluation", "DATA_GOVERNANCE_RETENTION_MANAGE", "evaluate_workspace_retention_records"),
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds"):
        ("read_workspace_legal_holds", "DATA_GOVERNANCE_READ", "list_legal_holds"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds"):
        ("post_workspace_legal_hold", "DATA_GOVERNANCE_RETENTION_MANAGE", "create_legal_hold"),
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}"):
        ("read_workspace_legal_hold", "DATA_GOVERNANCE_READ", "get_legal_hold"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/submit"):
        ("submit_workspace_legal_hold", "DATA_GOVERNANCE_RETENTION_MANAGE", "_legal_hold_transition"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/approve"):
        ("approve_workspace_legal_hold", "DATA_GOVERNANCE_RETENTION_MANAGE", "_legal_hold_transition"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/activate"):
        ("activate_workspace_legal_hold", "DATA_GOVERNANCE_RETENTION_MANAGE", "_legal_hold_transition"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/request-release"):
        ("request_workspace_legal_hold_release", "DATA_GOVERNANCE_RETENTION_MANAGE", "_legal_hold_transition"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/release"):
        ("release_workspace_legal_hold", "DATA_GOVERNANCE_RETENTION_MANAGE", "_legal_hold_transition"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/legal-holds/{hold_id}/acknowledgements"):
        ("acknowledge_workspace_legal_hold", "DATA_GOVERNANCE_RETENTION_MANAGE", "acknowledge_legal_hold"),
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/archives"):
        ("read_workspace_record_archives", "DATA_GOVERNANCE_READ", "list_record_archives"),
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/archives/{archive_id}"):
        ("read_workspace_record_archive", "DATA_GOVERNANCE_READ", "get_record_archive"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/archives"):
        ("post_workspace_record_archive", "DATA_GOVERNANCE_RETENTION_MANAGE", "create_record_archive"),
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/eligibility/{archive_id}"):
        ("read_workspace_disposition_eligibility", "DATA_GOVERNANCE_READ", "assess_disposition_eligibility"),
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/dispositions"):
        ("read_workspace_dispositions", "DATA_GOVERNANCE_READ", "list_dispositions"),
    ("GET", "/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}"):
        ("read_workspace_disposition", "DATA_GOVERNANCE_READ", "get_disposition"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/dispositions"):
        ("post_workspace_disposition_request", "DATA_GOVERNANCE_DISPOSITION_REQUEST", "create_disposition_request"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}/decision"):
        ("post_workspace_disposition_decision", "DATA_GOVERNANCE_DISPOSITION_DECIDE", "decide_disposition_request"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}/cancel"):
        ("post_workspace_disposition_cancel", "DATA_GOVERNANCE_DISPOSITION_REQUEST", "cancel_disposition_request"),
    ("POST", "/workspaces/{workspace_id}/settings/v2/data-governance/dispositions/{disposition_id}/execute"):
        ("post_workspace_disposition_execute", "DATA_GOVERNANCE_DISPOSITION_EXECUTE", "execute_disposition"),
}

EXPECTED_RECORD_TYPES = {
    "WORKSPACE_IDENTITY", "WORKSPACE_MEMBERSHIP", "INSTITUTIONAL_PROFILE",
    "WORKSPACE_PREFERENCES", "PROVIDER_CONNECTION", "BROKER_CONNECTION",
    "TRADING_RECORD", "REGISTERED_EVIDENCE", "CLAIM_RECORD", "CLAIM_SNAPSHOT",
    "INVESTIGATION_CASE", "INVESTIGATION_PRESERVATION", "WORKSPACE_AUDIT_EVENT",
    "NOTIFICATION_EVENT", "MARKET_ENVIRONMENT_RECORD", "PROVIDER_REPORT",
    "PUBLIC_TRUST_RECORD",
}


@dataclass
class Row:
    values: dict

    @property
    def _mapping(self):
        return self.values

    def __getitem__(self, index):
        return tuple(self.values.values())[index]


class Result:
    def __init__(self, row=None):
        self.row = row

    def first(self):
        return self.row

    def mappings(self):
        return self


class RecordingSession:
    def __init__(self, results):
        self.results = list(results)
        self.calls = []
        self.committed = False
        self.rolled_back = False

    def execute(self, statement, params=None):
        sql = str(statement)
        if "pg_advisory_xact_lock" in sql:
            return Result(None)
        self.calls.append((sql, dict(params or {})))
        if not self.results:
            raise AssertionError("Unexpected additional SQL statement.")
        return self.results.pop(0)

    def commit(self):
        self.committed = True

    def rollback(self):
        self.rolled_back = True


def _parse(path: Path) -> ast.Module:
    assert path.is_file(), f"Required source file is missing: {path}"
    return ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))


def _route_inventory(module: ast.Module):
    inventory = {}
    for node in module.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for decorator in node.decorator_list:
            if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
                continue
            if not isinstance(decorator.func.value, ast.Name) or decorator.func.value.id != "router":
                continue
            if not decorator.args or not isinstance(decorator.args[0], ast.Constant):
                continue
            method = decorator.func.attr.upper()
            path = decorator.args[0].value
            if "/settings/v2/data-governance/" in path:
                inventory[(method, path)] = node
    return inventory


def _calls(node: ast.AST, name: str):
    return [x for x in ast.walk(node) if isinstance(x, ast.Call) and (
        (isinstance(x.func, ast.Name) and x.func.id == name)
        or (isinstance(x.func, ast.Attribute) and x.func.attr == name)
    )]


def _keyword_value(call: ast.Call, key: str):
    for item in call.keywords:
        if item.arg == key:
            return item.value
    return None


def _names_in(node: ast.AST) -> set[str]:
    return {x.id for x in ast.walk(node) if isinstance(x, ast.Name)}


def _source_segment(path: Path, node: ast.AST) -> str:
    source = path.read_text(encoding="utf-8-sig")
    return ast.get_source_segment(source, node) or ""


def test_dg_routes_are_exactly_the_approved_workspace_settings_endpoints():
    inventory = _route_inventory(_parse(ROUTE_PATH))
    assert set(inventory) == set(EXPECTED_DG_ROUTES)
    assert len(inventory) == 31


def test_every_dg_route_uses_its_required_capability_and_optional_mapped_entitlement():
    inventory = _route_inventory(_parse(ROUTE_PATH))
    for route_key, (function_name, capability, _service_name) in EXPECTED_DG_ROUTES.items():
        node = inventory[route_key]
        assert node.name == function_name
        dependencies = _calls(node, "Depends")
        guarded = [call for call in dependencies if call.args and isinstance(call.args[0], ast.Call)
                   and isinstance(call.args[0].func, ast.Name)
                   and call.args[0].func.id == "require_v2_capability_and_optional_mapped_entitlement"]
        assert len(guarded) == 1, function_name
        guard = guarded[0].args[0]
        assert ast.unparse(guard.args[0]) == capability
        assert ast.literal_eval(guard.args[1]) == "feature.administration.page.settings.access"
        assert ast.literal_eval(guard.args[2]) == "subdomain"
        assert ast.literal_eval(guard.args[3]) == "administration:settings"
        assert any(isinstance(x, ast.Call) and isinstance(x.func, ast.Name) and x.func.id == "Depends"
                   and x.args and isinstance(x.args[0], ast.Name) and x.args[0].id == "get_db"
                   for x in dependencies)


def test_dg_route_handlers_pass_path_workspace_and_authorized_actor_to_services():
    inventory = _route_inventory(_parse(ROUTE_PATH))
    for route_key, (function_name, _capability, service_name) in EXPECTED_DG_ROUTES.items():
        node = inventory[route_key]
        arg_names = {x.arg for x in node.args.args}
        assert "workspace_id" in arg_names, function_name
        service_calls = _calls(node, service_name)
        assert len(service_calls) == 1, function_name
        call = service_calls[0]
        workspace_kw = _keyword_value(call, "workspace_id")
        if service_name == "_legal_hold_transition":
            assert call.args and isinstance(call.args[0], ast.Name) and call.args[0].id == "workspace_id"
        else:
            assert isinstance(workspace_kw, ast.Name) and workspace_kw.id == "workspace_id"
        if service_name not in {"get_data_governance_overview", "get_workspace_source_record_page", "get_workspace_source_support_record_page", "get_workspace_retention_evaluation_page", "get_workspace_retention_evaluation_history_page", "list_legal_holds", "get_legal_hold", "list_record_archives", "get_record_archive", "_legal_hold_transition", "assess_disposition_eligibility", "list_dispositions", "get_disposition"}:
            actor_kw = _keyword_value(call, "actor_user_id")
            assert isinstance(actor_kw, ast.Attribute) and actor_kw.attr == "user_id"
            assert isinstance(actor_kw.value, ast.Name) and actor_kw.value.id == "access"
        assert "V2WorkspaceAuthorization" in ast.unparse(node.args)




def test_dg08_transition_helper_binds_workspace_and_authorized_actor():
    module = _parse(ROUTE_PATH)
    helper = next(x for x in module.body if isinstance(x, ast.FunctionDef)
                  and x.name == "_legal_hold_transition")
    calls = _calls(helper, "transition_legal_hold")
    assert len(calls) == 1
    call = calls[0]
    workspace_kw = _keyword_value(call, "workspace_id")
    actor_kw = _keyword_value(call, "actor_user_id")
    assert isinstance(workspace_kw, ast.Name) and workspace_kw.id == "workspace_id"
    assert isinstance(actor_kw, ast.Attribute) and actor_kw.attr == "user_id"
    assert isinstance(actor_kw.value, ast.Name) and actor_kw.value.id == "access"

def test_canonical_v2_authorization_requires_verified_active_membership_before_rls_and_capabilities():
    module = _parse(AUTH_PATH)
    resolver = next(x for x in module.body if isinstance(x, ast.FunctionDef)
                    and x.name == "_resolve_v2_workspace_authorization")
    body = list(resolver.body)
    call_line = {}
    for name in ("ensure_membership_active", "set_rls_workspace_context", "resolve_member_access"):
        matches = _calls(resolver, name)
        assert len(matches) == 1, name
        call_line[name] = matches[0].lineno
    assert call_line["ensure_membership_active"] < call_line["set_rls_workspace_context"] < call_line["resolve_member_access"]
    source = _source_segment(AUTH_PATH, resolver)
    assert "email_verified" in source
    assert "ttl_auth_type" in source and "ttl_session_mfa_verified" in source
    assert "WorkspaceMembership.workspace_id == workspace_id" in source
    assert "WorkspaceMembership.user_id == current_user.id" in source
    assert "if membership is None" in source and "status_code=403" in source
    assert "ensure_membership_active(membership)" in source
    assert "set_rls_workspace_context(db, current_user.id, workspace_id)" in source
    access_calls = _calls(resolver, "resolve_member_access")
    assert len(access_calls) == 1
    assert len(access_calls[0].args) >= 3
    assert all(
        isinstance(arg, ast.Name) and arg.id == expected
        for arg, expected in zip(
            access_calls[0].args[:3],
            ("db", "membership", "workspace_id"),
        )
    )
    assert "membership.role" not in source


def test_optional_mapped_entitlement_never_replaces_the_mandatory_actor_capability_check():
    module = _parse(AUTH_PATH)
    helper = next(x for x in module.body if isinstance(x, ast.FunctionDef)
                  and x.name == "require_v2_capability_and_optional_mapped_entitlement")
    inner = next(x for x in ast.walk(helper) if isinstance(x, ast.FunctionDef) and x.name == "dependency")
    calls = _calls(inner, "actor_dependency")
    ent_calls = _calls(inner, "_require_mapped_feature_entitlement")
    assert len(calls) == 1 and len(ent_calls) == 1
    assert calls[0].lineno < ent_calls[0].lineno
    source = _source_segment(AUTH_PATH, helper)
    assert "TTL_ENTITLEMENTS_V2_ENABLED" in source
    assert "if not bool(getattr(settings, \"TTL_ENTITLEMENTS_V2_ENABLED\", False))" in source
    assert "workspace_id=access.workspace_id" in source
    assert "return access" in source
    assert "TTL_ENTITLEMENTS_V2_ENABLED" in source


def test_workspace_rls_scope_propagates_only_verified_user_workspace_pair():
    source = RLS_SCOPE_PATH.read_text(encoding="utf-8-sig")
    assert "verified_workspace_rls_scope(db, workspace_id=workspace_id)" in source
    assert "WORKSPACE_RLS_ROUTE_REQUIRES_REQUEST_SESSION_AND_WORKSPACE_ID" in source
    assert "bound.arguments.get(\"db\")" in source
    assert "bound.arguments.get(\"workspace_id\")" in source


def test_adapter_registry_is_static_fail_closed_and_never_executes_source_queries():
    module = _parse(BACKEND_ROOT / "app/services/data_governance_v2/adapter_registry.py")
    assert not any(isinstance(node, (ast.Import, ast.ImportFrom)) and "sqlalchemy" in ast.unparse(node).lower()
                   for node in ast.walk(module))
    assert not _calls(module, "execute")
    assert not _calls(module, "connect")
    assert set(registered_workspace_record_types()) == EXPECTED_RECORD_TYPES
    for code in sorted(EXPECTED_RECORD_TYPES):
        contract = get_adapter_contract_for_test(code)
        assert contract is not None
        result = get_adapter_contract_metadata(
            record_type_code=code,
            source_adapter_key=contract.source_adapter_key,
            source_entity_kind=contract.source_entity_kind,
            scope_kind="WORKSPACE",
            adapter_contract_version=contract.contract_version,
        )
        assert result["binding_status"] == "MATCH", code
        assert result["activation_enabled"] is False, code
        if result["mapping_status"] == "DEFERRED":
            assert result["source_relations"] == [], code
        for relation in result["source_relations"]:
            assert relation["scope_rule"].strip()
            assert "authorized_workspace_id" in relation["scope_rule"]


def test_classification_write_binds_all_workspace_rows_and_audit_to_the_same_workspace(monkeypatch):
    policy = Mock()
    monkeypatch.setattr(dg_service, "log_audit_event", policy)
    db = RecordingSession([
        Result(None),
        Result({"record_type_code": "CLAIM_RECORD", "scope_kind": "WORKSPACE", "is_currently_effective": True}),
        Result(Row({
            "record_type_code": "CLAIM_RECORD", "classification_level": "CONFIDENTIAL",
            "sensitivity_level": "CONFIDENTIAL", "rationale": "approved rationale",
            "legal_basis_reference": None, "assignment_version": 1,
            "created_by_user_id": 21, "updated_by_user_id": 21,
        })),
    ])

    result = dg_service.update_record_classification(
        db, workspace_id=812, actor_user_id=21, record_type_code="claim_record",
        expected_version=0, classification_level="CONFIDENTIAL",
        sensitivity_level="CONFIDENTIAL", rationale="approved rationale",
        legal_basis_reference=None, change_reason="DG01-D route isolation acceptance",
    )

    assert result["workspace_id"] == 812
    assert db.calls[0][1]["workspace_id"] == 812
    assert "WHERE workspace_id = :workspace_id" in db.calls[0][0]
    assert db.calls[2][1]["workspace_id"] == 812
    assert "workspace_id, record_type_code" in db.calls[2][0]
    assert policy.call_args.kwargs["workspace_id"] == "812"
    assert db.committed is True and db.rolled_back is False


def test_retention_policy_create_binds_header_version_and_audit_to_the_same_workspace(monkeypatch):
    policy = Mock()
    monkeypatch.setattr(dg_service, "log_audit_event", policy)
    policy_id = "00000000-0000-4000-8000-000000000812"
    db = RecordingSession([
        Result({"record_type_code": "CLAIM_RECORD", "scope_kind": "WORKSPACE", "is_currently_effective": True}),
        Result(Row({"policy_id": policy_id, "policy_key": "claims-retention", "record_type_code": "CLAIM_RECORD"})),
        Result(Row({"policy_version_id": "v1", "policy_id": policy_id, "version_number": 1, "status": "DRAFT"})),
    ])
    payload = {
        "record_type_code": "CLAIM_RECORD", "policy_key": "claims-retention",
        "policy_name": "Claims retention draft", "policy_description": None,
        "retention_mode": "FIXED_PERIOD", "retention_period_days": 365,
        "retention_start_event": "RECORD_CREATED", "basis_type": "POLICY",
        "basis_reference": "DG-POLICY-1", "basis_description": None,
        "effective_from": None, "change_reason": "Acceptance",
    }

    result = dg_service.create_retention_policy(db, workspace_id=812, actor_user_id=21, payload=payload)

    assert result["workspace_id"] == 812
    assert db.calls[1][1]["workspace_id"] == 812
    assert db.calls[2][1]["workspace_id"] == 812
    assert all("workspace_id" in params for _sql, params in db.calls[1:])
    assert policy.call_args.kwargs["workspace_id"] == "812"
    assert db.committed is True and db.rolled_back is False


def test_retention_successor_lookup_and_insert_are_bound_to_requested_workspace(monkeypatch):
    policy = Mock()
    monkeypatch.setattr(dg_service, "log_audit_event", policy)
    policy_id = "00000000-0000-4000-8000-000000000812"
    db = RecordingSession([
        Result(Row({"policy_id": policy_id, "policy_key": "claims-retention", "record_type_code": "CLAIM_RECORD"})),
        Result({"record_type_code": "CLAIM_RECORD", "scope_kind": "WORKSPACE", "is_currently_effective": True}),
        Result(Row({"latest_version": 1})),
        Result({"submission_id": None, "decision_code": None,
                "active_policy_version_id": None, "latest_policy_version_id": "v1"}),
        Result(Row({"policy_version_id": "v2", "policy_id": policy_id, "version_number": 2, "status": "DRAFT"})),
    ])
    payload = {
        "policy_name": "Claims retention draft v2", "policy_description": None,
        "retention_mode": "FIXED_PERIOD", "retention_period_days": 730,
        "retention_start_event": "RECORD_CREATED", "basis_type": "POLICY",
        "basis_reference": "DG-POLICY-1", "basis_description": None,
        "effective_from": None, "change_reason": "Successor acceptance",
    }

    result = dg_service.create_retention_policy_version(
        db, workspace_id=812, actor_user_id=21, policy_id=policy_id,
        expected_latest_version=1, payload=payload,
    )

    assert result["workspace_id"] == 812
    for index in (0, 2, 3):
        assert db.calls[index][1]["workspace_id"] == 812
    assert "WHERE workspace_id = :workspace_id AND policy_id = :policy_id" in db.calls[0][0]
    assert "WHERE workspace_id = :workspace_id AND policy_id = :policy_id" in db.calls[2][0]
    assert policy.call_args.kwargs["workspace_id"] == "812"
    assert db.committed is True and db.rolled_back is False

