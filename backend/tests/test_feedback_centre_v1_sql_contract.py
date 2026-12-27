from __future__ import annotations

from pathlib import Path
import re


BACKEND_ROOT = Path(__file__).resolve().parents[1]
SQL_ROOT = BACKEND_ROOT / "app" / "services" / "feedback_centre_v1" / "sql"
SERVICE_PATH = BACKEND_ROOT / "app" / "services" / "feedback_centre_v1" / "service.py"
ROUTE_PATH = BACKEND_ROOT / "app" / "api" / "routes" / "feedback_centre_v1.py"


def _sql(name: str) -> str:
    return (SQL_ROOT / name).read_text(encoding="utf-8")


def test_fc_p02_schema_defines_eleven_forced_rls_tables():
    schema = _sql("002_fc_p02_schema_rls_apply.sql")
    expected = (
        "ttl_feedback_categories_v1",
        "ttl_feedback_items_v1",
        "ttl_feedback_messages_v1",
        "ttl_feedback_events_v1",
        "ttl_feedback_assignments_v1",
        "ttl_feedback_decisions_v1",
        "ttl_feedback_links_v1",
        "ttl_feedback_attachments_v1",
        "ttl_feedback_platform_access_grants_v1",
        "ttl_feedback_security_payloads_v1",
        "ttl_feedback_ai_assessments_v1",
    )

    for table in expected:
        assert f"CREATE TABLE IF NOT EXISTS public.{table}" in schema
        assert f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY" in schema
        assert f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY" in schema


def test_fc_p02_runtime_privileges_start_from_deny_all_and_allowlist_customer_intake():
    schema = _sql("002_fc_p02_schema_rls_apply.sql")

    assert "REVOKE ALL PRIVILEGES ON TABLE" in schema
    assert "FROM PUBLIC, ttl_app_runtime" in schema
    assert "REVOKE ALL PRIVILEGES ON SEQUENCE" in schema

    for table in (
        "ttl_feedback_categories_v1",
        "ttl_feedback_items_v1",
        "ttl_feedback_messages_v1",
        "ttl_feedback_events_v1",
        "ttl_feedback_platform_access_grants_v1",
    ):
        assert re.search(
            rf"GRANT SELECT(?:,INSERT)? ON public\.{table} TO ttl_app_runtime",
            schema,
        )

    for table in (
        "ttl_feedback_assignments_v1",
        "ttl_feedback_decisions_v1",
        "ttl_feedback_links_v1",
        "ttl_feedback_security_payloads_v1",
        "ttl_feedback_ai_assessments_v1",
    ):
        assert not re.search(
            rf"GRANT [A-Z, ]+ ON public\.{table} TO ttl_app_runtime",
            schema,
        )

    assert re.search(
        r"GRANT SELECT,INSERT,UPDATE ON public\.ttl_feedback_attachments_v1 TO ttl_app_runtime",
        schema,
    )
    assert not re.search(
        r"GRANT [A-Z, ]*DELETE[A-Z, ]* ON public\.ttl_feedback_attachments_v1 TO ttl_app_runtime",
        schema,
    )
    for policy in (
        "ttl_feedback_attachments_customer_read_v1",
        "ttl_feedback_attachments_customer_insert_v1",
        "ttl_feedback_attachments_controlled_update_v1",
    ):
        assert policy in schema


def test_fc_p02_security_privacy_intake_is_not_available_through_ordinary_customer_flow():
    schema = _sql("002_fc_p02_schema_rls_apply.sql")
    service = SERVICE_PATH.read_text(encoding="utf-8")
    route = ROUTE_PATH.read_text(encoding="utf-8")

    assert "FEEDBACK_SECURITY_RESTRICTED_INTAKE_REQUIRED" in schema
    assert "FEEDBACK_SECURITY_SUBMISSION_MUST_REMAIN_PRIVATE" in schema
    assert "Security/privacy submission uses the restricted intake flow" in (
        BACKEND_ROOT / "app" / "schemas" / "feedback_centre_v1.py"
    ).read_text(encoding="utf-8")
    assert "security_privacy" in service
    assert "security_privacy" not in route


