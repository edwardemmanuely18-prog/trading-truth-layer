import json
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.administration_v2.membership_lifecycle import (
    ensure_membership_active,
    normalize_domain_access,
    normalize_scopes,
    transition_membership,
)


def test_domain_access_is_complete_and_defaults_to_no_access():
    result = normalize_domain_access([
        {"domain": "dashboard", "access_level": "read_only"},
        {"domain": "iis", "access_level": "operating"},
    ])
    assert len(result) == 9
    assert result["dashboard"] == "read_only"
    assert result["iis"] == "operating"
    assert result["administration"] == "no_access"


def test_domain_access_rejects_unknown_or_duplicate_domains():
    with pytest.raises(HTTPException) as unknown:
        normalize_domain_access([{"domain": "not_a_domain", "access_level": "operating"}])
    assert unknown.value.status_code == 422

    with pytest.raises(HTTPException) as duplicate:
        normalize_domain_access([
            {"domain": "dashboard", "access_level": "read_only"},
            {"domain": "dashboard", "access_level": "operating"},
        ])
    assert duplicate.value.status_code == 422


def test_domain_access_rejects_unknown_access_level():
    with pytest.raises(HTTPException) as captured:
        normalize_domain_access([{"domain": "dashboard", "access_level": "owner"}])
    assert captured.value.status_code == 422


def test_scope_defaults_to_workspace_and_clears_resource_identifiers():
    result = normalize_scopes([{"scope_kind": "workspace", "resource_kind": "claim", "resource_id": "1"}])
    assert result == [{
        "scope_kind": "workspace",
        "resource_kind": None,
        "resource_id": None,
        "domain": None,
        "effective_at": None,
        "expires_at": None,
    }]


def test_non_workspace_scope_requires_resource_identity():
    with pytest.raises(HTTPException) as captured:
        normalize_scopes([{"scope_kind": "claim"}])
    assert captured.value.status_code == 422


def test_non_workspace_scope_accepts_resource_identity_and_domain():
    result = normalize_scopes([{
        "scope_kind": "claim",
        "resource_kind": "claim",
        "resource_id": "claim-17",
        "domain": "claim_operations",
    }])
    assert result[0]["scope_kind"] == "claim"
    assert result[0]["resource_id"] == "claim-17"
    assert result[0]["domain"] == "claim_operations"


def test_suspended_and_revoked_membership_fail_closed():
    for status in ("suspended", "revoked"):
        with pytest.raises(HTTPException) as captured:
            ensure_membership_active(SimpleNamespace(membership_status=status))
        assert captured.value.status_code == 403
        assert captured.value.detail["code"] == "workspace_membership_inactive"
        assert captured.value.detail["membership_status"] == status


def test_legacy_membership_without_v2_status_remains_compatible():
    ensure_membership_active(SimpleNamespace(role="owner"))


def test_active_membership_passes_canonical_guard():
    ensure_membership_active(SimpleNamespace(membership_status="active"))


def test_revoked_membership_is_terminal_and_cannot_be_reactivated():
    membership = SimpleNamespace(membership_status="revoked", membership_version=4)
    with pytest.raises(HTTPException) as captured:
        transition_membership(
            object(), membership=membership, target_status="active", actor_user_id=1, reason="Reactivation requested."
        )
    assert captured.value.status_code == 409
    assert "terminal" in captured.value.detail.lower()


def test_suspension_requires_a_reason_before_mutating_membership():
    membership = SimpleNamespace(membership_status="active", membership_version=1)
    with pytest.raises(HTTPException) as captured:
        transition_membership(
            object(), membership=membership, target_status="suspended", actor_user_id=1, reason="   "
        )
    assert captured.value.status_code == 422
    assert membership.membership_status == "active"


def test_unknown_membership_lifecycle_state_is_rejected():
    membership = SimpleNamespace(membership_status="active", membership_version=1)
    with pytest.raises(HTTPException) as captured:
        transition_membership(
            object(), membership=membership, target_status="deleted", actor_user_id=1, reason="Not supported."
        )
    assert captured.value.status_code == 422
    assert membership.membership_status == "active"

class _LifecycleQuery:
    def __init__(self, rows):
        self.rows = rows

    def filter(self, *_conditions):
        return self

    def all(self):
        return list(self.rows)


class _LifecycleRecordingSession:
    def __init__(self, rows_by_model):
        self.rows_by_model = rows_by_model
        self.added = []
        self.flush_count = 0

    def query(self, model):
        return _LifecycleQuery(self.rows_by_model.get(model, []))

    def add(self, row):
        self.added.append(row)

    def flush(self):
        self.flush_count += 1


