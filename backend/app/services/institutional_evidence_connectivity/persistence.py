"""SQLAlchemy repositories for durable IEC topology, grants, events and coverage.

This module stores governance metadata only. It never stores raw credentials or
raw evidence payloads; those remain with the existing secret/acquisition/UEA/Registry
systems. All reads are explicitly scoped by workspace and institutional profile.
"""
from __future__ import annotations

from dataclasses import asdict, is_dataclass
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable

from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.db import SessionLocal
from app.models.institutional_evidence_connectivity import (
    IECAuthorizationGrantModel,
    IECCoverageSnapshotModel,
    IECConnectionEventModel,
    IECEventDeliveryOutboxModel,
    IECInstitutionalProfileModel,
    IECInstitutionalSystemConnectionModel,
    IECSourceNodeModel,
    IECSourceRelationshipModel,
)
from .contracts.authorization import AuthorizationGrant
from .contracts.common import ContractValidationError
from .contracts.coverage import CoverageSnapshot
from .contracts.events import ConnectionEvent
from .contracts.request import TimeScope
from .contracts.topology import InstitutionalProfile, SourceNode, SourceRelationship


def _utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (tuple, list, set, frozenset)):
        return [_jsonable(v) for v in value]
    return value


def _datetime(value: str | datetime | None) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return _utc(value)
    parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return _utc(parsed)


def _profile_from_row(row: IECInstitutionalProfileModel) -> InstitutionalProfile:
    return InstitutionalProfile(
        institutional_profile_id=row.institutional_profile_id,
        workspace_id=row.workspace_id,
        legal_name=row.legal_name,
        institution_type=row.institution_type,
        jurisdiction=row.jurisdiction,
        operating_model=row.operating_model,
        metadata=dict(row.metadata_json or {}),
        created_at=_utc(row.created_at),
        updated_at=_utc(row.updated_at),
        lifecycle_status=str(row.lifecycle_status or "ACTIVE"),
        retired_at=_utc(row.retired_at),
        retired_by=row.retired_by,
        retirement_reason=row.retirement_reason,
    )


def _node_from_row(row: IECSourceNodeModel) -> SourceNode:
    return SourceNode(
        source_node_id=row.source_node_id,
        workspace_id=row.workspace_id,
        institutional_profile_id=row.institutional_profile_id,
        psc_id=row.psc_id,
        source_label=row.source_label,
        source_category=row.source_category,
        connection_id=row.connection_id,
        parent_source_node_id=row.parent_source_node_id,
        state=row.state,
        metadata=dict(row.metadata_json or {}),
        created_at=_utc(row.created_at),
        updated_at=_utc(row.updated_at),
    )


def _relationship_from_row(row: IECSourceRelationshipModel) -> SourceRelationship:
    return SourceRelationship(
        relationship_id=row.relationship_id,
        workspace_id=row.workspace_id,
        institutional_profile_id=row.institutional_profile_id,
        source_node_id=row.source_node_id,
        related_source_node_id=row.related_source_node_id,
        relationship_type=row.relationship_type,
        effective_from=_utc(row.effective_from),
        effective_to=_utc(row.effective_to),
        declared_by=row.declared_by,
        evidence_refs=tuple(row.evidence_refs_json or ()),
        metadata=dict(row.metadata_json or {}),
    )


