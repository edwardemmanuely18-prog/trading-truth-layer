"""Append-only Event Intelligence V2 persistence service.

The production runtime role is restricted to SELECT and INSERT. Revisions are
represented by successor rows; this module never updates or deletes records.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import date, datetime, timezone
from typing import Any, Iterable
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.orm import Session

EVENT_STATUSES = {"OBSERVED", "REPORTED", "ASSERTED", "INFERRED", "UNRESOLVED"}
IDENTITY_STATES = {"RESOLVED", "CANDIDATE", "DISPUTED", "SUPERSEDED"}
EPISTEMIC_STATES = {
    "OBSERVED_IN_SOURCE", "REPORTED_BY_SOURCE", "CORROBORATED",
    "CONFLICTED", "NOT_ESTABLISHED",
}
TIME_PRECISIONS = {"INSTANT", "DATE_ONLY", "INTERVAL", "UNKNOWN"}
RELATIONSHIP_TYPES = {
    "INVOLVES_SUBJECT", "AFFECTS_SUBJECT", "CLAIM_ASSERTS_EVENT",
    "CLAIM_REFERENCES_EVENT", "CLASSIFIED_UNDER_PILLAR",
    "SUPPORTED_BY_EVIDENCE", "CONTRADICTED_BY_EVIDENCE",
    "CORROBORATED_BY_EVIDENCE", "EXAMINED_BY_IIS_CASE",
    "CONTEXTUALIZED_BY_MARKET", "RELATED_TO_EVENT",
}
RELATIONSHIP_BASES = {
    "EXACT_CANONICAL_REFERENCE", "EXACT_CLAIM_SCOPE", "EXACT_SOURCE_LINEAGE",
    "GOVERNED_ADJUDICATION", "HUMAN_REVIEW", "SOURCE_REPORTED_LINK",
}
RELATIONSHIP_STATES = {"ACTIVE", "ENDED", "REVOKED", "SUPERSEDED"}
ADJUDICATION_DECISIONS = {"SAME_OCCURRENCE", "DISTINCT_OCCURRENCES", "UNRESOLVED"}
ADJUDICATION_STATES = {"PROPOSED", "APPROVED", "REJECTED", "REVOKED"}
ADJUDICATION_BASES = {
    "SOURCE_CROSSWALK", "AUTHORITATIVE_REFERENCE",
    "HUMAN_REVIEW", "INDEPENDENT_CORROBORATION",
}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _json_default(value: Any) -> Any:
    if isinstance(value, (datetime, date, UUID)):
        return value.isoformat() if not isinstance(value, UUID) else str(value)
    raise TypeError(f"Unsupported fingerprint value: {type(value).__name__}")


def sha256_fingerprint(value: Any) -> str:
    canonical = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=_json_default)
    return "sha256:" + hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def normalize_source_identity(
    owner_domain: str, object_type: str, canonical_id: str, source_event_id: str
) -> tuple[str, str, str, str]:
    owner = str(owner_domain or "").strip().upper()
    object_name = str(object_type or "").strip().upper()
    canonical = str(canonical_id or "").strip()
    event_id = str(source_event_id or "").strip()
    if not 2 <= len(owner) <= 96:
        raise ValueError("source_owner_domain must contain 2 to 96 characters")
    if not 2 <= len(object_name) <= 64:
        raise ValueError("source_object_type must contain 2 to 64 characters")
    if not 1 <= len(canonical) <= 512:
        raise ValueError("source_canonical_id must contain 1 to 512 characters")
    if not 1 <= len(event_id) <= 512:
        raise ValueError("source_event_id must contain 1 to 512 characters")
    return owner, object_name, canonical, event_id


def validate_time_contract(
    precision: str,
    *,
    instant: datetime | None = None,
    date_only: date | None = None,
    period_start: datetime | None = None,
    period_end: datetime | None = None,
    label: str = "event",
) -> str:
    normalized = str(precision or "").strip().upper()
    if normalized not in TIME_PRECISIONS:
        raise ValueError(f"{label} time_precision is unsupported")
    if normalized == "INSTANT":
        valid = instant is not None and date_only is None and period_start is None and period_end is None
    elif normalized == "DATE_ONLY":
        valid = date_only is not None and instant is None and period_start is None and period_end is None
    elif normalized == "INTERVAL":
        valid = instant is None and date_only is None and period_start is not None and period_end is not None and period_start < period_end
    else:
        valid = instant is None and date_only is None and period_start is None and period_end is None
    if not valid:
        raise ValueError(f"{label} time fields do not match {normalized}")
    for value in (instant, period_start, period_end):
        if value is not None and (value.tzinfo is None or value.utcoffset() is None):
            raise ValueError(f"{label} timestamps must be timezone-aware")
    return normalized


def require_aware_datetime(value: datetime | None, label: str) -> None:
    """Reject naive timestamps before they reach TIMESTAMPTZ columns."""
    if value is not None and (value.tzinfo is None or value.utcoffset() is None):
        raise ValueError(f"{label} must be timezone-aware")


def resolve_observation_time_fields(
    payload: dict[str, Any], canonical_precision: str
) -> tuple[str, datetime | None, date | None, datetime | None, datetime | None]:
    """Resolve the observation's own time contract without mixing precisions.

    When observation precision is omitted, inherit the canonical event's
    precision and its matching value(s). When it is explicit, use only the
    observation-specific time value(s); never leak a canonical INSTANT into a
    DATE_ONLY observation or an interval into another precision.
    """
    explicit_precision = payload.get("observation_time_precision")
    precision = str(explicit_precision or canonical_precision).strip().upper()
    inherit = explicit_precision is None

    if precision == "INSTANT":
        instant = payload.get("source_event_time")
        if instant is None and inherit:
            instant = payload.get("occurred_at")
        return precision, instant, None, None, None
    if precision == "DATE_ONLY":
        occurrence_date = payload.get("source_event_date")
        if occurrence_date is None and inherit:
            occurrence_date = payload.get("occurrence_date")
        return precision, None, occurrence_date, None, None
    if precision == "INTERVAL":
        start = payload.get("source_period_start")
        end = payload.get("source_period_end")
        if inherit:
            start = start or payload.get("period_start")
            end = end or payload.get("period_end")
        return precision, None, None, start, end
    if precision == "UNKNOWN":
        return precision, None, None, None, None
    raise ValueError("observation time_precision is unsupported")


def _trim(value: Any) -> str | None:
    normalized = str(value or "").strip()
    return normalized or None


def _first_dict(result: Any) -> dict[str, Any] | None:
    row = result.mappings().first()
    return dict(row) if row is not None else None


EVENT_INSERT = text("""
INSERT INTO public.ttl_canonical_events_v2 (
 event_id, workspace_id, event_type, title, description, occurrence_status,
 identity_basis, identity_state, source_owner_domain, source_object_type,
 source_canonical_id, source_event_id, identity_fingerprint, time_precision,
 occurred_at, occurrence_date, period_start, period_end, source_timezone, created_at
) VALUES (
 :event_id, :workspace_id, :event_type, :title, :description, :occurrence_status,
 'SOURCE_NATIVE_ID', :identity_state, :source_owner_domain, :source_object_type,
 :source_canonical_id, :source_event_id, :identity_fingerprint, :time_precision,
 :occurred_at, :occurrence_date, :period_start, :period_end, :source_timezone, :created_at
)
ON CONFLICT (workspace_id, identity_fingerprint) DO NOTHING
RETURNING *
""")

EVENT_READ_BY_FINGERPRINT = text("""
SELECT * FROM public.ttl_canonical_events_v2
WHERE workspace_id=:workspace_id AND identity_fingerprint=:identity_fingerprint
""")

OBSERVATION_INSERT = text("""
INSERT INTO public.ttl_event_source_observations_v2 (
 observation_id, workspace_id, event_id, source_owner_domain, source_object_type,
 source_canonical_id, source_version, source_snapshot_id, source_domain, source_event_id,
 observation_idempotency_key, observation_fingerprint, source_identity_fingerprint,
 event_type, epistemic_status, time_precision, source_event_time, source_event_date,
 source_period_start, source_period_end, source_timezone, source_published_at,
 source_available_at, source_observed_at, source_vintage, source_vintage_date,
 acquired_at, ingested_at, source_hash, limitations
) VALUES (
 :observation_id, :workspace_id, :event_id, :source_owner_domain, :source_object_type,
 :source_canonical_id, :source_version, :source_snapshot_id, :source_domain, :source_event_id,
 :observation_idempotency_key, :observation_fingerprint, :source_identity_fingerprint,
 :event_type, :epistemic_status, :time_precision, :source_event_time, :source_event_date,
 :source_period_start, :source_period_end, :source_timezone, :source_published_at,
 :source_available_at, :source_observed_at, :source_vintage, :source_vintage_date,
 :acquired_at, :ingested_at, :source_hash, :limitations
)
ON CONFLICT (workspace_id, observation_fingerprint) DO NOTHING
RETURNING *
""")

OBSERVATION_READ_BY_FINGERPRINT = text("""
SELECT * FROM public.ttl_event_source_observations_v2
WHERE workspace_id=:workspace_id AND observation_fingerprint=:observation_fingerprint
""")

LIST_EVENTS = text("""
SELECT * FROM public.ttl_canonical_events_v2
WHERE workspace_id=:workspace_id
 AND (CAST(:event_type AS TEXT) IS NULL OR event_type=CAST(:event_type AS TEXT))
 AND (CAST(:identity_state AS TEXT) IS NULL OR identity_state=CAST(:identity_state AS TEXT))