def _lifecycle_fixture(initial_status="active", target_assignment_status="active"):
    from app.models.audit_event import AuditEvent
    from app.models.workspace_domain_access_grant import WorkspaceDomainAccessGrant
    from app.models.workspace_elevated_permission_grant import WorkspaceElevatedPermissionGrant
    from app.models.workspace_member_access_assignment import WorkspaceMemberAccessAssignment

    membership = SimpleNamespace(
        id=41,
        workspace_id=7,
        membership_status=initial_status,
        membership_version=3,
        status_reason=None,
        updated_by_user_id=None,
        updated_at=None,
        activated_at=None,
        suspended_at=None,
        revoked_at=None,
    )
    assignment = SimpleNamespace(id=81, status=target_assignment_status, updated_at=None)
    domain_grant = SimpleNamespace(
        id=91, assignment_id=81, status="active" if initial_status == "active" else "suspended",
        revoked_at=None, reason=None,
    )
    elevated_grant = SimpleNamespace(
        id=101, assignment_id=81, status="active" if initial_status == "active" else "suspended",
        revoked_at=None, revocation_reason=None, approved_by_user_id=12, granted_by_user_id=13,
    )
    db = _LifecycleRecordingSession({
        WorkspaceMemberAccessAssignment: [assignment],
        WorkspaceDomainAccessGrant: [domain_grant],
        WorkspaceElevatedPermissionGrant: [elevated_grant],
    })
    return membership, assignment, domain_grant, elevated_grant, db, AuditEvent


def _audit_event_from(db, audit_model):
    events = [row for row in db.added if isinstance(row, audit_model)]
    assert len(events) == 1
    assert db.flush_count == 1
    return events[0]


def test_membership_suspension_is_audited_with_workspace_provenance_and_related_ids():
    membership, assignment, domain_grant, elevated_grant, db, audit_model = _lifecycle_fixture()

    transition_membership(
        db, membership=membership, target_status="suspended", actor_user_id=99,
        reason="Access review requires temporary suspension.",
    )

    event = _audit_event_from(db, audit_model)
    assert event.event_type == "workspace_membership_lifecycle_changed"
    assert event.entity_type == "workspace_membership"
    assert event.entity_id == "41"
    assert event.actor_id == "99"
    assert event.workspace_id == "7"
    assert event.provenance_scope == "WORKSPACE"
    assert json.loads(event.old_state) == {
        "membership_status": "active", "membership_version": 3,
    }
    assert json.loads(event.new_state) == {
        "membership_status": "suspended", "membership_version": 4,
    }
    metadata = json.loads(event.metadata_json)
    assert metadata["affected_assignment_ids"] == [81]
    assert metadata["reason"] == "Access review requires temporary suspension."
    assert event.id is None  # commit=False: the route still owns the transaction.
    assert membership.membership_status == "suspended"
    assert membership.membership_version == 4
    assert assignment.status == "suspended"
    assert domain_grant.status == "suspended"
    assert elevated_grant.status == "suspended"


def test_membership_reactivation_is_audited_and_reopens_only_eligible_grants():
    membership, assignment, domain_grant, elevated_grant, db, audit_model = _lifecycle_fixture(
        initial_status="suspended", target_assignment_status="suspended",
    )
    elevated_grant.approved_by_user_id = None
    elevated_grant.granted_by_user_id = None

    transition_membership(
        db, membership=membership, target_status="active", actor_user_id=99, reason=None,
    )

    event = _audit_event_from(db, audit_model)
    assert json.loads(event.old_state)["membership_status"] == "suspended"
    assert json.loads(event.new_state)["membership_status"] == "active"
    assert assignment.status == "active"
    assert domain_grant.status == "active"
    assert elevated_grant.status == "pending_approval"
    assert membership.suspended_at is None
    assert membership.activated_at is not None


def test_membership_revocation_audits_soft_retirement_of_assignments_and_grants():
    membership, assignment, domain_grant, elevated_grant, db, audit_model = _lifecycle_fixture()
    elevated_grant.status = "pending_approval"

    transition_membership(
        db, membership=membership, target_status="revoked", actor_user_id=99,
        reason="Membership access is no longer required.",
    )

    event = _audit_event_from(db, audit_model)
    assert json.loads(event.new_state)["membership_status"] == "revoked"
    assert json.loads(event.metadata_json)["affected_assignment_ids"] == [81]
    assert assignment.status == "revoked"
    assert domain_grant.status == "revoked"
    assert elevated_grant.status == "revoked"
    assert assignment.updated_at is not None
    assert domain_grant.revoked_at is not None
    assert elevated_grant.revoked_at is not None
    assert membership.revoked_at is not None


def test_membership_noop_transition_does_not_emit_duplicate_audit_event():
    membership = SimpleNamespace(membership_status="active", membership_version=2)
    transition_membership(
        object(), membership=membership, target_status="active", actor_user_id=99, reason=None,
    )
    assert membership.membership_version == 2


def test_member_access_revision_can_preserve_an_empty_scope_set_without_workspace_fallback():
    assert normalize_scopes([], default_to_workspace=False) == []


def test_member_access_revision_preserves_base_grant_expiry_separately_from_scope_expiry():
    result = normalize_scopes([{
        "scope_kind": "workspace",
        "domain": "public_trust_layer",
        "expires_at": None,
        "domain_grant_expires_at": "2027-01-15T00:00:00+00:00",
    }], default_to_workspace=False)
    assert len(result) == 1
    assert result[0]["expires_at"] is None
    assert result[0]["domain_grant_expires_at"] == "2027-01-15T00:00:00+00:00"