def test_fc_p02_security_data_is_excluded_from_ordinary_platform_and_shared_reads():
    schema = _sql("002_fc_p02_schema_rls_apply.sql")

    for table, policy in (
        ("ttl_feedback_items_v1", "ttl_feedback_items_select_v1"),
        ("ttl_feedback_messages_v1", "ttl_feedback_messages_select_v1"),
        ("ttl_feedback_events_v1", "ttl_feedback_events_select_v1"),
        ("ttl_feedback_attachments_v1", "ttl_feedback_attachments_platform_read_v1"),
    ):
        assert policy in schema
        start = schema.index(policy)
        policy_sql = schema[start : start + 1800]
        assert "ttl.feedback_security_access" in policy_sql

    item_select = schema.split("CREATE POLICY ttl_feedback_items_select_v1", 1)[1]
    item_select = item_select.split(");", 1)[0]
    assert "feedback_type_code <> 'security_privacy'" in item_select
    assert "ttl.feedback_shared_read" in item_select


def test_fc_p02_staff_message_and_event_writes_bind_authenticated_actor_and_operation_scope():
    schema = _sql("002_fc_p02_schema_rls_apply.sql")

    message_insert = schema.split(
        "CREATE POLICY ttl_feedback_messages_insert_v1", 1
    )[1].split(");", 1)[0]
    assert "ttl.feedback_platform_access" in message_insert
    assert "ttl.feedback_respond_access" in message_insert
    assert "author_user_id=NULLIF(current_setting('ttl.user_id'" in message_insert
    assert "author_kind='TTL_STAFF'" in message_insert
    assert "visibility_class='CUSTOMER_VISIBLE'" in message_insert

    event_insert = schema.split(
        "CREATE POLICY ttl_feedback_events_insert_v1", 1
    )[1].split(");", 1)[0]
    assert "ttl.feedback_record_manage" in event_insert
    assert "actor_user_id=NULLIF(current_setting('ttl.user_id'" in event_insert
    assert "actor_kind='TTL_STAFF'" in event_insert


def test_fc_p02_read_only_preflight_and_postcheck_cover_release_boundaries():
    preflight = _sql("001_fc_p02_preflight_read_only.sql")
    postcheck = _sql("003_fc_p02_postcheck_read_only.sql")

    assert "FC_P02_PREFLIGHT=PASS" in preflight
    assert "CREATE TABLE" not in preflight.upper()
    assert "ALTER TABLE" not in preflight.upper()

    assert "FC_P02_POSTCHECK=PASS" in postcheck
    assert "has_table_privilege" in postcheck
    assert "has_sequence_privilege" in postcheck
    assert "PUBLIC ACLs found" in postcheck
    assert "security_boundary=checked" in postcheck
    assert "policies>=20" in postcheck


def test_fc_p02_customer_reply_after_resolution_is_a_conflict_not_an_unhandled_sql_error():
    service = SERVICE_PATH.read_text(encoding="utf-8")
    route = ROUTE_PATH.read_text(encoding="utf-8")

    assert 'item.workflow_status in {"RESOLVED", "CLOSED"}' in service
    assert 'FeedbackConflict("FEEDBACK_REPLY_WINDOW_CLOSED")' in service
    assert 'status_code=409, detail={"code": str(exc)}' in route


def test_fc_p02_idempotency_payload_comparison_has_one_canonical_user_impact_field():
    service = SERVICE_PATH.read_text(encoding="utf-8")
    assert service.count('"user_impact": existing.user_impact') == 1
    assert '"user_reported_impact": existing.user_reported_impact' in service


def test_fc_p02_taxonomy_effective_dates_and_visibility_are_enforced_by_database():
    schema = _sql("002_fc_p02_schema_rls_apply.sql")
    service = SERVICE_PATH.read_text(encoding="utf-8")

    assert "effective_from <= now()" in schema
    assert "effective_to IS NULL OR effective_to > now()" in schema
    assert "frequency_code,visibility" in schema
    assert "FeedbackCategoryV1.effective_from <= now" in service
    assert "FeedbackCategoryV1.effective_to > now" in service


def test_fc_p02_customer_reply_serialization_and_staff_terminal_state_guard():
    schema = _sql("002_fc_p02_schema_rls_apply.sql")
    service = SERVICE_PATH.read_text(encoding="utf-8")

    assert ".with_for_update().first()" in service
    staff_insert = schema.split(
        "CREATE POLICY ttl_feedback_messages_insert_v1", 1
    )[1].split("DROP POLICY IF EXISTS ttl_feedback_events_select_v1", 1)[0]
    assert "i.workflow_status NOT IN ('RESOLVED','CLOSED')" in staff_insert