class SQLAlchemyTopologyRepository:
    """Implements InstitutionalTopologyService's repository protocol durably."""

    def __init__(self, session_factory=SessionLocal) -> None:
        self.session_factory = session_factory

    def _session(self) -> Session:
        return self.session_factory()

    def put_profile(self, profile: InstitutionalProfile, *, db: Session | None = None) -> None:
        owns_session = db is None
        db = db or self._session()
        try:
            if profile.lifecycle_status != "ACTIVE":
                raise ContractValidationError("new institutional profiles must begin in ACTIVE lifecycle state")
            row = db.get(IECInstitutionalProfileModel, profile.institutional_profile_id)
            if row is None:
                row = IECInstitutionalProfileModel(
                    institutional_profile_id=profile.institutional_profile_id,
                    workspace_id=profile.workspace_id,
                    legal_name=profile.legal_name,
                    institution_type=profile.institution_type,
                    jurisdiction=profile.jurisdiction,
                    operating_model=profile.operating_model,
                    metadata_json=_jsonable(profile.metadata),
                    created_at=profile.created_at,
                    updated_at=profile.updated_at,
                    lifecycle_status="ACTIVE",
                )
                db.add(row)
            else:
                if row.workspace_id != profile.workspace_id:
                    raise ContractValidationError("institutional profile id is already used by another workspace")
                if row.lifecycle_status != "ACTIVE":
                    raise ContractValidationError("retired institutional profiles are immutable")
                row.legal_name = profile.legal_name
                row.institution_type = profile.institution_type
                row.jurisdiction = profile.jurisdiction
                row.operating_model = profile.operating_model
                row.metadata_json = _jsonable(profile.metadata)
                row.updated_at = profile.updated_at
            db.flush()
            if owns_session:
                db.commit()
        except Exception:
            if owns_session:
                db.rollback()
            raise
        finally:
            if owns_session:
                db.close()

    def get_profile(self, workspace_id: int, profile_id: str) -> InstitutionalProfile | None:
        db = self._session()
        try:
            row = db.query(IECInstitutionalProfileModel).filter(
                IECInstitutionalProfileModel.workspace_id == workspace_id,
                IECInstitutionalProfileModel.institutional_profile_id == profile_id,
            ).first()
            return _profile_from_row(row) if row else None
        finally:
            db.close()

    def list_profiles(self, workspace_id: int) -> tuple[InstitutionalProfile, ...]:
        db = self._session()
        try:
            rows = db.query(IECInstitutionalProfileModel).filter(
                IECInstitutionalProfileModel.workspace_id == workspace_id
            ).order_by(IECInstitutionalProfileModel.created_at.asc()).all()
            return tuple(_profile_from_row(row) for row in rows)
        finally:
            db.close()

    def retire_profile(
        self,
        workspace_id: int,
        profile_id: str,
        *,
        retired_by: str,
        reason: str,
        retired_at: datetime | None = None,
    ) -> InstitutionalProfile | None:
        """Apply a governed, non-destructive institution-retirement transition."""
        actor = str(retired_by or "").strip()
        detail = str(reason or "").strip()
        if not actor or len(detail) < 3:
            raise ContractValidationError("profile retirement requires an authenticated actor and reason")
        transitioned_at = _utc(retired_at or datetime.now(timezone.utc))
        db = self._session()
        try:
            row = db.query(IECInstitutionalProfileModel).filter(
                IECInstitutionalProfileModel.workspace_id == int(workspace_id),
                IECInstitutionalProfileModel.institutional_profile_id == str(profile_id),
            ).with_for_update().first()
            if row is None:
                return None
            if row.lifecycle_status != "ACTIVE":
                raise ContractValidationError("institutional profile is already retired")
            now = datetime.now(timezone.utc)
            active_systems = db.query(IECInstitutionalSystemConnectionModel).filter(
                IECInstitutionalSystemConnectionModel.workspace_id == int(workspace_id),
                IECInstitutionalSystemConnectionModel.institutional_profile_id == str(profile_id),
                IECInstitutionalSystemConnectionModel.lifecycle_status == "ACTIVE",
            ).count()
            effective_grants = db.query(IECAuthorizationGrantModel).filter(
                IECAuthorizationGrantModel.workspace_id == int(workspace_id),
                IECAuthorizationGrantModel.institutional_profile_id == str(profile_id),
                IECAuthorizationGrantModel.state == "ACTIVE",
                (IECAuthorizationGrantModel.revoked_at.is_(None) | (IECAuthorizationGrantModel.revoked_at > now)),
                (IECAuthorizationGrantModel.expires_at.is_(None) | (IECAuthorizationGrantModel.expires_at > now)),
            ).count()
            if active_systems:
                raise ContractValidationError("decommission active internal systems before retiring the institution")
            if effective_grants:
                raise ContractValidationError("revoke or expire effective authorization grants before retiring the institution")
            row.lifecycle_status = "RETIRED"
            row.retired_at = transitioned_at
            row.retired_by = actor
            row.retirement_reason = detail
            row.updated_at = transitioned_at
            try:
                db.commit()
            except SQLAlchemyError as exc:
                db.rollback()
                original = getattr(exc, "orig", None)
                sqlstate = getattr(original, "sqlstate", None) or getattr(original, "pgcode", None)
                if sqlstate in {"55000", "23514"}:
                    raise ContractValidationError(
                        "institution retirement was rejected by lifecycle safeguards; decommission active systems and resolve effective grants first"
                    ) from exc
                raise
            db.refresh(row)
            return _profile_from_row(row)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def put_node(self, node: SourceNode, *, db: Session | None = None) -> None:
        owns_session = db is None
        db = db or self._session()
        try:
            parent_profile = db.query(IECInstitutionalProfileModel).filter(
                IECInstitutionalProfileModel.workspace_id == node.workspace_id,
                IECInstitutionalProfileModel.institutional_profile_id == node.institutional_profile_id,
            ).first()
            if parent_profile is None:
                raise ContractValidationError("institutional profile not found in requested workspace")
            if parent_profile.lifecycle_status != "ACTIVE":
                raise ContractValidationError("source topology cannot be changed under a retired institution")
            existing = db.query(IECSourceNodeModel).filter(
                IECSourceNodeModel.workspace_id == node.workspace_id,
                IECSourceNodeModel.institutional_profile_id == node.institutional_profile_id,
                IECSourceNodeModel.psc_id == node.psc_id,
            ).first()
            if existing and existing.source_node_id != node.source_node_id:
                raise ContractValidationError("this PSC is already attached to the institutional profile")
            row = db.get(IECSourceNodeModel, node.source_node_id)
            if row is not None and (
                row.workspace_id != node.workspace_id
                or row.institutional_profile_id != node.institutional_profile_id
                or row.psc_id != node.psc_id
            ):
                raise ContractValidationError("source node identity cannot be rebound to another scope")
            if row is None:
                row = IECSourceNodeModel(
                    source_node_id=node.source_node_id,
                    workspace_id=node.workspace_id,
                    institutional_profile_id=node.institutional_profile_id,
                    psc_id=node.psc_id,
                    source_label=node.source_label,
                    source_category=node.source_category,
                    connection_id=node.connection_id,
                    parent_source_node_id=node.parent_source_node_id,
                    state=node.state,
                    metadata_json=_jsonable(node.metadata),
                    created_at=node.created_at,
                    updated_at=node.updated_at,
                )
                db.add(row)
            else:
                row.source_label = node.source_label
                row.source_category = node.source_category
                row.connection_id = node.connection_id
                row.parent_source_node_id = node.parent_source_node_id
                row.state = node.state
                row.metadata_json = _jsonable(node.metadata)
                row.updated_at = node.updated_at
            db.flush()
            if owns_session:
                db.commit()
        except IntegrityError as exc:
            if owns_session:
                db.rollback()
            raise ContractValidationError("source topology violates a uniqueness constraint") from exc
        except Exception:
            if owns_session:
                db.rollback()
            raise
        finally:
            if owns_session:
                db.close()

    def get_node(self, workspace_id: int, profile_id: str, node_id: str) -> SourceNode | None:
        db = self._session()
        try:
            row = db.query(IECSourceNodeModel).filter(
                IECSourceNodeModel.workspace_id == workspace_id,
                IECSourceNodeModel.institutional_profile_id == profile_id,
                IECSourceNodeModel.source_node_id == node_id,
            ).first()
            return _node_from_row(row) if row else None
        finally:
            db.close()

    def get_node_by_psc(self, workspace_id: int, profile_id: str, psc_id: str) -> SourceNode | None:
        db = self._session()
        try:
            row = db.query(IECSourceNodeModel).filter(
                IECSourceNodeModel.workspace_id == workspace_id,
                IECSourceNodeModel.institutional_profile_id == profile_id,
                IECSourceNodeModel.psc_id == psc_id,
            ).first()
            return _node_from_row(row) if row else None
        finally:
            db.close()

    def list_nodes(self, workspace_id: int, profile_id: str) -> tuple[SourceNode, ...]:
        db = self._session()
        try:
            rows = db.query(IECSourceNodeModel).filter(
                IECSourceNodeModel.workspace_id == workspace_id,
                IECSourceNodeModel.institutional_profile_id == profile_id,
            ).order_by(IECSourceNodeModel.created_at.asc()).all()
            return tuple(_node_from_row(row) for row in rows)
        finally:
            db.close()

    def put_relationship(self, relationship: SourceRelationship) -> None:
        db = self._session()
        try:
            parent_profile = db.query(IECInstitutionalProfileModel).filter(
                IECInstitutionalProfileModel.workspace_id == relationship.workspace_id,
                IECInstitutionalProfileModel.institutional_profile_id == relationship.institutional_profile_id,
            ).first()
            if parent_profile is None:
                raise ContractValidationError("institutional profile not found in requested workspace")
            if parent_profile.lifecycle_status != "ACTIVE":
                raise ContractValidationError("source relationships cannot be changed under a retired institution")
            for endpoint in (relationship.source_node_id, relationship.related_source_node_id):
                found = db.query(IECSourceNodeModel).filter(
                    IECSourceNodeModel.workspace_id == relationship.workspace_id,
                    IECSourceNodeModel.institutional_profile_id == relationship.institutional_profile_id,
                    IECSourceNodeModel.source_node_id == endpoint,
                ).first()
                if found is None:
                    raise ContractValidationError("both source relationship endpoints must exist in the same workspace topology")
            row = db.get(IECSourceRelationshipModel, relationship.relationship_id)
            if row is not None and (
                row.workspace_id != relationship.workspace_id
                or row.institutional_profile_id != relationship.institutional_profile_id
            ):
                raise ContractValidationError("relationship identity cannot be rebound to another scope")
            if row is None:
                row = IECSourceRelationshipModel(
                    relationship_id=relationship.relationship_id,
                    workspace_id=relationship.workspace_id,
                    institutional_profile_id=relationship.institutional_profile_id,
                    source_node_id=relationship.source_node_id,
                    related_source_node_id=relationship.related_source_node_id,
                    relationship_type=relationship.relationship_type,
                    effective_from=relationship.effective_from,
                    effective_to=relationship.effective_to,
                    declared_by=relationship.declared_by,
                    evidence_refs_json=list(relationship.evidence_refs),
                    metadata_json=_jsonable(relationship.metadata),
                )
                db.add(row)
            else:
                row.source_node_id = relationship.source_node_id
                row.related_source_node_id = relationship.related_source_node_id
                row.relationship_type = relationship.relationship_type
                row.effective_from = relationship.effective_from
                row.effective_to = relationship.effective_to
                row.declared_by = relationship.declared_by
                row.evidence_refs_json = list(relationship.evidence_refs)
                row.metadata_json = _jsonable(relationship.metadata)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def list_relationships(self, workspace_id: int, profile_id: str) -> tuple[SourceRelationship, ...]:
        db = self._session()
        try:
            rows = db.query(IECSourceRelationshipModel).filter(
                IECSourceRelationshipModel.workspace_id == workspace_id,
                IECSourceRelationshipModel.institutional_profile_id == profile_id,
            ).order_by(IECSourceRelationshipModel.effective_from.asc()).all()
            return tuple(_relationship_from_row(row) for row in rows)
        finally:
            db.close()


