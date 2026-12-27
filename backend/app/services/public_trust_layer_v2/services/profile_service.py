from __future__ import annotations

from fastapi import HTTPException

from app.services.public_trust_layer_v2.commercial_entitlements import (
    PTL_ACCOUNT_SUBJECT_MANAGE_KEY,
    PTL_PROFILE_PAGE_KEY,
    entitlements_v2_enabled,
    ptl_features_required,
    ptl_operation_entitlement_pending,
    require_ptl_feature_entitlement,
)

import hashlib
import json
from datetime import date, datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import and_, or_, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.rls_context import verified_workspace_rls_scope
from app.models.audit_event import AuditEvent
from app.models.institutional_evidence_connectivity import IECInstitutionalProfileModel
from app.services.institutional_source_topology.service import (
    institutional_account_topology_service,
)

from app.models.public_trust_layer_v2 import (
    PTLProfileConfigurationV2,
    PTLPublicationSnapshotV2,
    PTLPublicationV2,
    PTLSubjectRelationshipV2,
    PTLSubjectV2,
)
from app.services.public_trust_layer_v2.domain.snapshot import (
    build_draft_snapshot,
    canonical_snapshot_sha256,
)
from app.services.public_trust_layer_v2.domain.subject_rules import (
    PROFILE_SECTIONS,
    normalize_subject_code,
    validate_profile_sections,
    validate_subject_relationship,
    validate_website_url,
)


class PTLNotFound(LookupError):
    pass


class PTLConflict(RuntimeError):
    pass


class PTLValidationError(ValueError):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _uuid(value: UUID | str) -> UUID:
    try:
        return value if isinstance(value, UUID) else UUID(str(value))
    except (TypeError, ValueError, AttributeError) as exc:
        raise PTLValidationError("A valid PTL resource identifier is required.") from exc


def _record_audit(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    event_type: str,
    entity_type: str,
    entity_id: str,
    old_state: dict[str, Any] | None = None,
    new_state: dict[str, Any] | None = None,
) -> None:
    """Append the workspace audit event in the same transaction as the PTL write."""
    db.add(AuditEvent(
        event_type=event_type,
        entity_type=entity_type,
        entity_id=str(entity_id),
        actor_id=str(actor_user_id),
        workspace_id=str(workspace_id),
        provenance_scope="WORKSPACE",
        old_state=json.dumps(old_state, ensure_ascii=False, sort_keys=True) if old_state is not None else None,
        new_state=json.dumps(new_state, ensure_ascii=False, sort_keys=True) if new_state is not None else None,
        metadata_json=json.dumps({"domain": "public_trust_layer", "audit_schema_version": 1}, sort_keys=True),
    ))


def _commit(db: Session) -> None:
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise


def _account_identity_projections(
    db: Session,
    *,
    workspace_id: int,
    page: int = 1,
    page_size: int = 50,
    workspace_account_id: str | None = None,
) -> dict[str, Any]:
    """Resolve a bounded safe account projection through the topology service."""
    with verified_workspace_rls_scope(db, workspace_id=workspace_id):
        result = institutional_account_topology_service.list_workspace_account_profile_projections(
            int(workspace_id),
            page=page,
            page_size=page_size,
            workspace_account_id=workspace_account_id,
        )
    if int(result.get("workspace_id") or 0) != int(workspace_id):
        raise PTLConflict("Institutional Source Topology returned a different workspace.")
    items = result.get("items")
    if not isinstance(items, list):
        raise PTLConflict("Institutional Source Topology returned an invalid account projection.")
    safe_items = [
        item for item in items
        if isinstance(item, dict)
        and int(item.get("workspace_id") or 0) == int(workspace_id)
        and str(item.get("workspace_account_id") or "").strip()
    ]
    return {
        "workspace_id": int(workspace_id),
        "items": safe_items,
        "page": int(result.get("page") or page),
        "page_size": int(result.get("page_size") or page_size),
        "total": int(result.get("total") or 0),
        "has_more": bool(result.get("has_more")),
        "source_of_truth": "INSTITUTIONAL_SOURCE_TOPOLOGY",
        "broker_account_reconciliation": "NOT_RECONCILED",
    }


def _get_account_identity_projection(
    db: Session,
    *,
    workspace_id: int,
    workspace_account_id: str | None,
) -> dict[str, Any]:
    if not workspace_account_id:
        raise PTLConflict("The account profile is missing its canonical workspace-account reference.")
    result = _account_identity_projections(
        db,
        workspace_id=workspace_id,
        page=1,
        page_size=1,
        workspace_account_id=str(workspace_account_id),
    )
    if not result["items"]:
        raise PTLNotFound("The canonical workspace account is unavailable in this workspace.")
    projection = result["items"][0]
    if str(projection.get("workspace_account_id")) != str(workspace_account_id):
        raise PTLConflict("Institutional Source Topology returned a different account identity.")
    return dict(projection)


