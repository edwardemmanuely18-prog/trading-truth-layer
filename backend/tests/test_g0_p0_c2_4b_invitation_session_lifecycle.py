from __future__ import annotations

from pathlib import Path

BACKEND = Path(__file__).parents[1]
IEAN = BACKEND / "app" / "services" / "administration_v2" / "iean"


def _source(name: str) -> str:
    return (IEAN / name).read_text(encoding="utf-8")


def test_invitation_acceptance_is_single_use_and_requires_issued_state():
    source = _source("invitation_service.py")
    method = source[source.index("    def accept("):source.index("    def revoke(")]
    assert "invitation.status != InvitationStatus.ISSUED.value" in method
    assert "Invitation is no longer redeemable" in method
    assert "Accepting the same invitation again is idempotent" not in method
    assert "session.status = \"REVOKED\"" not in method


def test_invitation_acceptance_locks_parent_chain_in_stable_order():
    source = _source("invitation_service.py")
    method = source[source.index("    def accept("):source.index("    def revoke(")]
    participant_lock = method.index("self.db.query(ExternalParticipant)")
    request_lock = method.index("self.db.query(IEANEvidenceRequest)", participant_lock)
    invitation_lock = method.index("self.db.query(IEANInvitation)", request_lock)
    session_lock = method.index("self.db.query(IEANSubmissionSession)", invitation_lock)
    assert participant_lock < request_lock < invitation_lock < session_lock
    assert method.count(".with_for_update()") >= 4


def test_acceptance_fails_closed_when_an_active_session_already_exists():
    source = _source("invitation_service.py")
    method = source[source.index("    def accept("):source.index("    def revoke(")]
    active_query = method.index("IEANSubmissionSession.status == \"ACTIVE\"")
    denial = method.index("An active session already exists for this invitation")
    create_session = method.index("session = IEANSubmissionSession(")
    assert active_query < denial < create_session


def test_invitation_acceptance_commits_invitation_request_and_session_together():
    source = _source("invitation_service.py")
    method = source[source.index("    def accept("):source.index("    def revoke(")]
    assert "invitation.status = InvitationStatus.ACCEPTED.value" in method
    assert "request.status = RequestStatus.ACCEPTED.value" in method
    assert "self.db.add(session)" in method
    assert method.rfind("self.db.commit()") > method.index("self.db.add(session)")


def test_manual_invitation_revocation_locks_invitation_and_active_sessions():
    source = _source("invitation_service.py")
    method = source[source.index("    def revoke("):]
    assert ".with_for_update()" in method
    assert "IEANSubmissionSession.status == \"ACTIVE\"" in method
    assert "session.status = \"REVOKED\"" in method


def test_submission_write_paths_use_parent_first_locked_session_context():
    source = _source("submission_service.py")
    start_method = source[source.index("    def start("):source.index("    def finalize(")]
    finalize_method = source[source.index("    def finalize("):source.index("    def submit(")]
    assert "self._lock_session_context(session_token_hash)" in start_method
    assert "self._lock_session_context(session_token_hash)" in finalize_method
    assert ".with_for_update()" in start_method
    assert ".with_for_update()" in finalize_method


def test_lock_session_context_checks_expiry_and_all_parent_states():
    source = _source("submission_service.py")
    method = source[source.index("    def _lock_session_context("):source.index("    def _resolve_context(")]
    for marker in (
        "participant.status != ParticipantStatus.ACTIVE.value",
        "session.expires_at <= now",
        "session.completed_at is not None",
        "invitation.status != \"ACCEPTED\"",
        "request.status not in valid_request_states",
        "session.status = \"EXPIRED\"",
        "session.status = \"REVOKED\"",
    ):
        assert marker in method


def test_successful_finalization_consumes_session_with_completed_state():
    source = _source("submission_service.py")
    method = source[source.index("    def finalize("):source.index("    def submit(")]
    success_start = method.index("# STARTED -> SUBMITTED -> READY_FOR_CANONICALIZATION")
    success_block = method[success_start:]
    assert 'session.status = "COMPLETED"' in success_block
    assert "session.completed_at = now" in success_block
    assert success_block.index('session.status = "COMPLETED"') < success_block.index("self.db.commit()")


def test_assurance_failure_does_not_consume_submission_session():
    source = _source("submission_service.py")
    method = source[source.index("    def finalize("):source.index("    def submit(")]
    failed_block = method[method.index("if assurance.state is not AssuranceState.PASSED:"):method.index("# STARTED -> SUBMITTED -> READY_FOR_CANONICALIZATION")]
    assert "session.status = \"COMPLETED\"" not in failed_block
    assert "SubmissionAssuranceFailed" in failed_block


def test_submission_start_idempotency_reads_nested_iean_session_binding():
    source = _source("submission_service.py")
    method = source[source.index("    def start("):source.index("    def finalize(")]
    assert 'metadata.get("iean")' in method
    assert 'iean_metadata.get("session_id")' in method
    assert "existing_session_id == session.session_id" in method


def test_finalization_requires_exact_submission_session_binding():
    source = _source("submission_service.py")
    method = source[source.index("    def finalize("):source.index("    def submit(")]
    assert 'iean_metadata.get("session_id") != session.session_id' in method


def test_participant_status_change_locks_parent_before_revoking_children():
    source = _source("participant_service.py")
    status_method = source[source.index("    def set_status("):source.index("    def _revoke_external_authority(")]
    revoke_method = source[source.index("    def _revoke_external_authority("):source.index("    def record_identity_assurance(")]
    assert ".with_for_update()" in status_method
    assert ".with_for_update()" in revoke_method
    assert "IEANInvitation.invitation_id.asc()" in revoke_method
    assert "IEANSubmissionSession.session_id.asc()" in revoke_method


