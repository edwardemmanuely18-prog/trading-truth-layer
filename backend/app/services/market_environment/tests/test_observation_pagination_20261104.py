from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.services.market_environment.api import routes


def observation_row():
    return SimpleNamespace(
        id=501,
        series_id="series-1",
        observation_period_start=date(2026, 10, 1),
        observation_period_end=None,
        observed_at=None,
        released_at=datetime(2026, 10, 2, 12, 0, tzinfo=timezone.utc),
        vintage_date=date(2026, 10, 2),
        temporal_availability_basis="SOURCE_RELEASE_TIMESTAMP",
        revision_number=2,
        raw_value="4.950000000000",
        normalized_value="4.950000000000",
        unit="Percent",
        source_value_text="4.95",
        is_current=True,
        ingested_at=datetime(2026, 10, 2, 12, 5, tzinfo=timezone.utc),
    )


def test_paged_observations_return_count_window_and_source_timestamps(monkeypatch):
    seen = {}

    class FakeRepository:
        def __init__(self, db):
            pass

        def list_observations_page(self, *args):
            seen["args"] = args
            return [observation_row()], 31

    monkeypatch.setattr(routes, "MarketEnvironmentRepository", FakeRepository)
    result = routes.observations(
        workspace_id=1,
        series_id="series-1",
        dimension_code="FX_CONDITIONS",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 10, 31),
        limit=10,
        offset=10,
        paged=True,
        exclude_series_ids=["hidden-cboe-series"],
        access=None,
        db=object(),
    )

    assert result["total"] == 31
    assert result["limit"] == 10
    assert result["offset"] == 10
    assert result["has_next"] is True
    assert result["has_previous"] is True
    assert len(result["items"]) == 1
    assert result["items"][0]["released_at"] == observation_row().released_at
    assert result["items"][0]["observed_at"] is None
    assert seen["args"][-1] == ["hidden-cboe-series"]


def test_non_paged_observations_preserve_legacy_array_response(monkeypatch):
    expected = [observation_row()]

    class FakeRepository:
        def __init__(self, db):
            pass

        def list_observations(self, *args):
            return expected

    monkeypatch.setattr(routes, "MarketEnvironmentRepository", FakeRepository)
    result = routes.observations(
        workspace_id=1,
        series_id=None,
        dimension_code=None,
        start_date=None,
        end_date=None,
        limit=500,
        offset=0,
        paged=False,
        exclude_series_ids=None,
        access=None,
        db=object(),
    )

    assert isinstance(result, list)
    assert result[0]["id"] == 501


def test_reversed_observation_period_is_rejected():
    with pytest.raises(HTTPException) as error:
        routes.observations(
            workspace_id=1,
            series_id=None,
            dimension_code=None,
            start_date=date(2026, 10, 31),
            end_date=date(2026, 10, 1),
            limit=10,
            offset=0,
            paged=True,
            exclude_series_ids=None,
            access=None,
            db=object(),
        )
    assert error.value.status_code == 422


def test_repository_page_counts_and_uses_stable_offset_order():
    repository_class = routes.MarketEnvironmentRepository
    row = observation_row()

    class ScalarRows:
        def all(self):
            return [row]

    class RowsResult:
        def scalars(self):
            return ScalarRows()

    class CountResult:
        def scalar_one(self):
            return 21

    class FakeDatabase:
        def __init__(self):
            self.statements = []

        def execute(self, statement):
            self.statements.append(str(statement))
            return CountResult() if len(self.statements) == 1 else RowsResult()

    db = FakeDatabase()
    rows, total = repository_class(db).list_observations_page(
        series_id="series-1",
        dimension_code="FX_CONDITIONS",
        start_date=date(2026, 1, 1),
        end_date=date(2026, 10, 31),
        limit=10,
        offset=10,
        exclude_series_ids=["hidden-cboe-series"],
    )

    assert total == 21
    assert rows == [row]
    assert len(db.statements) == 2
    assert "NOT IN" in db.statements[0]
    assert "ORDER BY" in db.statements[1]
    assert "LIMIT" in db.statements[1]
    assert "OFFSET" in db.statements[1]
