"""B4.3 Institutional Assurance governance foundation.

This service creates workspace-scoped assurance cases over exact immutable B4.2
reconciliation runs. Reviews, disposition proposals/decisions, case closure and
report snapshots are append-only. A per-case SHA-256 event chain records ordered
governance actions. The caller owns the SQLAlchemy transaction; this module
never commits, rolls back, mutates B4.2 findings, or performs object disposition.

Authorization is deliberately enforced by the calling API/service boundary
using the existing Authorization V2 and Administration V2 controls. Every
operation here independently validates the transaction-local workspace and
actor identity, and applies separation-of-duties checks to assurance decisions.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from hashlib import sha256
from typing import Any, Mapping
from uuid import UUID, uuid4

from sqlalchemy import text

from .canonical import canonical_json_bytes, canonical_json_sha256


_MAX_EVENTS = 10_000
_MAX_CASE_FINDINGS = 3_000
_MAX_EVENT_PAYLOAD_BYTES = 16_384
_MAX_REPORT_BYTES = 262_144
_MAX_ASSESSMENT_BYTES = 16_384
_IDEMPOTENCY_RE = re.compile(r"^[A-Za-z0-9._:-]{8,128}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")

_REVIEW_DECISIONS = frozenset({"CONCUR", "CHALLENGE", "INSUFFICIENT_EVIDENCE", "REQUEST_REASSESSMENT"})
_DISPOSITION_CODES = frozenset({
    "ACCEPT_RISK", "NO_ACTION_REQUIRED", "REMEDIATION_REQUIRED", "ESCALATE", "EVIDENCE_INSUFFICIENT",
})
_LIMITED_DISPOSITIONS = frozenset({"ESCALATE", "EVIDENCE_INSUFFICIENT"})
_CONFIRMED_DISPOSITIONS = frozenset({"ACCEPT_RISK", "NO_ACTION_REQUIRED"})
_DISPOSITION_DECISIONS = frozenset({"APPROVE", "REJECT"})
_CLOSE_OUTCOMES = frozenset({"ASSURANCE_CONFIRMED", "ASSURANCE_WITH_RESERVATIONS", "LIMITED_CLOSED"})
_REPORT_TYPES = frozenset({"INTERIM_ASSURANCE", "FINAL_ASSURANCE", "LIMITED_ASSURANCE"})
_EVENT_TYPES = frozenset({
    "CASE_OPENED", "REVIEW_RECORDED", "DISPOSITION_PROPOSED",
    "DISPOSITION_APPROVED", "DISPOSITION_REJECTED", "CASE_CLOSED",
    "REPORT_SNAPSHOT_CREATED",
})


class AssuranceError(RuntimeError):
    """Base error for an unsafe or invalid assurance operation."""


class AssuranceWorkspaceMismatch(AssuranceError):
    """The database transaction is not bound to the requested workspace."""


class AssuranceCaseNotFound(AssuranceError):
    """The requested case is not visible in the authorized workspace."""


class AssuranceSourceNotFound(AssuranceError):
    """The exact B4.2 reconciliation run or a source finding is not visible."""


class AssuranceConflict(AssuranceError):
    """A lifecycle, idempotency, independence, or evidence precondition failed."""


class AssuranceIntegrityError(AssuranceError):
    """The assurance event chain or source snapshot failed verification."""


@dataclass(frozen=True, slots=True)
class AssuranceCaseReceipt:
    workspace_id: int
    assurance_case_id: UUID
    reconciliation_run_id: UUID
    source_result_status: str
    source_reconciliation_digest_sha256: str
    source_finding_snapshot_sha256: str
    finding_count: int
    opened_by_user_id: int
    opened_at: datetime


@dataclass(frozen=True, slots=True)
class AssuranceReviewReceipt:
    workspace_id: int
    assurance_case_id: UUID
    review_id: UUID
    review_number: int
    reviewer_user_id: int
    decision: str
    review_sha256: str
    event_id: UUID
    event_sha256: str


@dataclass(frozen=True, slots=True)
class AssuranceEventReceipt:
    workspace_id: int
    assurance_case_id: UUID
    event_id: UUID
    event_type: str
    sequence_number: int
    event_sha256: str
    previous_event_sha256: str | None


@dataclass(frozen=True, slots=True)
class AssuranceReportReceipt:
    workspace_id: int
    assurance_case_id: UUID
    report_id: UUID
    version_number: int
    report_type: str
    report_sha256: str
    source_snapshot_sha256: str
    source_event_sha256: str
    event_id: UUID


_SELECT_WORKSPACE = text("""
SELECT NULLIF(current_setting('ttl.workspace_id', true), '')::integer
""")

_SELECT_RECONCILIATION = text("""
SELECT workspace_id, reconciliation_run_id, inventory_run_id, provider_id,
       scope_prefix, result_status, finding_count, critical_count, high_count,
       medium_count, informational_count, reconciliation_digest_sha256,
       completed_at
FROM public.ttl_artifact_integrity_reconciliation_runs_v2
WHERE workspace_id=:workspace_id AND reconciliation_run_id=:reconciliation_run_id
""")

_SELECT_RECONCILIATION_FINDINGS = text("""
SELECT workspace_id, reconciliation_run_id, finding_id, sequence_number,
       finding_code, severity, certainty, provider_id, object_key, version_id,
       artifact_id, artifact_version, expected_sha256, observed_sha256,
       expected_byte_length, observed_byte_length, detail_json
FROM public.ttl_artifact_integrity_reconciliation_findings_v2
WHERE workspace_id=:workspace_id AND reconciliation_run_id=:reconciliation_run_id
ORDER BY sequence_number, finding_id
""")

_SELECT_CASE = text("""
SELECT workspace_id, assurance_case_id, reconciliation_run_id, inventory_run_id,
       provider_id, source_result_status, source_reconciliation_digest_sha256,
       source_finding_count, source_finding_snapshot_sha256, scope_prefix,
       opened_by_user_id, idempotency_key, creation_request_sha256, opened_at
FROM public.ttl_artifact_integrity_assurance_cases_v2
WHERE workspace_id=:workspace_id AND assurance_case_id=:assurance_case_id
""")

_SELECT_CASE_BY_IDEMPOTENCY = text("""
SELECT workspace_id, assurance_case_id, reconciliation_run_id, opened_by_user_id,
       creation_request_sha256, source_reconciliation_digest_sha256,
       source_finding_snapshot_sha256, source_result_status, source_finding_count, opened_at
FROM public.ttl_artifact_integrity_assurance_cases_v2
WHERE workspace_id=:workspace_id AND idempotency_key=:idempotency_key
""")

_SELECT_CASE_BY_RECONCILIATION = text("""
SELECT assurance_case_id FROM public.ttl_artifact_integrity_assurance_cases_v2
WHERE workspace_id=:workspace_id AND reconciliation_run_id=:reconciliation_run_id
""")

_SELECT_CASE_FINDINGS = text("""
SELECT cf.workspace_id, cf.assurance_case_id, cf.reconciliation_run_id,
       cf.finding_id, cf.sequence_number, cf.source_finding_sha256,
       f.finding_code, f.severity, f.certainty, f.provider_id, f.object_key,
       f.version_id, f.artifact_id, f.artifact_version, f.expected_sha256,
       f.observed_sha256, f.expected_byte_length, f.observed_byte_length,
       f.detail_json
FROM public.ttl_artifact_integrity_assurance_case_findings_v2 cf
JOIN public.ttl_artifact_integrity_reconciliation_findings_v2 f
  ON f.workspace_id=cf.workspace_id
 AND f.reconciliation_run_id=cf.reconciliation_run_id
 AND f.finding_id=cf.finding_id
WHERE cf.workspace_id=:workspace_id AND cf.assurance_case_id=:assurance_case_id
ORDER BY cf.sequence_number, cf.finding_id
""")

_SELECT_REVIEWS = text("""
SELECT workspace_id, assurance_case_id, review_id, review_number,
       reviewer_user_id, review_decision, rationale, assessment_json,
       source_finding_snapshot_sha256, review_sha256, idempotency_key, created_at
FROM public.ttl_artifact_integrity_assurance_reviews_v2
WHERE workspace_id=:workspace_id AND assurance_case_id=:assurance_case_id
ORDER BY review_number, review_id
""")

_SELECT_REVIEW_BY_IDEMPOTENCY = text("""
SELECT review_id, review_number, reviewer_user_id, review_decision,
       review_sha256, idempotency_key
FROM public.ttl_artifact_integrity_assurance_reviews_v2
WHERE workspace_id=:workspace_id AND assurance_case_id=:assurance_case_id
  AND idempotency_key=:idempotency_key
""")

_SELECT_EVENTS = text("""
SELECT workspace_id, assurance_case_id, event_id, sequence_number,
       event_type, actor_user_id, related_finding_id, related_event_id,
       related_review_id, event_payload_json, event_payload_sha256,
       previous_event_sha256, event_sha256, idempotency_key, created_at
FROM public.ttl_artifact_integrity_assurance_events_v2
WHERE workspace_id=:workspace_id AND assurance_case_id=:assurance_case_id
ORDER BY sequence_number, event_id
LIMIT :max_events_plus_one
""")

_SELECT_EVENT_BY_IDEMPOTENCY = text("""
SELECT event_id, sequence_number, event_type, actor_user_id,
       event_payload_sha256, event_sha256, previous_event_sha256, idempotency_key
FROM public.ttl_artifact_integrity_assurance_events_v2
WHERE workspace_id=:workspace_id AND assurance_case_id=:assurance_case_id
  AND idempotency_key=:idempotency_key
""")

_SELECT_REPORT_BY_IDEMPOTENCY = text("""
SELECT report_id, version_number, report_type, report_document_json,
       report_sha256, source_snapshot_sha256, source_event_sequence_number,
       source_event_sha256, created_by_user_id, idempotency_key
FROM public.ttl_artifact_integrity_assurance_reports_v2
WHERE workspace_id=:workspace_id AND assurance_case_id=:assurance_case_id
  AND idempotency_key=:idempotency_key
