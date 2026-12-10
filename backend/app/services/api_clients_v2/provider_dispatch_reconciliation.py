"""Human-governed reconciliation for uncertain provider dispatch attempts.

An attempt in ``unknown_after_send`` is never retried or released automatically.
This operation requires an authenticated internal user, an exact workspace RLS
scope, an opaque evidence reference and a reason. It resolves the held quota
reservation and the outbox state atomically with an append-only reconciliation
event. A confirmed-not-sent outbox is dead-lettered; it is not automatically
made sendable again.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.rls_context import context_values
from app.services.api_clients_v2.provider_dispatch_lifecycle import (
    ProviderDispatchError,
    ProviderDispatchIntegrityError,
    ProviderDispatchTransitionError,
)
from app.services.entitlements_v2.usage import (
    commit_quota_reservation,
    release_quota_reservation,
)

_RECONCILIATION_REFERENCE_RE = re.compile(r"^[A-Z0-9][A-Z0-9._:-]{7,127}$")
_EMAIL_RE = re.compile(r"(?i)\b[^\s@]+@[^\s@]+\.[^\s@]+\b")
_URL_RE = re.compile(r"(?i)\bhttps?://")


class ProviderDispatchReconciliationError(ProviderDispatchError):
    """A governed reconciliation request is invalid or conflicts with state."""


class ProviderDispatchReconciliationNotFound(ProviderDispatchError):
    """The requested attempt is not visible in the authenticated workspace."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _validated_request(
    *,
    workspace_id: int,
    actor_user_id: int,
    outcome: str,
    evidence_reference: str,
    reason: str,
    provider_sent_at: datetime | None,
    provider_status_code: int | None,
    context: dict[str, str],
) -> tuple[Literal["confirmed_sent", "confirmed_not_sent"], str, str, datetime | None]:
    if isinstance(workspace_id, bool) or int(workspace_id) < 1:
        raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_workspace_invalid")
    if isinstance(actor_user_id, bool) or int(actor_user_id) < 1:
        raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_actor_invalid")

    # The capability and route-policy dependencies authorize the operation;
    # this second boundary binds the submitted actor to the verified RLS scope.
    if context.get("workspace_id") != str(int(workspace_id)):
        raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_workspace_scope_mismatch")
    if context.get("user_id") != str(int(actor_user_id)) or context.get("api_client_id"):
        raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_requires_internal_user")

    normalized_outcome = str(outcome or "").strip().lower()
    if normalized_outcome not in {"confirmed_sent", "confirmed_not_sent"}:
        raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_outcome_invalid")

    normalized_reference = str(evidence_reference or "").strip().upper()
    if not _RECONCILIATION_REFERENCE_RE.fullmatch(normalized_reference):
        raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_evidence_reference_invalid")

    normalized_reason = str(reason or "").strip()
    if not normalized_reason or len(normalized_reason) > 2000:
        raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_reason_invalid")
    if _EMAIL_RE.search(normalized_reason) or _URL_RE.search(normalized_reason):
        raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_reason_must_not_contain_contact_or_url_data")

    if normalized_outcome == "confirmed_sent":
        if not isinstance(provider_sent_at, datetime) or provider_sent_at.tzinfo is None:
            raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_sent_timestamp_required")
        provider_sent_at = provider_sent_at.astimezone(timezone.utc)
        if provider_status_code is not None and (
            isinstance(provider_status_code, bool)
            or not 100 <= int(provider_status_code) <= 599
        ):
            raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_provider_status_invalid")
    else:
        if provider_sent_at is not None or provider_status_code is not None:
            raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_not_sent_must_not_include_provider_response")

    return normalized_outcome, normalized_reference, normalized_reason, provider_sent_at


_LOAD_RECONCILIATION_STATE_SQL = text(
    "/* b2_07_dispatch_reconciliation:load_for_update */ "
    "SELECT a.dispatch_attempt_id::text AS dispatch_attempt_id, "
    "a.outbox_event_id::text AS outbox_event_id, a.attempt_number, "
    "a.attempt_status, a.metering_status, "
    "a.usage_reservation_id::text AS usage_reservation_id, "
    "a.usage_event_id::text AS usage_event_id, a.dispatch_started_at, "
    "a.provider_sent_at, a.provider_status_code, o.dispatch_status "
    "FROM public.ttl_external_dispatch_attempts_v2 a "
    "JOIN public.ttl_external_dispatch_outbox_v2 o "
    "ON o.workspace_id = a.workspace_id AND o.outbox_event_id = a.outbox_event_id "
    "WHERE a.workspace_id = :workspace_id "
    "AND a.dispatch_attempt_id = CAST(:attempt_id AS uuid) "
    "FOR UPDATE OF a, o"
)

