from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.administration_v2 import membership_lifecycle
from app.services.administration_v2.access_catalog import (
    DOMAIN_KEYS,
    WORKSPACE_OWNER_BASELINE_CODE,
    WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS,
)
from app.services.authorization_v2.capabilities import WORKSPACE_SETTINGS_MANAGE
from app.services.authorization_v2.member_access_resolver import build_effective_member_access

NOW = datetime(2026, 11, 21, 12, 0, tzinfo=timezone.utc)
WORKSPACE_ID = 41
MEMBERSHIP_ID = 501
ASSIGNMENT_ID = 801


def _effective_access(*, baseline_code=None, admin_level="operating", scope_kind="workspace", assignment_source="manual"):
    membership = SimpleNamespace(
        id=MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        membership_status="active",
        role="owner",
    )
    assignment = SimpleNamespace(
        id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        membership_id=MEMBERSHIP_ID,
        status="active",
        starts_at=NOW - timedelta(minutes=1),
        expires_at=None,
        assignment_version=1,
        assignment_source=assignment_source,
        baseline_code=baseline_code,
    )
    scope = SimpleNamespace(
        id=901,
        assignment_id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        domain_key="administration",
        scope_kind=scope_kind,
        effective_at=None,
        expires_at=None,
    )
    grant = SimpleNamespace(
        assignment_id=ASSIGNMENT_ID,
        workspace_id=WORKSPACE_ID,
        domain_key="administration",
        access_level=admin_level,
        status="active",
        expires_at=None,
        scope_assignment_id=scope.id,
    )
    return build_effective_member_access(
        membership=membership,
        assignment=assignment,
        domain_grants=[grant],
        scopes=[scope],
        elevated_grants=[],
        workspace_id=WORKSPACE_ID,
        at=NOW,
    )


def test_owner_baseline_marker_projects_workspace_settings_capability():
    access = _effective_access(baseline_code=WORKSPACE_OWNER_BASELINE_CODE)
    assert access.domain_access["administration"] == "operating"
    assert WORKSPACE_SETTINGS_MANAGE in access.capabilities
    assert ("administration", "administer") in access.elevated_actions


def test_migrated_canonical_profile_owner_marker_projects_workspace_settings_capability():
    access = _effective_access(
        baseline_code=WORKSPACE_OWNER_BASELINE_CODE,
        assignment_source="profile",
    )
    assert access.domain_access["administration"] == "operating"
    assert WORKSPACE_SETTINGS_MANAGE in access.capabilities
    assert ("administration", "administer") in access.elevated_actions


def test_administration_operating_without_owner_marker_does_not_project_workspace_settings_capability():
    access = _effective_access(baseline_code=None)
    assert access.domain_access["administration"] == "operating"
    assert WORKSPACE_SETTINGS_MANAGE not in access.capabilities
    assert ("administration", "administer") not in access.elevated_actions


def test_workspace_administrator_profile_without_owner_marker_does_not_project_workspace_settings_capability():
    access = _effective_access(
        baseline_code=None,
        assignment_source="profile",
    )
    assert access.domain_access["administration"] == "operating"
    assert WORKSPACE_SETTINGS_MANAGE not in access.capabilities
    assert ("administration", "administer") not in access.elevated_actions


def test_owner_marker_does_not_override_read_only_administration():
    access = _effective_access(
        baseline_code=WORKSPACE_OWNER_BASELINE_CODE,
        admin_level="read_only",
    )
    assert WORKSPACE_SETTINGS_MANAGE not in access.capabilities
    assert ("administration", "administer") not in access.elevated_actions


def test_owner_marker_does_not_promote_resource_scoped_administration_to_workspace_scope():
    access = _effective_access(
        baseline_code=WORKSPACE_OWNER_BASELINE_CODE,
        scope_kind="account",
    )
    assert access.domain_access["administration"] == "no_access"
    assert WORKSPACE_SETTINGS_MANAGE not in access.capabilities
    assert ("administration", "administer") not in access.elevated_actions


def test_initial_owner_provisioning_sets_v2_baseline_marker(monkeypatch):
    captured = {}

    class Query:
        def filter(self, *args, **kwargs):
            return self

        def order_by(self, *args, **kwargs):
            return self

        def first(self):
            return None

        def all(self):
            return []

    class DB:
        def query(self, model):
            return Query()

    def capture_assignment(_db, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(id=991)

    monkeypatch.setattr(membership_lifecycle, "create_access_assignment", capture_assignment)
    membership = SimpleNamespace(
        id=MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        membership_status="active",
        role="owner",
    )

    assignment = membership_lifecycle.ensure_initial_membership_assignment(
        DB(),
        membership=membership,
        actor_user_id=MEMBERSHIP_ID,
        owner_baseline=True,
        reason="Initial workspace owner access baseline.",
    )

    assert assignment.id == 991
    assert captured["baseline_code"] == WORKSPACE_OWNER_BASELINE_CODE
    assert captured["domain_access"] == [
        {"domain": domain, "access_level": level}
        for domain, level in WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS.items()
    ]
    assert set(WORKSPACE_OWNER_BASELINE_DOMAIN_ACCESS) == set(DOMAIN_KEYS)


def test_non_owner_initial_assignment_does_not_receive_owner_marker(monkeypatch):
    captured = {}

    class Query:
        def filter(self, *args, **kwargs):
            return self

        def order_by(self, *args, **kwargs):
            return self

        def first(self):
            return None

        def all(self):
            return []

    class DB:
        def query(self, model):
            return Query()

    def capture_assignment(_db, **kwargs):
        captured.update(kwargs)
        return SimpleNamespace(id=992)

    monkeypatch.setattr(membership_lifecycle, "create_access_assignment", capture_assignment)
    membership = SimpleNamespace(
        id=MEMBERSHIP_ID,
        workspace_id=WORKSPACE_ID,
        membership_status="active",
        role="member",
    )

    membership_lifecycle.ensure_initial_membership_assignment(
        DB(),
        membership=membership,
        actor_user_id=MEMBERSHIP_ID,
        owner_baseline=False,
        reason="Initial member access baseline.",
    )

    assert captured["baseline_code"] is None


def test_create_access_assignment_rejects_owner_marker_with_noncanonical_matrix(monkeypatch):
    # Validation must reject a marker attached to a broader or narrower matrix.
    from app.services.administration_v2.membership_lifecycle import create_access_assignment

    class DB:
        def add(self, row):
            pass

        def flush(self):
            pass

    with pytest.raises(HTTPException) as error:
        create_access_assignment(
            DB(),
            workspace_id=WORKSPACE_ID,
            actor_user_id=MEMBERSHIP_ID,
            membership_id=MEMBERSHIP_ID,
            status="active",
            domain_access=[
                {"domain": domain, "access_level": "operating" if domain == "administration" else "no_access"}
                for domain in DOMAIN_KEYS
            ],
            scopes=[{"scope_kind": "workspace"}],
            baseline_code=WORKSPACE_OWNER_BASELINE_CODE,
            reason="Invalid owner baseline marker test.",
        )
    assert error.value.status_code == 422
