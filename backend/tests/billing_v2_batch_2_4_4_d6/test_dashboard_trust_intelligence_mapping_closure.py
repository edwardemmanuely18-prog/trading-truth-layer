from __future__ import annotations

import ast
from pathlib import Path
import re

from app.services.entitlements_v2.resource_mappings import (
    KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS,
    PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent
FRONTEND_ROOT = PROJECT_ROOT / "frontend/src"

EXPECTED_TI_PAGE_MAPPINGS = {
    "feature.trust_intelligence.page.overview.access": (
        "subdomain", "trust_intelligence:overview"
    ),
    "feature.trust_intelligence.page.composition_readiness.access": (
        "subdomain", "trust_intelligence:composition_readiness"
    ),
    "feature.trust_intelligence.page.cross_pillar_state.access": (
        "subdomain", "trust_intelligence:cross_pillar_state"
    ),
    "feature.trust_intelligence.page.decision_context.access": (
        "subdomain", "trust_intelligence:decision_context"
    ),
    "feature.trust_intelligence.page.institutional_trust_state.access": (
        "subdomain", "trust_intelligence:institutional_trust_state"
    ),
    "feature.trust_intelligence.page.material_change.access": (
        "subdomain", "trust_intelligence:material_change"
    ),
    "feature.trust_intelligence.page.revalidation.access": (
        "subdomain", "trust_intelligence:revalidation"
    ),
    "feature.trust_intelligence.page.stability_trend.access": (
        "subdomain", "trust_intelligence:stability_trend"
    ),
}


def test_dashboard_domain_has_exact_known_mapping():
    expected = ("domain", "dashboard")
    assert PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS["feature.dashboard.access"] == expected
    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS["feature.dashboard.access"] == expected


def test_trust_intelligence_page_keys_are_in_backend_route_allowlist():
    route_source = (
        BACKEND_ROOT / "app/api/routes/entitlements_v2.py"
    ).read_text(encoding="utf-8")
    expected_keys = {
        "feature.trust_intelligence.page.overview.access",
        "feature.trust_intelligence.page.composition_readiness.access",
        "feature.trust_intelligence.page.cross_pillar_state.access",
        "feature.trust_intelligence.page.decision_context.access",
        "feature.trust_intelligence.page.institutional_trust_state.access",
        "feature.trust_intelligence.page.material_change.access",
        "feature.trust_intelligence.page.revalidation.access",
        "feature.trust_intelligence.page.stability_trend.access",
    }
    for key in expected_keys:
        assert f'"{key}": "trust_intelligence"' in route_source


def test_acquisition_diagnostics_page_key_is_in_backend_route_allowlist():
    route_source = (
        BACKEND_ROOT / "app/api/routes/entitlements_v2.py"
    ).read_text(encoding="utf-8")
    assert '"feature.evidence.acquisition.diagnostics.read": "evidence_acquisition"' in route_source


def test_dashboard_page_access_key_is_in_backend_route_allowlist():
    route_source = (
        BACKEND_ROOT / "app/api/routes/entitlements_v2.py"
    ).read_text(encoding="utf-8")
    assert '"feature.dashboard.access": "dashboard"' in route_source


def test_dashboard_analytics_page_decisions_use_exact_operation_mappings():
    route_source = (
        BACKEND_ROOT / "app/api/routes/entitlements_v2.py"
    ).read_text(encoding="utf-8")

    expected = {
        "feature.dashboard.analytics.core": (
            "dashboard",
            ("operation", "dashboard.v2.institutional_overview.read"),
        ),
        "feature.dashboard.analytics.advanced": (
            "dashboard",
            ("operation", "dashboard.v2.claims_verification_oversight.read"),
        ),
    }
    class_start = route_source.index("SUPPORTED_PAGE_ACCESS_ENFORCEMENT_CLASSES = {")
    class_end = route_source.index("\n}\n", class_start)
    class_block = route_source[class_start:class_end]

    for key, (domain, mapping) in expected.items():
        assert f'"{key}": "{domain}"' in route_source
        assert f'"{key}": "operation"' in class_block
        assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[key] == mapping


def test_trust_intelligence_page_mappings_match_canonical_subdomains():
    for key, expected in EXPECTED_TI_PAGE_MAPPINGS.items():
        assert PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS[key] == expected
        assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[key] == expected


def test_dashboard_layout_enforces_commercial_page_access():
    source = (FRONTEND_ROOT / "app/workspace/[workspaceId]/dashboard/layout.tsx").read_text(encoding="utf-8")
    assert "EntitlementPageGate" in source
    assert 'entitlementKey="feature.dashboard.access"' in source
    assert "Authorization V2" in source


def test_trust_intelligence_overview_uses_its_specific_page_entitlement():
    source = (FRONTEND_ROOT / "app/workspace/[workspaceId]/trust-intelligence/page.tsx").read_text(encoding="utf-8")
    assert 'entitlementKey="feature.trust_intelligence.page.overview.access"' in source


def test_existing_trust_intelligence_subdomain_routes_select_exact_page_keys():
    source = (FRONTEND_ROOT / "components/trust-intelligence-v2/TrustIntelligenceSubdomainPage.tsx").read_text(encoding="utf-8")
    for key in EXPECTED_TI_PAGE_MAPPINGS:
        if key.endswith("overview.access"):
            continue
        assert key in source
    assert 'entitlement?.key ?? "feature.trust_intelligence.advanced"' in source
    # Coverage/Confidence/Readiness has no distinct catalogue key in the audited
    # 34-row set, so it remains on the already validated advanced TI entitlement.
    assert '"feature.trust_intelligence.advanced"' in source


def test_unimplemented_trust_events_surface_is_not_false_closed_as_a_known_mapping():
    assert "feature.trust_intelligence.page.trust_events.access" not in KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS


def test_legacy_claims_route_uses_approved_claim_operations_overview_entitlement():
    source = (
        FRONTEND_ROOT / "app/workspace/[workspaceId]/claims/layout.tsx"
    ).read_text(encoding="utf-8")
    assert 'entitlementKey="feature.claim_operations.page.overview.access"' in source
    assert 'entitlementKey="feature.claims.read"' not in source
    assert (
        "feature.claim_operations.page.overview.access"
        in KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS
    )


def test_ptl_artifact_generation_uses_its_exact_operation_entitlement():
    gate_source = (
        FRONTEND_ROOT / "components/entitlement/PTLOperationPendingGate.tsx"
    ).read_text(encoding="utf-8")
    report_source = (
        FRONTEND_ROOT / "components/public-trust-layer/ReportsCertificatesEvidenceWorkspace.tsx"
    ).read_text(encoding="utf-8")
    key = "feature.public_trust.institutional_reports.publish"

    assert "entitlementKey: string" in gate_source
    assert "useWorkspacePageAccessV2(workspaceId, entitlementKey)" in gate_source
    assert "isPageAccessGranted(decision)" in gate_source
    assert "PROFILE_PAGE_KEY" not in gate_source
    assert f'entitlementKey="{key}"' in report_source
    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[key] == (
        "operation", "public_trust_layer:institutional_reports.publish"
    )


def test_evidence_acquisition_page_handles_commercially_filtered_engines():
    api_source = (
        PROJECT_ROOT / "frontend/src/lib/api.ts"
    ).read_text(encoding="utf-8")
    page_source = (
        FRONTEND_ROOT / "app/workspace/[workspaceId]/evidence-acquisition/page.tsx"
    ).read_text(encoding="utf-8")

    for engine in ("gateway", "desktop", "financial"):
        assert f"{engine}?: {{" in api_source
        assert f"overview.engines?.{engine}?.registered" in page_source
        assert f"overview.engines?.{engine}?.healthy" in page_source
        assert not re.search(
            rf"overview\.engines\.{engine}\.",
            page_source,
        )


def test_literal_workspace_page_entitlement_keys_have_backend_and_mapping_contracts():
    app_root = FRONTEND_ROOT / "app/workspace/[workspaceId]"
    component_root = FRONTEND_ROOT / "components"
    route_source = (
        BACKEND_ROOT / "app/api/routes/entitlements_v2.py"
    ).read_text(encoding="utf-8")
    supported = set(
        re.findall(r'^\s*"(feature\.[^"]+)":\s*"[^"]+"', route_source, re.MULTILINE)
    )

    candidates = list(app_root.rglob("*.tsx")) + list(component_root.rglob("*.tsx"))
    gate_markers = (
        "EntitlementPageGate",
        "PTLOperationPendingGate",
        "IISCommercialPageGate",
        "useWorkspacePageAccessV2",
    )
    literal_keys = set()
    for path in candidates:
        source = path.read_text(encoding="utf-8")
        if not any(marker in source for marker in gate_markers):
            continue
        literal_keys.update(
            re.findall(r"""["'](feature\.[A-Za-z0-9_.]+)["']""", source)
        )

    for key in sorted(literal_keys):
        assert key in supported, f"{key} is used by a workspace entitlement gate but is not allowlisted"
        assert key in KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS, (
            f"{key} is used by a workspace entitlement gate but has no exact validated-resource contract"
        )



def test_evidence_acquisition_topology_normalizes_omitted_engine_flags():
    source = (
        FRONTEND_ROOT / "app/workspace/[workspaceId]/evidence-acquisition/page.tsx"
    ).read_text(encoding="utf-8")

    for engine in ("gateway", "desktop", "financial"):
        for flag in ("registered", "healthy"):
            expected = (
                f"{flag}={{overview.engines?.{engine}?.{flag} ?? false}}"
            )
            assert expected in source


def test_sources_page_handles_commercially_filtered_engines():
    source = (
        FRONTEND_ROOT / "app/workspace/[workspaceId]/sources/page.tsx"
    ).read_text(encoding="utf-8")

    for engine in ("gateway", "desktop", "financial"):
        assert f"!overview.engines?.{engine}" in source
        assert f'"NOT INCLUDED"' in source
        assert f"!overview.engines?.{engine}" in source
        assert f"!overview.engines.{engine}.registered" in source
        assert f"overview.engines.{engine}.healthy" in source



def test_ptl_profile_workspace_actions_use_the_exact_profile_page_entitlement():
    source = (
        FRONTEND_ROOT / "components/public-trust-layer/ProfileFoundationWorkspace.tsx"
    ).read_text(encoding="utf-8")
    labels = (
        "Profile subject creation",
        "Entity discovery",
        "Profile subject editing",
        "Profile relationship creation",
        "Profile configuration changes",
    )
    key = "feature.public_trust.page.fund_institution_strategy_profile.access"
    for label in labels:
        expected = (
            f'<PTLOperationPendingGate workspaceId={{workspaceId}} '
            f'entitlementKey="{key}" operationLabel="{label}">'
        )
        assert expected in source
    assert "entitlementKey: string" in (
        FRONTEND_ROOT / "components/entitlement/PTLOperationPendingGate.tsx"
    ).read_text(encoding="utf-8")



def test_provider_connections_page_handles_entitlement_filtered_engines():
    source = (
        FRONTEND_ROOT / "app/workspace/[workspaceId]/provider-connections/page.tsx"
    ).read_text(encoding="utf-8")
    api_source = (
        FRONTEND_ROOT / "lib/api.ts"
    ).read_text(encoding="utf-8")
    for engine in ("desktop", "gateway", "financial"):
        assert f"overview?.engines?.{engine} ?" in source
        assert f"overview?.engines?.{engine}?.configured_connections ?? 0" in source
        assert f"overview?.engines?.{engine} ? (" in source
    overview_start = api_source.index("export interface ProviderConnectionsOverview {")
    overview_end = api_source.index("export interface ProviderConnectionEngine", overview_start)
    overview_contract = api_source[overview_start:overview_end]
    assert "engines?:" in overview_contract
    for engine in ("desktop", "gateway", "financial"):
        assert f"{engine}?:" in overview_contract



def test_provider_engine_subpages_handle_entitlement_filtered_engines():
    financial_source = (
        FRONTEND_ROOT / "app/workspace/[workspaceId]/provider-connections/financial/page.tsx"
    ).read_text(encoding="utf-8")
    gateway_source = (
        FRONTEND_ROOT / "app/workspace/[workspaceId]/provider-connections/gateway/page.tsx"
    ).read_text(encoding="utf-8")

    assert "const financial = overview?.engines?.financial;" in financial_source
    assert "const gateway = overview?.engines?.gateway;" in gateway_source
    assert 'NonNullable<ProviderConnectionsOverview["engines"]>["gateway"]' in gateway_source



def test_dashboard_analytics_pages_use_the_exact_existing_commercial_gates():
    expected_pages = {
        "app/workspace/[workspaceId]/dashboard/page.tsx": "feature.dashboard.analytics.core",
        "app/workspace/[workspaceId]/dashboard/evidence-source-coverage/page.tsx": "feature.dashboard.analytics.core",
        "app/workspace/[workspaceId]/dashboard/market-environment-context/page.tsx": "feature.dashboard.analytics.core",
        "app/workspace/[workspaceId]/dashboard/trust-intelligence-assessment/page.tsx": "feature.dashboard.analytics.core",
        "app/workspace/[workspaceId]/dashboard/claims-verification-oversight/page.tsx": "feature.dashboard.analytics.advanced",
    }
    for relative_path, entitlement_key in expected_pages.items():
        source = (FRONTEND_ROOT / relative_path).read_text(encoding="utf-8")
        assert "EntitlementPageGate" in source
        assert f'entitlementKey="{entitlement_key}"' in source


def test_dashboard_specialist_pages_keep_their_own_authorization_boundaries():
    routes = (
        BACKEND_ROOT / "app/api/routes/dashboard_v2.py"
    ).read_text(encoding="utf-8")
    investigation_start = routes.index('    "/investigation-action-oversight",')
    operational_start = routes.index('    "/operational-health-control-posture",')
    market_start = routes.index('    "/market-environment-context",')
    investigation_block = routes[investigation_start:market_start]
    operational_block = routes[operational_start:]

    assert "Depends(_IIS_READ)" in investigation_block
    assert "Depends(_DASHBOARD_READ)" in investigation_block
    assert "_investigation_oversight_module_access" in investigation_block
    assert "Depends(_DASHBOARD_READ)" in operational_block
    assert "_DASHBOARD_ANALYTICS_CORE_ACCESS" not in operational_block

    investigation_page = (
        FRONTEND_ROOT / "app/workspace/[workspaceId]/dashboard/investigation-action-oversight/page.tsx"
    ).read_text(encoding="utf-8")
    operational_page = (
        FRONTEND_ROOT / "app/workspace/[workspaceId]/dashboard/operational-health-control-posture/page.tsx"
    ).read_text(encoding="utf-8")
    assert "EntitlementPageGate" not in investigation_page
    assert "EntitlementPageGate" not in operational_page


def test_workspace_entitlement_reconciliation_route_is_rollout_gated_and_audited():
    route_source = (
        BACKEND_ROOT / "app/api/routes/entitlements_v2.py"
    ).read_text(encoding="utf-8")
    service_source = (
        BACKEND_ROOT / "app/services/billing_v2/workspace_entitlements.py"
    ).read_text(encoding="utf-8")
    migration_source = (
        BACKEND_ROOT / "sql/billing_v2/batch_3_1/01_workspace_plan_entitlement_materialization.sql"
    ).read_text(encoding="utf-8")

    route_start = route_source.index('@router.post("/workspaces/{workspace_id}/reconcile")')
    route_end = route_source.index('@router.get("/workspaces/{workspace_id}/effective")', route_start)
    route_block = route_source[route_start:route_end]

    assert 'require_v2_capability("workspace.settings.manage")' in route_block
    assert "TTL_WORKSPACE_ENTITLEMENT_MATERIALIZATION_V2_ENABLED" in route_block
    assert "materialize_workspace_entitlements(" in route_block
    assert "db.commit()" in route_block
    assert "db.rollback()" in route_block
    assert "ttl_materialize_workspace_plan_entitlements_v2" in service_source
    assert "workspace_entitlements_materialized" in migration_source
    assert "dg.domain_key='administration'" in migration_source
    assert "dg.access_level='operating'" in migration_source


def test_registration_and_workspace_creation_request_controlled_entitlement_materialization():
    auth_source = (
        BACKEND_ROOT / "app/api/routes/auth.py"
    ).read_text(encoding="utf-8")
    workspaces_source = (
        BACKEND_ROOT / "app/api/routes/workspaces.py"
    ).read_text(encoding="utf-8")

    def provision_calls(source: str):
        tree = ast.parse(source)
        return [
            node
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "provision_workspace_with_owner"
        ]

    for source in (auth_source, workspaces_source):
        calls = provision_calls(source)
        assert len(calls) == 1
        assert any(
            keyword.arg == "materialize_entitlements"
            and isinstance(keyword.value, ast.Constant)
            and keyword.value.value is True
            for keyword in calls[0].keywords
        )



def test_materialization_service_is_wired_to_billing_subscription_processing_behind_flag():
    processor_source = (
        BACKEND_ROOT / "app/services/billing_v2/processor/entitlements.py"
    ).read_text(encoding="utf-8")
    service_source = (
        BACKEND_ROOT / "app/services/billing_v2/workspace_entitlements.py"
    ).read_text(encoding="utf-8")
    config_source = (
        BACKEND_ROOT / "app/core/config.py"
    ).read_text(encoding="utf-8")

    assert "TTL_WORKSPACE_ENTITLEMENT_MATERIALIZATION_V2_ENABLED" in processor_source
    assert "for workspace_id in active_workspace_ids" in processor_source
    assert "actor_user_id=None" in processor_source
    assert "ttl_materialize_workspace_plan_entitlements_v2" in service_source
    assert "TTL_WORKSPACE_ENTITLEMENT_MATERIALIZATION_V2_ENABLED: bool = False" in config_source


def test_owner_reconciliation_uses_verified_v2_capability_and_transactional_projection():
    route_source = (
        BACKEND_ROOT / "app/api/routes/entitlements_v2.py"
    ).read_text(encoding="utf-8")
    start = route_source.index('@router.post("/workspaces/{workspace_id}/reconcile")')
    end = route_source.index('@router.get("/workspaces/{workspace_id}/effective")', start)
    route = route_source[start:end]

    assert 'Depends(require_v2_capability("workspace.settings.manage"))' in route
    assert "_authorized_workspace(workspace_id, access)" in route
    assert "access.user_id" in route
    assert "db.commit()" in route
    assert "db.rollback()" in route
    assert route.index("get_effective_entitlement_projection(") < route.index("db.commit()")


def test_dashboard_gate_distinguishes_domain_authorization_from_transport_failure():
    hook = (
        FRONTEND_ROOT / "hooks/useWorkspaceEntitlementsV2.ts"
    ).read_text(encoding="utf-8")
    gate = (
        FRONTEND_ROOT / "components/entitlement/EntitlementPageGate.tsx"
    ).read_text(encoding="utf-8")

    assert '"denied"' in hook
    assert "reason.status === 403" in hook
    assert "reason.payload?.code ?? null" in hook
    assert 'errorCode === "workspace_domain_access_denied"' in gate
    assert "Workspace authorization required" in gate
    assert "Access verification unavailable" in gate
