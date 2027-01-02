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
    assert len(shared_provider_policy.route_ids) == 16
    assert set(shared_provider_policy.route_ids) == {
        row["route_id"] for row in ROUTE_INVENTORY
        if row.get("policy_id") == "workspace.provider_connections.verify.manage"
    }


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
    assert ROUTE_INVENTORY_SUMMARY["router_registration_count"] == 66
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

    # PTL-P01 exposes read-only Account candidate discovery and a dedicated
    # Account subject creation operation. Creation retains the existing actor
    # policy and Profile Foundation page gate, plus the exact operation grant.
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
    assert account_create["commercial_gate_status"] == "page_and_dedicated_account_operation_gates"
    assert account_create["implementation_status"] == "dedicated_account_subject_operation_mapped_workspace_grant_pending"
    assert account_create["additional_commercial_entitlement_key"] == "feature.public_trust.account_subject.manage"
    assert account_create["additional_commercial_resource_type"] == "operation"
    assert account_create["additional_commercial_resource_key"] == "public_trust_layer:account_subject.manage"
    assert "feature.public_trust.account_subject.manage" in account_create["service_entitlement_keys"]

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
    assert sum(row["coverage_status"] == "v2_route_policy_registry" for row in ROUTE_INVENTORY) == 199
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
    assert sum(row["coverage_status"] == "existing_v2_dependency_review" for row in ROUTE_INVENTORY) == 132
    assert sum(row["coverage_status"] == "v2_dependency_alias_resolved_review_required" for row in ROUTE_INVENTORY) == 161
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
        and not (
            row.get("coverage_status") == "platform_owner_guard_verified"
            and str(row.get("path", "")).startswith("/api/platform/owner/v1/")
        )
        for row in ROUTE_INVENTORY
    ) == 459  # Includes DG-09/DG-10, FC-P06, bridge, staff-access, PTV Settings and the signed Resend provider callback.


