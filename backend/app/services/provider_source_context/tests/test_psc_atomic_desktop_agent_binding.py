from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from app.services.provider_source_context.models.domain import (
    ProviderSourceContext,
    SourceIdentity,
    SourceProvenance,
)
from app.services.provider_source_context.models.enums import PSCState, ProvenanceStatus, SourceRole
from app.services.provider_source_context.service import ProviderSourceContextService


class RecordingRepository:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []

    def update_provenance_and_bind_connection(self, **kwargs: Any) -> dict[str, Any]:
        self.calls.append(kwargs)
        binding = kwargs["binding"]
        return {
            "binding_id": binding.binding_id,
            "credential_reference": "credential-ref://existing-connection",
            "effective_from": binding.effective_from,
            "authorization": dict(binding.authorization),
            "notes": binding.notes,
        }


def _context(state: PSCState = PSCState.ACTIVE) -> ProviderSourceContext:
    now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    return ProviderSourceContext(
        psc_id="psc:atomic-agent-test",
        workspace_id=42,
        source_key="42|mt5|mt5-live|live|connection-123",
        source_identity=SourceIdentity(
            provider_id="MetaTrader 5",
            provider_name="MetaTrader 5",
            vendor="MetaQuotes",
            system_name="MT5 Live",
            environment="live",
            external_source_reference="connection-123",
        ),
        source_role=SourceRole.TRADING,
        provenance=SourceProvenance(
            status=ProvenanceStatus.PARTIAL,
            observed_at=now,
        ),
        state=state,
        current_version=7,
        created_at=now,
        updated_at=now,
    )


def test_agent_binding_uses_one_atomic_psc_write_and_preserves_lifecycle_state() -> None:
    repository = RecordingRepository()
    service = ProviderSourceContextService(repository=repository)
    context = _context()
    request_session = object()
    authorization = {
        "desktop_agent_binding": {
            "agent": {"agent_id": "agent-opaque-id"},
            "installation": {"installation_id": "installation-opaque-id"},
            "account": {"account_ref": "account-opaque-id"},
        }
    }
    provenance = SourceProvenance(
        status=ProvenanceStatus.PARTIAL,
        acquisition_methods=("TTL_WINDOWS_AGENT_DISCOVERY",),
        observed_at=datetime(2026, 12, 14, 12, 1, tzinfo=timezone.utc),
        notes="Discovery only; provider verification remains separate.",
    )

    updated, binding = service.bind_desktop_agent_with_provenance(
        context=context,
        provider_connection_id="connection-123",
        provenance=provenance,
        authorization=authorization,
        actor_id="user-17",
        reason="Bind the approved Agent installation and account.",
        notes="Opaque references only.",
        replace_existing=False,
        db_session=request_session,
    )

    assert len(repository.calls) == 1
    call = repository.calls[0]
    assert call["db_session"] is request_session
    assert call["expected_current_version"] == 7
    assert call["context"].current_version == 8
    assert call["context"].state is PSCState.ACTIVE
    assert call["replace_existing"] is False
    assert call["binding"].authorization == authorization
    assert updated.current_version == 8
    assert updated.state is context.state
    assert binding.credential_reference == "credential-ref://existing-connection"
    assert binding.authorization == authorization


def test_agent_binding_passes_explicit_replacement_to_atomic_repository() -> None:
    repository = RecordingRepository()
    service = ProviderSourceContextService(repository=repository)

    _, _ = service.bind_desktop_agent_with_provenance(
        context=_context(),
        provider_connection_id="connection-123",
        provenance=SourceProvenance(
            status=ProvenanceStatus.PARTIAL,
            acquisition_methods=("TTL_WINDOWS_AGENT_DISCOVERY",),
        ),
        authorization={"desktop_agent_binding": {"agent": {"agent_id": "new-agent"}}},
        actor_id="user-17",
        reason="Explicitly replace the Agent binding.",
        notes="Replacement was confirmed by the user.",
        replace_existing=True,
    )

    assert len(repository.calls) == 1
    assert repository.calls[0]["replace_existing"] is True
    assert repository.calls[0]["db_session"] is None


def test_archived_psc_rejects_agent_binding_without_writing() -> None:
    repository = RecordingRepository()
    service = ProviderSourceContextService(repository=repository)

    with pytest.raises(ValueError, match="Archived PSC"):
        service.bind_desktop_agent_with_provenance(
            context=_context(PSCState.ARCHIVED),
            provider_connection_id="connection-123",
            provenance=SourceProvenance(
                status=ProvenanceStatus.PARTIAL,
                acquisition_methods=("TTL_WINDOWS_AGENT_DISCOVERY",),
            ),
            authorization={"desktop_agent_binding": {}},
            actor_id="user-17",
            reason="Archived records cannot be rebound.",
            notes="No write expected.",
        )

    assert repository.calls == []
