from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import ast

import pytest

from app.services.market_environment.acquisition.scheduler import MarketEnvironmentScheduler


class FakeResult:
    def __init__(self, rows=None, first=None):
        self.rows = list(rows or [])
        self.first_value = first

    def scalars(self):
        return self

    def all(self):
        return self.rows

    def first(self):
        return self.first_value


class FakeDB:
    def __init__(self, dataset, series, source):
        self.dataset = dataset
        self.series = series
        self.source = source
        self.execute_count = 0
        self.added = []
        self.commit_count = 0

    def execute(self, _statement):
        self.execute_count += 1
        if self.execute_count == 1:
            return FakeResult(rows=[self.dataset])
        if self.execute_count == 2:
            return FakeResult(rows=self.series)
        if self.execute_count == 3:
            return FakeResult(first=None)
        raise AssertionError("Unexpected SQL execution in scheduler test")

    def get(self, model, _identity):
        return self.source

    def add(self, row):
        self.added.append(row)

    def commit(self):
        self.commit_count += 1


def _scheduler_db():
    dataset = SimpleNamespace(
        id="dataset-001",
        source_id="source-001",
        dataset_code="TEST_DATASET",
        enabled=True,
        schedule_interval_minutes=60,
        next_scheduled_at=datetime.now(timezone.utc) - timedelta(minutes=5),
    )
    source = SimpleNamespace(id="source-001", enabled=True, source_code="TEST_SOURCE")
    series = [SimpleNamespace(series_code="SERIES_A"), SimpleNamespace(series_code="SERIES_B")]
    return FakeDB(dataset, series, source)


def test_due_scheduled_run_persists_verified_workspace_and_requesting_actor():
    db = _scheduler_db()

    rows = MarketEnvironmentScheduler(db).plan_due_runs(
        workspace_id=47,
        requested_by_user_id=912,
    )

    assert len(rows) == 1
    run = rows[0]
    assert run.requested_workspace_id == 47
    assert run.requested_by_user_id == 912
    assert run.status == "PENDING"
    assert run.run_metadata["trigger"] == "SCHEDULED"
    assert run.requested_series_codes == ["SERIES_A", "SERIES_B"]
    assert db.added == [run]
    assert db.commit_count == 1


@pytest.mark.parametrize(
    ("workspace_id", "requested_by_user_id"),
    [
        (0, 912),
        (47, 0),
        (True, 912),
        (47, False),
        ("not-an-id", 912),
        (47, "not-an-id"),
    ],
)
def test_scheduler_rejects_missing_or_invalid_scope_before_database_access(workspace_id, requested_by_user_id):
    db = _scheduler_db()

    with pytest.raises(ValueError):
        MarketEnvironmentScheduler(db).plan_due_runs(
            workspace_id=workspace_id,
            requested_by_user_id=requested_by_user_id,
        )

    assert db.execute_count == 0
    assert db.added == []
    assert db.commit_count == 0


def test_authorized_scheduler_route_passes_selected_workspace_and_platform_owner_actor():
    routes_path = Path(__file__).resolve().parents[1] / "api" / "routes.py"
    module = ast.parse(routes_path.read_text(encoding="utf-8"))
    route = next(
        node for node in module.body
        if isinstance(node, ast.FunctionDef) and node.name == "plan_due_runs"
    )
    source = ast.unparse(route)

    assert "set_rls_context(db, workspace_id=workspace_id, user_id=int(user.id))" in source
    assert "plan_due_runs(workspace_id=workspace_id, requested_by_user_id=int(user.id))" in source
