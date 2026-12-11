from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


_REPOSITORY_PATH = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "services"
    / "investigation_center_v2"
    / "repositories"
    / "analysis_repository.py"
)
_SPEC = spec_from_file_location("iis_analysis_repository_under_test", _REPOSITORY_PATH)
assert _SPEC is not None and _SPEC.loader is not None
_MODULE = module_from_spec(_SPEC)
_SPEC.loader.exec_module(_MODULE)
AnalysisRepository = _MODULE.AnalysisRepository


class _Result:
    def mappings(self):
        return self

    def first(self):
        return {
            "workplan_id": "workplan-2",
            "version_number": 2,
            "scope_version_id": "scope-3",
            "status": "APPROVED",
            "plan_hash": "a" * 64,
            "scope_version_number": 3,
        }


class _FakeDB:
    def __init__(self):
        self.statement = None
        self.parameters = None

    def execute(self, statement, parameters):
        self.statement = statement
        self.parameters = dict(parameters)
        return _Result()


def test_approved_workplan_scope_version_is_a_real_sqlalchemy_bind():
    db = _FakeDB()
    repository = AnalysisRepository(db)

    result = repository.get_approved_workplan(
        {
            "workspace_id": 7,
            "investigation_id": "case-7",
            "current_workplan_version": 2,
        },
        {
            "scope_version_id": "scope-3",
            "scope_version_number": 3,
        },
    )

    assert "CAST(:scope_version_number AS INTEGER) AS scope_version_number" in str(db.statement)
    assert "scope_version_number" in db.statement._bindparams
    assert db.parameters["scope_version_number"] == 3
    assert db.parameters["w"] == 7
    assert db.parameters["i"] == "case-7"
    assert db.parameters["v"] == 2
    assert db.parameters["scope"] == "scope-3"
    assert result["scope_version_number"] == 3
