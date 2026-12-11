from app.services.entitlements_v2 import maintenance


def test_monthly_window_selection_is_fair_across_continuous_batches():
    sql = str(maintenance._CURRENT_MONTHLY_WINDOWS_SQL)
    assert "LEFT JOIN public.ttl_usage_aggregates_v2 ag" in sql
    assert "ORDER BY MAX(ag.calculated_at) ASC NULLS FIRST" in sql
    assert "LIMIT :limit" in sql


def test_expiry_worker_preserves_unknown_after_send_reconciliation_holds():
    sql = str(maintenance._EXPIRE_RESERVATIONS_SQL)
    assert "NOT EXISTS" in sql
    assert "unknown_after_send" in sql
    assert "reconciliation_hold" in sql
    assert "FOR UPDATE OF r SKIP LOCKED" in sql
