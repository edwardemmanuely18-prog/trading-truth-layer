from __future__ import annotations

import ast
import json
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
INVENTORY_PATH = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
IIS_ROUTE_PATH = BACKEND_ROOT / "app/api/routes/investigation_center_v2.py"


def test_active_inventory_matches_reconciled_snapshot_and_retains_retirement_history():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    routes = payload["routes"]
    retired = payload["retired_routes"]
    assert payload["schema_version"] == 2
    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})
    assert payload["retired_route_count"] == len(retired) == 15
    active_ids = {r["route_id"] for r in routes}
    retired_ids = {r["route_id"] for r in retired}
    assert active_ids.isdisjoint(retired_ids)
    assert all(r["module"] == "app.api.routes.billing" for r in retired)
    assert all(r["retirement_status"] == "removed_from_active_route_graph" for r in retired)


def test_workspace_bootstrap_route_uses_authenticated_user_scope_not_workspace_route_policy():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    route_id = "POST|/api/workspaces|app.api.routes.workspaces.create_workspace"
    row = next(route for route in payload["routes"] if route["route_id"] == route_id)
    assert row["security_class"] == "authenticated_user_bootstrap"
    assert row["coverage_status"] == "authenticated_user_bootstrap_identity_verified"
    assert row["authorization_scope"] == "authenticated_user"
    assert row["dependencies"] == ["get_current_user", "get_db"]
    assert row["policy_id"] is None
    assert row["required_domain"] is None
    assert row["minimum_level"] is None
    assert row["commercial_gate_status"] == "workspace_quota_and_billing_account_lifecycle_pending_acceptance"
    assert "{workspace_id}" not in row["path"]


def test_all_sixteen_discovered_route_records_are_present_with_explicit_classification():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    by_id = {r["route_id"]: r for r in payload["routes"]}
    history = next(event for event in payload["reconciliation_history"] if event.get("change") == "live_route_graph_reconciliation")
    added = set(history["added_active_routes"])
    assert len(added) == 16
    assert added <= set(by_id)
    assert by_id["GET|/auth/registration-requirements|app.api.routes.auth.get_registration_requirements"]["coverage_status"] == "auth_route_contract_review_required"
    assert by_id["POST|/api/billing/v2/webhooks/paddle|app.api.routes.billing_v2.receive_paddle_webhook"]["coverage_status"] == "signature_and_tenant_review_required"
    for route_id, row in by_id.items():
        if row["module"] == "app.api.routes.investigation_center_v2" and row["endpoint"] in {
            "get_case_evidence_context", "list_case_registry_sources", "search_case_registry_evidence"
        }:
            assert row["dependency_aliases"] == ["_IIS_EVIDENCE_READ"]
            assert row["case_access_policy_required"] is True


def test_all_fourteen_iis_operation_alias_bindings_match_existing_inventory_contract():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    tree = ast.parse(IIS_ROUTE_PATH.read_text(encoding="utf-8"), filename=str(IIS_ROUTE_PATH))
    funcs = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    iis_history = next(event for event in payload["reconciliation_history"] if event.get("change") == "live_route_graph_reconciliation")
    original_missing = set(iis_history["iis_dependency_bindings_corrected"])
    assert len(original_missing) == 14
    for route_id in original_missing:
        row = next(r for r in payload["routes"] if r["route_id"] == route_id)
        fn = funcs[row["endpoint"]]
        default_exprs = [*fn.args.defaults, *[x for x in fn.args.kw_defaults if x is not None]]
        rendered = " ".join(ast.unparse(x) for x in default_exprs)
        for alias in row["dependency_aliases"]:
            assert f"Depends({alias})" in rendered
        assert "Depends(_IIS_BASE_ACCESS)" in rendered
        expected_alias_count = 3 if row["endpoint"] == "approve_derived_artifact_registration_request" else 2
        assert len(row["dependency_aliases"]) == expected_alias_count


def test_all_iis_route_aliases_are_defined_with_the_declared_capability_factory():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    source = IIS_ROUTE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(IIS_ROUTE_PATH))
    assignments = {}
    imported_capabilities = set()
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments[target.id] = node.value
        elif isinstance(node, ast.ImportFrom) and node.module == "app.services.authorization_v2.capabilities":
            imported_capabilities.update(alias.name for alias in node.names)

    expected = {
        "_IIS_CONFLICT_DECLARE": ("require_v2_investigation_capability", "INVESTIGATION_CONFLICT_DECLARE"),
        "_IIS_CONFLICT_REVIEW": ("require_v2_investigation_capability", "INVESTIGATION_CONFLICT_REVIEW"),
        "_IIS_EVIDENCE_MANAGE": ("require_v2_capability", "INVESTIGATION_EVIDENCE_MANAGE"),
        "_IIS_EVIDENCE_COORDINATE": ("require_v2_capability", "INVESTIGATION_EVIDENCE_COORDINATE"),
        "_IIS_PRESERVATION_MANAGE": ("require_v2_capability", "INVESTIGATION_PRESERVATION_MANAGE"),
        "_IIS_PRESERVATION_VERIFY": ("require_v2_capability", "INVESTIGATION_PRESERVATION_VERIFY"),
    }
    for alias, (factory, capability_symbol) in expected.items():
        assert capability_symbol in imported_capabilities
        assert alias in assignments
        expression = assignments[alias]
        assert isinstance(expression, ast.Call)
        assert isinstance(expression.func, ast.Name) and expression.func.id == "_iis_route_access"
        assert expression.args and isinstance(expression.args[0], ast.Call)
        actor_factory = expression.args[0]
        assert isinstance(actor_factory.func, ast.Name) and actor_factory.func.id == factory
        assert actor_factory.args and isinstance(actor_factory.args[0], ast.Name)
        assert actor_factory.args[0].id == capability_symbol
    approval_alias = assignments.get("_IIS_DERIVED_EVIDENCE_APPROVE")
    assert isinstance(approval_alias, ast.Call)
    assert isinstance(approval_alias.func, ast.Name) and approval_alias.func.id == "_iis_route_access"
    approval_factory = approval_alias.args[0]
    assert isinstance(approval_factory, ast.Call)
    assert isinstance(approval_factory.func, ast.Name) and approval_factory.func.id == "require_v2_elevated_permission"
    assert [ast.literal_eval(arg) for arg in approval_factory.args] == ["iis", "approve"]
    approval_kwargs = {kw.arg: ast.literal_eval(kw.value) for kw in approval_factory.keywords}
    assert approval_kwargs == {
        "scope_kind": "investigation",
        "resource_kind": "investigation",
        "resource_id_parameter": "investigation_id",
    }
    request_alias = assignments.get("_IIS_DERIVED_EVIDENCE_REQUEST")
    assert isinstance(request_alias, ast.Call) and isinstance(request_alias.func, ast.Name)
    assert request_alias.func.id == "_iis_route_access"
    request_factory = request_alias.args[0]
    assert isinstance(request_factory, ast.Call) and isinstance(request_factory.func, ast.Name)
    assert request_factory.func.id == "require_v2_domain_access"
    assert [ast.literal_eval(arg) for arg in request_factory.args] == ["iis", "read_only"]

    # The shared wrapper applies the parent commercial IIS feature gate to
    # every alias, including aliases with no operation-specific entitlement.
    wrapper = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "_iis_route_access"
    )
    wrapper_source = ast.unparse(wrapper)
    assert "_with_iis_entitlement(actor_dependency, FEATURE_IIS_ACCESS)" in wrapper_source
    assert "normalize_iis_entitlement_keys(operation_entitlements)" in wrapper_source

    iis_history = next(event for event in payload["reconciliation_history"] if event.get("change") == "live_route_graph_reconciliation")
    for route_id in iis_history["iis_dependency_bindings_corrected"]:
        row = next(item for item in payload["routes"] if item["route_id"] == route_id)
        for alias in row["dependency_aliases"]:
            assert alias in assignments, (route_id, alias)




