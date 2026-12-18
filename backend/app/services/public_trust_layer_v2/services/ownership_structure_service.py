from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.evidence_registry import EvidenceRegistryModel
from app.models.public_trust_layer_v2 import PTLOwnershipStructureVersionV2, PTLSubjectV2
from app.schemas.public_trust_layer_v2 import (
    PTLOwnershipStructureReview,
    PTLOwnershipStructureSubmit,
    PTLOwnershipStructureUpsert,
    PTLOwnershipStructureWithdraw,
)
from app.services.public_trust_layer_v2.domain.snapshot import canonical_snapshot_sha256
from app.services.public_trust_layer_v2.services.profile_service import (
    PTLConflict,
    PTLNotFound,
    PTLValidationError,
    _commit,
    _record_audit,
    _uuid,
)


OWNERSHIP_REVIEW_NOTICE = (
    "Workspace review is an internal process outcome only. It is not independent legal verification, "
    "a registry confirmation, or a legal opinion."
)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _subject(db: Session, *, workspace_id: int, subject_id: UUID | str, for_update: bool = False) -> PTLSubjectV2:
    parsed_id = _uuid(subject_id)
    query = db.query(PTLSubjectV2).filter(
        PTLSubjectV2.workspace_id == workspace_id,
        PTLSubjectV2.subject_id == parsed_id,
    )
    if for_update:
        query = query.with_for_update()
    row = query.first()
    if row is None:
        raise PTLNotFound("Institution profile subject was not found in this workspace.")
    if row.subject_type != "INSTITUTION":
        raise PTLValidationError("Ownership & Structure is currently available only for INSTITUTION profile subjects.")
    return row


def _latest_row(db: Session, *, workspace_id: int, subject_id: UUID) -> PTLOwnershipStructureVersionV2 | None:
    return (
        db.query(PTLOwnershipStructureVersionV2)
        .filter(
            PTLOwnershipStructureVersionV2.workspace_id == workspace_id,
            PTLOwnershipStructureVersionV2.subject_id == subject_id,
        )
        .order_by(PTLOwnershipStructureVersionV2.record_version.desc())
        .first()
    )


def _serialize_row(row: PTLOwnershipStructureVersionV2) -> dict[str, Any]:
    return {
        "record_id": str(row.record_id),
        "workspace_id": int(row.workspace_id),
        "subject_id": str(row.subject_id),
        "record_version": int(row.record_version),
        "lifecycle_state": row.lifecycle_state,
        "source_classification": "DRAFT_DECLARATION" if row.lifecycle_state == "DRAFT" else "SUBJECT_DECLARED",
        "independent_verification": "NOT_ESTABLISHED",
        "structure_payload": deepcopy(row.structure_payload_json or {}),
        "payload_sha256": row.payload_sha256,
        "attestation": deepcopy(row.attestation_json),
        "review": deepcopy(row.review_json),
        "withdrawal": deepcopy(row.withdrawal_json),
        "created_by_user_id": int(row.created_by_user_id),
        "submitted_by_user_id": int(row.submitted_by_user_id) if row.submitted_by_user_id is not None else None,
        "reviewed_by_user_id": int(row.reviewed_by_user_id) if row.reviewed_by_user_id is not None else None,
        "withdrawn_by_user_id": int(row.withdrawn_by_user_id) if row.withdrawn_by_user_id is not None else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "submitted_at": row.submitted_at.isoformat() if row.submitted_at else None,
        "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
        "withdrawn_at": row.withdrawn_at.isoformat() if row.withdrawn_at else None,
        "review_notice": OWNERSHIP_REVIEW_NOTICE,
    }


