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


def test_platform_feedback_uses_the_existing_durable_source_projector():
    migration = _read(
        BACKEND / "app/services/notifications_v2/sql/031_notifications_v2_platform_source_projector_apply.sql"
    )
    eligibility = _read(PROJECTOR / "eligibility.py")
    worker = _read(PROJECTOR / "worker.py")

    # This is an additive scope extension of the existing outbox/recipient
    # tables, not a second event engine or a new inbox.
    assert "ADD COLUMN scope_kind varchar(16) NOT NULL DEFAULT 'WORKSPACE'" in migration
    assert "ALTER COLUMN workspace_id DROP NOT NULL" in migration
    assert "ADD COLUMN platform_access_grant_id uuid NULL" in migration
    assert "ADD COLUMN platform_grant_version integer NULL" in migration
    assert "CREATE TABLE" not in migration.upper()
    assert "DROP TABLE" not in migration.upper()
    assert "TRUNCATE " not in migration.upper()

    assert "if event.scope_kind == \"PLATFORM\":" in eligibility
    assert '"feedback_centre"' in eligibility
    assert '"FEEDBACK_SUBMITTED"' in eligibility
    assert '"active_feedback_triage_grant"' in eligibility
    assert "ttl_notifications_platform_grant_is_current_v2" in eligibility
    assert "set_rls_context(db, user_id=snapshot.recipient_user_id)" in eligibility
    assert "return grant_is_current and _source_recipient_matches(db, event, snapshot)" in eligibility
    assert "ttl_notifications_source_projector_project_v2" in worker


def test_platform_feedback_snapshot_replay_preserves_event_time_grants():
    migration = _read(
        BACKEND / "app/services/notifications_v2/sql/031_notifications_v2_platform_source_projector_apply.sql"
    )
    append = migration.split(
        "CREATE OR REPLACE FUNCTION public.ttl_notifications_feedback_append_submission_v2(",
        1,
    )[1].split("$function$;", 1)[0]

    existing_lookup = append.index("SELECT * INTO v_existing")
    existing_return = append.index("RETURN v_existing.source_outbox_event_id")
    new_snapshot_resolution = append.index("FOR v_grant IN")
    new_outbox_insert = append.index("INSERT INTO public.ttl_notification_source_event_outbox_v2")
    snapshot_seal = append.index("ttl_notifications_source_event_seal_recipient_snapshot_v2")
    assert existing_lookup < existing_return < new_snapshot_resolution < new_outbox_insert < snapshot_seal
    assert "recipient_snapshot_sealed_at IS NULL" in append
    assert "recipient_snapshot_inserted_count IS DISTINCT FROM v_existing.recipient_snapshot_count" in append
    assert "v_item.workflow_status<>'RECEIVED'" in append
    assert "g.capability_code='feedback.triage'" in append
    assert "g.grant_status='ACTIVE'" in append
    assert "g.effective_from<=v_resolved_at" in append
    assert "g.revoked_at IS NULL" in append
    assert "u.email_verified IS TRUE" in append


def test_platform_feedback_privacy_and_workspace_compatibility_are_fail_closed():
    migration = _read(
        BACKEND / "app/services/notifications_v2/sql/031_notifications_v2_platform_source_projector_apply.sql"
    )
    eligibility = _read(PROJECTOR / "eligibility.py")

    assert "IF v_item.feedback_type_code IS DISTINCT FROM 'security_privacy' THEN" in migration
    assert "recipient_snapshot_count" in migration
    assert "v_recipient_count:=v_recipient_count+1" in migration
    assert "'scope_kind','PLATFORM'" in migration
    assert "'visibility_class','PLATFORM_INTERNAL'" in migration
    assert "'safe_context_json','{}'::jsonb" in migration
    assert "source_event_type='FEEDBACK_SUBMITTED'" in migration
    assert "event.scope_kind != \"WORKSPACE\" or event.workspace_id is None" in eligibility
    assert "event.scope_kind == \"PLATFORM\":" in eligibility
    assert "membership_id IS NOT NULL" in migration
    assert "membership_id IS NULL" in migration
    assert "resolver_policy_key='active_feedback_triage_grant'" in migration
    assert "resolver_policy_key IN ('request_owner','assigned_reviewer'" in migration


def test_platform_feedback_migration_has_one_complete_trigger_and_worker_acl():
    migration = _read(
        BACKEND / "app/services/notifications_v2/sql/031_notifications_v2_platform_source_projector_apply.sql"
    )
    assert migration.count(
        "CREATE OR REPLACE FUNCTION public.ttl_notifications_feedback_append_submission_v2"
    ) == 1
    assert migration.count(
        "CREATE OR REPLACE FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2"
    ) == 1
    assert migration.count(
        "CREATE OR REPLACE FUNCTION public.ttl_notifications_source_projector_project_v2"
    ) == 1
    assert migration.count(
        "CREATE TRIGGER trg_ttl_notifications_feedback_after_submission_v2"
    ) == 1
    assert migration.rstrip().endswith("COMMIT;")
    assert migration.count("COMMIT;") == 1
    assert "REVOKE ALL ON FUNCTION public.ttl_notifications_feedback_after_submission_v2()" in migration
    assert "REVOKE ALL ON FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2" in migration
    assert "GRANT EXECUTE ON FUNCTION public.ttl_notifications_source_projector_next_recipient_batch_v2" in migration
    assert "REVOKE ALL ON FUNCTION public.ttl_notifications_source_projector_project_v2" in migration
    assert "GRANT EXECUTE ON FUNCTION public.ttl_notifications_source_projector_project_v2" in migration


def test_platform_projector_postcheck_is_read_only_and_covers_new_trigger_boundary():
    postcheck = _read(
        BACKEND / "app/services/notifications_v2/sql/032_notifications_v2_platform_projector_postcheck_read_only.sql"
    )
    upper = postcheck.upper()
    assert "NOTIFICATIONS_PLATFORM_PROJECTOR_POSTCHECK=PASS" in postcheck
    assert "relforcerowsecurity" in postcheck
    assert "ttl_notifications_feedback_append_submission_v2" in postcheck
    assert "ttl_notifications_feedback_after_submission_v2" in postcheck
    assert "ttl_notifications_source_projector_project_v2" in postcheck
    assert "ttl_notifications_source_projector_next_recipient_batch_v2" in postcheck
    assert "ttl_notifications_platform_grant_is_current_v2" in postcheck
    assert "ttl_app_runtime" in postcheck
    assert "ttl_notifications_dispatcher_worker" in postcheck
    assert "CREATE " not in upper
    assert "ALTER " not in upper
    assert "DROP " not in upper
    assert "GRANT " not in upper
    assert "REVOKE " not in upper
    assert "INSERT " not in upper
    assert "UPDATE " not in upper
    assert "DELETE " not in upper