ORDER BY occurred_at DESC NULLS LAST, created_at DESC, event_id DESC
LIMIT :limit
""")

GET_EVENT = text("""
SELECT * FROM public.ttl_canonical_events_v2
WHERE workspace_id=:workspace_id AND event_id=:event_id
""")

LIST_OBSERVATIONS = text("""
SELECT * FROM public.ttl_event_source_observations_v2
WHERE workspace_id=:workspace_id AND event_id=:event_id
ORDER BY ingested_at DESC, observation_id DESC
""")

LIST_RELATIONSHIPS = text("""
SELECT * FROM public.ttl_event_relationships_v2
WHERE workspace_id=:workspace_id AND event_id=:event_id
ORDER BY effective_from DESC, relationship_id DESC
""")

RELATIONSHIP_REVISION_READ = text("""
SELECT *
FROM public.ttl_event_relationships_v2
WHERE workspace_id=:workspace_id AND relationship_id=:relationship_id
""")

RELATIONSHIP_INSERT = text("""
INSERT INTO public.ttl_event_relationships_v2 (
 relationship_id, supersedes_relationship_id, workspace_id, event_id,
 relationship_type, target_owner_domain, target_object_type, target_canonical_id,
 target_version, target_snapshot_id, related_event_id, relationship_state,
 effective_from, effective_to, basis, source_owner_domain, source_object_type,
 source_canonical_id, source_version, source_snapshot_id, limitations
) VALUES (
 :relationship_id, :supersedes_relationship_id, :workspace_id, :event_id,
 :relationship_type, :target_owner_domain, :target_object_type, :target_canonical_id,
 :target_version, :target_snapshot_id, :related_event_id, :relationship_state,
 :effective_from, :effective_to, :basis, :source_owner_domain, :source_object_type,
 :source_canonical_id, :source_version, :source_snapshot_id, :limitations
)
RETURNING *
""")

ADJUDICATION_REVISION_READ = text("""
SELECT *
FROM public.ttl_event_identity_adjudications_v2
WHERE workspace_id=:workspace_id AND adjudication_id=:adjudication_id
""")

ADJUDICATION_INSERT = text("""
INSERT INTO public.ttl_event_identity_adjudications_v2 (
 adjudication_id, supersedes_adjudication_id, workspace_id, left_event_id,
 right_event_id, decision, decision_state, canonical_event_id, basis, rationale,
 decided_at, adjudicator_owner_domain, adjudicator_object_type, adjudicator_canonical_id
) VALUES (
 :adjudication_id, :supersedes_adjudication_id, :workspace_id, :left_event_id,
 :right_event_id, :decision, :decision_state, :canonical_event_id, :basis, :rationale,
 :decided_at, :adjudicator_owner_domain, :adjudicator_object_type, :adjudicator_canonical_id
)
RETURNING *
""")


LIST_IDENTITY_ADJUDICATIONS = text("""
SELECT *
FROM public.ttl_event_identity_adjudications_v2
WHERE workspace_id=:workspace_id
  AND (CAST(:decision_state AS TEXT) IS NULL OR decision_state=CAST(:decision_state AS TEXT))