def test_fc_p02_idempotency_header_is_normalized_and_validated():
    route = ROUTE_PATH.read_text(encoding="utf-8")

    assert 'normalized_idempotency_key = idempotency_key.strip()' in route
    assert 'r"[A-Za-z0-9._:-]{16,128}"' in route
    assert "FEEDBACK_IDEMPOTENCY_KEY_INVALID" in route
    assert "idempotency_key=normalized_idempotency_key" in route


def test_fc_p02_customer_routes_are_closed_until_release_gate_is_enabled():
    config = (BACKEND_ROOT / "app" / "core" / "config.py").read_text(encoding="utf-8")
    main = (BACKEND_ROOT / "app" / "main.py").read_text(encoding="utf-8")
    route = (BACKEND_ROOT / "app" / "api" / "routes" / "feedback_centre_v1.py").read_text(encoding="utf-8")

    assert "TTL_FEEDBACK_CENTRE_V1_ENABLED: bool = False" in config
    assert "if settings.TTL_FEEDBACK_CENTRE_V1_ENABLED:" not in main
    assert "app.include_router(feedback_centre_v1_router, prefix=\"/api\")" in main
    assert "dependencies=[Depends(_require_feedback_centre_enabled)]" in route
    assert "FEEDBACK_CENTRE_UNAVAILABLE" in route
    assert 'include_in_schema=getattr(settings, "TTL_FEEDBACK_CENTRE_V1_ENABLED", False)' in route


def test_fc_p02_versioned_form_contract_migration_is_additive_and_immutable():
    preflight = _sql("004_fc_p02_form_contract_preflight_read_only.sql")
    apply = _sql("005_fc_p02_form_contract_apply.sql")
    postcheck = _sql("006_fc_p02_form_contract_postcheck_read_only.sql")

    assert "FC_P02_FORM_PREFLIGHT=PASS" in preflight
    assert "ADD COLUMN IF NOT EXISTS form_version varchar(16)" in apply
    assert "ADD COLUMN IF NOT EXISTS form_answers_json jsonb" in apply
    assert "DEFAULT '1.0'" in apply
    assert "DEFAULT '{}'::jsonb" in apply
    assert "form_version IS DISTINCT FROM OLD.form_version" in apply
    assert "form_answers_json IS DISTINCT FROM OLD.form_answers_json" in apply
    assert "FC_P02_FORM_POSTCHECK=PASS" in postcheck


def test_fc_p02_dynamic_form_catalogue_is_authenticated_and_database_taxonomy_backed():
    route = ROUTE_PATH.read_text(encoding="utf-8")
    service = SERVICE_PATH.read_text(encoding="utf-8")
    assert '/feedback/v1/forms' in route
    assert 'Depends(require_v2_workspace_access)' in route
    assert 'get_active_feedback_form_catalogue(db)' in route
    assert 'list_active_categories(db)' in service
    assert 'get_feedback_form_catalogue(active_type_codes=active_types)' in service


def test_fc_p02_form_version_answers_and_safe_context_are_persisted_and_idempotent():
    schema = (BACKEND_ROOT / "app" / "schemas" / "feedback_centre_v1.py").read_text(encoding="utf-8")
    model = (BACKEND_ROOT / "app" / "models" / "feedback_centre_v1.py").read_text(encoding="utf-8")
    service = SERVICE_PATH.read_text(encoding="utf-8")
    projection = (BACKEND_ROOT / "app" / "services" / "feedback_centre_v1" / "customer_projection.py").read_text(encoding="utf-8")
    route = ROUTE_PATH.read_text(encoding="utf-8")

    assert 'form_answers: dict[str, str]' in schema
    assert 'validate_form_answers(self.feedback_type_code, self.form_answers)' in schema
    assert 'validate_context_route_key' in schema
    assert 'validate_release_identifier' in schema
    assert 'form_version = Column(String(16)' in model
    assert 'form_answers_json = Column(JSONB' in model
    assert 'form_answers_json=dict(payload.get("form_answers") or {})' in service
    assert '"form_answers": existing.form_answers_json or {}' in service
    assert '"form_answers": item.form_answers_json or {}' in projection
    assert 'Feedback-Form-Version' in route
    assert 'validate_form_version(form_version)' in route