@ptl_features_required('feature.public_trust.page.fund_institution_strategy_profile.access')
def list_account_subject_candidates(
    db: Session,
    *,
    workspace_id: int,
    page: int = 1,
    page_size: int = 50,
) -> dict[str, Any]:
    if page < 1 or page_size < 1 or page_size > 100:
        raise PTLValidationError("Page must be positive and page size must be between 1 and 100.")
    projection_result = _account_identity_projections(
        db,
        workspace_id=workspace_id,
        page=page,
        page_size=page_size,
    )
    rows = projection_result["items"]
    total = projection_result["total"]
    account_ids = [str(row["workspace_account_id"]) for row in rows]
    linked = set()
    if account_ids:
        linked = {
            str(value[0])
            for value in db.query(PTLSubjectV2.workspace_account_id).filter(
                PTLSubjectV2.workspace_id == workspace_id,
                PTLSubjectV2.subject_type == "ACCOUNT",
                PTLSubjectV2.workspace_account_id.in_(account_ids),
            ).all()
        }
    items = []
    for projection in rows:
        account_id = str(projection["workspace_account_id"])
        already_linked = account_id in linked
        identity_verified = str(projection.get("identity_state") or "").upper() == "VERIFIED"
        has_active_source = int(projection.get("active_authoritative_binding_count") or 0) > 0
        items.append({
            **projection,
            "already_linked": already_linked,
            "available_for_profile": identity_verified and has_active_source and not already_linked,
            "eligibility_state": (
                "ALREADY_LINKED" if already_linked else
                "AVAILABLE" if identity_verified and has_active_source else
                "IDENTITY_NOT_VERIFIED" if not identity_verified else
                "AUTHORITATIVE_SOURCE_BINDING_REQUIRED"
            ),
        })
    return {
        "workspace_id": int(workspace_id),
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "has_more": projection_result["has_more"],
        "source_of_truth": "INSTITUTIONAL_SOURCE_TOPOLOGY",
        "broker_account_reconciliation": "NOT_RECONCILED",
    }


@ptl_features_required(
    "feature.public_trust.page.fund_institution_strategy_profile.access",
    PTL_ACCOUNT_SUBJECT_MANAGE_KEY,
)
def create_account_subject(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    workspace_account_id: str,
) -> dict[str, Any]:
    normalized_account_id = str(workspace_account_id or "").strip()
    if not normalized_account_id or len(normalized_account_id) > 255:
        raise PTLValidationError("A valid canonical workspace-account identifier is required.")
    identity = _get_account_identity_projection(
        db, workspace_id=workspace_id, workspace_account_id=normalized_account_id
    )
    if identity["identity_state"] != "VERIFIED":
        raise PTLConflict("Only a VERIFIED canonical workspace account can receive an internal PTL account profile.")
    if identity["active_authoritative_binding_count"] < 1:
        raise PTLConflict("An active provider-connection or provider-source-context binding is required; Evidence Registry backfill alone is not sufficient.")
    existing = db.query(PTLSubjectV2.subject_id).filter(
        PTLSubjectV2.workspace_id == workspace_id,
        PTLSubjectV2.subject_type == "ACCOUNT",
        PTLSubjectV2.workspace_account_id == normalized_account_id,
    ).first()
    if existing is not None:
        raise PTLConflict("A PTL account profile already exists for this canonical workspace account.")
    digest = hashlib.sha256(
        f"{int(workspace_id)}:{normalized_account_id}".encode("utf-8")
    ).hexdigest()[:32]
    subject_code = f"account-{digest}"
    masked_native_id = str(identity["provider_account_id_masked"])
    display_name = str(identity.get("account_name") or "").strip()
    if not display_name:
        display_name = f"{identity['provider_name']} account {masked_native_id}"
    subject_id = uuid4()
    row = PTLSubjectV2(
        subject_id=subject_id,
        workspace_id=workspace_id,
        subject_type="ACCOUNT",
        iec_institutional_profile_id=None,
        workspace_account_id=normalized_account_id,
        subject_code=subject_code,
        display_name=display_name[:200],
        legal_name=None,
        jurisdiction=None,
        website_url=None,
        description="Internal account profile anchored to the verified Institutional Source Topology workspace account. BrokerAccount reconciliation remains unestablished.",
        created_by_user_id=actor_user_id,
        updated_by_user_id=actor_user_id,
    )
    configuration = PTLProfileConfigurationV2(
        workspace_id=workspace_id,
        subject_id=subject_id,
        included_sections_json=[
            "account_identity",
            "account_provider",
            "account_association",
            "account_ownership",
            "account_mandate",
            "account_connections",
            "account_documents",
            "account_access_disclosure",
        ],
        section_order_json=[
            "account_identity",
            "account_provider",
            "account_association",
            "account_ownership",
            "account_mandate",
            "account_connections",
            "account_documents",
            "account_access_disclosure",
        ],
        version=1,
        updated_by_user_id=actor_user_id,
    )
    try:
        # Persist the composite-FK parent first. SQLAlchemy cannot infer insert
        # ordering between these two mapped classes from the composite constraint
        # alone because no ORM relationship is declared between them.
        db.add(row)
        db.flush()
        db.add(configuration)
        db.flush()
        _record_audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type="ptl.account_subject.created",
            entity_type="ptl_subject",
            entity_id=str(row.subject_id),
            new_state={
                "subject_type": "ACCOUNT",
                "subject_code": subject_code,
                "workspace_account_id": normalized_account_id,
                "identity_state": identity["identity_state"],
                "source_of_truth": "INSTITUTIONAL_SOURCE_TOPOLOGY",
                "broker_account_reconciliation": "NOT_RECONCILED",
            },
        )
        _commit(db)
        db.refresh(row)
    except IntegrityError as exc:
        db.rollback()
        raise PTLConflict("A PTL account profile already exists or the account identity changed during creation.") from exc
    result = _serialize_subject(row)
    result["account_identity"] = _get_account_identity_projection(
        db, workspace_id=workspace_id, workspace_account_id=normalized_account_id
    )
    result["profile_configuration"] = _serialize_configuration(configuration, subject_type="ACCOUNT")
    return result


