from pathlib import Path

SQL = Path(__file__).parents[1] / "sql" / "004_iis_case_access_assignments_planning.sql"


def test_iis03_sql_adds_planning_registers_and_case_assignment_constraints():
    sql = SQL.read_text(encoding="utf-8").lower()
    for token in [
        "begin;", "commit;", "ttl_iis_questions_v2", "ttl_iis_hypotheses_v2",
        "ttl_iis_workplans_v2", "ttl_iis_workplan_reviews_v2", "ttl_iis_workplan_decisions_v2",
        "current_workplan_version", "uq_iis_case_one_active_lead",
        "recusal_accepted", "fk_iis_workplan_scope", "fk_iis_hypothesis_question",
        "trg_iis_question_payload_immutable", "trg_iis_hypothesis_payload_immutable",
        "trg_iis_workplan_payload_immutable", "trg_iis_workplan_review_append_only",
        "trg_iis_workplan_decision_append_only",
    ]:
        assert token in sql
    assert "drop table" not in sql
    assert "delete from" not in sql


def test_iis03_sql_preserves_all_hypothesis_semantic_states():
    sql = SQL.read_text(encoding="utf-8").upper()
    for state in ["PROPOSED", "UNDER_EXAMINATION", "SUPPORTED", "PARTIALLY_SUPPORTED",
                  "CONTRADICTED", "INCONCLUSIVE", "NOT_TESTABLE_WITH_AVAILABLE_EVIDENCE"]:
        assert state in sql
