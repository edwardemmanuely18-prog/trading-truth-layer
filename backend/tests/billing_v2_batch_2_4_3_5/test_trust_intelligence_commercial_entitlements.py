from __future__ import annotations

import ast
import copy
import json
from pathlib import Path

from app.services.trust_intelligence_v2.commercial_projection import (
    build_core_ti_overview_projection,
)

BACKEND_ROOT = Path(__file__).resolve().parents[2]
PROJECT_ROOT = BACKEND_ROOT.parent


def _read(relative: str) -> str:
    return (PROJECT_ROOT / relative).read_text(encoding="utf-8")


def _function(tree: ast.AST, name: str):
    return next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name
    )


def _signature_text(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    return " ".join(ast.unparse(item) for item in [*node.args.defaults, *[x for x in node.args.kw_defaults if x is not None]])


def test_professional_projection_retains_core_cross_pillar_only_and_is_non_mutating():
    source = {
        "workspace_id": 41,
        "state": {"current": "ESTABLISHED"},
        "subdomains": {
            "cross-pillar-state": {
                "complete": True,
                "pillars": [{"pillar": "TRADING", "posture": "ESTABLISHED"}],
            },
            "institutional-state": {"state_basis": ["advanced"]},
            "composition-drivers": {"driver_register": [{"secret": "not overview"}]},
            "coverage-confidence-readiness": {"monitoring": {"detail": True}},
            "stability-trend": {"trend": {"slope": 0.9}},
            "material-change": {"observations": [{"event": "detail"}]},
            "revalidation": {"requests": [{"request_id": "REQ-1"}]},
            "decision-context": {"primary_driver_register": [{"pillar": "RISK"}]},
        },
        "trust_intelligence": {
            "subdomains": {
                "TI-01": {"complete": True},
                "TI-02": {"detail": "restricted"},
                "TI-08": {"detail": "restricted"},
            }
        },
        "elite_analytics": {
            "subdomains": {
                "TI-01": {"complete": True},
                "TI-03": {"driver_register": ["restricted"]},
            }
        },
    }
    original = copy.deepcopy(source)

    projected = build_core_ti_overview_projection(source)

    assert projected["subdomains"] == {}
    assert projected["trust_intelligence"]["subdomains"] == {}
    assert projected["elite_analytics"]["subdomains"] == {}
    assert source == original
    assert projected is not source


def test_professional_temporal_projection_keeps_summary_and_sanitized_state_rows_only():
    source = {
        "workspace_temporal_monitoring": {
            "workspace_id": 41,
            "source": "TTL_TEMPORAL_TRUST_CANONICAL_LEDGER",
            "owner": "TEMPORAL_TRUST",
            "read_mode": "LIVE_WORKSPACE_TEMPORAL_STATE_EVENT_AND_REQUEST_READ",
            "determination": {
                "state": "REQUIRED",
                "required": True,
                "determination_established": True,
                "private_resolution": {"claim_id": 2},
            },
            "required": True,
            "determination_state": "REQUIRED",
            "trigger_event_count": 8,
            "material_event_count": 3,
            "request_count": 4,
            "open_request_count": 2,
            "request_status_counts": {"OPEN": 2, "COMPLETED": 2},
            "affected_claim_count": 3,
            "affected_scope_count": 5,
            "affected_pillars": ["RISK"],
            "temporal_state_distribution": {
                "population_count": 4,
                "state_distribution": {"CURRENT": 3, "STALE": 1},
                "latest_state_updated_at": "2026-11-20T12:00:00Z",
                "source": "TTL_CLAIM_TEMPORAL_STATE_CANONICAL_LEDGER",
                "state_records": [{
                    "claim_id": 100,
                    "version_number": 2,
                    "current_state": "CURRENT",
                    "revalidation_required": False,
                    "updated_at": "2026-11-20T12:00:00Z",
                    "owner": "TEMPORAL_TRUST",
                    "private_metadata": {"restricted": True},
                }],
                "state_records_truncated": False,
                "private_register": ["restricted"],
            },
            "trigger_events": [
                {"event_id": "EV-OLD", "event_type": "OLD", "observed_at": "2026-11-01T00:00:00Z", "revalidation_resolutions": [{"claim_id": 1}]},
                {"event_id": "EV-NEW", "event_type": "MATERIAL_CHANGE", "materiality": "MATERIAL", "effective_at": "2026-11-19T00:00:00Z", "revalidation_resolutions": [{"claim_id": 100}], "before_state": {"secret": True}},
            ],
            "requests": [{"request_id": "REQ-1", "status": "OPEN"}],
            "affected_claims": [{"claim_id": 100, "scope_key": "private"}],
            "case_register": [{"case_reference": "EV-NEW"}],
            "evidence_obligations": [{"required": "bank statement"}],
            "assessment_records": [{"assessment": "restricted"}],
            "temporal_lineage": [{"snapshot_id": "restricted"}],
            "graph": {"nodes": [{"id": "restricted"}]},
            "event_ledger_diagnostics": {"raw_event_rows": [{"secret": True}]},
        }
    }
    original = copy.deepcopy(source)

    projected = build_core_ti_overview_projection(source)
    temporal = projected["workspace_temporal_monitoring"]
    distribution = temporal["temporal_state_distribution"]

    assert temporal["open_request_count"] == 2
    assert temporal["request_status_counts"] == {"OPEN": 2, "COMPLETED": 2}
    assert distribution["population_count"] == 4
    assert distribution["state_distribution"] == {"CURRENT": 3, "STALE": 1}
    assert distribution["state_records"] == [{
        "claim_id": 100,
        "version_number": 2,
        "current_state": "CURRENT",
        "revalidation_required": False,
        "updated_at": "2026-11-20T12:00:00Z",
        "owner": "TEMPORAL_TRUST",
    }]
    assert temporal["trigger_events"] == [{
        "event_id": "EV-NEW",
        "event_type": "MATERIAL_CHANGE",
        "materiality": "MATERIAL",
        "effective_at": "2026-11-19T00:00:00Z",
    }]
    for key in ("requests", "affected_claims", "case_register", "evidence_obligations", "assessment_records", "temporal_lineage", "graph", "event_ledger_diagnostics"):
        assert key not in temporal
    assert "private_register" not in distribution
    assert source == original


def test_projection_preserves_other_canonical_overview_fields_unchanged():
    source = {
        "state": {"current": "ESTABLISHED", "readiness": "READY"},
        "canonical_state": {"state_id": "TI-STATE-1", "methodology_version": "3.2"},
        "pillar_intelligence": {"TRADING": {"claim_series_count": 2}},
        "pillar_relationships": [{"source": "TRADING", "target": "RISK"}],
        "graphs": {
            "cross_pillar_dependency_graph": {"nodes": [1]},
            "revalidation_graph": {"nodes": ["restricted"]},
        },
        "analytical_intelligence": {"monitoring_timeline": {"population_count": 5}},
        "workspace_claim_monitoring": {"claim_series_count": 7},
        "overview_contract": {"materialized": True},
    }
    source["temporal_context"] = {
        "prior_state": "ESTABLISHED",
        "prior_generated_at": "2026-11-18T00:00:00Z",
        "open_requests": [{"request_id": "ADV-1"}],
        "minimum_revalidation_scopes": ["FULL_CLAIM"],
        "affected_pillars": ["RISK"],
    }
    projected = build_core_ti_overview_projection(source)
    assert projected["temporal_context"] == {
        "prior_state": "ESTABLISHED",
        "prior_generated_at": "2026-11-18T00:00:00Z",
    }
    assert "revalidation_graph" not in projected["graphs"]
    assert projected["graphs"]["cross_pillar_dependency_graph"] == {"nodes": [1]}
    for key in source:
        if key not in {"subdomains", "workspace_temporal_monitoring", "temporal_context", "graphs"}:
            assert projected[key] == source[key]


def test_entitlement_allowlist_has_canonical_ti_keys_and_actor_capability_gate():
    source = _read("backend/app/api/routes/entitlements_v2.py")
    tree = ast.parse(source)
    assignment = next(
        node for node in tree.body
        if isinstance(node, ast.Assign)
        and any(isinstance(target, ast.Name) and target.id == "SUPPORTED_PAGE_ACCESS_DOMAINS" for target in node.targets)
    )
    mapping = ast.literal_eval(assignment.value)
    expected = {
        "feature.trust_intelligence.core": "trust_intelligence",
        "feature.trust_intelligence.advanced": "trust_intelligence",
        "feature.trust_intelligence.market_context": "trust_intelligence",
        "feature.trust_intelligence.custom_analysis": "trust_intelligence",
    }
    for key, domain in expected.items():
        assert mapping[key] == domain
    assert '"feature.trust_intelligence.advanced": "operation"' in source
    assert '"feature.trust_intelligence.market_context": "operation"' in source
    assert '"feature.trust_intelligence.custom_analysis": "operation"' in source
    decision = _function(tree, "get_page_access_entitlement_decision")
    decision_source = ast.get_source_segment(source, decision) or ""
    assert 'required_domain == "trust_intelligence"' in decision_source
    assert 'require_v2_capability("intelligence.read")(access)' in decision_source


def test_all_eight_ti_api_routes_have_separate_actor_and_entitlement_guards():
    source = _read("backend/app/api/routes/trust_intelligence_v2.py")
    tree = ast.parse(source)
    expected = {
        "get_trust_intelligence_domain": "_TI_CORE_MAPPED_ACCESS",
        "get_trust_intelligence_workspace_claim_page": "_TI_CORE_MAPPED_ACCESS",
        "get_trust_intelligence_claim": "_TI_ADVANCED_MAPPED_ACCESS",
        "get_trust_intelligence_subdomain": "_TI_ADVANCED_MAPPED_ACCESS",
        "get_trust_intelligence_subdomain_analytics": "_TI_ADVANCED_MAPPED_ACCESS",
        "get_trust_intelligence_subdomain_compatibility": "_TI_ADVANCED_MAPPED_ACCESS",
        "get_trust_intelligence_subdomain_events": "_TI_ADVANCED_MAPPED_ACCESS",
        "reconcile_trust_intelligence_analytical_events": "_TI_ADVANCED_MAPPED_ACCESS",
    }
    for name, mapped_dependency in expected.items():
        fn = _function(tree, name)
        signature = _signature_text(fn)
        assert f"Depends({mapped_dependency})" in signature, name
        if name == "reconcile_trust_intelligence_analytical_events":
            assert "require_v2_operating_domain_access" in signature
            assert "trust_intelligence" in signature
        else:
            assert "Depends(require_v2_intelligence_access)" in signature

    # Existing TI core and advanced routes retain their exact validated mapping
    # dependencies. The new Trust Events entitlement is additive and applies
    # specifically to the canonical TI-06 event-history endpoint.
    assert source.count("Depends(_TI_CORE_MAPPED_ACCESS)") == 2
    assert source.count("Depends(_TI_ADVANCED_MAPPED_ACCESS)") == 6
    event_fn = _function(tree, "get_trust_intelligence_subdomain_events")
    event_signature = _signature_text(event_fn)
    assert "Depends(_TI_TRUST_EVENTS_MAPPED_ACCESS)" in event_signature
    assert "feature.trust_intelligence.page.trust_events.access" in source

    # Validate the mapped resource arguments structurally, rather than relying
    # on adjacent source formatting or line wrapping.
    mapped_assignments = {
        target.id: node.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Name)
    }
    trust_events_call = mapped_assignments["_TI_TRUST_EVENTS_MAPPED_ACCESS"]
    assert isinstance(trust_events_call, ast.Call)
    assert ast.literal_eval(trust_events_call.args[0]) == "feature.trust_intelligence.page.trust_events.access"
    assert ast.literal_eval(trust_events_call.args[1]) == "subdomain"
    assert ast.literal_eval(trust_events_call.args[2]) == "trust_intelligence:material_change"

    core_call = mapped_assignments["_TI_CORE_MAPPED_ACCESS"]
    assert isinstance(core_call, ast.Call)
    assert ast.literal_eval(core_call.args[1]) == "subdomain"
    assert ast.literal_eval(core_call.args[2]) == "trust_intelligence:overview"

    advanced_call = mapped_assignments["_TI_ADVANCED_MAPPED_ACCESS"]
    assert isinstance(advanced_call, ast.Call)
    assert ast.literal_eval(advanced_call.args[1]) == "operation"
    assert ast.unparse(advanced_call.args[2]) == "TI_ADVANCED_ENTITLEMENT_KEY"
    assert "build_core_ti_overview_projection(resolved)" in source


