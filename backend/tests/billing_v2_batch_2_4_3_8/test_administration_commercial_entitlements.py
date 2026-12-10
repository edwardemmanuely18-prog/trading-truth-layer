from __future__ import annotations

import ast
import json
from pathlib import Path

import pytest

from app.services.entitlements_v2.contracts import EntitlementIntegrityError
from app.services.entitlements_v2.resource_mappings import (
    ADMINISTRATION_ENTITLEMENT_RESOURCE_MAPPINGS,
    require_validated_resource_mapping,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class _ScalarResult:
    def __init__(self, value: int):
        self.value = value

    def scalar(self):
        return self.value


class _FakeDB:
    def __init__(self, value: int):
        self.value = value
        self.statement = None
        self.params = None

    def execute(self, statement, params):
        self.statement = statement
        self.params = params
        return _ScalarResult(self.value)


def test_administration_has_seven_exact_resource_mapping_contracts():
    assert ADMINISTRATION_ENTITLEMENT_RESOURCE_MAPPINGS == {
        "feature.administration.page.members.access": ("subdomain", "administration:members"),
        "feature.administration.page.roles_permissions.access": ("subdomain", "administration:roles_permissions"),
        "feature.administration.page.billings.access": ("subdomain", "administration:billings"),
        "feature.administration.page.settings.access": ("subdomain", "administration:settings"),
        "feature.administration.roles.standard_profiles": ("operation", "feature.administration.roles.standard_profiles"),
        "feature.administration.members.invite": ("operation", "feature.administration.members.invite"),
        "feature.administration.iean.access": ("operation", "iean.external_participants"),
    }


def test_exact_mapping_validation_binds_all_three_identity_dimensions():
    db = _FakeDB(1)
    require_validated_resource_mapping(
        db,
        entitlement_key="feature.administration.iean.access",
        resource_type="operation",
        resource_key="iean.external_participants",
    )
    assert db.params == {
        "entitlement_key": "feature.administration.iean.access",
        "resource_type": "operation",
        "resource_key": "iean.external_participants",
    }
    sql = str(db.statement).lower()
    assert "rm.resource_type = :resource_type" in sql
    assert "rm.resource_key = :resource_key" in sql
    assert "rm.mapping_status = 'validated'" in sql


@pytest.mark.parametrize("count", [0, 2, 3])
def test_exact_mapping_validation_fails_closed_for_missing_or_ambiguous_target(count: int):
    with pytest.raises(EntitlementIntegrityError):
        require_validated_resource_mapping(
            _FakeDB(count),
            entitlement_key="feature.administration.iean.access",
            resource_type="operation",
            resource_key="iean.external_participants",
        )


def _read(relative: str) -> str:
    return (BACKEND_ROOT / relative).read_text(encoding="utf-8")


def test_page_access_projection_allowlists_all_admin_pages_and_two_operation_decisions():
    source = _read("app/api/routes/entitlements_v2.py")
    tree = ast.parse(source)
    assignments = {}
    for node in tree.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments[target.id] = node.value
    domains = ast.literal_eval(assignments["SUPPORTED_PAGE_ACCESS_DOMAINS"])
    enforcement_node = assignments["SUPPORTED_PAGE_ACCESS_ENFORCEMENT_CLASSES"]
    assert isinstance(enforcement_node, ast.Dict)
    explicit_classes = {
        ast.literal_eval(key): ast.literal_eval(value)
        for key, value in zip(enforcement_node.keys, enforcement_node.values)
        if isinstance(key, ast.Constant) and isinstance(key.value, str)
    }
    for key in (
        "feature.administration.page.members.access",
        "feature.administration.page.roles_permissions.access",
        "feature.administration.page.billings.access",
        "feature.administration.page.settings.access",
    ):
        assert domains[key] == "administration"
        assert key not in explicit_classes  # inherits the page_access default mapping
    assert explicit_classes["feature.administration.members.invite"] == "operation"
    assert explicit_classes["feature.administration.iean.access"] == "operation"


def test_administration_page_and_api_sources_are_gated_with_the_expected_keys():
    cases = {
        "app/api/routes/members_v2.py": "feature.administration.page.members.access",
        "app/api/routes/roles_v2.py": "feature.administration.page.roles_permissions.access",
        "app/api/routes/workspace_settings_v2.py": "feature.administration.page.settings.access",
        "app/api/routes/administration_v2.py": "feature.administration.iean.access",
        "app/api/routes/invites.py": "feature.administration.page.members.access",
        "app/api/routes/workspace_members.py": "feature.administration.page.members.access",
    }
    for path, key in cases.items():
        assert key in _read(path), path
    invites = _read("app/api/routes/invites.py")
    assert "feature.administration.members.invite" in invites
    assert "accept_invite_by_token" in invites
    assert "TTL_ENTITLEMENTS_V2_ENABLED" in _read("app/api/authorization_v2_deps.py")


def test_external_iean_token_routes_are_not_gated_by_internal_iean_plan_feature():
    external = _read("app/api/routes/iean_external.py")
    assert "feature.administration.iean.access" not in external
    internal = _read("app/api/routes/administration_v2.py")
    assert "feature.administration.iean.access" in internal
    assert "iean.external_participants" in internal


def test_legacy_v1_entitlements_file_is_not_modified_or_imported_by_new_v2_helpers():
    v2_helper = (BACKEND_ROOT / "app/services/administration_v2/commercial_entitlements.py").read_text(encoding="utf-8")
    mapped_helper = (BACKEND_ROOT / "app/services/entitlements_v2/resource_mappings.py").read_text(encoding="utf-8")
    assert "app.services.entitlements import" not in v2_helper
    assert "app.services.entitlements import" not in mapped_helper
    # The V1 helper remains an existing compatibility dependency in invites.py,
    # deliberately untouched until its own migration/capacity replacement.
    invite_source = _read("app/api/routes/invites.py")
    assert "enforce_member_invite_allowed" in invite_source


def test_route_inventory_contains_admin_commercial_gates_without_count_drift():
    inventory = json.loads((BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8"))
    routes = inventory["routes"]
    # PTL router registration is included in the shared source-controlled inventory.
    assert inventory["router_registration_count"] == 65
    # Current total includes DG-05, PTL B3.1 reviewer-decision routes, and the 2026-12-09 IIS case-events route reconciliation.
    assert inventory["route_registration_count"] == len(routes) == 680
    unique_method_paths = {(r["method"], r["path"]) for r in routes}
    assert inventory["unique_method_path_count"] == len(unique_method_paths) == 676

    # PTL B3.1 (2026-12-09) added two already-mounted reviewer-decision routes.
    # They are additive route registrations, not new router registrations.
    decision_path = (
        "/api/workspaces/{workspace_id}/public-trust-layer/subjects/{subject_id}/"
        "entity-discovery-candidates/{candidate_id}/decisions"
    )
    decision_routes = [r for r in routes if r.get("path") == decision_path]
    assert len(decision_routes) == 2
    by_method = {r["method"]: r for r in decision_routes}
    assert set(by_method) == {"GET", "POST"}

    history = [
        item for item in inventory["reconciliation_history"]
        if item.get("change") == "ptl_b3_1_reviewer_identity_decision_route_reconciliation"
    ]
    assert len(history) == 1
    assert history[0]["date"] == "2026-12-09"
    assert history[0]["prior_route_registration_count"] == 677
    assert history[0]["route_registration_count"] == 679
    assert history[0]["prior_unique_method_path_count"] == 673
    assert history[0]["unique_method_path_count"] == 675

    expected_ptl_routes = {
        "GET": {
            "endpoint": "get_ptl_entity_discovery_candidate_decisions",
            "policy_id": "ptl.entity_discovery.candidates.read",
            "minimum_level": "read_only",
            "elevated_action": None,
        },
        "POST": {
            "endpoint": "post_ptl_entity_discovery_candidate_decision",
            "policy_id": "ptl.entity_discovery.decisions.submit",
            "minimum_level": "operating",
            "elevated_action": "approve",
        },
    }
    for method, expected in expected_ptl_routes.items():
        route = by_method[method]
        assert route["module"] == "app.api.routes.ptl_entity_discovery_v2"
        assert route["endpoint"] == expected["endpoint"]
        assert route["policy_id"] == expected["policy_id"]
        assert route["required_domain"] == "public_trust_layer"
        assert route["minimum_level"] == expected["minimum_level"]
        assert route["scope_kind"] == "workspace"
        assert route["elevated_action"] == expected["elevated_action"]
        assert route["commercial_entitlement_key"] == (
            "feature.public_trust.page.fund_institution_strategy_profile.access"
        )
        assert route["commercial_resource_type"] == "subdomain"
        assert route["commercial_resource_key"] == (
            "public_trust_layer:fund_institution_strategy_profile"
        )

    duplicate_method_paths = [
        key for key in unique_method_paths
        if sum(1 for r in routes if (r["method"], r["path"]) == key) > 1
    ]
    assert len(duplicate_method_paths) == 4

    protected = [r for r in routes if r.get("commercial_gate_status") == "implemented_pending_stage_acceptance"]
    assert len(protected) == 52
    assert all(r.get("commercial_entitlement_key") for r in protected)
    assert not any(
        str(r.get("commercial_gate_status", "")).startswith(("feature.", "configuration."))
        for r in routes
    )


def test_latest_iis_case_events_inventory_reconciliation_and_decision_aliases():
    inventory = json.loads((BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8"))
    routes = inventory["routes"]

    # The 2026-12-09 IIS inventory reconciliation adds one already-mounted GET handler.
    assert inventory["router_registration_count"] == 65
    assert inventory["route_registration_count"] == len(routes) == 680
    unique_method_paths = {(r["method"], r["path"]) for r in routes}
    assert inventory["unique_method_path_count"] == len(unique_method_paths) == 676

    history = [
        item for item in inventory["reconciliation_history"]
        if item.get("change") == "ptl_b3_1_iis_route_inventory_and_dependency_alias_reconciliation"
    ]
    assert len(history) == 1
    reconciliation = history[0]
    assert reconciliation["date"] == "2026-12-09"
    assert reconciliation["prior_router_registration_count"] == 65
    assert reconciliation["router_registration_count"] == 65
    assert reconciliation["prior_route_registration_count"] == 679
    assert reconciliation["route_registration_count"] == 680
    assert reconciliation["prior_unique_method_path_count"] == 675
    assert reconciliation["unique_method_path_count"] == 676
    assert reconciliation["known_duplicate_method_path_groups"] == 4
    assert reconciliation["added_active_routes"] == [
        "GET|/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/case-events|app.api.routes.investigation_center_v2.list_iis_case_events"
    ]

    case_events = [
        route for route in routes
        if route.get("endpoint") == "list_iis_case_events"
    ]
    assert len(case_events) == 1
    events = case_events[0]
    assert events["method"] == "GET"
    assert events["path"] == (
        "/api/workspaces/{workspace_id}/investigations/v2/cases/"
        "{investigation_id}/case-events"
    )
    assert events["module"] == "app.api.routes.investigation_center_v2"
    assert events["dependencies"] == ["_IIS_ANALYSIS_READ", "get_db"]
    assert events["dependency_aliases"] == ["_IIS_ANALYSIS_READ"]
    assert events["resolved_dependency_names"] == [
        "require_v2_capability_investigation_analysis_read"
    ]
    assert events["policy_id"] is None
    assert events["required_domain"] == "iis"
    assert events["minimum_level"] == "read_only"
    assert events["dependency_scope"] == "workspace"
    assert events["case_access_policy_required"] is True
    assert events["case_access_enforcement"] == "service_owned_case_gate"
    assert events["security_class"] == "v2_dependency_alias_review_required"
    assert events["coverage_status"] == "v2_dependency_alias_resolved_review_required"
    assert events["case_access_review_status"] == (
        "route_source_contract_reviewed_service_implementation_and_live_postgres_acceptance_pending"
    )

    # Finding/conclusion decisions share the actual _IIS_FINDING_APPROVAL_ACCESS alias.
    expected_decisions = {
        "decide_iis_finding": "/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/findings/{finding_id}/versions/{finding_version}/decision",
        "decide_iis_conclusion": "/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/conclusions/{conclusion_id}/versions/{conclusion_version}/decision",
    }
    for endpoint, path in expected_decisions.items():
        matches = [route for route in routes if route.get("endpoint") == endpoint]
        assert len(matches) == 1
        route = matches[0]
        assert route["method"] == "POST"
        assert route["path"] == path
        assert route["module"] == "app.api.routes.investigation_center_v2"
        assert route["dependencies"] == ["_IIS_FINDING_APPROVAL_ACCESS", "get_db"]
        assert route["dependency_aliases"] == ["_IIS_FINDING_APPROVAL_ACCESS"]
        assert route["resolved_dependency_names"] == ["require_v2_domain_iis_read_only"]
        assert route["policy_id"] is None
        assert route["required_domain"] == "iis"
        assert route["minimum_level"] == "read_only"
        assert route["case_access_policy_required"] is True
        assert route["case_access_enforcement"] == "service_owned_case_gate"
        assert route["case_access_role"] == "APPROVER"
        assert route["case_access_service"] == "FindingReviewService"
        assert route["case_access_review_status"] == (
            "route_source_contract_reviewed_service_implementation_and_live_postgres_acceptance_pending"
        )

    # The four legacy duplicate exemptions remain unchanged.
    duplicate_method_paths = [
        key for key in unique_method_paths
        if sum(1 for route in routes if (route["method"], route["path"]) == key) > 1
    ]
    assert len(duplicate_method_paths) == 4


def test_settings_notifications_policy_routes_use_the_settings_page_gate_status():
    inventory = json.loads((BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8"))
    expected_paths = {
        "GET": "read_workspace_notifications_policy",
        "PATCH": "patch_workspace_notifications_policy",
    }
    for method, endpoint in expected_paths.items():
        rows = [
            route for route in inventory["routes"]
            if route.get("method") == method
            and route.get("path") == "/api/workspaces/{workspace_id}/settings/v2/notifications"
            and route.get("endpoint") == endpoint
        ]
        assert len(rows) == 1
        route = rows[0]
        assert route["commercial_gate_status"] == "implemented_pending_stage_acceptance"
        assert route["commercial_entitlement_key"] == "feature.administration.page.settings.access"
        assert route["commercial_resource_type"] == "subdomain"
        assert route["commercial_resource_key"] == "administration:settings"
        assert route["implementation_status"] == "implemented_pending_stage_acceptance"
        assert route["coverage_status"] == "administration_commercial_entitlement_integration_pending_acceptance"


def test_role_model_allows_custom_roles_only_for_firm_and_institutional():
    source = _read("app/services/administration_v2/commercial_entitlements.py")
    tree = ast.parse(source)
    function = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "role_model_allows_custom_profiles"
    )
    namespace = {"CUSTOM_ROLE_MODELS": frozenset({"governed_roles", "institutional_governance"})}
    exec(compile(ast.Module(body=[function], type_ignores=[]), "role_model_policy.py", "exec"), namespace)
    predicate = namespace["role_model_allows_custom_profiles"]
    assert predicate("standard_profiles") is False
    assert predicate("owner_only") is False
    assert predicate("governed_roles") is True
    assert predicate("institutional_governance") is True
    assert predicate(None) is True  # legacy rollout-disabled compatibility path


def test_frontend_routes_use_page_or_operation_gates_without_gating_time_context():
    frontend = BACKEND_ROOT.parent / "frontend/src"
    cases = {
        "app/workspace/[workspaceId]/members/page.tsx": "feature.administration.page.members.access",
        "app/workspace/[workspaceId]/roles/page.tsx": "feature.administration.page.roles_permissions.access",
        "app/workspace/[workspaceId]/settings/page.tsx": "feature.administration.page.settings.access",
        "app/workspace/[workspaceId]/billing/page.tsx": "feature.administration.page.billings.access",
        "app/workspace/[workspaceId]/administration/page.tsx": "feature.administration.iean.access",
        "app/workspace/[workspaceId]/administration/participants/page.tsx": "feature.administration.iean.access",
        "app/workspace/[workspaceId]/administration/evidence-requests/page.tsx": "feature.administration.iean.access",
        "app/workspace/[workspaceId]/administration/evidence-requests/[requestId]/page.tsx": "feature.administration.iean.access",
    }
    for relative, key in cases.items():
        page = (frontend / relative).read_text(encoding="utf-8")
        assert "EntitlementPageGate" in page
        assert key in page
    members = (frontend / "app/workspace/[workspaceId]/members/page.tsx").read_text(encoding="utf-8")
    assert "feature.administration.members.invite" in members
    roles = (frontend / "app/workspace/[workspaceId]/roles/page.tsx").read_text(encoding="utf-8")
    assert "commercial_role_model" in roles
    context_api = _read("app/api/routes/workspace_settings_v2.py")
    context_block = context_api.split("def read_workspace_time_context", 1)[1].split("@router.patch", 1)[0]
    assert "require_v2_workspace_access" in context_block
    assert "feature.administration.page.settings.access" not in context_block


def test_billing_portal_uses_actor_billing_read_capability_before_paid_plan_projection():
    source = _read("app/api/routes/entitlements_v2.py")
    decision = source.split("def get_page_access_entitlement_decision", 1)[1]
    mapping_check = decision.index("require_validated_resource_mapping")
    billing_exception = decision.index('if entitlement_key == "feature.administration.page.billings.access":')
    capability_check = decision.index('require_v2_capability("billing.read")(access)', billing_exception)
    portal_return = decision.index('"reason": "billing_read_capability_authorized"', capability_check)
    paid_projection = decision.index("get_effective_entitlement_projection(db, workspace_id=workspace_id)", portal_return)
    assert mapping_check < billing_exception < capability_check < portal_return < paid_projection
    assert '"granted": True' in decision[portal_return - 180:portal_return + 180]


def test_public_pricing_operational_status_and_checkout_mutation_share_release_gate():
    config = _read("app/core/config.py")
    route = _read("app/api/routes/billing_v2.py")
    readiness = _read("app/services/billing_v2/readiness.py")
    assert "TTL_BILLING_PUBLIC_PRICING_OPERATIONAL: bool = False" in config
    assert "checkout_enabled" in route
    assert "commercial_status" in route
    assert "_checkout_activation_ready(rows)" in route
    checkout = route.split("def create_checkout_request", 1)[1].split('@router.get("/workspaces/{workspace_id}/checkout/', 1)[0]
    assert "_ensure_checkout_activation_ready(list_purchasable_prices(db))" in checkout
    assert "public_pricing_operational_attested" in readiness
    assert "entitlements_v2_enabled" in readiness
    assert "usage_metering_v2_enabled" in readiness
    assert "billing_processor_enabled" in readiness
    assert "sandbox-api.paddle.com" in _read("app/core/config.py")
