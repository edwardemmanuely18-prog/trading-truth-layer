from __future__ import annotations

import json
from calendar import monthrange
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from .contracts import (
    EntitlementIntegrityError,
    QuotaAdapterUnavailable,
    QuotaExceeded,
    QuotaProjection,
    UsageReservationError,
    as_decimal,
)
from .evaluator import get_entitlement_value
from .resource_mappings import (
    IEC_CAPACITY_ENTITLEMENT_RESOURCE_MAPPINGS,
    STORAGE_BYTES_ENTITLEMENT_RESOURCE_MAPPINGS,
    require_validated_resource_mapping,
)


_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)
_FAR_FUTURE = datetime(9999, 12, 31, 23, 59, 59, tzinfo=timezone.utc)

_CURRENT_PERIOD_SQL = text(
    """
    SELECT s.current_period_start, s.current_period_end,
           pr.billing_interval
    FROM public.ttl_subscriptions_v2 AS s
    LEFT JOIN public.ttl_price_versions_v2 AS pr
      ON pr.price_version_id = s.price_version_id
    WHERE s.paddle_subscription_id = :source_reference
      AND s.billing_account_id = CAST(:billing_account_id AS uuid)
      AND s.subscription_status IN ('active','trialing')
    ORDER BY s.updated_at DESC
    LIMIT 2
    """
)

_CAPACITY_SEATS_SQL = text(
    """
    SELECT count(*)::numeric
    FROM public.workspace_memberships
    WHERE workspace_id = :workspace_id
      AND membership_status = 'active'
    """
)

_CAPACITY_WORKSPACES_SQL = text(
    "SELECT public.ttl_entitlements_v22_count_account_workspaces()::numeric"
)

_CAPACITY_PROVIDER_CONNECTIONS_SQL = text(
    "SELECT count(DISTINCT id)::numeric FROM public.provider_connections WHERE workspace_id = :workspace_id"
)

_CAPACITY_ACTIVE_INVESTIGATIONS_SQL = text(
    """
    SELECT count(*)::numeric
    FROM public.ttl_investigation_cases_v2
    WHERE workspace_id = :workspace_id
      AND status IN (
        'ACTIVE_INVESTIGATION', 'ANALYSIS', 'INDEPENDENT_REVIEW',
        'REPORTING', 'REOPENED'
      )
    """
)

_CAPACITY_ACTIVE_BROKER_ACCOUNTS_SQL = text(
    """
    SELECT count(DISTINCT ba.id)::numeric
    FROM public.broker_accounts AS ba
    WHERE ba.workspace_id = :workspace_id
      AND lower(btrim(ba.status)) = 'active'
      AND nullif(btrim(ba.identity_provider), '') IS NOT NULL
      AND nullif(btrim(ba.identity_account_id), '') IS NOT NULL
      AND ba.identity_environment IN ('live', 'demo', 'paper', 'simulation')
    """
)

# Product-wide workspace storage is a current retained-content gauge.
# Count canonical Evidence Registry JSON payloads, canonical claim definitions,
# immutable claim-materialization revisions, unsuperseded legacy snapshots,
# legacy ClaimSchema content, claim governance/dispute narratives, and the
# retained-file sources below. All relational sources are workspace-filtered
# and additionally protected by their existing workspace RLS policies.
#
# Canonical byte rules:
# - Evidence: canonical_payload, provenance_payload and metadata JSONB values
#   for every persisted v2_evidence_registry row. The optional evidence_payload_size
#   hint is not used because it is not a measured size of these stored columns.
# - Claim authoring: canonical_json and authoring_contract_json from ucs_claims.
# - Claim materialization: every immutable revision's bundle_json and separate
#   data_governance_context_json. The bundle stores a compact Evidence Registry
#   projection, not raw source payloads, so original evidence remains charged
#   only in Evidence Registry. Embedded governance_history is excluded because
#   canonical governance records are counted once in the governance relation.
#   Legacy snapshots are counted only when no revision exists for the exact
#   workspace/claim/version.
# - Legacy claims: retained ClaimSchema text/JSON content and claim governance
#   and dispute narratives. Scalar IDs, hashes and lifecycle metadata are excluded.
# - Files: existing AIV2 CAS, unlinked legacy IIS/PTL, Feedback Centre and
#   Report Registry file accounting remains unchanged.
# - Exclude read-optimized projections, operational event/request logs,
#   reusable templates/presets, indexes and PostgreSQL relation bloat.
# JSONB/text values use PostgreSQL datum-size accounting (pg_column_size).
# This measures retained column values, not indexes or relation/page bloat.
_CAPACITY_RETAINED_STORAGE_BYTES_SQL = text(
    """
    SELECT
      COALESCE((
        SELECT SUM(stored.byte_length)::numeric
        FROM (
          SELECT
            r.storage_provider,
            r.storage_key,
            r.storage_version_id,
            max(r.byte_length)::numeric AS byte_length
          FROM public.ttl_artifact_integrity_records_v2 AS r
          WHERE r.workspace_id = :workspace_id
          GROUP BY r.storage_provider, r.storage_key, r.storage_version_id
        ) AS stored
      ), 0)
      + COALESCE((
        SELECT SUM(i.byte_length)::numeric
        FROM public.ttl_iis_report_artifacts_v2 AS i
        WHERE i.workspace_id = :workspace_id
          AND i.integrity_artifact_id IS NULL
      ), 0)
      + COALESCE((
        SELECT SUM(p.byte_length)::numeric
        FROM public.ttl_ptl_artifacts_v2 AS p
        WHERE p.workspace_id = :workspace_id
          AND p.integrity_artifact_id IS NULL
      ), 0)
      + COALESCE((
        SELECT public.ttl_entitlements_v22_feedback_retained_storage_bytes(
          :workspace_id
        )::numeric
      ), 0)
      + COALESCE((
        SELECT SUM(r.file_size)::numeric
        FROM public.report_registry AS r
        WHERE r.workspace_id = :workspace_id
          AND NULLIF(BTRIM(r.storage_key), '') IS NOT NULL
          AND COALESCE(r.file_size, 0) > 0
      ), 0)
      + COALESCE((
        SELECT SUM(
          COALESCE(pg_column_size(e.canonical_payload), 0)
          + COALESCE(pg_column_size(e.provenance_payload), 0)
          + COALESCE(pg_column_size(e.metadata), 0)
        )::numeric
        FROM public.v2_evidence_registry AS e
        WHERE e.workspace_id = :workspace_id
      ), 0)
      + COALESCE((
        SELECT SUM(
          COALESCE(pg_column_size(c.canonical_json), 0)
          + COALESCE(pg_column_size(c.authoring_contract_json), 0)
        )::numeric
        FROM public.ucs_claims AS c
        WHERE c.workspace_id = :workspace_id
      ), 0)
      + COALESCE((
        SELECT SUM(
          GREATEST(0, COALESCE(pg_column_size(s.bundle_json), 0) - COALESCE(pg_column_size(s.bundle_json->'governance_history'), 0))
          + COALESCE(pg_column_size(s.data_governance_context_json), 0)
        )::numeric
        FROM public.ucs_claim_snapshot_revisions AS s
        WHERE s.workspace_id = :workspace_id
      ), 0)
      + COALESCE((
        SELECT SUM(
          GREATEST(0, COALESCE(pg_column_size(s.bundle_json), 0) - COALESCE(pg_column_size(s.bundle_json->'governance_history'), 0))
          + COALESCE(pg_column_size(s.data_governance_context_json), 0)
        )::numeric
        FROM public.ucs_claim_snapshots AS s
        WHERE s.workspace_id = :workspace_id
          AND NOT EXISTS (
            SELECT 1
            FROM public.ucs_claim_snapshot_revisions AS revision
            WHERE revision.workspace_id = s.workspace_id
              AND revision.claim_id = s.claim_id
              AND revision.version_number = s.version_number
          )
      ), 0)
      + COALESCE((
        SELECT SUM(
          COALESCE(pg_column_size(c.name), 0)
          + COALESCE(pg_column_size(c.period_start), 0)
          + COALESCE(pg_column_size(c.period_end), 0)
          + COALESCE(pg_column_size(c.included_member_ids_json), 0)
          + COALESCE(pg_column_size(c.included_symbols_json), 0)
          + COALESCE(pg_column_size(c.excluded_trade_ids_json), 0)
          + COALESCE(pg_column_size(c.methodology_notes), 0)
          + COALESCE(pg_column_size(c.integrity_snapshot_json), 0)
          + COALESCE(pg_column_size(c.locked_trade_ids_json), 0)
        )::numeric
        FROM public.claim_schemas AS c
        WHERE c.workspace_id = :workspace_id
      ), 0)
      + COALESCE((
        SELECT SUM(
          COALESCE(pg_column_size(d.summary), 0)
          + COALESCE(pg_column_size(d.evidence_note), 0)
          + COALESCE(pg_column_size(d.resolution_note), 0)
        )::numeric
        FROM public.claim_disputes AS d
        WHERE d.workspace_id = :workspace_id
      ), 0)
      + COALESCE((
        SELECT SUM(
          COALESCE(pg_column_size(g.title), 0)
          + COALESCE(pg_column_size(g.summary), 0)
          + COALESCE(pg_column_size(g.reason), 0)
          + COALESCE(pg_column_size(g.outcome), 0)
          + COALESCE(pg_column_size(g.payload_json), 0)
        )::numeric
        FROM public.ucs_claim_governance_records AS g
        WHERE g.workspace_id = :workspace_id
          AND NOT EXISTS (
            SELECT 1
            FROM (
              SELECT workspace_id, claim_id, version_number, bundle_json
              FROM public.ucs_claim_snapshot_revisions
              UNION ALL
              SELECT legacy.workspace_id, legacy.claim_id, legacy.version_number, legacy.bundle_json
              FROM public.ucs_claim_snapshots AS legacy
              WHERE legacy.workspace_id = g.workspace_id
                AND NOT EXISTS (
                  SELECT 1 FROM public.ucs_claim_snapshot_revisions AS current_revision
                  WHERE current_revision.workspace_id = legacy.workspace_id
                    AND current_revision.claim_id = legacy.claim_id
                    AND current_revision.version_number = legacy.version_number
                )
            ) AS snapshot
            WHERE snapshot.workspace_id = g.workspace_id
              AND snapshot.claim_id = g.claim_id
              AND snapshot.version_number = g.version_number
              AND COALESCE(
                snapshot.bundle_json #> ARRAY[
                  'governance_history',
                  CASE g.record_type
                    WHEN 'AUDIT' THEN 'audit_timeline'
                    WHEN 'REVIEW' THEN 'reviews'
                    WHEN 'DISPUTE' THEN 'disputes'
                    WHEN 'CHALLENGE' THEN 'challenges'
                    WHEN 'APPROVAL' THEN 'approvals'
                    ELSE 'unknown'
                  END
                ],
                '[]'::jsonb
              ) @> jsonb_build_array(jsonb_build_object('id', g.id))
          )
      ), 0)
    """
)