def _serialize_subject(row: PTLSubjectV2) -> dict[str, Any]:
    return {
        "subject_id": str(row.subject_id),
        "workspace_id": int(row.workspace_id),
        "subject_type": row.subject_type,
        "iec_institutional_profile_id": row.iec_institutional_profile_id,
        "workspace_account_id": getattr(row, "workspace_account_id", None),
        "subject_code": row.subject_code,
        "display_name": row.display_name,
        "legal_name": row.legal_name,
        "jurisdiction": row.jurisdiction,
        "website_url": row.website_url,
        "description": row.description,
        "profile_status": row.profile_status,
        "version": int(row.version),
        "created_by_user_id": int(row.created_by_user_id),
        "updated_by_user_id": int(row.updated_by_user_id),
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _serialize_relationship(row: PTLSubjectRelationshipV2) -> dict[str, Any]:
    return {
        "relationship_id": str(row.relationship_id),
        "workspace_id": int(row.workspace_id),
        "source_subject_id": str(row.source_subject_id),
        "target_subject_id": str(row.target_subject_id),
        "relationship_type": row.relationship_type,
        "effective_from": row.effective_from.isoformat(),
        "effective_to": row.effective_to.isoformat() if row.effective_to else None,
        "created_by_user_id": int(row.created_by_user_id),
        "ended_by_user_id": int(row.ended_by_user_id) if row.ended_by_user_id else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "ended_at": row.ended_at.isoformat() if row.ended_at else None,
        "status": "ENDED" if row.effective_to is not None else "ACTIVE",
    }


def _serialize_configuration(row: PTLProfileConfigurationV2 | None, *, subject_type: str) -> dict[str, Any]:
    if row is None:
        return {
            "version": 0,
            "included_sections": [],
            "section_order": [],
            "available_sections": list(PROFILE_SECTIONS[subject_type]),
            "updated_at": None,
        }
    return {
        "version": int(row.version),
        "included_sections": list(row.included_sections_json or []),
        "section_order": list(row.section_order_json or []),
        "available_sections": list(PROFILE_SECTIONS[subject_type]),
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def _serialize_publication(row: PTLPublicationV2, *, latest_snapshot: PTLPublicationSnapshotV2 | None = None) -> dict[str, Any]:
    return {
        "publication_id": str(row.publication_id),
        "workspace_id": int(row.workspace_id),
        "subject_id": str(row.subject_id),
        "publication_type": row.publication_type,
        "lifecycle_state": row.lifecycle_state,
        "publication_version": int(row.publication_version),
        "source_profile_version": int(row.source_profile_version) if row.source_profile_version is not None else None,
        "audience_class": row.audience_class,
        "purpose_code": row.purpose_code,
        "published_at": row.published_at.isoformat() if row.published_at else None,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        "latest_snapshot": ({
            "snapshot_id": str(latest_snapshot.snapshot_id),
            "publication_version": int(latest_snapshot.publication_version),
            "snapshot_kind": latest_snapshot.snapshot_kind,
            "snapshot_sha256": latest_snapshot.snapshot_sha256,
            "created_at": latest_snapshot.created_at.isoformat() if latest_snapshot.created_at else None,
        } if latest_snapshot is not None else None),
        "external_access_enabled": row.lifecycle_state == "PUBLISHED" and row.audience_class is not None,
    }


def _subject_query(db: Session, *, workspace_id: int, subject_id: UUID):
    return db.query(PTLSubjectV2).filter(
        PTLSubjectV2.workspace_id == workspace_id,
        PTLSubjectV2.subject_id == subject_id,
    )


@ptl_features_required('feature.public_trust.page.fund_institution_strategy_profile.access')
def get_subject(db: Session, *, workspace_id: int, subject_id: UUID | str) -> dict[str, Any]:
    row = _subject_query(db, workspace_id=workspace_id, subject_id=_uuid(subject_id)).first()
    if row is None:
        raise PTLNotFound("Profile subject not found.")
    config = db.query(PTLProfileConfigurationV2).filter(
        PTLProfileConfigurationV2.workspace_id == workspace_id,
        PTLProfileConfigurationV2.subject_id == row.subject_id,
    ).first()
    result = _serialize_subject(row)
    result["profile_configuration"] = _serialize_configuration(config, subject_type=row.subject_type)
    if row.subject_type == "ACCOUNT":
        result["account_identity"] = _get_account_identity_projection(
            db, workspace_id=workspace_id, workspace_account_id=row.workspace_account_id
        )
    return result


@ptl_features_required('feature.public_trust.page.fund_institution_strategy_profile.access')
def list_subjects(
    db: Session,
    *,
    workspace_id: int,
    subject_type: str | None = None,
    page: int = 1,
    page_size: int = 25,
) -> dict[str, Any]:
    if page < 1 or page_size < 1 or page_size > 100:
        raise PTLValidationError("Page must be positive and page size must be between 1 and 100.")
    query = db.query(PTLSubjectV2).filter(PTLSubjectV2.workspace_id == workspace_id)
    if subject_type:
        normalized = str(subject_type).strip().upper()
        if normalized not in PROFILE_SECTIONS:
            raise PTLValidationError("Unsupported PTL subject type.")
        query = query.filter(PTLSubjectV2.subject_type == normalized)
    total = query.count()
    rows = (
        query.order_by(PTLSubjectV2.subject_type, PTLSubjectV2.subject_code, PTLSubjectV2.subject_id)
        .offset((page - 1) * page_size)
        .limit(page_size)
        .all()
    )
    # Keep the workspace directory bounded to PTL subject records. Account
    # identity/binding detail is fetched only for the selected Account subject
    # through get_subject; do not issue one topology lookup per directory row.
    items = [_serialize_subject(row) for row in rows]
    return {
        "items": items,
        "page": page,
        "page_size": page_size,
        "total": total,
        "has_more": page * page_size < total,
    }


@ptl_operation_entitlement_pending("PTL-PROF-01 subject creation commercial capability not mapped")
def create_subject(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    subject_type: str,
    subject_code: str,
    display_name: str,
    legal_name: str | None = None,
    jurisdiction: str | None = None,
    website_url: str | None = None,
    description: str | None = None,
    iec_institutional_profile_id: str | None = None,
) -> dict[str, Any]:
    normalized_type = str(subject_type or "").strip().upper()
    if normalized_type not in {"INSTITUTION", "FUND", "STRATEGY"}:
        raise PTLValidationError("Generic subject creation supports Institution, Fund or Strategy only. Use the canonical account-subject operation for accounts.")
    try:
        normalized_code = normalize_subject_code(subject_code)
        normalized_website = validate_website_url(website_url)
    except ValueError as exc:
        raise PTLValidationError(str(exc)) from exc
    normalized_name = str(display_name or "").strip()
    if not normalized_name or len(normalized_name) > 200:
        raise PTLValidationError("Display name must contain 1–200 characters.")
    normalized_description = str(description).strip() if description is not None else None
    if normalized_description == "":
        normalized_description = None
    if normalized_description is not None and len(normalized_description) > 2000:
        raise PTLValidationError("Description must not exceed 2,000 characters.")

    normalized_iec_profile_id = None
    if iec_institutional_profile_id is not None:
        normalized_iec_profile_id = str(iec_institutional_profile_id).strip()
        if not normalized_iec_profile_id or len(normalized_iec_profile_id) > 128:
            raise PTLValidationError("A valid IEC institutional profile identifier is required.")
        if normalized_type != "INSTITUTION":
            raise PTLValidationError("Only an institution subject may link to an IEC institutional profile.")
        iec_profile = db.query(IECInstitutionalProfileModel.institutional_profile_id).filter(
            IECInstitutionalProfileModel.workspace_id == workspace_id,
            IECInstitutionalProfileModel.institutional_profile_id == normalized_iec_profile_id,
        ).first()
        if iec_profile is None:
            # Do not disclose whether an IEC identity exists in another workspace.
            raise PTLNotFound("IEC institutional profile not found in this workspace.")
        existing_link = db.query(PTLSubjectV2.subject_id).filter(
            PTLSubjectV2.workspace_id == workspace_id,
            PTLSubjectV2.iec_institutional_profile_id == normalized_iec_profile_id,
        ).first()
        if existing_link is not None:
            raise PTLConflict("This IEC institutional identity is already linked to a PTL institution subject.")

    if db.query(PTLSubjectV2.subject_id).filter(
        PTLSubjectV2.workspace_id == workspace_id,
        PTLSubjectV2.subject_code == normalized_code,
    ).first():
        raise PTLConflict("A profile subject with this workspace code already exists.")

    row = PTLSubjectV2(
        workspace_id=workspace_id,
        subject_type=normalized_type,
        iec_institutional_profile_id=normalized_iec_profile_id,
        subject_code=normalized_code,
        display_name=normalized_name,
        legal_name=(str(legal_name).strip() or None) if legal_name is not None else None,
        jurisdiction=(str(jurisdiction).strip() or None) if jurisdiction is not None else None,
        website_url=normalized_website,
        description=normalized_description,
        created_by_user_id=actor_user_id,
        updated_by_user_id=actor_user_id,
    )
    try:
        db.add(row)
        db.flush()
        db.refresh(row)
        _record_audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type="ptl.subject.created",
            entity_type="ptl_subject",
            entity_id=str(row.subject_id),
            new_state={
                "subject_type": normalized_type,
                "subject_code": normalized_code,
                "display_name": normalized_name,
                "profile_status": "DRAFT",
                "iec_institutional_profile_id": normalized_iec_profile_id,
            },
        )
        _commit(db)
    except IntegrityError as exc:
        db.rollback()
        raise PTLConflict("The profile subject conflicts with an existing workspace record.") from exc
    return _serialize_subject(row)


def update_subject(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
    actor_user_id: int,
    expected_version: int,
    display_name: str,
    legal_name: str | None = None,
    jurisdiction: str | None = None,
    website_url: str | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    parsed_id = _uuid(subject_id)
    query = _subject_query(db, workspace_id=workspace_id, subject_id=parsed_id)
    row = query.with_for_update().first()
    if row is None:
        raise PTLNotFound("Profile subject not found.")
    if entitlements_v2_enabled():
        if row.subject_type == "ACCOUNT":
            # Account edits use the same narrow operation grant as linking;
            # actor authorization is independently enforced by ptl.subjects.update.
            require_ptl_feature_entitlement(
                db,
                workspace_id=int(workspace_id),
                entitlement_key=PTL_PROFILE_PAGE_KEY,
            )
            require_ptl_feature_entitlement(
                db,
                workspace_id=int(workspace_id),
                entitlement_key=PTL_ACCOUNT_SUBJECT_MANAGE_KEY,
            )
        else:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "ptl_operation_entitlement_mapping_pending",
                    "operation_id": "PTL-PROF-02 subject update commercial capability not mapped",
                },
            )
    if int(row.version) != int(expected_version):
        raise PTLConflict("Profile subject changed after it was loaded. Refresh and retry.")
    normalized_name = str(display_name or "").strip()
    if not normalized_name or len(normalized_name) > 200:
        raise PTLValidationError("Display name must contain 1–200 characters.")
    try:
        normalized_website = validate_website_url(website_url)
    except ValueError as exc:
        raise PTLValidationError(str(exc)) from exc
    normalized_description = str(description).strip() if description is not None else None
    if normalized_description == "":
        normalized_description = None
    if normalized_description is not None and len(normalized_description) > 2000:
        raise PTLValidationError("Description must not exceed 2,000 characters.")
    old_state = {
        "display_name": row.display_name,
        "legal_name": row.legal_name,
        "jurisdiction": row.jurisdiction,
        "website_url": row.website_url,
        "description": row.description,
        "version": int(row.version),
    }
    row.display_name = normalized_name
    row.legal_name = (str(legal_name).strip() or None) if legal_name is not None else None
    row.jurisdiction = (str(jurisdiction).strip() or None) if jurisdiction is not None else None
    row.website_url = normalized_website
    row.description = normalized_description
    row.version = int(row.version) + 1
    row.updated_by_user_id = actor_user_id
    row.updated_at = _now()
    new_state = {
        "display_name": row.display_name,
        "legal_name": row.legal_name,
        "jurisdiction": row.jurisdiction,
        "website_url": row.website_url,
        "description": row.description,
        "version": int(row.version),
    }
    try:
        _record_audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type="ptl.subject.updated",
            entity_type="ptl_subject",
            entity_id=str(row.subject_id),
            old_state=old_state,
            new_state=new_state,
        )
        _commit(db)
    except Exception:
        db.rollback()
        raise
    return _serialize_subject(row)


