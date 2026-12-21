from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.core.config import settings
from app.core.db import SessionLocal
from app.core.rls_context import clear_rls_context
from app.services.billing_v2.lifecycle_service import (
    ProviderEventDisposition,
    classify_provider_event_order,
    normalize_paddle_subscription_status,
)
from app.services.billing_v2.paddle.client import PaddleV2APIError, PaddleV2Client
from app.services.billing_v2.paddle.ownership import classify_v2_event_ownership
from app.services.billing_v2.processor.contracts import (
    EntitlementMaterializationError,
    ManualReviewRequired,
    PermanentProcessorError,
    ProviderOrderingConflict,
    RetryableProcessorError,
    parse_minor_units,
    parse_provider_datetime,
)
from app.services.billing_v2.processor.entitlements import materialize_subscription_entitlements


logger = logging.getLogger("ttl.billing_v2.processor")
_PADDLE_CUSTOMER_RE = re.compile(r"^ctm_[a-z0-9]{26}$")
_PADDLE_TRANSACTION_RE = re.compile(r"^txn_[a-z0-9]{26}$")
_PADDLE_SUBSCRIPTION_RE = re.compile(r"^sub_[a-z0-9]{26}$")
_PADDLE_INVOICE_RE = re.compile(r"^inv_[a-z0-9]{26}$")


_CLAIM_WEBHOOK_SQL = text(
    """
    SELECT webhook_event_record_id::text AS webhook_event_record_id,
           paddle_event_id, event_type, occurred_at, payload_json,
           processing_attempts, processing_status, processor_lease_expires_at
    FROM public.ttl_paddle_webhook_events_v2
    WHERE (
      (processing_status IN ('received','retry')
       AND (next_attempt_at IS NULL OR next_attempt_at <= now()))
      OR
      (processing_status = 'processing' AND processor_lease_expires_at < now())
    )
      AND processing_attempts < :attempt_limit
    ORDER BY occurred_at, received_at, paddle_event_id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
    """
)

_CLAIM_CHECKOUT_SQL = text(
    """
    SELECT c.checkout_attempt_id::text AS checkout_attempt_id,
           c.billing_account_id::text AS billing_account_id,
           c.workspace_id, c.plan_version_id::text AS plan_version_id,
           c.price_version_id::text AS price_version_id,
           c.provider_custom_data, c.expires_at,
           c.processor_attempts, c.provider_request_started_at,
           p.paddle_product_id,
           pr.paddle_price_id, pr.amount_minor, pr.currency,
           pr.billing_interval,
           pr.lifecycle_status AS price_status,
           p.lifecycle_status AS plan_status,
           product.lifecycle_status AS product_status
    FROM public.ttl_checkout_attempts_v2 c
    JOIN public.ttl_price_versions_v2 pr ON pr.price_version_id = c.price_version_id
    JOIN public.ttl_plan_versions_v2 p ON p.plan_version_id = c.plan_version_id
    JOIN public.ttl_products_v2 product ON product.product_key = p.product_key
    WHERE c.checkout_status = 'created'
      AND (
        (c.processor_status IN ('queued','retry')
         AND (c.processor_next_attempt_at IS NULL OR c.processor_next_attempt_at <= now()))
        OR
        (c.processor_status = 'processing' AND c.processor_lease_expires_at < now())
      )
      AND (c.expires_at IS NULL OR c.expires_at > now())
      AND c.processor_attempts < :attempt_limit
    ORDER BY c.created_at, c.checkout_attempt_id
    LIMIT 1
    FOR UPDATE OF c SKIP LOCKED
    """
)

_CLAIM_COMMAND_SQL = text(
    """
    SELECT c.billing_command_id::text AS billing_command_id,
           c.billing_account_id::text AS billing_account_id,
           c.workspace_id, c.subscription_id::text AS subscription_id,
           c.command_type, c.command_payload, c.processor_attempts
    FROM public.ttl_billing_commands_v2 c
    WHERE c.command_status IN ('requested','processing')
      AND (
        (c.processor_status IN ('queued','retry')
         AND (c.processor_next_attempt_at IS NULL OR c.processor_next_attempt_at <= now()))
        OR
        (c.processor_status = 'processing' AND c.processor_lease_expires_at < now())
      )
      AND c.processor_attempts < :attempt_limit
    ORDER BY c.requested_at, c.billing_command_id
    LIMIT 1
    FOR UPDATE OF c SKIP LOCKED
    """
)


_PROCESSOR_SESSION_FACTORY = None
_PROCESSOR_ENGINE = None
_EMBEDDED_PROCESSOR_ACTIVE = False


def configure_embedded_processor_database(database_url: str):
    """Create a separately authenticated processor pool inside the API process."""
    global _PROCESSOR_SESSION_FACTORY, _PROCESSOR_ENGINE, _EMBEDDED_PROCESSOR_ACTIVE

    service = str(getattr(settings, "TTL_DATABASE_SERVICE", "api") or "api").strip().lower()
    if service != "api":
        raise RuntimeError("BILLING_EMBEDDED_PROCESSOR_REQUIRES_API_HOST_PROCESS")
    if not bool(getattr(settings, "TTL_BILLING_V2_ENABLED", False)):
        raise RuntimeError("BILLING_PROCESSOR_BLOCKED: TTL_BILLING_V2_ENABLED is false")
    if not bool(getattr(settings, "TTL_BILLING_PROCESSOR_ENABLED", False)):
        raise RuntimeError("BILLING_PROCESSOR_BLOCKED: TTL_BILLING_PROCESSOR_ENABLED is false")
    if _PROCESSOR_ENGINE is not None:
        return _PROCESSOR_ENGINE

    url = make_url(str(database_url).strip())
    if url.drivername in {"postgres", "postgresql", "postgresql+psycopg2"}:
        url = url.set(drivername="postgresql+psycopg")
    if not url.drivername.startswith("postgresql"):
        raise RuntimeError("BILLING_PROCESSOR_DATABASE_MUST_BE_POSTGRESQL")

    engine = create_engine(
        url,
        connect_args={
            "connect_timeout": 10,
            "keepalives": 1,
            "keepalives_idle": 30,
            "keepalives_interval": 10,
            "keepalives_count": 5,
            "application_name": "ttl-billing-v2-embedded-processor",
        },
        pool_pre_ping=True,
        pool_recycle=300,
        pool_reset_on_return="rollback",
        pool_size=1,
        max_overflow=0,
        pool_timeout=10,
        pool_use_lifo=True,
        future=True,
    )

    def verify_processor_role(dbapi_connection, connection_record):
        cursor = dbapi_connection.cursor()
        try:
            cursor.execute("SELECT current_user")
            row = cursor.fetchone()
            actual_role = str(row[0]) if row else ""
        finally:
            cursor.close()
            dbapi_connection.rollback()
        if actual_role != "ttl_billing_processor_worker":
            raise RuntimeError("BILLING_PROCESSOR_DATABASE_ROLE_MISMATCH")

    event.listen(engine, "connect", verify_processor_role)
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except Exception:
        engine.dispose()
        raise

    _PROCESSOR_ENGINE = engine
    _PROCESSOR_SESSION_FACTORY = sessionmaker(
        autocommit=False,
        autoflush=False,
        expire_on_commit=False,
        bind=engine,
    )
    _EMBEDDED_PROCESSOR_ACTIVE = True
    logger.info("Billing V2 embedded processor database verified with its dedicated role.")
    return engine


def dispose_embedded_processor_database() -> None:
    global _PROCESSOR_SESSION_FACTORY, _PROCESSOR_ENGINE, _EMBEDDED_PROCESSOR_ACTIVE
    _EMBEDDED_PROCESSOR_ACTIVE = False
    _PROCESSOR_SESSION_FACTORY = None
    engine = _PROCESSOR_ENGINE
    _PROCESSOR_ENGINE = None
    if engine is not None:
        engine.dispose()


def _require_processor_process() -> None:
    service = str(getattr(settings, "TTL_DATABASE_SERVICE", "api") or "api").strip().lower()
    if service != "billing_processor" and not (
        service == "api" and _EMBEDDED_PROCESSOR_ACTIVE
    ):
        raise RuntimeError(
            "BILLING_PROCESSOR_REQUIRES_DEDICATED_DATABASE_ROLE_OR_VERIFIED_EMBEDDED_RUNTIME"
        )
    if not bool(getattr(settings, "TTL_BILLING_V2_ENABLED", False)):
        raise RuntimeError("BILLING_PROCESSOR_BLOCKED: TTL_BILLING_V2_ENABLED is false")
    if not bool(getattr(settings, "TTL_BILLING_PROCESSOR_ENABLED", False)):
        raise RuntimeError("BILLING_PROCESSOR_BLOCKED: TTL_BILLING_PROCESSOR_ENABLED is false")


def _paddle_data(response: dict[str, Any]) -> dict[str, Any]:
    data = response.get("data") if isinstance(response, dict) else None
    if not isinstance(data, dict):
        raise ManualReviewRequired("provider_response_missing_data")
    return data


def _custom_data(data: dict[str, Any]) -> dict[str, Any]:
    value = data.get("custom_data")
    return value if isinstance(value, dict) else {}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _backoff_seconds(attempt: int) -> int:
    return min(3600, 15 * (2 ** max(0, min(int(attempt) - 1, 8))))


def _session():
    factory = _PROCESSOR_SESSION_FACTORY or SessionLocal
    return factory()


def _close_session(db) -> None:
    try:
        db.close()
    finally:
        clear_rls_context(db)


def _mark_checkout_failure(
    checkout_attempt_id: str,
    lease_token: str,
    code: str,
    *,
    retryable: bool,
    review_required: bool = False,
    attempt: int = 1,
) -> None:
    db = _session()
    try:
        status_value = "review_required" if review_required else ("retry" if retryable else "failed")
        checkout_status = "failed" if (review_required or not retryable) else "created"
        next_attempt = _utc_now() + timedelta(seconds=_backoff_seconds(attempt)) if retryable else None
        db.execute(
            text(
                """
                UPDATE public.ttl_checkout_attempts_v2
                SET processor_status = :processor_status,
                    processor_next_attempt_at = :next_attempt,
                    last_processor_error_code = :error_code,
                    processor_lease_owner = NULL,
                    processor_lease_token = NULL,
                    processor_lease_expires_at = NULL,
                    checkout_status = :checkout_status,
                    updated_at = now()
                WHERE checkout_attempt_id = CAST(:checkout_attempt_id AS uuid)
                  AND processor_lease_token = CAST(:lease_token AS uuid)
                """
            ),
            {
                "processor_status": status_value,
                "next_attempt": next_attempt,
                "error_code": str(code)[:80],
                "checkout_status": checkout_status,
                "checkout_attempt_id": checkout_attempt_id,
                "lease_token": lease_token,
            },
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)


def _mark_command_failure(
    command_id: str,
    lease_token: str,
    code: str,
    *,
    retryable: bool,
    review_required: bool = False,
    attempt: int = 1,
) -> None:
    db = _session()
    try:
        processor_status = "review_required" if review_required else ("retry" if retryable else "failed")
        command_status = "processing" if retryable else ("failed" if not review_required else "rejected")
        next_attempt = _utc_now() + timedelta(seconds=_backoff_seconds(attempt)) if retryable else None
        db.execute(
            text(
                """
                UPDATE public.ttl_billing_commands_v2
                SET processor_status = :processor_status,
                    processor_next_attempt_at = :next_attempt,
                    last_processor_error_code = :error_code,
                    processor_lease_owner = NULL,
                    processor_lease_token = NULL,
                    processor_lease_expires_at = NULL,
                    command_status = :command_status
                WHERE billing_command_id = CAST(:command_id AS uuid)
                  AND processor_lease_token = CAST(:lease_token AS uuid)
                """
            ),
            {
                "processor_status": processor_status,
                "next_attempt": next_attempt,
                "error_code": str(code)[:80],
                "command_status": command_status,
                "command_id": command_id,
                "lease_token": lease_token,
            },
        )
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)