def test_request_lifecycle_transitions_use_row_locking():
    source = _source("request_service.py")
    assert "def get_row_for_update" in source
    for method_name in (
        "def issue(",
        "def accept(",
        "def set_status(",
    ):
        start = source.index(method_name)
        next_method = source.find("\n    def ", start + 8)
        body = source[start: next_method if next_method != -1 else len(source)]
        assert "get_row_for_update(request_id)" in body




def test_blocking_parent_locks_refresh_identity_map_after_waiting():
    for filename in ("invitation_service.py", "submission_service.py", "participant_service.py", "request_service.py"):
        source = _source(filename)
        assert source.count(".populate_existing()\n            .with_for_update()") >= 1, filename

    # The read-only session resolver must refresh production SQLAlchemy Query
    # objects while remaining compatible with the intentionally minimal C2.4A
    # FakeQuery contract (filter/first only).
    source = _source("submission_service.py")
    resolver = source[source.index("    def _resolve_session_hash("):source.index("    def resolve_session(")]
    assert 'populate_existing = getattr(session_query, "populate_existing", None)' in resolver
    assert "if callable(populate_existing):" in resolver
    assert "session_query = populate_existing()" in resolver


def test_invitation_resolution_is_read_only_and_acceptance_normalizes_expiry_under_lock():
    source = _source("invitation_service.py")
    method = source[source.index("    def _invitation("):source.index("    def _workspace_for_request(")]
    assert "allow_expired: bool = False" in method
    assert "if invitation.expires_at <= now and not allow_expired" in method
    assert "self.db.commit()" not in method
    accept = source[source.index("    def accept("):source.index("    def revoke(")]
    assert "self._invitation(token, allow_expired=True)" in accept
    assert "invitation.status = InvitationStatus.EXPIRED.value" in accept


def test_terminal_request_transition_revokes_child_invites_and_sessions():
    source = _source("request_service.py")
    method = source[source.index("    def set_status("):source.index("    def _expire_if_needed(")]
    assert "RequestStatus.CANCELLED" in method
    assert "RequestStatus.FAILED" in method
    assert "IEANInvitation.invitation_id.asc()" in method
    assert "IEANSubmissionSession.session_id.asc()" in method
    assert 'session.status = "REVOKED"' in method
    assert 'session.status = "EXPIRED"' in method
    assert 'session.status = "COMPLETED"' in method


def test_expired_parent_states_are_normalized_before_generic_revocation():
    source = _source("submission_service.py")
    method = source[source.index("    def _lock_session_context("):source.index("    def _resolve_context(")]
    expiry_block = method.index("or invitation.status == \"EXPIRED\"")
    generic_invitation_rejection = method.index('if invitation.status != "ACCEPTED":')
    assert expiry_block < generic_invitation_rejection
    assert "request.status == RequestStatus.EXPIRED.value" in method
    assert 'session.status = "EXPIRED"' in method


def test_submission_write_path_requires_an_active_request_lifecycle_state():
    source = _source("submission_service.py")
    method = source[source.index("    def _lock_session_context("):source.index("    def _resolve_context(")]
    assert "valid_request_states = {" in method
    for state in (
        "RequestStatus.ACCEPTED.value",
        "RequestStatus.SUBMITTED.value",
        "RequestStatus.PRESERVED.value",
        "RequestStatus.ASSURED.value",
        "RequestStatus.CANONICALIZATION_PENDING.value",
    ):
        assert state in method
    assert "if request.status not in valid_request_states:" in method


def test_lazy_request_expiry_locks_the_parent_request_before_children():
    source = _source("request_service.py")
    method = source[source.index("    def _expire_if_needed("):]
    assert "row = self.get_row_for_update(row.request_id)" in method
    invitation_lock = method.index("IEANInvitation.invitation_id.asc()")
    session_lock = method.index("IEANSubmissionSession.session_id.asc()")
    assert invitation_lock < session_lock
    assert method.count(".with_for_update()") >= 2


def test_lazy_request_expiry_cascades_to_invitations_and_sessions():
    source = _source("request_service.py")
    method = source[source.index("    def _expire_if_needed("):]
    assert "invitation.status = InvitationStatus.EXPIRED.value" in method
    assert 'IEANSubmissionSession.status == "ACTIVE"' in method
    assert 'session.status = "COMPLETED"' in method
    assert 'session.status = "EXPIRED"' in method
    assert "return True" in method


def test_get_request_commits_parent_and_child_expiry_together():
    source = _source("request_service.py")
    method = source[source.index("    def get_request("):source.index("    def list_requests(")]
    assert "if self._expire_if_needed(row):" in method
    assert "self.db.commit()" in method
    assert "self.db.refresh(row)" in method


def test_issue_and_accept_persist_expiry_before_returning_denial():
    source = _source("request_service.py")
    issue = source[source.index("    def issue("):source.index("    def accept(")]
    accept = source[source.index("    def accept("):source.index("    def set_status(")]
    assert "expired_now = self._expire_if_needed(row)" in issue
    assert "if expired_now:" in issue
    assert "self.db.commit()" in issue
    assert "if self._expire_if_needed(row):" in accept
    assert "self.db.commit()" in accept


def test_request_issue_cannot_reset_accepted_or_terminal_states():
    source = _source("request_service.py")
    method = source[source.index("    def issue("):source.index("    def accept(")]
    assert "row.status not in {" in method
    assert "RequestStatus.AUTHORIZED.value" in method
    assert "RequestStatus.ISSUED.value" in method
    assert "Request cannot be issued from" in method
    assert "RequestStatus.ACCEPTED.value" not in method.split("row.status not in {", 1)[1].split("}", 1)[0]
