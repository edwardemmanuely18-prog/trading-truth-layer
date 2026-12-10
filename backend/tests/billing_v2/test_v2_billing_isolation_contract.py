from pathlib import Path

HERE = Path(__file__).resolve()
if (HERE.parents[1] / "payload").exists():
    PACKAGE_LAYOUT = True
    PACKAGE_ROOT = HERE.parents[1]
    APP_ROOT = PACKAGE_ROOT / "payload/backend/app"
    SQL_ROOT = PACKAGE_ROOT / "sql"
    REPO_ROOT = None
else:
    # Installed location: <project>/backend/tests/billing_v2/.
    PACKAGE_LAYOUT = False
    REPO_ROOT = HERE.parents[3]
    APP_ROOT = REPO_ROOT / "backend/app"
    SQL_ROOT = REPO_ROOT / "backend/sql/billing_v2/batch_2_0"


def test_v2_billing_package_does_not_import_v1_billing_authority():
    source_roots = [
        APP_ROOT / "services/billing_v2",
        APP_ROOT / "api/routes/billing_v2.py",
    ]
    forbidden = (
        "app.services.billing_service",
        "app.services.paddle_service",
        "app.services.entitlements",
        "app.services.billing.core",
        "app.api.routes.billing import",
    )
    for root in source_roots:
        files = [root] if root.is_file() else list(root.rglob("*.py"))
        for path in files:
            text = path.read_text(encoding="utf-8")
            for forbidden_import in forbidden:
                assert forbidden_import not in text, f"{forbidden_import} imported by {path}"


def test_billing_api_uses_authorization_v2_and_fails_closed_by_default():
    route = (APP_ROOT / "api/routes/billing_v2.py").read_text(encoding="utf-8")
    assert "app.api.authorization_v2_deps" in route
    assert "require_v2_capability(\"billing.read\")" in route
    assert "require_v2_capability(\"billing.checkout.create\")" in route
    assert "require_v2_capability(\"billing.subscription.cancel\")" in route
    assert "TTL_BILLING_V2_ENABLED" in route
    assert 'False' in route


def test_workspace_bootstrap_never_creates_subscription_or_entitlement_grant():
    sql = (SQL_ROOT / "01_bootstrap_workspace_billing_accounts.sql").read_text(encoding="utf-8")
    assert "INSERT INTO public.ttl_billing_accounts_v2" in sql
    assert "INSERT INTO public.ttl_billing_account_workspaces_v2" in sql
    assert "INSERT INTO public.ttl_billing_audit_events_v2" in sql
    assert "INSERT INTO public.ttl_subscriptions_v2" not in sql
    assert "INSERT INTO public.ttl_entitlement_grants_v2" not in sql
    assert "SECURITY DEFINER" in sql
    assert "SET search_path = pg_catalog, public" in sql
    assert "TO ttl_app_runtime" not in sql
    assert "TO ttl_billing_processor" not in sql


def test_provider_lifecycle_ordering_is_fail_closed():
    from app.services.billing_v2.lifecycle_service import (
        ProviderEventDisposition,
        classify_provider_event_order,
        normalize_paddle_subscription_status,
    )
    from datetime import datetime, timezone, timedelta

    now = datetime.now(timezone.utc)
    assert normalize_paddle_subscription_status("active") == "active"
    assert normalize_paddle_subscription_status("canceled") == "canceled"
    assert normalize_paddle_subscription_status("unexpected") == "unknown"
    assert classify_provider_event_order(
        incoming_event_id="evt_new", incoming_occurred_at=now + timedelta(seconds=1),
        current_event_id="evt_old", current_occurred_at=now,
    ) is ProviderEventDisposition.APPLY
    assert classify_provider_event_order(
        incoming_event_id="evt_old", incoming_occurred_at=now - timedelta(seconds=1),
        current_event_id="evt_new", current_occurred_at=now,
    ) is ProviderEventDisposition.STALE
    assert classify_provider_event_order(
        incoming_event_id="evt_same", incoming_occurred_at=now,
        current_event_id="evt_same", current_occurred_at=now,
    ) is ProviderEventDisposition.DUPLICATE
    assert classify_provider_event_order(
        incoming_event_id="evt_other", incoming_occurred_at=now,
        current_event_id="evt_current", current_occurred_at=now,
    ) is ProviderEventDisposition.RECONCILIATION_REQUIRED


def test_checkout_catalogue_refuses_unapproved_entitlement_values():
    catalogue = (APP_ROOT / "services/billing_v2/catalogue_service.py").read_text(encoding="utf-8")
    assert "ttl_plan_entitlement_values_v2" in catalogue
    assert "proposal_status <> 'approved'" in catalogue


def test_cancellation_requests_are_serialized_and_duplicate_commands_blocked():
    cancellation = (APP_ROOT / "services/billing_v2/cancellation_service.py").read_text(encoding="utf-8")
    assert "pg_advisory_xact_lock" in cancellation
    assert "FOR UPDATE" not in cancellation
    assert "OPEN_CANCELLATION_COMMAND_SQL" in cancellation
    assert "CancellationAlreadyPending" in cancellation


def test_billing_account_bootstrap_rejects_ambiguous_effectivity():
    sql = (SQL_ROOT / "01_bootstrap_workspace_billing_accounts.sql").read_text(encoding="utf-8")
    assert "Future-dated rows marked active exist" in sql
    assert "effective active workspace mapping points to a non-active billing account" in sql


def test_installer_disables_legacy_billing_router_by_default():
    if PACKAGE_LAYOUT:
        installer = (PACKAGE_ROOT / "installer/INSTALL_TTL_BATCH_2_0_BILLING_V2.ps1").read_text(encoding="utf-8")
        assert "TTL_BILLING_V1_COMPATIBILITY_ENABLED: bool = False" in installer
        assert "from app.api.routes import billing" in installer
        assert "TTL_BILLING_V1_COMPATIBILITY_ENABLED" in installer
    else:
        main = (REPO_ROOT / "backend/app/main.py").read_text(encoding="utf-8")
        config = (REPO_ROOT / "backend/app/core/config.py").read_text(encoding="utf-8")
        assert "TTL_BILLING_V1_COMPATIBILITY_ENABLED" in main
        assert 'if bool(getattr(settings, "TTL_BILLING_V1_COMPATIBILITY_ENABLED", False))' in main
        assert "TTL_BILLING_V1_COMPATIBILITY_ENABLED: bool = False" in config
        assert "from app.api.routes.billing import router as billing_router" not in main.split('if bool(getattr(settings, "TTL_BILLING_V1_COMPATIBILITY_ENABLED", False)):', 1)[0]
