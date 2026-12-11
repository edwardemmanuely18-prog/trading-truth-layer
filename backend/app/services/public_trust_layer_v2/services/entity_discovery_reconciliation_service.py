"""PTL B3.1 reviewer-controlled cross-source identity reconciliation.

This service records explicit reviewer decisions against the existing B1/B2
candidate, identifier, evidence-observation and append-only decision models.
It never merges candidate rows, creates PTL subjects, creates PTL relationships,
changes IEC grants, or publishes profile material.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.ptl_entity_discovery_v2 import (
    PTLEntityDiscoveryCandidateV2,
    PTLEntityDiscoveryDecisionV2,
    PTLEntityEvidenceObservationV2,
    PTLEntitySourceIdentifierV2,
)
from app.models.public_trust_layer_v2 import PTLSubjectV2
from .entity_discovery_service import (
    PTLEntityDiscoveryConflict,
    PTLEntityDiscoveryNotFound,
    PTLEntityDiscoveryValidationError,
    _linked_institution,
)

B3_1_DECISION_TYPES = frozenset({
    "LINK_EXISTING_SUBJECT",
    "PROPOSE_SUBJECT_CREATION",
    "REJECT_CANDIDATE",
    "CONFIRM_SOURCE_IDENTIFIER",
    "REJECT_SOURCE_IDENTIFIER",
    "REQUEST_CANDIDATE_MERGE",
})
_TERMINAL_CANDIDATE_STATES = frozenset({"LINKED", "REJECTED", "SUPERSEDED"})
_MAX_DECISION_CONTEXT_BYTES = 8_192


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _decision_payload(row: PTLEntityDiscoveryDecisionV2) -> dict[str, Any]:
    context = dict(_mapping(row.decision_context_json))
    # The internal digest is only an idempotency guard, not part of the public API.
    context.pop("_b3_1_request_sha256", None)
    return {
        "decision_id": str(row.decision_id),
        "workspace_id": row.workspace_id,
        "institutional_profile_id": row.institutional_profile_id,
        "candidate_id": str(row.candidate_id) if row.candidate_id else None,
        "source_identifier_id": str(row.source_identifier_id) if row.source_identifier_id else None,
        "source_relationship_observation_id": (
            str(row.source_relationship_observation_id)
            if row.source_relationship_observation_id else None
        ),
        "decision_type": row.decision_type,
        "target_subject_id": str(row.target_subject_id) if row.target_subject_id else None,
        "target_candidate_id": str(row.target_candidate_id) if row.target_candidate_id else None,
        "rationale": row.rationale,
        "decision_context": context,
        "decided_by_user_id": row.decided_by_user_id,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _canonical_request_hash(request: Mapping[str, Any]) -> str:
    try:
        encoded = json.dumps(
            request,
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise PTLEntityDiscoveryValidationError(
            "decision_context_json must contain finite JSON-compatible values only."
        ) from exc
    if len(encoded) > _MAX_DECISION_CONTEXT_BYTES:
        raise PTLEntityDiscoveryValidationError(
            f"The decision context must not exceed {_MAX_DECISION_CONTEXT_BYTES} UTF-8 bytes."
        )
    return hashlib.sha256(encoded).hexdigest()


def _find_decision_by_id(db: Session, decision_id: UUID) -> PTLEntityDiscoveryDecisionV2 | None:
    return (
        db.query(PTLEntityDiscoveryDecisionV2)
        .filter(PTLEntityDiscoveryDecisionV2.decision_id == decision_id)
        .first()
    )


def _return_idempotent_or_conflict(
    row: PTLEntityDiscoveryDecisionV2 | None,
    *,
    decision_id: UUID,
    workspace_id: int,
    institutional_profile_id: str,
    actor_user_id: int,
    request_sha256: str,
) -> dict[str, Any] | None:
    if row is None:
        return None
    stored = _mapping(row.decision_context_json).get("_b3_1_request_sha256")
    if (
        row.workspace_id != workspace_id
        or row.institutional_profile_id != institutional_profile_id
        or row.decided_by_user_id != actor_user_id
        or stored != request_sha256
    ):
        raise PTLEntityDiscoveryConflict(
            "The decision UUID has already been used for a different request or scope."
        )
    return _decision_payload(row)


def list_candidate_decisions(
    db: Session,
    *,
    workspace_id: int,
    institution_subject_id: UUID,
    candidate_id: UUID,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    if page < 1 or page_size < 1 or page_size > 100:
        raise PTLEntityDiscoveryValidationError("page must be >= 1 and page_size must be between 1 and 100.")
    _, profile_id = _linked_institution(
        db,
        workspace_id=workspace_id,
        institution_subject_id=institution_subject_id,
    )
    candidate_exists = (
        db.query(PTLEntityDiscoveryCandidateV2.candidate_id)
        .filter(
            PTLEntityDiscoveryCandidateV2.workspace_id == workspace_id,
            PTLEntityDiscoveryCandidateV2.institutional_profile_id == profile_id,
            PTLEntityDiscoveryCandidateV2.candidate_id == candidate_id,
        )
        .first()
    )
    if candidate_exists is None:
        raise PTLEntityDiscoveryNotFound("Discovery candidate not found.")

    query = db.query(PTLEntityDiscoveryDecisionV2).filter(
        PTLEntityDiscoveryDecisionV2.workspace_id == workspace_id,
        PTLEntityDiscoveryDecisionV2.institutional_profile_id == profile_id,
        PTLEntityDiscoveryDecisionV2.candidate_id == candidate_id,
    )
    total = int(query.with_entities(PTLEntityDiscoveryDecisionV2.decision_id).count() or 0)
    rows = (
        query.order_by(
            PTLEntityDiscoveryDecisionV2.created_at.desc(),
            PTLEntityDiscoveryDecisionV2.decision_id.desc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    return {
        "items": [_decision_payload(row) for row in rows],
        "page": page,
        "page_size": page_size,
        "total": total,
    }


def submit_candidate_decision(
    db: Session,
    *,
    workspace_id: int,
    institution_subject_id: UUID,
    candidate_id: UUID,
    actor_user_id: int,
    decision_id: UUID,
    expected_candidate_version: int,
    decision_type: str,
    rationale: str,
    target_subject_id: UUID | None = None,
    target_candidate_id: UUID | None = None,
    expected_target_candidate_version: int | None = None,
    source_identifier_id: UUID | None = None,
    evidence_observation_id: UUID | None = None,
    decision_context_json: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Apply one B3.1 reviewer decision atomically and retry-safely.

    ``decision_id`` is the caller-supplied idempotency key and the existing
    decision table primary key. Candidate rows are locked in UUID order and
    their submitted versions are checked before any state transition.
    """
    normalized_type = str(decision_type or "").strip().upper()
    if normalized_type not in B3_1_DECISION_TYPES:
        raise PTLEntityDiscoveryValidationError(
            "decision_type is not supported by B3.1 identity reconciliation."
        )
    normalized_rationale = str(rationale or "").strip()
    if not 3 <= len(normalized_rationale) <= 2_000:
        raise PTLEntityDiscoveryValidationError("rationale must contain between 3 and 2,000 characters.")
    if expected_candidate_version < 1:
        raise PTLEntityDiscoveryValidationError("expected_candidate_version must be >= 1.")

    if normalized_type == "LINK_EXISTING_SUBJECT" and target_subject_id is None:
        raise PTLEntityDiscoveryValidationError("LINK_EXISTING_SUBJECT requires target_subject_id.")
    if normalized_type != "LINK_EXISTING_SUBJECT" and target_subject_id is not None:
        raise PTLEntityDiscoveryValidationError("target_subject_id is valid only for LINK_EXISTING_SUBJECT.")
    if normalized_type == "REQUEST_CANDIDATE_MERGE":
        if target_candidate_id is None or expected_target_candidate_version is None:
            raise PTLEntityDiscoveryValidationError(
                "REQUEST_CANDIDATE_MERGE requires target_candidate_id and expected_target_candidate_version."
            )
        if target_candidate_id == candidate_id:
            raise PTLEntityDiscoveryValidationError("A candidate cannot request a merge with itself.")
        if expected_target_candidate_version < 1:
            raise PTLEntityDiscoveryValidationError("expected_target_candidate_version must be >= 1.")
    elif target_candidate_id is not None or expected_target_candidate_version is not None:
        raise PTLEntityDiscoveryValidationError(
            "target_candidate_id and expected_target_candidate_version are valid only for REQUEST_CANDIDATE_MERGE."
        )
    if normalized_type in {"CONFIRM_SOURCE_IDENTIFIER", "REJECT_SOURCE_IDENTIFIER"}:
        if source_identifier_id is None:
            raise PTLEntityDiscoveryValidationError(f"{normalized_type} requires source_identifier_id.")
    elif source_identifier_id is not None:
        raise PTLEntityDiscoveryValidationError(
            "source_identifier_id is valid only for source-identifier decisions."
        )

    supplied_context = dict(_mapping(decision_context_json))
    request = {
        "workspace_id": workspace_id,
        "institution_subject_id": str(institution_subject_id),
        "candidate_id": str(candidate_id),
        "actor_user_id": actor_user_id,
        "decision_id": str(decision_id),
        "expected_candidate_version": expected_candidate_version,
        "decision_type": normalized_type,
        "rationale": normalized_rationale,
        "target_subject_id": str(target_subject_id) if target_subject_id else None,
        "target_candidate_id": str(target_candidate_id) if target_candidate_id else None,
        "expected_target_candidate_version": expected_target_candidate_version,
        "source_identifier_id": str(source_identifier_id) if source_identifier_id else None,
        "evidence_observation_id": str(evidence_observation_id) if evidence_observation_id else None,
        "decision_context_json": supplied_context,
    }
    request_sha256 = _canonical_request_hash(request)

    _, profile_id = _linked_institution(
        db,
        workspace_id=workspace_id,
        institution_subject_id=institution_subject_id,
    )
    existing = _return_idempotent_or_conflict(
        _find_decision_by_id(db, decision_id),
        decision_id=decision_id,
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        actor_user_id=actor_user_id,
        request_sha256=request_sha256,
    )
    if existing is not None:
        return existing

    lock_ids = [candidate_id]
    if target_candidate_id is not None:
        lock_ids.append(target_candidate_id)
    locked_candidates = (
        db.query(PTLEntityDiscoveryCandidateV2)
        .filter(
            PTLEntityDiscoveryCandidateV2.workspace_id == workspace_id,
            PTLEntityDiscoveryCandidateV2.institutional_profile_id == profile_id,
            PTLEntityDiscoveryCandidateV2.candidate_id.in_(lock_ids),
        )
        .order_by(PTLEntityDiscoveryCandidateV2.candidate_id.asc())
        .with_for_update()
        .all()
    )
    by_id = {row.candidate_id: row for row in locked_candidates}
    candidate = by_id.get(candidate_id)
    if candidate is None:
        raise PTLEntityDiscoveryNotFound("Discovery candidate not found.")
    target_candidate = by_id.get(target_candidate_id) if target_candidate_id else None
    if target_candidate_id is not None and target_candidate is None:
        raise PTLEntityDiscoveryNotFound("Target discovery candidate not found in this institution scope.")

    # Recheck after acquiring row locks: another identical request may have
    # committed while this request waited for the same candidate.
    existing = _return_idempotent_or_conflict(
        _find_decision_by_id(db, decision_id),
        decision_id=decision_id,
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        actor_user_id=actor_user_id,
        request_sha256=request_sha256,
    )
    if existing is not None:
        return existing

    if int(candidate.version_number) != int(expected_candidate_version):
        raise PTLEntityDiscoveryConflict(
            f"Candidate version changed: expected {expected_candidate_version}, current {candidate.version_number}. Refresh before retrying."
        )
    if candidate.candidate_status in {"REJECTED", "SUPERSEDED"}:
        raise PTLEntityDiscoveryConflict("A rejected or superseded candidate cannot receive a new B3.1 decision.")

    evidence_observation = None
    if evidence_observation_id is not None:
        evidence_observation = (
            db.query(PTLEntityEvidenceObservationV2)
            .filter(
                PTLEntityEvidenceObservationV2.workspace_id == workspace_id,
                PTLEntityEvidenceObservationV2.institutional_profile_id == profile_id,
                PTLEntityEvidenceObservationV2.candidate_id == candidate_id,
                PTLEntityEvidenceObservationV2.observation_id == evidence_observation_id,
            )
            .first()
        )
        if evidence_observation is None:
            raise PTLEntityDiscoveryNotFound(
                "The evidence observation does not belong to this candidate and institution scope."
            )

    target_subject = None
    if normalized_type == "LINK_EXISTING_SUBJECT":
        target_subject = (
            db.query(PTLSubjectV2)
            .filter(
                PTLSubjectV2.workspace_id == workspace_id,
                PTLSubjectV2.subject_id == target_subject_id,
            )
            .with_for_update()
            .first()
        )
        if target_subject is None:
            raise PTLEntityDiscoveryNotFound("Target PTL subject not found in this workspace.")
        if candidate.candidate_status == "LINKED":
            raise PTLEntityDiscoveryConflict("The candidate is already linked; a second link decision is not permitted.")
        if target_subject.subject_type != candidate.entity_kind:
            raise PTLEntityDiscoveryValidationError(
                f"A {candidate.entity_kind} candidate can link only to a {candidate.entity_kind} PTL subject."
            )
        if target_subject.profile_status == "ARCHIVED":
            raise PTLEntityDiscoveryConflict("An archived PTL subject cannot receive a new candidate link.")
        if candidate.candidate_status in {"REJECTED", "SUPERSEDED"}:
            raise PTLEntityDiscoveryConflict("A rejected or superseded candidate cannot be linked.")
        if candidate.accepted_subject_id and candidate.accepted_subject_id != target_subject_id:
            raise PTLEntityDiscoveryConflict("The candidate is already linked to a different PTL subject.")

    if normalized_type == "REQUEST_CANDIDATE_MERGE":
        assert target_candidate is not None
        if target_candidate.entity_kind != candidate.entity_kind:
            raise PTLEntityDiscoveryValidationError("Only candidates of the same entity kind can be compared for a merge request.")
        if int(target_candidate.version_number) != int(expected_target_candidate_version):
            raise PTLEntityDiscoveryConflict(
                "The target candidate version changed. Refresh both candidates before retrying."
            )
        if candidate.candidate_status in _TERMINAL_CANDIDATE_STATES or target_candidate.candidate_status in _TERMINAL_CANDIDATE_STATES:
            raise PTLEntityDiscoveryConflict("Linked, rejected or superseded candidates cannot enter a merge-request state.")

    source_identifier = None
    if source_identifier_id is not None:
        source_identifier = (
            db.query(PTLEntitySourceIdentifierV2)
            .filter(
                PTLEntitySourceIdentifierV2.workspace_id == workspace_id,
                PTLEntitySourceIdentifierV2.institutional_profile_id == profile_id,
                PTLEntitySourceIdentifierV2.candidate_id == candidate_id,
                PTLEntitySourceIdentifierV2.identifier_id == source_identifier_id,
            )
            .with_for_update()
            .first()
        )
        if source_identifier is None:
            raise PTLEntityDiscoveryNotFound(
                "The source identifier does not belong to this candidate and institution scope."
            )
        if source_identifier.entity_kind != candidate.entity_kind:
            raise PTLEntityDiscoveryValidationError(
                "The source identifier entity kind does not match its candidate."
            )
        if source_identifier.identifier_status in {"REJECTED", "RETIRED"}:
            raise PTLEntityDiscoveryConflict("A rejected or retired source identifier cannot be confirmed or rejected again.")
        if source_identifier.identifier_status == "CONFIRMED":
            raise PTLEntityDiscoveryConflict("The source identifier is already confirmed.")

    if normalized_type == "REJECT_CANDIDATE":
        if candidate.candidate_status == "LINKED" or candidate.accepted_subject_id is not None:
            raise PTLEntityDiscoveryConflict("A linked candidate cannot be rejected.")
        if candidate.candidate_status == "REJECTED":
            raise PTLEntityDiscoveryConflict("The candidate is already rejected.")

    # Apply only the state transition authorized by the selected B3.1 decision.
    if normalized_type == "LINK_EXISTING_SUBJECT":
        candidate.accepted_subject_id = target_subject.subject_id
        candidate.candidate_status = "LINKED"
    elif normalized_type == "PROPOSE_SUBJECT_CREATION":
        if candidate.candidate_status in _TERMINAL_CANDIDATE_STATES:
            raise PTLEntityDiscoveryConflict("A linked, rejected or superseded candidate cannot receive a creation proposal.")
        candidate.candidate_status = "MATCH_PROPOSED"
    elif normalized_type == "REJECT_CANDIDATE":
        candidate.candidate_status = "REJECTED"
    elif normalized_type == "CONFIRM_SOURCE_IDENTIFIER":
        assert source_identifier is not None
        source_identifier.identifier_status = "CONFIRMED"
        source_identifier.updated_by_user_id = actor_user_id
    elif normalized_type == "REJECT_SOURCE_IDENTIFIER":
        assert source_identifier is not None
        source_identifier.identifier_status = "REJECTED"
        source_identifier.updated_by_user_id = actor_user_id
    elif normalized_type == "REQUEST_CANDIDATE_MERGE":
        assert target_candidate is not None
        candidate.candidate_status = "MATCH_PROPOSED"
        target_candidate.candidate_status = "MATCH_PROPOSED"
        target_candidate.version_number = int(target_candidate.version_number) + 1
        target_candidate.updated_by_user_id = actor_user_id

    candidate.version_number = int(candidate.version_number) + 1
    candidate.updated_by_user_id = actor_user_id

    decision_context = {
        "contract": "PTL_B3.1",
        "expected_candidate_version": expected_candidate_version,
        "evidence_observation_id": str(evidence_observation.observation_id) if evidence_observation else None,
        "review_context": supplied_context,
        "_b3_1_request_sha256": request_sha256,
    }
    decision = PTLEntityDiscoveryDecisionV2(
        decision_id=decision_id,
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        candidate_id=candidate_id,
        source_identifier_id=source_identifier_id,
        decision_type=normalized_type,
        target_subject_id=target_subject_id,
        target_candidate_id=target_candidate_id,
        rationale=normalized_rationale,
        decision_context_json=decision_context,
        decided_by_user_id=actor_user_id,
    )
    db.add(decision)
    try:
        db.commit()
        db.refresh(decision)
    except IntegrityError:
        db.rollback()
        # A concurrent duplicate decision UUID may have won the insert race.
        existing = _return_idempotent_or_conflict(
            _find_decision_by_id(db, decision_id),
            decision_id=decision_id,
            workspace_id=workspace_id,
            institutional_profile_id=profile_id,
            actor_user_id=actor_user_id,
            request_sha256=request_sha256,
        )
        if existing is not None:
            return existing
        raise PTLEntityDiscoveryConflict("The decision could not be recorded because its idempotency key conflicted.")
    return _decision_payload(decision)


__all__ = [
    "B3_1_DECISION_TYPES",
    "list_candidate_decisions",
    "submit_candidate_decision",
]
