"""IEC institutional profile, topology, authorization, and acquisition API.

The control-plane operations do not acquire evidence. General institutional
claim acquisition is exposed through a separate fail-closed route requiring an
explicit runtime activation flag and server-approved UCS mapping bindings. The
legacy claim-acquisition route remains separately guarded for synthetic staging.
"""
from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import text

from app.api.workspace_rls_scope import with_workspace_rls_context
from dataclasses import asdict, is_dataclass, replace
from datetime import datetime, timezone
from enum import Enum
import ipaddress
from uuid import uuid4
from typing import Any, Literal
from types import SimpleNamespace
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request as FastAPIRequest
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.authorization_v2_deps import (
    require_v2_capability_and_optional_entitlement,
    require_v2_capability,
    require_v2_optional_mapped_entitlement,
    get_v2_workspace_authorization,
)
from app.services.authorization_v2.capabilities import EVIDENCE_ACQUISITION_READ, EVIDENCE_ACQUISITION_MANAGE
from app.services.entitlements_v2.usage import (
    commit_quota_reservation,
    reserve_quota,
)
from app.services.entitlements_v2.contracts import EntitlementError
from app.api.deps import (
    get_current_user,
    require_workspace_member as _check_workspace_member,
    require_workspace_operator_or_owner as _check_workspace_operator,
)
from app.core.db import SessionLocal, get_db
from app.core.config import settings
from app.models.user import User
from app.services.provider_source_context import provider_source_context_service
from app.services.provider_source_context.models.domain import (
    AuthorityPosture,
    ProviderCapability,
    ScopeDefinition,
    SourceIdentity as PSCSourceIdentity,
    SourceProvenance,
)
from app.services.provider_source_context.models.enums import (
    CapabilityState,
    ProvenanceStatus,
    SourceAuthorityBasis,
    SourceRole,
)
from app.services.institutional_evidence_connectivity.contracts.authorization import AuthorizationGrant
from app.services.institutional_evidence_connectivity.contracts.common import ContractValidationError
from app.services.institutional_evidence_connectivity.contracts.events import ConnectionEvent
from app.services.institutional_evidence_connectivity.contracts.request import TimeScope
from app.services.institutional_evidence_connectivity.contracts.topology import (
    InstitutionalProfile,
    SourceNode,
    SourceRelationship,
)
from app.services.institutional_evidence_connectivity.persistence import (
    IECAuthorizationGrantRepository,
    IECRecordRepository,
    SQLAlchemyTopologyRepository,
)
from app.services.institutional_evidence_connectivity.services.psc_adapter import (
    family_scoped_metric_declarations,
    source_node_from_psc,
)
from app.services.institutional_evidence_connectivity.contracts.source_environment import normalize_source_environment
from app.services.institutional_evidence_connectivity.integrations.institutional_api import (
    InstitutionalApiContractError,
    local_ui_fixture_request_scope,
    local_ui_http_api_request_scope,
    build_workspace_capability_selection,
    check_health,
    discover_capabilities,
    discover_institutional_system_catalog,
    inspect_capability_snapshot,
    normalize_base_url,
    validate_relative_path,
)
from app.services.institutional_evidence_connectivity.institutional_system_repository import (
    institutional_system_repository,
)
from app.services.institutional_evidence_connectivity.general_acquisition_policy import (
    GeneralAcquisitionPolicyError,
    validate_source_native_grant_payload,
)
from app.models.institutional_evidence_connectivity import IECInstitutionalSystemConnectionModel
from sqlalchemy.exc import IntegrityError

topology_repository = SQLAlchemyTopologyRepository()
grant_repository = IECAuthorizationGrantRepository()
record_repository = IECRecordRepository()


def _require_workspace_member(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    _check_workspace_member(workspace_id, current_user, db)


def _require_workspace_operator(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    _check_workspace_operator(workspace_id, current_user, db)


_IEC_PAGE_ACCESS = require_v2_capability_and_optional_entitlement(
    EVIDENCE_ACQUISITION_READ, "feature.evidence.acquisition.institutional_connectivity.access"
)
_IEC_MANAGE = require_v2_capability(EVIDENCE_ACQUISITION_MANAGE)

# Fine-grained commercial checks for durable IEC control-plane operations.
# Router-level workspace membership, IEC page access and capability checks
# remain independently mandatory.
_IEC_INSTITUTION_REGISTER = require_v2_optional_mapped_entitlement(
    "feature.iec.institution.register", "operation", "iec.institutional_profile.create"
)
_IEC_SOURCE_TOPOLOGY_MANAGE = require_v2_optional_mapped_entitlement(
    "feature.iec.source_topology.manage", "operation", "iec.source_node.attach"
)
_IEC_RELATIONSHIPS_MANAGE = require_v2_optional_mapped_entitlement(
    "feature.iec.relationships.manage", "operation", "iec.source_relationship.manage"
)
_IEC_AUTHORIZATION_GRANTS_MANAGE = require_v2_optional_mapped_entitlement(
    "feature.iec.authorization_grants.manage", "operation", "iec.authorization_grant.manage"
)
_IEC_INTERNAL_SYSTEMS_REGISTER = require_v2_optional_mapped_entitlement(
    "feature.iec.internal_systems.register", "operation", "iec.institutional_system.register"
)
_IEC_PROVIDER_CONNECTORS = require_v2_optional_mapped_entitlement(
    "feature.iec.provider_connectors",
    "operation",
    "iec.provider_connector.attach",
)
_IEC_MULTI_INSTITUTION = require_v2_optional_mapped_entitlement(
    "feature.iec.multi_institution",
    "operation",
    "iec.institutional_profile.register.additional",
)


def _require_multi_institution_if_needed(
    workspace_id: int,
    access: Any = Depends(get_v2_workspace_authorization),
    db: Session = Depends(get_db),
) -> Any:
    """Require the multi-institution feature only for the second active profile.

    The first profile is the baseline IEC registration capability. Subsequent
    active profiles require the explicit multi-institution entitlement; quota
    capacity remains a separate control and is still enforced transactionally.
    """
    if not bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False)):
        return access
    active_count = db.execute(
        text(
            "SELECT count(*) FROM public.iec_institutional_profiles "
            "WHERE workspace_id = :workspace_id AND lifecycle_status = 'ACTIVE'"
        ),
        {"workspace_id": int(workspace_id)},
    ).scalar()
    if int(active_count or 0) >= 1:
        return _IEC_MULTI_INSTITUTION(access, db)
    return access
_IEC_AUDIT_READ = require_v2_optional_mapped_entitlement(
    "feature.iec.audit.read", "operation", "iec.audit.events.read"
)

# Every endpoint is authenticated, workspace-scoped and commercially gated.
router = APIRouter(
    prefix="/workspaces/{workspace_id}/institutional-evidence-connectivity",
    tags=["Institutional Evidence Connectivity"],
    dependencies=[Depends(_require_workspace_member), Depends(_IEC_PAGE_ACCESS)],
)


class InstitutionalProfileCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    legal_name: str = Field(min_length=1, max_length=512)
    institution_type: str = Field(min_length=1, max_length=128)
    jurisdiction: str | None = Field(default=None, max_length=128)
    operating_model: str | None = Field(default=None, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SourceNodeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    psc_id: str = Field(min_length=1, max_length=128)
    source_label: str | None = Field(default=None, max_length=512)
    source_category: str | None = Field(default=None, max_length=128)
    parent_source_node_id: str | None = Field(default=None, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SourceRelationshipCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_node_id: str = Field(min_length=1, max_length=128)
    related_source_node_id: str = Field(min_length=1, max_length=128)
    relationship_type: str = Field(min_length=1, max_length=128)
    effective_from: datetime | None = None
    effective_to: datetime | None = None
    evidence_refs: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AuthorizationGrantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_node_ids: list[str] = Field(default_factory=list)
    psc_ids: list[str] = Field(default_factory=list)
    operations: list[str] = Field(min_length=1)
    evidence_families: list[str] = Field(min_length=1)
    record_types: list[str] = Field(default_factory=list)
    fields: list[str] = Field(default_factory=list)
    source_metric_keys: list[str] = Field(default_factory=list)
    authorized_scope: dict[str, Any] = Field(default_factory=dict)
    authorized_time_scope: dict[str, datetime | None] = Field(default_factory=dict)
    authorization_scope_ref: str | None = Field(default=None, max_length=255)
    secret_reference: str | None = Field(default=None, max_length=512)
    credential_reference: str | None = Field(default=None, max_length=512)
    expires_at: datetime | None = None
    license_reference: str | None = Field(default=None, max_length=512)
    license_state: str = Field(default="UNKNOWN", max_length=64)
    consent_reference: str | None = Field(default=None, max_length=512)
    metadata: dict[str, Any] = Field(default_factory=dict)


class GrantRevokeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=2000)


class LifecycleTransitionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=3, max_length=2000)


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return _jsonable(asdict(value))
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set, frozenset)):
        return [_jsonable(v) for v in value]
    return value


def _release_db(db: Session) -> None:
    try:
        db.close()
    except SQLAlchemyError:
        try:
            db.invalidate()
        except Exception:
            pass
        try:
            db.close()
        except Exception:
            pass


def _authorized_and_release(
    workspace_id: int,
    db: Session,
    current_user: User,
    *,
    operator: bool = False,
) -> None:
    if operator:
        _check_workspace_operator(workspace_id, current_user, db)
    else:
        _check_workspace_member(workspace_id, current_user, db)
    _release_db(db)


def _persist_iec_capacity_operation(
    *,
    workspace_id: int,
    actor_user_id: int,
    capacities: tuple[tuple[str, str, str], ...],
    persist,
):
    """Persist IEC capacity resources and quota settlements atomically.

    This helper runs only inside routes decorated with ``with_workspace_rls_context``.
    The fresh SessionLocal session inherits that already-verified RLS identity via
    the database session hook. It does not authenticate or broaden workspace scope.
    ``capacities`` entries are (quota_key, operation_key, operation_reference).
    """
    entitlements_enabled = bool(getattr(settings, "TTL_ENTITLEMENTS_V2_ENABLED", False))
    metering_enabled = bool(getattr(settings, "TTL_USAGE_METERING_V2_ENABLED", False))
    if not entitlements_enabled and not metering_enabled:
        return persist(None)
    if not (entitlements_enabled and metering_enabled):
        raise HTTPException(
            status_code=503,
            detail={
                "code": "iec_capacity_metering_configuration_invalid",
                "message": "IEC capacity metering requires both Entitlements V2 and Usage Metering V2 to be enabled.",
            },
        )

    operation_time = datetime.now(timezone.utc)
    db = SessionLocal()
    try:
        reservations: list[tuple[str, str]] = []
        # Keep a deterministic lock acquisition order when one IEC operation
        # consumes more than one independent capacity quota.
        for quota_key, operation_key, operation_reference in sorted(capacities):
            reservation = reserve_quota(
                db,
                workspace_id=int(workspace_id),
                quota_key=quota_key,
                requested_quantity=1,
                idempotency_key=f"{operation_key}:{operation_reference}",
                operation_key=operation_key,
                operation_reference=operation_reference,
                actor_user_id=int(actor_user_id),
                effective_at=operation_time,
            )
            reservations.append((quota_key, str(reservation["usage_reservation_id"])))

        result = persist(db)
        for quota_key, reservation_id in reservations:
            commit_quota_reservation(
                db,
                workspace_id=int(workspace_id),
                reservation_id=reservation_id,
                committed_quantity=1,
                actor_user_id=int(actor_user_id),
                occurred_at=operation_time,
                usage_occurred_at=operation_time,
            )
        db.commit()
        return result
    except EntitlementError as exc:
        db.rollback()
        raise HTTPException(
            status_code=exc.http_status,
            detail={"code": exc.code, "message": exc.message},
        ) from exc
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def _profile_or_404(workspace_id: int, profile_id: str) -> InstitutionalProfile:
    profile = topology_repository.get_profile(workspace_id, profile_id)
    if profile is None:
        raise HTTPException(status_code=404, detail="Institutional profile not found in this workspace")
    return profile


def _require_active_profile(workspace_id: int, profile_id: str) -> InstitutionalProfile:
    profile = _profile_or_404(workspace_id, profile_id)
    if profile.lifecycle_status != "ACTIVE":
        raise HTTPException(status_code=409, detail="Institutional profile is retired; topology and system operations are read-only.")
    return profile