def test_derived_artifact_approval_access_routes_are_case_scoped_and_inventoried():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    rows = [row for row in payload["routes"] if row.get("endpoint") in {
        "get_derived_artifact_approval_access_context",
        "request_derived_artifact_approval_access",
    }]
    assert len(rows) == 2
    assert {row["method"] for row in rows} == {"GET", "POST"}
    assert all(row["dependency_aliases"] == ["_IIS_DERIVED_EVIDENCE_REQUEST", "_IIS_DERIVED_EVIDENCE_RESOURCE_BASE"] for row in rows)
    assert all(row["case_access_policy_required"] is True for row in rows)
    approval = next(row for row in payload["routes"] if row.get("endpoint") == "approve_derived_artifact_registration_request")
    assert approval["dependency_aliases"] == ["_IIS_BASE_ACCESS", "_IIS_DERIVED_EVIDENCE_RESOURCE_BASE", "_IIS_DERIVED_EVIDENCE_APPROVE"]
    assert "_IIS_APPROVE_ACTION" not in approval["dependencies"]
    assert approval["dependency_scope"] == "mixed"
    assert approval["minimum_level"] == "read_only"


def test_workspace_settings_routes_have_commercial_gates_except_active_member_time_context():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    by_id = {row["route_id"]: row for row in payload["routes"]}
    expected = {
        "GET|/api/workspaces/{workspace_id}/settings/v2/overview|app.api.routes.workspace_settings_v2.read_workspace_settings_overview": (
            "read_only", "require_v2_capability_workspace_admin_read_and_optional_mapped_entitlement_feature_administration_page_settings_access"
        ),
        "PATCH|/api/workspaces/{workspace_id}/settings/v2/identity|app.api.routes.workspace_settings_v2.patch_workspace_settings_identity": (
            "operating", "require_v2_capability_identity_manage_and_optional_mapped_entitlement_feature_administration_page_settings_access"
        ),
        "PATCH|/api/workspaces/{workspace_id}/settings/v2/regional|app.api.routes.workspace_settings_v2.patch_workspace_settings_regional": (
            "operating", "require_v2_capability_workspace_settings_manage_and_optional_mapped_entitlement_feature_administration_page_settings_access"
        ),
        "GET|/api/workspaces/{workspace_id}/settings/v2/audit|app.api.routes.workspace_settings_v2.read_workspace_settings_audit": (
            "read_only", "require_v2_capability_admin_audit_read_and_optional_mapped_entitlement_feature_administration_page_settings_access"
        ),
        "GET|/api/workspaces/{workspace_id}/settings/v2/institutional-profile|app.api.routes.workspace_settings_v2.read_workspace_institutional_profile": (
            "read_only", "require_v2_capability_identity_read_and_optional_mapped_entitlement_feature_administration_page_settings_access"
        ),
        "PATCH|/api/workspaces/{workspace_id}/settings/v2/institutional-profile|app.api.routes.workspace_settings_v2.patch_workspace_institutional_profile": (
            "operating", "require_v2_capability_identity_manage_and_optional_mapped_entitlement_feature_administration_page_settings_access"
        ),
    }
    assert set(expected) <= set(by_id)
    for route_id, (minimum_level, dependency_name) in expected.items():
        row = by_id[route_id]
        assert row["required_domain"] == "administration"
        assert row["minimum_level"] == minimum_level
        assert row["coverage_status"] == "administration_commercial_entitlement_integration_pending_acceptance"
        assert row["security_class"] in {
            "v2_capability_dependency_review_required",
            "v2_capability_and_mapped_commercial_entitlement_dependency",
        }
        assert row["dependencies"] == ["get_db", dependency_name]
        assert row["resolved_dependency_names"] == [dependency_name]
        assert row["dependency_scope"] == "workspace"
        assert row["implementation_status"] == "implemented_pending_stage_acceptance"
        assert row["commercial_entitlement_key"] == "feature.administration.page.settings.access"
        assert row["commercial_resource_type"] == "subdomain"
        assert row["commercial_resource_key"] == "administration:settings"
        assert row["policy_id"] is None

    context = by_id["GET|/api/workspaces/{workspace_id}/settings/v2/context|app.api.routes.workspace_settings_v2.read_workspace_time_context"]
    assert context["commercial_gate_status"] == "not_applicable_active_member_time_context"
    assert context["dependencies"] == ["get_db", "require_v2_workspace_access"]


def test_iis_conflict_dependency_alias_runtime_names_match_the_case_scoped_capability_factories():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    by_id = {row["route_id"]: row for row in payload["routes"]}
    expected = {
        "POST|/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conflicts|app.api.routes.investigation_center_v2.declare_case_conflict": {
            "require_v2_domain_iis_read_only",
            "require_v2_investigation_capability_investigation_conflict_declare",
        },
        "POST|/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conflicts/{conflict_id}/review|app.api.routes.investigation_center_v2.review_case_conflict": {
            "require_v2_domain_iis_read_only",
            "require_v2_investigation_capability_investigation_conflict_review",
        },
    }
    for route_id, expected_names in expected.items():
        row = by_id[route_id]
        assert set(row["resolved_dependency_names"]) == expected_names
        assert row["dependency_aliases"][0] == "_IIS_BASE_ACCESS"
        assert row["dependency_aliases"][1] in {"_IIS_CONFLICT_DECLARE", "_IIS_CONFLICT_REVIEW"}



