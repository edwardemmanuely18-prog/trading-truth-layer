from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_capability,
)
from app.core.db import get_db
from app.core.config import settings
from app.models.workspace import Workspace
from app.services.billing_v2.billing_account_service import get_active_billing_account
from app.services.billing_v2.catalogue_service import (
    list_public_catalogue_prices,
    list_purchasable_prices,
)
from app.services.billing_v2.cancellation_service import request_scheduled_cancellation
from app.services.billing_v2.checkout_service import create_checkout_intent, get_checkout_attempt
from app.services.billing_v2.contracts import CancellationRequest, CheckoutIntentRequest
from app.services.billing_v2.errors import BillingV2Error
from app.services.billing_v2.invoice_service import list_invoices
from app.services.billing_v2.live_acceptance import live_acceptance_workspace_allowed
from app.services.billing_v2.readiness import checkout_activation_diagnostics
from app.services.billing_v2.paddle.webhooks import (
    PaddleWebhookError,
    parse_verified_event,
    verify_paddle_signature,
)
from app.services.billing_v2.subscription_service import get_latest_subscription
from app.services.billing_v2.transaction_service import list_transactions


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/billing/v2", tags=["billing-v2"])


def _require_authorized_workspace_path(workspace_id: int, access: V2WorkspaceAuthorization) -> None:
    # The shared dependency resolves authorization from this same route path;
    # this additional assertion guards future route refactors from path/context drift.
    if int(access.workspace_id) != int(workspace_id):
        raise HTTPException(status_code=404, detail={"code": "workspace_not_found"})


def _ensure_v2_enabled() -> None:
    if not bool(getattr(settings, "TTL_BILLING_V2_ENABLED", False)):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "billing_v2_disabled",
                "message": "Billing V2 is installed but not enabled for this deployment.",
            },
        )


def _checkout_activation_diagnostics(
    rows: list[dict],
    *,
    public_pricing_operational_attested: bool | None = None,
) -> dict:
    if public_pricing_operational_attested is None:
        public_pricing_operational_attested = bool(
            getattr(settings, "TTL_BILLING_PUBLIC_PRICING_OPERATIONAL", False)
        )
    diagnostics = checkout_activation_diagnostics(
        rows,
        billing_v2_enabled=bool(getattr(settings, "TTL_BILLING_V2_ENABLED", False)),
        entitlements_v2_enabled=bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)),
        usage_metering_v2_enabled=bool(getattr(settings, "TTL_USAGE_METERING_V2_ENABLED", False)),
        billing_processor_enabled=bool(getattr(settings, "TTL_BILLING_PROCESSOR_ENABLED", False)),
        public_pricing_operational_attested=public_pricing_operational_attested,
        paddle_api_key=getattr(settings, "PADDLE_V2_API_KEY", None),
        paddle_webhook_secret=getattr(settings, "PADDLE_V2_WEBHOOK_SECRET", None),
        legacy_paddle_api_key=getattr(settings, "PADDLE_API_KEY", None),
        legacy_paddle_webhook_secret=getattr(settings, "PADDLE_WEBHOOK_SECRET", None),
        paddle_environment=getattr(settings, "TTL_PADDLE_V2_ENVIRONMENT", "sandbox"),
        paddle_api_base_url=getattr(
            settings, "PADDLE_V2_API_BASE_URL", "https://sandbox-api.paddle.com"
        ),
    )
    if bool(getattr(settings, "TTL_BILLING_FREE_PLAN_EMBEDDED_PROCESSOR_ENABLED", False)):
        from app.services.billing_v2.processor.embedded_runtime import (
            is_embedded_processor_ready,
        )
        if not is_embedded_processor_ready():
            diagnostics["ready"] = False
            blockers = list(diagnostics.get("blocking_reasons") or [])
            if "embedded_billing_processor_not_ready" not in blockers:
                blockers.append("embedded_billing_processor_not_ready")
            diagnostics["blocking_reasons"] = blockers
    return diagnostics


def _checkout_activation_ready(
    rows: list[dict],
    *,
    public_pricing_operational_attested: bool | None = None,
) -> bool:
    diagnostics = _checkout_activation_diagnostics(
        rows,
        public_pricing_operational_attested=public_pricing_operational_attested,
    )
    return bool(diagnostics["ready"])


