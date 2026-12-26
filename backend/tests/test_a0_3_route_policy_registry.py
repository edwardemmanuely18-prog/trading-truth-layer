from __future__ import annotations

import pytest

from app.services.authorization_v2.route_policy_registry import (
    ROUTE_POLICY_REGISTRY,
    ROUTE_INVENTORY,
    ROUTE_INVENTORY_SUMMARY,
    get_route_policy,
)
from app.services.authorization_v2.page_access_registry import (
    PAGE_ACCESS_REGISTRY,
    PAGE_ACCESS_INVENTORY_SUMMARY,
    get_page_access_policy,
    resolve_page_access_policy,
)
from app.services.authorization_v2.member_access_resolver import MemberDomainAccessError
from app.api.route_policy_dependencies import (
    enforce_route_policy_effective_access,
    require_route_policy,
)

from pathlib import Path
import ast
import json

BACKEND_ROOT = Path(__file__).resolve().parents[1]


class _Access:
    def __init__(self, domain_access, elevated_actions=()):
        self.domain_access = domain_access
        self.elevated_actions = frozenset(elevated_actions)


def test_route_policy_registry_is_unique_and_bound_to_inventory():
    assert len(ROUTE_POLICY_REGISTRY) == 117
    all_bound = set()
    for policy_id, policy in ROUTE_POLICY_REGISTRY.items():
        assert policy.policy_id == policy_id
        assert policy.scope_kind == "workspace"
        assert policy.route_ids
        assert len(policy.route_ids) == len(set(policy.route_ids))
        assert not (set(policy.route_ids) & all_bound)
        all_bound.update(policy.route_ids)
    identity_decision_policy = get_route_policy("ptl.entity_discovery.decisions.submit")
    assert identity_decision_policy.domain.value == "public_trust_layer"
    assert identity_decision_policy.minimum_level.value == "operating"
    assert identity_decision_policy.elevated_action.value == "approve"
    identity_read_policy = get_route_policy("ptl.entity_discovery.candidates.read")
    assert identity_read_policy.domain.value == "public_trust_layer"
    assert identity_read_policy.minimum_level.value == "read_only"
    inventory_policy_ids = {row["policy_id"] for row in ROUTE_INVENTORY if row.get("policy_id")}
    inventory_policy_route_ids = {row["route_id"] for row in ROUTE_INVENTORY if row.get("policy_id")}
    assert inventory_policy_ids == set(ROUTE_POLICY_REGISTRY)
    assert all_bound == inventory_policy_route_ids
    shared_provider_policy = get_route_policy("workspace.provider_connections.verify.manage")
    assert len(shared_provider_policy.route_ids) == 19
    assert set(shared_provider_policy.route_ids) == {
        row["route_id"] for row in ROUTE_INVENTORY
        if row.get("policy_id") == "workspace.provider_connections.verify.manage"
    }


def test_native_enrollment_account_selection_reuses_existing_provider_policy():
    route_id = "POST|/api/workspaces/{workspace_id}/provider-connections/enrollments/{enrollment_id}/accounts/select|app.api.routes.provider_connections.select_provider_enrollment_account"
    rows = [row for row in ROUTE_INVENTORY if row.get("route_id") == route_id]
    assert len(rows) == 1
    row = rows[0]
    assert row["policy_id"] == "workspace.provider_connections.verify.manage"
    assert row["required_domain"] == "evidence_acquisition"
    assert row["minimum_level"] == "operating"
    assert row["coverage_status"] == "v2_route_policy_registry"
    assert "_require_workspace_operator" in row["dependencies"]
    assert "_DESKTOP_ENGINE_MANAGE" in row["dependencies"]
    assert "require_route_policy(workspace.provider_connections.verify.manage)" in row["dependencies"]

    payload = json.loads(
        (BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8")
    )
    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "native_provider_enrollment_account_selection_route_reconciliation"
    )
    assert event["added_active_routes"] == [route_id]
    assert event["policy_bindings"]["native_enrollment_account_selection"]["new_permission_grant"] is False


def test_shared_route_policy_rejects_inconsistent_access_contracts(monkeypatch):
    import app.services.authorization_v2.route_policy_registry as registry_module

    shared_policy_id = "workspace.provider_connections.verify.manage"
    original = next(
        dict(row) for row in registry_module.ROUTE_INVENTORY
        if row.get("policy_id") == shared_policy_id
    )
    conflicting = dict(original)
    conflicting["route_id"] = str(original["route_id"]) + "|negative_contract_fixture"
    conflicting["path"] = str(original["path"]) + "/negative-contract-fixture"
    conflicting["required_domain"] = "iis"
    monkeypatch.setattr(
        registry_module,
        "_ROUTE_INVENTORY",
        (*registry_module.ROUTE_INVENTORY, conflicting),
    )

    with pytest.raises(RuntimeError, match="inconsistent access contracts"):
        registry_module._build_registry()

