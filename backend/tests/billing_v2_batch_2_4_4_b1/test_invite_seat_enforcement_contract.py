from __future__ import annotations

from pathlib import Path


BACKEND = Path(__file__).resolve().parents[2]
INVITES = BACKEND / "app" / "api" / "routes" / "invites.py"


def test_invite_acceptance_reserves_and_commits_before_transaction_commit() -> None:
    source = INVITES.read_text(encoding="utf-8")
    start = source.index("def accept_invite_by_token(")
    end = source.index("@workspace_invites_router.post(\"/workspaces/{workspace_id}/invites\")", start)
    body = source[start:end]

    prepare = body.index("ttl_prepare_workspace_invite_acceptance")
    reserve = body.index("reserve_active_seat(")
    accept = body.index("ttl_accept_workspace_invite(:token_hash, :dry_run)")
    commit_reservation = body.index("commit_active_seat(")
    database_commit = body.index("db.commit()", commit_reservation)

    assert prepare < reserve < accept < commit_reservation < database_commit
    assert "db.rollback()" in body
    assert "if preparation[\"seat_required\"]" in body


def test_v2_invite_gate_skips_legacy_member_limit_when_v2_is_enabled() -> None:
    source = INVITES.read_text(encoding="utf-8")
    start = source.index("def enforce_workspace_member_limit(")
    end = source.index("def expire_stale_pending_invites(", start)
    body = source[start:end]
    assert "if seat_metering_enabled():" in body
    assert body.index("if seat_metering_enabled():") < body.index("member_limit =")


def test_legacy_member_limit_keeps_retained_row_semantics_when_v2_is_disabled() -> None:
    source = INVITES.read_text(encoding="utf-8")
    start = source.index("def get_workspace_member_count(")
    end = source.index("def enforce_workspace_member_limit(", start)
    body = source[start:end]
    assert "WorkspaceMembership.membership_status" not in body


def test_v2_invite_creation_does_not_call_v1_entitlement_guard() -> None:
    source = INVITES.read_text(encoding="utf-8")
    start = source.index('@workspace_invites_router.post("/workspaces/{workspace_id}/invites")')
    end = source.index('@workspace_invites_router.post("/workspaces/{workspace_id}/invites/{invite_id}/revoke")', start)
    body = source[start:end]
    assert body.index("if not seat_metering_enabled():") < body.index("enforce_member_invite_allowed(workspace_id, db)")
