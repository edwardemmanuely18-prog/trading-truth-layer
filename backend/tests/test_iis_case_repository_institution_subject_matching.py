from __future__ import annotations

import importlib.util
from pathlib import Path


class _Result:
    def mappings(self):
        return self

    def all(self):
        return []


class _CapturingDatabase:
    def __init__(self):
        self.statement = None
        self.parameters = None

    def execute(self, statement, parameters):
        self.statement = str(statement)
        self.parameters = dict(parameters)
        return _Result()


def _case_repository_class():
    backend_root = Path(__file__).resolve().parents[1]
    source = (
        backend_root
        / "app"
        / "services"
        / "investigation_center_v2"
        / "repositories"
        / "case_repository.py"
    )
    spec = importlib.util.spec_from_file_location("ptl_case_repository_under_test", source)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.CaseRepository


def _query(subject_reference):
    database = _CapturingDatabase()
    repository = _case_repository_class()(database)
    repository.list_accessible(
        workspace_id=1,
        principal_id="7",
        status=None,
        claim_id=None,
        limit=200,
        subject_reference=subject_reference,
    )
    assert database.statement is not None
    assert database.parameters is not None
    return database.statement.lower(), database.parameters


def test_enriched_institution_reference_matches_by_exact_type_and_id_fields():
    # The persisted case reference may contain resolution/provenance fields.
    # The PTL request supplies only the canonical identity pair.
    sql, params = _query(
        {
            "type": "INSTITUTION",
            "id": "institution:86ee727113854d869c852776425d2283",
        }
    )

    assert "upper(coalesce(c.subject_reference_json->>'type', '')) = :subject_reference_type" in sql
    assert "coalesce(c.subject_reference_json->>'id', '') = :subject_reference_id" in sql
    assert params["subject_reference_type"] == "INSTITUTION"
    assert params["subject_reference_id"] == "institution:86ee727113854d869c852776425d2283"
    assert "subject_reference_json = cast(:subject_reference_json as jsonb)" not in sql
    assert "subject_reference_json" not in params


def test_identity_predicate_does_not_remove_existing_iis_access_boundaries():
    sql, params = _query(
        {
            "type": "INSTITUTION",
            "id": "institution:86ee727113854d869c852776425d2283",
        }
    )

    # Candidate matching remains workspace-scoped and assignment-boundary exact.
    assert "c.workspace_id=:workspace_id" in sql
    assert "a.access_boundary_json->'subject_reference' = c.subject_reference_json" in sql
    assert "a.principal_id=:principal_id" in sql
    assert "a.revoked_at is null" in sql
    assert "a.effective_at <= now()" in sql
    assert "a.expires_at is null" in sql
    assert "a.actions_json ? 'read'" in sql
    assert "a.clearance_level" in sql
    assert "ttl_iis_case_conflicts_v2" in sql
    assert params["workspace_id"] == 1
    assert params["principal_id"] == "7"


def test_subject_type_is_normalized_but_subject_id_remains_exact_and_parameterized():
    subject_id = "institution:86ee727113854d869c852776425d2283'); select pg_sleep(9); --"
    sql, params = _query({"type": "institution", "id": subject_id})

    assert params["subject_reference_type"] == "INSTITUTION"
    assert params["subject_reference_id"] == subject_id
    assert subject_id.lower() not in sql
    assert ":subject_reference_id" in sql


def test_incomplete_subject_reference_fails_closed():
    sql, params = _query({"type": "INSTITUTION"})

    assert "and false" in sql
    assert "subject_reference_type" not in params
    assert "subject_reference_id" not in params


def test_unscoped_accessible_case_listing_keeps_existing_behavior():
    sql, params = _query(None)

    assert "c.subject_reference_json->>'type'" not in sql
    assert "c.subject_reference_json->>'id'" not in sql
    assert "subject_reference_type" not in params
    assert "subject_reference_id" not in params


def test_institutional_profile_route_keeps_case_level_read_revalidation():
    backend_root = Path(__file__).resolve().parents[1]
    route_source = (
        backend_root
        / "app"
        / "api"
        / "routes"
        / "institutional_profile_intelligence_v2.py"
    ).read_text(encoding="utf-8")

    assert 'subject_reference.get("type")' in route_source
    assert 'subject_reference.get("id")' in route_source
    assert "require_case_access(" in route_source
    assert 'action="READ"' in route_source
    assert "purpose=access_purpose" in route_source
