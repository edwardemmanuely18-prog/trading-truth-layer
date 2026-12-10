from __future__ import annotations

import ast
from pathlib import Path


BACKEND = Path(__file__).resolve().parents[2]
PROJECTOR = BACKEND / "app/services/notifications_v2/source_projector"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_projector_is_a_separate_explicit_process_not_api_startup():
    config = _read(BACKEND / "app/core/config.py")
    db = _read(BACKEND / "app/core/db.py")
    main = _read(BACKEND / "app/main.py")
    runner = _read(BACKEND / "app/scripts/run_notifications_source_projector.py")
    worker = _read(PROJECTOR / "worker.py")

    assert "TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED: bool = False" in config
    assert '"notifications_source_projector": ("ttl_notifications_source_projector_worker", 1, 0)' in db
    assert '"notifications_source_projector"' in config
    assert "app.services.notifications_v2.source_projector" not in main
    assert "if __name__ == \"__main__\":" in runner
    assert "TTL_DATABASE_SERVICE" in worker
    assert "TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED" in worker


def test_source_projector_does_not_share_email_dispatcher_or_enqueue_path():
    worker = _read(PROJECTOR / "worker.py").lower()
    eligibility = _read(PROJECTOR / "eligibility.py").lower()
    combined = worker + eligibility

    forbidden = (
        "resend_email",
        "resend_api_key",
        "ttl_notifications_enqueue_recipient_v2",
        "ttl_notifications_claim_next_email_delivery_v2",
        "ttl_notification_delivery_outbox_v2",
        "ttl_notification_delivery_attempts_v2",
    )
    for marker in forbidden:
        assert marker not in combined

    assert "ttl_notifications_source_projector_claim_v2" in worker
    assert "ttl_notifications_source_projector_next_recipient_batch_v2" in worker
    assert "ttl_notifications_source_projector_project_v2" in worker
    assert "ttl_notifications_source_projector_record_failure_v2" in worker
    assert "ttl_notifications_source_projector_renew_lease_v2" in worker


def test_worker_uses_bounded_pages_and_lease_fencing_contracts():
    contracts = _read(PROJECTOR / "contracts.py")
    worker = _read(PROJECTOR / "worker.py")
    eligibility = _read(PROJECTOR / "eligibility.py")

    assert "NOT BETWEEN 1 AND 100" not in worker  # DB function owns its own exact bound.
    assert "1 <= batch_size <= 100" in worker
    assert "fencing_token" in worker
    assert "_renew_lease" in worker
    assert "MORE_REMAINING" in worker
    assert "STALE_OR_EXPIRED_LEASE" in worker
    assert "recipient_user_id" in contracts
    assert "recipient_ids != sorted(set(recipient_ids))" not in eligibility
    assert "user_ids != sorted(set(user_ids))" in eligibility


def test_event_registry_and_unresolved_iean_assignment_branches_fail_closed():
    eligibility = _read(PROJECTOR / "eligibility.py")

    expected = (
        "MARKET_ENVIRONMENT_ACQUISITION_COMPLETED",
        "MARKET_ENVIRONMENT_ACQUISITION_FAILED",
        "EVIDENCE_REQUEST_SUBMISSION_RECEIVED",
        "EVIDENCE_SUBMISSION_REVIEWED",
        "WORKSPACE_INVITATION_ACCEPTED",
        "WORKSPACE_MEMBER_LIFECYCLE_CHANGED",
        "WORKSPACE_ACCESS_PROFILE_ASSIGNED",
        "ELEVATED_PERMISSION_DECISION_RECORDED",
    )
    for event_type in expected:
        assert event_type in eligibility

    assert '"assigned_reviewer", "designated_internal_owner"' in eligibility
    assert "if key in _UNRESOLVED_SOURCE_ASSIGNMENT_KEYS" in eligibility
    assert "return False" in eligibility
    assert "resolve_member_access(db, membership, event.workspace_id)" in eligibility
    assert "WorkspaceMembership.role" not in eligibility