def _lease_checkout(worker_id: str, lease_seconds: int, attempt_limit: int = 12) -> dict[str, Any] | None:
    db = _session()
    try:
        row = db.execute(_CLAIM_CHECKOUT_SQL, {"attempt_limit": max(1, int(attempt_limit))}).mappings().first()
        if row is None:
            db.rollback()
            return None
        token = str(uuid4())
        attempt = int(row["processor_attempts"] or 0) + 1
        db.execute(
            text(
                """
                UPDATE public.ttl_checkout_attempts_v2
                SET processor_status = 'processing',
                    processor_attempts = :attempt,
                    processor_lease_owner = :worker_id,
                    processor_lease_token = CAST(:lease_token AS uuid),
                    processor_lease_expires_at = now() + make_interval(secs => :lease_seconds),
                    processor_next_attempt_at = NULL,
                    last_processor_error_code = NULL
                WHERE checkout_attempt_id = CAST(:checkout_attempt_id AS uuid)
                """
            ),
            {
                "attempt": attempt,
                "worker_id": worker_id[:120],
                "lease_token": token,
                "lease_seconds": int(lease_seconds),
                "checkout_attempt_id": row["checkout_attempt_id"],
            },
        )
        db.commit()
        result = dict(row)
        result["processor_attempts"] = attempt
        result["lease_token"] = token
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)


def _lease_command(worker_id: str, lease_seconds: int, attempt_limit: int = 12) -> dict[str, Any] | None:
    db = _session()
    try:
        row = db.execute(_CLAIM_COMMAND_SQL, {"attempt_limit": max(1, int(attempt_limit))}).mappings().first()
        if row is None:
            db.rollback()
            return None
        token = str(uuid4())
        attempt = int(row["processor_attempts"] or 0) + 1
        db.execute(
            text(
                """
                UPDATE public.ttl_billing_commands_v2
                SET command_status = 'processing',
                    processor_status = 'processing',
                    processor_attempts = :attempt,
                    processor_lease_owner = :worker_id,
                    processor_lease_token = CAST(:lease_token AS uuid),
                    processor_lease_expires_at = now() + make_interval(secs => :lease_seconds),
                    processor_next_attempt_at = NULL,
                    last_processor_error_code = NULL
                WHERE billing_command_id = CAST(:command_id AS uuid)
                """
            ),
            {
                "attempt": attempt,
                "worker_id": worker_id[:120],
                "lease_token": token,
                "lease_seconds": int(lease_seconds),
                "command_id": row["billing_command_id"],
            },
        )
        db.commit()
        result = dict(row)
        result["processor_attempts"] = attempt
        result["lease_token"] = token
        return result
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)


def _assert_account_workspace_scope(
    billing_account_id: str,
    workspace_id: int,
    *,
    error_code: str,
) -> None:
    db = _session()
    try:
        exists = db.execute(
            text(
                """
                SELECT EXISTS (
                  SELECT 1
                  FROM public.ttl_billing_accounts_v2 a
                  JOIN public.ttl_billing_account_workspaces_v2 m
                    ON m.billing_account_id = a.billing_account_id
                  WHERE a.billing_account_id = CAST(:billing_account_id AS uuid)
                    AND a.account_status = 'active'
                    AND m.workspace_id = :workspace_id
                    AND m.mapping_status = 'active'
                    AND m.effective_from <= now()
                    AND (m.effective_until IS NULL OR m.effective_until > now())
                )
                """
            ),
            {"billing_account_id": billing_account_id, "workspace_id": int(workspace_id)},
        ).scalar_one()
        db.rollback()
        if not exists:
            raise PermanentProcessorError(error_code)
    finally:
        _close_session(db)


def _load_customer_mapping(billing_account_id: str) -> str | None:
    db = _session()
    try:
        value = db.execute(
            text(
                "SELECT paddle_customer_id FROM public.ttl_paddle_customers_v2 "
                "WHERE billing_account_id = CAST(:billing_account_id AS uuid) AND customer_status = 'active'"
            ),
            {"billing_account_id": billing_account_id},
        ).scalar_one_or_none()
        db.rollback()
        return str(value) if value else None
    finally:
        _close_session(db)


def _persist_customer_mapping(
    billing_account_id: str,
    customer_data: dict[str, Any],
    *,
    link_method: str = "exact_ttl_billing_account_ref",
) -> str:
    customer_id = str(customer_data.get("id") or "")
    if not _PADDLE_CUSTOMER_RE.fullmatch(customer_id):
        raise ManualReviewRequired("provider_customer_id_invalid")
    db = _session()
    try:
        # A Paddle customer may belong to only one TTL billing account. Check
        # this before insert so a legacy email match cannot cross-link tenants.
        provider_owner = db.execute(
            text(
                "SELECT billing_account_id FROM public.ttl_paddle_customers_v2 "
                "WHERE paddle_customer_id = :customer_id FOR UPDATE"
            ),
            {"customer_id": customer_id},
        ).scalar_one_or_none()
        if provider_owner and str(provider_owner) != str(billing_account_id):
            raise ManualReviewRequired("provider_customer_already_bound_to_other_billing_account")

        existing = db.execute(
            text(
                "SELECT paddle_customer_id FROM public.ttl_paddle_customers_v2 "
                "WHERE billing_account_id = CAST(:billing_account_id AS uuid) FOR UPDATE"
            ),
            {"billing_account_id": billing_account_id},
        ).scalar_one_or_none()
        if existing and str(existing) != customer_id:
            raise ManualReviewRequired("billing_account_customer_mapping_conflict")
        if not existing:
            db.execute(
                text(
                    """
                    INSERT INTO public.ttl_paddle_customers_v2 (
                      billing_account_id, paddle_customer_id, customer_status, provider_metadata
                    ) VALUES (
                      CAST(:billing_account_id AS uuid), :customer_id, 'active', CAST(:metadata AS jsonb)
                    )
                    """
                ),
                {
                    "billing_account_id": billing_account_id,
                    "customer_id": customer_id,
                    "metadata": json.dumps({
                        "source": "billing_v2_processor",
                        "link_method": link_method,
                    }),
                },
            )
        db.commit()
        return customer_id
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)


def _provider_customers_by_email(
    client: PaddleV2Client,
    email: str,
) -> list[dict[str, Any]]:
    """Return all exact-email Paddle customer candidates, with no fuzzy adoption."""
    normalized_email = str(email or "").strip().lower()
    response = client.list_customers_by_email(normalized_email)
    data = response.get("data", []) if isinstance(response, dict) else []
    if not isinstance(data, list):
        raise RetryableProcessorError("provider_customer_lookup_invalid")
    meta = response.get("meta", {}) if isinstance(response, dict) else {}
    pagination = meta.get("pagination", {}) if isinstance(meta, dict) else {}
    if isinstance(pagination, dict) and pagination.get("has_more") is True:
        raise ManualReviewRequired("provider_customer_lookup_truncated")
    candidates = []
    for item in data:
        if not isinstance(item, dict):
            continue
        provider_email = str(item.get("email") or "").strip().lower()
        if provider_email == normalized_email:
            candidates.append(item)
    return candidates


def _provider_matches_customer(
    client: PaddleV2Client,
    email: str,
    billing_account_id: str,
) -> list[dict[str, Any]]:
    """Return provider customers carrying the exact TTL account reference."""
    return [
        item
        for item in _provider_customers_by_email(client, email)
        if str(_custom_data(item).get("ttl_billing_account_ref") or "") == str(billing_account_id)
    ]


_CUSTOMER_CREATE_RECONCILIATION_SECONDS = 120


def _raise_customer_create_collision(prior_request: datetime | None, *, now: datetime | None = None) -> None:
    """Do not duplicate a provider POST while its result may still be propagating."""
    if prior_request is not None:
        current = now or _utc_now()
        prior = prior_request
        if prior.tzinfo is None:
            prior = prior.replace(tzinfo=timezone.utc)
        elapsed = (current.astimezone(timezone.utc) - prior.astimezone(timezone.utc)).total_seconds()
        if elapsed < _CUSTOMER_CREATE_RECONCILIATION_SECONDS:
            raise RetryableProcessorError("paddle_customer_create_in_progress")
    raise ManualReviewRequired("ambiguous_customer_create_not_found_after_retry")


def _ensure_paddle_customer(
    client: PaddleV2Client,
    checkout: dict[str, Any],
) -> str:
    billing_account_id = str(checkout["billing_account_id"])
    _assert_account_workspace_scope(
        billing_account_id,
        int(checkout["workspace_id"]),
        error_code="checkout_workspace_billing_mapping_missing",
    )
    mapped = _load_customer_mapping(billing_account_id)
    if mapped:
        if not _PADDLE_CUSTOMER_RE.fullmatch(mapped):
            raise ManualReviewRequired("billing_account_customer_mapping_invalid")
        return mapped

    custom = checkout.get("provider_custom_data") or {}
    if not isinstance(custom, dict):
        raise PermanentProcessorError("checkout_custom_data_invalid")
    email = str(custom.get("ttl_customer_email") or "").strip().lower()
    name = str(custom.get("ttl_customer_name") or "").strip() or None
    if not email or "@" not in email or len(email) > 320:
        raise ManualReviewRequired("checkout_billing_contact_missing")

    # Reserve customer creation at billing-account scope. Multiple concurrent
    # checkouts for the same tenant must not create multiple Paddle customers.
    db = _session()
    claimed_creation = False
    try:
        account = db.execute(
            text(
                "SELECT paddle_customer_create_started_at "
                "FROM public.ttl_billing_accounts_v2 "
                "WHERE billing_account_id = CAST(:billing_account_id AS uuid) "
                "FOR UPDATE"
            ),
            {"billing_account_id": billing_account_id},
        ).mappings().first()
        if not account:
            raise PermanentProcessorError("billing_account_not_found")
        prior_request = account["paddle_customer_create_started_at"]
        if prior_request is None:
            updated = db.execute(
                text(
                    "UPDATE public.ttl_billing_accounts_v2 "
                    "SET paddle_customer_create_started_at = now(), updated_at = now() "
                    "WHERE billing_account_id = CAST(:billing_account_id AS uuid) "
                    "AND paddle_customer_create_started_at IS NULL"
                ),
                {"billing_account_id": billing_account_id},
            )
            claimed_creation = updated.rowcount == 1
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)

    # Reconcile before POST. Exact TTL custom_data wins. Older V1-era Paddle
    # customers may predate this marker; adopt only when there is exactly one
    # exact-email customer and it is not already associated with another TTL
    # billing account. Never guess across duplicate or conflicting candidates.
    candidates = _provider_customers_by_email(client, email)
    matches = [
        item for item in candidates
        if str(_custom_data(item).get("ttl_billing_account_ref") or "") == billing_account_id
    ]
    if len(matches) == 1:
        return _persist_customer_mapping(
            billing_account_id,
            matches[0],
            link_method="exact_ttl_billing_account_ref",
        )
    if len(matches) > 1:
        raise ManualReviewRequired("multiple_provider_customers_match_billing_account")

    if len(candidates) == 1:
        candidate_ref = str(
            _custom_data(candidates[0]).get("ttl_billing_account_ref") or ""
        ).strip()
        if candidate_ref:
            raise ManualReviewRequired("provider_customer_bound_to_other_billing_account")
        return _persist_customer_mapping(
            billing_account_id,
            candidates[0],
            link_method="unique_exact_email_legacy_customer",
        )
    if len(candidates) > 1:
        raise ManualReviewRequired("provider_customer_email_not_unique_for_billing_account")

    if not claimed_creation:
        _raise_customer_create_collision(prior_request)

    try:
        response = client.create_customer(
            email=email,
            name=name,
            billing_account_ref=billing_account_id,
        )
        provider_customer = _paddle_data(response)
    except PaddleV2APIError as exc:
        if exc.status_code and 400 <= exc.status_code < 500 and exc.status_code != 429:
            raise PermanentProcessorError(f"paddle_customer_create_rejected:{exc.code}") from exc
        # Network/timeout/429/5xx after a POST is ambiguous. Reconcile by exact
        # email plus our account reference; never blindly replay the POST.
        try:
            recovered = _provider_matches_customer(client, email, billing_account_id)
        except Exception as lookup_exc:
            raise RetryableProcessorError("ambiguous_customer_create_lookup_temporarily_unavailable") from lookup_exc
        if len(recovered) == 1:
            provider_customer = recovered[0]
        elif len(recovered) == 0:
            _raise_customer_create_collision(prior_request)
        else:
            raise ManualReviewRequired("multiple_provider_customers_match_billing_account") from exc
    return _persist_customer_mapping(billing_account_id, provider_customer)