def test_phase1ab_five_missing_routes_are_inventoried_with_existing_authority_boundaries():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    by_id = {row["route_id"]: row for row in payload["routes"]}
    event = next(
        item for item in payload["reconciliation_history"]
        if item.get("change") == "phase1ab_five_missing_route_inventory_reconciliation"
    )
    expected_ids = {
        "GET|/api/entitlements/v2/workspaces/{workspace_id}/rollout-status|app.api.routes.entitlements_v2.get_entitlements_v2_rollout_status",
        "GET|/api/workspaces/{workspace_id}/authorization/me|app.api.routes.members_v2.get_my_workspace_authorization_v2",
        "GET|/api/workspaces/{workspace_id}/members/founder-bootstrap/status|app.api.routes.members_v2.get_founder_bootstrap_status_v2",
        "POST|/api/workspaces/{workspace_id}/members/founder-bootstrap|app.api.routes.members_v2.bootstrap_workspace_founder_authority_v2",
        "POST|/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/evidence/iec-requests/{request_id}/correlate|app.api.routes.investigation_center_v2.correlate_iec_evidence_response",
    }
    assert set(event["added_active_routes"]) == expected_ids
    assert expected_ids <= set(by_id)

    for route_id in (
        "GET|/api/entitlements/v2/workspaces/{workspace_id}/rollout-status|app.api.routes.entitlements_v2.get_entitlements_v2_rollout_status",
        "GET|/api/workspaces/{workspace_id}/authorization/me|app.api.routes.members_v2.get_my_workspace_authorization_v2",
    ):
        row = by_id[route_id]
        assert row["dependencies"] == ["get_v2_workspace_authorization"]
        assert row["required_domain"] == "administration"
        assert row["minimum_level"] == "read_only"
        assert row["coverage_status"] == "existing_v2_dependency_review"
        assert row["policy_id"] is None

    membership_manage_dependency = "require_v2_capability_membership_manage_and_optional_mapped_entitlement_feature_administration_page_members_access"
    for route_id in (
        "GET|/api/workspaces/{workspace_id}/members/founder-bootstrap/status|app.api.routes.members_v2.get_founder_bootstrap_status_v2",
        "POST|/api/workspaces/{workspace_id}/members/founder-bootstrap|app.api.routes.members_v2.bootstrap_workspace_founder_authority_v2",
    ):
        row = by_id[route_id]
        assert row["dependencies"] == ["get_db", membership_manage_dependency]
        assert row["required_domain"] == "administration"
        assert row["minimum_level"] == "operating"
        assert row["coverage_status"] == "administration_commercial_entitlement_integration_pending_acceptance"
        assert row["commercial_entitlement_key"] == "feature.administration.page.members.access"
        assert row["commercial_resource_key"] == "administration:members"
        assert row["resolved_dependency_names"] == [membership_manage_dependency]
        assert row["policy_id"] is None

    correlate_id = next(route_id for route_id in expected_ids if route_id.endswith(".correlate_iec_evidence_response"))
    correlate = by_id[correlate_id]
    assert correlate["dependencies"] == ["_IIS_BASE_ACCESS", "_IIS_EVIDENCE_COORDINATE", "get_db"]
    assert correlate["dependency_aliases"] == ["_IIS_BASE_ACCESS", "_IIS_EVIDENCE_COORDINATE"]
    assert correlate["resolved_dependency_names"] == [
        "require_v2_domain_iis_read_only",
        "require_v2_capability_investigation_evidence_coordinate",
    ]
    assert correlate["dependency_scope"] == "mixed"
    assert correlate["case_access_policy_required"] is True
    assert correlate["coverage_status"] == "v2_dependency_alias_resolved_review_required"
    assert correlate["policy_id"] is None

    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})
    assert len([row for row in payload["routes"] if row["module"] == "app.api.routes.investigation_center_v2"]) == 155


def test_provider_connection_route_policy_reconciliation_is_exact():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    provider_rows = [
        row for row in payload["routes"]
        if row.get("module") == "app.api.routes.provider_connections"
    ]
    assert len(provider_rows) == 19
    assert len({row["policy_id"] for row in provider_rows}) == 15
    assert all(row["coverage_status"] == "v2_route_policy_registry" for row in provider_rows)
    delete = next(row for row in provider_rows if row["method"] == "DELETE")
    assert delete["minimum_level"] == "operating"
    assert delete["policy_id"] == "workspace.provider_connections.delete.manage"


def test_all_forty_five_workspace_ptl_routes_have_unique_route_policy_bindings():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    rows = [
        row for row in payload["routes"] if row.get("module") in {
            "app.api.routes.public_trust_layer_v2",
            "app.api.routes.ptl_governance_v2",
        } and row.get("endpoint") not in {
            "post_ptl_artifact_public_verification",
            "delete_ptl_artifact_public_verification",
        }
    ]
    assert len(rows) == 45
    assert len({row["route_id"] for row in rows}) == 45
    assert len({row["policy_id"] for row in rows}) == 45
    assert all(row["coverage_status"] == "v2_route_policy_registry" for row in rows)
    assert all(row["scope_kind"] == "workspace" for row in rows)
    assert all(row["required_domain"] == "public_trust_layer" for row in rows)
    assert all("{workspace_id}" in row["path"] for row in rows)
    for row in rows:
        expected_dependency = "require_route_policy_" + row["policy_id"].replace(".", "_")
        assert row["dependencies"].count(expected_dependency) == 1
        assert "get_v2_workspace_authorization" in row["dependencies"]
        assert row["minimum_level"] in {"read_only", "operating"}

    primary = [row for row in rows if row["module"] == "app.api.routes.public_trust_layer_v2"]
    governance = [row for row in rows if row["module"] == "app.api.routes.ptl_governance_v2"]
    assert len(primary) == 24
    assert len(governance) == 21
    assert all(row["minimum_level"] == "read_only" for row in primary if row["method"] == "GET" and row["endpoint"] not in {"get_ptl_investigation_disclosure_handoffs", "get_ptl_investigation_disclosure_handoff", "get_ptl_artifacts", "get_ptl_artifact", "download_ptl_artifact"})
    elevated = {row["endpoint"]: row["elevated_action"] for row in rows if row.get("elevated_action")}
    assert elevated == {
        "get_ptl_investigation_disclosure_handoffs": "publish",
        "get_ptl_investigation_disclosure_handoff": "publish",
        "get_ptl_artifacts": "publish",
        "post_ptl_artifact": "publish",
        "get_ptl_artifact": "publish",
        "download_ptl_artifact": "publish",
        "post_ptl_publication_approval": "approve",
        "post_ptl_publication_publish": "publish",
        "post_ptl_publication_suspend": "publish",
        "post_ptl_publication_withdraw": "publish",
        "post_ptl_publication_revalidate": "publish",
        "post_ptl_publication_revalidation_result": "publish",
        "post_ptl_publication_expire": "publish",
        "post_ptl_publication_revision": "publish",
        "post_ptl_recipient_grant": "administer",
        "post_ptl_recipient_grant_revoke": "administer",
        "post_ptl_recipient_registration_revoke": "administer",
        "post_ptl_recipient_registration_suspend": "administer",
        "post_ptl_recipient_registration_verify": "approve",
    }


