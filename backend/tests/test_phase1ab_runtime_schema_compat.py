from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
from app.services.authorization_v2.member_access_resolver import (
    build_effective_member_access,
    founder_bootstrap_schema_state,
)

NOW = datetime(2026, 11, 22, 0, 0, tzinfo=timezone.utc)


def test_founder_bootstrap_schema_state_fails_closed_before_migration(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ttl_schema_preflight.db'}")
    db = Session(engine)
    try:
        assert founder_bootstrap_schema_state(db) == (False, False)
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE workspace_elevated_permission_grants (id INTEGER PRIMARY KEY, domain_key TEXT)"
            )
        assert founder_bootstrap_schema_state(db) == (False, False)
    finally:
        db.close()
        engine.dispose()


def test_founder_bootstrap_schema_state_requires_both_schema_objects(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'ttl_schema_partial.db'}")
    db = Session(engine)
    try:
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE workspace_elevated_permission_grants (id INTEGER PRIMARY KEY, founder_bootstrap_id INTEGER)"
            )
        assert founder_bootstrap_schema_state(db) == (True, False)
        with engine.begin() as connection:
            connection.exec_driver_sql(
                "CREATE TABLE workspace_founder_bootstraps_v2 (id INTEGER PRIMARY KEY)"
            )
        assert founder_bootstrap_schema_state(db) == (True, True)
    finally:
        db.close()
        engine.dispose()


def test_founder_bootstrap_schema_introspection_errors_fail_closed():
    class BrokenSession:
        def get_bind(self):
            raise RuntimeError("schema inspection deliberately unavailable")

    assert founder_bootstrap_schema_state(BrokenSession()) == (False, False)


def test_founder_bootstrap_provenance_column_is_deferred_by_default():
    property_ = WorkspaceElevatedPermissionGrant.__mapper__.attrs["founder_bootstrap_id"]
    assert property_.deferred is True


def _effective_access_for_grant(grant, *, column_available, schema_ready, founder_bootstraps=None):
    membership = SimpleNamespace(
        id=1,
        user_id=101,
        workspace_id=1,
        membership_status="active",
        role="owner",
    )
    assignment = SimpleNamespace(
        id=18,
        assignment_version=1,
        workspace_id=1,
        membership_id=1,
        status="active",
        starts_at=None,
        expires_at=None,
        baseline_code="workspace_owner_v2",
        assignment_source="manual",
    )
    scope = SimpleNamespace(
        id=100,
        assignment_id=18,
        workspace_id=1,
        domain_key="iis",
        scope_kind="workspace",
        resource_kind=None,
        resource_id=None,
        effective_at=NOW,
        expires_at=None,
    )
    domain_grant = SimpleNamespace(
        domain_key="iis",
        assignment_id=18,
        workspace_id=1,
        status="active",
        expires_at=None,
        scope_assignment_id=100,
        access_level="operating",
    )
    return build_effective_member_access(
        membership=membership,
        assignment=assignment,
        domain_grants=[domain_grant],
        scopes=[scope],
        elevated_grants=[grant],
        founder_bootstraps=founder_bootstraps or [],
        workspace_id=1,
        founder_bootstrap_column_available=column_available,
        founder_bootstrap_schema_ready=schema_ready,
        at=NOW,
    )


def test_existing_independently_approved_grants_remain_effective_without_new_column():
    approved_grant = SimpleNamespace(
        domain_key="iis",
        action_key="approve",
        assignment_id=18,
        workspace_id=1,
        status="active",
        effective_at=NOW,
        expires_at=None,
        scope_assignment_id=100,
        requested_by_user_id=101,
        approved_by_user_id=202,
        granted_by_user_id=202,
        decided_by_user_id=202,
        decided_at=NOW,
        decision_reason="independent reviewer approval",
    )
    access = _effective_access_for_grant(
        approved_grant,
        column_available=False,
        schema_ready=False,
    )
    assert access.domain_access["iis"] == "operating"
    assert ("iis", "approve") in access.elevated_actions


def test_founder_bootstrap_grants_fail_closed_until_both_schema_objects_exist():
    founder_grant = SimpleNamespace(
        domain_key="iis",
        action_key="approve",
        assignment_id=18,
        workspace_id=1,
        status="active",
        effective_at=NOW,
        expires_at=None,
        scope_assignment_id=100,
        requested_by_user_id=101,
        approved_by_user_id=None,
        granted_by_user_id=101,
        decided_by_user_id=101,
        decided_at=NOW,
        decision_reason="founder_bootstrap_v1:test-key:one-time founder authority bootstrap",
        founder_bootstrap_id=55,
    )
    access = _effective_access_for_grant(
        founder_grant,
        column_available=True,
        schema_ready=False,
    )
    assert access.domain_access["iis"] == "operating"
    assert ("iis", "approve") not in access.elevated_actions