def _find_existing_transaction(
    client: PaddleV2Client,
    *,
    customer_id: str,
    checkout_attempt_id: str,
    request_started_at: datetime,
) -> dict[str, Any] | None:
    response = client.list_transactions_for_customer(
        customer_id=customer_id,
        created_after=request_started_at - timedelta(seconds=10),
    )
    data = response.get("data", []) if isinstance(response, dict) else []
    if not isinstance(data, list):
        raise RetryableProcessorError("provider_transaction_lookup_invalid")
    meta = response.get("meta", {}) if isinstance(response, dict) else {}
    pagination = meta.get("pagination", {}) if isinstance(meta, dict) else {}
    if isinstance(pagination, dict) and pagination.get("has_more") is True:
        raise ManualReviewRequired("provider_transaction_lookup_truncated")
    matches = []
    for item in data:
        if not isinstance(item, dict):
            continue
        if str(_custom_data(item).get("ttl_checkout_attempt_id") or "") == checkout_attempt_id:
            matches.append(item)
    if len(matches) > 1:
        raise ManualReviewRequired("multiple_provider_transactions_match_checkout")
    return matches[0] if matches else None


def _complete_checkout(
    checkout: dict[str, Any],
    transaction_data: dict[str, Any],
) -> None:
    transaction_id = str(transaction_data.get("id") or "")
    if not _PADDLE_TRANSACTION_RE.fullmatch(transaction_id):
        raise ManualReviewRequired("provider_transaction_id_invalid")
    checkout_object = transaction_data.get("checkout")
    checkout_url = checkout_object.get("url") if isinstance(checkout_object, dict) else None
    if checkout_url is None:
        raise ManualReviewRequired("provider_checkout_url_missing")
    checkout_url = str(checkout_url)
    from urllib.parse import urlsplit
    parsed_checkout_url = urlsplit(checkout_url)
    if (
        len(checkout_url) > 2048
        or parsed_checkout_url.scheme != "https"
        or not parsed_checkout_url.hostname
        or parsed_checkout_url.username is not None
        or parsed_checkout_url.password is not None
    ):
        raise ManualReviewRequired("provider_checkout_url_invalid")
    db = _session()
    try:
        result = db.execute(
            text(
                """
                UPDATE public.ttl_checkout_attempts_v2
                SET checkout_status = 'provider_pending',
                    paddle_transaction_id = :transaction_id,
                    checkout_url = :checkout_url,
                    processor_status = 'completed',
                    processor_next_attempt_at = NULL,
                    last_processor_error_code = NULL,
                    processor_lease_owner = NULL,
                    processor_lease_token = NULL,
                    processor_lease_expires_at = NULL,
                    updated_at = now()
                WHERE checkout_attempt_id = CAST(:checkout_attempt_id AS uuid)
                  AND processor_lease_token = CAST(:lease_token AS uuid)
                """
            ),
            {
                "transaction_id": transaction_id,
                "checkout_url": checkout_url,
                "checkout_attempt_id": checkout["checkout_attempt_id"],
                "lease_token": checkout["lease_token"],
            },
        )
        if result.rowcount != 1:
            raise RetryableProcessorError("checkout_lease_lost_before_finalize")
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)


def _assert_paddle_price_matches_catalogue(
    client: PaddleV2Client,
    checkout: dict[str, Any],
) -> None:
    """Fail closed if Paddle's live recurring price diverges from TTL's snapshot."""
    paddle_price_id = str(checkout.get("paddle_price_id") or "").strip()
    expected_product_id = str(checkout.get("paddle_product_id") or "").strip()
    expected_currency = str(checkout.get("currency") or "").strip().upper()
    expected_interval = str(checkout.get("billing_interval") or "").strip().lower()

    try:
        expected_amount_minor = parse_minor_units(
            checkout.get("amount_minor"),
            field="catalogue_amount_minor",
        )
    except PermanentProcessorError as exc:
        raise ManualReviewRequired("checkout_catalogue_amount_invalid") from exc

    try:
        response = client.get_price(paddle_price_id)
    except PaddleV2APIError as exc:
        if exc.status_code and 400 <= exc.status_code < 500 and exc.status_code != 429:
            raise ManualReviewRequired("provider_price_lookup_rejected") from exc
        raise RetryableProcessorError("provider_price_lookup_unavailable") from exc

    price = _paddle_data(response)
    if str(price.get("id") or "") != paddle_price_id:
        raise ManualReviewRequired("provider_price_identity_mismatch")
    if str(price.get("product_id") or "") != expected_product_id:
        raise ManualReviewRequired("provider_price_product_mismatch")
    if str(price.get("status") or "").strip().lower() != "active":
        raise ManualReviewRequired("provider_price_not_active")

    unit_price = price.get("unit_price")
    if not isinstance(unit_price, dict):
        raise ManualReviewRequired("provider_price_unit_price_missing")
    provider_currency = str(unit_price.get("currency_code") or "").strip().upper()
    if not expected_currency or provider_currency != expected_currency:
        raise ManualReviewRequired("provider_price_currency_mismatch")

    try:
        provider_amount_minor = parse_minor_units(
            unit_price.get("amount"),
            field="provider_price_amount_minor",
        )
    except PermanentProcessorError as exc:
        raise ManualReviewRequired("provider_price_amount_invalid") from exc
    if provider_amount_minor != expected_amount_minor:
        raise ManualReviewRequired("provider_price_amount_mismatch")

    billing_cycle = price.get("billing_cycle")
    if not isinstance(billing_cycle, dict):
        raise ManualReviewRequired("provider_price_billing_cycle_missing")
    provider_interval = str(billing_cycle.get("interval") or "").strip().lower()
    try:
        provider_frequency = int(billing_cycle.get("frequency"))
    except (TypeError, ValueError):
        provider_frequency = -1
    if provider_interval != expected_interval or provider_frequency != 1:
        raise ManualReviewRequired("provider_price_billing_cycle_mismatch")


def process_checkout(
    client: PaddleV2Client,
    checkout: dict[str, Any],
    max_attempts: int = 12,
) -> str:
    attempt = int(checkout.get("processor_attempts") or 1)
    lease_token = str(checkout["lease_token"])
    try:
        _assert_account_workspace_scope(
            str(checkout["billing_account_id"]),
            int(checkout["workspace_id"]),
            error_code="checkout_workspace_billing_mapping_missing",
        )
        if not (
            checkout.get("price_status") == "published"
            and checkout.get("plan_status") == "published"
            and checkout.get("product_status") == "published"
        ):
            raise PermanentProcessorError("checkout_catalogue_no_longer_published")
        paddle_product_id = str(checkout.get("paddle_product_id") or "")
        if not re.fullmatch(r"pro_[a-z0-9]{26}", paddle_product_id):
            raise PermanentProcessorError("checkout_paddle_product_id_invalid")
        paddle_price_id = str(checkout.get("paddle_price_id") or "")
        if not re.fullmatch(r"pri_[a-z0-9]{26}", paddle_price_id):
            raise PermanentProcessorError("checkout_paddle_price_id_invalid")

        # Provider price identity, amount, currency and recurring interval must
        # match the exact published TTL catalogue snapshot before creating or
        # adopting a customer and before any Paddle transaction POST.
        _assert_paddle_price_matches_catalogue(client, checkout)
        customer_id = _ensure_paddle_customer(client, checkout)
        started_at = checkout.get("provider_request_started_at")
        if started_at is not None:
            recovered = _find_existing_transaction(
                client,
                customer_id=customer_id,
                checkout_attempt_id=str(checkout["checkout_attempt_id"]),
                request_started_at=started_at,
            )
            if recovered is None:
                age_seconds = max(0.0, (_utc_now() - started_at).total_seconds())
                if age_seconds < 120 and attempt < max(1, int(max_attempts)):
                    raise RetryableProcessorError("provider_transaction_pending_reconciliation")
                raise ManualReviewRequired("ambiguous_transaction_create_not_found_after_retry")
            _complete_checkout(checkout, recovered)
            return "reconciled_transaction"

        db = _session()
        try:
            started = db.execute(
                text(
                    "UPDATE public.ttl_checkout_attempts_v2 "
                    "SET provider_request_started_at = now() "
                    "WHERE checkout_attempt_id = CAST(:checkout_attempt_id AS uuid) "
                    "AND processor_lease_token = CAST(:lease_token AS uuid) "
                    "AND provider_request_started_at IS NULL"
                ),
                {
                    "checkout_attempt_id": checkout["checkout_attempt_id"],
                    "lease_token": lease_token,
                },
            )
            if started.rowcount != 1:
                raise RetryableProcessorError("checkout_lease_lost_before_transaction_create")
            started_at = db.execute(
                text(
                    "SELECT provider_request_started_at FROM public.ttl_checkout_attempts_v2 "
                    "WHERE checkout_attempt_id = CAST(:checkout_attempt_id AS uuid)"
                ),
                {"checkout_attempt_id": checkout["checkout_attempt_id"]},
            ).scalar_one()
            db.commit()
        finally:
            _close_session(db)

        custom = checkout.get("provider_custom_data") or {}
        response_data: dict[str, Any]
        try:
            response = client.create_checkout_transaction(
                paddle_price_id=paddle_price_id,
                checkout_attempt_id=str(checkout["checkout_attempt_id"]),
                billing_account_ref=str(checkout["billing_account_id"]),
                plan_version_ref=str(checkout["plan_version_id"]),
                price_version_ref=str(checkout["price_version_id"]),
                paddle_customer_id=customer_id,
            )
            response_data = _paddle_data(response)
        except PaddleV2APIError as exc:
            if exc.status_code and 400 <= exc.status_code < 500 and exc.status_code != 429:
                raise PermanentProcessorError(f"paddle_transaction_create_rejected:{exc.code}") from exc
            try:
                recovered = _find_existing_transaction(
                    client,
                    customer_id=customer_id,
                    checkout_attempt_id=str(checkout["checkout_attempt_id"]),
                    request_started_at=started_at,
                )
            except ManualReviewRequired:
                raise
            except Exception as lookup_exc:
                age_seconds = max(0.0, (_utc_now() - started_at).total_seconds())
                if age_seconds < 120 and attempt < max(1, int(max_attempts)):
                    raise RetryableProcessorError("ambiguous_transaction_lookup_temporarily_unavailable") from lookup_exc
                raise ManualReviewRequired("ambiguous_transaction_create_lookup_failed") from lookup_exc
            if recovered is None:
                age_seconds = max(0.0, (_utc_now() - started_at).total_seconds())
                if age_seconds < 120 and attempt < max(1, int(max_attempts)):
                    raise RetryableProcessorError("provider_transaction_pending_reconciliation") from exc
                raise ManualReviewRequired("ambiguous_transaction_create_requires_review") from exc
            response_data = recovered
        _complete_checkout(checkout, response_data)
        return "checkout_created"
    except ManualReviewRequired as exc:
        _mark_checkout_failure(
            str(checkout["checkout_attempt_id"]), lease_token, exc.code,
            retryable=False, review_required=True, attempt=attempt,
        )
        return "review_required"
    except RetryableProcessorError as exc:
        retryable = attempt < max(1, int(max_attempts))
        _mark_checkout_failure(
            str(checkout["checkout_attempt_id"]), lease_token,
            exc.code if retryable else f"retry_limit_exceeded:{exc.code}",
            retryable=retryable, attempt=attempt,
        )
        return "retry_scheduled" if retryable else "failed"
    except PermanentProcessorError as exc:
        _mark_checkout_failure(
            str(checkout["checkout_attempt_id"]), lease_token, exc.code,
            retryable=False, attempt=attempt,
        )
        return "failed"
    except PaddleV2APIError as exc:
        if exc.status_code and 400 <= exc.status_code < 500 and exc.status_code != 429:
            _mark_checkout_failure(
                str(checkout["checkout_attempt_id"]), lease_token, f"paddle_api_rejected:{exc.code}",
                retryable=False, attempt=attempt,
            )
            return "failed"
        retryable = attempt < max(1, int(max_attempts))
        _mark_checkout_failure(
            str(checkout["checkout_attempt_id"]), lease_token,
            f"paddle_api_unavailable:{exc.code}" if retryable else f"retry_limit_exceeded:paddle_api:{exc.code}",
            retryable=retryable, attempt=attempt,
        )
        return "retry_scheduled" if retryable else "failed"
    except Exception:
        logger.exception("Billing V2 checkout processor failed; identifiers are recorded without provider payloads.")
        retryable = attempt < max(1, int(max_attempts))
        ambiguous = checkout.get("provider_request_started_at") is not None
        _mark_checkout_failure(
            str(checkout["checkout_attempt_id"]), lease_token,
            "processor_unexpected_error" if retryable else "retry_limit_exceeded:processor_unexpected_error",
            retryable=retryable,
            review_required=(not retryable and ambiguous),
            attempt=attempt,
        )
        return "retry_scheduled" if retryable else ("review_required" if ambiguous else "failed")


