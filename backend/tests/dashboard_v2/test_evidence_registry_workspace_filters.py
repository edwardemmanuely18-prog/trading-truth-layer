from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

from sqlalchemy.dialects import postgresql

from app.services.universal_evidence_adapter.synchronization.evidence_registry import (
    EvidenceLifecycle,
    EvidenceRegistryRecord,
    ProviderIdentity,
)
from app.services.evidence_registry_v2.persistence.memory import MemoryEvidenceRegistryPersistence
from app.services.evidence_registry_v2.persistence.database import DatabaseEvidenceRegistryPersistence
from app.services import evidence_registry_v2_service as service


def _record(
    canonical_id: str,
    *,
    workspace_id: int,
    provider_name: str,
    lifecycle: EvidenceLifecycle,
    evidence_type: str,
    evidence_class: str | None,
    metadata_patch: dict | None = None,
) -> EvidenceRegistryRecord:
    metadata = dict(metadata_patch or {})
    if evidence_class is not None:
        metadata["evidence_class"] = evidence_class
    return EvidenceRegistryRecord(
        canonical_evidence_id=canonical_id,
        provider=ProviderIdentity(
            provider_name=provider_name,
            provider_platform="MT5",
            broker_account_id=f"acct-{workspace_id}",
        ),
        workspace_id=workspace_id,
        provider_id=f"provider-{provider_name.lower().replace(' ', '-')}",
        evidence_hash=(canonical_id.encode("utf-8").hex() * 8)[:64].ljust(64, "0"),
        evidence_type=evidence_type,
        lifecycle=lifecycle,
        synchronization_batch=f"batch-{canonical_id}",
        registered_at=datetime(2026, 12, 7, tzinfo=timezone.utc),
        metadata=metadata,
    )


def test_memory_registry_page_and_count_filters_are_workspace_scoped_and_consistent():
    persistence = MemoryEvidenceRegistryPersistence()
    records = [
        _record(
            "w11-a", workspace_id=11, provider_name="Alpha Broker",
            lifecycle=EvidenceLifecycle.VERIFIED, evidence_type="TRADE",
            evidence_class="PROVIDER_SOURCE",
        ),
        _record(
            "w11-b", workspace_id=11, provider_name="Alpha Broker",
            lifecycle=EvidenceLifecycle.REGISTERED, evidence_type="ACCOUNT",
            evidence_class="UNCLASSIFIED",
        ),
        _record(
            "w11-c", workspace_id=11, provider_name="Beta Broker",
            lifecycle=EvidenceLifecycle.VERIFIED, evidence_type="TRADE",
            evidence_class=None,
        ),
        _record(
            "w22-a", workspace_id=22, provider_name="Alpha Broker",
            lifecycle=EvidenceLifecycle.VERIFIED, evidence_type="TRADE",
            evidence_class="PROVIDER_SOURCE",
        ),
    ]
    persistence.save_many([persistence._make_item(record) for record in records])

    filters = {
        "provider_name": "alpha broker",
        "lifecycle": "verified",
        "evidence_type": "trade",
        "evidence_class": "PROVIDER_SOURCE",
    }
    page = persistence.workspace_records_page(11, offset=0, limit=50, **filters)
    count = persistence.workspace_count(11, **filters)

    assert [record.canonical_evidence_id for record in page] == ["w11-a"]
    assert count == 1
    assert all(record.workspace_id == 11 for record in page)


def test_unclassified_filter_includes_missing_or_blank_evidence_class():
    persistence = MemoryEvidenceRegistryPersistence()
    persistence.save_many([
        persistence._make_item(_record(
            "unclassified-explicit", workspace_id=5, provider_name="Alpha",
            lifecycle=EvidenceLifecycle.REGISTERED, evidence_type="TRADE",
            evidence_class="UNCLASSIFIED",
        )),
        persistence._make_item(_record(
            "unclassified-missing", workspace_id=5, provider_name="Alpha",
            lifecycle=EvidenceLifecycle.REGISTERED, evidence_type="TRADE",
            evidence_class=None,
        )),
        persistence._make_item(_record(
            "unclassified-blank", workspace_id=5, provider_name="Alpha",
            lifecycle=EvidenceLifecycle.REGISTERED, evidence_type="TRADE",
            evidence_class="   ",
        )),
        persistence._make_item(_record(
            "classified", workspace_id=5, provider_name="Alpha",
            lifecycle=EvidenceLifecycle.REGISTERED, evidence_type="TRADE",
            evidence_class="PROVIDER_SOURCE",
        )),
    ])

    results = persistence.workspace_records_page(
        5, offset=0, limit=50, evidence_class="UNCLASSIFIED"
    )
    assert {record.canonical_evidence_id for record in results} == {
        "unclassified-explicit", "unclassified-missing", "unclassified-blank"
    }


