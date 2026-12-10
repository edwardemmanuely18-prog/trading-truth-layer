from __future__ import annotations

from pathlib import Path


def _backend_root() -> Path:
    path = Path(__file__).resolve()
    for parent in path.parents:
        if (parent / "app" / "services" / "billing_v2" / "catalogue_service.py").is_file():
            return parent
    raise AssertionError("Could not resolve backend root")


def test_sandbox_database_migration_is_branch_guarded_and_preserves_paid_price_requirements():
    backend = _backend_root()
    source = (
        backend
        / "sql/billing_v2/batch3_sandbox_publication_v2/01_sandbox_no_checkout_publication_guard.sql"
    ).read_text(encoding="utf-8")

    assert "current_database() <> 'neondb'" in source
    assert "current_user <> 'neondb_owner'" in source
    assert "DROP CONSTRAINT IF EXISTS ck_ttl_published_plan_has_paddle_product_v241" in source
    assert "DROP CONSTRAINT IF EXISTS ck_ttl_published_price_complete_v2" in source
    assert "ck_ttl_sandbox_plan_has_no_paddle_product_v2" in source
    assert "sandbox_price_must_be_usd_zero_and_unlinked_to_paddle" in source
    assert "zero_price_is_reserved_for_sandbox_plan" in source
    assert "published_paid_price_requires_positive_amount_and_paddle_product_price_ids" in source


def test_sandbox_publication_trigger_fails_closed_on_unapproved_values_and_unverified_mappings():
    backend = _backend_root()
    source = (
        backend
        / "sql/billing_v2/batch3_sandbox_publication_v2/01_sandbox_no_checkout_publication_guard.sql"
    ).read_text(encoding="utf-8")

    assert "v_plan_value_count <> 150" in source
    assert "v_unapproved_value_count <> 0" in source
    assert "v_missing_value_count <> 0" in source
    assert "v_reserved_value_count <> 0" in source
    assert "v_inactive_definition_count <> 0" in source
    assert "v_missing_or_unverified_mapping_count <> 0" in source
    assert "m.mapping_status <> 'validated'" in source
    assert "v_price_count <> 2" in source
    assert "v_bad_price_count <> 0" in source


def test_public_catalogue_projection_is_split_from_paid_checkout_catalogue():
    backend = _backend_root()
    service = (backend / "app/services/billing_v2/catalogue_service.py").read_text(encoding="utf-8")
    route = (backend / "app/api/routes/billing_v2.py").read_text(encoding="utf-8")

    assert "PUBLIC_DISPLAY_CATALOGUE_SQL" in service
    assert "def list_public_catalogue_prices" in service
    assert "def list_purchasable_prices" in service
    assert "p.plan_key = 'sandbox'" in service
    assert "pr.amount_minor = 0" in service
    assert "pr.paddle_price_id IS NULL" in service
    assert "p.plan_key IN ('professional', 'firm', 'institutional')" in service
    assert "pr.amount_minor > 0" in service

    public_route = route.split('def get_public_billing_catalogue', 1)[1].split("@router.get", 1)[0]
    assert "list_public_catalogue_prices(db)" in public_route
    assert "list_purchasable_prices(db)" in public_route
    assert "_checkout_activation_ready(paid_rows)" in public_route
    assert "_ensure_v2_enabled()" not in public_route
    assert '"version_number"' not in public_route
    assert '"paddle_price_id"' not in public_route


def test_public_pricing_component_displays_published_sandbox_as_free_without_checkout():
    frontend = _backend_root().parent / "frontend"
    source = (frontend / "src/components/billing/PricingCatalogue.tsx").read_text(encoding="utf-8")

    assert 'plan === "Sandbox" ? row.amount_minor === 0 : row.amount_minor > 0' in source
    assert 'planName === "Sandbox" ? "Free" : formatMinorAmount' in source
    assert "No subscription checkout" in source
    assert 'planName === "Sandbox" ? (' in source
    assert 'disabled={!price || price.source !== "published" || !checkoutEnabled || authLoading}' in source