def _validate_payload_graph(payload: dict[str, Any], *, require_complete: bool) -> None:
    entities = payload.get("entities") or []
    relationships = payload.get("relationships") or []
    evidence = payload.get("evidence_references") or []

    entity_refs = [str(item.get("entity_ref")) for item in entities]
    if len(entity_refs) != len(set(entity_refs)):
        raise PTLValidationError("Ownership entity references must be unique within the declaration.")
    entity_ref_set = set(entity_refs)
    subject_node = "PTL_SUBJECT"
    node_refs = entity_ref_set | {subject_node}

    relationship_refs = [str(item.get("relationship_ref")) for item in relationships]
    if len(relationship_refs) != len(set(relationship_refs)):
        raise PTLValidationError("Ownership relationship references must be unique within the declaration.")

    seen_edges: set[tuple[str, str, str, str]] = set()
    directed: dict[str, list[str]] = {node_ref: [] for node_ref in node_refs}
    undirected: dict[str, set[str]] = {node_ref: set() for node_ref in node_refs}
    for relationship in relationships:
        source_kind = relationship.get("source_kind")
        target_kind = relationship.get("target_kind")
        source = str(relationship.get("source_entity_ref")) if relationship.get("source_entity_ref") else subject_node
        target = str(relationship.get("target_entity_ref")) if relationship.get("target_entity_ref") else subject_node
        relationship_type = str(relationship.get("relationship_type"))

        if source_kind == "ENTITY" and source not in entity_ref_set:
            raise PTLValidationError("Every entity relationship source must reference an entity in this declaration.")
        if source_kind == "SUBJECT" and relationship.get("source_entity_ref") is not None:
            raise PTLValidationError("Institution-subject relationship sources must not include an entity reference.")
        if source_kind not in {"ENTITY", "SUBJECT"}:
            raise PTLValidationError("Ownership relationship source_kind must be ENTITY or SUBJECT.")
        if target_kind == "ENTITY" and target not in entity_ref_set:
            raise PTLValidationError("Every entity relationship target must reference an entity in this declaration.")
        if target_kind == "SUBJECT" and relationship.get("target_entity_ref") is not None:
            raise PTLValidationError("Institution-subject relationship targets must not include an entity reference.")
        if target_kind not in {"ENTITY", "SUBJECT"}:
            raise PTLValidationError("Ownership relationship target_kind must be ENTITY or SUBJECT.")
        if source == target:
            raise PTLValidationError("An ownership relationship cannot refer an entity or subject to itself.")

        edge_key = (source, target, relationship_type, str(relationship.get("effective_from") or ""))
        if edge_key in seen_edges:
            raise PTLValidationError("Duplicate ownership relationships are not permitted.")
        seen_edges.add(edge_key)
        directed[source].append(target)
        undirected[source].add(target)
        undirected[target].add(source)

        percentage = relationship.get("percentage")
        basis = relationship.get("percentage_basis") or "NOT_STATED"
        if percentage is not None and basis == "NOT_STATED":
            raise PTLValidationError("A percentage must state whether it represents share capital, voting rights or another basis.")

    # A subject-to-entity edge is required for subsidiaries controlled by the
    # institution; entity-to-subject edges represent owners/parents of it.
    # Reject directed cycles independently of connectivity.
    visit_state: dict[str, int] = {node_ref: 0 for node_ref in node_refs}

    def reject_cycles(node_ref: str) -> None:
        state = visit_state[node_ref]
        if state == 1:
            raise PTLValidationError("Ownership structure contains a circular entity relationship.")
        if state == 2:
            return
        visit_state[node_ref] = 1
        for child_ref in directed[node_ref]:
            reject_cycles(child_ref)
        visit_state[node_ref] = 2

    for node_ref in node_refs:
        reject_cycles(node_ref)

    if require_complete:
        if not entities or not relationships:
            raise PTLValidationError("Submit at least one ownership entity and a relationship path connected to this institution subject.")
        reachable = {subject_node}
        pending = [subject_node]
        while pending:
            node_ref = pending.pop()
            for adjacent in undirected[node_ref]:
                if adjacent not in reachable:
                    reachable.add(adjacent)
                    pending.append(adjacent)
        if not entity_ref_set.issubset(reachable):
            raise PTLValidationError("Every declared ownership entity must connect to the institution through the recorded relationship structure.")

    evidence_ids = [str(item.get("canonical_evidence_id")) for item in evidence]
    if len(evidence_ids) != len(set(evidence_ids)):
        raise PTLValidationError("Evidence Registry references must be unique within the declaration.")