def test_registry_inventory_covers_every_registered_endpoint_and_records_security_debt():
    assert ROUTE_INVENTORY_SUMMARY["router_registration_count"] == 65
    assert ROUTE_INVENTORY_SUMMARY["route_registration_count"] == len(ROUTE_INVENTORY)
    assert ROUTE_INVENTORY_SUMMARY["unique_method_path_count"] == len({(row["method"], row["path"]) for row in ROUTE_INVENTORY})
    b3_routes = [
        row for row in ROUTE_INVENTORY
        if row.get("module") == "app.api.routes.ptl_entity_discovery_v2"
        and row.get("endpoint") in {
            "get_ptl_entity_discovery_candidate_decisions",
            "post_ptl_entity_discovery_candidate_decision",
        }
    ]
    assert len(b3_routes) == 2

    # PTL-P01 adds read-only Account candidate discovery and a dedicated
    # Account subject creation operation. Both reuse existing PTL policies;
    # creation remains blocked pending its distinct commercial operation map.
    ptl_account_routes = [
        row for row in ROUTE_INVENTORY
        if row.get("endpoint") in {"get_ptl_account_subject_candidates", "post_ptl_account_subject"}
    ]
    assert len(ptl_account_routes) == 2
    account_candidates = next(row for row in ptl_account_routes if row["method"] == "GET")
    assert account_candidates["policy_id"] == "ptl.subjects.list"
    assert account_candidates["minimum_level"] == "read_only"
    assert account_candidates["coverage_status"] == "v2_route_policy_registry"
    account_create = next(row for row in ptl_account_routes if row["method"] == "POST")
    assert account_create["policy_id"] == "ptl.subjects.create"
    assert account_create["minimum_level"] == "operating"
    assert account_create["commercial_gate_status"] == "fail_closed_account_subject_creation_operation_unmapped"
    assert account_create["implementation_status"] == "fail_closed_until_approved_account_subject_operation_mapping"

    paddle_compatibility = next(
        row for row in ROUTE_INVENTORY
        if row.get("endpoint") == "receive_legacy_path_paddle_webhook"
    )
    assert paddle_compatibility["path"] == "/api/billing/webhook/paddle"
    assert paddle_compatibility["security_class"] == "provider_webhook"
    assert paddle_compatibility["lifecycle_class"] == "legacy_compatibility"
    assert paddle_compatibility["coverage_status"] == "signature_and_tenant_review_required"

    decision_post = next(row for row in b3_routes if row["method"] == "POST")
    assert decision_post["policy_id"] == "ptl.entity_discovery.decisions.submit"
    assert decision_post["required_domain"] == "public_trust_layer"
    assert decision_post["minimum_level"] == "operating"
    assert decision_post["elevated_action"] == "approve"
    decision_get = next(row for row in b3_routes if row["method"] == "GET")
    assert decision_get["policy_id"] == "ptl.entity_discovery.candidates.read"
    assert decision_get["minimum_level"] == "read_only"
    iis_rows = [row for row in ROUTE_INVENTORY if row.get("module") == "app.api.routes.investigation_center_v2"]
    assert len(iis_rows) == 155
    assert any(row.get("endpoint") == "reconcile_authority_approver_authorization" for row in iis_rows)
    route_ids = [row["route_id"] for row in ROUTE_INVENTORY]
    assert len(route_ids) == len(set(route_ids))
    assert sum(row["coverage_status"] == "v2_route_policy_registry" for row in ROUTE_INVENTORY) == 174
    dashboard_v2_rows = [row for row in ROUTE_INVENTORY if row.get("route_id") == "GET|/api/workspaces/{workspace_id}/dashboard/v2/overview|app.api.routes.dashboard_v2.get_institutional_overview_v2"]
    assert len(dashboard_v2_rows) == 1
    assert dashboard_v2_rows[0]["policy_id"] == "workspace.dashboard.read"
    assert dashboard_v2_rows[0]["required_domain"] == "dashboard"
    assert dashboard_v2_rows[0]["minimum_level"] == "read_only"
    assert dashboard_v2_rows[0]["coverage_status"] == "v2_route_policy_registry"
    assert dashboard_v2_rows[0]["lifecycle_class"] == "canonical_v2"

    market_context_id = "GET|/api/workspaces/{workspace_id}/dashboard/v2/market-environment-context|app.api.routes.dashboard_v2.get_market_environment_context_v2"
    market_context_rows = [row for row in ROUTE_INVENTORY if row.get("route_id") == market_context_id]
    assert len(market_context_rows) == 1
    assert market_context_rows[0]["policy_id"] == "workspace.dashboard.read"
    assert market_context_rows[0]["minimum_level"] == "read_only"

    iis_oversight_id = "GET|/api/workspaces/{workspace_id}/dashboard/v2/investigation-action-oversight|app.api.routes.dashboard_v2.get_investigation_action_oversight_v2"
    iis_oversight_rows = [row for row in ROUTE_INVENTORY if row.get("route_id") == iis_oversight_id]
    assert len(iis_oversight_rows) == 1
    assert iis_oversight_rows[0]["policy_id"] == "workspace.dashboard.read"
    assert iis_oversight_rows[0]["minimum_level"] == "read_only"
    assert "_IIS_READ" in iis_oversight_rows[0]["dependencies"]
    for row in (item for item in ROUTE_INVENTORY if item.get("policy_id")):
        policy_id = row["policy_id"]
        dependencies = set(row.get("dependencies", ()))
        # FastAPI records the callable name for a dependency returned by
        # require_route_policy(). The PTL route modules bind policies through
        # this named factory dependency; older route modules retain the
        # explicit factory-expression representation in the inventory.
        accepted_bindings = {
            f"require_route_policy({policy_id})",
            "require_route_policy_" + policy_id.replace(".", "_"),
        }
        observed_bindings = dependencies.intersection(accepted_bindings)
        assert len(observed_bindings) == 1, (
            row["route_id"], policy_id, sorted(dependencies), sorted(accepted_bindings)
        )
    assert sum(row["coverage_status"] == "existing_v2_dependency_review" for row in ROUTE_INVENTORY) == 121
    assert sum(row["coverage_status"] == "v2_dependency_alias_resolved_review_required" for row in ROUTE_INVENTORY) == 171
    assert sum(row.get("lifecycle_class") == "legacy_compatibility" for row in ROUTE_INVENTORY) == 7
    inventory_payload = json.loads(
        (BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8")
    )
    ptl_p01_reconciliation = next(
        event for event in reversed(inventory_payload["reconciliation_history"])
        if event.get("change") == "ptl_p01_account_subject_foundation_route_reconciliation"
    )
    assert set(ptl_p01_reconciliation["added_active_routes"]) == {
        row["route_id"] for row in ptl_account_routes
    }
    assert sum(row["coverage_status"] == "account_session_guard_verified" for row in ROUTE_INVENTORY) == 8
    assert sum(row["coverage_status"] == "authenticated_user_bootstrap_identity_verified" for row in ROUTE_INVENTORY) == 1
    assert sum(row.get("commercial_gate_status") == "workspace_quota_and_billing_account_lifecycle_pending_acceptance" for row in ROUTE_INVENTORY) == 2
    assert sum(row["coverage_status"] == "v2_guard_resource_scope_review_required" for row in ROUTE_INVENTORY) == 0
    # The IIS assignment write routes now carry the investigation-scoped manage
    # capability alias and retain their service-owned case authorization gate.
    # All 155 dependency-alias routes remain security review debt pending their
    # respective scope/concurrency acceptance; the surface is not globally ready.
    assert sum(
        row["coverage_status"] not in {
            "v2_route_policy_registry",
            "existing_v2_dependency_review",
            "account_session_guard_verified",
            "authenticated_user_bootstrap_identity_verified",
            "legacy_compatibility_exempt",
            # This one PTL recipient-content route has a separately validated
            # public-bearer contract and is counted by the dedicated bearer
            # contract check, not as unresolved security-review debt.
            "public_bearer_contract_verified",
        }
        for row in ROUTE_INVENTORY
    ) == 427  # Includes four connector-identity routes under explicit security review.


def test_workspace_settings_routes_are_accounted_for_without_rewriting_their_current_rollout_status():
    settings = [
        row for row in ROUTE_INVENTORY
        if row.get("module") == "app.api.routes.workspace_settings_v2"
    ]
    assert len(settings) == 16
    by_method_path = {(row["method"], row["path"]): row for row in settings}
    overview = by_method_path[("GET", "/api/workspaces/{workspace_id}/settings/v2/overview")]
    identity = by_method_path[("PATCH", "/api/workspaces/{workspace_id}/settings/v2/identity")]
    regional = by_method_path[("PATCH", "/api/workspaces/{workspace_id}/settings/v2/regional")]
    context = by_method_path[("GET", "/api/workspaces/{workspace_id}/settings/v2/context")]
    audit = by_method_path[("GET", "/api/workspaces/{workspace_id}/settings/v2/audit")]
    institutional_profile_read = by_method_path[("GET", "/api/workspaces/{workspace_id}/settings/v2/institutional-profile")]
    institutional_profile_manage = by_method_path[("PATCH", "/api/workspaces/{workspace_id}/settings/v2/institutional-profile")]
    assert overview["required_domain"] == identity["required_domain"] == regional["required_domain"] == "administration"
    assert overview["minimum_level"] == "read_only"
    assert identity["minimum_level"] == regional["minimum_level"] == "operating"
    assert audit["minimum_level"] == institutional_profile_read["minimum_level"] == "read_only"
    assert institutional_profile_manage["minimum_level"] == "operating"
    gated_settings = (overview, identity, regional, audit, institutional_profile_read, institutional_profile_manage)
    assert all(row["coverage_status"] == "administration_commercial_entitlement_integration_pending_acceptance" for row in gated_settings)
    assert all(row["commercial_entitlement_key"] == "feature.administration.page.settings.access" for row in gated_settings)
    assert context["coverage_status"] == "active_member_minimal_time_context"
    assert context["commercial_gate_status"] == "not_applicable_active_member_time_context"
    assert all(row["policy_id"] is None for row in settings)
    dg_routes = [row for row in settings if "/data-governance" in row["path"]]
    assert len(dg_routes) == 9
    assert all(row["coverage_status"] == "administration_settings_data_governance_acceptance_pending" for row in dg_routes)
    assert all(row["required_domain"] == "administration" for row in dg_routes)
    assert all(row["commercial_entitlement_key"] == "feature.administration.page.settings.access" for row in dg_routes)
    assert all(row["minimum_level"] == ("read_only" if row["method"] == "GET" else "operating") for row in dg_routes)


def test_known_duplicate_route_pairs_are_recorded():
    from collections import Counter
    counts = Counter((row["method"], row["path"]) for row in ROUTE_INVENTORY)
    duplicates = {key for key, count in counts.items() if count > 1}
    assert duplicates == {
        ("GET", "/health"),
        ("GET", "/api/workspaces/{workspace_id}/dashboard"),
        ("GET", "/api/workspaces/{workspace_id}/governance"),
        ("GET", "/api/public/claims"),
    }



def test_all_migrated_route_functions_attach_their_registered_policy_dependency():
    expected = {
        row["route_id"].split("|")[-1]: row["policy_id"]
        for row in ROUTE_INVENTORY if row.get("policy_id")
    }
    paths = {
        "app.api.routes.workspaces": BACKEND_ROOT / "app/api/routes/workspaces.py",
        "app.api.routes.trades": BACKEND_ROOT / "app/api/routes/trades.py",
        "app.api.routes.imports": BACKEND_ROOT / "app/api/routes/imports.py",
        "app.api.routes.iec_claim_acquisition": BACKEND_ROOT / "app/api/routes/iec_claim_acquisition.py",
        "app.api.routes.iec_general_acquisition": BACKEND_ROOT / "app/api/routes/iec_general_acquisition.py",
        "app.api.routes.provider_connections": BACKEND_ROOT / "app/api/routes/provider_connections.py",
        "app.api.routes.public_trust_layer_v2": BACKEND_ROOT / "app/api/routes/public_trust_layer_v2.py",
        "app.api.routes.ptl_governance_v2": BACKEND_ROOT / "app/api/routes/ptl_governance_v2.py",
        "app.api.routes.ptl_report_publication_v2": BACKEND_ROOT / "app/api/routes/ptl_report_publication_v2.py",
        "app.api.routes.institutional_profile_intelligence_v2": BACKEND_ROOT / "app/api/routes/institutional_profile_intelligence_v2.py",
        "app.api.routes.ptl_entity_discovery_v2": BACKEND_ROOT / "app/api/routes/ptl_entity_discovery_v2.py",
        "app.api.routes.artifact_integrity_assurance_v2": BACKEND_ROOT / "app/api/routes/artifact_integrity_assurance_v2.py",
        "app.api.routes.dashboard_v2": BACKEND_ROOT / "app/api/routes/dashboard_v2.py",
    }
    observed = set()
    for module, path in paths.items():
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(path))
        policy_aliases = {}
        if module in {
            "app.api.routes.artifact_integrity_assurance_v2",
            "app.api.routes.dashboard_v2",
            "app.api.routes.institutional_profile_intelligence_v2",
        }:
            for item in tree.body:
                if not isinstance(item, ast.Assign) or not isinstance(item.value, ast.Call):
                    continue
                if not isinstance(item.value.func, ast.Name) or item.value.func.id != "require_route_policy":
                    continue
                if not item.value.args or not isinstance(item.value.args[0], ast.Constant):
                    continue
                for target in item.targets:
                    if isinstance(target, ast.Name):
                        policy_aliases[target.id] = item.value.args[0].value
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            route_key = f"{module}.{node.name}"
            policy_id = expected.get(route_key)
            if not policy_id:
                continue
            defaults = [*node.args.defaults, *[x for x in node.args.kw_defaults if x is not None]]
            rendered = " ".join(ast.unparse(item) for item in defaults)
            if module in {
                "app.api.routes.artifact_integrity_assurance_v2",
                "app.api.routes.dashboard_v2",
                "app.api.routes.institutional_profile_intelligence_v2",
            }:
                alias = next((name for name, bound_policy in policy_aliases.items() if bound_policy == policy_id), None)
                assert alias is not None and alias in rendered, (route_key, policy_id, rendered)
            else:
                assert "require_route_policy" in rendered, route_key
                assert policy_id in rendered, (route_key, rendered)
            if policy_id.startswith("iec."):
                assert "EVIDENCE_ACQUISITION_MANAGE" in rendered, (route_key, rendered)
            observed.add(route_key)
    assert observed == set(expected)

