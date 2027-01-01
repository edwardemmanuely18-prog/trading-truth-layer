from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.schemas.workspace_settings_v2 import WorkspacePublicTrustPreferencesUpdate

ROOT = Path(__file__).resolve().parents[1]


def test_update_contract_requires_a_real_change_and_rejects_unknown_fields():
    payload = WorkspacePublicTrustPreferencesUpdate(
        expected_preferences_updated_at=None,
        change_reason="Approved initial workspace publication controls",
        public_profile_publication_enabled=True,
    )
    assert payload.public_profile_publication_enabled is True
    with pytest.raises(ValidationError):
        WorkspacePublicTrustPreferencesUpdate(change_reason="No update")
    with pytest.raises(ValidationError):
        WorkspacePublicTrustPreferencesUpdate(
            change_reason="Approved update", public_profile_publication_enabled=None
        )
    with pytest.raises(ValidationError):
        WorkspacePublicTrustPreferencesUpdate(
            change_reason="Approved update",
            public_profile_publication_enabled=True,
            enable_automatic_publication=True,
        )


def test_get_defaults_closed_without_inserting_a_preferences_row():
    from app.services.workspace_settings_v2.service import get_workspace_public_trust_preferences
    workspace = SimpleNamespace(id=2)
    class Query:
        def __init__(self, model): self.model = model
        def filter(self, *_args, **_kwargs): return self
        def first(self): return workspace if self.model.__name__ == "Workspace" else None
    class FakeDb:
        def query(self, model): return Query(model)
    result = get_workspace_public_trust_preferences(FakeDb(), workspace_id=2)
    assert result["workspace_id"] == 2
    assert result["source"] == "safe_system_defaults"
    assert result["preferences"] == {
        "public_profile_publication_enabled": False,
        "public_report_publication_enabled": False,
        "recipient_file_distribution_enabled": False,
        "public_artifact_verification_enabled": False,
    }
    assert result["safety_controls"] == {
        "independent_publication_approval_required": True,
        "immutable_disclosure_snapshot_required": True,
        "automatic_publication_enabled": False,
    }


def test_update_is_workspace_scoped_and_audited(monkeypatch):
    from app.services.workspace_settings_v2 import service
    now = datetime(2027, 1, 1, 10, 0, tzinfo=timezone.utc)
    workspace = SimpleNamespace(id=2)
    preferences = SimpleNamespace(
        workspace_id=2,
        ptl_public_profile_publication_enabled=False,
        ptl_public_report_publication_enabled=False,
        ptl_recipient_file_distribution_enabled=False,
        ptl_public_artifact_verification_enabled=False,
        updated_at=now,
    )
    class Query:
        def __init__(self, model): self.model = model
        def filter(self, *_args, **_kwargs): return self
        def with_for_update(self): return self
        def first(self): return workspace if self.model.__name__ == "Workspace" else preferences
    class FakeDb:
        def __init__(self): self.commits=0; self.rollbacks=0; self.flushes=0
        def query(self, model): return Query(model)
        def flush(self): self.flushes+=1
        def commit(self): self.commits+=1
        def rollback(self): self.rollbacks+=1
    audit=[]
    monkeypatch.setattr(service, "log_audit_event", lambda db, **kwargs: audit.append(kwargs))
    db=FakeDb()
    result=service.update_workspace_public_trust_preferences(
        db, workspace_id=2, actor_user_id=7,
        expected_preferences_updated_at=now.isoformat(),
        updates={"public_profile_publication_enabled":True},
        change_reason="Approved controlled profile publication.",
    )
    assert result["workspace_id"] == 2
    assert result["preferences"]["public_profile_publication_enabled"] is True
    assert result["preferences"]["public_report_publication_enabled"] is False
    assert preferences.ptl_public_profile_publication_enabled is True
    assert db.commits==1 and db.rollbacks==0 and db.flushes==1
    assert len(audit)==1
    assert audit[0]["event_type"]=="workspace.settings.public_trust_preferences.updated"
    assert audit[0]["workspace_id"]=="2" and audit[0]["actor_id"]=="7"
    assert audit[0]["old_state"]["public_profile_publication_enabled"] is False
    assert audit[0]["new_state"]["public_profile_publication_enabled"] is True


def test_update_rejects_stale_preference_version():
    from app.services.workspace_settings_v2.service import WorkspaceSettingsConflict, update_workspace_public_trust_preferences
    workspace=SimpleNamespace(id=2)
    current=datetime(2027,1,1,10,0,tzinfo=timezone.utc)
    preferences=SimpleNamespace(updated_at=current)
    class Query:
        def __init__(self, model): self.model=model
        def filter(self, *_args, **_kwargs): return self
        def with_for_update(self): return self
        def first(self): return workspace if self.model.__name__=="Workspace" else preferences
    class FakeDb:
        def query(self, model): return Query(model)
    with pytest.raises(WorkspaceSettingsConflict):
        update_workspace_public_trust_preferences(
            FakeDb(), workspace_id=2, actor_user_id=7,
            expected_preferences_updated_at="2026-01-01T00:00:00+00:00",
            updates={"public_profile_publication_enabled":True},
            change_reason="Approved controlled profile publication.",
        )


def test_settings_routes_and_ptl_release_actions_enforce_workspace_preferences():
    route=(ROOT/"app/api/routes/workspace_settings_v2.py").read_text(encoding="utf-8")
    service=(ROOT/"app/services/workspace_settings_v2/service.py").read_text(encoding="utf-8")
    profile=(ROOT/"app/services/public_trust_layer_v2/services/publication_governance_service.py").read_text(encoding="utf-8")
    report=(ROOT/"app/api/routes/ptl_report_publication_v2.py").read_text(encoding="utf-8")
    governance=(ROOT/"app/api/routes/ptl_governance_v2.py").read_text(encoding="utf-8")
    helper=(ROOT/"app/services/workspace_settings_v2/public_trust_preferences.py").read_text(encoding="utf-8")
    for method in ("get","patch"):
        assert f'@router.{method}("/workspaces/{{workspace_id}}/settings/v2/public-trust-preferences")' in route
    assert "WORKSPACE_ADMIN_READ" in route and "WORKSPACE_SETTINGS_MANAGE" in route
    assert 'event_type="workspace.settings.public_trust_preferences.updated"' in service
    for key in ("public_profile_publication_enabled","public_report_publication_enabled","recipient_file_distribution_enabled","public_artifact_verification_enabled"):
        assert f'"{key}": False' in helper
    assert 'preference="public_profile_publication_enabled"' in profile
    assert 'preference="recipient_file_distribution_enabled"' in profile
    assert 'preference="public_report_publication_enabled"' in report
    assert 'preference="public_report_publication_enabled"' in report_service
    assert 'preference="public_artifact_verification_enabled"' in governance
    assert 'preference="public_artifact_verification_enabled"' in verification_service
    assert 'preference="recipient_file_distribution_enabled"' in governance
    assert 'preference="recipient_file_distribution_enabled"' in recipient_service


def test_public_trust_preference_migration_is_additive_and_default_deny():
    migration=(ROOT/"app/services/workspace_settings_v2/sql/002_public_trust_preferences_apply.sql").read_text(encoding="utf-8").lower()
    for column in ("ptl_public_profile_publication_enabled","ptl_public_report_publication_enabled","ptl_recipient_file_distribution_enabled","ptl_public_artifact_verification_enabled"):
        assert f"add column if not exists {column}" in migration
    assert migration.count("boolean not null default false")==4
    for forbidden in ("drop table","drop column","delete from","truncate","grant all"):
        assert forbidden not in migration
