from pathlib import Path


def _planning_service_source() -> str:
    service_path = Path(__file__).resolve().parents[1] / "services" / "case_governance_planning.py"
    return service_path.read_text(encoding="utf-8")


def test_schema_readiness_probe_requires_all_six_guard_triggers():
    source = _planning_service_source()
    required = (
        "trg_iis_assessment_criteria_revision_immutable",
        "trg_iis_assessment_criteria_review_append_only",
        "trg_iis_assessment_criteria_decision_append_only",
        "trg_iis_assessment_criteria_revision_insert_guard",
        "trg_iis_assessment_criteria_review_insert_guard",
        "trg_iis_assessment_criteria_decision_insert_guard",
        "ttl_iis_guard_assessment_criteria_ledger_insert_v2()",
    )
    for value in required:
        assert value in source, f"Runtime readiness probe must require {value}"


def test_schema_readiness_probe_requires_composite_revision_identity_and_both_fks():
    source = _planning_service_source()
    assert "uq_iis_criteria_revision_case_identity" in source
    assert "UNIQUE (workspace_id, investigation_id, revision_id)" in source
    assert "fk_iis_criteria_review_revision" in source
    assert "fk_iis_criteria_decision_revision" in source
    assert "fk.confdeltype='r'" in source


def test_schema_readiness_probe_requires_workspace_policy_equivalence_and_privilege_bounds():
    source = _planning_service_source()
    assert "target_policy.with_check IS DISTINCT FROM source_policy.with_check" in source
    assert "has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_revisions_v2', 'UPDATE')" in source
    assert "has_any_column_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_reviews_v2', 'UPDATE')" in source
    assert "has_table_privilege('ttl_app_runtime', 'public.ttl_iis_question_criteria_decisions_v2', 'DELETE')" in source


def test_approved_criteria_projection_exposes_scope_identity_for_frontend_binding():
    source = _planning_service_source()
    assert '"scope_version_id": revision.get("scope_version_id")' in source
    assert '"question_record_hash": revision.get("question_record_hash")' in source
    assert '"workplan_hash": revision.get("workplan_hash")' in source
