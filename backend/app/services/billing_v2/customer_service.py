from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session


PADDLE_CUSTOMER_BY_ACCOUNT_SQL = text(
    """
    SELECT customer_status, created_at, updated_at
    FROM public.ttl_paddle_customers_v2
    WHERE billing_account_id = :billing_account_id
    LIMIT 1
    """
)


def get_customer_association_status(db: Session, billing_account_id) -> dict | None:
    """Return safe association metadata; never expose provider credentials or IDs."""
    row = db.execute(
        PADDLE_CUSTOMER_BY_ACCOUNT_SQL,
        {"billing_account_id": billing_account_id},
    ).mappings().first()
    return dict(row) if row else None


def get_paddle_customer_id_for_processor(db: Session, billing_account_id) -> str | None:
    """Internal-only lookup for the future billing processor worker."""
    row = db.execute(
        text(
            "SELECT paddle_customer_id FROM public.ttl_paddle_customers_v2 "
            "WHERE billing_account_id = :billing_account_id AND customer_status = 'active' LIMIT 1"
        ),
        {"billing_account_id": billing_account_id},
    ).first()
    return str(row[0]) if row else None
