"""Static acceptance contracts for TTL Billing V2 Batch 1 feature mappings."""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8-sig")


def _tree(relative: str) -> ast.Module:
    return ast.parse(_read(relative))


def _fn(tree: ast.Module, name: str) -> ast.FunctionDef | ast.AsyncFunctionDef:
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            return node
    raise AssertionError(f"function not found: {name}")


def _decorator_call(node: ast.FunctionDef | ast.AsyncFunctionDef, method: str, path: str):
    for decorator in node.decorator_list:
        if not isinstance(decorator, ast.Call) or not isinstance(decorator.func, ast.Attribute):
            continue
        if decorator.func.attr != method:
            continue
        if decorator.args and isinstance(decorator.args[0], ast.Constant) and decorator.args[0].value == path:
            return decorator
    raise AssertionError(f"missing @{method}({path!r}) decorator on {node.name}")


def _dependency_names(decorator: ast.Call) -> set[str]:
    for keyword in decorator.keywords:
        if keyword.arg == "dependencies" and isinstance(keyword.value, (ast.List, ast.Tuple)):
            names = set()
            for elt in keyword.value.elts:
                if isinstance(elt, ast.Call) and elt.args and isinstance(elt.args[0], ast.Name):
                    names.add(elt.args[0].id)
            return names
    return set()


def test_batch1_resource_targets_and_retired_placeholders_are_exact():
    tree = _tree("app/services/entitlements_v2/resource_mappings.py")
    assignments = {}
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            assignments[node.target.id] = node.value
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    assignments[target.id] = node.value

    operations = ast.literal_eval(assignments["BATCH1_FEATURE_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS"])
    subdomains = ast.literal_eval(assignments["BATCH1_FEATURE_SUBDOMAIN_ENTITLEMENT_RESOURCE_MAPPINGS"])
    retired = ast.literal_eval(assignments["BATCH1_RETIRED_FEATURE_MAPPING_DISPOSITIONS"])
    known_ast = assignments["KNOWN_ENTITLEMENT_RESOURCE_MAPPINGS"]
    known_expansions = {
        item.id for item in known_ast.keys
        if isinstance(known_ast, ast.Dict) for item in []
    }
    known_expansions = {
        value.id for key, value in zip(known_ast.keys, known_ast.values)
        if key is None and isinstance(value, ast.Name)
    }

    assert operations == {
        "feature.dashboard.analytics.core": ("operation", "dashboard.v2.institutional_overview.read"),
        "feature.dashboard.analytics.advanced": ("operation", "dashboard.v2.claims_verification_oversight.read"),
        "feature.evidence.acquisition.standard_connectors": ("operation", "provider_connections.standard_connector.create"),
        "feature.iec.external_requests": ("operation", "iec.external_provider.request.dispatch"),
        "feature.iec.multi_institution": ("operation", "iec.institutional_profile.register.additional"),
        "feature.iec.provider_connectors": ("operation", "iec.provider_connector.attach"),
        "feature.iec.standard_submission": ("operation", "iec.general_acquisition.submit"),
    }
    assert subdomains == {
        "feature.trust_intelligence.page.trust_events.access": ("subdomain", "trust_intelligence:material_change")
    }
    assert set(retired) == {
        "feature.evidence.acquisition.custom_adapters",
        "feature.iec.custom_adapters",
        "feature.market_environment.connectors.manage",
    }
    assert {"BATCH1_FEATURE_OPERATION_ENTITLEMENT_RESOURCE_MAPPINGS", "BATCH1_FEATURE_SUBDOMAIN_ENTITLEMENT_RESOURCE_MAPPINGS"}.issubset(known_expansions)
    assert set(operations) | set(subdomains) | set(retired) == {
        "feature.dashboard.analytics.core",
        "feature.dashboard.analytics.advanced",
        "feature.evidence.acquisition.custom_adapters",
        "feature.evidence.acquisition.standard_connectors",
        "feature.iec.custom_adapters",
        "feature.iec.external_requests",
        "feature.iec.multi_institution",
        "feature.iec.provider_connectors",
        "feature.iec.standard_submission",
        "feature.market_environment.connectors.manage",
        "feature.trust_intelligence.page.trust_events.access",
    }


def test_dashboard_core_and_advanced_features_use_v2_workspace_authorization():
    tree = _tree("app/api/routes/dashboard_v2.py")
    overview_fn = _fn(tree, "get_institutional_overview_v2")
    advanced_fn = _fn(tree, "get_claims_verification_oversight_v2")

    overview_route = _decorator_call(overview_fn, "get", "/overview")
    advanced_route = _decorator_call(
        advanced_fn, "get", "/claims-verification-oversight"
    )

    # Overview membership/workspace authorization is supplied by its
    # V2 route-policy dependency rather than the legacy route decorator.
    assert "_require_workspace_member_scope" not in _dependency_names(overview_route)
    assert "_require_workspace_member_scope" in _dependency_names(advanced_route)

    source = _read("app/api/routes/dashboard_v2.py")
    overview_signature = ast.get_source_segment(source, overview_fn) or ""
    advanced_signature = ast.get_source_segment(source, advanced_fn) or ""

    assert "Depends(_DASHBOARD_READ)" in overview_signature
    assert "Depends(_DASHBOARD_READ)" in advanced_signature
    assert "Depends(_DASHBOARD_ANALYTICS_CORE_ACCESS)" in overview_signature
    assert "Depends(_DASHBOARD_ANALYTICS_ADVANCED_ACCESS)" in advanced_signature
    assert '_DASHBOARD_READ = require_route_policy("workspace.dashboard.read")' in source

    route_policy_source = _read("app/api/route_policy_dependencies.py")
    assert "get_v2_workspace_authorization" in route_policy_source
    assert "enforce_route_policy_effective_access" in route_policy_source