# IEC capacity is based on durable, workspace-owned records. Retired institutions
# and decommissioned parent systems release capacity while their historical rows
# remain preserved. A DECLARED source node is still a registered resource; it
# counts only under an ACTIVE profile and (when linked) an ACTIVE system.
_CAPACITY_IEC_ACTIVE_GRANTS_SQL = text(
    """
    SELECT count(*)::numeric
    FROM public.iec_authorization_grants AS g
    JOIN public.iec_institutional_profiles AS p
      ON p.workspace_id = g.workspace_id
     AND p.institutional_profile_id = g.institutional_profile_id
    WHERE g.workspace_id = :workspace_id
      AND p.lifecycle_status = 'ACTIVE'
      AND g.state = 'ACTIVE'
      AND g.read_only IS TRUE
      AND (g.effective_from IS NULL OR g.effective_from <= :effective_at)
      AND (g.expires_at IS NULL OR g.expires_at > :effective_at)
      AND (g.revoked_at IS NULL OR g.revoked_at > :effective_at)
      AND (
        g.license_reference IS NULL
        OR upper(coalesce(g.license_state, '')) IN ('ACTIVE', 'VALID')
      )
    """
)

_CAPACITY_IEC_INSTITUTIONS_SQL = text(
    """
    SELECT count(*)::numeric
    FROM public.iec_institutional_profiles AS p
    WHERE p.workspace_id = :workspace_id
      AND p.lifecycle_status = 'ACTIVE'
    """
)

_CAPACITY_IEC_INTERNAL_SYSTEMS_SQL = text(
    """
    SELECT count(*)::numeric
    FROM public.iec_institutional_system_connections AS s
    JOIN public.iec_institutional_profiles AS p
      ON p.workspace_id = s.workspace_id
     AND p.institutional_profile_id = s.institutional_profile_id
    WHERE s.workspace_id = :workspace_id
      AND s.lifecycle_status = 'ACTIVE'
      AND p.lifecycle_status = 'ACTIVE'
    """
)

_CAPACITY_IEC_PROVIDER_SOURCES_SQL = text(
    """
    SELECT count(*)::numeric
    FROM public.iec_source_nodes AS n
    JOIN public.iec_institutional_profiles AS p
      ON p.workspace_id = n.workspace_id
     AND p.institutional_profile_id = n.institutional_profile_id
    WHERE n.workspace_id = :workspace_id
      AND p.lifecycle_status = 'ACTIVE'
      AND (
        n.connection_id IS NULL
        OR EXISTS (
          SELECT 1
          FROM public.iec_institutional_system_connections AS s
          WHERE s.workspace_id = n.workspace_id
            AND s.institutional_profile_id = n.institutional_profile_id
            AND s.system_connection_id = n.connection_id
            AND s.lifecycle_status = 'ACTIVE'
        )
      )
    """
)

_ACCOUNT_WORKSPACE_RESERVATIONS_SQL = text(
    "SELECT public.ttl_entitlements_v22_sum_account_workspace_reservations("
    "CAST(:exclude_reservation_id AS uuid))::numeric"
)

