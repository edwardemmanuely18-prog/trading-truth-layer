"""DG-07 source-specific record-level retention evaluation.

This service reads only the exact workspace root records approved by DG-04A,
then resolves a policy-specific authoritative start event. It appends an
immutable evaluation and updates a current projection. It never acquires,
releases, overrides or evaluates legal holds and never archives or disposes data.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .source_acquisition import (
    DataGovernanceSourceContextError,
    get_workspace_source_record_page,
)
from .legal_holds import active_hold_matches
from .retention_events import (
    get_retention_start_event_spec,
    validate_retention_start_event,
)


class RetentionEvaluationNotFound(LookupError):
    """No active, authorized retention policy exists for the requested family."""


class RetentionEvaluationConflict(RuntimeError):
    """The source contract or active policy state is not safe to evaluate."""


def _jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if hasattr(value, "isoformat"):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _sha256(value: Any) -> str:
    canonical = json.dumps(
        _jsonable(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _metadata(record: dict[str, Any]) -> dict[str, Any]:
    value = record.get("record_metadata")
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError):
            return {}
    return dict(value) if isinstance(value, dict) else {}


def _parse_instant(value: Any, database_timezone: str) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str):
        candidate = value.strip()
        if not candidate:
            return None
        try:
            parsed = datetime.fromisoformat(candidate.replace("Z", "+00:00"))
        except ValueError as exc:
            raise ValueError("The source timestamp is not a valid ISO-8601 instant.") from exc
    else:
        raise ValueError("The source timestamp type is not supported.")

    if parsed.tzinfo is None or parsed.utcoffset() is None:
        try:
            parsed = parsed.replace(tzinfo=ZoneInfo(database_timezone))
        except ZoneInfoNotFoundError as exc:
            raise ValueError("The database timezone cannot safely normalize this source timestamp.") from exc
    return parsed.astimezone(timezone.utc)


def _resolve_direct_start(
    *,
    record_type_code: str,
    source_relation: str,
    metadata: dict[str, Any],
    spec: dict[str, Any],
    database_timezone: str,
) -> tuple[datetime | None, str, str]:
    guard = str(spec.get("guard") or "")
    fields = spec.get("timestamp_fields") or {}
    field = fields.get(source_relation)
    if not isinstance(field, str):
        return None, "INVALID_SOURCE_EVENT", "The approved event contract has no timestamp binding for this source relation."

    raw = metadata.get(field)
    if guard == "CLAIM_TERMINAL":
        terminal = metadata.get("terminal")
        if terminal is not True and raw is not None:
            return None, "INVALID_SOURCE_EVENT", "A claim lock timestamp is present while the source claim is not terminal."
        if terminal is True and raw is None:
            return None, "INVALID_SOURCE_EVENT", "The source claim is terminal but has no immutable lock timestamp."
        if terminal is not True:
            return None, "AWAITING_START_EVENT", "The claim has not reached its terminal locked state."
    elif guard == "TRADE_CLOSED":
        if raw is None:
            return None, "AWAITING_START_EVENT", "The trading record remains open; no source close timestamp is present."
    elif guard == "MEMBERSHIP_REVOKED":
        status = str(metadata.get("membership_status") or "").strip().upper()
        if status in {"ACTIVE", "SUSPENDED"}:
            # An active membership may retain a historical revoked_at after an
            # invitation restore. Reactivation supersedes that prior closure.
            return None, "AWAITING_START_EVENT", "The membership is currently active or suspended; historical revocation does not start retention for the present relationship."
        if status != "REVOKED":
            return None, "INVALID_SOURCE_EVENT", "The membership status is not a recognized active, suspended or revoked lifecycle state."
        if raw is None:
            return None, "INVALID_SOURCE_EVENT", "Membership is marked revoked but the authoritative revocation timestamp is missing."
    elif guard == "PRESERVATION_RELEASED":
        status = str(metadata.get("record_status") or "").strip().upper()
        if status == "RELEASED" and raw is None:
            return None, "INVALID_SOURCE_EVENT", "The IIS preservation record is marked released but has no release timestamp."
        if status != "RELEASED" and raw is not None:
            return None, "INVALID_SOURCE_EVENT", "A release timestamp conflicts with the IIS preservation record status."
        if status != "RELEASED":
            return None, "AWAITING_START_EVENT", "The IIS preservation instruction has not been released."
    elif guard:
        return None, "INVALID_SOURCE_EVENT", f"Unsupported source guard: {guard}."

    if raw is None:
        return None, "AWAITING_START_EVENT", "The configured authoritative source event has not occurred."
    try:
        instant = _parse_instant(raw, database_timezone)
    except ValueError as exc:
        return None, "INVALID_SOURCE_EVENT", str(exc)
    if instant is None:
        return None, "AWAITING_START_EVENT", "The configured authoritative source event has not occurred."
    return instant, "START_EVENT_VERIFIED", f"Resolved from {source_relation}.{field}."


def _resolve_case_closed_start(
    db: Session,
    *,
    workspace_id: int,
    record: dict[str, Any],
    metadata: dict[str, Any],
    database_timezone: str,
) -> tuple[datetime | None, str, str, str | None, str | None]:
    """Resolve a closure only from the hash-chained IIS case lifecycle ledger."""
    investigation_id = str(metadata.get("investigation_id") or "").strip()
    case_status = str(metadata.get("status") or "").strip().upper()
    if not investigation_id:
        return None, "INVALID_SOURCE_EVENT", "The investigation case identity is unavailable.", None, None

    from app.services.investigation_center_v2.domain.case_closure import CLOSED_CASE_STATUSES, verify_lifecycle_chain

    latest = db.execute(text("""
        SELECT case_event.event_sequence AS case_event_sequence,
               case_event.event_id AS case_event_id,
               case_event.event_type AS case_event_type,
               case_event.event_hash AS case_event_hash,
               lifecycle_event.lifecycle_id, lifecycle_event.lifecycle_type,
               lifecycle_event.event_type, lifecycle_event.lifecycle_event_id,
               lifecycle_event.event_sequence AS lifecycle_event_sequence,
               lifecycle_event.case_event_id AS lifecycle_case_event_id,
               lifecycle_event.case_event_hash AS lifecycle_case_event_hash,
               lifecycle_event.event_sha256, lifecycle_event.created_at
        FROM public.ttl_investigation_events_v2 AS case_event
        LEFT JOIN public.ttl_iis_case_lifecycle_events_v2 AS lifecycle_event
          ON lifecycle_event.workspace_id=case_event.workspace_id
         AND lifecycle_event.investigation_id=case_event.investigation_id
         AND lifecycle_event.case_event_id=case_event.event_id
        WHERE case_event.workspace_id=:workspace_id
          AND case_event.investigation_id=:investigation_id
          AND case_event.aggregate_type='CASE'
          AND case_event.aggregate_id=:investigation_id
          AND case_event.event_type IN ('INVESTIGATION_CASE_CLOSED','INVESTIGATION_CASE_REOPENED')
        ORDER BY case_event.event_sequence DESC
        LIMIT 1
    """), {"workspace_id": int(workspace_id), "investigation_id": investigation_id}).mappings().first()

    if latest is None:
        if case_status in CLOSED_CASE_STATUSES:
            return None, "INVALID_SOURCE_EVENT", "The case is in a closed status but no authoritative closure lifecycle event exists.", None, None
        return None, "AWAITING_START_EVENT", "No approved CASE_CLOSED lifecycle event exists for this case.", None, None

    latest = dict(latest)
    expected_lifecycle_type = "CLOSURE" if latest.get("case_event_type") == "INVESTIGATION_CASE_CLOSED" else "REOPENING"
    if (
        latest.get("lifecycle_event_id") is None
        or latest.get("lifecycle_id") is None
        or latest.get("lifecycle_type") != expected_lifecycle_type
        or str(latest.get("lifecycle_case_event_id") or "") != str(latest.get("case_event_id") or "")
        or str(latest.get("lifecycle_case_event_hash") or "").strip().lower()
           != str(latest.get("case_event_hash") or "").strip().lower()
    ):
        return None, "INVALID_SOURCE_EVENT", "The latest case closure/reopening event has no matching IIS lifecycle ledger record.", str(latest.get("case_event_id") or ""), str(latest.get("case_event_hash") or "")
    # Every latest closure or reopening transition is checked against its own
    # append-only lifecycle hash chain before it is allowed to start or cancel
    # retention.
    events = db.execute(text("""
        SELECT lifecycle_id, event_sequence, event_type, event_payload_json,
               event_sha256, previous_event_sha256, actor_user_id, actor_assignment_id
        FROM public.ttl_iis_case_lifecycle_events_v2
        WHERE workspace_id=:workspace_id
          AND investigation_id=:investigation_id
          AND lifecycle_id=:lifecycle_id
        ORDER BY event_sequence
    """), {
        "workspace_id": int(workspace_id),
        "investigation_id": investigation_id,
        "lifecycle_id": str(latest["lifecycle_id"]),
    }).mappings().all()
    try:
        verification = verify_lifecycle_chain([dict(item) for item in events])
    except Exception as exc:
        return None, "INVALID_SOURCE_EVENT", f"The IIS closure/reopening lifecycle hash chain failed verification: {exc}", str(latest["lifecycle_event_id"]), str(latest["event_sha256"])
    if (
        not verification.get("verified")
        or str(verification.get("head_sha256") or "").lower() != str(latest.get("event_sha256") or "").lower()
        or int(verification.get("event_count") or 0) != int(latest.get("lifecycle_event_sequence") or 0)
    ):
        return None, "INVALID_SOURCE_EVENT", "The IIS closure/reopening lifecycle hash chain head or sequence does not match the latest event.", str(latest["lifecycle_event_id"]), str(latest["event_sha256"])

    # IIS writes every lifecycle transition to the general case event ledger too.
    # Verify the exact event ID/hash cross-reference and payload before trusting
    # a close or reopen event as retention authority.
    case_event = db.execute(text("""
        SELECT event_id, event_type, event_hash, payload_json, event_sequence
        FROM public.ttl_investigation_events_v2
        WHERE workspace_id=:workspace_id
          AND aggregate_type='CASE'
          AND aggregate_id=:investigation_id
          AND investigation_id=:investigation_id
          AND event_id=:case_event_id
    """), {
        "workspace_id": int(workspace_id),
        "investigation_id": investigation_id,
        "case_event_id": str(latest["case_event_id"]),
    }).mappings().first()
    if case_event is None:
        return None, "INVALID_SOURCE_EVENT", "The IIS lifecycle event has no matching case-event ledger entry.", str(latest["case_event_id"]), str(latest["case_event_hash"])
    case_event = dict(case_event)
    payload = case_event.get("payload_json") or {}
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except (TypeError, ValueError):
            payload = None
    if not isinstance(payload, dict):
        return None, "INVALID_SOURCE_EVENT", "The linked case-event payload is not a JSON object.", str(latest["case_event_id"]), str(latest["case_event_hash"])
    try:
        case_event_sequence = int(case_event.get("event_sequence") or 0)
        lifecycle_payload_sequence = int(payload.get("event_sequence") or 0)
        expected_case_sequence = int(latest.get("case_event_sequence") or 0)
        expected_lifecycle_sequence = int(latest.get("lifecycle_event_sequence") or 0)
    except (TypeError, ValueError):
        return None, "INVALID_SOURCE_EVENT", "The IIS lifecycle sequence metadata is invalid.", str(latest["case_event_id"]), str(latest["case_event_hash"])
    if (
        str(case_event.get("event_type") or "") != f"INVESTIGATION_{latest['event_type']}"
        or str(case_event.get("event_hash") or "").strip().lower() != str(latest.get("case_event_hash") or "").strip().lower()
        or case_event_sequence != expected_case_sequence
        or str(payload.get("lifecycle_id") or "") != str(latest["lifecycle_id"])
        or str(payload.get("lifecycle_type") or "") != str(latest["lifecycle_type"])
        or lifecycle_payload_sequence != expected_lifecycle_sequence
        or str(payload.get("lifecycle_event_id") or "") != str(latest["lifecycle_event_id"])
        or str(payload.get("lifecycle_event_sha256") or "").strip().lower() != str(latest.get("event_sha256") or "").strip().lower()
        or str(payload.get("event_type") or "") != str(latest["event_type"])
    ):
        return None, "INVALID_SOURCE_EVENT", "The IIS lifecycle event does not match its general case-event ledger reference.", str(latest["case_event_id"]), str(latest["case_event_hash"])

    if latest["event_type"] != "CASE_CLOSED":
        if case_status in CLOSED_CASE_STATUSES:
            return None, "INVALID_SOURCE_EVENT", "The case status is closed but its latest lifecycle event is not CASE_CLOSED.", str(latest["lifecycle_event_id"]), str(latest["event_sha256"])
        return None, "AWAITING_START_EVENT", "A later CASE_REOPENED lifecycle event supersedes the earlier closure.", str(latest["case_event_id"]), str(latest["event_sha256"])

    if case_status not in CLOSED_CASE_STATUSES:
        return None, "INVALID_SOURCE_EVENT", "The latest lifecycle event is CASE_CLOSED but the current case status is not closed.", str(latest["lifecycle_event_id"]), str(latest["event_sha256"])

    try:
        instant = _parse_instant(latest["created_at"], database_timezone)
    except ValueError as exc:
        return None, "INVALID_SOURCE_EVENT", str(exc), str(latest["lifecycle_event_id"]), str(latest["event_sha256"])
    if instant is None:
        return None, "INVALID_SOURCE_EVENT", "The verified CASE_CLOSED event has no creation timestamp.", str(latest["lifecycle_event_id"]), str(latest["event_sha256"])
    event_hash = str(latest.get("event_sha256") or "").strip().lower()
    case_hash = str(latest.get("case_event_hash") or "").strip().lower()
    if len(event_hash) != 64 or len(case_hash) != 64:
        return None, "INVALID_SOURCE_EVENT", "The IIS closure event is missing its event or case-event integrity hash.", str(latest["lifecycle_event_id"]), event_hash or None
    return instant, "START_EVENT_VERIFIED", "Resolved from the verified IIS CASE_CLOSED lifecycle event.", str(latest["case_event_id"]), event_hash


def _status_for_policy(
    *,
    retention_mode: str,
    retention_period_days: int | None,
    start_at: datetime | None,
    source_status: str,
    evaluated_at: datetime,
) -> tuple[str, datetime | None, str, str]:
    if source_status == "INVALID_SOURCE_EVENT":
        return "INVALID_SOURCE_EVENT", None, "SOURCE_EVENT_INVALID", "The authoritative source event failed its family-specific validation."
    if start_at is None:
        return "AWAITING_START_EVENT", None, "START_EVENT_PENDING", "Retention has not started because the configured source event has not yet occurred."
    if start_at > evaluated_at:
        return "INVALID_SOURCE_EVENT", None, "SOURCE_EVENT_IN_FUTURE", "The source event timestamp is later than the database evaluation time."
    if retention_mode == "INDEFINITE":
        return "RETAINED_INDEFINITE", None, "INDEFINITE_RETENTION", "The active policy requires indefinite retention; no expiry is calculated."
    if retention_mode == "REVIEW_REQUIRED":
        return "REVIEW_REQUIRED", None, "REVIEW_REQUIRED", "The active policy requires a governed review; no automatic expiry or disposition is authorized."
    if retention_mode != "FIXED_PERIOD" or retention_period_days is None or not 1 <= int(retention_period_days) <= 36500:
        return "INVALID_SOURCE_EVENT", None, "POLICY_CONFIGURATION_INVALID", "The active policy mode or duration is invalid."
    expires_at = start_at + timedelta(days=int(retention_period_days))
    if evaluated_at >= expires_at:
        return "EXPIRY_REACHED", expires_at, "RETENTION_PERIOD_ELAPSED", "The configured period has elapsed. Expiry is informational and does not authorize archival or disposition."
    return "RETENTION_ACTIVE", expires_at, "RETENTION_IN_FORCE", "The configured retention period remains in force."


def evaluate_workspace_retention_records(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    record_type_code: str,
    page_size: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Evaluate one bounded DG-04A root-record page under the active DG-05 policy."""
    if isinstance(workspace_id, bool) or int(workspace_id) <= 0:
        raise ValueError("workspace_id must be a positive integer.")
    if isinstance(actor_user_id, bool) or int(actor_user_id) <= 0:
        raise ValueError("actor_user_id must be a positive integer.")
    code = str(record_type_code or "").strip().upper()
    if not code:
        raise ValueError("record_type_code is required.")
    if isinstance(page_size, bool) or not 1 <= int(page_size) <= 100:
        raise ValueError("page_size must be between 1 and 100.")
    if isinstance(offset, bool) or not 0 <= int(offset) <= 100000:
        raise ValueError("offset must be between 0 and 100000.")

    policy = db.execute(text("""
        SELECT current_policy.workspace_id, current_policy.record_type_code,
               current_policy.policy_id, current_policy.policy_version_id,
               current_policy.version_number, current_policy.activation_event_id,
               current_policy.activated_by_user_id, current_policy.activated_at,
               version.retention_mode, version.retention_period_days,
               version.retention_start_event, version.effective_from,
               activation.decision_id, activation.submission_id,
               decision.decision_code, decision.decided_by_user_id
        FROM public.ttl_dg_retention_policy_current_v2 AS current_policy
        JOIN public.ttl_dg_retention_policy_activation_events_v2 AS activation
          ON activation.workspace_id=current_policy.workspace_id
         AND activation.record_type_code=current_policy.record_type_code
         AND activation.policy_id=current_policy.policy_id
         AND activation.activation_event_id=current_policy.activation_event_id
         AND activation.policy_version_id=current_policy.policy_version_id
         AND activation.version_number=current_policy.version_number
         AND activation.activated_by_user_id=current_policy.activated_by_user_id
        JOIN public.ttl_dg_record_catalogue_v2 AS catalogue
          ON catalogue.record_type_code=current_policy.record_type_code
         AND catalogue.scope_kind='WORKSPACE'
         AND catalogue.is_active IS TRUE
        JOIN public.ttl_dg_retention_policy_versions_v2 AS version
          ON version.workspace_id=current_policy.workspace_id
         AND version.policy_id=current_policy.policy_id
         AND version.policy_version_id=current_policy.policy_version_id
         AND version.version_number=current_policy.version_number
        JOIN public.ttl_dg_retention_policy_decisions_v2 AS decision
          ON decision.workspace_id=activation.workspace_id
         AND decision.policy_id=activation.policy_id
         AND decision.submission_id=activation.submission_id
         AND decision.decision_id=activation.decision_id
         AND decision.decision_code=activation.decision_code
        WHERE current_policy.workspace_id=:workspace_id
          AND current_policy.record_type_code=:record_type_code
          AND decision.decision_code='APPROVED'
          AND activation.activated_at <= clock_timestamp()
          AND (catalogue.effective_from IS NULL OR catalogue.effective_from <= clock_timestamp())
          AND (catalogue.effective_until IS NULL OR clock_timestamp() < catalogue.effective_until)
          AND (version.effective_from IS NULL OR version.effective_from <= clock_timestamp())
        FOR SHARE OF current_policy, activation, version, decision
    """), {"workspace_id": int(workspace_id), "record_type_code": code}).mappings().first()
    if policy is None:
        raise RetentionEvaluationNotFound("No currently active and independently approved retention policy exists for this record family.")
    policy = dict(policy)
    try:
        validate_retention_start_event(code, str(policy["retention_start_event"]))
    except ValueError as exc:
        raise RetentionEvaluationConflict(str(exc)) from exc

    source = get_workspace_source_record_page(
        db,
        workspace_id=int(workspace_id),
        record_type_code=code,
        page_size=int(page_size),
        offset=int(offset),
    )
    if source.get("source_acquisition_status") != "ROOT_METADATA_ACQUIRED":
        return {
            "schema_version": "1.0",
            "workspace_id": int(workspace_id),
            "record_type_code": code,
            "policy_id": str(policy["policy_id"]),
            "policy_version_id": str(policy["policy_version_id"]),
            "source_acquisition_status": source.get("source_acquisition_status"),
            "records_evaluated": 0,
            "status_counts": {},
            "records": [],
            "page": source.get("page"),
            "deferred_reason": source.get("deferred_reason"),
            "automatic_disposition_enabled": False,
            "archival_execution_enabled": False,
        }

    timezone_name = str(db.execute(text("SELECT current_setting('TimeZone')")).scalar() or "").strip()
    try:
        ZoneInfo(timezone_name)
    except ZoneInfoNotFoundError as exc:
        raise RetentionEvaluationConflict("The database timezone is not recognized; refusing to normalize naive source timestamps.") from exc
    evaluated_at = db.execute(text("SELECT clock_timestamp()")).scalar()
    if not isinstance(evaluated_at, datetime):
        raise RetentionEvaluationConflict("The database did not return an authoritative evaluation timestamp.")
    if evaluated_at.tzinfo is None or evaluated_at.utcoffset() is None:
        evaluated_at = evaluated_at.replace(tzinfo=timezone.utc)
    evaluated_at = evaluated_at.astimezone(timezone.utc)

    rows: list[dict[str, Any]] = []
    counts: dict[str, int] = {}
    for source_record in source.get("records") or []:
        record = dict(source_record)
        source_relation = str(record.get("source_relation") or "").strip()
        source_key = str(record.get("source_record_key") or "").strip()
        metadata = _metadata(record)
        spec = get_retention_start_event_spec(code, str(policy["retention_start_event"]))
        if spec is None:
            raise RetentionEvaluationConflict("The active retention policy references an unsupported family/event combination.")
        event_reference = None
        event_hash = None
        if spec.get("guard") == "LATEST_CASE_CLOSURE_EVENT":
            start_at, source_status, start_detail, event_reference, event_hash = _resolve_case_closed_start(
                db,
                workspace_id=int(workspace_id),
                record=record,
                metadata=metadata,
                database_timezone=timezone_name,
            )
        else:
            start_at, source_status, start_detail = _resolve_direct_start(
                record_type_code=code,
                source_relation=source_relation,
                metadata=metadata,
                spec=spec,
                database_timezone=timezone_name,
            )
        if start_at is not None and start_at > evaluated_at:
            source_status = "INVALID_SOURCE_EVENT"
            start_detail = "The authoritative source event timestamp is later than the database evaluation time."
        hold_matches = active_hold_matches(
            db, workspace_id=int(workspace_id), record_type_code=code,
            source_relation=source_relation, source_record_key=source_key,
        )
        status, expires_at, reason_code, reason_detail = _status_for_policy(
            retention_mode=str(policy["retention_mode"]),
            retention_period_days=(
                int(policy["retention_period_days"])
                if policy.get("retention_period_days") is not None else None
            ),
            start_at=start_at,
            source_status=source_status,
            evaluated_at=evaluated_at,
        )
        full_reason = f"{start_detail} {reason_detail}".strip()[:1000]
        source_fingerprint = _sha256({
            "record_type_code": code,
            "source_relation": source_relation,
            "source_record_key": source_key,
            "record_metadata": metadata,
        })
        basis = {
            "workspace_id": int(workspace_id),
            "record_type_code": code,
            "source_relation": source_relation,
            "source_record_key": source_key,
            "policy_id": str(policy["policy_id"]),
            "policy_version_id": str(policy["policy_version_id"]),
            "version_number": int(policy["version_number"]),
            "activation_event_id": str(policy["activation_event_id"]),
            "activated_by_user_id": int(policy["activated_by_user_id"]),
            "retention_mode": str(policy["retention_mode"]),
            "retention_period_days": policy.get("retention_period_days"),
            "retention_start_event": str(policy["retention_start_event"]),
            "record_status": status,
            "retention_start_at": start_at,
            "expires_at": expires_at,
            "source_event_reference": event_reference,
            "source_event_hash": event_hash,
            "source_fingerprint": source_fingerprint,
            "reason_code": reason_code,
            "reason_detail": full_reason,
            "engine_version": "DG07-1.0.0",
            "evaluated_by_user_id": int(actor_user_id),
            "evaluated_at": evaluated_at,
        }
        evaluation_hash = _sha256(basis)
        inserted = db.execute(text("""
            INSERT INTO public.ttl_dg_retention_evaluations_v2 (
                workspace_id, record_type_code, source_relation, source_record_key,
                policy_id, policy_version_id, version_number, activation_event_id,
                activated_by_user_id, retention_mode, retention_period_days,
                retention_start_event, record_status, retention_start_at, expires_at,
                source_event_reference, source_event_hash, source_fingerprint,
                evaluation_sha256, reason_code, reason_detail, engine_version, evaluated_by_user_id, evaluated_at
            ) VALUES (
                :workspace_id, :record_type_code, :source_relation, :source_record_key,
                :policy_id, :policy_version_id, :version_number, :activation_event_id,
                :activated_by_user_id, :retention_mode, :retention_period_days,
                :retention_start_event, :record_status, :retention_start_at, :expires_at,
                :source_event_reference, :source_event_hash, :source_fingerprint,
                :evaluation_sha256, :reason_code, :reason_detail, :engine_version, :evaluated_by_user_id, :evaluated_at
            )
            ON CONFLICT (workspace_id, record_type_code, source_relation, source_record_key, evaluation_sha256)
            DO NOTHING
            RETURNING evaluation_id::text AS evaluation_id, evaluated_at
        """), {
            **basis,
            "activated_by_user_id": int(policy["activated_by_user_id"]),
            "retention_start_at": start_at,
            "expires_at": expires_at,
            "source_event_reference": event_reference,
            "source_event_hash": event_hash,
            "source_fingerprint": source_fingerprint,
            "evaluation_sha256": evaluation_hash,
        }).mappings().first()
        if inserted is None:
            inserted = db.execute(text("""
                SELECT evaluation_id::text AS evaluation_id, evaluated_at
                FROM public.ttl_dg_retention_evaluations_v2
                WHERE workspace_id=:workspace_id
                  AND record_type_code=:record_type_code
                  AND source_relation=:source_relation
                  AND source_record_key=:source_record_key
                  AND evaluation_sha256=:evaluation_sha256
            """), {
                "workspace_id": int(workspace_id), "record_type_code": code,
                "source_relation": source_relation, "source_record_key": source_key,
                "evaluation_sha256": evaluation_hash,
            }).mappings().first()
        if inserted is None:
            raise RetentionEvaluationConflict("The immutable evaluation row could not be resolved after insertion.")

        db.execute(text("""
            INSERT INTO public.ttl_dg_retention_current_v2 (
                workspace_id, record_type_code, source_relation, source_record_key,
                evaluation_id, policy_id, policy_version_id, version_number,
                activation_event_id, activated_by_user_id, retention_mode,
                retention_period_days, retention_start_event, record_status,
                retention_start_at, expires_at, source_event_reference, source_event_hash,
                source_fingerprint, evaluation_sha256, reason_code, reason_detail, engine_version,
                evaluated_by_user_id, evaluated_at
            ) VALUES (
                :workspace_id, :record_type_code, :source_relation, :source_record_key,
                :evaluation_id, :policy_id, :policy_version_id, :version_number,
                :activation_event_id, :activated_by_user_id, :retention_mode,
                :retention_period_days, :retention_start_event, :record_status,
                :retention_start_at, :expires_at, :source_event_reference, :source_event_hash,
                :source_fingerprint, :evaluation_sha256, :reason_code, :reason_detail, :engine_version,
                :evaluated_by_user_id, :evaluated_at
            )
            ON CONFLICT (workspace_id, record_type_code, source_relation, source_record_key)
            DO UPDATE SET
                evaluation_id=EXCLUDED.evaluation_id,
                policy_id=EXCLUDED.policy_id,
                policy_version_id=EXCLUDED.policy_version_id,
                version_number=EXCLUDED.version_number,
                activation_event_id=EXCLUDED.activation_event_id,
                activated_by_user_id=EXCLUDED.activated_by_user_id,
                retention_mode=EXCLUDED.retention_mode,
                retention_period_days=EXCLUDED.retention_period_days,
                retention_start_event=EXCLUDED.retention_start_event,
                record_status=EXCLUDED.record_status,
                retention_start_at=EXCLUDED.retention_start_at,
                expires_at=EXCLUDED.expires_at,
                source_event_reference=EXCLUDED.source_event_reference,
                source_event_hash=EXCLUDED.source_event_hash,
                source_fingerprint=EXCLUDED.source_fingerprint,
                evaluation_sha256=EXCLUDED.evaluation_sha256,
                reason_code=EXCLUDED.reason_code,
                reason_detail=EXCLUDED.reason_detail,
                engine_version=EXCLUDED.engine_version,
                evaluated_by_user_id=EXCLUDED.evaluated_by_user_id,
                evaluated_at=EXCLUDED.evaluated_at,
                updated_at=clock_timestamp()
            WHERE public.ttl_dg_retention_current_v2.evaluated_at <= EXCLUDED.evaluated_at
        """), {
            **basis,
            "evaluation_id": inserted["evaluation_id"],
            "activated_by_user_id": int(policy["activated_by_user_id"]),
            "retention_start_at": start_at,
            "expires_at": expires_at,
            "evaluation_sha256": evaluation_hash,
            "reason_code": reason_code,
            "reason_detail": full_reason,
            "engine_version": "DG07-1.0.0",
            "source_event_reference": event_reference,
            "source_event_hash": event_hash,
            "evaluated_at": inserted["evaluated_at"],
        })
        counts[status] = counts.get(status, 0) + 1
        matching_holds = active_hold_matches(
            db, workspace_id=int(workspace_id), record_type_code=code,
            source_relation=source_relation, source_record_key=source_key,
        )
        rows.append({
            "active_legal_hold": bool(matching_holds),
            "legal_hold_count": len(matching_holds),
            "legal_holds": matching_holds,
            "record_type_code": code,
            "source_relation": source_relation,
            "source_record_key": source_key,
            "evaluation_id": str(inserted["evaluation_id"]),
            "record_status": status,
            "retention_mode": str(policy["retention_mode"]),
            "retention_start_event": str(policy["retention_start_event"]),
            "retention_start_at": start_at.isoformat() if start_at else None,
            "expires_at": expires_at.isoformat() if expires_at else None,
            "evaluated_at": inserted["evaluated_at"].isoformat() if inserted.get("evaluated_at") else None,
            "reason_code": reason_code,
            "reason_detail": full_reason,
            "source_event_reference": event_reference,
            "source_event_hash": event_hash,
            "evaluation_sha256": evaluation_hash,
        })

    db.commit()
    return {
        "schema_version": "1.0",
        "workspace_id": int(workspace_id),
        "record_type_code": code,
        "policy_id": str(policy["policy_id"]),
        "policy_version_id": str(policy["policy_version_id"]),
        "policy_version_number": int(policy["version_number"]),
        "retention_mode": str(policy["retention_mode"]),
        "retention_start_event": str(policy["retention_start_event"]),
        "source_acquisition_status": source.get("source_acquisition_status"),
        "records_evaluated": len(rows),
        "status_counts": counts,
        "records": rows,
        "page": source.get("page"),
        "automatic_disposition_enabled": False,
        "archival_execution_enabled": False,
        "preservation_hold_management_enabled": False,
    }