def test_fc_p02_attachment_limits_are_approved_but_upload_activation_remains_gated():
    forms = (BACKEND_ROOT / "app" / "services" / "feedback_centre_v1" / "forms.py").read_text(encoding="utf-8")
    route = ROUTE_PATH.read_text(encoding="utf-8")
    config = (BACKEND_ROOT / "app" / "core" / "config.py").read_text(encoding="utf-8")
    assert '"enabled": False' in forms
    assert '"max_file_bytes": 10 * 1024 * 1024' in forms
    assert '"max_files_per_feedback_item": 5' in forms
    assert '"max_total_bytes_per_feedback_item": 25 * 1024 * 1024' in forms
    assert '"retention_clock_starts": "GOVERNED_FEEDBACK_CLOSURE"' in forms
    assert 'TTL_FEEDBACK_ATTACHMENT_UPLOAD_ENABLED: bool = False' in config
    assert '/attachments/intents' in route
    assert '/attachments/{attachment_id}/content' in route


def test_fc_p02_submission_route_requires_explicit_form_version_and_idempotency_headers():
    import ast

    route = ROUTE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(route)
    submit = next(
        node for node in tree.body
        if isinstance(node, ast.FunctionDef) and node.name == "submit_feedback"
    )
    argument_defaults = dict(zip(
        [arg.arg for arg in submit.args.args[-len(submit.args.defaults):]],
        submit.args.defaults,
    ))
    assert "form_version" in [arg.arg for arg in submit.args.args]
    assert "idempotency_key" in [arg.arg for arg in submit.args.args]
    form_header = ast.unparse(argument_defaults["form_version"])
    idempotency_header = ast.unparse(argument_defaults["idempotency_key"])
    assert "Feedback-Form-Version" in form_header
    assert "default=" not in form_header
    assert "Idempotency-Key" in idempotency_header
    assert "default=" not in idempotency_header


def test_fc_p02_form_catalogue_route_is_workspace_authenticated_and_attachment_routes_are_workspace_scoped():
    import ast

    route = ROUTE_PATH.read_text(encoding="utf-8")
    tree = ast.parse(route)
    routes = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            routes[node.name] = [ast.unparse(d) for d in node.decorator_list]

    forms_decorators = " ".join(routes.get("feedback_forms", []))
    assert "/workspaces/{workspace_id}/feedback/v1/forms" in forms_decorators
    assert "Depends(require_v2_workspace_access)" in route[
        route.index("def feedback_forms"):route.index("def feedback_categories")
    ]
    for route_name in (
        "create_feedback_attachment_intent",
        "upload_feedback_attachment_content",
        "download_feedback_attachment_content",
    ):
        assert route_name in routes
        assert "Depends(require_v2_workspace_access)" in route[
            route.index(f"def {route_name}"):route.index("\n\n",route.index(f"def {route_name}"))
        ]


def test_fc_p02_customer_withdrawal_is_append_only_idempotent_and_does_not_change_status():
    service = SERVICE_PATH.read_text(encoding="utf-8")
    route = ROUTE_PATH.read_text(encoding="utf-8")
    schema = (BACKEND_ROOT / "app" / "schemas" / "feedback_centre_v1.py").read_text(encoding="utf-8")

    withdrawal = service.split(
        "def request_customer_feedback_withdrawal", 1
    )[1].split("def require_active_platform_feedback_grant", 1)[0]
    assert ".with_for_update()" in withdrawal
    assert 'event_code == "WITHDRAWAL_REQUESTED"' in withdrawal
    assert 'event_code="WITHDRAWAL_REQUESTED"' in withdrawal
    assert "from_status=item.workflow_status" in withdrawal
    assert "to_status=item.workflow_status" in withdrawal
    assert "FEEDBACK_WITHDRAWAL_REQUESTED" in withdrawal
    assert '"duplicate_request": True' in withdrawal
    assert '"duplicate_request": False' in withdrawal
    assert '"/workspaces/{workspace_id}/feedback/v1/items/{feedback_id}/withdraw"' in route
    assert "class FeedbackWithdrawalResponse" in schema
    assert "item.workflow_status =" not in withdrawal


