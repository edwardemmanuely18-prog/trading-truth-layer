from pathlib import Path


HERE = Path(__file__).resolve()
if (HERE.parents[1] / "payload").exists():
    PACKAGE = HERE.parents[1]
    APP = PACKAGE / "payload/backend/app"
    REPLACEMENTS = PACKAGE / "payload/replacements/backend/app"
    SQL = PACKAGE / "sql"
else:
    PROJECT = HERE.parents[3]
    APP = PROJECT / "backend/app"
    REPLACEMENTS = APP
    SQL = PROJECT / "backend/sql/billing_v2/batch_2_1"


def test_webhook_route_verifies_before_insert_and_uses_insert_only_contract():
    route = (REPLACEMENTS / "api/routes/billing_v2.py").read_text(encoding="utf-8")
    verifier = route.index("verify_paddle_signature(")
    inbox_insert = route.index("INSERT INTO public.ttl_paddle_webhook_events_v2")
    assert verifier < inbox_insert
    assert "set_config('ttl.paddle_webhook_verified', 'true', true)" in route
    assert "ON CONFLICT (paddle_event_id) DO NOTHING" in route
    assert "RETURNING" not in route[inbox_insert:]


def test_processor_uses_separate_database_service_and_skip_locked_claims():
    worker = (APP / "services/billing_v2/processor/worker.py").read_text(encoding="utf-8")
    db = (REPLACEMENTS / "core/db.py").read_text(encoding="utf-8")
    assert '"billing_processor": ("ttl_billing_processor_worker"' in db
    assert "TTL_DATABASE_SERVICE=billing_processor" in worker
    assert worker.count("FOR UPDATE SKIP LOCKED") >= 2
    assert "TTL_BILLING_PROCESSOR_MAX_ATTEMPTS" in worker
    assert "provider_request_started_at" in worker
    assert "ambiguous_transaction_create" in worker


def test_entitlement_materialization_is_approved_typed_and_tenant_scoped():
    module = (APP / "services/billing_v2/processor/entitlements.py").read_text(encoding="utf-8")
    assert "pev.proposal_status" in module
    assert 'row["proposal_status"] != "approved"' in module
    assert 'row["lifecycle_status"] != "active"' in module
    assert 'has_validated_resource_mapping' in module
    assert "validate_entitlement_value" in module
    # Mapping revocation is billing-account-wide, not restricted to only the
    # subscription that happened to trigger the current webhook.
    unmapped_query = module.split("_REVOKE_UNMAPPED_SUBSCRIPTION_GRANTS_SQL", 1)[1].split(")\n\n_PREVIOUS_GRANT", 1)[0]
    assert "source_reference = :source_reference" not in unmapped_query
    assert "blocked_entitlement_reasons" in module
    assert "snapshot_sha256" in module


def test_processor_migration_keeps_api_authority_separate():
    migration = (SQL / "01_schema_and_processor_role.sql").read_text(encoding="utf-8")
    assert "CREATE ROLE ttl_billing_processor_worker LOGIN INHERIT" in migration
    assert "NOBYPASSRLS" in migration
    assert "WITH INHERIT TRUE, SET TRUE" in migration
    assert "ttl_app_runtime acquired processor membership" in migration
    assert "API runtime has authoritative billing/entitlement write privileges" in migration
    assert "Batch 2.0 workspace billing-account bootstrap must complete" in migration
    assert "am.admin_option" in migration
    assert "membership has ADMIN OPTION" in migration


def test_no_new_v1_or_alternative_billing_provider_authority():
    roots = [APP / "services/billing_v2/processor", APP / "services/billing_v2/paddle", REPLACEMENTS / "services/billing_v2/paddle/client.py", REPLACEMENTS / "api/routes/billing_v2.py"]
    forbidden = (
        "app.services.billing_service",
        "app.services.paddle_service",
        "stripe.Subscription",
        "lemonsqueezy",
    )
    for root in roots:
        files = [root] if root.is_file() else list(root.rglob("*.py"))
        for path in files:
            source = path.read_text(encoding="utf-8").lower()
            for token in forbidden:
                assert token.lower() not in source, f"forbidden authority {token} in {path}"


def test_worker_runner_has_one_shot_and_continuous_modes_and_separate_feature_gates():
    runner = (APP / "scripts/run_billing_processor.py").read_text(encoding="utf-8")
    assert '"--once"' in runner
    assert "TTL_DATABASE_SERVICE" in runner
    assert "TTL_BILLING_V2_ENABLED" in runner
    assert "TTL_BILLING_PROCESSOR_ENABLED" in runner
    assert "run_batch" in runner and "run_forever" in runner


def test_read_only_preflight_contains_no_mutating_statements():
    preflight = (SQL / "00_preflight_read_only.sql").read_text(encoding="utf-8").upper()
    assert "SELECT " in preflight
    for token in ("\nALTER ", "\nCREATE ", "\nDROP ", "\nINSERT ", "\nUPDATE ", "\nDELETE ", "\nGRANT ", "\nREVOKE "):
        assert token not in preflight


def test_schema_migration_is_transactional_and_does_not_set_credentials_or_enable_flags():
    migration = (SQL / "01_schema_and_processor_role.sql").read_text(encoding="utf-8").upper()
    assert migration.lstrip().startswith("-- TTL BATCH 2.1")
    assert "\nBEGIN;" in migration and "\nCOMMIT;" in migration
    assert "PASSWORD" not in migration
    assert "ALTER ROLE TTL_BILLING_PROCESSOR_WORKER" in migration
    assert "TTL_BILLING_V2_ENABLED" not in migration
