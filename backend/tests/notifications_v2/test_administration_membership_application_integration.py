from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api.routes import invites as invite_routes
from app.api.routes import members_v2 as member_routes
from app.api.routes import roles_v2 as role_routes


class _Query:
    def __init__(self, result):
        self.result = result

    def filter(self, *args, **kwargs):
        return self

    def with_for_update(self):
        return self

    def first(self):
        return self.result


class _DB:
    def __init__(self, query_results=(), events=None):
        self.query_results = list(query_results)
        self.events = events if events is not None else []
        self.commits = 0
        self.rollbacks = 0

    def query(self, _model):
        if not self.query_results:
            raise AssertionError("Unexpected ORM query in Administration notification test")
        return _Query(self.query_results.pop(0))

    def flush(self):
        self.events.append(("db_flush",))

    def commit(self):
        self.commits += 1
        self.events.append(("db_commit", self.commits))

    def rollback(self):
        self.rollbacks += 1
        self.events.append(("db_rollback", self.rollbacks))

    def refresh(self, _instance):
        self.events.append(("db_refresh", _instance))


def _access():
    return SimpleNamespace(user_id=31, workspace_id=7)


def test_invitation_acceptance_publishes_only_after_v2_activation_commit(monkeypatch):
    events = []
    db = _DB(events=events)
    current_user = SimpleNamespace(id=31)
    response = {
        "invite": {"id": 91, "workspace_id": 7},
        "membership": {},
    }

    monkeypatch.setattr(invite_routes, "accept_invite_by_token", lambda *_args: response)

    def activate(_response, *, current_user, db):
        events.append(("v2_activation_committed", current_user.id))
        return {
            "invite": {"id": 91, "workspace_id": 7},
            "v2_access_activation": "active",
        }

    monkeypatch.setattr(invite_routes, "_activate_v2_access_after_acceptance", activate)

    def publish(_db, *, workspace_id, actor_user_id, invite_id):
        events.append(("publish_invitation", workspace_id, actor_user_id, invite_id))
        return False  # best-effort append failure must not reject accepted invitation

    monkeypatch.setattr(
        invite_routes,
        "publish_workspace_invitation_accepted_after_commit",
        publish,
    )
    result = invite_routes.accept_workspace_invite_via_body(
        SimpleNamespace(token="opaque-fixture-token"), db, current_user
    )

    assert result["v2_access_activation"] == "active"
    assert events == [
        ("v2_activation_committed", 31),
        ("publish_invitation", 7, 31, 91),
    ]
    assert db.rollbacks == 0


def test_invitation_activation_failure_never_publishes(monkeypatch):
    events = []
    db = _DB(events=events)
    current_user = SimpleNamespace(id=31)
    response = {"invite": {"id": 91, "workspace_id": 7}}

    monkeypatch.setattr(invite_routes, "accept_invite_by_token", lambda *_args: response)

    def activate(*_args, **_kwargs):
        events.append("activation_failed")
        raise RuntimeError("synthetic V2 activation failure")

    monkeypatch.setattr(invite_routes, "_activate_v2_access_after_acceptance", activate)
    monkeypatch.setattr(
        invite_routes,
        "publish_workspace_invitation_accepted_after_commit",
        lambda *_args, **_kwargs: pytest.fail("accepted invitation must not publish before V2 access activation"),
    )

    with pytest.raises(RuntimeError, match="activation failure"):
        invite_routes.accept_workspace_invite_via_body(
            SimpleNamespace(token="opaque-fixture-token"), db, current_user
        )

    # The canonical invitation acceptance is already committed by its DB
    # function. If the follow-on V2 access activation fails, the route must
    # roll back that failed activation transaction and must not publish.
    assert events == ["activation_failed", ("db_rollback", 1)]
    assert db.rollbacks == 1