def test_database_preflight_is_read_only_and_checks_least_privilege():
    sql = _read(BACKEND / "app/services/notifications_v2/sql/022_notifications_source_projector_application_preflight_read_only.sql")
    preflight = _read(PROJECTOR / "deployment_preflight.py")

    assert "BEGIN TRANSACTION READ ONLY;" in sql
    assert "COMMIT;" in sql
    assert "CREATE " not in sql.upper()
    assert "ALTER " not in sql.upper()
    assert "GRANT " not in sql.upper()
    assert "ttl_notifications_source_projector_worker" in sql
    assert "ttl_app_runtime" in sql
    assert "worker_select" in sql
    assert "noncompliant_source_tables" in preflight
    assert "protected_tables_with_direct_worker_access" in preflight
    assert "market_environment_audit_events" in preflight
    assert "workspace_founder_bootstraps_v2" in sql
    assert "workspace_founder_bootstraps_v2" in preflight
    assert "group_workspace_select_policy" in preflight
    assert "ttl.workspace_id" in preflight
    assert '{"15s", "15000ms"}' in preflight
    assert "WORKER_STARTED=NO" in preflight


def test_additive_worker_files_are_valid_python():
    paths = [
        PROJECTOR / "__init__.py",
        PROJECTOR / "contracts.py",
        PROJECTOR / "eligibility.py",
        PROJECTOR / "worker.py",
        PROJECTOR / "deployment_preflight.py",
        BACKEND / "app/scripts/run_notifications_source_projector.py",
        BACKEND / "app/scripts/preflight_notifications_source_projector.py",
    ]
    for path in paths:
        ast.parse(_read(path), filename=str(path))


def test_zero_recipient_snapshot_reaches_database_terminal_suppression_path():
    eligibility = _read(PROJECTOR / "eligibility.py")
    worker = _read(PROJECTOR / "worker.py")

    assert "event.recipient_snapshot_count != 0" in eligibility
    assert "A sealed zero-recipient source snapshot is valid" in worker
    assert "_project_page(event, authorized_ids, batch_size, last_user_id)" in worker
    assert 'result_code in {"PROJECTED", "SUPPRESSED"}' in worker


def test_exact_source_identity_contracts_are_enforced():
    eligibility = _read(PROJECTOR / "eligibility.py")

    for marker in (
        '"me-audit:([1-9][0-9]{0,18})"',
        'f"{event.source_entity_id}:{attempt_count}"',
        'f"iean-submission:{event.source_entity_id}"',
        '"iean-review-audit:"',
        'f"workspace-invite-accepted:',
        '"workspace-membership-lifecycle-audit:"',
        '"workspace-access-profile-audit:"',
        '"elevated-permission-decision-audit:"',
    ):
        assert marker in eligibility

    assert "administration_membership_roles_v2" in eligibility
    assert "iean_request_owner_v1" in eligibility
    assert "me_original_requester_v1" in eligibility


def test_unresolved_iean_assignments_are_validated_but_never_authorized():
    eligibility = _read(PROJECTOR / "eligibility.py")
    assert '"EVIDENCE_REQUEST_SUBMISSION_RECEIVED": {"request_owner", "assigned_reviewer"}' in eligibility
    assert '"EVIDENCE_SUBMISSION_REVIEWED": {"request_owner", "designated_internal_owner"}' in eligibility
    assert "if key in _UNRESOLVED_SOURCE_ASSIGNMENT_KEYS" in eligibility
    assert "return False" in eligibility
    assert "resolve_member_access(db, membership, event.workspace_id)" in eligibility


def test_worker_process_has_no_fastapi_main_or_email_dispatcher_registration():
    main_source = _read(BACKEND / "app/main.py")
    db = _read(BACKEND / "app/core/db.py")
    config = _read(BACKEND / "app/core/config.py")
    assert "app.services.notifications_v2.source_projector" not in main_source
    assert '"notifications_source_projector": ("ttl_notifications_source_projector_worker", 1, 0)' in db
    assert "TTL_NOTIFICATIONS_SOURCE_PROJECTOR_ENABLED: bool = False" in config
    assert "ttl_notifications_claim_next_email_delivery_v2" not in _read(PROJECTOR / "worker.py")