""")

_SELECT_REPORT_VERSION = text("""
SELECT COALESCE(MAX(version_number), 0) AS current_version
FROM public.ttl_artifact_integrity_assurance_reports_v2
WHERE workspace_id=:workspace_id AND assurance_case_id=:assurance_case_id
""")

_INSERT_CASE = text("""
INSERT INTO public.ttl_artifact_integrity_assurance_cases_v2 (
    workspace_id, assurance_case_id, reconciliation_run_id, inventory_run_id,
    provider_id, source_result_status, source_reconciliation_digest_sha256,
    source_finding_count, source_finding_snapshot_sha256, scope_prefix,
    opened_by_user_id, idempotency_key, creation_request_sha256, opened_at
) VALUES (
    :workspace_id, :assurance_case_id, :reconciliation_run_id, :inventory_run_id,
    :provider_id, :source_result_status, :source_reconciliation_digest_sha256,
    :source_finding_count, :source_finding_snapshot_sha256, :scope_prefix,
    :opened_by_user_id, :idempotency_key, :creation_request_sha256, :opened_at
)
""")

_INSERT_CASE_FINDING = text("""
INSERT INTO public.ttl_artifact_integrity_assurance_case_findings_v2 (
    workspace_id, assurance_case_id, reconciliation_run_id, finding_id,
    sequence_number, source_finding_sha256
) VALUES (
    :workspace_id, :assurance_case_id, :reconciliation_run_id, :finding_id,
    :sequence_number, :source_finding_sha256
)
""")

_INSERT_REVIEW = text("""
INSERT INTO public.ttl_artifact_integrity_assurance_reviews_v2 (
    workspace_id, assurance_case_id, review_id, review_number, reviewer_user_id,
    review_decision, rationale, assessment_json,
    source_finding_snapshot_sha256, review_sha256, idempotency_key
) VALUES (
    :workspace_id, :assurance_case_id, :review_id, :review_number, :reviewer_user_id,
    :review_decision, :rationale, CAST(:assessment_json AS jsonb),
    :source_finding_snapshot_sha256, :review_sha256, :idempotency_key
)
""")

_INSERT_EVENT = text("""
INSERT INTO public.ttl_artifact_integrity_assurance_events_v2 (
    workspace_id, assurance_case_id, event_id, sequence_number, event_type,
    actor_user_id, related_finding_id, related_event_id, related_review_id,
    event_payload_json, event_payload_sha256, previous_event_sha256,
    event_sha256, idempotency_key, created_at
) VALUES (
    :workspace_id, :assurance_case_id, :event_id, :sequence_number, :event_type,
    :actor_user_id, :related_finding_id, :related_event_id, :related_review_id,
    CAST(:event_payload_json AS jsonb), :event_payload_sha256, :previous_event_sha256,
    :event_sha256, :idempotency_key, :created_at
)
""")

_INSERT_REPORT = text("""
INSERT INTO public.ttl_artifact_integrity_assurance_reports_v2 (
    workspace_id, assurance_case_id, report_id, version_number, report_type,
    report_document_json, report_sha256, source_snapshot_sha256,
    source_event_sequence_number, source_event_sha256, created_by_user_id,
    idempotency_key
) VALUES (
    :workspace_id, :assurance_case_id, :report_id, :version_number, :report_type,
    CAST(:report_document_json AS jsonb), :report_sha256, :source_snapshot_sha256,
    :source_event_sequence_number, :source_event_sha256, :created_by_user_id,
    :idempotency_key
)
""")


def _rows(result: Any) -> list[dict[str, Any]]:
    mappings = getattr(result, "mappings", None)
    if callable(mappings):
        return [dict(row) for row in mappings().all()]
    all_rows = getattr(result, "all", None)
    if callable(all_rows):
        return [dict(row._mapping) if hasattr(row, "_mapping") else dict(row) for row in all_rows()]
    return []


def _scalar(result: Any) -> Any:
    method = getattr(result, "scalar_one_or_none", None)
    if callable(method):
        return method()
    method = getattr(result, "scalar", None)
    if callable(method):
        return method()
    return None


def _json_object(value: Any, label: str) -> dict[str, Any]:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (TypeError, ValueError) as exc:
            raise AssuranceIntegrityError(f"{label} is not valid JSON") from exc
    if not isinstance(value, Mapping):
        raise AssuranceIntegrityError(f"{label} must be a JSON object")
    normalized = dict(value)
    # Canonicalization is also the strict recursive type/key validator.
    canonical_json_bytes(normalized)
    return normalized


def _json_text(value: Mapping[str, Any]) -> str:
    return canonical_json_bytes(value).decode("utf-8")


def _aware_datetime(value: Any, label: str) -> datetime:
    if isinstance(value, datetime):
        result = value
    elif isinstance(value, str):
        try:
            result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError as exc:
            raise AssuranceIntegrityError(f"{label} is not a valid timestamp") from exc
    else:
        raise AssuranceIntegrityError(f"{label} is not a timestamp")
    if result.tzinfo is None or result.utcoffset() is None:
        raise AssuranceIntegrityError(f"{label} must include a timezone")
    return result.astimezone(timezone.utc)


def _positive_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= 2_147_483_647:
        raise ValueError(f"{label} must be a positive PostgreSQL INTEGER")
    return value


def _idempotency(value: Any) -> str:
    text_value = str(value or "").strip()
    if not _IDEMPOTENCY_RE.fullmatch(text_value):
        raise ValueError("idempotency_key must be 8-128 safe ASCII characters")
    return text_value


def _derived_idempotency(prefix: str, value: str) -> str:
    # Keep prefixed event keys bounded even when the external key is 128 chars.
    suffix = sha256(value.encode("ascii")).hexdigest()[:48]
    return f"{prefix}:{suffix}"


def _rationale(value: Any, label: str = "rationale") -> str:
    text_value = str(value or "").strip()
    if not 16 <= len(text_value) <= 4000 or "\x00" in text_value:
        raise ValueError(f"{label} must contain 16-4000 characters")
    return text_value


def _assert_workspace(session: Any, workspace_id: int) -> None:
    workspace_id = _positive_int(workspace_id, "workspace_id")
    if not callable(getattr(session, "execute", None)):
        raise TypeError("session must provide SQLAlchemy execute")
    current_workspace = _scalar(session.execute(_SELECT_WORKSPACE))
    if current_workspace is None or int(current_workspace) != workspace_id:
        raise AssuranceWorkspaceMismatch(
            "transaction-local ttl.workspace_id is missing or differs from requested workspace"
        )


def _case_row(session: Any, workspace_id: int, case_id: UUID) -> dict[str, Any]:
    rows = _rows(session.execute(_SELECT_CASE, {
        "workspace_id": workspace_id, "assurance_case_id": case_id,
    }))
    if len(rows) != 1:
        raise AssuranceCaseNotFound("assurance case is not visible in the authorized workspace")
    return rows[0]


def _finding_payload(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "finding_id": str(row["finding_id"]),
        "sequence_number": int(row["sequence_number"]),
        "finding_code": str(row["finding_code"]),
        "severity": str(row["severity"]),
        "certainty": str(row["certainty"]),
        "provider_id": str(row["provider_id"]),
        "object_key": row.get("object_key"),
        "version_id": row.get("version_id"),
        "artifact_id": str(row["artifact_id"]) if row.get("artifact_id") is not None else None,
        "artifact_version": int(row["artifact_version"]) if row.get("artifact_version") is not None else None,
        "expected_sha256": str(row["expected_sha256"]).lower() if row.get("expected_sha256") else None,
        "observed_sha256": str(row["observed_sha256"]).lower() if row.get("observed_sha256") else None,
        "expected_byte_length": int(row["expected_byte_length"]) if row.get("expected_byte_length") is not None else None,
        "observed_byte_length": int(row["observed_byte_length"]) if row.get("observed_byte_length") is not None else None,
        "detail": _json_object(row.get("detail_json") or {}, "reconciliation finding detail"),
    }


def _finding_snapshot(rows: list[dict[str, Any]]) -> tuple[str, list[tuple[dict[str, Any], str]]]:
    materialized: list[tuple[dict[str, Any], str]] = []
    payloads: list[dict[str, Any]] = []
    for row in rows:
        payload = _finding_payload(row)
        digest = canonical_json_sha256(payload)
        materialized.append((row, digest))
        payloads.append(payload)
    payloads.sort(key=lambda item: (int(item["sequence_number"]), str(item["finding_id"])))
    return canonical_json_sha256(payloads), materialized


def _event_material(
    *, workspace_id: int, case_id: UUID, event_id: UUID, sequence_number: int,
    event_type: str, actor_user_id: int, payload: Mapping[str, Any],
    previous_event_sha256: str | None, created_at: datetime,
) -> dict[str, Any]:
    return {
        "workspace_id": workspace_id,
        "assurance_case_id": str(case_id),
        "event_id": str(event_id),
        "sequence_number": sequence_number,
        "event_type": event_type,
        "actor_user_id": actor_user_id,
        "event_payload": dict(payload),
        "previous_event_sha256": previous_event_sha256,
        "created_at": created_at,
    }


def _verified_event_chain(
    session: Any, workspace_id: int, case_id: UUID, *, allow_empty: bool = False,
) -> list[dict[str, Any]]:
    events = _rows(session.execute(_SELECT_EVENTS, {
        "workspace_id": workspace_id,
        "assurance_case_id": case_id,
        "max_events_plus_one": _MAX_EVENTS + 1,
    }))
    if len(events) > _MAX_EVENTS:
        raise AssuranceIntegrityError("assurance event chain exceeds the configured verification limit")
    previous: str | None = None
    verified: list[dict[str, Any]] = []
    for expected_sequence, row in enumerate(events, start=1):
        sequence = int(row["sequence_number"])
        if sequence != expected_sequence:
            raise AssuranceIntegrityError("assurance event sequence contains a gap or duplicate")
        stored_previous = str(row["previous_event_sha256"]) if row.get("previous_event_sha256") else None
        if stored_previous != previous:
            raise AssuranceIntegrityError("assurance event previous-hash link does not match")
        event_type = str(row["event_type"])
        if event_type not in _EVENT_TYPES:
            raise AssuranceIntegrityError("assurance event chain contains an unsupported event type")
        payload = _json_object(row.get("event_payload_json") or {}, "assurance event payload")
        payload_hash = canonical_json_sha256(payload)
        if payload_hash != str(row["event_payload_sha256"]).lower():
            raise AssuranceIntegrityError("assurance event payload digest mismatch")
        created_at = _aware_datetime(row["created_at"], "assurance event created_at")
        event_id = UUID(str(row["event_id"]))
        material = _event_material(
            workspace_id=workspace_id,
            case_id=case_id,
            event_id=event_id,
            sequence_number=sequence,
            event_type=event_type,
            actor_user_id=int(row["actor_user_id"]),
            payload=payload,
            previous_event_sha256=previous,
            created_at=created_at,
        )
        computed_hash = canonical_json_sha256(material)
        if computed_hash != str(row["event_sha256"]).lower():
            raise AssuranceIntegrityError("assurance event hash-chain digest mismatch")
        normalized = dict(row)
        normalized["event_payload_json"] = payload
        normalized["created_at"] = created_at
        normalized["event_id"] = event_id
        normalized["event_sha256"] = computed_hash
        normalized["previous_event_sha256"] = previous
        verified.append(normalized)
        previous = computed_hash
    if not verified:
        if allow_empty:
            return verified
        raise AssuranceIntegrityError("assurance case event chain is empty")
    if verified[0]["event_type"] != "CASE_OPENED":
        raise AssuranceIntegrityError("assurance case must begin with exactly one CASE_OPENED event")
    if sum(1 for event in verified if event["event_type"] == "CASE_OPENED") != 1:
        raise AssuranceIntegrityError("assurance case event chain must contain exactly one CASE_OPENED event")
    return verified


def _lock_case(session: Any, workspace_id: int, case_id: UUID) -> None:
    lock_key = f"ttl.artifact-integrity.b4.3:{workspace_id}:{case_id}"
    session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"), {"lock_key": lock_key})


def _existing_event_receipt(
    session: Any, *, workspace_id: int, case_id: UUID, event_type: str,
    actor_user_id: int, payload: Mapping[str, Any], idempotency_key: str,
) -> AssuranceEventReceipt | None:
    """Return an existing event only when the complete idempotent request matches."""
    key = _idempotency(idempotency_key)
    payload_digest = canonical_json_sha256(_json_object(payload, "event payload"))
    prior = _rows(session.execute(_SELECT_EVENT_BY_IDEMPOTENCY, {
        "workspace_id": workspace_id,
        "assurance_case_id": case_id,
        "idempotency_key": key,
    }))
    if not prior:
        return None
    item = prior[0]
    if (
        str(item["event_type"]) != event_type
        or int(item["actor_user_id"]) != actor_user_id
        or str(item["event_payload_sha256"]).lower() != payload_digest
    ):
        raise AssuranceConflict("idempotency key was already used for a different assurance event")
    chain = _verified_event_chain(session, workspace_id, case_id)
    verified_prior = next((event for event in chain if str(event["event_id"]) == str(item["event_id"])), None)
    if verified_prior is None:
        raise AssuranceIntegrityError("idempotent assurance event is missing from the verified event chain")
    return AssuranceEventReceipt(
        workspace_id, case_id, verified_prior["event_id"], event_type,
        int(verified_prior["sequence_number"]), verified_prior["event_sha256"],
        verified_prior["previous_event_sha256"],
    )


def _append_event(
    session: Any, *, workspace_id: int, case_id: UUID, event_type: str,
    actor_user_id: int, payload: Mapping[str, Any], idempotency_key: str,
    related_finding_id: UUID | None = None, related_event_id: UUID | None = None,
    related_review_id: UUID | None = None,
) -> AssuranceEventReceipt:
    actor_user_id = _positive_int(actor_user_id, "actor_user_id")
    if event_type not in _EVENT_TYPES:
        raise ValueError("unsupported assurance event type")
    idempotency_key = _idempotency(idempotency_key)
    normalized_payload = _json_object(payload, "event payload")
    payload_text = _json_text(normalized_payload)
    if len(payload_text.encode("utf-8")) > _MAX_EVENT_PAYLOAD_BYTES:
        raise ValueError("assurance event payload exceeds the 16 KiB bound")
    payload_digest = canonical_json_sha256(normalized_payload)
    _lock_case(session, workspace_id, case_id)

    prior = _rows(session.execute(_SELECT_EVENT_BY_IDEMPOTENCY, {
        "workspace_id": workspace_id,
        "assurance_case_id": case_id,
        "idempotency_key": idempotency_key,
    }))
    if prior:
        item = prior[0]
        if (
            str(item["event_type"]) != event_type
            or int(item["actor_user_id"]) != actor_user_id
            or str(item["event_payload_sha256"]).lower() != payload_digest
        ):
            raise AssuranceConflict("idempotency key was already used for a different assurance event")
        chain = _verified_event_chain(session, workspace_id, case_id)
        verified_prior = next((event for event in chain if str(event["event_id"]) == str(item["event_id"])), None)
        if verified_prior is None:
            raise AssuranceIntegrityError("idempotent assurance event is missing from the verified event chain")
        return AssuranceEventReceipt(
            workspace_id, case_id, verified_prior["event_id"], event_type,
            int(verified_prior["sequence_number"]), verified_prior["event_sha256"],
            verified_prior["previous_event_sha256"],
        )

    chain = _verified_event_chain(
        session, workspace_id, case_id, allow_empty=(event_type == "CASE_OPENED")
    )
    if event_type == "CASE_OPENED" and chain:
        raise AssuranceConflict("assurance case already has an opening event")
    if event_type != "CASE_OPENED" and not chain:
        raise AssuranceIntegrityError("cannot append a lifecycle event before CASE_OPENED")
    if any(event["event_type"] == "CASE_CLOSED" for event in chain) and event_type != "REPORT_SNAPSHOT_CREATED":
        raise AssuranceConflict("closed assurance cases accept no further lifecycle actions; versioned report snapshots remain permitted")
    if len(chain) >= _MAX_EVENTS:
        raise AssuranceConflict(f"assurance event chain has reached the {_MAX_EVENTS}-event limit")
    previous = chain[-1]["event_sha256"] if chain else None
    sequence = len(chain) + 1
    event_id = uuid4()
    created_at = datetime.now(timezone.utc)
    material = _event_material(
        workspace_id=workspace_id,
        case_id=case_id,
        event_id=event_id,
        sequence_number=sequence,
        event_type=event_type,
        actor_user_id=actor_user_id,
        payload=normalized_payload,
        previous_event_sha256=previous,
        created_at=created_at,
    )
    event_hash = canonical_json_sha256(material)
    session.execute(_INSERT_EVENT, {
        "workspace_id": workspace_id,
        "assurance_case_id": case_id,
        "event_id": event_id,
        "sequence_number": sequence,
        "event_type": event_type,
        "actor_user_id": actor_user_id,
        "related_finding_id": related_finding_id,
        "related_event_id": related_event_id,
        "related_review_id": related_review_id,
        "event_payload_json": _json_text(normalized_payload),
        "event_payload_sha256": payload_digest,
        "previous_event_sha256": previous,
        "event_sha256": event_hash,
        "idempotency_key": idempotency_key,
        "created_at": created_at,
    })
    return AssuranceEventReceipt(workspace_id, case_id, event_id, event_type, sequence, event_hash, previous)


def _proposal_states(events: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Replay the proposal/decision stream and reject impossible transitions."""
    states: dict[str, dict[str, Any]] = {}
    pending_by_finding: dict[str, str] = {}
    approved_by_finding: set[str] = set()
    for event in events:
        event_type = str(event["event_type"])
        payload = event["event_payload_json"]
        if event_type == "DISPOSITION_PROPOSED":
            finding_id = str(payload.get("finding_id") or "")
            proposal_id = str(event["event_id"])
            if not finding_id or finding_id in pending_by_finding or finding_id in approved_by_finding:
                raise AssuranceIntegrityError("disposition proposal stream contains a duplicate or impossible finding transition")
            disposition_code = str(payload.get("disposition_code") or "")
            if disposition_code not in _DISPOSITION_CODES:
                raise AssuranceIntegrityError("disposition proposal stream contains an unsupported disposition")
            _rationale(payload.get("rationale"), "disposition rationale")
            states[proposal_id] = {
                "proposal_event_id": proposal_id,
                "finding_id": finding_id,
                "disposition_code": disposition_code,
                "proposed_by_user_id": int(event["actor_user_id"]),
                "decision": None,
            }
            pending_by_finding[finding_id] = proposal_id
        elif event_type in {"DISPOSITION_APPROVED", "DISPOSITION_REJECTED"}:
            proposal_id = str(event.get("related_event_id") or "")
            state = states.get(proposal_id)
            if state is None or state["decision"] is not None:
                raise AssuranceIntegrityError("disposition decision stream references a missing or already-decided proposal")
            if pending_by_finding.get(state["finding_id"]) != proposal_id:
                raise AssuranceIntegrityError("disposition decision does not match the pending proposal for its finding")
            expected_decision = "APPROVE" if event_type == "DISPOSITION_APPROVED" else "REJECT"
            if str(payload.get("proposal_event_id")) != proposal_id or str(payload.get("decision")) != expected_decision:
                raise AssuranceIntegrityError("disposition decision payload does not match its event type/reference")
            _rationale(payload.get("rationale"), "disposition decision rationale")
            state["decision"] = "APPROVED" if event_type == "DISPOSITION_APPROVED" else "REJECTED"
            state["decided_by_user_id"] = int(event["actor_user_id"])
            state["decision_event_id"] = str(event["event_id"])
            pending_by_finding.pop(state["finding_id"], None)
            if state["decision"] == "APPROVED":
                approved_by_finding.add(state["finding_id"])
    return states


