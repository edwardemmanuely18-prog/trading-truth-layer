from __future__ import annotations

from types import SimpleNamespace

from app.services import evidence_registry_v2_service as registry_service


def test_claim_projection_shares_nested_payloads_without_mutating_source_iterable(monkeypatch):
    nested_payload = {"identity": {"canonical_evidence_id": "ev-1"}, "large": ["kept"]}
    source_records = [
        SimpleNamespace(marker="one"),
        SimpleNamespace(marker="two"),
        SimpleNamespace(marker="duplicate"),
    ]

    def serialize(record):
        if record.marker == "one":
            return {
                "canonical_evidence_id": "ev-1",
                "evidence_type": "TRADE",
                "canonical_payload": nested_payload,
            }
        if record.marker == "two":
            return {
                "canonical_evidence_id": "ev-2",
                "evidence_type": "TRADE",
                "canonical_payload": {"identity": {"canonical_evidence_id": "ev-2"}},
            }
        return {
            "canonical_evidence_id": "ev-1",
            "evidence_type": "TRADES",
            "canonical_payload": {"identity": {"canonical_evidence_id": "ev-1", "duplicate": True}},
        }

    monkeypatch.setattr(registry_service, "_serialize_record", serialize)

    (
        serialized_records,
        evidence_by_type,
        raw_counts,
        semantic_counts,
        original_count,
    ) = registry_service._project_claim_registry_records(source_records)

    assert original_count == 3
    assert len(serialized_records) == 3
    assert [record.marker for record in source_records] == ["one", "two", "duplicate"]
    assert raw_counts == {"TRADE": 2, "TRADES": 1}
    assert semantic_counts == {"TRADE": 2}
    assert len(evidence_by_type["TRADE"]) == 2
    assert evidence_by_type["TRADE"][0] is not serialized_records[0]
    assert evidence_by_type["TRADE"][1] is not serialized_records[1]
    assert all(item is not serialized_records[2] for item in evidence_by_type["TRADE"])
    assert "registry_evidence_type" not in serialized_records[0]
    assert "semantic_evidence_type" not in serialized_records[0]
    assert evidence_by_type["TRADE"][0]["registry_evidence_type"] == "TRADE"
    assert evidence_by_type["TRADE"][0]["semantic_evidence_type"] == "TRADE"
    assert evidence_by_type["TRADE"][0]["canonical_payload"] is nested_payload
    assert evidence_by_type["TRADE"][0]["canonical_payload"] is serialized_records[0]["canonical_payload"]
    assert evidence_by_type["TRADE"][0]["canonical_payload"]["large"] == ["kept"]


def test_claim_projection_deduplicates_only_within_semantic_type(monkeypatch):
    source_records = [SimpleNamespace(marker="trade"), SimpleNamespace(marker="quote")]
    payloads = {
        "trade": {"canonical_evidence_id": "shared-id", "evidence_type": "TRADE"},
        "quote": {"canonical_evidence_id": "shared-id", "evidence_type": "QUOTE"},
    }
    monkeypatch.setattr(
        registry_service,
        "_serialize_record",
        lambda record: dict(payloads[record.marker]),
    )

    serialized, grouped, raw_counts, semantic_counts, count = (
        registry_service._project_claim_registry_records(source_records)
    )

    assert count == 2
    assert len(serialized) == 2
    assert set(grouped) == {"TRADE", "QUOTE"}
    assert len(grouped["TRADE"]) == 1
    assert len(grouped["QUOTE"]) == 1
    assert raw_counts == {"TRADE": 1, "QUOTE": 1}
    assert semantic_counts == {"TRADE": 1, "QUOTE": 1}



def test_claim_registry_iterator_uses_bounded_persistence_stream(monkeypatch):
    captured = {}

    def iter_records(workspace_id, **kwargs):
        captured["workspace_id"] = workspace_id
        captured.update(kwargs)
        yield SimpleNamespace(canonical_evidence_id="ev-1")

    monkeypatch.setattr(
        registry_service.database_evidence_registry_persistence,
        "iter_claim_workspace_records",
        iter_records,
        raising=False,
    )

    result = list(
        registry_service._iter_claim_workspace_records(
            17,
            required_evidence_types=("TRADE", "ACCOUNT"),
            registered_at_start=None,
            registered_at_end=None,
            preserve_order=True,
        )
    )

    assert len(result) == 1
    assert captured["workspace_id"] == 17
    assert captured["evidence_types"] == ["ACCOUNT", "ACCOUNTS", "TRADE", "TRADES"]
    assert captured["include_payload"] is True
    assert captured["batch_size"] == 100