def test_workspace_settings_routes_are_accounted_for_without_rewriting_their_current_rollout_status():
    settings = [
        row for row in ROUTE_INVENTORY
        if row.get("module") == "app.api.routes.workspace_settings_v2"
    ]
    assert len(settings) == 40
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
    assert len(dg_routes) == 31
    assert all(row["coverage_status"] == "administration_settings_data_governance_acceptance_pending" for row in dg_routes)
    assert all(row["required_domain"] == "administration" for row in dg_routes)
    assert all(row["commercial_entitlement_key"] == "feature.administration.page.settings.access" for row in dg_routes)
    assert all(row["minimum_level"] == ("read_only" if row["method"] == "GET" else "operating") for row in dg_routes)

    archive_routes = [row for row in dg_routes if "/archives" in row["path"]]
    assert len(archive_routes) == 3
    archive_by_method_path = {(row["method"], row["path"]): row for row in archive_routes}
    archive_list = archive_by_method_path[
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/data-governance/archives")
    ]
    archive_detail = archive_by_method_path[
        ("GET", "/api/workspaces/{workspace_id}/settings/v2/data-governance/archives/{archive_id}")
    ]
    archive_create = archive_by_method_path[
        ("POST", "/api/workspaces/{workspace_id}/settings/v2/data-governance/archives")
    ]
    assert archive_list["endpoint"] == "read_workspace_record_archives"
    assert archive_detail["endpoint"] == "read_workspace_record_archive"
    assert archive_create["endpoint"] == "post_workspace_record_archive"
    assert archive_list["resolved_dependency_names"] == archive_detail["resolved_dependency_names"] == [
        "require_v2_capability_data_governance_read_and_optional_mapped_entitlement_feature_administration_page_settings_access"
    ]
    assert "get_dg_archival_artifact_integrity_runtime" in archive_create["resolved_dependency_names"]
    assert any("data_governance_retention_manage" in item for item in archive_create["resolved_dependency_names"])
    assert all(row["policy_id"] is None for row in archive_routes)
    assert all(row["coverage_status"] == "administration_settings_data_governance_acceptance_pending" for row in archive_routes)
    assert all(row["implementation_status"] == "implemented_pending_dg09_acceptance" for row in archive_routes)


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
        "app.api.routes.iec_claim_scoped_acquisition": BACKEND_ROOT / "app/api/routes/iec_claim_scoped_acquisition.py",
        "app.api.routes.iec_general_acquisition": BACKEND_ROOT / "app/api/routes/iec_general_acquisition.py",
        "app.api.routes.provider_connections": BACKEND_ROOT / "app/api/routes/provider_connections.py",
        "app.api.routes.public_trust_layer_v2": BACKEND_ROOT / "app/api/routes/public_trust_layer_v2.py",
        "app.api.routes.ptl_account_intelligence_v2": BACKEND_ROOT / "app/api/routes/ptl_account_intelligence_v2.py",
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
            "app.api.routes.ptl_account_intelligence_v2",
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
                "app.api.routes.ptl_account_intelligence_v2",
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
    if report.discovered_route_count != report.inventory_route_count:
        from collections import Counter
        actual = collect_fastapi_route_records(app)
        route_counts = Counter(
            (row["method"], row["path"], row["module"], row["endpoint"])
            for row in actual
        )
        print("ROUTE_GRAPH_DUPLICATES=" + json.dumps([
            {"method": key[0], "path": key[1], "module": key[2], "endpoint": key[3], "count": count}
            for key, count in route_counts.items() if count > 1
        ], sort_keys=True))
        print("ROUTE_GRAPH_MODULE_COUNTS=" + json.dumps({
            module: sum(1 for row in actual if row["module"] == module)
            for module in sorted({row["module"] for row in actual})
        }, sort_keys=True))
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
    assert report.policy_enforced_route_count == 199
    # Four cTrader OAuth operations share their existing policy; the two IIS
    # report operations remain independently measured as capability-alias routes.
    # These coverage counters do not imply authorization readiness.
    # The IIS case-events route is inventoried with its existing analysis-read dependency alias.
    # Market Environment Context reuses the Dashboard policy and Market Environment
    # overview entitlement gate. IIS Action Oversight retains _IIS_READ and the
    # purpose-bound case authorization service. Neither adds a new route-policy grant.
    # WLC lifecycle routes remain policy-registry coverage, not dependency-alias guards.
    assert report.existing_v2_guard_route_count == 293
    assert report.v2_dependency_alias_route_count == 161
    assert report.dependency_alias_bindings_missing == ()
    assert report.account_session_guard_route_count == 8
    assert report.authenticated_user_bootstrap_route_count == 1
    assert report.authenticated_user_bootstrap_bindings_missing == ()
    assert report.commercial_gate_pending_route_count == 2
    assert report.resource_scope_review_required_count == 0
    assert report.policy_bindings_missing == ()
    assert report.legacy_compatibility_route_count == 7
    assert report.security_review_required_count == 455
    assert report.platform_owner_guard_route_count == 8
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
    assert payload["retired_route_count"] == 43
    assert len(payload["retired_routes"]) == 43
    active_ids = {row["route_id"] for row in payload["routes"]}
    retired_ids = {row["route_id"] for row in payload["retired_routes"]}
    assert len(active_ids) == len(payload["routes"])
    assert len(retired_ids) == 43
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