def _refresh_institutional_source_environment(
    *, workspace_id: int, profile_id: str, source_node_id: str,
    configured_environment: str, observed_at: datetime,
) -> str:
    """Mirror persisted connection environment into its topology node.

    Metadata-only refresh: no evidence acquisition, new PSC or verification state.
    """
    node = topology_repository.get_node(workspace_id, profile_id, source_node_id)
    if node is None:
        raise HTTPException(status_code=409, detail="Institutional connection has no matching source topology node")
    canonical_environment, original_label = normalize_source_environment(configured_environment)
    metadata = {
        **node.metadata,
        "source_kind": "INSTITUTIONAL_SYSTEM",
        "institutional_source_environment": canonical_environment,
        "institutional_source_environment_label": original_label,
        "source_environment_classification_version": "1.0",
    }
    topology_repository.put_node(replace(node, metadata=metadata, updated_at=observed_at))
    return canonical_environment


def _record_event(
    *, workspace_id: int, profile_id: str, event_type: str, actor_id: str,
    reason: str, source_node_id: str | None = None, psc_id: str | None = None,
    connection_id: str | None = None, grant_id: str | None = None,
    before_state: dict[str, Any] | None = None, after_state: dict[str, Any] | None = None,
) -> None:
    event = ConnectionEvent(
        event_id=f"iec-event:{uuid4().hex}",
        workspace_id=workspace_id,
        institutional_profile_id=profile_id,
        event_type=event_type,
        occurred_at=datetime.now(timezone.utc),
        actor_type="USER",
        actor_ref=str(actor_id),
        source_node_id=source_node_id,
        psc_id=psc_id,
        connection_id=connection_id,
        authorization_grant_ref=grant_id,
        before_state=before_state or {},
        after_state=after_state or {},
        reason=reason,
    )
    record_repository.add_event(event)


@router.get("/profiles", summary="List IEC institutional profiles")
@with_workspace_rls_context
def list_profiles(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user)
    return {
        "workspace_id": workspace_id,
        "profiles": [_jsonable(p) for p in topology_repository.list_profiles(workspace_id)],
    }


@router.post("/profiles", status_code=201, summary="Create an IEC institutional profile", dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE), Depends(_IEC_INSTITUTION_REGISTER), Depends(_require_multi_institution_if_needed)])
@with_workspace_rls_context
def create_profile(
    workspace_id: int,
    request: InstitutionalProfileCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    try:
        now = datetime.now(timezone.utc)
        profile = InstitutionalProfile(
            institutional_profile_id=f"institution:{uuid4().hex}",
            workspace_id=workspace_id,
            legal_name=request.legal_name.strip(),
            institution_type=request.institution_type.strip().upper(),
            jurisdiction=request.jurisdiction.strip() if request.jurisdiction else None,
            operating_model=request.operating_model.strip() if request.operating_model else None,
            metadata=request.metadata,
            created_at=now,
            updated_at=now,
        )
        _persist_iec_capacity_operation(
            workspace_id=workspace_id,
            actor_user_id=int(current_user.id),
            capacities=((
                "quota.iec.institutions",
                "iec.institutional_profile.create",
                profile.institutional_profile_id,
            ),),
            persist=lambda operation_db: topology_repository.put_profile(
                profile, **({"db": operation_db} if operation_db is not None else {})
            ),
        )
        _record_event(
            workspace_id=workspace_id, profile_id=profile.institutional_profile_id,
            event_type="INSTITUTIONAL_PROFILE_CREATED", actor_id=str(current_user.id),
            reason="Institutional profile created through the IEC control plane.",
            after_state={"legal_name": profile.legal_name, "institution_type": profile.institution_type},
        )
        return _jsonable(profile)
    except ContractValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/profiles/{profile_id}/retire",
    summary="Retire an IEC institutional profile without deleting its history",
    dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE)],
)
@with_workspace_rls_context
def retire_institutional_profile(
    workspace_id: int,
    profile_id: str,
    request: LifecycleTransitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    _require_active_profile(workspace_id, profile_id)
    try:
        retired = topology_repository.retire_profile(
            workspace_id,
            profile_id,
            retired_by=str(current_user.id),
            reason=request.reason,
            retired_at=datetime.now(timezone.utc),
        )
    except ContractValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if retired is None:
        raise HTTPException(status_code=404, detail="Institutional profile not found in this workspace")
    # The database transition trigger creates the canonical IEC event and AUDIT
    # outbox intent atomically. Do not call _record_event() here: that would
    # create a duplicate lifecycle event.
    return {"profile": _jsonable(retired), "retired": True, "history_retained": True}


@router.get("/profiles/{profile_id}", summary="Get an IEC institutional profile and source topology")
@with_workspace_rls_context
def get_profile_topology(
    workspace_id: int,
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user)
    profile = _profile_or_404(workspace_id, profile_id)
    try:
        nodes, relationships = InstitutionalTopologyView(topology_repository).get(workspace_id, profile_id)
        return {
            "profile": _jsonable(profile),
            "source_nodes": [_jsonable(node) for node in nodes],
            "relationships": [_jsonable(rel) for rel in relationships],
            "acquisition_enabled": False,
            "acquisition_disabled_reason": "Request-scoped existing-engine and UEA/Registry registration bindings are not yet enabled.",
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class InstitutionalTopologyView:
    """Thin request-time view over the canonical durable repository."""
    def __init__(self, repository: SQLAlchemyTopologyRepository) -> None:
        self.repository = repository

    def get(self, workspace_id: int, profile_id: str):
        if self.repository.get_profile(workspace_id, profile_id) is None:
            raise KeyError("Institutional profile not found in this workspace")
        return (
            self.repository.list_nodes(workspace_id, profile_id),
            self.repository.list_relationships(workspace_id, profile_id),
        )


@router.post("/profiles/{profile_id}/sources", status_code=201, summary="Attach an existing PSC to an institutional profile", dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE), Depends(_IEC_SOURCE_TOPOLOGY_MANAGE), Depends(_IEC_PROVIDER_CONNECTORS)])
@with_workspace_rls_context
def attach_source(
    workspace_id: int,
    profile_id: str,
    request: SourceNodeCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    _require_active_profile(workspace_id, profile_id)
    try:
        psc = provider_source_context_service.get(workspace_id=workspace_id, psc_id=request.psc_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="PSC not found in this workspace") from exc
    try:
        node = source_node_from_psc(psc, institutional_profile_id=profile_id)
        node = SourceNode(
            source_node_id=node.source_node_id,
            workspace_id=workspace_id,
            institutional_profile_id=profile_id,
            psc_id=node.psc_id,
            source_label=(request.source_label or node.source_label).strip(),
            source_category=(request.source_category or node.source_category).strip().upper(),
            connection_id=node.connection_id,
            parent_source_node_id=request.parent_source_node_id,
            state=node.state,
            metadata={**node.metadata, **request.metadata},
            created_at=node.created_at,
            updated_at=datetime.now(timezone.utc),
        )
        if request.parent_source_node_id and topology_repository.get_node(workspace_id, profile_id, request.parent_source_node_id) is None:
            raise HTTPException(status_code=422, detail="Parent source node does not exist in this profile")
        _persist_iec_capacity_operation(
            workspace_id=workspace_id,
            actor_user_id=int(current_user.id),
            capacities=((
                "quota.iec.provider_sources",
                "iec.source_node.attach",
                node.source_node_id,
            ),),
            persist=lambda operation_db: topology_repository.put_node(
                node, **({"db": operation_db} if operation_db is not None else {})
            ),
        )
        _record_event(
            workspace_id=workspace_id, profile_id=profile_id, event_type="SOURCE_ATTACHED_TO_PROFILE",
            actor_id=str(current_user.id), reason="Existing PSC attached to the IEC institutional topology.",
            source_node_id=node.source_node_id, psc_id=node.psc_id, connection_id=node.connection_id,
            after_state={"source_label": node.source_label, "source_category": node.source_category, "state": node.state},
        )
        return _jsonable(node)
    except ContractValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/profiles/{profile_id}/sources/{source_node_id}/capabilities", summary="Read PSC-declared capabilities for a topology source")
@with_workspace_rls_context
def source_capabilities(
    workspace_id: int,
    profile_id: str,
    source_node_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user)
    _profile_or_404(workspace_id, profile_id)
    node = topology_repository.get_node(workspace_id, profile_id, source_node_id)
    if node is None:
        raise HTTPException(status_code=404, detail="Source node not found in this workspace/profile")
    try:
        capabilities = provider_source_context_service.capabilities(workspace_id=workspace_id, psc_id=node.psc_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="PSC capability context not found") from exc
    return {
        "workspace_id": workspace_id,
        "institutional_profile_id": profile_id,
        "source_node_id": source_node_id,
        "psc_id": node.psc_id,
        "capabilities": [
            {
                "capability_key": item.capability_key,
                "evidence_domain": item.evidence_domain,
                "record_types": list(item.record_types),
                "fields": list(item.fields),
                "acquisition_engines": [str(getattr(value, "value", value)) for value in item.acquisition_engines],
                "supported_operations": list(item.supported_operations),
                "historical_coverage": item.historical_coverage,
                "state": str(getattr(item.state, "value", item.state)),
                "discovered_at": item.discovered_at.isoformat() if item.discovered_at else None,
                "effective_from": item.effective_from.isoformat() if item.effective_from else None,
                "effective_to": item.effective_to.isoformat() if item.effective_to else None,
                "evidence_basis": item.evidence_basis,
                "notes": item.notes,
            }
            for item in capabilities
        ],
        "capability_semantics": "PSC-declared/discovered capability is not proof of current availability or claim sufficiency.",
    }


@router.post("/profiles/{profile_id}/relationships", status_code=201, summary="Record a relationship between existing source nodes", dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE), Depends(_IEC_RELATIONSHIPS_MANAGE)])
@with_workspace_rls_context
def create_relationship(
    workspace_id: int,
    profile_id: str,
    request: SourceRelationshipCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    _require_active_profile(workspace_id, profile_id)
    now = request.effective_from or datetime.now(timezone.utc)
    try:
        relation = SourceRelationship(
            relationship_id=f"iec-rel:{uuid4().hex}",
            workspace_id=workspace_id,
            institutional_profile_id=profile_id,
            source_node_id=request.source_node_id,
            related_source_node_id=request.related_source_node_id,
            relationship_type=request.relationship_type.strip().upper(),
            effective_from=now,
            effective_to=request.effective_to,
            declared_by=str(current_user.id),
            evidence_refs=tuple(request.evidence_refs),
            metadata=request.metadata,
        )
        if topology_repository.get_node(workspace_id, profile_id, relation.source_node_id) is None or topology_repository.get_node(workspace_id, profile_id, relation.related_source_node_id) is None:
            raise HTTPException(status_code=422, detail="Both relationship endpoints must belong to this profile and workspace")
        topology_repository.put_relationship(relation)
        _record_event(
            workspace_id=workspace_id, profile_id=profile_id, event_type="SOURCE_RELATIONSHIP_CREATED",
            actor_id=str(current_user.id), reason="Source relationship recorded in institutional topology.",
            source_node_id=relation.source_node_id,
            after_state={"related_source_node_id": relation.related_source_node_id, "relationship_type": relation.relationship_type},
        )
        return _jsonable(relation)
    except ContractValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/profiles/{profile_id}/authorization-grants", status_code=201, summary="Create a scoped read-only source grant", dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE), Depends(_IEC_AUTHORIZATION_GRANTS_MANAGE)])
@with_workspace_rls_context
def create_authorization_grant(
    workspace_id: int,
    profile_id: str,
    request: AuthorizationGrantCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    _require_active_profile(workspace_id, profile_id)
    for node_id in request.source_node_ids:
        if topology_repository.get_node(workspace_id, profile_id, node_id) is None:
            raise HTTPException(status_code=422, detail=f"Source node is not attached to this profile: {node_id}")
    for psc_id in request.psc_ids:
        if not any(node.psc_id == psc_id for node in topology_repository.list_nodes(workspace_id, profile_id)):
            raise HTTPException(status_code=422, detail=f"PSC is not attached to this profile: {psc_id}")
    time_payload = request.authorized_time_scope or {}
    grant_metadata = dict(request.metadata or {})
    bound_systems = [
        system for system in institutional_system_repository.list(workspace_id, profile_id)
        if system.get("source_node_id") in set(request.source_node_ids)
        or system.get("psc_id") in set(request.psc_ids)
    ]
    # Capability fingerprints are always server-managed. The legacy completed Risk
    # fixture remains backward-compatible; for other institutional sources, wildcard
    # grant flags cannot bypass the explicit v1.1 capability envelope.
    server_managed_keys = {
        "iec_source_capability_snapshot_sha256",
        "iec_source_native_contract_version",
        "iec_source_native_grant_mode",
    }
    if any(key in grant_metadata for key in server_managed_keys):
        raise HTTPException(status_code=422, detail="Source-native capability binding metadata is server-managed; enumerate the authorized capabilities explicitly.")
    if any(
        str(system.get("system_key") or "").strip().casefold() != "ttl-iec-wave16-sample-risk-api"
        for system in bound_systems
    ) and any(key in grant_metadata for key in ("allow_all_record_types", "allow_all_fields", "allow_all_source_metrics")):
        raise HTTPException(status_code=422, detail="Source-native acquisition grants must explicitly enumerate record types, fields, and metric keys.")
    if "ACQUIRE_EVIDENCE" in {str(value).strip().upper() for value in request.operations} and bound_systems:
        unique_systems = {str(system.get("system_connection_id")): system for system in bound_systems}
        if len(unique_systems) != 1:
            raise HTTPException(status_code=422, detail="Create one source-native acquisition grant per institutional system connection so each grant is bound to one capability snapshot.")
        source_system = next(iter(unique_systems.values()))
        # Keep the completed legacy Risk test-source grant workflow backward compatible.
        if str(source_system.get("system_key") or "").strip().casefold() != "ttl-iec-wave16-sample-risk-api":
            if str(source_system.get("state") or "").upper() != "CAPABILITIES_DISCOVERED":
                raise HTTPException(status_code=409, detail="Discover and select the current source capabilities before creating a source-native acquisition grant.")
            try:
                selection = validate_source_native_grant_payload(source_system, {
                    "evidence_families": request.evidence_families,
                    "record_types": request.record_types,
                    "fields": request.fields,
                    "source_metric_keys": request.source_metric_keys,
                })
            except GeneralAcquisitionPolicyError as exc:
                raise HTTPException(status_code=422, detail={
                    "code": "IEC_SOURCE_NATIVE_GRANT_CAPABILITIES_MISMATCH",
                    "message": str(exc),
                }) from exc
            grant_metadata["iec_source_capability_snapshot_sha256"] = selection["capability_snapshot_sha256"]
            grant_metadata["iec_source_native_contract_version"] = "1.0"
            grant_metadata["iec_source_native_grant_mode"] = "EXPLICIT_SELECTED_CAPABILITIES"

    try:
        time_scope = TimeScope(
            start=time_payload.get("start"),
            end=time_payload.get("end"),
            as_of=time_payload.get("as_of"),
        )
        grant = AuthorizationGrant(
            grant_id=f"iec-grant:{uuid4().hex}",
            workspace_id=workspace_id,
            institutional_profile_id=profile_id,
            source_node_ids=tuple(request.source_node_ids),
            psc_ids=tuple(request.psc_ids),
            operations=tuple(request.operations),
            evidence_families=tuple(request.evidence_families),
            record_types=tuple(request.record_types),
            fields=tuple(request.fields),
            source_metric_keys=tuple(request.source_metric_keys),
            authorized_scope=request.authorized_scope,
            authorized_time_scope=time_scope,
            authorization_scope_ref=request.authorization_scope_ref,
            secret_reference=request.secret_reference,
            credential_reference=request.credential_reference,
            expires_at=request.expires_at,
            license_reference=request.license_reference,
            license_state=request.license_state.strip().upper(),
            granted_by=str(current_user.id),
            consent_reference=request.consent_reference,
            metadata=grant_metadata,
        )
        _persist_iec_capacity_operation(
            workspace_id=workspace_id,
            actor_user_id=int(current_user.id),
            capacities=((
                "quota.iec.active_grants",
                "iec.authorization_grant.create",
                grant.grant_id,
            ),),
            persist=lambda operation_db: grant_repository.save(
                grant, **({"db": operation_db} if operation_db is not None else {})
            ),
        )
        _record_event(
            workspace_id=workspace_id, profile_id=profile_id, event_type="AUTHORIZATION_GRANT_CREATED",
            actor_id=str(current_user.id), reason="Scoped read-only source grant created.", grant_id=grant.grant_id,
            after_state={"state": grant.state, "operations": list(grant.operations), "evidence_families": list(grant.evidence_families), "read_only": grant.read_only},
        )
        return _grant_response(grant)
    except ContractValidationError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


def _grant_response(grant: AuthorizationGrant) -> dict[str, Any]:
    return {
        "grant_id": grant.grant_id,
        "workspace_id": grant.workspace_id,
        "institutional_profile_id": grant.institutional_profile_id,
        "source_node_ids": list(grant.source_node_ids),
        "psc_ids": list(grant.psc_ids),
        "operations": list(grant.operations),
        "evidence_families": list(grant.evidence_families),
        "record_types": list(grant.record_types),
        "fields": list(grant.fields),
        "source_metric_keys": list(grant.source_metric_keys),
        "authorized_scope": grant.authorized_scope,
        "authorized_time_scope": _jsonable(grant.authorized_time_scope),
        "authorization_scope_ref": grant.authorization_scope_ref,
        "has_secret_reference": bool(grant.secret_reference),
        "has_credential_reference": bool(grant.credential_reference),
        "expires_at": grant.expires_at.isoformat() if grant.expires_at else None,
        "revoked_at": grant.revoked_at.isoformat() if grant.revoked_at else None,
        "license_state": grant.license_state,
        "granted_by": grant.granted_by,
        "consent_reference": grant.consent_reference,
        "read_only": grant.read_only,
        "state": grant.state,
        "effective_from": grant.effective_from.isoformat(),
        "metadata": grant.metadata,
    }


@router.get("/profiles/{profile_id}/authorization-grants", summary="List grants with secret references redacted", dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE)])
@with_workspace_rls_context
def list_authorization_grants(
    workspace_id: int,
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    _profile_or_404(workspace_id, profile_id)
    return {"grants": [_grant_response(grant) for grant in grant_repository.list(workspace_id, profile_id)]}


@router.post("/profiles/{profile_id}/authorization-grants/{grant_id}/revoke", summary="Revoke a source grant", dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE), Depends(_IEC_AUTHORIZATION_GRANTS_MANAGE)])
@with_workspace_rls_context
def revoke_authorization_grant(
    workspace_id: int,
    profile_id: str,
    grant_id: str,
    request: GrantRevokeRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    _require_active_profile(workspace_id, profile_id)
    grant = grant_repository.get(workspace_id, profile_id, grant_id)
    if grant is None:
        raise HTTPException(status_code=404, detail="Authorization grant not found in this workspace/profile")
    if grant.state.upper() == "REVOKED":
        return _grant_response(grant)
    from dataclasses import replace
    revoked = replace(grant, state="REVOKED", revoked_at=datetime.now(timezone.utc))
    grant_repository.save(revoked)
    _record_event(
        workspace_id=workspace_id, profile_id=profile_id, event_type="AUTHORIZATION_GRANT_REVOKED",
        actor_id=str(current_user.id), reason=request.reason, grant_id=grant_id,
        before_state={"state": grant.state}, after_state={"state": "REVOKED"},
    )
    return _grant_response(revoked)


@router.get("/profiles/{profile_id}/events", summary="List IEC material-change events", dependencies=[Depends(_IEC_AUDIT_READ)])
@with_workspace_rls_context
def list_events(
    workspace_id: int,
    profile_id: str,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user)
    _profile_or_404(workspace_id, profile_id)
    return {"events": list(record_repository.list_events(workspace_id, profile_id, limit=limit))}


__all__ = ["router"]


# ---------------------------------------------------------------------------
# Institutional-owned systems — HTTP(S) JSON API transport
# ---------------------------------------------------------------------------

class InstitutionalSystemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    system_key: str = Field(min_length=2, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]+$")
    system_name: str = Field(min_length=2, max_length=256)
    vendor_name: str = Field(min_length=1, max_length=256)
    source_role: Literal["TRADING", "RISK", "PORTFOLIO", "FINANCIAL", "CUSTODY", "REPORTING", "CONTROL", "TECHNOLOGY", "DILIGENCE"]
    environment: str = Field(default="PRODUCTION", min_length=1, max_length=64)
    base_url: str = Field(min_length=8, max_length=2048)
    health_path: str = Field(default="/health", min_length=1, max_length=512)
    capabilities_path: str = Field(default="/.well-known/ttl-capabilities", min_length=1, max_length=512)
    acquisition_path: str = Field(default="/api/v1/ttl/acquire", min_length=1, max_length=512)
    auth_mode: Literal["NONE", "BEARER_ENV_REF"] = "NONE"
    credential_reference: str | None = Field(default=None, max_length=512)
    expected_schema_version: str | None = Field(default=None, max_length=256)
    evidence_families: list[str] = Field(default_factory=list, max_length=40)
    record_types: list[str] = Field(default_factory=list, max_length=300)
    fields: list[str] = Field(default_factory=list, max_length=300)
    source_metric_keys: list[str] = Field(default_factory=list, max_length=100)
    # If set, the selected system_key is revalidated against this tested parent API catalog.
    parent_system_connection_id: str | None = Field(default=None, max_length=128)


class InstitutionalSystemConfigurationUpdate(BaseModel):
    """Mutable connection settings only; source and PSC identity remain immutable."""
    model_config = ConfigDict(extra="forbid")
    base_url: str | None = Field(default=None, min_length=8, max_length=2048)
    health_path: str | None = Field(default=None, min_length=1, max_length=512)
    capabilities_path: str | None = Field(default=None, min_length=1, max_length=512)
    acquisition_path: str | None = Field(default=None, min_length=1, max_length=512)
    auth_mode: Literal["NONE", "BEARER_ENV_REF"] | None = None
    credential_reference: str | None = Field(default=None, max_length=512)
    expected_schema_version: str | None = Field(default=None, max_length=256)
    retain_schema_pin: bool = Field(default=False)


class InstitutionalSystemTestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=512)


class InstitutionalSystemDiscoverRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str | None = Field(default=None, max_length=512)


class InstitutionalCapabilitySelectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selected_evidence_families: list[str] = Field(default_factory=list, max_length=40)
    reason: str = Field(min_length=3, max_length=512)


def _normalize_declared_tokens(values: list[str], name: str, *, uppercase: bool = False, required: bool = False) -> list[str]:
    cleaned: list[str] = []
    for value in values:
        if not isinstance(value, str) or not value.strip() or len(value.strip()) > 256:
            raise HTTPException(status_code=422, detail=f"{name} must contain non-empty strings of at most 256 characters.")
        item = value.strip().upper() if uppercase else value.strip()
        if item not in cleaned:
            cleaned.append(item)
    if required and not cleaned:
        raise HTTPException(status_code=422, detail=f"At least one {name} value is required.")
    return cleaned


def _institutional_system_model_or_404(workspace_id: int, profile_id: str, connection_id: str):
    row = institutional_system_repository.get_model(workspace_id, profile_id, connection_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Institutional system connection not found in this workspace/profile.")
    return row


def _active_institutional_system_model_or_409(workspace_id: int, profile_id: str, connection_id: str):
    _require_active_profile(workspace_id, profile_id)
    row = _institutional_system_model_or_404(workspace_id, profile_id, connection_id)
    if row.lifecycle_status != "ACTIVE":
        raise HTTPException(status_code=409, detail="Institutional system is decommissioned and retained as read-only history.")
    return row


def _pinned_remote_api_system_id(row: Any) -> str | None:
    """Return the remote API identity pinned by a prior successful discovery.

    `system_key` remains IEC's local source/connection key. A remote API may expose
    a distinct `system_id`; the first valid capability document pins that value in
    the persisted snapshot, and subsequent discovery/inspection must retain it.
    """
    snapshot = getattr(row, "discovered_capabilities_json", None) or {}
    if not isinstance(snapshot, dict):
        raise HTTPException(
            status_code=409,
            detail="Persisted capability snapshot is malformed; inspect or repair it before rediscovery.",
        )
    if not snapshot:
        return None
    remote_id = snapshot.get("system_id")
    if not isinstance(remote_id, str) or not remote_id.strip():
        raise HTTPException(
            status_code=409,
            detail="Persisted capability snapshot has no valid API-declared system_id; review the snapshot before rediscovery.",
        )
    return remote_id.strip()


def _required_remote_api_system_id(row: Any) -> str:
    remote_id = _pinned_remote_api_system_id(row)
    if not remote_id:
        raise HTTPException(
            status_code=409,
            detail="A successful capability discovery is required to pin the API-declared system_id.",
        )
    return remote_id


def _source_role_or_422(value: str) -> SourceRole:
    try:
        return SourceRole(str(value).upper())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail="Unsupported institutional source role.") from exc