@ptl_features_required('feature.public_trust.page.fund_institution_strategy_profile.access')
def activate_subject(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
    actor_user_id: int,
    expected_version: int,
    reason: str,
) -> dict[str, Any]:
    """Activate one workspace PTL subject for internal report eligibility.

    This is a lifecycle transition only. It does not create a publication,
    recipient grant, disclosure snapshot, or external-access entitlement.
    """
    parsed_id = _uuid(subject_id)
    normalized_reason = str(reason or "").strip()
    if not normalized_reason or len(normalized_reason) > 2000:
        raise PTLValidationError("Activation reason must contain 1–2,000 characters.")

    row = _subject_query(
        db, workspace_id=workspace_id, subject_id=parsed_id
    ).with_for_update().first()
    if row is None:
        raise PTLNotFound("Profile subject not found.")
    if int(row.version) != int(expected_version):
        raise PTLConflict("Profile subject changed after it was loaded. Refresh and retry.")
    if row.subject_type == "ACCOUNT":
        require_ptl_feature_entitlement(
            db,
            workspace_id=int(workspace_id),
            entitlement_key=PTL_ACCOUNT_SUBJECT_MANAGE_KEY,
        )
        identity = _get_account_identity_projection(
            db, workspace_id=workspace_id, workspace_account_id=row.workspace_account_id
        )
        if identity["identity_state"] != "VERIFIED" or identity["active_authoritative_binding_count"] < 1:
            raise PTLConflict("Account profile activation requires a VERIFIED identity and an active provider-connection or provider-source-context binding.")
    elif entitlements_v2_enabled():
        # Non-account activation remains separately fail-closed until its own
        # operation entitlement has been approved and validated.
        raise HTTPException(
            status_code=503,
            detail={
                "code": "ptl_operation_entitlement_mapping_pending",
                "operation_id": "PTL-SUBJECT-ACTIVATION commercial capability not mapped",
            },
        )
    if row.profile_status != "DRAFT":
        if row.profile_status == "ACTIVE":
            raise PTLConflict("Profile subject is already active.")
        if row.profile_status == "ARCHIVED":
            raise PTLConflict("Archived profile subjects cannot be activated.")
        raise PTLConflict("Only a draft profile subject can be activated.")

    old_state = {
        "profile_status": row.profile_status,
        "version": int(row.version),
    }

    try:
        # PTL-01 deliberately withholds direct UPDATE(profile_status) from the
        # application role. PostgreSQL must use the narrowly scoped, owner-run
        # transition function; the SQLite path remains a unit-test adapter only.
        dialect_name = db.get_bind().dialect.name
        if dialect_name == "postgresql":
            transition = db.execute(
                text("""
                    SELECT subject_id, workspace_id, old_profile_status,
                           old_version, profile_status, version,
                           updated_by_user_id, updated_at
                    FROM public.ttl_ptl_activate_subject_v2(
                        :workspace_id,
                        :subject_id,
                        :actor_user_id,
                        :expected_version,
                        :reason
                    )
                """),
                {
                    "workspace_id": int(workspace_id),
                    "subject_id": parsed_id,
                    "actor_user_id": int(actor_user_id),
                    "expected_version": int(expected_version),
                    "reason": normalized_reason,
                },
            ).mappings().one_or_none()
            if transition is None:
                raise PTLNotFound("Profile subject not found.")
            # The function update and this ORM audit insert remain in this same
            # Session transaction. Refresh only after the database transition.
            db.refresh(row)
        else:
            # SQLite is used by focused domain tests and has no PTL database
            # privilege model or SECURITY DEFINER routines.
            row.profile_status = "ACTIVE"
            row.version = int(row.version) + 1
            row.updated_by_user_id = actor_user_id
            row.updated_at = _now()

        new_state = {
            "profile_status": row.profile_status,
            "version": int(row.version),
            "activation_reason": normalized_reason,
        }
        _record_audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type="ptl.subject.activated",
            entity_type="ptl_subject",
            entity_id=str(row.subject_id),
            old_state=old_state,
            new_state=new_state,
        )
        _commit(db)
    except Exception:
        db.rollback()
        raise
    return _serialize_subject(row)