def _workspace_checkout_readiness(rows: list[dict], workspace_id: int) -> tuple[bool, str]:
    """Return workspace checkout readiness without changing public catalogue readiness."""
    product_diagnostics = _checkout_activation_diagnostics(rows)
    if product_diagnostics["ready"]:
        return True, "product_wide"

    acceptance_allowed = live_acceptance_workspace_allowed(
        workspace_id,
        enabled=bool(getattr(settings, "TTL_BILLING_LIVE_ACCEPTANCE_MODE_ENABLED", False)),
        paddle_environment=str(getattr(settings, "TTL_PADDLE_V2_ENVIRONMENT", "sandbox")),
        configured_workspace_id=getattr(settings, "TTL_BILLING_LIVE_ACCEPTANCE_WORKSPACE_ID", ""),
    )
    if acceptance_allowed:
        restricted_diagnostics = _checkout_activation_diagnostics(
            rows, public_pricing_operational_attested=True
        )
        if restricted_diagnostics["ready"]:
            return True, "restricted_live_acceptance"
        logger.warning(
            "Billing V2 workspace checkout readiness blocked: workspace_id=%s reasons=%s",
            workspace_id,
            ",".join(restricted_diagnostics["blocking_reasons"]),
        )
    else:
        logger.warning(
            "Billing V2 workspace checkout gate blocked: workspace_id=%s reason=%s",
            workspace_id,
            "live_acceptance_not_allowed",
        )
    return False, "activation_pending"


def _ensure_workspace_checkout_activation_ready(rows: list[dict], workspace_id: int) -> None:
    enabled, _mode = _workspace_checkout_readiness(rows, workspace_id)
    if not enabled:
        raise HTTPException(
            status_code=503,
            detail={
                "code": "billing_checkout_not_operational",
                "message": "Checkout is unavailable for this workspace until the approved commercial catalogue, entitlement and usage controls, Paddle processor configuration and applicable release gate are ready.",
            },
        )


def _raise_billing_error(exc: BillingV2Error) -> None:
    raise HTTPException(
        status_code=exc.http_status,
        detail={"code": exc.code, "message": exc.message},
    ) from exc


@router.get("/catalogue/public")
def get_public_billing_catalogue(db: Session = Depends(get_db)):
    """Expose published plan display terms without enabling billing operations.

    Sandbox is a separately published zero-price evaluation offer and never a
    Paddle checkout offer. Paid prices appear only when linked to verified
    published Paddle products/prices. Checkout remains separately gated by the
    paid catalogue and all runtime activation controls.
    """
    rows = list_public_catalogue_prices(db)
    paid_rows = list_purchasable_prices(db)
    public_fields = (
        "plan_key",
        "plan_label",
        "billing_interval",
        "currency",
        "amount_minor",
    )
    public_rows = [
        {field: row[field] for field in public_fields if field in row}
        for row in rows
    ]
    public_readiness = _checkout_activation_diagnostics(paid_rows)
    checkout_enabled = bool(public_readiness["ready"])
    if not checkout_enabled:
        logger.warning(
            "Billing V2 public checkout readiness blocked: reasons=%s",
            ",".join(public_readiness["blocking_reasons"]),
        )
    required_prices = {
        (plan_key, interval)
        for plan_key in ("professional", "firm", "institutional")
        for interval in ("month", "year")
    }
    available_prices = {
        (str(row.get("plan_key", "")).lower(), str(row.get("billing_interval", "")).lower())
        for row in paid_rows
    }
    catalogue_complete = required_prices.issubset(available_prices)
    commercial_status = (
        "operational" if checkout_enabled
        else "activation_pending" if catalogue_complete
        else "publication_pending"
    )
    return {
        "currency_baseline": "USD",
        "plans": public_rows,
        "checkout_enabled": checkout_enabled,
        "commercial_status": commercial_status,
        "processor_environment": (
            str(getattr(settings, "TTL_PADDLE_V2_ENVIRONMENT", "sandbox"))
            if checkout_enabled else None
        ),
    }