# The synthetic Systems Lab is the sole exception to the remote connector's
# HTTPS-only policy. Bind it to exact source identities, schemas, roles, paths,
# TEST environment, the fixed loopback API and the normal local browser origin.
# This is not a production allowlist and must not be generalized to arbitrary URLs.
_LOCAL_IEC_LAB_BASE_URL = "http://127.0.0.1:8877"
_LOCAL_IEC_LAB_UI_ORIGINS = frozenset({"http://localhost:3001", "http://127.0.0.1:3001"})
_LOCAL_IEC_LAB_SOURCE_CONTRACTS = {
    "ttl-iec-lab-identity-api": ("identity-source-v1", "DILIGENCE"),
    "ttl-iec-lab-infrastructure-api": ("infrastructure-source-v1", "TECHNOLOGY"),
    "ttl-iec-lab-financial-api": ("financial-operations-v1", "FINANCIAL"),
    "ttl-iec-lab-trading-api": ("trading-operations-v1", "TRADING"),
    "ttl-iec-wave16-sample-risk-api": ("sample-risk-v1", "RISK"),
    "ttl-iec-lab-governance-api": ("governance-controls-v1", "CONTROL"),
    "ttl-iec-lab-due-diligence-api": ("due-diligence-v1", "DILIGENCE"),
    "ttl-iec-lab-transparency-api": ("transparency-disclosure-v1", "REPORTING"),
    "ttl-iec-lab-integrity-api": ("integrity-controls-v1", "CONTROL"),
    "ttl-iec-lab-compliance-api": ("compliance-operations-v1", "CONTROL"),
    "ttl-iec-lab-reputation-api": ("reputation-cases-v1", "REPORTING"),
    "ttl-iec-lab-portfolio-api": ("portfolio-source-v1", "PORTFOLIO"),
}

def _is_loopback_host(value: Any) -> bool:
    host = str(value or "").strip().lower().rstrip(".")
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False

def _is_local_iec_lab_ui_request(http_request: FastAPIRequest) -> bool:
    """Recognize only the user's normal loopback UI calling the loopback backend."""
    client = getattr(http_request, "client", None)
    client_host = getattr(client, "host", None)
    url = getattr(http_request, "url", None)
    api_host = getattr(url, "hostname", None)
    origin = str(getattr(http_request, "headers", {}).get("origin", "")).strip().rstrip("/")
    return bool(
        _is_loopback_host(client_host)
        and _is_loopback_host(api_host)
        and origin in _LOCAL_IEC_LAB_UI_ORIGINS
    )

def _is_exact_local_iec_lab_payload(payload: Any) -> bool:
    key = str(getattr(payload, "system_key", "") or "").strip()
    contract = _LOCAL_IEC_LAB_SOURCE_CONTRACTS.get(key)
    if contract is None:
        return False
    schema, role = contract
    return bool(
        str(getattr(payload, "expected_schema_version", "") or "").strip() == schema
        and str(getattr(payload, "source_role", "") or "").strip().upper() == role
        and str(getattr(payload, "environment", "") or "").strip().upper() == "TEST"
        and str(getattr(payload, "base_url", "") or "").strip().rstrip("/") == _LOCAL_IEC_LAB_BASE_URL
        and str(getattr(payload, "health_path", "") or "").strip() == "/health"
        and str(getattr(payload, "capabilities_path", "") or "").strip() == f"/api/v1/systems/{key}/capabilities"
        and str(getattr(payload, "acquisition_path", "") or "").strip() == f"/api/v1/systems/{key}/acquisitions"
        and str(getattr(payload, "auth_mode", "") or "").strip().upper() == "NONE"
        and not str(getattr(payload, "credential_reference", "") or "").strip()
    )

def _is_exact_local_iec_lab_connection(row: Any, http_request: FastAPIRequest) -> bool:
    """Match a persisted TEST fixture without trusting caller-supplied connection IDs."""
    if not _is_local_iec_lab_ui_request(http_request):
        return False
    key = str(getattr(row, "system_key", "") or "").strip()
    contract = _LOCAL_IEC_LAB_SOURCE_CONTRACTS.get(key)
    if contract is None:
        return False
    schema, role = contract
    return bool(
        str(getattr(row, "expected_schema_version", "") or "").strip() == schema
        and str(getattr(row, "source_role", "") or "").strip().upper() == role
        and str(getattr(row, "environment", "") or "").strip().upper() == "TEST"
        and str(getattr(row, "base_url", "") or "").strip().rstrip("/") == _LOCAL_IEC_LAB_BASE_URL
        and str(getattr(row, "health_path", "") or "").strip() == "/health"
        and str(getattr(row, "capabilities_path", "") or "").strip() == f"/api/v1/systems/{key}/capabilities"
        and str(getattr(row, "acquisition_path", "") or "").strip() == f"/api/v1/systems/{key}/acquisitions"
        and str(getattr(row, "auth_mode", "") or "").strip().upper() == "NONE"
        and not str(getattr(row, "credential_reference", "") or "").strip()
    )


def _is_local_ui_test_http_payload(payload: Any, http_request: FastAPIRequest) -> bool:
    """Authorize request-scoped loopback HTTP transport, not a source identity."""
    if not _is_local_iec_lab_ui_request(http_request):
        return False
    base_url = str(getattr(payload, "base_url", "") or "").strip()
    try:
        parsed = urlsplit(base_url)
    except ValueError:
        return False
    return bool(
        parsed.scheme.lower() == "http"
        and _is_loopback_host(parsed.hostname)
        and str(getattr(payload, "environment", "") or "").strip().upper() == "TEST"
        and str(getattr(payload, "auth_mode", "") or "").strip().upper() == "NONE"
        and not str(getattr(payload, "credential_reference", "") or "").strip()
    )


def _is_local_ui_test_http_connection(row: Any, http_request: FastAPIRequest) -> bool:
    """Match a persisted local HTTP TEST endpoint; deployment allowlist is checked separately."""
    return _is_local_ui_test_http_payload(row, http_request)


def _json_api_transport_type(base_url: str) -> str:
    return "HTTP_JSON_API" if str(base_url or "").strip().lower().startswith("http://") else "HTTPS_JSON_API"


def _discover_parent_child_catalog(
    *, workspace_id: int, profile_id: str, profile: InstitutionalProfile,
    parent_row: Any, http_request: FastAPIRequest,
) -> dict[str, Any]:
    """Read and owner-filter children declared by a tested parent API.

    A child is shown only when its catalog entry names this institutional parent
    (institution_name) or explicitly points at the parent's pinned remote identity.
    The legacy Wave 17B catalog is never used as a fallback for this operation.
    """
    if not getattr(parent_row, "last_test_at", None) or str(getattr(parent_row, "state", "")).upper() not in {"HEALTHY", "CAPABILITIES_DISCOVERED"}:
        raise HTTPException(status_code=409, detail="Run a successful connection test on the selected parent API before discovering its child APIs.")
    parent_snapshot = getattr(parent_row, "discovered_capabilities_json", None) or {}
    parent_remote_id = str(parent_snapshot.get("system_id") or "").strip() if isinstance(parent_snapshot, dict) else ""
    parent_identity_values = {
        str(getattr(parent_row, "system_key", "") or "").strip().casefold(),
        parent_remote_id.casefold(),
    }
    try:
        with local_ui_http_api_request_scope(
            enabled=bool(http_request and _is_local_ui_test_http_connection(parent_row, http_request))
        ):
            catalog = discover_institutional_system_catalog(
                parent_row.base_url,
                auth_mode=parent_row.auth_mode,
                credential_reference=parent_row.credential_reference,
                catalog_path="/api/v1/systems",
                expected_institution_name=profile.legal_name,
                parent_identity_values=tuple(parent_identity_values),
            )
    except InstitutionalApiContractError as exc:
        raise HTTPException(status_code=422, detail=f"Parent API catalog discovery failed: {exc}") from exc

    profile_name = str(profile.legal_name or "").strip().casefold()
    catalog_owner = str(catalog.get("institution_name") or "").strip().casefold()
    root_parent_id = str(catalog.get("parent_system_id") or "").strip().casefold()
    owner_matches: list[dict[str, Any]] = []
    for candidate in catalog.get("systems", []):
        declared_owner = str(candidate.get("institution_name") or "").strip().casefold()
        declared_parent = str(candidate.get("parent_system_id") or "").strip().casefold()
        belongs_to_profile = bool(
            (declared_owner and declared_owner == profile_name)
            or (catalog_owner and catalog_owner == profile_name and not declared_owner)
        )
        explicitly_belongs_to_parent = bool(declared_parent and declared_parent in parent_identity_values) or bool(
            root_parent_id and root_parent_id in parent_identity_values
        )
        if belongs_to_profile or explicitly_belongs_to_parent:
            owner_matches.append(candidate)

    if not owner_matches:
        raise HTTPException(
            status_code=422,
            detail=(
                "The selected parent API did not declare child systems owned by this institutional profile. "
                "No sample-lab fallback was used, and no source was registered."
            ),
        )

    existing_systems = institutional_system_repository.list(workspace_id, profile_id)
    normalized_parent_url = str(parent_row.base_url or "").strip().rstrip("/").casefold()
    output: list[dict[str, Any]] = []
    for candidate in owner_matches:
        candidate_key = str(candidate["system_key"])
        existing = None
        for system in existing_systems:
            system_snapshot = system.get("discovered_capabilities") if isinstance(system.get("discovered_capabilities"), dict) else {}
            system_url = str(system.get("base_url") or "").strip().rstrip("/").casefold()
            remote_key = str(system_snapshot.get("system_id") or "").strip()
            if system_url == normalized_parent_url and (
                str(system.get("system_key") or "").strip().casefold() == candidate_key.casefold()
                or remote_key.casefold() == candidate_key.casefold()
            ):
                existing = system
                break
        output.append({
            **candidate,
            "already_registered": existing is not None,
            "existing_connection_id": existing.get("system_connection_id") if existing else None,
        })
    output.sort(key=lambda item: (str(item.get("system_name") or "").casefold(), str(item.get("system_key") or "").casefold()))
    return {
        "contract": "TTL_IEC_PARENT_CHILD_API_CATALOG",
        "version": "1.0",
        "workspace_id": workspace_id,
        "institutional_profile_id": profile_id,
        "institution_name": profile.legal_name,
        "parent_system_connection_id": parent_row.system_connection_id,
        "parent_source_node_id": parent_row.source_node_id,
        "parent_system_key": parent_row.system_key,
        "parent_system_name": parent_row.system_name,
        "parent_remote_system_id": parent_remote_id or None,
        "systems": output,
        "catalogued_child_count": len(output),
        "already_registered_count": sum(1 for item in output if item["already_registered"]),
        "evidence_acquired": False,
        "acquisition_enabled": False,
    }


@router.get("/profiles/{profile_id}/institutional-sources", summary="List institution-owned system connection profiles")
@with_workspace_rls_context
def list_institutional_systems(
    workspace_id: int,
    profile_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user)
    _profile_or_404(workspace_id, profile_id)
    systems = institutional_system_repository.list(workspace_id, profile_id)
    nodes = topology_repository.list_nodes(workspace_id, profile_id)
    nodes_by_id = {node.source_node_id: node for node in nodes}
    connections_by_node = {str(system.get("source_node_id") or ""): system for system in systems}
    for system in systems:
        node = nodes_by_id.get(str(system.get("source_node_id") or ""))
        parent_node = nodes_by_id.get(str(node.parent_source_node_id or "")) if node and node.parent_source_node_id else None
        parent_system = connections_by_node.get(parent_node.source_node_id) if parent_node else None
        system["parent_system_connection_id"] = parent_system.get("system_connection_id") if parent_system else None
        system["parent_system_name"] = parent_node.source_label if parent_node else None
        system["parent_system_key"] = str(parent_node.metadata.get("system_key") or "") if parent_node else None
    return {
        "workspace_id": workspace_id,
        "institutional_profile_id": profile_id,
        "systems": systems,
        "transport_scope": "HTTP(S)_JSON_API",
        "acquisition_enabled": False,
        "message": "Connection and capability discovery do not retrieve or register evidence.",
    }