class IECAuthorizationGrantRepository:
    def __init__(self, session_factory=SessionLocal) -> None:
        self.session_factory = session_factory

    def save(self, grant: AuthorizationGrant, *, db: Session | None = None) -> None:
        owns_session = db is None
        db = db or self.session_factory()
        try:
            parent_profile = db.query(IECInstitutionalProfileModel).filter(
                IECInstitutionalProfileModel.workspace_id == grant.workspace_id,
                IECInstitutionalProfileModel.institutional_profile_id == grant.institutional_profile_id,
            ).first()
            if parent_profile is None:
                raise ContractValidationError("institutional profile not found in requested workspace")
            if parent_profile.lifecycle_status != "ACTIVE":
                raise ContractValidationError("authorization grants cannot be changed under a retired institution")
            row = db.get(IECAuthorizationGrantModel, grant.grant_id)
            if row is not None and (
                row.workspace_id != grant.workspace_id
                or row.institutional_profile_id != grant.institutional_profile_id
            ):
                raise ContractValidationError("grant identity cannot be rebound to another scope")
            values = {
                "workspace_id": grant.workspace_id,
                "institutional_profile_id": grant.institutional_profile_id,
                "source_node_ids_json": list(grant.source_node_ids),
                "psc_ids_json": list(grant.psc_ids),
                "operations_json": list(grant.operations),
                "evidence_families_json": list(grant.evidence_families),
                "record_types_json": list(grant.record_types),
                "fields_json": list(grant.fields),
                "source_metric_keys_json": list(grant.source_metric_keys),
                "authorized_scope_json": _jsonable(grant.authorized_scope),
                "authorized_time_scope_json": _jsonable(grant.authorized_time_scope),
                "secret_reference": grant.secret_reference,
                "credential_reference": grant.credential_reference,
                "authorization_scope_ref": grant.authorization_scope_ref,
                "read_only": grant.read_only,
                "state": grant.state,
                "effective_from": grant.effective_from,
                "expires_at": grant.expires_at,
                "revoked_at": grant.revoked_at,
                "license_reference": grant.license_reference,
                "license_state": grant.license_state,
                "granted_by": grant.granted_by,
                "consent_reference": grant.consent_reference,
                "metadata_json": _jsonable(grant.metadata),
                "updated_at": datetime.now(timezone.utc),
            }
            if row is None:
                row = IECAuthorizationGrantModel(grant_id=grant.grant_id, created_at=datetime.now(timezone.utc), **values)
                db.add(row)
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            db.flush()
            if owns_session:
                db.commit()
        except Exception:
            if owns_session:
                db.rollback()
            raise
        finally:
            if owns_session:
                db.close()

    def get(self, workspace_id: int, profile_id: str, grant_id: str) -> AuthorizationGrant | None:
        db = self.session_factory()
        try:
            row = db.query(IECAuthorizationGrantModel).filter(
                IECAuthorizationGrantModel.workspace_id == workspace_id,
                IECAuthorizationGrantModel.institutional_profile_id == profile_id,
                IECAuthorizationGrantModel.grant_id == grant_id,
            ).first()
            return _grant_from_row(row) if row else None
        finally:
            db.close()

    def list(self, workspace_id: int, profile_id: str) -> tuple[AuthorizationGrant, ...]:
        db = self.session_factory()
        try:
            rows = db.query(IECAuthorizationGrantModel).filter(
                IECAuthorizationGrantModel.workspace_id == workspace_id,
                IECAuthorizationGrantModel.institutional_profile_id == profile_id,
            ).order_by(IECAuthorizationGrantModel.created_at.asc()).all()
            return tuple(_grant_from_row(row) for row in rows)
        finally:
            db.close()