def test_route_policy_dependency_factory_rejects_unregistered_policy():
    with pytest.raises(ValueError):
        require_route_policy("not.registered")


def test_route_policy_dependency_is_named_and_resolves_registered_policy():
    dep = require_route_policy("trades.create")
    assert dep.__name__ == "require_route_policy_trades_create"


def test_route_policy_enforces_minimum_domain_access():
    policy = get_route_policy("trades.create")
    allowed = _Access({"evidence_registry": "operating"})
    enforce_route_policy_effective_access(allowed, policy)
    denied = _Access({"evidence_registry": "read_only"})
    with pytest.raises(MemberDomainAccessError):
        enforce_route_policy_effective_access(denied, policy)


def test_page_access_registry_covers_all_170_frontend_pages():
    assert PAGE_ACCESS_INVENTORY_SUMMARY["page_count"] == 170
    assert len(PAGE_ACCESS_REGISTRY) == 170
    assert PAGE_ACCESS_INVENTORY_SUMMARY["workspace_pages"] == 127
    assert PAGE_ACCESS_INVENTORY_SUMMARY["public_pages"] == 13
    for page in PAGE_ACCESS_REGISTRY.values():
        if page.access_class == "workspace":
            assert page.requires_workspace is True
            assert page.domain is not None
            assert page.minimum_level == "read_only"