_USAGE_TOTAL_SQL = text(
    """
    SELECT COALESCE(SUM(
      CASE WHEN event_metadata->>'direction' = 'release' THEN -quantity ELSE quantity END
    ), 0)::numeric AS used
    FROM public.ttl_usage_events_v2
    WHERE workspace_id = :workspace_id
      AND quota_key = :quota_key
      AND occurred_at >= :window_start
      AND occurred_at < :window_end
      AND (
        CAST(:billing_account_id AS uuid) IS NULL
        OR billing_account_id = CAST(:billing_account_id AS uuid)
        OR :window_type = 'gauge'
      )
    """
)

_ACTIVE_RESERVATIONS_SQL = text(
    """
    SELECT COALESCE(SUM(r.requested_quantity), 0)::numeric AS reserved
    FROM public.ttl_usage_reservations_v2 r
    WHERE r.quota_key = :quota_key
      AND r.reservation_status = 'reserved'
      AND (
        r.expires_at > :effective_at
        OR EXISTS (
          SELECT 1
          FROM public.ttl_external_dispatch_attempts_v2 a
          JOIN public.ttl_external_dispatch_outbox_v2 o
            ON o.workspace_id = a.workspace_id
           AND o.outbox_event_id = a.outbox_event_id
          WHERE a.workspace_id = r.workspace_id
            AND a.usage_reservation_id = r.usage_reservation_id
            AND a.attempt_status = 'unknown_after_send'
            AND a.metering_status = 'reconciliation_hold'
            AND a.dispatch_started_at IS NOT NULL
            AND a.dispatch_started_at <= r.expires_at
            AND o.dispatch_status = 'reconciliation_required'
        )
      )
      AND r.window_start = :window_start
      AND r.window_end = :window_end
      AND (
        (
          :window_type = 'capacity' AND :quota_key = 'quota.workspaces'
          AND r.billing_account_id = CAST(:billing_account_id AS uuid)
        )
        OR (
          NOT (:window_type = 'capacity' AND :quota_key = 'quota.workspaces')
          AND r.workspace_id = :workspace_id
          AND (
            CAST(:billing_account_id AS uuid) IS NULL
            OR r.billing_account_id = CAST(:billing_account_id AS uuid)
            OR :window_type = 'gauge'
          )
        )
      )
    """
)

_ACTIVE_RESERVATIONS_EXCEPT_SQL = text(
    """
    SELECT COALESCE(SUM(r.requested_quantity), 0)::numeric AS reserved
    FROM public.ttl_usage_reservations_v2 r
    WHERE r.quota_key = :quota_key
      AND r.reservation_status = 'reserved'
      AND (
        r.expires_at > :effective_at
        OR EXISTS (
          SELECT 1
          FROM public.ttl_external_dispatch_attempts_v2 a
          JOIN public.ttl_external_dispatch_outbox_v2 o
            ON o.workspace_id = a.workspace_id
           AND o.outbox_event_id = a.outbox_event_id
          WHERE a.workspace_id = r.workspace_id
            AND a.usage_reservation_id = r.usage_reservation_id
            AND a.attempt_status = 'unknown_after_send'
            AND a.metering_status = 'reconciliation_hold'
            AND a.dispatch_started_at IS NOT NULL
            AND a.dispatch_started_at <= r.expires_at
            AND o.dispatch_status = 'reconciliation_required'
        )
      )
      AND r.window_start = :window_start
      AND r.window_end = :window_end
      AND r.usage_reservation_id <> CAST(:reservation_id AS uuid)
      AND (
        (
          :window_type = 'capacity' AND :quota_key = 'quota.workspaces'
          AND r.billing_account_id = CAST(:billing_account_id AS uuid)
        )
        OR (
          NOT (:window_type = 'capacity' AND :quota_key = 'quota.workspaces')
          AND r.workspace_id = :workspace_id
          AND (
            CAST(:billing_account_id AS uuid) IS NULL
            OR r.billing_account_id = CAST(:billing_account_id AS uuid)
            OR :window_type = 'gauge'
          )
        )
      )
    """
)

_INSERT_RESERVATION_SQL = text(
    """
    INSERT INTO public.ttl_usage_reservations_v2 (
      workspace_id, quota_key, billing_account_id, operation_key,
      operation_reference, reservation_metadata, window_start, window_end,
      requested_quantity, committed_quantity, reservation_status,
      idempotency_key, expires_at
    ) VALUES (
      :workspace_id, :quota_key, CAST(:billing_account_id AS uuid),
      :operation_key, :operation_reference, CAST(:reservation_metadata AS jsonb),
      :window_start, :window_end, :requested_quantity, 0, 'reserved',
      :idempotency_key, :expires_at
    )
    RETURNING usage_reservation_id::text AS usage_reservation_id,
              workspace_id, quota_key, requested_quantity, committed_quantity,
              reservation_status, idempotency_key, expires_at, window_start,
              window_end, operation_key, operation_reference
    """
)

_RESERVATION_BY_IDEMPOTENCY_SQL = text(
    """
    SELECT usage_reservation_id::text AS usage_reservation_id,
           workspace_id, quota_key, billing_account_id::text AS billing_account_id,
           operation_key, operation_reference, requested_quantity,
           committed_quantity, reservation_status, idempotency_key,
           expires_at, window_start, window_end,
           committed_event_id::text AS committed_event_id
    FROM public.ttl_usage_reservations_v2
    WHERE workspace_id = :workspace_id
      AND quota_key = :quota_key
      AND idempotency_key = :idempotency_key
    LIMIT 1
    """
)

_EXPIRED_RECONCILIATION_HOLD_SQL = text(
    """
    SELECT EXISTS (
      SELECT 1
      FROM public.ttl_external_dispatch_attempts_v2 a
      JOIN public.ttl_external_dispatch_outbox_v2 o
        ON o.workspace_id = a.workspace_id
       AND o.outbox_event_id = a.outbox_event_id
      WHERE a.workspace_id = :workspace_id
        AND a.usage_reservation_id = CAST(:reservation_id AS uuid)
        AND a.attempt_status = 'unknown_after_send'
        AND a.metering_status = 'reconciliation_hold'
        AND a.dispatch_started_at IS NOT NULL
        AND a.dispatch_started_at <= :reservation_expires_at
        AND o.dispatch_status = 'reconciliation_required'
    )
    """
)


_RESERVATION_FOR_UPDATE_SQL = text(
    """
    SELECT usage_reservation_id::text AS usage_reservation_id,
           workspace_id, quota_key, billing_account_id::text AS billing_account_id,
           operation_key, operation_reference, reservation_metadata,
           requested_quantity, committed_quantity, reservation_status,
           idempotency_key, expires_at, window_start, window_end,
           committed_event_id::text AS committed_event_id
    FROM public.ttl_usage_reservations_v2
    WHERE workspace_id = :workspace_id
      AND usage_reservation_id = CAST(:reservation_id AS uuid)
    FOR UPDATE
    """
)

