from __future__ import annotations

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from app.core.rls_context import (
    RLS_CONTEXT_INFO_KEY,
    apply_rls_context_after_begin,
    context_values,
    set_rls_context,
    set_rls_iean_invitation_scope,
    set_rls_iean_invitation_token_context,
    set_rls_iean_request_scope,
    set_rls_iean_session_scope,
    set_rls_iean_session_token_context,
    set_rls_user_context,
    set_rls_workspace_context,
)


class FakeSession:
    def __init__(self, dialect: str = "postgresql") -> None:
        self.info: dict = {}
        self.bind = SimpleNamespace(dialect=SimpleNamespace(name=dialect))
        self.executed: list[tuple[object, dict]] = []

    def get_bind(self):
        return self.bind

    def execute(self, statement, parameters):
        self.executed.append((statement, dict(parameters)))
        return None


class FakeConnection:
    def __init__(self) -> None:
        self.dialect = SimpleNamespace(name="postgresql")
        self.executed: list[tuple[object, dict]] = []

    def execute(self, statement, parameters):
        self.executed.append((statement, dict(parameters)))


def test_invitation_bootstrap_is_distinct_and_clears_internal_and_auth_scopes():
    db = FakeSession()
    set_rls_context(
        db,
        user_id=15,
        workspace_id=8,
        session_token_hash="a" * 64,
        auth_email="owner@example.com",
    )

    values = set_rls_iean_invitation_token_context(db, "b" * 64)

    assert values["user_id"] == ""
    assert values["workspace_id"] == ""
    assert values["session_token_hash"] == ""
    assert values["auth_email"] == ""
    assert values["iean_invitation_token_hash"] == "b" * 64
    assert values["iean_session_token_hash"] == ""
    assert values["iean_invitation_id"] == ""
    assert values["iean_request_id"] == ""
    assert values["iean_participant_id"] == ""


def test_submission_session_bootstrap_does_not_reuse_internal_session_guc():
    db = FakeSession()
    set_rls_context(db, user_id=15, session_token_hash="c" * 64)

    values = set_rls_iean_session_token_context(db, "d" * 64)

    assert values["user_id"] == ""
    assert values["workspace_id"] == ""
    assert values["session_token_hash"] == ""
    assert values["iean_invitation_token_hash"] == ""
    assert values["iean_session_token_hash"] == "d" * 64


def test_invitation_promotion_clears_raw_token_scope_and_binds_exact_parent_chain():
    db = FakeSession()
    set_rls_iean_invitation_token_context(db, "e" * 64)

    values = set_rls_iean_invitation_scope(
        db,
        invitation_id="INV-123456",
        request_id="REQ-123456",
        participant_id="PAR-123456",
    )

    assert values["iean_invitation_token_hash"] == ""
    assert values["iean_invitation_id"] == "INV-123456"
    assert values["iean_request_id"] == "REQ-123456"
    assert values["iean_participant_id"] == "PAR-123456"
    assert values["user_id"] == ""
    assert values["workspace_id"] == ""


def test_session_promotion_binds_session_invitation_and_participant_without_request_guessing():
    db = FakeSession()
    set_rls_iean_session_token_context(db, "f" * 64)

    values = set_rls_iean_session_scope(
        db,
        session_id="SES-123456",
        invitation_id="INV-123456",
        participant_id="PAR-123456",
    )

    assert values["iean_session_token_hash"] == ""
    assert values["iean_session_id"] == "SES-123456"
    assert values["iean_invitation_id"] == "INV-123456"
    assert values["iean_participant_id"] == "PAR-123456"
    assert values["iean_request_id"] == ""
    assert values["workspace_id"] == ""