ORDER BY decided_at DESC NULLS LAST, adjudication_id DESC
LIMIT :limit
""")


LIST_IDENTITY_CANDIDATES = text("""
SELECT
 a.event_id AS left_event_id,
 b.event_id AS right_event_id,
 a.event_type AS event_type,
 a.title AS title,
 a.source_owner_domain AS left_source_owner_domain,
 a.source_object_type AS left_source_object_type,
 a.source_canonical_id AS left_source_canonical_id,
 a.identity_state AS left_identity_state,
 b.source_owner_domain AS right_source_owner_domain,
 b.source_object_type AS right_source_object_type,
 b.source_canonical_id AS right_source_canonical_id,
 b.identity_state AS right_identity_state,
 a.time_precision AS time_precision,
 a.occurred_at AS occurred_at,
 a.occurrence_date AS occurrence_date,
 a.period_start AS period_start,
 a.period_end AS period_end
FROM public.ttl_canonical_events_v2 a
JOIN public.ttl_canonical_events_v2 b
 ON b.workspace_id=a.workspace_id
 AND CAST(a.event_id AS TEXT) < CAST(b.event_id AS TEXT)
WHERE a.workspace_id=:workspace_id
 AND b.workspace_id=:workspace_id
 AND a.identity_state <> 'SUPERSEDED'
 AND b.identity_state <> 'SUPERSEDED'
 AND a.event_type=b.event_type
 AND lower(trim(a.title))=lower(trim(b.title))
 AND (
   a.source_owner_domain <> b.source_owner_domain
   OR a.source_object_type <> b.source_object_type
   OR a.source_canonical_id <> b.source_canonical_id
 )
 AND (
   (a.time_precision='INSTANT' AND b.time_precision='INSTANT' AND a.occurred_at=b.occurred_at)
   OR (a.time_precision='DATE_ONLY' AND b.time_precision='DATE_ONLY' AND a.occurrence_date=b.occurrence_date)
   OR (
     a.time_precision='INTERVAL' AND b.time_precision='INTERVAL'
     AND a.period_start=b.period_start AND a.period_end=b.period_end
   )
 )
 AND NOT EXISTS (
   SELECT 1
   FROM public.ttl_event_identity_adjudications_v2 decision
   WHERE decision.workspace_id=a.workspace_id
     AND decision.left_event_id=a.event_id
     AND decision.right_event_id=b.event_id
 )