@ptl_features_required('feature.public_trust.page.fund_institution_strategy_profile.access')
def list_relationships(db: Session, *, workspace_id: int, subject_id: UUID | str) -> list[dict[str, Any]]:
    parsed_id = _uuid(subject_id)
    if _subject_query(db, workspace_id=workspace_id, subject_id=parsed_id).first() is None:
        raise PTLNotFound("Profile subject not found.")
    rows = db.query(PTLSubjectRelationshipV2).filter(
        PTLSubjectRelationshipV2.workspace_id == workspace_id,
        (PTLSubjectRelationshipV2.source_subject_id == parsed_id) | (PTLSubjectRelationshipV2.target_subject_id == parsed_id),
    ).order_by(PTLSubjectRelationshipV2.effective_from.desc(), PTLSubjectRelationshipV2.relationship_id).all()
    return [_serialize_relationship(row) for row in rows]


@ptl_features_required('feature.public_trust.page.fund_institution_strategy_profile.access')
def get_relationship_graph(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
    edge_limit: int = 500,
) -> dict[str, Any]:
    """Return a bounded, two-hop PTL relationship graph for one institution.

    The graph contains relationships directly attached to the requested subject
    plus FUND_HAS_STRATEGY edges whose source fund is directly managed by that
    subject. It deliberately does not scan or serialize every workspace subject.
    """
    parsed_id = _uuid(subject_id)
    if _subject_query(db, workspace_id=workspace_id, subject_id=parsed_id).first() is None:
        raise PTLNotFound("Profile subject not found.")
    if edge_limit < 1 or edge_limit > 500:
        raise PTLValidationError("Relationship graph edge limit must be between 1 and 500.")

    managed_fund_ids = (
        db.query(PTLSubjectRelationshipV2.target_subject_id)
        .filter(
            PTLSubjectRelationshipV2.workspace_id == workspace_id,
            PTLSubjectRelationshipV2.source_subject_id == parsed_id,
            PTLSubjectRelationshipV2.relationship_type == "INSTITUTION_MANAGES_FUND",
        )
        .subquery()
    )

    child_strategy_edge = and_(
        PTLSubjectRelationshipV2.relationship_type == "FUND_HAS_STRATEGY",
        PTLSubjectRelationshipV2.source_subject_id.in_(managed_fund_ids),
    )
    query = (
        db.query(PTLSubjectRelationshipV2)
        .filter(
            PTLSubjectRelationshipV2.workspace_id == workspace_id,
            or_(
                PTLSubjectRelationshipV2.source_subject_id == parsed_id,
                PTLSubjectRelationshipV2.target_subject_id == parsed_id,
                child_strategy_edge,
            ),
        )
        .order_by(
            PTLSubjectRelationshipV2.effective_from.desc(),
            PTLSubjectRelationshipV2.relationship_id,
        )
    )
    rows = query.limit(edge_limit + 1).all()
    truncated = len(rows) > edge_limit
    rows = rows[:edge_limit]

    related_subject_ids = {
        identifier
        for row in rows
        for identifier in (row.source_subject_id, row.target_subject_id)
        if identifier != parsed_id
    }
    related_subjects = []
    if related_subject_ids:
        subject_rows = (
            db.query(PTLSubjectV2)
            .filter(
                PTLSubjectV2.workspace_id == workspace_id,
                PTLSubjectV2.subject_id.in_(sorted(related_subject_ids, key=str)),
            )
            .order_by(
                PTLSubjectV2.subject_type,
                PTLSubjectV2.subject_code,
                PTLSubjectV2.subject_id,
            )
            .limit(edge_limit * 2)
            .all()
        )
        related_subjects = [_serialize_subject(row) for row in subject_rows]

    return {
        "workspace_id": workspace_id,
        "subject_id": str(parsed_id),
        "items": [_serialize_relationship(row) for row in rows],
        "subjects": related_subjects,
        "scan": {
            "edge_limit": edge_limit,
            "edges_returned": len(rows),
            "truncated": truncated,
        },
    }


