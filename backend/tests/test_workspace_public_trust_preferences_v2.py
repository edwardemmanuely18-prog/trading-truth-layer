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


def test_settings_maturity_is_server_owned_and_public_trust_is_operational():
    service = Path(__file__).resolve().parents[1] / "app" / "services" / "workspace_settings_v2" / "service.py"
    source = service.read_text(encoding="utf-8")
    assert '"public_trust_preferences": "operational"' in source
    assert "four default-off workspace gates" in source
