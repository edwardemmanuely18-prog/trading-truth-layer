from __future__ import annotations

from unittest.mock import MagicMock

from app.services import evidence_registry_v2_service as service


def test_redaction_removes_advanced_lineage_recursively_but_keeps_canonical_evidence():
    record = {
        "canonical_evidence_id": "ev-1",
        "evidence_hash": "a" * 64,
        "provider": {"provider_name": "Example Broker", "provider_platform": "MT5"},
        "metadata": {
            "evidence_class": "PROVIDER_SOURCE",
            "institutional_source_environment": "PRODUCTION",
            "source_node_id": "node-1",
            "source_metric": {
                "metric_key": "aum",
                "source_input_refs": ["ev-parent-1"],
            },
        },
        "canonical_payload": {
            "trade": {"quantity": 2, "price": 100},
            "provenance": {"source_engine": "gateway", "parent_evidence_refs": ["ev-parent-1"]},
        },
        "provenance_payload": {"provenance_level": "SOURCE_VERIFIED", "source_engine": "gateway"},
        "payload_hash": "b" * 64,
        "evidence_payload_size": 512,
    }

    result = service._redact_advanced_lineage(record)

    assert result["canonical_evidence_id"] == "ev-1"
    assert result["evidence_hash"] == "a" * 64
    assert result["provider"]["provider_name"] == "Example Broker"
    assert result["metadata"]["evidence_class"] == "PROVIDER_SOURCE"
    assert result["metadata"]["institutional_source_environment"] == "PRODUCTION"
    assert "source_node_id" not in result["metadata"]
    assert "source_input_refs" not in result["metadata"]["source_metric"]
    assert result["canonical_payload"]["trade"] == {"quantity": 2, "price": 100}
    assert "provenance" not in result["canonical_payload"]
    assert result["provenance_payload"] is None
    assert result["payload_hash"] == "b" * 64
    assert result["advanced_lineage_available"] is False


def test_internal_detail_consumer_keeps_full_lineage_by_default(monkeypatch):
    detail = {
        "canonical_evidence_id": "ev-2",
        "canonical_payload": {"provenance": {"source_engine": "gateway"}},
        "provenance_payload": {"source_engine": "gateway"},
    }
    persistence = MagicMock()
    persistence.get_detail.return_value = detail
    monkeypatch.setattr(service, "database_evidence_registry_persistence", persistence)

    result = service.get_v2_evidence_record(3, "ev-2")

    assert result["provenance_payload"] == {"source_engine": "gateway"}
    assert result["canonical_payload"]["provenance"]["source_engine"] == "gateway"
    assert "advanced_lineage_available" not in result


def test_detail_consumer_redacts_only_when_explicitly_requested(monkeypatch):
    detail = {
        "canonical_evidence_id": "ev-3",
        "canonical_payload": {"trade": {"id": "t-1"}, "provenance": {"source_engine": "gateway"}},
        "provenance_payload": {"source_engine": "gateway"},
    }
    persistence = MagicMock()
    persistence.get_detail.return_value = detail
    monkeypatch.setattr(service, "database_evidence_registry_persistence", persistence)

    result = service.get_v2_evidence_record(3, "ev-3", include_advanced_lineage=False)

    assert result["canonical_payload"]["trade"] == {"id": "t-1"}
    assert "provenance" not in result["canonical_payload"]
    assert result["provenance_payload"] is None
    assert result["advanced_lineage_available"] is False


def test_search_does_not_match_hidden_lineage_metadata_when_redacted(monkeypatch):
    record = MagicMock()
    record.canonical_evidence_id = "ev-4"
    record.evidence_type = "TRADE"
    record.evidence_hash = "hash-4"
    record.provider_id = "provider-4"
    record.synchronization_batch = "batch-4"
    record.synchronization_session = "session-4"
    record.provider.provider_name = "Example Broker"
    record.provider.provider_platform = "MT5"
    record.provider.broker_server = None
    record.provider.broker_account_id = None
    record.provider.broker_account_name = None
    record.provider.account_state = None
    record.provider.account_currency = None
    record.provider.original_ticket_id = None
    record.provider.original_deal_id = None
    record.provider.original_order_id = None
    record.provider.original_position_id = None
    record.provider.original_execution_id = None
    record.metadata = {"source_node_id": "secret-lineage-node-44", "evidence_class": "PROVIDER_SOURCE"}
    record.registered_at = None
    monkeypatch.setattr(service, "_all_workspace_records", lambda workspace_id: [record])

    hidden_match = service.search_v2_evidence_registry(
        3, "secret-lineage-node-44", include_advanced_lineage=False
    )
    visible_match = service.search_v2_evidence_registry(
        3, "provider_source", include_advanced_lineage=False
    )

    assert hidden_match == []
    assert len(visible_match) == 1
    assert visible_match[0]["advanced_lineage_available"] is False