@ptl_operation_entitlement_pending("PTL-PROF-03 relationship creation commercial capability not mapped")
def create_relationship(
    db: Session,
    *,
    workspace_id: int,
    actor_user_id: int,
    source_subject_id: UUID | str,
    target_subject_id: UUID | str,
    relationship_type: str,
    effective_from: date,
) -> dict[str, Any]:
    source_id = _uuid(source_subject_id)
    target_id = _uuid(target_subject_id)
    # Lock both subjects in stable UUID order. This serializes overlapping
    # relationship changes for the same subject pair/workspace before checking
    # the effective-dated interval, while preserving tenant-scoped lookup.
    subject_rows = db.query(PTLSubjectV2).filter(
        PTLSubjectV2.workspace_id == workspace_id,
        PTLSubjectV2.subject_id.in_([source_id, target_id]),
    ).order_by(PTLSubjectV2.subject_id).with_for_update().all()
    subjects_by_id = {row.subject_id: row for row in subject_rows}
    source = subjects_by_id.get(source_id)
    target = subjects_by_id.get(target_id)
    if source is None or target is None:
        raise PTLNotFound("Both relationship subjects must exist in the current workspace.")
    try:
        normalized_type = validate_subject_relationship(
            source.subject_type, target.subject_type, relationship_type, source_id, target_id,
        )
    except ValueError as exc:
        raise PTLValidationError(str(exc)) from exc
    if not isinstance(effective_from, date):
        raise PTLValidationError("Relationship effective-from must be a date.")
    overlapping = db.query(PTLSubjectRelationshipV2.relationship_id).filter(
        PTLSubjectRelationshipV2.workspace_id == workspace_id,
        PTLSubjectRelationshipV2.source_subject_id == source_id,
        PTLSubjectRelationshipV2.target_subject_id == target_id,
        PTLSubjectRelationshipV2.relationship_type == normalized_type,
        or_(
            PTLSubjectRelationshipV2.effective_to.is_(None),
            PTLSubjectRelationshipV2.effective_to >= effective_from,
        ),
    ).first()
    if overlapping:
        raise PTLConflict("This relationship would overlap an existing relationship interval for these subjects.")
    row = PTLSubjectRelationshipV2(
        workspace_id=workspace_id,
        source_subject_id=source_id,
        target_subject_id=target_id,
        relationship_type=normalized_type,
        effective_from=effective_from,
        created_by_user_id=actor_user_id,
    )
    try:
        db.add(row)
        db.flush()
        db.refresh(row)
        _record_audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type="ptl.subject_relationship.created",
            entity_type="ptl_subject_relationship",
            entity_id=str(row.relationship_id),
            new_state={"source_subject_id": str(source_id), "target_subject_id": str(target_id), "relationship_type": normalized_type, "effective_from": effective_from.isoformat()},
        )
        _commit(db)
    except IntegrityError as exc:
        db.rollback()
        raise PTLConflict("The relationship conflicts with an existing active relationship.") from exc
    return _serialize_relationship(row)


