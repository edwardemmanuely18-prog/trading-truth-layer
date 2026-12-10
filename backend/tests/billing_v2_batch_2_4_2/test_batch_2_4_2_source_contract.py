from pathlib import Path


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[2]


def test_v2_webhook_worker_uses_ownership_gate_before_mutation_handlers():
    worker = (_backend_root() / "app/services/billing_v2/processor/worker.py").read_text(encoding="utf-8")
    assert "from app.services.billing_v2.paddle.ownership import classify_v2_event_ownership" in worker
    process_event = worker.split("def _process_event(", 1)[1].split("def _lease_webhook(", 1)[0]
    assert process_event.index("classify_v2_event_ownership(") < process_event.index("_subscription_event(")
    assert process_event.index("classify_v2_event_ownership(") < process_event.index("_transaction_event(")
    assert "return ownership.result_code" in process_event


def test_worker_persists_result_code_and_keeps_non_v2_events_ignored():
    worker = (_backend_root() / "app/services/billing_v2/processor/worker.py").read_text(encoding="utf-8")
    assert '"ignored"\n            if outcome == "ignored" or outcome.startswith("ignored_")' in worker
    assert "processing_result_code = :result_code" in worker
    assert '"result_code": result_code' in worker


def test_ownership_classifier_requires_multiple_v2_signals_without_custom_data():
    source = (_backend_root() / "app/services/billing_v2/paddle/ownership.py").read_text(encoding="utf-8")
    assert "existing V2 subscription ID" in source
    assert "originating transaction_id" in source
    assert "mapped V2 price/product paired with the V2 Paddle customer mapping" in source
    assert "return EventOwnership(False, \"ignored_non_v2\"" in source
    assert "ManualReviewRequired(\"v2_provider_price_customer_unresolved\")" in source


def test_preflight_and_postcheck_are_read_only():
    sql_root = _backend_root() / "sql/billing_v2/batch_2_4_2"
    for name in ("00_preflight_read_only.sql", "02_postcheck_read_only.sql"):
        sql = (sql_root / name).read_text(encoding="utf-8").upper()
        assert "BEGIN TRANSACTION READ ONLY" in sql
        assert "ROLLBACK" in sql
        assert "ALTER TABLE" not in sql
        assert "INSERT INTO" not in sql
        assert "UPDATE PUBLIC." not in sql


def test_schema_migration_adds_only_nullable_result_code_and_preserves_rls():
    sql = (_backend_root() / "sql/billing_v2/batch_2_4_2/01_add_webhook_processing_result_code.sql").read_text(encoding="utf-8").lower()
    assert "add column if not exists processing_result_code text" in sql
    assert "processing_result_code is null" in sql
    assert "relrowsecurity" in sql and "relforcerowsecurity" in sql
    assert "has_table_privilege('ttl_app_runtime'" in sql
    assert "has_table_privilege('ttl_billing_processor_worker'" in sql
    assert "ttl_billing_v1" not in sql
    assert "ttl_billing_v2_enabled" not in sql


def test_no_live_activation_or_provider_configuration_added():
    worker = (_backend_root() / "app/services/billing_v2/processor/worker.py").read_text(encoding="utf-8")
    ownership = (_backend_root() / "app/services/billing_v2/paddle/ownership.py").read_text(encoding="utf-8")
    assert "PADDLE_V2_API_KEY" not in ownership
    assert "PADDLE_V2_WEBHOOK_SECRET" not in ownership
    assert "TTL_BILLING_V2_ENABLED = True" not in worker
    assert "TTL_BILLING_PROCESSOR_ENABLED = True" not in worker
