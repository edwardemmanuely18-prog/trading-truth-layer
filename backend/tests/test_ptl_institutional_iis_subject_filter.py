from __future__ import annotations

from types import SimpleNamespace

from app.services.investigation_center_v2.repositories.case_repository import CaseRepository


class _Result:
    def mappings(self):
        return self

    def all(self):
        return []


class _DB:
    def __init__(self):
        self.statement = None
        self.params = None

    def execute(self, statement, params):
        self.statement = str(statement)
        self.params = params
        return _Result()


def test_accessible_iis_case_query_accepts_exact_subject_reference_filter():
    db = _DB()
    repository = CaseRepository(db)

    result = repository.list_accessible(
        workspace_id=44,
        principal_id="812",
        status=None,
        claim_id=None,
        limit=200,
        subject_reference={"type": "INSTITUTION", "id": "iec-profile-44"},
    )

    assert result == []
    assert "UPPER(COALESCE(c.subject_reference_json->>'type', '')) = :subject_reference_type" in db.statement
    assert "COALESCE(c.subject_reference_json->>'id', '') = :subject_reference_id" in db.statement
    assert "c.subject_reference_json = CAST(:subject_reference_json AS JSONB)" not in db.statement
    assert db.params["subject_reference_type"] == "INSTITUTION"
    assert db.params["subject_reference_id"] == "iec-profile-44"
    assert "a.actions_json ? 'READ'" in db.statement
    assert "a.access_boundary_json->'subject_reference' = c.subject_reference_json" in db.statement
    assert "ttl_iis_case_conflicts_v2" in db.statement
    assert db.params["limit"] == 200


def test_accessible_iis_case_query_remains_unfiltered_when_subject_reference_omitted():
    db = _DB()
    CaseRepository(db).list_accessible(
        workspace_id=44,
        principal_id="812",
        status=None,
        claim_id=None,
        limit=50,
    )

    assert "subject_reference_type" not in db.params
    assert "subject_reference_id" not in db.params