@router.get("/workspaces/{workspace_id}/catalogue")
def get_billing_catalogue(
    workspace_id: int,
    access: V2WorkspaceAuthorization = Depends(require_v2_capability("billing.read")),
    db: Session = Depends(get_db),
):
    _ensure_v2_enabled()
    _require_authorized_workspace_path(workspace_id, access)
    try:
        get_active_billing_account(db, workspace_id)
        plans = list_purchasable_prices(db)
    except BillingV2Error as exc:
        _raise_billing_error(exc)
    checkout_enabled, checkout_mode = _workspace_checkout_readiness(plans, workspace_id)
    commercial_status = (
        "operational" if checkout_mode == "product_wide"
        else "restricted_live_acceptance" if checkout_mode == "restricted_live_acceptance"
        else "activation_pending"
    )
    return {
        "workspace_id": workspace_id,
        "currency_baseline": "USD",
        "plans": plans,
        "checkout_enabled": checkout_enabled,
        "checkout_mode": checkout_mode,
        "commercial_status": commercial_status,
        "processor_environment": (
            str(getattr(settings, "TTL_PADDLE_V2_ENVIRONMENT", "sandbox"))
            if checkout_enabled else None
        ),
    }


def _workspace_billing_plan_projection(
    workspace: Workspace | None,
    subscription: dict | None,
) -> tuple[str | None, str | None]:
    """Project the effective Billing V2 plan without promoting legacy workspace fields.

    A paid subscription is authoritative when present. For customer workspaces
    with no eligible subscription, the entitlement materializer applies the
    published, zero-price Sandbox contract regardless of the old workspace
    plan_code (which may still contain the pre-V2 "starter" default).
    Internal workspaces keep their own baseline and are never relabelled Sandbox.
    """
    plan_labels = {
        "sandbox": "Sandbox",
        "professional": "Professional",
        "firm": "Firm",
        "institutional": "Institutional",
    }

    if subscription:
        plan_key = str(subscription.get("plan_key") or "").strip().lower() or None
        plan_label = str(
            subscription.get("plan_label")
            or plan_labels.get(plan_key)
            or (plan_key.replace("_", " ").title() if plan_key else "Plan unavailable")
        )
        return plan_key, plan_label

    if workspace is None:
        return None, None

    if not bool(getattr(workspace, "is_internal_workspace", False)):
        return "sandbox", "Sandbox"

    internal_plan_key = str(getattr(workspace, "plan_code", "") or "").strip().lower() or None
    internal_plan_label = (
        plan_labels.get(internal_plan_key)
        or (internal_plan_key.replace("_", " ").title() if internal_plan_key else None)
    )
    return internal_plan_key, internal_plan_label


@router.get("/workspaces/{workspace_id}/summary")
def get_billing_summary(
    workspace_id: int,
    access: V2WorkspaceAuthorization = Depends(require_v2_capability("billing.read")),
    db: Session = Depends(get_db),
):
    _ensure_v2_enabled()
    _require_authorized_workspace_path(workspace_id, access)
    try:
        account = get_active_billing_account(db, workspace_id)
    except BillingV2Error as exc:
        _raise_billing_error(exc)
    subscription = get_latest_subscription(db, account["billing_account_id"])
    workspace = db.query(Workspace).filter(Workspace.id == workspace_id).first()
    plan_key, plan_label = _workspace_billing_plan_projection(workspace, subscription)
    return {
        "workspace_id": workspace_id,
        "workspace_plan_key": plan_key,
        "workspace_plan_label": plan_label,
        "billing_account_type": account["account_type"],
        "billing_account_status": account["account_status"],
        "subscription": subscription,
        "commercial_authority": "billing_v2",
        "provider": "paddle",
    }


@router.get("/workspaces/{workspace_id}/transactions")
def get_billing_transactions(
    workspace_id: int,
    limit: int = Query(default=50, ge=1, le=100),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability("billing.read")),
    db: Session = Depends(get_db),
):
    _ensure_v2_enabled()
    _require_authorized_workspace_path(workspace_id, access)
    try:
        account = get_active_billing_account(db, workspace_id)
    except BillingV2Error as exc:
        _raise_billing_error(exc)
    return {
        "workspace_id": workspace_id,
        "transactions": list_transactions(db, account["billing_account_id"], limit),
    }