def test_members_v2_generic_elevated_permission_request_is_inventoried_under_administration_guard():
    import json
    inventory_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    payload = json.loads(inventory_path.read_text(encoding="utf-8"))
    rows = [
        row for row in payload["routes"]
        if row.get("module") == "app.api.routes.members_v2"
        and row.get("endpoint") == "request_workspace_member_elevated_permission_v2"
    ]
    assert len(rows) == 1
    row = rows[0]
    assert row["method"] == "POST"
    assert row["path"] == "/api/workspaces/{workspace_id}/members/{user_id}/elevated-permissions"
    assert row["policy_id"] is None
    assert row["required_domain"] == "administration"
    assert row["minimum_level"] == "operating"
    assert row["security_class"] == "workspace_user"
    assert row["coverage_status"] == "administration_commercial_entitlement_integration_pending_acceptance"
    required_dependencies = {
        "get_db",
        "require_v2_capability_membership_manage_and_optional_mapped_entitlement_feature_administration_page_members_access",
        "require_v2_elevated_permission_administration_administer",
        "require_v2_optional_mapped_entitlement_feature_administration_members_manage",
    }
    assert required_dependencies.issubset(set(row["dependencies"]))
    assert row["route_id"] == "POST|/api/workspaces/{workspace_id}/members/{user_id}/elevated-permissions|app.api.routes.members_v2.request_workspace_member_elevated_permission_v2"

    retired = [
        item for item in payload["retired_routes"]
        if item.get("module") == "app.api.routes.members_v2"
        and item.get("path") == "/api/workspaces/{workspace_id}/members/me/elevated-permissions"
    ]
    assert {(item["method"], item["endpoint"]) for item in retired} == {
        ("GET", "get_self_ptl_approval_status_v2"),
        ("POST", "request_self_ptl_approval_v2"),
    }
    assert all(item["retirement_status"] == "replaced_by_generic_admin_managed_member_elevated_permission" for item in retired)

    assert payload["router_registration_count"] == 66
    assert payload["route_registration_count"] == len(payload["routes"])
    assert payload["unique_method_path_count"] == len({(item["method"], item["path"]) for item in payload["routes"]})
    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "members_v2_generic_elevated_permission_route_reconciliation"
    )
    assert set(event["added_active_routes"]) == {row["route_id"]}
    assert set(event["retired_active_routes"]) == {
        "GET|/api/workspaces/{workspace_id}/members/me/elevated-permissions|app.api.routes.members_v2.get_self_ptl_approval_status_v2",
        "POST|/api/workspaces/{workspace_id}/members/me/elevated-permissions|app.api.routes.members_v2.request_self_ptl_approval_v2",
    }
    assert event["policy_bindings"]["generic_member_elevated_permission"]["formal_route_policy_added"] is False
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


def test_manual_provider_authentication_reconciliation_routes_are_removed():
    from app.main import app
    from app.services.authorization_v2.route_coverage_validator import (
        collect_fastapi_route_records,
        validate_route_coverage,
    )
    live_routes = collect_fastapi_route_records(app)
    assert not any(
        "reconcile-authentication-evidence" in str(route.get("path") or "")
        for route in live_routes
    )
    report = validate_route_coverage(app)
    assert report.coverage_complete
    assert report.missing_from_inventory == ()
    assert report.stale_inventory_entries == ()
    assert report.dependency_alias_bindings_missing == ()
    assert report.policy_bindings_missing == ()
    assert report.security_review_required_count == 455
    assert report.authorization_ready is False


def test_provider_connections_operations_are_policy_bound_and_deletion_is_governed():
    provider_rows = [
        row for row in ROUTE_INVENTORY
        if row.get("module") == "app.api.routes.provider_connections"
    ]
    assert len(provider_rows) == 31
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
    assert payload["router_registration_count"] == 66
    event = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "dashboard_v2_operational_health_control_posture_route_reconciliation"
    )
    assert event["added_active_routes"] == [route_id]
    assert event["policy_bindings"]["operational_health_control_posture"]["formal_route_policy_added"] is False