def test_ptl_subject_activation_route_remains_fail_closed_without_operation_entitlement_mapping():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    route_id = "POST|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/activate|app.api.routes.public_trust_layer_v2.post_ptl_subject_activate"
    row = next(item for item in payload["routes"] if item["route_id"] == route_id)

    assert row["policy_id"] == "ptl.subjects.activate"
    assert row["required_domain"] == "public_trust_layer"
    assert row["minimum_level"] == "operating"
    assert row["scope_kind"] == "workspace"
    assert row["elevated_action"] is None
    assert "_PTL_PROFILE_PAGE" in row["dependencies"]

    # Page visibility is not operation authority for subject activation.
    assert row["commercial_entitlement_key"] is None
    assert row["commercial_resource_type"] is None
    assert row["commercial_resource_key"] is None
    assert row["service_entitlement_keys"] == []
    assert row["commercial_gate_status"] == "fail_closed_unmapped_subject_activation_operation"
    assert row["implementation_status"] == "fail_closed_until_approved_operation_mapping"
    assert row["commercial_enforcement_layer"] == "fail_closed_or_protective"
    review_note = row["commercial_gate_review_note"]
    assert "not operation authority" in review_note
    assert "fails closed when Entitlements V2 is enabled" in review_note
    assert "Do not substitute profile.publish" in review_note

    assert "ptl.subjects.activate" not in {
        item.get("elevated_action") for item in payload["routes"]
    }
    # The original registration event remains immutable history, not the current gate.
    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "ptl_subject_activation_lifecycle_operation"
    )
    assert event["added_active_routes"] == [route_id]
    assert event["policy_bindings"]["existing_page_entitlement"] == "feature.public_trust.page.fund_institution_strategy_profile.access"
    assert event["router_registration_count"] == event["prior_router_registration_count"] == 62
    assert event["route_registration_count"] == event["prior_route_registration_count"] + 1 == 638
    assert event["unique_method_path_count"] == event["prior_unique_method_path_count"] + 1 == 634


def test_public_recipient_route_is_a_separate_header_only_bearer_contract():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    rows = [row for row in payload["routes"] if row.get("module") == "app.api.routes.ptl_recipient_access_v2"]
    assert len(rows) == 1
    row = rows[0]
    assert row["method"] == "GET"
    assert row["path"] == "/api/public-trust-layer/recipient-content"
    assert row["endpoint"] == "get_ptl_recipient_content"
    assert row["security_class"] == "public_token_bearer"
    assert row["coverage_status"] == "public_bearer_contract_verified"
    assert row["authorization_scope"] == "public_bearer_token"
    assert row["contract_id"] == "ptl.recipient.content.read"
    assert row["policy_id"] is None
    assert row["required_headers"] == ["X-PTL-Recipient-Token"]
    assert row["optional_headers"] == ["X-PTL-Recipient-Reference"]
    assert "{workspace_id}" not in row["path"]

    source_path = BACKEND_ROOT / "app/api/routes/ptl_recipient_access_v2.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(source_path))
    endpoint = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "get_ptl_recipient_content")
    aliases = set()
    query_parameters = set()
    for argument, default in zip(endpoint.args.args[-len(endpoint.args.defaults):], endpoint.args.defaults):
        if isinstance(default, ast.Call) and isinstance(default.func, ast.Name):
            if default.func.id == "Header":
                for keyword in default.keywords:
                    if keyword.arg == "alias" and isinstance(keyword.value, ast.Constant):
                        aliases.add(keyword.value.value)
            if default.func.id == "Query":
                query_parameters.add(argument.arg)
    assert aliases == {"X-PTL-Recipient-Token", "X-PTL-Recipient-Reference"}
    assert not query_parameters
    assert "get_current_user" not in row["dependencies"]
    assert "get_v2_workspace_authorization" not in row["dependencies"]
    assert "get_db" in row["dependencies"]

    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})
    binding_event = next(
        event for event in reversed(payload["reconciliation_history"])
        if event.get("change") == "ptl09_internal_route_policy_contract_binding"
    )
    assert len(binding_event["route_ids"]) == 38



