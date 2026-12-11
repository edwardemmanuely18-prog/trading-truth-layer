from __future__ import annotations

from pathlib import Path


def _backend_root() -> Path:
    path = Path(__file__).resolve()
    for parent in path.parents:
        if (parent / "app" / "services" / "billing_v2" / "catalogue_service.py").is_file():
            return parent
    raise AssertionError("Could not resolve backend root")


def test_published_catalogue_requires_product_mapping_without_returning_provider_ids():
    source = (_backend_root() / "app/services/billing_v2/catalogue_service.py").read_text(encoding="utf-8")
    published_sql = source.split("PUBLISHED_CATALOGUE_SQL = text(", 1)[1].split("PURCHASABLE_PRICE_SQL = text(", 1)[0]
    published_select = published_sql.split("FROM public.ttl_plan_versions_v2", 1)[0]
    assert "p.paddle_product_id IS NOT NULL" in published_sql
    assert "pr.paddle_price_id IS NOT NULL" in published_sql
    assert "p.paddle_product_id" not in published_select
    assert "pr.paddle_price_id" not in published_select
    assert source.count("p.paddle_product_id IS NOT NULL") == 3
    assert source.count("pr.paddle_price_id IS NOT NULL") == 3


def test_checkout_processor_requires_product_and_price_mapping_before_provider_write():
    source = (_backend_root() / "app/services/billing_v2/processor/worker.py").read_text(encoding="utf-8")
    claim_start = source.index("_CLAIM_CHECKOUT_SQL")
    claim_end = source.index("_CLAIM_COMMAND_SQL", claim_start)
    claim_sql = source[claim_start:claim_end]
    assert "p.paddle_product_id" in claim_sql
    guard_start = source.index('paddle_product_id = str(checkout.get("paddle_product_id")')
    guard_end = source.index("customer_id = _ensure_paddle_customer", guard_start)
    guard = source[guard_start:guard_end]
    assert 'r"pro_[a-z0-9]{26}"' in guard
    assert '"checkout_paddle_product_id_invalid"' in guard
    assert 'r"pri_[a-z0-9]{26}"' in guard
    assert '"checkout_paddle_price_id_invalid"' in guard


def test_public_catalogue_still_strips_provider_identifiers():
    source = (_backend_root() / "app/api/routes/billing_v2.py").read_text(encoding="utf-8")
    start = source.index("def get_public_billing_catalogue")
    end = source.index("@router.get", start)
    route = source[start:end]
    assert '"paddle_product_id"' not in route
    assert '"paddle_price_id"' not in route


def test_neon_mapping_migration_is_draft_only_and_does_not_touch_v1():
    sql = (_backend_root() / "sql/billing_v2/batch_2_4_1/01_bind_live_paddle_catalogue.sql").read_text(encoding="utf-8").lower()
    for product_id in (
        "pro_01m7ts863ysq765gv873ph33ak",
        "pro_01m7ts95g93v5nfymqsq88t6yq",
        "pro_01m7tsa1nehb1p66sgpy9z9ds7",
    ):
        assert product_id in sql
    for price_id in (
        "pri_01m7tsw3kn68h8h2k2mgj764v6",
        "pri_01m7tsyp5hgrz1crddat5kcv24",
        "pri_01m7tt2ksxwfzvbat75ky3wzb9",
        "pri_01m7tt48ke1ph9t6a55etyc2xk",
        "pri_01m7tt73ebk55w3az4vr4vc8kz",
        "pri_01m7tt8a82e2kp1xkb80n4p9zw",
    ):
        assert price_id in sql
    assert "lifecycle_status='published'" not in sql
    assert "update public.ttl_subscriptions_v2" not in sql
    assert "update public.ttl_products" not in sql
    assert "sandbox must remain provider-unmapped" in sql
    assert "add column if not exists paddle_product_id text" in sql
    assert "v_product_updated <> 3" in sql
    assert "v_price_updated <> 6" in sql
    assert "paddle_product_id=v.provider_product_id" in sql
    assert "create index if not exists ix_ttl_plan_versions_v2_paddle_product_id_v241" in sql
    assert "create unique index if not exists uq_ttl_plan_versions_v2_paddle_product_id_v241" not in sql
    assert "different internal product or plan family" in sql
    assert "where not (existing.product_key='ttl_platform' and existing.plan_key=v.plan_key)" in sql
    assert "target_pr.price_version_id=pr.price_version_id" in sql
    assert "paddle_price_id=v.provider_price_id" in sql


def test_preflight_and_postcheck_are_read_only():
    sql_root = _backend_root() / "sql/billing_v2/batch_2_4_1"
    assert "BEGIN TRANSACTION READ ONLY" in (sql_root / "00_preflight_read_only.sql").read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY" in (sql_root / "02_postcheck_read_only.sql").read_text(encoding="utf-8")
    postcheck = (sql_root / "02_postcheck_read_only.sql").read_text(encoding="utf-8")
    assert "unexpected_temporary_policy_count" in postcheck
    assert "ttl_batch_241_temp_owner_update_plan" in postcheck
    assert "ttl_batch_241_temp_owner_update_price" in postcheck


def test_mapping_migration_uses_scoped_transaction_only_owner_update_policies():
    sql = (_backend_root() / "sql/billing_v2/batch_2_4_1/01_bind_live_paddle_catalogue.sql").read_text(encoding="utf-8")
    assert "CREATE POLICY ttl_batch_241_temp_owner_update_plan" in sql
    assert "CREATE POLICY ttl_batch_241_temp_owner_update_price" in sql
    assert "FOR UPDATE TO neondb_owner" in sql
    assert "DROP POLICY ttl_batch_241_temp_owner_update_plan" in sql
    assert "DROP POLICY ttl_batch_241_temp_owner_update_price" in sql
    assert sql.index("DROP POLICY ttl_batch_241_temp_owner_update_plan") < sql.index("COMMIT;")
    assert "version_number=1 AND lifecycle_status='draft'" in sql
