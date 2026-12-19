from __future__ import annotations

import logging

from app.api.workspace_rls_scope import with_workspace_rls_context
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_workspace_member, require_workspace_operator_or_owner
from app.api.authorization_v2_deps import (
    V2WorkspaceAuthorization,
    require_v2_domain_access,
    require_v2_intelligence_access,
    require_v2_optional_mapped_entitlement,
)
from app.core.db import get_db
from app.models.user import User

from app.services.provider_source_context import (
    CapabilityRegistrationRequest,
    CreatePSCRequest,
    DiscoverPSCRequest,
    EvidenceProfileRegistrationRequest,
    ProviderCapability,
    ProviderEvidenceProfile,
    ScopeDefinition,
    RepresentationContext,
    SourceIdentity,
    AuthorityPosture,
    TransitionPSCRequest,
    provider_source_context_service,
)

_LOGGER = logging.getLogger(__name__)

_TRUST_INTELLIGENCE_OPERATING = require_v2_domain_access("trust_intelligence", "operating")
_MATERIAL_CHANGE_PAGE_ACCESS = require_v2_optional_mapped_entitlement(
    "feature.trust_intelligence.page.material_change.access",
    "subdomain",
    "trust_intelligence:material_change",
)


def _record_provider_source_context_notification(
    db: Session,
    *,
    workspace_id: int,
    context: Any,
    allowed_event_types: tuple[str, ...],
) -> None:
    """Best-effort publication of the exact persisted PSC lifecycle event."""
    try:
        from app.services.provider_source_context.notifications import (
            publish_provider_source_context_event_notification,
        )

        published = publish_provider_source_context_event_notification(
            db,
            workspace_id=int(workspace_id),
            context=context,
            allowed_event_types=allowed_event_types,
        )
        if published is None:
            _LOGGER.warning(
                "Provider Source Context action persisted without a matching notification source event: workspace_id=%s psc_id=%s",
                int(workspace_id),
                str(getattr(context, "psc_id", "unknown")),
            )
            return
        db.commit()
        _LOGGER.info(
            "Provider Source Context notification processed: workspace_id=%s event_type=%s result=%s",
            int(workspace_id),
            published.source_event_type,
            published.publication.enqueue_result.result_code,
        )
    except Exception:
        db.rollback()
        _LOGGER.exception(
            "Provider Source Context action persisted but Notifications V2 publication failed: workspace_id=%s psc_id=%s",
            int(workspace_id),
            str(getattr(context, "psc_id", "unknown")),
        )