def test_live_route_graph_includes_connection_scoped_mt5_bridge_and_excludes_unmounted_agent_control_plane():
    import json
    inventory_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    payload = json.loads(inventory_path.read_text(encoding="utf-8"))
    rows = payload["routes"]

    # The current live application no longer mounts the Windows Agent router.
    assert not [row for row in rows if row["module"] == "app.api.routes.ttl_windows_agent_v1"]
    retired_agent_routes = [
        row for row in payload["retired_routes"]
        if row["module"] == "app.api.routes.ttl_windows_agent_v1"
    ]
    assert len(retired_agent_routes) == 14
    assert all(row["retirement_status"] == "removed_from_active_route_graph" for row in retired_agent_routes)

    bridge = next(row for row in rows if row["route_id"] == "POST|/api/evidence-acquisition/mt5-bridge|app.api.routes.evidence_acquisition.mt5_bridge_transport")
    assert bridge["security_class"] == "connection_scoped_bearer"
    assert bridge["coverage_status"] == "external_contract_review_required"
    assert bridge["authorization_scope"] == "connection_scoped_bearer"
    assert bridge["source_guards"] == ["ttl_mt5_connection_bridge_authenticate_v1"]
    assert bridge["header_aliases"] == ["Authorization"]

    assert not [row for row in rows if row["module"] == "app.api.routes.provider_connector_agent"]
    assert not [row for row in rows if "/provider-connectors/" in row["path"]]
    assert not [
        row for row in rows
        if "/provider-connections/enrollments/" in row["path"]
        and "/connectors" in row["path"]
    ]
    assert len([
        row for row in rows
        if row["path"].endswith("/desktop-agent-binding")
        and row["module"] == "app.api.routes.provider_connections"
    ]) == 1

    ctrader_routes = [
        row for row in rows
        if row["module"] == "app.api.routes.provider_connections"
        and "/ctrader/" in row["path"]
        and "/enrollments/" in row["path"]
    ]
    assert len(ctrader_routes) == 4
    assert {row["method"] for row in ctrader_routes} == {"POST"}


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
    assert payload["router_registration_count"] == 66



def test_ptl_artifact_read_routes_do_not_require_workspace_publish_elevation():
    rows = {
        row["endpoint"]: row
        for row in ROUTE_INVENTORY
        if row.get("module") == "app.api.routes.public_trust_layer_v2"
    }

    for endpoint, policy_id in (
        ("get_ptl_artifacts", "ptl.artifacts.list"),
        ("get_ptl_artifact", "ptl.artifacts.read"),
    ):
        row = rows[endpoint]
        assert row["method"] == "GET"
        assert row["policy_id"] == policy_id
        assert row["required_domain"] == "public_trust_layer"
        assert row["minimum_level"] == "read_only"
        assert row.get("elevated_action") is None
        assert get_route_policy(policy_id).elevated_action is None

    # File distribution remains separately gated; public publication is gated
    # only by its dedicated publication operation.
    download = rows["download_ptl_artifact"]
    assert download["policy_id"] == "ptl.artifacts.download"
    assert download["elevated_action"] == "publish"
    assert get_route_policy("ptl.artifacts.download").elevated_action.value == "publish"

    publication = next(
        row for row in ROUTE_INVENTORY
        if row.get("module") == "app.api.routes.ptl_report_publication_v2"
        and row.get("endpoint") == "publish_ptl_report_publication_review"
    )
    assert publication["method"] == "POST"
    assert publication["policy_id"] == "ptl.governance.publications.publish"
    assert publication["elevated_action"] == "publish"
    assert get_route_policy("ptl.governance.publications.publish").elevated_action.value == "publish"