_INSERT_USAGE_EVENT_SQL = text(
    """
    INSERT INTO public.ttl_usage_events_v2 (
      workspace_id, billing_account_id, quota_key, quantity, unit_label,
      idempotency_key, operation_key, operation_reference, occurred_at, event_metadata
    ) VALUES (
      :workspace_id, CAST(:billing_account_id AS uuid), :quota_key,
      :quantity, :unit_label, :idempotency_key, :operation_key,
      :operation_reference, :occurred_at, CAST(:event_metadata AS jsonb)
    )
    ON CONFLICT (workspace_id, quota_key, idempotency_key) DO NOTHING
    RETURNING usage_event_id::text AS usage_event_id
    """
)

_READ_USAGE_EVENT_BY_IDEMPOTENCY_SQL = text(
    """
    SELECT usage_event_id::text AS usage_event_id,
           quantity, billing_account_id::text AS billing_account_id,
           operation_key, operation_reference, event_metadata
    FROM public.ttl_usage_events_v2
    WHERE workspace_id = :workspace_id
      AND quota_key = :quota_key
      AND idempotency_key = :idempotency_key
    LIMIT 1
    """
)

_GAUGE_OPERATION_BALANCE_SQL = text(
    """
    SELECT COALESCE(SUM(
      CASE WHEN event_metadata->>'direction' = 'release' THEN -quantity ELSE quantity END
    ), 0)::numeric AS operation_balance
    FROM public.ttl_usage_events_v2
    WHERE workspace_id = :workspace_id
      AND quota_key = :quota_key
      AND operation_key = :operation_key
      AND operation_reference = :operation_reference
    """
)

_UPDATE_RESERVATION_FINAL_SQL = text(
    """
    UPDATE public.ttl_usage_reservations_v2
    SET committed_quantity = :committed_quantity,
        reservation_status = :reservation_status,
        finalized_at = :finalized_at,
        committed_event_id = CAST(:committed_event_id AS uuid)
    WHERE workspace_id = :workspace_id
      AND usage_reservation_id = CAST(:reservation_id AS uuid)
      AND reservation_status = 'reserved'
    RETURNING usage_reservation_id::text AS usage_reservation_id,
              reservation_status, committed_quantity,
              committed_event_id::text AS committed_event_id
    """
)

_LOCK_QUOTA_SQL = text(
    "SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"
)


def _add_months_from_anchor(anchor: datetime, months: int) -> datetime:
    """Return an anchored calendar-month boundary without cumulative date drift.

    Each boundary is derived from the original subscription-period start. When
    the anchor day does not exist in a target month, it is clamped to that
    month's final day (for example, January 31 -> February 28/29 -> March 31).
    """
    if anchor.tzinfo is None:
        raise ValueError("anchor must be timezone-aware")
    if months < 0:
        raise ValueError("months must be non-negative")
    month_index = (anchor.year * 12) + (anchor.month - 1) + months
    year, zero_based_month = divmod(month_index, 12)
    month = zero_based_month + 1
    day = min(anchor.day, monthrange(year, month)[1])
    return anchor.replace(year=year, month=month, day=day)


def _annual_subscription_month_window(
    *,
    period_start: datetime,
    period_end: datetime,
    now: datetime,
) -> tuple[datetime, datetime]:
    """Resolve the current subscription-anchored month inside an annual period."""
    if period_start.tzinfo is None or period_end.tzinfo is None or now.tzinfo is None:
        raise EntitlementIntegrityError("subscription_period_invalid")

    start = period_start.astimezone(timezone.utc)
    end = period_end.astimezone(timezone.utc)
    current = now.astimezone(timezone.utc)
    if end <= start or not (start <= current < end):
        raise EntitlementIntegrityError("subscription_period_not_current")

    annual_boundary = _add_months_from_anchor(start, 12)
    if end > annual_boundary:
        raise EntitlementIntegrityError("annual_subscription_period_exceeds_twelve_months")

    month_offset = ((current.year - start.year) * 12) + (current.month - start.month)
    window_start = _add_months_from_anchor(start, month_offset)
    if window_start > current:
        month_offset -= 1
        if month_offset < 0:
            raise EntitlementIntegrityError("annual_subscription_subperiod_invalid")
        window_start = _add_months_from_anchor(start, month_offset)

    next_boundary = _add_months_from_anchor(start, month_offset + 1)
    window_end = min(next_boundary, end)
    if not (start <= window_start <= current < window_end):
        raise EntitlementIntegrityError("annual_subscription_subperiod_invalid")
    return window_start, window_end


def _window_for(
    db: Session,
    *,
    window_type: str,
    workspace_id: int,
    billing_account_id: str | None,
    source_reference: str | None,
    now: datetime,
    quota_key: str | None = None,
    grant_source: str | None = None,
) -> tuple[datetime, datetime]:
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if window_type == "billing_period":
        # Manually compensated workspaces are not backed by a provider
        # subscription. Their monthly allowances use UTC calendar months,
        # matching the non-provider period semantics of the sandbox contract.
        # This keeps the same entitlement and usage-ledger enforcement path
        # without requiring a synthetic Paddle subscription.
        if grant_source == "manual_comp":
            current = now.astimezone(timezone.utc)
            start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            return start, _add_months_from_anchor(start, 1)

        # Sandbox is a free, contract-baseline offer rather than a Paddle
        # subscription. Its monthly quotas use UTC calendar months so the
        # same quota projection/enforcement path remains available without a
        # fictitious provider billing period. Paid trialing/active subscriptions
        # continue to use their provider-authored current period below.
        if (
            grant_source == "contract"
            and billing_account_id
            and str(source_reference or "").startswith("ttl-sandbox-v2:")
        ):
            current = now.astimezone(timezone.utc)
            start = current.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            return start, _add_months_from_anchor(start, 1)
        if billing_account_id and source_reference:
            rows = db.execute(
                _CURRENT_PERIOD_SQL,
                {
                    "billing_account_id": billing_account_id,
                    "source_reference": source_reference,
                },
            ).mappings().all()
            if len(rows) == 1 and rows[0]["current_period_start"] and rows[0]["current_period_end"]:
                start, end = rows[0]["current_period_start"], rows[0]["current_period_end"]
                if start.tzinfo is None or end.tzinfo is None or end <= start:
                    raise EntitlementIntegrityError("subscription_period_invalid")
                start_utc, end_utc = start.astimezone(timezone.utc), end.astimezone(timezone.utc)
                if not (start_utc <= now.astimezone(timezone.utc) < end_utc):
                    raise EntitlementIntegrityError("subscription_period_not_current")
                # Every entitlement whose canonical window is ``billing_period``
                # is a monthly allowance, regardless of whether the subscription
                # is billed monthly or annually. Annual plans therefore receive
                # anchored month-sized usage windows for every monthly quota
                # (API requests, claims, provider requests, records, and IEAN
                # dispatches), not just the original claim-materialization meter.
                billing_interval = str(rows[0].get("billing_interval") or "").strip().lower()
                if billing_interval == "year":
                    return _annual_subscription_month_window(
                        period_start=start_utc,
                        period_end=end_utc,
                        now=now,
                    )
                if billing_interval == "month":
                    return start_utc, end_utc
                raise EntitlementIntegrityError("subscription_billing_interval_unavailable")
            if len(rows) > 1:
                raise EntitlementIntegrityError("multiple_active_subscription_periods")
            raise EntitlementIntegrityError("subscription_period_unavailable")
        raise EntitlementIntegrityError("monthly_quota_requires_subscription_period")
    if window_type in {"gauge", "capacity"}:
        return _EPOCH, _FAR_FUTURE
    raise QuotaAdapterUnavailable(f"quota_window_not_supported:{window_type}")