def _subscription_record(paddle_subscription_id: str) -> dict[str, Any] | None:
    db = _session()
    try:
        row = db.execute(
            text(
                """
                SELECT subscription_id::text AS subscription_id,
                       billing_account_id::text AS billing_account_id,
                       plan_version_id::text AS plan_version_id,
                       price_version_id::text AS price_version_id,
                       subscription_status, current_period_start, current_period_end,
                       cancel_at_period_end, scheduled_change,
                       provider_occurred_at, last_provider_event_id
                FROM public.ttl_subscriptions_v2
                WHERE paddle_subscription_id = :paddle_subscription_id
                LIMIT 1
                """
            ),
            {"paddle_subscription_id": paddle_subscription_id},
        ).mappings().first()
        db.rollback()
        return dict(row) if row else None
    finally:
        _close_session(db)


def _resolve_existing_subscription_price(
    db,
    *,
    data: dict[str, Any],
    existing_subscription: dict[str, Any],
) -> tuple[str, str | None]:
    """Resolve the current Paddle subscription item to an approved TTL plan/price.

    Paddle subscription.updated contains the complete current subscription item.
    Checkout custom_data is historical correlation metadata and must not freeze a
    subscription to its original price after a legitimate plan transition.
    """
    current_plan_id = str(existing_subscription["plan_version_id"])
    current_price_id = (
        str(existing_subscription["price_version_id"])
        if existing_subscription.get("price_version_id") else None
    )
    raw_items = data.get("items")
    items = raw_items if isinstance(raw_items, list) else []
    if not items:
        return current_plan_id, current_price_id
    if len(items) != 1 or not isinstance(items[0], dict):
        raise ManualReviewRequired("provider_subscription_multi_item_requires_reconciliation")
    item_price = items[0].get("price")
    if not isinstance(item_price, dict):
        raise ManualReviewRequired("provider_subscription_price_missing")
    provider_price_id = str(item_price.get("id") or "").strip()
    provider_product_id = str(item_price.get("product_id") or "").strip() or None
    if not provider_price_id:
        raise ManualReviewRequired("provider_subscription_price_missing")
    mapped = db.execute(
        text(
            """
            SELECT pr.price_version_id::text AS price_version_id,
                   pr.plan_version_id::text AS plan_version_id,
                   pr.lifecycle_status AS price_status,
                   p.lifecycle_status AS plan_status,
                   p.paddle_product_id
            FROM public.ttl_price_versions_v2 pr
            JOIN public.ttl_plan_versions_v2 p ON p.plan_version_id = pr.plan_version_id
            WHERE pr.paddle_price_id = :provider_price_id
            LIMIT 1
            """
        ),
        {"provider_price_id": provider_price_id},
    ).mappings().first()
    if not mapped:
        raise ManualReviewRequired("provider_subscription_price_requires_reconciliation")
    mapped = dict(mapped)
    if provider_product_id and str(mapped.get("paddle_product_id") or "") != provider_product_id:
        raise ManualReviewRequired("provider_subscription_price_product_mismatch")
    new_plan_id = str(mapped["plan_version_id"])
    new_price_id = str(mapped["price_version_id"])
    if new_price_id != current_price_id:
        if mapped.get("price_status") not in {"approved", "published"}:
            raise ManualReviewRequired("provider_subscription_transition_price_not_approved")
        if mapped.get("plan_status") not in {"approved", "published"}:
            raise ManualReviewRequired("provider_subscription_transition_plan_not_approved")
    return new_plan_id, new_price_id


def _resolve_account_and_plan(
    db,
    *,
    data: dict[str, Any],
    existing_subscription: dict[str, Any] | None = None,
) -> tuple[str, str, str | None, list[int]]:
    custom = _custom_data(data)
    account_ref = str(custom.get("ttl_billing_account_ref") or "").strip() or None
    if account_ref:
        try:
            account_ref = str(UUID(account_ref))
        except (ValueError, TypeError, AttributeError) as exc:
            raise ManualReviewRequired("provider_event_billing_account_ref_invalid") from exc
    customer_id = str(data.get("customer_id") or "").strip() or None
    mapped_account = None
    if customer_id:
        mapped_account = db.execute(
            text(
                "SELECT billing_account_id::text FROM public.ttl_paddle_customers_v2 "
                "WHERE paddle_customer_id = :customer_id AND customer_status = 'active'"
            ),
            {"customer_id": customer_id},
        ).scalar_one_or_none()
    if account_ref and mapped_account and account_ref != str(mapped_account):
        raise ManualReviewRequired("provider_customer_billing_account_mismatch")
    billing_account_id = account_ref or (str(mapped_account) if mapped_account else None)
    if not billing_account_id and existing_subscription:
        billing_account_id = str(existing_subscription["billing_account_id"])
    if not billing_account_id:
        raise RetryableProcessorError("provider_event_billing_account_unresolved")

    if existing_subscription:
        if account_ref and account_ref != str(existing_subscription["billing_account_id"]):
            raise ManualReviewRequired("provider_subscription_billing_account_reference_changed")
        plan_version_id, price_version_id = _resolve_existing_subscription_price(
            db, data=data, existing_subscription=existing_subscription
        )
    else:
        plan_ref = str(custom.get("ttl_plan_version_ref") or "").strip() or None
        price_ref = str(custom.get("ttl_price_version_ref") or "").strip() or None
        items = data.get("items") if isinstance(data.get("items"), list) else []
        provider_price_id = None
        if items and isinstance(items[0], dict):
            item_price = items[0].get("price")
            if isinstance(item_price, dict):
                provider_price_id = str(item_price.get("id") or "") or None
        by_ref = None
        by_provider = None
        if price_ref:
            try:
                UUID(price_ref)
            except (ValueError, TypeError, AttributeError) as exc:
                raise ManualReviewRequired("provider_event_price_version_ref_invalid") from exc
            by_ref = db.execute(
                text(
                    "SELECT plan_version_id::text AS plan_version_id, "
                    "price_version_id::text AS price_version_id "
                    "FROM public.ttl_price_versions_v2 WHERE price_version_id = CAST(:ref AS uuid)"
                ),
                {"ref": price_ref},
            ).mappings().first()
        if provider_price_id:
            by_provider = db.execute(
                text(
                    "SELECT plan_version_id::text AS plan_version_id, "
                    "price_version_id::text AS price_version_id "
                    "FROM public.ttl_price_versions_v2 WHERE paddle_price_id = :provider_price_id"
                ),
                {"provider_price_id": provider_price_id},
            ).mappings().first()
        if by_ref and by_provider and str(by_ref["price_version_id"]) != str(by_provider["price_version_id"]):
            raise ManualReviewRequired("provider_event_price_reference_conflict")
        resolved = by_ref or by_provider
        if not resolved:
            raise RetryableProcessorError("provider_event_price_version_unresolved")
        plan_version_id = str(resolved["plan_version_id"])
        price_version_id = str(resolved["price_version_id"])
        if plan_ref and plan_ref != plan_version_id:
            raise ManualReviewRequired("provider_event_plan_price_reference_mismatch")
    account_status = db.execute(
        text("SELECT account_status FROM public.ttl_billing_accounts_v2 WHERE billing_account_id = CAST(:id AS uuid)"),
        {"id": billing_account_id},
    ).scalar_one_or_none()
    if account_status is None:
        raise RetryableProcessorError("billing_account_not_found")
    # A known but suspended/closed account must still accept provider state
    # transitions so subscription grants can be revoked. Entitlement
    # materialization independently requires account_status='active'.
    mappings = db.execute(
        text(
            """
            SELECT m.workspace_id
            FROM public.ttl_billing_account_workspaces_v2 m
            JOIN public.ttl_billing_accounts_v2 a
              ON a.billing_account_id = m.billing_account_id
             AND a.account_status = 'active'
            WHERE m.billing_account_id = CAST(:id AS uuid)
              AND m.mapping_status = 'active'
              AND m.effective_from <= now()
              AND (m.effective_until IS NULL OR m.effective_until > now())
            ORDER BY m.workspace_id
            """
        ),
        {"id": billing_account_id},
    ).scalars().all()
    return billing_account_id, plan_version_id, price_version_id, [int(x) for x in mappings]