def test_page_access_resolver_supports_dynamic_route_segments():
    policy = resolve_page_access_policy("/workspace/13/institutional-investigation-v2/cases/412/findings-conclusions")
    assert policy is not None
    assert policy.domain == "iis"
    assert policy.resource_scope == "investigation_case"
    assert resolve_page_access_policy("/not-a-registered-page") is None


def test_legacy_page_aliases_are_linked_without_using_legacy_role_fields():
    policy = get_page_access_policy("/workspace/{workspaceId}/dashboard")
    assert policy.legacy_page_id == "dashboard"
    assert policy.entitlement_key is None  # Entitlements V2 will supply the commercial gate.


def test_dashboard_v2_child_pages_have_workspace_read_only_policies():
    page_ids = (
        "/workspace/{workspaceId}/dashboard/evidence-source-coverage",
        "/workspace/{workspaceId}/dashboard/claims-verification-oversight",
        "/workspace/{workspaceId}/dashboard/trust-intelligence-assessment",
        "/workspace/{workspaceId}/dashboard/investigation-action-oversight",
        "/workspace/{workspaceId}/dashboard/market-environment-context",
        "/workspace/{workspaceId}/dashboard/operational-health-control-posture",
    )
    for page_id in page_ids:
        policy = get_page_access_policy(page_id)
        assert policy.page_id == page_id
        assert policy.access_class == "workspace"
        assert policy.domain == "dashboard"
        assert policy.minimum_level == "read_only"
        assert policy.requires_workspace is True
        assert policy.resource_scope == "workspace"
        assert policy.review_status == "mapped_workspace_page"
        assert policy.legacy_page_id is None
        assert policy.entitlement_key is None

        concrete_path = page_id.replace("{workspaceId}", "workspace-acceptance")
        resolved = resolve_page_access_policy(concrete_path)
        assert resolved == policy

def test_live_fastapi_route_graph_matches_the_source_controlled_inventory():
    # Import registers routers only. The test command must set DATABASE_URL=sqlite://;
    # it does not invoke startup handlers or connect to Neon.
    import json
    from app.main import app
    from app.services.authorization_v2.route_coverage_validator import (
        collect_fastapi_route_records,
        validate_route_coverage,
    )

    report = validate_route_coverage(app)
    if report.missing_from_inventory:
        actual = {row["route_id"]: row for row in collect_fastapi_route_records(app)}
        print("BATCH_D_MISSING_ROUTE_RECORDS=" + json.dumps(
            [actual[route_id] for route_id in report.missing_from_inventory],
            default=str,
            sort_keys=True,
        ))
    if report.stale_inventory_entries:
        print("BATCH_D_STALE_ROUTE_IDS=" + "|".join(report.stale_inventory_entries))
    assert report.coverage_complete, report.as_dict()
    assert report.inventory_route_count == len(ROUTE_INVENTORY)
    assert report.discovered_route_count == len(ROUTE_INVENTORY)
    assert len(report.duplicate_method_paths) == 4  # physical legacy collisions remain visible
    assert len(report.legacy_duplicate_exemptions) == 4
    assert report.unresolved_duplicate_method_paths == ()
    assert report.policy_enforced_route_count == 174
    # Six cTrader OAuth operations share their existing policy; the two IIS
    # report operations remain independently measured as capability-alias routes.
    # These coverage counters do not imply authorization readiness.
    # The IIS case-events route is inventoried with its existing analysis-read dependency alias.
    # Market Environment Context reuses the Dashboard policy and Market Environment
    # overview entitlement gate. IIS Action Oversight retains _IIS_READ and the
    # purpose-bound case authorization service. Neither adds a new route-policy grant.
    # WLC lifecycle routes remain policy-registry coverage, not dependency-alias guards.
    assert report.existing_v2_guard_route_count == 292
    assert report.v2_dependency_alias_route_count == 171
    assert report.dependency_alias_bindings_missing == ()
    assert report.account_session_guard_route_count == 8
    assert report.authenticated_user_bootstrap_route_count == 1
    assert report.authenticated_user_bootstrap_bindings_missing == ()
    assert report.commercial_gate_pending_route_count == 2
    assert report.resource_scope_review_required_count == 0
    assert report.policy_bindings_missing == ()
    assert report.legacy_compatibility_route_count == 7
    assert report.security_review_required_count == 425
    assert report.platform_owner_guard_route_count == 1
    assert report.platform_owner_guard_bindings_missing == ()
    assert report.public_verification_access_gate_route_count == 2
    assert report.public_verification_access_gate_bindings_missing == ()
    assert report.authorization_ready is False
    with pytest.raises(RuntimeError):
        validate_route_coverage(app, require_authorization_ready=True)