def test_fc_p02_customer_withdrawal_rls_policy_and_migration_are_submitter_scoped():
    canonical = _sql("002_fc_p02_schema_rls_apply.sql")
    preflight = _sql("007_fc_p02_withdrawal_rls_preflight_read_only.sql")
    apply = _sql("008_fc_p02_withdrawal_rls_apply.sql")
    postcheck = _sql("009_fc_p02_withdrawal_rls_postcheck_read_only.sql")

    event_policy = canonical.split(
        "CREATE POLICY ttl_feedback_events_insert_v1", 1
    )[1].split("DROP POLICY IF EXISTS ttl_feedback_assignment_platform_v1", 1)[0]
    assert "WITHDRAWAL_REQUESTED" in event_policy
    assert "from_status=to_status" in event_policy
    assert "i.workflow_status=from_status" in event_policy
    assert "i.submitter_user_id=actor_user_id" in event_policy
    assert "i.feedback_type_code <> 'security_privacy'" in event_policy
    assert "FC_P02_WITHDRAWAL_PREFLIGHT=PASS" in preflight
    assert "DROP POLICY IF EXISTS ttl_feedback_events_insert_v1" in apply
    assert "WITHDRAWAL_REQUESTED" in apply
    assert "FC_P02_WITHDRAWAL_POSTCHECK=PASS" in postcheck


def test_fc_p02_attachment_upgrade_preflight_is_read_only_and_fails_closed_on_legacy_rows():
    preflight = _sql("010_fc_p02_attachment_upgrade_preflight_read_only.sql")
    assert "SELECT count(*) INTO v_rows FROM public.ttl_feedback_attachments_v1" in preflight
    assert "IF v_rows <> 0" in preflight
    assert "manual reconciliation required, no rows were altered" in preflight
    assert "relrowsecurity" in preflight and "relforcerowsecurity" in preflight
    assert "ttl_feedback_attachments_platform_read_v1" in preflight
    assert "partial prior attachment lifecycle upgrade found" in preflight
    assert "RAISE NOTICE 'FC_P02_ATTACHMENT_PREFLIGHT=PASS" in preflight
    assert "ALTER TABLE" not in preflight
    assert "CREATE POLICY" not in preflight


def test_fc_p02_attachment_upgrade_apply_is_additive_and_least_privilege():
    apply = _sql("011_fc_p02_attachment_lifecycle_apply.sql")
    assert "BEGIN;" in apply and "COMMIT;" in apply
    assert "LOCK TABLE public.ttl_feedback_attachments_v1 IN ACCESS EXCLUSIVE MODE" in apply
    assert "IF v_rows <> 0" in apply
    for column in (
        "upload_expires_at", "uploaded_at", "storage_version_id",
        "retention_policy_code", "retention_duration_days",
        "retention_expires_at", "retention_state",
    ):
        assert f"ADD COLUMN {column}" in apply
    assert "DROP POLICY IF EXISTS ttl_feedback_attachments_platform_read_v1" not in apply
    assert "ttl_feedback_attachments_platform_read_v1" not in apply
    assert "ttl_feedback_attachments_customer_read_v1" in apply
    assert "ttl_feedback_attachments_customer_insert_v1" in apply
    assert "ttl_feedback_attachments_controlled_update_v1" in apply
    assert "FEEDBACK_ATTACHMENT_RETENTION_MUST_START_AT_PARENT_CLOSURE" in apply
    assert "FEEDBACK_ATTACHMENT_RETENTION_PURGE_TRANSITION_INVALID" in apply
    assert "FROM PUBLIC, ttl_app_runtime" in apply
    assert "GRANT SELECT,INSERT,UPDATE ON TABLE public.ttl_feedback_attachments_v1 TO ttl_app_runtime" in apply
    assert "GRANT SELECT,INSERT,UPDATE,DELETE" not in apply


def test_fc_p02_attachment_upgrade_postcheck_verifies_rls_trigger_indexes_and_runtime_grants():
    postcheck = _sql("012_fc_p02_attachment_upgrade_postcheck_read_only.sql")
    assert "lifecycle_columns=7" in postcheck
    assert "policies=4" in postcheck
    assert "relrowsecurity" in postcheck and "relforcerowsecurity" in postcheck
    assert "trg_ttl_feedback_attachment_guard_v1" in postcheck
    assert "ix_ttl_feedback_attachment_item_created_v1" in postcheck
    assert "ix_ttl_feedback_attachment_retention_v1" in postcheck
    assert "has_table_privilege('ttl_app_runtime','public.ttl_feedback_attachments_v1','DELETE')" in postcheck
    assert "runtime=select_insert_update; delete=denied" in postcheck