def _transaction_event(db, *, event_id: str, event_type: str, occurred_at: datetime, data: dict[str, Any]) -> str:
    paddle_transaction_id = str(data.get("id") or "")
    if not _PADDLE_TRANSACTION_RE.fullmatch(paddle_transaction_id):
        raise PermanentProcessorError("paddle_transaction_id_invalid")
    status_value = str(data.get("status") or "unknown").lower()
    if event_type == "transaction.payment_failed" and status_value not in {"completed", "paid"}:
        status_value = "past_due"
    currency = str(data.get("currency_code") or "").upper()
    if len(currency) != 3 or not currency.isalpha():
        raise PermanentProcessorError("transaction_currency_invalid")
    details = data.get("details") if isinstance(data.get("details"), dict) else {}
    totals = details.get("totals") if isinstance(details.get("totals"), dict) else {}
    subtotal = parse_minor_units(totals.get("subtotal"), field="subtotal_minor")
    tax = parse_minor_units(totals.get("tax", "0"), field="tax_minor")
    total = parse_minor_units(totals.get("total"), field="total_minor")

    custom = _custom_data(data)
    checkout_attempt_id = str(custom.get("ttl_checkout_attempt_id") or "").strip() or None
    if checkout_attempt_id:
        try:
            checkout_attempt_id = str(UUID(checkout_attempt_id))
        except (ValueError, TypeError, AttributeError) as exc:
            raise PermanentProcessorError("provider_event_checkout_attempt_ref_invalid") from exc
    existing_subscription = None
    paddle_subscription_id = str(data.get("subscription_id") or "").strip() or None
    if paddle_subscription_id and _PADDLE_SUBSCRIPTION_RE.fullmatch(paddle_subscription_id):
        existing_subscription = db.execute(
            text(
                "SELECT subscription_id::text AS subscription_id, billing_account_id::text AS billing_account_id, "
                "plan_version_id::text AS plan_version_id, price_version_id::text AS price_version_id "
                "FROM public.ttl_subscriptions_v2 WHERE paddle_subscription_id = :id"
            ),
            {"id": paddle_subscription_id},
        ).mappings().first()
        existing_subscription = dict(existing_subscription) if existing_subscription else None

    if checkout_attempt_id:
        checkout = db.execute(
            text(
                "SELECT billing_account_id::text AS billing_account_id, workspace_id, "
                "plan_version_id::text AS plan_version_id, price_version_id::text AS price_version_id "
                "FROM public.ttl_checkout_attempts_v2 WHERE checkout_attempt_id = CAST(:id AS uuid)"
            ),
            {"id": checkout_attempt_id},
        ).mappings().first()
        if checkout and not custom.get("ttl_billing_account_ref"):
            custom = {**custom, "ttl_billing_account_ref": checkout["billing_account_id"]}
        if checkout and not custom.get("ttl_plan_version_ref"):
            custom = {**custom, "ttl_plan_version_ref": checkout["plan_version_id"]}
        if checkout and not custom.get("ttl_price_version_ref"):
            custom = {**custom, "ttl_price_version_ref": checkout["price_version_id"]}

    # Use the helper with the transaction custom data augmented only from the
    # matching, database-owned checkout attempt. Never trust browser metadata.
    data_for_resolution = {**data, "custom_data": custom}
    billing_account_id, _, _, _ = _resolve_account_and_plan(
        db, data=data_for_resolution, existing_subscription=existing_subscription
    )
    local_subscription_id = existing_subscription.get("subscription_id") if existing_subscription else None

    current = db.execute(
        text(
            "SELECT billing_transaction_id::text AS billing_transaction_id, provider_occurred_at, provider_event_id "
            "FROM public.ttl_billing_transactions_v2 WHERE paddle_transaction_id = :id FOR UPDATE"
        ),
        {"id": paddle_transaction_id},
    ).mappings().first()
    if current:
        disposition = classify_provider_event_order(
            incoming_event_id=event_id,
            incoming_occurred_at=occurred_at,
            current_event_id=current["provider_event_id"],
            current_occurred_at=current["provider_occurred_at"],
        )
        if disposition is ProviderEventDisposition.STALE:
            return "stale_transaction_event"
        if disposition is ProviderEventDisposition.DUPLICATE:
            return "duplicate_transaction_event"
        if disposition is ProviderEventDisposition.RECONCILIATION_REQUIRED:
            raise ProviderOrderingConflict("transaction_event_order_requires_reconciliation")
        db.execute(
            text(
                """
                UPDATE public.ttl_billing_transactions_v2
                SET subscription_id = CAST(:subscription_id AS uuid),
                    transaction_status = :status,
                    currency = :currency,
                    subtotal_minor = :subtotal,
                    tax_minor = :tax,
                    total_minor = :total,
                    provider_occurred_at = :occurred_at,
                    provider_event_id = :event_id,
                    transaction_metadata = CAST(:metadata AS jsonb)
                WHERE paddle_transaction_id = :transaction_id
                """
            ),
            {
                "subscription_id": local_subscription_id,
                "status": status_value,
                "currency": currency,
                "subtotal": subtotal,
                "tax": tax,
                "total": total,
                "occurred_at": occurred_at,
                "event_id": event_id,
                "metadata": json.dumps({
                    "provider_event_type": event_type,
                    "subscription_id": paddle_subscription_id,
                    "payment_failure": (
                        {
                            "attempt_status": (data.get("payments") or [{}])[0].get("status")
                                if isinstance(data.get("payments"), list) and data.get("payments") and isinstance(data["payments"][0], dict) else None,
                            "attempt_id": (data.get("payments") or [{}])[0].get("payment_attempt_id")
                                if isinstance(data.get("payments"), list) and data.get("payments") and isinstance(data["payments"][0], dict) else None,
                        } if event_type == "transaction.payment_failed" else None
                    ),
                }, separators=(",", ":")),
                "transaction_id": paddle_transaction_id,
            },
        )
    else:
        db.execute(
            text(
                """
                INSERT INTO public.ttl_billing_transactions_v2 (
                  billing_account_id, subscription_id, paddle_transaction_id,
                  transaction_status, currency, subtotal_minor, tax_minor,
                  total_minor, provider_occurred_at, provider_event_id, transaction_metadata
                ) VALUES (
                  CAST(:billing_account_id AS uuid), CAST(:subscription_id AS uuid), :transaction_id,
                  :status, :currency, :subtotal, :tax, :total,
                  :occurred_at, :event_id, CAST(:metadata AS jsonb)
                )
                """
            ),
            {
                "billing_account_id": billing_account_id,
                "subscription_id": local_subscription_id,
                "transaction_id": paddle_transaction_id,
                "status": status_value,
                "currency": currency,
                "subtotal": subtotal,
                "tax": tax,
                "total": total,
                "occurred_at": occurred_at,
                "event_id": event_id,
                "metadata": json.dumps({
                    "provider_event_type": event_type,
                    "subscription_id": paddle_subscription_id,
                    "payment_failure": (
                        {
                            "attempt_status": (data.get("payments") or [{}])[0].get("status")
                                if isinstance(data.get("payments"), list) and data.get("payments") and isinstance(data["payments"][0], dict) else None,
                            "attempt_id": (data.get("payments") or [{}])[0].get("payment_attempt_id")
                                if isinstance(data.get("payments"), list) and data.get("payments") and isinstance(data["payments"][0], dict) else None,
                        } if event_type == "transaction.payment_failed" else None
                    ),
                }, separators=(",", ":")),
            },
        )

    if checkout_attempt_id and status_value in {"completed", "paid"}:
        db.execute(
            text(
                """
                UPDATE public.ttl_checkout_attempts_v2
                SET checkout_status = 'completed',
                    processor_status = 'completed',
                    updated_at = now()
                WHERE checkout_attempt_id = CAST(:checkout_attempt_id AS uuid)
                  AND billing_account_id = CAST(:billing_account_id AS uuid)
                """
            ),
            {"checkout_attempt_id": checkout_attempt_id, "billing_account_id": billing_account_id},
        )

    invoice_id = str(data.get("invoice_id") or "").strip()
    if _PADDLE_INVOICE_RE.fullmatch(invoice_id):
        invoice_url = data.get("invoice_url") or data.get("invoice_pdf_url")
        db.execute(
            text(
                """
                INSERT INTO public.ttl_billing_invoices_v2 (
                  billing_account_id, billing_transaction_id, paddle_invoice_id,
                  invoice_status, currency, total_minor, invoice_url, issued_at, paid_at
                )
                SELECT CAST(:billing_account_id AS uuid), bt.billing_transaction_id, :invoice_id,
                       :invoice_status, :currency, :total, :invoice_url,
                       :issued_at, :paid_at
                FROM public.ttl_billing_transactions_v2 bt
                WHERE bt.paddle_transaction_id = :transaction_id
                ON CONFLICT (paddle_invoice_id) DO UPDATE SET
                  invoice_status = EXCLUDED.invoice_status,
                  total_minor = EXCLUDED.total_minor,
                  invoice_url = COALESCE(EXCLUDED.invoice_url, ttl_billing_invoices_v2.invoice_url),
                  paid_at = COALESCE(EXCLUDED.paid_at, ttl_billing_invoices_v2.paid_at)
                """
            ),
            {
                "billing_account_id": billing_account_id,
                "invoice_id": invoice_id,
                "invoice_status": status_value,
                "currency": currency,
                "total": total,
                "invoice_url": str(invoice_url)[:2048] if invoice_url else None,
                "issued_at": parse_provider_datetime(data.get("billed_at"), field="invoice_issued_at"),
                "paid_at": occurred_at if status_value in {"completed", "paid"} else None,
                "transaction_id": paddle_transaction_id,
            },
        )

    db.execute(
        text(
            """
            INSERT INTO public.ttl_billing_audit_events_v2 (
              billing_account_id, workspace_id, actor_user_id,
              event_key, event_source, event_details, occurred_at
            ) VALUES (
              CAST(:billing_account_id AS uuid), NULL, NULL, 'paddle_transaction_state_updated',
              'paddle', CAST(:details AS jsonb), :occurred_at
            )
            """
        ),
        {
            "billing_account_id": billing_account_id,
            "details": json.dumps({"event_id": event_id, "transaction_id": paddle_transaction_id, "status": status_value}),
            "occurred_at": occurred_at,
        },
    )
    return "transaction_updated"