def _require_workspace_member_scope(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> None:
    require_workspace_member(workspace_id, current_user, db)


router = APIRouter(
    prefix="/workspaces/{workspace_id}/provider-source-contexts",
    tags=["Provider Source Context"],
    dependencies=[Depends(_require_workspace_member_scope)],
)


def _member(workspace_id: int, db: Session, current_user: User) -> None:
    require_workspace_member(workspace_id, current_user, db)


def _operator(workspace_id: int, db: Session, current_user: User) -> None:
    require_workspace_operator_or_owner(workspace_id, current_user, db)


def _serialize(context: Any) -> dict[str, Any]:
    return {
        "psc_id": context.psc_id,
        "workspace_id": context.workspace_id,
        "source_key": context.source_key,
        "source_identity": {
            "provider_id": context.source_identity.provider_id,
            "provider_name": context.source_identity.provider_name,
            "vendor": context.source_identity.vendor,
            "system_name": context.source_identity.system_name,
            "environment": context.source_identity.environment,
            "source_type": context.source_identity.source_type,
            "external_source_reference": context.source_identity.external_source_reference,
            "provider_version": context.source_identity.provider_version,
            "schema_identity": context.source_identity.schema_identity,
        },
        "source_role": context.source_role.value,
        "scope": context.scope.as_dict(),
        "representation": context.representation.as_dict(),
        "authority": context.authority.as_dict(),
        "provenance": context.provenance.as_dict(),
        "state": context.state.value,
        "current_version": context.current_version,
        "health": context.health.as_dict(),
        "created_by": context.created_by,
        "created_at": context.created_at.isoformat(),
        "updated_at": context.updated_at.isoformat(),
        "revoked_at": context.revoked_at.isoformat() if context.revoked_at else None,
        "archived_at": context.archived_at.isoformat() if context.archived_at else None,
    }


@router.get("")
@with_workspace_rls_context
def list_pscs(
    workspace_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _member(workspace_id, db, current_user)
    return {
        "workspace_id": workspace_id,
        "sources": [_serialize(x) for x in provider_source_context_service.list(workspace_id=workspace_id)],
    }


@router.get("/{psc_id}")
@with_workspace_rls_context
def get_psc(
    workspace_id: int,
    psc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _member(workspace_id, db, current_user)
    try:
        return _serialize(provider_source_context_service.get(workspace_id=workspace_id, psc_id=psc_id))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("", status_code=201)
@with_workspace_rls_context
def create_psc(
    workspace_id: int,
    request: CreatePSCRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _operator(workspace_id, db, current_user)
    try:
        context = provider_source_context_service.create(
            workspace_id=workspace_id,
            source_identity=SourceIdentity(**request.source_identity.model_dump()),
            source_role=request.source_role,
            scope=ScopeDefinition(**request.scope.model_dump()),
            representation=RepresentationContext(**request.representation.model_dump()),
            authority=AuthorityPosture(**request.authority.model_dump()),
            provenance=None,
            provider_connection_id=request.provider_connection_id,
            created_by=str(current_user.id),
        )
        _record_provider_source_context_notification(
            db,
            workspace_id=workspace_id,
            context=context,
            allowed_event_types=("PSC_CREATED",),
        )
        return _serialize(context)
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{psc_id}/discover")
@with_workspace_rls_context
def discover_psc(
    workspace_id: int,
    psc_id: str,
    request: DiscoverPSCRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _operator(workspace_id, db, current_user)
    try:
        context = provider_source_context_service.discover_from_connection(
            workspace_id=workspace_id,
            psc_id=psc_id,
            actor_id=str(current_user.id),
            reason=request.reason,
            scope=(ScopeDefinition(**request.scope.model_dump()) if request.scope else None),
            representation=(RepresentationContext(**request.representation.model_dump()) if request.representation else None),
            authority=(AuthorityPosture(**request.authority.model_dump()) if request.authority else None),
            provider_version=request.provider_version,
            schema_identity=request.schema_identity,
            external_source_reference=request.external_source_reference,
        )
        _record_provider_source_context_notification(
            db,
            workspace_id=workspace_id,
            context=context,
            allowed_event_types=("PSC_STATE_CHANGED", "PSC_DISCOVERY_CONTEXT_UPDATED"),
        )
        return _serialize(context)
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{psc_id}/events/{source_event_id}/retry-projection")
@with_workspace_rls_context
def retry_psc_event_projection(
    workspace_id: int,
    psc_id: str,
    source_event_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
    _ti_access: V2WorkspaceAuthorization = Depends(_TRUST_INTELLIGENCE_OPERATING),
    _intelligence_access: V2WorkspaceAuthorization = Depends(require_v2_intelligence_access),
    _material_change_access: V2WorkspaceAuthorization = Depends(_MATERIAL_CHANGE_PAGE_ACCESS),
):
    """Retry exactly one PSC source event after a downstream projection failure."""
    _operator(workspace_id, db, current_user)
    try:
        from app.services.event_intelligence_v2.source_ingestion import (
            retry_provider_source_context_event_projection,
        )

        result = retry_provider_source_context_event_projection(
            db,
            workspace_id=workspace_id,
            psc_id=psc_id,
            source_event_id=source_event_id,
        )
        db.commit()
        return {
            "workspace_id": workspace_id,
            "psc_id": psc_id,
            "source_event_id": source_event_id,
            "projection": "REPLAYED",
        }
    except LookupError as exc:
        db.rollback()
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        db.rollback()
        _LOGGER.exception(
            "Provider Source Context event projection retry failed: workspace_id=%s psc_id=%s event_id=%s",
            workspace_id, psc_id, source_event_id,
        )
        raise HTTPException(status_code=503, detail="Source event projection retry failed.") from exc


@router.get("/{psc_id}/capabilities")
@with_workspace_rls_context
def list_capabilities(
    workspace_id: int,
    psc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _member(workspace_id, db, current_user)
    try:
        capabilities = provider_source_context_service.capabilities(
            workspace_id=workspace_id, psc_id=psc_id
        )
        return {
            "workspace_id": workspace_id,
            "psc_id": psc_id,
            "capabilities": [
                {
                    "capability_key": item.capability_key,
                    "evidence_domain": item.evidence_domain,
                    "record_types": list(item.record_types),
                    "fields": list(item.fields),
                    "acquisition_engines": [x.value for x in item.acquisition_engines],
                    "supported_operations": list(item.supported_operations),
                    "historical_coverage": item.historical_coverage,
                    "state": item.state.value,
                    "discovered_at": item.discovered_at.isoformat() if item.discovered_at else None,
                    "effective_from": item.effective_from.isoformat() if item.effective_from else None,
                    "effective_to": item.effective_to.isoformat() if item.effective_to else None,
                    "evidence_basis": item.evidence_basis,
                    "notes": item.notes,
                }
                for item in capabilities
            ],
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/{psc_id}/evidence-profiles")
@with_workspace_rls_context
def list_evidence_profiles(
    workspace_id: int,
    psc_id: str,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _member(workspace_id, db, current_user)
    try:
        profiles = provider_source_context_service.evidence_profiles(
            workspace_id=workspace_id, psc_id=psc_id
        )
        return {
            "workspace_id": workspace_id,
            "psc_id": psc_id,
            "profiles": [
                {
                    "profile_id": item.profile_id,
                    "report_family": item.report_family,
                    "version": item.version,
                    "source_format": item.source_format,
                    "expected_fields": list(item.expected_fields),
                    "native_identifiers": list(item.native_identifiers),
                    "schema_identity": item.schema_identity,
                    "fingerprints": item.fingerprints,
                    "coverage_rules": item.coverage_rules,
                    "acquisition_methods": list(item.acquisition_methods),
                    "active": item.active,
                    "effective_from": item.effective_from.isoformat() if item.effective_from else None,
                    "effective_to": item.effective_to.isoformat() if item.effective_to else None,
                }
                for item in profiles
            ],
        }
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/{psc_id}/transition")
@with_workspace_rls_context
def transition_psc(
    workspace_id: int,
    psc_id: str,
    request: TransitionPSCRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _operator(workspace_id, db, current_user)
    try:
        context = provider_source_context_service.transition(
            workspace_id=workspace_id,
            psc_id=psc_id,
            target=request.target_state,
            actor_type=request.actor_type,
            actor_id=str(current_user.id),
            reason=request.reason,
            metadata=request.metadata,
        )
        _record_provider_source_context_notification(
            db,
            workspace_id=workspace_id,
            context=context,
            allowed_event_types=("PSC_STATE_CHANGED",),
        )
        return _serialize(context)
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{psc_id}/capabilities")
@with_workspace_rls_context
def register_capability(
    workspace_id: int,
    psc_id: str,
    request: CapabilityRegistrationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _operator(workspace_id, db, current_user)
    try:
        capability = ProviderCapability(
            capability_key=request.capability_key,
            workspace_id=workspace_id,
            psc_id=psc_id,
            evidence_domain=request.evidence_domain,
            record_types=tuple(request.record_types),
            fields=tuple(request.fields),
            acquisition_engines=tuple(request.acquisition_engines),
            supported_operations=tuple(request.supported_operations),
            historical_coverage=dict(request.historical_coverage),
            state=request.state,
            discovered_at=request.discovered_at,
            effective_from=request.effective_from,
            effective_to=request.effective_to,
            evidence_basis=request.evidence_basis,
            notes=request.notes,
        )
        provider_source_context_service.register_capability(capability)
        return capability.__dict__ if hasattr(capability, "__dict__") else {
            "capability_key": capability.capability_key,
            "evidence_domain": capability.evidence_domain,
            "state": capability.state.value,
            "acquisition_engines": [x.value for x in capability.acquisition_engines],
        }
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/{psc_id}/evidence-profiles")
@with_workspace_rls_context
def register_evidence_profile(
    workspace_id: int,
    psc_id: str,
    request: EvidenceProfileRegistrationRequest,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
):
    _operator(workspace_id, db, current_user)
    profile = ProviderEvidenceProfile(
        profile_id=f"peprofile:{psc_id}:{request.report_family}:{request.version}",
        workspace_id=workspace_id,
        psc_id=psc_id,
        report_family=request.report_family,
        version=request.version,
        source_format=request.source_format,
        expected_fields=tuple(request.expected_fields),
        native_identifiers=tuple(request.native_identifiers),
        schema_identity=request.schema_identity,
        fingerprints=dict(request.fingerprints),
        coverage_rules=dict(request.coverage_rules),
        acquisition_methods=tuple(request.acquisition_methods),
        active=request.active,
        effective_from=request.effective_from,
        effective_to=request.effective_to,
    )
    try:
        result = provider_source_context_service.register_evidence_profile(profile)
        return {
            "profile_id": result.profile_id,
            "psc_id": result.psc_id,
            "report_family": result.report_family,
            "version": result.version,
            "active": result.active,
        }
    except (ValueError, KeyError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


__all__ = ["router"]