def test_membership_lifecycle_route_publishes_after_source_commit(monkeypatch):
    events = []
    db = _DB(events=events)
    membership = SimpleNamespace(
        id=54, user_id=72, membership_status="active", membership_version=4
    )
    user = SimpleNamespace(id=72, email="member@example.invalid")
    audit = SimpleNamespace(id=121)

    monkeypatch.setattr(member_routes, "_match_workspace", lambda *_args: None)
    monkeypatch.setattr(member_routes, "_get_member_or_404", lambda *_args: (membership, user))
    monkeypatch.setattr(member_routes, "_protect_owner_baseline", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(member_routes, "_require_last_owner_preserved", lambda *_args: None)

    def transition(*_args, **kwargs):
        events.append(("source_transition", kwargs["target_status"]))
        return audit

    monkeypatch.setattr(member_routes, "transition_membership", transition)
    monkeypatch.setattr(member_routes, "commit_active_seat", lambda *_args, **_kwargs: events.append(("seat_commit",)))
    monkeypatch.setattr(member_routes, "serialize_member", lambda *_args: {"membership_status": "suspended"})

    def publish(_db, *, workspace_id, actor_user_id, audit_event_id):
        events.append(("publish_lifecycle", workspace_id, actor_user_id, audit_event_id))
        return True

    monkeypatch.setattr(
        member_routes,
        "publish_workspace_member_lifecycle_changed_after_commit",
        publish,
    )
    result = member_routes.update_workspace_member_lifecycle_v2(
        7,
        72,
        SimpleNamespace(membership_status="suspended", reason="Governance review"),
        db=db,
        access=_access(),
        _administer=None,
    )

    assert result == {"membership_status": "suspended"}
    names = [event[0] for event in events]
    assert names.index("source_transition") < names.index("db_flush")
    assert names.index("db_flush") < names.index("db_commit")
    assert names.index("db_commit") < names.index("publish_lifecycle")
    assert events[-2] == ("publish_lifecycle", 7, 31, 121)
    assert db.commits == 1
    assert db.rollbacks == 0


def test_membership_revocation_publishes_after_source_commit(monkeypatch):
    events = []
    db = _DB(events=events)
    membership = SimpleNamespace(id=54, user_id=72)
    user = SimpleNamespace(id=72, email="member@example.invalid")
    audit = SimpleNamespace(id=122)

    monkeypatch.setattr(member_routes, "_match_workspace", lambda *_args: None)
    monkeypatch.setattr(member_routes, "_get_member_or_404", lambda *_args: (membership, user))
    monkeypatch.setattr(member_routes, "_protect_owner_baseline", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(member_routes, "_require_last_owner_preserved", lambda *_args: None)

    def transition(*_args, **kwargs):
        events.append(("source_transition", kwargs["target_status"]))
        return audit

    monkeypatch.setattr(member_routes, "transition_membership", transition)

    def publish(_db, *, workspace_id, actor_user_id, audit_event_id):
        events.append(("publish_lifecycle", workspace_id, actor_user_id, audit_event_id))
        return True

    monkeypatch.setattr(
        member_routes,
        "publish_workspace_member_lifecycle_changed_after_commit",
        publish,
    )
    result = member_routes.revoke_workspace_member_v2(
        7, 72, db=db, access=_access(), _administer=None
    )
    assert result["revoked"] is True
    assert events.index(("db_commit", 1)) < events.index(("publish_lifecycle", 7, 31, 122))
    assert db.commits == 1


def test_profile_assignment_audit_and_notification_follow_commit(monkeypatch):
    events = []
    membership = SimpleNamespace(id=54, user_id=72, membership_version=9)
    old_assignment = SimpleNamespace(id=700, assignment_version=4, baseline_code=None)
    assignment = SimpleNamespace(
        id=811, assignment_version=5, profile_version_id=41, membership_id=54,
        status="active", assignment_source="profile",
    )
    audit = SimpleNamespace(id=131)
    db = _DB([membership, old_assignment], events)

    monkeypatch.setattr(role_routes, "_match_workspace", lambda *_args: None)
    monkeypatch.setattr(role_routes, "_require_extra_capability", lambda *_args: None)
    monkeypatch.setattr(role_routes, "_reject_system_access_baseline_profile_replacement", lambda *_args: None)
    monkeypatch.setattr(role_routes, "require_profile_version_entitlement", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(role_routes, "assign_profile_to_member", lambda *_args, **_kwargs: assignment)

    def log_audit(_db, **kwargs):
        events.append(("audit_append", kwargs))
        return audit

    monkeypatch.setattr(role_routes, "log_audit_event", log_audit)

    def publish(_db, *, workspace_id, actor_user_id, audit_event_id):
        events.append(("publish_profile", workspace_id, actor_user_id, audit_event_id))
        return True

    monkeypatch.setattr(
        role_routes, "publish_workspace_access_profile_assigned_after_commit", publish
    )

    result = role_routes.apply_access_profile_to_member(
        7, 72, SimpleNamespace(profile_version_id=41, reason="Approved access profile", overrides={}, scopes=[]),
        db=db, access=_access(), _administer=None,
    )

    audit_entry = next(event[1] for event in events if event[0] == "audit_append")
    assert audit_entry["event_type"] == "workspace_access_profile_assigned"
    assert audit_entry["entity_type"] == "workspace_member_access_assignment"
    assert audit_entry["commit"] is False
    assert audit_entry["new_state"]["assignment_id"] == 811
    assert "reason" not in audit_entry["new_state"]
    assert "reason" not in audit_entry["metadata"]
    audit_index = next(i for i, event in enumerate(events) if event[0] == "audit_append")
    assert audit_index < events.index(("db_commit", 1))
    assert events.index(("db_commit", 1)) < events.index(("publish_profile", 7, 31, 131))
    assert result["assignment_id"] == 811


@pytest.mark.parametrize(
    "route_name,previous_status,new_status,decision",
    [
        ("reject_workspace_elevated_permission", "pending_approval", "rejected", "REJECTED"),
        ("revoke_workspace_elevated_permission", "active", "revoked", "REVOKED"),
    ],
)
def test_elevated_decision_routes_write_audit_and_publish_after_commit(
    monkeypatch, route_name, previous_status, new_status, decision
):
    events = []
    grant = SimpleNamespace(
        id=901, workspace_id=7, assignment_id=811, domain_key="administration",
        action_key="administer", status=previous_status, requested_by_user_id=44,
        approved_by_user_id=None, granted_by_user_id=None, decided_by_user_id=None,
        decided_at=None, decision_reason=None, revoked_at=None, revocation_reason=None,
        effective_at=None, expires_at=None,
    )
    audit = SimpleNamespace(id=141 if decision == "REJECTED" else 142)
    db = _DB(events=events)

    monkeypatch.setattr(role_routes, "_match_workspace", lambda *_args: None)
    monkeypatch.setattr(role_routes, "_require_extra_capability", lambda *_args: None)
    monkeypatch.setattr(
        role_routes, "_elevated_grant_for_decision",
        lambda *_args: (grant, SimpleNamespace(id=811), SimpleNamespace(id=54), SimpleNamespace(id=99)),
    )

    def log_audit(_db, **kwargs):
        events.append(("audit_append", kwargs))
        return audit

    monkeypatch.setattr(role_routes, "log_audit_event", log_audit)

    def publish(_db, *, workspace_id, actor_user_id, audit_event_id):
        events.append(("publish_decision", workspace_id, actor_user_id, audit_event_id))
        return True

    monkeypatch.setattr(role_routes, "publish_elevated_permission_decision_after_commit", publish)
    route = getattr(role_routes, route_name)
    route_kwargs = {"db": db, "access": _access(), "_administer": None}
    if route_name == "reject_workspace_elevated_permission":
        route_kwargs["_approve_elevated"] = None
    route(
        7, 901, SimpleNamespace(reason="Approved based on authority review"),
        **route_kwargs,
    )

    audit_entry = next(event[1] for event in events if event[0] == "audit_append")
    assert audit_entry["event_type"] == "workspace_elevated_permission_decision_recorded"
    assert audit_entry["old_state"] == {"status": previous_status}
    assert audit_entry["new_state"]["decision"] == decision
    assert audit_entry["new_state"]["status"] == new_status
    assert audit_entry["commit"] is False
    assert "reason" not in audit_entry["new_state"]
    assert "decision_reason" not in audit_entry["new_state"]
    assert "reason" not in audit_entry["metadata"]
    audit_index = next(i for i, event in enumerate(events) if event[0] == "audit_append")
    assert audit_index < events.index(("db_commit", 1))
    assert events.index(("db_commit", 1)) < events.index(("publish_decision", 7, 31, audit.id))
    assert db.commits == 1


def test_elevated_approval_writes_approval_audit_and_publishes_after_commit(monkeypatch):
    events = []
    grant = SimpleNamespace(
        id=902, workspace_id=7, assignment_id=811, domain_key="administration",
        action_key="administer", status="pending_approval", requested_by_user_id=44,
        approved_by_user_id=None, granted_by_user_id=None, decided_by_user_id=None,
        decided_at=None, decision_reason=None, revoked_at=None, revocation_reason=None,
        effective_at=None, expires_at=None,
    )
    audit = SimpleNamespace(id=143)
    db = _DB([SimpleNamespace(expires_at=None)], events)
    monkeypatch.setattr(role_routes, "_match_workspace", lambda *_args: None)
    monkeypatch.setattr(role_routes, "_require_extra_capability", lambda *_args: None)
    monkeypatch.setattr(
        role_routes, "_elevated_grant_for_decision",
        lambda *_args: (grant, SimpleNamespace(id=811), SimpleNamespace(id=54), SimpleNamespace(id=99)),
    )

    def log_audit(_db, **kwargs):
        events.append(("audit_append", kwargs))
        return audit

    monkeypatch.setattr(role_routes, "log_audit_event", log_audit)
    monkeypatch.setattr(
        role_routes,
        "publish_elevated_permission_decision_after_commit",
        lambda _db, **kwargs: events.append(("publish_decision", kwargs)) or True,
    )
    role_routes.approve_workspace_elevated_permission(
        7, 902, SimpleNamespace(reason="Approval separation confirmed"),
        db=db, access=_access(), _administer=None, _approve_elevated=None,
    )
    audit_entry = next(event[1] for event in events if event[0] == "audit_append")
    assert audit_entry["new_state"]["decision"] == "APPROVED"
    audit_index = next(i for i, event in enumerate(events) if event[0] == "audit_append")
    assert audit_index < events.index(("db_commit", 1))
    assert events.index(("db_commit", 1)) < next(
        i for i, event in enumerate(events)
        if event[0] == "publish_decision"
    )
