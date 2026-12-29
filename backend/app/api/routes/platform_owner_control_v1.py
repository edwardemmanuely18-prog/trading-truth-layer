"""Read-only, platform-owner-wide directory and commercial overview APIs."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.platform_owner_deps import require_ttl_platform_owner
from app.core.db import get_db
from app.core.rls_context import set_rls_context, set_rls_platform_audit_context, set_rls_platform_owner_audit_read_context
from app.models.user import User
from app.services.audit_service import log_audit_event_without_returning

router = APIRouter(prefix="/platform/owner/v1", tags=["Platform Owner Control Centre"])


def _private(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store, private"
    response.headers["Pragma"] = "no-cache"
    response.headers["Vary"] = "Cookie"


def _rows(db: Session, statement: str, params: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    return [dict(row) for row in db.execute(text(statement), params or {}).mappings().all()]


def _audit_read(
    db: Session,
    owner: User,
    resource: str,
    *,
    entity_id: str = "directory",
    metadata: dict[str, Any] | None = None,
) -> None:
    """Append a platform-provenance audit event for a successful owner-console read."""
    set_rls_platform_audit_context(db)
    try:
        log_audit_event_without_returning(
            db,
            event_type="PLATFORM_OWNER_DIRECTORY_READ",
            entity_type="platform_owner_resource",
            entity_id=entity_id,
            actor_id=str(owner.id),
            workspace_id=None,
            provenance_scope="PLATFORM",
            metadata={"resource": resource, **(metadata or {})},
            commit=True,
        )
    except Exception:
        db.rollback()
        raise
    finally:
        # Keep the read grant separate from the short-lived audit insert grant.
        set_rls_platform_audit_context(db, enabled=False)


@router.get("/access")
def platform_owner_access(
    response: Response,
    owner: User = Depends(require_ttl_platform_owner),
    db: Session = Depends(get_db),
):
    """Minimal no-store access handshake for the private frontend shell."""
    _private(response)
    _audit_read(db, owner, "access_handshake", entity_id="owner-console")
    return {
        "authorized": True,
        "owner_user_id": int(owner.id),
        "owner_workspace_id": 1,
        "authority": "workspace_founder_bootstrap_v2",
        "authentication": "browser_session_mfa",
        "access_mode": "read_only",
    }


@router.get("/overview")
def platform_owner_overview(
    response: Response,
    owner: User = Depends(require_ttl_platform_owner),
    db: Session = Depends(get_db),
):
    _private(response)
    summary = _rows(
        db,
        """
        WITH latest_subscription AS (
            SELECT DISTINCT ON (s.billing_account_id)
                s.subscription_id,
                s.billing_account_id,
                s.subscription_status,
                s.current_period_start,
                s.current_period_end,
                s.cancel_at_period_end,
                s.past_due_since,
                s.grace_period_ends_at,
                s.created_at,
                pv.plan_key,
                pv.plan_label,
                pr.billing_interval
            FROM public.ttl_subscriptions_v2 s
            JOIN public.ttl_plan_versions_v2 pv
              ON pv.plan_version_id = s.plan_version_id
            LEFT JOIN public.ttl_price_versions_v2 pr
              ON pr.price_version_id = s.price_version_id
            ORDER BY s.billing_account_id, s.created_at DESC, s.subscription_id DESC
        )
        SELECT
            (SELECT count(*)::int FROM public.users) AS users_total,
            (SELECT count(*)::int FROM public.users WHERE email_verified IS TRUE) AS users_verified,
            (SELECT count(*)::int FROM public.users WHERE email_verified IS NOT TRUE) AS users_unverified,
            (SELECT count(*)::int FROM public.workspaces) AS workspaces_total,
            (SELECT count(*)::int FROM public.workspaces WHERE is_internal_workspace = 1) AS internal_workspaces,
            (SELECT count(*)::int FROM public.workspace_memberships) AS memberships_total,
            (SELECT count(*)::int FROM public.workspace_memberships WHERE membership_status = 'active') AS memberships_active,
            (SELECT count(*)::int FROM public.workspace_memberships WHERE membership_status = 'suspended') AS memberships_suspended,
            (SELECT count(*)::int FROM public.ttl_billing_account_workspaces_v2 m
              WHERE m.mapping_status = 'active' AND m.effective_from <= now()
                AND (m.effective_until IS NULL OR m.effective_until > now())) AS active_billing_mappings,
            (SELECT count(*)::int FROM latest_subscription) AS subscriptions_total,
            (SELECT count(*)::int FROM latest_subscription
              WHERE subscription_status IN ('active', 'trialing')) AS subscriptions_active,
            (SELECT count(*)::int FROM latest_subscription
              WHERE subscription_status = 'past_due') AS subscriptions_past_due,
            (SELECT count(*)::int FROM latest_subscription
              WHERE current_period_end >= now()
                AND current_period_end < now() + interval '30 days'
                AND subscription_status IN ('active', 'trialing')
                AND cancel_at_period_end IS NOT TRUE) AS renewals_next_30_days
        """,
    )
    plan_mix = _rows(
        db,
        """
        WITH latest_subscription AS (
            SELECT DISTINCT ON (s.billing_account_id)
                s.billing_account_id, s.subscription_status, pv.plan_key, pv.plan_label
            FROM public.ttl_subscriptions_v2 s
            JOIN public.ttl_plan_versions_v2 pv ON pv.plan_version_id = s.plan_version_id
            ORDER BY s.billing_account_id, s.created_at DESC, s.subscription_id DESC
        )
        SELECT plan_key, plan_label, subscription_status, count(*)::int AS subscription_count
        FROM latest_subscription
        GROUP BY plan_key, plan_label, subscription_status
        ORDER BY plan_key, subscription_status
        """,
    )
    recent_users = _rows(
        db,
        """
        SELECT id, name, email, COALESCE(email_verified, false) AS email_verified,
               to_char(created_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') AS created_at_utc
        FROM public.users
        ORDER BY created_at DESC NULLS LAST, id DESC
        LIMIT 8
        """,
    )
    generated = _rows(
        db,
        "SELECT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD\"T\"HH24:MI:SS.MS\"Z\"') AS value",
    )
    _audit_read(db, owner, "overview", metadata={"view": "platform_overview"})
    return {
        "generated_at_utc": generated[0]["value"],
        "metrics": summary[0] if summary else {},
        "subscription_mix": plan_mix,
        "recent_users": recent_users,
        "read_only": True,
    }


@router.get("/users")
def list_platform_users(
    response: Response,
    q: str | None = Query(default=None, max_length=120),
    email_verified: bool | None = Query(default=None),
    membership_status: str | None = Query(default=None, pattern="^(active|suspended|revoked)$"),
    plan_key: str | None = Query(default=None, pattern="^(internal|starter|sandbox|professional|firm|institutional)$"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1000000),
    owner: User = Depends(require_ttl_platform_owner),
    db: Session = Depends(get_db),
):
    _private(response)
    where = ["1=1"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if email_verified is not None:
        where.append("u.email_verified = :email_verified")
        params["email_verified"] = email_verified
    if q and q.strip():
        where.append(
            """(
                lower(u.name) LIKE :search OR lower(u.email) LIKE :search
                OR EXISTS (
                    SELECT 1
                    FROM public.workspace_memberships sx
                    JOIN public.workspaces sw ON sw.id = sx.workspace_id
                    WHERE sx.user_id = u.id AND lower(sw.name) LIKE :search
                )
            )"""
        )
        params["search"] = "%" + q.strip().lower() + "%"
    if membership_status:
        where.append(
            """EXISTS (
                SELECT 1 FROM public.workspace_memberships sm
                WHERE sm.user_id = u.id AND sm.membership_status = :membership_status
            )"""
        )
        params["membership_status"] = membership_status
    if plan_key:
        where.append(
            """EXISTS (
                SELECT 1
                FROM public.workspace_memberships pm
                JOIN public.workspaces pw ON pw.id = pm.workspace_id
                LEFT JOIN LATERAL (
                    SELECT pv.plan_key
                    FROM public.ttl_billing_account_workspaces_v2 m
                    JOIN public.ttl_billing_accounts_v2 ba
                      ON ba.billing_account_id = m.billing_account_id
                    LEFT JOIN LATERAL (
                        SELECT s0.plan_version_id
                        FROM public.ttl_subscriptions_v2 s0
                        WHERE s0.billing_account_id = ba.billing_account_id
                        ORDER BY s0.created_at DESC, s0.subscription_id DESC
                        LIMIT 1
                    ) latest ON true
                    LEFT JOIN public.ttl_plan_versions_v2 pv
                      ON pv.plan_version_id = latest.plan_version_id
                    WHERE m.workspace_id = pw.id AND m.mapping_status = 'active'
                      AND m.effective_from <= now()
                      AND (m.effective_until IS NULL OR m.effective_until > now())
                      AND ba.account_status = 'active'
                    ORDER BY m.effective_from DESC
                    LIMIT 1
                ) commercial ON true
                WHERE pm.user_id = u.id
                  AND COALESCE(commercial.plan_key, pw.plan_code) = :plan_key
            )"""
        )
        params["plan_key"] = plan_key

    predicate = " AND ".join(where)
    count = _rows(
        db,
        "SELECT count(*)::int AS total FROM public.users u WHERE " + predicate,
        params,
    )[0]["total"]

    rows = _rows(
        db,
        """
        SELECT
            u.id AS user_id,
            u.name,
            u.email,
            COALESCE(u.email_verified, false) AS email_verified,
            to_char(u.created_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') AS created_at_utc,
            count(wm.id)::int AS workspace_count,
            count(wm.id) FILTER (WHERE wm.membership_status = 'active')::int AS active_membership_count,
            COALESCE(
                jsonb_agg(
                    jsonb_build_object(
                        'membership_id', wm.id,
                        'workspace_id', w.id,
                        'workspace_name', w.name,
                        'is_internal', (w.is_internal_workspace = 1),
                        'membership_status', wm.membership_status,
                        'joined_at_utc', CASE WHEN wm.created_at IS NULL THEN NULL
                            ELSE to_char(wm.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END,
                        'access_profile', ap.name,
                        'plan_key', COALESCE(commercial.plan_key, w.plan_code),
                        'plan_label', COALESCE(commercial.plan_label,
                            CASE w.plan_code
                                WHEN 'internal' THEN 'Internal'
                                WHEN 'starter' THEN 'Starter'
                                WHEN 'sandbox' THEN 'Sandbox'
                                WHEN 'professional' THEN 'Professional'
                                WHEN 'firm' THEN 'Firm'
                                WHEN 'institutional' THEN 'Institutional'
                                ELSE initcap(replace(w.plan_code, '_', ' '))
                            END),
                        'plan_source', CASE WHEN commercial.subscription_id IS NOT NULL
                            THEN 'subscription' ELSE 'workspace_baseline' END,
                        'subscription_status', commercial.subscription_status,
                        'billing_account_status', commercial.billing_account_status,
                        'billing_interval', commercial.billing_interval,
                        'currency', commercial.currency,
                        'amount_minor', commercial.amount_minor,
                        'current_period_start_utc', commercial.current_period_start_utc,
                        'current_period_end_utc', commercial.current_period_end_utc,
                        'cancel_at_period_end', commercial.cancel_at_period_end,
                        'past_due_since_utc', commercial.past_due_since_utc,
                        'grace_period_ends_at_utc', commercial.grace_period_ends_at_utc
                    ) ORDER BY w.name, w.id
                ) FILTER (WHERE wm.id IS NOT NULL),
                '[]'::jsonb
            ) AS workspaces
        FROM public.users u
        LEFT JOIN public.workspace_memberships wm ON wm.user_id = u.id
        LEFT JOIN public.workspaces w ON w.id = wm.workspace_id
        LEFT JOIN LATERAL (
            SELECT a.profile_version_id
            FROM public.workspace_member_access_assignments a
            WHERE a.membership_id = wm.id AND a.status = 'active'
              AND (a.starts_at IS NULL OR a.starts_at <= now())
              AND (a.expires_at IS NULL OR a.expires_at > now())
            ORDER BY a.assignment_version DESC, a.id DESC
            LIMIT 1
        ) assignment ON true
        LEFT JOIN public.workspace_access_profile_versions pv
          ON pv.id = assignment.profile_version_id
        LEFT JOIN public.workspace_access_profiles ap
          ON ap.id = pv.profile_id
        LEFT JOIN LATERAL (
            SELECT
                ba.account_status AS billing_account_status,
                s.subscription_id,
                s.subscription_status,
                pv2.plan_key,
                pv2.plan_label,
                pr.billing_interval,
                pr.currency,
                pr.amount_minor,
                CASE WHEN s.current_period_start IS NULL THEN NULL
                    ELSE to_char(s.current_period_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS current_period_start_utc,
                CASE WHEN s.current_period_end IS NULL THEN NULL
                    ELSE to_char(s.current_period_end AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS current_period_end_utc,
                s.cancel_at_period_end,
                CASE WHEN s.past_due_since IS NULL THEN NULL
                    ELSE to_char(s.past_due_since AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS past_due_since_utc,
                CASE WHEN s.grace_period_ends_at IS NULL THEN NULL
                    ELSE to_char(s.grace_period_ends_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS grace_period_ends_at_utc
            FROM public.ttl_billing_account_workspaces_v2 m
            JOIN public.ttl_billing_accounts_v2 ba
              ON ba.billing_account_id = m.billing_account_id
            LEFT JOIN LATERAL (
                SELECT s0.*
                FROM public.ttl_subscriptions_v2 s0
                WHERE s0.billing_account_id = ba.billing_account_id
                ORDER BY s0.created_at DESC, s0.subscription_id DESC
                LIMIT 1
            ) s ON true
            LEFT JOIN public.ttl_plan_versions_v2 pv2
              ON pv2.plan_version_id = s.plan_version_id
            LEFT JOIN public.ttl_price_versions_v2 pr
              ON pr.price_version_id = s.price_version_id
            WHERE m.workspace_id = w.id AND m.mapping_status = 'active'
              AND m.effective_from <= now()
              AND (m.effective_until IS NULL OR m.effective_until > now())
              AND ba.account_status = 'active'
            ORDER BY m.effective_from DESC
            LIMIT 1
        ) commercial ON true
        WHERE """ + predicate + """
        GROUP BY u.id
        ORDER BY u.created_at DESC NULLS LAST, u.id DESC
        LIMIT :limit OFFSET :offset
        """,
        params,
    )
    _audit_read(
        db, owner, "users",
        metadata={
            "view": "users_directory",
            "limit": limit,
            "offset": offset,
            "total": count,
            "returned": len(rows),
            "filter_fields": [
                key for key, active in (
                    ("email_verified", email_verified is not None),
                    ("membership_status", membership_status is not None),
                    ("plan_key", plan_key is not None),
                    ("search", bool(q and q.strip())),
                ) if active
            ],
        },
    )
    return {
        "users": rows,
        "pagination": {"total": count, "limit": limit, "offset": offset, "next_offset": offset + limit if offset + limit < count else None},
        "read_only": True,
    }


@router.get("/users/{user_id}")
def get_platform_user(
    user_id: int,
    response: Response,
    owner: User = Depends(require_ttl_platform_owner),
    db: Session = Depends(get_db),
):
    _private(response)
    identity = _rows(
        db,
        """
        SELECT id AS user_id, name, email, COALESCE(email_verified, false) AS email_verified,
               to_char(created_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') AS created_at_utc
        FROM public.users WHERE id = :user_id
        """,
        {"user_id": user_id},
    )
    if not identity:
        raise HTTPException(status_code=404, detail={"code": "platform_user_not_found"})
    if not identity:
        raise HTTPException(status_code=404, detail="User not found")
    memberships = _rows(
        db,
        """
        SELECT
            wm.id AS membership_id,
            wm.workspace_id,
            w.name AS workspace_name,
            (w.is_internal_workspace = 1) AS is_internal,
            wm.membership_status,
            wm.organizational_designation,
            wm.department,
            CASE WHEN wm.created_at IS NULL THEN NULL
                ELSE to_char(wm.created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS joined_at_utc,
            ap.name AS access_profile,
            COALESCE(commercial.plan_key, w.plan_code) AS plan_key,
            COALESCE(commercial.plan_label,
                CASE w.plan_code
                    WHEN 'internal' THEN 'Internal'
                    WHEN 'sandbox' THEN 'Sandbox'
                    WHEN 'professional' THEN 'Professional'
                    WHEN 'firm' THEN 'Firm'
                    WHEN 'institutional' THEN 'Institutional'
                    ELSE initcap(replace(w.plan_code, '_', ' '))
                END) AS plan_label,
            CASE WHEN commercial.subscription_id IS NOT NULL
                THEN 'subscription' ELSE 'workspace_baseline' END AS plan_source,
            commercial.subscription_status,
            commercial.billing_account_status,
            commercial.billing_interval,
            commercial.currency,
            commercial.amount_minor,
            commercial.current_period_start_utc,
            commercial.current_period_end_utc,
            commercial.cancel_at_period_end,
            commercial.past_due_since_utc,
            commercial.grace_period_ends_at_utc
        FROM public.workspace_memberships wm
        JOIN public.workspaces w ON w.id = wm.workspace_id
        LEFT JOIN LATERAL (
            SELECT a.profile_version_id
            FROM public.workspace_member_access_assignments a
            WHERE a.membership_id = wm.id AND a.status = 'active'
              AND (a.starts_at IS NULL OR a.starts_at <= now())
              AND (a.expires_at IS NULL OR a.expires_at > now())
            ORDER BY a.assignment_version DESC, a.id DESC
            LIMIT 1
        ) assignment ON true
        LEFT JOIN public.workspace_access_profile_versions pv ON pv.id = assignment.profile_version_id
        LEFT JOIN public.workspace_access_profiles ap ON ap.id = pv.profile_id
        LEFT JOIN LATERAL (
            SELECT
                ba.account_status AS billing_account_status,
                s.subscription_id,
                s.subscription_status,
                pv2.plan_key,
                pv2.plan_label,
                pr.billing_interval,
                pr.currency,
                pr.amount_minor,
                CASE WHEN s.current_period_start IS NULL THEN NULL
                    ELSE to_char(s.current_period_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS current_period_start_utc,
                CASE WHEN s.current_period_end IS NULL THEN NULL
                    ELSE to_char(s.current_period_end AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS current_period_end_utc,
                s.cancel_at_period_end,
                CASE WHEN s.past_due_since IS NULL THEN NULL
                    ELSE to_char(s.past_due_since AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS past_due_since_utc,
                CASE WHEN s.grace_period_ends_at IS NULL THEN NULL
                    ELSE to_char(s.grace_period_ends_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS grace_period_ends_at_utc
            FROM public.ttl_billing_account_workspaces_v2 m
            JOIN public.ttl_billing_accounts_v2 ba ON ba.billing_account_id = m.billing_account_id
            LEFT JOIN LATERAL (
                SELECT s0.* FROM public.ttl_subscriptions_v2 s0
                WHERE s0.billing_account_id = ba.billing_account_id
                ORDER BY s0.created_at DESC, s0.subscription_id DESC LIMIT 1
            ) s ON true
            LEFT JOIN public.ttl_plan_versions_v2 pv2 ON pv2.plan_version_id = s.plan_version_id
            LEFT JOIN public.ttl_price_versions_v2 pr ON pr.price_version_id = s.price_version_id
            WHERE m.workspace_id = w.id AND m.mapping_status = 'active'
              AND m.effective_from <= now()
              AND (m.effective_until IS NULL OR m.effective_until > now())
              AND ba.account_status = 'active'
            ORDER BY m.effective_from DESC LIMIT 1
        ) commercial ON true
        WHERE wm.user_id = :user_id
        ORDER BY w.name, wm.id
        """,
        {"user_id": user_id},
    )
    _audit_read(
        db, owner, "user_detail", entity_id="directory",
        metadata={"view": "user_profile", "workspace_count": len(memberships)},
    )
    return {"user": identity[0], "memberships": memberships, "read_only": True}


@router.get("/workspaces")
def list_platform_workspaces(
    response: Response,
    q: str | None = Query(default=None, max_length=120),
    plan_key: str | None = Query(default=None, pattern="^(internal|sandbox|professional|firm|institutional)$"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1000000),
    owner: User = Depends(require_ttl_platform_owner),
    db: Session = Depends(get_db),
):
    _private(response)
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    where = ["1=1"]
    if q and q.strip():
        where.append("(lower(w.name) LIKE :search OR lower(COALESCE(founder.email, '')) LIKE :search OR lower(COALESCE(founder.name, '')) LIKE :search)")
        params["search"] = "%" + q.strip().lower() + "%"
    if plan_key:
        where.append("COALESCE(commercial.plan_key, w.plan_code) = :plan_key")
        params["plan_key"] = plan_key
    predicate = " AND ".join(where)

    base = """
        FROM public.workspaces w
        LEFT JOIN LATERAL (
            SELECT u.id AS user_id, u.name, u.email
            FROM public.workspace_founder_bootstraps_v2 fb
            JOIN public.users u ON u.id = fb.founder_user_id
            WHERE fb.workspace_id = w.id
            ORDER BY fb.created_at ASC LIMIT 1
        ) founder ON true
        LEFT JOIN LATERAL (
            SELECT
                ba.account_status AS billing_account_status,
                s.subscription_id,
                s.subscription_status,
                pv.plan_key,
                pv.plan_label,
                pr.billing_interval,
                pr.currency,
                pr.amount_minor,
                CASE WHEN s.current_period_start IS NULL THEN NULL ELSE
                    to_char(s.current_period_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS current_period_start_utc,
                CASE WHEN s.current_period_end IS NULL THEN NULL ELSE
                    to_char(s.current_period_end AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS current_period_end_utc,
                s.cancel_at_period_end,
                CASE WHEN s.past_due_since IS NULL THEN NULL ELSE
                    to_char(s.past_due_since AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS past_due_since_utc,
                CASE WHEN s.grace_period_ends_at IS NULL THEN NULL ELSE
                    to_char(s.grace_period_ends_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS grace_period_ends_at_utc
            FROM public.ttl_billing_account_workspaces_v2 m
            JOIN public.ttl_billing_accounts_v2 ba ON ba.billing_account_id = m.billing_account_id
            LEFT JOIN LATERAL (
                SELECT s0.* FROM public.ttl_subscriptions_v2 s0
                WHERE s0.billing_account_id = ba.billing_account_id
                ORDER BY s0.created_at DESC, s0.subscription_id DESC LIMIT 1
            ) s ON true
            LEFT JOIN public.ttl_plan_versions_v2 pv ON pv.plan_version_id = s.plan_version_id
            LEFT JOIN public.ttl_price_versions_v2 pr ON pr.price_version_id = s.price_version_id
            WHERE m.workspace_id = w.id AND m.mapping_status = 'active'
              AND m.effective_from <= now()
              AND (m.effective_until IS NULL OR m.effective_until > now())
              AND ba.account_status = 'active'
            ORDER BY m.effective_from DESC LIMIT 1
        ) commercial ON true
    """
    total = _rows(db, "SELECT count(*)::int AS total " + base + " WHERE " + predicate, params)[0]["total"]
    rows = _rows(
        db,
        """
        SELECT
            w.id AS workspace_id, w.name AS workspace_name,
            (w.is_internal_workspace = 1) AS is_internal,
            w.billing_status AS legacy_billing_status,
            founder.user_id AS founder_user_id,
            founder.name AS founder_name,
            founder.email AS founder_email,
            count(wm.id)::int AS member_count,
            count(wm.id) FILTER (WHERE wm.membership_status = 'active')::int AS active_member_count,
            COALESCE(commercial.plan_key, w.plan_code) AS plan_key,
            COALESCE(commercial.plan_label,
                CASE w.plan_code WHEN 'internal' THEN 'Internal' WHEN 'starter' THEN 'Starter' WHEN 'sandbox' THEN 'Sandbox'
                    WHEN 'professional' THEN 'Professional' WHEN 'firm' THEN 'Firm'
                    WHEN 'institutional' THEN 'Institutional'
                    ELSE initcap(replace(w.plan_code, '_', ' ')) END) AS plan_label,
            CASE WHEN commercial.subscription_id IS NOT NULL
                THEN 'subscription' ELSE 'workspace_baseline' END AS plan_source,
            commercial.subscription_status,
            commercial.billing_account_status,
            commercial.billing_interval,
            commercial.currency,
            commercial.amount_minor,
            commercial.current_period_start_utc,
            commercial.current_period_end_utc,
            commercial.cancel_at_period_end,
            commercial.past_due_since_utc,
            commercial.grace_period_ends_at_utc,
            to_char(w.created_at, 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') AS created_at_utc
        """ + base + """
        LEFT JOIN public.workspace_memberships wm ON wm.workspace_id = w.id
        WHERE """ + predicate + """
        GROUP BY w.id, founder.user_id, founder.name, founder.email,
            commercial.plan_key, commercial.plan_label, commercial.subscription_id,
            commercial.subscription_status, commercial.billing_account_status,
            commercial.billing_interval, commercial.currency, commercial.amount_minor,
            commercial.current_period_start_utc, commercial.current_period_end_utc,
            commercial.cancel_at_period_end, commercial.past_due_since_utc,
            commercial.grace_period_ends_at_utc
        ORDER BY w.created_at DESC NULLS LAST, w.id DESC
        LIMIT :limit OFFSET :offset
        """,
        params,
    )
    _audit_read(
        db, owner, "workspaces",
        metadata={
            "view": "workspaces_directory",
            "limit": limit,
            "offset": offset,
            "total": total,
            "returned": len(rows),
            "filter_fields": [
                key for key, active in (("plan_key", plan_key is not None), ("search", bool(q and q.strip())))
                if active
            ],
        },
    )
    return {
        "workspaces": rows,
        "pagination": {"total": total, "limit": limit, "offset": offset, "next_offset": offset + limit if offset + limit < total else None},
        "read_only": True,
    }


@router.get("/subscriptions")
def list_platform_subscriptions(
    response: Response,
    q: str | None = Query(default=None, max_length=120),
    plan_key: str | None = Query(default=None, pattern="^(sandbox|professional|firm|institutional)$"),
    subscription_status: str | None = Query(default=None, pattern="^(pending|trialing|active|past_due|paused|canceled|expired|unknown)$"),
    billing_interval: str | None = Query(default=None, pattern="^(month|year)$"),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1000000),
    owner: User = Depends(require_ttl_platform_owner),
    db: Session = Depends(get_db),
):
    _private(response)
    filters = ["1=1"]
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if plan_key:
        filters.append("current_rows.plan_key = :plan_key")
        params["plan_key"] = plan_key
    if subscription_status:
        filters.append("current_rows.subscription_status = :subscription_status")
        params["subscription_status"] = subscription_status
    if billing_interval:
        filters.append("current_rows.billing_interval = :billing_interval")
        params["billing_interval"] = billing_interval
    if q and q.strip():
        filters.append("(lower(current_rows.account_label) LIKE :search OR lower(current_rows.workspace_names) LIKE :search)")
        params["search"] = "%" + q.strip().lower() + "%"
    predicate = " AND ".join(filters)
    cte = """
        WITH latest_subscription AS (
            SELECT DISTINCT ON (s.billing_account_id)
                s.subscription_id::text AS subscription_id,
                s.billing_account_id,
                s.subscription_status,
                s.current_period_start,
                s.current_period_end,
                s.cancel_at_period_end,
                s.past_due_since,
                s.grace_period_ends_at,
                s.created_at,
                ba.account_label,
                ba.account_type,
                ba.account_status,
                pv.plan_key,
                pv.plan_label,
                pv.version_number AS plan_version,
                pr.billing_interval,
                pr.currency,
                pr.amount_minor
            FROM public.ttl_subscriptions_v2 s
            JOIN public.ttl_billing_accounts_v2 ba ON ba.billing_account_id = s.billing_account_id
            JOIN public.ttl_plan_versions_v2 pv ON pv.plan_version_id = s.plan_version_id
            LEFT JOIN public.ttl_price_versions_v2 pr ON pr.price_version_id = s.price_version_id
            ORDER BY s.billing_account_id, s.created_at DESC, s.subscription_id DESC
        ),
        current_rows AS (
            SELECT
                ls.*,
                COALESCE(
                    jsonb_agg(jsonb_build_object('workspace_id', w.id, 'workspace_name', w.name)
                        ORDER BY w.name, w.id) FILTER (WHERE w.id IS NOT NULL),
                    '[]'::jsonb
                ) AS workspaces,
                COALESCE(string_agg(w.name, ', ' ORDER BY w.name), '') AS workspace_names,
                count(w.id)::int AS workspace_count
            FROM latest_subscription ls
            LEFT JOIN public.ttl_billing_account_workspaces_v2 m
              ON m.billing_account_id = ls.billing_account_id
             AND m.mapping_status = 'active'
             AND m.effective_from <= now()
             AND (m.effective_until IS NULL OR m.effective_until > now())
            LEFT JOIN public.workspaces w ON w.id = m.workspace_id
            GROUP BY ls.subscription_id, ls.billing_account_id, ls.subscription_status,
                ls.current_period_start, ls.current_period_end, ls.cancel_at_period_end,
                ls.past_due_since, ls.grace_period_ends_at, ls.created_at, ls.account_label,
                ls.account_type, ls.account_status, ls.plan_key, ls.plan_label,
                ls.plan_version, ls.billing_interval, ls.currency, ls.amount_minor
        )
    """
    total = _rows(db, cte + " SELECT count(*)::int AS total FROM current_rows WHERE " + predicate, params)[0]["total"]
    rows = _rows(
        db,
        cte + """
        SELECT
            current_rows.subscription_id, current_rows.account_label, current_rows.account_type,
            current_rows.account_status, current_rows.subscription_status,
            current_rows.plan_key, current_rows.plan_label, current_rows.plan_version,
            current_rows.billing_interval, current_rows.currency, current_rows.amount_minor,
            current_rows.workspace_count, current_rows.workspaces,
            CASE WHEN current_rows.current_period_start IS NULL THEN NULL ELSE
                to_char(current_rows.current_period_start AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS current_period_start_utc,
            CASE WHEN current_rows.current_period_end IS NULL THEN NULL ELSE
                to_char(current_rows.current_period_end AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS current_period_end_utc,
            current_rows.cancel_at_period_end,
            CASE WHEN current_rows.past_due_since IS NULL THEN NULL ELSE
                to_char(current_rows.past_due_since AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS past_due_since_utc,
            CASE WHEN current_rows.grace_period_ends_at IS NULL THEN NULL ELSE
                to_char(current_rows.grace_period_ends_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') END AS grace_period_ends_at_utc
        FROM current_rows
        WHERE """ + predicate + """
        ORDER BY current_rows.current_period_end ASC NULLS LAST, current_rows.created_at DESC
        LIMIT :limit OFFSET :offset
        """,
        params,
    )
    _audit_read(
        db, owner, "subscriptions",
        metadata={
            "view": "subscriptions_directory",
            "limit": limit,
            "offset": offset,
            "total": total,
            "returned": len(rows),
            "filter_fields": [
                key for key, active in (
                    ("plan_key", plan_key is not None),
                    ("subscription_status", subscription_status is not None),
                    ("billing_interval", billing_interval is not None),
                    ("search", bool(q and q.strip())),
                ) if active
            ],
        },
    )
    return {
        "subscriptions": rows,
        "pagination": {"total": total, "limit": limit, "offset": offset, "next_offset": offset + limit if offset + limit < total else None},
        "read_only": True,
    }


@router.get("/audit")
def list_platform_owner_audit_events(
    response: Response,
    resource: str | None = Query(
        default=None,
        pattern="^(access_handshake|overview|users|user_detail|workspaces|subscriptions|audit_log)$",
    ),
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=1000000),
    owner: User = Depends(require_ttl_platform_owner),
    db: Session = Depends(get_db),
):
    """Read only the owner-console directory access audit trail."""
    _private(response)
    predicate = [
        "provenance_scope = 'PLATFORM'",
        "workspace_id IS NULL",
        "event_type = 'PLATFORM_OWNER_DIRECTORY_READ'",
        "entity_type = 'platform_owner_resource'",
    ]
    params: dict[str, Any] = {"limit": limit, "offset": offset}
    if resource:
        predicate.append("(metadata_json::jsonb ->> 'resource') = :resource")
        params["resource"] = resource
    where = " AND ".join(predicate)

    set_rls_platform_owner_audit_read_context(db)
    try:
        total = _rows(
            db,
            "SELECT count(*)::int AS total FROM public.audit_events WHERE " + where,
            params,
        )[0]["total"]
        rows = _rows(
            db,
            """
            SELECT
                id,
                event_type,
                entity_type,
                entity_id,
                actor_id,
                metadata_json::jsonb AS metadata,
                to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') AS created_at_utc
            FROM public.audit_events
            WHERE """ + where + """
            ORDER BY created_at DESC, id DESC
            LIMIT :limit OFFSET :offset
            """,
            params,
        )
    except Exception:
        db.rollback()
        set_rls_platform_owner_audit_read_context(db, enabled=False)
        raise
    else:
        set_rls_platform_owner_audit_read_context(db, enabled=False)

    _audit_read(
        db, owner, "audit_log",
        metadata={"view": "platform_owner_audit_register", "limit": limit, "offset": offset, "total": total, "returned": len(rows)},
    )
    return {
        "events": rows,
        "pagination": {"total": total, "limit": limit, "offset": offset, "next_offset": offset + limit if offset + limit < total else None},
        "read_only": True,
    }