def end_relationship(
    db: Session,
    *,
    workspace_id: int,
    relationship_id: UUID | str,
    actor_user_id: int,
    effective_to: date,
) -> dict[str, Any]:
    parsed_id = _uuid(relationship_id)
    row = db.query(PTLSubjectRelationshipV2).filter(
        PTLSubjectRelationshipV2.workspace_id == workspace_id,
        PTLSubjectRelationshipV2.relationship_id == parsed_id,
    ).with_for_update().first()
    if row is None:
        raise PTLNotFound("Subject relationship not found.")
    if row.effective_to is not None:
        raise PTLConflict("This subject relationship has already ended.")
    if effective_to < row.effective_from:
        raise PTLValidationError("Relationship end date cannot precede its effective-from date.")
    row.effective_to = effective_to
    row.ended_by_user_id = actor_user_id
    row.ended_at = _now()
    _record_audit(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        event_type="ptl.subject_relationship.ended",
        entity_type="ptl_subject_relationship",
        entity_id=str(row.relationship_id),
        old_state={"effective_to": None, "status": "ACTIVE"},
        new_state={"effective_to": effective_to.isoformat(), "status": "ENDED"},
    )
    _commit(db)
    return _serialize_relationship(row)


@ptl_features_required('feature.public_trust.page.fund_institution_strategy_profile.access')
def get_profile_configuration(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
) -> dict[str, Any]:
    subject = _subject_query(db, workspace_id=workspace_id, subject_id=_uuid(subject_id)).first()
    if subject is None:
        raise PTLNotFound("Profile subject not found.")
    row = db.query(PTLProfileConfigurationV2).filter(
        PTLProfileConfigurationV2.workspace_id == workspace_id,
        PTLProfileConfigurationV2.subject_id == subject.subject_id,
    ).first()
    return _serialize_configuration(row, subject_type=subject.subject_type)


def set_profile_configuration(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
    actor_user_id: int,
    expected_version: int,
    included_sections: list[str],
    section_order: list[str],
) -> dict[str, Any]:
    subject = _subject_query(db, workspace_id=workspace_id, subject_id=_uuid(subject_id)).with_for_update().first()
    if subject is None:
        raise PTLNotFound("Profile subject not found.")
    if entitlements_v2_enabled():
        if subject.subject_type == "ACCOUNT":
            # Account section configuration is a first-class Account operation.
            # The route independently enforces ptl.profile_configuration.update.
            require_ptl_feature_entitlement(
                db,
                workspace_id=int(workspace_id),
                entitlement_key=PTL_PROFILE_PAGE_KEY,
            )
            require_ptl_feature_entitlement(
                db,
                workspace_id=int(workspace_id),
                entitlement_key=PTL_ACCOUNT_SUBJECT_MANAGE_KEY,
            )
        else:
            raise HTTPException(
                status_code=503,
                detail={
                    "code": "ptl_operation_entitlement_mapping_pending",
                    "operation_id": "PTL-PROF-05 profile configuration commercial capability not mapped",
                },
            )
    try:
        included, order = validate_profile_sections(subject.subject_type, included_sections, section_order)
    except ValueError as exc:
        raise PTLValidationError(str(exc)) from exc

    row = db.query(PTLProfileConfigurationV2).filter(
        PTLProfileConfigurationV2.workspace_id == workspace_id,
        PTLProfileConfigurationV2.subject_id == subject.subject_id,
    ).with_for_update().first()
    current_version = int(row.version) if row is not None else 0
    if int(expected_version) != current_version:
        raise PTLConflict("Profile configuration changed after it was loaded. Refresh and retry.")
    old_state = {
        "included_sections": list(row.included_sections_json or []) if row else [],
        "section_order": list(row.section_order_json or []) if row else [],
        "version": current_version,
    }
    now = _now()
    if row is None:
        row = PTLProfileConfigurationV2(
            workspace_id=workspace_id,
            subject_id=subject.subject_id,
            included_sections_json=included,
            section_order_json=order,
            version=1,
            updated_by_user_id=actor_user_id,
        )
        db.add(row)
    else:
        row.included_sections_json = included
        row.section_order_json = order
        row.version = current_version + 1
        row.updated_by_user_id = actor_user_id
        row.updated_at = now
    db.flush()
    db.refresh(row)
    _record_audit(
        db,
        workspace_id=workspace_id,
        actor_user_id=actor_user_id,
        event_type="ptl.profile_configuration.updated",
        entity_type="ptl_profile_configuration",
        entity_id=str(subject.subject_id),
        old_state=old_state,
        new_state={"included_sections": included, "section_order": order, "version": int(row.version)},
    )
    _commit(db)
    return _serialize_configuration(row, subject_type=subject.subject_type)


@ptl_features_required('feature.public_trust.disclosure.manage')
def create_publication_draft(
    db: Session,
    *,
    workspace_id: int,
    subject_id: UUID | str,
    actor_user_id: int,
) -> dict[str, Any]:
    subject = _subject_query(db, workspace_id=workspace_id, subject_id=_uuid(subject_id)).first()
    if subject is None:
        raise PTLNotFound("Profile subject not found.")
    existing = db.query(PTLPublicationV2).filter(
        PTLPublicationV2.workspace_id == workspace_id,
        PTLPublicationV2.subject_id == subject.subject_id,
        PTLPublicationV2.lifecycle_state == "DRAFT",
    ).first()
    if existing is not None:
        raise PTLConflict("A draft publication candidate already exists for this subject.")
    row = PTLPublicationV2(
        workspace_id=workspace_id,
        subject_id=subject.subject_id,
        created_by_user_id=actor_user_id,
        updated_by_user_id=actor_user_id,
    )
    try:
        db.add(row)
        db.flush()
        db.refresh(row)
        _record_audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type="ptl.publication_draft.created",
            entity_type="ptl_publication",
            entity_id=str(row.publication_id),
            new_state={"subject_id": str(subject.subject_id), "lifecycle_state": "DRAFT", "external_access_enabled": False},
        )
        _commit(db)
    except IntegrityError as exc:
        db.rollback()
        raise PTLConflict("A draft publication candidate already exists for this subject.") from exc
    return _serialize_publication(row)