def test_optional_entitlement_dependency_never_substitutes_for_actor_authorization():
    source = _read("backend/app/api/authorization_v2_deps.py")
    tree = ast.parse(source)
    fn = _function(tree, "require_v2_optional_entitlement")
    fn_source = ast.get_source_segment(source, fn) or ""
    assert "does not authorize an actor" in fn_source
    assert "get_v2_workspace_authorization" in fn_source
    assert "evaluate_feature_entitlement" in fn_source
    assert "TTL_ENTITLEMENTS_V2_ENABLED" in fn_source
    assert '"require_v2_optional_entitlement"' in source


def test_ti_frontend_routes_are_gated_at_core_and_advanced_boundaries():
    overview = _read("frontend/src/app/workspace/[workspaceId]/trust-intelligence/page.tsx")
    subdomain = _read("frontend/src/components/trust-intelligence-v2/TrustIntelligenceSubdomainPage.tsx")
    assert 'entitlementKey="feature.trust_intelligence.page.overview.access"' in overview
    assert "<TrustIntelligenceOverviewPageContent />" in overview
    # Subdomain access is page-specific where a page key exists, with the
    # advanced TI entitlement as the fail-closed fallback. It is deliberately
    # expressed as a dynamic prop, not a literal entitlementKey attribute.
    assert "TRUST_INTELLIGENCE_PAGE_ENTITLEMENTS[slug]" in subdomain
    assert 'key: "feature.trust_intelligence.page.material_change.access"' in subdomain
    assert "entitlementKey=" in subdomain
    assert "entitlement?.key" in subdomain
    assert '"feature.trust_intelligence.advanced"' in subdomain
    assert "<TrustIntelligenceSubdomainPageContent workspaceId={workspaceId} slug={slug} />" in subdomain
    assert "useTrustIntelligenceSubdomain(workspaceId, slug" in subdomain