def test_reconciled_inventory_preserves_retired_v1_routes_and_adds_live_routes():
    import json
    inventory_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    payload = json.loads(inventory_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 2
    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})
    assert payload["retired_route_count"] == 19
    assert len(payload["retired_routes"]) == 19
    active_ids = {row["route_id"] for row in payload["routes"]}
    retired_ids = {row["route_id"] for row in payload["retired_routes"]}
    assert len(active_ids) == len(payload["routes"])
    assert len(retired_ids) == 19
    assert not (active_ids & retired_ids)
    assert sum(row["module"] == "app.api.routes.billing" for row in payload["retired_routes"]) == 15
    import_center_v1_ids = {
        "GET|/api/workspaces/{workspace_id}/import-center/v2/artifacts/{artifact_id}|app.api.routes.import_center_v2.get_imported_artifact",
        "GET|/api/workspaces/{workspace_id}/import-center/v2/artifacts|app.api.routes.import_center_v2.list_imported_artifacts",
        "POST|/api/workspaces/{workspace_id}/import-center/v2/acquire|app.api.routes.import_center_v2.acquire_imported_artifact",
    }
    assert {row["route_id"] for row in payload["retired_routes"] if row["module"] == "app.api.routes.import_center_v2"} == import_center_v1_ids
    assert not (active_ids & import_center_v1_ids)
    original_reconciliation = next(
        event for event in payload["reconciliation_history"]
        if event.get("change") == "live_route_graph_reconciliation"
    )
    added = set(original_reconciliation["added_active_routes"])
    assert len(added) == 16
    assert added <= active_ids
    dsh01h_event = next(
        event for event in payload["reconciliation_history"]
        if event.get("change") == "dsh_01h_dashboard_v2_and_iis_commencement_route_inventory_reconciliation"
    )
    assert dsh01h_event["change"] == "dsh_01h_dashboard_v2_and_iis_commencement_route_inventory_reconciliation"
    assert set(dsh01h_event["added_active_routes"]) == {
        "GET|/api/workspaces/{workspace_id}/dashboard/v2/overview|app.api.routes.dashboard_v2.get_institutional_overview_v2",
        "POST|/api/workspaces/{workspace_id}/investigations/v2/cases/{investigation_id}/planning/workplans/{version_number}/commence|app.api.routes.investigation_center_v2.commence_case_investigation",
    }
    assert dsh01h_event["preexisting_inventory_baseline_delta"]["actual_active_row_count_before"] == 652
    assert dsh01h_event["preexisting_inventory_baseline_delta"]["treatment"].startswith("preserved_existing_row")
    assert payload["route_registration_count"] == len(active_ids) == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})



def test_members_v2_ptl_self_elevated_permission_routes_are_inventoried_under_existing_workspace_guard():
    import json
    inventory_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    payload = json.loads(inventory_path.read_text(encoding="utf-8"))
    rows = [
        row for row in payload["routes"]
        if row.get("module") == "app.api.routes.members_v2"
        and row.get("endpoint") in {
            "get_self_ptl_approval_status_v2",
            "request_self_ptl_approval_v2",
        }
    ]
    assert len(rows) == 2
    expected = {
        ("GET", "get_self_ptl_approval_status_v2"),
        ("POST", "request_self_ptl_approval_v2"),
    }
    assert {(row["method"], row["endpoint"]) for row in rows} == expected
    required_dependencies = {
        "get_current_user",
        "get_db",
        "get_v2_workspace_authorization",
        "require_v2_domain_public_trust_layer_operating",
    }
    for row in rows:
        assert row["path"] == "/api/workspaces/{workspace_id}/members/me/elevated-permissions"
        assert row["policy_id"] is None
        assert row["required_domain"] == "public_trust_layer"
        assert row["minimum_level"] == "operating"
        assert row["security_class"] == "workspace_user"
        assert row["coverage_status"] == "existing_v2_dependency_review"
        assert required_dependencies.issubset(set(row["dependencies"]))
        assert row["route_id"] in {"GET|/api/workspaces/{workspace_id}/members/me/elevated-permissions|app.api.routes.members_v2.get_self_ptl_approval_status_v2", "POST|/api/workspaces/{workspace_id}/members/me/elevated-permissions|app.api.routes.members_v2.request_self_ptl_approval_v2"}
    assert payload["router_registration_count"] == 65
    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})
    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "members_v2_ptl_self_elevated_permission_route_inventory_reconciliation"
    )
    assert event["change"] == "members_v2_ptl_self_elevated_permission_route_inventory_reconciliation"
    assert set(event["added_active_routes"]) == {"GET|/api/workspaces/{workspace_id}/members/me/elevated-permissions|app.api.routes.members_v2.get_self_ptl_approval_status_v2", "POST|/api/workspaces/{workspace_id}/members/me/elevated-permissions|app.api.routes.members_v2.request_self_ptl_approval_v2"}
    assert event["policy_bindings"]["formal_route_policy_added"] is False