def test_fc_p02_attachment_canonical_and_upgrade_guard_functions_are_aligned():
    canonical = _sql("002_fc_p02_schema_rls_apply.sql")
    apply = _sql("011_fc_p02_attachment_lifecycle_apply.sql")
    def trigger_body(sql: str) -> str:
        return sql.split(
            "CREATE OR REPLACE FUNCTION public.ttl_feedback_attachment_guard_v1()", 1
        )[1].split("DROP TRIGGER IF EXISTS trg_ttl_feedback_attachment_guard_v1", 1)[0]
    for required in (
        "feedback_attachment_scan_access",
        "feedback_attachment_purge_access",
        "FEEDBACK_ATTACHMENT_DECLARED_METADATA_IMMUTABLE",
        "FEEDBACK_ATTACHMENT_RETENTION_MUST_START_AT_PARENT_CLOSURE",
        "FEEDBACK_ATTACHMENT_RETENTION_PURGE_TRANSITION_INVALID",
        "FEEDBACK_ATTACHMENT_INTENT_EXPIRY_TRANSITION_INVALID",
        "IF v_manage AND NOT v_purge",
    ):
        assert required in trigger_body(canonical)
        assert required in trigger_body(apply)


def test_fc_p05_intelligence_preflight_is_read_only_and_validates_existing_assessment_rows():
    preflight = _sql("022_fc_p05_intelligence_preflight_read_only.sql")
    assert "DO $fc_p05_ai_preflight$" in preflight
    assert "relrowsecurity" in preflight and "relforcerowsecurity" in preflight
    assert "ttl_feedback_ai_platform_v1" in preflight
    assert "GROUP BY workspace_id,feedback_id,model_identifier,prompt_version" in preflight
    assert "CREATE POLICY" not in preflight.upper()
    assert "ALTER TABLE" not in preflight.upper()
    assert "GRANT " not in preflight.upper()


def test_fc_p05_intelligence_apply_replaces_broad_policy_and_limits_reviewer_updates():
    apply = _sql("023_fc_p05_intelligence_apply.sql")
    assert "BEGIN;" in apply and "COMMIT;" in apply
    assert "DROP POLICY IF EXISTS ttl_feedback_ai_platform_v1" in apply
    assert "feedback_platform_access" in apply
    assert "feedback_investigate_access" in apply
    assert "feedback_record_manage" in apply
    assert "feedback_type_code <> 'security_privacy'" in apply
    assert "feedback_security_access" not in apply
    assert "CREATE UNIQUE INDEX IF NOT EXISTS uq_ttl_feedback_ai_item_model_prompt_v1" in apply
    assert "created_by_user_id" in apply
    assert "GRANT SELECT,INSERT ON TABLE public.ttl_feedback_ai_assessments_v1" in apply
    assert "GRANT UPDATE (review_state,reviewed_by_user_id,reviewed_at)" in apply
    assert "GRANT UPDATE ON TABLE public.ttl_feedback_ai_assessments_v1" not in apply
    assert "FOR ALL TO ttl_app_runtime" not in apply
    assert "REVOKE DELETE" in apply


def test_fc_p05_intelligence_postcheck_is_read_only_and_verifies_column_level_privileges():
    postcheck = _sql("024_fc_p05_intelligence_postcheck_read_only.sql")
    assert "CREATE POLICY" not in postcheck.upper()
    assert "GRANT " not in postcheck.upper()
    assert "relrowsecurity" in postcheck and "relforcerowsecurity" in postcheck
    assert "uq_ttl_feedback_ai_item_model_prompt_v1" in postcheck
    assert "has_column_privilege" in postcheck
    assert "assessment_payload_json','UPDATE'" in postcheck
    assert "security_privacy" in postcheck
    assert "similar_feedback_ids','UPDATE'" in postcheck
    assert "has_table_privilege('ttl_app_runtime','public.ttl_feedback_ai_assessments_v1','DELETE')" in postcheck