def _subscription_event(
    db,
    *,
    event_id: str,
    event_type: str,
    occurred_at: datetime,
    data: dict[str, Any],
) -> str:
    paddle_subscription_id = str(data.get("id") or "").strip()
    if not _PADDLE_SUBSCRIPTION_RE.fullmatch(paddle_subscription_id):
        raise PermanentProcessorError("paddle_subscription_id_invalid")
    current = db.execute(
        text(
            """
            SELECT subscription_id::text AS subscription_id,
                   billing_account_id::text AS billing_account_id,
                   plan_version_id::text AS plan_version_id,
                   price_version_id::text AS price_version_id,
                   current_period_start, current_period_end,
                   past_due_since, grace_period_ends_at, grace_expiry_processed_at,
                   provider_occurred_at, last_provider_event_id
            FROM public.ttl_subscriptions_v2
            WHERE paddle_subscription_id = :id
            FOR UPDATE
            """
        ),
        {"id": paddle_subscription_id},
    ).mappings().first()
    current = dict(current) if current else None
    if current:
        disposition = classify_provider_event_order(
            incoming_event_id=event_id,
            incoming_occurred_at=occurred_at,
            current_event_id=current.get("last_provider_event_id"),
            current_occurred_at=current.get("provider_occurred_at"),
        )
        if disposition is ProviderEventDisposition.STALE:
            return "stale_subscription_event"
        if disposition is ProviderEventDisposition.DUPLICATE:
            return "duplicate_subscription_event"
        if disposition is ProviderEventDisposition.RECONCILIATION_REQUIRED:
            raise ProviderOrderingConflict("subscription_event_order_requires_reconciliation")

    billing_account_id, plan_version_id, price_version_id, workspace_ids = _resolve_account_and_plan(
        db, data=data, existing_subscription=current
    )
    if current and str(current["billing_account_id"]) != billing_account_id:
        raise ManualReviewRequired("subscription_billing_account_changed")

    status_value = normalize_paddle_subscription_status(data.get("status"))
    event_status_fallback = {
        "subscription.canceled": "canceled",
        "subscription.cancelled": "canceled",
        "subscription.paused": "paused",
        "subscription.past_due": "past_due",
        "subscription.resumed": "active",
        "subscription.activated": "active",
        "subscription.trialing": "trialing",
    }
    if status_value == "unknown":
        status_value = event_status_fallback.get(event_type, "unknown")
    past_due_since = None
    grace_period_ends_at = None
    if status_value == "past_due":
        past_due_since = (current or {}).get("past_due_since") or occurred_at
        grace_period_ends_at = (current or {}).get("grace_period_ends_at")
        if grace_period_ends_at is None:
            grace_hours = max(0, min(int(getattr(settings, "TTL_BILLING_PAST_DUE_GRACE_HOURS", 0)), 720))
            grace_period_ends_at = past_due_since + timedelta(hours=grace_hours)
    period = data.get("current_billing_period")
    if not isinstance(period, dict):
        period = data.get("billing_period") if isinstance(data.get("billing_period"), dict) else {}
    starts_at = parse_provider_datetime(period.get("starts_at"), field="subscription_period_start")
    ends_at = parse_provider_datetime(period.get("ends_at"), field="subscription_period_end")
    if current:
        starts_at = starts_at or current.get("current_period_start")
        ends_at = ends_at or current.get("current_period_end")
    scheduled_change = data.get("scheduled_change") if isinstance(data.get("scheduled_change"), dict) else {}
    cancel_at_period_end = str(scheduled_change.get("action") or "").lower() == "cancel"
    custom = _custom_data(data)
    if current:
        subscription_id = current["subscription_id"]
        db.execute(
            text(
                """
                UPDATE public.ttl_subscriptions_v2
                SET plan_version_id = CAST(:plan_version_id AS uuid),
                    price_version_id = CAST(:price_version_id AS uuid),
                    subscription_status = :status,
                    current_period_start = COALESCE(:period_start, current_period_start),
                    current_period_end = COALESCE(:period_end, current_period_end),
                    past_due_since = :past_due_since,
                    grace_period_ends_at = :grace_period_ends_at,
                    grace_expiry_processed_at = CASE WHEN :status = 'past_due' THEN grace_expiry_processed_at ELSE NULL END,
                    cancel_at_period_end = :cancel_at_period_end,
                    scheduled_change = CAST(:scheduled_change AS jsonb),
                    provider_occurred_at = :occurred_at,
                    last_provider_event_id = :event_id,
                    updated_at = now()
                WHERE subscription_id = CAST(:subscription_id AS uuid)
                """
            ),
            {
                "plan_version_id": plan_version_id,
                "price_version_id": price_version_id,
                "status": status_value,
                "period_start": starts_at,
                "period_end": ends_at,
                "past_due_since": past_due_since,
                "grace_period_ends_at": grace_period_ends_at,
                "cancel_at_period_end": cancel_at_period_end,
                "scheduled_change": json.dumps(scheduled_change, separators=(",", ":")),
                "occurred_at": occurred_at,
                "event_id": event_id,
                "subscription_id": subscription_id,
            },
        )
    else:
        subscription_id = str(uuid4())
        db.execute(
            text(
                """
                INSERT INTO public.ttl_subscriptions_v2 (
                  subscription_id, billing_account_id, plan_version_id, price_version_id,
                  paddle_subscription_id, subscription_status, current_period_start,
                  current_period_end, past_due_since, grace_period_ends_at, cancel_at_period_end, scheduled_change,
                  provider_occurred_at, last_provider_event_id
                ) VALUES (
                  CAST(:subscription_id AS uuid), CAST(:billing_account_id AS uuid), CAST(:plan_version_id AS uuid),
                  CAST(:price_version_id AS uuid), :paddle_subscription_id, :status,
                  :period_start, :period_end, :past_due_since, :grace_period_ends_at, :cancel_at_period_end,
                  CAST(:scheduled_change AS jsonb), :occurred_at, :event_id
                )
                """
            ),
            {
                "subscription_id": subscription_id,
                "billing_account_id": billing_account_id,
                "plan_version_id": plan_version_id,
                "price_version_id": price_version_id,
                "paddle_subscription_id": paddle_subscription_id,
                "status": status_value,
                "period_start": starts_at,
                "period_end": ends_at,
                "past_due_since": past_due_since,
                "grace_period_ends_at": grace_period_ends_at,
                "cancel_at_period_end": cancel_at_period_end,
                "scheduled_change": json.dumps(scheduled_change, separators=(",", ":")),
                "occurred_at": occurred_at,
                "event_id": event_id,
            },
        )

    # Transaction webhooks can be delivered before subscription.created. Link
    # those already-ledgered rows once the local subscription identity exists.
    db.execute(
        text(
            """
            UPDATE public.ttl_billing_transactions_v2
            SET subscription_id = CAST(:subscription_id AS uuid)
            WHERE billing_account_id = CAST(:billing_account_id AS uuid)
              AND subscription_id IS NULL
              AND transaction_metadata->>'subscription_id' = :paddle_subscription_id
            """
        ),
        {
            "subscription_id": subscription_id,
            "billing_account_id": billing_account_id,
            "paddle_subscription_id": paddle_subscription_id,
        },
    )

    # For a subscription event we materialize the approved catalogue snapshot
    # only after the provider state has been persisted within this transaction.
    effective_from = starts_at or occurred_at
    materialize_subscription_entitlements(
        db,
        billing_account_id=billing_account_id,
        plan_version_id=plan_version_id,
        paddle_subscription_id=paddle_subscription_id,
        subscription_id=subscription_id,
        subscription_status=status_value,
        effective_from=effective_from,
        effective_until=(grace_period_ends_at if status_value == "past_due" else ends_at),
        effective_at=_utc_now(),
        grace_period_ends_at=grace_period_ends_at,
    )
    db.execute(
        text(
            """
            INSERT INTO public.ttl_billing_audit_events_v2 (
              billing_account_id, workspace_id, actor_user_id,
              event_key, event_source, event_details, occurred_at
            ) VALUES (
              CAST(:billing_account_id AS uuid), NULL, NULL, 'paddle_subscription_state_updated',
              'paddle', CAST(:details AS jsonb), :occurred_at
            )
            """
        ),
        {
            "billing_account_id": billing_account_id,
            "details": json.dumps({
                "event_id": event_id,
                "subscription_id": paddle_subscription_id,
                "status": status_value,
                "cancel_at_period_end": cancel_at_period_end,
                "workspace_ids": workspace_ids,
            }, separators=(",", ":")),
            "occurred_at": occurred_at,
        },
    )
    return "subscription_updated"


def _process_event(db, event: dict[str, Any]) -> str:
    event_type = str(event["event_type"])
    event_id = str(event["paddle_event_id"])
    occurred_at = event["occurred_at"]
    payload = event["payload_json"]
    data = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(data, dict):
        raise PermanentProcessorError("webhook_event_data_invalid")

    if event_type.startswith("subscription."):
        supported = {
            "subscription.created", "subscription.activated", "subscription.trialing",
            "subscription.updated", "subscription.paused", "subscription.resumed",
            "subscription.past_due", "subscription.canceled", "subscription.cancelled",
        }
        if event_type not in supported:
            return "ignored_unsupported_event"
    elif event_type.startswith("transaction."):
        supported = {
            "transaction.completed", "transaction.paid", "transaction.billed",
            "transaction.payment_failed", "transaction.past_due",
            "transaction.canceled", "transaction.cancelled",
        }
        if event_type not in supported:
            return "ignored_unsupported_event"
    else:
        return "ignored_unsupported_event"

    ownership = classify_v2_event_ownership(
        db,
        event_type=event_type,
        data=data,
    )
    if not ownership.is_v2:
        # Shared Paddle Live destinations can receive V1 and V2 events. A
        # clearly non-V2 event is durably acknowledged as ignored rather than
        # retried or dead-lettered by the V2 processor.
        return ownership.result_code

    if event_type.startswith("subscription."):
        return _subscription_event(
            db, event_id=event_id, event_type=event_type,
            occurred_at=occurred_at, data=data,
        )
    return _transaction_event(db, event_id=event_id, event_type=event_type, occurred_at=occurred_at, data=data)


def _lease_webhook(
    worker_id: str,
    lease_seconds: int,
    attempt_limit: int,
) -> dict[str, Any] | None:
    db = _session()
    try:
        row = db.execute(
            _CLAIM_WEBHOOK_SQL,
            {"attempt_limit": max(1, int(attempt_limit))},
        ).mappings().first()
        if row is None:
            db.rollback()
            return None
        event_row = dict(row)
        prior_attempt = int(row["processing_attempts"] or 0)
        if row["processing_status"] == "processing":
            # A worker died after committing its lease. Record that durable
            # attempt as interrupted before assigning the replacement lease.
            db.execute(
                text(
                    """
                    UPDATE public.ttl_paddle_webhook_attempts_v2
                    SET attempt_status = 'retryable_failure',
                        error_code = 'processor_lease_expired',
                        error_class = 'ProcessorLeaseExpired',
                        completed_at = now()
                    WHERE webhook_event_record_id = CAST(:record_id AS uuid)
                      AND attempt_number = :attempt_number
                      AND attempt_status = 'started'
                    """
                ),
                {"record_id": row["webhook_event_record_id"], "attempt_number": prior_attempt},
            )
        attempt_number = prior_attempt + 1
        token = str(uuid4())
        db.execute(
            text(
                """
                UPDATE public.ttl_paddle_webhook_events_v2
                SET processing_status = 'processing',
                    processing_attempts = :attempt_number,
                    next_attempt_at = NULL,
                    processor_lease_owner = :worker_id,
                    processor_lease_token = CAST(:lease_token AS uuid),
                    processor_lease_expires_at = now() + make_interval(secs => :lease_seconds),
                    last_error_code = NULL
                WHERE webhook_event_record_id = CAST(:record_id AS uuid)
                """
            ),
            {
                "attempt_number": attempt_number,
                "worker_id": worker_id[:120],
                "lease_token": token,
                "lease_seconds": int(lease_seconds),
                "record_id": row["webhook_event_record_id"],
            },
        )
        db.execute(
            text(
                """
                INSERT INTO public.ttl_paddle_webhook_attempts_v2
                  (webhook_event_record_id, attempt_number, attempt_status)
                VALUES (CAST(:record_id AS uuid), :attempt_number, 'started')
                """
            ),
            {"record_id": row["webhook_event_record_id"], "attempt_number": attempt_number},
        )
        db.commit()
        event_row["processing_attempts"] = attempt_number
        event_row["lease_token"] = token
        return event_row
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)