_LOAD_RECONCILIATION_EVENT_SQL = text(
    "/* b2_07_dispatch_reconciliation:load_event */ "
    "SELECT event_type, reconciliation_outcome, evidence_reference, actor_reference, event_metadata "
    "FROM public.ttl_external_dispatch_attempt_events_v2 "
    "WHERE workspace_id = :workspace_id "
    "AND dispatch_attempt_id = CAST(:attempt_id AS uuid) "
    "AND event_type IN ('reconciled_sent','reconciled_not_sent') "
    "ORDER BY occurred_at DESC LIMIT 1"
)

_UPDATE_RECONCILED_SENT_ATTEMPT_SQL = text(
    "/* b2_07_dispatch_reconciliation:attempt_sent */ "
    "UPDATE public.ttl_external_dispatch_attempts_v2 "
    "SET attempt_status = 'reconciled_sent', metering_status = 'committed', "
    "usage_event_id = CAST(:usage_event_id AS uuid), provider_sent_at = :provider_sent_at, "
    "provider_status_code = :provider_status_code, completed_at = :now, updated_at = :now "
    "WHERE workspace_id = :workspace_id "
    "AND dispatch_attempt_id = CAST(:attempt_id AS uuid) "
    "AND attempt_status = 'unknown_after_send' "
    "AND metering_status = 'reconciliation_hold' "
    "AND usage_reservation_id = CAST(:reservation_id AS uuid) "
    "RETURNING dispatch_attempt_id::text AS dispatch_attempt_id"
)

_UPDATE_RECONCILED_NOT_SENT_ATTEMPT_SQL = text(
    "/* b2_07_dispatch_reconciliation:attempt_not_sent */ "
    "UPDATE public.ttl_external_dispatch_attempts_v2 "
    "SET attempt_status = 'reconciled_not_sent', metering_status = 'released', "
    "completed_at = :now, updated_at = :now "
    "WHERE workspace_id = :workspace_id "
    "AND dispatch_attempt_id = CAST(:attempt_id AS uuid) "
    "AND attempt_status = 'unknown_after_send' "
    "AND metering_status = 'reconciliation_hold' "
    "AND usage_reservation_id = CAST(:reservation_id AS uuid) "
    "RETURNING dispatch_attempt_id::text AS dispatch_attempt_id"
)

_UPDATE_RECONCILED_SENT_OUTBOX_SQL = text(
    "/* b2_07_dispatch_reconciliation:outbox_sent */ "
    "UPDATE public.ttl_external_dispatch_outbox_v2 "
    "SET dispatch_status = 'completed', completed_at = :now, updated_at = :now "
    "WHERE workspace_id = :workspace_id "
    "AND outbox_event_id = CAST(:outbox_id AS uuid) "
    "AND dispatch_status = 'reconciliation_required' "
    "RETURNING outbox_event_id::text AS outbox_event_id"
)

_UPDATE_RECONCILED_NOT_SENT_OUTBOX_SQL = text(
    "/* b2_07_dispatch_reconciliation:outbox_not_sent */ "
    "UPDATE public.ttl_external_dispatch_outbox_v2 "
    "SET dispatch_status = 'dead_letter', completed_at = :now, updated_at = :now "
    "WHERE workspace_id = :workspace_id "
    "AND outbox_event_id = CAST(:outbox_id AS uuid) "
    "AND dispatch_status = 'reconciliation_required' "
    "RETURNING outbox_event_id::text AS outbox_event_id"
)

_INSERT_RECONCILIATION_EVENT_SQL = text(
    "/* b2_07_dispatch_reconciliation:insert_event */ "
    "INSERT INTO public.ttl_external_dispatch_attempt_events_v2 ("
    "dispatch_attempt_event_id, workspace_id, dispatch_attempt_id, event_type, "
    "event_identity, reconciliation_outcome, evidence_reference, actor_type, "
    "actor_reference, event_metadata, occurred_at) "
    "VALUES (gen_random_uuid(), :workspace_id, CAST(:attempt_id AS uuid), :event_type, "
    ":event_identity, :reconciliation_outcome, :evidence_reference, 'user', "
    ":actor_reference, CAST(:event_metadata AS jsonb), :now) "
    "RETURNING dispatch_attempt_event_id::text AS dispatch_attempt_event_id"
)


