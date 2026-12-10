from __future__ import annotations

from app.services.investigation_center_v2.repositories.finding_repository import FindingRepository


class _Mappings:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _Result:
    def __init__(self, rows):
        self._rows = rows

    def mappings(self):
        return _Mappings(self._rows)


class _DB:
    def __init__(self, rows):
        self.rows = rows
        self.statements = []
        self.parameters = []

    def execute(self, statement, parameters):
        self.statements.append(str(statement))
        self.parameters.append(parameters)
        return _Result(self.rows)


def test_list_findings_projects_lifecycle_materiality_and_case_classification():
    row = {
        "finding_id": "finding-1",
        "finding_version": 2,
        "workflow_status": "APPROVED",
        "status": "APPROVED",
        "materiality": "UNKNOWN",
        "classification": "CONFIDENTIAL",
    }
    db = _DB([row])
    result = FindingRepository(db).list_findings(41, "case-1", 25)

    assert result == [row]
    sql = db.statements[0]
    assert "ttl_iis_finding_materiality_assessments_v2" in sql
    assert "ttl_investigation_cases_v2" in sql
    assert "ttl_iis_finding_reviews_v2" in sql
    assert "ttl_iis_finding_decisions_v2" in sql
    assert "AS status" in sql
    assert "AS materiality" in sql
    assert "AS classification" in sql
    assert db.parameters[0] == {"w": 41, "i": "case-1", "lim": 25}


def test_list_conclusions_projects_lifecycle_materiality_and_case_classification():
    row = {
        "conclusion_id": "conclusion-1",
        "conclusion_version": 1,
        "workflow_status": "UNDER_REVIEW",
        "status": "SUBMITTED",
        "materiality": "NOT_ASSESSED",
        "classification": "CONFIDENTIAL",
    }
    db = _DB([row])
    result = FindingRepository(db).list_conclusions(41, "case-1", 50)

    assert result == [row]
    sql = db.statements[0]
    assert "ttl_iis_conclusion_materiality_assessments_v2" in sql
    assert "ttl_investigation_cases_v2" in sql
    assert "ttl_iis_conclusion_reviews_v2" in sql
    assert "ttl_iis_conclusion_decisions_v2" in sql
    assert "AS status" in sql
    assert "AS materiality" in sql
    assert "AS classification" in sql
    assert db.parameters[0] == {"w": 41, "i": "case-1", "lim": 50}