def test_dg03_iis_report_and_ctrader_oauth_routes_are_reconciled_without_route_code_changes():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    by_id = {row["route_id"]: row for row in payload["routes"]}
    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "dg03_iis_report_ctrader_oauth_route_reconciliation"
    )
    expected_ids = {
        "GET|/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/artifacts/{artifact_id}/verification|app.api.routes.investigation_center_v2.verify_iis_investigation_report_artifact",
        "POST|/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/reports/{report_id}/versions/{version_number}/recover-generation|app.api.routes.investigation_center_v2.recover_iis_investigation_report_generation",
        "GET|/api/workspaces/{workspace_id}/provider-connections/{connection_id}/ctrader/oauth/accounts|app.api.routes.provider_connections.list_ctrader_oauth_accounts",
        "POST|/api/workspaces/{workspace_id}/provider-connections/{connection_id}/ctrader/oauth/accounts/select|app.api.routes.provider_connections.select_ctrader_oauth_account",
        "POST|/api/workspaces/{workspace_id}/provider-connections/{connection_id}/ctrader/oauth/complete|app.api.routes.provider_connections.complete_ctrader_oauth_authorization",
        "POST|/api/workspaces/{workspace_id}/provider-connections/{connection_id}/ctrader/oauth/start|app.api.routes.provider_connections.start_ctrader_oauth_authorization",
    }
    assert set(event["added_active_routes"]) == expected_ids
    assert expected_ids <= set(by_id)

    iis_rows = [by_id[route_id] for route_id in expected_ids if ".investigation_center_v2." in route_id]
    assert len(iis_rows) == 2
    for row in iis_rows:
        assert row["policy_id"] is None
        assert row["required_domain"] == "iis"
        assert row["security_class"] == "v2_dependency_alias_review_required"
        assert row["coverage_status"] == "v2_dependency_alias_resolved_review_required"
        assert row["dependency_scope"] == "workspace"
        assert row["case_access_policy_required"] is True
    verify = next(row for row in iis_rows if row["endpoint"] == "verify_iis_investigation_report_artifact")
    recover = next(row for row in iis_rows if row["endpoint"] == "recover_iis_investigation_report_generation")
    assert verify["dependency_aliases"] == ["_IIS_REPORT_READ"]
    assert verify["resolved_dependency_names"] == ["require_v2_capability_investigation_report_read"]
    assert verify["minimum_level"] == "read_only"
    assert recover["dependency_aliases"] == ["_IIS_REPORT_MANAGE"]
    assert recover["resolved_dependency_names"] == ["require_v2_capability_investigation_report_manage"]
    assert recover["minimum_level"] == "operating"

    oauth_rows = [by_id[route_id] for route_id in expected_ids if ".provider_connections." in route_id]
    assert len(oauth_rows) == 4
    assert all(row["policy_id"] == "workspace.provider_connections.verify.manage" for row in oauth_rows)
    assert all(row["dependencies"] == ["require_route_policy(workspace.provider_connections.verify.manage)"] for row in oauth_rows)
    assert all(row["required_domain"] == "evidence_acquisition" for row in oauth_rows)
    assert all(row["minimum_level"] == "operating" for row in oauth_rows)
    assert all(row["coverage_status"] == "v2_route_policy_registry" for row in oauth_rows)

    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})


def test_ptl01_iec_link_route_is_dual_gated_and_workspace_scoped():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    route_id = "POST|/api/workspaces/{workspace_id}/public-trust-layer/subjects/linked-institution|app.api.routes.public_trust_layer_v2.post_ptl_linked_institution_subject"
    row = next(item for item in payload["routes"] if item["route_id"] == route_id)
    assert row["policy_id"] == "ptl.subjects.create_linked_institution"
    assert row["required_domain"] == "public_trust_layer"
    assert row["minimum_level"] == "operating"
    assert row["scope_kind"] == "workspace"
    assert row["coverage_status"] == "v2_route_policy_registry"
    assert "require_route_policy_ptl_subjects_create_linked_institution" in row["dependencies"]
    assert "require_v2_capability_and_optional_entitlement" in row["dependencies"]
    assert "Evidence Acquisition read capability" in row["review_note"]
    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "ptl01_iec_institution_identity_link_route_registration"
    )
    assert event["route_ids"] == [route_id]


def test_dg03_settings_routes_are_reconciled_as_pending_acceptance():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    added = next(
        event for event in payload["reconciliation_history"]
        if event.get("change") == "dg03_data_governance_settings_route_reconciliation"
    )
    dg03_route_ids = set(added["added_active_routes"])
    rows = [
        row for row in payload["routes"]
        if row.get("module") == "app.api.routes.workspace_settings_v2"
        and row.get("route_id") in dg03_route_ids
    ]
    assert len(dg03_route_ids) == 4
    assert {row["route_id"] for row in rows} == dg03_route_ids
    assert all(row["policy_id"] is None for row in rows)
    assert all(row["required_domain"] == "administration" for row in rows)
    assert all(row["coverage_status"] == "administration_settings_data_governance_acceptance_pending" for row in rows)
    assert all(row["implementation_status"] == "implemented_pending_dg03_acceptance" for row in rows)



def test_wlc01_workspace_lifecycle_routes_are_read_only_and_workspace_scoped():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    expected = {
        "GET|/api/workspaces/{workspace_id}/lifecycle|app.api.routes.workspaces.get_workspace_lifecycle_status",
        "GET|/api/workspaces/{workspace_id}/lifecycle/events|app.api.routes.workspaces.get_workspace_lifecycle_events",
    }
    rows = {row["route_id"]: row for row in payload["routes"] if row.get("route_id") in expected}
    assert set(rows) == expected
    for row in rows.values():
        assert row["method"] == "GET"
        assert row["policy_id"] == "workspace.lifecycle.read"
        assert row["required_domain"] == "administration"
        assert row["minimum_level"] == "read_only"
        assert row["scope_kind"] == "workspace"
        assert row["coverage_status"] == "v2_route_policy_registry"



def test_wlc02_controlled_operations_routes_are_workspace_scoped_and_policy_bound():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    expected = {
        "GET|/api/workspaces/{workspace_id}/lifecycle/requests|app.api.routes.workspaces.list_workspace_lifecycle_requests",
        "GET|/api/workspaces/{workspace_id}/lifecycle/requests/{request_id}|app.api.routes.workspaces.get_workspace_lifecycle_request",
        "POST|/api/workspaces/{workspace_id}/lifecycle/requests|app.api.routes.workspaces.create_workspace_lifecycle_request",
        "POST|/api/workspaces/{workspace_id}/lifecycle/requests/{request_id}/assess|app.api.routes.workspaces.assess_workspace_lifecycle_request",
        "POST|/api/workspaces/{workspace_id}/lifecycle/requests/{request_id}/approve|app.api.routes.workspaces.approve_workspace_lifecycle_request",
        "POST|/api/workspaces/{workspace_id}/lifecycle/requests/{request_id}/reject|app.api.routes.workspaces.reject_workspace_lifecycle_request",
        "POST|/api/workspaces/{workspace_id}/lifecycle/requests/{request_id}/execute|app.api.routes.workspaces.execute_workspace_lifecycle_request",
    }
    rows = {row["route_id"]: row for row in payload["routes"] if row.get("route_id") in expected}
    assert set(rows) == expected
    assert all(row["scope_kind"] == "workspace" for row in rows.values())
    assert all(row["coverage_status"] == "v2_route_policy_registry" for row in rows.values())
    assert all(row.get("allow_inactive_workspace") is True for row in rows.values())
    assert rows[next(r for r in expected if "create_workspace_lifecycle_request" in r)]["policy_id"] == "workspace.lifecycle.manage"
    assert rows[next(r for r in expected if "approve_workspace_lifecycle_request" in r)]["policy_id"] == "workspace.lifecycle.approve"
    assert rows[next(r for r in expected if "execute_workspace_lifecycle_request" in r)]["policy_id"] == "workspace.lifecycle.execute"


