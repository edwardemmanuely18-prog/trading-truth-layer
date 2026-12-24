from __future__ import annotations

from datetime import datetime, timezone
import uuid
from typing import Any

from sqlalchemy.orm import Session

from app.core.db import SessionLocal

from .models.domain import (
    AuthorityPosture,
    HealthSnapshot,
    ProviderCapability,
    ProviderEvidenceProfile,
    ProviderSourceConnectionBinding,
    ProviderSourceContext,
    RepresentationContext,
    ScopeDefinition,
    SourceIdentity,
    SourceProvenance,
)
from .models.enums import (
    AcquisitionEngine,
    BindingRole,
    BindingState,
    CapabilityState,
    PSCState,
    ProvenanceStatus,
    SourceAuthorityBasis,
    SourceLifecycleActorType,
    SourceRole,
)
from .models.persistence import (
    ProviderCapabilityModel,
    ProviderEvidenceProfileModel,
    ProviderSourceConnectionBindingModel,
    ProviderSourceContextEventModel,
    ProviderSourceContextModel,
    ProviderSourceContextVersionModel,
)


class ProviderSourceContextRepository:
    """Tenant-scoped durable repository for PSC and its contextual subdomains."""

    def __init__(self, session_factory=SessionLocal) -> None:
        self.session_factory = session_factory

    def _session(self) -> Session:
        return self.session_factory()

    @staticmethod
    def _dt(value: datetime | None) -> datetime | None:
        return value

    @staticmethod
    def _context_to_model(context: ProviderSourceContext) -> ProviderSourceContextModel:
        return ProviderSourceContextModel(
            psc_id=context.psc_id,
            workspace_id=context.workspace_id,
            source_key=context.source_key,
            provider_id=context.source_identity.provider_id,
            provider_name=context.source_identity.provider_name,
            vendor=context.source_identity.vendor,
            system_name=context.source_identity.system_name,
            environment=context.source_identity.environment,
            source_type=context.source_identity.source_type,
            external_source_reference=context.source_identity.external_source_reference,
            provider_version=context.source_identity.provider_version,
            schema_identity=context.source_identity.schema_identity,
            source_role=context.source_role.value,
            state=context.state.value,
            current_version=context.current_version,
            scope_json=context.scope.as_dict(),
            representation_json=context.representation.as_dict(),
            authority_json=context.authority.as_dict(),
            provenance_json=context.provenance.as_dict(),
            health_json=context.health.as_dict(),
            created_by=context.created_by,
            created_at=context.created_at,
            updated_at=context.updated_at,
            revoked_at=context.revoked_at,
            archived_at=context.archived_at,
        )

    @staticmethod
    def _context_from_model(row: ProviderSourceContextModel) -> ProviderSourceContext:
        scope = row.scope_json or {}
        representation = row.representation_json or {}
        authority = row.authority_json or {}
        provenance = row.provenance_json or {}
        health = row.health_json or {}
        return ProviderSourceContext(
            psc_id=row.psc_id,
            workspace_id=row.workspace_id,
            source_key=row.source_key,
            source_identity=SourceIdentity(
                provider_id=row.provider_id,
                provider_name=row.provider_name,
                vendor=row.vendor,
                system_name=row.system_name,
                environment=row.environment,
                source_type=row.source_type,
                external_source_reference=row.external_source_reference,
                provider_version=row.provider_version,
                schema_identity=row.schema_identity,
            ),
            source_role=SourceRole(row.source_role),
            scope=ScopeDefinition(
                entity_ids=tuple(scope.get("entity_ids", [])),
                account_ids=tuple(scope.get("account_ids", [])),
                portfolio_ids=tuple(scope.get("portfolio_ids", [])),
                strategy_ids=tuple(scope.get("strategy_ids", [])),
                vehicle_ids=tuple(scope.get("vehicle_ids", [])),
                instrument_ids=tuple(scope.get("instrument_ids", [])),
                symbols=tuple(scope.get("symbols", [])),
                asset_classes=tuple(scope.get("asset_classes", [])),
                currencies=tuple(scope.get("currencies", [])),
                jurisdictions=tuple(scope.get("jurisdictions", [])),
                period_start=datetime.fromisoformat(scope["period_start"]) if scope.get("period_start") else None,
                period_end=datetime.fromisoformat(scope["period_end"]) if scope.get("period_end") else None,
                population_description=scope.get("population_description"),
                ongoing=bool(scope.get("ongoing", False)),
            ),
            representation=RepresentationContext(
                subject_type=representation.get("subject_type"),
                subject_ids=tuple(representation.get("subject_ids", [])),
                account_ids=tuple(representation.get("account_ids", [])),
                portfolio_ids=tuple(representation.get("portfolio_ids", [])),
                strategy_ids=tuple(representation.get("strategy_ids", [])),
                vehicle_ids=tuple(representation.get("vehicle_ids", [])),
                representation_notes=representation.get("representation_notes"),
            ),
            authority=AuthorityPosture(
                basis=SourceAuthorityBasis(authority.get("basis", SourceAuthorityBasis.UNKNOWN.value)),
                authority_status=ProvenanceStatus(authority.get("authority_status", ProvenanceStatus.UNESTABLISHED.value)),
                source_control=authority.get("source_control"),
                independence=authority.get("independence"),
                dependency=authority.get("dependency"),
                declared_by=authority.get("declared_by"),
                notes=authority.get("notes"),
            ),
            provenance=SourceProvenance(
                status=ProvenanceStatus(provenance.get("status", ProvenanceStatus.UNESTABLISHED.value)),
                acquisition_engines=tuple(AcquisitionEngine(x) for x in provenance.get("acquisition_engines", [])),
                acquisition_methods=tuple(provenance.get("acquisition_methods", [])),
                source_reference=provenance.get("source_reference"),
                connection_reference=provenance.get("connection_reference"),
                raw_source_reference=provenance.get("raw_source_reference"),
                provider_controlled=bool(provenance.get("provider_controlled", False)),
                observed_at=datetime.fromisoformat(provenance["observed_at"]) if provenance.get("observed_at") else None,
                notes=provenance.get("notes"),
            ),
            state=PSCState(row.state),
            current_version=row.current_version,
            health=HealthSnapshot(
                state=health.get("state", "UNKNOWN"),
                observed_at=datetime.fromisoformat(health["observed_at"]) if health.get("observed_at") else datetime.now(timezone.utc),
                last_successful_acquisition_at=(
                    datetime.fromisoformat(health["last_successful_acquisition_at"])
                    if health.get("last_successful_acquisition_at") else None
                ),
                degradation_reason=health.get("degradation_reason"),
                details=dict(health.get("details") or {}),
            ),
            created_by=row.created_by,
            created_at=row.created_at,
            updated_at=row.updated_at,
            revoked_at=row.revoked_at,
            archived_at=row.archived_at,
        )

    def create(self, context: ProviderSourceContext) -> ProviderSourceContext:
        db = self._session()
        try:
            existing = (
                db.query(ProviderSourceContextModel)
                .filter(
                    ProviderSourceContextModel.psc_id == context.psc_id,
                    ProviderSourceContextModel.workspace_id == int(context.workspace_id),
                )
                .first()
            )
            if existing is not None:
                raise ValueError("provider_source_context_already_exists_in_workspace")
            db.add(self._context_to_model(context))
            db.commit()
            return context
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def get(
        self,
        workspace_id: int,
        psc_id: str,
        *,
        db_session: Session | None = None,
    ) -> ProviderSourceContext | None:
        owns_session = db_session is None
        db = db_session if db_session is not None else self._session()
        try:
            row = (
                db.query(ProviderSourceContextModel)
                .filter(
                    ProviderSourceContextModel.workspace_id == workspace_id,
                    ProviderSourceContextModel.psc_id == psc_id,
                )
                .first()
            )
            return self._context_from_model(row) if row else None
        finally:
            if owns_session:
                db.close()

    def list(self, workspace_id: int) -> list[ProviderSourceContext]:
        db = self._session()
        try:
            rows = (
                db.query(ProviderSourceContextModel)
                .filter(ProviderSourceContextModel.workspace_id == workspace_id)
                .order_by(ProviderSourceContextModel.created_at.asc())
                .all()
            )
            return [self._context_from_model(row) for row in rows]
        finally:
            db.close()

    def get_by_source_key(
        self,
        workspace_id: int,
        source_key: str,
    ) -> ProviderSourceContext | None:
        db = self._session()
        try:
            row = (
                db.query(ProviderSourceContextModel)
                .filter(
                    ProviderSourceContextModel.workspace_id == workspace_id,
                    ProviderSourceContextModel.source_key == source_key,
                )
                .first()
            )
            return self._context_from_model(row) if row else None
        finally:
            db.close()

    def get_by_provider_connection_id(
        self,
        workspace_id: int,
        provider_connection_id: str,
        *,
        db_session: Session | None = None,
    ) -> ProviderSourceContext | None:
        """Read a connection's PSC through the request's verified RLS session."""
        owns_session = db_session is None
        db = db_session if db_session is not None else self._session()
        try:
            row = (
                db.query(ProviderSourceContextModel)
                .join(
                    ProviderSourceConnectionBindingModel,
                    ProviderSourceConnectionBindingModel.psc_id == ProviderSourceContextModel.psc_id,
                )
                .filter(
                    ProviderSourceContextModel.workspace_id == int(workspace_id),
                    ProviderSourceConnectionBindingModel.workspace_id == int(workspace_id),
                    ProviderSourceConnectionBindingModel.provider_connection_id == str(provider_connection_id),
                    ProviderSourceConnectionBindingModel.state == BindingState.ACTIVE.value,
                )
                .order_by(ProviderSourceConnectionBindingModel.effective_from.desc())
                .first()
            )
            return self._context_from_model(row) if row else None
        finally:
            if owns_session:
                db.close()

    def get_active_connection_binding(
        self,
        workspace_id: int,
        provider_connection_id: str,
        *,
        db_session: Session | None = None,
    ) -> dict[str, Any] | None:
        """Return the active PSC binding using the supplied RLS session when available."""
        owns_session = db_session is None
        db = db_session if db_session is not None else self._session()
        try:
            row = (
                db.query(ProviderSourceConnectionBindingModel)
                .filter(
                    ProviderSourceConnectionBindingModel.workspace_id == int(workspace_id),
                    ProviderSourceConnectionBindingModel.provider_connection_id == str(provider_connection_id),
                    ProviderSourceConnectionBindingModel.state == BindingState.ACTIVE.value,
                )
                .order_by(ProviderSourceConnectionBindingModel.effective_from.desc())
                .first()
            )
            if row is None:
                return None
            return {
                "binding_id": row.binding_id,
                "workspace_id": row.workspace_id,
                "psc_id": row.psc_id,
                "provider_connection_id": row.provider_connection_id,
                "role": row.binding_role,
                "state": row.state,
                "credential_reference": row.credential_reference,
                "effective_from": row.effective_from,
                "effective_to": row.effective_to,
                "authorization": dict(row.authorization_json or {}),
                "notes": row.notes,
            }
        finally:
            if owns_session:
                db.close()

    def update(
        self,
        context: ProviderSourceContext,
        *,
        db_session: Session | None = None,
    ) -> None:
        owns_session = db_session is None
        db = db_session if db_session is not None else self._session()
        try:
            row = (
                db.query(ProviderSourceContextModel)
                .filter(
                    ProviderSourceContextModel.workspace_id == context.workspace_id,
                    ProviderSourceContextModel.psc_id == context.psc_id,
                )
                .first()
            )
            if row is None:
                raise KeyError(f"PSC not found: {context.psc_id}")
            mapped = self._context_to_model(context)
            for field_name in (
                "source_key", "provider_id", "provider_name", "vendor", "system_name",
                "environment", "source_type", "external_source_reference", "provider_version",
                "schema_identity", "source_role", "state", "current_version",
                "scope_json", "representation_json", "authority_json", "provenance_json",
                "health_json", "created_by", "updated_at", "revoked_at", "archived_at",
            ):
                setattr(row, field_name, getattr(mapped, field_name))
            if owns_session:
                db.commit()
            else:
                db.flush()
        except Exception:
            if owns_session:
                db.rollback()
            raise
        finally:
            if owns_session:
                db.close()

    def record_version(
        self,
        *,
        context: ProviderSourceContext,
        snapshot_hash: str,
        snapshot_json: dict[str, Any],
        change_type: str,
        change_reason: str | None,
        actor_type: SourceLifecycleActorType,
        actor_id: str | None,
        effective_at: datetime,
        db_session: Session | None = None,
    ) -> None:
        owns_session = db_session is None
        db = db_session if db_session is not None else self._session()
        try:
            db.add(
                ProviderSourceContextVersionModel(
                    psc_id=context.psc_id,
                    workspace_id=context.workspace_id,
                    version_number=context.current_version,
                    snapshot_hash=snapshot_hash,
                    snapshot_json=snapshot_json,
                    change_type=change_type,
                    change_reason=change_reason,
                    effective_at=effective_at,
                    actor_type=actor_type.value,
                    actor_id=actor_id,
                )
            )
            if owns_session:
                db.commit()
            else:
                db.flush()
        except Exception:
            if owns_session:
                db.rollback()
            raise
        finally:
            if owns_session:
                db.close()

    def record_event(
        self,
        *,
        event_id: str,
        workspace_id: int,
        psc_id: str,
        event_type: str,
        old_state: str | None,
        new_state: str | None,
        before_hash: str | None,
        after_hash: str | None,
        actor_type: SourceLifecycleActorType,
        actor_id: str | None,
        reason: str | None,
        metadata: dict[str, Any],
        occurred_at: datetime,
        db_session: Session | None = None,
    ) -> None:
        owns_session = db_session is None
        db = db_session if db_session is not None else self._session()
        try:
            db.add(
                ProviderSourceContextEventModel(
                    event_id=event_id,
                    workspace_id=workspace_id,
                    psc_id=psc_id,
                    event_type=event_type,
                    old_state=old_state,
                    new_state=new_state,
                    before_hash=before_hash,
                    after_hash=after_hash,
                    actor_type=actor_type.value,
                    actor_id=actor_id,
                    reason=reason,
                    metadata_json=metadata,
                    occurred_at=occurred_at,
                )
            )
            if owns_session:
                db.commit()
            else:
                db.flush()
        except Exception:
            if owns_session:
                db.rollback()
            raise
        finally:
            if owns_session:
                db.close()

    def update_provenance_and_bind_connection(
        self,
        *,
        context: ProviderSourceContext,
        expected_current_version: int,
        binding: ProviderSourceConnectionBinding,
        before_hash: str,
        snapshot_hash: str,
        snapshot_json: dict[str, Any],
        change_reason: str | None,
        actor_type: SourceLifecycleActorType,
        actor_id: str | None,
        event_id: str,
        effective_at: datetime,
        replace_existing: bool = False,
        db_session: Session | None = None,
    ) -> dict[str, Any]:
        """Persist one provenance version/event and its connection binding atomically."""
        owns_session = db_session is None
        db = db_session or self._session()
        try:
            psc_row = (
                db.query(ProviderSourceContextModel)
                .filter(
                    ProviderSourceContextModel.workspace_id == int(context.workspace_id),
                    ProviderSourceContextModel.psc_id == context.psc_id,
                )
                .with_for_update()
                .first()
            )
            if psc_row is None:
                raise KeyError(f"PSC not found: {context.psc_id}")
            if int(psc_row.current_version) != int(expected_current_version):
                raise RuntimeError("psc_version_conflict")

            psc_row.provenance_json = context.provenance.as_dict()
            psc_row.current_version = int(context.current_version)
            psc_row.updated_at = context.updated_at

            db.add(
                ProviderSourceContextVersionModel(
                    psc_id=context.psc_id,
                    workspace_id=context.workspace_id,
                    version_number=context.current_version,
                    snapshot_hash=snapshot_hash,
                    snapshot_json=snapshot_json,
                    change_type="CONNECTION_BINDING_PROVENANCE_UPDATED",
                    change_reason=change_reason,
                    effective_at=effective_at,
                    actor_type=actor_type.value,
                    actor_id=actor_id,
                )
            )
            db.add(
                ProviderSourceContextEventModel(
                    event_id=event_id,
                    workspace_id=context.workspace_id,
                    psc_id=context.psc_id,
                    event_type="PSC_CONNECTION_BINDING_PROVENANCE_UPDATED",
                    old_state=context.state.value,
                    new_state=context.state.value,
                    before_hash=before_hash,
                    after_hash=snapshot_hash,
                    actor_type=actor_type.value,
                    actor_id=actor_id,
                    reason=change_reason,
                    metadata_json={"operation": "desktop_agent_binding_provenance_update"},
                    occurred_at=effective_at,
                )
            )

            existing = (
                db.query(ProviderSourceConnectionBindingModel)
                .filter(
                    ProviderSourceConnectionBindingModel.workspace_id == int(binding.workspace_id),
                    ProviderSourceConnectionBindingModel.psc_id == binding.psc_id,
                    ProviderSourceConnectionBindingModel.provider_connection_id == binding.provider_connection_id,
                )
                .with_for_update()
                .first()
            )
            if existing:
                existing_authorization = dict(existing.authorization_json or {})
                existing_agent_binding = existing_authorization.get("desktop_agent_binding")
                incoming_authorization = dict(binding.authorization or {})
                incoming_agent_binding = incoming_authorization.get("desktop_agent_binding")
                if isinstance(existing_agent_binding, dict) and isinstance(incoming_agent_binding, dict):
                    existing_agent = existing_agent_binding.get("agent") or {}
                    existing_installation = existing_agent_binding.get("installation") or {}
                    existing_account = existing_agent_binding.get("account") or {}
                    incoming_agent = incoming_agent_binding.get("agent") or {}
                    incoming_installation = incoming_agent_binding.get("installation") or {}
                    incoming_account = incoming_agent_binding.get("account") or {}
                    same_target = (
                        isinstance(existing_agent, dict)
                        and isinstance(existing_installation, dict)
                        and isinstance(incoming_agent, dict)
                        and isinstance(incoming_installation, dict)
                        and str(existing_agent.get("agent_id") or "") == str(incoming_agent.get("agent_id") or "")
                        and str(existing_installation.get("installation_id") or "") == str(incoming_installation.get("installation_id") or "")
                        and str((existing_account if isinstance(existing_account, dict) else {}).get("account_ref") or "")
                            == str((incoming_account if isinstance(incoming_account, dict) else {}).get("account_ref") or "")
                    )
                    if not same_target and not replace_existing:
                        raise RuntimeError("desktop_agent_binding_already_exists")

                previous_state = existing.state
                existing.binding_role = binding.role.value
                existing.state = binding.state.value
                if binding.credential_reference is not None:
                    existing.credential_reference = binding.credential_reference
                if previous_state != BindingState.ACTIVE.value and binding.state == BindingState.ACTIVE:
                    existing.effective_from = binding.effective_from
                existing.effective_to = binding.effective_to
                existing.authorization_json = {
                    **(existing.authorization_json or {}),
                    **binding.authorization,
                }
                existing.notes = binding.notes or existing.notes
                persisted = {
                    "binding_id": existing.binding_id,
                    "credential_reference": existing.credential_reference,
                    "effective_from": existing.effective_from,
                    "authorization": dict(existing.authorization_json or {}),
                    "notes": existing.notes,
                }
            else:
                db.add(
                    ProviderSourceConnectionBindingModel(
                        binding_id=binding.binding_id,
                        workspace_id=binding.workspace_id,
                        psc_id=binding.psc_id,
                        provider_connection_id=binding.provider_connection_id,
                        binding_role=binding.role.value,
                        state=binding.state.value,
                        credential_reference=binding.credential_reference,
                        effective_from=binding.effective_from,
                        effective_to=binding.effective_to,
                        authorization_json=dict(binding.authorization or {}),
                        notes=binding.notes,
                    )
                )
                persisted = {
                    "binding_id": binding.binding_id,
                    "credential_reference": binding.credential_reference,
                    "effective_from": binding.effective_from,
                    "authorization": dict(binding.authorization or {}),
                    "notes": binding.notes,
                }

            if owns_session:
                db.commit()
            else:
                db.flush()
            return persisted
        except Exception:
            if owns_session:
                db.rollback()
            raise
        finally:
            if owns_session:
                db.close()

    def bind_connection(self, binding: ProviderSourceConnectionBinding) -> None:
        db = self._session()
        try:
            existing = (
                db.query(ProviderSourceConnectionBindingModel)
                .filter(
                    ProviderSourceConnectionBindingModel.workspace_id == int(binding.workspace_id),
                    ProviderSourceConnectionBindingModel.psc_id == binding.psc_id,
                    ProviderSourceConnectionBindingModel.provider_connection_id == binding.provider_connection_id,
                )
                .first()
            )
            if existing:
                previous_state = existing.state
                existing.binding_role = binding.role.value
                existing.state = binding.state.value
                # An authorization-only refresh must not erase an existing
                # credential reference owned by the Provider Connections boundary.
                if binding.credential_reference is not None:
                    existing.credential_reference = binding.credential_reference
                if previous_state != BindingState.ACTIVE.value and binding.state == BindingState.ACTIVE:
                    existing.effective_from = binding.effective_from
                existing.effective_to = binding.effective_to
                existing.authorization_json = {
                    **(existing.authorization_json or {}),
                    **binding.authorization,
                }
                existing.notes = binding.notes or existing.notes
            else:
                db.add(
                    ProviderSourceConnectionBindingModel(
                        binding_id=binding.binding_id,
                        workspace_id=binding.workspace_id,
                        psc_id=binding.psc_id,
                        provider_connection_id=binding.provider_connection_id,
                        binding_role=binding.role.value,
                        state=binding.state.value,
                        credential_reference=binding.credential_reference,
                        effective_from=binding.effective_from,
                        effective_to=binding.effective_to,
                        authorization_json=binding.authorization,
                        notes=binding.notes,
                    )
                )
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def deactivate_connection_bindings(
        self,
        *,
        workspace_id: int,
        provider_connection_id: str,
        actor_id: str | None = None,
        reason: str = "Provider Connection deleted.",
    ) -> int:
        """Deactivate active PSC bindings while preserving PSC and audit history.

        This operation is idempotent. It never deletes Provider Source Contexts,
        versions, capabilities, evidence profiles or events.
        """
        now = datetime.now(timezone.utc)
        db = self._session()
        try:
            rows = (
                db.query(ProviderSourceConnectionBindingModel)
                .filter(
                    ProviderSourceConnectionBindingModel.workspace_id == int(workspace_id),
                    ProviderSourceConnectionBindingModel.provider_connection_id == str(provider_connection_id),
                    ProviderSourceConnectionBindingModel.state == "ACTIVE",
                )
                .with_for_update()
                .all()
            )
            for row in rows:
                row.state = "INACTIVE"
                row.effective_to = now
                db.add(
                    ProviderSourceContextEventModel(
                        event_id=f"psc-event:{uuid.uuid4()}",
                        workspace_id=int(workspace_id),
                        psc_id=row.psc_id,
                        event_type="PROVIDER_CONNECTION_BINDING_DEACTIVATED",
                        old_state="ACTIVE",
                        new_state="INACTIVE",
                        before_hash=None,
                        after_hash=None,
                        actor_type="USER" if actor_id else "SYSTEM",
                        actor_id=str(actor_id) if actor_id else None,
                        reason=str(reason),
                        metadata_json={
                            "provider_connection_id": str(provider_connection_id),
                            "binding_id": row.binding_id,
                            "binding_role": row.binding_role,
                            "psc_history_retained": True,
                        },
                        occurred_at=now,
                    )
                )
            db.commit()
            return len(rows)
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def upsert_capability(self, capability: ProviderCapability) -> None:
        db = self._session()
        try:
            row = (
                db.query(ProviderCapabilityModel)
                .filter(
                    ProviderCapabilityModel.workspace_id == int(capability.workspace_id),
                    ProviderCapabilityModel.psc_id == capability.psc_id,
                    ProviderCapabilityModel.capability_key == capability.capability_key,
                )
                .first()
            )
            values = dict(
                workspace_id=capability.workspace_id,
                psc_id=capability.psc_id,
                capability_key=capability.capability_key,
                evidence_domain=capability.evidence_domain,
                record_types_json=list(capability.record_types),
                fields_json=list(capability.fields),
                acquisition_engines_json=[x.value for x in capability.acquisition_engines],
                supported_operations_json=list(capability.supported_operations),
                historical_coverage_json=dict(capability.historical_coverage),
                state=capability.state.value,
                discovered_at=capability.discovered_at,
                effective_from=capability.effective_from,
                effective_to=capability.effective_to,
                evidence_basis=capability.evidence_basis,
                notes=capability.notes,
            )
            if row is None:
                db.add(ProviderCapabilityModel(**values))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def upsert_evidence_profile(self, profile: ProviderEvidenceProfile) -> None:
        db = self._session()
        try:
            row = (
                db.query(ProviderEvidenceProfileModel)
                .filter(
                    ProviderEvidenceProfileModel.profile_id == profile.profile_id,
                    ProviderEvidenceProfileModel.workspace_id == int(profile.workspace_id),
                )
                .first()
            )
            values = dict(
                profile_id=profile.profile_id,
                workspace_id=profile.workspace_id,
                psc_id=profile.psc_id,
                report_family=profile.report_family,
                version=profile.version,
                source_format=profile.source_format,
                expected_fields_json=list(profile.expected_fields),
                native_identifiers_json=list(profile.native_identifiers),
                schema_identity=profile.schema_identity,
                fingerprints_json=dict(profile.fingerprints),
                coverage_rules_json=dict(profile.coverage_rules),
                acquisition_methods_json=list(profile.acquisition_methods),
                active=profile.active,
                effective_from=profile.effective_from,
                effective_to=profile.effective_to,
                created_at=profile.created_at,
                updated_at=profile.updated_at,
            )
            if row is None:
                db.add(ProviderEvidenceProfileModel(**values))
            else:
                for key, value in values.items():
                    setattr(row, key, value)
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def list_capabilities(self, workspace_id: int, psc_id: str) -> list[ProviderCapability]:
        db = self._session()
        try:
            rows = (
                db.query(ProviderCapabilityModel)
                .filter(
                    ProviderCapabilityModel.workspace_id == workspace_id,
                    ProviderCapabilityModel.psc_id == psc_id,
                )
                .order_by(ProviderCapabilityModel.capability_key.asc())
                .all()
            )
            return [
                ProviderCapability(
                    capability_key=row.capability_key,
                    workspace_id=row.workspace_id,
                    psc_id=row.psc_id,
                    evidence_domain=row.evidence_domain,
                    record_types=tuple(row.record_types_json or []),
                    fields=tuple(row.fields_json or []),
                    acquisition_engines=tuple(AcquisitionEngine(x) for x in (row.acquisition_engines_json or [])),
                    supported_operations=tuple(row.supported_operations_json or []),
                    historical_coverage=dict(row.historical_coverage_json or {}),
                    state=CapabilityState(row.state),
                    discovered_at=row.discovered_at,
                    effective_from=row.effective_from,
                    effective_to=row.effective_to,
                    evidence_basis=row.evidence_basis,
                    notes=row.notes,
                )
                for row in rows
            ]
        finally:
            db.close()

    def list_evidence_profiles(self, workspace_id: int, psc_id: str) -> list[ProviderEvidenceProfile]:
        db = self._session()
        try:
            rows = (
                db.query(ProviderEvidenceProfileModel)
                .filter(
                    ProviderEvidenceProfileModel.workspace_id == workspace_id,
                    ProviderEvidenceProfileModel.psc_id == psc_id,
                )
                .order_by(ProviderEvidenceProfileModel.report_family.asc(), ProviderEvidenceProfileModel.version.desc())
                .all()
            )
            return [
                ProviderEvidenceProfile(
                    profile_id=row.profile_id,
                    workspace_id=row.workspace_id,
                    psc_id=row.psc_id,
                    report_family=row.report_family,
                    version=row.version,
                    source_format=row.source_format,
                    expected_fields=tuple(row.expected_fields_json or []),
                    native_identifiers=tuple(row.native_identifiers_json or []),
                    schema_identity=row.schema_identity,
                    fingerprints=dict(row.fingerprints_json or {}),
                    coverage_rules=dict(row.coverage_rules_json or {}),
                    acquisition_methods=tuple(row.acquisition_methods_json or []),
                    active=bool(row.active),
                    effective_from=row.effective_from,
                    effective_to=row.effective_to,
                    created_at=row.created_at,
                    updated_at=row.updated_at,
                )
                for row in rows
            ]
        finally:
            db.close()


__all__ = ["ProviderSourceContextRepository"]