def test_request_promotion_is_request_and_participant_specific():
    db = FakeSession()
    set_rls_iean_session_scope(
        db,
        session_id="SES-123456",
        invitation_id="INV-123456",
        participant_id="PAR-123456",
    )

    values = set_rls_iean_request_scope(
        db,
        request_id="REQ-123456",
        participant_id="PAR-123456",
    )

    assert values["iean_request_id"] == "REQ-123456"
    assert values["iean_participant_id"] == "PAR-123456"
    assert values["iean_session_id"] == "SES-123456"
    assert values["iean_invitation_id"] == "INV-123456"
    assert values["user_id"] == ""
    assert values["workspace_id"] == ""


def test_internal_user_promotion_clears_all_external_iean_context():
    db = FakeSession()
    set_rls_iean_invitation_scope(
        db,
        invitation_id="INV-123456",
        request_id="REQ-123456",
        participant_id="PAR-123456",
    )

    values = set_rls_user_context(db, 15)

    assert values["user_id"] == "15"
    assert values["workspace_id"] == ""
    for key in (
        "iean_invitation_token_hash",
        "iean_session_token_hash",
        "iean_invitation_id",
        "iean_session_id",
        "iean_request_id",
        "iean_participant_id",
    ):
        assert values[key] == ""


def test_verified_workspace_promotion_clears_external_scope():
    db = FakeSession()
    set_rls_iean_session_scope(
        db,
        session_id="SES-123456",
        invitation_id="INV-123456",
        participant_id="PAR-123456",
    )

    values = set_rls_workspace_context(db, 15, 8)

    assert values["user_id"] == "15"
    assert values["workspace_id"] == "8"
    for key in (
        "iean_invitation_token_hash",
        "iean_session_token_hash",
        "iean_invitation_id",
        "iean_session_id",
        "iean_request_id",
        "iean_participant_id",
    ):
        assert values[key] == ""


def test_iean_bootstrap_rejects_malformed_hashes_and_unbounded_scope_ids():
    db = FakeSession()
    with pytest.raises(ValueError):
        set_rls_iean_invitation_token_context(db, "not-a-hash")
    with pytest.raises(ValueError):
        set_rls_iean_session_token_context(db, "z" * 64)
    with pytest.raises(ValueError):
        set_rls_iean_invitation_scope(
            db,
            invitation_id="",
            request_id="REQ-1",
            participant_id="PAR-1",
        )
    with pytest.raises(ValueError):
        set_rls_iean_request_scope(
            db,
            request_id="REQ-1;SELECT",
            participant_id="PAR-1",
        )


def test_after_begin_reapplies_all_iean_scope_values_transaction_locally():
    db = FakeSession()
    values = set_rls_iean_request_scope(
        db,
        request_id="REQ-123456",
        participant_id="PAR-123456",
    )
    connection = FakeConnection()

    apply_rls_context_after_begin(db, SimpleNamespace(parent=None), connection)

    assert len(connection.executed) == 1
    assert connection.executed[0][1] == values
    assert connection.executed[0][1]["iean_request_id"] == "REQ-123456"
    assert connection.executed[0][1]["iean_participant_id"] == "PAR-123456"


def test_iean_invitation_bootstrap_is_used_before_token_lookup():
    from pathlib import Path

    path = Path(__file__).parents[1] / "app/services/administration_v2/iean/invitation_service.py"
    source = path.read_text(encoding="utf-8")
    bootstrap_at = source.index("set_rls_iean_invitation_token_context(self.db, token_hash)")
    query_at = source.index("self.db.query(IEANInvitation)", bootstrap_at)
    promotion_at = source.index("set_rls_iean_invitation_scope(", query_at)
    assert bootstrap_at < query_at < promotion_at


def test_internal_iean_actor_promotes_workspace_context_only_after_membership_lookup():
    from pathlib import Path

    path = Path(__file__).parents[1] / "app/services/administration_v2/iean/authorization_service.py"
    source = path.read_text(encoding="utf-8")
    membership_at = source.index("membership = (")
    context_at = source.index("set_rls_workspace_context(self.db", membership_at)
    assert membership_at < context_at
    assert "workspace_id=workspace_id" in source[context_at:context_at + 220]