def process_next_webhook(
    max_attempts: int = 12,
    *,
    worker_id: str | None = None,
    lease_seconds: int = 180,
) -> bool:
    worker_id = (worker_id or f"billing-processor-{os.getpid()}")[:120]
    lease_seconds = max(30, min(int(lease_seconds), 900))
    event_row = _lease_webhook(worker_id, lease_seconds, max_attempts)
    if event_row is None:
        return False

    db = _session()
    attempt_number = int(event_row["processing_attempts"])
    lease_token = str(event_row["lease_token"])
    record_id = str(event_row["webhook_event_record_id"])
    try:
        locked_event = db.execute(
            text(
                """
                SELECT webhook_event_record_id::text AS webhook_event_record_id,
                       paddle_event_id, event_type, occurred_at, payload_json,
                       processing_attempts
                FROM public.ttl_paddle_webhook_events_v2
                WHERE webhook_event_record_id = CAST(:record_id AS uuid)
                  AND processor_lease_token = CAST(:lease_token AS uuid)
                  AND processing_status = 'processing'
                FOR UPDATE
                """
            ),
            {"record_id": record_id, "lease_token": lease_token},
        ).mappings().first()
        if not locked_event:
            db.rollback()
            return True
        outcome = _process_event(db, dict(locked_event))
        final_status = (
            "ignored"
            if outcome == "ignored" or outcome.startswith("ignored_")
            or outcome in {"stale_transaction_event", "stale_subscription_event"}
            else "processed"
        )
        result_code = re.sub(r"[^a-z0-9_]", "_", str(outcome).lower())[:80] or "processed"
        updated = db.execute(
            text(
                """
                UPDATE public.ttl_paddle_webhook_events_v2
                SET processing_status = :status,
                    processing_result_code = :result_code,
                    next_attempt_at = NULL,
                    processed_at = now(),
                    last_error_code = NULL,
                    processor_lease_owner = NULL,
                    processor_lease_token = NULL,
                    processor_lease_expires_at = NULL
                WHERE webhook_event_record_id = CAST(:record_id AS uuid)
                  AND processor_lease_token = CAST(:lease_token AS uuid)
                """
            ),
            {
                "status": final_status,
                "result_code": result_code,
                "record_id": record_id,
                "lease_token": lease_token,
            },
        )
        if updated.rowcount != 1:
            raise RetryableProcessorError("webhook_lease_lost_before_finalize")
        db.execute(
            text(
                """
                UPDATE public.ttl_paddle_webhook_attempts_v2
                SET attempt_status = 'succeeded', completed_at = now()
                WHERE webhook_event_record_id = CAST(:record_id AS uuid)
                  AND attempt_number = :attempt_number
                  AND attempt_status = 'started'
                """
            ),
            {"record_id": record_id, "attempt_number": attempt_number},
        )
        db.commit()
        return True
    except Exception as exc:
        db.rollback()
        if isinstance(exc, (PermanentProcessorError, ManualReviewRequired)):
            code = exc.code
            permanent = True
        elif isinstance(exc, RetryableProcessorError):
            code = exc.code
            permanent = False
        else:
            code = "webhook_processor_unexpected_error"
            permanent = False
            logger.exception("Billing V2 webhook processor encountered an unexpected failure.")
        dead = permanent or attempt_number >= max(1, int(max_attempts))
        next_attempt = None if dead else _utc_now() + timedelta(seconds=_backoff_seconds(attempt_number))
        failure = _session()
        try:
            updated = failure.execute(
                text(
                    """
                    UPDATE public.ttl_paddle_webhook_events_v2
                    SET processing_status = :status,
                        next_attempt_at = :next_attempt,
                        last_error_code = :error_code,
                        processor_lease_owner = NULL,
                        processor_lease_token = NULL,
                        processor_lease_expires_at = NULL
                    WHERE webhook_event_record_id = CAST(:record_id AS uuid)
                      AND processor_lease_token = CAST(:lease_token AS uuid)
                    """
                ),
                {
                    "status": "dead_letter" if dead else "retry",
                    "next_attempt": next_attempt,
                    "error_code": code[:80],
                    "record_id": record_id,
                    "lease_token": lease_token,
                },
            )
            if updated.rowcount == 1:
                failure.execute(
                    text(
                        """
                        UPDATE public.ttl_paddle_webhook_attempts_v2
                        SET attempt_status = :attempt_status,
                            error_code = :error_code,
                            error_class = :error_class,
                            completed_at = now()
                        WHERE webhook_event_record_id = CAST(:record_id AS uuid)
                          AND attempt_number = :attempt_number
                          AND attempt_status = 'started'
                        """
                    ),
                    {
                        "attempt_status": "permanent_failure" if dead else "retryable_failure",
                        "error_code": code[:80],
                        "error_class": type(exc).__name__[:80],
                        "record_id": record_id,
                        "attempt_number": attempt_number,
                    },
                )
            failure.commit()
        except Exception:
            failure.rollback()
            raise
        finally:
            _close_session(failure)
        return True
    finally:
        _close_session(db)


def _exhaust_expired_processor_leases(max_attempts: int, limit: int = 200) -> dict[str, int]:
    """Move repeatedly crashed queue items to explicit manual-review/dead-letter states."""
    db = _session()
    try:
        params = {"max_attempts": max(1, int(max_attempts)), "limit": max(1, min(int(limit), 1000))}
        webhook_count = db.execute(
            text(
                """
                WITH candidates AS (
                  SELECT webhook_event_record_id, processing_attempts
                  FROM public.ttl_paddle_webhook_events_v2
                  WHERE processing_status = 'processing'
                    AND processor_lease_expires_at < now()
                    AND processing_attempts >= :max_attempts
                  ORDER BY processor_lease_expires_at
                  LIMIT :limit
                  FOR UPDATE SKIP LOCKED
                ), exhausted AS (
                  UPDATE public.ttl_paddle_webhook_events_v2 e
                  SET processing_status = 'dead_letter', next_attempt_at = NULL,
                      last_error_code = 'processor_lease_expired_after_attempt_limit',
                      processor_lease_owner = NULL, processor_lease_token = NULL,
                      processor_lease_expires_at = NULL
                  FROM candidates c
                  WHERE e.webhook_event_record_id = c.webhook_event_record_id
                  RETURNING e.webhook_event_record_id, c.processing_attempts
                ), attempts AS (
                  UPDATE public.ttl_paddle_webhook_attempts_v2 a
                  SET attempt_status = 'permanent_failure',
                      error_code = 'processor_lease_expired_after_attempt_limit',
                      error_class = 'ProcessorLeaseExpired', completed_at = now()
                  FROM exhausted x
                  WHERE a.webhook_event_record_id = x.webhook_event_record_id
                    AND a.attempt_number = x.processing_attempts
                    AND a.attempt_status = 'started'
                  RETURNING a.webhook_event_record_id
                ) SELECT count(*) FROM exhausted
                """
            ), params
        ).scalar_one()
        checkout_count = db.execute(
            text(
                """
                WITH candidates AS (
                  SELECT checkout_attempt_id
                  FROM public.ttl_checkout_attempts_v2
                  WHERE processor_status = 'processing'
                    AND processor_lease_expires_at < now()
                    AND processor_attempts >= :max_attempts
                  ORDER BY processor_lease_expires_at
                  LIMIT :limit
                  FOR UPDATE SKIP LOCKED
                ), exhausted AS (
                  UPDATE public.ttl_checkout_attempts_v2 c
                  SET processor_status = 'review_required',
                      checkout_status = 'failed',
                      processor_next_attempt_at = NULL,
                      last_processor_error_code = 'processor_lease_expired_after_attempt_limit',
                      processor_lease_owner = NULL, processor_lease_token = NULL,
                      processor_lease_expires_at = NULL, updated_at = now()
                  FROM candidates x
                  WHERE c.checkout_attempt_id = x.checkout_attempt_id
                  RETURNING c.billing_account_id, c.workspace_id, c.checkout_attempt_id
                ), audit AS (
                  INSERT INTO public.ttl_billing_audit_events_v2 (
                    billing_account_id, workspace_id, actor_user_id,
                    event_key, event_source, event_details, occurred_at
                  )
                  SELECT billing_account_id, workspace_id, NULL,
                         'billing_checkout_processor_review_required', 'system',
                         jsonb_build_object('checkout_attempt_id', checkout_attempt_id::text,
                           'reason', 'processor_lease_expired_after_attempt_limit'), now()
                  FROM exhausted RETURNING billing_audit_event_id
                ) SELECT count(*) FROM exhausted
                """
            ), params
        ).scalar_one()
        command_count = db.execute(
            text(
                """
                WITH candidates AS (
                  SELECT billing_command_id
                  FROM public.ttl_billing_commands_v2
                  WHERE processor_status = 'processing'
                    AND processor_lease_expires_at < now()
                    AND processor_attempts >= :max_attempts
                  ORDER BY processor_lease_expires_at
                  LIMIT :limit
                  FOR UPDATE SKIP LOCKED
                ), exhausted AS (
                  UPDATE public.ttl_billing_commands_v2 c
                  SET processor_status = 'review_required', command_status = 'rejected',
                      processor_next_attempt_at = NULL,
                      last_processor_error_code = 'processor_lease_expired_after_attempt_limit',
                      processor_lease_owner = NULL, processor_lease_token = NULL,
                      processor_lease_expires_at = NULL
                  FROM candidates x
                  WHERE c.billing_command_id = x.billing_command_id
                  RETURNING c.billing_account_id, c.workspace_id, c.billing_command_id
                ), audit AS (
                  INSERT INTO public.ttl_billing_audit_events_v2 (
                    billing_account_id, workspace_id, actor_user_id,
                    event_key, event_source, event_details, occurred_at
                  )
                  SELECT billing_account_id, workspace_id, NULL,
                         'billing_command_processor_review_required', 'system',
                         jsonb_build_object('billing_command_id', billing_command_id::text,
                           'reason', 'processor_lease_expired_after_attempt_limit'), now()
                  FROM exhausted RETURNING billing_audit_event_id
                ) SELECT count(*) FROM exhausted
                """
            ), params
        ).scalar_one()
        db.commit()
        return {"webhooks": int(webhook_count), "checkouts": int(checkout_count), "commands": int(command_count)}
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)


def _finish_command(
    command: dict[str, Any],
    *,
    command_status: str,
    processor_status: str,
    result_reference: str | None = None,
    error_code: str | None = None,
) -> None:
    db = _session()
    try:
        result = db.execute(
            text(
                """
                UPDATE public.ttl_billing_commands_v2
                SET command_status = :command_status,
                    processor_status = :processor_status,
                    processed_at = CASE WHEN :command_status = 'completed' THEN now() ELSE processed_at END,
                    result_reference = :result_reference,
                    last_processor_error_code = :error_code,
                    processor_next_attempt_at = NULL,
                    processor_lease_owner = NULL,
                    processor_lease_token = NULL,
                    processor_lease_expires_at = NULL
                WHERE billing_command_id = CAST(:command_id AS uuid)
                  AND processor_lease_token = CAST(:lease_token AS uuid)
                """
            ),
            {
                "command_status": command_status,
                "processor_status": processor_status,
                "result_reference": result_reference,
                "error_code": error_code,
                "command_id": command["billing_command_id"],
                "lease_token": command["lease_token"],
            },
        )
        if result.rowcount != 1:
            raise RetryableProcessorError("billing_command_lease_lost")
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)


