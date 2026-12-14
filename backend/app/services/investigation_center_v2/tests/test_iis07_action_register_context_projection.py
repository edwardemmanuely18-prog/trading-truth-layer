from pathlib import Path


REPOSITORY = (
    Path(__file__).parents[1]
    / "repositories"
    / "recommendation_actions_repository.py"
)
SOURCE = REPOSITORY.read_text(encoding="utf-8")
START = SOURCE.index("    def list_actions(")
END = SOURCE.find("\n    def ", START + 1)
if END < 0:
    END = SOURCE.find("\n\n__all__", START)
ACTION_READER = SOURCE[START:END]


def test_action_register_projects_materiality_and_classification():
    assert "ma.assessment AS materiality" in ACTION_READER
    assert "c.case_classification AS classification" in ACTION_READER


def test_action_context_joins_parent_case_with_workspace_and_investigation_scope():
    assert "LEFT JOIN ttl_investigation_cases_v2 c" in ACTION_READER
    assert "c.workspace_id=a.workspace_id" in ACTION_READER
    assert "c.investigation_id=a.investigation_id" in ACTION_READER


def test_materiality_uses_exact_linked_recommendation_finding_version():
    assert "LEFT JOIN LATERAL" in ACTION_READER
    assert "ttl_iis_finding_materiality_assessments_v2 m" in ACTION_READER
    assert "m.workspace_id=r.workspace_id" in ACTION_READER
    assert "m.investigation_id=r.investigation_id" in ACTION_READER
    assert "m.finding_id=r.finding_id" in ACTION_READER
    assert "m.finding_version=r.finding_version" in ACTION_READER
    assert "ORDER BY m.assessed_at DESC, m.assessment_version DESC, m.assessment_id DESC" in ACTION_READER
    assert "LIMIT 1" in ACTION_READER


def test_action_uses_the_exact_recommendation_version_linkage():
    assert "r.recommendation_id=a.recommendation_id" in ACTION_READER
    assert "r.version_number=a.recommendation_version" in ACTION_READER


def test_action_register_remains_workspace_and_case_scoped_read_query():
    assert "WHERE a.workspace_id=:w AND a.investigation_id=:i" in ACTION_READER
    assert "INSERT INTO" not in ACTION_READER.upper()
    assert "UPDATE " not in ACTION_READER.upper()
    assert "DELETE FROM" not in ACTION_READER.upper()
