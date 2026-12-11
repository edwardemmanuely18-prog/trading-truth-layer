from __future__ import annotations

import json
import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

# The C2.7 collector intentionally exports only relevant source subtrees; the
# complete application model registry references unrelated files not included
# in that evidence snapshot. Load the target model module without executing
# the broad registry initializer so these focused unit tests stay isolated.
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")
_model_package = types.ModuleType("app.models")
_model_package.__path__ = [str(Path(__file__).resolve().parents[1] / "app" / "models")]
sys.modules.setdefault("app.models", _model_package)

import pytest
from sqlalchemy import create_engine
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from app.core.rls_context import (
    context_values,
    set_rls_platform_audit_context,
    set_rls_platform_user_directory_context,
    set_rls_user_context,
    set_rls_workspace_context,
)
from app.models.audit_event import AuditEvent
from app.services.market_environment.models.audit_event import MarketEnvironmentAuditEvent
from app.services.audit_service import (
    _safe_json,
    log_audit_event,
)


class RecordingSession:
    def __init__(self):
        self.added = []
        self.flush_count = 0

    def add(self, row):
        self.added.append(row)

    def flush(self):
        self.flush_count += 1

    def commit(self):  # pragma: no cover - only used by callers opting into commit
        pass

    def refresh(self, row):  # pragma: no cover - only used by callers opting into commit
        pass


def test_audit_json_redacts_sensitive_keys_and_embedded_identifiers():
    payload = {
        "message": "Contact analyst@example.com from 192.168.1.14; Authorization: Bearer abc.def.ghi",
        "nested": {
            "api_token": "do-not-store",
            "account": "sample",
            "note": "password=very-secret",
        },
    }

    sanitized = json.loads(_safe_json(payload))
    assert sanitized["message"] == (
        "Contact [REDACTED_EMAIL] from [REDACTED_IPV4]; Authorization: Bearer [REDACTED]"
    )
    assert sanitized["nested"]["api_token"] == "[REDACTED]"
    assert sanitized["nested"]["account"] == "sample"
    assert "very-secret" not in sanitized["nested"]["note"]


def test_audit_service_assigns_workspace_provenance_and_sanitizes_fields():
    db = RecordingSession()
    event = log_audit_event(
        db,
        event_type="document_updated",
        entity_type="claim_schema",
        entity_id="42",
        actor_id="owner@example.com",
        workspace_id="7",
        new_state={"note": "logged from 10.0.0.8"},
        commit=False,
    )

    assert db.added == [event]
    assert db.flush_count == 1
    assert event.provenance_scope == "WORKSPACE"
    assert event.actor_id == "[REDACTED_EMAIL]"
    assert "[REDACTED_IPV4]" in event.new_state



def test_orm_models_sanitize_direct_audit_writes_beyond_service_helpers():
    core_event = AuditEvent(
        event_type="manual_event",
        entity_type="test",
        entity_id="1",
        workspace_id="7",
        provenance_scope="WORKSPACE",
        actor_id="person@example.com",
        metadata_json='{"note":"Contact person@example.com from 10.2.3.4; Authorization: Bearer abc.def"}',
    )
    market_event = MarketEnvironmentAuditEvent(
        event_type="manual_event",
        entity_type="test",
        entity_id="1",
        workspace_id=7,
        provenance_scope="WORKSPACE",
        event_payload={
            "note": "Contact person@example.com from 10.2.3.4",
            "api_token": "do-not-store",
        },
    )

    assert core_event.actor_id == "[REDACTED_EMAIL]"
    assert "person@example.com" not in core_event.metadata_json
    assert "10.2.3.4" not in core_event.metadata_json
    assert "abc.def" not in core_event.metadata_json
    assert market_event.event_payload["api_token"] == "[REDACTED]"
    assert "person@example.com" not in market_event.event_payload["note"]
    assert "10.2.3.4" not in market_event.event_payload["note"]

def test_null_workspace_audit_requires_explicit_platform_provenance():
    db = RecordingSession()
    with pytest.raises(ValueError, match="NULL-workspace events require explicit PLATFORM"):
        log_audit_event(
            db,
            event_type="platform_event",
            entity_type="control_plane",
            entity_id="1",
            workspace_id=None,
            commit=False,
        )
    assert db.added == []

    event = log_audit_event(
        db,
        event_type="platform_event",
        entity_type="control_plane",
        entity_id="1",
        workspace_id=None,
        provenance_scope="PLATFORM",
        commit=False,
    )
    assert event.provenance_scope == "PLATFORM"
    assert event.workspace_id is None


def test_orm_rejects_legacy_unclassified_as_an_application_write():
    with pytest.raises(ValueError, match="WORKSPACE, PLATFORM, or ACCOUNT_SECURITY provenance only"):
        AuditEvent(
            event_type="legacy_event",
            entity_type="control_plane",
            entity_id="1",
            workspace_id=None,
            provenance_scope="LEGACY_UNCLASSIFIED",
        )
    with pytest.raises(ValueError, match="WORKSPACE or PLATFORM provenance only"):
        MarketEnvironmentAuditEvent(
            event_type="legacy_event",
            entity_type="control_plane",
            entity_id="1",
            workspace_id=None,
            provenance_scope="LEGACY_UNCLASSIFIED",
        )


def test_orm_rejects_workspace_provenance_without_workspace_id():
    with pytest.raises(ValueError, match="WORKSPACE provenance requires"):
        AuditEvent(
            event_type="invalid_scope",
            entity_type="test",
            entity_id="1",
            workspace_id=None,
            provenance_scope="WORKSPACE",
        )
    with pytest.raises(ValueError, match="WORKSPACE provenance requires"):
        MarketEnvironmentAuditEvent(
            event_type="invalid_scope",
            entity_type="test",
            entity_id="1",
            workspace_id=None,
            provenance_scope="WORKSPACE",
        )