def _grant_from_row(row: IECAuthorizationGrantModel) -> AuthorizationGrant:
    time_payload = dict(row.authorized_time_scope_json or {})
    return AuthorizationGrant(
        grant_id=row.grant_id,
        workspace_id=row.workspace_id,
        institutional_profile_id=row.institutional_profile_id,
        source_node_ids=tuple(row.source_node_ids_json or ()),
        psc_ids=tuple(row.psc_ids_json or ()),
        operations=tuple(row.operations_json or ()),
        evidence_families=tuple(row.evidence_families_json or ()),
        record_types=tuple(row.record_types_json or ()),
        fields=tuple(row.fields_json or ()),
        source_metric_keys=tuple(row.source_metric_keys_json or ()),
        authorized_scope=dict(row.authorized_scope_json or {}),
        authorized_time_scope=TimeScope(
            start=_datetime(time_payload.get("start")),
            end=_datetime(time_payload.get("end")),
            as_of=_datetime(time_payload.get("as_of")),
        ),
        secret_reference=row.secret_reference,
        credential_reference=row.credential_reference,
        authorization_scope_ref=row.authorization_scope_ref,
        read_only=bool(row.read_only),
        state=row.state,
        effective_from=_utc(row.effective_from),
        expires_at=_utc(row.expires_at),
        revoked_at=_utc(row.revoked_at),
        license_reference=row.license_reference,
        license_state=row.license_state,
        granted_by=row.granted_by,
        consent_reference=row.consent_reference,
        metadata=dict(row.metadata_json or {}),
    )