class FakeQuery:
    def __init__(self, row):
        self.row = row

    def filter(self, *args, **kwargs):
        return self

    def first(self):
        return self.row


class FakeDB(FakeSession):
    def __init__(self, rows_by_model):
        super().__init__("postgresql")
        self.rows_by_model = rows_by_model
        self.commit_calls = 0

    def query(self, model):
        return FakeQuery(self.rows_by_model.get(model))

    def commit(self):
        self.commit_calls += 1



def test_invitation_service_sets_hash_bootstrap_then_promotes_to_request_scope(monkeypatch):
    import hashlib
    import sys
    monkeypatch.setitem(sys.modules, "app.core.security", SimpleNamespace(
        hash_token=lambda value: hashlib.sha256(value.encode("utf-8")).hexdigest(),
        generate_secure_token=lambda: "unused-test-token",
    ))
    from app.models.iean_invitation import IEANInvitation
    from app.services.administration_v2.iean.invitation_service import InvitationService
    from app.core.security import hash_token

    row = SimpleNamespace(
        invitation_id="INV-123456",
        request_id="REQ-123456",
        participant_id="PAR-123456",
        token_hash=hash_token("A" * 32),
        status="ISSUED",
        expires_at=datetime.now(timezone.utc) + timedelta(hours=1),
        issued_by_user_id=1,
    )
    db = FakeDB({IEANInvitation: row})

    resolved = InvitationService(db)._invitation("A" * 32)

    values = context_values(db)
    assert resolved is row
    assert values["iean_invitation_token_hash"] == ""
    assert values["iean_invitation_id"] == "INV-123456"
    assert values["iean_request_id"] == "REQ-123456"
    assert values["iean_participant_id"] == "PAR-123456"
    assert values["user_id"] == ""
    assert values["workspace_id"] == ""


def test_submission_session_hash_resolution_promotes_only_verified_parent_chain(monkeypatch):
    import hashlib
    import sys
    monkeypatch.setitem(sys.modules, "app.core.security", SimpleNamespace(
        hash_token=lambda value: hashlib.sha256(value.encode("utf-8")).hexdigest(),
    ))
    from app.models.iean_invitation import IEANInvitation
    from app.models.iean_submission_session import IEANSubmissionSession
    from app.services.administration_v2.iean.submission_service import SubmissionService

    now = datetime.now(timezone.utc)
    session_row = SimpleNamespace(
        session_id="SES-123456",
        invitation_id="INV-123456",
        participant_id="PAR-123456",
        session_token_hash="a" * 64,
        status="ACTIVE",
        revoked_at=None,
        completed_at=None,
        expires_at=now + timedelta(minutes=30),
        last_seen_at=None,
    )
    invitation_row = SimpleNamespace(
        invitation_id="INV-123456",
        request_id="REQ-123456",
        participant_id="PAR-123456",
    )
    db = FakeDB({IEANSubmissionSession: session_row, IEANInvitation: invitation_row})

    result = SubmissionService(db)._resolve_session_hash("a" * 64)
    values = context_values(db)

    assert result is session_row
    assert session_row.last_seen_at is None  # C2.4A resolver is read-only.
    assert values["iean_session_token_hash"] == ""
    assert values["iean_session_id"] == "SES-123456"
    assert values["iean_invitation_id"] == "INV-123456"
    assert values["iean_request_id"] == "REQ-123456"
    assert values["iean_participant_id"] == "PAR-123456"
    assert values["user_id"] == ""
    assert values["workspace_id"] == ""