def test_iis_handlers_attach_the_predeclared_operation_capability_aliases():
    import ast
    inventory_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    route_path = BACKEND_ROOT / "app/api/routes/investigation_center_v2.py"
    payload = json.loads(inventory_path.read_text(encoding="utf-8"))
    tree = ast.parse(route_path.read_text(encoding="utf-8"), filename=str(route_path))
    functions = {
        node.name: node
        for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }
    candidates = [
        row for row in payload["routes"]
        if row.get("module") == "app.api.routes.investigation_center_v2"
        and row.get("dependency_aliases")
    ]
    assert len(candidates) == 155
    # Every IIS operation now has an inventoried Authorization V2 alias.
    unaliased = [
        row for row in payload["routes"]
        if row.get("module") == "app.api.routes.investigation_center_v2"
        and not row.get("dependency_aliases")
    ]
    assert unaliased == []

    # The scoped Derived Artifact approval-access context and request endpoints
    # are the two additional routes counted by the live V2 guard graph. Keep
    # their exact domain/resource aliases and case-access requirement explicit.
    approval_access_endpoints = {
        "get_derived_artifact_approval_access_context",
        "request_derived_artifact_approval_access",
    }
    approval_access_rows = {
        row["endpoint"]: row
        for row in candidates
        if row.get("endpoint") in approval_access_endpoints
    }
    assert set(approval_access_rows) == approval_access_endpoints

    # The previously omitted, already-mounted case-events handler is read-only
    # and retains the established analysis-read dependency and case-access gate.
    case_events_rows = [row for row in candidates if row.get("endpoint") == "list_iis_case_events"]
    assert len(case_events_rows) == 1
    case_events = case_events_rows[0]
    assert case_events["method"] == "GET"
    assert case_events["path"].endswith("/case-events")
    assert case_events["dependency_aliases"] == ["_IIS_ANALYSIS_READ"]
    assert case_events["minimum_level"] == "read_only"
    assert case_events["case_access_policy_required"] is True

    # Final finding/conclusion decisions intentionally use the IIS base read
    # domain guard plus feature entitlements; the service owns the exact-case
    # APPROVER assignment. Do not replace this with independent-review or
    # workspace-wide IIS approve authority.
    final_decision_endpoints = {"decide_iis_finding", "decide_iis_conclusion"}
    final_decision_rows = {
        row["endpoint"]: row for row in candidates
        if row.get("endpoint") in final_decision_endpoints
    }
    assert set(final_decision_rows) == final_decision_endpoints
    for row in final_decision_rows.values():
        assert row["dependency_aliases"] == ["_IIS_FINDING_APPROVAL_ACCESS"]
        assert row["resolved_dependency_names"] == ["require_v2_domain_iis_read_only"]
        assert row["minimum_level"] == "read_only"
        assert row["case_access_policy_required"] is True
        assert row["case_access_enforcement"] == "service_owned_case_gate"
        assert row["case_access_role"] == "APPROVER"
        assert row["case_access_service"] == "FindingReviewService"
        assert row["policy_id"] is None
        assert row.get("elevated_action") is None

    finding_approval_alias = payload["dependency_aliases"]["_IIS_FINDING_APPROVAL_ACCESS"]
    assert finding_approval_alias["factory"] == "require_v2_domain_access"
    assert finding_approval_alias["factory_arguments"] == ["iis", "read_only"]
    assert finding_approval_alias["runtime_dependency_name"] == "require_v2_domain_iis_read_only"
    assert finding_approval_alias["composition_factory"] == "_iis_route_access"
    assert finding_approval_alias["required_entitlement_symbols"] == [
        "FEATURE_IIS_ACCESS",
        "FEATURE_IIS_ADVANCED_ANALYSIS",
        "FEATURE_IIS_CASE_REVIEW",
    ]
    assert finding_approval_alias["case_access_service"] == "FindingReviewService"
    assert finding_approval_alias["case_access_role"] == "APPROVER"
    assert finding_approval_alias["workspace_elevated_action_required"] is False
    assert finding_approval_alias["independent_analysis_review_capability_required"] is False
    for row in approval_access_rows.values():
        assert row["path"].endswith("/evidence/derived-artifact-approval-access")
        assert row["dependency_aliases"] == [
            "_IIS_DERIVED_EVIDENCE_REQUEST",
            "_IIS_DERIVED_EVIDENCE_RESOURCE_BASE",
        ]
        assert row["resolved_dependency_names"] == [
            "require_v2_domain_iis_read_only",
            "require_v2_resource_iis_read_only",
        ]
        assert row["case_access_policy_required"] is True
        assert row["security_class"] == "v2_dependency_alias_review_required"
        assert row["coverage_status"] == "v2_dependency_alias_resolved_review_required"

    assignment_write_endpoints = {
        "preflight_case_member_assignment", "assign_case_member", "revoke_case_assignment"
    }
    assignment_rows = {row["endpoint"]: row for row in candidates if row.get("endpoint") in assignment_write_endpoints}
    assert set(assignment_rows) == assignment_write_endpoints
    for row in assignment_rows.values():
        assert row["dependency_aliases"] == ["_IIS_BASE_ACCESS", "_IIS_ASSIGNMENT_MANAGE"]
        assert row["case_access_enforcement"] == "service_owned_case_gate"
        assert row["case_access_review_status"] == "service_body_static_controls_reviewed_live_postgres_concurrency_not_tested"
    commencement_rows = [row for row in candidates if row.get("endpoint") == "commence_case_investigation"]
    assert len(commencement_rows) == 1
    commencement = commencement_rows[0]
    assert commencement["method"] == "POST"
    assert commencement["dependency_aliases"] == ["_IIS_BASE_ACCESS", "_IIS_ASSIGNMENT_MANAGE"]
    assert commencement["dependency_scope"] == "mixed"
    assert commencement["case_access_policy_required"] is True
    assert commencement["policy_id"] is None
    assert commencement["security_class"] == "v2_dependency_alias_review_required"
    assert commencement["coverage_status"] == "v2_dependency_alias_resolved_review_required"
    for row in candidates:
        node = functions[row["endpoint"]]
        expected = row["dependency_aliases"]
        defaults = [*node.args.defaults, *[x for x in node.args.kw_defaults if x is not None]]
        rendered = " ".join(ast.unparse(item) for item in defaults)
        for alias in expected:
            assert f"Depends({alias})" in rendered, (row["endpoint"], alias, rendered)
        if row["endpoint"] in {
            "declare_case_conflict", "review_case_conflict", "create_evidence_requirement",
            "assess_evidence_requirement", "link_canonical_registry_evidence",
            "prepare_iec_evidence_acquisition", "mark_iec_evidence_acquisition_submitted",
            "reconcile_iec_evidence_result", "create_evidence_preservation_record",
            "update_evidence_preservation_status", "verify_evidence_preservation",
            "create_derived_artifact_registration_request",
            "approve_derived_artifact_registration_request",
            "reconcile_derived_artifact_registration", "correlate_iec_evidence_response",
            "get_derived_artifact_registration_context",
        }:
            assert "Depends(_IIS_BASE_ACCESS)" in rendered, (row["endpoint"], rendered)


