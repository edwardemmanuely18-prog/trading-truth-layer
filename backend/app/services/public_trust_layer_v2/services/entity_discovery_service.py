"""PTL-owned, Registry-only Fund and Strategy discovery service (B2).

All scans are bounded and scoped to a PTL Institution subject that is linked to
an IEC institutional profile in the same workspace. IEC owns provider
connectivity, grants and acquisition; this service reads only canonical
Evidence Registry records already associated with that exact institution.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import logging
from typing import Any, Mapping
from uuid import UUID

from sqlalchemy import and_, func, or_, text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.evidence_registry import EvidenceRegistryModel
from app.models.institutional_evidence_connectivity import (
    IECInstitutionalProfileModel,
    IECInstitutionalSystemConnectionModel,
)
from app.models.ptl_entity_discovery_v2 import (
    PTLEntityDiscoveryCandidateV2,
    PTLEntityDiscoveryRunV2,
    PTLEntityEvidenceObservationV2,
    PTLEntitySourceIdentifierV2,
    PTLSourceRelationshipObservationV2,
)
from app.models.public_trust_layer_v2 import PTLSubjectV2

from .entity_discovery_engine import (
    EntityObservation,
    FieldObservation,
    evidence_observation_fingerprint,
    extract_entity_observations,
    extract_relationship_observation,
    identity_key_sha256,
    normalize_name,
    relationship_observation_fingerprint,
    sha256_text,
    value_fingerprint,
)

logger = logging.getLogger(__name__)
ALGORITHM_VERSION = "PTL-ED-B2.1"
MAX_SCAN_RECORDS = 2500
MAX_PAGE_SIZE = 100


class PTLEntityDiscoveryNotFound(Exception):
    """The workspace-scoped linked Institution or requested discovery record is absent."""


class PTLEntityDiscoveryConflict(Exception):
    """A discovery operation conflicts with an existing run/state."""


class PTLEntityDiscoveryValidationError(Exception):
    """A discovery request violates the B2 contract."""


class PTLEntityDiscoveryUnavailable(Exception):
    """The Registry or PTL persistence layer could not complete the operation."""


def _log_b2_database_failure(
    stage: str, *, workspace_id: int, institution_subject_id: UUID, exc: SQLAlchemyError,
) -> None:
    """Log a bounded database diagnostic without SQL text or bind parameters.

    B2 API handlers intentionally return a generic 503 to clients. This log
    preserves the database error class/SQLSTATE/primary message locally so
    operators can identify the failing stage without exposing SQL or payloads.
    """
    original = getattr(exc, "orig", None)
    diagnostic = getattr(original, "diag", None)
    sqlstate = (
        getattr(original, "sqlstate", None)
        or getattr(original, "pgcode", None)
        or getattr(diagnostic, "sqlstate", None)
    )
    primary_message = getattr(diagnostic, "message_primary", None)
    if not primary_message:
        source_message = str(original or exc).splitlines()[0]
        primary_message = source_message.split("[SQL:", 1)[0].split("[parameters:", 1)[0].strip()
    primary_message = " ".join(str(primary_message).split())[:500]
    logger.error(
        "PTL_B2_DB_FAILURE stage=%s workspace_id=%s institution_subject_id=%s "
        "exception_type=%s sqlstate=%s database_message=%s",
        stage, int(workspace_id), str(institution_subject_id),
        type(exc).__name__, sqlstate or "UNAVAILABLE", primary_message or "No database message available",
    )


def _json_mapping(value: Any) -> Mapping[str, Any]:
    if isinstance(value, Mapping):
        return value
    return {}


def _bounded(value: Any, limit: int, *, fallback: str | None = None) -> str | None:
    text_value = str(value).strip() if value is not None else ""
    if text_value and len(text_value) <= limit:
        return text_value
    fallback_value = str(fallback).strip() if fallback is not None else ""
    if fallback_value and len(fallback_value) <= limit:
        return fallback_value
    # Never return an overlength fallback: callers must omit the field or use
    # an explicitly labelled bounded reference.
    return None


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _parse_datetime(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return _utc(value)
    text_value = str(value or "").strip()
    if not text_value:
        return None
    try:
        parsed = datetime.fromisoformat(text_value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _utc(parsed)


def _record_metadata(record: EvidenceRegistryModel) -> dict[str, Any]:
    value = record.metadata_payload or {}
    return dict(value) if isinstance(value, Mapping) else {}


def _record_canonical(record: EvidenceRegistryModel) -> dict[str, Any]:
    value = record.canonical_payload or {}
    return dict(value) if isinstance(value, Mapping) else {}


def _institution_profile_id_expr():
    """Root Registry institution markers used by the established PTL diagnostics."""
    return func.coalesce(
        EvidenceRegistryModel.metadata_payload["institutional_profile_id"].as_string(),
        EvidenceRegistryModel.metadata_payload["iec_profile_id"].as_string(),
        EvidenceRegistryModel.provenance_payload["institutional_profile_id"].as_string(),
    )


def _linked_institution(
    db: Session, *, workspace_id: int, institution_subject_id: UUID,
) -> tuple[PTLSubjectV2, str]:
    try:
        subject = (
            db.query(PTLSubjectV2)
            .filter(
                PTLSubjectV2.workspace_id == workspace_id,
                PTLSubjectV2.subject_id == institution_subject_id,
                PTLSubjectV2.subject_type == "INSTITUTION",
            )
            .first()
        )
    except SQLAlchemyError as exc:
        _log_b2_database_failure(
            "linked_institution.ptl_subject_lookup",
            workspace_id=workspace_id, institution_subject_id=institution_subject_id, exc=exc,
        )
        raise
    if subject is None or not subject.iec_institutional_profile_id:
        raise PTLEntityDiscoveryNotFound("Linked PTL Institution not found.")

    profile_id = str(subject.iec_institutional_profile_id)
    try:
        profile = (
            db.query(IECInstitutionalProfileModel)
            .filter(
                IECInstitutionalProfileModel.workspace_id == workspace_id,
                IECInstitutionalProfileModel.institutional_profile_id == profile_id,
            )
            .first()
        )
    except SQLAlchemyError as exc:
        _log_b2_database_failure(
            "linked_institution.iec_profile_lookup",
            workspace_id=workspace_id, institution_subject_id=institution_subject_id, exc=exc,
        )
        raise
    if profile is None:
        # Do not expose a profile that is missing or belongs to another tenant.
        raise PTLEntityDiscoveryNotFound("Linked PTL Institution not found.")
    return subject, profile_id


def _connection_namespaces(
    db: Session, *, workspace_id: int, institutional_profile_id: str,
) -> dict[str, str]:
    rows = (
        db.query(IECInstitutionalSystemConnectionModel)
        .filter(
            IECInstitutionalSystemConnectionModel.workspace_id == workspace_id,
            IECInstitutionalSystemConnectionModel.institutional_profile_id == institutional_profile_id,
        )
        .all()
    )
    return {
        str(row.system_connection_id): str(row.system_key)
        for row in rows
        if row.system_connection_id and row.system_key
    }


def _source_context(
    record: EvidenceRegistryModel,
    *,
    metadata: Mapping[str, Any],
    connection_namespaces: Mapping[str, str],
) -> dict[str, Any]:
    connection_id = _text_or_none(metadata.get("institutional_source_connection_id"))
    source_system_id = (
        _text_or_none(metadata.get("institutional_source_system_id"))
        or _text_or_none(metadata.get("source_system_label"))
        or _text_or_none(record.provider_id)
        or "UNRESOLVED_SOURCE_SYSTEM"
    )
    system_key = connection_namespaces.get(connection_id or "")
    namespace_raw = system_key or source_system_id
    if len(namespace_raw) > 255:
        namespace = "sha256:" + sha256_text(namespace_raw)
    else:
        namespace = _bounded(namespace_raw, 255, fallback="UNRESOLVED_SOURCE_SYSTEM") or "UNRESOLVED_SOURCE_SYSTEM"
    if system_key and len(system_key) > 128:
        source_system_key = "sha256:" + sha256_text(system_key)[:64]
    else:
        source_system_key = _bounded(system_key or source_system_id, 128, fallback="UNRESOLVED") or "UNRESOLVED"
    evidence_type = _text_or_none(record.evidence_type) or "UNKNOWN"
    source_record_type = _bounded(
        metadata.get("institutional_source_record_type"), 128, fallback=evidence_type,
    ) or "UNKNOWN"
    source_record_id_value = (
        _text_or_none(metadata.get("institutional_source_record_id"))
        or _text_or_none(metadata.get("source_record_id"))
        or str(record.canonical_evidence_id)
    )
    bounded_source_record_id = _bounded(source_record_id_value, 512)
    source_record_id_is_registry_fallback = (
        bounded_source_record_id is None
        or source_record_id_value == str(record.canonical_evidence_id)
    )
    if bounded_source_record_id is None:
        canonical_reference = str(record.canonical_evidence_id)
        bounded_source_record_id = (
            canonical_reference
            if len(canonical_reference) <= 512
            else "registry-ref:" + sha256_text(canonical_reference)
        )
    source_record_id = bounded_source_record_id
    return {
        "source_system_id": _bounded(source_system_id, 128, fallback="UNRESOLVED_SOURCE_SYSTEM"),
        "source_system_key": source_system_key,
        "source_namespace_key": namespace,
        "provider_id": _bounded(record.provider_id, 255),
        "connection_id": _bounded(connection_id, 255),
        "source_node_id": _bounded(metadata.get("source_node_id"), 128),
        "psc_id": _bounded(metadata.get("psc_id"), 128),
        "source_record_type": source_record_type,
        "source_record_id": source_record_id,
        "source_record_id_is_registry_fallback": source_record_id_is_registry_fallback,
    }


def _safe_candidate_name(value: str | None) -> tuple[str | None, bool]:
    if value is None:
        return None, False
    if len(value) <= 200:
        return value, False
    return value[:200], True


def _candidate_context_merge(
    candidate: PTLEntityDiscoveryCandidateV2,
    *,
    observation: EntityObservation,
    source: Mapping[str, Any],
    conflicting_fields: list[str],
    display_name_truncated: bool,
    legal_name_truncated: bool,
) -> dict[str, Any]:
    existing = dict(_json_mapping(candidate.candidate_context_json))
    source_systems = set(str(v) for v in existing.get("source_systems", []) if v)
    source_systems.add(str(source.get("source_system_id") or "UNRESOLVED_SOURCE_SYSTEM"))
    field_paths = set(str(v) for v in existing.get("observed_field_paths", []) if v)
    field_paths.update(item.field_path for item in observation.field_observations)
    prior_conflicts = set(str(v) for v in existing.get("conflicting_fields", []) if v)
    prior_conflicts.update(conflicting_fields)
    return {
        "identity_basis": observation.identity_basis,
        "source_namespace_key": source.get("source_namespace_key"),
        "source_systems": sorted(source_systems),
        "observed_field_paths": sorted(field_paths),
        "conflicting_fields": sorted(prior_conflicts),
        "display_name_truncated": bool(existing.get("display_name_truncated") or display_name_truncated),
        "legal_name_truncated": bool(existing.get("legal_name_truncated") or legal_name_truncated),
        "source_record_id_is_registry_fallback": bool(
            existing.get("source_record_id_is_registry_fallback")
            or source.get("source_record_id_is_registry_fallback")
        ),
    }


def _get_or_create_candidate(
    db: Session,
    *,
    workspace_id: int,
    institutional_profile_id: str,
    run_id: UUID,
    actor_user_id: int,
    observation: EntityObservation,
    source: Mapping[str, Any],
) -> tuple[PTLEntityDiscoveryCandidateV2, bool]:
    identity_hash = identity_key_sha256(
        workspace_id=workspace_id,
        institutional_profile_id=institutional_profile_id,
        entity_kind=observation.entity_kind,
        source_namespace_key=str(source["source_namespace_key"]),
        native_entity_id=observation.native_entity_id,
        identity_label=observation.identity_label,
    )
    candidate = (
        db.query(PTLEntityDiscoveryCandidateV2)
        .filter(
            PTLEntityDiscoveryCandidateV2.workspace_id == workspace_id,
            PTLEntityDiscoveryCandidateV2.institutional_profile_id == institutional_profile_id,
            PTLEntityDiscoveryCandidateV2.entity_kind == observation.entity_kind,
            PTLEntityDiscoveryCandidateV2.identity_key_sha256 == identity_hash,
        )
        .with_for_update()
        .first()
    )
    created = False
    if candidate is None:
        display_name, display_truncated = _safe_candidate_name(observation.display_name)
        legal_name, legal_truncated = _safe_candidate_name(observation.legal_name)
        candidate = PTLEntityDiscoveryCandidateV2(
            workspace_id=workspace_id,
            institutional_profile_id=institutional_profile_id,
            entity_kind=observation.entity_kind,
            identity_key_sha256=identity_hash,
            candidate_status="NEEDS_REVIEW",
            candidate_display_name=display_name,
            candidate_legal_name=legal_name,
            name_resolution_state="OBSERVED" if (display_name or legal_name) else "UNKNOWN",
            first_seen_run_id=run_id,
            last_seen_run_id=run_id,
            created_by_user_id=actor_user_id,
            updated_by_user_id=actor_user_id,
            candidate_context_json={
                "identity_basis": observation.identity_basis,
                "source_namespace_key": source.get("source_namespace_key"),
                "source_systems": [source.get("source_system_id") or "UNRESOLVED_SOURCE_SYSTEM"],
                "observed_field_paths": sorted({item.field_path for item in observation.field_observations}),
                "conflicting_fields": [],
                "display_name_truncated": display_truncated,
                "legal_name_truncated": legal_truncated,
                "source_record_id_is_registry_fallback": bool(source.get("source_record_id_is_registry_fallback")),
            },
        )
        try:
            with db.begin_nested():
                db.add(candidate)
                db.flush()
            created = True
        except IntegrityError:
            # Another concurrent run may have created the same stable identity.
            candidate = (
                db.query(PTLEntityDiscoveryCandidateV2)
                .filter(
                    PTLEntityDiscoveryCandidateV2.workspace_id == workspace_id,
                    PTLEntityDiscoveryCandidateV2.institutional_profile_id == institutional_profile_id,
                    PTLEntityDiscoveryCandidateV2.entity_kind == observation.entity_kind,
                    PTLEntityDiscoveryCandidateV2.identity_key_sha256 == identity_hash,
                )
                .with_for_update()
                .first()
            )
            if candidate is None:
                raise

    if not created:
        display_name, display_truncated = _safe_candidate_name(observation.display_name)
        legal_name, legal_truncated = _safe_candidate_name(observation.legal_name)
        if not candidate.candidate_display_name and display_name:
            candidate.candidate_display_name = display_name
        if not candidate.candidate_legal_name and legal_name:
            candidate.candidate_legal_name = legal_name
        candidate.last_seen_run_id = run_id
        candidate.last_seen_at = datetime.now(timezone.utc)
        candidate.updated_by_user_id = actor_user_id
        candidate.candidate_context_json = _candidate_context_merge(
            candidate,
            observation=observation,
            source=source,
            conflicting_fields=[],
            display_name_truncated=display_truncated,
            legal_name_truncated=legal_truncated,
        )
    db.flush()
    return candidate, created


def _record_source_identifier(
    db: Session,
    *, workspace_id: int,
    institutional_profile_id: str,
    run_id: UUID,
    actor_user_id: int,
    candidate: PTLEntityDiscoveryCandidateV2,
    observation: EntityObservation,
    source: Mapping[str, Any],
) -> None:
    native_id = observation.native_entity_id
    if not native_id or len(native_id) > 512:
        return
    native_hash = sha256_text(native_id)
    existing = (
        db.query(PTLEntitySourceIdentifierV2)
        .filter(
            PTLEntitySourceIdentifierV2.workspace_id == workspace_id,
            PTLEntitySourceIdentifierV2.institutional_profile_id == institutional_profile_id,
            PTLEntitySourceIdentifierV2.entity_kind == observation.entity_kind,
            PTLEntitySourceIdentifierV2.source_namespace_key == source["source_namespace_key"],
            PTLEntitySourceIdentifierV2.native_entity_id_sha256 == native_hash,
        )
        .with_for_update()
        .first()
    )
    source_name, _ = _safe_candidate_name(observation.display_name)
    if existing is None:
        existing = PTLEntitySourceIdentifierV2(
            workspace_id=workspace_id,
            institutional_profile_id=institutional_profile_id,
            candidate_id=candidate.candidate_id,
            entity_kind=observation.entity_kind,
            source_namespace_key=source["source_namespace_key"],
            source_system_id=source.get("source_system_id"),
            source_system_key=source.get("source_system_key"),
            provider_id=source.get("provider_id"),
            native_entity_id=native_id,
            native_entity_id_sha256=native_hash,
            native_entity_type=observation.entity_kind,
            source_name=source_name,
            identifier_status="OBSERVED",
            is_primary=True,
            first_seen_run_id=run_id,
            last_seen_run_id=run_id,
            created_by_user_id=actor_user_id,
            updated_by_user_id=actor_user_id,
        )
        try:
            with db.begin_nested():
                db.add(existing)
                db.flush()
        except IntegrityError:
            existing = (
                db.query(PTLEntitySourceIdentifierV2)
                .filter(
                    PTLEntitySourceIdentifierV2.workspace_id == workspace_id,
                    PTLEntitySourceIdentifierV2.institutional_profile_id == institutional_profile_id,
                    PTLEntitySourceIdentifierV2.entity_kind == observation.entity_kind,
                    PTLEntitySourceIdentifierV2.source_namespace_key == source["source_namespace_key"],
                    PTLEntitySourceIdentifierV2.native_entity_id_sha256 == native_hash,
                )
                .with_for_update()
                .first()
            )
            if existing is None:
                raise
    else:
        # Preserve reviewer-assigned status and candidate ownership, but keep
        # last-seen provenance current for every identifier state.
        existing.last_seen_run_id = run_id
        existing.last_seen_at = datetime.now(timezone.utc)
        existing.updated_by_user_id = actor_user_id
        if existing.identifier_status == "OBSERVED":
            existing.candidate_id = candidate.candidate_id
            if not existing.source_name and source_name:
                existing.source_name = source_name
    db.flush()


def _record_evidence_observations(
    db: Session,
    *, workspace_id: int,
    institutional_profile_id: str,
    run_id: UUID,
    actor_user_id: int,
    candidate: PTLEntityDiscoveryCandidateV2,
    record: EvidenceRegistryModel,
    source: Mapping[str, Any],
    metadata: Mapping[str, Any],
    fields: tuple[FieldObservation, ...],
    fingerprint_cache: set[str],
) -> None:
    source_record_type = source["source_record_type"]
    source_record_id = source["source_record_id"]
    source_fields = _json_mapping(metadata.get("institutional_source_fields"))
    for field in fields:
        value = field.value.strip()
        if not value or len(value) > 512:
            continue
        value_hash = value_fingerprint(value)
        fingerprint = evidence_observation_fingerprint(
            workspace_id=workspace_id,
            institutional_profile_id=institutional_profile_id,
            candidate_id=str(candidate.candidate_id),
            canonical_evidence_id=str(record.canonical_evidence_id),
            evidence_version=max(int(record.evidence_version or 1), 1),
            observation_kind=field.observation_kind,
            field_path=field.field_path,
            value_hash=value_hash,
        )
        if fingerprint in fingerprint_cache:
            continue
        fingerprint_cache.add(fingerprint)
        observed_at = _parse_datetime(source_fields.get("observed_at") or metadata.get("observed_at"))
        effective_at = _parse_datetime(source_fields.get("effective_at") or metadata.get("effective_at"))
        db.add(PTLEntityEvidenceObservationV2(
            workspace_id=workspace_id,
            institutional_profile_id=institutional_profile_id,
            discovery_run_id=run_id,
            candidate_id=candidate.candidate_id,
            canonical_evidence_id=str(record.canonical_evidence_id),
            evidence_version=max(int(record.evidence_version or 1), 1),
            evidence_hash=_bounded(record.evidence_hash, 128, fallback="" ) or "",
            provider_id=source.get("provider_id"),
            source_system_id=source.get("source_system_id"),
            source_system_key=source.get("source_system_key"),
            source_node_id=source.get("source_node_id"),
            psc_id=source.get("psc_id"),
            connection_id=source.get("connection_id"),
            source_record_type=source_record_type,
            source_record_id=source_record_id,
            observed_at=observed_at,
            effective_at=effective_at,
            evidence_registered_at=_utc(record.registered_at) or datetime.now(timezone.utc),
            observation_kind=field.observation_kind,
            source_field_path=field.field_path,
            source_field_value=value,
            value_fingerprint=value_hash,
            observation_fingerprint=fingerprint,
            recorded_by_user_id=actor_user_id,
        ))


def _resolve_candidate_ref(
    db: Session,
    *, workspace_id: int,
    institutional_profile_id: str,
    namespace: str,
    native_ref: str | None,
    native_map: Mapping[tuple[str, str], UUID],
) -> UUID | None:
    if not native_ref or len(native_ref) > 512:
        return None
    in_run = native_map.get((namespace, native_ref))
    if in_run:
        return in_run
    native_hash = sha256_text(native_ref)
    matches = (
        db.query(PTLEntitySourceIdentifierV2.candidate_id)
        .filter(
            PTLEntitySourceIdentifierV2.workspace_id == workspace_id,
            PTLEntitySourceIdentifierV2.institutional_profile_id == institutional_profile_id,
            PTLEntitySourceIdentifierV2.source_namespace_key == namespace,
            PTLEntitySourceIdentifierV2.native_entity_id_sha256 == native_hash,
            PTLEntitySourceIdentifierV2.identifier_status.notin_(("REJECTED", "RETIRED")),
        )
        .limit(2)
        .all()
    )
    distinct_ids = {row[0] for row in matches if row[0] is not None}
    return next(iter(distinct_ids)) if len(distinct_ids) == 1 else None


def _record_relationship_observation(
    db: Session,
    *, workspace_id: int,
    institutional_profile_id: str,
    run_id: UUID,
    actor_user_id: int,
    record: EvidenceRegistryModel,
    source: Mapping[str, Any],
    relationship: Any,
    native_map: Mapping[tuple[str, str], UUID],
    fingerprint_cache: set[str],
) -> bool:
    parent_candidate_id = _resolve_candidate_ref(
        db,
        workspace_id=workspace_id,
        institutional_profile_id=institutional_profile_id,
        namespace=str(source["source_namespace_key"]),
        native_ref=relationship.parent_entity_ref,
        native_map=native_map,
    )
    child_candidate_id = _resolve_candidate_ref(
        db,
        workspace_id=workspace_id,
        institutional_profile_id=institutional_profile_id,
        namespace=str(source["source_namespace_key"]),
        native_ref=relationship.child_entity_ref,
        native_map=native_map,
    )
    if parent_candidate_id is not None and parent_candidate_id == child_candidate_id:
        # Preserve the raw source assertion, but do not persist an invalid
        # self-edge as a resolved candidate relationship.
        parent_candidate_id = None
        child_candidate_id = None
    source_system_key = _bounded(
        source.get("source_system_key") or source.get("source_system_id") or "UNRESOLVED",
        128,
        fallback="UNRESOLVED",
    ) or "UNRESOLVED"
    fingerprint = relationship_observation_fingerprint(
        workspace_id=workspace_id,
        institutional_profile_id=institutional_profile_id,
        canonical_evidence_id=str(record.canonical_evidence_id),
        evidence_version=max(int(record.evidence_version or 1), 1),
        source_system_key=source_system_key,
        relationship=relationship,
    )
    if fingerprint not in fingerprint_cache:
        fingerprint_cache.add(fingerprint)
        metadata = _record_metadata(record)
        db.add(PTLSourceRelationshipObservationV2(
            workspace_id=workspace_id,
            institutional_profile_id=institutional_profile_id,
            discovery_run_id=run_id,
            canonical_evidence_id=str(record.canonical_evidence_id),
            evidence_version=max(int(record.evidence_version or 1), 1),
            evidence_hash=_bounded(record.evidence_hash, 128, fallback="" ) or "",
            provider_id=source.get("provider_id"),
            source_system_id=source.get("source_system_id"),
            source_system_key=source_system_key,
            source_node_id=source.get("source_node_id"),
            psc_id=source.get("psc_id"),
            connection_id=source.get("connection_id"),
            source_record_type=source["source_record_type"],
            source_record_id=source["source_record_id"],
            source_relationship_id=_bounded(relationship.relationship_id, 128),
            relationship_type_raw=_bounded(relationship.relationship_type, 128),
            parent_entity_ref=_bounded(relationship.parent_entity_ref, 512),
            child_entity_ref=_bounded(relationship.child_entity_ref, 512),
            parent_candidate_id=parent_candidate_id,
            child_candidate_id=child_candidate_id,
            relationship_id_field_path=_bounded(relationship.relationship_id_field_path, 512),
            relationship_type_field_path=_bounded(relationship.relationship_type_field_path, 512),
            parent_ref_field_path=_bounded(relationship.parent_ref_field_path, 512),
            child_ref_field_path=_bounded(relationship.child_ref_field_path, 512),
            observed_at=_parse_datetime(metadata.get("observed_at")),
            evidence_registered_at=_utc(record.registered_at) or datetime.now(timezone.utc),
            observation_fingerprint=fingerprint,
            recorded_by_user_id=actor_user_id,
        ))
    return parent_candidate_id is None or child_candidate_id is None


def _run_payload(run: PTLEntityDiscoveryRunV2) -> dict[str, Any]:
    """Serialize run state without exposing private cursor or lease-owner data."""
    context = dict(_json_mapping(run.run_context_json))
    execution = context.pop("_execution", None)
    worker_state = context.pop("_worker", {})
    if not isinstance(worker_state, Mapping):
        worker_state = {}

    lease_expiry = _parse_datetime(worker_state.get("lease_expires_at"))
    now = datetime.now(timezone.utc)
    status = str(run.run_status or "").upper()
    has_execution = isinstance(execution, Mapping)
    no_committed_scan_progress = (
        int(run.registry_records_scanned or 0) == 0
        and run.evidence_registered_at_watermark is None
        and run.evidence_id_watermark is None
    )
    dispatch_available = bool(
        has_execution
        and (
            status == "QUEUED"
            or (status == "FAILED" and no_committed_scan_progress)
            or (status == "RUNNING" and no_committed_scan_progress and lease_expiry is not None and lease_expiry <= now)
        )
    )
    public_worker = {
        "attempt_count": int(worker_state.get("attempt_count") or 0),
        "heartbeat_at": worker_state.get("heartbeat_at"),
        "last_outcome": worker_state.get("last_outcome"),
    }
    context["worker"] = public_worker
    return {
        "discovery_run_id": str(run.discovery_run_id),
        "workspace_id": run.workspace_id,
        "institution_subject_id": str(run.institution_subject_id),
        "iec_institutional_profile_id": run.iec_institutional_profile_id,
        "algorithm_version": run.algorithm_version,
        "run_status": run.run_status,
        "source_connection_count": run.source_connection_count,
        "evidence_source_count": run.evidence_source_count,
        "registry_records_scanned": run.registry_records_scanned,
        "candidate_count": run.candidate_count,
        "conflict_count": run.conflict_count,
        "unresolved_relationship_count": run.unresolved_relationship_count,
        "evidence_registered_at_watermark": run.evidence_registered_at_watermark.isoformat() if run.evidence_registered_at_watermark else None,
        "evidence_id_watermark": run.evidence_id_watermark,
        "query_started_at": run.query_started_at.isoformat() if run.query_started_at else None,
        "query_completed_at": run.query_completed_at.isoformat() if run.query_completed_at else None,
        "error_code": run.error_code,
        "run_context": context,
        "worker_attempt_count": public_worker["attempt_count"],
        "worker_heartbeat_at": public_worker["heartbeat_at"],
        "dispatch_available": dispatch_available,
        "created_at": run.created_at.isoformat() if run.created_at else None,
    }


def _candidate_summary(
    candidate: PTLEntityDiscoveryCandidateV2,
    *, identifier_count: int = 0,
    observation_count: int = 0,
    relationship_count: int = 0,
) -> dict[str, Any]:
    context = dict(_json_mapping(candidate.candidate_context_json))
    return {
        "candidate_id": str(candidate.candidate_id),
        "workspace_id": candidate.workspace_id,
        "institutional_profile_id": candidate.institutional_profile_id,
        "entity_kind": candidate.entity_kind,
        "candidate_status": candidate.candidate_status,
        "candidate_display_name": candidate.candidate_display_name,
        "candidate_legal_name": candidate.candidate_legal_name,
        "name_resolution_state": candidate.name_resolution_state,
        "identity_basis": context.get("identity_basis"),
        "source_systems": context.get("source_systems", []),
        "conflicting_fields": context.get("conflicting_fields", []),
        "accepted_subject_id": str(candidate.accepted_subject_id) if candidate.accepted_subject_id else None,
        "first_seen_at": candidate.first_seen_at.isoformat() if candidate.first_seen_at else None,
        "last_seen_at": candidate.last_seen_at.isoformat() if candidate.last_seen_at else None,
        "version_number": candidate.version_number,
        "identifier_count": int(identifier_count),
        "evidence_observation_count": int(observation_count),
        "relationship_observation_count": int(relationship_count),
    }


def _candidate_summaries(
    db: Session,
    candidates: list[PTLEntityDiscoveryCandidateV2],
) -> list[dict[str, Any]]:
    """Build page summaries with three grouped count queries, not 3N queries."""
    if not candidates:
        return []
    workspace_id = candidates[0].workspace_id
    profile_id = candidates[0].institutional_profile_id
    candidate_ids = [row.candidate_id for row in candidates]
    identifier_counts = {
        row[0]: int(row[1] or 0)
        for row in db.query(
            PTLEntitySourceIdentifierV2.candidate_id,
            func.count(PTLEntitySourceIdentifierV2.identifier_id),
        ).filter(
            PTLEntitySourceIdentifierV2.workspace_id == workspace_id,
            PTLEntitySourceIdentifierV2.institutional_profile_id == profile_id,
            PTLEntitySourceIdentifierV2.candidate_id.in_(candidate_ids),
        ).group_by(PTLEntitySourceIdentifierV2.candidate_id).all()
    }
    observation_counts = {
        row[0]: int(row[1] or 0)
        for row in db.query(
            PTLEntityEvidenceObservationV2.candidate_id,
            func.count(PTLEntityEvidenceObservationV2.observation_id),
        ).filter(
            PTLEntityEvidenceObservationV2.workspace_id == workspace_id,
            PTLEntityEvidenceObservationV2.institutional_profile_id == profile_id,
            PTLEntityEvidenceObservationV2.candidate_id.in_(candidate_ids),
        ).group_by(PTLEntityEvidenceObservationV2.candidate_id).all()
    }
    relationship_counts: dict[UUID, int] = defaultdict(int)
    relationship_rows = (
        db.query(
            PTLSourceRelationshipObservationV2.parent_candidate_id,
            PTLSourceRelationshipObservationV2.child_candidate_id,
        ).filter(
            PTLSourceRelationshipObservationV2.workspace_id == workspace_id,
            PTLSourceRelationshipObservationV2.institutional_profile_id == profile_id,
            or_(
                PTLSourceRelationshipObservationV2.parent_candidate_id.in_(candidate_ids),
                PTLSourceRelationshipObservationV2.child_candidate_id.in_(candidate_ids),
            ),
        ).all()
    )
    for parent_id, child_id in relationship_rows:
        if parent_id in candidate_ids:
            relationship_counts[parent_id] += 1
        if child_id in candidate_ids and child_id != parent_id:
            relationship_counts[child_id] += 1
    return [
        _candidate_summary(
            row,
            identifier_count=identifier_counts.get(row.candidate_id, 0),
            observation_count=observation_counts.get(row.candidate_id, 0),
            relationship_count=relationship_counts.get(row.candidate_id, 0),
        )
        for row in candidates
    ]


def queue_discovery_run(
    db: Session,
    *,
    workspace_id: int,
    institution_subject_id: UUID,
    actor_user_id: int,
    max_registry_records: int = 500,
    after_registered_at: datetime | None = None,
    after_evidence_id: str | None = None,
) -> dict[str, Any]:
    """Persist a bounded discovery intent before dispatching an isolated worker."""
    if not 1 <= int(max_registry_records) <= MAX_SCAN_RECORDS:
        raise PTLEntityDiscoveryValidationError(
            f"max_registry_records must be between 1 and {MAX_SCAN_RECORDS}."
        )
    if (after_registered_at is None) != (after_evidence_id is None):
        raise PTLEntityDiscoveryValidationError(
            "after_registered_at and after_evidence_id must be supplied together."
        )
    if after_evidence_id is not None and len(after_evidence_id) > 255:
        raise PTLEntityDiscoveryValidationError("after_evidence_id is too long.")

    subject, profile_id = _linked_institution(
        db, workspace_id=workspace_id, institution_subject_id=institution_subject_id,
    )
    run = PTLEntityDiscoveryRunV2(
        workspace_id=workspace_id,
        institution_subject_id=subject.subject_id,
        iec_institutional_profile_id=profile_id,
        algorithm_version=ALGORITHM_VERSION,
        run_status="QUEUED",
        query_started_at=None,
        created_by_user_id=actor_user_id,
        updated_by_user_id=actor_user_id,
        run_context_json={
            "scanner": "PTL_REGISTRY_ONLY",
            "source_scope": "EXACT_LINKED_IEC_INSTITUTION",
            "acquisition_performed": False,
            "provider_calls_performed": False,
            "source_payloads_copied": False,
            "canonical_subjects_created": False,
            "canonical_relationships_created": False,
            "vehicle_observations_treated_as_funds": False,
            "max_registry_records": int(max_registry_records),
            "_execution": {
                "max_registry_records": int(max_registry_records),
                "after_registered_at": _utc(after_registered_at).isoformat() if after_registered_at else None,
                "after_evidence_id": after_evidence_id,
            },
            "_worker": {
                "attempt_count": 0,
                "lease_owner": None,
                "lease_expires_at": None,
                "heartbeat_at": None,
                "last_outcome": "QUEUED",
            },
        },
    )
    try:
        db.add(run)
        db.commit()
        db.refresh(run)
    except Exception:
        db.rollback()
        raise
    return _run_payload(run)


def start_discovery_run(
    db: Session,
    *,
    workspace_id: int,
    institution_subject_id: UUID,
    actor_user_id: int,
    max_registry_records: int = 500,
    after_registered_at: datetime | None = None,
    after_evidence_id: str | None = None,
    discovery_run_id: UUID | None = None,
    lease_owner: str | None = None,
    lease_lost_event: Any | None = None,
) -> dict[str, Any]:
    if not 1 <= int(max_registry_records) <= MAX_SCAN_RECORDS:
        raise PTLEntityDiscoveryValidationError(
            f"max_registry_records must be between 1 and {MAX_SCAN_RECORDS}."
        )
    if (after_registered_at is None) != (after_evidence_id is None):
        raise PTLEntityDiscoveryValidationError(
            "after_registered_at and after_evidence_id must be supplied together."
        )
    if after_evidence_id is not None and len(after_evidence_id) > 255:
        raise PTLEntityDiscoveryValidationError("after_evidence_id is too long.")

    subject, profile_id = _linked_institution(
        db, workspace_id=workspace_id, institution_subject_id=institution_subject_id,
    )
    if discovery_run_id is None:
        # Retain the original synchronous service entry point for internal callers;
        # the HTTP API now uses queue_discovery_run() and the isolated worker.
        run = PTLEntityDiscoveryRunV2(
            workspace_id=workspace_id,
            institution_subject_id=subject.subject_id,
            iec_institutional_profile_id=profile_id,
            algorithm_version=ALGORITHM_VERSION,
            run_status="RUNNING",
            query_started_at=datetime.now(timezone.utc),
            created_by_user_id=actor_user_id,
            updated_by_user_id=actor_user_id,
            run_context_json={
                "scanner": "PTL_REGISTRY_ONLY",
                "source_scope": "EXACT_LINKED_IEC_INSTITUTION",
                "acquisition_performed": False,
                "provider_calls_performed": False,
                "source_payloads_copied": False,
                "canonical_subjects_created": False,
                "canonical_relationships_created": False,
                "vehicle_observations_treated_as_funds": False,
                "max_registry_records": int(max_registry_records),
            },
        )
        db.add(run)
        db.commit()
        db.refresh(run)
        run_id = run.discovery_run_id
    else:
        if not lease_owner:
            raise PTLEntityDiscoveryConflict("A worker lease is required to execute a queued discovery run.")
        run_id = UUID(str(discovery_run_id))
        queued_run = (
            db.query(
                PTLEntityDiscoveryRunV2.run_status,
                PTLEntityDiscoveryRunV2.run_context_json,
            )
            .filter(
                PTLEntityDiscoveryRunV2.workspace_id == workspace_id,
                PTLEntityDiscoveryRunV2.discovery_run_id == run_id,
                PTLEntityDiscoveryRunV2.institution_subject_id == institution_subject_id,
                PTLEntityDiscoveryRunV2.iec_institutional_profile_id == profile_id,
                PTLEntityDiscoveryRunV2.run_status == "RUNNING",
            )
            .one_or_none()
        )
        if queued_run is None:
            raise PTLEntityDiscoveryConflict("The queued discovery run is no longer active.")
        queued_context = dict(_json_mapping(queued_run.run_context_json))
        queued_worker = _json_mapping(queued_context.get("_worker"))
        lease_expiry = _parse_datetime(queued_worker.get("lease_expires_at"))
        if (
            str(queued_worker.get("lease_owner") or "") != str(lease_owner)
            or lease_expiry is None
            or lease_expiry <= datetime.now(timezone.utc)
        ):
            raise PTLEntityDiscoveryConflict("The discovery worker no longer owns an active lease for this run.")

    try:
        connection_namespaces = _connection_namespaces(
            db, workspace_id=workspace_id, institutional_profile_id=profile_id,
        )
        profile_expr = _institution_profile_id_expr()
        query = (
            db.query(EvidenceRegistryModel)
            .filter(
                EvidenceRegistryModel.workspace_id == workspace_id,
                profile_expr == profile_id,
            )
        )
        if after_registered_at is not None and after_evidence_id is not None:
            cursor_time = _utc(after_registered_at)
            query = query.filter(or_(
                EvidenceRegistryModel.registered_at > cursor_time,
                and_(
                    EvidenceRegistryModel.registered_at == cursor_time,
                    EvidenceRegistryModel.canonical_evidence_id > after_evidence_id,
                ),
            ))
        rows = (
            query.order_by(
                EvidenceRegistryModel.registered_at.asc(),
                EvidenceRegistryModel.canonical_evidence_id.asc(),
            )
            .limit(int(max_registry_records) + 1)
            .all()
        )
        has_more = len(rows) > int(max_registry_records)
        scan_rows = rows[:int(max_registry_records)]

        source_systems: set[str] = set()
        source_connections: set[str] = set()
        candidate_ids: set[UUID] = set()
        values_by_candidate_field: dict[tuple[UUID, str], set[str]] = defaultdict(set)
        identifier_values_by_candidate: dict[UUID, set[str]] = defaultdict(set)
        native_map: dict[tuple[str, str], UUID] = {}
        evidence_fingerprints: set[str] = set()
        relationship_fingerprints: set[str] = set()
        unresolved_relationship_count = 0
        vehicle_observation_count = 0

        for record in scan_rows:
            if lease_lost_event is not None and lease_lost_event.is_set():
                raise PTLEntityDiscoveryConflict("The discovery worker lost its durable lease before scan completion.")
            if len(str(record.canonical_evidence_id)) > 255:
                raise PTLEntityDiscoveryValidationError(
                    "A Registry canonical evidence reference exceeds the B1 persistence limit."
                )
            metadata = _record_metadata(record)
            canonical = _record_canonical(record)
            source = _source_context(
                record,
                metadata=metadata,
                connection_namespaces=connection_namespaces,
            )
            source_systems.add(str(source.get("source_system_id") or "UNRESOLVED_SOURCE_SYSTEM"))
            if source.get("connection_id"):
                source_connections.add(str(source["connection_id"]))

            # Vehicle data is deliberately not coerced into a Fund candidate.
            fields = _json_mapping(metadata.get("institutional_source_fields"))
            scope = _json_mapping(metadata.get("institutional_source_scope"))
            custom = _json_mapping(canonical.get("custom_fields"))
            if any(
                _text_or_none(m.get("vehicle_id")) or _text_or_none(m.get("vehicle_name"))
                for m in (fields, scope, metadata, custom)
            ):
                vehicle_observation_count += 1

            extracted = extract_entity_observations(
                metadata=metadata,
                canonical_payload=canonical,
            )
            for observation in extracted:
                candidate, _created = _get_or_create_candidate(
                    db,
                    workspace_id=workspace_id,
                    institutional_profile_id=profile_id,
                    run_id=run_id,
                    actor_user_id=actor_user_id,
                    observation=observation,
                    source=source,
                )
                candidate_ids.add(candidate.candidate_id)
                _record_source_identifier(
                    db,
                    workspace_id=workspace_id,
                    institutional_profile_id=profile_id,
                    run_id=run_id,
                    actor_user_id=actor_user_id,
                    candidate=candidate,
                    observation=observation,
                    source=source,
                )
                _record_evidence_observations(
                    db,
                    workspace_id=workspace_id,
                    institutional_profile_id=profile_id,
                    run_id=run_id,
                    actor_user_id=actor_user_id,
                    candidate=candidate,
                    record=record,
                    source=source,
                    metadata=metadata,
                    fields=observation.field_observations,
                    fingerprint_cache=evidence_fingerprints,
                )
                for field in observation.field_observations:
                    comparable_value = (
                        normalize_name(field.value)
                        if field.observation_kind in {"DISPLAY_NAME", "LEGAL_NAME"}
                        else field.value.strip()
                    )
                    values_by_candidate_field[(candidate.candidate_id, field.field_path)].add(comparable_value)
                    if field.observation_kind == "IDENTIFIER":
                        identifier_values_by_candidate[candidate.candidate_id].add(field.value.strip())
                if observation.native_entity_id:
                    native_map[(str(source["source_namespace_key"]), observation.native_entity_id)] = candidate.candidate_id

            relationship = extract_relationship_observation(
                metadata=metadata,
                canonical_payload=canonical,
            )
            if relationship is not None:
                unresolved = _record_relationship_observation(
                    db,
                    workspace_id=workspace_id,
                    institutional_profile_id=profile_id,
                    run_id=run_id,
                    actor_user_id=actor_user_id,
                    record=record,
                    source=source,
                    relationship=relationship,
                    native_map=native_map,
                    fingerprint_cache=relationship_fingerprints,
                )
                unresolved_relationship_count += int(unresolved)

        # Include observations persisted by earlier bounded pages/runs so a
        # conflict split across pagination boundaries is not hidden. This query
        # is limited to candidates and field paths touched by the current page.
        observed_candidate_ids = list(candidate_ids)
        observed_field_paths = sorted({field_path for _, field_path in values_by_candidate_field})
        if observed_candidate_ids and observed_field_paths:
            historical_observations = (
                db.query(
                    PTLEntityEvidenceObservationV2.candidate_id,
                    PTLEntityEvidenceObservationV2.source_field_path,
                    PTLEntityEvidenceObservationV2.source_field_value,
                )
                .filter(
                    PTLEntityEvidenceObservationV2.workspace_id == workspace_id,
                    PTLEntityEvidenceObservationV2.institutional_profile_id == profile_id,
                    PTLEntityEvidenceObservationV2.candidate_id.in_(observed_candidate_ids),
                    PTLEntityEvidenceObservationV2.source_field_path.in_(observed_field_paths),
                )
                .all()
            )
            for historical_candidate_id, field_path, field_value in historical_observations:
                comparable_value = (
                    normalize_name(field_value)
                    if field_path.rsplit(".", 1)[-1] in {
                        "fund_name", "fund_display_name", "fund_legal_name",
                        "strategy_name", "strategy_label", "strategy_code",
                        "entity_name", "legal_name",
                    }
                    else str(field_value).strip()
                )
                values_by_candidate_field[(historical_candidate_id, field_path)].add(comparable_value)
                # Identifier conflict checks span pages as well as the current scan.
                if field_path.rsplit(".", 1)[-1] in {"fund_id", "strategy_id", "entity_id"}:
                    identifier_values_by_candidate[historical_candidate_id].add(str(field_value).strip())

        # Detect same-field conflicting observations without collapsing
        # identities across different source namespaces. Cross-source matching
        # and reviewer resolution are intentionally B3 responsibilities.
        conflicted_candidate_ids: set[UUID] = set()
        for (candidate_id, field_path), values in values_by_candidate_field.items():
            if len(values) > 1:
                conflicted_candidate_ids.add(candidate_id)
        for candidate_id, identifier_values in identifier_values_by_candidate.items():
            if len(identifier_values) > 1:
                conflicted_candidate_ids.add(candidate_id)
        for candidate_id in candidate_ids:
            candidate = (
                db.query(PTLEntityDiscoveryCandidateV2)
                .filter(
                    PTLEntityDiscoveryCandidateV2.workspace_id == workspace_id,
                    PTLEntityDiscoveryCandidateV2.institutional_profile_id == profile_id,
                    PTLEntityDiscoveryCandidateV2.candidate_id == candidate_id,
                )
                .with_for_update()
                .first()
            )
            if candidate is None:
                continue
            conflicting_fields = sorted({
                field_path
                for (observed_candidate_id, field_path), values in values_by_candidate_field.items()
                if observed_candidate_id == candidate_id and len(values) > 1
            })
            if len(identifier_values_by_candidate.get(candidate_id, set())) > 1:
                conflicting_fields.append("source_native_identifier")
                conflicting_fields = sorted(set(conflicting_fields))
            if conflicting_fields:
                conflicted_candidate_ids.add(candidate_id)
                candidate.name_resolution_state = "CONFLICTED"
                if candidate.candidate_status not in {"LINKED", "REJECTED", "SUPERSEDED"}:
                    candidate.candidate_status = "IDENTITY_CONFLICT"
            else:
                if candidate.name_resolution_state == "UNKNOWN" and (
                    candidate.candidate_display_name or candidate.candidate_legal_name
                ):
                    candidate.name_resolution_state = "OBSERVED"
                if candidate.candidate_status == "DISCOVERED":
                    candidate.candidate_status = "NEEDS_REVIEW"
            context = dict(_json_mapping(candidate.candidate_context_json))
            context["conflicting_fields"] = sorted(set(context.get("conflicting_fields", [])) | set(conflicting_fields))
            candidate.candidate_context_json = context
            candidate.updated_by_user_id = actor_user_id
        db.flush()

        run = (
            db.query(PTLEntityDiscoveryRunV2)
            .filter(
                PTLEntityDiscoveryRunV2.workspace_id == workspace_id,
                PTLEntityDiscoveryRunV2.discovery_run_id == run_id,
                PTLEntityDiscoveryRunV2.institution_subject_id == institution_subject_id,
                PTLEntityDiscoveryRunV2.iec_institutional_profile_id == profile_id,
            )
            .populate_existing()
            .with_for_update()
            .first()
        )
        if run is None:
            raise PTLEntityDiscoveryNotFound("Discovery run not found.")
        run_context = dict(_json_mapping(run.run_context_json))
        if lease_owner is not None:
            worker_state = dict(_json_mapping(run_context.get("_worker")))
            lease_expiry = _parse_datetime(worker_state.get("lease_expires_at"))
            if (
                str(run.run_status).upper() != "RUNNING"
                or str(worker_state.get("lease_owner") or "") != str(lease_owner)
                or lease_expiry is None
                or lease_expiry <= datetime.now(timezone.utc)
                or (lease_lost_event is not None and lease_lost_event.is_set())
            ):
                raise PTLEntityDiscoveryConflict("The discovery worker lease expired or was superseded before commit.")
        last_record = scan_rows[-1] if scan_rows else None
        run.run_status = "PARTIAL" if has_more else "COMPLETED"
        run.source_connection_count = len(source_connections)
        run.evidence_source_count = len(source_systems)
        run.registry_records_scanned = len(scan_rows)
        run.candidate_count = len(candidate_ids)
        run.conflict_count = len(conflicted_candidate_ids)
        run.unresolved_relationship_count = unresolved_relationship_count
        run.evidence_registered_at_watermark = _utc(last_record.registered_at) if last_record else _utc(after_registered_at)
        run.evidence_id_watermark = str(last_record.canonical_evidence_id) if last_record else after_evidence_id
        run.query_completed_at = datetime.now(timezone.utc)
        run.updated_by_user_id = actor_user_id
        context = dict(_json_mapping(run.run_context_json))
        if lease_owner is not None:
            worker_state = dict(_json_mapping(context.get("_worker")))
            worker_state.update({
                "lease_owner": None,
                "lease_expires_at": None,
                "last_outcome": run.run_status,
                "completed_at": run.query_completed_at.isoformat(),
            })
            context["_worker"] = worker_state
        context.update({
            "has_more": bool(has_more),
            "next_cursor_available": bool(has_more and last_record),
            "vehicle_observations_ignored": vehicle_observation_count,
            "relationship_observations_recorded": len(relationship_fingerprints),
            "evidence_observations_recorded": len(evidence_fingerprints),
            "identity_resolution_deferred_to_b3": True,
            "canonical_linking_deferred_to_b3": True,
        })
        run.run_context_json = context
        db.commit()
        db.refresh(run)
        return _run_payload(run)

    except Exception as exc:
        db.rollback()
        try:
            failed_run = (
                db.query(PTLEntityDiscoveryRunV2)
                .filter(
                    PTLEntityDiscoveryRunV2.workspace_id == workspace_id,
                    PTLEntityDiscoveryRunV2.discovery_run_id == run_id,
                )
                .with_for_update()
                .first()
            )
            if failed_run is not None:
                context = dict(_json_mapping(failed_run.run_context_json))
                worker_state = dict(_json_mapping(context.get("_worker")))
                owns_run = (
                    lease_owner is None
                    or str(worker_state.get("lease_owner") or "") == str(lease_owner)
                )
                if str(failed_run.run_status).upper() == "RUNNING" and owns_run:
                    failed_run.run_status = "FAILED"
                    failed_run.error_code = "DISCOVERY_SCAN_FAILED"
                    failed_run.query_completed_at = datetime.now(timezone.utc)
                    failed_run.updated_by_user_id = actor_user_id
                    context["failure_class"] = type(exc).__name__[:64]
                    if lease_owner is not None:
                        worker_state.update({
                            "lease_owner": None,
                            "lease_expires_at": None,
                            "last_outcome": "FAILED",
                            "failure_class": type(exc).__name__[:64],
                        })
                        context["_worker"] = worker_state
                    failed_run.run_context_json = context
                    db.commit()
                else:
                    db.rollback()
        except Exception:
            db.rollback()
            logger.exception("Failed to persist PTL entity-discovery failure state.")
        if isinstance(exc, (PTLEntityDiscoveryNotFound, PTLEntityDiscoveryConflict, PTLEntityDiscoveryValidationError)):
            raise
        logger.exception("PTL Registry-only entity-discovery run failed: %s", run_id)
        if isinstance(exc, SQLAlchemyError):
            raise PTLEntityDiscoveryUnavailable(
                "The Registry discovery scan could not complete because a persistence dependency is unavailable."
            ) from exc
        raise PTLEntityDiscoveryUnavailable(
            "The Registry discovery scan could not complete."
        ) from exc



def _log_discovery_runs_request_context(
    db: Session, *, workspace_id: int, institution_subject_id: UUID,
) -> None:
    """Emit request-session identity without executing discovery-table probes.

    This diagnostic must not create an additional failure before the actual B2
    count query. to_regclass() reports relation visibility without raising when
    a relation is absent. The ordinary list query remains the operation under
    test and retains its existing exception handling.
    """
    try:
        bind = db.get_bind()
        if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
            return
        state = db.execute(text("""
            SELECT
                pg_backend_pid() AS backend_pid,
                current_database() AS database_name,
                current_user AS database_role,
                current_schema() AS current_schema,
                current_setting('search_path') AS search_path,
                current_setting('ttl.workspace_id', true) AS rls_workspace_id,
                current_schemas(true)::text AS effective_schemas,
                to_regclass('ttl_ptl_entity_discovery_runs_v2')::text AS unqualified_relation,
                to_regclass('public.ttl_ptl_entity_discovery_runs_v2')::text AS public_relation,
                inet_server_addr()::text AS server_address,
                inet_server_port() AS server_port,
                current_setting('application_name') AS application_name
        """)).mappings().one()
        logger.warning(
            "PTL_B2_RUN_REQUEST_CONTEXT workspace_id=%s institution_subject_id=%s "
            "backend_pid=%s database=%s role=%s current_schema=%s search_path=%s "
            "rls_workspace_id=%s effective_schemas=%s unqualified_relation=%s "
            "public_relation=%s server_address=%s server_port=%s application_name=%s",
            int(workspace_id), str(institution_subject_id), state["backend_pid"],
            state["database_name"], state["database_role"], state["current_schema"],
            state["search_path"], state["rls_workspace_id"], state["effective_schemas"],
            state["unqualified_relation"], state["public_relation"],
            state["server_address"], state["server_port"], state["application_name"],
        )
    except SQLAlchemyError as exc:
        # Do not mask the real B2 query failure with a diagnostic-only failure.
        original = getattr(exc, "orig", None)
        sqlstate = (
            getattr(original, "sqlstate", None)
            or getattr(original, "pgcode", None)
        )
        logger.warning(
            "PTL_B2_RUN_REQUEST_CONTEXT_PROBE_FAILURE workspace_id=%s "
            "institution_subject_id=%s exception_type=%s sqlstate=%s",
            int(workspace_id), str(institution_subject_id), type(exc).__name__,
            sqlstate or "UNAVAILABLE",
        )


def prepare_discovery_run_dispatch(
    db: Session,
    *,
    workspace_id: int,
    institution_subject_id: UUID,
    discovery_run_id: UUID,
) -> dict[str, Any]:
    """Return a dispatchable run, rejecting legacy RUNNING rows without saved input."""
    payload = get_discovery_run(
        db,
        workspace_id=workspace_id,
        institution_subject_id=institution_subject_id,
        discovery_run_id=discovery_run_id,
    )
    if payload.get("dispatch_available"):
        return payload
    if payload.get("run_status") == "RUNNING":
        context = dict(payload.get("run_context") or {})
        if not context.get("worker", {}).get("attempt_count"):
            raise PTLEntityDiscoveryConflict(
                "This run predates durable worker dispatch and has no saved cursor/lease. It requires controlled recovery; it was not changed."
            )
        raise PTLEntityDiscoveryConflict("The discovery run is already owned by an active worker or is not yet eligible for recovery.")
    raise PTLEntityDiscoveryConflict("This discovery run is not eligible for dispatch or retry.")


def list_discovery_runs(
    db: Session, *, workspace_id: int, institution_subject_id: UUID,
    page: int = 1, page_size: int = 25,
) -> dict[str, Any]:
    _, profile_id = _linked_institution(db, workspace_id=workspace_id, institution_subject_id=institution_subject_id)
    _log_discovery_runs_request_context(
        db, workspace_id=workspace_id, institution_subject_id=institution_subject_id,
    )
    count_query = (
        db.query(func.count(PTLEntityDiscoveryRunV2.discovery_run_id))
        .filter(
            PTLEntityDiscoveryRunV2.workspace_id == workspace_id,
            PTLEntityDiscoveryRunV2.institution_subject_id == institution_subject_id,
            PTLEntityDiscoveryRunV2.iec_institutional_profile_id == profile_id,
        )
    )
    try:
        compiled_count_sql = str(count_query.statement.compile(
            dialect=db.get_bind().dialect,
            compile_kwargs={"literal_binds": False},
        ))
        logger.warning(
            "PTL_B2_RUN_COUNT_SQL workspace_id=%s institution_subject_id=%s sql=%s",
            int(workspace_id), str(institution_subject_id), compiled_count_sql[:1800],
        )
        total = count_query.scalar() or 0
    except SQLAlchemyError as exc:
        _log_b2_database_failure(
            "discovery_runs.count",
            workspace_id=workspace_id, institution_subject_id=institution_subject_id, exc=exc,
        )
        raise
    try:
        rows = (
            db.query(PTLEntityDiscoveryRunV2)
            .filter(
                PTLEntityDiscoveryRunV2.workspace_id == workspace_id,
                PTLEntityDiscoveryRunV2.institution_subject_id == institution_subject_id,
                PTLEntityDiscoveryRunV2.iec_institutional_profile_id == profile_id,
            )
            .order_by(PTLEntityDiscoveryRunV2.created_at.desc(), PTLEntityDiscoveryRunV2.discovery_run_id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
    except SQLAlchemyError as exc:
        _log_b2_database_failure(
            "discovery_runs.page",
            workspace_id=workspace_id, institution_subject_id=institution_subject_id, exc=exc,
        )
        raise
    return {"items": [_run_payload(row) for row in rows], "page": page, "page_size": page_size, "total": int(total)}


def get_discovery_run(
    db: Session, *, workspace_id: int, institution_subject_id: UUID, discovery_run_id: UUID,
) -> dict[str, Any]:
    _, profile_id = _linked_institution(db, workspace_id=workspace_id, institution_subject_id=institution_subject_id)
    run = (
        db.query(PTLEntityDiscoveryRunV2)
        .filter(
            PTLEntityDiscoveryRunV2.workspace_id == workspace_id,
            PTLEntityDiscoveryRunV2.institution_subject_id == institution_subject_id,
            PTLEntityDiscoveryRunV2.iec_institutional_profile_id == profile_id,
            PTLEntityDiscoveryRunV2.discovery_run_id == discovery_run_id,
        )
        .first()
    )
    if run is None:
        raise PTLEntityDiscoveryNotFound("Discovery run not found.")
    return _run_payload(run)


def list_discovery_candidates(
    db: Session, *, workspace_id: int, institution_subject_id: UUID,
    page: int = 1, page_size: int = 25,
    entity_kind: str | None = None, candidate_status: str | None = None,
    search: str | None = None,
) -> dict[str, Any]:
    _, profile_id = _linked_institution(db, workspace_id=workspace_id, institution_subject_id=institution_subject_id)
    query = db.query(PTLEntityDiscoveryCandidateV2).filter(
        PTLEntityDiscoveryCandidateV2.workspace_id == workspace_id,
        PTLEntityDiscoveryCandidateV2.institutional_profile_id == profile_id,
    )
    if entity_kind:
        query = query.filter(PTLEntityDiscoveryCandidateV2.entity_kind == entity_kind.upper())
    if candidate_status:
        query = query.filter(PTLEntityDiscoveryCandidateV2.candidate_status == candidate_status.upper())
    if search:
        needle = f"%{search.strip()}%"
        query = query.filter(or_(
            PTLEntityDiscoveryCandidateV2.candidate_display_name.ilike(needle),
            PTLEntityDiscoveryCandidateV2.candidate_legal_name.ilike(needle),
        ))
    total = query.with_entities(func.count(PTLEntityDiscoveryCandidateV2.candidate_id)).scalar() or 0
    rows = (
        query.order_by(
            PTLEntityDiscoveryCandidateV2.last_seen_at.desc(),
            PTLEntityDiscoveryCandidateV2.candidate_id.asc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "items": _candidate_summaries(db, rows),
        "page": page,
        "page_size": page_size,
        "total": int(total),
    }


def get_discovery_candidate(
    db: Session, *, workspace_id: int, institution_subject_id: UUID, candidate_id: UUID,
) -> dict[str, Any]:
    _, profile_id = _linked_institution(db, workspace_id=workspace_id, institution_subject_id=institution_subject_id)
    candidate = (
        db.query(PTLEntityDiscoveryCandidateV2)
        .filter(
            PTLEntityDiscoveryCandidateV2.workspace_id == workspace_id,
            PTLEntityDiscoveryCandidateV2.institutional_profile_id == profile_id,
            PTLEntityDiscoveryCandidateV2.candidate_id == candidate_id,
        )
        .first()
    )
    if candidate is None:
        raise PTLEntityDiscoveryNotFound("Discovery candidate not found.")

    identifiers = (
        db.query(PTLEntitySourceIdentifierV2)
        .filter(
            PTLEntitySourceIdentifierV2.workspace_id == workspace_id,
            PTLEntitySourceIdentifierV2.institutional_profile_id == profile_id,
            PTLEntitySourceIdentifierV2.candidate_id == candidate_id,
        )
        .order_by(PTLEntitySourceIdentifierV2.first_seen_at.asc(), PTLEntitySourceIdentifierV2.identifier_id.asc())
        .all()
    )
    evidence = (
        db.query(PTLEntityEvidenceObservationV2)
        .filter(
            PTLEntityEvidenceObservationV2.workspace_id == workspace_id,
            PTLEntityEvidenceObservationV2.institutional_profile_id == profile_id,
            PTLEntityEvidenceObservationV2.candidate_id == candidate_id,
        )
        .order_by(PTLEntityEvidenceObservationV2.evidence_registered_at.desc(), PTLEntityEvidenceObservationV2.observation_id.asc())
        .limit(500)
        .all()
    )
    relationships = (
        db.query(PTLSourceRelationshipObservationV2)
        .filter(
            PTLSourceRelationshipObservationV2.workspace_id == workspace_id,
            PTLSourceRelationshipObservationV2.institutional_profile_id == profile_id,
            or_(
                PTLSourceRelationshipObservationV2.parent_candidate_id == candidate_id,
                PTLSourceRelationshipObservationV2.child_candidate_id == candidate_id,
            ),
        )
        .order_by(PTLSourceRelationshipObservationV2.evidence_registered_at.desc())
        .limit(250)
        .all()
    )
    return {
        "candidate": _candidate_summary(
            candidate,
            identifier_count=len(identifiers),
            observation_count=len(evidence),
            relationship_count=len(relationships),
        ),
        "candidate_context": dict(_json_mapping(candidate.candidate_context_json)),
        "identifiers": [{
            "identifier_id": str(row.identifier_id),
            "entity_kind": row.entity_kind,
            "source_namespace_key": row.source_namespace_key,
            "source_system_id": row.source_system_id,
            "source_system_key": row.source_system_key,
            "provider_id": row.provider_id,
            "native_entity_id": row.native_entity_id,
            "native_entity_type": row.native_entity_type,
            "source_name": row.source_name,
            "identifier_status": row.identifier_status,
            "is_primary": row.is_primary,
            "first_seen_at": row.first_seen_at.isoformat() if row.first_seen_at else None,
            "last_seen_at": row.last_seen_at.isoformat() if row.last_seen_at else None,
        } for row in identifiers],
        "evidence_observations": [{
            "observation_id": str(row.observation_id),
            "discovery_run_id": str(row.discovery_run_id),
            "canonical_evidence_id": row.canonical_evidence_id,
            "evidence_version": row.evidence_version,
            "evidence_hash": row.evidence_hash,
            "provider_id": row.provider_id,
            "source_system_id": row.source_system_id,
            "source_system_key": row.source_system_key,
            "source_node_id": row.source_node_id,
            "psc_id": row.psc_id,
            "connection_id": row.connection_id,
            "source_record_type": row.source_record_type,
            "source_record_id": row.source_record_id,
            "observed_at": row.observed_at.isoformat() if row.observed_at else None,
            "effective_at": row.effective_at.isoformat() if row.effective_at else None,
            "evidence_registered_at": row.evidence_registered_at.isoformat() if row.evidence_registered_at else None,
            "observation_kind": row.observation_kind,
            "source_field_path": row.source_field_path,
            "source_field_value": row.source_field_value,
            "value_fingerprint": row.value_fingerprint,
            "observation_fingerprint": row.observation_fingerprint,
        } for row in evidence],
        "source_relationship_observations": [{
            "source_relationship_observation_id": str(row.source_relationship_observation_id),
            "discovery_run_id": str(row.discovery_run_id),
            "canonical_evidence_id": row.canonical_evidence_id,
            "evidence_version": row.evidence_version,
            "evidence_hash": row.evidence_hash,
            "source_system_id": row.source_system_id,
            "source_system_key": row.source_system_key,
            "source_record_type": row.source_record_type,
            "source_record_id": row.source_record_id,
            "source_relationship_id": row.source_relationship_id,
            "relationship_type_raw": row.relationship_type_raw,
            "parent_entity_ref": row.parent_entity_ref,
            "child_entity_ref": row.child_entity_ref,
            "parent_candidate_id": str(row.parent_candidate_id) if row.parent_candidate_id else None,
            "child_candidate_id": str(row.child_candidate_id) if row.child_candidate_id else None,
            "relationship_id_field_path": row.relationship_id_field_path,
            "relationship_type_field_path": row.relationship_type_field_path,
            "parent_ref_field_path": row.parent_ref_field_path,
            "child_ref_field_path": row.child_ref_field_path,
            "evidence_registered_at": row.evidence_registered_at.isoformat() if row.evidence_registered_at else None,
            "observation_fingerprint": row.observation_fingerprint,
            "resolution_state": "RESOLVED" if row.parent_candidate_id and row.child_candidate_id else "UNRESOLVED",
        } for row in relationships],
    }


def _text_or_none(value: Any) -> str | None:
    if value is None:
        return None
    text_value = str(value).strip()
    return text_value or None
