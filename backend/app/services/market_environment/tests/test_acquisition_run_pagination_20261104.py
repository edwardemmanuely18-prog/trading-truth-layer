from datetime import date, datetime, timezone
from types import SimpleNamespace

from app.services.market_environment.api import routes


def acquisition_run_row():
    return SimpleNamespace(
        id="4b50f9a1-3c6f-4e02-a3bc-a45b845a9e31",
        source_id="source-1",
        dataset_id="dataset-1",
        status="SUCCEEDED",
        requested_start_date=date(2020, 1, 1),
        requested_end_date=date(2026, 3, 31),
        requested_series_codes=["BIS_US_NFC_CORP_CREDIT_GDP"],
        attempt_count=1,
        max_attempts=5,
        run_metadata={},
        records_received=25,
        records_inserted=25,
        records_revised=0,
        records_unchanged=0,
        started_at=datetime(2026, 11, 3, 23, 32, tzinfo=timezone.utc),
        completed_at=datetime(2026, 11, 3, 23, 33, tzinfo=timezone.utc),
        created_at=datetime(2026, 11, 3, 23, 31, tzinfo=timezone.utc),
        error_code=None,
        error_message=None,
    )


def test_paginated_acquisition_runs_return_metadata_and_respect_visibility_filters(monkeypatch):
    seen = {}
    row = acquisition_run_row()

    class FakeRepository:
        def __init__(self, db):
            pass

        def list_runs_page(self, *args):
            seen["args"] = args
            return [row], 101

    monkeypatch.setattr(routes, "MarketEnvironmentRepository", FakeRepository)
    result = routes.list_acquisition_runs(
        workspace_id=7,
        limit=100,
        offset=50,
        paged=True,
        exclude_source_ids=["hidden-source"],
        exclude_dataset_ids=["hidden-dataset"],
        access=None,
        db=object(),
    )

    assert result["total"] == 101
    assert result["limit"] == 50
    assert result["offset"] == 50
    assert result["has_next"] is True
    assert result["has_previous"] is True
    assert result["items"][0]["id"] == row.id
    assert result["items"][0]["max_attempts"] == 5
    assert result["items"][0]["created_at"] == row.created_at
    assert seen["args"] == (
        7,
        50,
        50,
        ["hidden-source"],
        ["hidden-dataset"],
    )


def test_non_paged_acquisition_runs_preserve_legacy_array_contract(monkeypatch):
    expected = [acquisition_run_row()]

    class FakeRepository:
        def __init__(self, db):
            pass

        def list_runs(self, workspace_id, limit):
            assert workspace_id == 7
            assert limit == 250
            return expected

    monkeypatch.setattr(routes, "MarketEnvironmentRepository", FakeRepository)
    result = routes.list_acquisition_runs(
        workspace_id=7,
        limit=500,
        offset=0,
        paged=False,
        exclude_source_ids=None,
        exclude_dataset_ids=None,
        access=None,
        db=object(),
    )

    assert isinstance(result, list)
    assert len(result) == 1
    assert result[0]["id"] == expected[0].id
    assert result[0]["max_attempts"] == 5
