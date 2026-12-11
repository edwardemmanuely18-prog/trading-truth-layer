from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .billing_account_service import get_active_billing_account
from .catalogue_service import resolve_purchasable_price
from .errors import (
    ActiveSubscriptionExists,
    BillingIdempotencyConflict,
    CheckoutAlreadyInProgress,
)


CHECKOUT_BY_IDEMPOTENCY_SQL = text(
    """
    SELECT checkout_attempt_id::text AS checkout_attempt_id,
           checkout_status, paddle_transaction_id, checkout_url, expires_at,
           created_at,
           provider_custom_data->>'ttl_plan_key' AS plan_key,
           provider_custom_data->>'ttl_billing_interval' AS billing_interval,
           provider_custom_data->>'ttl_currency' AS currency,
           NULLIF(provider_custom_data->>'ttl_amount_minor', '')::bigint AS amount_minor,
           processor_status, last_processor_error_code,
           plan_version_id::text AS plan_version_id,
           price_version_id::text AS price_version_id
    FROM public.ttl_checkout_attempts_v2
    WHERE workspace_id = :workspace_id
      AND idempotency_key = :idempotency_key
    LIMIT 1
    """
)

CHECKOUT_INSERT_SQL = text(
    """
    INSERT INTO public.ttl_checkout_attempts_v2 (
      checkout_attempt_id, billing_account_id, workspace_id,
      plan_version_id, price_version_id, requested_by_user_id,
      idempotency_key, checkout_status, provider_custom_data, expires_at
    ) VALUES (
      :checkout_attempt_id, :billing_account_id, :workspace_id,
      :plan_version_id, :price_version_id, :requested_by_user_id,
      :idempotency_key, 'created', CAST(:provider_custom_data AS jsonb), :expires_at
    )
    RETURNING checkout_attempt_id::text AS checkout_attempt_id,
              checkout_status, paddle_transaction_id, checkout_url,
              expires_at, created_at
    """
)

CHECKOUT_READ_SQL = text(
    """
    SELECT checkout_attempt_id::text AS checkout_attempt_id,
           checkout_status, paddle_transaction_id, checkout_url,
           expires_at, created_at,
           provider_custom_data->>'ttl_plan_key' AS plan_key,
           provider_custom_data->>'ttl_billing_interval' AS billing_interval,
           provider_custom_data->>'ttl_currency' AS currency,
           NULLIF(provider_custom_data->>'ttl_amount_minor', '')::bigint AS amount_minor,
           processor_status, last_processor_error_code
    FROM public.ttl_checkout_attempts_v2
    WHERE workspace_id = :workspace_id
      AND checkout_attempt_id = :checkout_attempt_id
    LIMIT 1
    """
)

LOCK_BILLING_ACCOUNT_CHECKOUT_SQL = text(
    "SELECT pg_advisory_xact_lock(hashtextextended(CAST(:billing_account_id AS text), 0))"
)

OPEN_CHECKOUT_SQL = text(
    """
    SELECT checkout_attempt_id::text AS checkout_attempt_id, checkout_status, expires_at
    FROM public.ttl_checkout_attempts_v2
    WHERE billing_account_id = :billing_account_id
      AND checkout_status IN ('created','provider_pending')
      AND (expires_at IS NULL OR expires_at > now())
    ORDER BY created_at DESC
    LIMIT 1
    """
)

ACTIVE_SUBSCRIPTION_SQL = text(
    """
    SELECT 1 FROM public.ttl_subscriptions_v2
    WHERE billing_account_id = :billing_account_id
      AND subscription_status IN ('pending','trialing','active','past_due','paused')
    LIMIT 1
    """
)


def _get_existing_attempt(db: Session, workspace_id: int, scoped_key: str) -> dict | None:
    row = db.execute(
        CHECKOUT_BY_IDEMPOTENCY_SQL,
        {"workspace_id": workspace_id, "idempotency_key": scoped_key},
    ).mappings().first()
    return dict(row) if row else None


def _validate_idempotent_replay(existing: dict, plan_key: str, billing_interval: str) -> dict:
    if existing.get("plan_key") != plan_key or existing.get("billing_interval") != billing_interval:
        raise BillingIdempotencyConflict()
    return existing


