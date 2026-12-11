from __future__ import annotations

import ast
from pathlib import Path

from app.services.investigation_center_v2.repositories.analysis_repository import AnalysisRepository


def _repository_source() -> str:
    path = Path(__file__).parents[1] / "repositories" / "analysis_repository.py"
    return path.read_text(encoding="utf-8")


def test_workpaper_register_projects_parent_case_materiality_and_classification():
    source = _repository_source()
    tree = ast.parse(source)
    method = next(
        node for node in ast.walk(tree)
        if isinstance(node, ast.FunctionDef) and node.name == "list_workpapers"
    )
    body = ast.get_source_segment(source, method) or ""

    assert "c.materiality AS materiality" in body
    assert "c.case_classification AS classification" in body
    assert "JOIN ttl_investigation_cases_v2 c" in body
    assert "c.workspace_id=w.workspace_id" in body
    assert "c.investigation_id=w.investigation_id" in body
    assert "WHERE w.workspace_id=:w AND w.investigation_id=:i" in body


def test_workpaper_register_returns_inherited_metadata_without_mutating_records():
    expected = {
        "workpaper_id": "iis-analysis:workpaper-001",
        "title": "Analytical workpaper",
        "status": "DRAFT",
        "materiality": "UNKNOWN",
        "classification": "CONFIDENTIAL",
    }

    class FakeMappings:
        def mappings(self):
            return self

        def all(self):
            return [expected.copy()]

    class FakeDB:
        statement = ""
        params = None

        def execute(self, statement, params):
            self.statement = str(statement)
            self.params = params
            return FakeMappings()

    db = FakeDB()
    rows = AnalysisRepository(db).list_workpapers(1, "iis:case-001")

    assert rows == [expected]
    assert rows[0]["materiality"] == "UNKNOWN"
    assert rows[0]["classification"] == "CONFIDENTIAL"
    assert db.params == {"w": 1, "i": "iis:case-001", "lim": 100}
    assert "JOIN ttl_investigation_cases_v2 c" in db.statement
    assert "c.materiality AS materiality" in db.statement
    assert "c.case_classification AS classification" in db.statement
    assert "INSERT " not in db.statement.upper()
    assert "UPDATE " not in db.statement.upper()