def _validate_evidence_references(db: Session, *, workspace_id: int, payload: dict[str, Any]) -> None:
    references = payload.get("evidence_references") or []
    if not references:
        return
    identifiers = [str(item["canonical_evidence_id"]) for item in references]
    rows = db.query(EvidenceRegistryModel).filter(
        EvidenceRegistryModel.workspace_id == workspace_id,
        EvidenceRegistryModel.canonical_evidence_id.in_(identifiers),
    ).all()
    by_id = {str(row.canonical_evidence_id): row for row in rows}
    for reference in references:
        evidence_id = str(reference["canonical_evidence_id"])
        row = by_id.get(evidence_id)
        if row is None:
            raise PTLValidationError("An attached Evidence Registry reference was not found in this workspace.")
        if int(row.evidence_version) != int(reference["evidence_version"]):
            raise PTLConflict("An attached Evidence Registry version changed. Refresh the evidence reference and retry.")
        if str(row.evidence_hash).lower() != str(reference["evidence_hash"]).lower():
            raise PTLConflict("An attached Evidence Registry hash does not match the registered evidence version.")


def _payload_hash(subject_id: UUID, payload: dict[str, Any]) -> str:
    return canonical_snapshot_sha256({
        "schema_version": 1,
        "subject_id": str(subject_id),
        "structure_payload": payload,
    })


def _append_version(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID,
    actor_user_id: int,
    latest: PTLOwnershipStructureVersionV2 | None,
    lifecycle_state: str,
    structure_payload: dict[str, Any],
    attestation: dict[str, Any] | None = None,
    review: dict[str, Any] | None = None,
    withdrawal: dict[str, Any] | None = None,
    submitted_by_user_id: int | None = None,
    reviewed_by_user_id: int | None = None,
    withdrawn_by_user_id: int | None = None,
    submitted_at: datetime | None = None,
    reviewed_at: datetime | None = None,
    withdrawn_at: datetime | None = None,
) -> PTLOwnershipStructureVersionV2:
    row = PTLOwnershipStructureVersionV2(
        workspace_id=workspace_id,
        subject_id=subject_id,
        record_version=(int(latest.record_version) + 1) if latest else 1,
        lifecycle_state=lifecycle_state,
        structure_payload_json=deepcopy(structure_payload),
        payload_sha256=_payload_hash(subject_id, structure_payload),
        attestation_json=deepcopy(attestation),
        review_json=deepcopy(review),
        withdrawal_json=deepcopy(withdrawal),
        created_by_user_id=actor_user_id,
        submitted_by_user_id=submitted_by_user_id,
        reviewed_by_user_id=reviewed_by_user_id,
        withdrawn_by_user_id=withdrawn_by_user_id,
        submitted_at=submitted_at,
        reviewed_at=reviewed_at,
        withdrawn_at=withdrawn_at,
    )
    db.add(row)
    db.flush()
    db.refresh(row)
    return row


def get_ownership_structure(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
    history_limit: int = 25,
) -> dict[str, Any]:
    subject = _subject(db, workspace_id=workspace_id, subject_id=subject_id)
    effective_limit = max(1, min(int(history_limit), 50))
    fetched_rows = (
        db.query(PTLOwnershipStructureVersionV2)
        .filter(
            PTLOwnershipStructureVersionV2.workspace_id == workspace_id,
            PTLOwnershipStructureVersionV2.subject_id == subject.subject_id,
        )
        .order_by(PTLOwnershipStructureVersionV2.record_version.desc())
        .limit(effective_limit + 1)
        .all()
    )
    history_truncated = len(fetched_rows) > effective_limit
    rows = fetched_rows[:effective_limit]
    current = _serialize_row(rows[0]) if rows else None
    return {
        "workspace_id": workspace_id,
        "subject_id": str(subject.subject_id),
        "subject_type": subject.subject_type,
        "availability": "AVAILABLE" if current else "NOT_RECORDED",
        "current": current,
        "history": [_serialize_row(row) for row in rows],
        "history_truncated": history_truncated,
        "independent_verification": "NOT_ESTABLISHED",
        "notice": OWNERSHIP_REVIEW_NOTICE,
    }