def _report_assurance_summary(
    case: Mapping[str, Any],
    findings: list[dict[str, Any]],
    reviews: list[dict[str, Any]],
    events: list[dict[str, Any]],
    source_event_sequence_number: int,
) -> dict[str, Any]:
    """Derive report facts from a verified event prefix, never caller narrative."""
    if isinstance(source_event_sequence_number, bool) or not isinstance(source_event_sequence_number, int):
        raise AssuranceIntegrityError("report source event sequence must be an integer")
    if not 1 <= source_event_sequence_number <= len(events):
        raise AssuranceIntegrityError("report source event sequence is outside the verified event chain")
    prefix = events[:source_event_sequence_number]
    source_head = prefix[-1]
    severity_names = ("CRITICAL", "HIGH", "MEDIUM", "INFORMATIONAL")
    certainty_names = ("CONFIRMED", "CANDIDATE", "PROVISIONAL", "OBSERVED")
    severity_counts = {
        name: sum(1 for finding in findings if str(finding["severity"]) == name)
        for name in severity_names
    }
    certainty_counts = {
        name: sum(1 for finding in findings if str(finding["certainty"]) == name)
        for name in certainty_names
    }
    review_event_ids = {
        str(event.get("related_review_id"))
        for event in prefix if event["event_type"] == "REVIEW_RECORDED"
    }
    applicable_reviews = [review for review in reviews if str(review["review_id"]) in review_event_ids]
    review_decision_counts = {
        name: sum(1 for review in applicable_reviews if str(review["review_decision"]) == name)
        for name in sorted(_REVIEW_DECISIONS)
    }
    proposal_states = _proposal_states(prefix)
    disposition_counts: dict[str, dict[str, int]] = {
        code: {"proposed": 0, "approved": 0, "rejected": 0, "pending": 0}
        for code in sorted(_DISPOSITION_CODES)
    }
    for state in proposal_states.values():
        bucket = disposition_counts[state["disposition_code"]]
        bucket["proposed"] += 1
        if state["decision"] == "APPROVED":
            bucket["approved"] += 1
        elif state["decision"] == "REJECTED":
            bucket["rejected"] += 1
        else:
            bucket["pending"] += 1
    close_event = next((event for event in reversed(prefix) if event["event_type"] == "CASE_CLOSED"), None)
    return {
        "source_result_status": str(case["source_result_status"]),
        "source_reconciliation_digest_sha256": str(case["source_reconciliation_digest_sha256"]).lower(),
        "source_finding_snapshot_sha256": str(case["source_finding_snapshot_sha256"]).lower(),
        "finding_count": len(findings),
        "finding_severity_counts": severity_counts,
        "finding_certainty_counts": certainty_counts,
        "review_count": len(applicable_reviews),
        "review_decision_counts": review_decision_counts,
        "disposition_proposal_count": len(proposal_states),
        "disposition_counts_by_code": disposition_counts,
        "approved_disposition_count": sum(item["approved"] for item in disposition_counts.values()),
        "rejected_disposition_count": sum(item["rejected"] for item in disposition_counts.values()),
        "pending_disposition_count": sum(item["pending"] for item in disposition_counts.values()),
        "case_lifecycle_state": "CLOSED" if close_event is not None else "OPEN",
        "close_outcome": str(close_event["event_payload_json"].get("outcome")) if close_event is not None else None,
        "event_chain_head_sequence_number": int(source_head["sequence_number"]),
        "event_chain_head_sha256": str(source_head["event_sha256"]).lower(),
        "finding_snapshot_verified": True,
        "event_chain_verified": True,
        "automatic_object_disposition": False,
    }