def test_database_workspace_summary_uses_grouping_sets_in_one_statement_snapshot():
    session = MagicMock()
    session.execute.return_value.all.return_value = [
        ("total", "", 3),
        ("lifecycle", "REGISTERED", 1),
        ("lifecycle", "VERIFIED", 2),
        ("provider", "Alpha Broker", 2),
        ("provider", "Beta Broker", 1),
        ("evidence_type", "TRADE", 3),
    ]
    persistence = DatabaseEvidenceRegistryPersistence(session_factory=lambda: session)

    result = persistence.workspace_summary(11)

    assert session.execute.call_count == 1
    statement = session.execute.call_args.args[0]
    sql = str(statement.compile(dialect=postgresql.dialect())).upper()
    assert "GROUPING SETS" in sql
    assert "GROUPING(" in sql
    assert "UNION ALL" not in sql
    assert sql.count("V2_EVIDENCE_REGISTRY.WORKSPACE_ID") == 1
    assert result == {
        "total_records": 3,
        "lifecycle_counts": {"REGISTERED": 1, "VERIFIED": 2},
        "provider_counts": {"Alpha Broker": 2, "Beta Broker": 1},
        "evidence_type_counts": {"TRADE": 3},
    }
    session.close.assert_called_once()


def test_database_workspace_summary_returns_zero_for_empty_workspace():
    session = MagicMock()
    # GROUPING SETS includes the empty grouping set, so count(*) still emits
    # the total row with zero when the requested workspace has no records.
    session.execute.return_value.all.return_value = [("total", "", 0)]
    persistence = DatabaseEvidenceRegistryPersistence(session_factory=lambda: session)

    result = persistence.workspace_summary(404)

    assert result == {
        "total_records": 0,
        "lifecycle_counts": {},
        "provider_counts": {},
        "evidence_type_counts": {},
    }
    session.close.assert_called_once()


def test_paged_search_is_workspace_scoped_redacts_hidden_lineage_and_returns_page(monkeypatch):
    first = _record(
        "ev-visible-1", workspace_id=11, provider_name="Alpha Broker",
        lifecycle=EvidenceLifecycle.REGISTERED, evidence_type="TRADE",
        evidence_class="PROVIDER_SOURCE",
    )
    second = _record(
        "ev-visible-2", workspace_id=11, provider_name="Alpha Broker",
        lifecycle=EvidenceLifecycle.VERIFIED, evidence_type="TRADE",
        evidence_class="PROVIDER_SOURCE",
    )
    hidden = _record(
        "ev-hidden", workspace_id=11, provider_name="Other Broker",
        lifecycle=EvidenceLifecycle.REGISTERED, evidence_type="TRADE",
        evidence_class="PROVIDER_SOURCE",
        metadata_patch={"source_node_id": "restricted-node-77"},
    )
    other_workspace = _record(
        "ev-other-workspace", workspace_id=22, provider_name="Alpha Broker",
        lifecycle=EvidenceLifecycle.REGISTERED, evidence_type="TRADE",
        evidence_class="PROVIDER_SOURCE",
    )

    persistence = MagicMock()
    def candidate_reader(workspace_id, query, **kwargs):
        assert workspace_id == 11
        if query == "restricted-node-77":
            return iter([hidden])
        # A persistence adapter regression must not leak another workspace
        # even if it violates its own workspace filter contract.
        return iter([first, second, hidden, other_workspace])
    persistence.workspace_search_candidates.side_effect = candidate_reader
    monkeypatch.setattr(service, "database_evidence_registry_persistence", persistence)

    response = service.search_v2_evidence_registry_page(
        11, "alpha broker", page=2, page_size=1,
        provider_name="Alpha Broker", include_advanced_lineage=False,
    )
    hidden_search = service.search_v2_evidence_registry_page(
        11, "restricted-node-77", include_advanced_lineage=False,
    )

    assert response["workspace_id"] == 11
    assert response["pagination"]["total_records"] == 2
    assert response["pagination"]["page"] == 2
    assert [record["canonical_evidence_id"] for record in response["results"]] == ["ev-visible-2"]
    assert hidden_search["results"] == []
    calls = persistence.workspace_search_candidates.call_args_list
    assert all(call.args[0] == 11 for call in calls)
    assert other_workspace.workspace_id == 22  # foreign tenant is intentionally injected above


def test_registry_page_forwards_all_workspace_filters_and_reports_normalized_filter_contract(monkeypatch):
    record = _record(
        "filter-contract", workspace_id=71, provider_name="Alpha Broker",
        lifecycle=EvidenceLifecycle.VERIFIED, evidence_type="TRADE",
        evidence_class="PROVIDER_SOURCE",
    )
    persistence = MagicMock()
    persistence.workspace_count.return_value = 1
    persistence.workspace_records_page.return_value = [record]
    monkeypatch.setattr(service, "database_evidence_registry_persistence", persistence)

    result = service.get_v2_evidence_registry_page(
        71, page=1, page_size=20, evidence_type=" trade ",
        provider_name=" Alpha Broker ", lifecycle=" verified ",
        evidence_class=" provider_source ", include_advanced_lineage=False,
    )

    expected = {
        "evidence_type": "TRADE",
        "provider_name": "Alpha Broker",
        "lifecycle": "VERIFIED",
        "evidence_class": "PROVIDER_SOURCE",
    }
    assert result["filters"] == expected
    count_kwargs = persistence.workspace_count.call_args.kwargs
    assert {key: count_kwargs[key] for key in expected} == expected
    assert count_kwargs["evidence_types"] is None
    assert persistence.workspace_records_page.call_args.kwargs["evidence_type"] == "TRADE"
    assert persistence.workspace_records_page.call_args.kwargs["provider_name"] == "Alpha Broker"
    assert persistence.workspace_records_page.call_args.kwargs["lifecycle"] == "VERIFIED"
    assert persistence.workspace_records_page.call_args.kwargs["evidence_class"] == "PROVIDER_SOURCE"
