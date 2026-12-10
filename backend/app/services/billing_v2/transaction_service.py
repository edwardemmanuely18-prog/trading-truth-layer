from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session


LIST_TRANSACTIONS_SQL = text(
    """
    SELECT billing_transaction_id::text AS billing_transaction_id,
           subscription_id::text AS subscription_id,
           transaction_status, currency, subtotal_minor, tax_minor, total_minor,
           provider_occurred_at, created_at
    FROM public.ttl_billing_transactions_v2
    WHERE billing_account_id = :billing_account_id
    ORDER BY created_at DESC
    LIMIT :limit
    """
)


def list_transactions(db: Session, billing_account_id, limit: int = 50) -> list[dict]:
    safe_limit = max(1, min(int(limit), 100))
    return [
        dict(row)
        for row in db.execute(
            LIST_TRANSACTIONS_SQL,
            {"billing_account_id": billing_account_id, "limit": safe_limit},
        ).mappings().all()
    ]
