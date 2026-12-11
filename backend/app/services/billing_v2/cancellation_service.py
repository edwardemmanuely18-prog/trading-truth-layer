from __future__ import annotations

import json
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .billing_account_service import get_active_billing_account
from .errors import BillingRecordNotFound, CancellationAlreadyPending


SUBSCRIPTION_FOR_ACCOUNT_SQL = text(
    """
    SELECT subscription_id, subscription_status, current_period_end,
           cancel_at_period_end
    FROM public.ttl_subscriptions_v2
    WHERE subscription_id = :subscription_id
      AND billing_account_id = :billing_account_id
    LIMIT 1
    """
)

LOCK_SUBSCRIPTION_CANCELLATION_SQL = text(
    "SELECT pg_advisory_xact_lock(hashtextextended(CAST(:subscription_id AS text), 0))"
)


COMMAND_BY_IDEMPOTENCY_SQL = text(
    """
    SELECT billing_command_id::text AS command_id, command_status, command_type,
           command_payload, requested_at
    FROM public.ttl_billing_commands_v2
    WHERE workspace_id = :workspace_id AND idempotency_key = :idempotency_key
    LIMIT 1
    """
)

OPEN_CANCELLATION_COMMAND_SQL = text(
    """
    SELECT billing_command_id::text AS command_id, command_status, command_type,
           command_payload, requested_at
    FROM public.ttl_billing_commands_v2
    WHERE subscription_id = :subscription_id
      AND command_type = 'cancel_subscription'
      AND command_status IN ('requested','processing')
    ORDER BY requested_at DESC
    LIMIT 1
    """
)


COMMAND_INSERT_SQL = text(
    """
    INSERT INTO public.ttl_billing_commands_v2 (
      billing_account_id, workspace_id, subscription_id, command_type,
      command_payload, requested_by_user_id, idempotency_key, command_status
    ) VALUES (
      :billing_account_id, :workspace_id, :subscription_id, 'cancel_subscription',
      CAST(:command_payload AS jsonb), :requested_by_user_id, :idempotency_key, 'requested'
    )
    RETURNING billing_command_id::text AS command_id, command_status,
              command_type, command_payload, requested_at
    """
)


def request_scheduled_cancellation(
    db: Session,
    *,
    workspace_id: int,
    requested_by_user_id: int,
    subscription_id: str,
    idempotency_key: str,
) -> dict:
    billing_account = get_active_billing_account(db, workspace_id)
    subscription = db.execute(
        SUBSCRIPTION_FOR_ACCOUNT_SQL,
        {
            "subscription_id": subscription_id,
            "billing_account_id": billing_account["billing_account_id"],
        },
    ).mappings().first()
    if not subscription:
        raise BillingRecordNotFound("subscription")
    scoped_key = f"workspace:{workspace_id}:{idempotency_key}"
    existing = db.execute(
        COMMAND_BY_IDEMPOTENCY_SQL,
        {"workspace_id": workspace_id, "idempotency_key": scoped_key},
    ).mappings().first()
    if existing:
        return dict(existing)

    # Serialize command creation without requiring UPDATE privileges on the
    # authoritative subscription table. The runtime role remains read-only.
    db.execute(
        LOCK_SUBSCRIPTION_CANCELLATION_SQL,
        {"subscription_id": subscription_id},
    )
    pending = db.execute(
        OPEN_CANCELLATION_COMMAND_SQL,
        {"subscription_id": subscription_id},
    ).mappings().first()
    if pending:
        raise CancellationAlreadyPending()

    if subscription["subscription_status"] not in {"active", "trialing", "past_due"}:
        raise ValueError("Only active, trialing or past-due subscriptions can be scheduled for cancellation.")
    if bool(subscription["cancel_at_period_end"]):
        raise ValueError("A cancellation is already scheduled for this subscription.")

    payload = {
        "effective_from": "next_billing_period",
        "requested_subscription_id": str(subscription_id),
    }
    try:
        row = db.execute(
            COMMAND_INSERT_SQL,
            {
                "billing_account_id": billing_account["billing_account_id"],
                "workspace_id": workspace_id,
                "subscription_id": subscription_id,
                "command_payload": json.dumps(payload, separators=(",", ":")),
                "requested_by_user_id": requested_by_user_id,
                "idempotency_key": scoped_key,
            },
        ).mappings().one()
        db.commit()
        return dict(row)
    except IntegrityError:
        db.rollback()
        existing = db.execute(
            COMMAND_BY_IDEMPOTENCY_SQL,
            {"workspace_id": workspace_id, "idempotency_key": scoped_key},
        ).mappings().first()
        if existing:
            return dict(existing)
        raise