def test_orm_rejects_inconsistent_workspace_and_platform_provenance():
    with pytest.raises(ValueError, match="PLATFORM provenance requires workspace_id to be NULL"):
        AuditEvent(
            event_type="invalid_scope",
            entity_type="test",
            entity_id="1",
            workspace_id="7",
            provenance_scope="PLATFORM",
        )
    with pytest.raises(ValueError, match="PLATFORM provenance requires workspace_id to be NULL"):
        MarketEnvironmentAuditEvent(
            event_type="invalid_scope",
            entity_type="test",
            entity_id="1",
            workspace_id=7,
            provenance_scope="PLATFORM",
        )


def test_standard_writer_preserves_bearer_scheme_while_redacting_token():
    db = RecordingSession()
    event = log_audit_event(
        db,
        event_type="access_checked",
        entity_type="session",
        entity_id="1",
        workspace_id="7",
        metadata={"message": "Authorization: Bearer abc.def.ghi"},
        commit=False,
    )
    payload = json.loads(event.metadata_json)
    assert payload["message"] == "Authorization: Bearer [REDACTED]"
    assert "abc.def.ghi" not in event.metadata_json


def test_provenance_rejects_workspace_scope_mismatch_and_non_numeric_id():
    db = RecordingSession()
    with pytest.raises(ValueError, match="PLATFORM provenance requires workspace_id to be NULL"):
        log_audit_event(
            db,
            event_type="x",
            entity_type="y",
            entity_id="1",
            workspace_id="7",
            provenance_scope="PLATFORM",
            commit=False,
        )
    with pytest.raises(ValueError, match="positive numeric identifier"):
        log_audit_event(
            db,
            event_type="x",
            entity_type="y",
            entity_id="1",
            workspace_id="workspace-7",
            commit=False,
        )
    assert db.added == []


def test_audit_read_gate_requires_canonical_admin_audit_read_capability():
    from fastapi import HTTPException

    from app.api.v2_workspace_access import (
        require_v2_workspace_auditor_operator_or_owner,
    )
    from app.services.authorization_v2.capabilities import ADMIN_AUDIT_READ
    from app.services.authorization_v2.member_access_resolver import (
        capabilities_for_domain_access,
    )

    # Administration read access is the canonical source of audit-read
    # capability; no legacy WorkspaceMembership.role fallback is permitted.
    assert ADMIN_AUDIT_READ in capabilities_for_domain_access(
        {"administration": "read_only"}
    )
    assert ADMIN_AUDIT_READ in capabilities_for_domain_access(
        {"administration": "operating"}
    )
    assert ADMIN_AUDIT_READ not in capabilities_for_domain_access(
        {"administration": "no_access"}
    )

    user = SimpleNamespace(id=73)
    authorized = SimpleNamespace(
        user=user,
        effective_access=SimpleNamespace(
            capabilities=frozenset({ADMIN_AUDIT_READ}),
        ),
    )
    assert require_v2_workspace_auditor_operator_or_owner(authorized) is user

    # A legacy owner label alone does not grant audit visibility.
    unauthorized = SimpleNamespace(
        user=user,
        membership=SimpleNamespace(role="owner"),
        effective_access=SimpleNamespace(capabilities=frozenset()),
    )
    with pytest.raises(HTTPException) as exc_info:
        require_v2_workspace_auditor_operator_or_owner(unauthorized)

    assert exc_info.value.status_code == 403
    assert exc_info.value.detail == "Administration audit-read authority is required."


def test_platform_audit_rls_context_is_explicit_and_cleared_by_workspace_scope():
    engine = create_engine("sqlite://")
    with Session(engine) as session:
        set_rls_user_context(session, 9)
        with pytest.raises(RuntimeError, match="platform-owner context"):
            set_rls_platform_audit_context(session)

        set_rls_platform_user_directory_context(session)
        values = set_rls_platform_audit_context(session)
        assert values["platform_audit_access"] == "true"

        values = set_rls_platform_user_directory_context(session)
        assert values["platform_audit_access"] == ""
        values = set_rls_platform_audit_context(session)
        assert values["platform_audit_access"] == "true"

        values = set_rls_workspace_context(session, 9, 7)
        assert values["workspace_id"] == "7"
        assert values["platform_audit_access"] == ""


def test_orm_contract_has_non_nullable_provenance_and_scope_checks():
    assert AuditEvent.__table__.c.provenance_scope.nullable is False
    checks = [
        str(
            constraint.sqltext.compile(
                dialect=postgresql.dialect(),
                compile_kwargs={"literal_binds": True},
            )
        )
        for constraint in AuditEvent.__table__.constraints
        if getattr(constraint, "sqltext", None) is not None
    ]
    assert any(
        "LEGACY_UNCLASSIFIED" in value
        and "PLATFORM" in value
        and "workspace_id IS NULL" in value
        for value in checks
    )


def test_frontend_audit_calls_are_workspace_scoped():
    project_root = Path(__file__).resolve().parents[2]
    src = project_root / "frontend" / "src"
    api_source = (src / "lib" / "api.ts").read_text(encoding="utf-8")
    assert 'withDevUser(`/audit-events/latest' not in api_source
    assert 'withDevUser(`/audit-events/entity/' not in api_source
    assert "/workspaces/${workspaceId}/audit-events/latest" in api_source
    assert "/workspaces/${workspaceId}/audit-events/entity/" in api_source