def open_assurance_case(
    session: Any,
    workspace_id: int,
    reconciliation_run_id: UUID,
    *,
    actor_user_id: int,
    idempotency_key: str,
) -> AssuranceCaseReceipt:
    """Open one assurance case over one exact B4.2 reconciliation run.

    A single case is allowed per workspace/reconciliation run. All immutable
    B4.2 findings are linked by exact composite identity; no source row is copied
    or modified. The caller owns the transaction and must commit or roll back.
    """
    _assert_workspace(session, workspace_id)
    actor_user_id = _positive_int(actor_user_id, "actor_user_id")
    if not isinstance(reconciliation_run_id, UUID):
        raise TypeError("reconciliation_run_id must be a UUID")
    idempotency_key = _idempotency(idempotency_key)

    # Serialize case creation per exact source reconciliation run.
    source_lock = f"ttl.artifact-integrity.b4.3.source:{workspace_id}:{reconciliation_run_id}"
    session.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:lock_key, 0))"), {"lock_key": source_lock})

    run_rows = _rows(session.execute(_SELECT_RECONCILIATION, {
        "workspace_id": workspace_id,
        "reconciliation_run_id": reconciliation_run_id,
    }))
    if len(run_rows) != 1:
        raise AssuranceSourceNotFound("exact B4.2 reconciliation run is not visible in the authorized workspace")
    run = run_rows[0]
    if int(run["workspace_id"]) != workspace_id:
        raise AssuranceWorkspaceMismatch("reconciliation run belongs to a different workspace")
    result_status = str(run["result_status"] or "").upper()
    if result_status not in {"COMPLETE", "LIMITED"}:
        raise AssuranceConflict("B4.2 reconciliation result status is not eligible for assurance review")
    expected_prefix = f"workspaces/{workspace_id}/"
    if str(run["scope_prefix"] or "") != expected_prefix:
        raise AssuranceConflict("B4.2 reconciliation scope does not equal the authorized workspace prefix")
    source_digest = str(run["reconciliation_digest_sha256"] or "").lower()
    if not _SHA256_RE.fullmatch(source_digest):
        raise AssuranceIntegrityError("B4.2 reconciliation digest is missing or invalid")

    finding_rows = _rows(session.execute(_SELECT_RECONCILIATION_FINDINGS, {
        "workspace_id": workspace_id,
        "reconciliation_run_id": reconciliation_run_id,
    }))
    if len(finding_rows) != int(run["finding_count"]):
        raise AssuranceIntegrityError("B4.2 finding count does not match the reconciliation run summary")
    severity_counts = {
        "CRITICAL": sum(1 for row in finding_rows if str(row["severity"]) == "CRITICAL"),
        "HIGH": sum(1 for row in finding_rows if str(row["severity"]) == "HIGH"),
        "MEDIUM": sum(1 for row in finding_rows if str(row["severity"]) == "MEDIUM"),
        "INFORMATIONAL": sum(1 for row in finding_rows if str(row["severity"]) == "INFORMATIONAL"),
    }
    for severity, column in (
        ("CRITICAL", "critical_count"), ("HIGH", "high_count"),
        ("MEDIUM", "medium_count"), ("INFORMATIONAL", "informational_count"),
    ):
        if severity_counts[severity] != int(run[column]):
            raise AssuranceIntegrityError(f"B4.2 {severity} finding count does not match the run summary")

    if len(finding_rows) > _MAX_CASE_FINDINGS:
        raise AssuranceConflict(
            f"reconciliation run exceeds the B4.3 bounded case limit of {_MAX_CASE_FINDINGS} findings"
        )
    finding_snapshot_sha, finding_digests = _finding_snapshot(finding_rows)
    request_digest = canonical_json_sha256({
        "workspace_id": workspace_id,
        "reconciliation_run_id": reconciliation_run_id,
        "source_reconciliation_digest_sha256": source_digest,
        "source_finding_snapshot_sha256": finding_snapshot_sha,
        "actor_user_id": actor_user_id,
    })

    prior_by_key = _rows(session.execute(_SELECT_CASE_BY_IDEMPOTENCY, {
        "workspace_id": workspace_id, "idempotency_key": idempotency_key,
    }))
    if prior_by_key:
        prior = prior_by_key[0]
        if str(prior["creation_request_sha256"]).lower() != request_digest or int(prior["opened_by_user_id"]) != actor_user_id:
            raise AssuranceConflict("case idempotency key was already used for a different creation request")
        get_assurance_case_bundle(session, workspace_id, UUID(str(prior["assurance_case_id"])))
        return AssuranceCaseReceipt(
            workspace_id, UUID(str(prior["assurance_case_id"])), UUID(str(prior["reconciliation_run_id"])),
            str(prior["source_result_status"]), str(prior["source_reconciliation_digest_sha256"]).lower(),
            str(prior["source_finding_snapshot_sha256"]).lower(), int(prior["source_finding_count"]),
            actor_user_id, _aware_datetime(prior["opened_at"], "case opened_at"),
        )

    existing = _rows(session.execute(_SELECT_CASE_BY_RECONCILIATION, {
        "workspace_id": workspace_id, "reconciliation_run_id": reconciliation_run_id,
    }))
    if existing:
        raise AssuranceConflict("an assurance case already exists for this B4.2 reconciliation run")

    case_id = uuid4()
    opened_at = datetime.now(timezone.utc)
    session.execute(_INSERT_CASE, {
        "workspace_id": workspace_id,
        "assurance_case_id": case_id,
        "reconciliation_run_id": reconciliation_run_id,
        "inventory_run_id": run["inventory_run_id"],
        "provider_id": run["provider_id"],
        "source_result_status": result_status,
        "source_reconciliation_digest_sha256": source_digest,
        "source_finding_count": len(finding_rows),
        "source_finding_snapshot_sha256": finding_snapshot_sha,
        "scope_prefix": expected_prefix,
        "opened_by_user_id": actor_user_id,
        "idempotency_key": idempotency_key,
        "creation_request_sha256": request_digest,
        "opened_at": opened_at,
    })
    if finding_digests:
        session.execute(_INSERT_CASE_FINDING, [
            {
                "workspace_id": workspace_id,
                "assurance_case_id": case_id,
                "reconciliation_run_id": reconciliation_run_id,
                "finding_id": row["finding_id"],
                "sequence_number": int(row["sequence_number"]),
                "source_finding_sha256": finding_digest,
            }
            for row, finding_digest in finding_digests
        ])
    _append_event(
        session,
        workspace_id=workspace_id,
        case_id=case_id,
        event_type="CASE_OPENED",
        actor_user_id=actor_user_id,
        payload={
            "reconciliation_run_id": str(reconciliation_run_id),
            "source_result_status": result_status,
            "source_reconciliation_digest_sha256": source_digest,
            "source_finding_snapshot_sha256": finding_snapshot_sha,
            "finding_count": len(finding_rows),
            "automatic_disposition": False,
        },
        idempotency_key=_derived_idempotency("open", idempotency_key),
    )
    return AssuranceCaseReceipt(
        workspace_id, case_id, reconciliation_run_id, result_status, source_digest,
        finding_snapshot_sha, len(finding_rows), actor_user_id, opened_at,
    )