@ptl_features_required('feature.public_trust.page.publication_sharing_disclosure_governance.access')
def list_publication_drafts(db: Session, *, workspace_id: int, subject_id: UUID | str | None = None) -> list[dict[str, Any]]:
    query = db.query(PTLPublicationV2).filter(
        PTLPublicationV2.workspace_id == workspace_id,
        PTLPublicationV2.lifecycle_state == "DRAFT",
    )
    if subject_id is not None:
        query = query.filter(PTLPublicationV2.subject_id == _uuid(subject_id))
    rows = query.order_by(PTLPublicationV2.created_at.desc(), PTLPublicationV2.publication_id).all()
    result = []
    for row in rows:
        latest = db.query(PTLPublicationSnapshotV2).filter(
            PTLPublicationSnapshotV2.workspace_id == workspace_id,
            PTLPublicationSnapshotV2.publication_id == row.publication_id,
        ).order_by(PTLPublicationSnapshotV2.publication_version.desc()).first()
        result.append(_serialize_publication(row, latest_snapshot=latest))
    return result


@ptl_features_required('feature.public_trust.disclosure.manage')
def create_draft_snapshot(
    db: Session,
    *,
    workspace_id: int,
    publication_id: UUID | str,
    actor_user_id: int,
) -> dict[str, Any]:
    parsed_id = _uuid(publication_id)
    publication = db.query(PTLPublicationV2).filter(
        PTLPublicationV2.workspace_id == workspace_id,
        PTLPublicationV2.publication_id == parsed_id,
    ).with_for_update().first()
    if publication is None:
        raise PTLNotFound("Draft publication candidate not found.")
    if publication.lifecycle_state != "DRAFT":
        raise PTLConflict("Only an internal draft publication candidate can create a draft preview snapshot.")
    # Freeze the subject and its profile composition while the preview snapshot is
    # assembled. Profile edits/configuration updates lock the same subject row.
    subject = _subject_query(db, workspace_id=workspace_id, subject_id=publication.subject_id).with_for_update().first()
    if subject is None:
        raise PTLNotFound("Profile subject not found.")
    config = db.query(PTLProfileConfigurationV2).filter(
        PTLProfileConfigurationV2.workspace_id == workspace_id,
        PTLProfileConfigurationV2.subject_id == subject.subject_id,
    ).with_for_update().first()
    configuration = _serialize_configuration(config, subject_type=subject.subject_type)
    relationship_rows = db.query(PTLSubjectRelationshipV2).filter(
        PTLSubjectRelationshipV2.workspace_id == workspace_id,
        (PTLSubjectRelationshipV2.source_subject_id == subject.subject_id)
        | (PTLSubjectRelationshipV2.target_subject_id == subject.subject_id),
    ).order_by(
        PTLSubjectRelationshipV2.effective_from,
        PTLSubjectRelationshipV2.relationship_id,
    ).with_for_update().all()
    relationships = [_serialize_relationship(item) for item in relationship_rows]
    ownership_structure = None
    if "ownership_and_structure" in set(configuration.get("included_sections", [])) and subject.subject_type == "INSTITUTION":
        # Lazy import avoids a module cycle and captures the exact current ownership
        # version while the subject is locked for snapshot creation.
        from app.services.public_trust_layer_v2.services.ownership_structure_service import (
            get_current_ownership_structure_for_snapshot,
        )
        ownership_structure = get_current_ownership_structure_for_snapshot(
            db, workspace_id=workspace_id, subject_id=subject.subject_id,
        )
    next_version = int(publication.publication_version) + 1
    subject_projection = _serialize_subject(subject)
    if subject.subject_type == "ACCOUNT":
        subject_projection["account_identity"] = _get_account_identity_projection(
            db, workspace_id=workspace_id, workspace_account_id=subject.workspace_account_id
        )
    payload = build_draft_snapshot(
        publication_id=publication.publication_id,
        publication_version=next_version,
        workspace_id=workspace_id,
        subject=subject_projection,
        profile_configuration=configuration,
        relationships=relationships,
        created_by_user_id=actor_user_id,
        ownership_structure=ownership_structure,
    )
    digest = canonical_snapshot_sha256(payload)
    row = PTLPublicationSnapshotV2(
        workspace_id=workspace_id,
        publication_id=publication.publication_id,
        publication_version=next_version,
        snapshot_kind="DRAFT_PREVIEW",
        snapshot_payload=payload,
        snapshot_sha256=digest,
        created_by_user_id=actor_user_id,
    )
    publication.publication_version = next_version
    publication.source_profile_version = int(subject.version)
    publication.updated_by_user_id = actor_user_id
    publication.updated_at = _now()
    try:
        db.add(row)
        db.flush()
        db.refresh(row)
        _record_audit(
            db,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type="ptl.publication_draft.snapshot_created",
            entity_type="ptl_publication_snapshot",
            entity_id=str(row.snapshot_id),
            new_state={"publication_id": str(publication.publication_id), "publication_version": next_version, "snapshot_kind": "DRAFT_PREVIEW", "snapshot_sha256": digest, "external_access_enabled": False},
        )
        _commit(db)
    except IntegrityError as exc:
        db.rollback()
        raise PTLConflict("The draft snapshot version conflicts with an existing snapshot.") from exc
    return {
        "snapshot_id": str(row.snapshot_id),
        "publication_id": str(row.publication_id),
        "publication_version": int(row.publication_version),
        "snapshot_kind": row.snapshot_kind,
        "schema_version": int(row.schema_version),
        "snapshot_sha256": row.snapshot_sha256,
        "snapshot_payload": row.snapshot_payload,
        "external_access_enabled": False,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }
