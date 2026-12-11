from __future__ import annotations

from pathlib import Path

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