def submit_assurance_review(
    session: Any,
    workspace_id: int,
    assurance_case_id: UUID,
    *,
    reviewer_user_id: int,
    decision: str,
    rationale: str,
    assessment: Mapping[str, Any],
    idempotency_key: str,
) -> AssuranceReviewReceipt:
    """Append an independent review bound to the exact case finding snapshot."""
    _assert_workspace(session, workspace_id)
    reviewer_user_id = _positive_int(reviewer_user_id, "reviewer_user_id")
    if not isinstance(assurance_case_id, UUID):
        raise TypeError("assurance_case_id must be a UUID")
    decision = str(decision or "").strip().upper()
    if decision not in _REVIEW_DECISIONS:
        raise ValueError(f"decision must be one of {sorted(_REVIEW_DECISIONS)}")
    rationale = _rationale(rationale)
    idempotency_key = _idempotency(idempotency_key)
    assessment_json = _json_object(assessment, "review assessment")
    assessment_text = _json_text(assessment_json)
    if len(assessment_text.encode("utf-8")) > _MAX_ASSESSMENT_BYTES:
        raise ValueError("review assessment exceeds the 16 KiB bound")

    _lock_case(session, workspace_id, assurance_case_id)
    verified_bundle = get_assurance_case_bundle(session, workspace_id, assurance_case_id)
    case = verified_bundle["case"]
    events = verified_bundle["events"]
    if reviewer_user_id == int(case["opened_by_user_id"]):
        raise AssuranceConflict("case opener cannot act as the independent assurance reviewer")

    review_payload = {
        "decision": decision,
        "rationale": rationale,
        "assessment": assessment_json,
        "source_finding_snapshot_sha256": str(case["source_finding_snapshot_sha256"]).lower(),
        "reviewer_user_id": reviewer_user_id,
    }
    review_digest = canonical_json_sha256(review_payload)
    prior = _rows(session.execute(_SELECT_REVIEW_BY_IDEMPOTENCY, {
        "workspace_id": workspace_id,
        "assurance_case_id": assurance_case_id,
        "idempotency_key": idempotency_key,
    }))
    if prior:
        item = prior[0]
        if str(item["review_sha256"]).lower() != review_digest or int(item["reviewer_user_id"]) != reviewer_user_id:
            raise AssuranceConflict("review idempotency key was already used for a different request")
        linked = next((event for event in events if str(event.get("related_review_id")) == str(item["review_id"])), None)
        if linked is None:
            raise AssuranceIntegrityError("persisted review is not bound to an assurance event")
        return AssuranceReviewReceipt(
            workspace_id, assurance_case_id, UUID(str(item["review_id"])), int(item["review_number"]),
            reviewer_user_id, decision, review_digest, linked["event_id"], linked["event_sha256"],
        )

    if any(event["event_type"] == "CASE_CLOSED" for event in events):
        raise AssuranceConflict("closed assurance cases cannot receive additional reviews")

    review_rows = _rows(session.execute(_SELECT_REVIEWS, {
        "workspace_id": workspace_id, "assurance_case_id": assurance_case_id,
    }))
    review_number = max((int(row["review_number"]) for row in review_rows), default=0) + 1
    review_id = uuid4()
    session.execute(_INSERT_REVIEW, {
        "workspace_id": workspace_id,
        "assurance_case_id": assurance_case_id,
        "review_id": review_id,
        "review_number": review_number,
        "reviewer_user_id": reviewer_user_id,
        "review_decision": decision,
        "rationale": rationale,
        "assessment_json": assessment_text,
        "source_finding_snapshot_sha256": case["source_finding_snapshot_sha256"],
        "review_sha256": review_digest,
        "idempotency_key": idempotency_key,
    })
    event = _append_event(
        session,
        workspace_id=workspace_id,
        case_id=assurance_case_id,
        event_type="REVIEW_RECORDED",
        actor_user_id=reviewer_user_id,
        payload={"review_id": str(review_id), "review_number": review_number, "review_decision": decision, "review_sha256": review_digest},
        idempotency_key=_derived_idempotency("review", idempotency_key),
        related_review_id=review_id,
    )
    return AssuranceReviewReceipt(
        workspace_id, assurance_case_id, review_id, review_number, reviewer_user_id,
        decision, review_digest, event.event_id, event.event_sha256,
    )


def propose_assurance_disposition(
    session: Any,
    workspace_id: int,
    assurance_case_id: UUID,
    *,
    actor_user_id: int,
    finding_id: UUID,
    disposition_code: str,
    rationale: str,
    idempotency_key: str,
) -> AssuranceEventReceipt:
    """Propose a finding disposition; this never mutates an object or artifact."""
    _assert_workspace(session, workspace_id)
    actor_user_id = _positive_int(actor_user_id, "actor_user_id")
    if not isinstance(assurance_case_id, UUID) or not isinstance(finding_id, UUID):
        raise TypeError("assurance_case_id and finding_id must be UUID values")
    disposition_code = str(disposition_code or "").strip().upper()
    if disposition_code not in _DISPOSITION_CODES:
        raise ValueError(f"disposition_code must be one of {sorted(_DISPOSITION_CODES)}")
    rationale = _rationale(rationale)
    idempotency_key = _idempotency(idempotency_key)

    payload = {"finding_id": str(finding_id), "disposition_code": disposition_code, "rationale": rationale}
    event_key = _derived_idempotency("disposition-proposal", idempotency_key)
    _lock_case(session, workspace_id, assurance_case_id)
    verified_bundle = get_assurance_case_bundle(session, workspace_id, assurance_case_id)
    case = verified_bundle["case"]
    events = verified_bundle["events"]
    prior_event = _existing_event_receipt(
        session, workspace_id=workspace_id, case_id=assurance_case_id,
        event_type="DISPOSITION_PROPOSED", actor_user_id=actor_user_id,
        payload=payload, idempotency_key=event_key,
    )
    if prior_event is not None:
        return prior_event
    if any(event["event_type"] == "CASE_CLOSED" for event in events):
        raise AssuranceConflict("closed assurance cases cannot receive disposition proposals")
    if not any(row["event_type"] == "REVIEW_RECORDED" for row in events):
        raise AssuranceConflict("at least one independent review is required before disposition")
    if not any(str(row.get("finding_id")) == str(finding_id) for row in _rows(session.execute(_SELECT_CASE_FINDINGS, {
        "workspace_id": workspace_id, "assurance_case_id": assurance_case_id,
    }))):
        raise AssuranceSourceNotFound("finding is not linked to this assurance case")
    if str(case["source_result_status"]) == "LIMITED" and disposition_code not in _LIMITED_DISPOSITIONS:
        raise AssuranceConflict("LIMITED B4.2 evidence permits only ESCALATE or EVIDENCE_INSUFFICIENT dispositions")

    states = _proposal_states(events)
    for state in states.values():
        if state["finding_id"] == str(finding_id):
            if state["decision"] is None:
                raise AssuranceConflict("a disposition proposal for this finding is already pending")
            if state["decision"] == "APPROVED":
                raise AssuranceConflict("this finding already has an approved disposition in this assurance case")

    return _append_event(
        session,
        workspace_id=workspace_id,
        case_id=assurance_case_id,
        event_type="DISPOSITION_PROPOSED",
        actor_user_id=actor_user_id,
        payload=payload,
        idempotency_key=event_key,
        related_finding_id=finding_id,
    )


def decide_assurance_disposition(
    session: Any,
    workspace_id: int,
    assurance_case_id: UUID,
    *,
    approver_user_id: int,
    proposal_event_id: UUID,
    decision: str,
    rationale: str,
    idempotency_key: str,
) -> AssuranceEventReceipt:
    """Approve/reject one proposal using a different independent reviewer."""
    _assert_workspace(session, workspace_id)
    approver_user_id = _positive_int(approver_user_id, "approver_user_id")
    if not isinstance(assurance_case_id, UUID) or not isinstance(proposal_event_id, UUID):
        raise TypeError("assurance_case_id and proposal_event_id must be UUID values")
    decision = str(decision or "").strip().upper()
    if decision not in _DISPOSITION_DECISIONS:
        raise ValueError(f"decision must be one of {sorted(_DISPOSITION_DECISIONS)}")
    rationale = _rationale(rationale)
    idempotency_key = _idempotency(idempotency_key)

    payload = {"proposal_event_id": str(proposal_event_id), "decision": decision, "rationale": rationale}
    event_type = "DISPOSITION_APPROVED" if decision == "APPROVE" else "DISPOSITION_REJECTED"
    event_key = _derived_idempotency("disposition-decision", idempotency_key)
    _lock_case(session, workspace_id, assurance_case_id)
    verified_bundle = get_assurance_case_bundle(session, workspace_id, assurance_case_id)
    case = verified_bundle["case"]
    events = verified_bundle["events"]
    prior_event = _existing_event_receipt(
        session, workspace_id=workspace_id, case_id=assurance_case_id,
        event_type=event_type, actor_user_id=approver_user_id,
        payload=payload, idempotency_key=event_key,
    )
    if prior_event is not None:
        return prior_event
    if any(event["event_type"] == "CASE_CLOSED" for event in events):
        raise AssuranceConflict("closed assurance cases cannot receive disposition decisions")
    proposal = next((event for event in events if str(event["event_id"]) == str(proposal_event_id)), None)
    if proposal is None or proposal["event_type"] != "DISPOSITION_PROPOSED":
        raise AssuranceSourceNotFound("exact disposition proposal event is not present in this assurance case")
    state = _proposal_states(events).get(str(proposal_event_id))
    if state is None or state["decision"] is not None:
        raise AssuranceConflict("disposition proposal is already decided or invalid")
    if approver_user_id in {int(case["opened_by_user_id"]), int(state["proposed_by_user_id"])}:
        raise AssuranceConflict("case opener or disposition proposer cannot approve/reject their own proposal")
    reviews = _rows(session.execute(_SELECT_REVIEWS, {
        "workspace_id": workspace_id, "assurance_case_id": assurance_case_id,
    }))
    if not any(int(row["reviewer_user_id"]) == approver_user_id and str(row["review_decision"]) == "CONCUR" for row in reviews):
        raise AssuranceConflict("disposition approver must have an independent CONCUR review on this case")
    return _append_event(
        session,
        workspace_id=workspace_id,
        case_id=assurance_case_id,
        event_type=event_type,
        actor_user_id=approver_user_id,
        payload=payload,
        idempotency_key=event_key,
        related_event_id=proposal_event_id,
    )