def create_checkout_intent(
    db: Session,
    *,
    workspace_id: int,
    requested_by_user_id: int,
    plan_key: str,
    billing_interval: str,
    idempotency_key: str,
    customer_email: str | None = None,
    customer_name: str | None = None,
) -> dict:
    # The database idempotency key is globally unique. Namespace it by
    # workspace so independent tenants may use the same client-generated key.
    scoped_key = f"workspace:{workspace_id}:{idempotency_key}"
    existing = _get_existing_attempt(db, workspace_id, scoped_key)
    if existing:
        return _validate_idempotent_replay(existing, plan_key, billing_interval)

    billing_account = get_active_billing_account(db, workspace_id)

    # Serialize checkout creation per billing account. The transaction-scoped
    # advisory lock prevents simultaneous API requests from opening two paid
    # checkout attempts for the same billing account.
    db.execute(
        LOCK_BILLING_ACCOUNT_CHECKOUT_SQL,
        {"billing_account_id": billing_account["billing_account_id"]},
    )

    # A competing request may have committed while this request waited.
    existing = _get_existing_attempt(db, workspace_id, scoped_key)
    if existing:
        return _validate_idempotent_replay(existing, plan_key, billing_interval)

    open_checkout = db.execute(
        OPEN_CHECKOUT_SQL,
        {"billing_account_id": billing_account["billing_account_id"]},
    ).mappings().first()
    if open_checkout:
        raise CheckoutAlreadyInProgress()

    # A self-serve new subscription cannot be created while the account already
    # has a pending/active subscription. A plan change/renewal is a separate
    # authorized command workflow and is intentionally not inferred here.
    active_subscription = db.execute(
        ACTIVE_SUBSCRIPTION_SQL,
        {"billing_account_id": billing_account["billing_account_id"]},
    ).first()
    if active_subscription:
        raise ActiveSubscriptionExists()

    price = resolve_purchasable_price(db, plan_key, billing_interval)
    attempt_id = uuid4()
    now = datetime.now(timezone.utc)
    provider_custom_data = {
        "ttl_checkout_attempt_id": str(attempt_id),
        "ttl_billing_account_ref": str(billing_account["billing_account_id"]),
        "ttl_plan_version_ref": str(price["plan_version_id"]),
        "ttl_price_version_ref": str(price["price_version_id"]),
        "ttl_workspace_ref": str(workspace_id),
        # Server-resolved terms enable a safe idempotent replay even if the plan
        # version later becomes retired and disappears from the published view.
        "ttl_plan_key": str(price["plan_key"]),
        "ttl_billing_interval": str(price["billing_interval"]),
        "ttl_currency": str(price["currency"]),
        "ttl_amount_minor": str(int(price["amount_minor"])),
    }
    # The processor has no SELECT access to the global users table. Carry only
    # the authenticated billing contact chosen by this authorized API request.
    normalized_email = str(customer_email or "").strip().lower()
    if normalized_email and len(normalized_email) <= 320 and "@" in normalized_email:
        provider_custom_data["ttl_customer_email"] = normalized_email
    normalized_name = str(customer_name or "").strip()
    if normalized_name:
        provider_custom_data["ttl_customer_name"] = normalized_name[:256]
    values = {
        "checkout_attempt_id": attempt_id,
        "billing_account_id": billing_account["billing_account_id"],
        "workspace_id": workspace_id,
        "plan_version_id": price["plan_version_id"],
        "price_version_id": price["price_version_id"],
        "requested_by_user_id": requested_by_user_id,
        "idempotency_key": scoped_key,
        "provider_custom_data": json.dumps(provider_custom_data, separators=(",", ":")),
        "expires_at": now + timedelta(minutes=30),
    }

    try:
        row = db.execute(CHECKOUT_INSERT_SQL, values).mappings().one()
        db.commit()
        return {
            **dict(row),
            "plan_key": price["plan_key"],
            "billing_interval": price["billing_interval"],
            "currency": price["currency"],
            "amount_minor": int(price["amount_minor"]),
        }
    except IntegrityError:
        db.rollback()
        existing = _get_existing_attempt(db, workspace_id, scoped_key)
        if existing:
            return _validate_idempotent_replay(existing, plan_key, billing_interval)
        raise


def get_checkout_attempt(db: Session, workspace_id: int, checkout_attempt_id: str) -> dict | None:
    row = db.execute(
        CHECKOUT_READ_SQL,
        {"workspace_id": workspace_id, "checkout_attempt_id": checkout_attempt_id},
    ).mappings().first()
    return dict(row) if row else None