def _measure_capacity(
    db: Session,
    *,
    workspace_id: int,
    billing_account_id: str | None,
    quota_key: str,
    now: datetime,
) -> Decimal:
    if quota_key == "quota.seats":
        require_validated_resource_mapping(
            db,
            entitlement_key=quota_key,
            resource_type="operation",
            resource_key="workspace_memberships.active_membership_count",
        )
        value = db.execute(_CAPACITY_SEATS_SQL, {"workspace_id": workspace_id}).scalar_one()
        return Decimal(str(value or 0))
    if quota_key == "quota.workspaces":
        if not billing_account_id:
            raise EntitlementIntegrityError("capacity_quota_missing_billing_account")
        require_validated_resource_mapping(
            db,
            entitlement_key=quota_key,
            resource_type="operation",
            resource_key="ttl_entitlements_v22_count_account_workspaces",
        )
        value = db.execute(_CAPACITY_WORKSPACES_SQL).scalar_one()
        return Decimal(str(value or 0))
    if quota_key == "quota.provider_connections":
        require_validated_resource_mapping(
            db,
            entitlement_key=quota_key,
            resource_type="provider",
            resource_key="provider_connections",
        )
        value = db.execute(
            _CAPACITY_PROVIDER_CONNECTIONS_SQL,
            {"workspace_id": int(workspace_id)},
        ).scalar_one()
        return Decimal(str(value or 0))
    if quota_key == "quota.investigations.active":
        require_validated_resource_mapping(
            db,
            entitlement_key=quota_key,
            resource_type="operation",
            resource_key="ttl_investigation_cases_v2.active_case_count",
        )
        value = db.execute(
            _CAPACITY_ACTIVE_INVESTIGATIONS_SQL,
            {"workspace_id": int(workspace_id)},
        ).scalar_one()
        return Decimal(str(value or 0))
    if quota_key == "quota.accounts":
        require_validated_resource_mapping(
            db,
            entitlement_key=quota_key,
            resource_type="operation",
            resource_key="broker_accounts.active_canonical_trading_accounts",
        )
        value = db.execute(
            _CAPACITY_ACTIVE_BROKER_ACCOUNTS_SQL,
            {"workspace_id": int(workspace_id)},
        ).scalar_one()
        return Decimal(str(value or 0))
    if quota_key == "quota.storage.bytes":
        resource_type, resource_key = STORAGE_BYTES_ENTITLEMENT_RESOURCE_MAPPINGS[quota_key]
        require_validated_resource_mapping(
            db,
            entitlement_key=quota_key,
            resource_type=resource_type,
            resource_key=resource_key,
        )
        value = db.execute(
            _CAPACITY_RETAINED_STORAGE_BYTES_SQL,
            {"workspace_id": int(workspace_id)},
        ).scalar_one()
        return Decimal(str(value or 0))
    if quota_key in IEC_CAPACITY_ENTITLEMENT_RESOURCE_MAPPINGS:
        resource_type, resource_key = IEC_CAPACITY_ENTITLEMENT_RESOURCE_MAPPINGS[quota_key]
        require_validated_resource_mapping(
            db,
            entitlement_key=quota_key,
            resource_type=resource_type,
            resource_key=resource_key,
        )
        adapters = {
            "quota.iec.active_grants": _CAPACITY_IEC_ACTIVE_GRANTS_SQL,
            "quota.iec.institutions": _CAPACITY_IEC_INSTITUTIONS_SQL,
            "quota.iec.internal_systems": _CAPACITY_IEC_INTERNAL_SYSTEMS_SQL,
            "quota.iec.provider_sources": _CAPACITY_IEC_PROVIDER_SOURCES_SQL,
        }
        params = {"workspace_id": int(workspace_id)}
        if quota_key == "quota.iec.active_grants":
            params["effective_at"] = now.astimezone(timezone.utc)
        value = db.execute(adapters[quota_key], params).scalar_one()
        return Decimal(str(value or 0))
    raise QuotaAdapterUnavailable(f"no_validated_capacity_adapter:{quota_key}")


def get_quota_projection(
    db: Session,
    *,
    workspace_id: int,
    quota_key: str,
    effective_at: datetime | None = None,
) -> QuotaProjection:
    now = effective_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("effective_at must be timezone-aware")
    entitlement = get_entitlement_value(
        db, workspace_id=workspace_id, entitlement_key=quota_key, expected_type="quota"
    )
    if entitlement["enforcement_class"] != "quota":
        raise EntitlementIntegrityError(f"quota_enforcement_class_mismatch:{quota_key}")
    if entitlement["value_type"] not in {"integer", "numeric"}:
        raise EntitlementIntegrityError(f"quota_value_type_not_numeric:{quota_key}")
    limit = as_decimal(entitlement["value"], field="quota_limit")
    window_type = str(entitlement["quota_window"] or "unsupported")
    billing_account_id = entitlement["billing_account_id"]
    source_reference = entitlement["source_reference"]
    window_start, window_end = _window_for(
        db,
        window_type=window_type,
        workspace_id=workspace_id,
        billing_account_id=billing_account_id,
        source_reference=source_reference,
        now=now,
        quota_key=quota_key,
        grant_source=entitlement.get("grant_source"),
    )

    if window_type == "capacity" or (
        window_type == "gauge" and quota_key == "quota.storage.bytes"
    ):
        used = _measure_capacity(
            db,
            workspace_id=workspace_id,
            billing_account_id=billing_account_id,
            quota_key=quota_key,
            now=now,
        )
    else:
        used = Decimal(str(db.execute(
            _USAGE_TOTAL_SQL,
            {
                "workspace_id": workspace_id,
                "quota_key": quota_key,
                "window_start": window_start,
                "window_end": window_end,
                "billing_account_id": billing_account_id,
                "window_type": window_type,
            },
        ).scalar_one() or 0))
    if used < 0:
        raise EntitlementIntegrityError(f"negative_usage_ledger_balance:{quota_key}")
    if window_type == "capacity" and quota_key == "quota.workspaces":
        # The account quota spans sibling workspaces. Their reservation rows
        # are intentionally not visible through workspace-scoped runtime RLS;
        # a SECURITY DEFINER aggregate validates caller context and returns only
        # the account-level total, never sibling rows or identifiers.
        reserved = Decimal(str(db.execute(
            _ACCOUNT_WORKSPACE_RESERVATIONS_SQL,
            {"exclude_reservation_id": None},
        ).scalar_one() or 0))
    else:
        reserved = Decimal(str(db.execute(
            _ACTIVE_RESERVATIONS_SQL,
            {
                "workspace_id": workspace_id,
                "quota_key": quota_key,
                "window_start": window_start,
                "window_end": window_end,
                "effective_at": now,
                "billing_account_id": billing_account_id,
                "window_type": window_type,
            },
        ).scalar_one() or 0))
    remaining = max(Decimal(0), limit - used - reserved)
    over_limit = max(Decimal(0), used + reserved - limit)
    return QuotaProjection(
        workspace_id=int(workspace_id),
        quota_key=quota_key,
        unit_label=str(entitlement.get("unit_label") or "units"),
        window_type=window_type,
        window_start=window_start,
        window_end=window_end,
        limit=limit,
        used=used,
        reserved=reserved,
        remaining=remaining,
        over_limit=over_limit,
    )


