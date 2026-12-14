from __future__ import annotations

from unittest.mock import MagicMock

import app.services.claim_operations_v2.claim_service as claim_service_module
from app.services.claim_operations_v2.claim_service import (
    SQLAlchemyUCSApplicationPersistence,
)


class _Query:
    def __init__(self, rows):
        self.rows = rows
        self.join_calls = []
        self.filter_calls = []
        self.order_by_calls = []
        self.limit_calls = []

    def join(self, *args, **kwargs):
        self.join_calls.append((args, kwargs))
        return self

    def filter(self, *args, **kwargs):
        self.filter_calls.append((args, kwargs))
        return self

    def order_by(self, *args, **kwargs):
        self.order_by_calls.append((args, kwargs))
        return self

    def limit(self, *args, **kwargs):
        self.limit_calls.append((args, kwargs))
        return self

    def all(self):
        return self.rows


def test_benchmark_compares_rows_without_explain_and_keeps_lateral_as_response(monkeypatch, capsys):
    lateral_rows = [(101, 1, {"analytics": {"score": 0.8}})]
    direct_rows = [(101, 1, {"analytics": {"score": 0.8}})]
    lateral_query = _Query(lateral_rows)
    direct_query = _Query(direct_rows)

    monkeypatch.setattr(
        claim_service_module,
        "_workspace_ti_projection_bounded_query_parts",
        lambda: (("baseline_column",), ("analytics_lateral", "performance_lateral")),
    )
    monkeypatch.setattr(
        claim_service_module,
        "_workspace_ti_projection_jsonb_columns",
        lambda: ("direct_column",),
    )

    session = MagicMock()
    session.query.side_effect = [lateral_query, direct_query]
    persistence = SQLAlchemyUCSApplicationPersistence(session)

    result = persistence._run_workspace_ti_projection_ab_benchmark(
        workspace_id=987,
        claim_versions=None,
    )

    assert result == lateral_rows
    assert session.query.call_count == 2
    assert len(lateral_query.join_calls) == 3  # claim join + two LATERAL joins
    assert len(direct_query.join_calls) == 1  # claim join only
    assert lateral_query.limit_calls == [((251,), {})]
    assert direct_query.limit_calls == [((251,), {})]
    session.connection.assert_not_called()

    output = capsys.readouterr().out
    assert "'outcome': 'COMPLETE'" in output
    assert "'output_equivalent': True" in output
    assert "'workspace_id': 987" in output
    assert "'planner_explain': 'OMITTED_SQLALCHEMY_BIND_PROCESSING_SAFE_COMPARISON'" in output
    assert "EXPLAIN (FORMAT JSON)" not in output


def test_benchmark_reports_output_mismatch_and_retains_baseline_rows(monkeypatch, capsys):
    lateral_rows = [(101, 1, {"score": 0.8})]
    direct_rows = [(101, 1, {"score": 0.7})]
    lateral_query = _Query(lateral_rows)
    direct_query = _Query(direct_rows)
    monkeypatch.setattr(
        claim_service_module,
        "_workspace_ti_projection_bounded_query_parts",
        lambda: (("baseline_column",), ()),
    )
    monkeypatch.setattr(
        claim_service_module,
        "_workspace_ti_projection_jsonb_columns",
        lambda: ("direct_column",),
    )
    session = MagicMock()
    session.query.side_effect = [lateral_query, direct_query]
    persistence = SQLAlchemyUCSApplicationPersistence(session)

    result = persistence._run_workspace_ti_projection_ab_benchmark(
        workspace_id=12,
        claim_versions=None,
    )

    assert result == lateral_rows
    output = capsys.readouterr().out
    assert "'outcome': 'OUTPUT_MISMATCH'" in output
    assert "'output_equivalent': False" in output


def test_benchmark_logs_failure_phase_and_database_error_code(monkeypatch, capsys):
    class DriverError(Exception):
        sqlstate = "42883"

    class WrappedError(Exception):
        def __init__(self):
            super().__init__("database query failed")
            self.orig = DriverError("operator does not exist")

    monkeypatch.setattr(
        claim_service_module,
        "_workspace_ti_projection_bounded_query_parts",
        lambda: (("baseline_column",), ()),
    )
    monkeypatch.setattr(
        claim_service_module,
        "_workspace_ti_projection_jsonb_columns",
        lambda: ("direct_column",),
    )
    failing_query = _Query([])
    failing_query.all = MagicMock(side_effect=WrappedError())
    session = MagicMock()
    session.query.return_value = failing_query
    persistence = SQLAlchemyUCSApplicationPersistence(session)

    result = persistence._run_workspace_ti_projection_ab_benchmark(
        workspace_id=5,
        claim_versions=None,
    )

    assert result is None
    session.rollback.assert_called_once()
    output = capsys.readouterr().out
    assert "'outcome': 'ERROR'" in output
    assert "'error_phase': 'LATERAL_ROW_EXECUTION'" in output
    assert "'database_error_code': '42883'" in output
    assert "operator does not exist" in output


def test_benchmark_skips_large_workspace_batches_safely(monkeypatch, capsys):
    lateral_query = _Query([(index,) for index in range(251)])
    direct_query = _Query([(index,) for index in range(251)])
    monkeypatch.setattr(
        claim_service_module,
        "_workspace_ti_projection_bounded_query_parts",
        lambda: (("baseline_column",), ()),
    )
    monkeypatch.setattr(
        claim_service_module,
        "_workspace_ti_projection_jsonb_columns",
        lambda: ("direct_column",),
    )
    session = MagicMock()
    session.query.side_effect = [lateral_query, direct_query]
    persistence = SQLAlchemyUCSApplicationPersistence(session)

    result = persistence._run_workspace_ti_projection_ab_benchmark(
        workspace_id=44,
        claim_versions=None,
    )

    assert result is None
    output = capsys.readouterr().out
    assert "'outcome': 'SKIPPED_ROW_LIMIT'" in output
    assert "'maximum_rows': 250" in output