def test_route_inventory_covers_all_ti_methods_and_the_core_workspace_history_route():
    path = BACKEND_ROOT / "app/services/authorization_v2/route_policy_inventory.json"
    inventory = json.loads(path.read_text(encoding="utf-8"))
    rows = [row for row in inventory["routes"] if row.get("module") == "app.api.routes.trust_intelligence_v2"]
    assert len(rows) == 8

    # The inventory is shared across all TTL domains. Its global totals evolve
    # as new domains and routes are added, so assert internal consistency rather
    # than pinning this TI test to a historical repository-wide count.
    all_routes = inventory["routes"]
    assert inventory["route_registration_count"] == len(all_routes)
    unique_method_paths = {(row["method"], row["path"]) for row in all_routes}
    assert inventory["unique_method_path_count"] == len(unique_method_paths)

    # Keep the coverage contract local to Trust Intelligence; other domains may
    # legitimately be reclassified by later commercial-enforcement batches.
    assert all(row["coverage_status"] == "existing_v2_dependency_review" for row in rows)
    assert sum(row.get("required_entitlement_key") == "feature.trust_intelligence.core" for row in rows) == 2
    assert sum(row.get("required_entitlement_key") == "feature.trust_intelligence.advanced" for row in rows) == 6
    workspace_history = next(row for row in rows if row["endpoint"] == "get_trust_intelligence_workspace_claim_page")
    assert workspace_history["method"] == "GET"
    assert workspace_history["required_entitlement_key"] == "feature.trust_intelligence.core"
    assert all(row["commercial_gate_mode"] == "optional_until_TTL_ENTITLEMENTS_V2_ENABLED" for row in rows)
    assert all("require_v2_intelligence_access" in row["dependencies"] for row in rows if row["method"] == "GET")
    reconcile = next(row for row in rows if row["method"] == "POST")
    assert reconcile["minimum_level"] == "operating"
    assert reconcile["required_entitlement_key"] == "feature.trust_intelligence.advanced"