def test_reconciled_route_registry_remains_covered_but_not_authorization_ready():
    from app.main import app
    from app.services.authorization_v2.route_coverage_validator import validate_route_coverage
    report = validate_route_coverage(app)
    assert report.coverage_complete
    assert report.missing_from_inventory == ()
    assert report.stale_inventory_entries == ()
    assert report.dependency_alias_bindings_missing == ()
    assert report.policy_bindings_missing == ()
    assert report.security_review_required_count == 425
    assert report.authorization_ready is False


def test_provider_connections_operations_are_policy_bound_and_deletion_is_governed():
    provider_rows = [
        row for row in ROUTE_INVENTORY
        if row.get("module") == "app.api.routes.provider_connections"
    ]
    assert len(provider_rows) == 33
    assert all(row["policy_id"] for row in provider_rows)
    assert all(row["coverage_status"] == "v2_route_policy_registry" for row in provider_rows)
    assert len({row["policy_id"] for row in provider_rows}) == 15
    oauth_rows = [row for row in provider_rows if "/ctrader/oauth/" in row["path"]]
    assert len(oauth_rows) == 6
    assert {row["policy_id"] for row in oauth_rows} == {"workspace.provider_connections.verify.manage"}
    assert all(row["required_domain"] == "evidence_acquisition" for row in oauth_rows)
    assert all(row["minimum_level"] == "operating" for row in oauth_rows)
    delete = next(row for row in provider_rows if row["method"] == "DELETE")
    assert delete["minimum_level"] == "operating"
    assert delete["policy_id"] == "workspace.provider_connections.delete.manage"
    assert delete["path"] == "/api/workspaces/{workspace_id}/provider-connections/{connection_id}"
    enrollment_rows = [item for item in provider_rows if "/enrollments" in item["path"]]
    assert len(enrollment_rows) == 13
    assert all(item["policy_id"] == "workspace.provider_connections.verify.manage" for item in enrollment_rows)
    assert all(item["coverage_status"] == "v2_route_policy_registry" for item in enrollment_rows)
    assert all(item["required_domain"] == "evidence_acquisition" for item in enrollment_rows)
    assert all(item["minimum_level"] == "operating" for item in enrollment_rows)

    connector_agent_rows = [
        item for item in ROUTE_INVENTORY
        if item.get("module") == "app.api.routes.provider_connector_agent"
    ]
    assert len(connector_agent_rows) == 4
    assert all(item["policy_id"] is None for item in connector_agent_rows)
    assert all(item["coverage_status"] == "connector_identity_security_review_required" for item in connector_agent_rows)
    assert {item["security_class"] for item in connector_agent_rows} == {
        "connector_pairing_challenge",
        "connector_token_bearer",
    }



def test_windows_agent_provider_enrollment_bridge_routes_remain_bearer_scoped_security_review_debt():
    expected = {
        "GET|/api/ttl-windows-agent/v1/agents/{agent_id}/provider-enrollments|app.api.routes.ttl_windows_agent_v1.list_agent_provider_enrollments",
        "POST|/api/ttl-windows-agent/v1/agents/{agent_id}/provider-enrollments/{enrollment_id}/connector|app.api.routes.ttl_windows_agent_v1.register_agent_provider_enrollment_connector",
    }
    rows = {row["route_id"]: row for row in ROUTE_INVENTORY if row.get("route_id") in expected}
    assert set(rows) == expected
    for row in rows.values():
        assert row["policy_id"] is None
        assert row["security_class"] == "agent_bearer_token"
        assert row["coverage_status"] == "external_contract_review_required"
        assert row["authorization_scope"] == "agent_identity_bearer"
        assert "get_db" in row["dependencies"]
        assert "_require_agent_bearer" in row["source_guards"]
        assert "ttl_windows_agent_authenticate_provider_enrollment_v1" in row["source_guards"]
        assert "set_rls_workspace_context" in row["source_guards"]
    register = next(row for row in rows.values() if row["method"] == "POST")
    assert "attach_connector" in register["source_guards"]
    discover = next(row for row in rows.values() if row["method"] == "GET")
    assert "list_agent_connector_enrollments" in discover["source_guards"]

    payload = json.loads(
        (BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8")
    )
    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "windows_agent_provider_enrollment_bridge_route_inventory_reconciliation"
    )
    assert set(event["added_active_routes"]) == expected
    assert event["policy_bindings"]["agent_identity_bearer"]["new_permission_grant"] is False


def test_wlc01_workspace_lifecycle_read_routes_are_registered_and_scoped():
    expected = {
        "GET|/api/workspaces/{workspace_id}/lifecycle|app.api.routes.workspaces.get_workspace_lifecycle_status",
        "GET|/api/workspaces/{workspace_id}/lifecycle/events|app.api.routes.workspaces.get_workspace_lifecycle_events",
    }
    rows = {row["route_id"]: row for row in ROUTE_INVENTORY if row.get("route_id") in expected}
    assert set(rows) == expected
    for row in rows.values():
        assert row["policy_id"] == "workspace.lifecycle.read"
        assert row["required_domain"] == "administration"
        assert row["minimum_level"] == "read_only"
        assert row["scope_kind"] == "workspace"
        assert row["coverage_status"] == "v2_route_policy_registry"
        assert row["dependencies"] == ["require_route_policy(workspace.lifecycle.read)"]

def test_iec_profile_lifecycle_routes_are_inventoried_without_new_policy_grants():
    expected = {
        "decommission_institutional_system": (
            "POST",
            "/api/workspaces/{workspace_id}/institutional-evidence-connectivity/profiles/{profile_id}/institutional-sources/{system_connection_id}/decommission",
        ),
        "retire_institutional_profile": (
            "POST",
            "/api/workspaces/{workspace_id}/institutional-evidence-connectivity/profiles/{profile_id}/retire",
        ),
    }
    rows = [
        row for row in ROUTE_INVENTORY
        if row.get("endpoint") in expected
        and row.get("module") == "app.api.routes.institutional_evidence_connectivity"
    ]
    assert len(rows) == 2
    assert {row["endpoint"] for row in rows} == set(expected)
    for row in rows:
        method, path = expected[row["endpoint"]]
        assert row["method"] == method
        assert row["path"] == path
        assert row["source_file"] == "app/api/workspace_rls_scope.py"
        assert row["policy_id"] is None
        assert row["required_domain"] == "evidence_acquisition"
        assert row["minimum_level"] == "operating"
        assert row["security_class"] == "authenticated_user"
        assert row["coverage_status"] == "legacy_authz_review_required"
        dependencies = set(row["dependencies"])
        assert {"_require_workspace_member", "_require_workspace_operator", "get_current_user", "get_db"}.issubset(dependencies)
        assert "require_v2_capability_evidence_acquisition_manage" in dependencies
        assert "history" in row["review_note"].lower()