def test_fc_p05_orm_ai_assessment_matches_creator_and_idempotency_migration():
    model = (BACKEND_ROOT / "app/models/feedback_centre_v1.py").read_text(encoding="utf-8")
    assessment = model.split("class FeedbackAIAssessmentV1(Base):", 1)[1]
    assert "created_by_user_id = Column(Integer, ForeignKey(\"users.id\"), nullable=True)" in assessment
    assert "uq_ttl_feedback_ai_item_model_prompt_v1" in assessment


def test_fc_p05_sentiment_and_recurring_services_are_bounded_and_fail_closed():
    service = SERVICE_PATH.read_text(encoding="utf-8")
    assert "_FEEDBACK_INTELLIGENCE_MIN_BUCKET_SIZE = 3" in service
    assert "_FEEDBACK_INTELLIGENCE_MAX_CANDIDATES = 500" in service
    assert 'FeedbackItemV1.feedback_type_code != "security_privacy"' in service
    assert ".with_for_update().limit(500).all()" in service
    assert "created_by_user_id=actor_user_id" in service
    assert "reported_sentiment_overwritten" in service
    assert "returns_item_text_or_ids" in service
    assert "member_ids = sorted" not in service


def test_fc_p05_cluster_references_are_not_derived_from_text_hashes_or_item_ids():
    service = SERVICE_PATH.read_text(encoding="utf-8")
    assert "FC-THEME-" in service
    assert "hashlib" not in service
    assert "member_ids = sorted" not in service



def test_fc_p08_staff_access_governance_migration_is_additive_and_fail_closed():
    preflight = _sql("029_fc_p08_staff_access_preflight_read_only.sql")
    apply = _sql("030_fc_p08_staff_access_governance_apply.sql")
    postcheck = _sql("031_fc_p08_staff_access_postcheck_read_only.sql")

    assert "SELECT" in preflight.upper()
    assert "CREATE POLICY" not in preflight.upper()
    assert "ALTER TABLE" not in preflight.upper()
    assert "grant_rows" in preflight
    assert "IF v_count <> 0" in apply
    assert "ADD COLUMN IF NOT EXISTS decided_by_user_id" in apply
    assert "ADD COLUMN IF NOT EXISTS decided_at" in apply
    assert "ADD COLUMN IF NOT EXISTS decision_reason" in apply
    assert "ADD COLUMN IF NOT EXISTS revocation_reason" in apply
    assert "trg_ttl_feedback_platform_access_guard_v2" in apply
    assert "TTL_STAFF_ACCESS_SELF_APPROVAL_FORBIDDEN" in apply
    assert "TTL_STAFF_ACCESS_BOOTSTRAP_ALREADY_CONSUMED" in apply
    assert "TTL_STAFF_ACCESS_MANAGER_APPROVAL_REQUIRED" in apply
    assert "TTL_STAFF_ACCESS_REVOCATION_AUTHORIZATION_INVALID" in apply
    assert "GRANT INSERT (user_id,capability_code,requested_by_user_id,reason)" in apply
    assert "GRANT UPDATE (" in apply
    assert "GRANT INSERT ON public.ttl_feedback_platform_access_grants_v1 TO ttl_app_runtime" not in apply
    assert "SECURITY INVOKER" in apply
    assert "SECURITY DEFINER" not in apply
    assert "ttl_feedback_staff_access_audit_insert_v1" in apply
    assert "ttl.feedback_access_audit" in apply
    assert "TTL_STAFF_ACCESS_EXPIRED" in apply
    assert "actor_id::text=NULLIF(current_setting('ttl.user_id',true),'')" in apply
    assert "revoked_at IS NULL" in apply
    assert "revocation_reason IS NULL" in apply
    assert "SECURITY DEFINER" not in apply
    assert "CREATE POLICY ttl_feedback_grants_self_request_v2" in apply
    assert "CREATE POLICY ttl_feedback_grants_bootstrap_select_v2" in apply
    assert "CREATE POLICY ttl_feedback_grants_bootstrap_decision_v2" in apply
    assert "CREATE POLICY" not in postcheck.upper()
    assert "GRANT " not in postcheck.upper()
    assert "has_column_privilege" in postcheck
    assert "ttl_feedback_staff_access_audit_insert_v1" in postcheck
    assert "with_check LIKE '%actor_id%'" in postcheck



