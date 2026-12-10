from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND = ROOT / "backend"


def _function_source(path: Path, name: str) -> str:
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return ast.get_source_segment(source, node) or ""
    raise AssertionError(f"missing function {name} in {path}")


def test_supported_page_maps_have_exact_canonical_resource_targets():
    from app.services.entitlements_v2.resource_mappings import (
        PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS,
        ACQUISITION_ENGINE_ENTITLEMENT_RESOURCE_MAPPINGS,
        TRUST_INTELLIGENCE_ENTITLEMENT_RESOURCE_MAPPINGS,
    )

    assert PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.claim_operations.access"
    ] == ("domain", "claim_operations")
    assert PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.evidence.registry.core"
    ] == ("domain", "evidence_registry")
    assert PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.iis.page.activity_scope.access"
    ] == ("subdomain", "investigation_centre:activity_scope")
    assert PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.market_environment.page.analytics.access"
    ] == ("subdomain", "market_environment:analytics")
    assert ACQUISITION_ENGINE_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.evidence.acquisition.engine.gateway"
    ] == ("engine", "gateway")
    assert TRUST_INTELLIGENCE_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.trust_intelligence.advanced"
    ] == ("operation", "feature.trust_intelligence.advanced")


def test_page_access_endpoint_requires_exact_mapping_for_declared_targets():
    source = (BACKEND / "app/api/routes/entitlements_v2.py").read_text(encoding="utf-8")
    fn = _function_source(BACKEND / "app/api/routes/entitlements_v2.py", "get_page_access_entitlement_decision")
    assert "PAGE_ACCESS_ENTITLEMENT_RESOURCE_MAPPINGS" in source
    assert "ACQUISITION_ENGINE_ENTITLEMENT_RESOURCE_MAPPINGS" in source
    assert "TRUST_INTELLIGENCE_ENTITLEMENT_RESOURCE_MAPPINGS" in source
    assert "require_validated_resource_mapping(" in fn
    assert "resource_mapping_not_exactly_validated" not in fn  # shared helper owns the error contract


def test_claim_operation_features_require_exact_operation_mapping_before_grant_evaluation():
    fn = _function_source(BACKEND / "app/api/routes/claim_operations_v2.py", "_require_plan_feature_entitlement")
    assert "require_validated_resource_mapping(" in fn
    assert 'resource_type="operation"' in fn
    assert "resource_key=normalized_key" in fn
    assert fn.index("require_validated_resource_mapping(") < fn.index("evaluate_feature_entitlement(")


def test_iis_commercial_features_require_exact_page_or_operation_mapping():
    fn = _function_source(
        BACKEND / "app/services/investigation_center_v2/commercial_access.py",
        "require_iis_entitlements",
    )
    assert "require_validated_resource_mapping(" in fn
    assert 'resource_type="subdomain"' in fn
    assert 'resource_key="investigation_centre:case_portfolio"' in fn
    assert 'resource_type="operation"' in fn
    assert "resource_key=key" in fn
    assert fn.index("require_validated_resource_mapping(") < fn.index("evaluate_feature_entitlement(")


def test_trust_intelligence_routes_use_mapping_aware_dependencies():
    source = (BACKEND / "app/api/routes/trust_intelligence_v2.py").read_text(encoding="utf-8")
    assert "_TI_CORE_MAPPED_ACCESS = require_v2_optional_mapped_entitlement(" in source
    assert "_TI_ADVANCED_MAPPED_ACCESS = require_v2_optional_mapped_entitlement(" in source
    assert "Depends(_TI_CORE_MAPPED_ACCESS)" in source
    assert "Depends(_TI_ADVANCED_MAPPED_ACCESS)" in source
    assert "Depends(require_v2_optional_entitlement(TI_CORE_ENTITLEMENT_KEY))" not in source
    assert "Depends(require_v2_optional_entitlement(TI_ADVANCED_ENTITLEMENT_KEY))" not in source


def test_shared_optional_entitlement_dependencies_enforce_known_exact_mapping():
    source = (BACKEND / "app/api/authorization_v2_deps.py").read_text(encoding="utf-8")
    capability_fn = _function_source(
        BACKEND / "app/api/authorization_v2_deps.py",
        "require_v2_capability_and_optional_entitlement",
    )
    optional_fn = _function_source(
        BACKEND / "app/api/authorization_v2_deps.py",
        "require_v2_optional_entitlement",
    )
    assert "def _require_known_entitlement_resource_mapping" in source
    assert "KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS" in source
    assert "_require_known_entitlement_resource_mapping(db, normalized_entitlement)" in capability_fn
    assert "_require_known_entitlement_resource_mapping(db, normalized_entitlement)" in optional_fn
    assert capability_fn.index("_require_known_entitlement_resource_mapping(") < capability_fn.index("evaluate_feature_entitlement(")
    assert optional_fn.index("_require_known_entitlement_resource_mapping(") < optional_fn.index("evaluate_feature_entitlement(")


def test_known_mapping_registry_contains_only_unambiguous_canonical_targets():
    from app.services.entitlements_v2.resource_mappings import KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS

    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.claims.pillar.compliance"
    ] == ("operation", "feature.claims.pillar.compliance")
    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.iis.case.create"
    ] == ("operation", "feature.iis.case.create")
    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.market_environment.analytics.core"
    ] == ("operation", "feature.market_environment.analytics.core")
    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.evidence.acquisition.engine.reporting"
    ] == ("engine", "reporting")


def test_provider_connection_management_has_source_backed_exact_operation_mapping():
    from app.services.entitlements_v2.resource_mappings import KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS

    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.evidence.acquisition.provider_connections.manage"
    ] == ("operation", "feature.evidence.acquisition.provider_connections.manage")
    route = (BACKEND / "app/api/routes/provider_connections.py").read_text(encoding="utf-8")
    assert route.count('"feature.evidence.acquisition.provider_connections.manage"') == 4


def test_advanced_registry_lineage_has_source_backed_exact_operation_mapping():
    from app.services.entitlements_v2.resource_mappings import KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS

    assert KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS[
        "feature.evidence.registry.lineage.advanced"
    ] == ("operation", "feature.evidence.registry.lineage.advanced")
    source = (BACKEND / "app/api/evidence_registry_entitlement.py").read_text(encoding="utf-8")
    assert 'REGISTRY_ADVANCED_LINEAGE_ENTITLEMENT = "feature.evidence.registry.lineage.advanced"' in source
    assert 'resource_type="operation"' in source
    assert 'resource_key=REGISTRY_ADVANCED_LINEAGE_ENTITLEMENT' in source
