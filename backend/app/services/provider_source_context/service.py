from __future__ import annotations

import uuid
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.services.provider_connections.service import ProviderConnectionsService, provider_connections_service

from .capability import validate_capability
from .evidence_profile import normalize_evidence_profile
from .lifecycle import require_transition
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
    PSCState,
    ProvenanceStatus,
    SourceLifecycleActorType,
    SourceRole,
)
from .provenance import context_snapshot, context_snapshot_hash
from .repository import ProviderSourceContextRepository


_ENGINE_BY_CONNECTION_ENGINE: dict[str, AcquisitionEngine] = {
    "desktop_trading_engine": AcquisitionEngine.DESKTOP,
    "gateway_trading_engine": AcquisitionEngine.GATEWAY,
    "financial_engine": AcquisitionEngine.FINANCIAL,
    "provider_reporting_engine": AcquisitionEngine.REPORTING,
}

_ROLE_BY_ENGINE: dict[str, SourceRole] = {
    "desktop_trading_engine": SourceRole.TRADING,
    "gateway_trading_engine": SourceRole.TRADING,
    "financial_engine": SourceRole.FINANCIAL,
    "provider_reporting_engine": SourceRole.REPORTING,
}


class ProviderSourceContextService:
    """Institutional PSC orchestration layer; PSC remains contextual, not evidence."""

    def __init__(
        self,
        repository: ProviderSourceContextRepository | None = None,
        provider_connections: ProviderConnectionsService | None = None,
    ) -> None:
        self.repository = repository or ProviderSourceContextRepository()
        self.provider_connections = provider_connections or provider_connections_service

    @staticmethod
    def _utcnow() -> datetime:
        return datetime.now(timezone.utc)

    @staticmethod
    def _new_id(prefix: str) -> str:
        return f"{prefix}:{uuid.uuid4()}"

    @staticmethod
    def _source_key(*, workspace_id: int, provider: str, system_name: str, environment: str, provider_connection_id: str | None) -> str:
        connection = provider_connection_id or "unbound"
        return "|".join(
            [
                str(workspace_id),
                provider.strip().lower(),
                system_name.strip().lower(),
                environment.strip().lower(),
                connection,
            ]
        )

    def create(
        self,
        *,
        workspace_id: int,
        source_identity: SourceIdentity,
        source_role: SourceRole,
        scope: ScopeDefinition | None = None,
        representation: RepresentationContext | None = None,
        authority: AuthorityPosture | None = None,
        provenance: SourceProvenance | None = None,
        provider_connection_id: str | None = None,
        created_by: str | None = None,
    ) -> ProviderSourceContext:
        source_key = self._source_key(
            workspace_id=workspace_id,
            provider=source_identity.provider_id,
            system_name=source_identity.system_name,
            environment=source_identity.environment,
            provider_connection_id=provider_connection_id,
        )
        now = self._utcnow()
        context = ProviderSourceContext(
            psc_id=self._new_id("psc"),
            workspace_id=workspace_id,
            source_key=source_key,
            source_identity=source_identity,
            source_role=source_role,
            scope=scope or ScopeDefinition(),
            representation=representation or RepresentationContext(),
            authority=authority or AuthorityPosture(),
            provenance=provenance or SourceProvenance(observed_at=now),
            state=PSCState.DRAFT,
            current_version=1,
            health=HealthSnapshot(state="UNKNOWN", observed_at=now),
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        self.repository.create(context)
        self.repository.record_version(
            context=context,
            snapshot_hash=context_snapshot_hash(context),
            snapshot_json=context_snapshot(context),
            change_type="CREATED",
            change_reason="Initial Provider Source Context creation.",
            actor_type=SourceLifecycleActorType.USER if created_by else SourceLifecycleActorType.SYSTEM,
            actor_id=created_by,
            effective_at=now,
        )
        self.repository.record_event(
            event_id=self._new_id("psc-event"),
            workspace_id=workspace_id,
            psc_id=context.psc_id,
            event_type="PSC_CREATED",
            old_state=None,
            new_state=context.state.value,
            before_hash=None,
            after_hash=context_snapshot_hash(context),
            actor_type=SourceLifecycleActorType.USER if created_by else SourceLifecycleActorType.SYSTEM,
            actor_id=created_by,
            reason="Initial Provider Source Context creation.",
            metadata={},
            occurred_at=now,
        )
        if provider_connection_id:
            self.bind_connection(
                context=context,
                provider_connection_id=provider_connection_id,
            )
        return context

    def ensure_for_connection(
        self,
        connection: Any,
        *,
        created_by: str | None = None,
    ) -> ProviderSourceContext:
        """Resolve or establish the durable PSC bound to one Provider Connection.

        This method accepts the already-resolved ProviderConnection domain object
        so Provider Connections can establish PSC without recursively resolving
        themselves through this service.
        """
        provider_connection_id = str(connection.id)
        existing = self.repository.get_by_provider_connection_id(
            int(connection.workspace_id),
            provider_connection_id,
        )
        if existing is not None:
            return existing

        engine = str(getattr(connection, "engine", "") or "").strip().lower()
        role = _ROLE_BY_ENGINE.get(engine, SourceRole.TRADING)
        identity = SourceIdentity(
            provider_id=str(getattr(connection, "provider", "unknown") or "unknown"),
            provider_name=str(getattr(connection, "provider", "unknown") or "unknown"),
            vendor=str(getattr(connection, "provider", "unknown") or "unknown"),
            system_name=str(getattr(connection, "connection_name", None) or getattr(connection, "provider", "unknown") or "unknown"),
            environment=getattr(getattr(connection, "environment", None), "value", str(getattr(connection, "environment", "unknown"))),
            source_type="PROVIDER_BACKED",
            external_source_reference=provider_connection_id,
        )

        # A previous connection with this deterministic identity may have had
        # its PSC binding deactivated during deletion while the PSC itself was
        # deliberately retained as institutional history. Reuse that PSC and
        # reactivate its existing binding instead of inserting a duplicate
        # (workspace_id, source_key) row.
        source_key = self._source_key(
            workspace_id=int(connection.workspace_id),
            provider=identity.provider_id,
            system_name=identity.system_name,
            environment=identity.environment,
            provider_connection_id=provider_connection_id,
        )
        existing_context = self.repository.get_by_source_key(
            int(connection.workspace_id),
            source_key,
        )
        if existing_context is not None:
            if str(existing_context.source_identity.external_source_reference or "") != provider_connection_id:
                raise RuntimeError("provider_source_context_identity_conflict")
            self.bind_connection(
                context=existing_context,
                provider_connection_id=provider_connection_id,
            )
            return existing_context
        acquisition_engine = _ENGINE_BY_CONNECTION_ENGINE.get(engine)
        now = self._utcnow()
        provenance = SourceProvenance(
            status=ProvenanceStatus.PARTIAL,
            acquisition_engines=(acquisition_engine,) if acquisition_engine else (),
            acquisition_methods=(f"CONNECTED_{engine.upper()}" if engine else "CONNECTED_PROVIDER",),
            connection_reference=provider_connection_id,
            provider_controlled=(role == SourceRole.REPORTING),
            observed_at=now,
            notes="Connection establishes source access/context only; PSC does not certify artifact authenticity or claim truth.",
        )
        try:
            context = self.create(
                workspace_id=int(connection.workspace_id),
                source_identity=identity,
                source_role=role,
                provenance=provenance,
                provider_connection_id=provider_connection_id,
                created_by=created_by,
            )
        except IntegrityError:
            # Two create/recovery requests may both observe no PSC before
            # either commits. If the unique source-key insert loses that race,
            # resolve the winner and reactivate/reuse its binding.
            existing_context = self.repository.get_by_source_key(
                int(connection.workspace_id),
                source_key,
            )
            if existing_context is None:
                raise
            if str(existing_context.source_identity.external_source_reference or "") != provider_connection_id:
                raise RuntimeError("provider_source_context_identity_conflict")
            self.bind_connection(
                context=existing_context,
                provider_connection_id=provider_connection_id,
            )
            context = existing_context

        # A successfully persisted Provider Connection has established source
        # access, but the PSC remains non-ACTIVE until capabilities are known.
        if bool(getattr(connection, "connected", False)) and context.state == PSCState.DRAFT:
            context = self.discover_from_connection(
                workspace_id=context.workspace_id,
                psc_id=context.psc_id,
                actor_id=created_by,
                reason="Provider Connection established; PSC discovery initialized.",
            )
            context = self.establish(
                workspace_id=context.workspace_id,
                psc_id=context.psc_id,
                actor_id=created_by,
                reason="Provider Connection is connected; PSC source access established.",
                health_state="HEALTHY",
                discovery_details={
                    "provider_connection_id": provider_connection_id,
                    "engine": engine,
                },
            )
        return context

    def get_for_provider_connection(
        self,
        *,
        workspace_id: int,
        provider_connection_id: str,
        db_session: Any | None = None,
    ) -> ProviderSourceContext | None:
        return self.repository.get_by_provider_connection_id(
            workspace_id,
            provider_connection_id,
            db_session=db_session,
        )

    def get_connection_binding(
        self,
        *,
        workspace_id: int,
        provider_connection_id: str,
        db_session: Any | None = None,
    ) -> dict[str, Any] | None:
        """Return the active PSC binding through the caller's verified RLS session."""
        return self.repository.get_active_connection_binding(
            workspace_id=int(workspace_id),
            provider_connection_id=str(provider_connection_id),
            db_session=db_session,
        )

    def bind_desktop_agent_with_provenance(
        self,
        *,
        context: ProviderSourceContext,
        provider_connection_id: str,
        provenance: SourceProvenance,
        authorization: dict[str, Any],
        actor_id: str,
        reason: str,
        notes: str,
        replace_existing: bool = False,
        db_session: Session | None = None,
    ) -> tuple[ProviderSourceContext, ProviderSourceConnectionBinding]:
        """Atomically version PSC provenance and bind one discovered Agent target."""
        if context.state == PSCState.ARCHIVED:
            raise ValueError("Archived PSC cannot receive binding provenance updates.")

        now = self._utcnow()
        updated = replace(
            context,
            provenance=provenance,
            current_version=context.current_version + 1,
            updated_at=now,
        )
        binding = ProviderSourceConnectionBinding(
            binding_id=self._new_id("psc-binding"),
            workspace_id=context.workspace_id,
            psc_id=context.psc_id,
            provider_connection_id=str(provider_connection_id),
            role=BindingRole.PRIMARY,
            state=BindingState.ACTIVE,
            credential_reference=None,
            effective_from=now,
            authorization=dict(authorization or {}),
            notes=notes,
        )
        before_hash = context_snapshot_hash(context)
        after_hash = context_snapshot_hash(updated)
        persisted = self.repository.update_provenance_and_bind_connection(
            context=updated,
            expected_current_version=context.current_version,
            binding=binding,
            before_hash=before_hash,
            snapshot_hash=after_hash,
            snapshot_json=context_snapshot(updated),
            change_reason=reason,
            actor_type=SourceLifecycleActorType.USER,
            actor_id=actor_id,
            event_id=self._new_id("psc-event"),
            effective_at=now,
            replace_existing=replace_existing,
            db_session=db_session,
        )
        binding = replace(
            binding,
            binding_id=str(persisted["binding_id"]),
            credential_reference=persisted.get("credential_reference"),
            effective_from=persisted.get("effective_from") or binding.effective_from,
            authorization=dict(persisted.get("authorization") or binding.authorization),
            notes=persisted.get("notes") or binding.notes,
        )
        return updated, binding

    def update_binding_provenance(
        self,
        *,
        workspace_id: int,
        psc_id: str,
        provenance: SourceProvenance,
        actor_id: str | None = None,
        reason: str | None = None,
    ) -> ProviderSourceContext:
        """Record a provenance-only update without advancing PSC lifecycle state."""
        context = self.get(workspace_id=workspace_id, psc_id=psc_id)
        if context.state == PSCState.ARCHIVED:
            raise ValueError("Archived PSC cannot receive binding provenance updates.")

        now = self._utcnow()
        updated = replace(
            context,
            provenance=provenance,
            current_version=context.current_version + 1,
            updated_at=now,
        )
        before_hash = context_snapshot_hash(context)
        after_hash = context_snapshot_hash(updated)
        self.repository.update(updated)
        self.repository.record_version(
            context=updated,
            snapshot_hash=after_hash,
            snapshot_json=context_snapshot(updated),
            change_type="CONNECTION_BINDING_PROVENANCE_UPDATED",
            change_reason=reason,
            actor_type=SourceLifecycleActorType.USER,
            actor_id=actor_id,
            effective_at=now,
        )
        self.repository.record_event(
            event_id=self._new_id("psc-event"),
            workspace_id=updated.workspace_id,
            psc_id=updated.psc_id,
            event_type="PSC_CONNECTION_BINDING_PROVENANCE_UPDATED",
            old_state=context.state.value,
            new_state=updated.state.value,
            before_hash=before_hash,
            after_hash=after_hash,
            actor_type=SourceLifecycleActorType.USER,
            actor_id=actor_id,
            reason=reason,
            metadata={"operation": "desktop_agent_binding_provenance_update"},
            occurred_at=now,
        )
        return updated

    def deactivate_connection_bindings(
        self,
        *,
        workspace_id: int,
        provider_connection_id: str,
        actor_id: str | None = None,
        reason: str = "Provider Connection deleted.",
    ) -> int:
        """Deactivate the binding for a deleted connection without deleting PSC history."""
        return self.repository.deactivate_connection_bindings(
            workspace_id=workspace_id,
            provider_connection_id=provider_connection_id,
            actor_id=actor_id,
            reason=reason,
        )

    def create_from_provider_connection(
        self,
        *,
        workspace_id: int,
        provider_connection_id: str,
        created_by: str | None = None,
    ) -> ProviderSourceContext:
        detail = self.provider_connections.get_connection(
            workspace_id=workspace_id,
            connection_id=provider_connection_id,
        )
        engine = str(detail.get("engine") or "").strip().lower()
        role = _ROLE_BY_ENGINE.get(engine, SourceRole.TRADING)
        identity = SourceIdentity(
            provider_id=str(detail["provider"]),
            provider_name=str(detail["provider"]),
            vendor=str(detail["provider"]),
            system_name=str(detail.get("connection_name") or detail["provider"]),
            environment=str(detail.get("environment") or "unknown"),
            source_type="PROVIDER_BACKED",
            external_source_reference=provider_connection_id,
        )
        acquisition_engine = _ENGINE_BY_CONNECTION_ENGINE.get(engine)
        provenance = SourceProvenance(
            status=ProvenanceStatus.PARTIAL,
            acquisition_engines=(acquisition_engine,) if acquisition_engine else (),
            acquisition_methods=(f"CONNECTED_{engine.upper()}" if engine else "CONNECTED_PROVIDER",),
            connection_reference=provider_connection_id,
            provider_controlled=(role == SourceRole.REPORTING),
            observed_at=self._utcnow(),
            notes=(
                "Connection provides access/context only; this PSC does not certify artifacts or claim truth."
            ),
        )
        context = self.create(
            workspace_id=workspace_id,
            source_identity=identity,
            source_role=role,
            provenance=provenance,
            provider_connection_id=provider_connection_id,
            created_by=created_by,
        )
        return context

    def get(
        self,
        *,
        workspace_id: int,
        psc_id: str,
        db_session: Session | None = None,
    ) -> ProviderSourceContext:
        context = self.repository.get(workspace_id, psc_id, db_session=db_session)
        if context is None:
            raise KeyError(f"Provider Source Context not found: {psc_id}")
        return context

    def list(self, *, workspace_id: int) -> list[ProviderSourceContext]:
        return self.repository.list(workspace_id)

    def bind_connection(
        self,
        *,
        context: ProviderSourceContext,
        provider_connection_id: str,
        role: BindingRole = BindingRole.PRIMARY,
        credential_reference: str | None = None,
        authorization: dict[str, Any] | None = None,
        notes: str | None = None,
    ) -> ProviderSourceConnectionBinding:
        binding = ProviderSourceConnectionBinding(
            binding_id=self._new_id("psc-binding"),
            workspace_id=context.workspace_id,
            psc_id=context.psc_id,
            provider_connection_id=provider_connection_id,
            role=role,
            state=BindingState.ACTIVE,
            credential_reference=credential_reference,
            effective_from=self._utcnow(),
            authorization=dict(authorization or {}),
            notes=notes,
        )
        self.repository.bind_connection(binding)
        persisted = self.repository.get_active_connection_binding(
            workspace_id=context.workspace_id,
            provider_connection_id=provider_connection_id,
        )
        if persisted and persisted.get("binding_id"):
            binding = replace(
                binding,
                binding_id=str(persisted["binding_id"]),
                credential_reference=persisted.get("credential_reference"),
                effective_from=persisted.get("effective_from") or binding.effective_from,
                authorization=dict(persisted.get("authorization") or binding.authorization),
                notes=persisted.get("notes") or binding.notes,
            )
        return binding

    def discover_from_connection(
        self,
        *,
        workspace_id: int,
        psc_id: str,
        actor_id: str | None = None,
        reason: str | None = None,
        scope: ScopeDefinition | None = None,
        representation: RepresentationContext | None = None,
        authority: AuthorityPosture | None = None,
        provider_version: str | None = None,
        schema_identity: str | None = None,
        external_source_reference: str | None = None,
        provenance: SourceProvenance | None = None,
        db_session: Session | None = None,
    ) -> ProviderSourceContext:
        context = self.get(workspace_id=workspace_id, psc_id=psc_id, db_session=db_session)
        if context.state == PSCState.ARCHIVED:
            raise ValueError("Archived PSC cannot be rediscovered.")
        if context.state in {PSCState.DRAFT, PSCState.ESTABLISHED, PSCState.DEGRADED, PSCState.SUSPENDED}:
            target = PSCState.DISCOVERING if context.state == PSCState.DRAFT else PSCState.REFRESHING
            require_transition(context.state, target)
            context = self._transition(
                context=context,
                target=target,
                actor_type=SourceLifecycleActorType.SYSTEM,
                actor_id=actor_id,
                reason=reason or "Source discovery initiated.",
                metadata={"operation": "discover"},
                db_session=db_session,
            )
        if any(value is not None for value in (scope, representation, authority, provider_version, schema_identity, external_source_reference, provenance)):
            now = self._utcnow()
            identity = replace(
                context.source_identity,
                provider_version=provider_version or context.source_identity.provider_version,
                schema_identity=schema_identity or context.source_identity.schema_identity,
                external_source_reference=external_source_reference or context.source_identity.external_source_reference,
            )
            updated = replace(
                context,
                source_identity=identity,
                scope=scope or context.scope,
                representation=representation or context.representation,
                authority=authority or context.authority,
                provenance=provenance or context.provenance,
                current_version=context.current_version + 1,
                updated_at=now,
            )
            before_hash = context_snapshot_hash(context)
            after_hash = context_snapshot_hash(updated)
            self.repository.update(updated, db_session=db_session)
            self.repository.record_version(
                context=updated,
                snapshot_hash=after_hash,
                snapshot_json=context_snapshot(updated),
                change_type="DISCOVERY_CONTEXT_REFRESH",
                change_reason=reason,
                actor_type=SourceLifecycleActorType.SYSTEM,
                actor_id=actor_id,
                effective_at=now,
                db_session=db_session,
            )
            self.repository.record_event(
                event_id=self._new_id("psc-event"),
                workspace_id=updated.workspace_id,
                psc_id=updated.psc_id,
                event_type="PSC_DISCOVERY_CONTEXT_UPDATED",
                old_state=updated.state.value,
                new_state=updated.state.value,
                before_hash=before_hash,
                after_hash=after_hash,
                actor_type=SourceLifecycleActorType.SYSTEM,
                actor_id=actor_id,
                reason=reason,
                metadata={"operation": "discovery_context_update"},
                occurred_at=now,
                db_session=db_session,
            )
            context = updated
        return context

    def merge_account_ids(
        self,
        *,
        workspace_id: int,
        psc_id: str,
        account_ids: list[str] | tuple[str, ...],
        actor_id: str | None = None,
        reason: str | None = None,
    ) -> ProviderSourceContext:
        """
        Merge provider-discovered account identities into PSC scope and
        representation context without turning PSC into an account registry.

        The operation is additive and preserves all existing scope/context
        fields. PSC remains source context; Institutional Source Topology is
        still the canonical account identity registry.
        """
        context = self.get(
            workspace_id=workspace_id,
            psc_id=psc_id,
        )

        normalized = {
            str(value).strip()
            for value in (account_ids or ())
            if value is not None and str(value).strip()
        }

        if not normalized:
            return context

        merged_scope_ids = tuple(
            sorted(
                set(context.scope.account_ids)
                | normalized
            )
        )
        merged_representation_ids = tuple(
            sorted(
                set(context.representation.account_ids)
                | normalized
            )
        )

        if (
            merged_scope_ids == tuple(context.scope.account_ids)
            and merged_representation_ids
            == tuple(context.representation.account_ids)
        ):
            return context

        return self.discover_from_connection(
            workspace_id=workspace_id,
            psc_id=psc_id,
            actor_id=actor_id,
            reason=(
                reason
                or "Provider account identity discovery merged into PSC context."
            ),
            scope=replace(
                context.scope,
                account_ids=merged_scope_ids,
            ),
            representation=replace(
                context.representation,
                account_ids=merged_representation_ids,
            ),
        )

    def establish(
        self,
        *,
        workspace_id: int,
        psc_id: str,
        actor_id: str | None = None,
        reason: str | None = None,
        health_state: str = "HEALTHY",
        discovery_details: dict[str, Any] | None = None,
        db_session: Session | None = None,
    ) -> ProviderSourceContext:
        context = self.get(workspace_id=workspace_id, psc_id=psc_id, db_session=db_session)
        if context.state == PSCState.DISCOVERING:
            context = self._transition(
                context=context,
                target=PSCState.ESTABLISHING,
                actor_type=SourceLifecycleActorType.SYSTEM,
                actor_id=actor_id,
                reason=reason or "Source establishment started.",
                metadata={"operation": "establish"},
                db_session=db_session,
            )
        target = PSCState.ESTABLISHED
        if context.state == PSCState.REFRESHING:
            target = PSCState.ACTIVE
        else:
            require_transition(context.state, target)
        now = self._utcnow()
        health = replace(
            context.health,
            state=health_state,
            observed_at=now,
            details={**context.health.details, **(discovery_details or {})},
        )
        provenance = replace(
            context.provenance,
            status=ProvenanceStatus.PARTIAL,
            observed_at=now,
            notes=context.provenance.notes,
        )
        updated = replace(
            context,
            state=target,
            health=health,
            provenance=provenance,
            current_version=context.current_version + 1,
            updated_at=now,
        )
        before_hash = context_snapshot_hash(context)
        after_hash = context_snapshot_hash(updated)
        self.repository.update(updated, db_session=db_session)
        self.repository.record_version(
            context=updated,
            snapshot_hash=after_hash,
            snapshot_json=context_snapshot(updated),
            change_type="ESTABLISHED" if target == PSCState.ESTABLISHED else "REFRESHED",
            change_reason=reason,
            actor_type=SourceLifecycleActorType.SYSTEM,
            actor_id=actor_id,
            effective_at=now,
            db_session=db_session,
        )
        self.repository.record_event(
            event_id=self._new_id("psc-event"),
            workspace_id=updated.workspace_id,
            psc_id=updated.psc_id,
            event_type="PSC_ESTABLISHED" if target == PSCState.ESTABLISHED else "PSC_REFRESHED",
            old_state=context.state.value,
            new_state=updated.state.value,
            before_hash=before_hash,
            after_hash=after_hash,
            actor_type=SourceLifecycleActorType.SYSTEM,
            actor_id=actor_id,
            reason=reason,
            metadata=discovery_details or {},
            occurred_at=now,
            db_session=db_session,
        )
        return updated

    def activate(
        self,
        *,
        workspace_id: int,
        psc_id: str,
        actor_id: str | None = None,
        reason: str | None = None,
    ) -> ProviderSourceContext:
        context = self.get(workspace_id=workspace_id, psc_id=psc_id)
        require_transition(context.state, PSCState.ACTIVE)
        if not self.repository.list_capabilities(workspace_id, psc_id):
            raise ValueError("PSC activation requires at least one registered capability profile.")
        return self._transition(
            context=context,
            target=PSCState.ACTIVE,
            actor_type=SourceLifecycleActorType.SYSTEM,
            actor_id=actor_id,
            reason=reason or "PSC activated after capability registration.",
            metadata={"capability_count": len(self.repository.list_capabilities(workspace_id, psc_id))},
        )

    def transition(
        self,
        *,
        workspace_id: int,
        psc_id: str,
        target: PSCState,
        actor_type: SourceLifecycleActorType,
        actor_id: str | None = None,
        reason: str | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> ProviderSourceContext:
        return self._transition(
            context=self.get(workspace_id=workspace_id, psc_id=psc_id),
            target=target,
            actor_type=actor_type,
            actor_id=actor_id,
            reason=reason,
            metadata=metadata or {},
        )

    def _transition(
        self,
        *,
        context: ProviderSourceContext,
        target: PSCState,
        actor_type: SourceLifecycleActorType,
        actor_id: str | None,
        reason: str | None,
        metadata: dict[str, Any],
        db_session: Session | None = None,
    ) -> ProviderSourceContext:
        require_transition(context.state, target)
        now = self._utcnow()
        revoked_at = context.revoked_at
        archived_at = context.archived_at
        if target == PSCState.REVOKED:
            revoked_at = now
        if target == PSCState.ARCHIVED:
            archived_at = now
        updated = replace(
            context,
            state=target,
            current_version=context.current_version + (0 if context.state == target else 1),
            updated_at=now,
            revoked_at=revoked_at,
            archived_at=archived_at,
        )
        before_hash = context_snapshot_hash(context)
        after_hash = context_snapshot_hash(updated)
        self.repository.update(updated, db_session=db_session)
        self.repository.record_version(
            context=updated,
            snapshot_hash=after_hash,
            snapshot_json=context_snapshot(updated),
            change_type="STATE_TRANSITION",
            change_reason=reason,
            actor_type=actor_type,
            actor_id=actor_id,
            effective_at=now,
            db_session=db_session,
        )
        self.repository.record_event(
            event_id=self._new_id("psc-event"),
            workspace_id=updated.workspace_id,
            psc_id=updated.psc_id,
            event_type="PSC_STATE_CHANGED",
            old_state=context.state.value,
            new_state=updated.state.value,
            before_hash=before_hash,
            after_hash=after_hash,
            actor_type=actor_type,
            actor_id=actor_id,
            reason=reason,
            metadata=metadata,
            occurred_at=now,
            db_session=db_session,
        )
        return updated

    def register_capability(self, capability: ProviderCapability) -> ProviderCapability:
        validate_capability(capability)
        if self.repository.get(capability.workspace_id, capability.psc_id) is None:
            raise KeyError(f"PSC not found: {capability.psc_id}")
        self.repository.upsert_capability(capability)
        return capability

    def register_evidence_profile(self, profile: ProviderEvidenceProfile) -> ProviderEvidenceProfile:
        normalized = normalize_evidence_profile(profile)
        if self.repository.get(normalized.workspace_id, normalized.psc_id) is None:
            raise KeyError(f"PSC not found: {normalized.psc_id}")
        self.repository.upsert_evidence_profile(normalized)
        return normalized

    def capabilities(self, *, workspace_id: int, psc_id: str) -> list[ProviderCapability]:
        self.get(workspace_id=workspace_id, psc_id=psc_id)
        return self.repository.list_capabilities(workspace_id, psc_id)

    def evidence_profiles(self, *, workspace_id: int, psc_id: str) -> list[ProviderEvidenceProfile]:
        self.get(workspace_id=workspace_id, psc_id=psc_id)
        return self.repository.list_evidence_profiles(workspace_id, psc_id)


provider_source_context_service = ProviderSourceContextService()

__all__ = ["ProviderSourceContextService", "provider_source_context_service"]
