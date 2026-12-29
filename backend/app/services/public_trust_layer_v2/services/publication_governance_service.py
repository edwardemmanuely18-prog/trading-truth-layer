from __future__ import annotations

from app.services.public_trust_layer_v2.commercial_entitlements import (
    ptl_features_required,
    require_ptl_feature_entitlement,
)

import hashlib
import json
import re
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any, Mapping
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.public_trust_layer_v2 import (
    PTLPublicationV2,
    PTLPublicationSnapshotV2,
    PTLSubjectV2,
)
from app.models.public_trust_layer_v2 import (
    PTLPublicationDisclosureSnapshotV2,
    PTLPublicationApprovalV2,
    PTLPublicationRevisionV2,
    PTLRecipientGrantV2,
    PTLRecipientGrantEventV2,
    PTLPublicationGovernanceEventV2,
    PTLRecipientAccessEventV2,
)
from app.models.ptl_recipient_registry_v2 import (
    PTLRecipientEntityV2,
    PTLWorkspaceRecipientRegistrationV2,
)
from app.services.public_trust_layer_v2.domain.snapshot import canonical_snapshot_sha256


class PTLGovernanceNotFound(LookupError):
    pass


class PTLGovernanceConflict(RuntimeError):
    pass


class PTLGovernanceValidationError(ValueError):
    pass