def test_b3_1_public_verification_routes_are_additive_and_policy_bound():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    expected = {
        "POST|/api/workspaces/{workspace_id}/public-trust-layer/artifacts/{artifact_id}/public-verification|app.api.routes.ptl_governance_v2.post_ptl_artifact_public_verification",
        "DELETE|/api/workspaces/{workspace_id}/public-trust-layer/artifacts/{artifact_id}/public-verification/{verification_id}|app.api.routes.ptl_governance_v2.delete_ptl_artifact_public_verification",
    }
    by_id = {row["route_id"]: row for row in payload["routes"]}
    assert expected <= set(by_id)
    for route_id in expected:
        row = by_id[route_id]
        assert row["policy_id"] == "ptl.artifacts.public_verification.manage"
        assert row["coverage_status"] == "v2_route_policy_registry"
    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})


def test_ptl_entity_discovery_b2_routes_are_workspace_scoped_and_policy_bound():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    by_id = {row["route_id"]: row for row in payload["routes"]}
    expected = {
        "POST|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/entity-discovery-runs|app.api.routes.ptl_entity_discovery_v2.post_ptl_entity_discovery_run",
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/entity-discovery-runs|app.api.routes.ptl_entity_discovery_v2.get_ptl_entity_discovery_runs",
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/entity-discovery-runs/{discovery_run_id}|app.api.routes.ptl_entity_discovery_v2.get_ptl_entity_discovery_run",
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/entity-discovery-candidates|app.api.routes.ptl_entity_discovery_v2.get_ptl_entity_discovery_candidates",
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/entity-discovery-candidates/{candidate_id}|app.api.routes.ptl_entity_discovery_v2.get_ptl_entity_discovery_candidate",
    }
    assert expected <= set(by_id)
    for route_id in expected:
        row = by_id[route_id]
        assert row["required_domain"] == "public_trust_layer"
        assert row["scope_kind"] == "workspace"
        assert row["coverage_status"] == "v2_route_policy_registry"
        assert "_PTL_PROFILE_PAGE" in row["dependencies"]
        assert "_PTL_IEC_PROFILE_READ" in row["dependencies"]
        assert "{workspace_id}" in row["path"]
    create = next(row for row in by_id.values() if row.get("endpoint") == "post_ptl_entity_discovery_run")
    assert create["minimum_level"] == "operating"
    assert create["policy_id"] == "ptl.entity_discovery.runs.create"
    assert payload["router_registration_count"] == 65
    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})

def test_b2_07_operation_grant_routes_are_reconciled_as_pending_acceptance():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    expected = {
        "GET|/api/workspaces/{workspace_id}/api-clients/{api_client_id}/operation-grants|app.api.routes.api_client_management_v2.get_api_client_operation_grants": (
            "get_api_client_operation_grants", "read_only",
            "require_v2_capability_identity_read_and_optional_mapped_entitlement_feature_administration_page_settings_access",
        ),
        "POST|/api/workspaces/{workspace_id}/api-clients/{api_client_id}/operation-grants|app.api.routes.api_client_management_v2.post_api_client_operation_grant": (
            "post_api_client_operation_grant", "operating",
            "require_v2_capability_identity_manage_and_optional_mapped_entitlement_feature_administration_page_settings_access",
        ),
        "POST|/api/workspaces/{workspace_id}/api-clients/{api_client_id}/operation-grants/{grant_id}/revoke|app.api.routes.api_client_management_v2.post_revoke_api_client_operation_grant": (
            "post_revoke_api_client_operation_grant", "operating",
            "require_v2_capability_identity_manage_and_optional_mapped_entitlement_feature_administration_page_settings_access",
        ),
    }
    by_id = {row["route_id"]: row for row in payload["routes"]}
    assert set(expected) <= set(by_id)
    for route_id, (endpoint, level, dependency) in expected.items():
        row = by_id[route_id]
        assert row["endpoint"] == endpoint
        assert row["policy_id"] is None
        assert row["required_domain"] == "administration"
        assert row["minimum_level"] == level
        assert row["security_class"] == "authenticated_user"
        assert row["authorization_scope"] == "workspace"
        assert row["coverage_status"] == "b2_07_internal_api_client_management_pending_acceptance"
        assert row["implementation_status"] == "implemented_pending_local_acceptance"
        assert row["dependencies"] == ["get_db", dependency]
        assert row["resolved_dependency_names"] == [dependency]
        assert row["commercial_entitlement_key"] == "feature.administration.page.settings.access"
        assert row["commercial_resource_key"] == "administration:settings"
        assert row["commercial_gate_boundary"] == "authenticated_internal_control_plane_only_not_external_api_metered"

    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "b2_07_api_client_operation_grant_route_inventory_reconciliation"
    )
    assert event["added_active_routes"] == list(expected)
    assert event["prior_router_registration_count"] == event["router_registration_count"] == 63
    assert event["prior_route_registration_count"] == 648
    assert event["route_registration_count"] == 651
    assert event["prior_unique_method_path_count"] == 644
    assert event["unique_method_path_count"] == 647
    assert payload["router_registration_count"] == 65
    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})