def test_submission_session_expiry_is_denied_without_mutating_session_row(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "app.core.security", SimpleNamespace(hash_token=lambda value: "b" * 64))
    from app.models.iean_invitation import IEANInvitation
    from app.models.iean_submission_session import IEANSubmissionSession
    from app.services.administration_v2.iean.errors import InvitationExpired
    from app.services.administration_v2.iean.submission_service import SubmissionService

    session_row = SimpleNamespace(
        session_id="SES-EXPIRED",
        invitation_id="INV-123456",
        participant_id="PAR-123456",
        status="ACTIVE",
        revoked_at=None,
        completed_at=None,
        expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
        last_seen_at=None,
    )
    invitation_row = SimpleNamespace(
        invitation_id="INV-123456",
        request_id="REQ-123456",
        participant_id="PAR-123456",
    )
    db = FakeDB({IEANSubmissionSession: session_row, IEANInvitation: invitation_row})

    with pytest.raises(InvitationExpired):
        SubmissionService(db)._resolve_session_hash("b" * 64)

    assert session_row.status == "ACTIVE"
    assert db.commit_calls == 0


def test_submission_session_with_completed_at_is_rejected_even_if_status_says_active(monkeypatch):
    import sys
    monkeypatch.setitem(sys.modules, "app.core.security", SimpleNamespace(hash_token=lambda value: "c" * 64))
    from app.models.iean_invitation import IEANInvitation
    from app.models.iean_submission_session import IEANSubmissionSession
    from app.services.administration_v2.iean.errors import InvitationRevoked
    from app.services.administration_v2.iean.submission_service import SubmissionService

    session_row = SimpleNamespace(
        session_id="SES-COMPLETED",
        invitation_id="INV-123456",
        participant_id="PAR-123456",
        status="ACTIVE",
        revoked_at=None,
        completed_at=datetime.now(timezone.utc) - timedelta(minutes=1),
        expires_at=datetime.now(timezone.utc) + timedelta(minutes=30),
        last_seen_at=None,
    )
    invitation_row = SimpleNamespace(
        invitation_id="INV-123456",
        request_id="REQ-123456",
        participant_id="PAR-123456",
    )
    db = FakeDB({IEANSubmissionSession: session_row, IEANInvitation: invitation_row})

    with pytest.raises(InvitationRevoked):
        SubmissionService(db)._resolve_session_hash("c" * 64)
    assert db.commit_calls == 0


def test_submission_start_and_finalize_both_use_central_session_resolver():
    from pathlib import Path

    path = Path(__file__).parents[1] / "app/services/administration_v2/iean/submission_service.py"
    source = path.read_text(encoding="utf-8")
    start_method = source[source.index("    def start("):source.index("    def finalize(")]
    finalize_method = source[source.index("    def finalize("):source.index("    def submit(")]
    lock_method = source[source.index("    def _lock_session_context("):source.index("    def _resolve_context(")]

    # C2.4B write paths now enter through the parent-first locking resolver.
    # That resolver delegates token bootstrap and exact parent-chain promotion
    # to the canonical read-only session-hash resolver before acquiring locks.
    assert "self._lock_session_context(session_token_hash)" in start_method
    assert "self._lock_session_context(session_token_hash)" in finalize_method
    assert "self._resolve_session_hash(" in lock_method
    assert "allow_lifecycle_normalization=True" in lock_method
    assert lock_method.count(".with_for_update()") >= 4


def test_submission_context_rejects_non_accepted_invitation_and_inactive_participant():
    from pathlib import Path

    source = (Path(__file__).parents[1] / "app/services/administration_v2/iean/submission_service.py").read_text(encoding="utf-8")
    context_method = source[source.index("    def _resolve_context("):source.index("    def get_submission_context(")]
    assert 'if invitation.status != "ACCEPTED"' in context_method
    assert "participant.status != ParticipantStatus.ACTIVE.value" in context_method


def test_iean_session_resolver_is_read_only_and_does_not_touch_last_seen():
    from pathlib import Path

    source = (Path(__file__).parents[1] / "app/services/administration_v2/iean/submission_service.py").read_text(encoding="utf-8")
    resolver = source[source.index("    def _resolve_session_hash("):source.index("    def resolve_session(")]
    assert "session.last_seen_at =" not in resolver
    assert "session.completed_at is not None" in resolver
    assert "session.expires_at <= now" in resolver