def get_workspace_retention_evaluation_page(
    db: Session,
    *,
    workspace_id: int,
    record_type_code: str | None = None,
    record_status: str | None = None,
    page_size: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    if isinstance(workspace_id, bool) or int(workspace_id) <= 0:
        raise ValueError("workspace_id must be a positive integer.")
    if isinstance(page_size, bool) or not 1 <= int(page_size) <= 100:
        raise ValueError("page_size must be between 1 and 100.")
    if isinstance(offset, bool) or not 0 <= int(offset) <= 100000:
        raise ValueError("offset must be between 0 and 100000.")
    code = str(record_type_code).strip().upper() if record_type_code else None
    status = str(record_status).strip().upper() if record_status else None
    allowed_statuses = {
        "RETENTION_ACTIVE", "EXPIRY_REACHED", "RETAINED_INDEFINITE",
        "REVIEW_REQUIRED", "AWAITING_START_EVENT", "INVALID_SOURCE_EVENT",
    }
    if status and status not in allowed_statuses:
        raise ValueError("record_status is not a supported DG-07 state.")

    where = ["workspace_id=:workspace_id"]
    params: dict[str, Any] = {
        "workspace_id": int(workspace_id), "page_size": int(page_size) + 1, "offset": int(offset),
    }
    if code:
        where.append("record_type_code=:record_type_code")
        params["record_type_code"] = code
    if status:
        where.append("record_status=:record_status")
        params["record_status"] = status
    clause = " AND ".join(where)
    total = db.execute(text(f"""
        SELECT count(*) FROM public.ttl_dg_retention_current_v2 WHERE {clause}
    """), params).scalar()
    rows = db.execute(text(f"""
        SELECT record_type_code, source_relation, source_record_key,
               evaluation_id::text AS evaluation_id, policy_id::text AS policy_id,
               policy_version_id::text AS policy_version_id, version_number,
               retention_mode, retention_period_days, retention_start_event,
               record_status, retention_start_at, expires_at,
               source_event_reference, source_event_hash, source_fingerprint,
               evaluation_sha256, reason_code, reason_detail, engine_version,
               evaluated_by_user_id, evaluated_at, updated_at
        FROM public.ttl_dg_retention_current_v2
        WHERE {clause}
        ORDER BY evaluated_at DESC, record_type_code, source_relation, source_record_key
        LIMIT :page_size OFFSET :offset
    """), params).mappings().all()
    has_more = len(rows) > int(page_size)
    items = [dict(row) for row in rows[:int(page_size)]]
    for item in items:
        for field in ("retention_start_at", "expires_at", "evaluated_at", "updated_at"):
            if item.get(field) is not None:
                item[field] = item[field].isoformat()
    return {
        "schema_version": "1.0",
        "workspace_id": int(workspace_id),
        "items": items,
        "pagination": {
            "offset": int(offset), "page_size": int(page_size),
            "total_items": int(total or 0), "has_more": has_more,
            "next_offset": int(offset) + int(page_size) if has_more else None,
        },
        "automatic_disposition_enabled": False,
        "archival_execution_enabled": False,
        "preservation_hold_management_enabled": False,
    }



def get_workspace_retention_evaluation_history_page(
    db: Session,
    *,
    workspace_id: int,
    record_type_code: str | None = None,
    page_size: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Read immutable DG-07 evaluation history, never the mutable projection."""
    if isinstance(workspace_id, bool) or int(workspace_id) <= 0:
        raise ValueError("workspace_id must be a positive integer.")
    if isinstance(page_size, bool) or not 1 <= int(page_size) <= 100:
        raise ValueError("page_size must be between 1 and 100.")
    if isinstance(offset, bool) or not 0 <= int(offset) <= 100000:
        raise ValueError("offset must be between 0 and 100000.")
    code = str(record_type_code).strip().upper() if record_type_code else None
    where = ["workspace_id=:workspace_id"]
    params: dict[str, Any] = {
        "workspace_id": int(workspace_id),
        "page_size": int(page_size) + 1,
        "offset": int(offset),
    }
    if code:
        where.append("record_type_code=:record_type_code")
        params["record_type_code"] = code
    clause = " AND ".join(where)
    total = db.execute(text(f"""
        SELECT count(*) FROM public.ttl_dg_retention_evaluations_v2 WHERE {clause}
    """), params).scalar()
    rows = db.execute(text(f"""
        SELECT evaluation_id::text AS evaluation_id, record_type_code,
               source_relation, source_record_key, policy_id::text AS policy_id,
               policy_version_id::text AS policy_version_id, version_number,
               activation_event_id::text AS activation_event_id,
               retention_mode, retention_period_days, retention_start_event,
               record_status, retention_start_at, expires_at,
               source_event_reference, source_event_hash, source_fingerprint,
               evaluation_sha256, reason_code, reason_detail, engine_version,
               evaluated_by_user_id, evaluated_at
        FROM public.ttl_dg_retention_evaluations_v2
        WHERE {clause}
        ORDER BY evaluated_at DESC, evaluation_id DESC
        LIMIT :page_size OFFSET :offset
    """), params).mappings().all()
    has_more = len(rows) > int(page_size)
    items = [dict(row) for row in rows[:int(page_size)]]
    for item in items:
        for field in ("retention_start_at", "expires_at", "evaluated_at"):
            if item.get(field) is not None:
                item[field] = item[field].isoformat()
    return {
        "schema_version": "1.0",
        "workspace_id": int(workspace_id),
        "items": items,
        "pagination": {
            "offset": int(offset),
            "page_size": int(page_size),
            "total_items": int(total or 0),
            "has_more": has_more,
            "next_offset": int(offset) + int(page_size) if has_more else None,
        },
        "history_mode": "IMMUTABLE_APPEND_ONLY",
        "automatic_disposition_enabled": False,
        "archival_execution_enabled": False,
    }


__all__ = [
    "RetentionEvaluationNotFound",
    "RetentionEvaluationConflict",
    "evaluate_workspace_retention_records",
    "get_workspace_retention_evaluation_page",
    "get_workspace_retention_evaluation_history_page",
]