def test_dsh01h_dashboard_v2_and_iis_commencement_routes_are_reconciled_additively():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    by_id = {row["route_id"]: row for row in payload["routes"]}
    dashboard_id = "GET|/api/workspaces/{workspace_id}/dashboard/v2/overview|app.api.routes.dashboard_v2.get_institutional_overview_v2"
    commencement_id = "POST|/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/workplans/{version_number}/commence|app.api.routes.investigation_center_v2.commence_case_investigation"
    preserved_iec_id = "POST|/api/workspaces/{workspace_id}/institutional-evidence-connectivity/dispatch-attempts/{dispatch_attempt_id}/reconcile|app.api.routes.iec_general_acquisition.reconcile_uncertain_provider_dispatch"

    assert payload["router_registration_count"] == 65
    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})
    assert len({row["route_id"] for row in payload["routes"]}) == len(payload["routes"])
    assert payload["retired_route_count"] == len(payload["retired_routes"]) == 15

    dashboard = by_id[dashboard_id]
    assert dashboard["method"] == "GET"
    assert dashboard["policy_id"] == "workspace.dashboard.read"
    assert dashboard["required_domain"] == "dashboard"
    assert dashboard["minimum_level"] == "read_only"
    assert dashboard["security_class"] == "workspace_user"
    assert dashboard["coverage_status"] == "v2_route_policy_registry"
    assert dashboard["lifecycle_class"] == "canonical_v2"

    commencement = by_id[commencement_id]
    assert commencement["method"] == "POST"
    assert commencement["required_domain"] == "iis"
    assert commencement["minimum_level"] == "operating"
    assert commencement["policy_id"] is None
    assert commencement["dependency_aliases"] == ["_IIS_BASE_ACCESS", "_IIS_ASSIGNMENT_MANAGE"]
    assert commencement["dependency_scope"] == "mixed"
    assert commencement["case_access_policy_required"] is True
    assert commencement["security_class"] == "v2_dependency_alias_review_required"
    assert commencement["coverage_status"] == "v2_dependency_alias_resolved_review_required"

    # This IEC dispatch-reconciliation row pre-dated DSH-01H and is preserved;
    # the available inspection does not establish when it first entered inventory.
    assert preserved_iec_id in by_id
    dsh_event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "dsh_01h_dashboard_v2_and_iis_commencement_route_inventory_reconciliation"
    )
    assert dsh_event["change"] == "dsh_01h_dashboard_v2_and_iis_commencement_route_inventory_reconciliation"
    assert set(dsh_event["added_active_routes"]) == {dashboard_id, commencement_id}
    assert dsh_event["prior_router_registration_count"] == 63
    assert dsh_event["router_registration_count"] == 64
    assert dsh_event["prior_route_registration_count"] == 652
    assert dsh_event["route_registration_count"] == 654
    assert dsh_event["prior_unique_method_path_count"] == 648
    assert dsh_event["unique_method_path_count"] == 650
    baseline = dsh_event["preexisting_inventory_baseline_delta"]
    assert baseline["metadata_route_registration_count_before"] == 651
    assert baseline["actual_active_row_count_before"] == 652
    assert baseline["metadata_unique_method_path_count_before"] == 647
    assert baseline["actual_unique_method_path_count_before"] == 648
    assert baseline["observed_preexisting_route_id"] == preserved_iec_id
    assert baseline["treatment"].startswith("preserved_existing_row")

    # Historical B2-07 counts are immutable history, not current top-level totals.
    b2_event = next(
        event for event in reversed(payload["reconciliation_history"])
        if event.get("change") == "b2_07_api_client_operation_grant_route_inventory_reconciliation"
    )
    assert b2_event["router_registration_count"] == 63
    assert b2_event["route_registration_count"] == 651
    assert b2_event["unique_method_path_count"] == 647



def test_public_artifact_reference_route_is_inventoried_pending_public_contract_review():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    route_id = "GET|/api/public/verify/artifact/{verification_id}|app.api.routes.public_verification_v2.get_public_artifact_verification_by_reference"
    row = next(item for item in payload["routes"] if item["route_id"] == route_id)

    assert row["method"] == "GET"
    assert row["path"] == "/api/public/verify/artifact/{verification_id}"
    assert row["module"] == "app.api.routes.public_verification_v2"
    assert row["endpoint"] == "get_public_artifact_verification_by_reference"
    assert row["source_file"] == "app/api/routes/public_verification_v2.py"
    assert row["dependencies"] == []
    assert row["policy_id"] is None
    assert row["required_domain"] == "public_trust_layer"
    assert row["minimum_level"] == "read_only"
    assert row["security_class"] == "public_candidate"
    assert row["coverage_status"] == "public_contract_review_required"

    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "public_artifact_verification_reference_route_inventory_reconciliation"
    )
    assert event["added_active_routes"] == [route_id]
    assert event["prior_router_registration_count"] == event["router_registration_count"] == 64
    assert event["prior_route_registration_count"] == 656
    assert event["route_registration_count"] == 657
    assert event["prior_unique_method_path_count"] == 652
    assert event["unique_method_path_count"] == 653
    assert event["classification"]["formal_route_policy_added"] is False
    assert event["classification"]["coverage_status"] == "public_contract_review_required"
def test_public_report_verification_route_is_reconciled_as_pending_public_contract():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    route_id = (
        "GET|/api/public/verify/report/{report_id}|"
        "app.api.routes.public_report_verification_v2.get_public_report_verification_v2"
    )
    rows = [row for row in payload["routes"] if row.get("route_id") == route_id]
    assert len(rows) == 1

    row = rows[0]
    assert row["method"] == "GET"
    assert row["path"] == "/api/public/verify/report/{report_id}"
    assert row["module"] == "app.api.routes.public_report_verification_v2"
    assert row["endpoint"] == "get_public_report_verification_v2"
    assert row["source_file"] == "app/api/routes/public_report_verification_v2.py"
    assert row["dependencies"] == []
    assert row["policy_id"] is None
    assert row["required_domain"] == "public_trust_layer"
    assert row["minimum_level"] == "read_only"
    assert row["security_class"] == "public_candidate"
    assert row["coverage_status"] == "public_contract_review_required"

    assert payload["router_registration_count"] == 65
    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})

    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "public_report_verification_route_inventory_reconciliation"
    )
    assert event["added_active_routes"] == [route_id]
    assert event["prior_route_registration_count"] == 662
    assert event["route_registration_count"] == 663
    assert event["prior_unique_method_path_count"] == 658
    assert event["unique_method_path_count"] == 659
    assert event["classification"]["formal_route_policy_added"] is False
    assert event["classification"]["coverage_status"] == "public_contract_review_required"