def _existing_reservation(
    db: Session,
    *,
    workspace_id: int,
    quota_key: str,
    idempotency_key: str,
) -> dict[str, Any] | None:
    row = db.execute(
        _RESERVATION_BY_IDEMPOTENCY_SQL,
        {
            "workspace_id": workspace_id,
            "quota_key": quota_key,
            "idempotency_key": idempotency_key,
        },
    ).mappings().first()
    return dict(row) if row else None


def _validate_reservation_replay(
    row: dict[str, Any],
    *,
    requested_quantity: Decimal,
    operation_key: str,
    operation_reference: str | None,
) -> dict[str, Any]:
    if (
        Decimal(str(row["requested_quantity"])) != requested_quantity
        or row["operation_key"] != operation_key
        or row["operation_reference"] != operation_reference
    ):
        raise UsageReservationError("idempotency_key_reused_with_different_request")
    return row


def reserve_quota(
    db: Session,
    *,
    workspace_id: int,
    quota_key: str,
    requested_quantity: Decimal | int | str,
    idempotency_key: str,
    operation_key: str,
    operation_reference: str | None = None,
    actor_user_id: int | None = None,
    ttl_seconds: int = 900,
    effective_at: datetime | None = None,
) -> dict[str, Any]:
    """Reserve quota atomically; caller owns the surrounding DB transaction.

    Keep this call and the associated business operation in the same database
    transaction. The advisory lock serializes competing reservations by
    workspace, quota and window, while RLS limits the runtime role to its
    verified workspace.
    """
    now = effective_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("effective_at must be timezone-aware")
    quantity = as_decimal(requested_quantity, field="requested_quantity")
    if quantity <= 0:
        raise ValueError("requested_quantity must be greater than zero")
    key = str(idempotency_key or "").strip()
    op_key = str(operation_key or "").strip()
    op_ref = str(operation_reference).strip() if operation_reference is not None else None
    if not key or len(key) > 200 or not op_key or len(op_key) > 128:
        raise ValueError("idempotency_key and operation_key must be non-empty and bounded")
    if op_ref is not None and len(op_ref) > 200:
        raise ValueError("operation_reference is too long")
    if not 30 <= int(ttl_seconds) <= 3600:
        raise ValueError("ttl_seconds must be between 30 and 3600")

    existing = _existing_reservation(
        db, workspace_id=workspace_id, quota_key=quota_key, idempotency_key=key
    )
    if existing:
        replay = _validate_reservation_replay(
            existing,
            requested_quantity=quantity,
            operation_key=op_key,
            operation_reference=op_ref,
        )
        return {**replay, "idempotent_replay": True}

    entitlement = get_entitlement_value(
        db, workspace_id=workspace_id, entitlement_key=quota_key, expected_type="quota"
    )
    if entitlement["value_type"] == "integer" and quantity != quantity.to_integral_value():
        raise ValueError("integer quota reservations require whole-number quantities")
    window_type = str(entitlement["quota_window"] or "unsupported")
    now = now.astimezone(timezone.utc)
    window_start, window_end = _window_for(
        db,
        window_type=window_type,
        workspace_id=workspace_id,
        billing_account_id=entitlement["billing_account_id"],
        source_reference=entitlement["source_reference"],
        now=now,
        quota_key=quota_key,
        grant_source=entitlement.get("grant_source"),
    )
    if window_type == "capacity" and quota_key == "quota.workspaces":
        if not entitlement["billing_account_id"]:
            raise EntitlementIntegrityError("capacity_quota_missing_billing_account")
        lock_key = f"ttl-quota-account-v2:{entitlement['billing_account_id']}:{quota_key}:{window_start.isoformat()}"
    else:
        lock_key = f"ttl-quota-v2:{workspace_id}:{quota_key}:{window_start.isoformat()}"
    db.execute(_LOCK_QUOTA_SQL, {"lock_key": lock_key})
    # Recheck after serialization: another transaction may have inserted the
    # same idempotency key while this request waited for the advisory lock.
    existing = _existing_reservation(
        db, workspace_id=workspace_id, quota_key=quota_key, idempotency_key=key
    )
    if existing:
        replay = _validate_reservation_replay(
            existing,
            requested_quantity=quantity,
            operation_key=op_key,
            operation_reference=op_ref,
        )
        return {**replay, "idempotent_replay": True}

    refreshed_entitlement = get_entitlement_value(
        db, workspace_id=workspace_id, entitlement_key=quota_key, expected_type="quota"
    )
    refreshed_window_type = str(refreshed_entitlement["quota_window"] or "unsupported")
    refreshed_window = _window_for(
        db,
        window_type=refreshed_window_type,
        workspace_id=workspace_id,
        billing_account_id=refreshed_entitlement["billing_account_id"],
        source_reference=refreshed_entitlement["source_reference"],
        now=now,
        quota_key=quota_key,
        grant_source=refreshed_entitlement.get("grant_source"),
    )
    if (
        refreshed_window != (window_start, window_end)
        or refreshed_entitlement["billing_account_id"] != entitlement["billing_account_id"]
        or refreshed_entitlement["source_reference"] != entitlement["source_reference"]
    ):
        raise UsageReservationError("entitlement_changed_during_reservation_retry")
    entitlement = refreshed_entitlement

    projection = get_quota_projection(
        db, workspace_id=workspace_id, quota_key=quota_key, effective_at=now
    )
    if quantity > projection.remaining:
        raise QuotaExceeded(
            f"quota_exceeded:{quota_key}:remaining={projection.remaining}:requested={quantity}"
        )
    metadata = {
        "actor_user_id": actor_user_id,
        "reservation_version": "ttl-usage-v2.2",
        "grant_source_reference": entitlement["source_reference"],
        "billing_account_id": entitlement["billing_account_id"],
    }
    row = db.execute(
        _INSERT_RESERVATION_SQL,
        {
            "workspace_id": workspace_id,
            "quota_key": quota_key,
            "billing_account_id": entitlement["billing_account_id"],
            "operation_key": op_key,
            "operation_reference": op_ref,
            "reservation_metadata": json.dumps(metadata, sort_keys=True, separators=(",", ":")),
            "window_start": window_start,
            "window_end": window_end,
            "requested_quantity": quantity,
            "idempotency_key": key,
            "expires_at": now + timedelta(seconds=int(ttl_seconds)),
        },
    ).mappings().one()
    return {**dict(row), "idempotent_replay": False}


