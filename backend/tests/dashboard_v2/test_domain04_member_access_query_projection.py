from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment
from app.services.authorization_v2 import member_access_resolver as resolver


class _RecordingQuery:
    def __init__(self, rows):
        self.rows = list(rows)
        self.filters = []
        self.orm_options = []

    def filter(self, *criteria):
        self.filters.extend(criteria)
        return self

    def order_by(self, *criteria):
        return self

    def options(self, *options):
        self.orm_options.extend(options)
        return self

    def all(self):
        return list(self.rows)


def _has_active_status_filter(query, table_name: str) -> bool:
    for criterion in query.filters:
        left = getattr(criterion, "left", None)
        right = getattr(criterion, "right", None)
        table = getattr(left, "table", None)
        if (
            getattr(table, "name", None) == table_name
            and getattr(left, "key", None) == "status"
            and getattr(right, "value", None) == "active"
        ):
            return True
    return False


def test_member_access_reads_only_active_bounded_grant_projections(monkeypatch):
    membership = SimpleNamespace(
        id=9,
        workspace_id=42,
        user_id=7,
        role="member",
        membership_status="active",
    )
    assignment = SimpleNamespace(
        id=21,
        workspace_id=42,
        membership_id=9,
        status="active",
        assignment_version=3,
        starts_at=None,
        expires_at=None,
        baseline_code="member_default_v2",
        assignment_source="profile",
    )

    assignment_query = _RecordingQuery([assignment])
    domain_query = _RecordingQuery([])
    elevated_query = _RecordingQuery([])

    queries = {
        WorkspaceMemberAccessAssignment: assignment_query,
        WorkspaceDomainAccessGrant: domain_query,
        WorkspaceElevatedPermissionGrant: elevated_query,
    }

    db = SimpleNamespace(query=lambda model: queries[model])
    monkeypatch.setattr(resolver, "founder_bootstrap_schema_state", lambda _db: (False, False))

    result = resolver.resolve_member_access(
        db,
        membership,
        42,
        at=datetime(2026, 12, 12, tzinfo=timezone.utc),
    )

    assert result.assignment_id == 21
    assert _has_active_status_filter(
        domain_query, "workspace_domain_access_grants"
    )
    assert _has_active_status_filter(
        elevated_query, "workspace_elevated_permission_grants"
    )
    assert domain_query.orm_options
    assert elevated_query.orm_options
