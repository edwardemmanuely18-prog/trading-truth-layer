from __future__ import annotations

from pathlib import Path


BACKEND = Path(__file__).resolve().parents[2]
MEMBERS = BACKEND / "app" / "api" / "routes" / "members_v2.py"


def test_only_suspended_to_active_transition_reserves_a_seat() -> None:
    source = MEMBERS.read_text(encoding="utf-8")
    start = source.index("def update_workspace_member_lifecycle_v2(")
    end = source.index('@router.delete("/workspaces/{workspace_id}/members/{user_id}")', start)
    body = source[start:end]

    reserve = body.index("reserve_active_seat(")
    transition = body.index("transition_membership(")
    flush = body.index("db.flush()", transition)
    commit_reservation = body.index("commit_active_seat(")
    db_commit = body.index("db.commit()", commit_reservation)

    assert 'current_status == "suspended" and payload.membership_status == "active"' in body
    assert reserve < transition < flush < commit_reservation < db_commit
    assert "except EntitlementError" in body
    assert "db.rollback()" in body


def test_reactivation_idempotency_key_is_version_scoped() -> None:
    source = MEMBERS.read_text(encoding="utf-8")
    assert 'f"workspace-membership-reactivate:{membership.id}:v{next_version}"' in source
    assert 'operation_key="workspace_membership.reactivate"' in source