@router.get("/workspaces/{workspace_id}/invoices")
def get_billing_invoices(
    workspace_id: int,
    limit: int = Query(default=50, ge=1, le=100),
    access: V2WorkspaceAuthorization = Depends(require_v2_capability("billing.read")),
    db: Session = Depends(get_db),
):
    _ensure_v2_enabled()
    _require_authorized_workspace_path(workspace_id, access)
    try:
        account = get_active_billing_account(db, workspace_id)
    except BillingV2Error as exc:
        _raise_billing_error(exc)
    return {"workspace_id": workspace_id, "invoices": list_invoices(db, account["billing_account_id"], limit)}


@router.post("/workspaces/{workspace_id}/checkout", status_code=status.HTTP_202_ACCEPTED)
def create_checkout_request(
    workspace_id: int,
    payload: CheckoutIntentRequest,
    access: V2WorkspaceAuthorization = Depends(require_v2_capability("billing.checkout.create")),
    db: Session = Depends(get_db),
):
    _ensure_v2_enabled()
    _require_authorized_workspace_path(workspace_id, access)
    _ensure_workspace_checkout_activation_ready(list_purchasable_prices(db), workspace_id)
    try:
        attempt = create_checkout_intent(
            db,
            workspace_id=workspace_id,
            requested_by_user_id=access.user_id,
            plan_key=payload.plan_key,
            billing_interval=payload.billing_interval,
            idempotency_key=payload.idempotency_key,
            customer_email=getattr(access.user, "email", None),
            customer_name=getattr(access.user, "name", None),
        )
    except BillingV2Error as exc:
        _raise_billing_error(exc)
    return {
        "workspace_id": workspace_id,
        "checkout_attempt_id": attempt["checkout_attempt_id"],
        "checkout_status": attempt["checkout_status"],
        "plan_key": attempt.get("plan_key", payload.plan_key),
        "billing_interval": attempt.get("billing_interval", payload.billing_interval),
        "currency": attempt.get("currency"),
        "amount_minor": attempt.get("amount_minor"),
        "provider_checkout_url": attempt.get("checkout_url"),
        "provider_execution": "pending_processor",
        "message": "The checkout request has been recorded. Paddle checkout will be generated by the dedicated billing processor.",
    }


@router.get("/workspaces/{workspace_id}/checkout/{checkout_attempt_id}")
def get_checkout_request_status(
    workspace_id: int,
    checkout_attempt_id: str,
    access: V2WorkspaceAuthorization = Depends(require_v2_capability("billing.read")),
    db: Session = Depends(get_db),
):
    _ensure_v2_enabled()
    _require_authorized_workspace_path(workspace_id, access)
    row = get_checkout_attempt(db, workspace_id, checkout_attempt_id)
    if not row:
        raise HTTPException(status_code=404, detail={"code": "checkout_attempt_not_found"})
    return {"workspace_id": workspace_id, **row}


@router.post(
    "/workspaces/{workspace_id}/subscriptions/{subscription_id}/cancel",
    status_code=status.HTTP_202_ACCEPTED,
)
def request_subscription_cancellation(
    workspace_id: int,
    subscription_id: str,
    payload: CancellationRequest,
    access: V2WorkspaceAuthorization = Depends(require_v2_capability("billing.subscription.cancel")),
    db: Session = Depends(get_db),
):
    _ensure_v2_enabled()
    _require_authorized_workspace_path(workspace_id, access)
    try:
        command = request_scheduled_cancellation(
            db,
            workspace_id=workspace_id,
            requested_by_user_id=access.user_id,
            subscription_id=subscription_id,
            idempotency_key=payload.idempotency_key,
        )
    except BillingV2Error as exc:
        _raise_billing_error(exc)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail={"code": "cancellation_not_available", "message": str(exc)}) from exc
    return {
        "workspace_id": workspace_id,
        "command_id": command["command_id"],
        "command_status": command["command_status"],
        "requested_action": "cancel_subscription",
        "effective_from": "next_billing_period",
        "provider_execution": "pending_processor",
    }