def close_assurance_case(
    session: Any,
    workspace_id: int,
    assurance_case_id: UUID,
    *,
    actor_user_id: int,
    outcome: str,
    rationale: str,
    idempotency_key: str,
) -> AssuranceEventReceipt:
    """Close a fully reviewed case with approved finding dispositions.

    LIMITED source runs may close only as LIMITED_CLOSED, and only when each
    finding's approved disposition is ESCALATE or EVIDENCE_INSUFFICIENT.
    """
    _assert_workspace(session, workspace_id)
    actor_user_id = _positive_int(actor_user_id, "actor_user_id")
    if not isinstance(assurance_case_id, UUID):
        raise TypeError("assurance_case_id must be a UUID")
    outcome = str(outcome or "").strip().upper()
    if outcome not in _CLOSE_OUTCOMES:
        raise ValueError(f"outcome must be one of {sorted(_CLOSE_OUTCOMES)}")
    rationale = _rationale(rationale)
    idempotency_key = _idempotency(idempotency_key)

    _lock_case(session, workspace_id, assurance_case_id)
    verified_bundle = get_assurance_case_bundle(session, workspace_id, assurance_case_id)
    case = verified_bundle["case"]
    events = verified_bundle["events"]
    reviews = verified_bundle["reviews"]
    if not reviews:
        raise AssuranceConflict("at least one independent review is required before case closure")
    states = _proposal_states(events)
    case_findings = _rows(session.execute(_SELECT_CASE_FINDINGS, {
        "workspace_id": workspace_id, "assurance_case_id": assurance_case_id,
    }))
    approved_by_finding: dict[str, dict[str, Any]] = {}
    for state in states.values():
        if state["decision"] is None:
            raise AssuranceConflict("all disposition proposals must be decided before case closure")
        if state["decision"] == "APPROVED":
            approved_by_finding[state["finding_id"]] = state
    missing = [str(row["finding_id"]) for row in case_findings if str(row["finding_id"]) not in approved_by_finding]
    if missing:
        raise AssuranceConflict("every reconciliation finding must have an independently approved disposition before case closure")

    source_status = str(case["source_result_status"])
    approved_codes = {item["disposition_code"] for item in approved_by_finding.values()}
    if source_status == "LIMITED":
        if outcome != "LIMITED_CLOSED":
            raise AssuranceConflict("LIMITED source evidence cannot be closed as confirmed assurance")
        if not approved_codes.issubset(_LIMITED_DISPOSITIONS):
            raise AssuranceConflict("LIMITED source cases may close only with ESCALATE/EVIDENCE_INSUFFICIENT dispositions")
    else:
        if outcome == "LIMITED_CLOSED":
            raise AssuranceConflict("COMPLETE source evidence cannot use LIMITED_CLOSED")
        if outcome == "ASSURANCE_CONFIRMED":
            if not all(str(row["review_decision"]) == "CONCUR" for row in reviews):
                raise AssuranceConflict("ASSURANCE_CONFIRMED requires every recorded independent review to CONCUR")
            if not approved_codes.issubset(_CONFIRMED_DISPOSITIONS):
                raise AssuranceConflict(
                    "ASSURANCE_CONFIRMED permits only ACCEPT_RISK or NO_ACTION_REQUIRED dispositions; "
                    "remediation, escalation or evidence-insufficient outcomes require reservations"
                )

    close_payload = {
        "outcome": outcome,
        "rationale": rationale,
        "source_result_status": source_status,
        "approved_disposition_count": len(approved_by_finding),
        "finding_count": len(case_findings),
        "automatic_object_disposition": False,
    }
    close_key = _derived_idempotency("case-close", idempotency_key)
    prior_event = _existing_event_receipt(
        session, workspace_id=workspace_id, case_id=assurance_case_id,
        event_type="CASE_CLOSED", actor_user_id=actor_user_id,
        payload=close_payload, idempotency_key=close_key,
    )
    if prior_event is not None:
        return prior_event
    return _append_event(
        session,
        workspace_id=workspace_id,
        case_id=assurance_case_id,
        event_type="CASE_CLOSED",
        actor_user_id=actor_user_id,
        payload=close_payload,
        idempotency_key=close_key,
    )


def create_assurance_report_snapshot(
    session: Any,
    workspace_id: int,
    assurance_case_id: UUID,
    *,
    actor_user_id: int,
    report_type: str,
    report_body: Mapping[str, Any],
    idempotency_key: str,
) -> AssuranceReportReceipt:
    """Create a canonical, versioned JSON assurance-report snapshot.

    PDF rendering and Artifact Integrity registration are intentionally
    downstream integrations. The immutable JSON report is bound to the exact
    reconciliation digest, finding snapshot, and event-chain head.
    """
    _assert_workspace(session, workspace_id)
    actor_user_id = _positive_int(actor_user_id, "actor_user_id")
    if not isinstance(assurance_case_id, UUID):
        raise TypeError("assurance_case_id must be a UUID")
    report_type = str(report_type or "").strip().upper()
    if report_type not in _REPORT_TYPES:
        raise ValueError(f"report_type must be one of {sorted(_REPORT_TYPES)}")
    idempotency_key = _idempotency(idempotency_key)
    body = _json_object(report_body, "assurance report body")
    body_text = _json_text(body)
    if len(body_text.encode("utf-8")) > _MAX_REPORT_BYTES:
        raise ValueError("assurance report body exceeds the 256 KiB bound")

    _lock_case(session, workspace_id, assurance_case_id)
    verified_bundle = get_assurance_case_bundle(session, workspace_id, assurance_case_id)
    case = verified_bundle["case"]
    events = verified_bundle["events"]
    reviews = verified_bundle["reviews"]
    if not reviews:
        raise AssuranceConflict("an independent review is required before issuing an assurance report")
    closed_event = next((event for event in reversed(events) if event["event_type"] == "CASE_CLOSED"), None)
    if report_type == "FINAL_ASSURANCE" and (closed_event is None or str(closed_event["event_payload_json"].get("outcome")) not in {"ASSURANCE_CONFIRMED", "ASSURANCE_WITH_RESERVATIONS"}):
        raise AssuranceConflict("FINAL_ASSURANCE requires a closed case with a complete evidence outcome")
    if report_type == "LIMITED_ASSURANCE" and (closed_event is None or str(closed_event["event_payload_json"].get("outcome")) != "LIMITED_CLOSED"):
        raise AssuranceConflict("LIMITED_ASSURANCE requires a case closed with explicit limitations")

    prior = _rows(session.execute(_SELECT_REPORT_BY_IDEMPOTENCY, {
        "workspace_id": workspace_id,
        "assurance_case_id": assurance_case_id,
        "idempotency_key": idempotency_key,
    }))
    if prior:
        item = prior[0]
        existing_document = _json_object(item["report_document_json"], "stored assurance report")
        if (
            str(item["report_type"]) != report_type
            or int(item["created_by_user_id"]) != actor_user_id
            or existing_document.get("report_body") != body
        ):
            raise AssuranceConflict("report idempotency key was already used for a different report request")
        report_event = next((event for event in events
            if event["event_type"] == "REPORT_SNAPSHOT_CREATED"
            and str(event["event_payload_json"].get("report_id")) == str(item["report_id"])), None)
        if report_event is None:
            raise AssuranceIntegrityError("persisted report snapshot is not bound to a report-created event")
        expected_report_digest = canonical_json_sha256(existing_document)
        if expected_report_digest != str(item["report_sha256"]).lower():
            raise AssuranceIntegrityError("stored report snapshot digest mismatch")
        return AssuranceReportReceipt(
            workspace_id, assurance_case_id, UUID(str(item["report_id"])), int(item["version_number"]),
            report_type, expected_report_digest, str(item["source_snapshot_sha256"]).lower(),
            str(item["source_event_sha256"]).lower(), report_event["event_id"],
        )

    source_event = events[-1]
    source_snapshot = canonical_json_sha256({
        "workspace_id": workspace_id,
        "assurance_case_id": assurance_case_id,
        "reconciliation_run_id": case["reconciliation_run_id"],
        "source_reconciliation_digest_sha256": str(case["source_reconciliation_digest_sha256"]).lower(),
        "source_finding_snapshot_sha256": str(case["source_finding_snapshot_sha256"]).lower(),
        "source_event_sequence_number": int(source_event["sequence_number"]),
        "source_event_sha256": source_event["event_sha256"],
    })
    report_id = uuid4()
    version_row = _rows(session.execute(_SELECT_REPORT_VERSION, {
        "workspace_id": workspace_id, "assurance_case_id": assurance_case_id,
    }))
    version_number = int(version_row[0]["current_version"] if version_row else 0) + 1
    assurance_summary = _report_assurance_summary(
        case, verified_bundle["findings"], reviews, events, int(source_event["sequence_number"])
    )
    document = {
        "schema_id": "TTL_ARTIFACT_INTEGRITY_ASSURANCE_REPORT",
        "schema_version": "1.0.0",
        "workspace_id": workspace_id,
        "assurance_case_id": str(assurance_case_id),
        "reconciliation_run_id": str(case["reconciliation_run_id"]),
        "report_id": str(report_id),
        "version_number": version_number,
        "report_type": report_type,
        "created_by_user_id": actor_user_id,
        "source_reconciliation_digest_sha256": str(case["source_reconciliation_digest_sha256"]).lower(),
        "source_finding_snapshot_sha256": str(case["source_finding_snapshot_sha256"]).lower(),
        "source_event_sequence_number": int(source_event["sequence_number"]),
        "source_event_sha256": source_event["event_sha256"],
        "source_snapshot_sha256": source_snapshot,
        "assurance_summary": assurance_summary,
        "report_body_classification": "AUTHOR_SUPPLIED_COMMENTARY_NOT_EVIDENCE",
        "report_body": body,
    }
    report_digest = canonical_json_sha256(document)
    document_text = _json_text(document)
    if len(document_text.encode("utf-8")) > _MAX_REPORT_BYTES:
        raise ValueError("complete assurance report snapshot exceeds the 256 KiB bound")
    session.execute(_INSERT_REPORT, {
        "workspace_id": workspace_id,
        "assurance_case_id": assurance_case_id,
        "report_id": report_id,
        "version_number": version_number,
        "report_type": report_type,
        "report_document_json": document_text,
        "report_sha256": report_digest,
        "source_snapshot_sha256": source_snapshot,
        "source_event_sequence_number": int(source_event["sequence_number"]),
        "source_event_sha256": source_event["event_sha256"],
        "created_by_user_id": actor_user_id,
        "idempotency_key": idempotency_key,
    })
    report_event = _append_event(
        session,
        workspace_id=workspace_id,
        case_id=assurance_case_id,
        event_type="REPORT_SNAPSHOT_CREATED",
        actor_user_id=actor_user_id,
        payload={
            "report_id": str(report_id),
            "version_number": version_number,
            "report_type": report_type,
            "report_sha256": report_digest,
            "source_snapshot_sha256": source_snapshot,
            "source_event_sha256": source_event["event_sha256"],
            "pdf_rendered": False,
            "artifact_integrity_registered": False,
        },
        idempotency_key=_derived_idempotency("report", idempotency_key),
    )
    return AssuranceReportReceipt(
        workspace_id, assurance_case_id, report_id, version_number, report_type,
        report_digest, source_snapshot, source_event["event_sha256"], report_event.event_id,
    )