ORDER BY a.created_at DESC, a.event_id, b.event_id
LIMIT :limit
""")

ADJUDICATION_EVENT_SCOPE_READ = text("""
SELECT event_id
FROM public.ttl_canonical_events_v2
WHERE workspace_id=:workspace_id
 AND event_id IN (:left_event_id, :right_event_id)
""")
ADJUDICATION_PAIR_TRANSACTION_LOCK = text("SELECT pg_advisory_xact_lock(:lock_key)")

ADJUDICATION_PAIR_READ = text("""
SELECT adjudication_id
FROM public.ttl_event_identity_adjudications_v2
WHERE workspace_id=:workspace_id
 AND left_event_id=:left_event_id
 AND right_event_id=:right_event_id
LIMIT 1
""")

ADJUDICATION_SUCCESSOR_EXISTS = text("""
SELECT adjudication_id
FROM public.ttl_event_identity_adjudications_v2
WHERE workspace_id=:workspace_id
 AND supersedes_adjudication_id=:supersedes_adjudication_id
LIMIT 1
""")

APPEND_ONLY_WRITE_STATEMENTS = (
    EVENT_INSERT.text, OBSERVATION_INSERT.text,
    RELATIONSHIP_INSERT.text, ADJUDICATION_INSERT.text,
)


def create_event_with_observation(
    db: Session, *, workspace_id: int, payload: dict[str, Any], idempotency_key: str
) -> dict[str, Any]:
    if int(workspace_id) <= 0:
        raise ValueError("workspace_id must be positive")
    owner, object_type, canonical_id, source_event_id = normalize_source_identity(
        payload.get("source_owner_domain"), payload.get("source_object_type"),
        payload.get("source_canonical_id"), payload.get("source_event_id"),
    )
    event_type = str(payload.get("event_type") or "").strip().upper()
    title = str(payload.get("title") or "").strip()
    status = str(payload.get("occurrence_status") or "OBSERVED").strip().upper()
    identity_state = str(payload.get("identity_state") or "RESOLVED").strip().upper()
    if not 2 <= len(event_type) <= 96:
        raise ValueError("event_type must contain 2 to 96 characters")
    if not 1 <= len(title) <= 512:
        raise ValueError("title must contain 1 to 512 characters")
    if status not in EVENT_STATUSES or identity_state not in IDENTITY_STATES:
        raise ValueError("occurrence_status or identity_state is unsupported")

    precision = validate_time_contract(
        payload.get("time_precision", "UNKNOWN"),
        instant=payload.get("occurred_at"), date_only=payload.get("occurrence_date"),
        period_start=payload.get("period_start"), period_end=payload.get("period_end"),
        label="canonical event",
    )
    now = utc_now()
    identity_fingerprint = sha256_fingerprint({
        "identity_basis": "SOURCE_NATIVE_ID",
        "source_owner_domain": owner,
        "source_object_type": object_type,
        "source_canonical_id": canonical_id,
        "source_event_id": source_event_id,
    })
    event_params = {
        "event_id": uuid4(), "workspace_id": int(workspace_id),
        "event_type": event_type, "title": title, "description": _trim(payload.get("description")),
        "occurrence_status": status, "identity_state": identity_state,
        "source_owner_domain": owner, "source_object_type": object_type,
        "source_canonical_id": canonical_id, "source_event_id": source_event_id,
        "identity_fingerprint": identity_fingerprint, "time_precision": precision,
        "occurred_at": payload.get("occurred_at"), "occurrence_date": payload.get("occurrence_date"),
        "period_start": payload.get("period_start"), "period_end": payload.get("period_end"),
        "source_timezone": _trim(payload.get("source_timezone")), "created_at": now,
    }
    event = _first_dict(db.execute(EVENT_INSERT, event_params))
    event_created = event is not None
    if event is None:
        event = _first_dict(db.execute(EVENT_READ_BY_FINGERPRINT, {
            "workspace_id": int(workspace_id), "identity_fingerprint": identity_fingerprint,
        }))
    if event is None:
        raise RuntimeError("EVENT_INTELLIGENCE_EVENT_READBACK_FAILED")

    key = str(idempotency_key or "").strip()
    if not 8 <= len(key) <= 256:
        raise ValueError("Idempotency-Key must contain 8 to 256 characters")
    source_version = _trim(payload.get("source_version"))
    source_snapshot_id = _trim(payload.get("source_snapshot_id"))
    observation_fingerprint = sha256_fingerprint({
        "source_owner_domain": owner, "source_object_type": object_type,
        "source_canonical_id": canonical_id, "source_version": source_version,
        "source_snapshot_id": source_snapshot_id, "observation_idempotency_key": key,
    })
    epistemic = str(payload.get("epistemic_status") or "OBSERVED_IN_SOURCE").strip().upper()
    if epistemic not in EPISTEMIC_STATES:
        raise ValueError("epistemic_status is unsupported")
    observation_precision, source_time, source_date, source_start, source_end = (
        resolve_observation_time_fields(payload, precision)
    )
    observation_precision = validate_time_contract(
        observation_precision, instant=source_time, date_only=source_date,
        period_start=source_start, period_end=source_end, label="source observation",
    )
    for timestamp_field in (
        "source_published_at", "source_available_at", "source_observed_at",
        "acquired_at", "ingested_at",
    ):
        require_aware_datetime(payload.get(timestamp_field), timestamp_field)
    ingested_at = payload.get("ingested_at") or now
    acquired_at = payload.get("acquired_at")
    if acquired_at is not None and acquired_at > ingested_at:
        raise ValueError("acquired_at cannot be after ingested_at")
    published_at = payload.get("source_published_at")
    available_at = payload.get("source_available_at")
    if published_at is not None and available_at is not None and available_at < published_at:
        raise ValueError("source_available_at cannot precede source_published_at")
    source_hash = _trim(payload.get("source_hash"))
    if source_hash is not None and not re.fullmatch(r"[0-9a-fA-F]{64}", source_hash):
        raise ValueError("source_hash must be a 64-character hexadecimal digest")

    observation_params = {
        "observation_id": uuid4(), "workspace_id": int(workspace_id), "event_id": event["event_id"],
        "source_owner_domain": owner, "source_object_type": object_type,
        "source_canonical_id": canonical_id, "source_version": source_version,
        "source_snapshot_id": source_snapshot_id, "source_domain": owner,
        "source_event_id": _trim(payload.get("observation_source_event_id")) or source_event_id,
        "observation_idempotency_key": key, "observation_fingerprint": observation_fingerprint,
        "source_identity_fingerprint": identity_fingerprint, "event_type": event_type,
        "epistemic_status": epistemic, "time_precision": observation_precision,
        "source_event_time": source_time, "source_event_date": source_date,
        "source_period_start": source_start, "source_period_end": source_end,
        "source_timezone": _trim(payload.get("source_timezone")),
        "source_published_at": published_at, "source_available_at": available_at,
        "source_observed_at": payload.get("source_observed_at") or now,
        "source_vintage": _trim(payload.get("source_vintage")),
        "source_vintage_date": payload.get("source_vintage_date"),
        "acquired_at": acquired_at, "ingested_at": ingested_at,
        "source_hash": source_hash, "limitations": list(payload.get("limitations") or []),
    }
    observation = _first_dict(db.execute(OBSERVATION_INSERT, observation_params))
    observation_created = observation is not None
    if observation is None:
        observation = _first_dict(db.execute(OBSERVATION_READ_BY_FINGERPRINT, {
            "workspace_id": int(workspace_id), "observation_fingerprint": observation_fingerprint,
        }))
    if observation is None:
        raise RuntimeError("EVENT_INTELLIGENCE_OBSERVATION_READBACK_FAILED")
    return {
        "event": event, "observation": observation,
        "event_created": event_created, "observation_created": observation_created,
    }


def list_events(
    db: Session, *, workspace_id: int, event_type: str | None = None,
    identity_state: str | None = None, limit: int = 50,
) -> list[dict[str, Any]]:
    normalized_type = str(event_type).strip().upper() if event_type else None
    normalized_state = str(identity_state).strip().upper() if identity_state else None
    if normalized_type and not 2 <= len(normalized_type) <= 96:
        raise ValueError("event_type is invalid")
    if normalized_state and normalized_state not in IDENTITY_STATES:
        raise ValueError("identity_state is invalid")
    rows = db.execute(LIST_EVENTS, {
        "workspace_id": int(workspace_id), "event_type": normalized_type,
        "identity_state": normalized_state, "limit": max(1, min(int(limit), 200)),
    }).mappings().all()
    return [dict(row) for row in rows]


def get_event_detail(db: Session, *, workspace_id: int, event_id: UUID) -> dict[str, Any] | None:
    params = {"workspace_id": int(workspace_id), "event_id": event_id}
    event = _first_dict(db.execute(GET_EVENT, params))
    if event is None:
        return None
    observations = db.execute(LIST_OBSERVATIONS, params).mappings().all()
    relationships = db.execute(LIST_RELATIONSHIPS, params).mappings().all()
    return {
        "event": event,
        "observations": [dict(row) for row in observations],
        "relationships": [dict(row) for row in relationships],
    }


def list_identity_adjudications(
    db: Session,
    *,
    workspace_id: int,
    decision_state: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    normalized_state = str(decision_state).strip().upper() if decision_state else None
    if normalized_state and normalized_state not in ADJUDICATION_STATES:
        raise ValueError("decision_state is unsupported")
    rows = db.execute(LIST_IDENTITY_ADJUDICATIONS, {
        "workspace_id": int(workspace_id),
        "decision_state": normalized_state,
        "limit": max(1, min(int(limit), 200)),
    }).mappings().all()
    return [dict(row) for row in rows]



def list_identity_candidates(
    db: Session,
    *,
    workspace_id: int,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """Return conservative, read-only cross-source identity candidates.

    Suggestions require exact event-type, case-insensitive trimmed title and
    exact time-contract agreement. They never mutate canonical event rows or
    create an adjudication; a human reviewer must explicitly propose a decision.
    """
    if int(workspace_id) <= 0:
        raise ValueError("workspace_id must be positive")
    rows = db.execute(LIST_IDENTITY_CANDIDATES, {
        "workspace_id": int(workspace_id),
        "limit": max(1, min(int(limit), 200)),
    }).mappings().all()
    output: list[dict[str, Any]] = []
    for row in rows:
        candidate = dict(row)
        candidate["match_signals"] = [
            "EVENT_TYPE_EXACT",
            "TITLE_EXACT_CASE_INSENSITIVE",
            "OCCURRENCE_TIME_EXACT",
            "SOURCE_IDENTITY_DISTINCT",
        ]
        candidate["review_state"] = "AWAITING_HUMAN_REVIEW"
        output.append(candidate)
    return output


def validate_relationship_revision(
    predecessor: dict[str, Any] | None,
    *,
    workspace_id: int,
    event_id: UUID,
    relationship_type: str,
    target_owner_domain: str,
    target_object_type: str,
    target_canonical_id: str,
) -> None:
    """Require a relationship successor to retain the same logical edge."""
    if predecessor is None:
        raise ValueError("superseded relationship was not found in this workspace")
    if int(predecessor["workspace_id"]) != int(workspace_id):
        raise ValueError("superseded relationship belongs to another workspace")
    if (
        str(predecessor["event_id"]) != str(event_id)
        or str(predecessor["relationship_type"]).upper() != relationship_type
        or str(predecessor["target_owner_domain"]).upper() != target_owner_domain
        or str(predecessor["target_object_type"]).upper() != target_object_type
        or str(predecessor["target_canonical_id"]) != target_canonical_id
    ):
        raise ValueError("relationship revision must preserve its source event and logical target")


def validate_adjudication_revision(
    predecessor: dict[str, Any] | None,
    *,
    workspace_id: int,
    left_event_id: UUID,
    right_event_id: UUID,
) -> None:
    """Require an adjudication successor to remain attached to the same pair."""
    if predecessor is None:
        raise ValueError("superseded adjudication was not found in this workspace")
    if int(predecessor["workspace_id"]) != int(workspace_id):
        raise ValueError("superseded adjudication belongs to another workspace")
    if (
        str(predecessor["left_event_id"]) != str(left_event_id)
        or str(predecessor["right_event_id"]) != str(right_event_id)
    ):
        raise ValueError("adjudication revision must preserve its ordered event pair")



def validate_adjudication_event_scope(
    found_event_ids: Iterable[Any],
    *,
    left_event_id: UUID,
    right_event_id: UUID,
) -> None:
    """Require both canonical event IDs to belong to the requested workspace."""
    found = {str(value) for value in found_event_ids}
    expected = {str(left_event_id), str(right_event_id)}
    if found != expected:
        raise ValueError("both adjudicated events must exist in the requested workspace")


def validate_adjudication_successor_slot(successor: dict[str, Any] | None) -> None:
    """Prevent multiple immutable successor records branching from one predecessor."""
    if successor is not None:
        raise ValueError("adjudication predecessor already has a successor; revise the latest record")


def create_relationship(
    db: Session, *, workspace_id: int, event_id: UUID, payload: dict[str, Any]
) -> dict[str, Any]:
    relation_type = str(payload.get("relationship_type") or "").strip().upper()
    basis = str(payload.get("basis") or "").strip().upper()
    if relation_type not in RELATIONSHIP_TYPES or basis not in RELATIONSHIP_BASES:
        raise ValueError("relationship_type or basis is unsupported")
    target_owner = str(payload.get("target_owner_domain") or "").strip().upper()
    target_type = str(payload.get("target_object_type") or "").strip().upper()
    target_id = str(payload.get("target_canonical_id") or "").strip()
    if not 2 <= len(target_owner) <= 96 or not 2 <= len(target_type) <= 64 or not 1 <= len(target_id) <= 512:
        raise ValueError("target canonical reference is invalid")
    related_event = payload.get("related_event_id")
    if relation_type == "RELATED_TO_EVENT":
        related_event = UUID(str(related_event)) if related_event else None
        if related_event is None or target_owner != "EVENT_INTELLIGENCE" or target_type != "CANONICAL_EVENT" or str(related_event) != target_id:
            raise ValueError("RELATED_TO_EVENT must point to the matching canonical event")
    elif related_event is not None:
        raise ValueError("related_event_id is only valid for RELATED_TO_EVENT")

    source_fields = (
        _trim(payload.get("source_owner_domain")),
        _trim(payload.get("source_object_type")),
        _trim(payload.get("source_canonical_id")),
    )
    if any(source_fields) and not all(source_fields):
        raise ValueError("source relationship reference requires all three canonical reference fields")
    source_owner, source_object, source_canonical = source_fields
    source_version = _trim(payload.get("source_version"))
    source_snapshot_id = _trim(payload.get("source_snapshot_id"))
    if not source_owner and (source_version or source_snapshot_id):
        raise ValueError("source version/snapshot requires a complete source canonical reference")
    require_aware_datetime(payload.get("effective_from"), "effective_from")
    require_aware_datetime(payload.get("effective_to"), "effective_to")
    supersedes_relationship_id = payload.get("supersedes_relationship_id")
    if supersedes_relationship_id is not None:
        predecessor = _first_dict(db.execute(RELATIONSHIP_REVISION_READ, {
            "workspace_id": int(workspace_id),
            "relationship_id": supersedes_relationship_id,
        }))
        validate_relationship_revision(
            predecessor,
            workspace_id=workspace_id,
            event_id=event_id,
            relationship_type=relation_type,
            target_owner_domain=target_owner,
            target_object_type=target_type,
            target_canonical_id=target_id,
        )
    params = {
        "relationship_id": uuid4(),
        "supersedes_relationship_id": supersedes_relationship_id,
        "workspace_id": int(workspace_id), "event_id": event_id,
        "relationship_type": relation_type, "target_owner_domain": target_owner,
        "target_object_type": target_type, "target_canonical_id": target_id,
        "target_version": _trim(payload.get("target_version")),
        "target_snapshot_id": _trim(payload.get("target_snapshot_id")),
        "related_event_id": related_event,
        "relationship_state": str(payload.get("relationship_state") or "ACTIVE").strip().upper(),
        "effective_from": payload.get("effective_from") or utc_now(),
        "effective_to": payload.get("effective_to"), "basis": basis,
        "source_owner_domain": source_owner.upper() if source_owner else None,
        "source_object_type": source_object.upper() if source_object else None,
        "source_canonical_id": source_canonical,
        "source_version": source_version,
        "source_snapshot_id": source_snapshot_id,
        "limitations": list(payload.get("limitations") or []),
    }
    if params["relationship_state"] not in RELATIONSHIP_STATES:
        raise ValueError("relationship_state is unsupported")
    if params["effective_to"] is not None and params["effective_to"] <= params["effective_from"]:
        raise ValueError("effective_to must be later than effective_from")
    return dict(db.execute(RELATIONSHIP_INSERT, params).mappings().one())


def create_identity_adjudication(
    db: Session,
    *,
    workspace_id: int,
    payload: dict[str, Any],
    adjudicator_reference: dict[str, str] | None = None,
) -> dict[str, Any]:
    left = UUID(str(payload.get("left_event_id")))
    right = UUID(str(payload.get("right_event_id")))
    if left == right:
        raise ValueError("An event cannot be adjudicated against itself")
    left, right = sorted((left, right), key=str)
    # Serialize writes for this workspace/event pair. PostgreSQL releases the
    # transaction-scoped advisory lock automatically on commit or rollback,
    # preventing concurrent root decisions or branching successors.
    get_bind = getattr(db, "get_bind", None)
    if callable(get_bind):
        dialect_name = getattr(getattr(get_bind(), "dialect", None), "name", None)
        if dialect_name == "postgresql":
            lock_material = f"{int(workspace_id)}:{left}:{right}".encode("utf-8")
            lock_key = int.from_bytes(
                hashlib.sha256(lock_material).digest()[:8],
                "big",
                signed=True,
            )
            db.execute(ADJUDICATION_PAIR_TRANSACTION_LOCK, {"lock_key": lock_key})
    scoped_events = db.execute(ADJUDICATION_EVENT_SCOPE_READ, {
        "workspace_id": int(workspace_id),
        "left_event_id": left,
        "right_event_id": right,
    }).mappings().all()
    validate_adjudication_event_scope(
        (row["event_id"] for row in scoped_events),
        left_event_id=left,
        right_event_id=right,
    )
    decision = str(payload.get("decision") or "").strip().upper()
    state = str(payload.get("decision_state") or "PROPOSED").strip().upper()
    basis = str(payload.get("basis") or "").strip().upper()
    rationale = str(payload.get("rationale") or "").strip()
    if decision not in ADJUDICATION_DECISIONS or state not in ADJUDICATION_STATES or basis not in ADJUDICATION_BASES:
        raise ValueError("identity adjudication decision, state or basis is unsupported")
    if not 12 <= len(rationale) <= 4000:
        raise ValueError("rationale must contain 12 to 4000 characters")

    canonical = payload.get("canonical_event_id")
    actor_owner = actor_type = actor_id = None
    decided_at = None
    if state == "APPROVED" and decision == "SAME_OCCURRENCE":
        canonical = UUID(str(canonical)) if canonical else None
        if canonical not in {left, right}:
            raise ValueError("Approved SAME_OCCURRENCE requires one of the adjudicated events as canonical_event_id")
    else:
        canonical = None
    if state != "PROPOSED":
        if not isinstance(adjudicator_reference, dict):
            raise ValueError("Final adjudication requires an authenticated adjudicator")
        actor_owner = _trim(adjudicator_reference.get("adjudicator_owner_domain"))
        actor_type = _trim(adjudicator_reference.get("adjudicator_object_type"))
        actor_id = _trim(adjudicator_reference.get("adjudicator_canonical_id"))
        if not all((actor_owner, actor_type, actor_id)):
            raise ValueError("Authenticated adjudicator reference is incomplete")
        actor_owner, actor_type = actor_owner.upper(), actor_type.upper()
        decided_at = utc_now()
    supersedes_adjudication_id = payload.get("supersedes_adjudication_id")
    if state == "REVOKED" and supersedes_adjudication_id is None:
        raise ValueError("REVOKED adjudication must identify the predecessor it revokes")
    if supersedes_adjudication_id is not None:
        predecessor = _first_dict(db.execute(ADJUDICATION_REVISION_READ, {
            "workspace_id": int(workspace_id),
            "adjudication_id": supersedes_adjudication_id,
        }))
        validate_adjudication_revision(
            predecessor,
            workspace_id=workspace_id,
            left_event_id=left,
            right_event_id=right,
        )
        successor = _first_dict(db.execute(ADJUDICATION_SUCCESSOR_EXISTS, {
            "workspace_id": int(workspace_id),
            "supersedes_adjudication_id": supersedes_adjudication_id,
        }))
        validate_adjudication_successor_slot(successor)
    else:
        existing_pair = _first_dict(db.execute(ADJUDICATION_PAIR_READ, {
            "workspace_id": int(workspace_id),
            "left_event_id": left,
            "right_event_id": right,
        }))
        if existing_pair is not None:
            raise ValueError("an adjudication already exists for this event pair; append a successor instead")
    params = {
        "adjudication_id": uuid4(),
        "supersedes_adjudication_id": supersedes_adjudication_id,
        "workspace_id": int(workspace_id), "left_event_id": left, "right_event_id": right,
        "decision": decision, "decision_state": state, "canonical_event_id": canonical,
        "basis": basis, "rationale": rationale, "decided_at": decided_at,
        "adjudicator_owner_domain": actor_owner, "adjudicator_object_type": actor_type,
        "adjudicator_canonical_id": actor_id,
    }
    return dict(db.execute(ADJUDICATION_INSERT, params).mappings().one())