async def _receive_paddle_webhook_to_v2_inbox(
    request: Request,
    db: Session,
    *,
    signing_secret: str | None,
) -> dict[str, Any]:
    """Verify one destination-specific signature and persist to the V2 inbox."""
    _ensure_v2_enabled()
    body_limit = max(1024, min(int(getattr(settings, "TTL_PADDLE_WEBHOOK_BODY_MAX_BYTES", 262144)), 1048576))
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > body_limit:
            raise HTTPException(status_code=413, detail={"code": "webhook_body_too_large"})
        chunks.append(chunk)
    raw_body = b"".join(chunks)
    try:
        signature_timestamp = verify_paddle_signature(
            raw_body=raw_body,
            signature_header=request.headers.get("paddle-signature"),
            secret=signing_secret,
            tolerance_seconds=int(getattr(settings, "TTL_PADDLE_WEBHOOK_TOLERANCE_SECONDS", 5)),
        )
        event = parse_verified_event(raw_body=raw_body, signature_timestamp=signature_timestamp)
    except PaddleWebhookError as exc:
        raise HTTPException(status_code=exc.http_status, detail={"code": exc.code}) from exc

    try:
        # Both destinations use the same V2 inbox ownership and deduplication
        # policy. The database authorizes INSERT only after raw signature
        # verification in this request process.
        db.execute(
            text("SELECT set_config('ttl.paddle_webhook_verified', 'true', true)")
        )
        inserted = db.execute(
            text(
                """
                INSERT INTO public.ttl_paddle_webhook_events_v2 (
                  paddle_event_id, event_type, occurred_at, signature_verified,
                  payload_sha256, payload_json, processing_status
                ) VALUES (
                  :event_id, :event_type, :occurred_at, true,
                  :payload_sha256, CAST(:payload_json AS jsonb), 'received'
                )
                ON CONFLICT (paddle_event_id) DO NOTHING
                """
            ),
            {
                "event_id": event.event_id,
                "event_type": event.event_type,
                "occurred_at": event.occurred_at,
                "payload_sha256": event.payload_sha256,
                "payload_json": raw_body.decode("utf-8"),
            },
        )
        inserted = inserted.rowcount == 1
        if not inserted:
            same_event = db.execute(
                text(
                    "SELECT public.ttl_billing_v2_webhook_duplicate_matches("
                    ":event_id, :payload_sha256, :event_type)"
                ),
                {
                    "event_id": event.event_id,
                    "payload_sha256": event.payload_sha256,
                    "event_type": event.event_type,
                },
            ).scalar_one()
            if not bool(same_event):
                db.rollback()
                raise HTTPException(
                    status_code=409,
                    detail={"code": "webhook_event_id_payload_conflict"},
                )
        db.commit()
    except HTTPException:
        db.rollback()
        raise
    except Exception as exc:
        db.rollback()
        # Do not return 200 on a failed durable insert; Paddle should retry.
        raise HTTPException(status_code=503, detail={"code": "webhook_inbox_unavailable"}) from exc

    return {"accepted": True, "duplicate": not inserted, "event_id": event.event_id}


@router.post("/webhooks/paddle", status_code=status.HTTP_200_OK)
async def receive_paddle_webhook(request: Request, db: Session = Depends(get_db)):
    """V2 destination: use its dedicated Paddle notification secret."""
    return await _receive_paddle_webhook_to_v2_inbox(
        request,
        db,
        signing_secret=getattr(settings, "PADDLE_V2_WEBHOOK_SECRET", None),
    )


# Transitional URL alias only. It accepts the same V2 signature as the canonical
# V2 destination; obsolete V1/legacy destinations with different secrets must be
# retired in Paddle rather than broadening this endpoint's accepted secrets.
paddle_webhook_compat_router = APIRouter(prefix="/billing", tags=["billing-v2"])


@paddle_webhook_compat_router.post("/webhook/paddle", status_code=status.HTTP_200_OK)
async def receive_legacy_path_paddle_webhook(
    request: Request,
    db: Session = Depends(get_db),
):
    return await _receive_paddle_webhook_to_v2_inbox(
        request,
        db,
        signing_secret=getattr(settings, "PADDLE_V2_WEBHOOK_SECRET", None),
    )