class IECRecordRepository:
    """Persistence for sanitized connection events and coverage snapshots."""

    def __init__(self, session_factory=SessionLocal) -> None:
        self.session_factory = session_factory

    def add_event(self, event: ConnectionEvent) -> None:
        """Persist a lifecycle event and its delivery intents atomically.

        Audit delivery is always enqueued. Temporal Trust delivery is enqueued
        only when an upstream caller explicitly sets temporal_forward=True and
        supplies materiality plus a dependency key; IEC never guesses event
        materiality from an event name.
        """
        db = self.session_factory()
        try:
            row = db.get(IECConnectionEventModel, event.event_id)
            if row is None:
                row = IECConnectionEventModel(
                    event_id=event.event_id,
                    workspace_id=event.workspace_id,
                    institutional_profile_id=event.institutional_profile_id,
                    event_type=event.event_type,
                    occurred_at=event.occurred_at,
                    actor_type=event.actor_type,
                    actor_ref=event.actor_ref,
                    source_node_id=event.source_node_id,
                    psc_id=event.psc_id,
                    connection_id=event.connection_id,
                    authorization_grant_ref=event.authorization_grant_ref,
                    before_state_json=_jsonable(event.before_state),
                    after_state_json=_jsonable(event.after_state),
                    reason=event.reason,
                    correlation_id=event.correlation_id,
                    metadata_json=_jsonable(event.metadata),
                )
                db.add(row)
                db.flush()
            elif (
                row.workspace_id != event.workspace_id
                or row.institutional_profile_id != event.institutional_profile_id
            ):
                raise ContractValidationError("event identity cannot be rebound across workspace/profile scope")

            metadata = dict(event.metadata or {})
            destinations = ["AUDIT"]
            if metadata.get("temporal_forward") is True:
                materiality = str(metadata.get("temporal_materiality") or "").strip().upper()
                dependency_key = str(metadata.get("temporal_dependency_key") or "").strip()
                if materiality not in {"MATERIAL", "NON_MATERIAL", "UNKNOWN"} or not dependency_key:
                    raise ContractValidationError(
                        "temporal event forwarding requires explicit temporal_materiality and temporal_dependency_key"
                    )
                destinations.append("TEMPORAL_TRUST")

            for destination in destinations:
                delivery_id = f"{event.event_id}:{destination}"
                existing_delivery = db.query(IECEventDeliveryOutboxModel).filter(
                    IECEventDeliveryOutboxModel.event_id == event.event_id,
                    IECEventDeliveryOutboxModel.destination == destination,
                ).first()
                if existing_delivery is None:
                    db.add(IECEventDeliveryOutboxModel(
                        delivery_id=delivery_id,
                        event_id=event.event_id,
                        workspace_id=event.workspace_id,
                        institutional_profile_id=event.institutional_profile_id,
                        destination=destination,
                        status="PENDING",
                        attempts=0,
                        created_at=event.occurred_at,
                        updated_at=event.occurred_at,
                    ))
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def list_events(self, workspace_id: int, profile_id: str, limit: int = 100) -> tuple[dict[str, Any], ...]:
        db = self.session_factory()
        try:
            rows = db.query(IECConnectionEventModel).filter(
                IECConnectionEventModel.workspace_id == workspace_id,
                IECConnectionEventModel.institutional_profile_id == profile_id,
            ).order_by(IECConnectionEventModel.occurred_at.desc()).limit(max(1, min(int(limit), 500))).all()
            return tuple({
                "event_id": row.event_id,
                "workspace_id": row.workspace_id,
                "institutional_profile_id": row.institutional_profile_id,
                "event_type": row.event_type,
                "occurred_at": _utc(row.occurred_at).isoformat(),
                "actor_type": row.actor_type,
                "actor_ref": row.actor_ref,
                "source_node_id": row.source_node_id,
                "psc_id": row.psc_id,
                "connection_id": row.connection_id,
                "authorization_grant_ref": row.authorization_grant_ref,
                "before_state": dict(row.before_state_json or {}),
                "after_state": dict(row.after_state_json or {}),
                "reason": row.reason,
                "correlation_id": row.correlation_id,
                "metadata": dict(row.metadata_json or {}),
            } for row in rows)
        finally:
            db.close()

    def save_coverage(self, snapshot: CoverageSnapshot) -> None:
        db = self.session_factory()
        try:
            row = db.get(IECCoverageSnapshotModel, snapshot.snapshot_id)
            values = {
                "workspace_id": snapshot.workspace_id,
                "institutional_profile_id": snapshot.institutional_profile_id,
                "request_id": snapshot.request_id,
                "run_id": snapshot.run_id,
                "scope_json": _jsonable(snapshot.scope),
                "time_scope_json": _jsonable(snapshot.time_scope),
                "items_json": _jsonable(snapshot.items),
                "computed_at": snapshot.computed_at,
                "version": snapshot.version,
                "metadata_json": _jsonable(snapshot.metadata),
            }
            if row is not None and (row.workspace_id != snapshot.workspace_id or row.institutional_profile_id != snapshot.institutional_profile_id):
                raise ContractValidationError("coverage snapshot id cannot be rebound to another scope")
            if row is None:
                db.add(IECCoverageSnapshotModel(snapshot_id=snapshot.snapshot_id, **values))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


__all__ = ["SQLAlchemyTopologyRepository", "IECAuthorizationGrantRepository", "IECRecordRepository"]