def save_ownership_structure_draft(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
    actor_user_id: int,
    payload: PTLOwnershipStructureUpsert,
) -> dict[str, Any]:
    subject = _subject(db, workspace_id=workspace_id, subject_id=subject_id, for_update=True)
    if subject.profile_status == "ARCHIVED":
        raise PTLConflict("Ownership information cannot be changed on an archived institution subject.")
    latest = _latest_row(db, workspace_id=workspace_id, subject_id=subject.subject_id)
    current_version = int(latest.record_version) if latest else 0
    if int(payload.expected_version) != current_version:
        raise PTLConflict("Ownership declaration changed after it was loaded. Refresh and retry.")
    normalized = payload.model_dump(mode="json", exclude={"expected_version"})
    _validate_payload_graph(normalized, require_complete=False)
    _validate_evidence_references(db, workspace_id=workspace_id, payload=normalized)
    row = _append_version(
        db,
        workspace_id=workspace_id,
        subject_id=subject.subject_id,
        actor_user_id=actor_user_id,
        latest=latest,
        lifecycle_state="DRAFT",
        structure_payload=normalized,
    )
    _record_audit(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        event_type="ptl.ownership_structure.draft_saved",
        entity_type="ptl_ownership_structure_version",
        entity_id=str(row.record_id),
        old_state={"record_version": current_version, "lifecycle_state": latest.lifecycle_state if latest else "NOT_RECORDED"},
        new_state={"record_version": row.record_version, "lifecycle_state": row.lifecycle_state, "payload_sha256": row.payload_sha256},
    )
    try:
        _commit(db)
    except IntegrityError as exc:
        db.rollback()
        raise PTLConflict("The ownership declaration version conflicts with another workspace update.") from exc
    return get_ownership_structure(db, workspace_id=workspace_id, subject_id=subject.subject_id)


def submit_ownership_structure(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
    actor_user_id: int,
    payload: PTLOwnershipStructureSubmit,
) -> dict[str, Any]:
    subject = _subject(db, workspace_id=workspace_id, subject_id=subject_id, for_update=True)
    latest = _latest_row(db, workspace_id=workspace_id, subject_id=subject.subject_id)
    if latest is None:
        raise PTLNotFound("Save an Ownership & Structure draft before submitting it.")
    if int(payload.expected_version) != int(latest.record_version):
        raise PTLConflict("Ownership declaration changed after it was loaded. Refresh and retry.")
    if latest.lifecycle_state != "DRAFT":
        raise PTLConflict("Only the latest DRAFT ownership declaration can be submitted.")
    structure = deepcopy(latest.structure_payload_json or {})
    _validate_payload_graph(structure, require_complete=True)
    _validate_evidence_references(db, workspace_id=workspace_id, payload=structure)
    now = _now()
    attestation = {
        "attestation_confirmed": True,
        "declarant_capacity": payload.declarant_capacity.strip(),
        "declaration_statement": payload.declaration_statement.strip(),
        "submitted_by_user_id": actor_user_id,
        "submitted_at": now.isoformat(),
        "source_classification": "SUBJECT_DECLARED",
    }
    row = _append_version(
        db,
        workspace_id=workspace_id,
        subject_id=subject.subject_id,
        actor_user_id=actor_user_id,
        latest=latest,
        lifecycle_state="SUBMITTED",
        structure_payload=structure,
        attestation=attestation,
        submitted_by_user_id=actor_user_id,
        submitted_at=now,
    )
    _record_audit(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        event_type="ptl.ownership_structure.submitted",
        entity_type="ptl_ownership_structure_version",
        entity_id=str(row.record_id),
        old_state={"record_version": latest.record_version, "lifecycle_state": latest.lifecycle_state},
        new_state={"record_version": row.record_version, "lifecycle_state": row.lifecycle_state, "payload_sha256": row.payload_sha256},
    )
    _commit(db)
    return get_ownership_structure(db, workspace_id=workspace_id, subject_id=subject.subject_id)