@router.post(
    "/profiles/{profile_id}/institutional-sources/{system_connection_id}/decommission",
    summary="Decommission an IEC internal system while retaining its history",
    dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE)],
)
@with_workspace_rls_context
def decommission_institutional_system(
    workspace_id: int,
    profile_id: str,
    system_connection_id: str,
    request: LifecycleTransitionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    _active_institutional_system_model_or_409(workspace_id, profile_id, system_connection_id)
    try:
        decommissioned = institutional_system_repository.decommission(
            workspace_id,
            profile_id,
            system_connection_id,
            actor_id=str(current_user.id),
            reason=request.reason,
            decommissioned_at=datetime.now(timezone.utc),
        )
    except ContractValidationError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if decommissioned is None:
        raise HTTPException(status_code=404, detail="Institutional system connection not found in this workspace/profile.")
    # The database transition trigger creates the canonical IEC event and AUDIT
    # outbox intent atomically. Do not call _record_event() here: that would
    # create a duplicate lifecycle event.
    return {"system": decommissioned, "decommissioned": True, "history_retained": True, "acquisition_enabled": False}


@router.post(
    "/profiles/{profile_id}/institutional-sources/{parent_system_connection_id}/discover-child-systems",
    summary="Discover child APIs declared by a connected institutional parent",
    dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE)],
)
@with_workspace_rls_context
def discover_institutional_child_systems(
    workspace_id: int,
    profile_id: str,
    parent_system_connection_id: str,
    http_request: FastAPIRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    profile = _require_active_profile(workspace_id, profile_id)
    parent_row = _active_institutional_system_model_or_409(workspace_id, profile_id, parent_system_connection_id)
    catalog = _discover_parent_child_catalog(
        workspace_id=workspace_id,
        profile_id=profile_id,
        profile=profile,
        parent_row=parent_row,
        http_request=http_request,
    )
    _record_event(
        workspace_id=workspace_id,
        profile_id=profile_id,
        event_type="INSTITUTIONAL_CHILD_API_CATALOG_DISCOVERED",
        actor_id=str(current_user.id),
        reason="Read and validated the selected parent API's owner-scoped child system catalog; no child was registered and no evidence was acquired.",
        source_node_id=parent_row.source_node_id,
        psc_id=parent_row.psc_id,
        connection_id=parent_system_connection_id,
        after_state={
            "parent_system_key": parent_row.system_key,
            "catalogued_child_count": catalog["catalogued_child_count"],
            "already_registered_count": catalog["already_registered_count"],
            "child_system_keys": [item["system_key"] for item in catalog["systems"]],
            "institution_name": profile.legal_name,
            "evidence_acquired": False,
        },
    )
    return catalog


@router.patch(
    "/profiles/{profile_id}/institutional-sources/{system_connection_id}/configuration",
    summary="Edit an existing institution-owned API connection configuration",
    dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE)],
)
@with_workspace_rls_context
def update_institutional_system_configuration(
    workspace_id: int,
    profile_id: str,
    system_connection_id: str,
    request: InstitutionalSystemConfigurationUpdate,
    http_request: FastAPIRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Update endpoint/auth/path metadata while preserving source identity.

    A configuration edit invalidates the previous health/discovery proof. The
    operator must retest and rediscover before downstream authorization can use it.
    Credentials are never returned, audited, or logged as values.
    """
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    _require_active_profile(workspace_id, profile_id)
    row = _active_institutional_system_model_or_409(workspace_id, profile_id, system_connection_id)
    node = topology_repository.get_node(workspace_id, profile_id, row.source_node_id)
    if node is None:
        raise HTTPException(status_code=409, detail="Institutional connection has no matching source topology node.")

    fields_set = set(getattr(request, "model_fields_set", set()))
    raw_base_url = request.base_url if "base_url" in fields_set else row.base_url
    raw_health_path = request.health_path if "health_path" in fields_set else row.health_path
    raw_capabilities_path = request.capabilities_path if "capabilities_path" in fields_set else row.capabilities_path
    raw_acquisition_path = request.acquisition_path if "acquisition_path" in fields_set else row.acquisition_path
    requested_auth_mode = (request.auth_mode if "auth_mode" in fields_set and request.auth_mode else row.auth_mode)
    requested_auth_mode = str(requested_auth_mode or "NONE").strip().upper()

    if requested_auth_mode == "NONE":
        credential_reference = None
    elif "credential_reference" in fields_set:
        credential_reference = str(request.credential_reference or "").strip() or None
    else:
        # The safe list DTO redacts credential references. When auth mode stays
        # unchanged, a blank edit form means retain the server-side reference.
        credential_reference = row.credential_reference

    try:
        request_context = SimpleNamespace(
            base_url=raw_base_url,
            environment=row.environment,
            auth_mode=requested_auth_mode,
            credential_reference=credential_reference,
        )
        local_http_edit = _is_local_ui_test_http_payload(request_context, http_request)
        with local_ui_http_api_request_scope(enabled=local_http_edit):
            normalized_url = normalize_base_url(raw_base_url)
        old_scheme = urlsplit(str(row.base_url or "")).scheme.lower()
        new_scheme = urlsplit(normalized_url).scheme.lower()
        if old_scheme != new_scheme:
            raise InstitutionalApiContractError(
                "Changing an existing connection between HTTP and HTTPS is not supported by Edit configuration because transport provenance is immutable. Register and review a separate connection to change transport scheme."
            )
        if normalized_url.lower().startswith("http://") and (
            requested_auth_mode != "NONE" or credential_reference
        ):
            raise InstitutionalApiContractError(
                "Cleartext HTTP APIs must use auth mode NONE and must not have a credential reference; configure HTTPS for authenticated sources."
            )
        health_path = validate_relative_path(raw_health_path, field_name="health_path")
        capabilities_path = validate_relative_path(raw_capabilities_path, field_name="capabilities_path")
        acquisition_path = validate_relative_path(raw_acquisition_path, field_name="acquisition_path")
    except InstitutionalApiContractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if requested_auth_mode == "BEARER_ENV_REF":
        if not credential_reference:
            raise HTTPException(
                status_code=422,
                detail="Bearer authentication requires an existing server-side credential reference or a new credential reference value.",
            )
        from app.services.provider_connections.credential_references import (
            CredentialReferenceError, validate_credential_reference,
        )
        try:
            validate_credential_reference(credential_reference)
        except CredentialReferenceError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    requested_schema_version = (
        str(request.expected_schema_version or "").strip() or None
        if "expected_schema_version" in fields_set
        else row.expected_schema_version
    )
    capabilities_path_changed = capabilities_path != str(row.capabilities_path or "")
    retain_schema_pin = bool(request.retain_schema_pin)
    if retain_schema_pin and not requested_schema_version:
        raise HTTPException(
            status_code=422,
            detail="Enter the approved expected schema version or disable manual schema pinning.",
        )
    if capabilities_path_changed and not retain_schema_pin and requested_schema_version == row.expected_schema_version:
        # A previous pin belongs to the old capability path. Do not carry it into
        # the new endpoint by accident; the first successful discovery will validate
        # and pin the newly observed version. A different explicitly submitted
        # version remains an operator-supplied pin.
        expected_schema_version = None
    else:
        expected_schema_version = requested_schema_version
    updates = {
        "base_url": normalized_url,
        "health_path": health_path,
        "capabilities_path": capabilities_path,
        "acquisition_path": acquisition_path,
        "auth_mode": requested_auth_mode,
        "credential_reference": credential_reference,
        "expected_schema_version": expected_schema_version,
        "transport_type": _json_api_transport_type(normalized_url),
    }
    current_values = {
        "base_url": row.base_url,
        "health_path": row.health_path,
        "capabilities_path": row.capabilities_path,
        "acquisition_path": row.acquisition_path,
        "auth_mode": row.auth_mode,
        "credential_reference": row.credential_reference,
        "expected_schema_version": row.expected_schema_version,
        "transport_type": row.transport_type,
    }
    changed_fields = [key for key, value in updates.items() if current_values.get(key) != value]
    if not changed_fields:
        current = institutional_system_repository.get(workspace_id, profile_id, system_connection_id)
        return {
            "system": current,
            "configuration_changed": False,
            "capabilities_invalidated": False,
            "required_next_steps": [],
            "evidence_acquired": False,
            "acquisition_enabled": False,
        }

    now = datetime.now(timezone.utc)
    before_state = {
        "system_connection_id": system_connection_id,
        "system_key": row.system_key,
        "base_url": row.base_url,
        "health_path": row.health_path,
        "capabilities_path": row.capabilities_path,
        "acquisition_path": row.acquisition_path,
        "auth_mode": row.auth_mode,
        "has_credential_reference": bool(row.credential_reference),
        "expected_schema_version": row.expected_schema_version,
        "state": row.state,
        "last_discovery_at": row.last_discovery_at.isoformat() if row.last_discovery_at else None,
    }
    updated = institutional_system_repository.update_configuration(
        workspace_id, profile_id, system_connection_id, values=updates, updated_at=now
    )
    if updated is None:
        raise HTTPException(status_code=404, detail="Institutional system connection not found.")

    updated_metadata = {
        **node.metadata,
        "transport_type": updates["transport_type"],
        "institutional_connection_configuration_updated_at": now.isoformat(),
        "institutional_connection_configuration_version": int(
            node.metadata.get("institutional_connection_configuration_version", 0) or 0
        ) + 1,
    }
    topology_repository.put_node(replace(node, metadata=updated_metadata, updated_at=now))
    _record_event(
        workspace_id=workspace_id,
        profile_id=profile_id,
        event_type="INSTITUTIONAL_SYSTEM_CONFIGURATION_UPDATED",
        actor_id=str(current_user.id),
        reason="Institutional API connection configuration updated; prior connection test and capability snapshot invalidated. Source/PSC identity preserved.",
        source_node_id=row.source_node_id,
        psc_id=row.psc_id,
        connection_id=system_connection_id,
        before_state=before_state,
        after_state={
            "system_connection_id": system_connection_id,
            "system_key": row.system_key,
            "changed_fields": changed_fields,
            "base_url": updates["base_url"],
            "health_path": updates["health_path"],
            "capabilities_path": updates["capabilities_path"],
            "acquisition_path": updates["acquisition_path"],
            "auth_mode": updates["auth_mode"],
            "has_credential_reference": bool(updates["credential_reference"]),
            "expected_schema_version": updates["expected_schema_version"],
            "schema_pin_policy": "MANUAL_PIN" if updates["expected_schema_version"] is not None else "AUTO_DETECT_ON_NEXT_DISCOVERY",
            "state": "DECLARED",
            "capability_snapshot_invalidated": True,
            "evidence_acquired": False,
        },
    )
    return {
        "system": updated,
        "configuration_changed": True,
        "capabilities_invalidated": True,
        "required_next_steps": ["TEST_CONNECTION", "DISCOVER_CAPABILITIES"],
        "evidence_acquired": False,
        "acquisition_enabled": False,
    }


@router.post(
    "/profiles/{profile_id}/institutional-sources",
    status_code=201,
    summary="Register an institution-owned HTTP(S) JSON API source",
    dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE), Depends(_IEC_INTERNAL_SYSTEMS_REGISTER), Depends(_IEC_PROVIDER_CONNECTORS)],
)
@with_workspace_rls_context
def create_institutional_system(
    workspace_id: int,
    profile_id: str,
    request: InstitutionalSystemCreate,
    http_request: FastAPIRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    profile = _require_active_profile(workspace_id, profile_id)
    parent_row = None
    parent_source_node_id = None
    parent_catalog_entry = None
    if request.parent_system_connection_id:
        parent_row = _active_institutional_system_model_or_409(
            workspace_id, profile_id, request.parent_system_connection_id
        )
        parent_catalog = _discover_parent_child_catalog(
            workspace_id=workspace_id,
            profile_id=profile_id,
            profile=profile,
            parent_row=parent_row,
            http_request=http_request,
        )
        parent_catalog_entry = next(
            (item for item in parent_catalog["systems"] if item["system_key"] == request.system_key.strip()),
            None,
        )
        if parent_catalog_entry is None:
            raise HTTPException(status_code=422, detail="Selected child API is not in the current owner-scoped catalog returned by the selected parent. Rediscover the parent catalog and select a listed child.")
        if parent_catalog_entry.get("already_registered"):
            raise HTTPException(status_code=409, detail="This child API is already registered under this parent. Select another discovered child or open the existing connection.")
        request = request.model_copy(update={
            "system_name": parent_catalog_entry["system_name"],
            "vendor_name": profile.legal_name,
            "source_role": parent_catalog_entry["source_role"],
            "environment": parent_row.environment,
            "base_url": parent_row.base_url,
            "health_path": parent_row.health_path,
            "capabilities_path": parent_catalog_entry["capabilities_path"],
            "acquisition_path": parent_catalog_entry["acquisition_path"],
            "auth_mode": parent_row.auth_mode,
            "credential_reference": parent_row.credential_reference,
            "expected_schema_version": None,
            "evidence_families": [],
            "record_types": [],
            "fields": [],
            "source_metric_keys": [],
        })
        parent_source_node_id = parent_row.source_node_id
    local_lab_registration = bool(
        _is_local_iec_lab_ui_request(http_request)
        and _is_exact_local_iec_lab_payload(request)
    )
    local_http_registration = _is_local_ui_test_http_payload(request, http_request)
    try:
        with local_ui_fixture_request_scope(enabled=local_lab_registration), local_ui_http_api_request_scope(enabled=local_http_registration):
            normalized_url = normalize_base_url(request.base_url)
        if normalized_url.lower().startswith("http://") and (
            str(request.auth_mode or "NONE").strip().upper() != "NONE"
            or str(request.credential_reference or "").strip()
        ):
            raise InstitutionalApiContractError(
                "Cleartext HTTP APIs must use auth mode NONE and must not have a credential reference; configure HTTPS for authenticated sources."
            )
        health_path = validate_relative_path(request.health_path, field_name="health_path")
        capabilities_path = validate_relative_path(request.capabilities_path, field_name="capabilities_path")
        acquisition_path = validate_relative_path(request.acquisition_path, field_name="acquisition_path")
    except InstitutionalApiContractError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    if request.auth_mode == "NONE" and request.credential_reference:
        raise HTTPException(status_code=422, detail="Credential reference must be empty when authentication mode is NONE.")
    if request.auth_mode == "BEARER_ENV_REF":
        from app.services.provider_connections.credential_references import (
            CredentialReferenceError, validate_credential_reference,
        )
        try:
            validate_credential_reference(request.credential_reference or "")
        except CredentialReferenceError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    transport_type = _json_api_transport_type(normalized_url)
    source_role = _source_role_or_422(request.source_role)
    evidence_families = _normalize_declared_tokens(request.evidence_families, "evidence_families", uppercase=True, required=False)
    record_types = _normalize_declared_tokens(request.record_types, "record_types", uppercase=True)
    fields = _normalize_declared_tokens(request.fields, "fields")
    source_metric_keys = _normalize_declared_tokens(request.source_metric_keys, "source_metric_keys")
    connection_id = f"iec-inst-api:{uuid4().hex}"
    node_id = f"iec-source:{uuid4().hex}"
    now = datetime.now(timezone.utc)
    system_key = request.system_key.strip()
    system_name = request.system_name.strip()
    vendor_name = request.vendor_name.strip()
    environment, source_environment_label = normalize_source_environment(request.environment)

    # The PSC remains the canonical durable source identity. Reuse a matching
    # institutional PSC when one already exists in this workspace; never create
    # a second PSC for a source that resolves to the same stable source key.
    try:
        source_key = provider_source_context_service._source_key(
            workspace_id=workspace_id,
            provider=system_key,
            system_name=system_name,
            environment=environment,
            provider_connection_id=None,
        )
        psc = provider_source_context_service.repository.get_by_source_key(workspace_id, source_key)
        if psc is None:
            identity = PSCSourceIdentity(
                provider_id=system_key,
                provider_name=vendor_name,
                vendor=vendor_name,
                system_name=system_name,
                environment=environment,
                source_type="INSTITUTIONAL_SYSTEM",
                external_source_reference=system_key,
                schema_identity=request.expected_schema_version.strip() if request.expected_schema_version else None,
            )
            psc = provider_source_context_service.create(
                workspace_id=workspace_id,
                source_identity=identity,
                source_role=source_role,
                scope=ScopeDefinition(population_description=f"Institution-owned system {system_key}"),
                authority=AuthorityPosture(
                    basis=SourceAuthorityBasis.CONNECTED_INSTITUTIONAL_SYSTEM,
                    authority_status=ProvenanceStatus.DECLARED,
                    source_control=vendor_name,
                    declared_by=str(current_user.id),
                    notes="Institution-declared system. Source authority is not independently established by connectivity.",
                ),
                provenance=SourceProvenance(
                    status=ProvenanceStatus.DECLARED,
                    acquisition_methods=(transport_type,),
                    source_reference=system_key,
                    connection_reference=connection_id,
                    raw_source_reference=system_key,
                    provider_controlled=False,
                    observed_at=now,
                    notes="Institutional API registered; no evidence has been acquired by this onboarding operation.",
                ),
                created_by=str(current_user.id),
            )
        elif psc.source_identity.source_type != "INSTITUTIONAL_SYSTEM" or psc.source_role != source_role:
            raise HTTPException(status_code=409, detail="A different source context already owns this stable source identity; reconcile it before attaching a second connector.")

        existing_node = topology_repository.get_node_by_psc(workspace_id, profile_id, psc.psc_id)
        if existing_node is not None:
            raise HTTPException(status_code=409, detail="This PSC is already attached to this institutional profile.")
        node = SourceNode(
            source_node_id=node_id,
            workspace_id=workspace_id,
            institutional_profile_id=profile_id,
            psc_id=psc.psc_id,
            source_label=system_name,
            source_category=f"INSTITUTIONAL_{source_role.value}",
            connection_id=connection_id,
            parent_source_node_id=parent_source_node_id,
            state="DECLARED",
            metadata={
                "source_kind": "INSTITUTIONAL_SYSTEM",
                "source_role": source_role.value,
                "transport_type": transport_type,
                "vendor_name": vendor_name,
                "system_key": system_key,
                "institutional_source_environment": environment,
                "institutional_source_environment_label": source_environment_label,
                "source_environment_classification_version": "1.0",
                **({
                    "parent_system_connection_id": parent_row.system_connection_id,
                    "parent_system_key": parent_row.system_key,
                    "parent_system_name": parent_row.system_name,
                    "parent_catalog_contract": "TTL_INSTITUTIONAL_SOURCE_CATALOG",
                } if parent_row is not None else {}),
            },
            created_at=now,
            updated_at=now,
        )
        system_values = {
            "system_connection_id": connection_id,
            "workspace_id": workspace_id,
            "institutional_profile_id": profile_id,
            "source_node_id": node_id,
            "psc_id": psc.psc_id,
            "system_key": system_key,
            "system_name": system_name,
            "vendor_name": vendor_name,
            "source_role": source_role.value,
            "environment": environment,
            "transport_type": transport_type,
            "base_url": normalized_url,
            "health_path": health_path,
            "capabilities_path": capabilities_path,
            "acquisition_path": acquisition_path,
            "auth_mode": request.auth_mode,
            "credential_reference": request.credential_reference.strip() if request.credential_reference else None,
            "expected_schema_version": request.expected_schema_version.strip() if request.expected_schema_version else None,
            "declared_evidence_families_json": evidence_families,
            "declared_record_types_json": record_types,
            "declared_fields_json": fields,
            "declared_source_metric_keys_json": source_metric_keys,
            "discovered_capabilities_json": {},
            "state": "DECLARED",
            "last_test_at": None,
            "last_discovery_at": None,
            "last_http_status": None,
            "last_error_code": None,
            "created_by": str(current_user.id),
            "created_at": now,
            "updated_at": now,
        }

        def persist_system_records(operation_db):
            session_kwargs = {"db": operation_db} if operation_db is not None else {}
            topology_repository.put_node(node, **session_kwargs)
            return institutional_system_repository.create(system_values, **session_kwargs)

        stored = _persist_iec_capacity_operation(
            workspace_id=workspace_id,
            actor_user_id=int(current_user.id),
            capacities=(
                (
                    "quota.iec.internal_systems",
                    "iec.institutional_system.register",
                    connection_id,
                ),
                (
                    "quota.iec.provider_sources",
                    "iec.source_node.register_for_internal_system",
                    node_id,
                ),
            ),
            persist=persist_system_records,
        )
        _record_event(
            workspace_id=workspace_id,
            profile_id=profile_id,
            event_type=("INSTITUTIONAL_CHILD_SYSTEM_DECLARED" if parent_row is not None else "INSTITUTIONAL_SYSTEM_DECLARED"),
            actor_id=str(current_user.id),
            reason=(
                "Child API declared from the selected parent's current validated catalog; topology linkage preserved and no evidence acquired."
                if parent_row is not None
                else "Institution-owned source connection profile declared; no evidence has been acquired."
            ),
            source_node_id=node_id,
            psc_id=psc.psc_id,
            connection_id=connection_id,
            after_state={
                "system_name": system_name,
                "system_key": system_key,
                "source_role": source_role.value,
                "transport_type": transport_type,
                "auth_mode": request.auth_mode,
                "has_credential_reference": bool(request.credential_reference),
                "evidence_families": evidence_families,
                "record_types": record_types,
                "declared_field_count": len(fields),
                "source_metric_keys": source_metric_keys,
                "acquisition_enabled": False,
                **({
                    "parent_system_connection_id": parent_row.system_connection_id,
                    "parent_system_key": parent_row.system_key,
                    "parent_source_node_id": parent_source_node_id,
                    "catalog_system_key": parent_catalog_entry["system_key"] if parent_catalog_entry else None,
                } if parent_row is not None else {}),
            },
        )
        return stored
    except HTTPException:
        raise
    except (ContractValidationError, InstitutionalApiContractError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Institutional system identity already exists in this profile or workspace.") from exc


@router.post(
    "/profiles/{profile_id}/institutional-sources/{system_connection_id}/test",
    summary="Test authorized connectivity to an institutional source",
    dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE)],
)
@with_workspace_rls_context
def test_institutional_system(
    workspace_id: int,
    profile_id: str,
    system_connection_id: str,
    http_request: FastAPIRequest,
    request: InstitutionalSystemTestRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    _require_active_profile(workspace_id, profile_id)
    row = _active_institutional_system_model_or_409(workspace_id, profile_id, system_connection_id)
    tested_at = datetime.now(timezone.utc)
    reason = "Institutional JSON API health check succeeded."
    try:
        with local_ui_fixture_request_scope(
            enabled=bool(http_request and _is_exact_local_iec_lab_connection(row, http_request))
        ), local_ui_http_api_request_scope(
            enabled=bool(http_request and _is_local_ui_test_http_connection(row, http_request))
        ):
            result = check_health(
                row.base_url,
                row.health_path,
                auth_mode=row.auth_mode,
                credential_reference=row.credential_reference,
            )
        # A successful health check refreshes liveness; it must not
        # erase a successful family-scoped capability discovery.
        resulting_state = (
            "CAPABILITIES_DISCOVERED"
            if (
                str(row.state or "").upper() == "CAPABILITIES_DISCOVERED"
                and row.last_discovery_at is not None
            )
            else "HEALTHY"
        )

        updated = institutional_system_repository.update_health(
            workspace_id, profile_id, system_connection_id,
            state=resulting_state, tested_at=tested_at,
            http_status=int(result["http_status"]), error_code=None,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="Institutional system connection not found.")
        _refresh_institutional_source_environment(
            workspace_id=workspace_id, profile_id=profile_id,
            source_node_id=row.source_node_id, configured_environment=row.environment,
            observed_at=tested_at,
        )
        # Record network/health context in PSC state, without claiming evidence
        # availability or authenticity. Keep this best-effort only for older PSCs.
        try:
            psc = provider_source_context_service.get(workspace_id=workspace_id, psc_id=row.psc_id)
            if psc.state.value in {"DRAFT", "ESTABLISHED", "DEGRADED", "SUSPENDED"}:
                provider_source_context_service.discover_from_connection(
                    workspace_id=workspace_id,
                    psc_id=row.psc_id,
                    actor_id=str(current_user.id),
                    reason="Institutional API health endpoint responded successfully.",
                    schema_identity=row.expected_schema_version,
                    external_source_reference=row.system_key,
                )
                psc = provider_source_context_service.get(workspace_id=workspace_id, psc_id=row.psc_id)
                if psc.state.value in {"DISCOVERING", "ESTABLISHED", "REFRESHING"}:
                    provider_source_context_service.establish(
                        workspace_id=workspace_id,
                        psc_id=row.psc_id,
                        actor_id=str(current_user.id),
                        reason="Institutional API endpoint passed its bounded health check.",
                        health_state="HEALTHY",
                        discovery_details={"transport_type": _json_api_transport_type(row.base_url), "health_check_http_status": result["http_status"]},
                    )
        except Exception:
            # The connection test remains the primary result; the unresolved PSC
            # lifecycle issue remains visible in IEC state/event history.
            pass
        _record_event(
            workspace_id=workspace_id,
            profile_id=profile_id,
            event_type="INSTITUTIONAL_SYSTEM_CONNECTIVITY_TESTED",
            actor_id=str(current_user.id),
            reason=reason,
            source_node_id=row.source_node_id,
            psc_id=row.psc_id,
            connection_id=system_connection_id,
            after_state={
                "state": resulting_state,
                "http_status": result["http_status"],
                "tested_at": tested_at.isoformat(),
                "evidence_acquired": False,
            },
        )
        return {"system": updated, "test": result, "evidence_acquired": False, "acquisition_enabled": False}
    except InstitutionalApiContractError as exc:
        safe_code = type(exc).__name__.upper()
        institutional_system_repository.update_health(
            workspace_id, profile_id, system_connection_id,
            state="DEGRADED", tested_at=tested_at, http_status=exc.http_status, error_code=safe_code,
        )
        _record_event(
            workspace_id=workspace_id,
            profile_id=profile_id,
            event_type="INSTITUTIONAL_SYSTEM_CONNECTIVITY_TEST_FAILED",
            actor_id=str(current_user.id),
            reason="Institutional API health check failed; details are returned to the operator without logging credentials or response payloads.",
            source_node_id=row.source_node_id,
            psc_id=row.psc_id,
            connection_id=system_connection_id,
            after_state={"state": "DEGRADED", "error_code": safe_code, "http_status": exc.http_status, "tested_at": tested_at.isoformat(), "evidence_acquired": False},
        )
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/profiles/{profile_id}/institutional-sources/{system_connection_id}/discover",
    summary="Discover declared capabilities from an institutional source",
    dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE)],
)
@with_workspace_rls_context
def discover_institutional_system_capabilities(
    workspace_id: int,
    profile_id: str,
    system_connection_id: str,
    http_request: FastAPIRequest,
    request: InstitutionalSystemDiscoverRequest | None = None,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    _require_active_profile(workspace_id, profile_id)
    row = _active_institutional_system_model_or_409(workspace_id, profile_id, system_connection_id)
    if row.state not in {"HEALTHY", "CAPABILITIES_DISCOVERED"}:
        raise HTTPException(status_code=409, detail="Run a successful connection test before capability discovery.")
    discovered_at = datetime.now(timezone.utc)
    try:
        with local_ui_fixture_request_scope(
            enabled=bool(http_request and _is_exact_local_iec_lab_connection(row, http_request))
        ), local_ui_http_api_request_scope(
            enabled=bool(http_request and _is_local_ui_test_http_connection(row, http_request))
        ):
            capabilities = discover_capabilities(
                row.base_url,
                row.capabilities_path,
                system_id=_pinned_remote_api_system_id(row),
                expected_schema_version=row.expected_schema_version,
                auth_mode=row.auth_mode,
                credential_reference=row.credential_reference,
            )
        cap_doc = capabilities.to_dict()
        updated = institutional_system_repository.update_discovery(
            workspace_id, profile_id, system_connection_id,
            capabilities=cap_doc,
            schema_version=capabilities.schema_version,
            discovered_at=discovered_at,
        )
        if updated is None:
            raise HTTPException(status_code=404, detail="Institutional system connection not found.")
        _refresh_institutional_source_environment(
            workspace_id=workspace_id, profile_id=profile_id,
            source_node_id=row.source_node_id, configured_environment=row.environment,
            observed_at=discovered_at,
        )

        # Preserve source-declared capability only. Version 1.0 declares aggregate
        # family/type/field lists with no family association; recording those lists
        # against every family would invent a false cross-product. Only the v1.1
        # family-scoped contract creates PSC capability profiles for routing review.
        registered = 0
        if capabilities.family_capabilities:
            source_metric_keys = {
                item["metric_key"]
                for family_capability in capabilities.family_capabilities
                for item in family_capability.source_metrics
            }
            allowed_declared_metrics = set(row.declared_source_metric_keys_json or [])
            selected_workspace_families = (
                set(row.declared_evidence_families_json or [])
                & set(capabilities.evidence_families)
            )
            for family_capability in capabilities.family_capabilities:
                # Discovery remains metadata-only. Before the operator selects a
                # family, do not project its record/field/metric declarations into
                # request-time routing capabilities. Selection still does not grant
                # READ_EVIDENCE permission; the acquisition path requires a grant.
                family_selected = family_capability.evidence_family in selected_workspace_families
                source_metrics_for_projection = (
                    family_capability.source_metrics if family_selected else ()
                )
                allowed_metrics_for_family = allowed_declared_metrics if family_selected else set()
                (
                    family_metric_metadata,
                    family_discovered_metric_keys,
                    family_declared_metric_keys,
                ) = family_scoped_metric_declarations(
                    source_metrics_for_projection,
                    allowed_metrics_for_family,
                )
                provider_source_context_service.register_capability(
                    ProviderCapability(
                        capability_key=f"iec-institutional-api:{system_connection_id}:{family_capability.evidence_family.lower()}",
                        workspace_id=workspace_id,
                        psc_id=row.psc_id,
                        evidence_domain=family_capability.evidence_family,
                        record_types=family_capability.record_types if family_selected else (),
                        fields=family_capability.fields if family_selected else (),
                        acquisition_engines=(),
                        # Explicit source-adapter dispatch binding; this is not a new
                        # acquisition engine. Discovery does not acquire/register data.
                        # Source declaration and workspace selection are metadata;
                        # a separate scoped authorization grant is still required.
                        supported_operations=(
                            ("DISCOVER_CAPABILITIES", "TEST_CONNECTION", "READ_EVIDENCE")
                            if family_selected
                            else ("DISCOVER_CAPABILITIES", "TEST_CONNECTION")
                        ),
                        historical_coverage={
                            "history": family_capability.history if family_selected else {},
                            "granularities": list(family_capability.granularities) if family_selected else [],
                            "source_metrics": family_metric_metadata,
                            "source_metric_keys_discovered": list(family_discovered_metric_keys),
                            "source_metric_keys_declared_by_workspace": list(family_declared_metric_keys),
                            "dispatch_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                            "adapter_ref": "institutional-https-json-v1",
                            "transport_methods": [_json_api_transport_type(row.base_url)],
                            "authentication_methods": [row.auth_mode],
                            "last_tested_at": row.last_test_at.isoformat() if row.last_test_at else None,
                            "capability_discovery_completed": True,
                            "workspace_family_selected": family_selected,
                        },
                        state=CapabilityState.NOT_REQUESTED,
                        discovered_at=discovered_at,
                        effective_from=discovered_at,
                        evidence_basis="SOURCE_DECLARED_CAPABILITY_DOCUMENT",
                        notes=(
                            "Workspace-selected source declaration only. Not observed evidence, does not imply current availability, and is not an authorization grant."
                            if family_selected
                            else "Source family was discovered but not selected by this workspace; no evidence-read capability is projected."
                        ),
                    )
                )
                registered += 1
        else:
            # Legacy v1.0 aggregate fields are retained on the institutional
            # connection's discovered_capabilities_json for operator inspection,
            # but are deliberately not converted into family capability records.
            source_metric_keys = {item["metric_key"] for item in capabilities.source_metrics}
            allowed_declared_metrics = set(row.declared_source_metric_keys_json or [])

        # v1.1 intentionally leaves aggregate record_types/fields empty. Compute
        # audit counts from family-scoped declarations without cross-joining families.
        if capabilities.family_capabilities:
            audited_record_types = {
                record_type
                for family_capability in capabilities.family_capabilities
                for record_type in family_capability.record_types
            }
            audited_fields = {
                field_name
                for family_capability in capabilities.family_capabilities
                for field_name in family_capability.fields
            }
        else:
            audited_record_types = set(capabilities.record_types)
            audited_fields = set(capabilities.fields)

        if capabilities.family_capabilities:
            selected_for_routing = sorted(selected_workspace_families)
            unmapped_evidence_families = sorted(set(capabilities.evidence_families) - selected_workspace_families)
            capability_mapping_state = (
                "FAMILY_SCOPED_DECLARATIONS_REGISTERED"
                if selected_workspace_families
                else "FAMILY_SCOPED_DECLARATIONS_RECORDED_SELECTION_REQUIRED"
            )
        else:
            selected_for_routing = []
            unmapped_evidence_families = list(capabilities.evidence_families)
            capability_mapping_state = "AGGREGATE_DECLARATIONS_RECORDED_NOT_ROUTABLE"

        _record_event(
            workspace_id=workspace_id,
            profile_id=profile_id,
            event_type="INSTITUTIONAL_SOURCE_CAPABILITIES_DISCOVERED",
            actor_id=str(current_user.id),
            reason="Source capability document validated and recorded as source-declared metadata; this operation did not acquire evidence.",
            source_node_id=row.source_node_id,
            psc_id=row.psc_id,
            connection_id=system_connection_id,
            after_state={
                "schema_version": capabilities.schema_version,
                "evidence_families": list(capabilities.evidence_families),
                "record_type_count": len(audited_record_types),
                "record_types": sorted(audited_record_types),
                "field_count": len(audited_fields),
                "field_names": sorted(audited_fields),
                "source_metric_keys": sorted(source_metric_keys),
                "capability_profiles_registered": registered,
                "capability_mapping_state": capability_mapping_state,
                "workspace_selected_evidence_families": selected_for_routing,
                "unmapped_evidence_families": unmapped_evidence_families,
                "evidence_acquired": False,
                "acquisition_enabled": False,
            },
        )
        return {
            "system": updated,
            "capabilities": cap_doc,
            "psc_capability_profiles_registered": registered,
            "capability_mapping_state": capability_mapping_state,
            "workspace_selected_evidence_families": selected_for_routing,
            "unmapped_evidence_families": unmapped_evidence_families,
            "capability_semantics": (
                "FAMILY_SCOPED_SOURCE_DECLARED_ONLY_NOT_REQUESTED_NOT_AVAILABLE_NOT_REGISTERED_EVIDENCE"
                if capabilities.family_capabilities
                else "AGGREGATE_SOURCE_DECLARATION_NOT_ROUTABLE_UNTIL_FAMILY_MAPPING_IS_SUPPLIED"
            ),
            "evidence_acquired": False,
            "acquisition_enabled": False,
        }
    except InstitutionalApiContractError as exc:
        safe_code = type(exc).__name__.upper()
        institutional_system_repository.update_discovery_failure(
            workspace_id, profile_id, system_connection_id,
            error_code=safe_code, discovered_at=discovered_at,
        )
        _record_event(
            workspace_id=workspace_id,
            profile_id=profile_id,
            event_type="INSTITUTIONAL_SOURCE_CAPABILITY_DISCOVERY_FAILED",
            actor_id=str(current_user.id),
            reason="Source capability discovery failed contract validation or connectivity checks.",
            source_node_id=row.source_node_id,
            psc_id=row.psc_id,
            connection_id=system_connection_id,
            after_state={"error_code": safe_code, "http_status": exc.http_status, "discovered_at": discovered_at.isoformat(), "evidence_acquired": False},
        )
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/profiles/{profile_id}/institutional-sources/{system_connection_id}/capabilities/inspection",
    summary="Inspect the persisted institutional source capability declaration",
)
@with_workspace_rls_context
def inspect_institutional_system_capabilities(
    workspace_id: int,
    profile_id: str,
    system_connection_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Read and revalidate stored capability declarations without contacting the source."""
    _authorized_and_release(workspace_id, db, current_user, operator=False)
    _profile_or_404(workspace_id, profile_id)
    row = _institutional_system_model_or_404(workspace_id, profile_id, system_connection_id)
    snapshot = row.discovered_capabilities_json or {}
    if not snapshot:
        return {
            "contract": "TTL_IEC_CAPABILITY_INSPECTION",
            "contract_version": "1.0",
            "inspection_status": "NOT_DISCOVERED",
            "source_identity": {
                "system_id": row.system_key,
                "system_name": row.system_name,
                "schema_version": row.expected_schema_version,
                "capability_contract_version": None,
            },
            "snapshot": None,
            "family_scoped": False,
            "family_selection_allowed": False,
            "counts": {
                "evidence_family_count": 0,
                "family_capability_count": 0,
                "record_type_declaration_count": 0,
                "field_declaration_count": 0,
                "source_metric_declaration_count": 0,
            },
            "workspace_declaration": {
                "evidence_families": list(row.declared_evidence_families_json or []),
                "record_types": list(row.declared_record_types_json or []),
                "fields": list(row.declared_fields_json or []),
                "source_metric_keys": list(row.declared_source_metric_keys_json or []),
            },
            "limitations": [
                "CAPABILITY_DISCOVERY_HAS_NOT_COMPLETED",
                "SOURCE_DECLARATIONS_ARE_NOT_OBSERVED_EVIDENCE",
                "NO_AUTHORIZATION_OR_ACQUISITION_IS_GRANTED",
            ],
            "source_metric_values_included": False,
            "evidence_acquired": False,
            "authorization_granted": False,
            "acquisition_enabled": False,
        }
    if not isinstance(snapshot, dict):
        raise HTTPException(
            status_code=409,
            detail="Persisted source capability snapshot is malformed; rerun capability discovery and review the result.",
        )
    try:
        inspection = inspect_capability_snapshot(
            snapshot,
            expected_system_id=_required_remote_api_system_id(row),
            expected_schema_version=row.expected_schema_version,
        )
    except InstitutionalApiContractError as exc:
        raise HTTPException(
            status_code=409,
            detail="Persisted source capability snapshot failed revalidation; rerun discovery and review source identity/schema changes.",
        ) from exc
    inspection["workspace_declaration"] = {
        "evidence_families": list(row.declared_evidence_families_json or []),
        "record_types": list(row.declared_record_types_json or []),
        "fields": list(row.declared_fields_json or []),
        "source_metric_keys": list(row.declared_source_metric_keys_json or []),
    }
    inspection["source_connection"] = {
        "system_connection_id": row.system_connection_id,
        "state": row.state,
        "last_discovery_at": row.last_discovery_at.isoformat() if row.last_discovery_at else None,
        "last_test_at": row.last_test_at.isoformat() if row.last_test_at else None,
    }
    return inspection


@router.post(
    "/profiles/{profile_id}/institutional-sources/{system_connection_id}/capabilities/selection",
    summary="Save workspace-selected source capability families",
    dependencies=[Depends(_require_workspace_operator), Depends(_IEC_MANAGE)],
)
@with_workspace_rls_context
def select_institutional_system_capabilities(
    workspace_id: int,
    profile_id: str,
    system_connection_id: str,
    request: InstitutionalCapabilitySelectionRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    """Persist operator-selected family declarations and reconcile PSC projection.

    Family selection remains metadata-only. It never grants READ_EVIDENCE permission;
    an independent active scoped authorization grant is required for acquisition.
    """
    _authorized_and_release(workspace_id, db, current_user, operator=True)
    _require_active_profile(workspace_id, profile_id)
    row = _active_institutional_system_model_or_409(workspace_id, profile_id, system_connection_id)
    snapshot = row.discovered_capabilities_json or {}
    if row.state != "CAPABILITIES_DISCOVERED" or not isinstance(snapshot, dict) or not snapshot:
        raise HTTPException(
            status_code=409,
            detail="A successful capability discovery is required before selecting source families.",
        )
    try:
        selection = build_workspace_capability_selection(
            snapshot,
            request.selected_evidence_families,
            expected_system_id=_required_remote_api_system_id(row),
            expected_schema_version=row.expected_schema_version,
        )
    except InstitutionalApiContractError as exc:
        raise HTTPException(status_code=exc.http_status or 422, detail=str(exc)) from exc

    now = datetime.now(timezone.utc)
    selected_families = list(selection["selected_evidence_families"])
    selected_record_types = list(selection["record_types"])
    selected_fields = list(selection["fields"])
    selected_metric_keys = list(selection["source_metric_keys"])

    # Persist the workspace's selected declaration envelope with an independent
    # session. The original request session was released after the auth check.
    write_db = SessionLocal()
    try:
        persistent_row = (
            write_db.query(IECInstitutionalSystemConnectionModel)
            .filter(
                IECInstitutionalSystemConnectionModel.workspace_id == workspace_id,
                IECInstitutionalSystemConnectionModel.institutional_profile_id == profile_id,
                IECInstitutionalSystemConnectionModel.system_connection_id == system_connection_id,
                IECInstitutionalSystemConnectionModel.lifecycle_status == "ACTIVE",
            )
            .with_for_update()
            .first()
        )
        if persistent_row is None:
            raise HTTPException(status_code=404, detail="Institutional system connection not found in this workspace/profile.")
        # Fail closed if the source snapshot changed between the read and lock.
        if dict(persistent_row.discovered_capabilities_json or {}) != dict(snapshot):
            raise HTTPException(status_code=409, detail="Source capability snapshot changed during selection; inspect and retry.")
        persistent_row.declared_evidence_families_json = selected_families
        persistent_row.declared_record_types_json = selected_record_types
        persistent_row.declared_fields_json = selected_fields
        persistent_row.declared_source_metric_keys_json = selected_metric_keys
        persistent_row.updated_at = now
        write_db.commit()
    except HTTPException:
        write_db.rollback()
        raise
    except Exception as exc:
        write_db.rollback()
        raise HTTPException(status_code=503, detail="Workspace source capability selection could not be persisted; retry after checking the connection state.") from exc
    finally:
        write_db.close()

    # Reconcile the existing per-family PSC capability projections. This does not
    # create grants. Selected families expose only their own validated declarations;
    # unselected families are projected with no evidence-read capability to avoid
    # stale workspace selections remaining routable.
    try:
        raw_family_caps = snapshot.get("family_capabilities", [])
        selected_docs_by_family = {
            str(item.get("evidence_family", "")).upper(): item
            for item in selection["selected_family_capabilities"]
        }
        selected_set = set(selected_families)
        for family in raw_family_caps:
            if not isinstance(family, dict):
                raise InstitutionalApiContractError("Persisted family capability entry is malformed.")
            family_name = str(family.get("evidence_family", "")).upper()
            is_selected = family_name in selected_set
            selected_doc = selected_docs_by_family.get(family_name, {}) if is_selected else {}
            declared_metrics = set(selected_metric_keys) if is_selected else set()
            source_metrics_for_projection = list(selected_doc.get("source_metrics", [])) if is_selected else []
            family_metric_metadata, family_discovered_metric_keys, family_declared_metric_keys = family_scoped_metric_declarations(
                source_metrics_for_projection,
                declared_metrics,
            )
            family_history = dict(selected_doc.get("history", {})) if is_selected else {}
            family_record_types = tuple(selected_doc.get("record_types", [])) if is_selected else ()
            family_fields = tuple(selected_doc.get("fields", [])) if is_selected else ()
            provider_source_context_service.register_capability(
                ProviderCapability(
                    capability_key=f"iec-institutional-api:{system_connection_id}:{family_name.lower()}",
                    workspace_id=workspace_id,
                    psc_id=row.psc_id,
                    evidence_domain=family_name,
                    record_types=family_record_types,
                    fields=family_fields,
                    acquisition_engines=(),
                    supported_operations=(
                        ("DISCOVER_CAPABILITIES", "TEST_CONNECTION", "READ_EVIDENCE")
                        if is_selected
                        else ("DISCOVER_CAPABILITIES", "TEST_CONNECTION")
                    ),
                    historical_coverage={
                        "history": family_history,
                        "granularities": list(selected_doc.get("granularities", [])) if is_selected else [],
                        "source_metrics": family_metric_metadata,
                        "source_metric_keys_discovered": list(family_discovered_metric_keys),
                        "source_metric_keys_declared_by_workspace": list(family_declared_metric_keys),
                        "dispatch_family": "INSTITUTIONAL_SOURCE_ADAPTER",
                        "adapter_ref": "institutional-https-json-v1",
                        "transport_methods": [_json_api_transport_type(row.base_url)],
                        "authentication_methods": [row.auth_mode],
                        "last_tested_at": row.last_test_at.isoformat() if row.last_test_at else None,
                        "capability_discovery_completed": True,
                        "workspace_family_selected": is_selected,
                    },
                    state=CapabilityState.NOT_REQUESTED,
                    discovered_at=row.last_discovery_at or now,
                    effective_from=now,
                    evidence_basis="SOURCE_DECLARED_CAPABILITY_DOCUMENT",
                    notes=(
                        "Workspace-selected family declaration only; not observed evidence and not an authorization grant."
                        if is_selected
                        else "Family not selected by the workspace; no evidence-read capability projected."
                    ),
                )
            )
    except Exception as exc:
        try:
            _record_event(
                workspace_id=workspace_id,
                profile_id=profile_id,
                event_type="INSTITUTIONAL_SOURCE_CAPABILITY_SELECTION_PROJECTION_INCOMPLETE",
                actor_id=str(current_user.id),
                reason="Workspace family selection was persisted, but the PSC capability projection requires reconciliation.",
                source_node_id=row.source_node_id,
                psc_id=row.psc_id,
                connection_id=system_connection_id,
                after_state={
                    "selected_evidence_families": selected_families,
                    "projection_state": "RECONCILIATION_REQUIRED",
                    "acquisition_enabled": False,
                    "error_code": type(exc).__name__.upper(),
                },
            )
        except Exception:
            pass
        raise HTTPException(
            status_code=503,
            detail="Workspace family selection was persisted, but PSC projection reconciliation is incomplete; retry the same selection before acquisition.",
        ) from exc

    _record_event(
        workspace_id=workspace_id,
        profile_id=profile_id,
        event_type="INSTITUTIONAL_SOURCE_CAPABILITY_SELECTION_UPDATED",
        actor_id=str(current_user.id),
        reason=request.reason,
        source_node_id=row.source_node_id,
        psc_id=row.psc_id,
        connection_id=system_connection_id,
        before_state={
            "evidence_families": list(row.declared_evidence_families_json or []),
            "record_type_count": len(row.declared_record_types_json or []),
            "field_count": len(row.declared_fields_json or []),
            "source_metric_key_count": len(row.declared_source_metric_keys_json or []),
        },
        after_state={
            "evidence_families": selected_families,
            "record_type_count": len(selected_record_types),
            "field_count": len(selected_fields),
            "source_metric_key_count": len(selected_metric_keys),
            "authorization_granted": False,
            "evidence_acquired": False,
            "acquisition_enabled": False,
        },
    )
    updated = institutional_system_repository.get(workspace_id, profile_id, system_connection_id)
    return {
        "contract": "TTL_IEC_CAPABILITY_SELECTION",
        "contract_version": "1.0",
        "system": updated,
        "selected_evidence_families": selected_families,
        "record_types": selected_record_types,
        "fields": selected_fields,
        "source_metric_keys": selected_metric_keys,
        "selection_semantics": "WORKSPACE_SELECTED_SOURCE_DECLARATIONS_NOT_AUTHORIZATION",
        "authorization_granted": False,
        "evidence_acquired": False,
        "acquisition_enabled": False,
    }


# TTL_IEC_CLAIM_ACQUISITION_SUBROUTER_MOUNT
from app.api.routes.iec_claim_acquisition import router as _iec_claim_acquisition_router
router.include_router(_iec_claim_acquisition_router)

# General institutional acquisition is a distinct product route. It does not
# relax or reuse the staging-only fixture activation policy.
from app.api.routes.iec_general_acquisition import router as _iec_general_acquisition_router
router.include_router(_iec_general_acquisition_router)

# Production claim-scoped acquisition uses source-profile-qualified approved
# mappings and the IEC-only adapter composition. The staging synthetic route
# remains separately guarded and is not reused by this endpoint.
from app.api.routes.iec_claim_scoped_acquisition import router as _iec_claim_scoped_acquisition_router
router.include_router(_iec_claim_scoped_acquisition_router)
