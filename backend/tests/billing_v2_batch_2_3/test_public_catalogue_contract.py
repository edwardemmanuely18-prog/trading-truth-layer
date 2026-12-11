from __future__ import annotations

import ast
from pathlib import Path


def _backend_root() -> Path:
    path = Path(__file__).resolve()
    for parent in path.parents:
        if (parent / "app" / "api" / "routes" / "billing_v2.py").is_file():
            return parent
    raise AssertionError("Could not resolve the backend root")


def _top_level_dict(source: str, assignment_name: str) -> dict[str, str]:
    tree = ast.parse(source)
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        if any(
            isinstance(target, ast.Name) and target.id == assignment_name
            for target in node.targets
        ):
            value = ast.literal_eval(node.value)
            assert isinstance(value, dict)
            return value
    raise AssertionError(f"Missing top-level mapping: {assignment_name}")


def test_public_catalogue_route_is_read_only_and_uses_public_display_projection():
    source_path = _backend_root() / "app" / "api" / "routes" / "billing_v2.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    route = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "get_public_billing_catalogue"
    )

    decorator_source = ast.get_source_segment(source, route.decorator_list[0]) or ""
    assert 'router.get("/catalogue/public")' in decorator_source
    route_source = ast.get_source_segment(source, route) or ""
    assert "list_public_catalogue_prices" in route_source
    assert "list_purchasable_prices" in route_source
    assert "checkout_enabled" in route_source
    assert "public_fields" in route_source
    assert "require_v2_capability" not in (ast.get_source_segment(source, route) or "")


def test_public_catalogue_projection_never_serializes_internal_processor_identifiers():
    source_path = _backend_root() / "app" / "api" / "routes" / "billing_v2.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    route = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "get_public_billing_catalogue"
    )
    route_source = ast.get_source_segment(source, route) or ""
    for internal_field in ("plan_version_id", "price_version_id", "paddle_price_id", "billing_account_id"):
        assert internal_field not in route_source
    for public_field in ("plan_key", "plan_label", "billing_interval", "currency", "amount_minor"):
        assert f'"{public_field}"' in route_source
    assert "version_number" not in route_source


def test_public_display_catalogue_is_available_without_enabling_billing_runtime():
    source_path = _backend_root() / "app" / "api" / "routes" / "billing_v2.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    route = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "get_public_billing_catalogue"
    )
    route_source = ast.get_source_segment(source, route) or ""
    assert "list_public_catalogue_prices" in route_source
    assert "_ensure_v2_enabled" not in route_source
    assert "_checkout_activation_ready(paid_rows)" in route_source
    assert "list_purchasable_prices(db)" in route_source

def test_catalogue_service_filters_to_published_paddle_linked_prices():
    source_path = _backend_root() / "app" / "services" / "billing_v2" / "catalogue_service.py"
    source = source_path.read_text(encoding="utf-8")
    assert "product.lifecycle_status = 'published'" in source
    assert "p.lifecycle_status = 'published'" in source
    assert "pr.lifecycle_status = 'published'" in source
    assert "pr.paddle_price_id IS NOT NULL" in source
    assert "pev.proposal_status <> 'approved'" in source
    assert "pr.amount_minor > 0" in source


def test_claims_page_gate_has_a_minimal_domain_authorized_entitlement_endpoint():
    """Claims read access is derived from the canonical Claim Operations domain grant."""
    backend = _backend_root()
    source_path = backend / "app" / "api" / "routes" / "entitlements_v2.py"
    source = source_path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    route = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "get_page_access_entitlement_decision"
    )
    route_source = ast.get_source_segment(source, route) or ""
    decorator_source = ast.get_source_segment(source, route.decorator_list[0]) or ""

    assert 'router.get("/workspaces/{workspace_id}/page-access/{entitlement_key}")' in decorator_source
    assert "Depends(get_v2_workspace_authorization)" in route_source
    assert "_ensure_enabled()" in route_source
    assert "_authorized_workspace(workspace_id, access)" in route_source
    assert "SUPPORTED_PAGE_ACCESS_ENTITLEMENTS" in route_source
    assert "SUPPORTED_PAGE_ACCESS_DOMAINS[entitlement_key]" in route_source
    assert "require_domain_level(" in route_source
    assert "access.effective_access" in route_source
    assert '"read_only"' in route_source

    domain_map = _top_level_dict(source, "SUPPORTED_PAGE_ACCESS_DOMAINS")
    assert domain_map["feature.claims.read"] == "claim_operations"

    # This exercises the actual resolver mapping: a read-only Claim Operations
    # assignment derives claims.read but does not derive claims.manage.
    from app.services.authorization_v2.member_access_resolver import capabilities_for_domain_access

    claims_capabilities = capabilities_for_domain_access({"claim_operations": "read_only"})
    assert "claims.read" in claims_capabilities
    assert "claims.manage" not in claims_capabilities

    assert '"granted"' in route_source
    assert '"reason"' in route_source
    assert "billing_account_id" not in route_source
    assert "paddle_price_id" not in route_source


def test_claims_and_claim_operations_route_trees_use_the_v2_page_gate():
    source_root = _backend_root().parent
    relative_layouts = (
        Path("frontend/src/app/workspace/[workspaceId]/claims/layout.tsx"),
        Path("frontend/src/app/workspace/[workspaceId]/claim-operations/layout.tsx"),
    )
    for relative in relative_layouts:
        layout = source_root / relative
        assert layout.is_file(), f"Missing entitlement-aware route layout: {relative}"
        source = layout.read_text(encoding="utf-8")
        assert "EntitlementPageGate" in source
        if relative.parts[-2] == "claims":
            assert 'entitlementKey="feature.claims.read"' in source
        else:
            assert 'entitlementKey="feature.claim_operations.access"' in source


def test_public_display_catalogue_allows_only_published_free_sandbox_without_paddle_ids():
    source_path = _backend_root() / "app" / "services" / "billing_v2" / "catalogue_service.py"
    source = source_path.read_text(encoding="utf-8")
    assert "PUBLIC_DISPLAY_CATALOGUE_SQL" in source
    sandbox_branch = source.split("PUBLIC_DISPLAY_CATALOGUE_SQL", 1)[1].split("PURCHASABLE_PRICE_SQL", 1)[0]
    for guard in (
        "p.plan_key = 'sandbox'",
        "p.paddle_product_id IS NULL",
        "pr.paddle_price_id IS NULL",
        "pr.amount_minor = 0",
        "pr.currency = 'USD'",
    ):
        assert guard in sandbox_branch
    for paid_guard in (
        "p.plan_key IN ('professional', 'firm', 'institutional')",
        "p.paddle_product_id IS NOT NULL",
        "pr.paddle_price_id IS NOT NULL",
        "pr.amount_minor > 0",
    ):
        assert paid_guard in sandbox_branch


def test_paid_checkout_price_query_excludes_sandbox_and_keeps_paddle_requirements():
    source_path = _backend_root() / "app" / "services" / "billing_v2" / "catalogue_service.py"
    source = source_path.read_text(encoding="utf-8")
    paid_sql = source.split("PURCHASABLE_PRICE_SQL", 1)[1].split("def list_public_catalogue_prices", 1)[0]
    assert "p.plan_key = :plan_key" in paid_sql
    assert "p.paddle_product_id IS NOT NULL" in paid_sql
    assert "pr.paddle_price_id IS NOT NULL" in paid_sql
    assert "pr.amount_minor > 0" in paid_sql