def test_dg05_live_route_graph_gap_is_reconciled_additively_without_new_router_registration():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    by_id = {row["route_id"]: row for row in payload["routes"]}
    expected = {
        "GET|/api/workspaces/{workspace_id}/settings/v2/data-governance/source-acquisition/{record_type_code}|app.api.routes.workspace_settings_v2.read_workspace_data_governance_source_records",
        "GET|/api/workspaces/{workspace_id}/settings/v2/data-governance/source-acquisition/{record_type_code}/relations/{source_relation}|app.api.routes.workspace_settings_v2.read_workspace_data_governance_support_records",
        "GET|/api/public/verify/report/{report_id}/qr|app.api.routes.public_report_verification_v2.get_public_report_verification_qr_v2",
        "POST|/api/workspaces/{workspace_id}/public-trust-layer/report-publication-reviews|app.api.routes.ptl_report_publication_v2.create_ptl_report_publication_review",
        "GET|/api/workspaces/{workspace_id}/public-trust-layer/report-publication-reviews/{review_id}|app.api.routes.ptl_report_publication_v2.read_ptl_report_publication_review",
        "POST|/api/workspaces/{workspace_id}/public-trust-layer/report-publication-reviews/{review_id}/decisions|app.api.routes.ptl_report_publication_v2.decide_ptl_report_publication_review",
        "POST|/api/workspaces/{workspace_id}/public-trust-layer/report-publication-reviews/{review_id}/publish|app.api.routes.ptl_report_publication_v2.publish_ptl_report_publication_review",
    }
    assert expected <= set(by_id)

    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "2026_12_08_live_route_graph_gap_reconciliation_dg05"
    )
    assert set(event["added_active_routes"]) == expected
    assert event["prior_router_registration_count"] == event["router_registration_count"] == 65
    assert event["prior_route_registration_count"] == 670
    assert event["route_registration_count"] == 677
    assert len(payload["routes"]) == 683
    assert event["prior_unique_method_path_count"] == 666
    assert event["unique_method_path_count"] == 673
    assert payload["router_registration_count"] == 65
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})

    ptl_policy_ids = {
        "create_ptl_report_publication_review": "ptl.governance.publications.submit_review",
        "read_ptl_report_publication_review": "ptl.governance.publications.read",
        "decide_ptl_report_publication_review": "ptl.governance.publications.approve",
        "publish_ptl_report_publication_review": "ptl.governance.publications.publish",
    }
    for endpoint, policy_id in ptl_policy_ids.items():
        row = next(item for item in by_id.values() if item.get("endpoint") == endpoint)
        assert row["policy_id"] == policy_id
        assert row["required_domain"] == "public_trust_layer"
        assert row["scope_kind"] == "workspace"
        assert row["coverage_status"] == "v2_route_policy_registry"
        assert "require_route_policy_" + policy_id.replace(".", "_") in row["dependencies"]
        assert "_GOVERNANCE_PAGE" in row["dependencies"]

    dg_read_dependency = "require_v2_capability_data_governance_read_and_optional_mapped_entitlement_feature_administration_page_settings_access"
    dg_route_ids = {
        "GET|/api/workspaces/{workspace_id}/settings/v2/data-governance/source-acquisition/{record_type_code}|app.api.routes.workspace_settings_v2.read_workspace_data_governance_source_records",
        "GET|/api/workspaces/{workspace_id}/settings/v2/data-governance/source-acquisition/{record_type_code}/relations/{source_relation}|app.api.routes.workspace_settings_v2.read_workspace_data_governance_support_records",
    }
    for route_id in dg_route_ids:
        row = by_id[route_id]
        assert row["policy_id"] is None
        assert row["required_domain"] == "administration"
        assert row["minimum_level"] == "read_only"
        assert row["security_class"] == "v2_capability_and_mapped_commercial_entitlement_dependency"
        assert row["coverage_status"] == "administration_settings_data_governance_acceptance_pending"
        assert dg_read_dependency in row["dependencies"]
        assert row["dependency_scope"] == "workspace"
        assert row["commercial_entitlement_key"] == "feature.administration.page.settings.access"

    qr = by_id[
        "GET|/api/public/verify/report/{report_id}/qr|app.api.routes.public_report_verification_v2.get_public_report_verification_qr_v2"
    ]
    assert qr["dependencies"] == []
    assert qr["policy_id"] is None
    assert qr["security_class"] == "public_candidate"
    assert qr["coverage_status"] == "public_contract_review_required"

    source = (BACKEND_ROOT / "app/api/routes/ptl_governance_v2.py").read_text(encoding="utf-8")
    assert "from app.api.routes.ptl_report_publication_v2 import router as ptl_report_publication_v2_router" in source
    assert "router.include_router(ptl_report_publication_v2_router)" in source



def test_domain04_dashboard_ti_assessment_route_is_added_under_existing_read_policy():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    route_id = "GET|/api/workspaces/{workspace_id}/dashboard/v2/trust-intelligence-assessment|app.api.routes.dashboard_v2.get_trust_intelligence_assessment_v2"
    row = next(item for item in payload["routes"] if item["route_id"] == route_id)

    assert row["method"] == "GET"
    assert row["policy_id"] == "workspace.dashboard.read"
    assert row["required_domain"] == "dashboard"
    assert row["minimum_level"] == "read_only"
    assert row["security_class"] == "workspace_user"
    assert row["coverage_status"] == "v2_route_policy_registry"
    assert row["lifecycle_class"] == "canonical_v2"

    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "domain04_trust_intelligence_dashboard_assessment_route_reconciliation"
    )
    assert event["added_active_routes"] == [route_id]
    assert event["prior_route_registration_count"] == 680
    assert event["route_registration_count"] == 681
    assert event["prior_unique_method_path_count"] == 676
    assert event["unique_method_path_count"] == 677
    assert event["policy_bindings"]["trust_intelligence_assessment"]["formal_route_policy_added"] is False


def test_provider_source_event_projection_retry_route_is_inventoried_and_entitlement_gated():
    payload = json.loads(INVENTORY_PATH.read_text(encoding="utf-8"))
    route_id = (
        "POST|/api/workspaces/{workspace_id}/provider-source-contexts/"
        "{psc_id}/events/{source_event_id}/retry-projection|"
        "app.api.routes.provider_source_context.retry_psc_event_projection"
    )
    row = next(route for route in payload["routes"] if route["route_id"] == route_id)
    assert row["required_domain"] == "trust_intelligence"
    assert row["minimum_level"] == "operating"
    assert row["required_entitlement_key"] == "feature.trust_intelligence.page.material_change.access"
    assert row["commercial_gate_mode"] == "optional_until_TTL_ENTITLEMENTS_V2_ENABLED"
    assert row["coverage_status"] == "existing_v2_dependency_review"
    assert "_TRUST_INTELLIGENCE_OPERATING" in row["dependencies"]
    assert "require_v2_intelligence_access" in row["dependencies"]
    assert "_MATERIAL_CHANGE_PAGE_ACCESS" in row["dependencies"]
    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({
        (route["method"], route["path"]) for route in payload["routes"]
    })
