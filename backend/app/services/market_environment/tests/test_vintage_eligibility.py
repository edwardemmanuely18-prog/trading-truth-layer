from datetime import date, datetime, timezone
from types import SimpleNamespace
from app.services.market_environment.normalization.vintages import latest_available_observations

def row(i, period, vintage=None, released=None, basis="UNKNOWN", current=True, revision=1):
    return SimpleNamespace(id=i,series_id="S1",observation_period_start=date.fromisoformat(period),
        vintage_date=date.fromisoformat(vintage) if vintage else None,
        released_at=datetime.fromisoformat(released).replace(tzinfo=timezone.utc) if released else None,
        temporal_availability_basis=basis,is_current=current,revision_number=revision)

def test_unknown_release_timing_is_not_admitted_to_claim_context():
    eligible, counts=latest_available_observations([row(1,"2026-10-02",basis="UNKNOWN")],date(2026,10,31))
    assert eligible == []
    assert counts["unknown"] == 1

def test_future_vintage_is_excluded():
    eligible, counts=latest_available_observations([row(1,"2026-10-02",vintage="2026-11-02",basis="SOURCE_VINTAGE")],date(2026,10,31))
    assert eligible == []
    assert counts["future"] == 1

def test_latest_vintage_available_at_cutoff_is_selected():
    rows=[row(1,"2026-10-02",vintage="2026-10-05",basis="SOURCE_VINTAGE"),
          row(2,"2026-10-02",vintage="2026-11-02",basis="SOURCE_VINTAGE")]
    eligible, _=latest_available_observations(rows,date(2026,10,31))
    assert [x.id for x in eligible] == [1]


def test_naive_sqlite_release_timestamp_is_normalized_to_utc():
    row = SimpleNamespace(id=3, series_id="S1", observation_period_start=date(2026, 10, 2),
        vintage_date=None, released_at=datetime(2026, 10, 5, 12, 0, 0),
        temporal_availability_basis="SOURCE_RELEASE_TIMESTAMP", revision_number=1)
    eligible, counts = latest_available_observations([row], date(2026, 10, 31))
    assert [item.id for item in eligible] == [3]
    assert counts["eligible"] == 1