def test_operational_health_control_posture_route_reuses_dashboard_read_policy():
    route_id = "GET|/api/workspaces/{workspace_id}/dashboard/v2/operational-health-control-posture|app.api.routes.dashboard_v2.get_operational_health_control_posture_v2"
    rows = [row for row in ROUTE_INVENTORY if row.get("route_id") == route_id]
    assert len(rows) == 1
    row = rows[0]
    assert row["method"] == "GET"
    assert row["policy_id"] == "workspace.dashboard.read"
    assert row["required_domain"] == "dashboard"
    assert row["minimum_level"] == "read_only"
    assert row["security_class"] == "workspace_user"
    assert row["coverage_status"] == "v2_route_policy_registry"
    assert row["lifecycle_class"] == "canonical_v2"
    assert row["dependencies"] == ["require_route_policy(workspace.dashboard.read)"]

    payload_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})
    assert payload["router_registration_count"] == 65
    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "dashboard_v2_operational_health_control_posture_route_reconciliation"
    )
    assert event["added_active_routes"] == [route_id]
    assert event["policy_bindings"]["operational_health_control_posture"]["formal_route_policy_added"] is False


def test_batch_d_live_route_graph_reconciliation_preserves_agent_and_entitlement_contracts():
    import json
    inventory_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    payload = json.loads(inventory_path.read_text(encoding="utf-8"))
    rows = {row["route_id"]: row for row in payload["routes"]}
    agent_bearer = {
        "GET|/api/ttl-windows-agent/v1/agents/{agent_id}/challenge|app.api.routes.ttl_windows_agent_v1.issue_agent_stream_challenge",
        "GET|/api/ttl-windows-agent/v1/agents/{agent_id}/commands/next|app.api.routes.ttl_windows_agent_v1.get_next_agent_command",
        "POST|/api/ttl-windows-agent/v1/agents/{agent_id}/commands/{command_id}/result|app.api.routes.ttl_windows_agent_v1.submit_agent_command_result",
    }
    device_code = {
        "POST|/api/ttl-windows-agent/v1/device-authorizations|app.api.routes.ttl_windows_agent_v1.begin_device_authorization",
        "POST|/api/ttl-windows-agent/v1/device-authorizations/poll|app.api.routes.ttl_windows_agent_v1.poll_device_authorization",
        "POST|/api/ttl-windows-agent/v1/pair|app.api.routes.ttl_windows_agent_v1.redeem_agent_pairing_code",
    }
    for route_id in agent_bearer:
        row = rows[route_id]
        assert row["coverage_status"] == "external_contract_review_required"
        assert row["security_class"] == "agent_bearer_token"
        assert "_require_agent_bearer" in row["source_guards"]
    for route_id in device_code:
        row = rows[route_id]
        assert row["coverage_status"] == "external_contract_review_required"
        assert row["security_class"] == "agent_device_code"
    workspace_agent = [
        row for row in payload["routes"]
        if row["module"] == "app.api.routes.ttl_windows_agent_v1"
        and row["coverage_status"] == "v2_dependency_alias_resolved_review_required"
    ]
    assert len(workspace_agent) == 10
    for row in workspace_agent:
        assert row["dependency_scope"] == "workspace"
        assert len(row["resolved_dependency_names"]) == 1
        assert row["resolved_dependency_names"][0] in row["dependencies"]
    navigation = rows["GET|/api/entitlements/v2/workspaces/{workspace_id}/navigation|app.api.routes.entitlements_v2.get_workspace_navigation_entitlements_v2"]
    assert navigation["coverage_status"] == "existing_v2_dependency_review"
    assert "get_v2_workspace_authorization" in navigation["dependencies"]
    ti_projection = rows["GET|/api/workspaces/{workspace_id}/trust-intelligence/workspace-projection|app.api.routes.trust_intelligence_v2.get_trust_intelligence_workspace_projection"]
    assert ti_projection["coverage_status"] == "existing_v2_dependency_review"
    assert ti_projection["required_entitlement_key"] == "feature.trust_intelligence.core"
    assert "require_v2_intelligence_access" in ti_projection["dependencies"]
    ti_market = rows["GET|/api/workspaces/{workspace_id}/trust-intelligence/workspace-market-context|app.api.routes.trust_intelligence_v2.get_trust_intelligence_workspace_market_context"]
    assert ti_market["coverage_status"] == "existing_v2_dependency_review"
    assert "require_v2_domain_claim_operations_read_only" in ti_market["dependencies"]
    assert "require_market_environment_claim_context_read_only" in ti_market["dependencies"]
    desktop_binding = rows["POST|/api/workspaces/{workspace_id}/provider-connections/{connection_id}/desktop-agent-binding|app.api.routes.provider_connections.bind_desktop_agent_connection"]
    assert desktop_binding["coverage_status"] == "v2_route_policy_registry"
    assert desktop_binding["policy_id"] == "workspace.provider_connections.desktop_create.manage"
    assert desktop_binding["required_domain"] == "evidence_acquisition"
    assert desktop_binding["minimum_level"] == "operating"
    assert len(payload["routes"]) == payload["route_registration_count"]
    assert payload["unique_method_path_count"] == len({(row["method"], row["path"]) for row in payload["routes"]})
    assert payload["retired_route_count"] == 19


def test_main_py_uses_only_the_canonical_api_dashboard_summary_route():
    import json

    inventory_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    payload = json.loads(inventory_path.read_text(encoding="utf-8"))
    canonical = [
        row for row in payload["routes"]
        if row["module"] == "app.api.routes.dashboard_summary"
    ]
    retired = [
        row for row in payload["retired_routes"]
        if row["route_id"] == "GET|/dashboard-summary/{workspace_id}|app.api.routes.dashboard_summary.get_dashboard_summary"
    ]

    assert len(canonical) == 1
    assert canonical[0]["path"] == "/api/dashboard-summary/{workspace_id}"
    assert len(retired) == 1
    assert retired[0]["retirement_status"] == "redundant_non_api_alias_removed_from_active_route_graph"
    assert payload["router_registration_count"] == 65