def _has_valid_expired_reconciliation_hold(
    db: Session,
    *,
    workspace_id: int,
    reservation_id: str,
    reservation_expires_at: datetime,
) -> bool:
    """Return true only for a durable, pre-expiry dispatch still held for review."""
    return bool(db.execute(
        _EXPIRED_RECONCILIATION_HOLD_SQL,
        {
            "workspace_id": int(workspace_id),
            "reservation_id": str(reservation_id),
            "reservation_expires_at": reservation_expires_at,
        },
    ).scalar_one())


def _load_reservation_for_update(
    db: Session, *, workspace_id: int, reservation_id: str
) -> dict[str, Any]:
    try:
        UUID(str(reservation_id))
    except (TypeError, ValueError) as exc:
        raise UsageReservationError("invalid_reservation_id") from exc
    row = db.execute(
        _RESERVATION_FOR_UPDATE_SQL,
        {"workspace_id": workspace_id, "reservation_id": reservation_id},
    ).mappings().first()
    if not row:
        raise UsageReservationError("reservation_not_found")
    return dict(row)


def commit_quota_reservation(
    db: Session,
    *,
    workspace_id: int,
    reservation_id: str,
    committed_quantity: Decimal | int | str | None = None,
    actor_user_id: int | None = None,
    occurred_at: datetime | None = None,
    usage_occurred_at: datetime | None = None,
    allow_expired_reconciliation_hold: bool = False,
) -> dict[str, Any]:
    """Commit a reservation after the protected business operation succeeds.

    ``occurred_at`` controls the validation/finalization time; the optional
    ``usage_occurred_at`` records the evidence-confirmed time the metered
    operation actually happened. Both are checked against the reservation's
    original usage window.

    An expired reservation remains non-committable by default. The only
    exception is a human-reconciled provider dispatch whose database state is
    still ``unknown_after_send`` / ``reconciliation_hold``, whose outbox is
    ``reconciliation_required``, and whose dispatch began no later than the
    reservation expiry. The exception is opt-in and independently verified
    against the durable attempt/outbox rows here.

    For capacity windows the source resource must already exist in the same
    transaction; the service re-counts it before finalizing the reservation.
    For metered windows a single immutable usage event is inserted.
    """
    now = occurred_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("occurred_at must be timezone-aware")
    now = now.astimezone(timezone.utc)
    usage_time = usage_occurred_at or now
    if usage_time.tzinfo is None:
        raise ValueError("usage_occurred_at must be timezone-aware")
    usage_time = usage_time.astimezone(timezone.utc)
    reservation = _load_reservation_for_update(
        db, workspace_id=workspace_id, reservation_id=reservation_id
    )
    if reservation["reservation_status"] == "committed":
        # A reservation ID is the settlement identity. Replaying the same
        # settlement is idempotent, but an explicit different amount is a
        # conflicting replay and must not be silently accepted.
        stored_quantity = Decimal(str(reservation["committed_quantity"]))
        if committed_quantity is not None:
            replay_quantity = as_decimal(
                committed_quantity, field="committed_quantity"
            )
            if replay_quantity != stored_quantity:
                raise UsageReservationError("reservation_commit_replay_conflict")
        return {
            "usage_reservation_id": reservation_id,
            "reservation_status": "committed",
            "usage_event_id": reservation["committed_event_id"],
            "idempotent_replay": True,
        }
    if reservation["reservation_status"] != "reserved":
        raise UsageReservationError(f"reservation_not_open:{reservation['reservation_status']}")
    if reservation["expires_at"] <= now:
        valid_reconciliation_hold = False
        if allow_expired_reconciliation_hold:
            valid_reconciliation_hold = _has_valid_expired_reconciliation_hold(
                db,
                workspace_id=workspace_id,
                reservation_id=reservation_id,
                reservation_expires_at=reservation["expires_at"],
            )
        if not valid_reconciliation_hold:
            raise UsageReservationError("reservation_expired")
    quantity = as_decimal(
        committed_quantity if committed_quantity is not None else reservation["requested_quantity"],
        field="committed_quantity",
    )
    requested = Decimal(str(reservation["requested_quantity"]))
    if quantity <= 0 or quantity > requested:
        raise ValueError("committed_quantity must be greater than zero and not exceed requested_quantity")

    entitlement = get_entitlement_value(
        db, workspace_id=workspace_id, entitlement_key=reservation["quota_key"], expected_type="quota"
    )
    if entitlement["value_type"] == "integer" and quantity != quantity.to_integral_value():
        raise ValueError("integer quota commits require whole-number quantities")
    metadata = reservation.get("reservation_metadata") or {}
    if metadata.get("grant_source_reference") != entitlement["source_reference"]:
        raise UsageReservationError("reservation_entitlement_source_changed")
    window_type = str(entitlement["quota_window"] or "unsupported")
    if str(entitlement["billing_account_id"] or "") != str(reservation["billing_account_id"] or ""):
        raise UsageReservationError("reservation_billing_account_changed")
    current_window_start, current_window_end = _window_for(
        db,
        window_type=window_type,
        workspace_id=workspace_id,
        billing_account_id=entitlement["billing_account_id"],
        source_reference=entitlement["source_reference"],
        now=now,
        quota_key=reservation["quota_key"],
        grant_source=entitlement.get("grant_source"),
    )
    if current_window_start != reservation["window_start"] or current_window_end != reservation["window_end"]:
        raise UsageReservationError("reservation_window_is_stale")
    event_id: str | None = None
    if window_type == "capacity" or (
        window_type == "gauge" and reservation["quota_key"] == "quota.storage.bytes"
    ):
        # Retained storage is a gauge: its source registry is authoritative.
        # After the producer has written the retained row, remeasure it in
        # this transaction and finalize the reservation without fabricating a
        # metered usage event in ttl_usage_events_v2.
        used = _measure_capacity(
            db,
            workspace_id=workspace_id,
            billing_account_id=reservation["billing_account_id"],
            quota_key=reservation["quota_key"],
            now=now,
        )
        limit = as_decimal(entitlement["value"], field="quota_limit")
        if window_type == "capacity" and reservation["quota_key"] == "quota.workspaces":
            other_reserved = Decimal(str(db.execute(
                _ACCOUNT_WORKSPACE_RESERVATIONS_SQL,
                {"exclude_reservation_id": reservation_id},
            ).scalar_one() or 0))
        else:
            other_reserved = Decimal(str(db.execute(
                _ACTIVE_RESERVATIONS_EXCEPT_SQL,
                {
                    "workspace_id": workspace_id,
                    "quota_key": reservation["quota_key"],
                    "effective_at": now,
                    "window_start": reservation["window_start"],
                    "window_end": reservation["window_end"],
                    "reservation_id": reservation_id,
                    "billing_account_id": reservation["billing_account_id"],
                    "window_type": window_type,
                },
            ).scalar_one() or 0))
        if used + other_reserved > limit:
            raise QuotaExceeded(f"capacity_limit_exceeded_after_operation:{reservation['quota_key']}")
    else:
        if not (reservation["window_start"] <= usage_time < reservation["window_end"]):
            raise UsageReservationError("reservation_usage_occurrence_outside_window")
        event_key = f"reservation:{reservation_id}:commit"
        event_meta = {
            "direction": "consume",
            "source": "reservation_commit",
            "reservation_id": reservation_id,
            "actor_user_id": actor_user_id,
        }
        inserted = db.execute(
            _INSERT_USAGE_EVENT_SQL,
            {
                "workspace_id": workspace_id,
                "billing_account_id": reservation["billing_account_id"],
                "quota_key": reservation["quota_key"],
                "quantity": quantity,
                "unit_label": str(entitlement.get("unit_label") or "units"),
                "idempotency_key": event_key,
                "operation_key": reservation["operation_key"],
                "operation_reference": reservation["operation_reference"],
                "occurred_at": usage_time,
                "event_metadata": json.dumps(event_meta, sort_keys=True, separators=(",", ":")),
            },
        ).mappings().first()
        if inserted:
            event_id = str(inserted["usage_event_id"])
        else:
            existing_event = db.execute(
                _READ_USAGE_EVENT_BY_IDEMPOTENCY_SQL,
                {"workspace_id": workspace_id, "quota_key": reservation["quota_key"], "idempotency_key": event_key},
            ).mappings().first()
            if not existing_event:
                raise UsageReservationError("usage_event_idempotency_conflict")
            if (
                Decimal(str(existing_event["quantity"])) != quantity
                or existing_event["operation_key"] != reservation["operation_key"]
                or existing_event["operation_reference"] != reservation["operation_reference"]
            ):
                raise UsageReservationError("usage_event_replay_conflict")
            event_id = str(existing_event["usage_event_id"])

    updated = db.execute(
        _UPDATE_RESERVATION_FINAL_SQL,
        {
            "workspace_id": workspace_id,
            "reservation_id": reservation_id,
            "committed_quantity": quantity,
            "reservation_status": "committed",
            "finalized_at": now,
            "committed_event_id": event_id,
        },
    ).mappings().first()
    if not updated:
        raise UsageReservationError("reservation_commit_race")
    return {
        **dict(updated),
        "usage_event_id": event_id,
        "idempotent_replay": False,
    }


