from datetime import datetime, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.core.db import Base
from app.models.evidence_registry import EvidenceRegistryModel
from app.services.evidence_registry_v2.persistence.database import (
    DatabaseEvidenceRegistryPersistence,
)
from app.services.evidence_registry_v2.persistence.memory import (
    MemoryEvidenceRegistryPersistence,
)
from app.services.evidence_registry_v2_service import _registered_at_scope_bounds
from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceRegistryRecord,
    ProviderIdentity,
)

UTC = timezone.utc


def _record(record_id: str, registered_at: datetime, *, workspace_id: int = 1, evidence_type: str = "TRADE"):
    return EvidenceRegistryRecord(
        canonical_evidence_id=record_id,
        provider=ProviderIdentity(
            provider_name="Test Provider",
            provider_platform="test",
        ),
        workspace_id=workspace_id,
        provider_id=None,
        evidence_hash=f"hash-{record_id}",
        evidence_type=evidence_type,
        registered_at=registered_at,
    )


def test_date_only_claim_period_produces_inclusive_utc_calendar_bounds():
    start, end = _registered_at_scope_bounds({
        "period_start": "2026-10-01",
        "period_end": "2026-10-31",
    })

    assert start == datetime(2026, 10, 1, 0, 0, 0, tzinfo=UTC)
    assert end == datetime(2026, 10, 31, 23, 59, 59, 999999, tzinfo=UTC)


def test_timestamp_offsets_are_normalized_to_utc():
    start, end = _registered_at_scope_bounds({
        "period_start": "2026-10-01T03:00:00+03:00",
        "period_end": "2026-10-31T23:59:59Z",
    })

    assert start == datetime(2026, 10, 1, 0, 0, 0, tzinfo=UTC)
    assert end == datetime(2026, 10, 31, 23, 59, 59, tzinfo=UTC)


def test_invalid_or_reversed_claim_period_fails_closed():
    with pytest.raises(ValueError, match="period_start"):
        _registered_at_scope_bounds({"period_start": "not-a-date"})

    with pytest.raises(ValueError, match="must not be later"):
        _registered_at_scope_bounds({
            "period_start": "2026-11-01",
            "period_end": "2026-10-31",
        })



def test_claim_record_loader_forwards_period_bounds_to_persistence(monkeypatch):
    import app.services.evidence_registry_v2_service as registry_service

    start, end = _registered_at_scope_bounds({
        "period_start": "2026-10-01",
        "period_end": "2026-10-31",
    })
    captured = {}

    def fake_workspace_records(
        workspace_id,
        *,
        evidence_types,
        include_payload=False,
        preserve_order=True,
        registered_at_start=None,
        registered_at_end=None,
    ):
        captured.update({
            "workspace_id": workspace_id,
            "evidence_types": evidence_types,
            "registered_at_start": registered_at_start,
            "registered_at_end": registered_at_end,
        })
        return []

    monkeypatch.setattr(
        registry_service.database_evidence_registry_persistence,
        "workspace_records",
        fake_workspace_records,
    )

    registry_service._claim_workspace_records(
        7,
        required_evidence_types=("TRADE",),
        registered_at_start=start,
        registered_at_end=end,
    )

    assert captured["workspace_id"] == 7
    assert captured["registered_at_start"] == start
    assert captured["registered_at_end"] == end
    assert "TRADE" in captured["evidence_types"]

def test_memory_persistence_filters_registration_period_inclusively():
    persistence = MemoryEvidenceRegistryPersistence()
    start, end = _registered_at_scope_bounds({
        "period_start": "2026-10-01",
        "period_end": "2026-10-31",
    })

    records = [
        _record("before", datetime(2026, 9, 30, 23, 59, 59, tzinfo=UTC)),
        _record("at-start", start),
        _record("inside", datetime(2026, 10, 15, 12, tzinfo=UTC)),
        _record("at-end", end),
        _record("after", datetime(2026, 11, 1, 0, 0, tzinfo=UTC)),
        _record("other-workspace", datetime(2026, 10, 15, 12, tzinfo=UTC), workspace_id=2),
        _record("other-type", datetime(2026, 10, 15, 12, tzinfo=UTC), evidence_type="QUOTE"),
    ]
    for record in records:
        persistence.save(record)

    result = persistence.workspace_records(
        1,
        evidence_types=["TRADE"],
        registered_at_start=start,
        registered_at_end=end,
    )

    assert {record.canonical_evidence_id for record in result} == {
        "at-start", "inside", "at-end"
    }


def test_memory_persistence_without_period_preserves_legacy_workspace_behavior():
    persistence = MemoryEvidenceRegistryPersistence()
    persistence.save(_record("old", datetime(2020, 1, 1, tzinfo=UTC)))
    persistence.save(_record("new", datetime(2026, 10, 1, tzinfo=UTC)))

    result = persistence.workspace_records(1, evidence_types=["TRADE"])

    assert {record.canonical_evidence_id for record in result} == {"old", "new"}


def test_database_persistence_applies_period_filter_before_returning_records(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'registry_scope_test.sqlite'}")
    EvidenceRegistryModel.__table__.create(bind=engine)
    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    session = session_factory()
    try:
        start, end = _registered_at_scope_bounds({
            "period_start": "2026-10-01",
            "period_end": "2026-10-31",
        })
        rows = [
            ("before", datetime(2026, 9, 30, 23, 59, 59, tzinfo=UTC)),
            ("at-start", start),
            ("inside", datetime(2026, 10, 15, 12, tzinfo=UTC)),
            ("at-end", end),
            ("after", datetime(2026, 11, 1, 0, 0, tzinfo=UTC)),
        ]
        for record_id, registered_at in rows:
            session.add(EvidenceRegistryModel(
                canonical_evidence_id=record_id,
                workspace_id=1,
                evidence_type="TRADE",
                evidence_hash=f"hash-{record_id}",
                lifecycle="REGISTERED",
                registered_at=registered_at,
                provider_name="Test Provider",
                provider_platform="test",
                metadata_payload={},
            ))
        session.commit()
    finally:
        session.close()

    persistence = DatabaseEvidenceRegistryPersistence(session_factory=session_factory)
    result = persistence.workspace_records(
        1,
        evidence_types=["TRADE"],
        include_payload=False,
        preserve_order=False,
        registered_at_start=start,
        registered_at_end=end,
    )

    assert {record.canonical_evidence_id for record in result} == {
        "at-start", "inside", "at-end"
    }
    engine.dispose()
