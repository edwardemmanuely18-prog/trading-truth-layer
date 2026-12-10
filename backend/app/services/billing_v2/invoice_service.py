from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session


LIST_INVOICES_SQL = text(
    """
    SELECT billing_invoice_id::text AS billing_invoice_id,
           billing_transaction_id::text AS billing_transaction_id,
           invoice_status, currency, total_minor,
           invoice_url, issued_at, due_at, paid_at, created_at
    FROM public.ttl_billing_invoices_v2
    WHERE billing_account_id = :billing_account_id
    ORDER BY COALESCE(issued_at, created_at) DESC
    LIMIT :limit
    """
)


def list_invoices(db: Session, billing_account_id, limit: int = 50) -> list[dict]:
    safe_limit = max(1, min(int(limit), 100))
    return [
        dict(row)
        for row in db.execute(
            LIST_INVOICES_SQL,
            {"billing_account_id": billing_account_id, "limit": safe_limit},
        ).mappings().all()
    ]