def release_quota_reservation(
    db: Session,
    *,
    workspace_id: int,
    reservation_id: str,
    actor_user_id: int | None = None,
    released_at: datetime | None = None,
) -> dict[str, Any]:
    now = released_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("released_at must be timezone-aware")
    now = now.astimezone(timezone.utc)
    reservation = _load_reservation_for_update(
        db, workspace_id=workspace_id, reservation_id=reservation_id
    )
    if reservation["reservation_status"] in {"released", "expired"}:
        return {
            "usage_reservation_id": reservation_id,
            "reservation_status": reservation["reservation_status"],
            "idempotent_replay": True,
        }
    if reservation["reservation_status"] != "reserved":
        raise UsageReservationError(f"reservation_not_open:{reservation['reservation_status']}")
    updated = db.execute(
        _UPDATE_RESERVATION_FINAL_SQL,
        {
            "workspace_id": workspace_id,
            "reservation_id": reservation_id,
            "committed_quantity": 0,
            "reservation_status": "released",
            "finalized_at": now,
            "committed_event_id": None,
        },
    ).mappings().first()
    if not updated:
        raise UsageReservationError("reservation_release_race")
    return {**dict(updated), "idempotent_replay": False}


def record_usage_adjustment(
    db: Session,
    *,
    workspace_id: int,
    quota_key: str,
    quantity: Decimal | int | str,
    direction: str,
    idempotency_key: str,
    operation_key: str,
    operation_reference: str | None = None,
    actor_user_id: int | None = None,
    occurred_at: datetime | None = None,
) -> dict[str, Any]:
    """Record a metered adjustment; `release` is currently reserved for gauges."""
    now = occurred_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ValueError("occurred_at must be timezone-aware")
    now = now.astimezone(timezone.utc)
    amount = as_decimal(quantity, field="usage_adjustment_quantity")
    if amount <= 0:
        raise ValueError("quantity must be greater than zero")
    if direction not in {"consume", "release"}:
        raise ValueError("direction must be consume or release")
    key = str(idempotency_key or "").strip()
    op_key = str(operation_key or "").strip()
    op_ref = str(operation_reference).strip() if operation_reference is not None else None
    if not key or len(key) > 200:
        raise ValueError("idempotency_key must be non-empty and bounded")
    if not op_key or len(op_key) > 128:
        raise ValueError("operation_key must be non-empty and bounded")
    if not op_ref or len(op_ref) > 200:
        raise ValueError("operation_reference must be non-empty and bounded for cumulative gauge events")
    entitlement = get_entitlement_value(
        db, workspace_id=workspace_id, entitlement_key=quota_key, expected_type="quota"
    )
    if entitlement["value_type"] == "integer" and amount != amount.to_integral_value():
        raise ValueError("integer quota adjustments require whole-number quantities")
    window_type = str(entitlement["quota_window"] or "unsupported")
    if window_type != "gauge":
        raise QuotaAdapterUnavailable("direct_usage_adjustments_are_only_supported_for_gauge_quotas")
    db.execute(
        _LOCK_QUOTA_SQL,
        {"lock_key": f"ttl-quota-v2:{workspace_id}:{quota_key}:gauge"},
    )
    existing = db.execute(
        _READ_USAGE_EVENT_BY_IDEMPOTENCY_SQL,
        {"workspace_id": workspace_id, "quota_key": quota_key, "idempotency_key": key},
    ).mappings().first()
    if existing:
        meta = existing["event_metadata"] or {}
        if (
            Decimal(str(existing["quantity"])) != amount
            or str(meta.get("direction", "consume")) != direction
            or existing["operation_key"] != op_key
            or existing["operation_reference"] != op_ref
        ):
            raise UsageReservationError("usage_adjustment_idempotency_conflict")
        return {"usage_event_id": str(existing["usage_event_id"]), "idempotent_replay": True}
    projection = get_quota_projection(
        db, workspace_id=workspace_id, quota_key=quota_key, effective_at=now
    )
    if direction == "release":
        operation_balance = Decimal(str(db.execute(
            _GAUGE_OPERATION_BALANCE_SQL,
            {
                "workspace_id": workspace_id,
                "quota_key": quota_key,
                "operation_key": op_key,
                "operation_reference": op_ref,
            },
        ).scalar_one() or 0))
        if operation_balance < 0 or amount > operation_balance:
            raise UsageReservationError("usage_release_exceeds_operation_balance")
    if direction == "consume" and amount > projection.remaining:
        raise QuotaExceeded(f"quota_exceeded:{quota_key}")
    inserted = db.execute(
        _INSERT_USAGE_EVENT_SQL,
        {
            "workspace_id": workspace_id,
            "billing_account_id": entitlement["billing_account_id"],
            "quota_key": quota_key,
            "quantity": amount,
            "unit_label": str(entitlement.get("unit_label") or "bytes"),
            "idempotency_key": key,
            "operation_key": op_key,
            "operation_reference": op_ref,
            "occurred_at": now,
            "event_metadata": json.dumps({
                "direction": direction,
                "source": "usage_adjustment",
                "actor_user_id": actor_user_id,
            }, sort_keys=True, separators=(",", ":")),
        },
    ).mappings().one()
    return {"usage_event_id": str(inserted["usage_event_id"]), "idempotent_replay": False}
