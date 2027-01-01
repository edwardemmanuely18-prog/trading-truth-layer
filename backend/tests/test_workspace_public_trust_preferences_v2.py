from pathlib import Path

import pytest
from pydantic import ValidationError

from app.schemas.workspace_settings_v2 import WorkspacePublicTrustPreferencesUpdate
from app.services.workspace_settings_v2.public_trust_preferences import (
    PUBLIC_TRUST_PREFERENCE_FIELDS,
    serialize_public_trust_preferences,
)


def test_every_workspace_resolves_all_public_trust_controls_to_false_before_configuration():
    result = serialize_public_trust_preferences(None, workspace_id=987654, can_manage=True)
    assert result["workspace_id"] == 987654
    assert result["version"] == 0
    assert result["can_manage"] is True
    assert all(result[field] is False for field in PUBLIC_TRUST_PREFERENCE_FIELDS)


def test_public_trust_update_requires_reason_and_at_least_one_boolean():
    with pytest.raises(ValidationError):
        WorkspacePublicTrustPreferencesUpdate(expected_version=0, change_reason="because")
    with pytest.raises(ValidationError):
        WorkspacePublicTrustPreferencesUpdate(
            expected_version=0,
            change_reason="Approved workspace policy",
            public_profile_publication=None,
        )


def test_public_trust_update_is_strict_boolean_and_allow_listed():
    payload = WorkspacePublicTrustPreferencesUpdate(
        expected_version=0,
        change_reason="Approved workspace policy",
        public_profile_publication=False,
        registered_recipient_file_distribution=True,
    )
    assert payload.public_profile_publication is False
    assert payload.registered_recipient_file_distribution is True
    with pytest.raises(ValidationError):
        WorkspacePublicTrustPreferencesUpdate(
            expected_version=0,
            change_reason="Approved workspace policy",
            public_artifact_verification="true",
        )
    with pytest.raises(ValidationError):
        WorkspacePublicTrustPreferencesUpdate(
            expected_version=0,
            change_reason="Approved workspace policy",
            unrelated_setting=True,
        )


def test_public_trust_migration_is_additive_default_false_and_workspace_rls_scoped():
    migration = Path(__file__).resolve().parents[1] / "alembic" / "versions" / "7f4a1c9d2e61_workspace_public_trust_preferences_v2.py"
    source = migration.read_text(encoding="utf-8")
    assert 'down_revision = "6088acb85a1c"' in source
    assert "ENABLE ROW LEVEL SECURITY" in source
    assert "ttl.workspace_id" in source
    for field in PUBLIC_TRUST_PREFERENCE_FIELDS:
        assert f'"{field}"' in source
        assert "server_default=sa.false()" in source


def test_settings_maturity_is_operational_after_productwide_acceptance():
    service = Path(__file__).resolve().parents[1] / "app" / "services" / "workspace_settings_v2" / "service.py"
    source = service.read_text(encoding="utf-8")
    assert '"public_trust_preferences": "operational"' in source
    assert "four default-off workspace gates" in source



def test_public_verification_preference_read_uses_an_isolated_rls_session(monkeypatch):
    from app.services.workspace_settings_v2 import public_trust_preferences as service

    calls = []

    class FakeDb:
        def rollback(self):
            calls.append("rollback")

        def close(self):
            calls.append("close")

    monkeypatch.setattr(service, "SessionLocal", lambda: FakeDb())
    monkeypatch.setattr(
        service,
        "workspace_public_trust_preference_enabled",
        lambda db, *, workspace_id, preference: calls.append((workspace_id, preference)) or False,
    )

    result = service.workspace_public_trust_preference_enabled_isolated(
        workspace_id=808080,
        preference="public_artifact_verification",
    )

    assert result is False
    assert calls == [
        (808080, "public_artifact_verification"),
        "rollback",
        "close",
    ]



def test_public_trust_preference_update_is_workspace_scoped_audited_and_versioned(monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.services.workspace_settings_v2 import public_trust_preferences as service

    now = datetime(2027, 1, 1, 12, 0, tzinfo=timezone.utc)
    workspace = SimpleNamespace(id=71001, name="Workspace")
    preferences = None
    events = []

    class Query:
        def __init__(self, row):
            self.row = row
            self.filters = []

        def filter(self, *criteria):
            self.filters.extend(criteria)
            return self

        def with_for_update(self):
            return self

        def first(self):
            return self.row

        def one_or_none(self):
            return self.row

    class FakeDb:
        def __init__(self):
            self.commits = 0
            self.rollbacks = 0
            self.added = []

        def query(self, model):
            if model.__name__ == "Workspace":
                return Query(workspace)
            if model.__name__ == "WorkspacePublicTrustPreferencesV2":
                return Query(preferences)
            raise AssertionError(model)

        def add(self, row):
            self.added.append(row)
            nonlocal preferences
            preferences = row

        def flush(self):
            return None

        def commit(self):
            self.commits += 1

        def rollback(self):
            self.rollbacks += 1

    db = FakeDb()
    monkeypatch.setattr(service, "log_audit_event", lambda db, **kwargs: events.append(kwargs))
    response = service.update_workspace_public_trust_preferences(
        db,
        workspace_id=71001,
        actor_user_id=91,
        expected_version=0,
        updates={"public_profile_publication": True},
        change_reason="Approved limited profile publication",
    )

    assert response["workspace_id"] == 71001
    assert response["public_profile_publication"] is True
    assert response["public_reports_and_certificates"] is False
    assert response["registered_recipient_file_distribution"] is False
    assert response["public_artifact_verification"] is False
    assert response["version"] == 1
    assert response["updated_by_user_id"] == 91
    assert db.commits == 1
    assert db.rollbacks == 0
    assert len(events) == 1
    assert events[0]["event_type"] == "workspace.settings.public_trust.updated"
    assert events[0]["workspace_id"] == "71001"
    assert events[0]["old_state"]["public_profile_publication"] is False
    assert events[0]["new_state"]["public_profile_publication"] is True
    assert events[0]["metadata"]["change_reason"] == "Approved limited profile publication"


def test_public_trust_preference_update_rejects_stale_version_without_writing():
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from app.services.workspace_settings_v2.public_trust_preferences import (
        WorkspacePublicTrustSettingsConflict,
        update_workspace_public_trust_preferences,
    )

    workspace = SimpleNamespace(id=71002, name="Workspace")
    row = SimpleNamespace(
        workspace_id=71002,
        public_profile_publication=False,
        public_reports_and_certificates=False,
        registered_recipient_file_distribution=False,
        public_artifact_verification=False,
        version=3,
        updated_at=datetime(2027, 1, 1, tzinfo=timezone.utc),
        updated_by_user_id=91,
    )

    class Query:
        def __init__(self, row):
            self.row = row
        def filter(self, *criteria):
            self.criteria = criteria
            return self
        def with_for_update(self):
            return self
        def first(self):
            return self.row
        def one_or_none(self):
            return self.row

    class FakeDb:
        def __init__(self):
            self.commits = 0
            self.rollbacks = 0
        def query(self, model):
            return Query(workspace if model.__name__ == "Workspace" else row)
        def commit(self):
            self.commits += 1
        def rollback(self):
            self.rollbacks += 1

    db = FakeDb()
    with pytest.raises(WorkspacePublicTrustSettingsConflict):
        update_workspace_public_trust_preferences(
            db,
            workspace_id=71002,
            actor_user_id=91,
            expected_version=2,
            updates={"public_profile_publication": True},
            change_reason="Approved limited profile publication",
        )
    assert row.public_profile_publication is False
    assert db.commits == 0