def test_standard_connector_gate_applies_to_creation_not_connection_tests():
    tree = _tree("app/api/routes/provider_connections.py")
    for path in ("/desktop/create", "/financial/create", "/gateway/create"):
        owner = next(
            n for n in tree.body if isinstance(n, ast.FunctionDef)
            and any(isinstance(d, ast.Call) and isinstance(d.func, ast.Attribute)
                    and d.func.attr == "post" and d.args
                    and isinstance(d.args[0], ast.Constant) and d.args[0].value == path
                    for d in n.decorator_list)
        )
        decorator = _decorator_call(owner, "post", path)
        assert "_STANDARD_CONNECTORS_MANAGE" in _dependency_names(decorator)
    source = _read("app/api/routes/provider_connections.py")
    assert '"/desktop/test"' in source and '"/financial/test"' in source and '"/gateway/test"' in source


def test_iec_multi_institution_is_conditional_and_provider_connector_gate_is_preserved():
    tree = _tree("app/api/routes/institutional_evidence_connectivity.py")
    create_profile = _decorator_call(_fn(tree, "create_profile"), "post", "/profiles")
    assert "_require_multi_institution_if_needed" in _dependency_names(create_profile)
    helper = ast.get_source_segment(_read("app/api/routes/institutional_evidence_connectivity.py"), _fn(tree, "_require_multi_institution_if_needed")) or ""
    assert "lifecycle_status = 'ACTIVE'" in helper
    assert "active_count" in helper and "_IEC_MULTI_INSTITUTION" in helper
    attach = _decorator_call(_fn(tree, "attach_source"), "post", "/profiles/{profile_id}/sources")
    create_system = _decorator_call(_fn(tree, "create_institutional_system"), "post", "/profiles/{profile_id}/institutional-sources")
    assert "_IEC_PROVIDER_CONNECTORS" in _dependency_names(attach)
    assert "_IEC_PROVIDER_CONNECTORS" in _dependency_names(create_system)
    assert "_IEC_SOURCE_TOPOLOGY_MANAGE" in _dependency_names(attach)
    assert "_IEC_INTERNAL_SYSTEMS_REGISTER" in _dependency_names(create_system)


def test_standard_submission_has_a_separate_mapped_entitlement_gate():
    tree = _tree("app/api/routes/iec_general_acquisition.py")
    fn = _fn(tree, "acquire_general_institutional_source_evidence")
    args = {arg.arg for arg in fn.args.args + fn.args.kwonlyargs}
    assert "commercial_access" in args
    source = _read("app/api/routes/iec_general_acquisition.py")
    assert '"iec.general_acquisition.submit"' in source
    assert '"feature.iec.standard_submission"' in source


def test_external_requests_gate_is_at_remote_dispatch_boundary_and_exempts_local_fixtures():
    source = _read("app/services/institutional_evidence_connectivity/general_acquisition_use_case.py")
    fn = _fn(_tree("app/services/institutional_evidence_connectivity/general_acquisition_use_case.py"), "execute_general_institutional_source_evidence")
    body = ast.get_source_segment(source, fn) or ""
    gate = body.find("_require_mapped_feature_entitlement(")
    dispatch = body.find("runtime.acquire(request=acquisition_request, plan=route_plan)")
    assert gate >= 0 and dispatch > gate
    assert "if not (local_sample or local_test_http)" in body
    assert '"feature.iec.external_requests"' in body
    assert '"iec.external_provider.request.dispatch"' in body


def test_trust_events_is_gated_on_the_existing_ti06_events_surface():
    tree = _tree("app/api/routes/trust_intelligence_v2.py")
    fn = _fn(tree, "get_trust_intelligence_subdomain_events")
    args = {arg.arg for arg in fn.args.args + fn.args.kwonlyargs}
    assert "trust_events_access" in args
    source = _read("app/api/routes/trust_intelligence_v2.py")
    assert '"trust_intelligence:material_change"' in source
    assert '"feature.trust_intelligence.page.trust_events.access"' in source
    assert 'Material Change only.' in source


def test_market_environment_global_connector_write_is_not_tenant_plan_mapped():
    source = _read("app/services/market_environment/api/routes.py")
    fn = _fn(_tree("app/services/market_environment/api/routes.py"), "update_connector")
    args = {arg.arg for arg in fn.args.args}
    assert "user" in args and "commercial_access" not in args
    assert "Depends(require_market_environment_platform_admin)" in source
    assert "MarketEnvironmentAuditEvent(workspace_id=None,provenance_scope=\"PLATFORM\"" in source