def review_ownership_structure(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
    actor_user_id: int,
    payload: PTLOwnershipStructureReview,
) -> dict[str, Any]:
    subject = _subject(db, workspace_id=workspace_id, subject_id=subject_id, for_update=True)
    latest = _latest_row(db, workspace_id=workspace_id, subject_id=subject.subject_id)
    if latest is None:
        raise PTLNotFound("No ownership declaration is available for review.")
    if int(payload.expected_version) != int(latest.record_version):
        raise PTLConflict("Ownership declaration changed after it was loaded. Refresh and retry.")
    if latest.lifecycle_state != "SUBMITTED":
        raise PTLConflict("Only a submitted ownership declaration can receive workspace review.")
    if latest.submitted_by_user_id == actor_user_id:
        raise PTLValidationError("The submitting user cannot review their own ownership declaration.")
    now = _now()
    review = {
        "decision": payload.decision,
        "review_reason": payload.review_reason.strip(),
        "reviewed_by_user_id": actor_user_id,
        "reviewed_at": now.isoformat(),
        "review_scope": "WORKSPACE_INTERNAL",
        "independent_legal_verification": "NOT_ESTABLISHED",
        "notice": OWNERSHIP_REVIEW_NOTICE,
    }
    lifecycle_state = "WORKSPACE_REVIEWED" if payload.decision == "ACCEPTED" else "WORKSPACE_REVIEW_CONFLICTED"
    row = _append_version(
        db,
        workspace_id=workspace_id,
        subject_id=subject.subject_id,
        actor_user_id=actor_user_id,
        latest=latest,
        lifecycle_state=lifecycle_state,
        structure_payload=deepcopy(latest.structure_payload_json or {}),
        attestation=deepcopy(latest.attestation_json),
        review=review,
        submitted_by_user_id=latest.submitted_by_user_id,
        reviewed_by_user_id=actor_user_id,
        submitted_at=latest.submitted_at,
        reviewed_at=now,
    )
    _record_audit(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        event_type="ptl.ownership_structure.workspace_reviewed" if payload.decision == "ACCEPTED" else "ptl.ownership_structure.workspace_review_conflicted",
        entity_type="ptl_ownership_structure_version",
        entity_id=str(row.record_id),
        old_state={"record_version": latest.record_version, "lifecycle_state": latest.lifecycle_state},
        new_state={"record_version": row.record_version, "lifecycle_state": row.lifecycle_state, "review_decision": payload.decision},
    )
    _commit(db)
    return get_ownership_structure(db, workspace_id=workspace_id, subject_id=subject.subject_id)


def withdraw_ownership_structure(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
    actor_user_id: int,
    payload: PTLOwnershipStructureWithdraw,
) -> dict[str, Any]:
    subject = _subject(db, workspace_id=workspace_id, subject_id=subject_id, for_update=True)
    latest = _latest_row(db, workspace_id=workspace_id, subject_id=subject.subject_id)
    if latest is None:
        raise PTLNotFound("No ownership declaration is available to withdraw.")
    if int(payload.expected_version) != int(latest.record_version):
        raise PTLConflict("Ownership declaration changed after it was loaded. Refresh and retry.")
    if latest.lifecycle_state == "WITHDRAWN":
        raise PTLConflict("The latest ownership declaration version is already withdrawn.")
    now = _now()
    withdrawal = {
        "reason": payload.reason.strip(),
        "withdrawn_by_user_id": actor_user_id,
        "withdrawn_at": now.isoformat(),
    }
    row = _append_version(
        db,
        workspace_id=workspace_id,
        subject_id=subject.subject_id,
        actor_user_id=actor_user_id,
        latest=latest,
        lifecycle_state="WITHDRAWN",
        structure_payload=deepcopy(latest.structure_payload_json or {}),
        attestation=deepcopy(latest.attestation_json),
        review=deepcopy(latest.review_json),
        withdrawal=withdrawal,
        submitted_by_user_id=latest.submitted_by_user_id,
        reviewed_by_user_id=latest.reviewed_by_user_id,
        withdrawn_by_user_id=actor_user_id,
        submitted_at=latest.submitted_at,
        reviewed_at=latest.reviewed_at,
        withdrawn_at=now,
    )
    _record_audit(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        event_type="ptl.ownership_structure.withdrawn",
        entity_type="ptl_ownership_structure_version",
        entity_id=str(row.record_id),
        old_state={"record_version": latest.record_version, "lifecycle_state": latest.lifecycle_state},
        new_state={"record_version": row.record_version, "lifecycle_state": row.lifecycle_state},
    )
    _commit(db)
    return get_ownership_structure(db, workspace_id=workspace_id, subject_id=subject.subject_id)


def get_current_ownership_structure_for_snapshot(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
) -> dict[str, Any] | None:
    """Return a detached current record for a frozen internal PTL draft snapshot."""
    subject = _subject(db, workspace_id=workspace_id, subject_id=subject_id)
    latest = _latest_row(db, workspace_id=workspace_id, subject_id=subject.subject_id)
    return _serialize_row(latest) if latest else None
