from __future__ import annotations

from types import SimpleNamespace

from app.services import evidence_registry_v2_service as registry_service


def test_claim_projection_reuses_serialized_rows_and_releases_domain_references(monkeypatch):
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
    assert source_records == []
    assert raw_counts == {"TRADE": 2, "TRADES": 1}
    assert semantic_counts == {"TRADE": 2}
    assert len(evidence_by_type["TRADE"]) == 2
    assert evidence_by_type["TRADE"][0] is serialized_records[0]
    assert evidence_by_type["TRADE"][1] is serialized_records[1]
    assert serialized_records[2] not in evidence_by_type["TRADE"]
    assert evidence_by_type["TRADE"][0]["canonical_payload"] is nested_payload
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
