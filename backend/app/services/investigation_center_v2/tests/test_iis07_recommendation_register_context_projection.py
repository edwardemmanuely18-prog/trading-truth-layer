from __future__ import annotations

from app.services.investigation_center_v2.repositories.recommendation_actions_repository import (
    RecommendationActionRepository,
)


class _FakeMappings:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return _FakeMappings(self._rows)


class _FakeDatabase:
    def __init__(self, rows):
        self.rows = rows
        self.statement = None
        self.parameters = None

    def execute(self, statement, parameters):
        self.statement = str(statement)
        self.parameters = parameters
        return _FakeResult(self.rows)


def test_recommendation_register_projects_exact_finding_materiality_and_case_classification():
    db = _FakeDatabase([{
        "recommendation_id": "recommendation-001",
        "current_version": 1,
        "finding_id": "finding-001",
        "finding_version": 2,
        "materiality": "UNKNOWN",
        "classification": "CONFIDENTIAL",
    }])

    rows = RecommendationActionRepository(db).list_recommendations(
        workspace_id=1,
        investigation_id="iis-case-001",
    )

    assert rows[0]["materiality"] == "UNKNOWN"
    assert rows[0]["classification"] == "CONFIDENTIAL"

    sql = " ".join(db.statement.split())
    assert "ma.assessment AS materiality" in sql
    assert "c.case_classification AS classification" in sql
    assert "LEFT JOIN ttl_investigation_cases_v2 c" in sql
    assert "LEFT JOIN LATERAL" in sql
    assert "FROM ttl_iis_finding_materiality_assessments_v2 m" in sql
    assert "m.finding_id=v.finding_id" in sql
    assert "m.finding_version=v.finding_version" in sql
    assert "ORDER BY m.assessed_at DESC, m.assessment_version DESC, m.assessment_id DESC" in sql
    assert db.parameters == {
        "w": 1,
        "i": "iis-case-001",
        "limit": 100,
    }


def test_recommendation_register_keeps_case_classification_when_no_finding_assessment_exists():
    db = _FakeDatabase([{
        "recommendation_id": "recommendation-002",
        "current_version": 1,
        "finding_id": None,
        "finding_version": None,
        "materiality": None,
        "classification": "CONFIDENTIAL",
    }])

    rows = RecommendationActionRepository(db).list_recommendations(
        workspace_id=1,
        investigation_id="iis-case-001",
        limit=1000,
    )

    assert rows[0]["materiality"] is None
    assert rows[0]["classification"] == "CONFIDENTIAL"
    assert db.parameters["limit"] == 250
