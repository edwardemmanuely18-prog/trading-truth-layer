from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.orm import Session


LATEST_SUBSCRIPTION_SQL = text(
    """
    SELECT s.subscription_id::text AS subscription_id,
           s.subscription_status,
           s.current_period_start,
           s.current_period_end,
           s.past_due_since,
           s.grace_period_ends_at,
           s.cancel_at_period_end,
           s.scheduled_change,
           s.created_at,
           p.plan_key,
           p.plan_label,
           p.version_number,
           pr.billing_interval,
           pr.currency,
           pr.amount_minor
    FROM public.ttl_subscriptions_v2 AS s
    JOIN public.ttl_plan_versions_v2 AS p
      ON p.plan_version_id = s.plan_version_id
    LEFT JOIN public.ttl_price_versions_v2 AS pr
      ON pr.price_version_id = s.price_version_id
    WHERE s.billing_account_id = :billing_account_id
    ORDER BY s.created_at DESC, s.subscription_id DESC
    LIMIT 1
    """
)


def get_latest_subscription(db: Session, billing_account_id) -> dict | None:
    row = db.execute(
        LATEST_SUBSCRIPTION_SQL,
        {"billing_account_id": billing_account_id},
    ).mappings().first()
    return dict(row) if row else None