def test_feedback_centre_routes_are_feature_gated_and_inventoried():
    inventory = json.loads(
        (BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8")
    )
    feedback = [
        row for row in inventory["routes"]
        if row.get("module") == "app.api.routes.feedback_centre_v1"
    ]
    assert len(feedback) == 39

    customer = [row for row in feedback if row["security_class"] == "workspace_user"]
    platform = [row for row in feedback if row["authorization_scope"] == "platform_feedback_manage_grant"]
    assert len(customer) == 13
    assert len(platform) == 10
    assert all(row["coverage_status"] == "existing_v2_dependency_review" for row in customer)
    assert all(row["resolved_dependency_names"] == ["require_v2_workspace_access"] for row in customer)
    assert all(row["coverage_status"] == "auth_route_contract_review_required" for row in platform)
    p05 = [row for row in feedback if "/intelligence/" in row["path"]]
    assert len(p05) == 6
    by_path = {row["path"]: row for row in p05}
    assert by_path["/api/platform/feedback/v1/intelligence/overview"]["authorization_scope"] == "platform_feedback_analytics_grant"
    assert by_path["/api/platform/feedback/v1/intelligence/product-areas"]["authorization_scope"] == "platform_feedback_analytics_grant"
    for path in (
        "/api/platform/feedback/v1/intelligence/recurring",
        "/api/platform/feedback/v1/intelligence/assessments/run",
        "/api/platform/feedback/v1/intelligence/assessments/pending",
    ):
        assert by_path[path]["authorization_scope"] == "platform_feedback_investigate_grant"
    assert by_path["/api/platform/feedback/v1/intelligence/assessments/{assessment_id}/review"]["authorization_scope"] == "platform_feedback_investigate_grant+platform_feedback_manage_grant"
    assert all(row["coverage_status"] == "auth_route_contract_review_required" for row in p05)
    expected_operations = {
        ("GET", "/api/platform/feedback/v1/overview"),
        ("GET", "/api/platform/feedback/v1/items/{feedback_id}"),
        ("PATCH", "/api/platform/feedback/v1/items/{feedback_id}/triage"),
        ("PUT", "/api/platform/feedback/v1/items/{feedback_id}/assignment"),
        ("POST", "/api/platform/feedback/v1/items/{feedback_id}/internal-notes"),
        ("POST", "/api/platform/feedback/v1/items/{feedback_id}/responses"),
        ("POST", "/api/platform/feedback/v1/items/{feedback_id}/decisions"),
        ("POST", "/api/platform/feedback/v1/items/{feedback_id}/transitions"),
    }
    actual_operations = {(row["method"], row["path"]) for row in platform}
    assert expected_operations.issubset(actual_operations)
    notification_routes = [row for row in feedback if "/notifications" in row["path"]]
    assert len(notification_routes) == 2
    assert {row["method"] for row in notification_routes} == {"GET", "PATCH"}
    assert {row["authorization_scope"] for row in notification_routes} == {"platform_feedback_triage_grant"}
    assert inventory["route_registration_count"] == 814
    assert inventory["unique_method_path_count"] == 810


def test_fc_p06_product_improvement_routes_are_submitter_or_grant_scoped():
    inventory = json.loads(
        (BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8")
    )
    feedback = [row for row in inventory["routes"] if row.get("module") == "app.api.routes.feedback_centre_v1"]
    p06 = [row for row in feedback if "/satisfaction" in row["path"] or "/improvement-links" in row["path"]]
    assert len(p06) == 5
    by_operation = {(row["method"], row["path"]): row for row in p06}
    customer = [row for row in p06 if row["security_class"] == "workspace_user"]
    staff = [row for row in p06 if row["security_class"] == "authenticated_user"]
    assert len(customer) == 2 and len(staff) == 3
    assert all(row["resolved_dependency_names"] == ["require_v2_workspace_access"] for row in customer)
    assert all(row["coverage_status"] == "auth_route_contract_review_required" for row in staff)
    assert next(row for row in staff if row["method"] == "GET")["authorization_scope"] == "platform_feedback_investigate_grant"
    assert all(row["authorization_scope"] == "platform_feedback_investigate_grant+platform_feedback_manage_grant"
               for row in staff if row["method"] == "POST")
    assert inventory["route_registration_count"] == 814
    assert inventory["unique_method_path_count"] == 810


def test_ptl_private_report_distribution_routes_keep_workspace_and_bearer_boundaries():
    inventory = json.loads(
        (BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8")
    )
    distribution_routes = [
        row for row in inventory["routes"]
        if "/recipient-file-distribution/" in row.get("path", "")
    ]
    assert len(distribution_routes) == 4
    by_endpoint = {row["endpoint"]: row for row in distribution_routes}
    expected_policies = {
        "get_ptl_private_distribution_eligible_reports": ("GET", "ptl.governance.publications.list", "read_only", None),
        "get_ptl_private_report_distribution_grants": ("GET", "ptl.governance.publications.list", "read_only", None),
        "post_ptl_private_report_distribution_grant": ("POST", "ptl.governance.publications.publish", "operating", "publish"),
        "post_ptl_private_report_distribution_grant_revoke": ("POST", "ptl.governance.recipient_grants.revoke", "operating", "administer"),
    }
    for endpoint, (method, policy_id, minimum_level, elevated_action) in expected_policies.items():
        row = by_endpoint[endpoint]
        assert row["method"] == method
        assert row["policy_id"] == policy_id
        assert row["required_domain"] == "public_trust_layer"
        assert row["scope_kind"] == "workspace"
        assert row["minimum_level"] == minimum_level
        assert row.get("elevated_action") == elevated_action

    assert by_endpoint["post_ptl_private_report_distribution_grant"]["service_gate_constant"] == "PTL_REPORTS_PUBLISH_KEY"
    assert "workspace owner" in by_endpoint["post_ptl_private_report_distribution_grant"]["commercial_gate_review_note"].lower()
    assert by_endpoint["post_ptl_private_report_distribution_grant_revoke"]["commercial_gate_status"] == "protective_actor_authorized_without_publisher_entitlement"

    active_legacy = [
        row for row in inventory["routes"]
        if "/recipient-file-access/" in row.get("path", "")
    ]
    retired_legacy = [
        row for row in inventory["retired_routes"]
        if "/recipient-file-access/" in row.get("path", "")
    ]
    assert active_legacy == []
    assert len(retired_legacy) == 4
    assert {row["endpoint"] for row in retired_legacy} == {
        "get_ptl_recipient_file_access_requests",
        "post_ptl_recipient_file_access_request",
        "post_ptl_recipient_file_access_decision",
        "post_ptl_recipient_file_access_grant_revoke",
    }

    bearer = [
        row for row in inventory["routes"]
        if row.get("endpoint") == "get_ptl_recipient_file"
    ]
    assert len(bearer) == 1
    assert bearer[0]["path"] == "/api/public-trust-layer/recipient-file"
    assert bearer[0]["security_class"] == "public_token_bearer"
    assert bearer[0]["required_headers"] == [
        "X-PTL-Recipient-File-Token",
        "X-PTL-Recipient-Reference",
    ]
    assert bearer[0]["rate_limit"] == "10/minute"

def test_account_intelligence_routes_reuse_existing_ptl_read_policy_and_page_gate():
    rows = {
        row["endpoint"]: row
        for row in ROUTE_INVENTORY
        if row.get("module") == "app.api.routes.ptl_account_intelligence_v2"
    }
    assert set(rows) == {
        "get_account_subject_claims",
        "get_account_subject_pillars",
        "get_account_subject_evidence",
        "get_account_claim_version_analytics",
        "get_account_claim_version_evidence_dependencies",
        "get_account_claim_version_market_context",
        "get_account_claim_version_events",
        "get_account_claim_version_investigations",
        "get_account_claim_version_investigation_timeline",
        "get_account_claim_version_evidence_assurance",
        "get_account_claim_version_governance",
    }
    for endpoint, row in rows.items():
        assert row["method"] == "GET"
        assert row["policy_id"] == "ptl.subjects.read"
        assert row["required_domain"] == "public_trust_layer"
        assert row["minimum_level"] == "read_only"
        assert row["security_class"] == "workspace_user"
        assert row["coverage_status"] == "v2_route_policy_registry"
        assert "require_route_policy_ptl_subjects_read" in row["dependencies"]
        assert any("fund_institution_strategy_profile_access" in item for item in row["dependencies"])
    assert "require_v2_capability_claims_read_and_optional_mapped_entitlement_feature_claim_operations_access" in rows["get_account_subject_claims"]["dependencies"]
    assert "require_v2_capability_claims_read_and_optional_mapped_entitlement_feature_claim_operations_access" not in rows["get_account_subject_pillars"]["dependencies"]
    evidence_dependencies = rows["get_account_subject_evidence"]["dependencies"]
    assert "require_v2_domain_access" in evidence_dependencies
    assert "require_registry_core_access" in evidence_dependencies
    assert "require_v2_capability_claims_read_and_optional_mapped_entitlement_feature_claim_operations_access" not in evidence_dependencies
    assurance_dependencies = rows["get_account_claim_version_evidence_assurance"]["dependencies"]
    assert "require_v2_optional_mapped_entitlement_feature_public_trust_page_public_claims_verification_records_access" in assurance_dependencies
    assert rows["get_account_claim_version_evidence_assurance"]["service_entitlement_keys"] == [
        "feature.public_trust.page.fund_institution_strategy_profile.access",
        "feature.public_trust.page.public_claims_verification_records.access",
    ]
    assert "X-IIS-Access-Purpose" in rows["get_account_claim_version_investigations"]["required_headers"]
    assert "X-IIS-Access-Purpose" in rows["get_account_claim_version_investigation_timeline"]["required_headers"]


def test_resend_notifications_webhook_is_inventory_classified_as_signed_provider_callback():
    route = next(
        row for row in ROUTE_INVENTORY
        if row.get("route_id") == (
            "POST|/api/webhooks/resend/notifications-v2|"
            "app.api.routes.resend_webhooks_v2.receive_resend_notifications_v2_webhook"
        )
    )
    assert route["method"] == "POST"
    assert route["path"] == "/api/webhooks/resend/notifications-v2"
    assert route["module"] == "app.api.routes.resend_webhooks_v2"
    assert route["source_file"] == "app/api/routes/resend_webhooks_v2.py"
    assert route["security_class"] == "provider_webhook"
    assert route["coverage_status"] == "signature_and_tenant_review_required"
    assert route["policy_id"] is None
    assert route["dependencies"] == []

def test_mt5_bridge_inventory_tracks_the_live_connection_scoped_authentication_boundary():
    import json
    inventory_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    payload = json.loads(inventory_path.read_text(encoding="utf-8"))
    route_id = "POST|/api/evidence-acquisition/mt5-bridge|app.api.routes.evidence_acquisition.mt5_bridge_transport"
    row = next(item for item in payload["routes"] if item["route_id"] == route_id)
    assert row["path"] == "/api/evidence-acquisition/mt5-bridge"
    assert row["dependencies"] == ["get_db"]
    assert row["security_class"] == "connection_scoped_bearer"
    assert row["coverage_status"] == "external_contract_review_required"
    assert row["source_guards"] == ["ttl_mt5_connection_bridge_authenticate_v1"]
    assert row["header_aliases"] == ["Authorization"]
    history = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "current_main_mt5_connection_bridge_route_inventory_reconciliation"
    )
    assert history["added_active_routes"] == [route_id]
    assert len(history["retired_active_routes"]) == 14
    assert payload["route_registration_count"] == 814
    assert payload["unique_method_path_count"] == 810
    assert payload["retired_route_count"] == 43


def test_ptl_recipient_documentary_evidence_routes_reuse_existing_policies():
    inventory = json.loads(
        (BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json").read_text(encoding="utf-8")
    )
    expected = {
        ("POST", "/api/workspaces/{workspace_id}/public-trust-layer/recipient-registry/registrations/{registration_id}/documents"): (
            "post_ptl_recipient_identity_document", "ptl.recipient_registry.registrations.create", "operating", None,
        ),
        ("GET", "/api/workspaces/{workspace_id}/public-trust-layer/recipient-registry/registrations/{registration_id}/documents"): (
            "get_ptl_recipient_identity_documents", "ptl.recipient_registry.registrations.list", "read_only", None,
        ),
        ("GET", "/api/workspaces/{workspace_id}/public-trust-layer/recipient-registry/registrations/{registration_id}/documents/{canonical_evidence_id}/download"): (
            "download_ptl_recipient_identity_document", "ptl.recipient_registry.registrations.verify", "operating", "approve",
        ),
        ("POST", "/api/workspaces/{workspace_id}/public-trust-layer/recipient-registry/registrations/{registration_id}/documents/{canonical_evidence_id}/reject"): (
            "post_ptl_recipient_identity_document_reject", "ptl.recipient_registry.registrations.verify", "operating", "approve",
        ),
        ("POST", "/api/workspaces/{workspace_id}/public-trust-layer/recipient-registry/registrations/{registration_id}/verify-documentary"): (
            "post_ptl_recipient_registration_verify_documentary", "ptl.recipient_registry.registrations.verify", "operating", "approve",
        ),
    }
    by_endpoint = {
        row["endpoint"]: row for row in inventory["routes"]
        if row.get("endpoint") in {value[0] for value in expected.values()}
    }
    assert set(by_endpoint) == {value[0] for value in expected.values()}
    for (method, path), (endpoint, policy_id, level, elevated) in expected.items():
        row = by_endpoint[endpoint]
        assert row["method"] == method
        assert row["path"] == path
        assert row["policy_id"] == policy_id
        assert row["required_domain"] == "public_trust_layer"
        assert row["minimum_level"] == level
        assert row.get("elevated_action") == elevated
        assert row["scope_kind"] == "workspace"
        assert row["coverage_status"] == "v2_route_policy_registry"
        assert get_route_policy(policy_id).scope_kind == "workspace"
    assert "get_ptl_artifact_integrity_runtime" in by_endpoint["post_ptl_recipient_identity_document"]["dependencies"]
    assert "get_ptl_artifact_integrity_runtime" in by_endpoint["download_ptl_recipient_identity_document"]["dependencies"]
    assert "get_ptl_artifact_integrity_runtime" in by_endpoint["post_ptl_recipient_registration_verify_documentary"]["dependencies"]
    assert inventory["router_registration_count"] == 66
    assert inventory["route_registration_count"] == 814
    assert inventory["unique_method_path_count"] == 810


def test_ibkr_bridge_inventory_tracks_the_live_connection_scoped_authentication_boundary():
    import json

    inventory_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    payload = json.loads(inventory_path.read_text(encoding="utf-8"))
    route_id = "POST|/api/evidence-acquisition/ibkr-bridge|app.api.routes.evidence_acquisition.ibkr_bridge_transport"
    matches = [row for row in payload["routes"] if row.get("route_id") == route_id]
    assert len(matches) == 1
    row = matches[0]
    assert row["method"] == "POST"
    assert row["path"] == "/api/evidence-acquisition/ibkr-bridge"
    assert row["dependencies"] == ["get_db"]
    assert row["security_class"] == "connection_scoped_bearer"
    assert row["coverage_status"] == "external_contract_review_required"
    assert row["authorization_scope"] == "connection_scoped_bearer"
    assert row["dependency_scope"] == "workspace_provider_connection"
    assert row["source_guards"] == ["ttl_ibkr_connection_bridge_authenticate_v1"]
    assert row["header_aliases"] == ["Authorization"]

    history = next(
        item for item in reversed(payload["reconciliation_history"])
        if item.get("change") == "ibkr_paired_gateway_bridge_route_reconciliation_after_founder_retirement"
    )
    assert history["added_active_routes"] == [route_id]
    assert history["retired_active_routes"] == []
    assert payload["router_registration_count"] == 66
    assert payload["route_registration_count"] == 814
    assert payload["unique_method_path_count"] == 810
    assert payload["retired_route_count"] == 43

    assert not [
        item for item in payload["routes"]
        if "/members/founder-bootstrap" in item["path"]
    ]
    assert len([
        item for item in payload["retired_routes"]
        if "/members/founder-bootstrap" in item["path"]
    ]) == 2


def test_provider_connections_authentication_evidence_reconciliation_routes_are_retired():
    import json
    payload_path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    payload = json.loads(payload_path.read_text(encoding="utf-8"))
    expected = {
        "POST|/api/workspaces/{workspace_id}/provider-connections/enrollments/{enrollment_id}/reconcile-authentication-evidence|app.api.routes.provider_connections.reconcile_provider_enrollment_authentication_evidence",
        "POST|/api/workspaces/{workspace_id}/provider-connections/connections/{connection_id}/reconcile-authentication-evidence|app.api.routes.provider_connections.reconcile_connection_authentication_evidence",
    }
    assert not any("reconcile-authentication-evidence" in str(row.get("path") or "") for row in ROUTE_INVENTORY)
    retired_ids = {row["route_id"] for row in payload["retired_routes"]}
    assert expected.issubset(retired_ids)
    assert payload["route_registration_count"] == 814
    assert payload["unique_method_path_count"] == 810
