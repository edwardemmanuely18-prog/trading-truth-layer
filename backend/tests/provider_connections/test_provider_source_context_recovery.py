from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy.exc import IntegrityError

from app.services.provider_source_context.models.domain import (
    ProviderSourceConnectionBinding,
    ProviderSourceContext,
    SourceIdentity,
    SourceProvenance,
)
from app.services.provider_source_context.models.enums import (
    BindingState,
    PSCState,
    ProvenanceStatus,
    SourceRole,
)
from app.services.provider_source_context.service import ProviderSourceContextService


def _retained_context() -> ProviderSourceContext:
    now = datetime(2026, 12, 28, 12, 0, tzinfo=timezone.utc)
    connection_id = "42:MetaTrader 5:MT5 Demo"
    return ProviderSourceContext(
        psc_id="psc:retained-mt5-demo",
        workspace_id=42,
        source_key=f"42|metatrader 5|mt5 demo|demo|{connection_id}",
        source_identity=SourceIdentity(
            provider_id="MetaTrader 5",
            provider_name="MetaTrader 5",
            vendor="MetaTrader 5",
            system_name="MT5 Demo",
            environment="demo",
            external_source_reference=connection_id,
        ),
        source_role=SourceRole.TRADING,
        provenance=SourceProvenance(
            status=ProvenanceStatus.PARTIAL,
            connection_reference=connection_id,
            observed_at=now,
        ),
        state=PSCState.DRAFT,
        current_version=1,
        created_at=now,
        updated_at=now,
    )


def _connection() -> SimpleNamespace:
    return SimpleNamespace(
        id="42:MetaTrader 5:MT5 Demo",
        workspace_id=42,
        provider="MetaTrader 5",
        connection_name="MT5 Demo",
        engine="desktop_trading_engine",
        environment=SimpleNamespace(value="demo"),
        connected=False,
    )


class RetainedContextRepository:
    def __init__(self, context: ProviderSourceContext, *, source_key_reads: list[ProviderSourceContext | None]):
        self.context = context
        self.source_key_reads = list(source_key_reads)
        self.source_key_read_count = 0
        self.created_contexts = 0
        self.bindings: dict[tuple[int, str], ProviderSourceConnectionBinding] = {}

    def get_by_provider_connection_id(self, workspace_id: int, provider_connection_id: str):
        binding = self.bindings.get((workspace_id, provider_connection_id))
        if binding is None or binding.state != BindingState.ACTIVE:
            return None
        return self.context

    def get_by_source_key(self, workspace_id: int, source_key: str):
        self.source_key_read_count += 1
        if workspace_id != self.context.workspace_id or source_key != self.context.source_key:
            return None
        index = min(self.source_key_read_count - 1, len(self.source_key_reads) - 1)
        return self.source_key_reads[index]

    def bind_connection(self, binding: ProviderSourceConnectionBinding) -> None:
        key = (binding.workspace_id, binding.provider_connection_id)
        existing = self.bindings.get(key)
        if existing is not None:
            self.bindings[key] = ProviderSourceConnectionBinding(
                binding_id=existing.binding_id,
                workspace_id=binding.workspace_id,
                psc_id=binding.psc_id,
                provider_connection_id=binding.provider_connection_id,
                role=binding.role,
                state=BindingState.ACTIVE,
                credential_reference=existing.credential_reference,
                effective_from=existing.effective_from,
                authorization={**existing.authorization, **binding.authorization},
                notes=binding.notes or existing.notes,
            )
        else:
            self.bindings[key] = binding

    def get_active_connection_binding(self, *, workspace_id: int, provider_connection_id: str):
        binding = self.bindings.get((workspace_id, provider_connection_id))
        if binding is None or binding.state != BindingState.ACTIVE:
            return None
        return {
            "binding_id": binding.binding_id,
            "credential_reference": binding.credential_reference,
            "effective_from": binding.effective_from,
            "authorization": binding.authorization,
            "notes": binding.notes,
        }


def test_ensure_for_connection_reuses_retained_psc_and_reactivates_inactive_binding():
    context = _retained_context()
    repository = RetainedContextRepository(context, source_key_reads=[context])
    inactive = ProviderSourceConnectionBinding(
        binding_id="psc-binding:existing",
        workspace_id=42,
        psc_id=context.psc_id,
        provider_connection_id="42:MetaTrader 5:MT5 Demo",
        state=BindingState.INACTIVE,
        effective_to=datetime(2026, 12, 28, 11, 0, tzinfo=timezone.utc),
    )
    repository.bindings[(42, "42:MetaTrader 5:MT5 Demo")] = inactive
    service = ProviderSourceContextService(repository=repository)

    resolved = service.ensure_for_connection(_connection())

    active = repository.bindings[(42, "42:MetaTrader 5:MT5 Demo")]
    assert resolved.psc_id == context.psc_id
    assert resolved.source_key == context.source_key
    assert active.state is BindingState.ACTIVE
    assert active.binding_id == inactive.binding_id
    assert repository.created_contexts == 0
    assert repository.source_key_read_count == 1


def test_ensure_for_connection_recovers_concurrent_duplicate_source_key_insert(monkeypatch):
    context = _retained_context()
    repository = RetainedContextRepository(context, source_key_reads=[None, context])
    service = ProviderSourceContextService(repository=repository)

    def simulate_unique_source_key_race(**_kwargs):
        raise IntegrityError(
            "INSERT INTO provider_source_contexts",
            {},
            Exception('duplicate key value violates unique constraint "uq_psc_workspace_source_key"'),
        )

    monkeypatch.setattr(service, "create", simulate_unique_source_key_race)

    resolved = service.ensure_for_connection(_connection())

    active = repository.bindings[(42, "42:MetaTrader 5:MT5 Demo")]
    assert resolved.psc_id == context.psc_id
    assert active.state is BindingState.ACTIVE
    assert repository.source_key_read_count == 2