def get_assurance_case_bundle(session: Any, workspace_id: int, assurance_case_id: UUID) -> dict[str, Any]:
    """Read and cryptographically verify one case, findings, reviews and events."""
    _assert_workspace(session, workspace_id)
    if not isinstance(assurance_case_id, UUID):
        raise TypeError("assurance_case_id must be a UUID")
    # Serialize the multi-table read against case lifecycle writers. This avoids
    # observing a review/report row between the statements that read its linked
    # event and record under READ COMMITTED isolation.
    _lock_case(session, workspace_id, assurance_case_id)
    case = _case_row(session, workspace_id, assurance_case_id)
    source_rows = _rows(session.execute(_SELECT_RECONCILIATION, {
        "workspace_id": workspace_id,
        "reconciliation_run_id": case["reconciliation_run_id"],
    }))
    if len(source_rows) != 1:
        raise AssuranceSourceNotFound("case source reconciliation run is no longer visible")
    source_row = source_rows[0]
    if (
        int(source_row["workspace_id"]) != workspace_id
        or str(source_row["scope_prefix"]) != f"workspaces/{workspace_id}/"
        or UUID(str(source_row["inventory_run_id"])) != UUID(str(case["inventory_run_id"]))
        or str(source_row["provider_id"]) != str(case["provider_id"])
        or str(source_row["reconciliation_digest_sha256"]).lower() != str(case["source_reconciliation_digest_sha256"]).lower()
        or str(source_row["result_status"]) != str(case["source_result_status"])
        or int(source_row["finding_count"]) != int(case["source_finding_count"])
    ):
        raise AssuranceIntegrityError("assurance case no longer matches its exact B4.2 reconciliation source")
    source_findings = _rows(session.execute(_SELECT_RECONCILIATION_FINDINGS, {
        "workspace_id": workspace_id, "reconciliation_run_id": case["reconciliation_run_id"],
    }))
    if len(source_findings) != int(source_row["finding_count"]):
        raise AssuranceIntegrityError("B4.2 source finding rows no longer match the reconciliation run count")
    source_snapshot_sha, source_finding_digests = _finding_snapshot(source_findings)
    if source_snapshot_sha != str(case["source_finding_snapshot_sha256"]).lower():
        raise AssuranceIntegrityError("current B4.2 finding rows differ from the assurance case source snapshot")
    expected_creation_request_digest = canonical_json_sha256({
        "workspace_id": workspace_id,
        "reconciliation_run_id": case["reconciliation_run_id"],
        "source_reconciliation_digest_sha256": str(case["source_reconciliation_digest_sha256"]).lower(),
        "source_finding_snapshot_sha256": str(case["source_finding_snapshot_sha256"]).lower(),
        "actor_user_id": int(case["opened_by_user_id"]),
    })
    if expected_creation_request_digest != str(case["creation_request_sha256"]).lower():
        raise AssuranceIntegrityError("assurance case creation request digest mismatch")

    findings = _rows(session.execute(_SELECT_CASE_FINDINGS, {
        "workspace_id": workspace_id, "assurance_case_id": assurance_case_id,
    }))
    if len(findings) != int(case["source_finding_count"]):
        raise AssuranceIntegrityError("assurance case finding-link count differs from its immutable source count")
    source_ids = {str(row["finding_id"]) for row in source_findings}
    linked_ids = {str(row["finding_id"]) for row in findings}
    if linked_ids != source_ids:
        raise AssuranceIntegrityError("assurance case finding links do not cover the exact complete B4.2 finding set")
    payloads = [_finding_payload(row) for row in findings]
    payloads.sort(key=lambda item: (int(item["sequence_number"]), str(item["finding_id"])))
    recomputed_snapshot = canonical_json_sha256(payloads)
    if recomputed_snapshot != str(case["source_finding_snapshot_sha256"]).lower():
        raise AssuranceIntegrityError("assurance case finding snapshot no longer matches the exact B4.2 source")
    source_digest_by_id = {str(row["finding_id"]): digest for row, digest in source_finding_digests}
    for row in findings:
        finding_id = str(row["finding_id"])
        payload = _finding_payload(row)
        computed_finding_digest = canonical_json_sha256(payload)
        if computed_finding_digest != str(row["source_finding_sha256"]).lower():
            raise AssuranceIntegrityError("linked B4.2 finding differs from its case snapshot hash")
        if computed_finding_digest != source_digest_by_id.get(finding_id):
            raise AssuranceIntegrityError("case finding does not match the canonical B4.2 source finding")

    events = _verified_event_chain(session, workspace_id, assurance_case_id)
    reviews = _rows(session.execute(_SELECT_REVIEWS, {
        "workspace_id": workspace_id, "assurance_case_id": assurance_case_id,
    }))
    review_numbers = [int(review["review_number"]) for review in reviews]
    if review_numbers != list(range(1, len(review_numbers) + 1)):
        raise AssuranceIntegrityError("assurance review sequence contains a gap or duplicate")
    review_by_id: dict[str, dict[str, Any]] = {}
    for review in reviews:
        review_id = str(review["review_id"])
        if review_id in review_by_id:
            raise AssuranceIntegrityError("duplicate review identifier in assurance case")
        if int(review["reviewer_user_id"]) == int(case["opened_by_user_id"]):
            raise AssuranceIntegrityError("case opener is recorded as an independent reviewer")
        review_by_id[review_id] = review
        _rationale(review.get("rationale"), "stored review rationale")
        assessment = _json_object(review.get("assessment_json") or {}, "stored review assessment")
        review_payload = {
            "decision": str(review["review_decision"]),
            "rationale": str(review["rationale"]),
            "assessment": assessment,
            "source_finding_snapshot_sha256": str(review["source_finding_snapshot_sha256"]).lower(),
            "reviewer_user_id": int(review["reviewer_user_id"]),
        }
        if canonical_json_sha256(review_payload) != str(review["review_sha256"]).lower():
            raise AssuranceIntegrityError("stored assurance review digest mismatch")
        if str(review["source_finding_snapshot_sha256"]).lower() != str(case["source_finding_snapshot_sha256"]).lower():
            raise AssuranceIntegrityError("assurance review references a different source finding snapshot")

    opened_event = events[0]
    opened_payload = opened_event["event_payload_json"]
    if (
        int(opened_event["actor_user_id"]) != int(case["opened_by_user_id"])
        or str(opened_payload.get("reconciliation_run_id")) != str(case["reconciliation_run_id"])
        or str(opened_payload.get("source_result_status")) != str(case["source_result_status"])
        or str(opened_payload.get("source_reconciliation_digest_sha256")).lower() != str(case["source_reconciliation_digest_sha256"]).lower()
        or str(opened_payload.get("source_finding_snapshot_sha256")).lower() != str(case["source_finding_snapshot_sha256"]).lower()
        or int(opened_payload.get("finding_count", -1)) != int(case["source_finding_count"])
        or opened_payload.get("automatic_disposition") is not False
    ):
        raise AssuranceIntegrityError("CASE_OPENED event does not match the immutable assurance case anchor")

    review_event_ids: set[str] = set()
    concur_review_sequence_by_actor: dict[int, int] = {}
    proposal_event_ids: set[str] = set()
    finding_ids = {str(row["finding_id"]) for row in findings}
    for event in events[1:]:
        event_type = str(event["event_type"])
        payload = event["event_payload_json"]
        actor_id = int(event["actor_user_id"])
        if event_type == "REVIEW_RECORDED":
            review_id = str(event.get("related_review_id") or "")
            review = review_by_id.get(review_id)
            if review is None or review_id in review_event_ids:
                raise AssuranceIntegrityError("review event is missing its unique immutable review record")
            if (
                actor_id != int(review["reviewer_user_id"])
                or str(payload.get("review_id")) != review_id
                or int(payload.get("review_number", -1)) != int(review["review_number"])
                or str(payload.get("review_decision")) != str(review["review_decision"])
                or str(payload.get("review_sha256")).lower() != str(review["review_sha256"]).lower()
            ):
                raise AssuranceIntegrityError("review event does not match its immutable review record")
            review_event_ids.add(review_id)
            review_sequence = int(event["sequence_number"])
            if str(review["review_decision"]) == "CONCUR":
                existing_sequence = concur_review_sequence_by_actor.get(actor_id)
                concur_review_sequence_by_actor[actor_id] = min(existing_sequence, review_sequence) if existing_sequence is not None else review_sequence
        elif event_type == "DISPOSITION_PROPOSED":
            finding_id = str(event.get("related_finding_id") or "")
            if finding_id not in finding_ids or str(payload.get("finding_id")) != finding_id:
                raise AssuranceIntegrityError("disposition proposal does not reference a finding in this exact case")
            if str(payload.get("disposition_code")) not in _DISPOSITION_CODES:
                raise AssuranceIntegrityError("disposition proposal contains an unsupported disposition code")
            proposal_event_ids.add(str(event["event_id"]))
        elif event_type in {"DISPOSITION_APPROVED", "DISPOSITION_REJECTED"}:
            proposal_id = str(event.get("related_event_id") or "")
            proposal = next((candidate for candidate in events if str(candidate["event_id"]) == proposal_id), None)
            if proposal is None or proposal["event_type"] != "DISPOSITION_PROPOSED" or proposal_id not in proposal_event_ids:
                raise AssuranceIntegrityError("disposition decision does not reference a prior proposal event")
            expected_decision = "APPROVE" if event_type == "DISPOSITION_APPROVED" else "REJECT"
            if str(payload.get("proposal_event_id")) != proposal_id or str(payload.get("decision")) != expected_decision:
                raise AssuranceIntegrityError("disposition decision payload does not match its event type/reference")
            if actor_id == int(case["opened_by_user_id"]) or actor_id == int(proposal["actor_user_id"]):
                raise AssuranceIntegrityError("disposition decision violates separation of duties")
            concur_sequence = concur_review_sequence_by_actor.get(actor_id)
            if concur_sequence is None or concur_sequence >= int(event["sequence_number"]):
                raise AssuranceIntegrityError("disposition approver lacks a prior independent CONCUR review event")
    if review_event_ids != set(review_by_id):
        raise AssuranceIntegrityError("one or more immutable review records are not represented in the event chain")
    # Replay every proposal transition even while a case remains open; the
    # verifier must reject impossible pending/approved state, not just at close.
    states = _proposal_states(events)

    close_events = [event for event in events if event["event_type"] == "CASE_CLOSED"]
    if len(close_events) > 1:
        raise AssuranceIntegrityError("assurance case contains more than one CASE_CLOSED event")
    if close_events:
        close_event = close_events[0]
        if any(
            int(event["sequence_number"]) > int(close_event["sequence_number"])
            and event["event_type"] != "REPORT_SNAPSHOT_CREATED"
            for event in events
        ):
            raise AssuranceIntegrityError("non-report lifecycle event appears after CASE_CLOSED")
        if not reviews:
            raise AssuranceIntegrityError("closed assurance case has no independent reviews")
        if any(state["decision"] is None for state in states.values()):
            raise AssuranceIntegrityError("closed assurance case contains an undecided disposition proposal")
        approved_states = [state for state in states.values() if state["decision"] == "APPROVED"]
        approved_by_finding = {state["finding_id"]: state for state in approved_states}
        if len(approved_by_finding) != len(approved_states):
            raise AssuranceIntegrityError("more than one approved disposition exists for a single finding")
        if any(finding_id not in approved_by_finding for finding_id in finding_ids):
            raise AssuranceIntegrityError("closed assurance case lacks approved dispositions for every finding")
        approved_codes = {state["disposition_code"] for state in approved_by_finding.values()}
        outcome = str(close_event["event_payload_json"].get("outcome"))
        if outcome not in _CLOSE_OUTCOMES:
            raise AssuranceIntegrityError("assurance case closed with an unsupported outcome")
        _rationale(close_event["event_payload_json"].get("rationale"), "case closure rationale")
        if str(close_event["event_payload_json"].get("source_result_status")) != str(case["source_result_status"]):
            raise AssuranceIntegrityError("case closure source status does not match the immutable case anchor")
        if int(close_event["event_payload_json"].get("finding_count", -1)) != len(finding_ids):
            raise AssuranceIntegrityError("case closure finding count does not match the immutable source snapshot")
        if int(close_event["event_payload_json"].get("approved_disposition_count", -1)) != len(approved_by_finding):
            raise AssuranceIntegrityError("case closure approved-disposition count does not match the event ledger")
        if close_event["event_payload_json"].get("automatic_object_disposition") is not False:
            raise AssuranceIntegrityError("case closure cannot authorize automatic object disposition")
        if str(case["source_result_status"]) == "LIMITED":
            if outcome != "LIMITED_CLOSED" or not approved_codes.issubset(_LIMITED_DISPOSITIONS):
                raise AssuranceIntegrityError("LIMITED case closure exceeds the limited-evidence disposition boundary")
        else:
            if outcome == "LIMITED_CLOSED":
                raise AssuranceIntegrityError("COMPLETE source case was closed with LIMITED_CLOSED")
            if outcome == "ASSURANCE_CONFIRMED":
                if not all(str(review["review_decision"]) == "CONCUR" for review in reviews):
                    raise AssuranceIntegrityError("confirmed assurance contains a non-CONCUR review")
                if not approved_codes.issubset(_CONFIRMED_DISPOSITIONS):
                    raise AssuranceIntegrityError("confirmed assurance contains a reservation-only disposition")
    reports = _rows(session.execute(text("""
        SELECT report_id, version_number, report_type, report_document_json,
               report_sha256, source_snapshot_sha256, source_event_sequence_number,
               source_event_sha256, created_by_user_id, idempotency_key, created_at
        FROM public.ttl_artifact_integrity_assurance_reports_v2
        WHERE workspace_id=:workspace_id AND assurance_case_id=:assurance_case_id
        ORDER BY version_number, report_id
    """), {"workspace_id": workspace_id, "assurance_case_id": assurance_case_id}))
    report_events: dict[str, dict[str, Any]] = {}
    for event in events:
        if event["event_type"] != "REPORT_SNAPSHOT_CREATED":
            continue
        report_id = str(event["event_payload_json"].get("report_id") or "")
        if not report_id or report_id in report_events:
            raise AssuranceIntegrityError("report event chain contains a missing or duplicate report identifier")
        report_events[report_id] = event
    report_ids = {str(report["report_id"]) for report in reports}
    if set(report_events) != report_ids:
        raise AssuranceIntegrityError("report rows and report-created events are not a one-to-one immutable set")
    report_versions = [int(report["version_number"]) for report in reports]
    if report_versions != list(range(1, len(report_versions) + 1)):
        raise AssuranceIntegrityError("assurance report version sequence contains a gap or duplicate")
    for report in reports:
        report_document = _json_object(report.get("report_document_json") or {}, "stored report document")
        report_digest = str(report["report_sha256"]).lower()
        if str(report["report_type"]) == "FINAL_ASSURANCE":
            if not close_events or str(close_events[0]["event_payload_json"].get("outcome")) not in {"ASSURANCE_CONFIRMED", "ASSURANCE_WITH_RESERVATIONS"}:
                raise AssuranceIntegrityError("FINAL_ASSURANCE report is not backed by an eligible closed COMPLETE case")
        elif str(report["report_type"]) == "LIMITED_ASSURANCE":
            if not close_events or str(close_events[0]["event_payload_json"].get("outcome")) != "LIMITED_CLOSED":
                raise AssuranceIntegrityError("LIMITED_ASSURANCE report is not backed by a LIMITED_CLOSED case")
        source_event_sequence = int(report["source_event_sequence_number"])
        source_event_digest = str(report["source_event_sha256"]).lower()
        expected_source_snapshot = canonical_json_sha256({
            "workspace_id": workspace_id,
            "assurance_case_id": assurance_case_id,
            "reconciliation_run_id": case["reconciliation_run_id"],
            "source_reconciliation_digest_sha256": str(case["source_reconciliation_digest_sha256"]).lower(),
            "source_finding_snapshot_sha256": str(case["source_finding_snapshot_sha256"]).lower(),
            "source_event_sequence_number": source_event_sequence,
            "source_event_sha256": source_event_digest,
        })
        report_event = report_events.get(str(report["report_id"]))
        if report_event is None:
            raise AssuranceIntegrityError("stored assurance report is missing its report-created event")
        if source_event_sequence < 1 or source_event_sequence >= len(events):
            raise AssuranceIntegrityError("assurance report source event sequence is outside the verified chain")
        actual_source_event = events[source_event_sequence - 1]
        if str(actual_source_event["event_sha256"]).lower() != source_event_digest:
            raise AssuranceIntegrityError("assurance report source event hash does not match the exact chain sequence")
        expected_assurance_summary = _report_assurance_summary(
            case, findings, reviews, events, source_event_sequence
        )
        if (
            report_document.get("assurance_summary") != expected_assurance_summary
            or report_document.get("report_body_classification") != "AUTHOR_SUPPLIED_COMMENTARY_NOT_EVIDENCE"
        ):
            raise AssuranceIntegrityError("assurance report facts do not match the verified source event prefix")
        if canonical_json_sha256(report_document) != report_digest:
            raise AssuranceIntegrityError("stored assurance report snapshot digest mismatch")
        if (
            str(report_event["event_payload_json"].get("report_sha256")) != report_digest
            or str(report_event["event_payload_json"].get("source_snapshot_sha256")) != str(report["source_snapshot_sha256"]).lower()
            or str(report_event["event_payload_json"].get("source_event_sha256")) != source_event_digest
            or str(report_event["event_payload_json"].get("report_type")) != str(report["report_type"])
            or int(report_event["event_payload_json"].get("version_number", -1)) != int(report["version_number"])
            or int(report_event["actor_user_id"]) != int(report["created_by_user_id"])
            or report_event["event_payload_json"].get("pdf_rendered") is not False
            or report_event["event_payload_json"].get("artifact_integrity_registered") is not False
            or int(report_event["sequence_number"]) <= source_event_sequence
            or expected_source_snapshot != str(report["source_snapshot_sha256"]).lower()
            or str(report_document.get("schema_id")) != "TTL_ARTIFACT_INTEGRITY_ASSURANCE_REPORT"
            or str(report_document.get("report_id")) != str(report["report_id"])
            or int(report_document.get("version_number", -1)) != int(report["version_number"])
            or str(report_document.get("report_type")) != str(report["report_type"])
            or int(report_document.get("workspace_id", -1)) != workspace_id
            or int(report_document.get("created_by_user_id", -1)) != int(report["created_by_user_id"])
            or str(report_document.get("assurance_case_id")) != str(assurance_case_id)
            or str(report_document.get("reconciliation_run_id")) != str(case["reconciliation_run_id"])
            or str(report_document.get("source_reconciliation_digest_sha256")).lower() != str(case["source_reconciliation_digest_sha256"]).lower()
            or str(report_document.get("source_finding_snapshot_sha256")).lower() != str(case["source_finding_snapshot_sha256"]).lower()
            or str(report_document.get("source_event_sha256")).lower() != source_event_digest
            or int(report_document.get("source_event_sequence_number", -1)) != source_event_sequence
            or str(report_document.get("source_snapshot_sha256")).lower() != expected_source_snapshot
        ):
            raise AssuranceIntegrityError("assurance report event/source binding mismatch")
        report["report_document_json"] = report_document
    return {
        "case": case,
        "findings": findings,
        "reviews": reviews,
        "events": events,
        "reports": reports,
        "event_chain_verified": True,
        "finding_snapshot_verified": True,
        "current_lifecycle_state": "CLOSED" if any(event["event_type"] == "CASE_CLOSED" for event in events) else "OPEN",
        "current_event_sequence_number": int(events[-1]["sequence_number"]),
        "current_event_sha256": events[-1]["event_sha256"],
    }


__all__ = [
    "AssuranceCaseNotFound", "AssuranceCaseReceipt", "AssuranceConflict",
    "AssuranceError", "AssuranceEventReceipt", "AssuranceIntegrityError",
    "AssuranceReportReceipt", "AssuranceReviewReceipt", "AssuranceSourceNotFound",
    "AssuranceWorkspaceMismatch", "close_assurance_case",
    "create_assurance_report_snapshot", "decide_assurance_disposition",
    "get_assurance_case_bundle", "open_assurance_case",
    "propose_assurance_disposition", "submit_assurance_review",
]
