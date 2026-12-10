from datetime import datetime, timezone
import importlib.util
from pathlib import Path

from sqlalchemy.dialects import postgresql

_REPOSITORY = (Path(__file__).resolve().parents[1] / "app/services/investigation_center_v2/repositories/temporal_repository.py")
_SPEC = importlib.util.spec_from_file_location("iis_temporal_repository_under_test", _REPOSITORY)
_MODULE = importlib.util.module_from_spec(_SPEC)
assert _SPEC is not None and _SPEC.loader is not None
_SPEC.loader.exec_module(_MODULE)
TemporalRepository = _MODULE.TemporalRepository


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
    def __init__(self, rows=None):
        self.rows = rows or []
        self.statement = None
        self.parameters = None

    def execute(self, statement, parameters):
        self.statement = statement
        self.parameters = dict(parameters)
        return _Result(self.rows)


def test_default_timeline_projection_omits_null_timestamp_binds():
    db = _DB(rows=[{"source_record_id": "evidence-link-1", "event_type": "EVIDENCE_LINKED_TO_CASE"}])
    result = TemporalRepository(db).evidence_availability_projection(
        workspace_id=1,
        investigation_id="iis:case-001",
        start_at=None,
        end_at=None,
        limit=500,
    )

    sql = str(db.statement)
    compiled = db.statement.compile(dialect=postgresql.dialect())

    assert result == [{"source_record_id": "evidence-link-1", "event_type": "EVIDENCE_LINKED_TO_CASE"}]
    assert "event_at IS NOT NULL" in sql
    assert ":start_at" not in sql
    assert ":end_at" not in sql
    assert "start_at" not in db.parameters
    assert "end_at" not in db.parameters
    assert db.parameters == {"workspace_id": 1, "investigation_id": "iis:case-001", "limit": 500}
    assert "start_at" not in compiled.params
    assert "end_at" not in compiled.params


def test_timeline_projection_adds_start_and_end_filters_only_when_supplied():
    db = _DB()
    start_at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    end_at = datetime(2026, 11, 24, tzinfo=timezone.utc)

    TemporalRepository(db).evidence_availability_projection(
        workspace_id=2,
        investigation_id="iis:case-002",
        start_at=start_at,
        end_at=end_at,
        limit=120,
    )

    sql = str(db.statement)
    assert "event_at >= :start_at" in sql
    assert "event_at <= :end_at" in sql
    assert db.parameters["start_at"] == start_at
    assert db.parameters["end_at"] == end_at
    assert db.parameters["limit"] == 120


def test_timeline_projection_supports_one_sided_time_bounds():
    start_at = datetime(2026, 11, 1, tzinfo=timezone.utc)
    db_start = _DB()
    TemporalRepository(db_start).evidence_availability_projection(
        workspace_id=1, investigation_id="iis:case-003", start_at=start_at, end_at=None
    )
    sql_start = str(db_start.statement)
    assert "event_at >= :start_at" in sql_start
    assert "event_at <= :end_at" not in sql_start
    assert db_start.parameters["start_at"] == start_at
    assert "end_at" not in db_start.parameters

    db_end = _DB()
    end_at = datetime(2026, 11, 24, tzinfo=timezone.utc)
    TemporalRepository(db_end).evidence_availability_projection(
        workspace_id=1, investigation_id="iis:case-003", start_at=None, end_at=end_at
    )
    sql_end = str(db_end.statement)
    assert "event_at >= :start_at" not in sql_end
    assert "event_at <= :end_at" in sql_end
    assert "start_at" not in db_end.parameters
    assert db_end.parameters["end_at"] == end_at