POLICY_VERSION = "PTL-DISCLOSURE-2026.1"
IDENTITY_FIELDS = frozenset({"display_name", "legal_name", "jurisdiction", "website_url", "description"})
# D08 current supported recipient classes. PUBLIC and generic external classes
# remain denied until the recipient identity/schema contract is reconciled.
AUDIENCE_PURPOSE_POLICY: dict[str, frozenset[str]] = {
    "ALLOCATOR": frozenset({"ALLOCATOR_DUE_DILIGENCE", "LEGAL_PROCESS"}),
    "REGULATOR": frozenset({"REGULATORY_REQUEST", "LEGAL_PROCESS"}),
    "INDEPENDENT_AUDITOR": frozenset({"INDEPENDENT_AUDIT", "LEGAL_PROCESS"}),
    "MANAGEMENT_REPRESENTATIVE": frozenset({"INTERNAL_OVERSIGHT", "MANAGEMENT_RESPONSE", "LEGAL_PROCESS"}),
    "INTERNAL_USER": frozenset({"INTERNAL_OVERSIGHT"}),
}
APPROVAL_STAGES = frozenset({"INSTITUTIONAL_ATTESTATION", "TTL_PUBLICATION_APPROVAL"})
APPROVAL_DECISIONS = frozenset({"APPROVED", "REJECTED"})
RECIPIENT_CLASSES = frozenset(AUDIENCE_PURPOSE_POLICY)
OPAQUE_REFERENCE_RE = re.compile(r"^[A-Z0-9][A-Z0-9._:-]{7,127}$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _json(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, Mapping):
        return {str(key): _json(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(item) for item in value]
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if hasattr(value, "isoformat"):
        return value.isoformat()
    raise TypeError(f"Unsupported PTL governance value: {type(value).__name__}")


def canonical_governance_json(value: Mapping[str, Any]) -> str:
    return json.dumps(_json(value), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def normalize_recipient_reference(value: str | None, *, audience_class: str) -> str:
    """Normalize an opaque recipient registry reference; never accept direct PII or URLs."""
    normalized = str(value or "").strip().upper()
    if not re.fullmatch(r"PTLR-[A-F0-9]{24}", normalized):
        raise PTLGovernanceValidationError(
            "Recipient reference must be an exact canonical PTLR registry reference; free-form external identifiers are denied."
        )
    return normalized


def validate_audience_purpose(audience_class: str, purpose_code: str) -> tuple[str, str]:
    audience = str(audience_class or "").strip().upper()
    purpose = str(purpose_code or "").strip().upper()
    allowed = AUDIENCE_PURPOSE_POLICY.get(audience)
    if allowed is None or purpose not in allowed:
        raise PTLGovernanceValidationError(
            f"Audience/purpose combination is not supported by policy {POLICY_VERSION}."
        )
    return audience, purpose


def build_disclosure_projection(
    *,
    draft_payload: Mapping[str, Any],
    audience_class: str,
    purpose_code: str,
    permitted_fields: list[str],
) -> dict[str, Any]:
    """Build an allowlisted identity-only disclosure; internal identifiers never cross the boundary."""
    audience, purpose = validate_audience_purpose(audience_class, purpose_code)
    identity = draft_payload.get("identity")
    scope = draft_payload.get("scope")
    subject = draft_payload.get("subject_projection")
    canonical_sources = draft_payload.get("canonical_sources")
    if not isinstance(identity, Mapping) or not isinstance(scope, Mapping) or not isinstance(subject, Mapping):
        raise PTLGovernanceValidationError("The source draft snapshot is incomplete.")
    subject_type = str(identity.get("subject_type") or "").upper()
    if subject_type == "ACCOUNT":
        raise PTLGovernanceValidationError(
            "External disclosure for account profiles is not supported by the current PTL publication contract."
        )
    identity_section = "strategy_identity" if subject_type == "STRATEGY" else "institutional_identity"
    included_sections = list(scope.get("included_sections") or [])
    section_order = list(scope.get("section_order") or [])
    if included_sections != [identity_section] or section_order != [identity_section]:
        raise PTLGovernanceValidationError(
            "Disclosure is blocked: the current source snapshot must contain only the materialized identity section. Unsupported profile sections cannot be externally projected."
        )
    if str(scope.get("subject_status") or "").upper() != "ACTIVE":
        raise PTLGovernanceValidationError("Only an ACTIVE profile subject is eligible for disclosure.")
    if not isinstance(canonical_sources, Mapping) or any(bool(value) for value in canonical_sources.values()):
        raise PTLGovernanceValidationError(
            "Disclosure is blocked because non-identity canonical source projections are not yet materialized by the current PTL source snapshot."
        )
    fields = [str(item).strip() for item in permitted_fields]
    if not fields or len(fields) != len(set(fields)):
        raise PTLGovernanceValidationError("Permitted fields must be a non-empty unique list.")
    unknown = sorted(set(fields) - IDENTITY_FIELDS)
    if unknown:
        raise PTLGovernanceValidationError("Unsupported disclosure field(s): " + ", ".join(unknown))
    if "display_name" not in fields:
        raise PTLGovernanceValidationError("The display_name field is mandatory in an identity disclosure.")
    projection: dict[str, Any] = {}
    for field in fields:
        value = subject.get(field)
        if value is not None and (not isinstance(value, str) or value.strip()):
            projection[field] = value.strip() if isinstance(value, str) else value
    if not projection.get("display_name"):
        raise PTLGovernanceValidationError("A non-empty display name is required for disclosure.")
    redacted_fields = sorted(IDENTITY_FIELDS - set(fields))
    # Deliberately exclude workspace_id, subject_id, subject_code, creator IDs,
    # relationship identifiers, raw evidence, IIS workpapers and artifact bytes.
    return {
        "schema_version": 1,
        "publication": {
            "publication_type": "SUBJECT_PROFILE",
            "publication_version": int(identity.get("publication_version") or 0),
        },
        "subject": {
            "subject_type": subject_type,
            **projection,
        },
        "disclosure": {
            "audience_class": audience,
            "purpose_code": purpose,
            "policy_version": POLICY_VERSION,
            "permitted_fields": sorted(fields),
            "redacted_fields": redacted_fields,
        },
        "provenance": {
            "basis": "Approved PTL profile snapshot",
        },
        "limitations": [
            "This disclosure contains only the approved identity projection.",
            "Claims, verification, evidence, trust intelligence, market context, relationships, investigations and internal artifacts are not included.",
        ],
    }


def _publication(db: Session, workspace_id: int, publication_id: UUID | str, *, lock: bool = False) -> PTLPublicationV2:
    try:
        parsed = UUID(str(publication_id))
    except (TypeError, ValueError) as exc:
        raise PTLGovernanceValidationError("Publication identifier is invalid.") from exc
    query = db.query(PTLPublicationV2).filter(
        PTLPublicationV2.workspace_id == workspace_id,
        PTLPublicationV2.publication_id == parsed,
    )
    if lock:
        query = query.with_for_update()
    row = query.first()
    if row is None:
        raise PTLGovernanceNotFound("PTL publication was not found.")
    return row


def _snapshot(db: Session, workspace_id: int, publication_id: UUID, snapshot_id: UUID | str) -> PTLPublicationDisclosureSnapshotV2:
    try:
        parsed = UUID(str(snapshot_id))
    except (TypeError, ValueError) as exc:
        raise PTLGovernanceValidationError("Disclosure snapshot identifier is invalid.") from exc
    row = db.query(PTLPublicationDisclosureSnapshotV2).filter(
        PTLPublicationDisclosureSnapshotV2.workspace_id == workspace_id,
        PTLPublicationDisclosureSnapshotV2.publication_id == publication_id,
        PTLPublicationDisclosureSnapshotV2.snapshot_id == parsed,
    ).first()
    if row is None:
        raise PTLGovernanceNotFound("Disclosure snapshot was not found for this publication.")
    actual = canonical_snapshot_sha256(row.disclosure_payload)
    if actual != row.disclosure_sha256:
        raise PTLGovernanceConflict("Disclosure snapshot integrity verification failed.")
    return row


def _append_event(
    db: Session,
    *,
    workspace_id: int,
    publication_id: UUID,
    actor_user_id: int,
    event_type: str,
    payload: Mapping[str, Any] | None = None,
    disclosure_snapshot_id: UUID | None = None,
    recipient_grant_id: UUID | None = None,
) -> PTLPublicationGovernanceEventV2:
    # Serialize event sequencing under the publication row lock.
    _publication(db, workspace_id, publication_id, lock=True)
    previous = db.query(PTLPublicationGovernanceEventV2).filter(
        PTLPublicationGovernanceEventV2.workspace_id == workspace_id,
        PTLPublicationGovernanceEventV2.publication_id == publication_id,
    ).order_by(PTLPublicationGovernanceEventV2.event_sequence.desc()).first()
    sequence = int(previous.event_sequence) + 1 if previous else 1
    previous_hash = previous.event_sha256 if previous else None
    event_id = UUID(str(secrets.token_hex(16)))
    created_at = _utcnow()
    event_payload = _json(dict(payload or {}))
    document = {
        "event_id": str(event_id),
        "workspace_id": workspace_id,
        "publication_id": str(publication_id),
        "event_sequence": sequence,
        "event_type": event_type,
        "actor_user_id": actor_user_id,
        "disclosure_snapshot_id": str(disclosure_snapshot_id) if disclosure_snapshot_id else None,
        "recipient_grant_id": str(recipient_grant_id) if recipient_grant_id else None,
        "event_payload": event_payload,
        "previous_event_sha256": previous_hash,
        "created_at": created_at,
    }
    digest = hashlib.sha256(canonical_governance_json(document).encode("utf-8")).hexdigest()
    row = PTLPublicationGovernanceEventV2(
        event_id=event_id,
        workspace_id=workspace_id,
        publication_id=publication_id,
        event_sequence=sequence,
        event_type=event_type,
        actor_user_id=actor_user_id,
        disclosure_snapshot_id=disclosure_snapshot_id,
        recipient_grant_id=recipient_grant_id,
        event_payload=event_payload,
        previous_event_sha256=previous_hash,
        event_sha256=digest,
        created_at=created_at,
    )
    db.add(row)
    db.flush()
    return row


def _verify_event_chain(rows: list[PTLPublicationGovernanceEventV2]) -> bool:
    previous_hash = None
    expected_sequence = 1
    for row in rows:
        if int(row.event_sequence) != expected_sequence or row.previous_event_sha256 != previous_hash:
            return False
        document = {
            "event_id": str(row.event_id),
            "workspace_id": int(row.workspace_id),
            "publication_id": str(row.publication_id),
            "event_sequence": int(row.event_sequence),
            "event_type": row.event_type,
            "actor_user_id": int(row.actor_user_id),
            "disclosure_snapshot_id": str(row.disclosure_snapshot_id) if row.disclosure_snapshot_id else None,
            "recipient_grant_id": str(row.recipient_grant_id) if row.recipient_grant_id else None,
            "event_payload": row.event_payload or {},
            "previous_event_sha256": row.previous_event_sha256,
            "created_at": row.created_at,
        }
        expected_hash = hashlib.sha256(canonical_governance_json(document).encode("utf-8")).hexdigest()
        if expected_hash != row.event_sha256:
            return False
        previous_hash = row.event_sha256
        expected_sequence += 1
    return True


def _run_transition(
    db: Session,
    *,
    workspace_id: int,
    publication_id: UUID,
    actor_user_id: int,
    transition: str,
    disclosure_snapshot_id: UUID | None = None,
    valid_from: datetime | None = None,
    valid_to: datetime | None = None,
    reason: str | None = None,
) -> dict[str, Any]:
    try:
        value = db.execute(
            text("""
                SELECT public.ttl_ptl_apply_publication_transition_v2(
    CAST(:workspace_id AS integer),
    CAST(:publication_id AS uuid),
    CAST(:actor_user_id AS integer),
    CAST(:transition AS text),
    CAST(:disclosure_snapshot_id AS uuid),
    CAST(:valid_from AS timestamptz),
    CAST(:valid_to AS timestamptz),
    CAST(:reason AS text)
)
            """),
            {
                "workspace_id": workspace_id,
                "publication_id": str(publication_id),
                "actor_user_id": actor_user_id,
                "transition": transition,
                "disclosure_snapshot_id": str(disclosure_snapshot_id) if disclosure_snapshot_id else None,
                "valid_from": valid_from,
                "valid_to": valid_to,
                "reason": reason,
            },
        ).scalar_one()
        if isinstance(value, str):
            value = json.loads(value)
        return dict(value or {})
    except SQLAlchemyError as exc:
        db.rollback()
        message = str(getattr(getattr(exc, "orig", None), "args", ["Publication transition was rejected."])[0])
        safe_message = message.split("CONTEXT:", 1)[0][:500]
        raise PTLGovernanceConflict(safe_message or "Publication transition was rejected.") from exc


@ptl_features_required('feature.public_trust.page.publication_sharing_disclosure_governance.access')
def evaluate_eligibility(
    db: Session,
    *,
    workspace_id: int,
    publication_id: UUID | str,
) -> dict[str, Any]:
    publication = _publication(db, workspace_id, publication_id)
    subject = db.query(PTLSubjectV2).filter(
        PTLSubjectV2.workspace_id == workspace_id,
        PTLSubjectV2.subject_id == publication.subject_id,
    ).first()
    if subject is None:
        raise PTLGovernanceNotFound("Publication subject was not found.")
    source = db.query(PTLPublicationSnapshotV2).filter(
        PTLPublicationSnapshotV2.workspace_id == workspace_id,
        PTLPublicationSnapshotV2.publication_id == publication.publication_id,
        PTLPublicationSnapshotV2.publication_version == publication.publication_version,
        PTLPublicationSnapshotV2.snapshot_kind == "DRAFT_PREVIEW",
    ).first()
    reasons: list[str] = []
    if subject.subject_type == "ACCOUNT":
        reasons.append("Account profile external disclosure is not supported by the current PTL publication contract.")
    if publication.lifecycle_state != "DRAFT":
        reasons.append("Publication must be in DRAFT state before disclosure preparation.")
    if subject.profile_status != "ACTIVE":
        reasons.append("Profile subject must be ACTIVE.")
    if source is None:
        reasons.append("A current DRAFT_PREVIEW snapshot is required.")
    else:
        if canonical_snapshot_sha256(source.snapshot_payload) != source.snapshot_sha256:
            reasons.append("Source draft snapshot SHA-256 verification failed.")
        if int(publication.source_profile_version or 0) != int(subject.version):
            reasons.append("The publication source profile version is stale; regenerate the draft preview.")
        scope = source.snapshot_payload.get("scope") if isinstance(source.snapshot_payload, Mapping) else None
        expected_section = "strategy_identity" if subject.subject_type == "STRATEGY" else "institutional_identity"
        if not isinstance(scope, Mapping) or list(scope.get("included_sections") or []) != [expected_section]:
            reasons.append("Only the current materialized identity section is eligible for this release.")
        sources = source.snapshot_payload.get("canonical_sources") if isinstance(source.snapshot_payload, Mapping) else None
        if not isinstance(sources, Mapping) or any(bool(item) for item in sources.values()):
            reasons.append("Non-identity canonical source projections are not materialized by the current snapshot contract.")
    return {
        "publication_id": str(publication.publication_id),
        "lifecycle_state": publication.lifecycle_state,
        "eligible": not reasons,
        "source_snapshot_id": str(source.snapshot_id) if source else None,
        "source_snapshot_sha256": source.snapshot_sha256 if source else None,
        "source_profile_version": int(subject.version),
        "reasons": reasons,
        "supported_sections": ["strategy_identity" if subject.subject_type == "STRATEGY" else "institutional_identity"],
        "supported_fields": sorted(IDENTITY_FIELDS),
        "policy_version": POLICY_VERSION,
    }


def _serialize_disclosure(row: PTLPublicationDisclosureSnapshotV2) -> dict[str, Any]:
    return {
        "snapshot_id": str(row.snapshot_id),
        "publication_version": int(row.publication_version),
        "source_snapshot_id": str(row.source_snapshot_id),
        "source_snapshot_sha256": row.source_snapshot_sha256,
        "audience_class": row.audience_class,
        "purpose_code": row.purpose_code,
        "policy_version": row.policy_version,
        "permitted_fields": list(row.permitted_fields or []),
        "disclosure_sha256": row.disclosure_sha256,
        "disclosure_payload": row.disclosure_payload,
        "created_by_user_id": int(row.created_by_user_id),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@ptl_features_required('feature.public_trust.disclosure.manage')
def create_disclosure_snapshot(
    db: Session,
    *,
    workspace_id: int,
    publication_id: UUID | str,
    source_snapshot_id: UUID | str,
    audience_class: str,
    purpose_code: str,
    permitted_fields: list[str],
    actor_user_id: int,
) -> dict[str, Any]:
    publication = _publication(db, workspace_id, publication_id, lock=True)
    if publication.lifecycle_state != "DRAFT":
        raise PTLGovernanceConflict("Disclosure snapshots can only be prepared from an internal DRAFT publication.")
    eligibility = evaluate_eligibility(db, workspace_id=workspace_id, publication_id=publication.publication_id)
    if not eligibility["eligible"]:
        raise PTLGovernanceValidationError("Publication is not eligible: " + " ".join(eligibility["reasons"]))
    try:
        parsed_source_id = UUID(str(source_snapshot_id))
    except (TypeError, ValueError) as exc:
        raise PTLGovernanceValidationError("Source snapshot identifier is invalid.") from exc
    source = db.query(PTLPublicationSnapshotV2).filter(
        PTLPublicationSnapshotV2.workspace_id == workspace_id,
        PTLPublicationSnapshotV2.publication_id == publication.publication_id,
        PTLPublicationSnapshotV2.publication_version == publication.publication_version,
        PTLPublicationSnapshotV2.snapshot_id == parsed_source_id,
        PTLPublicationSnapshotV2.snapshot_kind == "DRAFT_PREVIEW",
    ).first()
    if source is None:
        raise PTLGovernanceConflict("The selected source snapshot is not the current draft preview for this publication.")
    audience, purpose = validate_audience_purpose(audience_class, purpose_code)
    projection = build_disclosure_projection(
        draft_payload=source.snapshot_payload,
        audience_class=audience,
        purpose_code=purpose,
        permitted_fields=permitted_fields,
    )
    digest = canonical_snapshot_sha256(projection)
    existing = db.query(PTLPublicationDisclosureSnapshotV2).filter(
        PTLPublicationDisclosureSnapshotV2.workspace_id == workspace_id,
        PTLPublicationDisclosureSnapshotV2.publication_id == publication.publication_id,
        PTLPublicationDisclosureSnapshotV2.publication_version == publication.publication_version,
        PTLPublicationDisclosureSnapshotV2.audience_class == audience,
        PTLPublicationDisclosureSnapshotV2.purpose_code == purpose,
    ).first()
    if existing is not None:
        if existing.disclosure_sha256 == digest:
            return _serialize_disclosure(existing)
        raise PTLGovernanceConflict("An immutable disclosure snapshot already exists for this publication version, audience and purpose. Create a revision to change scope.")
    row = PTLPublicationDisclosureSnapshotV2(
        workspace_id=workspace_id,
        publication_id=publication.publication_id,
        publication_version=int(publication.publication_version),
        source_snapshot_id=source.snapshot_id,
        source_snapshot_sha256=source.snapshot_sha256,
        audience_class=audience,
        purpose_code=purpose,
        policy_version=POLICY_VERSION,
        permitted_fields=projection["disclosure"]["permitted_fields"],
        redacted_fields=projection["disclosure"]["redacted_fields"],
        disclosure_payload=projection,
        disclosure_sha256=digest,
        created_by_user_id=actor_user_id,
    )
    try:
        db.add(row)
        db.flush()
        _append_event(
            db,
            workspace_id=workspace_id,
            publication_id=publication.publication_id,
            actor_user_id=actor_user_id,
            event_type="DISCLOSURE_SNAPSHOT_CREATED",
            payload={"publication_version": int(publication.publication_version), "audience_class": audience, "purpose_code": purpose, "disclosure_sha256": digest, "policy_version": POLICY_VERSION},
            disclosure_snapshot_id=row.snapshot_id,
        )
        db.commit()
        db.refresh(row)
    except IntegrityError as exc:
        db.rollback()
        raise PTLGovernanceConflict("The disclosure snapshot conflicts with an existing immutable version.") from exc
    except Exception:
        db.rollback()
        raise
    return _serialize_disclosure(row)


def _transition_and_event(
    db: Session,
    *,
    workspace_id: int,
    publication_id: UUID | str,
    actor_user_id: int,
    transition: str,
    event_type: str,
    reason: str | None = None,
    disclosure_snapshot_id: UUID | str | None = None,
    valid_from: datetime | None = None,
    valid_to: datetime | None = None,
) -> dict[str, Any]:
    publication = _publication(db, workspace_id, publication_id, lock=True)
    parsed_snapshot_id = UUID(str(disclosure_snapshot_id)) if disclosure_snapshot_id else None
    transition_result = _run_transition(
        db,
        workspace_id=workspace_id,
        publication_id=publication.publication_id,
        actor_user_id=actor_user_id,
        transition=transition,
        disclosure_snapshot_id=parsed_snapshot_id,
        valid_from=valid_from,
        valid_to=valid_to,
        reason=reason,
    )
    _append_event(
        db,
        workspace_id=workspace_id,
        publication_id=publication.publication_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        payload={"transition": transition, "reason": reason, **({"valid_from": valid_from, "valid_to": valid_to} if transition == "PUBLISH" else {})},
        disclosure_snapshot_id=parsed_snapshot_id,
    )
    superseded_id = transition_result.get("superseded_publication_id")
    if superseded_id:
        _append_event(
            db,
            workspace_id=workspace_id,
            publication_id=UUID(str(superseded_id)),
            actor_user_id=actor_user_id,
            event_type="PUBLICATION_SUPERSEDED",
            payload={"superseded_by_publication_id": str(publication.publication_id)},
        )
    db.commit()
    return transition_result


@ptl_features_required('feature.public_trust.disclosure.manage')
def submit_for_review(db: Session, *, workspace_id: int, publication_id: UUID | str, snapshot_id: UUID | str, actor_user_id: int) -> dict[str, Any]:
    _snapshot(db, workspace_id, UUID(str(publication_id)), snapshot_id)
    return _transition_and_event(db, workspace_id=workspace_id, publication_id=publication_id, actor_user_id=actor_user_id, transition="SUBMIT_FOR_REVIEW", event_type="SUBMITTED_FOR_DISCLOSURE_REVIEW", disclosure_snapshot_id=snapshot_id)


@ptl_features_required('feature.public_trust.disclosure.manage')
def request_approval(db: Session, *, workspace_id: int, publication_id: UUID | str, snapshot_id: UUID | str, actor_user_id: int) -> dict[str, Any]:
    _snapshot(db, workspace_id, UUID(str(publication_id)), snapshot_id)
    return _transition_and_event(db, workspace_id=workspace_id, publication_id=publication_id, actor_user_id=actor_user_id, transition="REQUEST_APPROVAL", event_type="APPROVAL_REQUESTED", disclosure_snapshot_id=snapshot_id)


@ptl_features_required('feature.public_trust.disclosure.manage')
def record_approval(
    db: Session,
    *,
    workspace_id: int,
    publication_id: UUID | str,
    disclosure_snapshot_id: UUID | str,
    approval_stage: str,
    decision: str,
    decision_reason: str | None,
    actor_user_id: int,
) -> dict[str, Any]:
    publication = _publication(db, workspace_id, publication_id, lock=True)
    if publication.lifecycle_state != "APPROVAL":
        raise PTLGovernanceConflict("Approval decisions require the publication to be in APPROVAL state.")
    stage = str(approval_stage or "").strip().upper()
    result = str(decision or "").strip().upper()
    if stage not in APPROVAL_STAGES or result not in APPROVAL_DECISIONS:
        raise PTLGovernanceValidationError("Approval stage or decision is not supported.")
    if actor_user_id == int(publication.created_by_user_id):
        raise PTLGovernanceValidationError("The publication creator cannot approve their own publication.")
    snapshot = _snapshot(db, workspace_id, publication.publication_id, disclosure_snapshot_id)
    if int(snapshot.publication_version) != int(publication.publication_version):
        raise PTLGovernanceConflict("Approval must bind to the current publication version.")
    prior = db.query(PTLPublicationApprovalV2).filter(
        PTLPublicationApprovalV2.workspace_id == workspace_id,
        PTLPublicationApprovalV2.publication_id == publication.publication_id,
        PTLPublicationApprovalV2.publication_version == publication.publication_version,
        PTLPublicationApprovalV2.disclosure_snapshot_id == snapshot.snapshot_id,
        PTLPublicationApprovalV2.disclosure_sha256 == snapshot.disclosure_sha256,
    ).all()
    if any(int(item.actor_user_id) == actor_user_id for item in prior):
        raise PTLGovernanceValidationError("One person cannot satisfy both independent approval stages.")
    if any(item.decision == "REJECTED" for item in prior):
        raise PTLGovernanceConflict("This publication version has a recorded rejection. Create a revision to seek new approval.")
    if any(item.approval_stage == stage for item in prior):
        raise PTLGovernanceConflict("An immutable decision already exists for this approval stage and publication version.")
    if result == "REJECTED" and not str(decision_reason or "").strip():
        raise PTLGovernanceValidationError("A reason is required when rejecting a publication.")
    row = PTLPublicationApprovalV2(
        workspace_id=workspace_id,
        publication_id=publication.publication_id,
        publication_version=int(publication.publication_version),
        disclosure_snapshot_id=snapshot.snapshot_id,
        disclosure_sha256=snapshot.disclosure_sha256,
        approval_stage=stage,
        decision=result,
        decision_reason=(str(decision_reason).strip()[:2000] if decision_reason else None),
        actor_user_id=actor_user_id,
    )
    try:
        db.add(row)
        db.flush()
        _append_event(
            db,
            workspace_id=workspace_id,
            publication_id=publication.publication_id,
            actor_user_id=actor_user_id,
            event_type="APPROVAL_DECIDED",
            payload={"approval_stage": stage, "decision": result, "publication_version": int(publication.publication_version), "disclosure_sha256": snapshot.disclosure_sha256, "reason": row.decision_reason},
            disclosure_snapshot_id=snapshot.snapshot_id,
        )
        db.commit()
        db.refresh(row)
    except IntegrityError as exc:
        db.rollback()
        raise PTLGovernanceConflict("An approval decision already exists for this stage and version.") from exc
    return {
        "approval_id": str(row.approval_id),
        "publication_id": str(row.publication_id),
        "publication_version": int(row.publication_version),
        "disclosure_snapshot_id": str(row.disclosure_snapshot_id),
        "approval_stage": row.approval_stage,
        "decision": row.decision,
        "decision_reason": row.decision_reason,
        "actor_user_id": int(row.actor_user_id),
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


@ptl_features_required('feature.public_trust.disclosure.manage', 'feature.public_trust.profile.publish')
def publish_publication(db: Session, *, workspace_id: int, publication_id: UUID | str, snapshot_id: UUID | str, valid_from: datetime, valid_to: datetime | None, reason: str | None, actor_user_id: int) -> dict[str, Any]:
    snapshot = _snapshot(db, workspace_id, UUID(str(publication_id)), snapshot_id)
    if valid_from.tzinfo is None:
        valid_from = valid_from.replace(tzinfo=timezone.utc)
    if valid_to is not None and valid_to.tzinfo is None:
        valid_to = valid_to.replace(tzinfo=timezone.utc)
    if valid_to is not None and valid_to < valid_from:
        raise PTLGovernanceValidationError("Publication expiry cannot precede its start time.")
    if valid_to is not None and valid_to <= _utcnow():
        raise PTLGovernanceValidationError("Publication expiry must be in the future at the time of publication.")
    if not reason or not str(reason).strip():
        raise PTLGovernanceValidationError("A publication decision reason is required.")
    return _transition_and_event(
        db, workspace_id=workspace_id, publication_id=publication_id, actor_user_id=actor_user_id,
        transition="PUBLISH", event_type="PUBLICATION_PUBLISHED", reason=reason,
        disclosure_snapshot_id=snapshot.snapshot_id, valid_from=valid_from, valid_to=valid_to,
    )


def suspend_publication(db: Session, *, workspace_id: int, publication_id: UUID | str, reason: str, actor_user_id: int) -> dict[str, Any]:
    if not str(reason or "").strip():
        raise PTLGovernanceValidationError("A suspension reason is required.")
    return _transition_and_event(db, workspace_id=workspace_id, publication_id=publication_id, actor_user_id=actor_user_id, transition="SUSPEND", event_type="PUBLICATION_SUSPENDED", reason=reason)


def withdraw_publication(db: Session, *, workspace_id: int, publication_id: UUID | str, reason: str, actor_user_id: int) -> dict[str, Any]:
    if not str(reason or "").strip():
        raise PTLGovernanceValidationError("A withdrawal reason is required.")
    return _transition_and_event(db, workspace_id=workspace_id, publication_id=publication_id, actor_user_id=actor_user_id, transition="WITHDRAW", event_type="PUBLICATION_WITHDRAWN", reason=reason)


def begin_revalidation(db: Session, *, workspace_id: int, publication_id: UUID | str, reason: str, actor_user_id: int) -> dict[str, Any]:
    if not str(reason or "").strip():
        raise PTLGovernanceValidationError("A revalidation reason is required.")
    return _transition_and_event(db, workspace_id=workspace_id, publication_id=publication_id, actor_user_id=actor_user_id, transition="BEGIN_REVALIDATION", event_type="REVALIDATION_STARTED", reason=reason)


def complete_revalidation(db: Session, *, workspace_id: int, publication_id: UUID | str, outcome: str, reason: str, actor_user_id: int) -> dict[str, Any]:
    normalized = str(outcome or "").strip().upper()
    if normalized not in {"PASS", "FAIL"}:
        raise PTLGovernanceValidationError("Revalidation outcome must be PASS or FAIL.")
    if not str(reason or "").strip():
        raise PTLGovernanceValidationError("A revalidation outcome reason is required.")
    if normalized == "PASS":
        # Revalidation PASS restores external publication capability. It is a
        # new paid distribution decision and must not bypass D07 expiry.
        require_ptl_feature_entitlement(
            db, workspace_id=workspace_id,
            entitlement_key="feature.public_trust.disclosure.manage",
        )
        require_ptl_feature_entitlement(
            db, workspace_id=workspace_id,
            entitlement_key="feature.public_trust.profile.publish",
        )
    transition = "REVALIDATION_PASS" if normalized == "PASS" else "REVALIDATION_FAIL"
    event = "REVALIDATION_PASSED" if normalized == "PASS" else "REVALIDATION_FAILED_SUSPENDED"
    return _transition_and_event(db, workspace_id=workspace_id, publication_id=publication_id, actor_user_id=actor_user_id, transition=transition, event_type=event, reason=reason)


def expire_publication(db: Session, *, workspace_id: int, publication_id: UUID | str, actor_user_id: int) -> dict[str, Any]:
    return _transition_and_event(db, workspace_id=workspace_id, publication_id=publication_id, actor_user_id=actor_user_id, transition="EXPIRE", event_type="PUBLICATION_EXPIRED", reason="Publication validity window elapsed.")


@ptl_features_required('feature.public_trust.disclosure.manage', 'feature.public_trust.profile.publish')
def create_publication_revision(db: Session, *, workspace_id: int, publication_id: UUID | str, reason: str, actor_user_id: int) -> dict[str, Any]:
    previous = _publication(db, workspace_id, publication_id, lock=True)
    if previous.lifecycle_state not in {"APPROVAL", "PUBLISHED", "SUSPENDED", "UNDER_REVALIDATION", "EXPIRED", "WITHDRAWN"}:
        raise PTLGovernanceConflict("A revision can only be created from an existing non-draft publication.")
    if previous.lifecycle_state == "APPROVAL":
        rejected = db.query(PTLPublicationApprovalV2.approval_id).filter(
            PTLPublicationApprovalV2.workspace_id == workspace_id,
            PTLPublicationApprovalV2.publication_id == previous.publication_id,
            PTLPublicationApprovalV2.decision == "REJECTED",
        ).first()
        if rejected is None:
            raise PTLGovernanceConflict("A revision from APPROVAL requires an immutable rejected approval decision.")
    if not str(reason or "").strip():
        raise PTLGovernanceValidationError("A revision reason is required.")
    existing_draft = db.query(PTLPublicationV2).filter(
        PTLPublicationV2.workspace_id == workspace_id,
        PTLPublicationV2.subject_id == previous.subject_id,
        PTLPublicationV2.lifecycle_state == "DRAFT",
    ).first()
    if existing_draft is not None:
        raise PTLGovernanceConflict("A DRAFT publication already exists for this profile subject.")
    new_publication = PTLPublicationV2(
        workspace_id=workspace_id,
        subject_id=previous.subject_id,
        created_by_user_id=actor_user_id,
        updated_by_user_id=actor_user_id,
    )
    try:
        db.add(new_publication)
        db.flush()
        link = PTLPublicationRevisionV2(
            workspace_id=workspace_id,
            new_publication_id=new_publication.publication_id,
            previous_publication_id=previous.publication_id,
            revision_reason=str(reason).strip()[:2000],
            created_by_user_id=actor_user_id,
        )
        db.add(link)
        db.flush()
        _append_event(db, workspace_id=workspace_id, publication_id=new_publication.publication_id, actor_user_id=actor_user_id, event_type="REVISION_DRAFT_CREATED", payload={"previous_publication_id": str(previous.publication_id), "reason": str(reason).strip()[:2000]})
        _append_event(db, workspace_id=workspace_id, publication_id=previous.publication_id, actor_user_id=actor_user_id, event_type="REVISION_DRAFT_LINKED", payload={"new_publication_id": str(new_publication.publication_id)})
        db.commit()
        db.refresh(new_publication)
    except IntegrityError as exc:
        db.rollback()
        raise PTLGovernanceConflict("A revision conflicts with an existing publication draft or revision link.") from exc
    return {"publication_id": str(new_publication.publication_id), "previous_publication_id": str(previous.publication_id), "lifecycle_state": new_publication.lifecycle_state, "created_at": new_publication.created_at.isoformat() if new_publication.created_at else None}


@ptl_features_required('feature.public_trust.disclosure.manage')
def issue_recipient_grant(
    db: Session,
    *,
    workspace_id: int,
    publication_id: UUID | str,
    disclosure_snapshot_id: UUID | str,
    recipient_reference: str | None,
    expires_at: datetime,
    actor_user_id: int,
    recipient_user_id: int | None = None,
    recipient_identity_attested: bool = False,
    recipient_attestation_reason: str | None = None,
) -> dict[str, Any]:
    publication = _publication(db, workspace_id, publication_id, lock=True)
    if publication.lifecycle_state != "PUBLISHED":
        raise PTLGovernanceConflict("Recipient grants can only be issued for a currently PUBLISHED publication.")
    subject = db.query(PTLSubjectV2).filter(
        PTLSubjectV2.workspace_id == workspace_id,
        PTLSubjectV2.subject_id == publication.subject_id,
    ).first()
    if subject is None or subject.profile_status != "ACTIVE" or publication.source_profile_version is None or int(subject.version) != int(publication.source_profile_version):
        raise PTLGovernanceConflict("Recipient grants are blocked because the published source profile is no longer current and ACTIVE.")
    now = _utcnow()
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= now:
        raise PTLGovernanceValidationError("Recipient grant expiry must be in the future.")
    if publication.valid_to is not None and expires_at > publication.valid_to:
        raise PTLGovernanceValidationError("Recipient grant expiry cannot exceed publication validity.")
    if publication.valid_from is not None and publication.valid_from > now:
        raise PTLGovernanceConflict("Recipient grants cannot be issued before the publication becomes valid.")
    snapshot = _snapshot(db, workspace_id, publication.publication_id, disclosure_snapshot_id)
    if snapshot.publication_version != publication.publication_version:
        raise PTLGovernanceConflict("Recipient grants must bind to the current publication version.")
    if snapshot.audience_class != publication.audience_class or snapshot.purpose_code != publication.purpose_code:
        raise PTLGovernanceConflict("Recipient grant audience/purpose does not match the active publication.")

    registration = None
    if snapshot.audience_class == "INTERNAL_USER":
        if recipient_reference is not None or recipient_user_id is None:
            raise PTLGovernanceValidationError("INTERNAL_USER grants must resolve through an explicit active workspace membership.")
        membership = db.execute(
            text("""
                SELECT 1
                FROM public.workspace_memberships
                WHERE workspace_id = :workspace_id
                  AND user_id = :recipient_user_id
                  AND membership_status = 'active'
                LIMIT 1
            """),
            {"workspace_id": workspace_id, "recipient_user_id": int(recipient_user_id)},
        ).first()
        if membership is None:
            raise PTLGovernanceConflict("INTERNAL_USER recipient must have an active membership in this workspace.")
        normalized_reference = f"TTL-INTERNAL-USER:{workspace_id}:{int(recipient_user_id)}"
        recipient_binding = {"kind": "INTERNAL_USER", "user_id": int(recipient_user_id), "registration_id": None, "registration_version": None}
    else:
        if recipient_user_id is not None:
            raise PTLGovernanceValidationError("External institutional grants must use a workspace recipient registration.")
        if recipient_identity_attested is not True:
            raise PTLGovernanceValidationError("External recipient grants require an explicit approver identity attestation.")
        if len(str(recipient_attestation_reason or "").strip()) < 6:
            raise PTLGovernanceValidationError("An external recipient attestation rationale of at least six characters is required.")
        normalized_reference = normalize_recipient_reference(recipient_reference, audience_class=snapshot.audience_class)
        candidate_registration = (
            db.query(PTLWorkspaceRecipientRegistrationV2)
            .join(
                PTLRecipientEntityV2,
                PTLRecipientEntityV2.recipient_entity_id == PTLWorkspaceRecipientRegistrationV2.recipient_entity_id,
            )
            .filter(
                PTLWorkspaceRecipientRegistrationV2.workspace_id == workspace_id,
                PTLWorkspaceRecipientRegistrationV2.audience_class == snapshot.audience_class,
                PTLWorkspaceRecipientRegistrationV2.lifecycle_state.in_(("PENDING_VERIFICATION", "VERIFIED")),
                PTLWorkspaceRecipientRegistrationV2.suspended_at.is_(None),
                PTLWorkspaceRecipientRegistrationV2.revoked_at.is_(None),
                PTLRecipientEntityV2.recipient_reference == normalized_reference,
            )
            # The query joins recipient registrations to canonical recipient entities.
            # Lock only the mutable registration row: the runtime DB role intentionally
            # has no UPDATE/row-lock privilege on the read-only entity table.
            .with_for_update(of=PTLWorkspaceRecipientRegistrationV2)
            .first()
        )
        if candidate_registration is None:
            raise PTLGovernanceConflict("Recipient grant issuance requires an active workspace registration for the exact recipient and audience.")
        if candidate_registration.lifecycle_state != "VERIFIED":
            raise PTLGovernanceConflict(
                "Recipient registration is pending independent identity verification. Verify this registration against an immutable Evidence Registry record with DOCUMENTED or REGISTRY_CONFIRMED assurance before issuing a grant."
            )
        if candidate_registration.identity_assurance_level not in {"DOCUMENTED", "REGISTRY_CONFIRMED"}:
            raise PTLGovernanceConflict(
                "Approver attestation for a grant cannot replace independent recipient identity verification. Verify the registration against canonical Evidence Registry evidence first."
            )
        if (
            candidate_registration.verified_by_user_id is None
            or int(candidate_registration.verified_by_user_id) == int(candidate_registration.created_by_user_id)
            or candidate_registration.verified_at is None
            or candidate_registration.evidence_source_type not in {"EVIDENCE_REGISTRY", "DOCUMENTARY_EVIDENCE"}
            or not candidate_registration.evidence_reference
            or not candidate_registration.evidence_version
            or not candidate_registration.evidence_sha256
        ):
            raise PTLGovernanceConflict(
                "Recipient registration is missing its independent verifier or immutable Evidence Registry evidence. Complete recipient verification before issuing a grant."
            )
        # Import locally to avoid a module-level cycle: the registry service uses
        # the canonical governance serializer and conflict types from this module.
        from app.services.public_trust_layer_v2.services.recipient_registry_service import (
            attest_recipient_registration_for_grant,
        )
        attestation = attest_recipient_registration_for_grant(
            db,
            workspace_id=workspace_id,
            registration_id=candidate_registration.registration_id,
            actor_user_id=actor_user_id,
            publication_id=publication.publication_id,
            publication_version=int(publication.publication_version),
            disclosure_snapshot_id=snapshot.snapshot_id,
            disclosure_sha256=snapshot.disclosure_sha256,
            purpose_code=snapshot.purpose_code,
            expires_at=expires_at,
            reason=str(recipient_attestation_reason or ""),
        )
        attestation_sha256 = attestation["attestation_sha256"]
        registration = (
            db.query(PTLWorkspaceRecipientRegistrationV2)
            .filter(
                PTLWorkspaceRecipientRegistrationV2.workspace_id == workspace_id,
                PTLWorkspaceRecipientRegistrationV2.registration_id == candidate_registration.registration_id,
                PTLWorkspaceRecipientRegistrationV2.lifecycle_state == "VERIFIED",
                PTLWorkspaceRecipientRegistrationV2.verified_by_user_id.isnot(None),
                PTLWorkspaceRecipientRegistrationV2.verified_by_user_id != PTLWorkspaceRecipientRegistrationV2.created_by_user_id,
                PTLWorkspaceRecipientRegistrationV2.verified_at.isnot(None),
                PTLWorkspaceRecipientRegistrationV2.suspended_at.is_(None),
                PTLWorkspaceRecipientRegistrationV2.revoked_at.is_(None),
            )
            .with_for_update()
            .first()
        )
        if registration is None:
            raise PTLGovernanceConflict("Recipient registration did not reach a verified state during approver attestation.")
        recipient_binding = {
            "kind": "EXTERNAL_INSTITUTION",
            "registration_id": str(registration.registration_id),
            "registration_version": int(registration.version_number),
            "attestation_sha256": attestation_sha256,
            "attestation_event_id": attestation["attestation_event_id"],
        }

    reference_hash = hashlib.sha256(normalized_reference.encode("utf-8")).hexdigest()
    request_fingerprint = hashlib.sha256(canonical_governance_json({
        "workspace_id": workspace_id,
        "publication_id": publication.publication_id,
        "publication_version": int(publication.publication_version),
        "disclosure_snapshot_id": snapshot.snapshot_id,
        "disclosure_sha256": snapshot.disclosure_sha256,
        "audience_class": snapshot.audience_class,
        "purpose_code": snapshot.purpose_code,
        "recipient_reference_sha256": reference_hash,
        "recipient_binding": recipient_binding,
        "recipient_attestation_sha256": recipient_binding.get("attestation_sha256"),
        "expires_at": expires_at,
    }).encode("utf-8")).hexdigest()

    # Resolve the current registration/membership before idempotent replay. A
    # stale grant request must not be replayed after suspension or revocation.
    prior_issue = db.query(PTLPublicationGovernanceEventV2).filter(
        PTLPublicationGovernanceEventV2.workspace_id == workspace_id,
        PTLPublicationGovernanceEventV2.publication_id == publication.publication_id,
        PTLPublicationGovernanceEventV2.event_type == "RECIPIENT_GRANT_ISSUED",
        PTLPublicationGovernanceEventV2.event_payload["request_fingerprint"].as_string() == request_fingerprint,
    ).first()
    if prior_issue is not None and prior_issue.recipient_grant_id is not None:
        prior_grant = db.query(PTLRecipientGrantV2).filter(
            PTLRecipientGrantV2.workspace_id == workspace_id,
            PTLRecipientGrantV2.grant_id == prior_issue.recipient_grant_id,
        ).first()
        if prior_grant is None:
            raise PTLGovernanceConflict("Idempotent grant issue event exists without its exact grant row.")
        prior_revoke = db.query(PTLRecipientGrantEventV2).filter(
            PTLRecipientGrantEventV2.workspace_id == workspace_id,
            PTLRecipientGrantEventV2.grant_id == prior_grant.grant_id,
            PTLRecipientGrantEventV2.event_type == "REVOKED",
        ).first()
        result = {
            "grant_id": str(prior_grant.grant_id),
            "publication_id": str(prior_grant.publication_id),
            "publication_version": int(prior_grant.publication_version),
            "audience_class": prior_grant.audience_class,
            "purpose_code": prior_grant.purpose_code,
            "recipient_registration_id": str(prior_grant.recipient_registration_id) if prior_grant.recipient_registration_id else None,
            "recipient_reference_fingerprint": prior_grant.recipient_reference_sha256[:12],
            "expires_at": prior_grant.expires_at.isoformat() if prior_grant.expires_at else None,
            "recipient_token": None,
            "revoked": prior_revoke is not None,
            "idempotent_replay": True,
            "token_delivery_notice": "This exact issuance request was already committed. The original bearer token is never retrievable on replay; revoke and issue a new, differently scoped grant if the token was not retained.",
        }
        db.rollback()
        return result

    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    grant_id = uuid4()
    try:
        writer = db.execute(
            text("""
                SELECT grant_id, created_at, created
                FROM public.ttl_ptl_issue_recipient_grant_v2(
                    :grant_id, :workspace_id, :publication_id, :publication_version,
                    :disclosure_snapshot_id, :disclosure_sha256, :audience_class,
                    :purpose_code, :recipient_reference_sha256, :recipient_registration_id,
                    :registration_version, :attestation_sha256, :attestation_event_id,
                    :token_sha256, :actor_user_id,
                    :request_fingerprint, :expires_at
                )
            """),
            {
                "grant_id": grant_id,
                "workspace_id": workspace_id,
                "publication_id": publication.publication_id,
                "publication_version": int(publication.publication_version),
                "disclosure_snapshot_id": snapshot.snapshot_id,
                "disclosure_sha256": snapshot.disclosure_sha256,
                "audience_class": snapshot.audience_class,
                "purpose_code": snapshot.purpose_code,
                "recipient_reference_sha256": reference_hash,
                "recipient_registration_id": registration.registration_id if registration is not None else None,
                "registration_version": recipient_binding.get("registration_version"),
                "attestation_sha256": recipient_binding.get("attestation_sha256"),
                "attestation_event_id": UUID(str(recipient_binding["attestation_event_id"])) if recipient_binding.get("attestation_event_id") else None,
                "token_sha256": token_hash,
                "actor_user_id": actor_user_id,
                "request_fingerprint": request_fingerprint,
                "expires_at": expires_at,
            },
        ).mappings().one()

        if not bool(writer["created"]):
            # A concurrent request committed the same canonical issuance while
            # this request waited on the database writer's advisory lock. Never
            # return a newly generated token for an existing grant.
            replay_issue = db.query(PTLPublicationGovernanceEventV2).filter(
                PTLPublicationGovernanceEventV2.workspace_id == workspace_id,
                PTLPublicationGovernanceEventV2.publication_id == publication.publication_id,
                PTLPublicationGovernanceEventV2.event_type == "RECIPIENT_GRANT_ISSUED",
                PTLPublicationGovernanceEventV2.event_payload["request_fingerprint"].as_string() == request_fingerprint,
            ).first()
            prior_grant = db.query(PTLRecipientGrantV2).filter(
                PTLRecipientGrantV2.workspace_id == workspace_id,
                PTLRecipientGrantV2.grant_id == writer["grant_id"],
            ).first()
            if replay_issue is None or prior_grant is None:
                raise PTLGovernanceConflict("The idempotent recipient-grant writer returned an incomplete prior issuance.")
            prior_revoke = db.query(PTLRecipientGrantEventV2).filter(
                PTLRecipientGrantEventV2.workspace_id == workspace_id,
                PTLRecipientGrantEventV2.grant_id == prior_grant.grant_id,
                PTLRecipientGrantEventV2.event_type == "REVOKED",
            ).first()
            result = {
                "grant_id": str(prior_grant.grant_id),
                "publication_id": str(prior_grant.publication_id),
                "publication_version": int(prior_grant.publication_version),
                "audience_class": prior_grant.audience_class,
                "purpose_code": prior_grant.purpose_code,
                "recipient_registration_id": str(prior_grant.recipient_registration_id) if prior_grant.recipient_registration_id else None,
                "recipient_reference_fingerprint": prior_grant.recipient_reference_sha256[:12],
                "expires_at": prior_grant.expires_at.isoformat() if prior_grant.expires_at else None,
                "recipient_token": None,
                "revoked": prior_revoke is not None,
                "idempotent_replay": True,
                "token_delivery_notice": "This exact issuance request was already committed. The original bearer token is never retrievable on replay; revoke and issue a new, differently scoped grant if the token was not retained.",
            }
            db.rollback()
            return result

        grant = db.query(PTLRecipientGrantV2).filter(
            PTLRecipientGrantV2.workspace_id == workspace_id,
            PTLRecipientGrantV2.grant_id == writer["grant_id"],
        ).first()
        if grant is None:
            raise PTLGovernanceConflict("The controlled recipient-grant writer did not return a persisted grant.")

        # The grant insert and the immutable issuance event share this SQLAlchemy
        # transaction. A failure to append the event rolls back the grant too.
        _append_event(
            db,
            workspace_id=workspace_id,
            publication_id=publication.publication_id,
            actor_user_id=actor_user_id,
            event_type="RECIPIENT_GRANT_ISSUED",
            payload={
                "grant_id": str(grant.grant_id),
                "audience_class": grant.audience_class,
                "purpose_code": grant.purpose_code,
                "expires_at": grant.expires_at,
                "recipient_reference_sha256": reference_hash,
                "recipient_registration_id": str(registration.registration_id) if registration is not None else None,
                "recipient_binding_kind": recipient_binding["kind"],
                "registration_version": recipient_binding.get("registration_version"),
                "recipient_attestation_sha256": recipient_binding.get("attestation_sha256"),
                "recipient_attestation_event_id": recipient_binding.get("attestation_event_id"),
                "request_fingerprint": request_fingerprint,
            },
            disclosure_snapshot_id=snapshot.snapshot_id,
            recipient_grant_id=grant.grant_id,
        )
        db.commit()
        db.refresh(grant)
    except SQLAlchemyError as exc:
        db.rollback()
        sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None) or getattr(getattr(exc, "orig", None), "pgcode", None)
        if sqlstate in {"42501", "22023", "23502", "23503", "23505", "55000", "P0002"}:
            raise PTLGovernanceConflict("Recipient grant creation was rejected by the controlled database authorization or integrity checks.") from exc
        raise
    except Exception:
        # Ensure Python-side event/hash/serialization failures roll back the
        # security-definer grant insert in the same transaction.
        db.rollback()
        raise

    result = {
        "grant_id": str(grant.grant_id),
        "publication_id": str(grant.publication_id),
        "publication_version": int(grant.publication_version),
        "audience_class": grant.audience_class,
        "purpose_code": grant.purpose_code,
        "recipient_registration_id": str(grant.recipient_registration_id) if grant.recipient_registration_id else None,
        "recipient_reference_fingerprint": reference_hash[:12],
        "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
        "recipient_token": token,
        "token_delivery_notice": "This bearer token is shown once. Copy it now; it is never stored in plaintext or returned again.",
    }
    if snapshot.audience_class == "INTERNAL_USER":
        result["recipient_reference_delivery"] = normalized_reference
        result["recipient_reference_delivery_notice"] = "Provide this membership-scoped value in the X-PTL-Recipient-Reference header with the bearer token."
    return result


def revoke_recipient_grant(db: Session, *, workspace_id: int, grant_id: UUID | str, reason: str, actor_user_id: int) -> dict[str, Any]:
    try:
        parsed = UUID(str(grant_id))
    except (TypeError, ValueError) as exc:
        raise PTLGovernanceValidationError("Recipient grant identifier is invalid.") from exc
    reason_value = str(reason or "").strip()[:2000]
    if not reason_value:
        raise PTLGovernanceValidationError("A revocation reason is required.")
    grant = db.query(PTLRecipientGrantV2).filter(
        PTLRecipientGrantV2.workspace_id == workspace_id,
        PTLRecipientGrantV2.grant_id == parsed,
    ).with_for_update().first()
    if grant is None:
        raise PTLGovernanceNotFound("Recipient grant was not found.")
    existing = db.query(PTLRecipientGrantEventV2).filter(
        PTLRecipientGrantEventV2.workspace_id == workspace_id,
        PTLRecipientGrantEventV2.grant_id == parsed,
        PTLRecipientGrantEventV2.event_type == "REVOKED",
    ).first()
    if existing is not None:
        if existing.reason == reason_value:
            result = {"grant_id": str(parsed), "revoked": True, "revoked_at": existing.created_at.isoformat() if existing.created_at else None, "idempotent_replay": True}
            db.rollback()
            return result
        raise PTLGovernanceConflict("Recipient grant is already revoked; a conflicting revocation replay is rejected.")

    try:
        writer = db.execute(
            text("""
                SELECT event_id, created_at, created
                FROM public.ttl_ptl_revoke_recipient_grant_v2(
                    :workspace_id, :grant_id, :actor_user_id, :reason
                )
            """),
            {
                "workspace_id": workspace_id,
                "grant_id": parsed,
                "actor_user_id": actor_user_id,
                "reason": reason_value,
            },
        ).mappings().one()
        if not bool(writer["created"]):
            replay_event = db.query(PTLRecipientGrantEventV2).filter(
                PTLRecipientGrantEventV2.workspace_id == workspace_id,
                PTLRecipientGrantEventV2.event_id == writer["event_id"],
            ).first()
            if replay_event is None or replay_event.reason != reason_value:
                raise PTLGovernanceConflict("The controlled revocation writer returned an inconsistent replay result.")
            result = {"grant_id": str(parsed), "revoked": True, "revoked_at": replay_event.created_at.isoformat() if replay_event.created_at else None, "idempotent_replay": True}
            db.rollback()
            return result
        row = db.query(PTLRecipientGrantEventV2).filter(
            PTLRecipientGrantEventV2.workspace_id == workspace_id,
            PTLRecipientGrantEventV2.event_id == writer["event_id"],
        ).first()
        if row is None:
            raise PTLGovernanceConflict("The controlled revocation writer did not return a persisted revocation event.")
        _append_event(
            db,
            workspace_id=workspace_id,
            publication_id=grant.publication_id,
            actor_user_id=actor_user_id,
            event_type="RECIPIENT_GRANT_REVOKED",
            payload={"grant_id": str(parsed), "reason": reason_value},
            disclosure_snapshot_id=grant.disclosure_snapshot_id,
            recipient_grant_id=parsed,
        )
        db.commit()
        db.refresh(row)
    except SQLAlchemyError as exc:
        db.rollback()
        sqlstate = getattr(getattr(exc, "orig", None), "sqlstate", None) or getattr(getattr(exc, "orig", None), "pgcode", None)
        if sqlstate in {"42501", "22023", "23502", "23503", "23505", "55000", "P0002"}:
            raise PTLGovernanceConflict("Recipient grant revocation was rejected by the controlled database authorization or integrity checks.") from exc
        raise
    except Exception:
        # A failure after the SECURITY DEFINER revocation write must also roll
        # back that event and the paired governance hash-chain event.
        db.rollback()
        raise
    return {"grant_id": str(parsed), "revoked": True, "revoked_at": row.created_at.isoformat() if row.created_at else None}


def _serialize_publication(db: Session, row: PTLPublicationV2, *, now: datetime) -> dict[str, Any]:
    snapshot = db.query(PTLPublicationDisclosureSnapshotV2).filter(
        PTLPublicationDisclosureSnapshotV2.workspace_id == row.workspace_id,
        PTLPublicationDisclosureSnapshotV2.publication_id == row.publication_id,
        PTLPublicationDisclosureSnapshotV2.publication_version == row.publication_version,
    ).order_by(PTLPublicationDisclosureSnapshotV2.created_at.desc()).first()
    source_snapshot = db.query(PTLPublicationSnapshotV2).filter(
        PTLPublicationSnapshotV2.workspace_id == row.workspace_id,
        PTLPublicationSnapshotV2.publication_id == row.publication_id,
        PTLPublicationSnapshotV2.publication_version == row.publication_version,
        PTLPublicationSnapshotV2.snapshot_kind == "DRAFT_PREVIEW",
    ).order_by(PTLPublicationSnapshotV2.created_at.desc()).first()
    # TTL_PTL_PUBLICATION_GRANT_PROJECTION_COMPAT_V1
    # Select only the stable legacy grant key. Hydrating the V1.2 ORM entity
    # selects optional recipient_registration_id, which is not yet on production.
    grant_rows = db.query(PTLRecipientGrantV2.grant_id).filter(
        PTLRecipientGrantV2.workspace_id == row.workspace_id,
        PTLRecipientGrantV2.publication_id == row.publication_id,
        PTLRecipientGrantV2.publication_version == row.publication_version,
        PTLRecipientGrantV2.expires_at > now,
    ).all()
    active_grants = []
    for grant_row in grant_rows:
        grant_id = grant_row[0]
        revoked = db.query(PTLRecipientGrantEventV2.event_id).filter(
            PTLRecipientGrantEventV2.workspace_id == row.workspace_id,
            PTLRecipientGrantEventV2.grant_id == grant_id,
            PTLRecipientGrantEventV2.event_type == "REVOKED",
        ).first()
        if revoked is None:
            active_grants.append(grant_id)
    subject = db.query(PTLSubjectV2).filter(
        PTLSubjectV2.workspace_id == row.workspace_id,
        PTLSubjectV2.subject_id == row.subject_id,
    ).first()
    source_current = subject is not None and subject.profile_status == "ACTIVE" and row.source_profile_version is not None and int(subject.version) == int(row.source_profile_version)
    effective_active = (
        row.lifecycle_state == "PUBLISHED"
        and source_current
        and (row.valid_from is None or row.valid_from <= now)
        and (row.valid_to is None or row.valid_to > now)
    )
    return {
        "publication_id": str(row.publication_id),
        "workspace_id": int(row.workspace_id),
        "subject_id": str(row.subject_id),
        "lifecycle_state": row.lifecycle_state,
        "publication_version": int(row.publication_version),
        "source_profile_version": int(row.source_profile_version) if row.source_profile_version is not None else None,
        "audience_class": row.audience_class,
        "purpose_code": row.purpose_code,
        "valid_from": row.valid_from.isoformat() if row.valid_from else None,
        "valid_to": row.valid_to.isoformat() if row.valid_to else None,
        "published_at": row.published_at.isoformat() if row.published_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "latest_disclosure_snapshot": ({"snapshot_id": str(snapshot.snapshot_id), "disclosure_sha256": snapshot.disclosure_sha256, "audience_class": snapshot.audience_class, "purpose_code": snapshot.purpose_code, "policy_version": snapshot.policy_version} if snapshot else None),
        "latest_source_snapshot": ({"snapshot_id": str(source_snapshot.snapshot_id), "snapshot_sha256": source_snapshot.snapshot_sha256, "publication_version": int(source_snapshot.publication_version), "snapshot_kind": source_snapshot.snapshot_kind, "created_at": source_snapshot.created_at.isoformat() if source_snapshot.created_at else None} if source_snapshot else None),
        "active_recipient_grant_count": len(active_grants),
        "external_access_enabled": bool(effective_active and active_grants),
        "source_profile_current": bool(source_current),
        "effective_access_state": (
            "SOURCE_DRIFT" if row.lifecycle_state == "PUBLISHED" and not source_current
            else "EXPIRED" if row.lifecycle_state == "PUBLISHED" and row.valid_to is not None and row.valid_to <= now
            else row.lifecycle_state
        ),
    }


@ptl_features_required('feature.public_trust.page.publication_sharing_disclosure_governance.access')
def list_governance_publications(db: Session, *, workspace_id: int) -> dict[str, Any]:
    rows = db.query(PTLPublicationV2).filter(
        PTLPublicationV2.workspace_id == workspace_id,
    ).order_by(PTLPublicationV2.updated_at.desc(), PTLPublicationV2.publication_id).limit(100).all()
    now = _utcnow()
    return {"items": [_serialize_publication(db, row, now=now) for row in rows], "count": len(rows), "policy_version": POLICY_VERSION}


@ptl_features_required('feature.public_trust.page.publication_sharing_disclosure_governance.access')
def get_publication_governance(db: Session, *, workspace_id: int, publication_id: UUID | str) -> dict[str, Any]:
    row = _publication(db, workspace_id, publication_id)
    approvals = db.query(PTLPublicationApprovalV2).filter(
        PTLPublicationApprovalV2.workspace_id == workspace_id,
        PTLPublicationApprovalV2.publication_id == row.publication_id,
    ).order_by(PTLPublicationApprovalV2.created_at, PTLPublicationApprovalV2.approval_stage).all()
    snapshots = db.query(PTLPublicationDisclosureSnapshotV2).filter(
        PTLPublicationDisclosureSnapshotV2.workspace_id == workspace_id,
        PTLPublicationDisclosureSnapshotV2.publication_id == row.publication_id,
    ).order_by(PTLPublicationDisclosureSnapshotV2.created_at.desc()).all()
    grants = db.query(
        PTLRecipientGrantV2.grant_id,
        PTLRecipientGrantV2.publication_version,
        PTLRecipientGrantV2.audience_class,
        PTLRecipientGrantV2.purpose_code,
        PTLRecipientGrantV2.recipient_reference_sha256,
        PTLRecipientGrantV2.recipient_registration_id,
        PTLRecipientGrantV2.issued_by_user_id,
        PTLRecipientGrantV2.created_at,
        PTLRecipientGrantV2.expires_at,
    ).filter(
        PTLRecipientGrantV2.workspace_id == workspace_id,
        PTLRecipientGrantV2.publication_id == row.publication_id,
    ).order_by(PTLRecipientGrantV2.created_at.desc()).all()
    grant_payloads = []
    for grant in grants:
        revoked = db.query(PTLRecipientGrantEventV2).filter(
            PTLRecipientGrantEventV2.workspace_id == workspace_id,
            PTLRecipientGrantEventV2.grant_id == grant.grant_id,
            PTLRecipientGrantEventV2.event_type == "REVOKED",
        ).first()
        grant_payloads.append({
            "grant_id": str(grant.grant_id),
            "publication_version": int(grant.publication_version),
            "audience_class": grant.audience_class,
            "purpose_code": grant.purpose_code,
            "recipient_registration_id": str(grant.recipient_registration_id) if grant.recipient_registration_id else None,
            "recipient_reference_fingerprint": grant.recipient_reference_sha256[:12],
            "issued_by_user_id": int(grant.issued_by_user_id),
            "created_at": grant.created_at.isoformat() if grant.created_at else None,
            "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
            "revoked": revoked is not None,
            "revoked_at": revoked.created_at.isoformat() if revoked and revoked.created_at else None,
            "token_is_retrievable": False,
        })
    access_events = db.query(
        PTLRecipientAccessEventV2.event_id,
        PTLRecipientAccessEventV2.grant_id,
        PTLRecipientAccessEventV2.disclosure_snapshot_id,
        PTLRecipientAccessEventV2.publication_version,
        PTLRecipientAccessEventV2.audience_class,
        PTLRecipientAccessEventV2.purpose_code,
        PTLRecipientAccessEventV2.recipient_reference_sha256,
        PTLRecipientAccessEventV2.recipient_registration_id,
        PTLRecipientAccessEventV2.accessed_at,
    ).filter(
        PTLRecipientAccessEventV2.workspace_id == workspace_id,
        PTLRecipientAccessEventV2.publication_id == row.publication_id,
    ).order_by(
        PTLRecipientAccessEventV2.accessed_at.desc(),
        PTLRecipientAccessEventV2.event_id,
    ).limit(100).all()
    access_event_payloads = [{
        "event_id": str(item.event_id),
        "grant_id": str(item.grant_id),
        "disclosure_snapshot_id": str(item.disclosure_snapshot_id),
        "publication_version": int(item.publication_version),
        "audience_class": item.audience_class,
        "purpose_code": item.purpose_code,
        "recipient_reference_fingerprint": item.recipient_reference_sha256[:12],
        "recipient_registration_id": str(item.recipient_registration_id) if item.recipient_registration_id else None,
        "accessed_at": item.accessed_at.isoformat() if item.accessed_at else None,
    } for item in access_events]
    events = db.query(PTLPublicationGovernanceEventV2).filter(
        PTLPublicationGovernanceEventV2.workspace_id == workspace_id,
        PTLPublicationGovernanceEventV2.publication_id == row.publication_id,
    ).order_by(PTLPublicationGovernanceEventV2.event_sequence).all()
    chain_valid = _verify_event_chain(events)
    if not chain_valid:
        raise PTLGovernanceConflict("Publication governance event-chain integrity verification failed.")
    return {
        "publication": _serialize_publication(db, row, now=_utcnow()),
        "eligibility": evaluate_eligibility(db, workspace_id=workspace_id, publication_id=row.publication_id) if row.lifecycle_state == "DRAFT" else None,
        "disclosure_snapshots": [_serialize_disclosure(item) for item in snapshots],
        "approvals": [{"approval_id": str(item.approval_id), "publication_version": int(item.publication_version), "disclosure_snapshot_id": str(item.disclosure_snapshot_id), "disclosure_sha256": item.disclosure_sha256, "approval_stage": item.approval_stage, "decision": item.decision, "decision_reason": item.decision_reason, "actor_user_id": int(item.actor_user_id), "created_at": item.created_at.isoformat() if item.created_at else None} for item in approvals],
        "recipient_grants": grant_payloads,
        "recipient_access_events": access_event_payloads,
        "events": [{"event_id": str(item.event_id), "event_sequence": int(item.event_sequence), "event_type": item.event_type, "actor_user_id": int(item.actor_user_id), "event_payload": item.event_payload, "disclosure_snapshot_id": str(item.disclosure_snapshot_id) if item.disclosure_snapshot_id else None, "recipient_grant_id": str(item.recipient_grant_id) if item.recipient_grant_id else None, "previous_event_sha256": item.previous_event_sha256, "event_sha256": item.event_sha256, "created_at": item.created_at.isoformat() if item.created_at else None} for item in events],
        "event_chain_integrity": "VERIFIED",
        "policy_version": POLICY_VERSION,
    }


def resolve_recipient_content(
    db: Session,
    recipient_token: str,
    recipient_reference: str | None = None,
) -> dict[str, Any] | None:
    token = str(recipient_token or "").strip()
    if len(token) < 32 or len(token) > 256:
        return None
    digest = hashlib.sha256(token.encode("utf-8")).hexdigest()
    if not SHA256_RE.fullmatch(digest):
        return None
    reference_hash = None
    if recipient_reference:
        internal_match = re.fullmatch(r"TTL-INTERNAL-USER:([1-9][0-9]*):([1-9][0-9]*)", str(recipient_reference).strip())
        if internal_match:
            normalized_reference = f"TTL-INTERNAL-USER:{int(internal_match.group(1))}:{int(internal_match.group(2))}"
        else:
            try:
                normalized_reference = normalize_recipient_reference(recipient_reference, audience_class="ALLOCATOR")
            except PTLGovernanceValidationError:
                return None
        reference_hash = hashlib.sha256(normalized_reference.encode("utf-8")).hexdigest()
    try:
        value = db.execute(
            text("SELECT public.ttl_ptl_resolve_recipient_access_v2(:token_sha256, :recipient_reference_sha256)"),
            {"token_sha256": digest, "recipient_reference_sha256": reference_hash},
        ).scalar_one_or_none()
        if value is None:
            db.rollback()
            return None
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except json.JSONDecodeError:
                db.rollback()
                return None
        if not isinstance(value, Mapping):
            db.rollback()
            return None
        # The SECURITY DEFINER resolver inserts the immutable successful-access
        # event in this same transaction. Commit only when a valid disclosure
        # projection was decoded, so access and audit evidence are atomic.
        payload = dict(value)
        db.commit()
        return payload
    except Exception:
        db.rollback()
        raise