def process_command(client: PaddleV2Client, command: dict[str, Any], attempt_limit: int = 12) -> str:
    attempt = int(command.get("processor_attempts") or 1)
    try:
        if command.get("command_type") != "cancel_subscription":
            raise PermanentProcessorError("billing_command_type_not_implemented_in_batch_2_1")
        db = _session()
        try:
            subscription = db.execute(
                text(
                    """
                    SELECT s.subscription_id::text AS subscription_id,
                           s.paddle_subscription_id, s.subscription_status,
                           s.current_period_end, s.cancel_at_period_end
                    FROM public.ttl_subscriptions_v2 s
                    JOIN public.ttl_billing_accounts_v2 a
                      ON a.billing_account_id = s.billing_account_id
                     AND a.account_status = 'active'
                    JOIN public.ttl_billing_account_workspaces_v2 m
                      ON m.billing_account_id = s.billing_account_id
                     AND m.workspace_id = :workspace_id
                     AND m.mapping_status = 'active'
                     AND m.effective_from <= now()
                     AND (m.effective_until IS NULL OR m.effective_until > now())
                    WHERE s.subscription_id = CAST(:subscription_id AS uuid)
                      AND s.billing_account_id = CAST(:billing_account_id AS uuid)
                    """
                ),
                {
                    "subscription_id": command["subscription_id"],
                    "billing_account_id": command["billing_account_id"],
                    "workspace_id": command["workspace_id"],
                },
            ).mappings().first()
            db.rollback()
        finally:
            _close_session(db)
        if not subscription or not subscription.get("paddle_subscription_id"):
            raise PermanentProcessorError("paddle_subscription_mapping_missing")
        paddle_sub_id = str(subscription["paddle_subscription_id"])
        if not _PADDLE_SUBSCRIPTION_RE.fullmatch(paddle_sub_id):
            raise PermanentProcessorError("paddle_subscription_id_invalid")
        # Read before writing so a process restart after an accepted provider
        # cancellation adopts the existing scheduled change instead of sending
        # another state-changing request.
        try:
            current_provider = _paddle_data(client.get_subscription(paddle_sub_id))
        except PaddleV2APIError as exc:
            if exc.status_code and 400 <= exc.status_code < 500 and exc.status_code != 429:
                raise PermanentProcessorError(f"paddle_subscription_read_rejected:{exc.code}") from exc
            retryable = attempt < max(1, int(attempt_limit))
            _mark_command_failure(
                str(command["billing_command_id"]), str(command["lease_token"]),
                f"paddle_subscription_read_unavailable:{exc.code}",
                retryable=retryable, attempt=attempt,
            )
            return "retry_scheduled" if retryable else "failed"
        scheduled = current_provider.get("scheduled_change")
        if not (isinstance(scheduled, dict) and str(scheduled.get("action") or "").lower() == "cancel"):
            try:
                response = client.cancel_subscription(paddle_subscription_id=paddle_sub_id)
                provider_sub = _paddle_data(response)
                scheduled = provider_sub.get("scheduled_change")
            except PaddleV2APIError as exc:
                if exc.status_code == 429:
                    raise RetryableProcessorError(f"paddle_cancel_rate_limited:{exc.code}") from exc
                if exc.status_code and 400 <= exc.status_code < 500:
                    raise PermanentProcessorError(f"paddle_cancel_rejected:{exc.code}") from exc
                # The POST may have reached Paddle. Confirm the provider state;
                # never resend the cancellation if the outcome is ambiguous.
                try:
                    recovered = _paddle_data(client.get_subscription(paddle_sub_id))
                    recovered_change = recovered.get("scheduled_change")
                    if isinstance(recovered_change, dict) and str(recovered_change.get("action") or "").lower() == "cancel":
                        provider_sub = recovered
                        scheduled = recovered_change
                    else:
                        raise ManualReviewRequired("ambiguous_paddle_cancel_requires_review") from exc
                except ManualReviewRequired:
                    raise
                except Exception as lookup_exc:
                    raise ManualReviewRequired("ambiguous_paddle_cancel_lookup_failed") from lookup_exc
        if not isinstance(scheduled, dict) or str(scheduled.get("action") or "").lower() != "cancel":
            raise ManualReviewRequired("paddle_cancel_response_missing_scheduled_change")
        db = _session()
        try:
            db.execute(
                text(
                    """
                    UPDATE public.ttl_subscriptions_v2
                    SET cancel_at_period_end = true,
                        scheduled_change = CAST(:scheduled_change AS jsonb),
                        updated_at = now()
                    WHERE subscription_id = CAST(:subscription_id AS uuid)
                    """
                ),
                {
                    "scheduled_change": json.dumps(scheduled, separators=(",", ":")),
                    "subscription_id": command["subscription_id"],
                },
            )
            db.commit()
        finally:
            _close_session(db)
        _finish_command(
            command, command_status="completed", processor_status="completed",
            result_reference=paddle_sub_id,
        )
        return "cancellation_scheduled"
    except ManualReviewRequired as exc:
        _finish_command(
            command, command_status="rejected", processor_status="review_required",
            error_code=exc.code,
        )
        return "review_required"
    except PermanentProcessorError as exc:
        _finish_command(
            command, command_status="failed", processor_status="failed",
            error_code=exc.code,
        )
        return "failed"
    except RetryableProcessorError as exc:
        retryable = attempt < max(1, int(attempt_limit))
        _mark_command_failure(
            str(command["billing_command_id"]), str(command["lease_token"]),
            exc.code if retryable else f"retry_limit_exceeded:{exc.code}",
            retryable=retryable, attempt=attempt,
        )
        return "retry_scheduled" if retryable else "failed"
    except Exception:
        logger.exception("Billing V2 command processor encountered an unexpected failure.")
        retryable = attempt < max(1, int(attempt_limit))
        _mark_command_failure(
            str(command["billing_command_id"]), str(command["lease_token"]),
            "processor_unexpected_error", retryable=retryable, attempt=attempt,
        )
        return "retry_scheduled" if retryable else "failed"


def process_expired_checkout_intents(limit: int = 500) -> int:
    """Expire stale checkout intents and append an audit event in one transaction."""
    db = _session()
    try:
        count = db.execute(
            text(
                """
                WITH candidates AS (
                  SELECT checkout_attempt_id
                  FROM public.ttl_checkout_attempts_v2
                  WHERE checkout_status = 'created'
                    AND expires_at IS NOT NULL AND expires_at <= now()
                  ORDER BY expires_at, checkout_attempt_id
                  LIMIT :limit
                  FOR UPDATE SKIP LOCKED
                ), expired AS (
                  UPDATE public.ttl_checkout_attempts_v2 c
                  SET checkout_status = 'expired',
                      processor_status = 'failed',
                      processor_next_attempt_at = NULL,
                      processor_lease_owner = NULL,
                      processor_lease_token = NULL,
                      processor_lease_expires_at = NULL,
                      last_processor_error_code = 'checkout_intent_expired',
                      updated_at = now()
                  FROM candidates x
                  WHERE c.checkout_attempt_id = x.checkout_attempt_id
                  RETURNING c.billing_account_id, c.workspace_id, c.checkout_attempt_id
                ), audit AS (
                  INSERT INTO public.ttl_billing_audit_events_v2 (
                    billing_account_id, workspace_id, actor_user_id,
                    event_key, event_source, event_details, occurred_at
                  )
                  SELECT billing_account_id, workspace_id, NULL,
                         'billing_checkout_intent_expired', 'system',
                         jsonb_build_object('checkout_attempt_id', checkout_attempt_id::text), now()
                  FROM expired
                  RETURNING billing_audit_event_id
                )
                SELECT count(*) FROM expired
                """
            ),
            {"limit": max(1, min(int(limit), 2000))},
        ).scalar_one()
        db.commit()
        return int(count)
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)


def process_expired_past_due_grace_periods(limit: int = 200) -> int:
    """Suspend plan grants once an account's persisted payment grace expires."""
    db = _session()
    now = _utc_now()
    try:
        rows = db.execute(
            text(
                """
                SELECT subscription_id::text AS subscription_id,
                       billing_account_id::text AS billing_account_id,
                       plan_version_id::text AS plan_version_id,
                       paddle_subscription_id, current_period_start,
                       grace_period_ends_at
                FROM public.ttl_subscriptions_v2
                WHERE subscription_status = 'past_due'
                  AND grace_period_ends_at IS NOT NULL
                  AND grace_period_ends_at <= :now
                  AND grace_expiry_processed_at IS NULL
                ORDER BY grace_period_ends_at, subscription_id
                LIMIT :limit
                FOR UPDATE SKIP LOCKED
                """
            ),
            {"now": now, "limit": max(1, min(int(limit), 1000))},
        ).mappings().all()
        for row in rows:
            row = dict(row)
            effective_from = row.get("current_period_start") or row["grace_period_ends_at"]
            materialize_subscription_entitlements(
                db,
                billing_account_id=str(row["billing_account_id"]),
                plan_version_id=str(row["plan_version_id"]),
                paddle_subscription_id=str(row["paddle_subscription_id"]),
                subscription_id=str(row["subscription_id"]),
                subscription_status="past_due",
                effective_from=effective_from,
                effective_until=row["grace_period_ends_at"],
                effective_at=now,
                grace_period_ends_at=row["grace_period_ends_at"],
            )
            db.execute(
                text(
                    "UPDATE public.ttl_subscriptions_v2 "
                    "SET grace_expiry_processed_at = :now, updated_at = now() "
                    "WHERE subscription_id = CAST(:subscription_id AS uuid) "
                    "AND grace_expiry_processed_at IS NULL"
                ),
                {"now": now, "subscription_id": row["subscription_id"]},
            )
        db.commit()
        return len(rows)
    except Exception:
        db.rollback()
        raise
    finally:
        _close_session(db)


def run_batch(
    *,
    worker_id: str | None = None,
    max_items: int | None = None,
    lease_seconds: int | None = None,
) -> dict[str, Any]:
    """Process up to max_items using round-robin priority across all queues."""
    _require_processor_process()
    worker_id = (worker_id or f"billing-processor-{os.getpid()}")[:120]
    configured_batch_size = getattr(settings, "TTL_BILLING_PROCESSOR_BATCH_SIZE", 10)
    safe_max = max(1, min(int(max_items if max_items is not None else configured_batch_size), 100))
    lease = max(30, min(int(lease_seconds or getattr(settings, "TTL_BILLING_PROCESSOR_LEASE_SECONDS", 180)), 900))
    client = PaddleV2Client.from_settings(settings)
    counts = {
        "webhooks": 0, "commands": 0, "checkouts": 0,
        "expired_checkouts": 0, "expired_grace_periods": 0, "exhausted_webhooks": 0,
        "exhausted_commands": 0, "exhausted_checkouts": 0, "idle": 0,
    }
    queue_order = ["webhooks", "commands", "checkouts"]
    attempt_limit = max(1, int(getattr(settings, "TTL_BILLING_PROCESSOR_MAX_ATTEMPTS", 12)))
    try:
        exhausted = _exhaust_expired_processor_leases(attempt_limit)
        counts["exhausted_webhooks"] = exhausted["webhooks"]
        counts["exhausted_checkouts"] = exhausted["checkouts"]
        counts["exhausted_commands"] = exhausted["commands"]
        counts["expired_checkouts"] = process_expired_checkout_intents()
        counts["expired_grace_periods"] = process_expired_past_due_grace_periods()
        for _ in range(safe_max):
            handled = False
            for queue_name in queue_order:
                if queue_name == "webhooks":
                    did_work = process_next_webhook(
                        attempt_limit, worker_id=worker_id, lease_seconds=lease,
                    )
                elif queue_name == "commands":
                    command = _lease_command(worker_id, lease, attempt_limit)
                    did_work = command is not None
                    if command:
                        process_command(client, command, attempt_limit)
                else:
                    checkout = _lease_checkout(worker_id, lease, attempt_limit)
                    did_work = checkout is not None
                    if checkout:
                        process_checkout(
                            client,
                            checkout,
                            attempt_limit,
                        )
                if did_work:
                    counts[queue_name] += 1
                    queue_order = queue_order[1:] + queue_order[:1]
                    handled = True
                    break
            if not handled:
                counts["idle"] += 1
                break
    finally:
        client.close()
    return {
        "worker_id": worker_id,
        "processed": sum(counts[k] for k in (
            "webhooks", "commands", "checkouts", "expired_checkouts", "expired_grace_periods",
            "exhausted_webhooks", "exhausted_commands", "exhausted_checkouts",
        )),
        **counts,
    }


def run_forever(
    *,
    worker_id: str | None = None,
    poll_seconds: float | None = None,
    stop_event=None,
    on_cycle=None,
) -> None:
    _require_processor_process()
    poll = max(1.0, min(float(poll_seconds or getattr(settings, "TTL_BILLING_PROCESSOR_POLL_SECONDS", 5.0)), 60.0))
    while stop_event is None or not stop_event.is_set():
        result = run_batch(worker_id=worker_id)
        if callable(on_cycle):
            on_cycle()
        if result["processed"] == 0:
            if stop_event is None:
                time.sleep(poll)
            else:
                stop_event.wait(poll)