def test_fc_p08_staff_access_audit_insert_returning_has_narrow_select_policy():
    insert_apply = _sql("030_fc_p08_staff_access_governance_apply.sql")
    preflight = _sql("032_fc_p08_staff_access_audit_returning_preflight_read_only.sql")
    select_apply = _sql("033_fc_p08_staff_access_audit_returning_select_policy_apply.sql")
    postcheck = _sql("034_fc_p08_staff_access_audit_returning_postcheck_read_only.sql")

    assert "CREATE POLICY ttl_feedback_staff_access_audit_insert_v1" in insert_apply
    assert "CREATE POLICY ttl_feedback_staff_access_audit_select_v1" in select_apply
    for sql in (insert_apply, select_apply):
        assert "TO ttl_app_runtime" in sql
        assert "provenance_scope='PLATFORM'" in sql
        assert "workspace_id IS NULL" in sql
        assert "ttl.feedback_access_audit" in sql
        assert "TTL_STAFF_ACCESS_REQUESTED" in sql
        assert "TTL_STAFF_ACCESS_APPROVED" in sql
        assert "TTL_STAFF_ACCESS_REJECTED" in sql
        assert "TTL_STAFF_ACCESS_REVOKED" in sql
        assert "TTL_STAFF_ACCESS_EXPIRED" in sql
        assert "ttl_feedback_platform_access_grant" in sql
        assert "actor_id::text=NULLIF(current_setting('ttl.user_id',true),'')" in sql

    assert "SELECT" in preflight.upper()
    assert "CREATE POLICY" not in preflight.upper()
    assert "ALTER TABLE" not in preflight.upper()
    assert "WITH CHECK" not in select_apply.upper()
    assert "USING (" in select_apply
    assert "FC_P08_AUDIT_RETURNING_PASS" in postcheck
    assert "has_table_privilege('ttl_app_runtime','public.audit_events','SELECT')" in postcheck
    assert "ttl_feedback_staff_access_audit_select_v1" in postcheck
    assert "ttl.feedback_access_audit" in postcheck


def test_fc_p08_staff_access_service_never_self_approves_and_requires_explicit_bootstrap_reviewer():
    staff = (BACKEND_ROOT / "app/services/feedback_centre_v1/staff_access.py").read_text(encoding="utf-8")
    config = (BACKEND_ROOT / "app/core/config.py").read_text(encoding="utf-8")
    rls = (BACKEND_ROOT / "app/core/rls_context.py").read_text(encoding="utf-8")
    model = (BACKEND_ROOT / "app/models/feedback_centre_v1.py").read_text(encoding="utf-8")

    assert 'TTL_FEEDBACK_ACCESS_BOOTSTRAP_REVIEWER_USER_ID: int | None = None' in config
    assert 'if user is None or user.email_verified is not True' in staff
    assert 'requested_by_user_id=user_id' in staff
    assert 'grant_status == "PENDING"' in staff
    assert 'TTL_STAFF_ACCESS_SELF_APPROVAL_FORBIDDEN' in staff
    assert 'if configured_reviewer_id != int(user_id)' in staff
    assert 'access_bootstrap=True' in staff
    assert 'feedback_access_bootstrap' in rls
    assert 'decided_by_user_id' in model
    assert 'revocation_reason' in model


def test_fc_p08_staff_access_api_and_frontend_have_separate_self_service_review_and_revoke_paths():
    route = (BACKEND_ROOT / "app/api/routes/feedback_centre_v1.py").read_text(encoding="utf-8")
    api = (BACKEND_ROOT.parent / "frontend/src/lib/platform-ttl-staff-access-api.ts").read_text(encoding="utf-8")
    component = (BACKEND_ROOT.parent / "frontend/src/components/feedback-centre/TTLStaffAccessManagement.tsx").read_text(encoding="utf-8")
    navbar = (BACKEND_ROOT.parent / "frontend/src/components/Navbar.tsx").read_text(encoding="utf-8")

    for path in (
        '/platform/feedback/v1/access/me',
        '/platform/feedback/v1/access/requests',
        '/platform/feedback/v1/access/requests/{grant_id}/decision',
        '/platform/feedback/v1/access/grants/{grant_id}/revoke',
    ):
        assert path in route
    assert "requestTTLStaffAccess" in api
    assert "decideTTLStaffAccessRequest" in api
    assert "revokeTTLStaffAccessGrant" in api
    assert "No access has been activated" in component
    assert "TTL Staff Workspace" in navbar