def test_database_claim_iterator_streams_bounded_keyset_pages_and_closes_session(monkeypatch):
    from datetime import datetime, timezone

    from app.models.evidence_registry import EvidenceRegistryModel
    from app.services.evidence_registry_v2.persistence import database as database_module

    stamp = datetime(2026, 12, 1, tzinfo=timezone.utc)
    rows = [
        SimpleNamespace(registered_at=stamp, canonical_evidence_id=f"ev-{index:03d}")
        for index in range(5)
    ]
    cursor_marker = object()

    class FakeQuery:
        def __init__(self, session):
            self.session = session
            self.cursor = None
            self.limit_value = None

        def filter(self, *expressions):
            if cursor_marker in expressions:
                self.cursor = self.session.cursor
            return self

        def order_by(self, *expressions):
            return self

        def limit(self, value):
            self.limit_value = value
            return self

        def all(self):
            candidates = sorted(
                rows,
                key=lambda row: (row.registered_at, row.canonical_evidence_id),
                reverse=True,
            )
            if self.cursor is not None:
                candidates = [
                    row for row in candidates
                    if (row.registered_at, row.canonical_evidence_id) < self.cursor
                ]
            page = candidates[: self.limit_value]
            if page:
                self.session.cursor = (
                    page[-1].registered_at,
                    page[-1].canonical_evidence_id,
                )
            return page

    class FakeSession:
        def __init__(self):
            self.cursor = None
            self.expunged = []
            self.closed = False

        def query(self, model):
            assert model is EvidenceRegistryModel
            return FakeQuery(self)

        def expunge(self, model):
            self.expunged.append(model.canonical_evidence_id)

        def close(self):
            self.closed = True

    session = FakeSession()
    persistence = database_module.DatabaseEvidenceRegistryPersistence(
        session_factory=lambda: session
    )
    monkeypatch.setattr(
        database_module,
        "_registry_keyset_cursor_expression",
        lambda registered_at, evidence_id: cursor_marker,
    )
    monkeypatch.setattr(
        persistence,
        "_to_domain",
        lambda model, include_payload=False: SimpleNamespace(
            canonical_evidence_id=model.canonical_evidence_id,
            include_payload=include_payload,
        ),
    )

    records = list(
        persistence.iter_claim_workspace_records(
            17,
            evidence_types=("TRADE",),
            include_payload=True,
            batch_size=2,
        )
    )

    assert [record.canonical_evidence_id for record in records] == [
        "ev-004", "ev-003", "ev-002", "ev-001", "ev-000"
    ]
    assert all(record.include_payload is True for record in records)
    assert session.expunged == [record.canonical_evidence_id for record in records]
    assert session.closed is True


def test_database_claim_iterator_closes_session_when_consumer_stops_early(monkeypatch):
    from datetime import datetime, timezone

    from app.models.evidence_registry import EvidenceRegistryModel
    from app.services.evidence_registry_v2.persistence import database as database_module

    stamp = datetime(2026, 12, 1, tzinfo=timezone.utc)
    rows = [
        SimpleNamespace(registered_at=stamp, canonical_evidence_id=f"ev-{index:03d}")
        for index in range(4)
    ]
    cursor_marker = object()

    class FakeQuery:
        def __init__(self, session):
            self.session = session
            self.cursor = None

        def filter(self, *expressions):
            if cursor_marker in expressions:
                self.cursor = self.session.cursor
            return self

        def order_by(self, *expressions):
            return self

        def limit(self, value):
            self.limit_value = value
            return self

        def all(self):
            candidates = sorted(
                rows,
                key=lambda row: (row.registered_at, row.canonical_evidence_id),
                reverse=True,
            )
            if self.cursor is not None:
                candidates = [
                    row for row in candidates
                    if (row.registered_at, row.canonical_evidence_id) < self.cursor
                ]
            page = candidates[: self.limit_value]
            if page:
                self.session.cursor = (
                    page[-1].registered_at,
                    page[-1].canonical_evidence_id,
                )
            return page

    class FakeSession:
        def __init__(self):
            self.cursor = None
            self.closed = False
            self.expunged = []

        def query(self, model):
            assert model is EvidenceRegistryModel
            return FakeQuery(self)

        def expunge(self, model):
            self.expunged.append(model.canonical_evidence_id)

        def close(self):
            self.closed = True

    session = FakeSession()
    persistence = database_module.DatabaseEvidenceRegistryPersistence(
        session_factory=lambda: session
    )
    monkeypatch.setattr(
        database_module,
        "_registry_keyset_cursor_expression",
        lambda registered_at, evidence_id: cursor_marker,
    )
    monkeypatch.setattr(
        persistence,
        "_to_domain",
        lambda model, include_payload=False: SimpleNamespace(
            canonical_evidence_id=model.canonical_evidence_id
        ),
    )

    iterator = persistence.iter_claim_workspace_records(
        17,
        evidence_types=("TRADE",),
        batch_size=2,
    )
    first = next(iterator)
    assert first.canonical_evidence_id == "ev-003"
    iterator.close()

    assert session.closed is True
    assert session.expunged == ["ev-003"]
