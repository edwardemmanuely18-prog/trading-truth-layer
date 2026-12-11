from datetime import date, datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.core.db import Base
from app.services.market_environment.models.environment_state import MarketEnvironmentState
from app.services.market_environment.repositories.market_environment_repository import MarketEnvironmentRepository


def test_state_history_returns_newest_snapshot_first_for_same_as_of_date():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[MarketEnvironmentState.__table__])
    generated_at = datetime.now(timezone.utc)

    with Session(engine) as db:
        for snapshot_id, snapshot_time, dimension_codes in (
            ("snapshot-older", generated_at - timedelta(minutes=5), ("RATES", "INFLATION")),
            ("snapshot-newer", generated_at, ("RATES", "INFLATION", "GROWTH")),
        ):
            for dimension_code in dimension_codes:
                db.add(MarketEnvironmentState(
                    id=f"{snapshot_id}-{dimension_code}",
                    snapshot_id=snapshot_id,
                    scope_code="GLOBAL",
                    as_of_date=date(2026, 11, 4),
                    dimension_code=dimension_code,
                    state_label="OBSERVED",
                    directional_state="NOT_ASSESSED",
                    confidence_band="NOT_ESTABLISHED",
                    series_observed=1,
                    series_expected=1,
                    freshness_status="OBSERVED",
                    coherence_status="NOT_ASSESSED",
                    methodology_version="ME-STATE-1.0",
                    lineage={},
                    state_payload={},
                    generated_at=snapshot_time,
                ))
        db.commit()

        repository = MarketEnvironmentRepository(db)
        state_rows = repository.list_states("GLOBAL", 100)
        history = repository.list_state_snapshots("GLOBAL", 50)
        selected = repository.list_states("GLOBAL", 100, "snapshot-older")

    assert state_rows[0].snapshot_id == "snapshot-newer"
    assert [row["snapshot_id"] for row in history["items"]] == ["snapshot-newer", "snapshot-older"]
    assert history["items"][0]["dimension_count"] == 3
    assert history["items"][0]["state_record_count"] == 3
    assert history["total"] == 2
    assert len(selected) == 2
    assert all(row.snapshot_id == "snapshot-older" for row in selected)