def reconcile_provider_dispatch_attempt(
    db: Session,
    *,
    workspace_id: int,
    dispatch_attempt_id: UUID | str,
    actor_user_id: int,
    outcome: Literal["confirmed_sent", "confirmed_not_sent"],
    evidence_reference: str,
    reason: str,
    provider_sent_at: datetime | None = None,
    provider_status_code: int | None = None,
) -> dict[str, Any]:
    """Resolve one held attempt using a human-reviewed evidence reference.

    This function never retries the provider call. Confirmed-not-sent outcomes
    release the reservation and dead-letter the outbox, leaving any retry to a
    separate explicit operator decision and a distinct new attempt.
    """
    try:
        attempt_uuid = UUID(str(dispatch_attempt_id))
    except (TypeError, ValueError) as exc:
        raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_attempt_id_invalid") from exc

    normalized = _validated_request(
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        outcome=outcome,
        evidence_reference=evidence_reference,
        reason=reason,
        provider_sent_at=provider_sent_at,
        provider_status_code=provider_status_code,
        context=context_values(db),
    )
    normalized_outcome, evidence_ref, normalized_reason, sent_at = normalized

    try:
        row = db.execute(
            _LOAD_RECONCILIATION_STATE_SQL,
            {"workspace_id": int(workspace_id), "attempt_id": str(attempt_uuid)},
        ).mappings().first()
        if row is None:
            raise ProviderDispatchReconciliationNotFound("provider_dispatch_attempt_not_found")

        expected_event = "reconciled_sent" if normalized_outcome == "confirmed_sent" else "reconciled_not_sent"
        if row.get("attempt_status") in {"reconciled_sent", "reconciled_not_sent"}:
            existing = db.execute(
                _LOAD_RECONCILIATION_EVENT_SQL,
                {"workspace_id": int(workspace_id), "attempt_id": str(attempt_uuid)},
            ).mappings().first()
            if (
                existing
                and existing.get("event_type") == expected_event
                and existing.get("reconciliation_outcome") == normalized_outcome
                and existing.get("evidence_reference") == evidence_ref
                and str(existing.get("actor_reference") or "") == str(actor_user_id)
            ):
                return {
                    "dispatch_attempt_id": str(attempt_uuid),
                    "attempt_status": row.get("attempt_status"),
                    "metering_status": row.get("metering_status"),
                    "dispatch_status": row.get("dispatch_status"),
                    "reconciliation_outcome": normalized_outcome,
                    "idempotent_replay": True,
                }
            raise ProviderDispatchReconciliationError("provider_dispatch_attempt_already_reconciled_differently")

        if row.get("attempt_status") != "unknown_after_send" or row.get("metering_status") != "reconciliation_hold":
            raise ProviderDispatchReconciliationError("provider_dispatch_attempt_not_held_for_reconciliation")
        if row.get("dispatch_status") != "reconciliation_required":
            raise ProviderDispatchIntegrityError("provider_dispatch_reconciliation_outbox_state_mismatch")

        reservation_id = str(row.get("usage_reservation_id") or "")
        if not reservation_id:
            raise ProviderDispatchIntegrityError("provider_dispatch_reconciliation_reservation_missing")
        now = _utcnow()

        if normalized_outcome == "confirmed_sent":
            started_at = row.get("dispatch_started_at")
            if not isinstance(started_at, datetime) or started_at.tzinfo is None:
                raise ProviderDispatchIntegrityError("provider_dispatch_reconciliation_dispatch_started_at_missing")
            if sent_at is None or sent_at < started_at.astimezone(timezone.utc) or sent_at > now:
                raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_sent_timestamp_outside_attempt_window")

            committed = commit_quota_reservation(
                db,
                workspace_id=int(workspace_id),
                reservation_id=reservation_id,
                actor_user_id=int(actor_user_id),
                # Validate/finalize using the real reconciliation time, while
                # attributing metered usage to the evidence-confirmed send time.
                occurred_at=now,
                usage_occurred_at=sent_at,
                # The usage service independently verifies the durable
                # unknown-after-send hold and pre-expiry dispatch start.
                allow_expired_reconciliation_hold=True,
            )
            usage_event_id = str(committed.get("usage_event_id") or "")
            if not usage_event_id:
                raise ProviderDispatchIntegrityError("provider_dispatch_reconciliation_usage_event_missing")

            attempt = db.execute(
                _UPDATE_RECONCILED_SENT_ATTEMPT_SQL,
                {
                    "workspace_id": int(workspace_id),
                    "attempt_id": str(attempt_uuid),
                    "reservation_id": reservation_id,
                    "usage_event_id": usage_event_id,
                    "provider_sent_at": sent_at,
                    "provider_status_code": provider_status_code,
                    "now": now,
                },
            ).mappings().first()
            if attempt is None:
                raise ProviderDispatchTransitionError("provider_dispatch_reconciliation_attempt_update_failed")
            outbox = db.execute(
                _UPDATE_RECONCILED_SENT_OUTBOX_SQL,
                {"workspace_id": int(workspace_id), "outbox_id": row["outbox_event_id"], "now": now},
            ).mappings().first()
            if outbox is None:
                raise ProviderDispatchTransitionError("provider_dispatch_reconciliation_outbox_update_failed")
        else:
            released = release_quota_reservation(
                db,
                workspace_id=int(workspace_id),
                reservation_id=reservation_id,
                actor_user_id=int(actor_user_id),
                released_at=now,
            )
            if released.get("reservation_status") != "released":
                raise ProviderDispatchIntegrityError("provider_dispatch_reconciliation_reservation_not_released")
            attempt = db.execute(
                _UPDATE_RECONCILED_NOT_SENT_ATTEMPT_SQL,
                {
                    "workspace_id": int(workspace_id),
                    "attempt_id": str(attempt_uuid),
                    "reservation_id": reservation_id,
                    "now": now,
                },
            ).mappings().first()
            if attempt is None:
                raise ProviderDispatchTransitionError("provider_dispatch_reconciliation_attempt_update_failed")
            outbox = db.execute(
                _UPDATE_RECONCILED_NOT_SENT_OUTBOX_SQL,
                {"workspace_id": int(workspace_id), "outbox_id": row["outbox_event_id"], "now": now},
            ).mappings().first()
            if outbox is None:
                raise ProviderDispatchTransitionError("provider_dispatch_reconciliation_outbox_update_failed")

        event_metadata = json.dumps(
            {
                "reason": normalized_reason,
                "attempt_number": int(row.get("attempt_number") or 0),
                "provider_status_code": provider_status_code if normalized_outcome == "confirmed_sent" else None,
                "provider_sent_at": sent_at.isoformat() if sent_at else None,
            },
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        event = db.execute(
            _INSERT_RECONCILIATION_EVENT_SQL,
            {
                "workspace_id": int(workspace_id),
                "attempt_id": str(attempt_uuid),
                "event_type": expected_event,
                "event_identity": f"{attempt_uuid}:{expected_event}",
                "reconciliation_outcome": normalized_outcome,
                "evidence_reference": evidence_ref,
                "actor_reference": str(actor_user_id),
                "event_metadata": event_metadata,
                "now": now,
            },
        ).mappings().first()
        if event is None:
            raise ProviderDispatchIntegrityError("provider_dispatch_reconciliation_event_missing")

        db.commit()
        return {
            "dispatch_attempt_id": str(attempt_uuid),
            "attempt_status": expected_event,
            "metering_status": "committed" if normalized_outcome == "confirmed_sent" else "released",
            "dispatch_status": "completed" if normalized_outcome == "confirmed_sent" else "dead_letter",
            "reconciliation_outcome": normalized_outcome,
            "evidence_reference": evidence_ref,
            "idempotent_replay": False,
        }
    except (ProviderDispatchReconciliationError, ProviderDispatchReconciliationNotFound,
            ProviderDispatchIntegrityError, ProviderDispatchTransitionError):
        db.rollback()
        raise
    except SQLAlchemyError as exc:
        db.rollback()
        raise ProviderDispatchReconciliationError("provider_dispatch_reconciliation_database_failure") from exc
    except Exception:
        db.rollback()
        raise


__all__ = [
    "ProviderDispatchReconciliationError",
    "ProviderDispatchReconciliationNotFound",
    "reconcile_provider_dispatch_attempt",
]
